# -*- coding: utf-8 -*-
"""会话本体（从 ``core.session_manager`` 拆分而出）。

拆分原因：``Session`` 与 ``SessionManager`` 是两块互不依赖的职责 —— 前者管
单会话的上下文 / 事件流 / 审批挂起 / 游标推进，后者管注册表与 TaskGroup
生命周期。把 ``Session`` 下沉到本模块后，``session_manager`` 只保留管理器与
快照持久化，二者单向依赖（manager → session），不形成 import 环。

公共 API 不变：``core.session_manager`` 仍原样重导出 ``Session`` /
``SessionState`` 等名字，旧 import 路径照旧。值收敛辅助函数（``_as_str`` /
``_pure_json`` / ``_as_task_state`` 等）随会话一起下沉，``session_manager``
从本模块导入同名私有函数继续使用。

状态机（2026-11-10，三审落位）：``LEGAL_TRANSITIONS`` 与
``can_transition`` / ``validate_transition`` 也落在本模块 —— 守卫点是
``Session.set_state`` 自身，「谁写状态，谁持有规则」。表若留在 manager，
Session 要么反向 import（成环），要么延迟 import（隐性环）。

取消是终态：``state`` 是**调度器原始态**（机器视角），``view`` 是**用户语义**
（人视角）。取消后 ``state`` 仍是 ``paused``（契约枚举没有 ``cancelled``），
``view`` 才是 ``cancelled``；两者不同是设计不是缺陷。判据是独立的
``cursor["cancelled"] is True``（``cursor["resume"]`` 保持「恢复游标」原类型，
取消时置 ``None`` 表示无游标），任何恢复入口（目标态 ``RUNNING``）都必须
经 ``reject_cancelled_resume`` 拒绝，绝不把已取消会话复活。
"""
from __future__ import annotations

import asyncio
import copy
import inspect
import logging
import os
import time
from collections import deque
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Optional

from .events import ApprovalRequestEvent, Event, SessionStateEvent
from .session_errors import (
    EpochFencedError,
    IllegalTransitionError,
    SessionCancelledError,
)
from .types import NodeSpec, SessionSnapshot, SessionState, TaskResult, TaskState

_LOG = logging.getLogger("xlly.session_manager")
if not _LOG.handlers:
    _LOG.addHandler(logging.NullHandler())

def _as_str(value, default: str = "") -> str:
    if value is None:
        return default
    return value if isinstance(value, str) else str(value)

def _as_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default

def _as_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default

def _as_dict(value) -> dict:
    return dict(value) if isinstance(value, dict) else {}

def _as_list(value) -> list:
    return list(value) if isinstance(value, (list, tuple, set)) else []

def _pure_json(value, where: str = "value") -> Any:
    """把值收敛成纯 JSON 形状；遇到不可序列化对象显式报错，不偷偷 str()。"""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Enum):
        return _pure_json(value.value, where)
    if isinstance(value, dict):
        return {str(k): _pure_json(v, "%s.%s" % (where, k))
                for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_pure_json(v, "%s[%d]" % (where, i))
                for i, v in enumerate(value)]
    raise TypeError("%s 含不可 JSON 序列化的值：%s"
                    % (where, type(value).__name__))

def _state_text(state) -> str:
    return _as_str(getattr(state, "value", state)).lower()

def _as_task_state(value) -> TaskState:
    """把 ``done`` / ``success`` / 枚举成员名等宽容地收敛成 ``TaskState``。"""
    if isinstance(value, TaskState):
        return value
    text = _state_text(value)
    aliases = {
        "done": TaskState.SUCCESS,
        "ok": TaskState.SUCCESS,
        "waiting": TaskState.RUNNING,
        "running": TaskState.RUNNING,
        "pending": TaskState.PENDING,
        "ready": TaskState.PENDING,
        "failed": TaskState.FAILED,
        "error": TaskState.FAILED,
        "skipped": TaskState.SKIPPED,
        "cancelled": TaskState.CANCELLED,
        "canceled": TaskState.CANCELLED,
        "success": TaskState.SUCCESS,
    }
    if text in aliases:
        return aliases[text]
    for member in TaskState:
        if text == member.name.lower():
            return member
    return TaskState.PENDING

# ══════════════════════════════════════════════════════════════════
# 会话状态机（唯一事实源）
# ══════════════════════════════════════════════════════════════════
#
# 为什么表在本模块而不在 ``session_manager``：守卫点是 ``Session.set_state``
# 自身。表若留在 manager，Session 要么反向 import（成环），要么在函数体里
# 延迟 import（隐性环）——两个都不如让「写状态的地方」直接持有规则。
# ``session_manager`` 仍原样重导出下表与两个函数，旧 import 路径照旧。
#
# 表只列真实存在的边；``prev == new`` 视为幂等空操作（见 ``can_transition``）。

#: 合法迁移边。``SessionState`` 没有 ``CANCELLED``：取消按既有约定收敛为
#: ``PAUSED`` + 独立布尔 ``cursor["cancelled"]=True``（``cursor["resume"]``
#: 保持恢复游标原类型，取消时置 ``None``），不改共享契约类型。
LEGAL_TRANSITIONS: dict = {
    SessionState.IDLE: frozenset({
        SessionState.RUNNING,        # spawn
        SessionState.PAUSED,         # 未启动就被关停
    }),
    SessionState.RUNNING: frozenset({
        SessionState.WAITING_APPROVAL,   # request_approval 挂起本会话协程
        SessionState.DONE,               # runner 正常返回
        SessionState.FAILED,             # runner 抛错 / 任务被判失败
        SessionState.PAUSED,             # 取消 / 关停 / 节点边界暂停
    }),
    SessionState.WAITING_APPROVAL: frozenset({
        SessionState.RUNNING,        # 审批回传后继续
        SessionState.DONE,           # 审批即最后一件事
        SessionState.FAILED,         # 审批链路本身出错
        SessionState.PAUSED,         # 关停时仍在等审批
    }),
    SessionState.PAUSED: frozenset({
        SessionState.RUNNING,        # 恢复后重新 spawn / resume
        # ``superagent_runtime.pause`` 是**节点边界**的协作式暂停：置 PAUSED
        # 时已起跑的 runner 仍可能在跑，随后进入审批门或直接收尾。这两条边
        # 是真实代码路径，不是放宽校验。
        SessionState.WAITING_APPROVAL,
        SessionState.DONE,
        SessionState.FAILED,
    }),
    SessionState.DONE: frozenset({
        SessionState.RUNNING,        # 显式续跑：同一会话再跑一轮
    }),
    SessionState.FAILED: frozenset({
        SessionState.RUNNING,        # 重试
    }),
}


def _coerce_state(value) -> SessionState:
    """把枚举 / 字符串收敛成 ``SessionState``；不认识的值显式报错。"""
    if isinstance(value, SessionState):
        return value
    text = _as_str(getattr(value, "value", value)).strip().lower()
    try:
        return SessionState(text)
    except ValueError as e:
        raise IllegalTransitionError(
            "未知会话状态 %r（可选 %s）"
            % (value, "/".join(m.value for m in SessionState))) from e


def can_transition(prev, new) -> bool:
    """``prev -> new`` 是否合法；同态返回 True（幂等空操作）。"""
    prev_state = _coerce_state(prev)
    new_state = _coerce_state(new)
    if prev_state is new_state:
        return True
    return new_state in LEGAL_TRANSITIONS.get(prev_state, frozenset())


def validate_transition(prev, new, *, session_id: str = "") -> SessionState:
    """校验迁移并返回目标态；非法时抛 ``IllegalTransitionError``。"""
    prev_state = _coerce_state(prev)
    new_state = _coerce_state(new)
    if not can_transition(prev_state, new_state):
        raise IllegalTransitionError(
            "会话状态迁移非法：session=%s %s -> %s（允许 %s）"
            % (_as_str(session_id) or "<unknown>", prev_state.value,
               new_state.value,
               "/".join(sorted(s.value for s in
                               LEGAL_TRANSITIONS.get(prev_state, frozenset())))
               or "无"),
            session_id=session_id, prev_state=prev_state.value,
            new_state=new_state.value)
    return new_state


def reject_cancelled_resume(session, target) -> None:
    """取消是终态：目标态为 ``RUNNING``（任何恢复入口）且会话已取消时拒绝。

    判据只有一条 ``cursor["cancelled"] is True`` —— 机器态仍是 ``PAUSED``，
    所以「只看 state 的 resume」会把已取消会话复活。守卫放在**写入口**而不是
    各调用方：``Session.set_state`` 与 ``SessionManager._apply_state`` 共用它，
    因此 ``SuperagentRuntime.resume`` / ``resume_restored`` / ``SessionManager
    .spawn`` / ``.set_state`` 四条恢复路径都在同一处被拦下，返回明确错误码
    （``SessionCancelledError.code == "session_cancelled"``），不静默返回空。
    """
    if target is SessionState.RUNNING and getattr(session, "is_cancelled", False):
        raise SessionCancelledError(
            "会话已取消，拒绝恢复：session=%s（机器态 state=%s，视图态 view=cancelled）"
            % (session.session_id,
               getattr(session.state, "value", session.state)),
            session_id=session.session_id)


@dataclass
class _ApprovalWaiter:
    approval_id: str
    tool: str
    args: dict
    event: asyncio.Event
    approved: bool = False
    decided_at: float = 0.0
    timed_out: bool = False
    reason: str = ""

class Session:
    """一个会话：独占上下文 / 工具队列 / 事件流，状态可快照。

    隔离承诺（可测）：``context`` / ``dag`` / ``results`` / ``cursor`` 都是本
    实例 dict；``tool_queue`` 与 ``event_queue`` 都是本实例 ``asyncio.Queue``；
    所有等待都只挂在实例自己的 ``asyncio.Event`` 上。

    ``cursor`` 的键约定（读方一律用真值判断，不要判具体取值）：

    - ``cursor["resume"]``：取值 ``None`` 或游标对象。**历史上曾用空串 ``""``
      表示「无游标」，已统一为 ``None``**；所以不要写 ``== ""`` / ``!= ""``
      （``None != ""`` 为真，判断会翻转），也不要 ``len(...)`` /
      ``startswith`` / ``os.path.*``（``None`` 直接 ``TypeError``）。
    - ``cursor["cancelled"]``：严格布尔；取消后为 ``True``。判取消用
      ``is True``，字符串 ``"cancelled"`` / 整数 ``1`` 都不算。
    """

    def __init__(
        self,
        session_id: str = "",
        *,
        context: Optional[dict] = None,
        dag: Optional[dict] = None,
        results: Optional[dict] = None,
        cursor: Optional[dict] = None,
        device_id: str = "",
        epoch: int = 1,
        workspace: str = "",
        labels: Optional[dict] = None,
        event_seq: int = 0,
        state: SessionState = SessionState.IDLE,
        created_at: float = 0.0,
        updated_at: float = 0.0,
        approval_timeout: float = 300.0,
        progress_interval: float = 15.0,
        log: Optional[Callable[[str], None]] = None,
    ):
        self.session_id = _as_str(session_id) or ("s-" + os.urandom(6).hex())
        self.state = state if isinstance(state, SessionState) else SessionState.IDLE
        self.created_at = _as_float(created_at) or time.time()
        self.updated_at = _as_float(updated_at) or self.created_at

        # —— 隔离：以下容器都是实例级，跨 Session 绝不共享 ——
        # context 允许嵌套 JSON（HTTP 请求体、快照恢复都会带嵌套 dict/list），
        # 仅做顶层转交会让调用方与 Session 共享嵌套引用；这里深拷贝一次，
        # 代价与 context 体积成正比，边界是「值必须可 deepcopy」。
        self.context: dict = copy.deepcopy(_as_dict(context))
        self.dag: dict = _as_dict(dag)
        self.results: dict = _as_dict(results)
        self.cursor: dict = _as_dict(cursor) or {
            "device": "", "epoch": 1, "seq": 0, "dag_node": "",
            "resume": None, "cancelled": False,
            "ready": [], "running": [], "done": [],
            "round": 0, "saved_at": 0.0,
        }
        self.tool_queue: asyncio.Queue = asyncio.Queue()
        self.event_queue: asyncio.Queue = asyncio.Queue(maxsize=256)
        self.recent_events: deque = deque(maxlen=200)
        # 事件队列满而丢弃的累计次数（对外可观测，见 stats()["event_dropped"]）。
        self._event_dropped: int = 0

        # —— 跨设备语义（与契约 SessionSnapshot 同口径）——
        self.device_id = _as_str(device_id) or _as_str(self.cursor.get("device"))
        self.epoch = max(1, _as_int(epoch, _as_int(self.cursor.get("epoch"), 1)))
        self.workspace = _as_str(workspace) or _as_str(self.cursor.get("workspace"))
        self.labels = _as_dict(labels)
        self.event_seq = max(0, _as_int(event_seq, 0))

        # —— 运行统计（供 TUI 大屏读取）——
        self.tokens: int = 0
        self.steps: int = 0
        self.started_at: float = 0.0
        self.finished_at: float = 0.0
        self.last_error: str = ""
        self.result: dict = {}

        self.task: Optional[asyncio.Task] = None
        self._pending: Optional[_ApprovalWaiter] = None
        self._approval_lock = asyncio.Lock()
        self._approval_timeout = max(0.0, _as_float(approval_timeout, 300.0))
        self._progress_interval = max(0.0, _as_float(progress_interval, 15.0))
        self._log = log or _LOG.info
        self._publish: Optional[Callable[[Any], Any]] = None
        self._closed = False

    # -- 状态 / 事件 -------------------------------------------------

    @property
    def is_cancelled(self) -> bool:
        """是否已取消：机器态仍是 ``PAUSED``，取消标记是独立布尔键。

        为什么不能只看 ``state``：``SessionState`` 没有 ``CANCELLED``（不动共享
        契约类型），取消与「用户暂停」在机器态上同形；区别是 ``cursor`` 多了
        独立布尔 ``"cancelled": True``。它和 ``resume`` 分离：``resume`` 只承载
        恢复游标（dict/None），不再兼职字符串哨兵，读方无需猜类型。
        """
        return self.cursor.get("cancelled") is True

    def _set_state_sync(self, state: SessionState) -> SessionState:
        """内部原始写入口：**不校验**，调用方必须先过 ``validate_transition``。

        白名单（静态守卫测试 ``SetStateSyncWhitelistTest`` 全包扫描，多一处即红；
        键是「文件::函数」，行号只作定位参考）：

          · ``core/session.py:365`` ``Session.set_state`` —— 已校验对外入口；
          · ``core/session.py:456`` / ``:500`` ``Session.request_approval`` ——
            进入 / 退出等待门两处（``WAITING_APPROVAL`` 的边已成对登记）；
          · ``core/session_manager.py:567`` ``SessionManager._apply_state`` —— 已校验。

        为什么必须用测试当访问控制：Python 没有 private，留一个原始写入口靠
        docstring 约定，等于把状态机交给下一位作者的记性。外部一律走
        ``set_state`` / ``manager._apply_state``；绕过校验直接改 ``state`` 会
        产生「running 但任务已结束」的幽灵会话，见 ``global_snapshot`` 对账。
        """
        prev = self.state
        self.state = state
        self.updated_at = time.time()
        return prev

    async def set_state(self, state: SessionState, *, reason: str = "") -> None:
        """显式迁移：**先校验再写**，非法抛 ``IllegalTransitionError``。

        这是 ``Session`` 唯一对外合法的状态写入口。校验规则不在这里另立一套，
        统一读 ``LEGAL_TRANSITIONS``；非法时状态保持原样、一个字段都不动。
        已取消的会话不允许被迁移回 ``RUNNING``（取消是终态），否则抛
        ``SessionCancelledError``，同样不改状态、不发事件。
        """
        target = validate_transition(self.state, state,
                                     session_id=self.session_id)
        reject_cancelled_resume(self, target)
        prev = self._set_state_sync(target)
        await self.emit(SessionStateEvent(
            kind="session_state",
            session_id=self.session_id,
            payload={
                "state": self.state.value,
                "prev_state": prev.value,
                "reason": _as_str(reason),
            },
        ))

    async def emit(self, ev) -> None:
        """写入本 Session 独占的事件流，并转发到全局 EventBus（若已注入）。

        队列满时丢弃最旧事件，但**不静默**：累计到 ``_event_dropped``，
        首丢与每 100 次丢弃打 warning 日志，其余打 debug；数值经
        ``stats()["event_dropped"]`` 暴露给 TUI / 诊断侧。本模块不启后台
        消费协程，避免在关停路径上多一个需要取消的常驻任务。
        """
        self.event_seq += 1
        self.recent_events.append(ev)
        try:
            self.event_queue.put_nowait(ev)
        except asyncio.QueueFull:
            try:
                self.event_queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
            try:
                self.event_queue.put_nowait(ev)
            except asyncio.QueueFull:
                pass
            self._note_event_drop()
        pub = self._publish
        if pub is not None:
            try:
                res = pub(ev)
                if inspect.isawaitable(res):
                    await res
            except Exception:                                    # noqa: BLE001
                _LOG.debug("session %s 事件发布失败", self.session_id,
                           exc_info=True)

    def _note_event_drop(self) -> None:
        """记录一次队列溢出丢弃；日志限流避免长驻进程刷屏。"""
        self._event_dropped += 1
        n = self._event_dropped
        if n == 1 or n % 100 == 0:
            _LOG.warning(
                "session=%s 事件队列已满（capacity=%d），已丢弃 %d 个事件；"
                "消费方可读 stats()[\"event_dropped\"]",
                self.session_id, self.event_queue.maxsize, n)
        else:
            _LOG.debug("session=%s 事件丢弃（累计 %d）", self.session_id, n)

    # -- HITL 审批 --------------------------------------------------

    @property
    def approval_pending(self) -> bool:
        return self._pending is not None

    @property
    def pending_approval_id(self) -> str:
        return self._pending.approval_id if self._pending else ""

    async def request_approval(
        self,
        tool: str,
        args: Optional[dict] = None,
        *,
        timeout: Optional[float] = None,
        default_allow: bool = False,
        reason: str = "",
    ) -> bool:
        """挂起**本 Session 的协程**等待审批；超时按 ``default_allow`` 收敛。

        只 await 本 Session 的 ``asyncio.Event``，不持全局锁，其它 Session 的
        时间片不受影响；等待期间按 ``progress_interval`` 周期性打日志。
        """
        wait_timeout = (self._approval_timeout if timeout is None
                        else max(0.0, _as_float(timeout, 0.0)))
        args = _as_dict(args)

        async with self._approval_lock:
            waiter = _ApprovalWaiter(
                approval_id="ap-" + os.urandom(6).hex(),
                tool=_as_str(tool),
                args=args,
                event=asyncio.Event(),
            )
            self._pending = waiter
            prev = self._set_state_sync(SessionState.WAITING_APPROVAL)
            await self.emit(ApprovalRequestEvent(
                kind="approval_request",
                session_id=self.session_id,
                payload={
                    "approval_id": waiter.approval_id,
                    "tool": waiter.tool,
                    "args": _pure_json(args, "approval.args"),
                    "timeout": wait_timeout,
                    "default_allow": bool(default_allow),
                    "reason": _as_str(reason),
                },
            ))

            deadline = time.monotonic() + wait_timeout
            timed_out = False
            try:
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        timed_out = not waiter.event.is_set()
                        break
                    slice_ = remaining
                    if self._progress_interval > 0:
                        slice_ = min(self._progress_interval, remaining)
                    try:
                        await asyncio.wait_for(waiter.event.wait(), slice_)
                    except asyncio.TimeoutError:
                        spent = wait_timeout - max(
                            0.0, deadline - time.monotonic())
                        self._log(
                            "session=%s 审批等待中 approval=%s tool=%s "
                            "已 %.1fs / 上限 %.1fs"
                            % (self.session_id, waiter.approval_id,
                               waiter.tool, spent, wait_timeout))
                        continue
                    break
            finally:
                if timed_out:
                    waiter.timed_out = True
                    waiter.approved = bool(default_allow)
                    waiter.decided_at = time.time()
                if self._pending is waiter:
                    self._pending = None
                self._set_state_sync(
                    prev if prev != SessionState.WAITING_APPROVAL
                    else SessionState.RUNNING)

            await self.emit(Event(
                kind="approval_result",
                session_id=self.session_id,
                payload={
                    "approval_id": waiter.approval_id,
                    "tool": waiter.tool,
                    "approved": bool(waiter.approved),
                    "timed_out": bool(waiter.timed_out),
                    "reason": "timeout" if waiter.timed_out else _as_str(reason),
                },
            ))
            return bool(waiter.approved)

    def resolve_approval(self, approved: bool = True,
                         approval_id: str = "") -> bool:
        """外部（TUI / WebUI / 事件订阅者）批准或拒绝当前等待项。"""
        w = self._pending
        if w is None or w.event.is_set():
            return False
        if approval_id and approval_id != w.approval_id:
            return False
        w.approved = bool(approved)
        w.decided_at = time.time()
        w.event.set()
        return True

    # -- DAG / 游标 / 统计 -------------------------------------------

    def define_node(self, node_id: str, prompt: str = "",
                    deps: Optional[list] = None, **meta) -> dict:
        """登记一个 ``NodeSpec``（落进 ``dag``，纯 JSON）。"""
        node = NodeSpec(id=_as_str(node_id), prompt=_as_str(prompt),
                        deps=tuple(_as_list(deps)), meta=_as_dict(meta))
        self.dag[node.id] = node.to_dict()
        return self.dag[node.id]

    def _record_result_entry(self, node_id: str, entry: dict) -> dict:
        """写回一条节点结果，并同步 ``cursor`` 的 done/ready/running 与轮次。"""
        nid = _as_str(node_id)
        if not nid:
            return {}
        self.results[nid] = entry
        state = _as_task_state(entry.get("state"))
        done = _as_list(self.cursor.get("done"))
        if state is TaskState.SUCCESS:
            if nid not in done:
                done.append(nid)
        elif nid in done:
            done.remove(nid)
        self.cursor["done"] = done
        self.cursor["ready"] = [x for x in _as_list(self.cursor.get("ready"))
                                if x != nid]
        self.cursor["running"] = [x for x in _as_list(self.cursor.get("running"))
                                  if x != nid]
        self.cursor["dag_node"] = nid
        self.cursor["round"] = _as_int(self.cursor.get("round"), 0) + 1
        self.advance_cursor(dag_node=nid, node_state=state.value)
        return entry

    def mark_dag_node(self, node_id: str, status="success", *, output: str = "",
                      error: Optional[str] = None, attempts: int = 1,
                      **meta) -> dict:
        """把节点结果写进 ``results``，并推进 ``cursor`` 的集合与轮次。"""
        nid = _as_str(node_id)
        if not nid:
            return {}
        now = time.time()
        state = _as_task_state(status)
        entry = TaskResult(
            task_id=nid,
            state=state,
            output=_as_str(output),
            error=None if state is TaskState.SUCCESS else _as_str(error),
            attempts=max(1, _as_int(attempts, 1)),
            started_at=_as_float(meta.pop("started_at", now), now),
            ended_at=now,
            meta=_as_dict(meta),
        ).to_dict()
        return self._record_result_entry(nid, entry)

    def advance_cursor(self, **fields) -> dict:
        """推进跨设备续接游标：``seq`` 单调递增，附 ``saved_at``。"""
        seq = _as_int(self.cursor.get("seq"), 0) + 1
        self.cursor["seq"] = seq
        self.cursor["saved_at"] = time.time()
        self.cursor["device"] = self.device_id
        self.cursor["epoch"] = self.epoch
        for k, v in fields.items():
            self.cursor[_as_str(k)] = _pure_json(v, "cursor.%s" % k)
        self.updated_at = time.time()
        return dict(self.cursor)

    def bind_device(self, device_id: str, *, epoch: Optional[int] = None) -> dict:
        """绑定当前设备；``epoch`` 显式给定时作为 fencing token 落盘。

        ``epoch`` 只允许持平或前进：低于当前持有的 epoch 说明调用方拿的是
        旧代数，直接抛 ``EpochFencedError``，不再像旧的 ``max(1, 入参)``
        那样让低值把高代覆盖回 1。
        """
        if epoch is not None:
            requested = max(1, _as_int(epoch, self.epoch))
            if requested < self.epoch:
                raise EpochFencedError(
                    "拒绝 epoch 回退：session=%s 当前 epoch=%d，请求 epoch=%d"
                    % (self.session_id, self.epoch, requested),
                    own_epoch=requested, disk_epoch=self.epoch,
                    own_device=_as_str(device_id),
                    disk_device=self.device_id,
                )
            self.epoch = requested
        self.device_id = _as_str(device_id)
        self.cursor["device"] = self.device_id
        self.cursor["epoch"] = self.epoch
        return self.advance_cursor(device=self.device_id, epoch=self.epoch)

    def take_over(self, device_id: str) -> dict:
        """跨设备交棒：``epoch + 1``，旧设备回写可据此被拒绝。"""
        self.epoch += 1
        self.cursor["take_over_from"] = self.device_id
        return self.bind_device(device_id, epoch=self.epoch)

    def add_tokens(self, count) -> int:
        self.tokens += max(0, _as_int(count, 0))
        self.updated_at = time.time()
        return self.tokens

    def add_step(self, count: int = 1) -> int:
        self.steps += max(0, _as_int(count, 1))
        self.updated_at = time.time()
        return self.steps

    @property
    def run_seconds(self) -> float:
        if not self.started_at:
            return 0.0
        end = self.finished_at or time.time()
        return max(0.0, end - self.started_at)

    def stats(self) -> dict:
        """TUI 大屏读取的运行统计（纯 JSON 友好）。"""
        done = self.cursor.get("done")
        return {
            "session_id": self.session_id,
            "state": self.state.value,
            "tokens": int(self.tokens),
            "steps": int(self.steps),
            "created_at": round(self.created_at, 3),
            "updated_at": round(self.updated_at, 3),
            "started_at": round(self.started_at, 3),
            "finished_at": round(self.finished_at, 3),
            "run_seconds": round(self.run_seconds, 3),
            "queue_depth": self.tool_queue.qsize(),
            "event_backlog": self.event_queue.qsize(),
            "event_capacity": int(self.event_queue.maxsize),
            "event_dropped": int(self._event_dropped),
            "waiting_approval": self.approval_pending,
            "approval_id": self.pending_approval_id,
            "dag_done": len(done) if isinstance(done, list) else 0,
            "cursor_seq": _as_int(self.cursor.get("seq"), 0),
            "event_seq": int(self.event_seq),
            "device_id": self.device_id,
            "epoch": int(self.epoch),
            "last_error": self.last_error,
        }

    def snapshot(self) -> SessionSnapshot:
        """产出契约层快照；``to_dict()`` 保证纯 JSON。"""
        pending = {}
        if self._pending is not None:
            pending[self._pending.approval_id] = {
                "tool": self._pending.tool,
                "args": _pure_json(self._pending.args, "approval.args"),
                "session_id": self.session_id,
            }
        return SessionSnapshot(
            session_id=self.session_id,
            state=self.state,
            created_at=self.created_at,
            updated_at=self.updated_at,
            device_id=self.device_id,
            epoch=int(self.epoch),
            workspace=self.workspace,
            labels=dict(self.labels),
            event_seq=int(self.event_seq),
            dag=dict(self.dag),
            results=dict(self.results),
            context=dict(self.context),
            cursor=dict(self.cursor),
            pending_approvals=pending,
            error=self.last_error or None,
        )

    def close(self) -> None:
        """标记关闭：放行仍在等待的审批（默认拒绝），此后不再接新任务。"""
        self._closed = True
        w = self._pending
        if w is not None and not w.event.is_set():
            w.approved = False
            w.reason = "closed"
            w.decided_at = time.time()
            w.event.set()

    @property
    def closed(self) -> bool:
        return self._closed

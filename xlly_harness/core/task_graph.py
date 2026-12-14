"""模块 A：纯标准库 DAG 任务编排引擎（依赖 / 并发 / 重试 / 熔断 / 断点续跑）。

【债务登记·2026-11-10 L11】当前 1191 行，距 1200 行硬上限余 9 行。处置二选一：
① 拆 ``task_graph_report.py`` 承载 GraphRunResult 报告口径（已选，下一刀执行）；
② 抬上限并写明理由。本文件已贴近 1200 行硬上限，新增能力优先拆子模块，不要靠删减腾空间。

定位：这是一个**库**，不是内核的第二入口——节点执行函数由调用方注入
（``executor(node, ctx) -> str``），本模块不认识业务、不新增执行路径。
``agent_executor`` 只把节点接回 ``agent.loop.run_agent``（经
``core.dispatch.call_loop`` 注入），工具调用与审批仍在 ``run_agent`` 内部，
不复制、不绕过；默认执行器只留 TODO 指向该接入点。
契约：``NodeSpec / TaskResult / TaskState`` 来自 ``core/types.py``，
``TaskStateEvent`` 来自 ``core/events.py``（契约已落地，不再保留 stub 兜底）。

调度与失败隔离语义
------------------
1. 构图即校验（重复 id / 悬空依赖 / 环）；就绪节点按稳定拓扑序切批并发。
2. **失败隔离**：单点失败只按依赖策略处置下游，无依赖的兄弟分支照常跑完。
3. **重试**：``max_retries`` + 指数退避（``retry_backoff_s`` /
   ``retry_backoff_max_s``）+ ``retry_on`` 白名单；节点 ``meta`` 可覆盖。
4. **熔断**：连续 ``breaker_threshold`` 个节点级最终失败后打开，打开期间
   失败节点不再重试（首次仍执行，故不破坏隔离）；成功即复位，``0`` 关闭。
5. **依赖策略** ``on_upstream_failure``：``skip``（默认）/ ``placeholder`` /
   ``fail``；节点 ``meta`` 可覆盖。
6. **取消传播**：``task.cancel()`` 或 ``cancel_event`` → 在跑节点取消、
   已完成结果保留、PENDING/RUNNING 标 CANCELLED 并落盘；落盘写入
   ``cursor.running`` / ``cursor.inflight_tools``，对接
   ``core/checkpoint_bundle.py`` 的 inflight 口径（不改其口径）。
7. 断点只复用 SUCCESS；同步执行器走 ``to_thread``，线程不可强杀。
8. ``GraphRunResult.node_table()`` 给每节点最终状态、尝试次数、耗时、失败原因
   与被跳过原因；``GraphRunResult.summary()`` 给稳定字段名的汇总（总节点数 /
   成功 / 失败 / 跳过 / 因阻断而跳过 / 取消 / 耗时）。两份产出都是后续重跑与
   教训沉淀的输入，字段名不随展示层改动。
"""
from __future__ import annotations

import asyncio
import heapq
import inspect
import os
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Optional

from ..utils.io import load_json, save_json

__all__ = [
    "NodeSpec", "TaskResult", "TaskState", "TaskStateEvent",
    "TaskGraph", "GraphRunResult",
    "TaskGraphError", "TaskGraphStateError", "DuplicateNodeError",
    "DanglingDependencyError", "CycleError",
    "default_executor", "agent_executor",
    "UPSTREAM_SKIP", "UPSTREAM_PLACEHOLDER", "UPSTREAM_FAIL",
    "UPSTREAM_FAILURE_POLICIES", "DEFAULT_UPSTREAM_FAILURE_POLICY",
    "DEFAULT_BREAKER_THRESHOLD",
]

#: 断点文件 schema；新增字段不升版本（契约向后兼容），改字段语义才升。
_SCHEMA = "xlly.task_graph/1"

# ── 依赖失败策略（下游遇到「上游失败」时的三种语义）────────────────
UPSTREAM_SKIP = "skip"
UPSTREAM_PLACEHOLDER = "placeholder"
UPSTREAM_FAIL = "fail"
UPSTREAM_FAILURE_POLICIES = (UPSTREAM_SKIP, UPSTREAM_PLACEHOLDER, UPSTREAM_FAIL)
#: 默认值必须明确：跳过下游，保留无关分支（失败隔离的最小惊讶默认）。
DEFAULT_UPSTREAM_FAILURE_POLICY = UPSTREAM_SKIP

#: 连续 N 个节点级最终失败后熔断；0 表示关闭。
DEFAULT_BREAKER_THRESHOLD = 3


# ── 契约接入：直接用已落地的 types.py / events.py（不保留长期 stub）──
from .events import TaskStateEvent
from .types import NodeSpec, SessionSnapshot, TaskResult, TaskState


# ── 异常 ──────────────────────────────────────────────────────────

class TaskGraphError(ValueError):
    """非法任务图（构图期就失败，不进入执行）。"""


class TaskGraphStateError(TaskGraphError):
    """断点文件损坏且无法隔离，或落盘失败（绝不静默当成功）。"""


class DuplicateNodeError(TaskGraphError):
    """同一张图里出现重复节点 id。"""


class DanglingDependencyError(TaskGraphError):
    """依赖指向了图中不存在的节点。"""


class CycleError(TaskGraphError):
    """依赖成环；异常信息带完整环路。"""


# ── 状态比较（兼容契约枚举 / 字符串两种写法）─────────────────────

_BLOCKING_STATES = None  # 延迟到 TaskState 解析后构造


def _state_name(state) -> str:
    return str(getattr(state, "value", state))


def _is_state(state, target) -> bool:
    return _state_name(state).upper() == _state_name(target).upper()


def _coerce_state(value):
    """把 JSON 里的状态还原成 TaskState；值或成员名都接受。"""
    try:
        return TaskState(value)
    except (ValueError, KeyError):
        pass
    try:
        return TaskState[str(value).upper()]
    except (ValueError, KeyError):
        raise TaskGraphStateError("断点里的 state 非法：%r" % (value,))


def _blocking_states() -> tuple:
    global _BLOCKING_STATES
    if _BLOCKING_STATES is None:
        _BLOCKING_STATES = (TaskState.FAILED, TaskState.SKIPPED,
                            TaskState.CANCELLED)
    return _BLOCKING_STATES


def _is_terminal_state(state) -> bool:
    """终态 = 成功 或 任一阻塞态；PENDING/RUNNING 不算。"""
    return _is_state(state, TaskState.SUCCESS) or any(
        _is_state(state, b) for b in _blocking_states())


def _tr(key: str, fallback: str, **kw) -> str:
    """i18n 取词；本轮 i18n 数据文件冻结，缺 key 时用英文兜底。

    ``i18n.t`` 缺 key 返回 key 本身，这里据此判断并退回 ``fallback``，
    新 key 统一登记在 ``2026-11-09/dag-isolation/outputs/I18N-KEYS.md``。
    """
    try:
        from ..i18n import t as _t
        text = _t(key, **kw)
        if text != key:
            return text
    except Exception:                                        # noqa: BLE001
        pass
    try:
        return fallback.format(**kw)
    except (KeyError, IndexError, ValueError):
        return fallback


def _normalize_policy(value, where: str) -> str:
    """校验依赖失败策略；非法值显式报错，不静默回退。"""
    policy = str(value if value is not None
                 else DEFAULT_UPSTREAM_FAILURE_POLICY).strip().lower()
    if policy not in UPSTREAM_FAILURE_POLICIES:
        raise ValueError(
            "%s 非法：%r（可选 %s）"
            % (where, value, ", ".join(UPSTREAM_FAILURE_POLICIES)))
    return policy


def _normalize_retry_on(value):
    """把 ``retry_on`` 归一成 ``(异常类/类名, ...)``；``None`` 表示全部可重试。"""
    if value is None:
        return None
    if isinstance(value, (str, type)):
        value = (value,)
    try:
        items = tuple(value)
    except TypeError:
        raise ValueError("retry_on 必须是异常类/类名或其可迭代集合：%r" % (value,))
    for item in items:
        if isinstance(item, str):
            if not item:
                raise ValueError("retry_on 不允许空字符串")
        elif isinstance(item, type):
            if not issubclass(item, BaseException):
                raise ValueError("retry_on 里的类不是异常：%r" % (item,))
        else:
            raise ValueError("retry_on 只接受异常类或类名：%r" % (item,))
    return items or None


def _retryable(exc, retry_on) -> bool:
    """按白名单判定异常是否可重试；``None`` 表示全部可重试。"""
    if not retry_on:
        return True
    for item in retry_on:
        if isinstance(item, str):
            if item in {c.__name__ for c in type(exc).__mro__}:
                return True
        elif isinstance(exc, item):
            return True
    return False


def _nonneg_float(value, where: str) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        raise ValueError("%s 必须是数值：%r" % (where, value))
    if out < 0:
        raise ValueError("%s 不能为负：%r" % (where, value))
    return out


def _backoff_delay(base: float, cap: float, attempt: int) -> float:
    """第 ``attempt`` 次失败后的退避秒数（指数，封顶）；``base<=0`` 不等。"""
    if base <= 0:
        return 0.0
    return min(cap, base * (2 ** max(0, int(attempt) - 1)))


class _Breaker:
    """连续节点级最终失败的熔断器（单事件循环内使用，无需加锁）。"""

    def __init__(self, threshold: int):
        self.threshold = max(0, int(threshold or 0))
        self.consecutive = 0
        self.trips = 0
        self.opened = False

    def is_open(self) -> bool:
        return self.threshold > 0 and self.opened

    def record_success(self) -> None:
        self.consecutive = 0
        self.opened = False

    def record_failure(self) -> None:
        self.consecutive += 1
        if self.threshold > 0 and self.consecutive >= self.threshold:
            if not self.opened:
                self.trips += 1
            self.opened = True

    def snapshot(self) -> dict:
        return {"threshold": self.threshold, "consecutive": self.consecutive,
                "trips": self.trips, "opened": self.is_open()}


# ── 结果汇总 ──────────────────────────────────────────────────────

@dataclass
class GraphRunResult:
    """一次图执行的产出：结果列表 + 计数 + 总耗时。"""

    results: list = field(default_factory=list)
    duration_s: float = 0.0
    succeeded: int = 0
    failed: int = 0
    skipped: int = 0
    #: 「因阻断而跳过」子集：本次运行中由上游失败/取消阻断产生的 SKIPPED。
    #: 与 ``skipped`` 是两个统计口径（后者还含重试预算耗尽等其它跳过原因），
    #: 不允许相互替代。
    skipped_by_block: int = 0
    cancelled: int = 0
    # [2026-11-09 新增·自主动作硬护栏] 因上限停止时给出可读停因（空串=跑完）。
    stopped_reason: str = ""
    retry_budget_exhausted: bool = False
    # [2026-11-09 新增·失败隔离/熔断/取消传播] 熔断与未决态观测。
    breaker_trips: int = 0
    breaker_opened: bool = False
    upstream_policy: str = ""
    pending: int = 0
    running: int = 0

    @property
    def ok(self) -> bool:
        """没有任何失败/取消才算成功（SKIPPED 是失败的下游，不算独立失败）。"""
        return self.failed == 0 and self.cancelled == 0

    @property
    def total(self) -> int:
        """总节点数（= 本次报告里的结果条数）。"""
        return len(self.results)

    def summary(self) -> dict:
        """稳定字段名的汇总：重跑与教训沉淀只认这几个键。

        与 ``state_counts()`` 并存不替代：后者按六态逐一计数，键名面向排障；
        本方法面向「总节点数 / 成功 / 失败 / 跳过 / 因阻断而跳过」的统计口径，
        两者数值必须能被同一批结果解释。
        """
        return {
            "total_nodes": self.total,
            "succeeded": self.succeeded,
            "failed": self.failed,
            "skipped": self.skipped,
            "skipped_by_block": self.skipped_by_block,
            "cancelled": self.cancelled,
            "pending": self.pending,
            "running": self.running,
            "duration_s": self.duration_s,
            "ok": self.ok,
            "stopped_reason": self.stopped_reason,
        }

    def by_id(self) -> dict:
        return {getattr(r, "task_id", ""): r for r in self.results}

    @staticmethod
    def _public_state(state) -> str:
        """契约 SUCCESS -> 对外可读的 ``ok``；其余保持小写状态名。"""
        name = _state_name(state).lower()
        return "ok" if name == "success" else name

    def state_counts(self) -> dict:
        """六态计数；PENDING/RUNNING 正常收尾时为 0，保留以便排障。"""
        counts = {"pending": 0, "running": 0, "ok": 0,
                  "failed": 0, "skipped": 0, "cancelled": 0}
        for row in self.results:
            name = self._public_state(getattr(row, "state", ""))
            counts[name] = counts.get(name, 0) + 1
        return counts

    def node_table(self) -> list:
        """每节点最终状态 + 尝试次数 + 耗时（秒）+ 原因，按结果顺序返回纯 dict。

        ``failure_reason`` / ``skip_reason`` 是按终态分流的显式字段（只在该终态
        下非空），``error`` 保留原始文本以兼容既有读法；三者不互相冒充。
        """
        table = []
        for row in self.results:
            started = float(getattr(row, "started_at", 0.0) or 0.0)
            ended = float(getattr(row, "ended_at", 0.0) or 0.0)
            state = self._public_state(getattr(row, "state", ""))
            error = getattr(row, "error", None)
            table.append({
                "task_id": str(getattr(row, "task_id", "") or ""),
                "state": state,
                "attempts": int(getattr(row, "attempts", 0) or 0),
                "duration_s": round(max(0.0, ended - started), 6),
                "error": error,
                "failure_reason": error if state == "failed" else None,
                "skip_reason": error if state == "skipped" else None})
        return table


# ── 执行器 ────────────────────────────────────────────────────────

def default_executor(node, ctx) -> str:
    """默认执行器只占位；由调用方 ``run(executor=...)`` 注入，不复制业务。

    TODO(接入点)：生产用 ``agent_executor``（走 ``run_agent``，审批在核心里）
    或 ``core.dispatch`` 的既有派发面；禁止新增旁路入口。
    """
    raise NotImplementedError(
        "task_graph 未接业务执行器；请 run(executor=...) 注入。"
        "TODO: 接入 run_agent（唯一入口）或 core.dispatch 既有派发面。")


def agent_executor(node, ctx) -> str:
    """把节点接回现有内核：工具调用与审批由 ``run_agent`` 承接。

    ``ctx["loop_runner"]`` 可注入替身；缺省才延迟 import ``run_agent``，
    避免 core 顶层反向依赖 agent，也不产生第二条执行入口。
    """
    from .dispatch import call_loop                    # 本地 import：避免循环
    ctx = dict(ctx or {})
    runner = ctx.get("loop_runner")
    if runner is None:
        from ..agent.loop import run_agent             # 函数内 import：core 不常驻依赖 agent
        runner = run_agent
    return call_loop(runner, str(getattr(node, "prompt", "") or ""), ctx)


async def _call_executor(executor, node, ctx):
    """同步执行器进线程池（真并发），异步执行器直接 await。"""
    if inspect.iscoroutinefunction(executor):
        out = executor(node, ctx)
    else:
        out = await asyncio.to_thread(executor, node, ctx)
    if inspect.isawaitable(out):
        out = await out
    return out


async def _invoke(executor, node, ctx, timeout_s):
    if timeout_s is None:
        return await _call_executor(executor, node, ctx)
    return await asyncio.wait_for(
        _call_executor(executor, node, ctx), timeout=float(timeout_s))


# [2026-11-09 新增·自主动作硬护栏] 全图节点重试总次数默认阀。
# 单节点 max_retries 只管自己；没有全图总额时，N 个节点各重试 M 次就是 N×M
# 次额外工具/模型调用。默认 20 足够覆盖正常抖动，又不会让一张大图无限重试。
DEFAULT_MAX_TOTAL_RETRIES = 20


def _error_text(exc, timeout_s, attempts) -> str:
    if isinstance(exc, asyncio.TimeoutError) and timeout_s is not None:
        return "timeout after %ss (attempt %d)" % (timeout_s, attempts)
    return "%s: %s" % (type(exc).__name__, exc)


# ── 任务图 ────────────────────────────────────────────────────────

class TaskGraph:
    """带依赖的子任务图；构造即校验，执行走 ``await graph.run(...)``。"""

    def __init__(self, nodes: Iterable[Any]):
        self._nodes: dict = {}
        self._order: list = []
        for node in nodes or ():
            nid = getattr(node, "id", None)
            if not isinstance(nid, str) or not nid:
                raise TaskGraphError("节点 id 必须是非空字符串，收到 %r" % (nid,))
            if nid in self._nodes:
                raise DuplicateNodeError("节点 id 重复：%s" % nid)
            self._nodes[nid] = node
            self._order.append(nid)
        self.last_result: Optional[GraphRunResult] = None
        self.validate()                     # 悬空依赖要在下面建边之前就报错
        self._children = {nid: [] for nid in self._order}
        for nid in self._order:
            for dep in self._deps(nid):
                self._children[dep].append(nid)

    # 视图 --------------------------------------------------------

    def node(self, node_id: str):
        return self._nodes[node_id]

    @property
    def node_ids(self) -> list:
        return list(self._order)

    def __len__(self) -> int:
        return len(self._order)

    # 校验 --------------------------------------------------------

    def _deps(self, node_id: str) -> tuple:
        return tuple(getattr(self._nodes[node_id], "deps", ()) or ())

    def validate(self) -> None:
        """悬空依赖 + 环检测；非法图抛 TaskGraphError 子类。"""
        for nid in self._order:
            for dep in self._deps(nid):
                if dep not in self._nodes:
                    raise DanglingDependencyError(
                        "节点 %s 依赖了不存在的节点：%s" % (nid, dep))
        cycle = self._find_cycle()
        if cycle:
            raise CycleError("依赖成环：%s" % " -> ".join(cycle))

    def _find_cycle(self):
        """DFS 找一条具体环路，用于人类可读的报错。"""
        white, gray, black = 0, 1, 2
        color = {nid: white for nid in self._order}
        stack: list = []

        def visit(nid):
            color[nid] = gray
            stack.append(nid)
            for dep in self._deps(nid):
                if color[dep] == gray:
                    return stack[stack.index(dep):] + [dep]
                if color[dep] == white:
                    found = visit(dep)
                    if found:
                        return found
            stack.pop()
            color[nid] = black
            return None

        for nid in self._order:
            if color[nid] == white:
                found = visit(nid)
                if found:
                    return found
        return None

    def topological_order(self) -> list:
        """稳定拓扑序（同层按构造顺序）；图上无环由 validate 保证。"""
        indeg = {nid: len(self._deps(nid)) for nid in self._order}
        index = {nid: i for i, nid in enumerate(self._order)}
        heap = [index[nid] for nid in self._order if indeg[nid] == 0]
        heapq.heapify(heap)
        out = []
        while heap:
            nid = self._order[heapq.heappop(heap)]
            out.append(nid)
            for child in self._children[nid]:
                indeg[child] -= 1
                if indeg[child] == 0:
                    heapq.heappush(heap, index[child])
        return out

    # 执行 --------------------------------------------------------

    async def run(self, executor: Optional[Callable] = None, *,
                  max_concurrency: int = 4,
                  resume_from: Optional[Iterable] = None,
                  session_id: str = "", parent_id: str = "",
                  on_event: Optional[Callable] = None,
                  ctx: Optional[dict] = None,
                  state_path: Optional[str] = None,
                  max_total_retries: Optional[int] = None,
                  retry_backoff_s: float = 0.0,
                  retry_backoff_max_s: float = 30.0,
                  retry_on=None,
                  cancel_event: Optional[asyncio.Event] = None,
                  on_upstream_failure: str = DEFAULT_UPSTREAM_FAILURE_POLICY,
                  breaker_threshold: Optional[int] = None) -> GraphRunResult:
        """并发执行整张图；单点失败不拖垮无关分支，支持取消与续跑。

        ``state_path`` 断点只复用 SUCCESS；``max_total_retries`` 触顶停重试并
        跳过剩余节点。``task.cancel()`` / ``cancel_event`` 保留已完成结果并落盘
        inflight 标记（前者重抛取消，后者正常返回）。``retry_on`` /
        ``retry_backoff_*`` / ``on_upstream_failure`` 可被节点 ``meta`` 覆盖；
        ``breaker_threshold=0`` 关闭熔断。
        """
        rt = self._prepare_run(
            executor, max_concurrency, resume_from, session_id, parent_id,
            on_event, ctx, state_path, max_total_retries, retry_backoff_s,
            retry_backoff_max_s, retry_on, on_upstream_failure,
            breaker_threshold)
        record = self._make_recorder(rt)
        try:
            aborted, stop_reason = await self._drive_run(rt, record, cancel_event)
        except asyncio.CancelledError:
            self._persist_paused(rt)
            raise
        if aborted:
            self._persist_paused(rt)
            return self.last_result
        self.last_result = self._summary(
            rt["results"], rt["wall"], stop_reason, rt["breaker"],
            rt["policy_default"], rt["blocked"])
        if stop_reason:
            self._record_stop(rt, stop_reason)
        self._persist(rt["path"], rt["sid"], rt["results"], rt["created_at"],
                      self.last_result.duration_s,
                      "done" if self.last_result.ok else "failed",
                      inflight=[], breaker=rt["breaker"],
                      policy=rt["policy_default"])
        return self.last_result

    def _prepare_run(self, executor, max_concurrency, resume_from, session_id,
                     parent_id, on_event, ctx, state_path, max_total_retries,
                     retry_backoff_s, retry_backoff_max_s, retry_on,
                     on_upstream_failure, breaker_threshold) -> dict:
        limit = int(max_concurrency)
        if limit < 1:
            raise ValueError("max_concurrency 必须 >= 1，收到 %r" % (max_concurrency,))
        wall = time.time()
        budget = self._retry_budget(max_total_retries)
        policy_default = _normalize_policy(on_upstream_failure,
                                           "on_upstream_failure")
        retry_cfg = self._retry_configs(
            _nonneg_float(retry_backoff_s, "retry_backoff_s"),
            _nonneg_float(retry_backoff_max_s, "retry_backoff_max_s"),
            _normalize_retry_on(retry_on))
        path, prior, file_sid, created_at = self._prepare_state(resume_from, state_path)
        sid = session_id or file_sid
        states, results, outputs = self._initial_state(prior)
        base_ctx = dict(ctx or {})
        base_ctx.update({"session_id": sid, "graph": self, "results": results,
                         "outputs": outputs, "upstream_policy": policy_default})
        return {
            "fn": executor if executor is not None else default_executor,
            "limit": limit, "wall": wall, "budget": budget,
            "retry_box": {"left": budget, "limit": budget, "exhausted": False},
            "policy_default": policy_default,
            "policies": self._policies(policy_default),
            "retry_cfg": retry_cfg,
            "breaker": _Breaker(self._breaker_threshold(breaker_threshold)),
            "path": path, "sid": sid, "parent_id": parent_id,
            "on_event": on_event, "states": states, "results": results,
            "outputs": outputs, "seq": [0], "base_ctx": base_ctx,
            "running_since": {}, "created_at": created_at or wall,
            # 本次运行中「因上游阻断而跳过」的节点集合（报告口径，不落盘）。
            "blocked": set(),
        }

    def _make_recorder(self, rt) -> Callable:
        states, results, outputs = rt["states"], rt["results"], rt["outputs"]
        seq, sid, parent_id = rt["seq"], rt["sid"], rt["parent_id"]
        on_event = rt["on_event"]

        def record(nid, res):
            """节点级完成即记账：批内已完成结果在取消时不会丢。"""
            states[nid] = res.state
            results[nid] = res
            if _is_state(res.state, TaskState.SUCCESS):
                outputs[nid] = str(getattr(res, "output", "") or "")
            self._emit(on_event, seq, sid, nid, parent_id, res.state,
                       attempts=getattr(res, "attempts", 0),
                       error=getattr(res, "error", None))
        return record

    async def _drive_run(self, rt, record, cancel_event):
        states, results, outputs = rt["states"], rt["results"], rt["outputs"]
        policies, retry_box, breaker = (rt["policies"], rt["retry_box"],
                                        rt["breaker"])
        retry_cfg, running_since, seq = (rt["retry_cfg"], rt["running_since"],
                                         rt["seq"])
        sid, parent_id = rt["sid"], rt["parent_id"]
        on_event, limit = rt["on_event"], rt["limit"]
        aborted = bool(cancel_event is not None and cancel_event.is_set())
        stop_reason = ""
        while not aborted:
            self._settle_dependents(states, results, seq, sid, parent_id,
                                    on_event, policies, rt["blocked"])
            ready = self._ready(states, policies)
            if not ready:
                break
            batch = ready[:limit]
            now = time.time()
            for nid in batch:
                states[nid] = TaskState.RUNNING
                running_since[nid] = now
                self._emit(on_event, seq, sid, nid, parent_id, TaskState.RUNNING)
            batch_ctx = {nid: self._node_context(
                nid, rt["base_ctx"], states, outputs, policies) for nid in batch}
            _, aborted = await self._run_batch(
                batch, rt["fn"], batch_ctx, retry_box, breaker, retry_cfg,
                cancel_event, record)
            for nid in batch:
                running_since.pop(nid, None)
            if aborted:
                break
            if retry_box["exhausted"]:
                stop_reason = self._retry_budget_text(rt["budget"])
                self._skip_after_budget(states, results, seq, sid, parent_id,
                                        on_event, stop_reason)
                break
            self._persist(rt["path"], sid, results, rt["created_at"],
                          time.time() - rt["wall"], "running", inflight=[],
                          breaker=breaker, policy=rt["policy_default"])
        return aborted, stop_reason

    def _persist_paused(self, rt) -> None:
        inflight = self._mark_cancelled(
            rt["states"], rt["results"], rt["seq"], rt["sid"], rt["parent_id"],
            rt["on_event"], rt["running_since"])
        self.last_result = self._summary(rt["results"], rt["wall"], "",
                                         rt["breaker"], rt["policy_default"],
                                         rt["blocked"])
        try:
            self._persist(rt["path"], rt["sid"], rt["results"], rt["created_at"],
                          self.last_result.duration_s, "paused",
                          inflight=inflight, breaker=rt["breaker"],
                          policy=rt["policy_default"])
        except TaskGraphStateError as exc:
            # 取消路径不能盖掉 CancelledError；失败只记日志，下次续跑可见。
            try:
                from ..quiet import note as _qnote
                _qnote(exc, "core/task_graph.py:cancel_persist")
            except Exception:                                # noqa: BLE001
                pass

    def _record_stop(self, rt, stop_reason) -> None:
        """可检索停止记录：哪个会话、哪条限、当时读数。"""
        try:
            from ..autonomy_stop import record as _stop_record
            _stop_record(
                "dag", "dag_retry", stop_reason,
                readings={"limit": rt["budget"],
                          "used": rt["budget"] - rt["retry_box"]["left"],
                          "nodes": len(self._order),
                          "failed": self.last_result.failed,
                          "skipped": self.last_result.skipped},
                session=rt["sid"])
        except Exception as exc:                             # noqa: BLE001
            try:
                from ..quiet import note as _qnote
                _qnote(exc, "core/task_graph.py:retry_budget_record")
            except Exception:                                # noqa: BLE001
                pass

    # 节点配置 ----------------------------------------------------

    def _policies(self, default: str) -> dict:
        """每节点的依赖失败策略（``meta`` 覆盖图级默认）。"""
        out = {}
        for nid in self._order:
            meta = getattr(self._nodes[nid], "meta", {}) or {}
            raw = meta.get("on_upstream_failure") if isinstance(meta, dict) else None
            out[nid] = _normalize_policy(
                default if raw is None else raw,
                "节点 %s 的 on_upstream_failure" % nid)
        return out

    def _retry_configs(self, base: float, cap: float, default_on) -> dict:
        """每节点的退避与可重试白名单（``meta`` 覆盖图级默认）。"""
        out = {}
        for nid in self._order:
            meta = getattr(self._nodes[nid], "meta", {}) or {}
            meta = meta if isinstance(meta, dict) else {}
            out[nid] = {
                "backoff_s": _nonneg_float(meta.get("retry_backoff_s", base),
                                           "节点 %s 的 retry_backoff_s" % nid),
                "backoff_max_s": _nonneg_float(
                    meta.get("retry_backoff_max_s", cap),
                    "节点 %s 的 retry_backoff_max_s" % nid),
                "retry_on": (_normalize_retry_on(meta["retry_on"])
                             if "retry_on" in meta else default_on)}
        return out

    @staticmethod
    def _breaker_threshold(explicit) -> int:
        """熔断阈值：显式参数 > config > 内置默认；显式 0 表示关闭。"""
        if explicit is not None:
            try:
                return max(0, int(explicit))
            except (TypeError, ValueError):
                raise ValueError("breaker_threshold 必须是整数：%r" % (explicit,))
        try:
            from .. import config
            if hasattr(config, "DAG_BREAKER_THRESHOLD"):
                return max(0, int(getattr(config, "DAG_BREAKER_THRESHOLD") or 0))
        except Exception:                                        # noqa: BLE001
            pass
        return DEFAULT_BREAKER_THRESHOLD

    # 执行 --------------------------------------------------------

    async def _run_batch(self, batch, executor, batch_ctx, retry_box, breaker,
                         retry_cfg, cancel_event, record):
        """跑批；返回 ``(结果映射, 是否因 cancel_event 中止)``。
        取消清理：所有子任务都 await 到终态，避免孤儿协程。
        """
        tasks = [asyncio.create_task(
            self._run_node(nid, executor, batch_ctx[nid], retry_box, breaker,
                           retry_cfg[nid], record))
            for nid in batch]
        if not tasks:
            return {}, False
        if cancel_event is None:
            try:
                done = await asyncio.gather(*tasks)
            except asyncio.CancelledError:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                raise
            return dict(zip(batch, done)), False
        abort_task = asyncio.create_task(cancel_event.wait())
        gather_task = asyncio.gather(*tasks)
        try:
            try:
                await asyncio.wait({gather_task, abort_task},
                                   return_when=asyncio.FIRST_COMPLETED)
            except asyncio.CancelledError:
                for task in tasks:
                    task.cancel()
                gather_task.cancel()
                await asyncio.gather(gather_task, *tasks,
                                     return_exceptions=True)
                raise
            if abort_task.done() and not abort_task.cancelled():
                gather_task.cancel()
                await asyncio.gather(gather_task, *tasks,
                                     return_exceptions=True)
                return {}, True
            return dict(zip(batch, gather_task.result())), False
        finally:
            if not abort_task.done():
                abort_task.cancel()
            # 这里**不能**再 except CancelledError：``gather(..., return_exceptions=True)``
            # 把子任务取消当成结果返回，唯一会让它抛 CancelledError 的情形正是
            # 「本任务在清理等待里被取消」——那必须上抛。旧写法一吞，run() 既不
            # 重抛也不落 paused，调用方把「被取消」读成「跑完了」。
            await asyncio.gather(abort_task, return_exceptions=True)

    # 断点 --------------------------------------------------------

    def _prepare_state(self, resume_from, state_path):
        """归一续跑来源：结果集 / 断点路径 / 断点文件自动读取。"""
        path = os.fspath(state_path) if state_path else None
        if isinstance(resume_from, (str, os.PathLike)):
            path = path or os.fspath(resume_from)
            prior, sid, created = _load_state(path)
            return path, prior, sid, created
        if resume_from is not None:
            return path, _normalize_resume(resume_from), "", 0.0
        if path:
            prior, sid, created = _load_state(path)
            return path, prior, sid, created
        return path, {}, "", 0.0

    def _initial_state(self, prior):
        """建初态：续跑只复用 SUCCESS，其余重跑。"""
        states, results, outputs = {}, {}, {}
        for nid in self._order:
            old = prior.get(nid)
            if old is not None and _is_state(old.state, TaskState.SUCCESS):
                states[nid] = TaskState.SUCCESS
                results[nid] = old
                outputs[nid] = str(getattr(old, "output", "") or "")
            else:
                states[nid] = TaskState.PENDING
        return states, results, outputs

    def _snapshot(self, session_id, results, created_at, duration_s,
                  session_state, inflight=None, breaker=None, policy=""):
        dag = {}
        for nid in self._order:
            node = self._nodes[nid]
            timeout_s = getattr(node, "timeout_s", None)
            dag[nid] = {
                "prompt": str(getattr(node, "prompt", "") or ""),
                "deps": list(self._deps(nid)),
                "max_retries": int(getattr(node, "max_retries", 0) or 0),
                "timeout_s": None if timeout_s is None else float(timeout_s),
                "meta": dict(getattr(node, "meta", {}) or {})}
        rows = {nid: _result_row(r) for nid, r in results.items()}
        inflight = list(inflight or ())
        # 与 core/checkpoint_bundle.py 的 inflight 语义对接：
        # 它优先读 cursor.inflight_tools，并保留 cursor.running 兼容旧读法。
        inflight_tools = {}
        for nid in inflight:
            row = results.get(nid)
            started = float(getattr(row, "started_at", 0.0) or time.time())
            inflight_tools[nid] = {
                "task_id": nid, "tool": "dag_node",
                "effect": "side_effect_unknown", "args_digest": "",
                "started_at": round(started, 3)}
        base = {
            "session_id": str(session_id or ""),
            "state": session_state,
            "created_at": float(created_at or time.time()),
            "updated_at": time.time(),
            "dag": dag,
            # SessionSnapshot 顶层 results：让 checkpoint_bundle 的摘要口径
            # 也能看到已完成节点（cursor.results 仍是续跑唯一来源）。
            "results": rows,
            "context": {"schema": _SCHEMA, "duration_s": round(duration_s, 6),
                        "upstream_policy": str(policy or ""),
                        "breaker": breaker.snapshot() if breaker else {}},
            "cursor": {"results": rows, "running": inflight,
                       "inflight_tools": inflight_tools},
        }
        return SessionSnapshot(**base).to_dict()

    def _persist(self, path, session_id, results, created_at, duration_s,
                 session_state, inflight=None, breaker=None, policy="") -> None:
        if not path:
            return
        payload = self._snapshot(session_id, results, created_at, duration_s,
                                 session_state, inflight, breaker, policy)
        ok, why = save_json(path, payload)
        if not ok:
            raise TaskGraphStateError("断点落盘失败：%s" % why)

    # 调度 --------------------------------------------------------

    def _ready(self, states, policies) -> list:
        """就绪节点：依赖全部终态；有阻塞上游时仅 placeholder 策略可跑。"""
        out = []
        for nid in self._order:
            if not _is_state(states[nid], TaskState.PENDING):
                continue
            deps = self._deps(nid)
            if not all(_is_terminal_state(states[d]) for d in deps):
                continue
            bad = [d for d in deps
                   if any(_is_state(states[d], b) for b in _blocking_states())]
            if bad and policies.get(nid) != UPSTREAM_PLACEHOLDER:
                continue
            out.append(nid)
        return out

    def _settle_dependents(self, states, results, seq, session_id, parent_id,
                           on_event, policies, blocked=None) -> int:
        """按依赖失败策略处置下游：``skip``→SKIPPED（默认）、``fail``→FAILED
        并沿链级联、``placeholder``→保留 PENDING 等下批带占位执行。
        依赖未全部终态时先不动，避免误判「另一条上游还在跑」。

        ``blocked`` 收集「因上游阻断而跳过」的节点，供报告区分跳过原因。
        """
        count = 0
        for nid in self.topological_order():
            if not _is_state(states[nid], TaskState.PENDING):
                continue
            deps = self._deps(nid)
            if not all(_is_terminal_state(states[d]) for d in deps):
                continue
            bad = [d for d in deps
                   if any(_is_state(states[d], b) for b in _blocking_states())]
            if not bad:
                continue
            policy = policies.get(nid, DEFAULT_UPSTREAM_FAILURE_POLICY)
            if policy == UPSTREAM_PLACEHOLDER:
                continue
            now = time.time()
            if policy == UPSTREAM_FAIL:
                state = TaskState.FAILED
                reason = _tr("dag.upstream.failed",
                             "upstream failed: {deps}", deps=",".join(bad))
            else:
                state = TaskState.SKIPPED
                reason = _tr("dag.upstream.skipped",
                             "blocked by upstream: {deps}", deps=",".join(bad))
                if blocked is not None:
                    blocked.add(nid)
            states[nid] = state
            results[nid] = _make_result(nid, state, "", reason, 0, now, now)
            self._emit(on_event, seq, session_id, nid, parent_id,
                       state, error=reason)
            count += 1
        return count

    def _placeholder_text(self, nid, bad, policy) -> str:
        """placeholder 模式下注入下游的占位结果（节点 meta 可定制）。"""
        meta = getattr(self._nodes[nid], "meta", {}) or {}
        if isinstance(meta, dict) and meta.get("placeholder") is not None:
            return str(meta.get("placeholder"))
        return _tr("dag.upstream.placeholder",
                   "[upstream_failed:{deps}]", deps=",".join(bad))

    def _node_context(self, nid, base_ctx, states, outputs, policies) -> dict:
        """构造单节点上下文：真实上游输出 + 失败上游占位 + 失败清单。"""
        ctx = dict(base_ctx)
        ctx["node_id"] = nid
        policy = policies.get(nid, DEFAULT_UPSTREAM_FAILURE_POLICY)
        dep_outputs = {}
        failed = []
        for dep in self._deps(nid):
            if _is_state(states[dep], TaskState.SUCCESS):
                dep_outputs[dep] = outputs.get(dep, "")
            elif any(_is_state(states[dep], b) for b in _blocking_states()):
                failed.append(dep)
                dep_outputs[dep] = self._placeholder_text(nid, [dep], policy)
            else:
                dep_outputs[dep] = ""
        ctx["dep_outputs"] = dep_outputs
        ctx["upstream_failed"] = failed
        return ctx

    @staticmethod
    def _retry_budget(explicit) -> int:
        """解析全图重试总次数：显式参数 > config > 内置默认。"""
        if explicit is not None:
            try:
                return max(0, int(explicit))
            except (TypeError, ValueError):
                return 0
        try:
            from .. import config
            _v = int(getattr(config, "DAG_MAX_TOTAL_RETRIES", 0) or 0)
        except Exception:                                        # noqa: BLE001
            _v = 0
        return _v if _v > 0 else DEFAULT_MAX_TOTAL_RETRIES

    @staticmethod
    def _retry_budget_text(budget) -> str:
        """全图重试触顶的**用户可见**停因（i18n；拿不到就退回英文）。"""
        return _tr("dag.gate.retry_budget",
                   "DAG total retry limit {limit} reached",
                   limit=int(budget or 0))

    def _skip_after_budget(self, states, results, seq, session_id, parent_id,
                           on_event, reason) -> int:
        """重试预算触顶：剩余 PENDING 全部标 SKIPPED（不再给执行机会）。"""
        now = time.time()
        count = 0
        for nid in self._order:
            if not _is_state(states[nid], TaskState.PENDING):
                continue
            states[nid] = TaskState.SKIPPED
            results[nid] = _make_result(nid, TaskState.SKIPPED, "", reason,
                                        0, now, now)
            self._emit(on_event, seq, session_id, nid, parent_id,
                       TaskState.SKIPPED, error=reason)
            count += 1
        return count

    async def _run_node(self, nid, executor, node_ctx, retry_box, breaker,
                        retry_cfg, record):
        """单节点执行：重试/退避/白名单/熔断/超时；除取消外不向调度器抛异常。
        完成即 ``record`` 记账：批内其他节点后被打断也不丢已完成结果。
        """
        node = self._nodes[nid]
        retries = max(0, int(getattr(node, "max_retries", 0) or 0))
        timeout_s = getattr(node, "timeout_s", None)
        backoff = retry_cfg["backoff_s"]
        backoff_max = retry_cfg["backoff_max_s"]
        retry_on = retry_cfg["retry_on"]
        started = time.time()
        attempts = 0
        last_error = None
        while attempts <= retries:
            attempts += 1
            try:
                out = await _invoke(executor, node, node_ctx, timeout_s)
            except asyncio.CancelledError:
                raise
            except Exception as exc:                     # noqa: BLE001
                last_error = _error_text(exc, timeout_s, attempts)
                if attempts > retries:
                    break
                if not _retryable(exc, retry_on):
                    last_error += " | " + _tr("dag.retry.non_retryable",
                                              "non-retryable error: {error}",
                                              error=type(exc).__name__)
                    break
                if breaker is not None and breaker.is_open():
                    last_error += " | " + _tr(
                        "dag.breaker.open", "retry suppressed: circuit open "
                        "after {count} consecutive failed nodes",
                        count=breaker.consecutive)
                    break
                # [2026-11-09 新增·硬闸] 重试前向全图预算领额度；用尽即停整图。
                if retry_box is not None:
                    if retry_box.get("left", 0) <= 0:
                        retry_box["exhausted"] = True
                        last_error += " | " + self._retry_budget_text(
                            retry_box.get("limit") or 0)
                        break
                    retry_box["left"] -= 1
                delay = _backoff_delay(backoff, backoff_max, attempts)
                if delay > 0:
                    await asyncio.sleep(delay)           # 可被取消，不吞异常
                continue
            res = _make_result(nid, TaskState.SUCCESS,
                               "" if out is None else str(out), None,
                               attempts, started, time.time())
            if breaker is not None:
                breaker.record_success()
            record(nid, res)
            return res
        res = _make_result(nid, TaskState.FAILED, "", last_error, attempts,
                           started, time.time())
        if breaker is not None:
            breaker.record_failure()
        record(nid, res)
        return res

    def _mark_cancelled(self, states, results, seq, session_id, parent_id,
                        on_event, running_since=None) -> list:
        """标 CANCELLED 并返回**在途节点**清单供 inflight 落盘。"""
        now = time.time()
        reason = _tr("dag.cancel.reason", "run cancelled")
        inflight = []
        for nid in self._order:
            state = states[nid]
            if _is_state(state, TaskState.RUNNING):
                inflight.append(nid)
            if _is_terminal_state(state):
                continue
            started = float((running_since or {}).get(nid, now) or now)
            states[nid] = TaskState.CANCELLED
            results[nid] = _make_result(nid, TaskState.CANCELLED, "", reason,
                                        0, started, now)
            self._emit(on_event, seq, session_id, nid, parent_id,
                       TaskState.CANCELLED, error=reason)
        return inflight

    def _summary(self, results, wall, stopped_reason="", breaker=None,
                 policy="", blocked=None) -> GraphRunResult:
        ordered = [results[nid] for nid in self._order if nid in results]

        def count(target):
            return sum(1 for r in ordered
                       if _is_state(getattr(r, "state", None), target))

        # 只统计「本次确实因阻断而跳过」的节点；预算耗尽等其它跳过不计入。
        blocked_skipped = sum(
            1 for nid in (blocked or ())
            if nid in results and _is_state(
                getattr(results[nid], "state", None), TaskState.SKIPPED))
        result = GraphRunResult(
            results=ordered,
            duration_s=round(time.time() - wall, 6),
            succeeded=count(TaskState.SUCCESS),
            failed=count(TaskState.FAILED), skipped=count(TaskState.SKIPPED),
            skipped_by_block=blocked_skipped,
            cancelled=count(TaskState.CANCELLED),
            # [2026-11-09 新增·自主动作硬护栏] 停因可追溯到具体上限。
            stopped_reason=str(stopped_reason or ""),
            retry_budget_exhausted=bool(stopped_reason),
            breaker_trips=int(getattr(breaker, "trips", 0) or 0) if breaker else 0,
            breaker_opened=bool(breaker.is_open()) if breaker else False,
            upstream_policy=str(policy or ""),
            pending=count(TaskState.PENDING), running=count(TaskState.RUNNING),
        )
        return result

    @staticmethod
    def _emit(on_event, seq, session_id, task_id, parent_id, state,
              attempts=0, error=None) -> None:
        if on_event is None:
            return
        seq[0] += 1
        payload = {"state": _state_name(state), "attempts": attempts}
        if error:
            payload["error"] = str(error)
        on_event(TaskStateEvent(
            kind="task_state", session_id=session_id, task_id=task_id,
            parent_id=parent_id, ts=time.time(), seq=seq[0],
            payload=payload))


# ── 断点文件读写 ──────────────────────────────────────────────────

def _make_result(task_id, state, output, error, attempts, started_at, ended_at):
    return TaskResult(task_id=task_id, state=state, output=output, error=error,
                      attempts=attempts, started_at=started_at, ended_at=ended_at)


def _result_row(res) -> dict:
    error = getattr(res, "error", None)
    return {
        "task_id": str(getattr(res, "task_id", "") or ""),
        "state": _state_name(getattr(res, "state", "")),
        "output": str(getattr(res, "output", "") or ""),
        "error": None if error is None else str(error),
        "attempts": int(getattr(res, "attempts", 0) or 0),
        "started_at": float(getattr(res, "started_at", 0.0) or 0.0),
        "ended_at": float(getattr(res, "ended_at", 0.0) or 0.0)}


def _row_to_result(nid: str, row) -> Any:
    if not isinstance(row, dict):
        raise TaskGraphStateError("断点结果行不是对象：%s" % nid)
    error = row.get("error")
    return TaskResult(
        task_id=str(row.get("task_id") or nid),
        state=_coerce_state(row.get("state")),
        output=str(row.get("output") or ""),
        error=None if error in (None, "") else str(error),
        attempts=int(row.get("attempts") or 0),
        started_at=float(row.get("started_at") or 0.0),
        ended_at=float(row.get("ended_at") or 0.0))


def _quarantine(path: str) -> None:
    """坏断点改名隔离；改不动就显式报错（绝不覆盖原始数据）。"""
    target = "%s.corrupt-%d" % (path, int(time.time()))
    try:
        os.replace(path, target)
    except OSError as exc:
        raise TaskGraphStateError("断点文件损坏且无法隔离：%s（%s）"
                                  % (path, exc))


def _load_state(path: str):
    """读断点 → (results, session_id, created_at)；坏文件隔离后按空断点重跑。"""
    if not path or not os.path.exists(path):
        return {}, "", 0.0
    raw = load_json(path, default=None)
    if not isinstance(raw, dict) or not isinstance(raw.get("cursor"), dict):
        _quarantine(path)
        return {}, "", 0.0
    sid = str(raw.get("session_id") or "")
    created = float(raw.get("created_at") or 0.0)
    rows = raw["cursor"].get("results") or {}
    if not isinstance(rows, dict):
        _quarantine(path)
        return {}, sid, created
    out = {}
    try:
        for nid, row in rows.items():
            out[str(nid)] = _row_to_result(str(nid), row)
    except TaskGraphStateError:
        _quarantine(path)
        return {}, sid, created
    return out, sid, created


def _normalize_resume(resume_from) -> dict:
    """把「已完成结果集」归一成 {task_id: TaskResult}。"""
    out = {}
    if not resume_from:
        return out
    if isinstance(resume_from, Mapping):
        items = resume_from.items()
    else:
        items = ((getattr(r, "task_id", None), r) for r in resume_from)
    for key, res in items:
        if res is None:
            continue
        nid = key if isinstance(key, str) and key else getattr(
            res, "task_id", None)
        if isinstance(nid, str) and nid:
            out[nid] = res
    return out

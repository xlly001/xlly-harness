"""模块 B：多会话并发与隔离调度器（SessionManager）。

单机自编排内核的并发承载层：一个进程并发跑几十个 Session，每个 Session 独占
上下文 / 工具队列 / 事件流；审批只挂起该 Session 自己的协程。

- 契约：直接使用 ``core.types`` / ``core.events`` / ``core.event_bus`` /
  ``core.task_graph``，无本地假实现。
- 并发：``asyncio.TaskGroup`` 托管，动态 spawn/remove；``shutdown`` 取消任务、
  落快照、吞掉裸 ``CancelledError``。
- 隔离：上下文 / 队列 / 事件序号均为实例级，无 Session 级可变全局。
- HITL：只 await 本 Session 的 ``asyncio.Event``，事件经 EventBus 真实扇出，
  超时按默认拒绝收敛；等待期间按 ``progress_interval`` 打进度日志。
- 断点：``utils.io.save_json`` 原子落盘；坏文件改名 ``.corrupt-<ts>`` 后交付
  默认值；写失败抛 ``SnapshotWriteError``。
- 跨设备：device_id / epoch（fencing）/ event_seq / cursor 全纯 JSON。落盘前
  读取盘上 epoch 做真实比较：自身 epoch 更低，或同 epoch 但盘上属于另一台
  已命名设备时，抛 ``EpochFencedError``，绝不静默覆盖。
- 恢复即增代：``restore`` 无条件把新 epoch 提升到
  ``max(当前 epoch, 快照 epoch) + 1``，使恢复动作本身成为一次方向明确的
  交棒；幂等由调用方保证，不由恢复动作承担。
- 事件：``event_queue`` 容量满时丢最旧事件，但**必须计数并留日志**
  （``stats()["event_dropped"]``），不允许静默丢弃。
- 回收：``reclaim_finished`` 只在会话收敛（DONE/FAILED）后、由调用方显式
  调用才从调度表移除，快照保留；快照清理 ``prune_snapshots`` 同样必须显式
  调用，默认不自动删。
- 边界：纯标准库；无 ``os.name`` / ``platform.system`` 特判；不新增第二个
  Agent 入口（runner/executor 由上层注入，TODO 标在 ``_default_runner``）。
- 状态机（2026-11-10）：迁移表 ``LEGAL_TRANSITIONS``（唯一事实源，落在
  ``core/session.py``，守卫点即 ``Session.set_state``）校验一切迁移，非法迁移
  抛 ``IllegalTransitionError``，不再静默改 ``state``；本模块重导出该表与
  ``can_transition`` / ``validate_transition``。对外三件套：
  ``set_state``（显式迁移）、``state_of``（按会话查询视图，取值域
  ``VIEW_STATES`` = 六态 + 恢复态 ``paused``）、
  ``global_snapshot``（纯 JSON 全局快照，供监控大屏消费，附一致性对账）。
  注意：契约枚举 ``SessionState`` 没有 ``CANCELLED``，取消后按既有约定收敛为
  ``PAUSED`` + 独立布尔 ``cursor["cancelled"]=True``（``cursor["resume"]`` 置
  ``None`` 表示无游标，不再承载字符串哨兵）；``state_of`` 把它显示为
  ``cancelled``，不改动共享契约类型。**取消是终态**：``session_cancelled``
  事件用 ``resumable=False`` 表达不可恢复，所有恢复入口（目标态 ``RUNNING``）
  抛 ``SessionCancelledError``（``code="session_cancelled"``），不改状态、不发事件。
- 文件拆分（2026-11-07，公共 API 与实现逐字不变，旧 import 路径照旧）：
  错误族 -> ``core.session_errors``；会话本体与值收敛辅助 -> ``core.session``。
  本模块保留管理器、快照持久化（save/restore/prune/fencing）与上述名字的重导出。
"""
from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import tempfile
import time
from collections import deque
from typing import Any, Callable, Optional

from ..utils import io as _uio
from .event_bus import EventBus
from .events import ApprovalRequestEvent, Event, SessionStateEvent
from .session import (
    Session,
    _as_dict,
    _as_float,
    _as_int,
    _as_list,
    _as_str,
    _as_task_state,
    _pure_json,
    _state_text,
    LEGAL_TRANSITIONS,
    can_transition,
    reject_cancelled_resume,
    validate_transition,
)
from .session_errors import (
    EpochFencedError,
    IllegalTransitionError,
    SessionBusyError,
    SessionCancelledError,
    SessionClosedError,
    SessionError,
    SessionExistsError,
    SessionNotFoundError,
    SnapshotCorruptError,
    SnapshotError,
    SnapshotWriteError,
)
from .task_graph import GraphRunResult, TaskGraph
from .types import NodeSpec, SessionSnapshot, SessionState, TaskResult, TaskState

__all__ = [
    "SessionState", "TaskState", "TaskResult", "SessionSnapshot", "NodeSpec",
    "Event", "SessionStateEvent", "ApprovalRequestEvent", "EventBus",
    "TaskGraph", "Session", "SessionManager", "SessionError",
    "SessionExistsError", "SessionNotFoundError", "SessionBusyError",
    "SessionClosedError", "SnapshotError", "SnapshotWriteError",
    "SnapshotCorruptError", "EpochFencedError", "load_snapshot",
    "read_disk_fence", "IllegalTransitionError", "LEGAL_TRANSITIONS",
    "SessionCancelledError",
    "SCHEDULER_STATES", "VIEW_STATES", "can_transition", "validate_transition",
]

_LOG = logging.getLogger("xlly.session_manager")
if not _LOG.handlers:
    _LOG.addHandler(logging.NullHandler())

# 错误族已下沉至 ``core.session_errors``，本模块顶部重导出以保持旧 import 路径。


def _is_success(state) -> bool:
    return _as_task_state(state) is TaskState.SUCCESS


# -- 状态机（规则表在 ``core/session.py``，唯一事实源） ---------------
#
# 迁移校验发生在 ``Session.set_state``：谁写状态，谁持有规则。表与
# ``can_transition`` / ``validate_transition`` / ``IllegalTransitionError``
# 都在 ``core.session`` / ``core.session_errors``，本模块只重导出，不另存一份。
# 管理器自己的写入一律经 ``_apply_state``（先校验再 ``_set_state_sync``）。

#: 调度器对外展示的六态视图（任务书口径、会话轴唯一事实源）；仅用于监控，
#: 不是落盘格式。节点轴终态的唯一事实源是 ``core.checkpoint.TERMINAL_STATES``。
SCHEDULER_STATES: tuple = (
    "pending", "running", "waiting_approval", "done", "failed", "cancelled",
)

#: ``state_of`` 的**完整**取值域 = 六态视图 + 恢复态 ``paused``。
#: ``paused`` 不进 ``SCHEDULER_STATES``：六态是调度器契约，``paused`` 只是
#: 「停住了但没取消、还能恢复」的展示态（``pause()`` / 节点边界暂停可达）。
#: 之前只有 docstring 说「只返回六态之一」，实现却会返回 ``paused``——
#: 声明覆盖不住实现。现在把取值域显式化，监控侧可直接据此校验。
VIEW_STATES: tuple = SCHEDULER_STATES + ("paused",)


def _default_root() -> str:
    """默认快照目录：直接复用 ``config.SESSION_DIR``（即 ``data/sessions``）。"""
    try:
        from .. import config as _cfg
        base = _as_str(getattr(_cfg, "SESSION_DIR", ""))
        if base:
            return base
        root = _as_str(getattr(_cfg, "ROOT_DIR", ""))
        if root:
            return os.path.join(root, "sessions")
    except Exception:                                            # noqa: BLE001
        pass
    return os.path.join(tempfile.gettempdir(), "xlly-sessions")

def _atomic_write_json(path: str, data: dict) -> None:
    """复用项目唯一原子写出口 ``utils.io.save_json``（tmp + fsync + replace）。

    与项目铁律一致：写失败必须显式抛出，不能把 ``(False, why)`` 静默当成功。
    """
    target = os.path.abspath(_as_str(path))
    ok, why = _uio.save_json(target, data)
    if not ok:
        raise SnapshotWriteError("%s: %s" % (target, why or "未知写入错误"))

def _sid_from_path(path: str) -> str:
    name = os.path.basename(_as_str(path)) or "unknown"
    if name.endswith(".json"):
        name = name[:-5]
    return name or "unknown"

def _quarantine(path: str) -> str:
    """把损坏文件重命名为 ``<path>.corrupt-<ts>``；改名失败返回空串。"""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = "%s.corrupt-%s" % (path, stamp)
    n = 1
    while os.path.exists(target):
        target = "%s.corrupt-%s-%d" % (path, stamp, n)
        n += 1
    try:
        os.replace(path, target)
        return target
    except OSError as e:
        _LOG.warning("损坏快照隔离失败 %s：%s", path, e)
        return ""

def load_snapshot(path: str) -> SessionSnapshot:
    """读取契约层 ``SessionSnapshot``；损坏时隔离并返回默认快照。

    - 文件不存在：第一次启动的正常路径，返回以文件名为 id 的空快照；
    - 内容损坏：重命名为 ``.corrupt-<ts>``，返回默认快照，并在
      ``extra["corrupt"] / extra["quarantined"]`` 留下可追溯标记。
    """
    p = _as_str(path)
    sid = _sid_from_path(p)
    if not p or not os.path.exists(p):
        return SessionSnapshot(session_id=sid, state=SessionState.IDLE)
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
        snap = SessionSnapshot.from_dict(data)
        if not snap.session_id:
            raise ValueError("缺少 session_id")
        return snap
    except Exception as e:                                       # noqa: BLE001
        quarantined = _quarantine(p)
        _LOG.warning("快照损坏 %s：%s（已隔离到 %s）", p, e, quarantined or "失败")
        snap = SessionSnapshot(session_id=sid, state=SessionState.IDLE)
        snap.extra["corrupt"] = True
        snap.extra["corrupt_reason"] = "%s: %s" % (type(e).__name__, e)
        snap.extra["quarantined"] = quarantined
        return snap

def read_disk_fence(path: str) -> Optional[tuple]:
    """读取盘上快照的 ``(epoch, device_id)``；文件不存在返回 None。

    只做 fencing 需要的最小读取，不构造 ``SessionSnapshot``：

    - 文件不存在：返回 ``None``（首次落盘的正常路径）；
    - 内容损坏：按项目铁律先隔离为 ``.corrupt-<ts>``，再返回 ``None``，
      避免随后的写入把唯一坏文件直接覆盖掉；
    - 顶层不是 dict / epoch 缺失：按契约默认 ``1`` 处理。
    """
    p = _as_str(path)
    if not p or not os.path.exists(p):
        return None
    try:
        with open(p, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:                                       # noqa: BLE001
        quarantined = _quarantine(p)
        _LOG.warning("快照 fence 读取失败 %s：%s（已隔离到 %s）",
                     p, e, quarantined or "失败")
        return None
    if not isinstance(data, dict):
        _LOG.warning("快照 fence 读取失败 %s：顶层不是 dict", p)
        return None
    return (_as_int(data.get("epoch"), 1), _as_str(data.get("device_id")))

# 会话本体 ``Session`` 已下沉至 ``core.session``；本模块重导出以保持旧 import 路径。

Runner = Callable[[Session], Any]

def _resume_from(session: Session) -> list:
    """从 ``results`` 还原已成功节点，供 ``TaskGraph.run(resume_from=...)`` 续跑。"""
    out = []
    for tid, raw in _as_dict(session.results).items():
        try:
            item = TaskResult.from_dict(raw)
        except Exception:                                        # noqa: BLE001
            continue
        if item.task_id and item.state is TaskState.SUCCESS:
            out.append(item)
    return out

async def _invoke_graph(graph, session: Session, executor,
                        *, max_concurrency: int = 4,
                        on_event=None):
    """按真实 ``TaskGraph.run`` 签名调用；兼容只接受 session 的简化执行器。"""
    fn = getattr(graph, "run", None)
    if not callable(fn):
        fn = getattr(graph, "execute", None)
    if not callable(fn):
        raise SessionError("TaskGraph 缺少可调用的 run/execute 入口")
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        params = {}

    kwargs = {}
    if "executor" in params:
        kwargs["executor"] = executor
        if "max_concurrency" in params:
            kwargs["max_concurrency"] = int(max_concurrency)
        if "resume_from" in params:
            kwargs["resume_from"] = _resume_from(session)
        if "session_id" in params:
            kwargs["session_id"] = session.session_id
        if "ctx" in params:
            kwargs["ctx"] = session.context
        if "on_event" in params and on_event is not None:
            kwargs["on_event"] = on_event
    elif "session" in params:
        kwargs["session"] = session

    res = fn(**kwargs) if kwargs else fn()
    if inspect.isawaitable(res):
        res = await res
    return res

class SessionManager:
    """多会话调度器：TaskGroup 托管、动态增删、优雅关停、快照续接。

    最小真实用法（主包内可跑）::

        async with EventBus() as bus, SessionManager(bus=bus) as mgr:
            for i in range(12):
                mgr.create_session("demo-%02d" % i)
                mgr.spawn("demo-%02d" % i, runner)   # runner(session)
            await mgr.shutdown()

    ``runner`` 才是真正跑回合的地方；接入 ``run_agent`` 时在上层包一层
    ``runner(session)`` 传入，不改变单一入口约束。
    """

    def __init__(
        self,
        *,
        bus: Optional[EventBus] = None,
        graph_factory: Optional[Callable[[Session], Any]] = None,
        executor: Optional[Callable] = None,
        runner: Optional[Runner] = None,
        snapshot_dir: str = "",
        approval_timeout: float = 300.0,
        progress_interval: float = 15.0,
        max_concurrency: int = 4,
        log: Optional[Callable[[str], None]] = None,
    ):
        self._sessions: dict[str, Session] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._aux: set = set()
        self._bus = bus
        self._graph_factory = graph_factory
        self._executor = executor
        self._runner = runner
        self._snapshot_dir = _as_str(snapshot_dir) or _default_root()
        self._approval_timeout = max(0.0, _as_float(approval_timeout, 300.0))
        self._progress_interval = max(0.0, _as_float(progress_interval, 15.0))
        self._max_concurrency = max(1, _as_int(max_concurrency, 4))
        self._log = log or _LOG.info
        self._tg: Optional[asyncio.TaskGroup] = None
        self._closing = False
        self._closed = False

    # -- 生命周期 ---------------------------------------------------

    async def __aenter__(self) -> "SessionManager":
        self._tg = asyncio.TaskGroup()
        await self._tg.__aenter__()
        self._closing = False
        self._closed = False
        return self

    async def __aexit__(self, exc_type, exc, tb):
        await self.shutdown()
        tg = self._tg
        self._tg = None
        if tg is None:
            return False
        return await tg.__aexit__(exc_type, exc, tb)

    @property
    def snapshot_dir(self) -> str:
        return self._snapshot_dir

    @property
    def closing(self) -> bool:
        return self._closing or self._closed

    # -- 会话增删 ---------------------------------------------------

    def create_session(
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
    ) -> Session:
        sid = _as_str(session_id)
        if sid and sid in self._sessions:
            raise SessionExistsError("会话已存在：%s" % sid)
        session = Session(
            sid,
            context=context,
            dag=dag,
            results=results,
            cursor=cursor,
            device_id=device_id,
            epoch=epoch,
            workspace=workspace,
            labels=labels,
            event_seq=event_seq,
            state=state,
            created_at=created_at,
            updated_at=updated_at,
            approval_timeout=self._approval_timeout,
            progress_interval=self._progress_interval,
            log=self._log,
        )
        if session.session_id in self._sessions:
            raise SessionExistsError("会话已存在：%s" % session.session_id)
        session._publish = self._publish
        self._sessions[session.session_id] = session
        return session

    def get(self, session_id: str) -> Session:
        sid = _as_str(session_id)
        session = self._sessions.get(sid)
        if session is None:
            raise SessionNotFoundError("会话不存在：%s" % sid)
        return session

    def find(self, session_id: str) -> Optional[Session]:
        return self._sessions.get(_as_str(session_id))

    def list_sessions(self) -> list:
        return list(self._sessions.values())

    def spawn(self, session_id: str, runner: Optional[Runner] = None
              ) -> asyncio.Task:
        """动态加入一个会话任务；同一 Session 不允许并发跑两份。"""
        if self._closed or self._closing:
            raise SessionClosedError("调度器已关闭，拒绝新增会话任务")
        session = self.get(session_id)
        old = self._tasks.get(session.session_id)
        if old is not None and not old.done():
            raise SessionBusyError("会话正在运行：%s" % session.session_id)

        fn = runner or self._runner or self._default_runner
        # 先校验再改统计字段：已取消的会话在这里被拒，不留下「开始时间被重置」
        # 这类半截副作用（取消是终态，spawn 不得把它复活）。
        # 迁移的真实前一态必须在这里取：一旦置成 RUNNING，后面再问
        # ``_set_state_sync`` 只会拿到 ``running``，事件就退化成 running -> running。
        prev_state = self._apply_state(session, SessionState.RUNNING)
        session.started_at = time.time()
        session.finished_at = 0.0
        session.last_error = ""

        coro = self._guarded(session, fn, prev_state)
        if self._tg is not None:
            task = self._tg.create_task(coro,
                                        name="session:%s" % session.session_id)
        else:
            task = asyncio.create_task(coro,
                                       name="session:%s" % session.session_id)
        session.task = task
        self._tasks[session.session_id] = task
        return task

    async def remove(self, session_id: str, *, save: bool = True) -> bool:
        """动态摘除：取消任务 -> 收敛 -> 落快照 -> 从调度表删除。

        这是单个会话的**显式**回收入口（生产侧没有自动调用它）；批量回收
        已收敛会话请用 ``reclaim_finished``。``join`` 只等任务结束、不摘除；
        ``restore`` 可凭保留的快照把已摘除的会话重新建回来。
        """
        sid = _as_str(session_id)
        session = self._sessions.get(sid)
        if session is None:
            return False
        task = self._tasks.get(sid) or session.task
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:                                    # noqa: BLE001
                pass
        if save:
            try:
                await self.save(sid)
            except SnapshotError as e:
                _LOG.warning("摘除会话 %s 时快照失败：%s", sid, e)
        self._tasks.pop(sid, None)
        self._sessions.pop(sid, None)
        session.close()
        return True

    async def reclaim_finished(self, *, save: bool = True) -> dict:
        """回收已收敛的会话：任务已结束且状态为 ``DONE`` / ``FAILED``。

        与三个相邻语义的关系：

        - ``join``：只等待、不摘除，调用方随时还能读 ``get(sid).result``；
        - ``reclaim_finished``：在 ``join`` 之后调用，先原子落快照，再移出
          ``_sessions``，避免长驻进程里会话表只增不减；
        - ``restore``：回收后快照仍在，可凭路径重建会话（需要续跑再 ``spawn``）。

        默认不自动执行：只有显式调用才回收；``save=True`` 时如果快照写失败
        （含 ``EpochFencedError``），该会话**保留**在调度表里并从
        ``failed`` 报告，绝不为了腾内存而丢状态。
        """
        targets = []
        for sid, session in list(self._sessions.items()):
            task = self._tasks.get(sid) or session.task
            if task is not None and not task.done():
                continue
            if session.state not in (SessionState.DONE, SessionState.FAILED):
                continue
            targets.append(sid)

        result: dict = {"reclaimed": [], "saved": 0, "failed": {}}
        for sid in targets:
            session = self._sessions.get(sid)
            if session is None:
                continue
            if save:
                try:
                    await self.save(sid)
                    result["saved"] += 1
                except SnapshotError as e:
                    result["failed"][sid] = _as_str(e)
                    _LOG.warning("回收会话 %s 前快照失败，保留会话：%s", sid, e)
                    continue
            self._tasks.pop(sid, None)
            self._sessions.pop(sid, None)
            session.close()
            result["reclaimed"].append(sid)
        if result["reclaimed"]:
            self._log("SessionManager 回收已收敛会话 %d 个：%s"
                      % (len(result["reclaimed"]), ",".join(result["reclaimed"])))
        return result

    async def shutdown(self) -> dict:
        """优雅关停：取消全部任务、落快照、状态收敛，不抛裸取消异常。"""
        if self._closed:
            return {"sessions": 0, "saved": 0, "failed": 0}
        self._closing = True
        sessions = list(self._sessions.values())
        tasks = [t for t in self._tasks.values() if t is not None]
        for t in tasks:
            if not t.done():
                t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        aux = [t for t in self._aux if not t.done()]
        for t in aux:
            t.cancel()
        if aux:
            await asyncio.gather(*aux, return_exceptions=True)
        self._aux.clear()

        saved = 0
        failed = 0
        for session in sessions:
            if not session.closed:
                session.close()
            if session.state in (SessionState.RUNNING,
                                 SessionState.WAITING_APPROVAL,
                                 SessionState.IDLE):
                self._apply_state(session, SessionState.PAUSED)
            try:
                await self.save(session.session_id)
                saved += 1
            except SnapshotError as e:
                failed += 1
                _LOG.warning("关停时保存会话 %s 失败：%s",
                             session.session_id, e)
        self._tasks.clear()
        self._closing = False
        self._closed = True
        self._log("SessionManager 关停完成：sessions=%d saved=%d failed=%d"
                  % (len(sessions), saved, failed))
        return {"sessions": len(sessions), "saved": saved, "failed": failed}

    async def aclose(self) -> dict:
        """``shutdown`` 的别名，便于在 ``async with`` 之外显式调用。"""
        return await self.shutdown()

    # -- 状态机（显式迁移） -----------------------------------------

    def _apply_state(self, session: Session, new_state) -> SessionState:
        """管理器侧唯一状态写入口：**先校验再写**，非法迁移抛错。

        所有管理器触发的迁移都必须走这里，不允许再出现「直接赋值 session.state」
        或「绕过校验调 ``_set_state_sync``」的旁路。已取消的会话在目标态为
        ``RUNNING`` 时同样被拒（``SessionCancelledError``）—— ``spawn`` 与
        ``resume_restored`` 都经过这里，因此取消是真正的终态。
        """
        target = validate_transition(session.state, new_state,
                                     session_id=session.session_id)
        reject_cancelled_resume(session, target)
        return session._set_state_sync(target)

    def _try_transition(self, session: Session, new_state) -> bool:
        """收敛路径专用：会话可能已到终态，非法迁移**不改状态**、只记日志。

        典型场景：任务刚跑完（DONE）时关停取消恰好到达，此时 DONE -> PAUSED
        非法；正确做法是保留 DONE，而不是把已完成的会话改写成 PAUSED。
        """
        try:
            self._apply_state(session, new_state)
            return True
        except IllegalTransitionError as e:
            _LOG.warning("session=%s 收敛时跳过状态迁移：%s",
                         session.session_id, e)
            return False

    async def set_state(self, session_id: str, new_state, *,
                        reason: str = "") -> SessionState:
        """对外显式迁移入口：非法迁移抛 ``IllegalTransitionError``。

        与 ``stats()`` / ``state_of()`` 的只读口径互补：这里是要**改**状态。
        迁移成功后发一条 ``session_state`` 事件，监控侧无需轮询也能看到。
        """
        session = self.get(session_id)
        target = validate_transition(session.state, new_state,
                                     session_id=session.session_id)
        await session.set_state(target, reason=_as_str(reason))
        return session.state

    def state_of(self, session_id: str) -> str:
        """按会话查询调度器视图（``VIEW_STATES`` 中的一项）。

        映射说明：契约层的 ``IDLE`` 对应用户视角的 ``pending``；取消后收敛的
        ``PAUSED`` 在 ``cursor["cancelled"] is True`` 时显示为 ``cancelled``，
        否则显示为 ``paused``（``paused`` 不在六态 ``SCHEDULER_STATES`` 里，
        它只表示「停住但仍可恢复」）。
        """
        session = self.get(session_id)
        if session.state is SessionState.IDLE:
            return "pending"
        if session.state is SessionState.PAUSED:
            if session.is_cancelled:
                return "cancelled"
            return "paused"
        return session.state.value

    def _ghost_running(self) -> list:
        """对账：找出「state=running 但任务已结束 / 缺失」的会话（幽灵 running）。

        为什么要有这条对账：非法迁移现在会被 ``Session.set_state`` 抛错挡住，
        但「直接写 ``session.state``」这种绕过永远可能出现在下一处新代码里；
        而「running 但没在跑」是**机器可判定**的，不必靠人盯。
        发现即记 WARNING 并点名 ``session_id``，同时进快照供监控侧红屏。
        """
        rows = []
        for sid in sorted(self._sessions):
            session = self._sessions[sid]
            if session.state is not SessionState.RUNNING:
                continue
            task = self._tasks.get(sid) or session.task
            if task is not None and not task.done():
                continue
            done = bool(task is not None and task.done())
            code = ("ghost_running_task_done" if done
                    else "ghost_running_task_missing")
            rows.append({
                "session_id": sid,
                # 机器可读 code 给 UI 做多语言映射；reason 只作中文诊断日志。
                "code": code,
                "state": "running",
                "view": self.state_of(sid),
                "task_done": done,
                "task_missing": task is None,
                "reason": ("state=running 但任务已结束" if done
                           else "state=running 但没有托管任务"),
            })
            _LOG.warning("session=%s 状态不一致：state=running，但任务%s",
                         sid, "已结束" if done else "缺失")
        return rows

    def global_snapshot(self) -> dict:
        """全局快照：纯 JSON，供 TUI 监控大屏 / 运维接口一次性消费。

        与 ``snapshot()`` 的区别：后者返回契约 dataclass（内部用），这里返回
        ``to_dict()`` 结果并附上 ``view``（``VIEW_STATES`` 之一）、
        ``inconsistent`` 标记与
        ``stats``；``inconsistencies`` 列出所有幽灵 running（见 ``_ghost_running``）。
        """
        inconsistencies = self._ghost_running()
        flagged = {row["session_id"] for row in inconsistencies}
        sessions = {}
        for sid, session in self._sessions.items():
            data = session.snapshot().to_dict()
            data["view"] = self.state_of(sid)
            data["inconsistent"] = sid in flagged
            sessions[sid] = data
        return {
            "generated_at": time.time(),
            "stats": self.stats(),
            "inconsistencies": inconsistencies,
            "sessions": sessions,
        }

    # -- 执行 -------------------------------------------------------

    async def _guarded(self, session: Session, runner: Runner,
                       prev_state: SessionState = None) -> None:
        """唯一的 Session 任务外壳：任何异常都在这里收敛，不炸 TaskGroup。

        ``prev_state`` 是 ``spawn`` 置 RUNNING 之前抓到的真实前一态；透传给
        ``_run_once`` 写进事件，避免事件把迁移记成 ``running -> running``。
        """
        try:
            await self._run_once(session, runner, prev_state)
        except asyncio.CancelledError:
            # 取消是正常关停路径：落快照、标 PAUSED、吞掉裸 CancelledError。
            session.finished_at = time.time()
            self._try_transition(session, SessionState.PAUSED)
            session.cursor["resume"] = None       # 无恢复游标（保持原类型）
            session.cursor["cancelled"] = True    # 独立布尔标记，不占 resume
            self._log("session=%s 已取消，收敛为 PAUSED" % session.session_id)
            try:
                await self.save(session.session_id)
            except SnapshotError as e:
                _LOG.warning("取消后保存会话 %s 失败：%s",
                             session.session_id, e)
            # 取消语义（方案 a）：事件流是唯一输入。``state`` 是调度器原始态
            # （机器，仍为 ``paused``），``view`` 是用户语义（人，``cancelled``）；
            # 两者不同是设计不是缺陷。
            #
            # ``resumable`` 用独立布尔表达「不可恢复」，**不**把字符串哨兵塞进
            # ``resume`` 字段：``resume`` 在正常暂停事件里是恢复游标（dict/路径），
            # 同名复用会让下游 ``Cursor.from_dict(payload["resume"])`` 把
            # "cancelled" 当游标解析。少一个字段名，多一个隐式类型分支，不值。
            await self._safe_emit(session, Event(
                kind="session_cancelled",
                session_id=session.session_id,
                payload={
                    "state": session.state.value,
                    "view": "cancelled",
                    "reason": "cancelled",
                    "resumable": False,
                },
            ))
        except Exception as e:                                   # noqa: BLE001
            session.finished_at = time.time()
            session.last_error = "%s: %s" % (type(e).__name__, e)
            self._try_transition(session, SessionState.FAILED)
            self._log("session=%s 失败：%s"
                      % (session.session_id, session.last_error))
            await self._safe_emit(session, Event(
                kind="session_error",
                session_id=session.session_id,
                payload={"error": session.last_error},
            ))
        finally:
            self._tasks.pop(session.session_id, None)

    async def _run_once(self, session: Session, runner: Runner,
                        prev_state: SessionState = None) -> None:
        # 正常入口（spawn）已经把 RUNNING 迁移和真实前一态做完了；这里只在被
        # 内部直接调用时兜底迁移，避免二次 apply 覆盖掉事件里的 prev_state。
        if prev_state is None:
            prev_state = self._apply_state(session, SessionState.RUNNING)
        session.started_at = session.started_at or time.time()
        session.finished_at = 0.0
        await self._safe_emit(session, SessionStateEvent(
            kind="session_state",
            session_id=session.session_id,
            payload={"state": SessionState.RUNNING.value,
                     "prev_state": prev_state.value,
                     "reason": "spawn"},
        ))

        res = runner(session)
        if inspect.isawaitable(res):
            res = await res

        ok, payload, error = self._normalize_outcome(session, res)
        session.result = payload
        session.last_error = "" if ok else error
        session.finished_at = time.time()
        final = SessionState.DONE if ok else SessionState.FAILED
        prev = self._apply_state(session, final)
        await self._safe_emit(session, SessionStateEvent(
            kind="session_state",
            session_id=session.session_id,
            payload={"state": final.value,
                     "prev_state": prev.value,
                     "reason": "ok" if ok else (error or "failed")},
        ))

    @staticmethod
    def _normalize_outcome(session: Session, res):
        """把 runner 的返回值统一成 ``(ok, payload, error)``。

        成功必须由回调**显式报告**：``TaskResult`` 的 SUCCESS、``GraphRunResult.ok``、
        或 dict 里的 ``ok`` 且其值**恰好是** ``True`` / ``False``（只接受真 bool；
        字符串 ``"false"``、``0``/``1`` 一律判 ``outcome_invalid``——``bool("false")
        is True`` 是这类代码最典型的坑，不许用 ``bool()`` 兜底）。

        ``None`` 与「dict 缺 ``ok`` 键」都表示「回调没报告结果」，**不是**成功：
        判 ``outcome_missing`` 并落 ``failed``，不把「未知」写成「已完成」。
        将来若真出现合法的「不返回结果」调用方，应新增显式哨兵（例如
        ``OutcomeUnreported``），禁止回退成「``None`` 判成功」。
        """
        if res is None:
            return False, {"ok": False}, "outcome_missing: runner returned None"
        if isinstance(res, TaskResult):
            ok = _is_success(res.state)
            return ok, res.to_dict(), ("" if ok else _as_str(res.error))
        if isinstance(res, GraphRunResult) or (
                hasattr(res, "results") and hasattr(res, "succeeded")):
            ok = bool(getattr(res, "ok", False))
            for item in _as_list(getattr(res, "results", [])):
                tid = _as_str(getattr(item, "task_id", ""))
                if not tid:
                    continue
                if hasattr(item, "to_dict"):
                    entry = item.to_dict()
                else:
                    entry = {
                        "task_id": tid,
                        "state": _state_text(getattr(item, "state", "")),
                        "output": _as_str(getattr(item, "output", "")),
                    }
                # 关键：图执行结果必须回流到会话游标，断点续跑才有依据。
                session._record_result_entry(tid, entry)
            payload = {
                "ok": ok,
                "succeeded": _as_int(getattr(res, "succeeded", 0)),
                "failed": _as_int(getattr(res, "failed", 0)),
                "skipped": _as_int(getattr(res, "skipped", 0)),
                "cancelled": _as_int(getattr(res, "cancelled", 0)),
                "duration_s": _as_float(getattr(res, "duration_s", 0.0)),
            }
            error = "" if ok else "graph: succeeded=%d failed=%d cancelled=%d" % (
                payload["succeeded"], payload["failed"], payload["cancelled"])
            return ok, payload, error
        if isinstance(res, dict):
            payload = _pure_json(res, "result")
            if "ok" not in res:
                # 缺键 = 没报告结果，不能落到默认 True。
                return False, payload, "outcome_missing: dict without ok"
            ok = res.get("ok")
            if not isinstance(ok, bool):
                # 字符串 "false" / "0" / 数字 0/1 都不是契约内的取值。
                # ``bool("false") is True`` 就是这里必须拦住的坑。
                return False, payload, "outcome_invalid: ok=%r" % (ok,)
            return ok, payload, ("" if ok else _as_str(res.get("error")))
        return True, {"ok": True, "result": _as_str(res)}, ""

    async def _default_runner(self, session: Session):
        """默认执行体：只跑注入的 TaskGraph；没注入就当作空回合完成。

        TODO(接入 run_agent)：真正跑回合必须由上层把 ``run_agent`` 包成
        ``runner(session)``（或 DAG 的 ``executor(node, ctx)``）注入，
        禁止在本模块直接 import ``agent.loop`` 或另开第二入口。
        """
        if self._graph_factory is None:
            return TaskResult(
                task_id=session.session_id,
                state=TaskState.SUCCESS,
                output="",
                attempts=1,
                started_at=session.started_at or time.time(),
                ended_at=time.time(),
            )
        graph = self._graph_factory(session)
        if graph is None:
            return TaskResult(task_id=session.session_id,
                              state=TaskState.SUCCESS, attempts=1,
                              started_at=session.started_at or time.time(),
                              ended_at=time.time())
        if self._executor is None:
            raise SessionError(
                "graph_factory 需要同时注入 executor(node, ctx)（run_agent 适配器）")
        return await _invoke_graph(
            graph, session, self._executor,
            max_concurrency=self._max_concurrency,
            on_event=self._graph_event_hook(session),
        )

    def _graph_event_hook(self, session: Session):
        """``TaskGraph.on_event`` 是同步回调，这里异步转发进 Session 事件流。

        [2026-11-09 并发承载量实测] 旧实现是「一个事件一个 task」：50 会话
        × 6 节点的确定性压测里 ``tasks_peak`` 达 305，全部短命 task 由事件
        循环串行调度，是「工具并发 200、真实线程 25」之外的第二处单点排队。
        改为**每会话一个 drain 协程**消费本地 FIFO：任务数从 O(事件数) 降到
        O(会话数)，同会话事件顺序不变。
        """
        pending = deque()
        state = {"draining": False}

        async def _drain() -> None:
            try:
                while pending:
                    await session.emit(pending.popleft())
            finally:
                state["draining"] = False

        def hook(ev) -> None:
            pending.append(ev)
            if state["draining"]:
                return
            try:
                task = asyncio.create_task(_drain())
            except RuntimeError:
                pending.clear()
                return
            state["draining"] = True
            self._aux.add(task)
            task.add_done_callback(self._aux.discard)
        return hook

    # -- 等待 / 审批转发 --------------------------------------------

    async def join(self, session_id: str, timeout: Optional[float] = None) -> bool:
        """等待会话任务结束；超时只返回 False，**不取消**任务。"""
        session = self.get(session_id)
        task = session.task
        if task is None:
            return True
        if task.done():
            return True
        done, _ = await asyncio.wait([task], timeout=timeout)
        return bool(done)

    def resolve_approval(self, session_id: str, approved: bool = True,
                         approval_id: str = "") -> bool:
        return self.get(session_id).resolve_approval(approved, approval_id)

    def waiting_approvals(self) -> list:
        out = []
        for session in self._sessions.values():
            if session.approval_pending:
                out.append({
                    "session_id": session.session_id,
                    "approval_id": session.pending_approval_id,
                    "state": session.state.value,
                })
        return out

    # -- 快照 -------------------------------------------------------

    def snapshot(self, session_id: Optional[str] = None):
        """无参返回全部会话的 ``SessionSnapshot`` 映射；给 id 返回单个。"""
        if session_id is not None:
            return self.get(session_id).snapshot()
        return {sid: s.snapshot() for sid, s in self._sessions.items()}

    def snapshot_path(self, session_id: str) -> str:
        return os.path.join(self._snapshot_dir, "%s.json" % _as_str(session_id))

    async def save(self, session_id: str, path: str = "") -> str:
        """原子落盘一份快照；失败抛 ``SnapshotWriteError``（显式，不静默）。

        写盘前先做 epoch fencing（见 ``_check_write_fence``）：被拒绝时抛
        ``EpochFencedError``，且**不改动**会话游标，盘上内容保持原样。
        """
        session = self.get(session_id)
        target = _as_str(path) or self.snapshot_path(session.session_id)
        self._check_write_fence(session, target)
        session.cursor["saved_at"] = time.time()
        session.updated_at = time.time()
        try:
            data = session.snapshot().to_dict()
            _atomic_write_json(target, data)
        except SnapshotWriteError:
            raise
        except Exception as e:                                   # noqa: BLE001
            raise SnapshotWriteError("%s: %s" % (type(e).__name__, e)) from e
        return target

    @staticmethod
    def _check_write_fence(session: Session, target: str) -> None:
        """写盘前的 epoch 校验：盘上代数更高时拒绝低 epoch 回写。

        判定规则（三条都只看真读到的盘上快照）：

        1. 盘上 ``epoch`` 更高 → 自身是旧设备，拒绝；
        2. 盘上 ``epoch`` 相等且双方都是**有名设备**但设备不同 → 同一代
           被两台设备同时占用，属于 fencing 冲突，拒绝；
        3. 其余（盘上文件不存在 / 同设备重复落盘 / 一方设备未命名 /
           自身 epoch 更高）放行，保证同一设备的节点边界快照与交棒后
           的写入都不受影响。
        """
        fence = read_disk_fence(target)
        if fence is None:
            return
        disk_epoch, disk_device = fence
        own_epoch = int(session.epoch)
        own_device = _as_str(session.device_id)
        if own_epoch < disk_epoch:
            raise EpochFencedError(
                "拒绝低 epoch 回写：session=%s 自身 epoch=%d，盘上 epoch=%d（%s）"
                % (session.session_id, own_epoch, disk_epoch, target),
                path=target, own_epoch=own_epoch, disk_epoch=disk_epoch,
                own_device=own_device, disk_device=disk_device)
        if (own_epoch == disk_epoch and own_device and disk_device
                and own_device != disk_device):
            raise EpochFencedError(
                "epoch 冲突：session=%s epoch=%d 同时被设备 %s（盘上）与 %s（本次）"
                "占用；请先 take_over 提升 epoch"
                % (session.session_id, own_epoch, disk_device, own_device),
                path=target, own_epoch=own_epoch, disk_epoch=disk_epoch,
                own_device=own_device, disk_device=disk_device)

    async def save_all(self) -> dict:
        result = {"saved": [], "failed": {}}
        for sid in list(self._sessions):
            try:
                result["saved"].append(await self.save(sid))
            except SnapshotError as e:
                result["failed"][sid] = _as_str(e)
        return result

    def prune_snapshots(self, *, keep_last: int = 0,
                        older_than_days: float = 0.0,
                        dry_run: bool = False) -> dict:
        """显式清理 ``snapshot_dir`` 下的历史快照；默认不自动调用。

        两种口径，可单用也可同时用（同时给时两条都必须成立才删）：

        - ``keep_last``：按 mtime 保留最新的 N 份，删更旧的；
        - ``older_than_days``：删 mtime 早于 N 天的。

        安全边界（避免误删用户数据）：

        - 只处理目录顶层的 ``*.json``，``.corrupt-*`` / ``.bak`` / 临时文件
          不参与；
        - **当前调度表里的会话快照一律跳过**，防止把还在跑的断点删掉；
        - 没有给任何口径时抛 ``ValueError``，不做「什么都不删」的静默调用；
        - ``dry_run=True`` 只报告不落删；
        - 每个被删快照的同名 ``.bak`` 一并清理（它是同一份数据的旧副本）。

        返回 ``{"deleted", "kept", "skipped_live", "failed", "dry_run", ...}``，
        全部是绝对路径 / 纯 JSON，便于运维侧记录。
        """
        keep_last = max(0, _as_int(keep_last, 0))
        days = max(0.0, _as_float(older_than_days, 0.0))
        if keep_last <= 0 and days <= 0:
            raise ValueError(
                "prune_snapshots 必须显式指定 keep_last>0 或 older_than_days>0")
        root = self._snapshot_dir
        result: dict = {
            "deleted": [], "kept": [], "skipped_live": [], "failed": {},
            "dry_run": bool(dry_run),
            "keep_last": int(keep_last), "older_than_days": float(days),
        }
        if not os.path.isdir(root):
            return result

        entries = []
        for name in os.listdir(root):
            if name.startswith(".") or not name.endswith(".json"):
                continue
            path = os.path.join(root, name)
            if not os.path.isfile(path):
                continue
            sid = name[:-5]
            if sid in self._sessions:
                result["skipped_live"].append(path)
                continue
            try:
                mtime = os.path.getmtime(path)
            except OSError as e:
                result["failed"][path] = "%s: %s" % (type(e).__name__, e)
                continue
            entries.append((mtime, sid, path))

        # 越新越靠前；keep_last 只看「可清理」的条目，不把活跃会话算进配额。
        entries.sort(key=lambda item: item[0], reverse=True)
        now = time.time()
        for index, (mtime, _sid, path) in enumerate(entries):
            by_count = keep_last > 0 and index >= keep_last
            by_age = days > 0 and (now - mtime) >= days * 86400.0
            criteria = []
            if keep_last > 0:
                criteria.append(by_count)
            if days > 0:
                criteria.append(by_age)
            if not all(criteria):
                result["kept"].append(path)
                continue
            if dry_run:
                result["deleted"].append(path)
                continue
            try:
                os.remove(path)
            except OSError as e:
                result["failed"][path] = "%s: %s" % (type(e).__name__, e)
                continue
            bak = path + ".bak"
            if os.path.exists(bak):
                try:
                    os.remove(bak)
                except OSError as e:
                    result["failed"][bak] = "%s: %s" % (type(e).__name__, e)
            result["deleted"].append(path)
        _LOG.info("快照清理完成：deleted=%d kept=%d live=%d failed=%d dry_run=%s",
                  len(result["deleted"]), len(result["kept"]),
                  len(result["skipped_live"]), len(result["failed"]),
                  result["dry_run"])
        return result

    async def restore(self, path: str, *, runner: Optional[Runner] = None,
                      replace: bool = False) -> Session:
        """从快照恢复一个会话（不自动启动；需要续跑请再 ``spawn``）。

        - 损坏文件会被隔离为 ``.corrupt-<ts>``，并按默认快照恢复一个 IDLE 会话；
        - 快照里 ``RUNNING`` / ``WAITING_APPROVAL`` 的会话恢复为 ``PAUSED``，
          并在 ``cursor["recovered"]`` 标记「上次不是干净退出」；
        - ``pending_approvals`` 不能跨进程存活，转入
          ``cursor["interrupted_approvals"]`` 供界面重建批准门；
        - **恢复会改变 epoch**：新 epoch 恒为
          ``max(当前 epoch, 快照 epoch) + 1``，无条件增代。恢复不是幂等操作，
          幂等由调用方负责；同一快照重复恢复会连续得到更高的 epoch。
        """
        snap = load_snapshot(path)
        cursor = dict(snap.cursor)
        cursor["restored_at"] = time.time()
        cursor["resume_seq"] = _as_int(snap.event_seq, 0) + 1
        if snap.extra.get("corrupt"):
            cursor["corrupt"] = True
            cursor["quarantined"] = _as_str(snap.extra.get("quarantined"))
        state = snap.state
        if state in (SessionState.RUNNING, SessionState.WAITING_APPROVAL):
            state = SessionState.PAUSED
            cursor["recovered"] = True
        else:
            cursor["recovered"] = False
        if snap.pending_approvals:
            cursor["interrupted_approvals"] = dict(snap.pending_approvals)

        existing = self._sessions.get(snap.session_id)
        current_epoch = max(1, _as_int(snap.epoch, 1))
        if existing is not None:
            if not replace:
                raise SessionExistsError("恢复目标已存在：%s" % snap.session_id)
            current_epoch = max(current_epoch, int(existing.epoch))
            await self.remove(snap.session_id, save=False)
        # 恢复即交棒：无条件前进一代，方向单一，不做条件增代。
        new_epoch = max(current_epoch, _as_int(snap.epoch, 1)) + 1

        session = self.create_session(
            snap.session_id,
            context=snap.context,
            dag=snap.dag,
            results=snap.results,
            cursor=cursor,
            device_id=snap.device_id,
            epoch=new_epoch,
            workspace=snap.workspace,
            labels=snap.labels,
            event_seq=snap.event_seq,
            state=state,
            created_at=snap.created_at,
            updated_at=snap.updated_at,
        )
        if runner is not None:
            self._runner = runner
        return session

    # -- 统计 / 事件 -------------------------------------------------

    def stats(self) -> dict:
        """聚合运行统计，供 TUI 大屏一次性读取。"""
        sessions = [s.stats() for s in self._sessions.values()]
        return {
            "count": len(sessions),
            "running": sum(1 for s in sessions if s["state"] == "running"),
            "waiting_approval": sum(1 for s in sessions
                                    if s["state"] == "waiting_approval"),
            "tokens": sum(int(s.get("tokens") or 0) for s in sessions),
            "event_dropped": sum(int(s.get("event_dropped") or 0)
                                 for s in sessions),
            "sessions": sessions,
        }

    async def _publish(self, ev) -> None:
        """把 Session 事件转发到真实 ``EventBus``；总线故障不影响会话。"""
        bus = self._bus
        if bus is None:
            return
        pub = getattr(bus, "publish", None)
        if not callable(pub):
            return
        try:
            res = pub(ev)
            if inspect.isawaitable(res):
                await res
        except Exception:                                        # noqa: BLE001
            _LOG.debug("EventBus 发布失败（不影响会话）", exc_info=True)

    async def _safe_emit(self, session: Session, ev) -> None:
        try:
            await session.emit(ev)
        except Exception:                                        # noqa: BLE001
            _LOG.debug("session=%s 发事件失败", session.session_id,
                       exc_info=True)

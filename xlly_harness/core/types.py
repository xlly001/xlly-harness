# -*- coding: utf-8 -*-
"""Superagent 契约层：标识、状态、节点规格、结果与断点快照。

本模块是 A 模块（契约层）的唯一产物，`core/events.py` 只依赖这里的私有
JSON 收敛工具；B/C/D 模块（事件总线、任务图、会话管理、监控大屏）一律只
依赖本模块与 `core/events.py` 的**公开名字**，不互相 import 内部实现。

约束：
  · 纯标准库，零第三方依赖；
  · 不做平台判断（平台差异只允许出现在 `platforms/`）；
  · `to_dict()` 的产出能被 `json.dumps()` 直接序列化，`from_dict()` 是它的
    逆运算 —— 断点恢复只认纯 JSON，不认 pickle、不认内存对象；
  · 不调用 `run_agent`，不新增任何运行入口（接入点见 `TODO(接入)`）。

兼容策略（向后兼容是硬要求）：
  1. 本文件里的 **每个新增字段都带默认值**，旧快照缺字段时 `from_dict()`
     取默认值，不抛错、不猜语义；
  2. 读到**不认识的顶层键**时收进 `extra`，不丢数据；写回时仍在 `extra`
     下，不冒充已知字段；
  3. `schema_version` 只作标记，读到更高版本也按已知字段尽力解析（降级可读），
     不会因为「前端/新设备先升级」而把旧设备卡死。

事实源：`docs/architecture/superagent-contract-2026-11-07.md`。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum

__all__ = [
    "CONTRACT_VERSION",
    "SessionId",
    "TaskId",
    "TaskState",
    "NodeSpec",
    "TaskResult",
    "SessionState",
    "SessionSnapshot",
]

#: 契约/快照格式版本。新增字段不升版本（向后兼容），删改语义时才 +1。
CONTRACT_VERSION = 1

#: 会话标识（纯字符串，直接落盘/跨设备传递）。
SessionId = str

#: 任务节点标识（纯字符串，DAG 内唯一）。
TaskId = str


class TaskState(str, Enum):
    """单个任务节点的生命周期。

    继承 `str` 是为了让枚举成员直接进 JSON / 事件 payload：
    `json.dumps(TaskState.RUNNING)` 得到 `"running"`，不需要额外编码器。
    """

    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class SessionState(str, Enum):
    """整个会话的生命周期；`WAITING_APPROVAL` 是批准门暂停的唯一合法态。"""

    IDLE = "idle"
    RUNNING = "running"
    WAITING_APPROVAL = "waiting_approval"
    PAUSED = "paused"
    DONE = "done"
    FAILED = "failed"


def _jsonable(value):
    """把值收敛成纯 JSON 形状：Enum -> 值，tuple/set -> list，dict 键转 str。

    只做「形状收敛」，不改语义。遇到无法收敛的对象**直接报错**：契约要求
    `to_dict()` 的结果可被 `json.dumps()` 消费，静默吞掉会让断点恢复写出
    一份看似成功、实际缺字段的快照。
    """
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, Enum):
        return _jsonable(value.value)
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_jsonable(v) for v in value]
    raise TypeError(
        "契约要求纯 JSON 可序列化，%s 不支持（请先转成 str/dict/list）"
        % type(value).__name__)


def _opt_str(value):
    """可选标识：None / 空串统一成 None，其余转 str。"""
    return None if value is None or value == "" else str(value)


def _as_dict(value, field_name):
    """dict 字段的读取：None -> {}；非 dict 显式报错（不把坏数据当空）。"""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise TypeError("%s 必须是 dict，得到 %s"
                        % (field_name, type(value).__name__))
    return dict(value)


def _as_float(value, field_name, default=0.0):
    """时间戳类字段：None -> default；非数值显式报错。"""
    if value is None or value == "":
        return float(default)
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("%s 不是数值：%r" % (field_name, value)) from exc


def _as_int(value, field_name, default=0):
    """计数/版本类字段：None -> default；非整数显式报错。"""
    if value is None or value == "":
        return int(default)
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("%s 不是整数：%r" % (field_name, value)) from exc


def _coerce_enum(enum_cls, value, field_name):
    """把 JSON 里的字符串还原成枚举；值或成员名都接受，非法值显式报错。"""
    if isinstance(value, enum_cls):
        return value
    if isinstance(value, str):
        for member in enum_cls:
            if value == member.value or value.lower() == member.name.lower():
                return member
    raise ValueError("%s 不是合法的 %s：%r"
                     % (field_name, enum_cls.__name__, value))


@dataclass
class NodeSpec:
    """DAG 里的一个节点：只描述「要做什么、依赖谁、允许几次、多久超时」。

    `deps` / `meta` 用 `default_factory` 与 `__post_init__` 归一，避免多个节点
    共享同一个可变默认值（那是 Python 的经典坑）。
    """

    id: TaskId
    prompt: str
    deps: tuple[str, ...] = ()
    max_retries: int = 2
    timeout_s: float | None = None
    meta: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        # JSON 里数组读回来是 list；契约里必须是 tuple（可哈希、可比较、可判等）。
        self.deps = tuple(self.deps or ())
        self.max_retries = int(self.max_retries)
        if self.timeout_s is not None:
            self.timeout_s = float(self.timeout_s)

    def to_dict(self) -> dict:
        """纯 JSON 形状；`deps` 落盘为数组，读回由 `from_dict` 转回 tuple。"""
        return {
            "id": str(self.id or ""),
            "prompt": str(self.prompt or ""),
            "deps": [str(x) for x in self.deps],
            "max_retries": int(self.max_retries),
            "timeout_s": None if self.timeout_s is None else float(self.timeout_s),
            "meta": _jsonable(self.meta),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "NodeSpec":
        """`to_dict()` 的逆运算；缺字段取默认值（向后兼容旧 DAG 描述）。"""
        if not isinstance(data, dict):
            raise TypeError("NodeSpec.from_dict 需要 dict，得到 %s"
                            % type(data).__name__)
        raw_timeout = data.get("timeout_s")
        return cls(
            id=str(data.get("id") or ""),
            prompt=str(data.get("prompt") or ""),
            deps=tuple(data.get("deps") or ()),
            max_retries=_as_int(data.get("max_retries"), "max_retries", 2),
            timeout_s=None if raw_timeout is None
            else _as_float(raw_timeout, "timeout_s"),
            meta=_as_dict(data.get("meta"), "meta"),
        )


@dataclass
class TaskResult:
    """单节点一次执行的最终结果；`attempts` 记录到成功/放弃为止的尝试次数。"""

    task_id: TaskId
    state: TaskState
    output: str = ""
    error: str | None = None
    attempts: int = 1
    started_at: float = 0.0
    ended_at: float = 0.0
    worker: str = ""
    meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        """纯 JSON 形状；可整条塞进 `SessionSnapshot.results[task_id]`。"""
        return {
            "task_id": str(self.task_id or ""),
            "state": _jsonable(self.state),
            "output": str(self.output or ""),
            "error": _opt_str(self.error),
            "attempts": int(self.attempts),
            "started_at": float(self.started_at),
            "ended_at": float(self.ended_at),
            "worker": str(self.worker or ""),
            "meta": _jsonable(self.meta),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "TaskResult":
        """`to_dict()` 的逆运算；旧结果缺 `worker/meta` 时取默认值。"""
        if not isinstance(data, dict):
            raise TypeError("TaskResult.from_dict 需要 dict，得到 %s"
                            % type(data).__name__)
        raw_state = data.get("state")
        if raw_state is None or raw_state == "":
            raw_state = TaskState.PENDING
        return cls(
            task_id=str(data.get("task_id") or ""),
            state=_coerce_enum(TaskState, raw_state, "state"),
            output=str(data.get("output") or ""),
            error=_opt_str(data.get("error")),
            attempts=_as_int(data.get("attempts"), "attempts", 1),
            started_at=_as_float(data.get("started_at"), "started_at"),
            ended_at=_as_float(data.get("ended_at"), "ended_at"),
            worker=str(data.get("worker") or ""),
            meta=_as_dict(data.get("meta"), "meta"),
        )


#: `SessionSnapshot` 的已知顶层键；其余键一律收进 `extra`（不丢数据）。
_SNAPSHOT_KEYS = frozenset({
    "schema_version", "session_id", "state", "created_at", "updated_at",
    "device_id", "epoch", "workspace", "labels", "event_seq",
    "dag", "results", "context", "cursor", "pending_approvals", "error",
    "extra",
})


@dataclass
class SessionSnapshot:
    """断点恢复的完整载体：只装纯 JSON 可表达的状态，不持有运行时对象。

    三块数据的边界（B/C/D 模块按此约定读写）：
      · `dag`         任务图定义：`task_id -> NodeSpec.to_dict()`；
      · `results`     已完成节点：`task_id -> TaskResult.to_dict()`；
      · `cursor`      执行游标：就绪/在跑/已完成的集合与轮次（纯 JSON）；
      · `context`     可续接的会话上下文（钉住结论、摘要等）。

    `dag` / `results` / `context` / `cursor` 的**值**必须是纯 JSON 形状；
    塞了非 JSON 对象会在 `to_dict()` 处显式 `TypeError`，不会写出坏快照。
    """

    session_id: SessionId
    state: SessionState = SessionState.IDLE
    #: 本快照的格式版本：读旧快照时补当前值，读到更高版本时**原样保留**，写回不降级。
    schema_version: int = CONTRACT_VERSION
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    #: 最近一次推进/写入该会话的设备标识（`agents_lang` 的 device_id 口径）。
    device_id: str = ""
    #: 会话接管代数（fencing token）：交棒时 +1；拒绝旧设备回写的逻辑在 C 模块。
    epoch: int = 1
    #: 会话归属工作区：会话隔离的第一维度（空串表示未绑定）。
    workspace: str = ""
    #: 会话隔离的附加维度（tenant / user / project / thread…），键值均为字符串。
    labels: dict = field(default_factory=dict)
    #: 已消费到的最后一个事件 `Event.seq`；恢复时从 `event_seq + 1` 续播。
    event_seq: int = 0
    #: 任务图定义：`task_id -> NodeSpec.to_dict()`。
    dag: dict = field(default_factory=dict)
    #: 已完成节点：`task_id -> TaskResult.to_dict()`，恢复时不必重跑。
    results: dict = field(default_factory=dict)
    #: 可续接的会话上下文（由 agent 侧决定内容，契约层只保证可 JSON 往返）。
    context: dict = field(default_factory=dict)
    #: 执行游标：就绪/在跑/已完成集合与轮次。
    cursor: dict = field(default_factory=dict)
    #: 待批准项：`approval_id -> 描述`，恢复后监控界面可重建批准门。
    pending_approvals: dict = field(default_factory=dict)
    #: `FAILED` 的终止原因；其余状态为 None。
    error: str | None = None
    #: 前向兼容容器：读到不认识的顶层键收在这里，写回时仍在 `extra` 下。
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        """纯 JSON 形状；字段顺序即落盘顺序，便于人眼比对断点文件。"""
        return {
            "schema_version": int(self.schema_version),
            "session_id": str(self.session_id or ""),
            "state": _jsonable(self.state),
            "created_at": float(self.created_at),
            "updated_at": float(self.updated_at),
            "device_id": str(self.device_id or ""),
            "epoch": int(self.epoch),
            "workspace": str(self.workspace or ""),
            "labels": _jsonable(self.labels),
            "event_seq": int(self.event_seq),
            "dag": _jsonable(self.dag),
            "results": _jsonable(self.results),
            "context": _jsonable(self.context),
            "cursor": _jsonable(self.cursor),
            "pending_approvals": _jsonable(self.pending_approvals),
            "error": _opt_str(self.error),
            "extra": _jsonable(self.extra),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "SessionSnapshot":
        """`to_dict()` 的逆运算；旧快照缺字段取默认值，坏 `state` 显式报错。"""
        if not isinstance(data, dict):
            raise TypeError("SessionSnapshot.from_dict 需要 dict，得到 %s"
                            % type(data).__name__)
        raw_state = data.get("state")
        if raw_state is None or raw_state == "":
            raw_state = SessionState.IDLE
        # 未知顶层键不丢：先收未知键，再合并显式 `extra`（显式优先）。
        extra = {k: v for k, v in data.items() if k not in _SNAPSHOT_KEYS}
        extra.update(_as_dict(data.get("extra"), "extra"))
        return cls(
            session_id=str(data.get("session_id") or ""),
            state=_coerce_enum(SessionState, raw_state, "state"),
            schema_version=_as_int(data.get("schema_version"), "schema_version",
                                   CONTRACT_VERSION),
            created_at=_as_float(data.get("created_at"), "created_at"),
            updated_at=_as_float(data.get("updated_at"), "updated_at"),
            device_id=str(data.get("device_id") or ""),
            epoch=_as_int(data.get("epoch"), "epoch", 1),
            workspace=str(data.get("workspace") or ""),
            labels=_as_dict(data.get("labels"), "labels"),
            event_seq=_as_int(data.get("event_seq"), "event_seq", 0),
            dag=_as_dict(data.get("dag"), "dag"),
            results=_as_dict(data.get("results"), "results"),
            context=_as_dict(data.get("context"), "context"),
            cursor=_as_dict(data.get("cursor"), "cursor"),
            pending_approvals=_as_dict(data.get("pending_approvals"),
                                       "pending_approvals"),
            error=_opt_str(data.get("error")),
            extra=extra,
        )


# TODO(接入): C 模块（core/session_manager.py）在会话落盘/恢复时调用
#   SessionSnapshot.to_dict()/from_dict()，并用 NodeSpec.from_dict /
#   TaskResult.from_dict 重建 dag 与 results；本层不调用 run_agent，
#   不新增任何运行入口。

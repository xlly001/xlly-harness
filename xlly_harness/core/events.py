# -*- coding: utf-8 -*-
"""Superagent 事件契约：统一事件外壳 + 5 个固定 kind 的子类。

分工（重要）：
  · 本模块**只定义数据结构与 JSON 往返**；
  · `EventBus` 本体由 B 模块在 `core/event_bus.py` 实现，本模块不提供、
    也不做转发壳。它的对外签名只登记在
    `docs/architecture/superagent-contract-2026-11-07.md`：

        async publish(ev)                      # 入队一条事件
        subscribe(kind_or_star, handler) -> token   # "*" 表示全订阅
        unsubscribe(token)                     # 幂等注销

  · `seq` 由发布方（EventBus）单调分配，`ts` 缺省取当前时间；
  · 事件发出后视为**不可变**：落盘、重放、跨设备传输一律走 `to_dict()`，
    `payload` 必须是纯 JSON 形状（Enum 会自动收敛成它的值）。

扩展与兼容：
  · 新增事件语义优先放进 `payload`（它就是事件的扩展袋），不要动顶层字段；
  · 顶层字段只做「所有事件都需要的信封」；新增顶层字段必须带默认值，
    旧事件缺该字段时 `from_dict()` 取默认值；
  · 读到不认识的顶层键按「忽略」处理（事件是日志，重放时不改写历史形状）。

约束：纯标准库、零第三方依赖、无平台判断、不新增运行入口。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from .types import SessionId, TaskId, _jsonable, _opt_str

__all__ = [
    "Event",
    "TokenEvent",
    "ToolCallEvent",
    "ApprovalRequestEvent",
    "TaskStateEvent",
    "SessionStateEvent",
]


@dataclass
class Event:
    """所有事件的公共外壳；子类只固定 `kind`，不额外加字段。

    `session_id` / `task_id` / `parent_id` 允许为空：会话级事件没有 task，
    根事件没有 parent。`seq` 为 0 表示「尚未由总线编号」。
    `device_id` 记录发布设备，用于跨设备因果排序与排障。
    """

    kind: str = ""
    session_id: SessionId = ""
    task_id: TaskId | None = None
    parent_id: str | None = None
    ts: float = field(default_factory=time.time)
    seq: int = 0
    payload: dict = field(default_factory=dict)
    device_id: str = ""

    def __post_init__(self) -> None:
        # 空 id 与 None 统一：契约里只有「没有」和「有」，没有空串这种第三态。
        self.kind = str(self.kind or "")
        self.session_id = str(self.session_id or "")
        self.task_id = _opt_str(self.task_id)
        self.parent_id = _opt_str(self.parent_id)
        self.ts = float(self.ts)
        self.seq = int(self.seq)
        self.payload = dict(self.payload or {})
        self.device_id = str(self.device_id or "")

    def to_dict(self) -> dict:
        """纯 JSON 形状（可直接 `json.dumps`），字段顺序固定。"""
        return {
            "kind": str(self.kind or ""),
            "session_id": str(self.session_id or ""),
            "task_id": _opt_str(self.task_id),
            "parent_id": _opt_str(self.parent_id),
            "ts": float(self.ts),
            "seq": int(self.seq),
            "payload": _jsonable(self.payload),
            "device_id": str(self.device_id or ""),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Event":
        """`to_dict()` 的逆运算。

        在基类上调用时按 `kind` 还原成对应子类（未知 kind 保持基类，不丢事件）；
        在子类上调用时只认该子类，不会降级成基类。
        缺 `device_id` / `seq` / `ts` 的旧事件按默认值读取。
        """
        if not isinstance(data, dict):
            raise TypeError("Event.from_dict 需要 dict，得到 %s"
                            % type(data).__name__)
        kind = str(data.get("kind") or "")
        target = cls
        if cls is Event:
            target = _EVENT_KINDS.get(kind, Event)
        if not kind:
            # 缺 kind 时回落到该类的固定 kind（子类不会被写成空 kind）。
            kind = str(target.__dataclass_fields__["kind"].default or "")
        return target(
            kind=kind,
            session_id=str(data.get("session_id") or ""),
            task_id=_opt_str(data.get("task_id")),
            parent_id=_opt_str(data.get("parent_id")),
            ts=float(data.get("ts") or 0.0),
            seq=int(data.get("seq") or 0),
            payload=dict(data.get("payload") or {}),
            device_id=str(data.get("device_id") or ""),
        )


@dataclass
class TokenEvent(Event):
    """模型增量输出；`payload` 约定键 `text`（该次增量文本）。"""

    kind: str = "token"


@dataclass
class ToolCallEvent(Event):
    """一次工具调用；`payload` 约定键 `tool` / `args` / `ok` / `result`。"""

    kind: str = "tool_call"


@dataclass
class ApprovalRequestEvent(Event):
    """等待人工批准；`payload` 约定键 `action` / `detail` / `approval_id`。"""

    kind: str = "approval_request"


@dataclass
class TaskStateEvent(Event):
    """节点状态迁移；`payload` 约定键 `state`（`TaskState` 值）/ `attempts`。"""

    kind: str = "task_state"


@dataclass
class SessionStateEvent(Event):
    """会话状态迁移；`payload` 约定键 `state`（`SessionState` 值）/ `reason`。"""

    kind: str = "session_state"


#: kind -> 子类。只登记契约里的 5 种；新增 kind 必须同步契约文档。
_EVENT_KINDS = {
    "token": TokenEvent,
    "tool_call": ToolCallEvent,
    "approval_request": ApprovalRequestEvent,
    "task_state": TaskStateEvent,
    "session_state": SessionStateEvent,
}


# TODO(接入): B 模块（core/event_bus.py）在 publish 时分配单调 seq、填 device_id，
#   并把 TaskStateEvent / SessionStateEvent 同步进 SessionSnapshot.event_seq；
#   本层只定义形状，不发布事件、不持有总线。

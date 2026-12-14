"""内核编排件：唯一派发接口（T3）。

[2026-11-07 A] 追加 Superagent 契约层重导出（只在文件末尾追加，未动 `dispatch`）：

    from xlly_harness.core import SessionSnapshot, TokenEvent

契约事实源：`docs/architecture/superagent-contract-2026-11-07.md`。
`EventBus` 由模块 C 落在 `core/event_bus.py`，本包此处**不**提供它。
"""

from .events import (
    ApprovalRequestEvent,
    Event,
    SessionStateEvent,
    TaskStateEvent,
    TokenEvent,
    ToolCallEvent,
)
from .types import (
    CONTRACT_VERSION,
    NodeSpec,
    SessionId,
    SessionSnapshot,
    SessionState,
    TaskId,
    TaskResult,
    TaskState,
)

__all__ = [
    "ApprovalRequestEvent",
    "CONTRACT_VERSION",
    "Event",
    "NodeSpec",
    "SessionId",
    "SessionSnapshot",
    "SessionState",
    "SessionStateEvent",
    "TaskId",
    "TaskResult",
    "TaskState",
    "TaskStateEvent",
    "TokenEvent",
    "ToolCallEvent",
]

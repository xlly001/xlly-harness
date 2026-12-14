"""Goal Mode（目标模式）：不限步数的自主目标执行。

入口：/goal "你的目标"

与 agents/autopilot.py 的关系：
  autopilot 负责「目标 -> 步骤 -> 逐步执行」的执行原语；
  goal_mode 在其上加「状态机 + 熔断 + 目标级独立验证 + 不限步循环」。

状态机：GOAL_IN_PROGRESS / GOAL_VERIFYING / GOAL_COMPLETED /
        GOAL_FAILED / GOAL_PAUSED
"""
from __future__ import annotations

from .state import (  # noqa: F401
    GOAL_IN_PROGRESS,
    GOAL_VERIFYING,
    GOAL_COMPLETED,
    GOAL_FAILED,
    GOAL_PAUSED,
    ALL_STATES,
    TRANSITIONS,
    can_transition,
    validate_transition,
    state_path,
    new_state,
    load_state,
    save_state,
    record,
    note,
    set_state,
    note_step_tokens,
    atomic_write_json,
    read_json,
    list_goal_states,
)
from .guard import (  # noqa: F401
    GoalModeError,
    InvalidTransitionError,
    BudgetExceededError,
    WorkspaceSecurityError,
    SecurityInterceptError,
    EvidenceError,
    DEFAULT_MAX_TOKENS,
    DEFAULT_MAX_SECONDS,
    DEFAULT_MAX_CONSEC_FAILS,
    DEFAULT_MAX_STEP_TOKENS,
    DEFAULT_RETRY_TOKENS,
    DEFAULT_REROUTE_MIN_TOKENS,
    limits,
    estimate_tokens,
    check,
    check_step,
    warn,
    warn_step,
)
# [2026-10-11] 账本与成本策略：一次 run 一份可核对的账单（manifest / run_start /
# run_end / usage_source），单步预算与换路收窄策略。
from . import ledger  # noqa: F401
from . import policy  # noqa: F401
# [2026-10-13 融合] 证据核查与工作区沙盒：原来这两个模块**只被测试引用过**，
# 现在接进生产链路（engine 用 evidence 到盘上取证、safety/permission 用
# sandbox 拦越界工具调用）。
from . import evidence  # noqa: F401
from . import sandbox  # noqa: F401

__version__ = "0.2.0"

__all__ = [
    "GOAL_IN_PROGRESS", "GOAL_VERIFYING", "GOAL_COMPLETED",
    "GOAL_FAILED", "GOAL_PAUSED", "ALL_STATES",
    "state_path", "new_state", "load_state", "save_state", "record", "note",
    "set_state", "note_step_tokens",
    # [2026-10-13 融合] 状态转移表 + 原子落盘（原 agent_goal_mode 的
    # state_machine.TRANSITIONS 与 atomic.py）
    "TRANSITIONS", "can_transition", "validate_transition",
    "atomic_write_json", "read_json", "list_goal_states",
    # [2026-10-13 融合] 异常族（原 agent_goal_mode/errors.py）
    "GoalModeError", "InvalidTransitionError", "BudgetExceededError",
    "WorkspaceSecurityError", "SecurityInterceptError", "EvidenceError",
    "DEFAULT_MAX_TOKENS", "DEFAULT_MAX_SECONDS", "DEFAULT_MAX_CONSEC_FAILS",
    "DEFAULT_MAX_STEP_TOKENS", "DEFAULT_RETRY_TOKENS", "DEFAULT_REROUTE_MIN_TOKENS",
    "limits", "estimate_tokens", "check", "check_step", "warn", "warn_step",
    "ledger", "policy", "evidence", "sandbox",
    "run", "resume", "understand", "render_understanding", "mark_interrupted",
]


def run(goal_text: str, **kw):
    """延迟导入引擎，避免 import 期拉起 orchestrator 造成循环依赖。"""
    from .engine import run_goal
    return run_goal(goal_text, **kw)


def resume(goal_id: str = "", **kw):
    from .engine import resume_goal
    return resume_goal(goal_id, **kw)


# [2026-10-09] 把三段式的其余公开入口一并收进包 API：
# understand（先理解）/ render_understanding（给人看）/ mark_interrupted（中断落 PAUSED）。
# 以前 CLI 直接 import .engine，包这层 API 反而没人用 —— 等于两套入口。
def understand(goal_text: str, **kw):
    from .engine import understand as _u
    return _u(goal_text, **kw)


def render_understanding(u: dict) -> str:
    from .engine import render_understanding as _r
    return _r(u)


def mark_interrupted(reason: str = "用户中断（Ctrl+C）", goal_id: str = "") -> dict:
    """中断落 PAUSED。给了 goal_id 就只处理该目标（状态里是别的目标时不写盘）。"""
    from .engine import mark_interrupted as _m
    return _m(reason, goal_id)

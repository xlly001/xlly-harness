"""Goal Mode 熔断守卫（Guard）。

[2026-10-02 新增] 四道闸：最大 Token / 最长运行时间 / 最大连续失败 / 最大步数。
逼近阈值先 warn 汇报，超过即停（PAUSED），绝不无脑烧 token。

阈值可从 config 读（GOAL_MAX_TOKENS 等），读不到用默认。

[2026-10-13 融合] 本模块同时收编目标模式的**异常族**（原
`agent_goal_mode/errors.py`）。理由：下面三件事是同一层语义 —— "必须让上层
停下来做决定"（预算触顶 / 越权拦截 / 调用序非法），上层要靠**类型**分流，
而不是把三种处置方式塞进一个 ValueError 里靠猜。放在 guard 而不是新开
errors.py，是因为 guard 不 import 本包任何其他模块（无环），state 与 sandbox
都能安全地从这里取用。
"""
from __future__ import annotations

import time
from typing import List, Optional


# ── 异常族（[2026-10-13 融合] 原 agent_goal_mode/errors.py）────────────
class GoalModeError(Exception):
    """本引擎所有异常的基类。捕获它 = 捕获 goal_mode 抛出的全部业务异常。"""


class InvalidTransitionError(GoalModeError):
    """状态机收到当前状态不允许的转移。

    这是**编程错误**（调用序写错了），不是运行时环境问题，所以不提供"自动
    纠正"，直接抛，让它尽早暴露 —— 状态能写进任意字符串时，"已完成又回到进行
    中"这种错位不会报错，只会让熔断计数与续跑判断全部错位。
    """

    def __init__(self, current: str, target: str,
                 allowed: Optional[List[str]] = None) -> None:
        self.current = str(current)
        self.target = str(target)
        self.allowed = list(allowed or [])
        allowed_text = "、".join(self.allowed) if self.allowed else "（无出边，终态）"
        super().__init__(
            "状态 {0!r} 不能直接转到 {1!r}；允许转到：{2}".format(
                self.current, self.target, allowed_text)
        )


class BudgetExceededError(GoalModeError):
    """预算被击穿（全局或单步）。

    约定：抛出前调用方必须已经把状态落盘；抛出后**严禁自动重试**，
    必须等用户显式批准（`/goal resume`）或提额。
    """

    def __init__(self, used: int, limit: int, step_id: str = "") -> None:
        self.used = int(used or 0)
        self.limit = int(limit or 0)
        self.step_id = str(step_id or "")
        where = "（步骤 {0}）".format(self.step_id) if self.step_id else ""
        super().__init__(
            "预算超限{0}：已用 {1} tokens，上限 {2}；状态已落盘，"
            "需显式批准后才能继续".format(where, self.used, self.limit)
        )


class WorkspaceSecurityError(GoalModeError):
    """工作区沙盒拦截了一次越界操作。

    只读越界（例如遍历到沙盒外）和写越界都由它表示；detail 带违规路径与命中
    的规则名，便于审计。
    """

    def __init__(self, path: str, rule: str) -> None:
        self.path = str(path)
        self.rule = str(rule)
        super().__init__("越界操作被拦截：{0!r} 触犯规则 {1!r}".format(self.path, self.rule))


class SecurityInterceptError(WorkspaceSecurityError):
    """沙盒越权拦截（WorkspaceSandbox 专用）。

    [2026-10-13 修] 原来它只继承 Exception，于是调用方一句 `except Exception`
    就把越权拦截当普通失败吞掉、继续往下跑。现在归进异常族：`except
    WorkspaceSecurityError` / `except GoalModeError` 都能接住。

    字段兼容：保留旧名 `.target`（= path）与 `.detail`。
    """

    def __init__(self, path: str, rule: str, detail: str = "") -> None:
        self.path = str(path)
        self.rule = str(rule)
        self.target = str(path)          # 旧字段名，保持向后兼容
        self.detail = str(detail or "")
        text = "沙盒拦截：{0!r} 触犯规则 {1!r}".format(path, rule)
        if self.detail:
            text = "{0}（{1}）".format(text, self.detail)
        GoalModeError.__init__(self, text)


class EvidenceError(GoalModeError):
    """证据核查失败：自报完成，但拿不出能站住脚的证据。

    处置约定：不判完成，落 PAUSED（可 /goal resume 补证据）。
    """

    def __init__(self, task_id: str, reason: str,
                 missing: Optional[List[str]] = None) -> None:
        self.task_id = str(task_id or "")
        self.reason = str(reason or "")
        self.missing = list(missing or [])
        super().__init__("任务 {0!r} 证据不足：{1}".format(self.task_id, self.reason))


DEFAULT_MAX_TOKENS = 500_000
DEFAULT_MAX_SECONDS = 7200        # 2 小时
DEFAULT_MAX_CONSEC_FAILS = 5
DEFAULT_MAX_STEPS = 200
# [2026-11-09 新增·自主动作硬护栏] 单会话累计工具调用次数阀。
# 与 token/时间不同，这个计数**不依赖模型报告用量**：宿主每轮把 meta["tools"]
# 累加进 st["tool_calls"]，因此服务端/CLI/TUI 三条路径口径一致。
DEFAULT_MAX_TOOL_CALLS = 500

# [2026-10-11 新增·单步闸]
# 「单步」= 该 /goal 拆解步骤内**所有**模型调用、工具轮次与重试的累计消耗。
# 这道闸必须先于全局 500k 熔断触发，否则一次端到端 /goal 会一路烧到 500k
# 才停（实测就是 0/0 完成 + GOAL_PAUSED）。见 goal_mode/policy.py 的口径说明。
DEFAULT_MAX_STEP_TOKENS = 125_000
DEFAULT_RETRY_TOKENS = 10_000
DEFAULT_REROUTE_MIN_TOKENS = 20_000


def limits() -> dict:
    """从 config 动态读阈值，回退默认。"""
    def _get(name, default):
        try:
            from .. import config
            v = getattr(config, name, default)
            v = int(v or default)
            return v if v > 0 else default
        except Exception:
            return default
    return {
        "max_tokens": _get("GOAL_MAX_TOKENS", DEFAULT_MAX_TOKENS),
        "max_seconds": _get("GOAL_MAX_SECONDS", DEFAULT_MAX_SECONDS),
        "max_consec_fails": _get("GOAL_MAX_CONSEC_FAILS", DEFAULT_MAX_CONSEC_FAILS),
        "max_steps": _get("GOAL_MAX_STEPS", DEFAULT_MAX_STEPS),
        "max_tool_calls": _get("GOAL_MAX_TOOL_CALLS", DEFAULT_MAX_TOOL_CALLS),
        "max_step_tokens": _get("GOAL_MAX_STEP_TOKENS", DEFAULT_MAX_STEP_TOKENS),
        "retry_tokens": _get("GOAL_RETRY_TOKENS", DEFAULT_RETRY_TOKENS),
        "reroute_min_tokens": _get("GOAL_REROUTE_MIN_TOKENS",
                                   DEFAULT_REROUTE_MIN_TOKENS),
    }


def _gate_text(key: str, fallback: str, **kw) -> str:
    """取多语言闸门文案；i18n 不可用时退回内置中文，绝不因文案层故障漏闸。"""
    try:
        from ..i18n import t as _t
        return _t(key, **kw)
    except Exception:                                            # noqa: BLE001
        try:
            return fallback.format(**kw)
        except Exception:                                        # noqa: BLE001
            return fallback


def check_step(st: dict, step_tokens=None) -> str:
    """单步闸：这一步的**累计**消耗是否触顶。返回原因，空串表示安全。

    [2026-10-11 新增] 口径见 policy.py：这一步内所有模型调用 / 工具轮次 /
    重试都算在一起 —— 拆成多次小调用也绕不过去。
    调用顺序铁律：engine 每个事件先 check_step()，再 check()（全局）。
    """
    lim = limits()
    budget = int(lim.get("max_step_tokens") or 0)
    if budget <= 0:
        return ""
    if step_tokens is None:
        try:
            step_tokens = (st.get("step_tokens") or {}).get("tokens") or 0
        except Exception:
            step_tokens = 0
    try:
        spent = int(step_tokens or 0)
    except (TypeError, ValueError):
        spent = 0
    if spent >= budget:
        return ("单步累计 token 达上限 %d（该步已用 %d，含所有模型调用、工具轮次与重试）"
                % (budget, spent))
    return ""


def warn_step(st: dict, step_tokens=None, ratio: float = 0.8) -> str:
    """单步闸的预警（默认 80%）。"""
    lim = limits()
    budget = int(lim.get("max_step_tokens") or 0)
    if budget <= 0:
        return ""
    if step_tokens is None:
        try:
            step_tokens = (st.get("step_tokens") or {}).get("tokens") or 0
        except Exception:
            step_tokens = 0
    try:
        spent = int(step_tokens or 0)
    except (TypeError, ValueError):
        spent = 0
    if spent >= budget * ratio:
        return "逼近单步熔断：本步已用 %.0f%%（%d/%d）" % (
            100.0 * spent / budget, spent, budget)
    return ""


def estimate_tokens(text) -> int:
    """粗估 token：偏保守，1.5 字符 ≈ 1 token。"""
    return int(len(str(text or "")) / 1.5)


def _elapsed(st: dict) -> float:
    try:
        return time.time() - float(st.get("started_at") or time.time())
    except Exception:
        return 0.0


def tripped(st: dict):
    """是否触顶：返回 (gate, 原因)；安全时 ("", "")。

    [2026-11-09 新增] 把「文案」与「稳定 gate 名」拆开：停止记录/事件流要写
    ``tool_calls`` / ``consec_fails`` 这类可检索的英文名，不能依赖中文匹配。
    """
    if not isinstance(st, dict):
        return "", ""
    lim = limits()
    if int(st.get("tokens") or 0) >= lim["max_tokens"]:
        return "max_tokens", "达到最大 Token 消耗 %d" % lim["max_tokens"]
    if _elapsed(st) >= lim["max_seconds"]:
        return "max_seconds", "达到最大运行时间 %ds" % lim["max_seconds"]
    _fails = int(st.get("consec_fails") or 0)
    if _fails >= lim["max_consec_fails"]:
        return "consec_fails", _gate_text(
            "goal.gate.consec_fails",
            "已因连续失败达到 {limit} 次停止（当时已连续 {used} 次）",
            limit=lim["max_consec_fails"], used=_fails)
    if int(st.get("steps_executed") or 0) >= lim["max_steps"]:
        return "max_steps", "达到最大步数 %d" % lim["max_steps"]
    _tools = int(st.get("tool_calls") or 0)
    if _tools >= lim["max_tool_calls"]:
        return "tool_calls", _gate_text(
            "goal.gate.tool_calls",
            "已因达到单会话工具调用上限 {limit} 次停止（当时已用 {used} 次）",
            limit=lim["max_tool_calls"], used=_tools)
    return "", ""


def check(st: dict) -> str:
    """是否触顶。返回超限原因，空串表示安全。

    注意：**单步闸不在本函数里**（它要看的是"当前这一步骤的累计"，
    不是全局状态）。调用方必须按 check_step() -> check() 的顺序来，
    保证单步闸先于全局 500k 熔断触发。
    """
    return tripped(st)[1]


def warn(st: dict, ratio: float = 0.8) -> str:
    """逼近阈值（默认 80%）时给预警，返回提示文本，未逼近返回空串。"""
    if not isinstance(st, dict):
        return ""
    lim = limits()
    msgs = []
    if int(st.get("tokens") or 0) >= lim["max_tokens"] * ratio:
        msgs.append("Token 已用 %.0f%%" % (100 * st["tokens"] / lim["max_tokens"]))
    if _elapsed(st) >= lim["max_seconds"] * ratio:
        msgs.append("时间已过 %.0f%%" % (100 * _elapsed(st) / lim["max_seconds"]))
    if int(st.get("consec_fails") or 0) >= lim["max_consec_fails"] - 1:
        msgs.append("连续失败 %d 次" % st["consec_fails"])
    return "逼近熔断：" + "，".join(msgs) if msgs else ""

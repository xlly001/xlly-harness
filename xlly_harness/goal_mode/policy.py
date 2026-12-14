"""Goal Mode 的成本策略：单步预算、低成本重试、换路收窄。

[2026-10-11 新增] 三件事，都是那次 500k 事故的直接对策：

1. **单步预算（默认 125000）**
   「单步」= 该 /goal 拆解步骤内**所有**模型调用、工具轮次、重试的累计消耗，
   不是单次模型调用。调用前用估算先拦一道，调用后用真实 usage 核一道。
   累计超上限就硬中断这一步（由 engine 落 PAUSED + run_end），
   而且这道闸必须**先于**全局 500k 熔断触发。
   禁止"拆成多个小调用绕过"：累计口径挂在步骤上，拆成多少次调用都算一起。

2. **失败先低成本重试（默认单次 ≤10000）**
   某步失败先在同一步内重试，重试必须更便宜：换更硬的格式约束、砍上下文、
   降输出要求。每次重试有独立 attempt 和 token 上限；连续低成本重试都失败，
   才允许换路。禁止失败后直接退化成单步烧大钱。

3. **换路只许收窄**
   验证失败时的重排只能换成更低成本、更小范围、可验收的子目标；
   步数不许增长、任务总量不许膨胀；换路前必须检查剩余预算，
   预算不足就直接暂停并报告（原因/旧目标/新目标/预算余量全部入账）。
"""
from __future__ import annotations

# 默认值：可被 config.GOAL_MAX_STEP_TOKENS / GOAL_RETRY_TOKENS /
# GOAL_REROUTE_MIN_TOKENS 覆盖（config.apply 会读 config.toml 的 [agent] 节）。
DEFAULT_STEP_TOKEN_BUDGET = 125_000
DEFAULT_RETRY_TOKEN_BUDGET = 10_000
DEFAULT_REROUTE_MIN_TOKENS = 20_000

# 调用前预估时给出的输出预留（估算，不是真实用量）
OUTPUT_RESERVE = 4_000
RETRY_OUTPUT_RESERVE = 1_000
# 重试时把前置结果上下文砍到这么短（原来 1200 字符）
RETRY_CONTEXT_CHARS = 300
# 换路允许的最大步数增长倍率：不许超过旧计划
REROUTE_MAX_STEP_RATIO = 1.0
# 换路允许的任务总量膨胀倍率（旧任务总字符 -> 新任务总字符）
REROUTE_MAX_TEXT_RATIO = 1.2

RETRY_HARDENING = """
【这已是第 {attempt} 次尝试 —— 换更硬的格式约束，成本必须比上次更低】
- 直接给结果，不要过程叙述、不要复述任务、不要解释你打算怎么做。
- 输出不超过 {max_out} 字；有多个结论就一行一条。
- 如果确实做不到，**第一行**只写：NOT DONE: <一句话缺什么>。
- 不要调用非必需的工具，不要重跑已经跑过的步骤。
"""


def _cfg_int(name, default):
    """读配置，读不到/非法就回退默认（0 视为未配置，回退默认）。"""
    try:
        from .. import config as _c
        v = int(getattr(_c, name, default) or default)
        return v if v > 0 else default
    except Exception:
        return default


def limits() -> dict:
    """单步/重试/换路三个阈值。"""
    return {
        "step_token_budget": _cfg_int("GOAL_MAX_STEP_TOKENS",
                                      DEFAULT_STEP_TOKEN_BUDGET),
        "retry_token_budget": _cfg_int("GOAL_RETRY_TOKENS",
                                       DEFAULT_RETRY_TOKEN_BUDGET),
        "reroute_min_tokens": _cfg_int("GOAL_REROUTE_MIN_TOKENS",
                                       DEFAULT_REROUTE_MIN_TOKENS),
    }


def estimate_text_tokens(text) -> int:
    """粗估 token（1.5 字符 ≈ 1 token，偏保守）。**仅用于事前拦截。**"""
    try:
        return int(len(str(text or "")) / 1.5)
    except Exception:
        return 0


def retry_task(base_task: str, attempt: int, max_out: int = 600) -> str:
    """把原任务改写成"更硬的格式约束"版本（低成本重试用）。"""
    return str(base_task or "") + RETRY_HARDENING.format(
        attempt=int(attempt or 2), max_out=int(max_out or 600))


def step_precheck(spent: int, estimate: int, budget: int) -> tuple:
    """调用前：估算值 + 已花 >= 上限就不许发这次调用。返回 (ok, why)。"""
    if not budget or int(budget) <= 0:
        return True, ""
    if int(spent or 0) + int(estimate or 0) >= int(budget):
        return False, ("单步预算闸（调用前拦截）：已用 %d + 预估本次 %d >= 上限 %d"
                       % (int(spent or 0), int(estimate or 0), int(budget)))
    return True, ""


def retry_precheck(spent: int, estimate: int, budget: int) -> tuple:
    """调用前：这次重试自己的上限（默认 10000）。"""
    if not budget or int(budget) <= 0:
        return True, ""
    if int(spent or 0) + int(estimate or 0) >= int(budget):
        return False, ("低成本重试预算闸（调用前拦截）：已用 %d + 预估 %d >= 上限 %d"
                       % (int(spent or 0), int(estimate or 0), int(budget)))
    return True, ""


def step_postcheck(step_total: int, budget: int) -> tuple:
    """调用后：这一步累计（含重试/工具轮次）是否触顶。返回 (ok, why)。"""
    if not budget or int(budget) <= 0:
        return True, ""
    if int(step_total or 0) >= int(budget):
        return False, ("单步累计 token 达上限 %d（该步已用 %d，含本次所有模型调用、"
                       "工具轮次与重试）" % (int(budget), int(step_total or 0)))
    return True, ""


def retry_postcheck(attempt_total: int, budget: int) -> tuple:
    """调用后：单次低成本重试是否超了自己的上限。"""
    if not budget or int(budget) <= 0:
        return True, ""
    if int(attempt_total or 0) > int(budget):
        return False, ("低成本重试超上限：本次 %d > %d"
                       % (int(attempt_total or 0), int(budget)))
    return True, ""


def estimate_plan(steps) -> int:
    """换路前对候选计划的成本粗估（只用于判断预算够不够）。"""
    total = 0
    for s in steps or []:
        if isinstance(s, dict):
            total += estimate_text_tokens(s.get("task") or s.get("title") or "")
        else:
            total += estimate_text_tokens(s)
    return total


def can_reroute(remaining: int, plan_estimate: int, min_remaining: int) -> tuple:
    """换路前的预算检查：剩余预算不够就不许继续烧。返回 (ok, why)。"""
    rem = int(remaining or 0)
    need = int(min_remaining or 0)
    if need > 0 and rem < need:
        return False, ("换路前预算检查未通过：剩余 %d token < 换路门槛 %d，"
                       "已暂停而不是继续烧" % (rem, need))
    if int(plan_estimate or 0) > rem:
        return False, ("换路前预算检查未通过：候选计划预估 %d > 剩余 %d"
                       % (int(plan_estimate or 0), rem))
    return True, ""


def _task_len(s: dict) -> int:
    return len(str(s.get("task") or s.get("title") or ""))


def scope_ok(old_steps, new_steps, failed_step=None) -> tuple:
    """换路只许收窄：步数不许增长，任务总量不许膨胀。

    这是对"验证失败后自动扩大到『补齐可观测性埋点』这种大任务"的硬拦：
    新计划的步数不得超过旧计划，新计划的任务文本总量不得超过旧的 1.2 倍。
    """
    old = [s for s in (old_steps or []) if isinstance(s, dict)]
    new = [s for s in (new_steps or []) if isinstance(s, dict)]
    if not new:
        return False, "换路候选计划为空（不许把失败步骤悄悄删掉）"
    if old:
        cap = max(1, int(len(old) * REROUTE_MAX_STEP_RATIO))
        if len(new) > cap:
            return False, ("换路范围扩大：新计划 %d 步 > 旧计划 %d 步"
                           % (len(new), len(old)))
        old_txt = sum(_task_len(s) for s in old) or 1
        new_txt = sum(_task_len(s) for s in new)
        if new_txt > old_txt * REROUTE_MAX_TEXT_RATIO:
            return False, ("换路范围膨胀：新计划任务文本 %d 字 > 旧计划 %d 字的 %.1f 倍"
                           % (new_txt, old_txt, REROUTE_MAX_TEXT_RATIO))
    if isinstance(failed_step, dict):
        f_len = _task_len(failed_step)
        for s in new:
            if f_len and _task_len(s) > max(600, int(f_len * 1.5)):
                return False, ("换路范围膨胀：单个新步骤任务 %d 字远超原失败步骤 %d 字"
                               % (_task_len(s), f_len))
    return True, ""


def reroute_record(failed_step, old_steps, new_steps, remaining, plan_estimate,
                   ok, reason) -> dict:
    """换路决策记录（原因 / 旧目标 / 新目标 / 预算余量），供账本与目标日志用。"""
    def _titles(steps):
        return [str((s or {}).get("title") or "")[:60]
                for s in (steps or []) if isinstance(s, dict)]
    return {
        "kind": "reroute",
        "accepted": bool(ok),
        "reason": str(reason or ""),
        "old_goal": str((failed_step or {}).get("title") or "")[:120],
        "old_steps": _titles(old_steps),
        "new_goal": _titles(new_steps),
        "budget_remaining": int(remaining or 0),
        "plan_estimate": int(plan_estimate or 0),
    }


def validate_budget(limits=None, guard_limits=None) -> list:
    """检查预算配置是否自洽。返回问题描述列表，空列表 = 没问题。

    [2026-10-22 新增] 起因：本机 config.toml 里 goal_max_step_tokens 配成了
    2000000，而全局 goal_max_tokens 是 500000。policy 的整个设计前提是
    「单步闸先于全局熔断触发」（见本文件顶部第 1 条），单步预算比全局还大时
    这个前提直接不成立——等于单步闸失效，只剩全局熔断兜底。

    这里**只检测不修改**：用户显式配的值可能有他的理由（比如故意要放宽），
    悄悄夹取反而更危险（他不知道自己配的没生效）。

    **必须在 apply_preset() 之后调用**（2026-10-22 教训）：
    完整启动顺序是 load -> apply -> apply_preset -> apply。
    如果只走到 apply，拿到的还是 toml 值 + 模块默认值——config.toml 里写了
    `current_preset = "max"` 时，`goal_max_tokens` 要等 preset 才从 50 万变 500 万。
    在 preset 之前调用会把它当成真实值，于是误报「单步预算超过全局熔断」。
    实测就是被这个坑骗了一次。
    """
    try:
        if limits is None:
            limits = globals()["limits"]()
        if guard_limits is None:
            from . import guard as _g
            guard_limits = _g.limits()
    except Exception:                                    # noqa: BLE001
        return []
    out = []
    step = int(limits.get("step_token_budget") or 0)
    glob = int(guard_limits.get("max_tokens") or 0)
    retry = int(limits.get("retry_token_budget") or 0)
    reroute = int(limits.get("reroute_min_tokens") or 0)

    if step > 0 and glob > 0 and step > glob:
        out.append(
            "单步预算 %d 大于全局熔断 %d：单步闸永远不会先触发，"
            "实际防线只剩全局熔断（policy.py 的设计前提被破坏）" % (step, glob))
    if retry > 0 and step > 0 and retry > step:
        out.append(
            "单次重试预算 %d 大于单步预算 %d：重试可能一口气吃掉整步预算"
            % (retry, step))
    if reroute > 0 and glob > 0 and reroute > glob:
        out.append(
            "换路最小余额 %d 大于全局熔断 %d：永远等不到够钱换路，只会暂停"
            % (reroute, glob))
    return out

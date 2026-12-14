"""成本护栏二段：开跑前预估、运行中对账、超支熔断。

背景
----
`xlly_harness/cost.py` 的日预算闸是**事后**的：只有跑完/调用完
`cost.track()` 才知道花了多少。自主目标（`/goal`、无人值守）最怕的
是「它自己把自己跑欠费」，所以开跑前必须能说出「这一轮最多可能花多少」，
运行中还要拿厂商真实 usage 去替换估算，越线时按档处置。

本模块只做三件事，且**不改任何既有默认值**（`budget.daily_usd=0` 仍然是
不限额，仍由 `cost.check_budget` / `cost.daily_gate` 解释）：

1. **开跑前预估**（`estimate_upper_bound`）：按价目档位（`pricing_status`
   的 exact/approx/free/unknown）、历史同类任务真实用量、本轮允许的最大
   轮次/工具数，给出**上限估算**与置信说明。`unknown` 返回 ``upper_usd=None``，
   绝不编一个假数字，更不会显示 ``$0.00`` 冒充「免费」。
2. **运行中对账**（`Tracker`）：只接受 ``usage_source="provider"`` 的真实
   usage，滚动替换估算，并给出「估算 vs 真实」偏差；偏差超过阈值置
   ``alert=True``，由界面提示。
3. **超支熔断**（`decide`）：**只认实测金额**。达到日预算 80% 提示、
   预计越线建议降级（不中止）、实测达到 100% 才中止。`free` 与 `unknown`
   档永远不因美元金额中止 —— 它们的账面金额本来就是 0，拿它当「已超支」
   会误停。

口径与不变量
------------
* 纯标准库、无平台分支，四端（Windows/Linux/macOS/Termux）同码。
* 历史用量只取账本里 ``usage_source=provider`` 且无缺失的 run；拿不到就
  如实降级为「默认假设」，置信档下调，不把默认值冒充实测。
* 所有用户可见文案走 i18n key，缺 key 时按当前语言落到内置 zh/en 文案
  （`i18n.py` 本轮冻结，key 清单另见 outputs/I18N-KEYS.md）。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

# ── 估算假设（调用方可用 kwargs 覆盖；都是「假设」不是「实测」）──────────
DEFAULT_PROMPT_TOKENS_PER_ROUND = 6000      # 每轮输入 token（含上下文重放）
DEFAULT_COMPLETION_TOKENS_PER_ROUND = 800   # 每轮输出 token
DEFAULT_TOOL_RESULT_TOKENS = 400            # 每次工具调用回灌到下一轮输入的量
DEFAULT_SAFETY_FACTOR = 1.25                # 上限估算的安全系数
DEFAULT_DEVIATION_THRESHOLD = 0.35          # 估算 vs 真实偏差告警阈值（35%）
WARN_RATIO = 0.8                            # 日预算 80%：提示
ABORT_RATIO = 1.0                           # 日预算 100%：中止（仅实测）

# 历史样本里 prompt / completion 的拆分假设：目标循环以「重放上下文」为主，
# 输出偏短。仅用于把「每轮总 token」拆成可计价的两段，属于标注过的估算。
_HISTORY_PROMPT_SHARE = 0.85
_HISTORY_COMPLETION_SHARE = 0.15


# ── 小工具 ────────────────────────────────────────────────────────────────
def _num(v, default=0.0) -> float:
    try:
        if v is None:
            return float(default)
        return float(v)
    except (TypeError, ValueError):
        return float(default)


def _int(v, default=0) -> int:
    try:
        if v is None:
            return int(default)
        return int(float(v))
    except (TypeError, ValueError):
        return int(default)


def _msg(key: str, zh: str, en: str, **kw) -> str:
    """取 i18n 文案；key 未注册时按当前语言落到内置 zh/en，绝不返回 key。

    `i18n.t()` 对缺失 key 的行为是「返回 key 本身」（见 i18n.py），直接拿来
    展示会露出 `goal.budget.forecast.pre` 这种串。这里保留 key 优先，
    仅当返回值等于 key 时才走内置文案。
    """
    text = ""
    try:
        from ..i18n import t as _t
        text = _t(key, **kw) if kw else _t(key)
    except Exception:                                            # noqa: BLE001
        text = ""
    if not text or text == key:
        text = zh
        try:
            from ..i18n import current as _cur
            if not str(_cur() or "").lower().startswith("zh"):
                text = en
        except Exception:                                        # noqa: BLE001
            pass
    if kw:
        try:
            return text.format(**kw)
        except (KeyError, IndexError, ValueError):               # noqa: BLE001
            return text
    return text


def _usd(v) -> str:
    """美元展示：小额保留 4 位，避免 `$0.00` 看起来像免费。"""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return "?"
    if x <= 0:
        return "$0.00"
    if x < 0.000001:
        return "$%.8f" % x
    if x < 0.01:
        return "$%.4f" % x
    return "$%.2f" % x


def pricing(model) -> Dict[str, Any]:
    """价目档位（委托 `cost.pricing_status`，失败时保守判 unknown）。"""
    try:
        from .. import cost as _cost
        return dict(_cost.pricing_status(model))
    except Exception:                                            # noqa: BLE001
        return {"model": str(model or ""), "tier": "unknown", "priced": False,
                "hit": 0.0, "miss": 0.0, "out": 0.0}


def daily_state(cfg=None):
    """返回 ``(limit, spent)``；``limit <= 0`` 表示未设日预算（不限额）。"""
    try:
        from .. import cost as _cost
        return _cost.daily_gate(cfg)
    except Exception:                                            # noqa: BLE001
        return 0.0, 0.0


def usage_usd(ps: Dict[str, Any], prompt_tokens=0, completion_tokens=0) -> float:
    """按价目档位把 token 折成美元（输入按 cache-miss 价，保守）。"""
    p = max(0, _int(prompt_tokens, 0))
    c = max(0, _int(completion_tokens, 0))
    miss = _num(ps.get("miss"), 0.0)
    out = _num(ps.get("out"), 0.0)
    return (p * miss + c * out) / 1000000.0


# ── 历史同类任务用量（只读账本，fail-soft）──────────────────────────────
def history_samples(limit: int = 30) -> List[Dict[str, Any]]:
    """从目标模式账本取「有厂商真实 usage 的完整 run」。

    只收 ``attempts > 0`` 且 ``attempts_without_usage == 0`` 的 run —— 缺
    usage 的 run 拿不到真实 token，混进来会把「估算」洗成「实测」。
    """
    out: List[Dict[str, Any]] = []
    try:
        from . import ledger
    except Exception:                                            # noqa: BLE001
        return out
    try:
        runs = ledger.list_runs(limit=max(1, _int(limit, 30)))
    except Exception:                                            # noqa: BLE001
        return out
    for r in runs or []:
        try:
            rid = str(r.get("run_id") or "")
            if not rid:
                continue
            summ = ledger.run_summary(rid)
            attempts = _int(summ.get("attempts"), 0)
            unknown = _int(summ.get("attempts_without_usage"), 0)
            tokens = _int(summ.get("tokens_recorded"), 0)
            if attempts <= 0 or unknown > 0 or tokens <= 0:
                continue
            out.append({
                "run_id": rid,
                "attempts": attempts,
                "tokens": tokens,
                "per_attempt": float(tokens) / float(attempts),
            })
        except Exception:                                        # noqa: BLE001
            continue
    return out


def _median(values: List[float]) -> float:
    vals = sorted(float(v) for v in values if v is not None)
    if not vals:
        return 0.0
    n = len(vals)
    mid = n // 2
    if n % 2:
        return vals[mid]
    return (vals[mid - 1] + vals[mid]) / 2.0


def _pick_history(samples: List[Dict[str, Any]], max_rounds: int):
    """挑「同类规模」样本：attempts 落在 [0.5R, 2R]；没有就退全部。"""
    if not samples:
        return [], "none"
    lo = max(1.0, max_rounds * 0.5)
    hi = max(2.0, max_rounds * 2.0)
    similar = [s for s in samples if lo <= _num(s.get("attempts"), 0) <= hi]
    if similar:
        return similar, "similar"
    return list(samples), "all"


# ── 1. 开跑前预估 ────────────────────────────────────────────────────────
def estimate_upper_bound(model=None, *, max_rounds=40, max_tool_calls=200,
                         prompt_tokens_per_round=None,
                         completion_tokens_per_round=None,
                         tool_result_tokens=None,
                         safety_factor=None,
                         history: Optional[List[Dict[str, Any]]] = None,
                         cfg=None,
                         samples_limit: int = 30) -> Dict[str, Any]:
    """给出本轮**上限估算**，并说清楚这个数字的置信来源。

    参数
    ----
    max_rounds / max_tool_calls
        本轮允许的最大轮次与工具调用数（来自 guard/policy 的既有上限）。
    history
        历史样本；``None`` 时从目标模式账本只读取。传 ``[]`` 表示明确「无历史」。
    prompt_tokens_per_round / completion_tokens_per_round / tool_result_tokens
        覆盖内置假设（用于测试或调用方已知更准的口径）。
    safety_factor
        上限安全系数，默认 1.25。

    返回
    ----
    字典，关键字段：
      ``tier``        exact / approx / free / unknown
      ``upper_usd``   上限金额（float）；``unknown`` 时为 ``None``（不编数字）
      ``confidence``  ``{"level": high|medium|low|none, "basis": ..., "samples": n}``
      ``tokens``      ``{"prompt": P, "completion": C}``
      ``assumptions`` 每个数字的来源（实测/假设），便于事后核对
      ``pricing``     价目档位原样带回
    """
    ps = pricing(model)
    tier = str(ps.get("tier") or "unknown")
    rounds = max(1, _int(max_rounds, 40))
    tools = max(0, _int(max_tool_calls, 200))
    factor = max(1.0, _num(safety_factor, DEFAULT_SAFETY_FACTOR))

    samples = (history_samples(samples_limit)
               if history is None else list(history or []))
    chosen, pick = _pick_history(samples, rounds)
    hist_per_round = _median([_num(s.get("per_attempt"), 0) for s in chosen])

    prompt_base, prompt_src, completion_base, completion_src = \
        _calibrate_per_round(hist_per_round, prompt_tokens_per_round,
                             completion_tokens_per_round)
    per_tool = _resolve_tool_tokens(tool_result_tokens)

    prompt_tokens = rounds * prompt_base + tools * per_tool
    completion_tokens = rounds * completion_base
    upper_usd = _upper_usd_for(tier, ps, prompt_tokens, completion_tokens,
                               factor)
    level = _confidence_level(tier, len(chosen))
    assumptions = _build_assumptions(
        rounds, tools, prompt_base, prompt_src, completion_base,
        completion_src, per_tool, factor, chosen, pick, hist_per_round, ps)
    basis = "history" if prompt_src == "history" or completion_src == "history" \
        else "assumption"
    return _build_estimate(
        ps, model, tier, upper_usd, level, assumptions, basis,
        chosen, pick, prompt_tokens, completion_tokens, rounds, tools)


def _calibrate_per_round(hist_per_round, prompt_override, completion_override):
    """历史校准：每轮输入/输出 token 取「调用方覆盖 > 历史中位数 > 内置假设」。

    返回 ``(prompt_base, prompt_src, completion_base, completion_src)``。
    """
    if prompt_override is not None:
        prompt_base = max(0, _int(prompt_override, 0))
        prompt_src = "caller"
    elif hist_per_round > 0:
        prompt_base = max(DEFAULT_PROMPT_TOKENS_PER_ROUND,
                          int(hist_per_round * _HISTORY_PROMPT_SHARE))
        prompt_src = "history"
    else:
        prompt_base = DEFAULT_PROMPT_TOKENS_PER_ROUND
        prompt_src = "assumption"

    if completion_override is not None:
        completion_base = max(0, _int(completion_override, 0))
        completion_src = "caller"
    elif hist_per_round > 0:
        completion_base = max(DEFAULT_COMPLETION_TOKENS_PER_ROUND,
                              int(hist_per_round * _HISTORY_COMPLETION_SHARE))
        completion_src = "history"
    else:
        completion_base = DEFAULT_COMPLETION_TOKENS_PER_ROUND
        completion_src = "assumption"
    return prompt_base, prompt_src, completion_base, completion_src


def _resolve_tool_tokens(tool_result_tokens) -> int:
    """每次工具调用回灌到下一轮输入的 token 数（None 用内置假设）。"""
    if tool_result_tokens is None:
        return DEFAULT_TOOL_RESULT_TOKENS
    return max(0, _int(tool_result_tokens, 0))


def _upper_usd_for(tier, ps, prompt_tokens, completion_tokens, factor):
    """按档位取金额：unknown 返回 None，free 精确为 0，其余按单价折算。"""
    if tier == "unknown":
        return None
    if tier == "free":
        return 0.0
    return usage_usd(ps, prompt_tokens, completion_tokens) * factor


def _confidence_level(tier, samples_n) -> str:
    """置信度判定：档位 + 历史样本数共同决定，绝不把假设说成实测。"""
    if tier == "unknown":
        return "none"
    if tier == "free":
        return "high"          # 金额确实为 0，但美元闸不生效
    if samples_n >= 5:
        level = "high"
    elif samples_n >= 1:
        level = "medium"
    else:
        level = "low"
    if tier == "approx" and level == "high":
        level = "medium"       # 价目本身是近似，再降一档
    return level


def _build_assumptions(rounds, tools, prompt_base, prompt_src,
                       completion_base, completion_src, per_tool, factor,
                       chosen, pick, hist_per_round, ps) -> Dict[str, Any]:
    """汇总每个数字的来源，便于事后核对「实测 vs 假设」。"""
    return {
        "rounds": rounds,
        "tool_calls": tools,
        "prompt_tokens_per_round": prompt_base,
        "prompt_source": prompt_src,
        "completion_tokens_per_round": completion_base,
        "completion_source": completion_src,
        "tool_result_tokens": per_tool,
        "safety_factor": factor,
        "history_runs": len(chosen),
        "history_pick": pick,
        "history_per_round_median": round(hist_per_round, 2),
        "price_miss_per_m": _num(ps.get("miss"), 0.0),
        "price_out_per_m": _num(ps.get("out"), 0.0),
    }


def _build_estimate(ps, model, tier, upper_usd, level, assumptions, basis,
                    chosen, pick, prompt_tokens, completion_tokens,
                    rounds, tools) -> Dict[str, Any]:
    """拼装对外返回结构（字段与顺序保持稳定，调用方按字段名读取）。"""
    return {
        "model": str(ps.get("model") or model or ""),
        "tier": tier,
        "priced": bool(ps.get("priced")),
        "usd_gate_active": bool(tier in ("exact", "approx")),
        "upper_usd": upper_usd,
        "display": ("?" if upper_usd is None else _usd(upper_usd)),
        "confidence": {"level": level, "basis": basis,
                       "samples": len(chosen), "pick": pick},
        "tokens": {"prompt": int(prompt_tokens),
                   "completion": int(completion_tokens)},
        "assumptions": assumptions,
        "pricing": ps,
        "rounds": rounds,
        "tool_calls": tools,
    }


def format_pre_run(est: Dict[str, Any], cfg=None) -> str:
    """开跑前一行文案：`预计本轮最多 $X（估算档：approx）`。

    unknown 档**不显示 `$0.00`**，而是明确说「无法估算」，并把日预算的
    数字与既有的非美元护栏（token/步数/工具次数）作为兜底口径说出来。
    """
    est = dict(est or {})
    tier = str(est.get("tier") or "unknown")
    model = str(est.get("model") or "?")
    limit, _spent = daily_state(cfg)
    if tier == "unknown":
        return _msg(
            "goal.budget.forecast.pre_unknown",
            "本轮金额无法估算：模型 {model} 不在价目表内，不会把它显示成 0 美元，"
            "也不会假装免费；本次只靠 token / 步数 / 工具次数上限兜底，"
            "日预算 {limit} 无法与本轮金额对账。",
            "Cost cannot be estimated: model {model} is not in the price "
            "table. It will not be displayed as zero dollars, nor treated as "
            "free. Only the token, step and tool-call limits apply; the daily "
            "budget of {limit} cannot be reconciled with this run.",
            model=model, limit=_usd(limit) if limit > 0 else "0（未设）")
    if tier == "free":
        return _msg(
            "goal.budget.forecast.pre_free",
            "预计本轮最多 $0.00（估算档：free，模型 {model} 单价为 0，"
            "美元闸不会累计金额）。",
            "Estimated ceiling for this run: $0.00 (tier: free; model "
            "{model} is priced at 0, so the USD gate accrues nothing).",
            model=model)
    return _msg(
        "goal.budget.forecast.pre",
        "预计本轮最多 {amount}（估算档：{tier}；置信：{level}，"
        "基于 {basis}，样本 {samples} 次）。",
        "Estimated ceiling for this run: {amount} (tier: {tier}; "
        "confidence: {level}, based on {basis}, {samples} samples).",
        amount=str(est.get("display") or "?"), tier=tier,
        level=str((est.get("confidence") or {}).get("level") or "low"),
        basis=str((est.get("confidence") or {}).get("basis") or "assumption"),
        samples=int((est.get("confidence") or {}).get("samples") or 0))


# ── 2. 运行中对账 ────────────────────────────────────────────────────────
class Tracker:
    """运行中对账器：真实 usage 滚动替换估算，给出偏差与偏离告警。

    只接受 ``usage_source="provider"`` 的观测。拿不到真实 usage 时**不动
    实测金额**（保持 0），只累计忽略次数 —— 绝不把估算值写进「真实花费」。
    """

    def __init__(self, estimate: Dict[str, Any], *, daily_spent=0.0,
                 daily_limit=None, deviation_threshold=None):
        self.estimate = dict(estimate or {})
        self.model = str(self.estimate.get("model") or "")
        self.tier = str(self.estimate.get("tier") or "unknown")
        self.upper_usd = self.estimate.get("upper_usd")
        self.rounds = max(1, _int(self.estimate.get("rounds"), 1))
        self.daily_spent = max(0.0, _num(daily_spent, 0.0))
        if daily_limit is None:
            self.daily_limit, _spent = daily_state()
            self.daily_spent = max(self.daily_spent, _spent)
        else:
            self.daily_limit = max(0.0, _num(daily_limit, 0.0))
        self.deviation_threshold = _num(
            deviation_threshold, DEFAULT_DEVIATION_THRESHOLD)
        self.rounds_done = 0
        self.real_usd = 0.0
        self.ignored = 0
        self.history: List[Dict[str, Any]] = []

    # -- 观测 ------------------------------------------------------------
    def observe(self, prompt_tokens=0, completion_tokens=0, *, usd=None,
                usage_source="provider", round_index=None) -> Dict[str, Any]:
        """喂一次用量。返回最新快照。

        * ``usd`` 显式给出时直接采用（调用方已计价 / 测试桩）；
        * 否则按价目档位用 token 折算；
        * ``usage_source != "provider"`` 时只记忽略，不污染实测金额。
        """
        src = str(usage_source or "unknown")
        if src != "provider":
            self.ignored += 1
            snap = self.snapshot()
            snap["accepted"] = False
            snap["ignored_source"] = src
            return snap
        if usd is None:
            usd = usage_usd(self.estimate.get("pricing") or pricing(self.model),
                            prompt_tokens, completion_tokens)
        self.real_usd = round(self.real_usd + max(0.0, _num(usd, 0.0)), 6)
        if round_index is None:
            self.rounds_done += 1
        else:
            self.rounds_done = max(self.rounds_done, _int(round_index, 0) + 1)
        snap = self.snapshot()
        snap["accepted"] = True
        snap["last_observation"] = {
            "prompt_tokens": _int(prompt_tokens, 0),
            "completion_tokens": _int(completion_tokens, 0),
            "usd": round(max(0.0, _num(usd, 0.0)), 6),
        }
        self.history.append(snap)
        return snap

    # -- 快照 ------------------------------------------------------------
    def snapshot(self) -> Dict[str, Any]:
        done_ratio = min(1.0, float(self.rounds_done) / float(self.rounds))
        if self.upper_usd is None:
            est_consumed = None
            est_remaining = None
        else:
            est_consumed = float(self.upper_usd) * done_ratio
            est_remaining = float(self.upper_usd) * (1.0 - done_ratio)

        real_total = self.daily_spent + self.real_usd
        projected_total = (None if est_remaining is None
                           else real_total + est_remaining)

        deviation = None
        deviation_note = ""
        if est_consumed is None:
            deviation_note = "no_estimate"
        elif est_consumed > 0:
            deviation = (self.real_usd - est_consumed) / est_consumed
        elif self.real_usd > 0:
            deviation_note = "estimate_zero_but_spent"

        alert = bool(deviation is not None
                     and abs(deviation) > self.deviation_threshold)

        snap = {
            "model": self.model,
            "tier": self.tier,
            "upper_usd": self.upper_usd,
            "rounds": self.rounds,
            "rounds_done": self.rounds_done,
            "real_usd": round(self.real_usd, 6),
            "daily_spent": round(self.daily_spent, 6),
            "real_total": round(real_total, 6),
            "estimated_consumed_usd": (None if est_consumed is None
                                       else round(est_consumed, 6)),
            "estimated_remaining_usd": (None if est_remaining is None
                                        else round(est_remaining, 6)),
            "projected_total": (None if projected_total is None
                                else round(projected_total, 6)),
            "daily_limit": round(self.daily_limit, 6),
            "deviation": (None if deviation is None else round(deviation, 6)),
            "deviation_pct": (None if deviation is None
                              else round(deviation * 100.0, 1)),
            "deviation_note": deviation_note,
            "alert": alert,
            "deviation_threshold": self.deviation_threshold,
            "ignored": self.ignored,
        }
        if snap["daily_limit"] > 0:
            snap["real_ratio"] = round(snap["real_total"] / snap["daily_limit"], 4)
            if projected_total is not None:
                snap["projected_ratio"] = round(
                    projected_total / snap["daily_limit"], 4)
            else:
                snap["projected_ratio"] = None
        else:
            snap["real_ratio"] = None
            snap["projected_ratio"] = None
        return snap

    def deviation_text(self, snap=None) -> str:
        """偏差提示文案；无偏差/未告警时返回空串。"""
        s = dict(snap or self.snapshot())
        if s.get("deviation") is None:
            return ""
        if not s.get("alert"):
            return ""
        pct = s.get("deviation_pct") or 0.0
        zh = True
        try:
            from ..i18n import current as _cur
            zh = str(_cur() or "").lower().startswith("zh")
        except Exception:                                        # noqa: BLE001
            zh = True
        up = pct > 0
        direction = ("高于" if up else "低于") if zh else ("above" if up else "below")
        return _msg(
            "goal.budget.forecast.deviation",
            "成本偏差告警：实测 {real} vs 同步估算 {est}，{direction} {pct}%"
            "（阈值 {thr}%）；本次估算不可全信，请以实测为准。",
            "Cost deviation alert: actual {real} vs estimate {est}, "
            "{direction} {pct}% (threshold {thr}%). Trust the measured value.",
            real=_usd(s.get("real_usd")), est=_usd(s.get("estimated_consumed_usd")),
            direction=direction, pct=abs(pct),
            thr=int(self.deviation_threshold * 100))


# ── 3. 超支熔断 ──────────────────────────────────────────────────────────
def decide(snap: Dict[str, Any], *, tier=None,
           warn_ratio: float = WARN_RATIO,
           abort_ratio: float = ABORT_RATIO) -> Dict[str, Any]:
    """按快照决定动作：``ok`` / ``warn`` / ``degrade`` / ``abort``。

    **只认实测金额**（``real_total``）才是中止依据：

    * 实测 >= 100%  → ``abort``（不再发起下一轮）；
    * 预计 >= 100% 但实测未到 → ``degrade``（建议降轮次/换档，**不中止**）；
    * 实测或预计 >= 80% → ``warn``（提示）；
    * 其余 → ``ok``。

    `free` / `unknown` 档永远不因美元金额中止：它们的账面金额是 0 或不可比，
    拿它当「已超支」会直接误停。此时返回 ``action="ok"`` 并说明实际生效的
    兜底护栏。``daily_limit <= 0``（未设预算）同样不中止。
    """
    s = dict(snap or {})
    tier = str(tier or s.get("tier") or "unknown")
    limit = _num(s.get("daily_limit"), 0.0)
    real_total = _num(s.get("real_total"), 0.0)

    if tier in ("free", "unknown"):
        return {
            "action": "ok", "usable": True, "usd_gate_active": False,
            "tier": tier, "ratio": None,
            "reason": "tier_%s" % tier,
            "message": _msg(
                "goal.budget.forecast.no_usd_abort",
                "本轮不会因美元金额中止：模型档位为 {tier}，金额为 0 或无法估算。"
                "实际生效的是 token / 挂钟 / 工具次数 / 步数 / 连续失败上限。",
                "This run will not be stopped by USD cost: tier is {tier}, so "
                "the amount is either zero or cannot be estimated. The token, "
                "wall-clock, tool-call, step and consecutive-failure limits apply.",
                tier=tier),
        }
    if limit <= 0:
        return {
            "action": "ok", "usable": True, "usd_gate_active": False,
            "tier": tier, "ratio": None, "reason": "no_limit",
            "message": _msg(
                "goal.budget.forecast.no_limit",
                "未设日预算（budget.daily_usd=0 表示不限额），本轮不会因金额中止。",
                "No daily budget is set (budget.daily_usd=0 means unlimited); "
                "this run will not be stopped by cost."),
        }

    real_ratio = real_total / limit
    projected = s.get("projected_total")
    proj_ratio = (float(projected) / limit) if projected is not None else real_ratio

    base = {"tier": tier, "usd_gate_active": True,
            "ratio": round(real_ratio, 4),
            "projected_ratio": (None if projected is None
                                else round(proj_ratio, 4)),
            "real_total": round(real_total, 6),
            "daily_limit": round(limit, 6)}

    if real_ratio >= abort_ratio:
        base.update({
            "action": "abort", "usable": False, "reason": "real_over_budget",
            "message": _msg(
                "goal.budget.forecast.abort",
                "预算中止：今日实测已花 {real}，达到日预算 {limit} 的 {pct}%。"
                "本轮不会再发起新回合；请调高 budget.daily_usd 或等次日重置。",
                "Budget stop: measured spend {real} reached {pct}% of the "
                "daily budget {limit}. No new round will start; raise "
                "budget.daily_usd or wait for the next day.",
                real=_usd(real_total), limit=_usd(limit),
                pct=int(round(real_ratio * 100))),
        })
        return base

    if proj_ratio >= abort_ratio:
        base.update({
            "action": "degrade", "usable": True, "reason": "projected_over_budget",
            "message": _msg(
                "goal.budget.forecast.degrade",
                "预计越线但实测未到（实测 {real}，预计 {proj}，预算 {limit}）："
                "不中止，建议减少剩余轮次/工具调用或换低价模型。",
                "Projection exceeds the budget but measured spend does not "
                "(actual {real}, projected {proj}, budget {limit}). Not "
                "stopping; consider fewer remaining rounds/tool calls or a "
                "cheaper model.",
                real=_usd(real_total), proj=_usd(projected), limit=_usd(limit)),
        })
        return base

    if real_ratio >= warn_ratio or proj_ratio >= warn_ratio:
        base.update({
            "action": "warn", "usable": True, "reason": "near_budget",
            "message": _msg(
                "goal.budget.forecast.warn",
                "预算预警：实测 {real}，预计 {proj}，日预算 {limit}（已用 {pct}%）。",
                "Budget warning: actual {real}, projected {proj}, daily "
                "budget {limit} ({pct}% used).",
                real=_usd(real_total), proj=_usd(projected), limit=_usd(limit),
                pct=int(round(max(real_ratio, proj_ratio) * 100))),
        })
        return base

    base.update({"action": "ok", "usable": True, "reason": "within_budget",
                 "message": ""})
    return base


def format_decision(result: Dict[str, Any]) -> str:
    """熔断结果的一句话说明（空消息返回空串）。"""
    return str((result or {}).get("message") or "")


# ── 便捷入口：一次把「预估 + 对账器 + 开跑前文案」备齐 ────────────────────
def begin_run(model=None, *, max_rounds=40, max_tool_calls=200,
              cfg=None, history=None, **kw) -> Dict[str, Any]:
    """开跑前调用：返回 ``{estimate, tracker, line, daily_limit, daily_spent}``。"""
    est = estimate_upper_bound(model, max_rounds=max_rounds,
                               max_tool_calls=max_tool_calls,
                               cfg=cfg, history=history, **kw)
    limit, spent = daily_state(cfg)
    tracker = Tracker(est, daily_spent=spent, daily_limit=limit,
                      deviation_threshold=kw.get("deviation_threshold"))
    return {
        "estimate": est,
        "tracker": tracker,
        "line": format_pre_run(est, cfg),
        "daily_limit": limit,
        "daily_spent": spent,
    }


__all__ = [
    "DEFAULT_PROMPT_TOKENS_PER_ROUND",
    "DEFAULT_COMPLETION_TOKENS_PER_ROUND",
    "DEFAULT_TOOL_RESULT_TOKENS",
    "DEFAULT_SAFETY_FACTOR",
    "DEFAULT_DEVIATION_THRESHOLD",
    "WARN_RATIO",
    "ABORT_RATIO",
    "pricing",
    "daily_state",
    "usage_usd",
    "history_samples",
    "estimate_upper_bound",
    "format_pre_run",
    "Tracker",
    "decide",
    "format_decision",
    "begin_run",
]

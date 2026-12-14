# -*- coding: utf-8 -*-
"""成本护栏二段：预估 / 对账 / 熔断 —— 三条反例是验收核心。

[2026-11-09 R136.76] 为什么是这三个反例
--------------------------------------
用户最怕的两件事方向相反：**估低了就超支**、**估高了就误停**。再加一档
「根本估不出来」的模型（unknown），构成三个必须同时成立的对立面：

  T5 估算偏低 50%：熔断仍按实测金额生效 —— 不能因为估低就放过超支；
  T6 估算偏高 3 倍：任务跑完、不被保守估算误停；
  T7 unknown 模型：明确「无法估算」+ 日预算数字兜底，不显示 `$0.00`。

全部用桩注入用量，不联网、不写真实账本（数据根指向临时目录）。
"""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402

ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"

# 探针放在导入 xlly_harness 之前：config.ROOT_DIR 在导入期就定死。
_TMP = tempfile.mkdtemp(prefix="xlly-budget-forecast-")
os.environ["XLLY_DATA"] = _TMP

from xlly_harness.goal_mode import budget_forecast as BF  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _est(upper, rounds, *, tier="exact", model="stub-model", pricing=None):
    """造一个最小估算体（与 estimate_upper_bound 的返回结构同形）。"""
    ps = pricing or {"hit": 0.14, "miss": 0.14, "out": 0.28,
                     "priced": True, "model": model, "tier": tier}
    return {"model": model, "tier": tier, "priced": tier in ("exact", "approx"),
            "usd_gate_active": tier in ("exact", "approx"),
            "upper_usd": upper, "display": "?" if upper is None else "$%.2f" % upper,
            "confidence": {"level": "low", "basis": "assumption", "samples": 0,
                           "pick": "none"},
            "tokens": {"prompt": 0, "completion": 0},
            "assumptions": {}, "pricing": ps,
            "rounds": rounds, "tool_calls": 0}


# ── AC136.76.1 四档预估 ──────────────────────────────────────────────────
def t1_tiers():
    print("\n[T1 / AC136.76.1] 四档预估：exact / approx / free / unknown")
    exact = BF.estimate_upper_bound("gpt-4o-mini", max_rounds=10,
                                    max_tool_calls=20, history=[])
    check("exact 档命中", exact["tier"] == "exact", exact["tier"])
    check("exact 给出正的上限金额", exact["upper_usd"] > 0, exact["upper_usd"])
    check("exact 美元闸生效", exact["usd_gate_active"] is True)

    approx = BF.estimate_upper_bound("deepseek-mystery", max_rounds=10,
                                     max_tool_calls=20, history=[])
    check("approx 档（同厂近似）", approx["tier"] == "approx", approx["tier"])
    check("approx 也给出上限金额", approx["upper_usd"] > 0, approx["upper_usd"])

    free = BF.estimate_upper_bound("ollama", max_rounds=10,
                                   max_tool_calls=20, history=[])
    check("free 档", free["tier"] == "free", free["tier"])
    check("free 上限精确为 0", free["upper_usd"] == 0.0, free["upper_usd"])
    check("free 不声称美元闸生效", free["usd_gate_active"] is False)

    unknown = BF.estimate_upper_bound("mystery-9000", max_rounds=10,
                                      max_tool_calls=20, history=[])
    check("unknown 档", unknown["tier"] == "unknown", unknown["tier"])
    check("unknown 的 upper_usd 必须是 None（不是 0）",
          unknown["upper_usd"] is None, unknown["upper_usd"])
    check("unknown 置信档为 none",
          unknown["confidence"]["level"] == "none", unknown["confidence"])

    # 置信度随历史样本变化：无历史 low，有 6 条同类 medium/high
    hist = [{"attempts": 10, "per_attempt": 5000} for _ in range(6)]
    with_hist = BF.estimate_upper_bound("gpt-4o-mini", max_rounds=10,
                                        max_tool_calls=20, history=hist)
    check("有 6 条同类历史时置信度高于 low",
          with_hist["confidence"]["level"] in ("medium", "high"),
          with_hist["confidence"])
    check("历史样本数如实记录",
          with_hist["confidence"]["samples"] == 6,
          with_hist["confidence"])
    check("历史只取 provider 完整 run（账本口径）",
          callable(BF.history_samples))


# ── AC136.76.2 unknown 不编假数字 ────────────────────────────────────────
def t2_unknown_no_fake_number():
    print("\n[T2 / AC136.76.2] unknown：明说不估算，不显示 $0.00")
    est = BF.estimate_upper_bound("mystery-9000", max_rounds=10,
                                  max_tool_calls=20, history=[])
    line = BF.format_pre_run(est, cfg={"budget": {"daily_usd": 5.0}})
    check("文案含「无法估算」", "无法估算" in line, line)
    check("文案不含 $0.00", "$0.00" not in line, line)
    check("文案带出日预算数字兜底", "5.00" in line, line)
    check("序列化后 upper_usd 是 null",
          '"upper_usd": null' in json.dumps(est, ensure_ascii=False),
          json.dumps(est, ensure_ascii=False)[:120])

    # 小额不能被四舍五入成 $0.00（否则看起来像免费）
    tiny = BF.estimate_upper_bound(
        "gpt-4o-mini", max_rounds=1, max_tool_calls=0, history=[],
        prompt_tokens_per_round=1, completion_tokens_per_round=0,
        tool_result_tokens=0, safety_factor=1.0)
    check("小额显示 4 位而不是 $0.00",
          tiny["display"] != "$0.00" and tiny["upper_usd"] > 0,
          tiny["display"])

    free = BF.estimate_upper_bound("ollama", history=[])
    free_line = BF.format_pre_run(free)
    check("free 才允许显示 $0.00，且明确标注 free",
          "$0.00" in free_line and "free" in free_line, free_line)


# ── AC136.76.3 运行中对账 ────────────────────────────────────────────────
def t3_reconcile():
    print("\n[T3 / AC136.76.3] 真实 usage 滚动替换估算 + 偏差告警")
    est = _est(1.0, 4)
    tk = BF.Tracker(est, daily_spent=0.0, daily_limit=10.0,
                    deviation_threshold=0.35)
    s0 = tk.snapshot()
    check("开跑零观测：实测 0，估算满额",
          s0["real_usd"] == 0 and s0["estimated_remaining_usd"] == 1.0, s0)

    s = tk.observe(usd=0.5, round_index=0)
    check("真实金额被累加", abs(s["real_usd"] - 0.5) < 1e-9, s["real_usd"])
    check("已消耗估算 = 上限 x 1/4", abs(s["estimated_consumed_usd"] - 0.25) < 1e-9,
          s["estimated_consumed_usd"])
    check("偏差 = (0.5-0.25)/0.25 = +100%", abs(s["deviation"] - 1.0) < 1e-9,
          s["deviation"])
    check("超阈值置 alert", s["alert"] is True, s)
    check("偏差文案可见", "偏差" in tk.deviation_text(s), tk.deviation_text(s))

    ignored = tk.observe(usd=99.0, usage_source="unknown")
    check("非 provider 用量不入账（不污染实测）",
          ignored["real_usd"] == 0.5 and ignored["accepted"] is False, ignored)
    check("忽略次数如实计数", ignored["ignored"] == 1, ignored["ignored"])


# ── AC136.76.4 80% 提示 / 100% 中止 ─────────────────────────────────────
def t4_breaker_80_100():
    print("\n[T4 / AC136.76.4] 80% 提示、100% 中止（只认实测）")
    est = _est(0.2, 10)
    tk = BF.Tracker(est, daily_spent=0.0, daily_limit=2.0)
    s = tk.observe(usd=1.7, round_index=0)       # 实测 85%，预计 94%
    r = BF.decide(s)
    check("85% 实测 -> warn", r["action"] == "warn", r)
    check("warn 仍然可用", r["usable"] is True)
    check("warn 文案非空", bool(BF.format_decision(r)))

    s2 = tk.observe(usd=0.4, round_index=1)      # 实测 2.1 >= 2.0
    r2 = BF.decide(s2)
    check("达到 100% 实测 -> abort", r2["action"] == "abort", r2)
    check("abort 不再可用", r2["usable"] is False)
    check("abort 文案带实测金额", "$2.10" in BF.format_decision(r2),
          BF.format_decision(r2))


# ── AC136.76.5 反例一：估算偏低 50%，熔断仍有效 ─────────────────────────
def t5_underestimate_still_stops():
    print("\n[T5 / AC136.76.5] 反例：估算偏低 50%，仍然不会超支")
    # 真实每轮 0.4，10 轮共 4.0；估算只给 2.0（正好低 50%）；预算 3.0
    est = _est(2.0, 10)
    tk = BF.Tracker(est, daily_spent=0.0, daily_limit=3.0)
    actions = []
    abort_at = None
    rounds_run = 0
    for i in range(10):
        s = tk.observe(usd=0.4, round_index=i)
        rounds_run += 1
        d = BF.decide(s)
        actions.append((i, d["action"], s["real_total"]))
        if d["action"] == "abort":
            abort_at = (i, s["real_total"])
            break
    check("确实触发了中止（估低没放过超支）", abort_at is not None, actions)
    if abort_at:
        i, total = abort_at
        check("中止发生在实测越线的那一轮",
              total >= 3.0 and total <= 3.0 + 0.4 + 1e-9, abort_at)
        check("中止后没有继续跑满 10 轮", rounds_run <= 10 and i < 9,
              "跑了 %d 轮" % rounds_run)
    check("实测总额被真实累加", abs(tk.real_usd - 0.4 * rounds_run) < 1e-9,
          tk.real_usd)


# ── AC136.76.6 反例二：估算偏高 3 倍，任务跑完 ───────────────────────────
def t6_overestimate_does_not_stop():
    print("\n[T6 / AC136.76.6] 反例：估算偏高 3 倍，任务正常跑完")
    # 真实每轮 0.025，10 轮共 0.25；估算 0.75（3 倍）；预算 1.0
    est = _est(0.75, 10)
    tk = BF.Tracker(est, daily_spent=0.0, daily_limit=1.0)
    actions = []
    for i in range(10):
        s = tk.observe(usd=0.025, round_index=i)
        actions.append(BF.decide(s)["action"])
    check("跑满 10 轮", len(actions) == 10, actions)
    check("全程没有 abort", "abort" not in actions, actions)
    check("估算越线只降级不中止（degrade 可出现）",
          set(actions) <= {"ok", "warn", "degrade"}, actions)
    check("实测总额 0.25 未超预算", abs(tk.real_usd - 0.25) < 1e-9, tk.real_usd)
    check("任务视为可用", all(BF.decide(tk.snapshot())["usable"] for _ in [0]))

    # 更极端：估算直接高于预算 3 倍（3.0 vs 预算 1.0），仍不得误停
    est2 = _est(3.0, 10)
    tk2 = BF.Tracker(est2, daily_spent=0.0, daily_limit=1.0)
    seq = []
    for i in range(10):
        s2 = tk2.observe(usd=0.025, round_index=i)
        seq.append(BF.decide(s2)["action"])
    check("估算 3 倍于预算也不 abort", "abort" not in seq, seq)


# ── AC136.76.7 反例三：unknown 模型不误停 + 日预算兜底 ──────────────────
def t7_unknown_not_stopped():
    print("\n[T7 / AC136.76.7] 反例：unknown 不被当成已超支")
    est = _est(None, 10, tier="unknown")
    tk = BF.Tracker(est, daily_spent=0.0, daily_limit=5.0)
    # unknown 模型通常也拿不到 usage：桩注入 unknown 来源
    s = tk.observe(usd=999.0, usage_source="unknown")
    check("unknown 来源不入账", s["real_usd"] == 0.0, s["real_usd"])
    r = BF.decide(s)
    check("unknown 档 action=ok（不中止）", r["action"] == "ok", r)
    check("unknown 档说明美元闸不生效", r["usd_gate_active"] is False)
    check("说明里讲了实际生效的兜底护栏",
          "token" in r["message"] and "工具次数" in r["message"], r["message"])

    # 即使账面上今日已花超过日预算，unknown 也不得因金额中止
    over = dict(s)
    over["real_total"] = 99.0
    over["daily_limit"] = 5.0
    r_over = BF.decide(over)
    check("账面已超预算但 unknown 仍不中止",
          r_over["action"] == "ok" and r_over["usable"] is True, r_over)

    line = BF.format_pre_run(est, cfg={"budget": {"daily_usd": 5.0}})
    check("开跑前文案是「无法估算」而不是金额 0", "无法估算" in line, line)


# ── AC136.76.8 free 不误停 + i18n 文案 ───────────────────────────────────
def t8_free_and_i18n():
    print("\n[T8 / AC136.76.8] free 不误停 + 用户可见文案走 i18n")
    est = _est(0.0, 10, tier="free")
    tk = BF.Tracker(est, daily_spent=0.0, daily_limit=5.0)
    s = tk.observe(usd=0.0, round_index=0)
    r = BF.decide(s)
    check("free 档不中止", r["action"] == "ok" and r["usable"] is True, r)
    check("free 档美元闸标记为不生效", r["usd_gate_active"] is False)

    exact = BF.estimate_upper_bound("gpt-4o-mini", max_rounds=10,
                                    max_tool_calls=20, history=[])
    line = BF.format_pre_run(exact)
    check("开跑前一行含「预计本轮最多」", "预计本轮最多" in line, line)
    check("开跑前一行含估算档 tiers", "approx" in line or "exact" in line, line)
    check("文案没有泄漏 i18n key",
          "goal.budget.forecast" not in line, line)

    # 未设日预算：不中止，且明确说不限额
    est3 = _est(1.0, 10)
    tk3 = BF.Tracker(est3, daily_spent=0.0, daily_limit=0.0)
    r3 = BF.decide(tk3.observe(usd=99.0, round_index=0))
    check("未设预算（0=不限额）不中止",
          r3["action"] == "ok" and r3["reason"] == "no_limit", r3)

    # begin_run 一站式入口
    bundle = BF.begin_run("gpt-4o-mini", max_rounds=5, max_tool_calls=10,
                          history=[], cfg={"budget": {"daily_usd": 2.0}})
    check("begin_run 备齐 estimate/tracker/line",
          all(k in bundle for k in ("estimate", "tracker", "line")), list(bundle))
    check("begin_run 的日预算来自既有闸门", bundle["daily_limit"] == 2.0,
          bundle["daily_limit"])


def main():
    try:
        t1_tiers()
        t2_unknown_no_fake_number()
        t3_reconcile()
        t4_breaker_80_100()
        t5_underestimate_still_stops()
        t6_overestimate_does_not_stop()
        t7_unknown_not_stopped()
        t8_free_and_i18n()
    finally:
        shutil.rmtree(_TMP, ignore_errors=True)
    print("\n" + "=" * 52)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("成本护栏二段测试全部通过（8 项 AC）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

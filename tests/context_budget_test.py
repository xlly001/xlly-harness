# -*- coding: utf-8 -*-
"""上下文预算口径：「41k 就满」的回归。

背景（2026-10-31 用户反馈）
--------------------------
`context_window` 是 1,000,000 token，但预算写死 200,000 **字符**；工具 schema
实测 141,951 字符 + system prompt 18,623 字符 = 160,574 固定开销，对话只剩
39,426 字符 —— 于是历史刚到 41k 就被判满，界面提示「上下文已用 100%」。

本套件钉住新口径：
  1. 未显式设置 max_context_chars 时，预算按模型窗口推导（用户决定用满窗口，
     不再预留输出额度）；
  2. 显式设成非默认值时，用户的值优先（想省 token 的人行为不变）；
  3. 窗口缺失时回退到 MAX_CONTEXT_CHARS；
  4. 41k 历史不再被判满（ratio 明显低于压缩阈值 75%）；
  5. usage() 如实暴露 budget_source / window_tokens；
  6. 未触发压缩时 auto_govern 也发布实测 chars/ratio；
  7. /v1/status 在 STATE 没发布 ctx_chars 时用实测历史补位。
纯离线：不调模型、不写真实数据根。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.agent import context as C  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Cfg:
    """临时改 config 上的几个值，退出时逐个还原（含原本不存在的属性）。"""

    def __init__(self, **kw):
        self.kw = kw
        self.old = {}

    def __enter__(self):
        for k, v in self.kw.items():
            self.old[k] = (hasattr(config, k), getattr(config, k, None))
            setattr(config, k, v)
        return self

    def __exit__(self, *exc):
        for k, (had, v) in self.old.items():
            if had:
                setattr(config, k, v)
            else:
                try:
                    delattr(config, k)
                except AttributeError:
                    pass
        return False


def t1_default_derives_from_window():
    print("\n[T1] 默认值 -> 按模型窗口推导（不再用 200k 字符）")
    with _Cfg(MAX_CONTEXT_CHARS=200000, MAX_CONTEXT_CHARS_DEFAULT=200000,
              CONTEXT_WINDOW=1000000, MODEL_MAX_TOKENS=16384):
        check("来源是 window", C.budget_source() == "window", C.budget_source())
        # [2026-10-31 用户决定] 不减输出预留，直接用满模型窗口
        want = int(1000000 * C.CHARS_PER_TOKEN * C.WINDOW_BUDGET_RATIO)
        check("预算 = 窗口 × 比例", C.budget_chars() == want,
              (C.budget_chars(), want))
        check("预算明显大于旧的 200k", C.budget_chars() > 200000,
              C.budget_chars())
        check("预算不超过模型窗口", C.budget_chars() <= 1000000,
              C.budget_chars())


def t2_explicit_wins():
    print("\n[T2] 显式设置非默认值 -> 用户的值优先")
    with _Cfg(MAX_CONTEXT_CHARS=100000, MAX_CONTEXT_CHARS_DEFAULT=200000,
              CONTEXT_WINDOW=1000000, MODEL_MAX_TOKENS=16384):
        check("来源是 config", C.budget_source() == "config", C.budget_source())
        check("预算等于用户值", C.budget_chars() == 100000, C.budget_chars())
    with _Cfg(MAX_CONTEXT_CHARS=1000000, MAX_CONTEXT_CHARS_DEFAULT=200000,
              CONTEXT_WINDOW=1000000, MODEL_MAX_TOKENS=16384):
        check("显式设成 1000000 也照用", C.budget_chars() == 1000000,
              C.budget_chars())


def t3_window_missing_falls_back():
    print("\n[T3] 窗口缺失/为 0 -> 回退到 MAX_CONTEXT_CHARS")
    with _Cfg(MAX_CONTEXT_CHARS=200000, MAX_CONTEXT_CHARS_DEFAULT=200000,
              CONTEXT_WINDOW=0, MODEL_MAX_TOKENS=16384):
        check("回退值为 200k", C.budget_chars() == 200000, C.budget_chars())
        check("来源回落 config", C.budget_source() == "config",
              C.budget_source())


def t4_41k_no_longer_full():
    print("\n[T4] 41k 字符历史不再判满（核心回归）")
    with _Cfg(MAX_CONTEXT_CHARS=200000, MAX_CONTEXT_CHARS_DEFAULT=200000,
              CONTEXT_WINDOW=1000000, MODEL_MAX_TOKENS=16384,
              CONTEXT_TOOL_CHARS=100000):
        fixed = C.fixed_overhead_chars()["chars"]
        hist = [{"role": "user", "content": "x" * 41000}]
        ratio = C.overall_ratio(hist)
        # 旧口径的复现要用**真机实测**的固定开销：测试进程只加载了少量模块，
        # 这里的 fixed 约 6 万，照它算出来只有 50%，复现不出用户看到的现象。
        # 160,574 = prompt 18,623 + tools 141,951（2026-10-31 真机 /params 实测）。
        real_fixed = 160574
        before = (41000 + real_fixed) / 200000 * 100
        check("固定开销计入预算（口径未变）", fixed > 0, fixed)
        check("旧口径下 41k 已满（复现问题）", before >= 100,
              round(before, 1))
        check("新口径下 41k 明显低于 75%%", ratio < 75, round(ratio, 1))
        check("可用余量从 3.9 万涨到 20 万以上", C.headroom_chars() > 200000,
              C.headroom_chars())


def t5_usage_fields():
    print("\n[T5] usage() 如实暴露来源与窗口")
    with _Cfg(MAX_CONTEXT_CHARS=200000, MAX_CONTEXT_CHARS_DEFAULT=200000,
              CONTEXT_WINDOW=1000000, MODEL_MAX_TOKENS=16384):
        u = C.usage([])
        check("有 budget_source", u.get("budget_source") == "window", u)
        check("有 window_tokens", u.get("window_tokens") == 1000000, u)
        check("limit 与 budget_chars 同源", u["limit"] == C.budget_chars(), u)
    txt = C.report([])
    check("report 写明预算来源", "模型窗口推导" in txt or "max_context_chars" in txt)


def t6_govern_publishes_chars_without_compaction():
    print("\n[T6] 未触发压缩时 auto_govern 也发布实测占用（进度条不再只有固定开销）")
    with _Cfg(MAX_CONTEXT_CHARS=200000, MAX_CONTEXT_CHARS_DEFAULT=200000,
              CONTEXT_WINDOW=1000000, MODEL_MAX_TOKENS=16384,
              CONTEXT_TOOL_CHARS=100000):
        hist = [{"role": "user", "content": "x" * 1000},
                {"role": "assistant", "content": "y" * 2000}]
        gov = C.auto_govern(hist)
        check("未压缩（changed=False）", gov.get("changed") is False, gov)
        check("回了 after（实测历史字符）", int(gov.get("after") or 0) == 3000,
              gov.get("after"))
        check("回了 before", int(gov.get("before") or 0) == 3000, gov)
        want = round(C.overall_ratio(hist), 1)
        check("回了 ratio_after（整请求口径）",
              abs(float(gov.get("ratio_after") or -1) - want) < 0.2,
              (gov.get("ratio_after"), want))


def t7_status_uses_measured_history():
    print("\n[T7] STATUS 没发布 ctx_chars 时，/v1/status 用实测历史补位")
    from xlly_harness.state import STATE
    from xlly_harness.server import routes_status as RS

    orig = RS._ctx_breakdown
    keys = ("ctx_chars", "ctx_ratio", "ctx_budget")
    saved = {k: STATE.get(k) for k in keys}
    try:
        for k in keys:
            STATE.pop(k, None)
        RS._ctx_breakdown = lambda: {
            "system": 19000, "tools": 18000, "fixed": 37000,
            "budget": 1000000, "window": 1000000,
            "budget_source": "window", "history": 200000,
            "hist_user": 1000, "hist_assistant": 15000,
            "hist_tool": 48000, "hist_reasoning": 130000,
        }
        ctx = RS.status()["ctx"]
        check("chars 用实测历史补位（不再是 0）",
              ctx.get("chars") == 200000, ctx.get("chars"))
        check("history 字段透传", ctx.get("history") == 200000,
              ctx.get("history"))
        # (200000 + 37000) / 1000000 = 23.7%
        check("ratio 同源重算（历史+固定开销）",
              abs(float(ctx.get("ratio") or 0) - 23.7) < 0.2,
              ctx.get("ratio"))
        # 治理层发布过的值优先（不回退成实测，避免压缩后反弹）
        STATE["ctx_chars"] = 50000
        STATE["ctx_ratio"] = 8.7
        ctx2 = RS.status()["ctx"]
        check("已发布值优先", ctx2.get("chars") == 50000,
              ctx2.get("chars"))
        check("已发布 ratio 不被重算", abs(float(ctx2.get("ratio") or 0) - 8.7) < 0.05,
              ctx2.get("ratio"))
    finally:
        RS._ctx_breakdown = orig
        for k, v in saved.items():
            if v is None:
                STATE.pop(k, None)
            else:
                STATE[k] = v


def t8_breakdown_measures_history():
    print("\n[T8] _ctx_breakdown 的 history = total_chars（含工具调用参数，不含思考）")
    from xlly_harness.agent import loop as _loop
    from xlly_harness.server import routes_status as RS

    hist = [
        {"role": "user", "content": "u" * 1000},
        {"role": "assistant", "content": "a" * 2000,
         "tool_calls": [{"function": {"name": "read_file",
                                      "arguments": "x" * 500}}],
         "reasoning_content": "r" * 9000},
        {"role": "tool", "content": "t" * 3000},
    ]
    orig = getattr(_loop, "current_history", None)
    try:
        _loop.current_history = lambda: hist
        det = RS._ctx_breakdown()
        check("history = content + 工具参数（1000+2500+3000，含包裹符）",
              6500 <= int(det.get("history") or 0) <= 6520,
              det.get("history"))
        check("思考过程单独统计（不计入 history）",
              int(det.get("hist_reasoning") or 0) == 9000,
              det.get("hist_reasoning"))
        check("history 与 context.total_chars 同源",
              int(det.get("history") or 0) == C.total_chars(hist),
              (det.get("history"), C.total_chars(hist)))
    finally:
        if orig is None:
            try:
                delattr(_loop, "current_history")
            except AttributeError:
                pass
        else:
            _loop.current_history = orig


def t9_status_is_per_session():
    print("\n[T9] /v1/status 的上下文按会话：旧会话发布值不串到新会话")
    from xlly_harness.state import STATE
    from xlly_harness.server import routes_status as RS

    orig = RS._ctx_breakdown
    keys = ("ctx_chars", "ctx_ratio", "ctx_budget", "ctx_session",
            "ctx_workspace", "session", "workspace")
    saved = {k: STATE.get(k) for k in keys}
    try:
        STATE["workspace"] = "ws"
        STATE["session"] = "s-new"
        STATE["ctx_chars"] = 200000
        STATE["ctx_ratio"] = 23.7
        STATE["ctx_session"] = "s-old"        # 发布值属于上一个会话
        STATE["ctx_workspace"] = "ws"
        RS._ctx_breakdown = lambda: {
            "system": 19000, "tools": 18000, "fixed": 37000,
            "budget": 1000000, "window": 1000000,
            "budget_source": "window", "history": 10000,
            "hist_user": 10000, "hist_assistant": 0,
            "hist_tool": 0, "hist_reasoning": 0,
        }
        ctx = RS.status()["ctx"]
        check("旧会话发布值被丢弃（用新会话实测）",
              ctx.get("chars") == 10000, ctx.get("chars"))
        # (10000 + 37000) / 1000000 = 4.7%
        check("ratio 按新会话重算（4.7%）",
              abs(float(ctx.get("ratio") or 0) - 4.7) < 0.2,
              ctx.get("ratio"))
        check("ctx 标明所属会话", ctx.get("session") == "s-new",
              ctx.get("session"))
        # 同一会话发布的实测值仍优先（不重复从磁盘量）
        STATE["ctx_session"] = "s-new"
        STATE["ctx_chars"] = 50000
        STATE["ctx_ratio"] = 8.7
        ctx2 = RS.status()["ctx"]
        check("同会话发布值优先",
              ctx2.get("chars") == 50000
              and abs(float(ctx2.get("ratio") or 0) - 8.7) < 0.05,
              (ctx2.get("chars"), ctx2.get("ratio")))
    finally:
        RS._ctx_breakdown = orig
        for k, v in saved.items():
            if v is None:
                STATE.pop(k, None)
            else:
                STATE[k] = v


if __name__ == "__main__":
    t1_default_derives_from_window()
    t2_explicit_wins()
    t3_window_missing_falls_back()
    t4_41k_no_longer_full()
    t5_usage_fields()
    t6_govern_publishes_chars_without_compaction()
    t7_status_uses_measured_history()
    t8_breakdown_measures_history()
    t9_status_is_per_session()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("上下文预算口径测试全部通过（离线）")
    sys.exit(0)

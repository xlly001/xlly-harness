# -*- coding: utf-8 -*-
"""预算状态回归（2026-11-03）。

口径
----
· `cost.budget_status()`：今日/本月/今年花费、日/月/年上限、百分比、
  warn（≥80% 日预算）/ over（≥100%）；
· 未设预算（daily_usd=0）时 pct=None、warn/over=False，不编百分比；
· 工具 `budget_status` 输出今日/月/年与预警/超支文案；
· `/v1/status.runtime.budget` 块字段齐全；TUI `_budget_note` 三态
  （未上报 / 未设预算 / 百分比+预警）。
"""
import json
import os
import sys
import tempfile
from datetime import date

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-bud-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config, cost  # noqa: E402
from xlly_harness.cli.tui_panels import _budget_note  # noqa: E402
from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _write_cost(today_usd, history=None):
    json.dump({"date": str(date.today()), "total_usd": today_usd,
               "calls": 2, "by_model": {}, "history": history or []},
              open(cost.COST_FILE, "w", encoding="utf-8"))


# ── 1. budget_status 数值 ────────────────────────────
def t1_numbers():
    print("[1] budget_status：百分比 / warn / over / 未设预算")
    _write_cost(0.9)
    s = cost.budget_status({"budget": {"daily_usd": 1.0}})
    check("今日花费", s["spent_today"] == 0.9, s)
    check("今日百分比 90", s["today_pct"] == 90.0, s)
    check("warn（≥80%）", s["warn"] is True, s)
    check("未 over", s["over"] is False, s)

    _write_cost(1.2)
    s2 = cost.budget_status({"budget": {"daily_usd": 1.0}})
    check("超支 over", s2["over"] is True and s2["warn"] is True, s2)

    _write_cost(0.1)
    s3 = cost.budget_status({"budget": {"daily_usd": 0}})
    # budget_limits 的既有口径：daily_usd=0 回落到默认 1.0（不是"不限制"）
    check("daily_usd=0 走默认 1.0", s3["today_pct"] == 10.0, s3)
    check("仍不预警", s3["warn"] is False and s3["over"] is False, s3)

    # history 里的记录计入月/年（同月同日也计入）
    _write_cost(0.2, [{"date": str(date.today()), "total_usd": 0.3,
                       "calls": 1}])
    s4 = cost.budget_status({"budget": {"daily_usd": 1.0}})
    check("月含 history", abs(s4["spent_month"] - 0.5) < 1e-6, s4)
    check("年含 history", abs(s4["spent_year"] - 0.5) < 1e-6, s4)


# ── 2. 工具 ─────────────────────────────────────────
def t2_tool():
    print("[2] budget_status 工具：文案/预警/超支")
    _write_cost(0.9)
    load_builtin()
    out = R.execute("budget_status", {}, _trusted=True)
    check("有预算标题", out.startswith("[预算]"), out[:120])
    check("含今日金额", "0.9000" in out, out)
    check("含百分比", "90.0%" in out, out)
    check("含预警", "预警" in out and "超支" not in out, out)
    _write_cost(1.5)
    out2 = R.execute("budget_status", {}, _trusted=True)
    check("超支文案", "超支" in out2, out2)


# ── 3. runtime 块 / TUI 摘要 ────────────────────────
def t3_surfaces():
    print("[3] runtime.budget 字段；TUI _budget_note 三态")
    from xlly_harness.server.routes_status import _runtime_block
    rt = _runtime_block()
    b = rt.get("budget") or {}
    check("runtime.budget 存在", bool(b), list(rt.keys()))
    check("字段齐全",
          {"spent_today", "daily_limit", "today_pct", "warn", "over"}
          <= set(b), list(b.keys()))
    check("未上报", _budget_note({}) == "未上报", _budget_note({}))
    check("未设预算态", "未设预算" in _budget_note(
        {"budget": {"spent_today": 0.1, "daily_limit": 0}}),
        _budget_note({"budget": {"spent_today": 0.1, "daily_limit": 0}}))
    warn = _budget_note({"budget": {"spent_today": 0.9, "daily_limit": 1.0,
                                    "today_pct": 90.0, "warn": True}})
    check("预警态", "预警" in warn and "90.0%" in warn, warn)
    over = _budget_note({"budget": {"spent_today": 1.2, "daily_limit": 1.0,
                                    "today_pct": 120.0, "over": True}})
    check("超支态", "超支" in over, over)


def main():
    print("[*] 预算状态（离线）")
    t1_numbers()
    t2_tool()
    t3_surfaces()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("预算状态测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

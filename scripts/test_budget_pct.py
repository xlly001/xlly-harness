# -*- coding: utf-8 -*-
"""验证预算百分比：日/月/年是否各自独立、会随花费变化。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness import cost as C   # noqa: E402

print("=== 1. 预算配置 ===")
dl, ml, yl = C.budget_limits()
print("  日预算 : $%.2f" % dl)
print("  月预算 : $%.2f  (未配置时 = 日 x 30)" % ml)
print("  年预算 : $%.2f  (未配置时 = 日 x 365)" % yl)

print()
print("=== 2. 实际花费 ===")
t, m, y = C.period_totals()
print("  今日 : $%.4f" % t)
print("  本月 : $%.4f" % m)
print("  本年 : $%.4f" % y)

print()
print("=== 3. 各自的百分比（这才是真实使用率）===")
dp, dpd, mp, yp = C.usage_percent()
print("  余 : %s   = 余额 / (余额 + 本年已花)"
      % (("%s%%" % dp) if dp is not None else "n/a(余额不可查)"))
print("  日 : %s%%   = 今日花费 / 日预算" % dpd)
print("  月 : %s%%   = 本月花费 / 月预算" % mp)
print("  年 : %s%%   = 本年花费 / 年预算" % yp)

print()
print("=== 4. 对比：旧的「占最大值」算法 ===")
vals = [v for v in (t, m, y)]
cap = max(vals) if vals else 0
if cap > 0:
    old = [int(round(v / cap * 100)) for v in vals]
    print("  日 %d%% / 月 %d%% / 年 %d%%  <- 最大的那个永远是 100%%" % tuple(old))
else:
    print("  （没有花费记录）")

print()
print("=== 5. 自定义预算试试 ===")
for cfg in ({"budget": {"daily_usd": 1.0, "monthly_usd": 10.0, "yearly_usd": 100.0}},
            {"budget": {"daily_usd": 0.5}}):
    d2, m2, y2 = C.budget_limits(cfg)
    p2 = C.usage_percent(cfg)
    print("  配置 %s" % cfg["budget"])
    print("     预算 日$%.2f 月$%.2f 年$%.2f -> 百分比 日%s%% 月%s%% 年%s%%"
          % (d2, m2, y2, p2[1], p2[2], p2[3]))

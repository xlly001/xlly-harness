# -*- coding: utf-8 -*-
"""按主人给的实际数值验算状态栏额度行。

输入（状态栏右侧文字，单位 CNY）：
    余 49.99 | 日 4.13 | 月 71.68 | 年 149.08
预算（USD，当前配置）：日 1.00 / 月 30.00 / 年 365.00
汇率按状态栏用的 7.2 折算。
"""
from datetime import date

FXR = 7.2
bal, day, mon, yr = 49.99, 4.13, 71.68, 149.08
dl, ml, yl = 1.00, 30.00, 365.00

# 折算美元
u = (day / FXR, mon / FXR, yr / FXR)
lim = (dl, ml, yl)
name = ("日", "月", "年")

print("=== 1. 折算美元（状态栏内部用的量）===")
for i in range(3):
    print("  %s  CNY %7.2f  ->  USD %8.4f   (预算 USD %.2f)"
          % (name[i], (day, mon, yr)[i], u[i], lim[i]))

print()
print("=== 2. 各自占自己预算的百分比 ===")
pcts = []
for i in range(3):
    p = u[i] / lim[i] * 100.0
    pcts.append(p)
    print("  %s  %8.4f / %6.2f = %6.2f%%  -> 显示 %d%%"
          % (name[i], u[i], lim[i], p, round(p)))

p_bal = bal / (bal + yr) * 100.0
print("  余  %.2f / (%.2f + %.2f) = %.2f%%  -> 显示 %d%%（旧口径）"
      % (bal, bal, yr, p_bal, round(p_bal)))

print()
print("=== 3. 条长（40 格）===")
BARW = 40
for i in range(3):
    ln = min(BARW, max(0, int(round(pcts[i] / 100.0 * BARW))))
    if (day, mon, yr)[i] > 0 and ln == 0:
        ln = 1
    print("  %s  %s%s  %d 格" % (name[i], "#" * ln, "." * (BARW - ln), ln))

print()
print("=== 4. 真正要命的：余额能撑多久 ===")
today = date.today()
print("  今天        : %s（本月第 %d 天）" % (today, today.day))
spent_last = mon - day
print("  昨日(10-01) : CNY %.2f" % spent_last)
if spent_last > 0 and today.day >= 2:
    print("  昨日单日花费 CNY %.2f，余额只剩 CNY %.2f" % (spent_last, bal))
    print("  -> 按昨日速度，余额 %.2f / %.2f = %.1f 天见底"
          % (bal, spent_last, bal / spent_last))
avg = mon / max(1, today.day)
print("  本月日均    : CNY %.2f  (%.2f / %d 天)" % (avg, mon, today.day))
print("  -> 按本月日均，余额还能撑 %.1f 天" % (bal / avg if avg > 0 else 0))

print()
print("=== 5. 状态栏两个口径的结论对比 ===")
print("  按预算口径 : 日%d%% 月%d%% 年%d%%   -> 看着最宽松的是「年」"
      % (round(pcts[0]), round(pcts[1]), round(pcts[2])))
print("  按余额口径 : 余额 CNY %.2f，本月已花 CNY %.2f  -> 余额已经不够本月花的"
      % (bal, mon))
print("  两者差 %.0f 倍，这就是「数字看着安全、实际快见底」的来源"
      % (mon / bal if bal > 0 else 0))

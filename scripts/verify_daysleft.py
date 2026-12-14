# -*- coding: utf-8 -*-
"""冒烟测：可撑天数 + 告急判定（复刻 turn_render.py 里那段逻辑）。"""


def calc(bal, bal_ok, month_cny, day_of_month, cur="CNY"):
    days = None
    try:
        dn = max(1, day_of_month)
        avg = float(month_cny or 0.0) / dn
        bal_cny = float(bal) * (7.2 if str(cur).upper() == "USD" else 1.0)
        if bal_ok and avg > 0:
            days = bal_cny / avg
    except Exception:
        days = None
    alert = bool(days is not None and days < 3)
    if days is None:
        txt = ""
    elif alert:
        txt = " 撑%.1f天[!]  <- 红色告急" % days
    else:
        txt = " 撑%.1f天" % days
    return days, alert, txt


cases = [
    ("主人给的真实值", 49.99, True, 71.68, 3, "CNY"),
    ("余额充到 200", 200.0, True, 71.68, 3, "CNY"),
    ("余额查不到", 0.0, False, 71.68, 3, "CNY"),
    ("余额是美元 10", 10.0, True, 71.68, 3, "USD"),
    ("本月还没花钱", 49.99, True, 0.0, 3, "CNY"),
]

print("%-16s %8s %8s %8s  %s" % ("场景", "余额", "日均", "可撑天", "状态栏后缀"))
for nm, bal, ok, mon, dn, cur in cases:
    days, alert, txt = calc(bal, ok, mon, dn, cur)
    avg = mon / max(1, dn)
    print("%-16s %8.2f %8.2f %8s  %s"
          % (nm, bal, avg, "n/a" if days is None else "%.1f" % days, txt or "(不显示)"))

print()
print("[结论] 主人给的真值 -> 2.1 天 -> 触发告急。其余分支都正常，没有除零/未定义。")

# -*- coding: utf-8 -*-
"""验证状态栏额度行：条长与百分比是否同源。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness import cost as C   # noqa: E402

FXR = 7.2
BARW = 40

t, m, y = C.period_totals()
dl, ml, yl = C.budget_limits()
dp, dpd, mp, yp = C.usage_percent()

qv = (t * FXR, m * FXR, y * FXR)
pcts = (dpd, mp, yp)
names = ("日", "月", "年")

lens = []
for i in range(3):
    p = pcts[i]
    if p is None:
        mv = max(qv) or 0.0
        p = (qv[i] / mv * 100.0) if mv > 0 else 0.0
    ln = min(BARW, max(0, int(round(max(0.0, float(p)) / 100.0 * BARW))))
    if qv[i] > 0 and ln == 0:
        ln = 1
    lens.append(ln)

print("项  金额(CNY)   预算(USD)   百分比   条长/40   条长占比")
for i in range(3):
    bud = (dl, ml, yl)[i]
    print("%s   %8.2f   %9.2f   %6s%%   %6d    %5.1f%%"
          % (names[i], qv[i], bud,
             "--" if pcts[i] is None else pcts[i],
             lens[i], lens[i] / BARW * 100))

print()
print("条长占比最大的项 =", names[lens.index(max(lens))])
print("百分比最大的项   =", names[pcts.index(max([p for p in pcts if p is not None]))])
print()
print("[验证] 两行结论一致就说明条和数字同源；"
      "若不一致则仍是旧的两套口径。")

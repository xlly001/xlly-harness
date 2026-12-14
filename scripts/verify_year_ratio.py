# -*- coding: utf-8 -*-
"""验算：改成「占年」口径后，状态栏额度行长什么样。

输入用主人给的真实值：余 49.99 / 日 4.13 / 月 71.68 / 年 149.08（CNY）
"""
BAL, DAY, MON, YR = 49.99, 4.13, 71.68, 149.08
BARW = 46

qv = (BAL, DAY, MON, YR)
qn = ("余", "日", "月", "年")
ycap = YR

print("项   金额     占年比例   条长/%d" % BARW)
lens = []
for i in range(4):
    v = max(0.0, qv[i])
    p = v / ycap * 100.0 if ycap > 0 else 0.0
    ln = min(BARW, max(0, int(round(p / 100.0 * BARW))))
    if v > 0 and ln == 0:
        ln = 1
    lens.append(ln)
    print("%s  %7.2f   %6.1f%%    %3d 格" % (qn[i], v, p, ln))

print()
print("年是不是满量程 :", lens[3] == BARW, "(条长 %d / %d)" % (lens[3], BARW))
print("百分比之和      : %.1f%%  (年 100%% + 余/日/月 各占年的份额)"
      % sum(max(0.0, qv[i]) / ycap * 100.0 for i in range(4)))
print()
print("底部花费行会显示：")
print("  日\u00a54.13(3%)  月\u00a571.68(48%)  年\u00a5149.08(100%)")

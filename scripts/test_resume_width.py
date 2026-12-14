# -*- coding: utf-8 -*-
"""窄屏（手机）下回放会刷多少行？—— Termux 可行性实测。

用法：python scripts/test_resume_width.py
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness.storage import sessions as ss          # noqa: E402
from xlly_harness.utils import os_compat as osc          # noqa: E402
from xlly_harness.cli import widths as WD                # noqa: E402
from xlly_harness.cli import inputbox as IB              # noqa: E402

ws = "default"
names = ss.list_sessions(ws)

# 挑消息最多的那个会话
best = (0, None, [])
for n in names:
    h = ss.load(ws, n) or []
    if len(h) > best[0]:
        best = (len(h), n, h)
cnt, name, hist = best
print("样本会话：%s（%d 条消息）" % (name, cnt))
print()
print("%-10s %10s %10s %10s" % ("终端宽", "渲染行数", "字符数", "耗时"))
print("-" * 44)
for w in (40, 50, 80, 120):
    osc.get_terminal_width = lambda d=80, _w=w: _w
    WD.term_width = lambda *a, **k: w
    IB.os_compat.get_terminal_width = lambda d=80, _w=w: _w
    t0 = time.time()
    buf = []
    for m in hist:
        role = m.get("role")
        txt = str(m.get("content") or "")
        if not txt.strip():
            continue
        if role == "user":
            buf.append(IB._user_box(txt, tag="你"))
        elif role == "assistant":
            for l in txt.split("\n"):
                buf.append("\u2588 " + l)
    out = "\n".join(buf)
    dt = time.time() - t0
    print("%-10s %10d %10d %9.3fs" % ("%d 列" % w, out.count("\n") + 1, len(out), dt))
print()
print("参考：多数手机终端滚动缓冲 1000~10000 行；")
print("      超出缓冲的部分滚不回去，所以行数太多时用户其实看不全。")

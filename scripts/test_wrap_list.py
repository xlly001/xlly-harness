# -*- coding: utf-8 -*-
"""验证长条目 list / numbered 在窄终端下会折行且不溢出。"""
import os
import re
import sys
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["NO_COLOR"] = "1"

from xlly_harness.cli import rich as R          # noqa: E402
from xlly_harness.cli import rich_advanced as RA  # noqa: E402
from xlly_harness.cli import statusbar as SB    # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;]*m")


def dw(s):
    s = ANSI.sub("", str(s))
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in s)


LONG = ("这是一条特别长的条目，用来验证在窄终端下会不会自动折行，"
        "以及折行之后的缩进对不对得齐、有没有把内容顶出终端边界。")
BLOCKS = [
    ("list 长条目", {"type": "list", "items": [LONG, "短条目", "另一条也挺长但没那么长的条目内容"]}),
    ("numbered 长条目", {"type": "numbered", "items": [LONG, "第二步", "第三步的内容也不短"]}),
]

ok_all = True
for w in (50, 80, 120):
    SB._tw = lambda _w=w: _w
    RA._tw = lambda _w=w: _w
    R._term_width = lambda _w=w: _w
    print("=== 终端 %d 列 ===" % w)
    for name, blk in BLOCKS:
        try:
            txt = R.render_block(blk)
            ws = [dw(l) for l in str(txt).splitlines()]
            top = max(ws) if ws else 0
            over = top > w
            if over:
                ok_all = False
            print("  [%s] %-16s 行数=%d 最宽=%d %s"
                  % ("!!" if over else "ok", name, len(ws), top,
                     "<- 溢出！" if over else ""))
        except Exception as e:
            ok_all = False
            print("  [!!] %-16s 渲染失败：%s: %s" % (name, type(e).__name__, e))
    print()

# 视觉样例
SB._tw = lambda: 72
RA._tw = lambda: 72
R._term_width = lambda: 72
print("=== 72 列下的实际样子 ===")
print(R.render_block(BLOCKS[0][1]))
print()
print(R.render_block(BLOCKS[1][1]))
print()
print("[%s] 全部%s" % ("ok" if ok_all else "!!", "无溢出" if ok_all else "存在溢出"))

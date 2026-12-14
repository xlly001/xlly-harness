# -*- coding: utf-8 -*-
"""验证 agent 回复框：宽度对齐、多档终端、内容不被吞。

用法：python scripts/test_reply_box.py
"""
import os
import re
import sys
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness.utils import os_compat          # noqa: E402
from xlly_harness.cli import inputbox as IB       # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;]*m")


def dw(s):
    s = ANSI.sub("", str(s))
    w = 0
    for ch in s:
        w += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return w


CASES = [
    ("用户框", lambda: IB._user_box("帮我看看磁盘还剩多少空间", tag="你")),
    ("agent 框", lambda: IB._reply_box("磁盘 C 盘剩 23.2GB，占 11.9%，健康状态正常。", tag="XLLY")),
    ("agent 多行", lambda: IB._reply_box("第一行内容\n第二行内容\n第三行内容", tag="XLLY")),
    ("agent 长行", lambda: IB._reply_box(
        "这是一句特别长的正文，用来验证超出框内宽度时会不会自动折行、"
        "以及折行之后左右两条竖线还对不对得齐、有没有把内容切掉。", tag="XLLY")),
    ("agent 中文混排", lambda: IB._reply_box("表格 | 宽度 | 对齐\nwin_sys | 325 行 | 右对齐", tag="XLLY")),
]

for width in (60, 100, 140):
    os_compat.get_terminal_width = lambda d=80, _w=width: _w
    print("=== 终端 %d 列 ===" % width)
    for name, fn in CASES:
        try:
            txt = fn()
            lines = txt.split("\n")
            ws = [dw(l) for l in lines if l.strip()]
            widths = sorted(set(ws))
            # 去掉缩进后和终端宽比较
            ok = all(w <= width for w in ws)
            same = len(widths) == 1
            flag = "[ok]" if (ok and same) else "[!!]"
            print("  %s %-14s %d 行，宽度集合=%s%s"
                  % (flag, name, len(lines), widths, "" if ok else "  <- 超宽！"))
        except Exception as e:
            print("  [!!] %-14s 渲染失败：%s: %s" % (name, type(e).__name__, e))
    print()

# 视觉样例（用真实宽度渲染一次）
print("=== 视觉样例 ===")
print(IB._user_box("帮我看看磁盘还剩多少空间", tag="你"))
print()
print(IB._reply_box(
    "C 盘剩 23.2GB（占 11.9%），健康状态正常。\n"
    "另外用户 PATH 里有 8 条失效路径，建议清一下。", tag="XLLY"))

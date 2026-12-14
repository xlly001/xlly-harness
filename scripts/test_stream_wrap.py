# -*- coding: utf-8 -*-
"""验证流式输出：超宽行会自己折，且每一行都带竖线。"""
import os
import re
import sys
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["NO_COLOR"] = "1"

from xlly_harness.cli import turn_render as TR   # noqa: E402
from xlly_harness.cli import statusbar as SB     # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;]*m")


def dw(s):
    s = ANSI.sub("", str(s))
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in s)


# 假的 _RICH_STATE，够 _stream_line 用
class _Fake:
    _RICH_STATE = {}


TR._RPL = lambda: _Fake

LONG = ("这是一段特别长的正文，用来验证流式输出在超过终端宽度时会不会自己折行，"
        "以及折行之后每一行是不是都还带着那条竖线，不会出现「续行光秃秃」的情况。")

for w in (40, 60, 100, 140):
    SB._tw = lambda _w=w: _w
    # turn_render 是「from .statusbar import _tw」直接引入的函数对象，
    # 光改 statusbar._tw 不影响它——必须连它自己的名字一起替换。
    TR._tw = lambda _w=w: _w
    print("=== 终端 %d 列 ===" % w)
    _Fake._RICH_STATE = {}
    TR._stream_line(LONG + "\n")
    print()

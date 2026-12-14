# -*- coding: utf-8 -*-
"""横向空间利用专项测试。

量三处：
    1. 正文流（_stream_line）——每行是否顶到终端宽度
    2. 软断行（md_fix._soft_wrap）——是否在标点处断且排满
    3. 富文本块（表格/分栏等）——复用 measure_blocks 的口径

利用率 = 内容行平均显示宽度 / 终端宽度。理想接近 100%（末行短是正常的）。
"""
import io
import os
import re
import sys
import contextlib
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["NO_COLOR"] = "1"

from xlly_harness.cli import turn_render as TR   # noqa: E402
from xlly_harness.cli import statusbar as SB     # noqa: E402
from xlly_harness.cli.md_fix import _soft_wrap   # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;]*m")


def dw(s):
    s = ANSI.sub("", str(s))
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in s)


class _F:
    _RICH_STATE = {}


TR._RPL = lambda: _F

TEXTS = {
    "长中文段": "这是一段比较长的正文，用来测试流式输出在超过终端宽度时会不会自己折行，"
                "以及折行之后每一行是不是都用满了横向宽度，而不是留出一大片空白。",
    "中英混排": "输出文件到 assets/xlly_avatar.png，同时还有 tool_context_stats 这种长名字，"
                "以及 1200 ms 这样的数字混排在一起，测试断行点是否合理。",
    "短句": "行吧。",
    "长串无空格": "a" * 120,
}

print("=" * 68)
print("一、正文流（_stream_line）的横向利用")
print("=" * 68)
for W in (40, 60, 100, 120):
    SB._tw = lambda _w=W: _w
    TR._tw = lambda _w=W: _w
    print("终端 %d 列：" % W)
    for name, txt in TEXTS.items():
        _F._RICH_STATE = {}
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            TR._stream_line(txt + "\n")
        lines = [l for l in buf.getvalue().split("\n") if l.strip()]
        ws = [dw(l) for l in lines]
        if not ws:
            print("   %-10s （无输出）" % name)
            continue
        # 去掉前缀 "█ " 的 2 列
        body = [max(0, w - 2) for w in ws]
        avg = sum(body) / float(len(body))
        # 除末行外，其余行应接近满宽
        full = body[:-1] if len(body) > 1 else body
        worst = min(full) if full else 0
        flag = "[ok]" if (W <= 20 or worst >= W * 0.8) else "[!!]"
        print("   %s %-10s 行数 %-3d 平均 %3.0f/%d = %3.0f%%  最窄行 %d"
              % (flag, name, len(body), avg, W, avg / W * 100, worst))
    print()

print("=" * 68)
print("二、软断行（思考框用的就是它）")
print("=" * 68)
LONG = ("这是一段比较长的思考内容，包含逗号、句号和别的标点，用来验证换行是否合理，"
        "以及每一行是不是都用满了横向宽度。")
for W in (40, 60, 100):
    segs = _soft_wrap(LONG, W) or []
    ws = [dw(s) for s in segs]
    avg = sum(ws) / float(len(ws)) if ws else 0
    full = ws[:-1] if len(ws) > 1 else ws
    print("  终端 %3d 列：行数 %d  平均 %3.0f (%3.0f%%)  最窄行 %d  总宽 %d/%d"
          % (W, len(segs), avg, avg / W * 100, min(full) if full else 0,
             sum(ws), dw(LONG)))

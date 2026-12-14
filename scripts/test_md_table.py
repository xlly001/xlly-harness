# -*- coding: utf-8 -*-
"""验证：正文流里的 markdown 表格能否被画成真表格。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["NO_COLOR"] = "1"

from xlly_harness.cli import turn_render as TR   # noqa: E402
from xlly_harness.cli import statusbar as SB     # noqa: E402


class _F:
    _RICH_STATE = {}


TR._RPL = lambda: _F
SB._tw = lambda: 100
TR._tw = lambda: 100

MD = (
    "先看差异点：\n"
    "| 差异点 | Windows | Termux |\n"
    "|---|---|---|\n"
    "| 数据目录 | U 盘 FAT32 | ext4 |\n"
    "| SQLite WAL | 可能不支持 | 支持 |\n"
    "后面还有正文。\n"
)
print("=== 输入（markdown 原文）===")
for l in MD.split("\n"):
    print("  " + l)
print()
print("=== 经过 _stream_line 之后的实际输出 ===")
_F._RICH_STATE = {}
TR._stream_line(MD)
print()
print("=== 判定 ===")
# 重新跑一次抓文本
import io
import contextlib
buf = io.StringIO()
_F._RICH_STATE = {}
with contextlib.redirect_stdout(buf):
    TR._stream_line(MD)
out = buf.getvalue()
if any(c in out for c in "┌├┬╭│─"):
    print("  [ok] 画成了带边框的表格")
else:
    print("  [!!] 还是 markdown 原文")
print()
print("--- 原始输出 repr 前 200 ---")
print(repr(out[:200]))

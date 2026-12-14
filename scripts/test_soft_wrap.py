# -*- coding: utf-8 -*-
"""验证软断行：断点是否合理、每行是否用满宽度。"""
import os
import sys
import unicodedata

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness.cli.md_fix import _soft_wrap   # noqa: E402


def dw(s):
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in str(s))


TEXT = ("这是一段比较长的思考内容，包含逗号、句号和别的标点，"
        "用来验证换行是否合理，以及每一行是不是都用满了横向宽度，"
        "而不是出现大量留白或把词语从中间切断的情况。")

print("原文：%s" % TEXT)
print("原文显示宽度：%d" % dw(TEXT))
print()
for w in (40, 60, 100):
    segs = _soft_wrap(TEXT, w) or []
    print("=== 每行宽度上限 %d ===" % w)
    total = 0
    for s in segs:
        d = dw(s)
        total += d
        marks = []
        if d > w:
            marks.append("超宽！")
        if d < w * 0.6:
            marks.append("没排满")
        print("  [%3d] %s  %s" % (d, s, " ".join(marks)))
    print("  行数 %d，总宽 %d（原 %d）%s"
          % (len(segs), total, dw(TEXT),
             "[ok] 内容完整" if total == dw(TEXT) else "[!!] 宽度对不上"))
    print()

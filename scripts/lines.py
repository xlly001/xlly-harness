# -*- coding: utf-8 -*-
"""列出若干 Python 文件的总行数（写文件树用）。"""
import sys

for p in sys.argv[1:]:
    try:
        n = sum(1 for _ in open(p, encoding="utf-8", errors="replace"))
        print("%-46s %5d 行" % (p, n))
    except Exception as e:
        print("%-46s 读取失败：%s" % (p, e))

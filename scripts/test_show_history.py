# -*- coding: utf-8 -*-
"""只抓 _show_resumed_history 的头部与统计，不刷屏。

用法：python scripts/test_show_history.py
"""
import io
import os
import sys
import time
import contextlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness.cli import repl as R   # noqa: E402

t0 = time.time()
buf = io.StringIO()
try:
    with contextlib.redirect_stdout(buf):
        R._show_resumed_history()
except Exception as e:
    print("[!!] 调用失败：%s: %s" % (type(e).__name__, e))
    raise SystemExit(1)

out = buf.getvalue()
dt = time.time() - t0
lines = out.split("\n")
print("=== 输出统计 ===")
print("  总行数 :", len(lines))
print("  总字符 :", len(out))
print("  耗时   : %.3fs" % dt)
print()
print("=== 头 5 行（看标题是'完整恢复'还是'最近6条'）===")
for l in lines[:5]:
    print("  " + l[:110])
print()
print("=== 尾 3 行 ===")
for l in lines[-4:]:
    if l.strip():
        print("  " + l[:110])
print()
# 判定
head = "\n".join(lines[:5])
if "完整恢复" in head:
    print("[ok] 跑的是「完整恢复」版本")
elif "最近" in head and "条" in head:
    print("[!!] 跑的还是「只给最近几条」的旧版")
else:
    print("[?] 标题没匹配上，看上面原文")

# -*- coding: utf-8 -*-
"""扫描常见目录里最近的图片，供用户认领（替代文件选择器）。

用途：文件选择器在当前进程里还没生效时，用它把最近的截图列出来，
用户报个编号即可。改图后重新跑就行。

用法：python scripts/find_recent_images.py [目录...]
"""
import os
import sys
import time

HOME = os.path.expanduser("~")
DEFAULTS = [
    os.path.join(HOME, "Desktop"),
    os.path.join(HOME, "Pictures"),
    os.path.join(HOME, "Pictures", "Screenshots"),
    os.path.join(HOME, "Downloads"),
    os.path.join(HOME, "OneDrive", "Pictures"),
    os.path.join(HOME, "OneDrive", "桌面"),
    os.path.join(HOME, "AppData", "Local", "Temp"),
]
EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")

roots = sys.argv[1:] or DEFAULTS
# [2026-10-02] cmd 会把引号一起传进来，路径得先剥掉两端的引号，
# 否则 os.path.isdir 永远失败（表现成「扫描过的目录：[--] "C:\..."」）。
roots = [r.strip().strip('"').strip("'") for r in roots]
found = []
for r in roots:
    if not os.path.isdir(r):
        continue
    # 递归扫（限深度 3，避免把整个盘翻一遍）
    base_depth = r.rstrip("\\/").count(os.sep)
    for dp, dn, fn in os.walk(r):
        if dp.count(os.sep) - base_depth >= 3:
            dn[:] = []
            continue
        dn[:] = [d for d in dn if d not in ("__pycache__", "node_modules", ".git")]
        for name in fn:
            if not name.lower().endswith(EXTS):
                continue
            p = os.path.join(dp, name)
            try:
                st = os.stat(p)
            except Exception:
                continue
            found.append((st.st_mtime, st.st_size, p))

found.sort(reverse=True)
print("找到 %d 张图片（按修改时间倒序，最多列 15 张）" % len(found))
print("-" * 72)
for i, (mt, sz, p) in enumerate(found[:15], 1):
    t = time.strftime("%m-%d %H:%M", time.localtime(mt))
    print("%2d. %s  %7.0fKB  %s" % (i, t, sz / 1024.0, p))
if not found:
    print("（常见目录里没找到图片）")
    print("扫描过的目录：")
    for r in roots:
        print("   %s  %s" % ("[ok]" if os.path.isdir(r) else "[--]", r))

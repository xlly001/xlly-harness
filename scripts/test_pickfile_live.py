# -*- coding: utf-8 -*-
"""直接在当前终端里试一次文件选择器（会真弹窗）。

用途：区分两种可能——
    A. 弹窗正常 -> 说明代码没问题，之前没生效是因为服务端还是旧进程
    B. 弹不出来 -> 说明是代码/环境问题，把报错发出来

用法：python scripts/test_pickfile_live.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness.cli import media_picker as MP   # noqa: E402

print("平台            :", os.name)
print("available()     :", MP.available())
print("PowerShell      :", MP._powershell_available())
print()
print("准备弹窗……如果 5 秒内没弹出，说明这条路不通。")
print("（弹出来后随便选个文件，或点取消都行）")
try:
    paths = MP._pick_windows(multi=False, kind="file")
    if paths:
        print()
        print("[ok] 选中：", paths[0])
        print("     大小：%d 字节" % os.path.getsize(paths[0]))
    else:
        print()
        print("[ok] 弹窗工作正常，只是你点了取消（返回空列表）")
except Exception as e:
    print()
    print("[!!] 失败：%s: %s" % (type(e).__name__, e))

print()
print("再试一次通过工具层（走 pick_native，等价于 agent 调用）：")
try:
    p, err = MP.pick_native(kind="file", timeout=120)
    print("     结果：", p or ("未选到：" + str(err)))
except Exception as e:
    print("     [!!] %s: %s" % (type(e).__name__, e))

# -*- coding: utf-8 -*-
"""便携性守卫：检查 win_* 工具是否写死了机器相关的东西。

检查三件事：
    1) 有没有硬编码盘符路径（C:\\... D:\\...）—— 换机器就失效
    2) 导入期是否安全（模块 import 时不能碰平台相关 API）
    3) 能力探测是否可用（win_adapt.probe）

用法：python scripts/check_portable.py
"""
import io
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
TOOLS = os.path.join(ROOT, "xlly_harness", "tools")

# 匹配 Python 字符串里的盘符路径，如 "C:\\Windows\\Temp"
DRIVE_PAT = re.compile(r'''["']([A-Za-z]):\\([^"']*)["']''')
# 注册表根、URL、盘符单独出现的不算
ALLOW = ("://", "HKLM", "HKCU", "http", "https")

bad = []
for f in sorted(os.listdir(TOOLS)):
    if not (f.startswith("win_") and f.endswith(".py")):
        continue
    path = os.path.join(TOOLS, f)
    with open(path, encoding="utf-8", errors="replace") as fh:
        for n, line in enumerate(fh, 1):
            s = line.strip()
            if s.startswith("#"):
                continue
            for m in DRIVE_PAT.finditer(line):
                frag = m.group(0)
                if any(a in frag for a in ALLOW):
                    continue
                # 测试样例、说明文字里的路径提示不算（但会列出来给人看）
                bad.append((f, n, line.strip()[:110]))

print("=== 1. 硬编码路径检查 ===")
if not bad:
    print("  [ok] 没有发现硬编码盘符路径")
else:
    for f, n, t in bad:
        print("  [!!] %s:%d  %s" % (f, n, t))
    print("  共 %d 处。注意：出现在报错提示/示例里的路径可以接受，实际取值必须走环境变量。" % len(bad))

print("=== 2. 导入安全检查 ===")
import importlib
mods = sorted(x[:-3] for x in os.listdir(TOOLS)
              if x.startswith("win_") and x.endswith(".py"))
fail = 0
for m in mods:
    try:
        importlib.import_module("xlly_harness.tools." + m)
    except Exception as e:
        fail += 1
        print("  [!!] %s 导入失败：%s: %s" % (m, type(e).__name__, e))
print("  %s 导入 %d 个模块，失败 %d 个" % ("[ok]" if fail == 0 else "[!!]", len(mods), fail))

print("=== 3. 能力探测 ===")
try:
    from xlly_harness.tools import win_adapt
    c = win_adapt.probe()
    print("  [ok] 系统盘 %s，管理员=%s，PowerShell=%s"
          % (c["system_drive"] or "?", c["is_admin"], c["ps_version"]))
    print("       可用命令 %d 个，缺失 %d 个" % (len(c["commands"]), len(c["missing"])))
    if c["missing"]:
        print("       缺失：%s" % ", ".join(sorted(c["missing"])))
except Exception as e:
    print("  [!!] 探测失败：%s: %s" % (type(e).__name__, e))

print("=== 4. 工具总数 ===")
try:
    from xlly_harness.tools import registry
    n = len([x for x in registry.TOOL_MAP if x.startswith("win_")])
    print("  [ok] 注册了 %d 个 win_* 工具" % n)
except Exception as e:
    print("  [!!] 读取注册表失败：%s" % e)

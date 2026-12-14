# -*- coding: utf-8 -*-
"""自检新写的 Windows 工具模块：语法 + 导入 + 注册。"""
import os
import sys
import py_compile
import importlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

_TD = os.path.join(ROOT, "xlly_harness", "tools")
MODS = sorted(f[:-3] for f in os.listdir(_TD)
              if f.startswith("win_") and f.endswith(".py"))

print("=== 语法检查 ===")
for m in MODS:
    p = os.path.join(ROOT, "xlly_harness", "tools", m + ".py")
    try:
        py_compile.compile(p, doraise=True)
        print("  [ok] %s.py" % m)
    except Exception as e:
        print("  [!!] %s.py -> %s" % (m, e))

print("=== 导入与注册 ===")
try:
    from xlly_harness.tools import registry
except Exception as e:
    print("  [!!] 导入 registry 失败：%s: %s" % (type(e).__name__, e))
    raise SystemExit(1)

for m in MODS:
    try:
        importlib.import_module("xlly_harness.tools." + m)
        print("  [ok] 导入 %s" % m)
    except Exception as e:
        print("  [!!] 导入 %s 失败：%s: %s" % (m, type(e).__name__, e))

names = sorted(n for n in registry.TOOL_MAP if n.startswith("win_"))
print("=== 注册结果：%d 个 win_* 工具 ===" % len(names))
for n in names:
    spec = None
    for t in registry.TOOLS:
        if t["function"]["name"] == n:
            spec = t["function"]
            break
    req = (spec or {}).get("parameters", {}).get("required", [])
    desc = (spec or {}).get("description", "")[:40]
    print("  %-14s 必填=%-16s %s" % (n, ",".join(req) or "-", desc))

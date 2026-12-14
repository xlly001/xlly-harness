# -*- coding: utf-8 -*-
"""全项目自查：语法 / 包结构 / 硬编码 / 规模 / 工具注册一致性。

用法：python scripts/audit_project.py
"""
import os
import re
import sys
import ast
import py_compile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

SKIP_DIRS = {"__pycache__", ".git", "_bak", "runtime", "node_modules", ".venv", "assets"}

DRIVE_PAT = re.compile(r'''["']([A-Za-z]):\\([^"']{2,})["']''')
ALLOW_PAT = ("://", "HKLM", "HKCU", "http")

py_files = []
for dp, dn, fn in os.walk(ROOT):
    dn[:] = [d for d in dn if d not in SKIP_DIRS and not d.startswith(".")]
    for f in fn:
        if f.endswith(".py"):
            py_files.append(os.path.join(dp, f))

print("=== 1. 语法编译（全部 %d 个 .py）===" % len(py_files))
bad_syntax = []
total_lines = 0
for p in py_files:
    try:
        with open(p, encoding="utf-8", errors="replace") as fh:
            src = fh.read()
        total_lines += src.count("\n") + 1
        # 用 ast 解析查语法，不写 .pyc —— py_compile(cfile=os.devnull)
        # 在 Windows 上会因为 devnull 是 "nul" 设备而报 FileExistsError
        ast.parse(src, filename=p)
    except SyntaxError as e:
        bad_syntax.append((p, "SyntaxError 第 %s 行：%s" % (e.lineno, e.msg)))
    except Exception as e:
        bad_syntax.append((p, "%s: %s" % (type(e).__name__, e)))
if bad_syntax:
    for p, msg in bad_syntax[:20]:
        print("  [!!] %s\n       %s" % (os.path.relpath(p, ROOT), msg))
    print("  语法错误 %d 个" % len(bad_syntax))
else:
    print("  [ok] 全部通过，共 %d 行代码" % total_lines)

print()
print("=== 2. 包结构（缺 __init__.py 的目录）===")
missing_init = []
for dp, dn, fn in os.walk(os.path.join(ROOT, "xlly_harness")):
    dn[:] = [d for d in dn if d not in SKIP_DIRS and not d.startswith(".")]
    if "__init__.py" not in fn and any(f.endswith(".py") for f in fn):
        missing_init.append(os.path.relpath(dp, ROOT))
if missing_init:
    for d in missing_init:
        print("  [!!] %s" % d)
else:
    print("  [ok] 包结构完整")

print()
print("=== 3. 硬编码机器相关路径 ===")
hits = []
for p in py_files:
    if "scripts" in p.replace("\\", "/").split("/")[-2:-1] and "gen_xlly" in p:
        continue
    try:
        with open(p, encoding="utf-8", errors="replace") as fh:
            for n, line in enumerate(fh, 1):
                s = line.strip()
                if s.startswith("#"):
                    continue
                for m in DRIVE_PAT.finditer(line):
                    frag = m.group(0)
                    if any(a in frag for a in ALLOW_PAT):
                        continue
                    hits.append((os.path.relpath(p, ROOT), n, s[:100]))
    except Exception:
        continue
if hits:
    for f, n, t in hits[:25]:
        print("  [!!] %s:%d  %s" % (f, n, t))
    print("  共 %d 处（提示性文字/示例可接受，取值必须走环境变量）" % len(hits))
else:
    print("  [ok] 没有发现硬编码盘符路径")

print()
print("=== 4. 工具注册一致性 ===")
try:
    from xlly_harness.tools import load_builtin, registry
    res = load_builtin()
    tools = registry.TOOL_MAP
    print("  模块 %d / 工具 %d / 加载失败 %d"
          % (len(res.get("loaded", [])), len(tools), len(res.get("failed") or {})))
    problems = []
    seen = {}
    for t in registry.TOOLS:
        fn = t.get("function", {})
        name = fn.get("name")
        if not name or not fn.get("description"):
            problems.append("schema 不完整：%s" % name)
        params = fn.get("parameters", {})
        req = params.get("required", [])
        props = params.get("properties", {})
        for r in req:
            if r not in props:
                problems.append("%s 的必填参数 %s 没在 properties 里" % (name, r))
        seen[name] = seen.get(name, 0) + 1
    dup = [k for k, v in seen.items() if v > 1]
    if dup:
        problems.append("重复注册：%s" % ", ".join(dup[:10]))
    if problems:
        for x in problems[:20]:
            print("  [!!] %s" % x)
    else:
        print("  [ok] schema 完整、必填参数齐全、无重复注册")
except Exception as e:
    print("  [!!] 检查失败：%s: %s" % (type(e).__name__, e))

print()
print("=== 5. 规模统计 ===")
print("  Python 文件 %d 个，代码 %d 行" % (len(py_files), total_lines))
tests = len([p for p in py_files if os.sep + "tests" + os.sep in p])
print("  其中测试 %d 个" % tests)

# -*- coding: utf-8 -*-
"""零新增依赖体检（0.28 新增）。

为什么必须有这个测试
--------------------
本盘是**零依赖可移动 U 盘版**：`runtime/py-libs` 里只有
pillow / requests / rich / textual / pypdf 等 16 个包，连 numpy 都没有。
一次不小心的 `import numpy` 或 `import yaml` 就能让整个卖点作废
（插到没装 Python 的机器上直接 ImportError）。

做法
----
用 ast 静态扫描 import，不执行模块代码：
  * 0.28 新增/改动的模块 —— **必须**只用标准库或既有依赖白名单，否则测试失败；
  * 其余既有模块 —— 只统计报告，不判失败（历史包袱不该由这个测试背）。
"""
import ast
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

PKG = os.path.join(ROOT, "xlly_harness")

#: 盘上 runtime/py-libs 确实存在的第三方包（实测 16 个）+ 常见别名
ALLOWED_THIRD_PARTY = {
    "PIL", "requests", "rich", "textual", "pypdf", "markdown_it",
    "mdit_py_plugins", "linkify_it", "mdurl", "pygments", "platformdirs",
    "certifi", "charset_normalizer", "idna", "urllib3", "typing_extensions",
}

#: 0.28 本轮新增/改动、必须严格遵守零依赖的模块（相对包根的路径）
STRICT_FILES = {
    "errors.py",
    "safety/double_confirm.py",
    "agent/noise_filter.py",
    "ckg/__init__.py", "ckg/chunker.py", "ckg/store.py",
    "ckg/build.py", "ckg/query.py",
    "plugin_state.py",
    "batch/__init__.py", "batch/parser.py", "batch/runner.py",
    "cli/task_cmds.py", "cli/ckg_cmds.py", "cli/plugin_cmds.py",
    "cli/batch_cmds.py",
    "storage/task_checkpoint.py",
    "tools/ckg_tools.py", "tools/task_tools.py", "tools/batch_tools.py",
    "tools/file_diff.py", "tools/_file_reads.py",
}

STDLIB = set(getattr(sys, "stdlib_module_names", ())) | {
    "__future__", "typing", "dataclasses",
}

fails = []


def check(name, got, want):
    ok = (got == want)
    print(("[ok] " if ok else "[!!] ") + f"{name}  got={got!r} want={want!r}")
    if not ok:
        fails.append(name)


def top_imports(path):
    """返回该文件里所有顶层 import 的根模块名。"""
    with open(path, "r", encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename=path)
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                names.add(a.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                continue                      # 相对 import：包内
            if node.module:
                names.add(node.module.split(".")[0])
    return names


def is_ok(mod):
    if not mod:
        return True
    if mod in STDLIB:
        return True
    if mod in ALLOWED_THIRD_PARTY:
        return True
    if mod == "xlly_harness":
        return True
    return False


strict_violations = []
other_third_party = {}
scanned = 0
missing_strict = []

for dirpath, dirnames, filenames in os.walk(PKG):
    dirnames[:] = [d for d in dirnames
                   if d not in ("__pycache__", "cli.bak-20261005-1600")]
    for fn in filenames:
        if not fn.endswith(".py"):
            continue
        p = os.path.join(dirpath, fn)
        rel = os.path.relpath(p, PKG).replace("\\", "/")
        scanned += 1
        try:
            mods = top_imports(p)
        except SyntaxError:
            continue
        bad = sorted(m for m in mods if not is_ok(m))
        if rel in STRICT_FILES:
            if bad:
                strict_violations.append((rel, bad))
        else:
            for m in bad:
                other_third_party.setdefault(m, []).append(rel)

print(f"扫描 {scanned} 个 .py；严格名单 {len(STRICT_FILES)} 个")

check_true_ok = True
print("\n=== A) 0.28 新增模块必须零新增依赖 ===")
if strict_violations:
    for rel, bad in strict_violations:
        print(f"  [!!] {rel} -> {bad}")
check("严格名单无违规", bool(strict_violations), False)

print("\n=== B) 严格名单里的文件是否真的存在（防名单漂移）===")
for rel in sorted(STRICT_FILES):
    if not os.path.isfile(os.path.join(PKG, rel.replace("/", os.sep))):
        missing_strict.append(rel)
if missing_strict:
    print("  尚未落地（可能是别的并行工作流还未完成）：",
          ", ".join(missing_strict))
check("名单文件都已存在", bool(missing_strict), False)

print("\n=== C) 既有模块的第三方 import（仅报告，不判失败）===")
if other_third_party:
    for m, files in sorted(other_third_party.items()):
        print(f"  {m}: {len(files)} 处，例如 {files[0]}")
else:
    print("  （无）")

if fails:
    print(f"\n失败 {len(fails)} 项：{fails}")
    sys.exit(1)
print("\n零新增依赖体检通过")

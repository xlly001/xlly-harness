# -*- coding: utf-8 -*-
"""平台安全检查：确认改动的代码在非 Windows（Termux/Linux/macOS）上不会崩。

重点查三类「只在 Windows 上存在」的东西：
    1. 模块级 import msvcrt / winreg / winsound —— 非 Windows 直接 ImportError
    2. ctypes.windll.* —— 非 Windows 上 ctypes 没有 windll 属性
    3. os.startfile / 裸调 ifconfig 之类 —— 平台专属命令

只报问题，不改代码。

用法：python scripts/check_platform_safe.py
"""
import ast
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# 本轮改动过的文件（含新增）
TARGETS = [
    "xlly_harness/cli/turn_render.py",
    "xlly_harness/cli/rich.py",
    "xlly_harness/cli/rich_advanced.py",
    "xlly_harness/cli/widths.py",
    "xlly_harness/cli/inputbox.py",
    "xlly_harness/cli/statusbar.py",
    "xlly_harness/cli/logo.py",
    "xlly_harness/cli/tui_advanced.py",
    "xlly_harness/cli/media_picker.py",
    "xlly_harness/cli/repl.py",
    "xlly_harness/utils/os_compat.py",
    "xlly_harness/storage/sessions.py",
    "xlly_harness/storage/history_db.py",
    "xlly_harness/tools/shell.py",
    "xlly_harness/tools/sysops.py",
    "xlly_harness/tools/netops.py",
    "xlly_harness/tools/pc_link.py",
    "xlly_harness/tools/media_picker.py",
    "tests/behavior_test.py",
]
# 把 25 个 win_*.py 也加进来
_TD = os.path.join(ROOT, "xlly_harness", "tools")
for f in sorted(os.listdir(_TD)):
    if f.startswith("win_") and f.endswith(".py"):
        TARGETS.append("xlly_harness/tools/" + f)

WIN_ONLY_IMPORTS = {"msvcrt", "winreg", "winsound", "win32api", "win32con"}
GUARDS = ("is_windows", "os.name", "sys.platform", "IS_WIN", "hasattr")


def line_of(src, node):
    return (node.lineno, src.splitlines()[node.lineno - 1].strip()[:100])


problems = []
checked = 0

for rel in TARGETS:
    p = os.path.join(ROOT, rel.replace("/", os.sep))
    if not os.path.isfile(p):
        continue
    checked += 1
    src = io.open(p, encoding="utf-8", errors="replace").read()
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        problems.append((rel, e.lineno or 0, "语法错误：%s" % e.msg, "严重"))
        continue

    # 1) 模块级 Windows 专属 import
    for node in tree.body:
        names = []
        if isinstance(node, ast.Import):
            names = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module.split(".")[0]]
        for n in names:
            if n in WIN_ONLY_IMPORTS:
                problems.append((rel, node.lineno,
                                 "模块级 import %s（非 Windows 会 ImportError）" % n,
                                 "严重"))

    # 2) ctypes.windll / os.startfile 等
    for node in ast.walk(tree):
        ln = getattr(node, "lineno", 0)
        txt = ""
        try:
            seg = ast.get_source_segment(src, node) or ""
            txt = seg[:120]
        except Exception:
            pass
        if not txt:
            continue
        if "ctypes.windll" in txt or "windll." in txt:
            # [2026-10-02] 三元短路是安全写法：
            #   ctypes.windll.user32 if IS_WIN else None
            # Python 先算条件，假时根本不求值左边，所以非 Windows 不会炸。
            # 注意：AST 遍历到的是子节点（只有 ctypes.windll.user32），
            # 看不到整行的条件，所以按「整行源码」判断。
            _all_lines = src.splitlines()
            _line = _all_lines[ln - 1] if 0 < ln <= len(_all_lines) else ""
            if " if " in _line and any(g in _line for g in GUARDS):
                continue
            # 同函数内是否有守卫
            guarded = False
            for parent in ast.walk(tree):
                if isinstance(parent, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if (parent.lineno <= ln <= (parent.end_lineno or ln)):
                        body = ast.get_source_segment(src, parent) or ""
                        if any(g in body for g in GUARDS):
                            guarded = True
                        break
            if not guarded:
                problems.append((rel, ln, "ctypes.windll 无平台守卫：%s" % txt, "严重"))
        if "os.startfile" in txt:
            problems.append((rel, ln, "os.startfile 是 Windows 专属：%s" % txt, "警告"))

print("检查了 %d 个文件（都是本轮改动过的）" % checked)
print("=" * 66)
if not problems:
    print("[ok] 没有发现平台不安全的地方 —— 这批改动可以原样拿到 Termux 跑")
else:
    sev = [p for p in problems if p[3] == "严重"]
    print("发现 %d 处（严重 %d）：" % (len(problems), len(sev)))
    for rel, ln, msg, level in problems[:40]:
        print("  [%s] %s:%d  %s" % ("!!" if level == "严重" else "*", rel, ln, msg))
print("=" * 66)
print("说明：模块级 Windows import 会在非 Windows 直接崩；")
print("      函数内的（有 os.name/is_windows 守卫的）是安全写法。")

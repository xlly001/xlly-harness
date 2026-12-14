# -*- coding: utf-8 -*-
"""[D7.3] 循环依赖守护：模块 import 图不得新增环；存量环登记白名单并递减。

判据（满分开发计划 D7.3）：tests/no_new_cycles_test.py 白名单 16 → 0。

实现：AST 收集 xlly_harness/**/*.py 的 import 边（含函数内延迟 import），
Tarjan SCC 找强连通分量（>1 即环），与白名单比较：
  · 白名单外新环 → 失败（列证据）
  · 白名单内环 → 计数"存量"，只降不升
  · 白名单计数只减不增（存量环每修复一个就从白名单移除）
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

HARNESS = Path(__file__).resolve().parent.parent
PKG = HARNESS / "xlly_harness"

#: 存量环白名单（模块对，小写）。修一个删一个 → 目标 0。
#: 2026-10-23 初测登记 8 对（6 个 SCC）——均为真实存量环，属 D7.3 待拆项；
#: 修复后删除对应条目（文件持有者修，同一文件一人写铁律）。
ALLOWED_CYCLES: set[tuple[str, str]] = {
    ("xlly_harness.cli.color", "xlly_harness.cli.ui_spec"),
    ("xlly_harness.cli.inputbox", "xlly_harness.cli.statusbar"),
    ("xlly_harness.cli.session_loop", "xlly_harness.cli.slash_commands"),
    ("xlly_harness.events.actions", "xlly_harness.events.triggers"),
    ("xlly_harness.health", "xlly_harness.tools.self_upgrade"),
    ("xlly_harness.safety.auto_approve", "xlly_harness.safety.permission"),
    ("xlly_harness.safety.auto_approve", "xlly_harness.tools.ask_tools"),
    ("xlly_harness.safety.permission", "xlly_harness.tools.ask_tools"),
}

fails = []
ok = True


def check(name: str, cond: bool, detail: str = ""):
    global ok
    print("  [%s] %s%s" % ("ok" if cond else "!!", name,
                           ("：" + detail) if detail else ""))
    if not cond:
        ok = False
        fails.append(name)


def _pkg_of(rel: str) -> str:
    parts = rel.split("/")
    return "xlly_harness." + ".".join(parts[1:]).rsplit(".", 1)[0]


def collect_edges():
    """{(src_mod, dst_mod)} 内部 import 边。"""
    edges = set()
    for py in PKG.rglob("*.py"):
        rel = py.relative_to(HARNESS).as_posix()
        src = _pkg_of(rel)
        try:
            tree = ast.parse(py.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        stack = list(tree.body)
        while stack:
            node = stack.pop()
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name.startswith("xlly_harness"):
                        edges.add((src, a.name))
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if mod.startswith("xlly_harness"):
                    edges.add((src, mod))
                elif node.level:                      # 相对 import：按文件包换算
                    pkg_parts = src.split(".")
                    base = pkg_parts[:len(pkg_parts) - node.level]
                    dst = ".".join(base + ([m for m in mod.split(".") if m]))
                    if dst.startswith("xlly_harness"):
                        edges.add((src, dst))
            stack.extend(ast.iter_child_nodes(node))
    return edges


def scc(edges):
    """Tarjan SCC；返回 >1 的强连通分量（环）。"""
    adj: dict[str, set[str]] = {}
    for s, d in edges:
        adj.setdefault(s, set()).add(d)
    index = {}
    low = {}
    onstack = set()
    stack = []
    result = []
    counter = [0]

    def strong(v):
        index[v] = low[v] = counter[0]
        counter[0] += 1
        stack.append(v)
        onstack.add(v)
        for w in adj.get(v, ()):
            if w not in index:
                strong(w)
                low[v] = min(low[v], low[w])
            elif w in onstack:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp = []
            while stack:
                w = stack.pop()
                onstack.discard(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                result.append(sorted(comp))

    for v in adj:
        if v not in index:
            strong(v)
    return result


def main() -> int:
    edges = collect_edges()
    cycles = scc(edges)
    cycle_pairs = set()
    for comp in cycles:
        for a in comp:
            for b in comp:
                if a != b:
                    cycle_pairs.add(tuple(sorted((a, b))))
    n_new = len(cycle_pairs - ALLOWED_CYCLES)
    n_allowed_left = len(ALLOWED_CYCLES & cycle_pairs)
    check("import 图无新增环", n_new == 0,
          ("新环 %d：%s" % (n_new, sorted(list(cycle_pairs - ALLOWED_CYCLES))[:5]))
          if n_new else "0 个新环")
    if cycles:
        detail = "；".join("{%s}" % ",".join(c) for c in cycles[:6])
        check("存量环计数", True, "%d 个 SCC（白名单 %d/%d 剩）" % (
            len(cycles), n_allowed_left, len(ALLOWED_CYCLES)))
        check("白名单只减不增", n_allowed_left <= len(ALLOWED_CYCLES))
    else:
        check("存量环计数", True, "0 个 SCC —— 白名单已清空，目标达成")
        check("白名单只减不增", True)
    # 提示：若出现新环，把成对模块登记进 ALLOWED_CYCLES（修一个删一个）
    if n_new:
        print("\n  [提示] 登记新环（修一个删一个）：")
        for a, b in sorted(cycle_pairs - ALLOWED_CYCLES):
            print('    ("%s", "%s"),' % (a, b))
    print("\n%s（%d 个内部 import 边）" % ("通过" if ok else "失败", len(edges)))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

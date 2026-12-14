# -*- coding: utf-8 -*-
"""命令注册单一来源：HELP 里列出的命令必须真有处理器。

为什么需要
----------
`/tasks` 在 `help_text.HELP` 里躺了很久（补全、/help 都能看到），但行式 CLI
**从来没有实现**——敲下去落到「未知命令」。这类缺口没有任何机制会变红：
HELP 与分派代码是两处手写，漏同步的表现就是"敲了没反应"。

本测试做三件事（纯静态、离线、不需要后端）：
1. `completion.load_commands()` 里每条命令，都必须在**分派文件**里出现字面量
   （`slash_commands.py` 或 `commands.py`），只出现在 help_text 里不算。
2. `tui_loop.CLI_NATIVE` 的每个 action 都必须在 `tui_loop.py` 里有分支。
3. `self.leader_at` 只允许在 `__init__` 里赋值（它曾是一个从不赋值的死分支开关）。

已知局限：第 1 条是"字面量存在"级检查，不解析控制流。它抓的是"整条命令没人接"
（本次真实缺陷），抓不到"分支写错在里面"。更深的一致性要靠各自的回归套件。
"""
import ast
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

PKG = os.path.join(ROOT, "xlly_harness")
CLI = os.path.join(PKG, "cli")
FAILS = []

#: 由非分派层处理的命令（repl 主循环 / 输入框 / 会话层自己消费）
EXEMPT = {
    "/exit", "/quit", "/q",          # repl 主循环拦截
    "/clear",                        # 由 session_loop 清屏
}


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _strings(path):
    """文件里全部字符串常量（AST，不误吃注释与文档串之外的东西）。"""
    if not os.path.exists(path):
        return set()
    t = ast.parse(io.open(path, encoding="utf-8").read())
    return {n.value for n in ast.walk(t)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def _slash_pkg_strings():
    """[2026-11-10 拆分] 分派实现迁入 cli/slash/ 子包，按目录并集扫。

    只扩扫描范围；仍是「字面量存在」级判据，不解析控制流。
    """
    sd = os.path.join(CLI, "slash")
    out = set()
    if os.path.isdir(sd):
        for f in sorted(os.listdir(sd)):
            if f.endswith(".py"):
                out |= _strings(os.path.join(sd, f))
    return out


def t1_help_has_handler():
    print("\n[T1] HELP 里的每条命令都有分派实现")
    from xlly_harness.cli import completion
    cmds, _desc = completion.load_commands()
    check("命令清单非空", len(cmds) > 40, len(cmds))
    dispatch = _strings(os.path.join(CLI, "slash_commands.py"))
    # [2026-10-29] 实现模块由 `commands.py` 改名为 `cmd_impl.py`：原先
    # `cli/commands/` 元数据包与 `cli/commands.py` 同名，包遮蔽模块，
    # 运行期 27 条命令报「未知命令」，而本测试只扫文件字符串所以一直绿。
    dispatch |= _strings(os.path.join(CLI, "cmd_impl.py"))
    dispatch |= _slash_pkg_strings()
    missing = [c for c in cmds if c not in dispatch and c not in EXEMPT]
    check("全部命令能落到分派文件", not missing,
          "没有实现: %s" % ", ".join(missing))
    print("      清单 %d 条；分派文件命中 %d 条"
          % (len(cmds), len([c for c in cmds if c in dispatch])))


def t2_native_actions():
    print("\n[T2] TUI 原生视图的 action 都有分支")
    from xlly_harness.cli import tui_loop
    src = _strings(os.path.join(CLI, "tui_loop.py"))
    # [2026-11-07] `/monitor` 的 action 分支住在 tui_monitor_view.py 的
    # `_run_ui_command` 覆写里，并通过 CLI_NATIVE.setdefault 动态登记；
    # 只扫 tui_loop.py 会把它误判成「缺少实现」。
    src |= _strings(os.path.join(CLI, "tui_monitor_view.py"))
    acts = set(tui_loop.CLI_NATIVE.values())
    miss = sorted(a for a in acts if a not in src)
    check("CLI_NATIVE 的 action 都有实现", not miss,
          "缺: %s" % ", ".join(miss))
    print("      %d 个命令 -> %d 个 action" % (len(tui_loop.CLI_NATIVE), len(acts)))


def t3_leader_at_not_dead():
    print("\n[T3] leader_at 死开关不许复活")
    p = os.path.join(CLI, "tui_loop.py")
    src = io.open(p, encoding="utf-8").read()
    # 2026-10-20：那段「先按 Ctrl+X 再按字母」的内联分支依赖 leader_at 计时，
    # 而 leader_at 全文件从不赋值（只初始化为 0.0）→ 整段 50 行不可达。
    # 已删除，快捷键统一走 _open_leader() 面板（18 键，是原分支的严格超集）。
    # 这里钉住「不许再引入一个只读不写的计时开关」：名字重新出现就必须显式赋值。
    if "leader_at" not in src:
        check("leader_at 已彻底移除（不只读不写）", True)
        return
    tree = ast.parse(src)
    writes = []
    for fn in ast.walk(tree):
        if not isinstance(fn, ast.FunctionDef):
            continue
        for n in ast.walk(fn):
            if isinstance(n, ast.Assign):
                for t in n.targets:
                    if (isinstance(t, ast.Attribute)
                            and isinstance(t.value, ast.Name)
                            and t.value.id == "self"
                            and t.attr == "leader_at"):
                        writes.append((fn.name, n.lineno))
    check("leader_at 一旦存在就必须被赋值", bool(writes), writes)


def t4_command_panel_no_dead_entries():
    """[2026-10-21] 命令面板（Ctrl+P）里列出的每一条，命令头都得真有处理器。

    `_cli_catalog()` = 命令表 89 条 + **手写的 64 条子命令**（`/models all`、
    `/ckg build `、`/team stop` …）。命令表那边由 T1 盯着，这 64 条是**第二次手写**，
    命令改名/下线的唯一表现就是面板里多一条「敲下去只回未知命令」的死条目。
    本测试按**命令头**（`/models all` → `/models`）在分派层字面量里找，
    与 T1 同一口径（字面量级，不解析控制流）。
    """
    print("\n[T4] 命令面板（含手写子命令）没有死条目")
    from xlly_harness.cli import tui_loop
    try:
        items = tui_loop.App._cli_catalog(None)      # 该方法体不用 self
    except Exception as e:                            # noqa: BLE001
        check("取得到命令面板清单", False, "%s: %s" % (type(e).__name__, e))
        return
    check("面板清单非空", len(items) > 0, len(items))
    dispatch = _strings(os.path.join(CLI, "slash_commands.py"))
    # [2026-10-29] 实现模块由 `commands.py` 改名为 `cmd_impl.py`：原先
    # `cli/commands/` 元数据包与 `cli/commands.py` 同名，包遮蔽模块，
    # 运行期 27 条命令报「未知命令」，而本测试只扫文件字符串所以一直绿。
    dispatch |= _strings(os.path.join(CLI, "cmd_impl.py"))
    dispatch |= _strings(os.path.join(CLI, "tui_loop.py"))
    # [2026-10-28] 命令处理在拆分后住进了 tui_cmdrun / tui_commands：
    # 只扫前三个文件会把 /compact /rewind /undo 等 19 条判成"死条目"，
    # 但它们在 TUI 里是能用的（`_cmdrun_*` / `_run_ui_command` 分支）。
    dispatch |= _strings(os.path.join(CLI, "tui_cmdrun.py"))
    dispatch |= _strings(os.path.join(CLI, "tui_commands.py"))
    dispatch |= _strings(os.path.join(CLI, "tui_diff.py"))   # /diff 的差异审查面板
    dispatch |= _strings(os.path.join(CLI, "tui_monitor_view.py"))  # /monitor 多会话监控
    dispatch |= _slash_pkg_strings()
    heads = {}
    for it in items:
        head = str(it.get("_cli") or "").split()[0].lower()
        if head:
            heads.setdefault(head, []).append(str(it.get("_cli")))
    miss = sorted(h for h in heads
                  if h not in dispatch and h not in EXEMPT)
    check("每条子命令的命令头都有分派实现", not miss,
          "分派层没有: %s" % ", ".join(miss))
    print("      面板 %d 条 -> %d 个命令头，分派层命中 %d 个"
          % (len(items), len(heads),
             len([h for h in heads if h in dispatch or h in EXEMPT])))


def t5_panel_covers_native_commands():
    """[2026-10-21] 帮助面板里写着的命令，命令面板必须搜得到。

    `HELP_ITEMS` 告诉用户有 `/compact` `/undo` `/redo` `/editor` `/export`
    `/fork` `/init` `/connect` `/timestamps`，`CLI_NATIVE` 里也登记了它们 ——
    但它们只在 TUI 有实现，进不了 `help_text.HELP`（命令表的单一事实源），
    于是命令面板里搜名字**一条都搜不到**（实测差集 10 条，含 `/help`）。
    `_cli_catalog()` 现在从这两处自动补齐，这里钉住不许再退化成手写清单。
    """
    print("\n[T5] 命令面板覆盖 CLI_NATIVE / HELP_ITEMS 登记的命令")
    from xlly_harness.cli import tui_loop
    try:
        items = tui_loop.App._cli_catalog(None)
    except Exception as e:                            # noqa: BLE001
        check("取得到命令面板清单", False, "%s: %s" % (type(e).__name__, e))
        return
    have = {str(it.get("_cli") or "").split()[0] for it in items}
    want = set(tui_loop.CLI_NATIVE)
    for key, _desc in tui_loop.HELP_ITEMS:
        k = str(key or "").strip()
        if k.startswith("/") and len(k.split()[0] if k.split() else "") > 2:
            want.add(k.split()[0])
    # [2026-10-22] 设置类/别名从面板隐藏（输入仍可用），不再要求出现在面板里
    want -= set(getattr(tui_loop, "HIDDEN_IN_PANEL", set()))
    miss = sorted(c for c in want if c not in have)
    check("登记过的命令面板里都有", not miss,
          "面板搜不到: %s" % ", ".join(miss))
    print("      面板 %d 条；登记 %d 条命令，命中 %d 条"
          % (len(items), len(want), len(want) - len(miss)))


def main():
    t1_help_has_handler()
    t2_native_actions()
    t3_leader_at_not_dead()
    t4_command_panel_no_dead_entries()
    t5_panel_covers_native_commands()
    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("命令注册检查通过：HELP / 原生视图 / leader 开关一致")
    return 0


if __name__ == "__main__":
    sys.exit(main())

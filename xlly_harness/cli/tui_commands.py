# -*- coding: utf-8 -*-
"""TUI 命令目录/命令面板簇：CLI 命令清单、面板构建、选择与执行。

[2026-10-27 · 0.44.2 第十四刀] 从 `cli/tui_loop.py` 整段迁出，行为逐字不变：
  · 方法：`_cli_catalog` / `_open_all_commands` / `_open_commands` /
    `_prefill_command` / `_open_confirm_cmd` / `_command_chosen` /
    `_run_cli_command`
  · 模块级 helper：`_native_catalog_entries`（随迁，仍在模块级、保留下划线）

命令目录自成一类：它只做「把散落在各处的命令登记汇总成面板」这一件事，再经
`self.*` 执行；自身不持有状态，也不参与对话框的通用按键分发（那在
`tui_dialogs`），因此独立成模块后 tui_loop 只剩主循环与键盘入口。

依赖说明（为什么可以直接顶层 import 这些登记）：
  [2026-10-27 第十八刀后补] 这些模块级名字原先住在 `tui_loop`，只能延迟导入；
  但那样会让 `tui_loop ↔ tui_commands` 成为 import 环（`no_new_cycles_test`
  统计函数体内的延迟 import）。现已下沉到**纯数据、零依赖**的
  `cli/tui_catalog.py`，两边都从那里取，依赖方向单向，这里恢复成顶层导入。
"""
from __future__ import annotations

from .tui_catalog import (
    CLI_ARG_COMMANDS, CLI_CONFIRM_COMMANDS, CLI_NATIVE, CORE_CMDS,
    HELP_ITEMS, HIDDEN_IN_PANEL,
)


def _native_catalog_entries():
    """命令面板要补的「TUI 已登记、命令表里没有」的命令 → [(命令, 说明)]。

    [2026-10-21] 命令表的单一事实源是 `help_text.HELP`（`completion.load_commands`），
    但有一批命令只在 TUI 里有实现（`/compact` / `/undo` / `/redo` / `/editor`
    / `/export` / `/fork` / `/init` / `/connect` / `/timestamps` …），进不了命令表，
    于是命令面板里搜名字搜不到 —— 帮助面板明明写着有这些命令。
    这里不写第 3 份清单，而是从**已经存在的登记**里取：
      · `CLI_NATIVE`（TUI 原生视图命令，43 条）
      · `HELP_ITEMS` 里以 `/` 开头的键（帮助面板已经告诉用户的命令）
    说明文字优先用 HELP_ITEMS 的原文，没有就标「TUI 命令」。
    """
    out = []
    seen = set()
    help_notes = {}
    for key, desc in HELP_ITEMS:
        k = str(key or "").strip()
        if not k.startswith("/"):
            continue
        word = k.split()[0] if k.split() else ""
        if len(word) > 2:                       # 跳过单独的 "/" 与组合键
            help_notes[word] = str(desc or "").strip()
    for name in list(CLI_NATIVE) + list(help_notes):
        n = str(name or "").strip()
        if not n.startswith("/") or len(n) <= 2 or n in seen:
            continue
        seen.add(n)
        out.append((n, help_notes.get(n) or "TUI 命令"))
    return out


class CommandsMixin:
    def _cli_catalog(self):
        """CLI 命令清单（单一事实源 = completion.load_commands()，来自 help_text）。"""
        from . import completion as CP
        try:
            cmds, desc = CP.load_commands()
        except Exception:                                    # noqa: BLE001
            cmds, desc = [], {}
        items = []
        for cmd in cmds:
            note = str(desc.get(cmd) or "").strip()
            if len(note) > 56:
                note = note[:55] + "…"
            items.append({"label": cmd, "note": note, "_cli": cmd,
                          "_args": cmd in CLI_ARG_COMMANDS})
        extras = (
            "/models all", "/models use ", "/models fetch", "/models add ",
            "/models rm ", "/models providers", "/task save", "/task load ",
            "/task list", "/task rm ", "/rag list", "/rag index ", "/rag clear",
            "/ckg build ", "/ckg query ", "/ckg status", "/ckg clear",
            "/plugin list", "/plugin enable ", "/plugin disable ",
            "/plugin reload", "/plugin prune", "/batch list", "/batch run ",
            "/log turn", "/log files", "/log on", "/log off", "/log prune",
            "/team status", "/team resume", "/team reset", "/team stop",
            "/goal status", "/goal ledger", "/goal stop", "/goal resume",
            "/arch reset", "/agents discover", "/agents ping",
            "/vault status", "/vault unlock", "/vault save",
            "/context", "/cost", "/todos", "/rewind",
            "/theme", "/permissions", "/resume", "/vim", "/tree", "/images",
            "/statusline", "/mcp", "/doctor",
            "/workspaces",
            "/details", "/themes", "/thinking", "/login",
            "/summarize", "/continue",
        )
        have = {it["_cli"] for it in items}
        for extra in extras:
            if extra in have:
                continue
            items.append({"label": extra.rstrip(), "note": "子命令",
                          "_cli": extra, "_args": extra.endswith(" ")})
            have.add(extra)
        for pick_kind, label in (("image", "/pick image"),
                                 ("file", "/pick file"),
                                 ("pdf", "/pick pdf")):
            items.append({"label": label, "note": "CLI 同款类型筛选",
                          "_cli": label, "_pick": pick_kind})
            have.add(label)
        # [2026-10-21] 上面两段（命令表 + `extras`）都是手写清单，命令**改名或
        # 新增**时不会跟着长。实测差集 10 条：/compact /connect /editor /export
        # /fork /help /init /redo /timestamps /undo —— 它们在 `CLI_NATIVE` 或
        # `HELP_ITEMS` 里都登记过（帮助面板里明明白白告诉用户有这些命令），
        # 但在命令面板里搜名字**一条都搜不到**，看起来就是"命令只做了一半"。
        # 这里不再手写第 3 份清单，直接从那两处已有的登记补齐；以后新增原生
        # 命令只要登记了，面板自动就有。
        for name, note in _native_catalog_entries():
            if name in have:
                continue
            items.append({"label": name, "note": note,
                          "_cli": name, "_args": False})
            have.add(name)
        # [2026-10-22] 精简：设置类 + 别名隐藏（直接输入仍可用，CLI/脚本不受影响）
        items = [it for it in items
                 if str(it.get("_cli") or it.get("label") or "").split()
                 and str(it.get("_cli") or it.get("label")).split()[0].lower()
                 not in HIDDEN_IN_PANEL]
        return items

    def _open_all_commands(self):
        """完整命令表（设置中心「全部命令」与 /menu 用）。"""
        self._open_commands(all_=True)

    def _open_commands(self, all_=False):
        items = self._cli_catalog()
        if not all_:
            # [2026-10-24] 首层只露核心命令；其余收进「更多命令」入口，
            # 目标是把 `/` 面板压到 opencode 那 20 多条的量级。
            # 只露「命令头」本身；`/models all` 这类二级子命令收进完整表
            core_items = [it for it in items
                          if str(it.get("_cli") or "") == ""
                          or (len(str(it.get("_cli")).split()) == 1
                              and str(it.get("_cli")).split()[0].lower()
                              in CORE_CMDS)]
            rest = len(items) - len(core_items)
            core_items.append({"label": "更多命令（%d 条）" % rest,
                               "note": "按功能分组的全部命令 · Enter 展开",
                               "_all_commands": True})
            items = core_items
        # [2026-10-21 用户反馈「输入/ 用候选模式」] opencode 的命令面板是
        # 按命令名字母序、基础命令优先；把带参数的子命令排到后面，首屏
        # 10 条看起来就是干净的命令目录，而不是一堆 `/models all`。
        items.sort(key=lambda it: (" " in str(it.get("label") or ""),
                                   str(it.get("label") or "").lower()))
        # `/` 打开时输入框里已经有 "/"，把它后面的部分当初始筛选词，
        # 这样「/sta」直接落到 /status 一类，和行式 CLI 的手感一致。
        comp = str(self.st.composer or "")
        init = comp[1:] if comp.startswith("/") else ""
        self.st.dialog = {"kind": "commands", "title": "斜杠命令",
                          "items": items, "all": list(items),
                          "sel": self._sel_first(items), "filter": init,
                          "q": comp,
                          "hint": "Enter 执行 · ↑↓ 选择 · 输入筛选 · Esc 关闭"}
        if init:
            self._refilter()
        self.dirty = True

    def _prefill_command(self, cmd):
        self.st.dialog = None
        base = cmd if cmd.endswith(" ") else cmd + " "
        self.st.composer = base
        self.st.cur = len(base)
        self._notice("已填入 %s —— 补参数后 Enter（Esc 取消）" % base.strip())
        self.dirty = True

    def _open_confirm_cmd(self, cmd):
        items = [{"label": "执行 %s" % cmd, "note": "Enter", "_yes": True},
                 {"label": "取消", "note": "Esc"}]
        self.st.dialog = {"kind": "confirm_cmd", "title": "确认命令",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "", "_cmd": cmd,
                          "hint": "这条命令会清空/重载/回滚，确认后执行"}
        self.dirty = True

    def _command_chosen(self, item):
        if item.get("_all_commands"):
            self.st.composer = ""
            self.st.cur = 0
            self._open_all_commands()
            return
        cmd = str(item.get("_cli") or "")
        if not cmd:
            return
        # 从命令面板选中后清掉输入框里的 "/" 或筛选词；需要参数的预填会再设置
        self.st.composer = ""
        self.st.cur = 0
        self._composer_undo = []
        self._composer_redo = []
        head = cmd.split()[0].lower()
        pick = item.get("_pick")
        if pick:
            self._open_files(str(pick))
            return
        native = CLI_NATIVE.get(head)
        if native == "clihelp":
            self._run_command("/help")
            return
        if native:
            self._run_ui_command(native)
            return
        if item.get("_args") or cmd.endswith(" "):
            self._prefill_command(cmd)
            return
        if head in CLI_CONFIRM_COMMANDS:
            self._open_confirm_cmd(cmd)
            return
        self._run_cli_command(cmd)

    def _run_cli_command(self, cmd):
        head = str(cmd).split()[0].lower()
        if head in ("/quit", "/q", "/exit"):
            # [P2-13] 不再直接置 `st.quit`：统一走 `_request_quit()`，
            # 有进行中回合时先中断，避免服务端继续空跑。
            self._request_quit()
            return
        self._run_command(cmd)

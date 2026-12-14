# -*- coding: utf-8 -*-
"""TUI 命令执行/输出回显簇：斜杠命令分发、后台捕获、输出上屏。

[2026-10-27 · 0.44.2 第十六刀] 从 `cli/tui_loop.py` 整段迁出，行为逐字不变：
  `_run_command` / `_run_capture_async` / `_show_cmd_output`。

这一簇自成一类：`_run_command` 只把「以 `/` 开头的文本」分流给各功能面板或
UI 原生视图，真正的 CLI 执行丢到后台线程（`_run_capture_async`），结果再由
`_show_cmd_output` 决定「短输出进对话、长输出开可滚动视图」；不持有状态。

依赖说明（为什么顶层只放标准库与 `V`）：
  `tui_loop` 在模块级 `from .tui_cmdrun import CmdRunMixin`，本文件顶层再
  `import tui_loop` 会形成导入环。本簇方法实际只用到标准库 `threading`、
  `V.Msg` 以及 `self.*`（`_run_ui_command` / `_open_*` / `_status_lines` 等）；
  `.slash_commands.run_command_capture` 的导入原本就在 `_work` 线程函数体内，
  随方法一起搬、保持原位。
"""
from __future__ import annotations

import threading

from . import tui_app as V


class CmdRunMixin:
    def _run_command(self, text):
        if text.strip().lower() in ("/turn resume", "/resume-turn",
                                    "/续跑回合"):
            # [2026-11-03 续跑可见性] 接续残留回合（启动提示里会告诉用户这条命令）
            self._resume_pending_turn()
            return
        if text.strip().lower() in ("/exit", "/quit", "/q"):
            self._request_quit()                 # P2-13：有活回合先中断再退出
            return
        if text.strip().lower() == "/help":
            self._run_ui_command("help")
            return
        if text.strip().lower() in ("/summarize",):
            self._open_confirm_compact()
            return
        if text.strip().lower() in ("/details", "/tools"):
            self._run_ui_command("tools")
            return
        if text.strip().lower() == "/themes":
            self._open_themes()
            return
        if text.strip().lower() == "/thinking":
            self._run_ui_command("thinking")
            return
        if text.strip().lower() == "/login":
            self._run_ui_command("apikey")
            return
        # /goal 走服务端目标引擎（和 Web 的 /v1/mode/goal 同一条路），
        # 不再丢给本地 CLI 命令层在 TUI 线程里闷跑（用户会只看到「命令执行中」）。
        if text.startswith("/goal") and not text.startswith("/goal!"):
            arg = text[len("/goal"):].strip()
            head = arg.split(maxsplit=1)[0] if arg else ""
            if not arg:
                self._notice("用法：/goal \"目标\" ｜ /goal status ｜ /goal stop ｜ "
                             "/goal resume ｜ /goal ledger")
                return
            if head in ("status", "状态", "进度"):
                self._open_goal_status()
                return
            if head in ("stop", "停止", "停"):
                self._goal_stop()
                return
            if head in ("resume", "续跑", "continue"):
                self._goal_resume()
                return
            if head in ("list", "列表", "ledger", "verify", "export",
                        "anchor", "timeline", "reset", "clear", "丢弃",
                        "重置", "清空"):
                pass                       # 这些子命令继续走 CLI 命令层
            else:
                self._goal_start(arg)
                return
        # [2026-10-27 G2/G1] /jobs /joblog /kill 与 /diff 走原生面板
        # （分发分别在 JobsMixin / DiffMixin，保持 tui_loop 行数棘轮）
        if self._jobs_command(text) or self._diff_command(text):
            return
        if self._run_native_alias(text):
            return
        if text.startswith("/statusline"):
            arg = text[len("/statusline"):].strip()
            if not arg:
                self._open_statusline()
            elif arg.lower() in ("reset", "clear", "off"):
                self._config_set("ui.statusline", "")
                self.st.statusline = ""
                self._notice("已恢复默认 footer")
            else:
                self._config_set("ui.statusline", arg)
                self.st.statusline = arg
                self._notice("footer 模板已设置（占位符：{model} {ctx_pct} {branch} …）")
            self.dirty = True
            return
        if text.strip() == "/undo":
            self._run_ui_command("undo")
            return
        if text.strip() == "/redo":
            self._run_ui_command("redo")
            return
        if text.strip() == "/status" and self.client is not None:
            try:
                self.st.msgs.extend(self._status_lines())
                self.dirty = True
                return
            except Exception:                                # noqa: BLE001
                pass
        if text.strip() == "/copy":
            self._open_copy_message()
            return
        if text.startswith("/copy "):
            self._copy_message_at(text[len("/copy"):].strip())
            return
        # [2026-10-20] CLI 命令改为后台执行：长命令（/help /test /models fetch /
        # /ckg build /batch run …）不再卡住界面；输出多时开可滚动输出视图。
        self._run_capture_async(text)

    def _run_native_alias(self, text):
        """TUI 原生面板别名（A3：从 `_run_command` 整段下沉，逐字迁移）。

        返回 True = 已分发；False = 继续走 statusline/undo/redo/status/copy 与
        CLI 后台命令。
        """
        s = text.strip()
        if s == "/compact":
            self._open_confirm_compact()
            return True
        if s in ("/timestamps", "/ts"):
            self._run_ui_command("timestamps")
            return True
        if s == "/export":
            self._run_ui_command("export")
            return True
        if s == "/fork":
            self._run_ui_command("fork")
            return True
        if s == "/init":
            self._run_ui_command("init")
            return True
        if s == "/editor":
            self._run_ui_command("editor")
            return True
        if s in ("/connect", "/key"):
            self._run_ui_command("apikey")
            return True
        # [2026-11-05] 带参写法：`/context 128k` 改模型窗口，
        # `/context chars 200k` 改字符预算。这两项已从预设里剥离，
        # 只走这里和上下文面板的手动入口。
        if s.startswith("/context "):
            self._ctx_set_arg(s[len("/context "):].strip())
            return True
        if s in ("/context", "/cost", "/todos", "/rewind",
                 "/theme", "/permissions", "/perf", "/proactive", "/eval"):
            self._run_ui_command(s.lstrip("/"))
            return True
        if s.lower() in ("/resume", "/continue", "/switch"):
            self._run_ui_command("sessions")
            return True
        for _cmd in ("/resume", "/continue", "/switch"):
            if text.startswith(_cmd + " "):
                self._switch_session_arg(text[len(_cmd):].strip())
                return True
        if s == "/vim":
            self._run_ui_command("vim")
            return True
        if s == "/tree":
            self._run_ui_command("tree")
            return True
        if s == "/images":
            self._run_ui_command("images")
            return True
        if s == "/mcp":
            self._run_ui_command("mcp")
            return True
        if s == "/doctor":
            self._run_ui_command("doctor")
            return True
        if s in ("/workspaces", "/workspace"):
            self._open_workspaces()
            return True
        return False

    def _run_capture_async(self, cmd):
        self._notice("命令执行中：%s" % cmd)

        def _work():
            out, err = "", ""
            try:
                from .slash_commands import run_command_capture
                out = run_command_capture(self.client, cmd, {}) or ""
            except Exception as e:                       # noqa: BLE001
                err = "%s: %s" % (type(e).__name__, e)
            # [P1-05] 后台命令跨会话：入队时补上发起时的会话/代次归属。
            # 命令跑完时用户可能已经切走，不校验就会把输出写进新会话的对话。
            from .tui_events import tag_stream_event
            self.events.put(("_cmd_output", tag_stream_event(
                {"cmd": cmd, "out": out, "error": err}, *self._now_tag())))

        threading.Thread(target=_work, daemon=True).start()

    def _show_cmd_output(self, cmd, out):
        text = str(out or "").rstrip("\n")
        lines = text.split("\n") if text else []
        if not lines:
            self._notice("命令完成：%s" % cmd)
            return
        if len(lines) <= 10:
            for ln in lines:
                self.st.msgs.append(V.Msg("notice", ln))
            self.dirty = True
            return
        try:
            cols, _rows = self._size()
        except Exception:                                    # noqa: BLE001
            cols = 100
        self._open_text_view("命令输出 · %s" % cmd, text,
                             copy_label="复制全部输出",
                             copy_note="%d 行" % len(lines))

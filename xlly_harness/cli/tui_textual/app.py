"""Textual 全屏 TUI（双轨升级 · 轨道一）。

布局
----
    ┌───────────────┬──────────────┐
    │  对话历史      │  状态侧栏     │   右侧：模式/Token/步数/工具
    │  （可滚动）    │              │
    ├───────────────┴──────────────┤
    │  输入框（替代 input()）        │
    ├──────────────────────────────┤
    │  快捷键提示条                  │
    └──────────────────────────────┘

设计约束
--------
1. **不改核心**：所有对话都走 HTTP 打本地服务（/v1/chat + /v1/chat/poll），
   与 server/app.py 用的同一套接口，不碰任何业务逻辑。
2. **异步解耦**：网络请求跑在 worker 里，UI 永不阻塞——run_shell 卡住也不会
   把界面冻住（指令明确要求）。
3. **可选依赖**：没装 textual 时本模块根本不会被加载（启动脚本先检测）。

启动：python -m xlly_harness.cli.tui_textual
"""
from __future__ import annotations

import json
import os
import urllib.request
from ...quiet import note as _qnote

try:
    from textual.app import App, ComposeResult
    from textual.containers import Horizontal, Vertical, VerticalScroll
    from textual.widgets import Footer, Header, Input, Static
except Exception as e:  # pragma: no cover
    raise SystemExit(
        "[tui_textual] 需要 textual：pip install -r requirements.txt\n  原因：%s" % e
    )


BASE = (os.environ.get("XLLY_SERVER") or "http://127.0.0.1:8765").rstrip("/")


def _post(path, payload, timeout=30):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data,
                                 headers={"Content-Type": "application/json"},
                                 method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def _get(path, timeout=10):
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


class Sidebar(Static):
    """右侧状态栏：模式 / Token / 步数。"""

    def update_state(self, st: dict):
        tokens = st.get("tokens") or {}
        ctx = st.get("ctx") or {}
        ratio = ctx.get("ratio") or 0
        lines = [
            "状态",
            "",
            "模型   %s" % (st.get("model") or "-"),
            "会话   %s/%s" % (st.get("workspace") or "-", st.get("session") or "-"),
            "",
            "Token  %s" % (tokens.get("total") or 0),
            "  输入 %s" % (tokens.get("prompt") or tokens.get("input") or 0),
            "  输出 %s" % (tokens.get("completion") or tokens.get("output") or 0),
            "",
            "上下文 %d%%" % int(ratio * 100),
            "",
            "模式",
            "  /plan /goal /team 可切换",
        ]
        self.update("\n".join(lines))


class XllyTUI(App):
    """桌面端全屏 TUI。"""

    CSS = """
    Screen { layout: vertical; }
    #body { height: 1fr; }
    #log { width: 3fr; border: solid $primary; padding: 0 1; }
    #side { width: 1fr; border: solid $secondary; padding: 0 1; }
    #composer { height: 3; }
    """
    BINDINGS = [
        ("ctrl+c", "quit", "退出"),
        ("ctrl+l", "clear", "清屏"),
        ("f1", "help", "帮助"),
    ]
    TITLE = "XLLY 高级 TUI"

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Horizontal(id="body"):
            with VerticalScroll(id="log"):
                yield Static("", id="messages")
            yield Sidebar(id="side")
        yield Input(placeholder="输入消息，Enter 发送（Shift+Enter 换行）", id="composer")
        yield Footer()

    def on_mount(self):
        self._lines: list[str] = []
        self._step = 0
        self.refresh_status()
        self.set_interval(5.0, self.refresh_status)

    # ── 状态刷新（异步，不阻塞 UI）────────────────────
    def refresh_status(self):
        async def _job():
            try:
                st = await self.run_worker(
                    lambda: _get("/v1/status"), thread=True, exclusive=False
                ).wait()
                self.query_one(Sidebar).update_state(st or {})
            except Exception as _e:
                _qnote(_e, "cli/tui_textual/app.py:122")
        try:
            self.run_worker(_job(), exclusive=False)
        except Exception as _e:
            _qnote(_e, "cli/tui_textual/app.py:126")

    def _append(self, text: str):
        self._lines.append(text)
        self.query_one("#messages", Static).update("\n".join(self._lines[-500:]))

    # ── 发消息 ───────────────────────────────────────
    def on_input_submitted(self, event: Input.Submitted):
        text = (event.value or "").strip()
        if not text:
            return
        self.query_one(Input).value = ""
        self._append("\n[你] %s" % text)
        self.run_worker(self._chat(text), exclusive=False)

    async def _chat(self, text: str):
        """异步跑一轮对话：请求 -> 轮询。全程不碰 UI 线程。"""
        self._append("[..] 思考中…")
        try:
            d = await self.run_worker(lambda: _post("/v1/chat", {"message": text}),
                                      thread=True).wait()
        except Exception as e:
            self._append("[!!] 请求失败：%s" % e)
            return
        turn_id = (d or {}).get("turn_id") or (d or {}).get("id")
        if not turn_id:
            self._append("[!!] 未拿到 turn_id：%s" % (d,))
            return

        since = 0
        for _ in range(600):                       # 最多轮询 600 次
            try:
                r = await self.run_worker(
                    lambda: _get("/v1/chat/poll/%s?since=%d" % (turn_id, since)),
                    thread=True).wait()
            except Exception as e:
                self._append("[!!] 轮询失败：%s" % e)
                return
            for chunk in (r or {}).get("chunks") or []:
                kind = chunk.get("type") or chunk.get("event") or ""
                data = chunk.get("data") or {}
                if kind in ("delta", "chunk"):
                    self._append(str(data.get("text") or data.get("delta") or ""))
                elif kind == "tool":
                    self._append("  [工具] %s" % data.get("name", ""))
                elif kind == "step":
                    self._step += 1
            since = (r or {}).get("next") or since
            if (r or {}).get("done"):
                self._append("[完成]")
                return
            import asyncio
            await asyncio.sleep(0.4)
        self._append("[!!] 超时未完成")

    # ── 动作 ─────────────────────────────────────────
    def action_clear(self):
        self._lines.clear()
        self.query_one("#messages", Static).update("")

    def action_help(self):
        self._append("\n快捷键：Ctrl+C 退出 · Ctrl+L 清屏 · F1 帮助")


if __name__ == "__main__":
    XllyTUI().run()

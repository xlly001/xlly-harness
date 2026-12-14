# -*- coding: utf-8 -*-
"""fcli.py：XLLY 新 CLI（固定底部 + 流式输出 + 滚轮回看）。

定位
----
**独立新增入口**，不修改也不依赖 repl.py / session_loop.py / wui / tui_native2。
复用两样既有资产：
  · cli.footer      —— 备用屏 + 固定底部 + 输出改道 + raw 输入 + 滚轮视口
  · client.api.Client —— 后端 HTTP 客户端（/v1/chat、/v1/chat/poll、/v1/status）

布局
----
    第 1 ~ R-4 行  内容区（自维护视口，滚轮/PgUp/PgDn 回看历史）
    第 R-3 行      分隔线
    第 R-2 行      输入行   ❯ ...
    第 R-1 行      状态行   模型 · 会话 · 余额 · 上下文
    第 R   行      提示行   模式 / 快捷键

与旧 CLI 的关键差别
------------------
1. 底部四行**物理固定**：备用屏 + 绝对定位 + 差异刷新。
2. 输入框**固定**：raw 模式自绘（旧 CLI 用 input()，回显只能跟在光标行）。
3. 滚轮**可用**：进备用屏后原生 scrollback 没了，改由我们维护视口。
4. 输出**多线程安全**：流式回复在 worker 线程，输入在主线程，共用一把锁。

启动
----
    python -m xlly_harness.cli.fcli
    python -m xlly_harness.cli.fcli --no-alt        # 退回滚动区模式
    XLLY_FOOTER_FORCE=1 python -m xlly_harness.cli.fcli
"""
from __future__ import annotations

import os
import re
import sys
import threading
import time

from .footer import Footer, RawInput
from .widths import dw, pad, trunc, term_width
from ..quiet import note as _qnote


# ══════════════════════════════════════════════════════
# 配色
# ══════════════════════════════════════════════════════
class C:
    R = "\x1b[0m"
    DIM = "\x1b[2m"
    BOLD = "\x1b[1m"
    CYAN = "\x1b[36m"
    MAG = "\x1b[35m"
    YEL = "\x1b[33m"
    GRN = "\x1b[32m"
    RED = "\x1b[31m"
    GRAY = "\x1b[90m"


HINT_IDLE = "⏸ Tab 补全命令 · /help 全部 · ↑↓ 历史 · 滚轮回看 · /exit 退出"
HINT_RUN = "⏳ 运行中 · Enter 插话(steer) · Ctrl+C 中断"

# 可补全的命令总数（从 completion 引擎取，避免手写数字漂移）
try:
    from .completion import commands as _cmds
    _CMD_COUNT = len(_cmds())
except Exception:
    _CMD_COUNT = 0

HELP = [
    ("/help", "显示本帮助（Tab 可补全命令，共 %d 个）" % _CMD_COUNT),
    ("/h  /?", "同 /help"),
    ("/exit", "退出（同 /quit、/q）"),
    ("/clear", "清空内容区（保留底部）"),
    ("/status", "打印当前状态到内容区"),
    ("/rules", "查看已加载的项目规则文件（AGENTS.md 等）"),
    ("/new <名>", "新建并切换会话"),
    ("/sessions", "列出会话"),
    ("/tools", "列出可用工具"),
    ("/top", "回到内容区最新位置"),
    # [2026-10-16 补] /undo 一直是 fcli 的本地命令（handler 在下面 638 行），
    # 但只在注释里写着，没进这份 HELP —— 用户打 /help 看不到、也不知道它能带参数。
    ("/undo [last] [--yes]", "看/预览/回滚 agent 刚改过的文件（--yes 才真回滚）"),
    ("", ""),
    ("提示", "输入 / 后按 Tab 补全；连按两次列出候选；Esc 关闭候选"),
]


# ══════════════════════════════════════════════════════
# 流式渲染：把 delta 收成完整行，避免"一字一行"
# ══════════════════════════════════════════════════════
class StreamView:
    MAX_LINE = 4000

    def __init__(self, foot: Footer):
        self.f = foot
        self.kind = None
        self.buf = ""
        # [CLI 输出规范 v1] assistant 正文交给 body_render.BodyStream：
        # 彩色正文 + 代码行号栏 + 表格；其它 kind（think/tool/note…）仍走
        # 下面按行上色的旧路径。宽度比终端少 1 列：Footer 视口会 clip(cols-1)。
        self.body = None

    def _body(self):
        if self.body is None:
            from . import body_render as _body_mod
            try:
                cols = max(40, int(self.f.cols) - 1)
            except Exception:
                cols = max(40, int(term_width()) - 1)
            self.body = _body_mod.BodyStream(cols=cols)
        return self.body

    def _flush_body(self):
        body, self.body = self.body, None
        if body is None:
            return
        try:
            for row in body.flush():
                self.f.emit(row)
        except Exception as _e:
            _qnote(_e, "cli/fcli.py:_flush_body")

    def _color(self, kind: str) -> str:
        """按 ui_spec 角色取色（无色档返回空串，不写死 ANSI）。"""
        role = {
            "user": "user", "think": "think.text", "tool": "tool.cmd",
            "note": "text.dim", "error": "error", "sys": "text.dim",
            "assistant": "",
        }.get(kind or "", "")
        try:
            from . import ui_spec as _U
            return _U.fg(role) if role else ""
        except Exception:
            return {"user": C.CYAN, "think": C.DIM, "tool": C.YEL,
                    "note": C.GRAY, "error": C.RED, "sys": C.GRAY,
                    "assistant": ""}.get(kind or "", "")

    def flush(self) -> None:
        self._flush_body()
        if self.buf.strip():
            self.f.emit(self._color(self.kind) + self.buf + C.R)
        elif self.buf:
            self.f.emit("")
        self.buf = ""

    def delta(self, text, kind: str = "assistant") -> None:
        text = "" if text is None else str(text)
        if kind == "assistant":
            if not text:
                return
            if self.buf:            # 上一段非 assistant 文本先落地，再开正文流
                self.flush()
            try:
                for row in self._body().feed(text):
                    self.f.emit(row)
            except Exception as _e:
                _qnote(_e, "cli/fcli.py:delta-body")
                self.f.emit(self._color(kind) + text + C.R)
            self.kind = kind
            return
        self._flush_body()
        if kind != self.kind:
            self.flush()
            self.kind = kind
        while "\n" in text:
            head, text = text.split("\n", 1)
            self.buf += head
            self.flush()
        self.buf += text
        if len(self.buf) >= self.MAX_LINE:
            self.flush()

    def line(self, text, kind: str = "note") -> None:
        self.flush()
        self.f.emit(self._color(kind) + str(text) + C.R)
        self.kind = kind

    def blank(self) -> None:
        self.flush()
        self.f.emit("")


# ══════════════════════════════════════════════════════
# 会话状态
# ══════════════════════════════════════════════════════
class Session:
    def __init__(self):
        self.model = "-"
        self.workspace = "-"
        self.session = "-"
        self.ctx_pct = 0
        self.tokens = 0
        self.balance = None
        self.running = False
        self.turn_id = None
        self._lock = threading.RLock()

    def set(self, **kw):
        with self._lock:
            for k, v in kw.items():
                setattr(self, k, v)

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "model": self.model, "workspace": self.workspace,
                "session": self.session, "ctx_pct": self.ctx_pct,
                "tokens": self.tokens, "balance": self.balance,
                "running": self.running,
            }


# ══════════════════════════════════════════════════════
# CLI 主类
# ══════════════════════════════════════════════════════
def _start_hint() -> str:
    """按平台给"怎么启动后端"的提示。

    [2026-10-05] 原文案写死 `xlly.bat restart  或  python -m ...` ——
    在手机/ Linux 上显示 `xlly.bat` 是**误导**（那是 Windows 批处理）。
    现在按平台给对应的那条命令。
    """
    import sys as _s
    if _s.platform == "win32":
        return "xlly.bat restart  或  python -m xlly_harness.server.app"
    if "com.termux" in (_s.prefix or "") or os.path.exists(
            "/data/data/com.termux/files/usr"):
        return "xlly-server  或  python -m xlly_harness.server.app"
    return "./xlly.sh restart  或  python -m xlly_harness.server.app"


# ══════════════════════════════════════════════════════
# 横幅（宽度单一事实源：cli/widths）
# ══════════════════════════════════════════════════════
BANNER_MIN_COLS = 24    # 下限：窄终端也不把边框画崩（比标题还窄的终端无法两全）
BANNER_MAX_COLS = 76    # 上限：超宽终端不把横幅拉成一条长线
BANNER_TITLE = "XLLY · 新 CLI (fcli)"
BANNER_TAGLINE = "固定底部 · 流式输出 · 滚轮回看 · 零第三方依赖"


def banner_width(cols) -> int:
    """把终端列数收进 [BANNER_MIN_COLS, BANNER_MAX_COLS]。"""
    try:
        n = int(cols)
    except (TypeError, ValueError):
        n = 0
    return max(BANNER_MIN_COLS, min(n, BANNER_MAX_COLS))


def banner_parts(cols):
    """纯函数：按终端列数给出 (上边框, 居中内文, 下边框)。

    [2026-10-08 fix] 原来三行边框是硬编码 48 列（"╭" + 46 个 "─" + "╮"），
    而中间行内容含全角 CJK，显示宽度根本对不上 —— 任何终端宽度下右边框
    都参差。现在宽度全部走 cli/widths（宽度计算的单一事实源）：
      · 三行显示宽度严格相等（都等于 banner_width(cols)，用 dw 计全角/ANSI）
      · 内文按 dw 居中；万一比内宽还宽，先 trunc 截断，保证不溢出
      · 窄终端有下限、超宽终端有上限
    """
    w = banner_width(cols)
    inner = w - 2
    text = BANNER_TITLE
    if dw(text) > inner:
        text = trunc(text, inner)
    return ("╭" + "─" * inner + "╮",
            pad(text, inner, "center"),
            "╰" + "─" * inner + "╯")


def banner_lines(cols):
    """三行边框（无颜色）。单测「逐行 dw 严格相等」用这个。"""
    top, mid, bot = banner_parts(cols)
    return [top, "│" + mid + "│", bot]


class FCli:
    def __init__(self, alt_screen: bool = True):
        self.content_lock = threading.RLock()
        self.foot = Footer(alt_screen=alt_screen,
                           content_lock=self.content_lock)
        self.view = StreamView(self.foot)
        self.state = Session()
        # [2026-10-05] 跨会话历史：原先只是内存列表，退出即丢。
        # 现在从 cli/history.py 读（不依赖 readline，Windows 也能用）。
        try:
            from . import history as _H
            self.history = _H.load()
        except Exception:
            self.history = []
        self.client = None
        self.raw = None
        self._stop = threading.Event()
        self._worker = None
        self._status_stop = threading.Event()
        # [2026-10-05] 插话排队：running=True 但 turn_id 还没拿到时，
        # steer() 以前直接 return —— 消息**静默丢失**。现在暂存，拿到
        # turn_id 后立刻补发。见 steer() / _flush_pending_steers()。
        self._pending_steers = []
        self._pending_lock = threading.Lock()

    # ── 启动 ──────────────────────────────────────────
    def boot(self) -> bool:
        self.foot.install()
        self.raw = RawInput(self.foot)
        self.raw.open()

        for line in self._banner():
            self.foot.emit(line)
        self.foot.emit("")

        ok = self._connect()
        self._refresh_status()
        self._render_status()
        self.foot.set_hint(C.HINT_IDLE if False else HINT_IDLE)
        self._start_status_poller()
        return ok

    def _banner(self):
        """横幅：三行边框等宽，宽度取自真实终端（见 banner_parts）。"""
        top, mid, bot = banner_parts(term_width())
        w = dw(top)
        lines = [
            C.MAG + top + C.R,
            C.MAG + "│" + C.R + C.BOLD + mid + C.R + C.MAG + "│" + C.R,
            C.MAG + bot + C.R,
            C.DIM + trunc(BANNER_TAGLINE, w) + C.R,
        ]
        # [2026-11-09] 数据备份状态（从未/失败/过期）在 TUI 启动横幅可见，
        # 不只写在日志里；文案见 i18n 的 backup.* 分区。
        try:
            from .banner import backup_warning_texts
            for _m in backup_warning_texts():
                lines.append(C.YEL + trunc("[!] " + _m, w) + C.R)
        except Exception as _e:
            _qnote(_e, "cli/fcli:backup-banner")
        return lines

    def _connect(self) -> bool:
        """接后端 —— 走 cli/session.py 的单一实现（P0-2 收敛）。

        [2026-10-05] 原先这里硬编码 `http://127.0.0.1:8765`，而 repl.py 走
        的是 `instance_port()`（ttyname 哈希派生 8801..9000）。同一个项目里
        两种地址解析，就是审计里「后端解析散在 7 处」的典型。现在统一。

        [2026-10-05 **修 fcli 连不上后端**] 原来只 `connect(base)`，
        没传 `spawn=True` —— 于是后端没起的时候它**只是干等**：
        状态轮询器每几秒调一次 /v1/status，每次都在 client/api.py 里跑一遍
        10 秒退避重试，屏幕上就无限刷
            [..] 等待后端重启中… (0 秒) (1 秒) (3 秒) (7 秒) (10 秒) …
        （实测手机上一进 fcli 就是这幅样子，用户反馈"新的不管用"）。
        repl 走的是 `_ensure_server()`（会拉起），fcli 漏了这一步。
        现在对齐：先探测，不在就拉起并等就绪。
        """
        from . import session as _S
        base = _S.server_base()
        self.client, alive = _S.connect(
            base, log=lambda m: self.view.line(m, "sys"), spawn=True, wait=12.0)
        if self.client is None:
            return False
        if alive:
            self.view.line("· 已连接后端 %s" % base, "sys")
            return True
        self.view.line("! 后端未响应（%s），仍可输入，发送时会重试" % base,
                       "error")
        self.view.line("  启动后端：" + _start_hint(), "sys")
        return False

    # ── 状态行 ────────────────────────────────────────
    def _refresh_status(self, quiet: bool = False) -> None:
        """刷新状态行。

        [2026-10-05] 加 quiet：**后台轮询**传 True -> status(retries=0)，
        只探一次不退避。原来轮询器每 5 秒调一次普通 status()，每次都跑满
        10 秒退避并打印"[..] 等待后端重启中…"，屏幕上无限刷屏。
        """
        if self.client is None:
            return
        try:
            st = (self.client.status(retries=0) if quiet
                  else self.client.status()) or {}
        except Exception:
            return
        tok = st.get("tokens") or {}
        ctx = st.get("ctx") or {}
        self.state.set(
            model=st.get("model") or "-",
            workspace=st.get("workspace") or "default",
            session=st.get("session") or "-",
            ctx_pct=int((ctx.get("ratio") or 0) * 100),
            tokens=tok.get("total") or 0,
        )
        if self.state.balance is None:
            try:
                from .. import balance as B
                # [2026-10-16 修] 状态行不联网：缓存/上次真值 + 后台刷新（同 turn_render）
                r = B.query_balance(timeout=5, allow_network=False)
                if r and r.get("available"):
                    sym = {"USD": "$", "CNY": "\u00a5"}.get(
                        r.get("currency", "CNY"), "\u00a5")
                    self.state.set(balance="%s%.2f" % (sym, r["balance"]))
            except Exception as _e:
                _qnote(_e, "cli/fcli.py:344")
    def _render_status(self) -> None:
        s = self.state.snapshot()
        bar_w = 10
        filled = int(s["ctx_pct"] / 100.0 * bar_w)
        bar = (C.YEL + "█" * filled + C.DIM + "░" * (bar_w - filled) + C.R)
        parts = [
            C.BOLD + str(s["model"]) + C.R,
            C.DIM + "%s/%s" % (s["workspace"], s["session"]) + C.R,
        ]
        if s["balance"]:
            parts.append(C.GRN + "余额 " + s["balance"] + C.R)
        if s["tokens"]:
            parts.append(C.DIM + "%s tok" % s["tokens"] + C.R)
        parts.append(bar + " %d%%" % s["ctx_pct"])
        self.foot.set_status((" " + C.GRAY + "│" + C.R + " ").join(parts))

    def _start_status_poller(self) -> None:
        def _loop():
            while not self._status_stop.wait(5.0):
                try:
                    # [2026-10-05] quiet=True：后台轮询只探一次、不退避、不打印。
                    # 原来调普通 _refresh_status()，每 5 秒跑满 10 秒退避并打印
                    # "[..] 等待后端重启中…"，屏幕上无限刷屏。
                    self._refresh_status(quiet=True)
                    self._render_status()
                except Exception as _e:
                    _qnote(_e, "cli/fcli.py:371")

        threading.Thread(target=_loop, daemon=True).start()

    # ── 一轮对话 ──────────────────────────────────────
    def _run_turn(self, text: str) -> None:
        if self.client is None:
            self.view.line("✗ 后端不可用，无法发送", "error")
            return
        self.state.set(running=True)
        self.foot.set_hint(HINT_RUN)
        try:
            r = self.client.chat(text)
        except Exception as e:
            self.state.set(running=False)
            self.foot.set_hint(HINT_IDLE)
            self.view.line("✗ 发起失败：%s" % e, "error")
            return
        tid = (r or {}).get("turn_id") or (r or {}).get("id")
        if not tid:
            self.state.set(running=False)
            self.foot.set_hint(HINT_IDLE)
            self.view.line("✗ 未拿到 turn_id：%r" % (r,), "error")
            return
        self.state.set(turn_id=tid)
        # [2026-10-05] 拿到 turn_id 了，把排队中的插话补发（之前会静默丢）
        try:
            self._flush_pending_steers(tid)
        except Exception as _e:
            _qnote(_e, "cli/fcli.py:400")

        def _idle():
            # 流式等待期间：自愈尺寸（resize 时重新钉底部）
            if self._stop.is_set():
                return
            try:
                self.foot.reflow()
            except Exception as _e:
                _qnote(_e, "cli/fcli.py:409")

        try:
            from ..client.api import stream_of as _stream_of
            for ev, data in _stream_of(self.client)(tid, on_idle=_idle):
                if self._stop.is_set():
                    break
                self._on_event(ev, data or {})
        except KeyboardInterrupt:
            pass
        except Exception as e:
            self.view.line("✗ 流中断：%s" % e, "error")
        finally:
            self.view.flush()
            self.view.blank()
            self.state.set(running=False, turn_id=None)
            self.foot.set_hint(HINT_IDLE)
            try:
                self._refresh_status()
                self._render_status()
            except Exception as _e:
                _qnote(_e, "cli/fcli.py:429")

    def _on_event(self, ev: str, data: dict) -> None:
        ev = ev or ""
        if ev in ("content", "delta", "chunk", "message"):
            self.view.delta(data.get("text") or data.get("delta") or "",
                            "assistant")
        elif ev in ("reasoning", "thinking", "think"):
            self.view.delta(data.get("text") or data.get("delta") or "",
                            "think")
        elif ev in ("tool_call", "tool"):
            name = data.get("name") or data.get("tool") or "?"
            self.view.line("· 调用工具 %s" % name, "tool")
        elif ev == "tool_result":
            ok = not data.get("error")
            self.view.line("  %s %s" % ("✓" if ok else "✗",
                                        data.get("name") or ""), "tool")
        elif ev in ("note", "sys"):
            self.view.line(data.get("text") or "", "note")
        elif ev == "error":
            self.view.line("✗ " + str(data.get("text") or data), "error")
        elif ev == "usage":
            tok = data.get("total") or data.get("tokens") or 0
            if tok:
                self.state.set(tokens=tok)
                # 用量变了立刻反映到状态行，不必等轮次结束
                try:
                    self._render_status()
                except Exception as _e:
                    _qnote(_e, "cli/fcli.py:458")
        elif ev == "step":
            n = data.get("n") or data.get("index")
            if n:
                self.view.line("· 第 %s 步" % n, "note")
        # ── [2026-10-05 补 · P0-2] 后端会发但此前**无人处理**的事件 ──
        # 实测：后端共发 17 种事件，其中 budget/compact/hotload/steer/
        # tools_planned/warning 六种在三套分派里都是静默丢弃。最要紧的是
        # warning（上下文/重连告警）和 budget（超预算提醒）——不显示等于
        # 用户既看不到告警也不知道花了多少钱。
        elif ev == "proactive":
            # [2026-11-03 主动渠道] 过闸门的主动提醒
            _t = data.get("title") or "主动提醒"
            _c = str(data.get("content") or "")[:300]
            self.view.line("⚡ " + str(_t) + "：" + _c, "sys")
        elif ev == "warning":
            txt = (data.get("text") or data.get("message")
                   or data.get("warning") or "")
            self.view.line("⚠ " + str(txt), "error")
        elif ev == "budget":
            self.view.line("💰 预算：" + str(
                data.get("text") or data.get("message") or data), "tool")
            try:
                self._refresh_status()
                self._render_status()
            except Exception as _e:
                _qnote(_e, "cli/fcli.py:479")
        elif ev == "queue":
            self.view.line("⏳ " + str(data.get("message") or "服务繁忙，已排队"),
                           "sys")
        elif ev == "compact":
            txt = data.get("text") or data.get("summary") or "上下文已压缩"
            self.view.line("· " + str(txt), "note")
        elif ev == "hotload":
            self.view.line("· 热加载：" + str(data.get("text") or ""), "note")
        elif ev == "steer":
            self.view.line("↳ 已插话：" + str(data.get("text") or ""), "user")
        elif ev == "tools_planned":
            items = data.get("tools") or data.get("names") or []
            if items:
                names = ", ".join(str(t.get("name") if isinstance(t, dict)
                                       else t) for t in items)
                self.view.line("· 计划使用：" + names, "note")
        elif ev == "thinking_done":
            self.view.delta("", "think")       # 触发思考段收尾
            self.view.flush()
        elif ev == "end":
            pass
        elif ev == "done":
            pass
        else:
            txt = data.get("text") if isinstance(data, dict) else None
            if txt:
                self.view.delta(str(txt), "assistant")

    # ── 后台线程跑一轮 ────────────────────────────────
    def submit(self, text: str) -> None:
        if self.state.running:
            self.steer(text)
            return
        self.view.line("❯ " + text, "user")
        self._worker = threading.Thread(target=self._run_turn, args=(text,),
                                        daemon=True)
        self._worker.start()

    def steer(self, text: str) -> None:
        """插话：**先回显，再后台发**。

        [2026-10-05 修「插话有延迟/按了没反应」]
        原来是这样写的：

            self.client.steer(tid, text)                      # 同步 HTTP
            self.view.line("↳ 已插话：" + text, "user")        # 回显在之后

        而 submit()/steer() 跑在**读取键盘的主线程**上。client.steer 最终走
        `_req`，默认带最长 10 秒的退避重试。后端正在跑思考循环时，这一下就把
        主线程卡住：**不回显、不重绘、按键也没反应** —— 用户看到的就是
        "按下发送却没反应，过一会儿才冒出来"。

        现在：回显立刻做（乐观 UI），HTTP 丢到后台线程；失败再补一条错误。
        截图线程安全性由 footer 自己的锁保证（输出/输入共用一把锁）。

        [2026-10-05 再修「插话静默丢失」]
        running=True 是先设的，而 turn_id 要等 client.chat() 返回才有值。
        这段窗口里原来 `if not tid: return` —— 用户敲的字**直接没了**，
        连个提示都没有。现在暂存到 _pending_steers，_run_turn 拿到 turn_id
        后立刻补发。
        """
        if self.client is None:
            return
        tid = self.state.turn_id
        if not tid:
            # 本轮还没拿到 turn_id：回显 + 排队，别丢
            self.view.line(C.CYAN + "↳ 已插话（排队中）：" + C.R + text, "user")
            with self._pending_lock:
                self._pending_steers.append(text)
            return
        # 1) 立刻回显 —— 用户按键要有即时反馈
        self.view.line(C.CYAN + "↳ 已插话：" + C.R + text, "user")
        self._send_steer(tid, text)

    def _send_steer(self, tid: str, text: str) -> None:
        """后台线程发一条插话，绝不阻塞输入线程。"""
        client, view = self.client, self.view

        def _send():
            try:
                client.steer(tid, text)
            except Exception as e:
                try:
                    view.line("✗ 插话发送失败：%s" % e, "error")
                except Exception as _e:
                    _qnote(_e, "cli/fcli.py:562")

        threading.Thread(target=_send, daemon=True).start()

    def _flush_pending_steers(self, tid: str) -> None:
        """拿到 turn_id 后，把排队中的插话补发出去。"""
        with self._pending_lock:
            pend, self._pending_steers = self._pending_steers, []
        for t in pend:
            self.view.line(C.CYAN + "↳ 补发插话：" + C.R + t, "user")
            self._send_steer(tid, t)

    def interrupt(self) -> None:
        """请求中断：同样不阻塞主线程。"""
        tid = self.state.turn_id
        if not tid or self.client is None:
            return
        self.view.line("· 已请求中断", "note")
        client, view = self.client, self.view

        def _send():
            try:
                client.interrupt(tid)
            except Exception as e:
                try:
                    view.line("✗ 中断请求发送失败：%s" % e, "error")
                except Exception as _e:
                    _qnote(_e, "cli/fcli.py:589")

        threading.Thread(target=_send, daemon=True).start()

    # ── 本地命令 ──────────────────────────────────────
    def local_command(self, line: str) -> bool:
        low = line.strip().lower()
        op = low.split(" ")[0] if low else ""
        if op in ("/exit", "/quit", "/q"):
            raise SystemExit(0)
        if op in ("/help", "/?", "/h"):
            # [2026-10-05] `/help <前缀>` 过滤。原来一次列完，而可补全的命令
            # 有 64 个，一屏放不下会把对话顶走。现在复用补全引擎做过滤。
            arg = line.strip().split(None, 1)
            prefix = arg[1].strip() if len(arg) > 1 else ""
            self.view.blank()
            if prefix:
                self._show_help_filtered(prefix)
            else:
                for cmd, desc in HELP:
                    self.view.line("  %-14s %s"
                                   % (cmd, C.DIM + desc + C.R), "sys")
            self.view.blank()
            return True
        if op == "/clear":
            self.foot.clear()
            return True
        if op == "/top":
            self.foot.scroll(-10 ** 6)
            return True
        if op == "/status":
            s = self.state.snapshot()
            self.view.blank()
            for k in ("model", "workspace", "session", "tokens", "balance",
                      "ctx_pct", "running"):
                self.view.line("  %-10s %s" % (k, s.get(k)), "sys")
            self.view.blank()
            return True
        if op == "/rules":
            self.show_rules()
            return True
        # [2026-10-05 新增] 每轮文件快照回滚（P1）。
        # agent 每次调用写工具前会自动留存原件；这里给用户一个入口。
        #   /undo                列出最近几轮
        #   /undo last           预览（不写盘）
        #   /undo last --yes     真回滚
        #   /rollback --turn ... 等价写法
        if op in ("/undo", "/rollback"):
            try:
                from . import turn_undo
                bits = line.split(None, 1)
                arg = bits[1].strip() if len(bits) > 1 else ""
                if op == "/rollback":
                    if arg.startswith("--turn"):
                        arg = arg[len("--turn"):].strip()
                    else:
                        # /rollback <name> 是整包备份，不走这里
                        arg = ""
                turn_undo.handle(arg)
            except Exception as e:
                self.view.line("✗ 快照回滚失败：%s" % e, "error")
            return True
        if op == "/sessions" and self.client is not None:
            try:
                r = self.client.sessions() or {}
                names = r.get("sessions") or r.get("names") or []
                self.view.line("  会话：" + ", ".join(map(str, names)), "sys")
            except Exception as e:
                self.view.line("✗ %s" % e, "error")
            return True
        if op == "/new" and self.client is not None:
            parts = line.split(None, 1)
            if len(parts) < 2:
                self.view.line("  用法：/new <会话名>", "sys")
                return True
            try:
                self.client.new_session(parts[1].strip())
                self._refresh_status()
                self._render_status()
                self.view.line("· 已新建会话 %s" % parts[1].strip(), "sys")
            except Exception as e:
                self.view.line("✗ %s" % e, "error")
            return True
        if op == "/tools" and self.client is not None:
            try:
                r = self.client.tools() or {}
                items = r.get("tools") or r.get("items") or []
                names = [t.get("name") if isinstance(t, dict) else str(t)
                         for t in items]
                self.view.line("  工具 %d 个：%s" %
                               (len(names), ", ".join(names[:40])), "sys")
            except Exception as e:
                self.view.line("✗ %s" % e, "error")
            return True
        # [0.28] 未认领的命令（含裸命令）转交共享命令层，实现
        # 「一处新增、全前端生效」。此前 fcli 自建命令层，往
        # slash_commands.py 加的命令在这里只会得到「未知命令」。
        try:
            from .slash_commands import is_command_line, run_command_capture
        except Exception as e:                              # noqa: BLE001
            self.view.line("  ✗ 命令层不可用：%s" % e, "error")
            return line.startswith("/")
        if is_command_line(line):
            # 自绘全屏界面不能直接 print，统一走捕获版
            _out = run_command_capture(self.client, line, {})
            for _ln in (_out or "").rstrip("\n").split("\n"):
                if _ln:
                    self.view.line("  " + _ln, "sys")
            return True
        return False

    # ── 项目规则 ──────────────────────────────────────
    def _show_help_filtered(self, prefix: str) -> None:
        """`/help <前缀>`：按前缀列出可补全的全部命令。"""
        try:
            from .completion import commands as _cmds, describe as _desc
        except Exception:
            self.view.line("  ✗ 无法加载命令清单", "error")
            return
        p = prefix.lower().lstrip("/")
        allc = _cmds()
        hits = [c for c in allc if c.lstrip("/").lower().startswith(p)]
        if not hits:
            # 退一步做包含匹配，便于 /help session 找到 /sessions
            hits = [c for c in allc if p and p in c.lower()]
        if not hits:
            self.view.line("  没有匹配 %r 的命令（共 %d 个）"
                           % (prefix, len(allc)), "sys")
            self.view.line("  直接输入 / 后按 Tab 可看全部候选", "sys")
            return
        self.view.line("  匹配 %r 的命令（%d 个）：" % (prefix, len(hits)), "sys")
        for c in hits:
            d = _desc(c)
            self.view.line("  %-16s %s" % (c, C.DIM + d + C.R), "sys")

    def show_rules(self) -> None:
        """展示当前 cwd 下加载到的项目规则文件。

        用 STATE 的 cwd（后端的工作目录），不是本地进程的 cwd ——
        规则描述的是**后端正在操作的那个项目**。
        """
        cwd = ""
        try:
            from ..state import STATE
            cwd = STATE.get("cwd") or ""
        except Exception as _e:
            _qnote(_e, "cli/fcli.py:735")
        if not cwd:
            try:
                cwd = os.getcwd()
            except Exception:
                cwd = ""
        self.view.blank()
        try:
            from ..agent.project_rules import summarize
            lines, n = summarize(cwd)
            for ln in lines:
                self.view.line("  " + ln if ln else "", "sys")
            if n:
                self.view.line("", "sys")
                self.view.line(
                    "  · 这些规则已注入 system prompt（每次请求都会带上）", "sys")
                self.view.line(
                    "  · 改了规则文件后重启 CLI 生效（system prompt 必须保持"
                    "稳定以命中前缀缓存）", "sys")
        except Exception as e:
            self.view.line("  ✗ 读取项目规则失败：%s: %s"
                           % (type(e).__name__, e), "error")
        self.view.blank()

    # ── 主循环 ────────────────────────────────────────
    def run(self) -> int:
        def on_scroll(delta):
            return self.foot.scroll(delta)

        # [2026-10-05] Tab 补全的候选提示：画在内容区末尾。
        # 为什么不画在输入框下方——底部是固定 4 行（分隔线/输入/状态/提示），
        # 动态行数会破坏"底部物理固定"的几何；而内容区本来就是滚动的，
        # 候选写进那里既可见、又不动的底部。
        shown = {"n": 0}

        def on_hint(lines):
            if not lines:
                shown["n"] = 0
                return
            for ln in lines:
                self.foot.emit("  " + C.DIM + ln + C.R)
            shown["n"] = len(lines)

        cwd = ""
        try:
            from ..state import STATE
            cwd = STATE.get("cwd") or ""
        except Exception as _e:
            _qnote(_e, "cli/fcli.py:783")

        def on_suggest(text):
            try:
                self.foot.set_hint(text or HINT_IDLE)
            except Exception:
                pass

        try:
            while True:
                line = self.raw.read_line("", history=self.history,
                                          on_scroll=on_scroll,
                                          cwd=cwd, on_hint=on_hint,
                                          on_suggest=on_suggest)
                if line is None:                 # Ctrl+C / Ctrl+D
                    if self.state.running:
                        self.interrupt()
                        continue
                    break
                text = line.strip()
                if not text:
                    continue
                # 去重相邻 + 立刻落盘（会话中途崩了也不丢）
                try:
                    from . import history as _H
                    self.history = _H.push(self.history, line)
                    _H.append(self.history)
                except Exception:
                    self.history.insert(0, line)
                if self.local_command(text):
                    continue
                self.submit(text)
            return 0
        except SystemExit as e:
            return int(e.code or 0)
        except KeyboardInterrupt:
            return 0

    def close(self) -> None:
        self._stop.set()
        self._status_stop.set()
        try:
            if self.raw:
                self.raw.close()
        except Exception as _e:
            _qnote(_e, "cli/fcli.py:821")
        try:
            self.foot.close()
        except Exception as _e:
            _qnote(_e, "cli/fcli.py:825")


# ══════════════════════════════════════════════════════
# 入口
# ══════════════════════════════════════════════════════
def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if any(a in ("-h", "--help") for a in argv):
        print(__doc__)
        return 0
    alt = "--no-alt" not in argv
    cli = FCli(alt_screen=alt)
    try:
        cli.boot()
        return cli.run()
    finally:
        cli.close()


if __name__ == "__main__":
    sys.exit(main())

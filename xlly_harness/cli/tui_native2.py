# -*- coding: utf-8 -*-
"""XLLY 自研全屏 TUI(v3:CLI 视觉移植版,零外部依赖)。

[2026-10-02 · 用户约定] 不允许使用外部源,全部自研:
备用屏幕 + 差分帧渲染 + msvcrt 输入线程 + HTTP 对话线程。
视觉资产直接复用 CLI 同款模块:cli/logo(ASCII 渐变 banner)、
cli/color(真彩渐变条),配色 = ANSI 16 色(青/品红/黄/红/绿,黑底)。

布局(小终端自动收起 logo/统计框):
    XLLY ASCII banner(渐变,仅行数充足时)
    ┌────────────────────────────┬────────────────┐
    │  对话流(可 PgUp/PgDn)      │ Plan   (圆角)   │
    │                            │ Todos  (圆角)   │
    │                            │ Tasks  (圆角)   │
    ├────────────────────────────┴────────────────┤
    │ 统计框:模型行 / 本轮 / 用量 / 上下文条 / 额度条 │
    ├─────────────────────────────────────────────┤
    │  ❯ Composer                                 │
    ├─────────────────────────────────────────────┤
    │ agent · 模型 · 会话 · 费用    cache · worked │
    └─────────────────────────────────────────────┘

启动:python -m xlly_harness.cli.tui_native2
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import threading
import time
import urllib.request
from datetime import datetime
from .. import __version__          # 版本单一源：banner 不再写字面量
from ..quiet import note as _qnote

# 回环直连,禁一切代理
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# ── 配色(基础 CLI 同款 ANSI 16 色)─────────────────────
CYAN = "\033[36m"
MAGENTA = "\033[35m"
YELLOW = "\033[33m"
GREEN = "\033[32m"
RED = "\033[31m"
DIM = "\033[2m"
BOLD = "\033[1m"
RST = "\033[0m"

R_TL, R_TR, R_BL, R_BR = "╭", "╮", "╰", "╯"
R_H, R_V = "─", "│"

# CLI 视觉资产(同包模块,导入失败自动降级)
try:
    from . import logo as _logo_mod
    from . import color as _color_mod
except Exception:
    _logo_mod = _color_mod = None

# [2026-10-05] 行内编辑纯函数（与 fcli / wui 共用同一份实现）
try:
    from . import lineedit as _LE
except Exception:
    _LE = None


# ── 宽度工具 ────────────────────────────────────────────
def _dw(s: str) -> int:
    try:
        from . import widths as _w
        return _w.dw(s)
    except Exception:
        return len(s)


def _clip(s: str, width: int) -> str:
    out, w = [], 0
    for ch in s:
        cw = _dw(ch)
        if w + cw > width:
            break
        out.append(ch)
        w += cw
    return "".join(out)


def _pad(s: str, width: int) -> str:
    return s + " " * max(0, width - _dw(s))


def _wrap(text: str, width: int):
    lines = []
    for raw in str(text).split("\n"):
        cur, w = "", 0
        for ch in raw:
            cw = _dw(ch)
            if w + cw > width:
                lines.append(cur)
                cur, w = ch, cw
            else:
                cur += ch
                w += cw
        lines.append(cur)
    return lines or [""]


# ── 后端连接 ────────────────────────────────────────────
BASE = (os.environ.get("XLLY_SERVER") or "http://127.0.0.1:8765").rstrip("/")


def _req(method, path, payload=None, timeout=30):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        BASE + path, data=data,
        headers={"Content-Type": "application/json"} if data else {},
        method=method)
    with _OPENER.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


# ── 状态 ────────────────────────────────────────────────
class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.conv = []          # [(color_tag, text)]
        self.plan = []          # [(done, text)]
        self.todos = []         # [(mark, text)]
        self.task = ""
        self.composer = ""
        # [2026-10-05] 光标在 composer 中的字符下标（行内编辑用）。
        # 屏幕列由 cli/widths.dw(composer[:cur]) 换算。
        self.cur = 0
        self.scroll = 0
        self.usage = {}         # 最近一次 usage 事件原始数据
        self.steps = 0
        self.chars = 0
        self.model = "-"
        self.session = "-"
        self.cost = "-"
        self.cache = "-"
        self.worked = "-"
        self.balance = "-"
        self.tools = "-"
        # [2026-11-08 修·退出不中断] 正在跑的服务端回合 id 集合。
        # 退出路径据此把「停止当前回合」送到已有的 POST /v1/chat/interrupt；
        # 正常跑完的回合在 _turn_worker 的 finally 里移出，退出时集合为空，
        # 因此正常结束不会多发取消信号。
        self.turns = set()
        self.quit = False

    def add_conv(self, tag, text):
        with self.lock:
            # [fix] 流式 delta 是逐字符的:同色连续段必须合并,
            # 否则一字一行竖排(已复现)。
            if (self.conv and self.conv[-1][0] == tag
                    and tag in ("text", "dim", "err")):
                prev_tag, prev = self.conv[-1]
                self.conv[-1] = (tag, prev + text)
            else:
                self.conv.append((tag, text))


ST = State()

# [2026-11-08 修·退出不中断] 取消通道调用计数：只统计真正发出的
# interrupt 请求。验收口径是「正常跑完一轮后仍为 0」——退出路径不得乱发取消。
_CANCEL_CALLS = 0


# ── 网络线程:一轮对话 ──────────────────────────────────
def _abort_turns():
    """把「停止当前回合」送到服务端(复用已有 POST /v1/chat/interrupt)。

    取出即从集合移除：输入线程与 main 的 finally 可能都调一次，但同一回合
    只会发一条取消。集合为空(没有在跑的回合)时直接返回 0，所以正常跑完的
    回合不会被误取消。
    """
    global _CANCEL_CALLS
    with ST.lock:
        tids = sorted(ST.turns)
        ST.turns.clear()
    if not tids:
        return 0
    sent = 0
    for tid in tids:
        _CANCEL_CALLS += 1
        try:
            # 退出路径不能久等：服务端挂住时宁可放弃，也不让窗口关不掉。
            _req("POST", "/v1/chat/interrupt", {"turn_id": tid}, timeout=3)
            sent += 1
        except Exception as _e:                             # noqa: BLE001
            _qnote(_e, "cli/tui_native2.py:abort-turn")
    return sent


def _turn_worker(text: str):
    ST.task = "turn ... (running)"
    try:
        d = _req("POST", "/v1/chat", {"text": text})
    except Exception as e:
        ST.add_conv("err", "x 发起失败:%s" % e)
        ST.task = ""
        return
    tid = (d or {}).get("turn_id") or (d or {}).get("id")
    if not tid:
        ST.add_conv("err", "x 未拿到 turn_id:%s" % str(d)[:120])
        ST.task = ""
        return
    with ST.lock:
        ST.turns.add(tid)
        _left = ST.quit
    if _left:
        # 竞态：回合刚起来时用户就退出了，main 的 finally 可能已经跑完，
        # 那时集合里还没有这个 id。这里补发一次（取出即清空，不会重复发）。
        _abort_turns()
        return
    ST.task = "turn %s... (running)" % tid[:8]
    since = 0
    try:
        for _ in range(3000):
            try:
                r = _req("GET", "/v1/chat/poll/%s?since=%d" % (tid, since),
                         timeout=30)
            except Exception as e:
                ST.add_conv("err", "x 轮询失败:%s" % e)
                ST.task = "turn %s... (interrupted)" % tid[:8]
                return
            if not isinstance(r, dict):
                return
            for ev in (r.get("events") or []):
                _handle_event(ev.get("event") or "", ev.get("data") or {})
            since = r.get("seq", since)
            if r.get("done"):
                ST.task = "turn %s... (completed)" % tid[:8]
                return
            time.sleep(0.3)
        ST.add_conv("err", "x 超时未完成")
    finally:
        # 正常完成 / 失败 / 超时都必须摘掉登记，退出时才不会误发取消。
        with ST.lock:
            ST.turns.discard(tid)


def _handle_event(event: str, data: dict):
    data = data or {}
    if event == "thinking":
        txt = str(data.get("text") or data.get("delta") or "")
        if txt.strip():
            ST.add_conv("dim", txt)
    elif event == "content":
        body = ""
        chunks = data.get("chunks")
        if isinstance(chunks, list):
            body = "\n".join(
                str(c.get("text") or "") for c in chunks
                if isinstance(c, dict) and c.get("kind") == "text")
        if not body:
            body = str(data.get("text") or data.get("delta") or "")
        if body.strip():
            with ST.lock:
                ST.chars += len(body)
            ST.add_conv("text", body.rstrip())
    elif event == "step":
        with ST.lock:
            ST.steps += 1
    elif event == "tool_call":
        name = str(data.get("name") or "")
        args = data.get("args") or {}
        brief = ""
        if isinstance(args, dict):
            for k in ("path", "file", "command", "cmd", "query"):
                if args.get(k):
                    brief = str(args[k])[:56]
                    break
        ST.add_conv("tool", "● %s %s" % (name, brief))
        low = name.lower()
        if "plan" in low:
            steps = args.get("steps") or args.get("items") or []
            with ST.lock:
                if isinstance(steps, list) and steps:
                    ST.plan = [(False, str(s)[:40]) for s in steps[:8]]
        if "task" in low:
            with ST.lock:
                ST.todos = [(" ", "%s %s" % (name, brief[:30]))]
    elif event == "usage":
        with ST.lock:
            ST.usage.update(data or {})
    elif event == "error":
        ST.add_conv("err", "x " + str((data or {}).get("error") or data)[:180])
    # ── [2026-10-05 补 · P0-2] 本入口原只处理 6 种事件，后端实际发 17 种。
    # 补上此前**静默丢弃**的那些。最要紧的两类：
    #   · reasoning —— 模型思考过程，本入口**从来没显示过**（别的入口都有）
    #   · warning / budget —— 上下文告警与超预算提醒，用户完全看不到
    elif event == "reasoning":
        txt = str(data.get("text") or data.get("delta") or "")
        if txt.strip():
            ST.add_conv("dim", txt)
    elif event == "thinking_done":
        txt = str(data.get("text") or "")
        if txt.strip():
            ST.add_conv("dim", txt)
    elif event == "tool_result":
        out = data.get("output") or data.get("result") or ""
        ok = not data.get("error")
        ST.add_conv("tool", "  %s %s" % ("√" if ok else "x", str(out)[:120]))
    elif event == "note":
        txt = str(data.get("text") or "")
        if txt.strip():
            ST.add_conv("dim", txt)
    elif event == "proactive":
        # [2026-11-03 主动渠道] 过闸门的主动提醒
        ST.add_conv("dim", "⚡ " + str(data.get("title") or "主动提醒") + "："
                    + str(data.get("content") or "")[:180])
    elif event == "warning":
        txt = (data.get("text") or data.get("message")
               or data.get("warning") or "警告")
        ST.add_conv("err", "! " + str(txt)[:180])
    elif event == "budget":
        ST.add_conv("dim", "$ 预算：" + str(
            data.get("text") or data.get("message") or data)[:120])
    elif event == "queue":
        ST.add_conv("dim", "⏳ " + str(
            data.get("message") or "服务繁忙，已排队")[:120])
    elif event == "compact":
        ST.add_conv("dim", "· " + str(
            data.get("text") or data.get("summary") or "上下文已压缩")[:120])
    elif event == "hotload":
        ST.add_conv("dim", "· 热加载：" + str(data.get("text") or "")[:120])
    elif event == "steer":
        ST.add_conv("dim", "↳ 已插话：" + str(data.get("text") or "")[:120])
    elif event == "tools_planned":
        items = data.get("tools") or data.get("names") or []
        names = [str(t.get("name") if isinstance(t, dict) else t)
                 for t in items]
        if names:
            ST.add_conv("dim", "· 计划使用：" + ", ".join(names)[:160])
    elif event == "end":
        pass


def _submit(text: str):
    """提交一行输入。

    [0.28] 本界面此前**完全没有本地命令层**（连 /help /exit /clear 都没有），
    任何输入都直接发给模型。现在斜杠命令与裸命令都交给共享命令层，
    其余照旧发给模型。
    已知限制：本界面用的是裸 HTTP(_req)，没有 _slash 期望的 client 对象，
    所以依赖 client 的命令（如 /clear）在这里可能报错；不依赖 client 的
    本地命令（/help、/ckg、/task、/plugin、/batch）正常。
    """
    try:
        from .slash_commands import is_command_line, run_command_capture
        _is_cmd = is_command_line(text)
    except Exception:                                   # noqa: BLE001
        _is_cmd = str(text or "").startswith("/")
        run_command_capture = None
    if _is_cmd:
        ST.add_conv("user", text)
        try:
            _out = run_command_capture(None, text, {}) if run_command_capture else "[!!] 命令层不可用"
        except Exception as e:                          # noqa: BLE001
            _out = f"[!!] 命令失败：{type(e).__name__}: {e}"
        if "[quit]" in (_out or ""):
            # 共享命令层没有本界面的状态句柄，用 [quit] 标记表达退出意向
            # （/exit、/quit、/q）。翻译成真正的退出，统一走 main 的
            # finally -> _abort_turns()，退出时不会留下还在跑的服务端回合。
            ST.quit = True
            _out = (_out or "").replace("[quit]", "")
        for _ln in (_out or "").rstrip("\n").split("\n"):
            if _ln:
                ST.add_conv("sys", _ln)
        return
    ST.add_conv("user", text)
    threading.Thread(target=_turn_worker, args=(text,),
                     daemon=True).start()


def _status_worker():
    while not ST.quit:
        try:
            st = _req("GET", "/v1/status", timeout=8)
            with ST.lock:
                if st.get("model"):
                    ST.model = str(st["model"])
                if st.get("session"):
                    ST.session = str(st["session"])
                if st.get("balance") or st.get("balance_text"):
                    ST.balance = str(st.get("balance") or st.get("balance_text"))
                if st.get("tools"):
                    ST.tools = str(st["tools"])
        except Exception as _e:
            _qnote(_e, "cli/tui_native2.py:331")
        time.sleep(5.0)


# ── 输入线程 ────────────────────────────────────────────
def _input_worker():
    import msvcrt
    while not ST.quit:
        try:
            if not msvcrt.kbhit():
                time.sleep(0.03)
                continue
            ch = msvcrt.getwch()
        except Exception:
            time.sleep(0.1)
            continue
        if ch in ("\xe0", "\x00"):
            try:
                ext = msvcrt.getwch()
            except Exception:
                ext = ""
            with ST.lock:
                if ext == "I":
                    ST.scroll += 10
                elif ext == "Q":
                    ST.scroll = max(0, ST.scroll - 10)
                # ── [2026-10-05 新增] 行内编辑 ──
                # 原来方向键只用于滚动，左右/Home/End/Delete 全被丢弃，
                # 输入时不能回到中间改字。现在交给 cli/lineedit.py。
                elif ext in ("K", "M", "G", "O", "S"):
                    kind = {"K": "left", "M": "right", "G": "home",
                            "O": "end", "S": "delete"}[ext]
                    ST.composer, ST.cur, _ = _LE.edit(
                        ST.composer, ST.cur, kind)
            continue
        if ch == "\x03":
            ST.quit = True
            return
        if ch in ("\r", "\n"):
            with ST.lock:
                line = ST.composer.strip()
                ST.composer = ""
                ST.cur = 0
            if line:
                _submit(line)
            continue
        if ch in ("\x08", "\x7f"):
            with ST.lock:
                ST.composer, ST.cur, _ = _LE.edit(
                    ST.composer, ST.cur, "backspace")
            continue
        # ── [2026-10-05 新增] Ctrl+A/E/U/K（行首/行尾/删到行首/删到行尾）──
        if ch in ("\x01", "\x05", "\x15", "\x0b"):
            kind = {"\x01": "home", "\x05": "end",
                    "\x15": "ctrl_u", "\x0b": "ctrl_k"}[ch]
            with ST.lock:
                ST.composer, ST.cur, _ = _LE.edit(ST.composer, ST.cur, kind)
            continue
        # ── [2026-10-05 新增] Tab 补全 ──
        # Tab 的 isprintable() 为 False，原来会直接掉到函数末尾被丢弃。
        # 现在走 cli/completion.py 补全斜杠命令。
        if ch == "\t":
            try:
                from . import completion as _CP
                with ST.lock:
                    _buf, _cur = ST.composer, ST.cur
                if _buf.startswith("/"):
                    cands, _st, _en = _CP.complete(_buf, _cur)
                    if len(cands) == 1:
                        _buf, _cur = _CP.apply(_buf, cands, _st, _en, 0)
                    elif len(cands) > 1:
                        _new, _nc, changed = _CP.expand_common(
                            _buf, cands, _st, _en)
                        if changed:
                            _buf, _cur = _new, _nc
                        else:
                            for r in _CP.format_candidates(cands):
                                ST.add_conv("dim", "  " + r)
                    with ST.lock:
                        ST.composer, ST.cur = _buf, _cur
            except Exception as _e:
                _qnote(_e, "cli/tui_native2.py:412")
            continue
        if ch.isprintable():
            with ST.lock:
                if _LE is not None:
                    ST.composer, ST.cur, _ = _LE.edit(
                        ST.composer, ST.cur, "char", ch)
                else:
                    ST.composer += ch


# ── 视觉资产:logo 与统计框 ─────────────────────────────
def _logo_block(width: int):
    """CLI 同款 XLLY ASCII banner(渐变)。失败/小空间降级为单行。"""
    if _logo_mod is None:
        return [BOLD + "XLLY Harness" + RST]
    try:
        banner = _logo_mod.render(version=__version__)
        return [_clip(ln, width) for ln in banner.splitlines()]
    except Exception:
        return [BOLD + "XLLY Harness" + RST]


def _gradient_bar(width: int, c1: str, c2: str) -> str:
    if _color_mod is not None:
        try:
            return _color_mod.gradient_bar(width, c1, c2)
        except Exception as _e:
            _qnote(_e, "cli/tui_native2.py:440")
    return "█" * width


def _usage_parts():
    """从容错的 usage 数据挖出展示字段。"""
    u = ST.usage or {}
    t = u.get("tokens") or u

    def g(*keys, default=""):
        for k in keys:
            v = t.get(k)
            if v not in (None, "", 0):
                return v
        return default

    prompt = g("prompt", "input")
    completion = g("completion", "output")
    cache = g("cache_pct", "cache_ratio", "cache")
    sess = g("session_total", "session")
    today = g("today", "day_total")
    return prompt, completion, cache, sess, today


def _stats_block(width: int):
    """CLI 同款统计框(青边框):模型行/本轮/用量/上下文条/额度条。"""
    with ST.lock:
        model = ST.model
        session = ST.session
        steps = ST.steps
        chars = ST.chars
        usage = dict(ST.usage)

    prompt, completion, cache, sess_tok, today_tok = _usage_parts()
    inner = max(20, width - 2)
    bar_w = max(10, inner - 18)

    ctx_used = ""
    ctx_pct = ""
    cu = usage.get("context") or usage.get("ctx") or {}
    if isinstance(cu, dict):
        ctx_used = str(cu.get("used") or cu.get("tokens") or "")
        ratio = cu.get("ratio")
        if ratio is not None:
            try:
                ctx_pct = "%d%%" % int(float(ratio) * 100)
            except Exception:
                ctx_pct = ""

    lines = []
    lines.append(CYAN + R_V + RST + " " + BOLD + _clip(
        "%s · high · 1M · 4k · 0.3 · 100%% · %d步" % (model, steps), inner - 2)
        + " " + CYAN + R_V + RST)
    lines.append(CYAN + R_V + RST + " " + _clip(
        "本轮 %d步 · %d字 · %s tok · 缓存 %s%%" % (
            steps, chars,
            ("%sk" % (prompt and round(int(prompt) / 1000, 1))) if prompt else "-",
            cache or "100"), inner - 2)
        + " " + CYAN + R_V + RST)
    lines.append(CYAN + R_V + RST + " " + _clip(
        "用量 会话 %s · 今日 %s" % (sess_tok or "-", today_tok or "-"),
        inner - 2) + " " + CYAN + R_V + RST)
    bar = _gradient_bar(bar_w, "#22c55e", "#8b5cf6")
    ctx_disp = ((str(ctx_pct) + " " + str(ctx_used)) if ctx_used else "待数据")
    lines.append(CYAN + R_V + RST + " 上下文 " + bar + " %s " % _clip(ctx_disp, 14)
                 + CYAN + R_V + RST)
    bal_disp = ST.balance if ST.balance not in ("-", "") else "待数据"
    bar = _gradient_bar(bar_w, "#eab308", "#a855f7")
    lines.append(CYAN + R_V + RST + " 额度   " + bar + " %s " % _clip(bal_disp, 14)
                 + CYAN + R_V + RST)
    return lines


# ── 帧合成 ──────────────────────────────────────────────
def _conv_render_lines(main_w, conv):
    out = []
    cmap = {"user": MAGENTA, "text": "", "dim": DIM, "tool": YELLOW,
            "err": RED}
    prefix = {"user": "❯ ", "tool": "", "err": "", "dim": "◇ ", "text": ""}
    for tag, text in conv:
        color = cmap.get(tag, "")
        pre = color + prefix.get(tag, "")
        for ln in _wrap(pre + str(text), main_w):
            out.append(ln + RST if color else ln)
    return out


# ── 帧合成预算常量 ──────────────────────────────────────
# [fix 2026-10-08 · P0] 原来写死 fixed = logo + stats_h + 3,只算了 composer
# 的 3 行,漏掉末尾状态行 1 行;而 stats_lines 为空时仍无条件画 2 行空框。
# 于是 rows 14..23(任意 cols>=50)写 composer 第 2 行时必然
# IndexError: list assignment index out of range。
COMPOSER_H = 3      # composer 框:上框线 + 输入行 + 下框线
STATUS_H = 1        # 末尾状态行
MIN_CONTENT_H = 4   # 内容区(对话流 + 右侧面板)最少保留行数
MIN_PANEL_H = 2     # 面板最小高度:只有上下框线也算一个闭合的框

_ANSI_SEQ = re.compile("\x1b\\[[0-9;?]*[A-Za-z]")


def _clamp_ansi(s, width):
    """按显示宽度截断,但绝不切断 ANSI 转义序列。

    _clip() 逐字符累加宽度,遇到 \x1b 会把它当成 1 列,既算错宽度又可能把
    "\\x1b[36m" 截掉一半,颜色就泄漏到后面的行。所有最终写屏的行都过这里,
    保证 dw(line) <= cols 且转义序列完整。
    """
    s = str(s)
    if width <= 0:
        return ""
    if _dw(s) <= width:
        return s
    out, w, i, n = [], 0, 0, len(s)
    while i < n:
        if s[i] == "\x1b":
            m = _ANSI_SEQ.match(s, i)
            if m:
                out.append(m.group(0))
                i = m.end()
                continue
            i += 1
            continue
        cw = _dw(s[i])
        if w + cw > width:
            break
        out.append(s[i])
        w += cw
        i += 1
    return "".join(out) + RST


def _put(lines, idx, text, cols):
    """build_frame 的唯一写入口:越界即丢弃,写入前收紧到 cols。"""
    if 0 <= idx < len(lines):
        lines[idx] = _clamp_ansi(text, cols)


def _panel_heights(content_h, count=3):
    """把 content_h 行分给右侧 count 个面板。

    保证 sum(hh) <= content_h,且每个画出来的面板 hh >= MIN_PANEL_H(上下框线
    闭合)。空间不够时按 Plan -> Todos -> Tasks 丢弃尾部面板,而不是像原来那样
    让最后一个面板溢出屏幕、底部框线画不出来。
    """
    if content_h < MIN_PANEL_H:
        return [0] * count
    if content_h < count * MIN_PANEL_H:
        n = min(count, content_h // MIN_PANEL_H)
        base = content_h // n
        extra = content_h - base * n
        return ([base + (1 if i < extra else 0) for i in range(n)]
                + [0] * (count - n))
    ph = max(3, content_h // count)
    h1 = min(ph, content_h - (count - 1) * MIN_PANEL_H)
    h2 = min(ph, content_h - h1 - MIN_PANEL_H)
    h3 = content_h - h1 - h2
    return [h1, h2, h3]


def _frame_budget(cols, rows):
    """[A3] logo/统计框/内容区行预算；终端太小返回 None。"""
    # 顶部 logo(空间充足才显示完整 banner)
    logo_lines = _logo_block(cols - 2)
    if rows < 32 and len(logo_lines) > 1:
        logo_lines = [BOLD + "XLLY Harness" + RST]
    if rows < 20:
        logo_lines = []

    # 底部统计框(空间不足收起为 0 行;收起时连上下框线也一行不画)
    try:
        stats_lines = _stats_block(cols) if rows >= 24 else []
    except Exception:
        stats_lines = []
    stats_h = (len(stats_lines) + 2) if stats_lines else 0

    # ── 行预算 ──
    # 实际要画:logo + 内容区(content_h) + 统计框 + composer(3) + 状态行(1)。
    fixed = len(logo_lines) + stats_h + COMPOSER_H + STATUS_H
    content_h = rows - fixed
    if content_h < MIN_CONTENT_H:
        # 空间不足:先收起统计框,再收起 banner,最后连 logo 也收掉
        stats_lines, stats_h = [], 0
        fixed = len(logo_lines) + COMPOSER_H + STATUS_H
        content_h = rows - fixed
    if content_h < MIN_CONTENT_H and len(logo_lines) > 1:
        logo_lines = [BOLD + "XLLY Harness" + RST]
        fixed = len(logo_lines) + COMPOSER_H + STATUS_H
        content_h = rows - fixed
    if content_h < MIN_CONTENT_H and logo_lines:
        logo_lines = []
        fixed = COMPOSER_H + STATUS_H
        content_h = rows - fixed
    if content_h < MIN_CONTENT_H:
        return None
    return logo_lines, stats_lines, stats_h, content_h


def _content_rows(lines, r, view, panels, content_h, side_w, cols):
    """[A3] 左侧对话流 + 右侧三面板：画 content_h 行，返回新的行游标。"""
    inner = side_w - 2
    for rr in range(content_h):
        ln = view[rr] if rr < len(view) else ""
        # [fix 2026-10-08] 左侧对话行自带颜色(首 DIM/尾 RST),_clip 会把
        # 转义序列按 1 列计宽并可能从中间截断,留下 \x1b / \x1b[0 这种
        # 半截序列:真实终端会把随后的面板边框当成 CSI 参数吃掉(边框错位)。
        # 改用 ANSI 感知的 _clamp_ansi:可见宽度 <= 限制时原样保留。
        left = _pad(_clamp_ansi(ln, (cols - side_w) - 1), cols - side_w)
        right = ""
        offset = 0
        for title, body, hh in panels:
            if hh <= 0:          # 空间不足被丢弃的面板:不占行也不画
                continue
            if offset <= rr < offset + hh:
                if rr == offset:
                    ts = " %s " % _clip(title, max(0, inner - 4))
                    dash = max(0, inner - _dw(ts))
                    right = (CYAN + R_TL + R_H * (dash // 2) + BOLD + ts + RST
                             + CYAN + R_H * (dash - dash // 2) + R_TR + RST)
                elif rr == offset + hh - 1:
                    right = CYAN + R_BL + R_H * inner + R_BR + RST
                else:
                    idx = rr - offset - 1
                    body_off = max(0, len(body) - (hh - 2))
                    seg = (str(body[body_off + idx])
                           if 0 <= body_off + idx < len(body) else "")
                    # [fix] 面板正文必须按 inner-2 截断,否则长 task 文本会把
                    # 整行撑出 cols(实测 cols=80 时溢出 1 列)。
                    seg = _clip(seg, max(0, inner - 2))
                    pad_n = max(0, inner - 2 - _dw(seg))
                    right = (CYAN + R_V + RST + " " + seg + " " * pad_n
                             + " " + CYAN + R_V + RST)
                break
            offset += hh
        _put(lines, r, left + right, cols)
        r += 1
    return r


def _stats_box(lines, r, stats_lines, cols):
    """[A3] 底部统计框（青边框；收起时一行都不画），返回行游标。"""
    # ── 统计框(青边框,CLI 同款;收起时一行都不画)──
    # [fix 2026-10-08 · 右边缘对齐] 框宽统一为 box_w = cols,与右侧面板行、
    # 状态行落在同一列(第 cols 列)。上下框线 = R_TL + R_H*(box_w-2) + R_TR,
    # 内容行 = R_V + 内容(补齐到 box_w-2) + R_V,三者等宽。原先是三处混用:
    # 右侧面板行 cols-1、统计框/composer cols-2、状态行 cols。
    box_w = cols
    if not stats_lines:
        return r
    _put(lines, r, CYAN + R_TL + R_H * max(0, box_w - 2) + R_TR + RST, cols)
    r += 1
    for sl in stats_lines:
        # _stats_block 返回的行自带左右边框,这里剥掉后按本框宽度重画
        seg = _strip_ansi(sl)[1:-1]
        seg = _clip(seg, max(0, box_w - 2))
        pad_n = max(0, box_w - 2 - _dw(seg))
        _put(lines, r, CYAN + R_V + RST + seg + " " * pad_n
             + CYAN + R_V + RST, cols)
        r += 1
    _put(lines, r, CYAN + R_BL + R_H * max(0, box_w - 2) + R_BR + RST, cols)
    return r + 1


def _composer_box(lines, r, cols):
    """[A3] Composer（3 行：上框线 / 输入行 / 下框线），返回行游标。"""
    box_w = cols
    _put(lines, r, CYAN + R_TL + R_H * max(0, box_w - 2) + R_TR + RST, cols)
    r += 1
    # [2026-10-05] 光标位置可视化:按 ST.cur 把光标插到对应字符处(反显该字符;
    # 在行尾则显示 ▌)。**先 clip 纯文本、再插标记**,否则会切断转义序列。
    _cw = max(1, box_w - 8)
    with ST.lock:
        _buf, _cur = ST.composer, ST.cur
    _plain = _clip(str(_buf), _cw)
    _c = max(0, min(_cur, len(_plain)))
    if _c >= len(_plain):
        _shown = _plain + "▌"
    else:
        _shown = (_plain[:_c] + "\x1b[7m" + _plain[_c] + RST
                  + _plain[_c + 1:])
    cursor = MAGENTA + "❯ " + RST + _shown
    pad_n = max(0, box_w - 2 - _dw(cursor))
    _put(lines, r, CYAN + R_V + RST + cursor + " " * pad_n + CYAN + R_V + RST,
         cols)
    r += 1
    _put(lines, r, CYAN + R_BL + R_H * max(0, box_w - 2) + R_BR + RST, cols)
    return r + 1


def build_frame(cols, rows):
    side_w = max(30, min(46, cols // 4))
    main_w = cols - side_w
    if rows < 14 or main_w < 20:
        return [_clip("终端太小,请拉大窗口(需要 >= 80x14)", cols)]

    _budget = _frame_budget(cols, rows)
    if _budget is None:
        return [_clip("终端太小,请拉大窗口", cols)]
    logo_lines, stats_lines, stats_h, content_h = _budget

    with ST.lock:
        conv = list(ST.conv)
        plan = list(ST.plan)
        todos = list(ST.todos)
        task = ST.task
        composer = ST.composer
        scroll = ST.scroll
        model, session = ST.model, ST.session
        cost, cache, worked = ST.cost, ST.cache, ST.worked
    conv_lines = _conv_render_lines(main_w - 2, conv)

    lines = [""] * rows
    r = 0
    for ln in logo_lines:
        _put(lines, r, ln, cols)
        r += 1

    # ── 内容区:左对话流 + 右三面板 ──
    fit = content_h
    start = max(0, len(conv_lines) - fit - scroll)
    view = conv_lines[start:start + fit]

    bodies = [
        ("Plan", [("[x] " if d else "[ ] ") + str(t) for d, t in plan]
         or ["No active plan"]),
        ("Todos", [("[%s] %s" % (mk, t)) for mk, t in todos]
         or ["No active tasks"]),
        ("Tasks", [str(task)] if task else ["No active tasks"]),
    ]
    heights = _panel_heights(content_h)
    panels = [(t, b, h) for (t, b), h in zip(bodies, heights)]

    r = _content_rows(lines, r, view, panels, content_h, side_w, cols)

    r = _stats_box(lines, r, stats_lines, cols)

    r = _composer_box(lines, r, cols)

    # ── 状态行(永远是最末一行;此时 r 应恰为 rows-1)──
    ts = datetime.now().strftime("%H:%M:%S")
    left = "agent · %s · 会话 %s · 费用 %s" % (model, session, cost)
    right = "cache %s · worked %s · %s" % (cache, worked, ts)
    right_w = _dw(right)
    mid = " " * max(1, cols - _dw(left) - right_w)
    _put(lines, rows - 1,
         DIM + _pad(_clip(left + mid + right, cols), cols) + RST, cols)
    return lines


def _strip_ansi(s: str) -> str:
    import re as _re
    return _re.compile("\x1b\\[[0-9;?]*[A-Za-z]").sub("", str(s))


# ── 后端拉起 ────────────────────────────────────────────
def _ensure_backend():
    try:
        _req("GET", "/health", timeout=3)
        return
    except Exception as _e:
        _qnote(_e, "cli/tui_native2.py:775")
    import subprocess
    agent_dir = os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))
    try:
        subprocess.Popen(
            [sys.executable, "-m", "xlly_harness.server.app"],
            cwd=agent_dir, creationflags=0x08000000,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(20):
            time.sleep(0.5)
            try:
                _req("GET", "/health", timeout=2)
                return
            except Exception:
                continue
    except Exception as _e:
        _qnote(_e, "cli/tui_native2.py:792")


# ── 终面尺寸 ────────────────────────────────────────────
def _size():
    """终端尺寸 (cols, rows)；失败返回 None（调用处有 `or (100, 30)` 兜底）。

    [2026-10-05 修复] 本函数在 v1 -> v2 转写时丢失，而 main() 仍在调用它，
    导致 xlly.bat 菜单第 2 项一进去就 NameError 崩溃（import 预检查查不出来，
    因为 import 期不执行）。实现按 v1 的 tui_native.pyc 反汇编还原。
    """
    try:
        s = shutil.get_terminal_size()
        return s.columns, s.lines
    except Exception:
        return None


# ── 主循环 ──────────────────────────────────────────────
def main():
    _ensure_backend()
    sys.stdout.write("\x1b[?1049h\x1b[?25l\x1b[2J")
    sys.stdout.flush()
    threading.Thread(target=_input_worker, daemon=True).start()
    threading.Thread(target=_status_worker, daemon=True).start()
    _prev = []
    _fails = 0
    _MAX_FAILS = 20
    try:
        while not ST.quit:
            try:
                sz = _size() or (100, 30)
                cols, rows = int(sz[0]), int(sz[1])
                if cols <= 0 or rows <= 0:
                    cols, rows = 100, 30
                frame = build_frame(cols, rows)
                out = []
                for i, ln in enumerate(frame):
                    if i >= len(_prev) or _prev[i] != ln:
                        out.append("\x1b[%d;1H\x1b[2K" % (i + 1) + ln)
                if len(frame) < len(_prev):
                    for i in range(len(frame), len(_prev)):
                        out.append("\x1b[%d;1H\x1b[2K" % (i + 1))
                _prev = frame
                if out:
                    sys.stdout.write("".join(out))
                    sys.stdout.flush()
                _fails = 0
            except Exception as e:
                # [fix 2026-10-08] 单帧渲染失败不能掀掉整个 TUI,更不能把终端
                # 留在备用屏幕里:记一笔、下一帧整屏重画,连续多次才退出。
                _fails += 1
                try:
                    ST.add_conv("err", "x 渲染失败(%d):%s: %s" % (
                        _fails, type(e).__name__, e))
                except Exception as _e:
                    _qnote(_e, "cli/tui_native2.py:848")
                _prev = []
                if _fails >= _MAX_FAILS:
                    break
                time.sleep(0.2)
                continue
            time.sleep(0.06)
    finally:
        # [2026-11-08 修·退出不中断] 退出即中断：先把还在跑的服务端回合停掉。
        # 覆盖三条出口——用户主动退出(ST.quit)、Ctrl+C(Windows 是控制事件，
        # 在主线程抛 KeyboardInterrupt)、连续渲染失败 break。正常跑完的回合
        # 已从 ST.turns 摘除，这里拿不到 id，取消计数保持 0。
        try:
            _abort_turns()
        except Exception as _e:
            _qnote(_e, "cli/tui_native2.py:exit-abort")
        # 正常退出 / Ctrl+C / 连续渲染失败,都必须恢复光标与主屏幕
        try:
            sys.stdout.write("\x1b[?25h\x1b[?1049l")
            sys.stdout.flush()
        except Exception as _e:
            _qnote(_e, "cli/tui_native2.py:861")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass

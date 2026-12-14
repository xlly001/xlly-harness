"""entry.py：wui 全屏工作台（真实功能版）。

用法：
    python -m xlly_harness.cli.wui.entry            # 真实模式：连 agent 后端，Composer 发消息真调模型
    python -m xlly_harness.cli.wui.entry --demo     # 骨架演示：静态画面 3s 自动退出（能力探测用）

真实模式做什么：
  - 启动时确保 agent 后端就绪（复用 repl.py 的拉起策略），Composer 输入走
    /v1/chat -> /v1/chat/poll（与 repl.py / Web 前端同一条数据通路）
  - main 区流式渲染：content/reasoning 增量、thinking、tool_call/tool_result、note
  - 右栏真实数据：Plan=后端状态（模型/会话/工具）、Todos=/v1/tasks、Tasks=/v1/tasks 汇总
  - 状态栏真实数据：模型 / 会话 / 本轮 token（usage 事件）
  - 输入（Windows 原生逐键）：打字/退格/上下历史/Enter 提交；回合运行中 Enter=steer 插话、
    Ctrl+C=中断当前回合（空闲时 Ctrl+C 退出）
  - 本地命令：/help /clear /status /tasks /exit

配色沿用 Termux 端（render.py class C 单一事实源）。
"""
from __future__ import annotations

import os
import queue
import sys
import threading
import time

from . import agent_link
from .. import lineedit as _LE
from .layout import Layout
from .renderer import Renderer, _C, _char_w, box, disp_width, hline, pad, truncate
from .screen import Screen, probe_capabilities
from ...quiet import note as _qnote

TICK = 0.08           # 主循环节拍（~12fps）
TASKS_EVERY = 2.0     # 任务面板刷新间隔
MAX_BLOCKS = 400      # main 区最多保留的块数

def _help_lines():
    """完整命令表。

    [2026-10-04 改] 原先是手写的 5 行简版，只列了 /help /clear /status /tasks /exit。
    但项目实际注册了 70 个命令（分散在 slash_commands.py / commands.py / wui 三处），
    用户在 wui 里根本不知道有哪些可用——打 /help 也只看到那 5 个。
    改为直接读 help_text.HELP，与基础 TUI 共用同一份，不再两处维护。
    """
    try:
        # [2026-10-16] 走 visible()：HELP 里有工程注释行，不该进用户界面。
        from ..help_text import visible as _help_visible
        return _help_visible().strip().splitlines()
    except Exception as e:
        return ["  （完整帮助加载失败：%s）" % e,
                "  常用：/help /clear /status /tasks /exit"]


HELP_LINES = _help_lines()


class AppState:
    """一个 wui 会话的全部可变状态。渲染只读它。"""

    def __init__(self):
        self.blocks = []          # [(kind, text)]  kind: sys/user/assistant/tool/note/think/error
        self.inp = ""
        # [2026-10-05] 光标在 inp 中的**字符下标**（不是屏幕列）。
        # 行内编辑（左右/Home/End/中间插入）需要它；屏幕列由
        # cli/widths.dw(inp[:cursor]) 换算，中文双宽才正确。
        self.cur = 0
        self.hist = []
        self.hist_idx = None
        self.turn_id = None
        self.running = False
        self.spinner = 0
        self.tasks = []
        self.tasks_summary = ""
        self.info = {"model": "-", "session": "-", "tools": "-", "ws": "-"}
        self.usage = ""           # 最近一轮 usage 摘要
        self.turn_started = 0.0

    def add(self, kind, text):
        self.blocks.append((kind, str(text)))
        if len(self.blocks) > MAX_BLOCKS:
            self.blocks = self.blocks[-MAX_BLOCKS:]

    def add_lines(self, kind, lines):
        for t in lines:
            self.add(kind, t)


def _wrap(text, width):
    """按显示宽度硬换行（CJK 双宽感知，ANSI 序号不算宽）。"""
    out = []
    for raw in str(text).split("\n"):
        if not raw:
            out.append("")
            continue
        line, used = "", 0
        for ch in raw:
            w = _char_w(ch)
            if used + w > width:
                out.append(line)
                line, used = "", 0
            line += ch
            used += w
        out.append(line)
    return out


def local_command(state, text, client) -> bool:
    """处理本地命令。返回 True 表示已处理。"""
    op = text.split(" ")[0].lower()
    if op in ("/exit", "/quit", "/q"):
        raise SystemExit(0)
    if op == "/help":
        # [2026-10-05] 支持 `/help <前缀>`：可补全的命令有 64 个，
        # 一次列完会把会话顶走。与 fcli 行为保持一致（那边同样实现）。
        arg = text.strip().split(None, 1)
        prefix = arg[1].strip() if len(arg) > 1 else ""
        if prefix:
            try:
                from ..completion import commands as _cmds, describe as _desc
                p = prefix.lower().lstrip("/")
                allc = _cmds()
                hits = [c for c in allc
                        if c.lstrip("/").lower().startswith(p)]
                if not hits:
                    hits = [c for c in allc if p and p in c.lower()]
                if not hits:
                    state.add("sys", f"没有匹配 {prefix!r} 的命令（共 {len(allc)} 个）")
                    state.add("sys", "直接输入 / 后按 Tab 可看全部候选")
                else:
                    state.add("sys", f"匹配 {prefix!r} 的命令（{len(hits)} 个）：")
                    for c in hits:
                        state.add("sys", f"  {c:<16} {_desc(c)}")
            except Exception as e:
                state.add_lines("sys", HELP_LINES)
                state.add("sys", f"[命令清单加载失败：{e}]")
        else:
            state.add_lines("sys", HELP_LINES)
        return True
    if op == "/clear":
        state.blocks = []
        state.add("sys", "[已清空]")
        return True
    if op == "/status":
        state.add("sys", "后端状态（实时）")
        for k, v in state.info.items():
            state.add("sys", f"  {k:8s}: {v}")
        return True
    if op == "/tasks":
        state.tasks, state.tasks_summary = agent_link.fetch_tasks(client)
        state.add("sys", f"[已刷新任务面板] {state.tasks_summary or '(空)'}")
        return True
    # [2026-10-04 补] 未命中本地命令时，转交主处理器。
    # 原先这里直接回「未知命令」，导致 wui 里 70 个命令只有 7 个能用。
    # 转交方式：重定向 stdout 再灌进 state 的 sys 块 —— 因为 commands.handle
    # 和 slash_commands._slash 都是直接 print 的 CLI 实现，用重定向复用，
    # 避免把同一套命令再实现一遍。
    # 判定「有没有被认领」靠检测输出里有没有「未知命令」字样：handle() 对
    # 未知命令不抛异常，只打印提示，所以 try/except 判不出来。
    import io as _io
    import contextlib as _ctx

    class _AppShim:
        """commands.handle 只用到 make_system_prompt()，给个最小实现。"""

        @staticmethod
        def make_system_prompt():
            return ""

    out = ""
    handled = False

    buf = _io.StringIO()
    try:
        # [2026-10-29 修·同名遮蔽] 原为 `from .. import commands`，但
        # `cli/commands/` 元数据包会遮蔽 `cli/commands.py` 实现模块，导致
        # `_cmd.handle` 抛 AttributeError 并被吞成「未知命令」。实现已改名
        # 为 `cli/cmd_impl.py`。
        from .. import cmd_impl as _cmd
        with _ctx.redirect_stdout(buf):
            _cmd.handle(text, [], _AppShim)
        out = buf.getvalue()
        handled = "未知命令" not in out
    except SystemExit:
        raise
    except Exception:
        handled = False

    if not handled:
        buf2 = _io.StringIO()
        try:
            from .. import slash_commands as _sc
            with _ctx.redirect_stdout(buf2):
                # [0.28 fix] 原来传 None，而 _slash 里有 status["session"] = ...
                # （/new、/switch、/ws），于是这几条命令抛 TypeError，被下面的
                # except 静默吞成「未知命令」。传空 dict 即可接受写入。
                _sc._slash(client, text, {})
            out = buf2.getvalue()
            handled = True
        except SystemExit:
            raise
        except Exception as _e:
            _qnote(_e, "cli/wui/entry.py:196")

    out = (out or "").strip()
    if out:
        for ln in out.splitlines():
            state.add("sys", ln)
    if not handled:
        state.add("sys", f"未知命令 {op}（/help 查看完整列表）")
    return True


def start_turn(state, client, text, ev_q):
    r = client.chat(text)
    if not isinstance(r, dict) or not r.get("turn_id"):
        state.add("error", f"发送失败：{str(r)[:200]}")
        return
    state.turn_id = r["turn_id"]
    state.running = True
    state.turn_started = time.time()
    state.usage = ""

    def worker(turn_id):
        try:
            from ...client.api import stream_of as _stream_of
            for ev, data in _stream_of(client)(turn_id, timeout=1800):
                ev_q.put((ev, data))
        except Exception as e:
            ev_q.put(("error", {"error": str(e)}))
        finally:
            ev_q.put(("__done__", None))

    threading.Thread(target=worker, args=(state.turn_id,), daemon=True).start()
    state.add("user", text)


def apply_event(state, ev, data):
    d = data if isinstance(data, dict) else {}
    if ev == "content":
        delta = d.get("text") or d.get("delta") or ""
        if delta:
            if state.blocks and state.blocks[-1][0] == "assistant":
                state.blocks[-1] = ("assistant", state.blocks[-1][1] + delta)
            else:
                state.add("assistant", delta)
    elif ev == "reasoning":
        # 思考增量聚合为 think 块（与 repl.py 的思考框同语义）
        delta = d.get("text") or d.get("delta") or ""
        if delta:
            if state.blocks and state.blocks[-1][0] == "think":
                state.blocks[-1] = ("think", state.blocks[-1][1] + delta)
            else:
                state.add("think", delta)
    elif ev == "thinking":
        state.add("think", d.get("text") or "正在请求模型")
    elif ev == "thinking_done":
        state.add("think", d.get("text") or "思考完成")
    elif ev == "tool_call":
        state.add("tool", f"$ {d.get('name') or d.get('tool') or 'tool'} "
                          f"{str(d.get('args') or '')[:160]}")
    elif ev == "tool_result":
        out = d.get("output") or d.get("result") or ""
        state.add("tool", f"  -> {str(out)[:400]}")
    elif ev == "note":
        state.add("note", d.get("text") or "")
    elif ev == "usage":
        u = d.get("u") or d
        tin = u.get("prompt_tokens") or u.get("input_tokens") or 0
        tout = u.get("completion_tokens") or u.get("output_tokens") or 0
        if tin or tout:
            state.usage = f"tok {tin}+{tout}"
    elif ev == "error":
        state.add("error", d.get("error") or "发生错误")
    # ── [2026-10-05 补 · P0-2] 后端会发但此前本入口**静默丢弃**的事件 ──
    # 实测后端共发 17 种事件，本入口原只处理 11 种。下面这 6 种此前完全
    # 不显示，最要紧的是 warning（上下文/重连告警）与 budget（超预算提醒）：
    # 用户既看不到告警，也不知道花了多少钱。
    elif ev == "proactive":
        # [2026-11-03 主动渠道] 过闸门的主动提醒
        state.add("note", "⚡ " + str(d.get("title") or "主动提醒") + "："
                  + str(d.get("content") or "")[:300])
    elif ev == "warning":
        txt = (d.get("text") or d.get("message") or d.get("warning")
               or "警告")
        state.add("error", f"⚠ {txt}")
    elif ev == "budget":
        state.add("note", "💰 预算：" + str(
            d.get("text") or d.get("message") or d))
    elif ev == "queue":
        state.add("note", "⏳ " + str(d.get("message") or "服务繁忙，已排队"))
    elif ev == "compact":
        state.add("note", "· " + str(
            d.get("text") or d.get("summary") or "上下文已压缩"))
    elif ev == "hotload":
        state.add("note", "· 热加载：" + str(d.get("text") or ""))
    elif ev == "steer":
        state.add("user", "↳ 已插话：" + str(d.get("text") or ""))
    elif ev == "step":
        n = d.get("n") or d.get("index")
        if n:
            state.add("note", f"· 第 {n} 步")
    elif ev == "tools_planned":
        items = d.get("tools") or d.get("names") or []
        names = [str(t.get("name") if isinstance(t, dict) else t)
                 for t in items]
        if names:
            state.add("note", "· 计划使用：" + ", ".join(names))
    elif ev == "end":
        status = (d or {}).get("status") or "ok"
        secs = int(time.time() - state.turn_started) if state.turn_started else 0
        state.add("sys", f"[回合结束 status={status} 用时 {secs}s]"
                         + (f" {state.usage}" if state.usage else ""))


# ── 画面组装 ─────────────────────────────────────────────

def _render_blocks(state, width, height):
    """把块渲染成 main 区的行（尾部对齐滚动）。style 行会带 ANSI。"""
    out = []
    for kind, text in state.blocks:
        if kind == "user":
            first = True
            for ln in _wrap(text, width - 3):
                out.append(f"{_C.BOLD}{_C.MAGENTA}{'你 > ' if first else '    '}{_C.RESET}{ln}")
                first = False
        elif kind == "assistant":
            out += _wrap(text, width - 1)
        elif kind == "think":
            for ln in _wrap(text, width - 4):
                out.append(f"{_C.GREY}  · {ln}{_C.RESET}")
        elif kind == "tool":
            for i, ln in enumerate(_wrap(text, width - 3)):
                out.append(f"{_C.GREY}{'  $ ' if i == 0 else '    '}{ln}{_C.RESET}")
        elif kind == "note":
            for ln in _wrap(text, width - 4):
                out.append(f"{_C.GREY}  [note] {ln}{_C.RESET}")
        elif kind == "error":
            for ln in _wrap(text, width - 4):
                out.append(f"{_C.RED}  [!!] {ln}{_C.RESET}")
        else:  # sys
            for ln in _wrap(text, width - 1):
                out.append(f"{_C.GREY}{ln}{_C.RESET}")
    return out[-max(1, height):] if height else []


def build_panels(state, cap, layout: Layout, edge: str) -> dict:
    un = bool(cap.unicode_wide)
    z = layout.zones()
    # [2026-10-02] 原来解包了 bd/mg/red 三个变量全未使用，去掉。
    cy, dm, grn = _C.CYAN, _C.DIM, _C.GREEN
    rst = _C.RESET if edge else ""

    def _c(s, code):
        return f"{code}{s}{rst}" if code else str(s)

    info = state.info
    main_w = z["main"][3]
    body_h = z["main"][2]

    main_lines = _render_blocks(state, main_w, body_h)
    panels = {"main": main_lines}

    # 右栏 Plan = 后端实时状态；Todos/Tasks = /v1/tasks 真实任务
    panels["plan"] = box("Plan", [
        _c("模型", cy) + f"  {info['model']}",
        _c("会话", cy) + f"  {info['session']}",
        _c("工具", cy) + f"  {info['tools']} 个可用",
        _c("空间", cy) + f"  {info['ws']}",
    ], z["plan"][3], z["plan"][2], un, edge=edge) if z.get("plan") else []

    t_lines = [agent_link.task_line(t) for t in state.tasks] or ["（无任务）"]
    panels["todos"] = box("Todos", t_lines, z["todos"][3], z["todos"][2], un,
                          edge=edge) if z.get("todos") else []

    task_summary = state.tasks_summary or f"{len(state.tasks)} 项"
    panels["tasks"] = box("Tasks", [
        _c("清单汇总", cy) + f" {truncate(task_summary, 30)}",
        _c("turn", dm) + f" {state.turn_id or '-'} "
        + (_c("(运行中)", grn) if state.running else _c("(idle)", dm)),
    ], z["tasks"][3], z["tasks"][2], un, edge=edge) if z.get("tasks") else []

    # Composer：顶边双信息（对齐 repl.py 的 _ibox_topline：
    # ╭─ 你·会话 ─── 模型 · 余额 · 模式 ──╮），框内一行输入缓冲 + spinner
    iz = z["input"]
    ih, iw = iz[2], iz[3]
    spinner = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"[state.spinner % 10] if state.running else " "
    # [2026-10-05] 光标可视化：wui 是整帧重绘、不用终端光标，所以把光标
    # 作为一个字符插进缓冲，用户才能看出"现在插在哪"（左右键的效果）。
    # **顺序很重要**：先对纯文本 truncate，再插反显标记 —— 反过来的话
    # truncate() 会按显示宽度切字符串，把 \x1b[7m 从中间切断。
    _inp = state.inp
    _cur = max(0, min(getattr(state, "cur", len(_inp)), len(_inp)))
    _plain = truncate(_inp, max(1, iw - 7))
    if _cur >= len(_plain):
        # 光标在可见区末尾（或更后）：末尾放块状光标
        body = _plain + ("\x1b[7m \x1b[0m" if not state.running else "_")
    else:
        body = (_plain[:_cur] + "\x1b[7m" + _plain[_cur] + "\x1b[0m"
                + _plain[_cur + 1:])
    hist_hint = f"  [{state.hist_idx + 1}/{len(state.hist)}]" if state.hist_idx is not None else ""
    info_right = f"{spinner} {state.usage}" if state.running else f"{info['model']} · 余额 --"
    # body 里已含反显光标标记（ANSI），不能再 truncate —— 那会切断转义序列。
    # 宽度控制已在上面用 truncate(_inp, iw-7) 对纯文本做过了。
    panels["input"] = box(f"你·{info['session']}",
                          [body + hist_hint],
                          iw, ih, un, edge=edge, right=truncate(info_right, 40))

    # 状态栏
    left = _c(f" agent · {info['model']} · {info['session']} "
              f"{'· ' + state.usage if state.usage else ''} ", dm)
    right = _c(f"{'运行中' if state.running else '就绪'}  "
               f"{cap.size[0]}x{cap.size[1]}  colors={cap.colors}b  ", dm)
    gap = layout.cols - disp_width(left) - disp_width(right)
    panels["status"] = [left + (" " * gap) + right if gap >= 1 else pad(left, layout.cols)]
    return panels


def build_demo_panels(cap, layout: Layout, edge: str = "") -> dict:
    """demo 静态画面（能力摘要 + 四区空框），供 --demo 模式与回归测试。"""
    un = bool(cap.unicode_wide)
    z = layout.zones()
    main_w = z["main"][3]
    cy = _C.CYAN if edge else ""
    dm = _C.DIM if edge else ""
    bd = _C.BOLD if edge else ""
    mg = _C.MAGENTA if edge else ""
    rst = _C.RESET if edge else ""

    def _c(s, code):
        return f"{code}{s}{rst}" if code else str(s)

    main_w_hline = min(main_w, 72)
    main_lines = [
        _c("XLLY", bd + mg) + _c(" wui 全屏工作台 · 骨架演示", dm),
        _c(hline(main_w_hline, un), dm),
        _c("模型", cy) + "  GPT-4o mini（占位）   " + _c("会话", cy) + "  demo",
        "",
        "本区将滚动显示 agent 的流式输出（第 3 步接入）。",
        "现在只验证：分区坐标、DECSTBM 滚动区、Unicode 宽度对齐。",
        "",
        _c("能力摘要", cy),
        _c(hline(min(main_w, 40), un), dm),
    ]
    main_lines += [f"  {ln}" for ln in cap.detail_lines()]
    main_lines += ["", _c("探测过程", cy), _c(hline(min(main_w, 40), un), dm)]
    main_lines += [f"  · {n}" for n in (cap.notes or ["（无）"])]

    panels = {"main": main_lines}

    for name, title, items in (
        ("plan", "Plan", ["wui 骨架（静态）", "· 计划流第 3 步接入"]),
        ("todos", "Todos", ["Todo  " + _c("[x]", _C.GREEN) + " 分区与探测",
                            "      [ ] 接输入",
                            "      [ ] 接 agent 输出"]),
        ("tasks", "Tasks", [_c("turn -", dm) + "   no active tasks",
                            "· 任务队列第 3 步接入"]),
    ):
        zz = z.get(name)
        if not zz:
            panels[name] = []
            continue
        r, c, h, w = zz
        panels[name] = box(title, items, w, h, un, edge=edge)

    iz = z["input"]
    ih, iw = iz[2], iz[3]
    hint = f"{_c('> Write a task or use /', dm)}    {_c('（演示模式）', dm)}"
    panels["input"] = box("你·demo", [hint], iw, ih, un, edge=edge,
                          right="GPT-4o mini · 余额 --")

    left = _c(" agent · GPT-4o mini · 余额 -- · 会话 demo ", dm)
    right = _c(f"decstbm={cap.decstbm}  {cap.size[0]}x{cap.size[1]}  colors={cap.colors}b  ", dm)
    gap = layout.cols - disp_width(left) - disp_width(right)
    panels["status"] = [left + (" " * gap) + right if gap >= 1 else pad(left, layout.cols)]
    return panels


def run_real() -> int:
    cap, state, ev_q, client = _wui_boot()
    screen, layout, rnd, input_win = _wui_setup(cap)
    raw_state = None
    last_tasks = time.time()
    try:
        if cap.strategy == "C":
            # [2026-10-02 fix] 原来直接 return 1 —— 用户在 Windows CMD
            # （TERM 为空，探测判 strategy=C）点「基础模式」时界面一片空白就退了。
            # 现在回退到基础命令行模式（repl），与 Termux 跑的是同一套。
            return _wui_fallback_repl(state)
        screen.enter()
        screen.clear_screen()
        # Windows 原生逐键输入
        if os.name == "nt" and sys.stdin.isatty():
            from . import input_win as _iw
            raw_state = _iw.open_raw()

        while True:
            now = time.time()
            # 1) 键盘
            if input_win is not None:
                _wui_poll_keys(state, client, input_win, ev_q)

            # 2) 事件流
            _wui_drain_events(state, ev_q)

            # 3) 周期刷新 + 4) resize + 5) 出帧
            last_tasks = _wui_frame(state, cap, layout, rnd, screen, client,
                                    last_tasks, now)
    except SystemExit as e:
        return int(e.code) if isinstance(e.code, int) else 0
    except KeyboardInterrupt:
        return 130
    finally:
        if raw_state:
            try:
                from . import input_win as _iw
                _iw.close_raw(raw_state)
            except Exception as _e:
                _qnote(_e, "cli/wui/entry.py:674")
        rnd.cleanup()
        screen.cleanup()
        screen.restore_signals()
    return 0


def _wui_boot():
    """能力探测 + AppState/事件队列 + 后端连接（连不上不致命，记一条 error）。"""
    cap = probe_capabilities()
    print(cap.summary_line())
    for n in cap.notes:
        print(f"  (probe) {n}")

    state = AppState()
    ev_q = queue.Queue()
    client = None
    try:
        client = agent_link.ensure_backend(log=lambda m: state.add("sys", m))
    except Exception as e:
        state.add("error", str(e))

    if client is not None:
        state.info = agent_link.fetch_status(client)
        state.tasks, state.tasks_summary = agent_link.fetch_tasks(client)
        state.add("sys", "wui 就绪：输入消息发给 agent，/help 查看本地命令。")
    return cap, state, ev_q, client


def _wui_setup(cap):
    """屏幕/布局/渲染器 + 键盘轮询后端（绝对导入会 ImportError，必须包内导入）。"""
    screen = Screen(cap)
    screen.setup_signals()
    layout = Layout(*cap.size)
    rnd = Renderer(cap, layout)
    try:
        # [bugfix] 曾误写成 `import input_win`（绝对导入），在包内必 ImportError
        # 且被吞掉 -> 键盘轮询整个失效（表现：任何按键都没反应）
        from . import input_win
    except Exception:
        input_win = None
    return screen, layout, rnd, input_win


def _wui_fallback_repl(state) -> int:
    """strategy=C：回退基础命令行；失败则打印已收集块并返回 1。"""
    print("[wui] 终端能力不足（TERM 为空或 dumb），已回退到基础命令行模式。")
    print("     想要全屏 wui：请用 Windows Terminal，并设 XLLY_UI=wui")
    try:
        from ..repl import main as _repl_main
        return int(_repl_main() or 0)
    except Exception as _e:
        state.add("error", "终端能力不足，且回退 repl 失败：%s" % _e)
        for ln in state.blocks:
            print(ln[1])
        return 1


def _wui_poll_keys(state, client, input_win, ev_q) -> None:
    """把本轮所有待处理按键全部消费掉（直到 poll_key 返回 None）。"""
    while True:
        key = input_win.poll_key()
        if key is None:
            break
        _wui_handle_key(state, client, key, ev_q)


def _wui_handle_key(state, client, key, ev_q) -> None:
    """单键分发：编辑/补全/历史/提交/中断（SystemExit 继续上抛）。"""
    kind, val = key
    if kind == "char":
        state.inp, state.cur, _ = _LE.edit(
            state.inp, state.cur, "char", val)
    elif kind == "backspace":
        state.inp, state.cur, _ = _LE.edit(
            state.inp, state.cur, "backspace")
    # ── [2026-10-05 新增] 行内编辑（左右/Home/End/Delete/Ctrl+U·K）──
    # 之前只处理 char/backspace，方向键被静默忽略：输入时不能回到中间改字。
    elif kind in ("left", "right", "home", "end", "delete"):
        state.inp, state.cur, _ = _LE.edit(
            state.inp, state.cur, kind)
    elif kind == "ctrl_a":
        state.inp, state.cur, _ = _LE.edit(
            state.inp, state.cur, "home")
    elif kind == "ctrl_e":
        state.inp, state.cur, _ = _LE.edit(
            state.inp, state.cur, "end")
    elif kind == "ctrl_u":
        state.inp, state.cur, _ = _LE.edit(
            state.inp, state.cur, "ctrl_u")
    elif kind == "ctrl_k":
        state.inp, state.cur, _ = _LE.edit(
            state.inp, state.cur, "ctrl_k")
    # ── [2026-10-05 新增] Tab 补全 ──
    # 之前 Tab 被当成普通字符插入 \t，用户根本没法补全 64 个斜杠命令。
    elif kind == "tab":
        try:
            from .. import completion as _CP
            if state.inp.startswith("/"):
                cands, _st, _en = _CP.complete(
                    state.inp, state.cur)
                if len(cands) == 1:
                    state.inp, state.cur = _CP.apply(
                        state.inp, cands, _st, _en, 0)
                elif len(cands) > 1:
                    new_inp, new_cur, ch = _CP.expand_common(
                        state.inp, cands, _st, _en)
                    if ch:
                        state.inp, state.cur = new_inp, new_cur
                    else:
                        state.add_lines(
                            "sys",
                            ["  " + r for r in
                             _CP.format_candidates(cands)])
        except Exception as _e:
            _qnote(_e, "cli/wui/entry.py:578")
    elif kind == "up":
        if state.hist and state.hist_idx is None:
            state.hist_idx = len(state.hist) - 1
        elif state.hist_idx is not None and state.hist_idx > 0:
            state.hist_idx -= 1
        if state.hist_idx is not None:
            state.inp = state.hist[state.hist_idx]
            state.cur = len(state.inp)     # 历史项光标置尾
    elif kind == "down":
        if state.hist_idx is not None:
            state.hist_idx += 1
            if state.hist_idx >= len(state.hist):
                state.hist_idx = None
                state.inp = ""
            else:
                state.inp = state.hist[state.hist_idx]
        state.cur = len(state.inp)
    elif kind == "enter":
        text = state.inp.strip()
        state.inp = ""
        state.cur = 0
        if not text:
            return
        state.hist.append(text)
        state.hist_idx = None
        # [0.28] 裸命令与斜杠命令统一判定（共享命令层）
        try:
            from ..slash_commands import is_command_line as _icl
        except Exception:                   # noqa: BLE001
            _icl = lambda _t: str(_t or "").startswith("/")  # noqa: E731
        if _icl(text):
            try:
                local_command(state, text, client)
            except SystemExit:
                raise
        elif state.running and client is not None:
            try:
                client.steer(state.turn_id, text)
                state.add("user", text + "  (steer)")
            except Exception as e:
                state.add("error", f"steer 失败: {e}")
        elif client is not None:
            start_turn(state, client, text, ev_q)
    elif kind == "ctrl_c":
        if state.running and client is not None:
            try:
                client.interrupt(state.turn_id)
                state.add("sys", "[已请求中断当前回合]")
            except Exception as e:
                state.add("error", f"中断失败: {e}")
        else:
            raise SystemExit(0)


def _wui_drain_events(state, ev_q) -> None:
    """把事件队列里已到的事件全部应用（`__done__` 复位 running/turn_id）。"""
    try:
        while True:
            ev, data = ev_q.get_nowait()
            if ev == "__done__":
                state.running = False
                state.turn_id = None
            else:
                apply_event(state, ev, data)
    except queue.Empty:
        pass


def _wui_frame(state, cap, layout, rnd, screen, client, last_tasks, now) -> float:
    """周期刷新任务/状态 + resize + 出帧；返回新的 last_tasks。"""
    if client is not None and now - last_tasks > TASKS_EVERY:
        last_tasks = now
        state.tasks, state.tasks_summary = agent_link.fetch_tasks(client)
        state.info = agent_link.fetch_status(client)
    if state.running:
        state.spinner += 1
    size = screen.get_size()
    if size != cap.size:
        cap.size = size
        layout.resize(*size)
        rnd.set_layout(layout)
        screen.clear_screen()
    rnd.render(build_panels(state, cap, layout, rnd.edge))
    time.sleep(TICK)
    return last_tasks


def run_demo() -> int:
    """骨架演示：静态画面 3s 自动退出（能力探测/回归测试用）。"""
    from .renderer import disp_width
    cap = probe_capabilities()
    print(cap.summary_line())
    for n in cap.notes:
        print(f"  (probe) {n}")
    screen = Screen(cap)
    screen.setup_signals()
    layout = Layout(*cap.size)
    rnd = Renderer(cap, layout)
    try:
        if cap.strategy != "C":
            screen.enter()
            screen.clear_screen()
        rnd.render(build_demo_panels(cap, layout, edge=rnd.edge), force=True)
        time.sleep(3.0)
    except SystemExit as e:
        return int(e.code) if isinstance(e.code, int) else 0
    finally:
        rnd.cleanup()
        screen.cleanup()
        screen.restore_signals()
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--demo" in argv:
        return run_demo()
    if sys.stdout.isatty() and sys.stdin.isatty():
        return run_real()
    # 管道环境（被重定向 / 无终端）：退回一次性摘要输出
    cap = probe_capabilities()
    print(cap.summary_line())
    print("[wui] 当前无交互终端（stdin/stdout 非 tty）。"
          "请在真实终端运行，或通过浏览器 /workspace 使用（走同一 TUI 的远程通道）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
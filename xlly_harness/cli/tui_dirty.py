# -*- coding: utf-8 -*-
"""[R136.92 / T654–T658] TUI 帧调度与脏区重绘。

为什么需要这一层
----------------
`tui_frame.render_frame` 每帧产出整屏 `list[str]`，主循环把它整屏写终端。
消息一多，帧变长、行变宽，**每帧都要重写全部行列**，即使只有一行状态栏
变了。用户侧的体感是「越用越卡」，而实际变化量往往只有几十字节。

本模块不改任何既有渲染器（`tui_frame` / `tui_render` / `tui_loop` /
`live_render` 全部只读），只在其输出**之后**加一层调度：

::

    render_frame() ──list[str]──▶ FrameScheduler.request()
                                        │  (合并窗口内多次请求只出一次帧)
                                        ▼
                                   FrameBuffer（上一帧逐行内容 + SGR 状态）
                                        │  逐行比对
                                        ▼
                                   FramePlan（(行号, 光标列, 内容) 指令序列）
                                        │
                                        ▼
                                   终端 / VirtualScreen

四个不变量（每条都有对应测试，不是口头承诺）
--------------------------------------------
I1 **自闭合**：每条绘制指令结束时终端 SGR 必回默认；跨行不会「颜色泄漏」。
I2 **等价**：把局部重绘指令喂给终端模型拼出的整屏，与同帧全量重绘的
   整屏**逐字节相同**（`VirtualScreen.snapshot_bytes()` 比对）。
I3 **最小**：一行只改 1 个字符时，只输出 1 条短指令；整行未变则 0 字节。
I4 **兜底**：首次渲染 / 尺寸变化 / 滚动 / 清屏四种情况强制全量重绘，
   且 `FramePlan.reason` 如实标明是哪一种。

坐标与宽度口径
--------------
- 指令元组是 ``(行号, 光标列, 内容)``，行号与列号都是 **1 基**（与
  ``ESC [ row ; col H`` 一致），调用方不必再换算。
- 显示宽度一律走 `cli.widths`（本项目宽度单一事实源）：CJK 算 2 列，
  转义序列算 0 列。前后缀裁剪按 **token** 切，绝不把转义序列拦腰截断。

零第三方依赖：只用标准库 + 同包 `widths`。
"""
from __future__ import annotations

import time

from .widths import cw, seq_end, tokens

#: 全重置序列。自闭合指令统一以它收尾。
RESET = "\x1b[0m"

#: 全量重绘触发原因（`FramePlan.reason` 的取值）。
REASON_FIRST = "first"      # 首次渲染：终端上还没有任何本帧内容
REASON_RESIZE = "resize"    # 尺寸变化：行列数变了，旧行位置不再可信
REASON_SCROLL = "scroll"    # 滚动：整屏内容整体位移，逐行 diff 全是脏行
REASON_CLEAR = "clear"      # 清屏：终端内容被外部清空，必须重建
REASON_DIRTY = "dirty"      # 正常脏区增量重绘

#: 四种必须全量的原因（顺序即优先级：清屏 > 滚动 > 尺寸 > 首次）。
FULL_REASONS = (REASON_CLEAR, REASON_SCROLL, REASON_RESIZE, REASON_FIRST)

#: 合并窗口默认值：约一帧 60fps。可注入，测试用假时钟。
DEFAULT_MERGE_WINDOW = 0.016

#: SGR 参数里「等价于全重置」的写法（``ESC[m`` / ``ESC[0m`` / ``ESC[00m``）。
_RESET_PARAMS = ("", "0", "00")


# ═══════════════════════════════════════════════════════
# 一、SGR 状态模型
# ═══════════════════════════════════════════════════════
# 状态表示成「自上次全重置以来依次生效的 SGR 序列元组」。之所以不解析成
# 前景/背景/粗体三件套：本项目帧里的 SGR 形态很多（16/256/truecolor、
# 反显、下划线、OSC8 链接），解析后再拼回去反而可能不等价。原样保留
# 序列、按顺序重放，是**可逐字节验证**的最小模型。


def _is_reset_seq(seq):
    """这条序列是否等价于「全部属性回默认」。"""
    if not (seq.startswith("\x1b[") and seq.endswith("m")):
        return False
    params = seq[2:-1].strip()
    if not params:
        return True
    return all(p.strip() in _RESET_PARAMS for p in params.split(";"))


def pen_after(pen, seq):
    """把一条 SGR 序列作用到当前笔状态上，返回新状态（元组不可变）。"""
    return () if _is_reset_seq(seq) else pen + (seq,)


def pen_text(pen):
    """笔状态 → 可直接下发的 SGR 前缀（空状态即空串）。"""
    return "".join(pen)


def pen_at(toks, upto, pen_start=()):
    """``toks`` 前 ``upto`` 个 token 作用完之后的笔状态。"""
    pen = pen_start
    for is_esc, tok in toks[:upto]:
        if is_esc:
            pen = pen_after(pen, tok)
    return pen


def _tok_width(is_esc, tok):
    """单个 token 的显示宽度（转义序列 0 列，字符走 widths）。"""
    return 0 if is_esc else cw(tok)


def text_width(text):
    """一行（含 SGR）的显示宽度。"""
    return sum(_tok_width(e, t) for e, t in tokens(str(text or "")))


# ═══════════════════════════════════════════════════════
# 二、帧缓冲：上一帧逐行内容 + SGR 状态
# ═══════════════════════════════════════════════════════


class LineState:
    """一行在上/下文中的 SGR 状态快照。

    ``pen_start`` 是**进入本行时**终端仍生效的属性（上一行没有收尾时会带进来），
    ``pen_end`` 是本行书写完毕后的属性。两者都保留，才能正确复现「上一行
    开了颜色但没关」这种帧；正常帧两者都是空元组。
    """

    __slots__ = ("text", "pen_start", "pen_end")

    def __init__(self, text="", pen_start=(), pen_end=()):
        self.text = str(text)
        self.pen_start = tuple(pen_start)
        self.pen_end = tuple(pen_end)

    def __repr__(self):                                    # pragma: no cover
        return "LineState(%r, start=%d, end=%d)" % (
            self.text, len(self.pen_start), len(self.pen_end))


def line_states(lines):
    """把整帧行列表转成 `LineState` 列表（行间笔状态串联）。"""
    pen = ()
    out = []
    for raw in lines or ():
        text = str(raw)
        start = pen
        for is_esc, tok in tokens(text):
            if is_esc:
                pen = pen_after(pen, tok)
        out.append(LineState(text, start, pen))
    return out


def pad_line(line, cols):
    """按显示宽度补空格到 ``cols`` 列；``cols<=0`` 表示不补。

    补空格是必要的：旧行比新行长而尾部无差异时，只有把新行补到同一宽度，
    前缀/后缀裁剪后才能得到「把多余字符擦成空格」的指令，否则屏幕会残留
    旧字符。
    """
    if cols is None or int(cols) <= 0:
        return str(line or "")
    text = str(line or "")
    gap = int(cols) - text_width(text)
    return text + " " * gap if gap > 0 else text


class FrameBuffer:
    """上一帧的逐行内容与 SGR 状态；脏区比对的基准。"""

    __slots__ = ("cols", "rows", "lines", "states", "generation")

    def __init__(self, cols=0, rows=0):
        self.cols = int(cols)
        self.rows = int(rows)
        self.lines = []
        self.states = []
        self.generation = 0

    def size(self):
        return (self.cols, self.rows)

    def load(self, lines, cols=None, rows=None):
        """记录一帧（补齐到 ``cols`` 后入库），并自增代次。"""
        if cols is not None:
            self.cols = int(cols)
        if rows is not None:
            self.rows = int(rows)
        self.lines = [pad_line(x, self.cols) for x in (lines or ())]
        self.states = line_states(self.lines)
        self.generation += 1
        return self

    def clear(self):
        """丢掉基准：下一次出帧必然是首次全量。"""
        self.lines = []
        self.states = []
        self.generation += 1

    def pens(self):
        """逐行 ``(pen_start, pen_end)``，供诊断与测试断言。"""
        return [(s.pen_start, s.pen_end) for s in self.states]


# ═══════════════════════════════════════════════════════
# 三、脏行比对与最小重绘指令
# ═══════════════════════════════════════════════════════


def diff_rows(old, new):
    """逐行比对，返回脏行下标（0 基）升序列表；行数不同时多出的行也算脏。"""
    a = list(old or ())
    b = list(new or ())
    out = []
    for i in range(max(len(a), len(b))):
        left = a[i] if i < len(a) else None
        right = b[i] if i < len(b) else None
        if left != right:
            out.append(i)
    return out


def _common_span(old_toks, new_toks):
    """返回 ``(前缀 token 数, 后缀 token 数)``；前后缀不重叠。"""
    limit = min(len(old_toks), len(new_toks))
    pre = 0
    while pre < limit and old_toks[pre] == new_toks[pre]:
        pre += 1
    suf = 0
    while suf < limit - pre and old_toks[-1 - suf] == new_toks[-1 - suf]:
        suf += 1
    return pre, suf


def build_row_commands(old_line, new_line, row, cols=0, pen_start=()):
    """单行最小重绘指令；返回 ``[(row, col, text)]``（可能为空）。

    裁剪到「相同前缀之后、相同后缀之前」的中间段。两个必须处理正确性的
    边界：

    1. **笔状态在裁剪点不同**：例如只把 ``ESC[31m`` 改成 ``ESC[32m``，
       文字一个没变。此时若保留后缀，后缀那些字符在屏幕上仍是旧颜色 ——
       与全量重绘不等价。因此比较「中间段结束时的笔状态」，不一致就
       放弃后缀裁剪，整段重画。
    2. **中间段没有可见字符**：说明差异全在 SGR 上，必须把后缀一并纳入，
       否则颜色改动落不到任何单元格上（同上一条的判定会覆盖此情形）。
    """
    old = pad_line(old_line, cols)
    new = pad_line(new_line, cols)
    if old == new:
        return []
    old_toks = tokens(old)
    new_toks = tokens(new)
    pre, suf = _common_span(old_toks, new_toks)
    mid_end_new = pen_at(new_toks, len(new_toks) - suf, pen_start)
    mid_end_old = pen_at(old_toks, len(old_toks) - suf, pen_start)
    if mid_end_new != mid_end_old:
        suf = 0
    mid = new_toks[pre:len(new_toks) - suf]
    if not mid:
        return []
    col = 1 + sum(_tok_width(e, t) for e, t in new_toks[:pre])
    carry = pen_at(new_toks, pre, pen_start)
    body = "".join(tok for _is_esc, tok in mid)
    has_sgr = bool(carry) or any(is_esc for is_esc, _t in mid)
    text = pen_text(carry) + body + (RESET if has_sgr else "")
    return [(int(row), int(col), text)]


def full_commands(lines, cols=0):
    """整帧全量重绘指令（每行一条，行首带该行进入时的笔状态）。"""
    states = line_states([pad_line(x, cols) for x in (lines or ())])
    out = []
    for i, st in enumerate(states):
        text = pen_text(st.pen_start) + st.text
        if st.pen_end:
            text += RESET
        out.append((i + 1, 1, text))
    return out


def erase_commands(start_row, count, cols):
    """擦除 ``[start_row, start_row+count)`` 这些行（0 基行号）的旧内容。"""
    blank = " " * max(0, int(cols))
    return [(int(start_row) + k + 1, 1, blank) for k in range(int(count))]


# ═══════════════════════════════════════════════════════
# 四、帧计划与调度器
# ═══════════════════════════════════════════════════════


class FramePlan:
    """一次出帧的完整指令集：去哪几行、从第几列、写什么。"""

    __slots__ = ("commands", "full", "reason", "rows", "cols")

    def __init__(self, commands, full, reason, rows=0, cols=0):
        self.commands = list(commands)
        self.full = bool(full)
        self.reason = reason
        self.rows = int(rows)
        self.cols = int(cols)

    def __len__(self):
        return len(self.commands)

    def rows_drawn(self):
        return len(self.commands)

    def content_bytes(self):
        """纯内容字节数（不含光标定位序列）。"""
        return sum(len(str(text).encode("utf-8")) for _r, _c, text in self.commands)

    def payload(self):
        """真正写进终端的字节串：``ESC[row;colH`` + 内容。"""
        return "".join("\x1b[%d;%dH%s" % (r, c, t) for r, c, t in self.commands)

    def byte_count(self):
        """含光标定位的总字节数（UTF-8）；四场景对比用的就是这个口径。"""
        return len(self.payload().encode("utf-8"))

    def as_dict(self):
        return {
            "full": self.full,
            "reason": self.reason,
            "rows": self.rows,
            "cols": self.cols,
            "commands": self.rows_drawn(),
            "content_bytes": self.content_bytes(),
            "bytes": self.byte_count(),
        }

    def __repr__(self):                                    # pragma: no cover
        return "FramePlan(full=%s, reason=%s, cmds=%d, bytes=%d)" % (
            self.full, self.reason, len(self.commands), self.byte_count())


class FrameStats:
    """调度器观测计数：用来证明「10 次请求只出 1 帧」这类事实。"""

    __slots__ = ("requests", "frames", "coalesced", "full_frames", "dirty_frames",
                 "bytes_total", "bytes_last", "full_bytes", "dirty_bytes")

    def __init__(self):
        self.requests = 0
        self.frames = 0
        self.coalesced = 0
        self.full_frames = 0
        self.dirty_frames = 0
        self.bytes_total = 0
        self.bytes_last = 0
        self.full_bytes = 0
        self.dirty_bytes = 0

    def as_dict(self):
        return {k: getattr(self, k) for k in self.__slots__}


def _reason_rank(reason):
    """越小优先级越高；未知原因按脏区处理。"""
    try:
        return FULL_REASONS.index(reason)
    except ValueError:
        return len(FULL_REASONS)


def _merge_reason(current, incoming):
    """合并窗口内多个原因取优先级最高者（清屏 > 滚动 > 尺寸 > 首次 > 脏区）。"""
    if incoming is None:
        return current
    if current is None:
        return incoming
    return incoming if _reason_rank(incoming) < _reason_rank(current) else current


class FrameScheduler:
    """帧合并 + 脏区重绘调度器。

    典型用法（主循环每 tick 调用一次）::

        sched = FrameScheduler(cols, rows)
        sched.request(lines)              # 状态一变就请求，可在一轮里请求多次
        plan = sched.poll()               # 合并窗口到期后返回一帧，否则 None
        if plan:
            out.write(plan.payload())

    参数
    ----
    clock
        注入的单调时钟（默认 `time.monotonic`）。测试用假时钟精确控制窗口。
    merge_window
        合并窗口（秒）。同一窗口内的多次 ``request`` 只出一次帧。
    """

    def __init__(self, cols, rows, *, clock=None, merge_window=DEFAULT_MERGE_WINDOW):
        self.cols = int(cols)
        self.rows = int(rows)
        self.merge_window = max(0.0, float(merge_window))
        self._clock = clock or time.monotonic
        self.buffer = FrameBuffer(self.cols, self.rows)
        self.stats = FrameStats()
        self._lines = None
        self._reason = None
        self._pending = False
        self._last_request = None

    # ── 尺寸 ────────────────────────────────────────────
    def resize(self, cols, rows):
        """记录新尺寸；与缓冲尺寸不一致时下一次出帧自动全量。"""
        self.cols = int(cols)
        self.rows = int(rows)
        return self

    def reset(self):
        """强制下一帧全量（例如调用方自己清了屏）。"""
        self.buffer.clear()
        self._reason = _merge_reason(self._reason, REASON_CLEAR)
        return self

    # ── 请求 ────────────────────────────────────────────
    def request(self, lines=None, *, reason=REASON_DIRTY, now=None):
        """请求重绘。同一合并窗口内多次调用只保留**最后一帧**内容。"""
        if lines is not None:
            self._lines = list(lines)
        self._reason = _merge_reason(self._reason, reason)
        self._pending = True
        self._last_request = self._clock() if now is None else now
        self.stats.requests += 1
        return self

    def pending(self):
        return self._pending

    # ── 出帧 ────────────────────────────────────────────
    def poll(self, now=None):
        """合并窗口到期则出帧；否则返回 None（请求被合并）。"""
        if not self._pending:
            return None
        t = self._clock() if now is None else now
        if self._last_request is not None and t - self._last_request < self.merge_window:
            self.stats.coalesced += 1
            return None
        return self.flush(now=t)

    def flush(self, lines=None, *, reason=None, now=None):
        """立即出帧（窗口内也出）；无内容可出时返回 None。"""
        if lines is not None:
            self._lines = list(lines)
        if reason is not None:
            self._reason = _merge_reason(self._reason, reason)
        if self._lines is None:
            return None
        plan = self._make_plan(self._lines, self._reason)
        self.buffer.load(self._lines, self.cols, self.rows)
        self._pending = False
        self._reason = None
        self._last_request = None
        self._record(plan)
        return plan

    # ── 内部 ────────────────────────────────────────────
    def _resolve_reason(self, reason):
        """四种全量兜底的实际判定顺序（与 `FULL_REASONS` 一致）。"""
        if not self.buffer.lines:
            return REASON_FIRST
        if self.buffer.size() != (self.cols, self.rows):
            return REASON_RESIZE
        if reason in (REASON_CLEAR, REASON_SCROLL):
            return reason
        return REASON_DIRTY

    def _make_plan(self, lines, reason):
        resolved = self._resolve_reason(reason)
        new_lines = [pad_line(x, self.cols) for x in lines]
        if resolved != REASON_DIRTY:
            cmds = full_commands(new_lines, self.cols)
            # 全量 = 「让屏幕恰好等于这一帧」：帧行数少于终端行数时，
            # 多出来的行必须擦掉，否则「全量」与「局部」的终态不一致。
            _stale = self.rows - len(new_lines)
            if _stale > 0:
                cmds.extend(erase_commands(len(new_lines), _stale, self.cols))
            return FramePlan(cmds, True, resolved, len(new_lines), self.cols)
        old_lines = self.buffer.lines
        old_states = self.buffer.states
        new_states = line_states(new_lines)
        cmds = []
        for i in diff_rows(old_lines, new_lines):
            if i >= len(new_lines):
                continue
            old_line = old_lines[i] if i < len(old_lines) else ""
            old_pen = old_states[i].pen_start if i < len(old_states) else ()
            new_pen = new_states[i].pen_start if i < len(new_states) else ()
            if old_pen != new_pen:
                # 进入该行时的笔状态变了：行内同形字符的颜色也会跟着变，
                # 逐段裁剪会把「颜色继承」漏掉，整行重画最安全。
                text = pen_text(new_pen) + new_states[i].text
                if new_states[i].pen_end:
                    text += RESET
                cmds.append((i + 1, 1, text))
                continue
            row_cmds = build_row_commands(
                old_line, new_lines[i], i + 1, self.cols, pen_start=new_pen)
            cmds.extend(row_cmds)
        if len(new_lines) < len(old_lines):
            cmds.extend(erase_commands(len(new_lines),
                                       len(old_lines) - len(new_lines), self.cols))
        return FramePlan(cmds, False, resolved, len(new_lines), self.cols)

    def _record(self, plan):
        st = self.stats
        st.frames += 1
        st.bytes_last = plan.byte_count()
        st.bytes_total += st.bytes_last
        if plan.full:
            st.full_frames += 1
            st.full_bytes += st.bytes_last
        else:
            st.dirty_frames += 1
            st.dirty_bytes += st.bytes_last


def _plan_once(old_lines, new_lines, *, cols=0, rows=0, reason=REASON_DIRTY):
    """一次性生成一帧计划（离线工具与测试用，跳过合并窗口）。"""
    sched = FrameScheduler(cols, rows, merge_window=0.0)
    if old_lines is not None:
        sched.buffer.load(old_lines, cols, rows)
    return sched.flush(new_lines, reason=reason)


# ═══════════════════════════════════════════════════════
# 五、虚拟屏幕（正确性比对用）
# ═══════════════════════════════════════════════════════


def cell_view(cells):
    """把复算器的 cell 矩阵统一成 ``(base, pen, tail)`` 三元组序列。

    **cell 结构映射的唯一实现。** 两种复算器对同一语义有两种表示：

    - `VirtualScreen`：2 元 ``[base + tail, pen]``（零宽尾串内联基准格）；
    - `tui_frame_loop.AnsiScreen`：3 元 ``[base, pen, tail]``（尾串独立第三槽）。

    2 元结构在这里拆成 ``base[0]`` + ``base[1:]``：基准格只存一个字符，零宽
    字符都追加在尾部。宽字符续格两侧都是 ``None``，统一输出
    ``(None, pen, "")``。新增第三种结构时只改本函数；快照与文本导出都从这里
    取数，不允许在别处再写一份 ``len(cell)`` 分支。
    """
    for line in cells:
        for cell in line:
            base, pen = cell[0], cell[1]
            if len(cell) > 2:
                yield base, pen, cell[2]
            else:
                yield (base[0] if base else base), pen, (base[1:] if base else "")


def snapshot_bytes(cells):
    """整屏规范化为字节串：行重置 → 状态变化才发 SGR → 字符 + 零宽尾。

    快照编码的唯一实现。`VirtualScreen.snapshot_bytes()` 与
    `tui_frame_loop.AnsiScreen.snapshot_bytes()` 都委托到这里 —— 结构映射
    只有 `cell_view()` 一处，两个模型不允许各写一份解包。
    """
    buf = []
    for line in cells:
        pen = ()
        buf.append(RESET)
        for base, state, tail in cell_view((line,)):
            if state != pen:
                buf.append(RESET)
                buf.extend(state)
                pen = state
            if base:
                buf.append(base)
                if tail:
                    buf.append(tail)
        buf.append(RESET)
    return "".join(buf).encode("utf-8")


class VirtualScreen:
    """极简终端模型：只为证明「局部重绘 ≡ 全量重绘」而存在。

    只实现本项目帧用到的三种能力：光标定位（``ESC[r;cH``）、SGR 状态、
    可打印字符（含宽字符）。OSC/APC/DCS 等零宽序列整体跳过。

    关键点：``pen`` 是**跨指令、跨行持续**的（跟真终端一样）。因此如果
    局部重绘有颜色泄漏，后续没有自带 SGR 的指令就会把颜色涂到别的行上，
    拼接结果与全量重绘立刻不一致 —— 这正是要抓的缺陷。
    """

    __slots__ = ("cols", "rows", "cells", "pen", "row", "col")

    def __init__(self, cols, rows):
        self.cols = int(cols)
        self.rows = int(rows)
        self.reset()

    @staticmethod
    def blank_cell():
        """空白格 ``[字符, 笔状态]``（2 元）。

        结构分叉只此一处：`tui_frame_loop.AnsiScreen` 是 3 元
        ``[字符, 笔状态, 零宽尾串]``。两种表示的唯一映射在 `cell_view()`，
        快照编码在 `snapshot_bytes()`；改结构必须同步 `AnsiScreen` 并跑
        `tests/tui_frame_loop_test.py` 的交叉对拍。
        """
        return [" ", ()]

    def reset(self):
        #: cells[row][col] = [字符(+零宽尾串), 笔状态]；宽字符占两格，续格为 None。
        #: 零宽字符**内联**追加到基准格字符尾部（与 `cli.widths` 的 0 列口径一致）；
        #: 映射唯一实现在 `cell_view()`，本类不另写解包。
        self.cells = [[self.blank_cell() for _ in range(self.cols)]
                      for _ in range(self.rows)]
        self.pen = ()
        self.row = 0
        self.col = 0

    # ── 输入 ────────────────────────────────────────────
    def feed(self, data):
        text = str(data or "")
        i, n = 0, len(text)
        while i < n:
            end = seq_end(text, i)
            if end is not None and end > i:
                self._apply_seq(text[i:end])
                i = end
                continue
            self._write(text[i])
            i += 1
        return self

    def feed_plan(self, plan):
        return self.feed(plan.payload())

    # ── 序列 ────────────────────────────────────────────
    def _apply_seq(self, seq):
        if not (seq.startswith("\x1b[") and len(seq) > 2):
            return
        final = seq[-1]
        if final == "m":
            self.pen = pen_after(self.pen, seq)
            return
        if final not in ("H", "f"):
            return
        parts = seq[2:-1].split(";") if len(seq) > 3 else []
        try:
            row = int(parts[0]) if parts and parts[0] else 1
            col = int(parts[1]) if len(parts) > 1 and parts[1] else 1
        except ValueError:
            return
        self.row = max(0, min(self.rows - 1, row - 1))
        self.col = max(0, min(self.cols - 1, col - 1))

    def _blank(self, col):
        """清掉 ``(row, col)`` 这一格；若它是宽字符续格，连头一起清。"""
        line = self.cells[self.row]
        cell = line[col]
        if cell[0] is None:
            head = col - 1
            while head >= 0 and line[head][0] is None:
                head -= 1
            if head >= 0:
                width = max(1, cw(line[head][0] or " "))
                for j in range(head, min(self.cols, head + width)):
                    line[j] = self.blank_cell()
            return
        width = max(1, cw(cell[0])) if cell[0] else 1
        for j in range(col, min(self.cols, col + width)):
            line[j] = self.blank_cell()

    def _attach(self, ch):
        """零宽字符：附加到光标前一个基准格，**不推进光标**。

        [2026-11-10 R137.1] 原实现按 ``max(1, cw(ch))`` 落成 1 格，与
        `cli.widths` 的「组合字符 0 列」口径冲突：增量指令的列号按显示宽度算，
        模型却把后续字符整体右移一格，正确的字节流会被判成错位。宽度口径全仓
        只有一套，这里跟随 `widths`，不再自带第二套语义。
        """
        if self.row < self.rows and self.col > 0:
            line = self.cells[self.row]
            head = self.col - 1
            while head >= 0 and line[head][0] is None:
                head -= 1
            if head >= 0:
                line[head] = [line[head][0] + ch, line[head][1]]
                return
        # 行首孤立零宽字符没有可挂的基准格。`cli.widths.cw` 对它返回 0，若退回
        # 「按 1 格落位」就等于给宽度口径留下第二个答案（同一字符一处 0 列、
        # 一处 1 列），两个复算器会立刻再分叉。这里不降级，直接报错：真实帧首列
        # 不会以零宽字符起始，出现即说明上游归一化漏了基准字符。
        raise ValueError(
            "leading zero-width char %r has no base cell (row=%d, col=%d)"
            % (ch, self.row, self.col))

    def _write(self, ch):
        width = cw(ch)
        if width <= 0:                  # 零宽：挂在基准格上，不占列
            self._attach(ch)
            return
        if self.row >= self.rows or self.col >= self.cols:
            return
        self._blank(self.col)
        self.cells[self.row][self.col] = [ch, self.pen]
        for k in range(1, width):
            if self.col + k < self.cols:
                self.cells[self.row][self.col + k] = [None, self.pen]
        self.col = min(self.cols, self.col + width)

    # ── 输出 ────────────────────────────────────────────
    def snapshot_bytes(self):
        """整屏规范化字节串（唯一实现：模块级 `snapshot_bytes(cells)`）。"""
        return snapshot_bytes(self.cells)

    def text_rows(self):
        """去属性的纯文本行（诊断用）。"""
        out = []
        for line in self.cells:
            out.append("".join((base or "") + tail
                               for base, _pen, tail in cell_view((line,))))
        return out

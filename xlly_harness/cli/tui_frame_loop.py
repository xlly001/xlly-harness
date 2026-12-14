# -*- coding: utf-8 -*-
"""[R137.1 / T728–T731] TUI 帧循环：把脏区重绘接进「新帧内容 + 终端几何」的循环。

状态
----
**已入库、零调用方；接线后方可计入用户可见收益。** `xlly_harness/` 内没有
任何模块 import 本模块，唯一驱动方是测试与自带 CLI；0.9355% 属复算器层
读数，不得当作上线成绩引用。

定位
----
`tui_dirty` 提供的是**单帧**能力：帧缓冲、脏行比对、最小指令、全量兜底、
虚拟屏幕。它不知道「上一帧之后终端笔停在哪」「调用方中途 resize 了」
「主题换了」，也不负责把一帧帧串成一条可回放的字节流。

本模块只做**循环层**，不改任何既有渲染入口（`tui_frame.render_frame` /
`tui_render` / `tui_loop` / `live_render` 全部只读）：

::

    render_frame() ──list[str]──▶ FrameLoop.render(lines, cols, rows)
                                        │
                                        ├─ 几何归一：按显示宽度截断 + 补空格
                                        ├─ 全量切换判定：首次 / resize / 主题 /
                                        │                 笔未复位 / 显式滚动
                                        ├─ tui_dirty.FrameScheduler.flush()
                                        │      （脏行比对 + 最小指令 + 兜底）
                                        └─ pen 复算（SGR 白名单，不含 CUP）
                                             ▼
                                      FrameStep(payload, bytes, full, reason)

唯一验收不变量
--------------
I0 **任何时刻，把本模块连续输出的增量字节流喂给 ANSI 状态复算器，复算出的
整屏 == 同一帧序列每帧都整屏重绘的结果（逐字节相同）。**

这条不变量压过一切优化：只要字节流与全量重绘不等价，哪怕只差一格颜色，
也是缺陷。`verify_equivalence()` 用本模块的 `AnsiScreen` 按 200 帧逐帧比对
（不是只看最后一帧）。

为什么自带复算器、又要和 `VirtualScreen` 交叉对拍
--------------------------------------------------
宽度与序列边界必须只有一个事实源（`cli.widths`）。复算器不是被验证的 diff
逻辑：增量流与全量基线各自独立喂进同一个模型，diff 写错会立刻分叉。

`AnsiScreen` 存在的起因是「组合字符」：`VirtualScreen` 原先对零宽字符按
1 格落位，与 `widths` 的 0 列口径冲突，按显示列定位的正确增量流会被它判成
错位。2026-11-10 中央裁决以 `widths` 为准，`VirtualScreen` 已改为「附加到
前一基准格、不推进光标」，两条模型因此同解；测试仍保留 60 帧交叉对拍
（含 wides 场景）钉住这层一致性，避免任何一方单独漂移后自证。

两种复算器为同一语义保留了两种 cell 表示（`VirtualScreen` 2 元 /
`AnsiScreen` 3 元）；映射关系与唯一事实源写在 `AnsiScreen` 的 docstring 里。

全量 / 增量的切换条件（优先级从高到低）
----------------------------------------
1. 首次帧：终端上还没有本帧内容 → 全量；
2. resize：几何与帧缓冲记录不一致 → 全量；
3. 主题切换（`set_theme`）→ 全量；
4. 笔未复位（上一帧异常结束或外部直接写过终端）→ 全量；
5. 显式滚动（`detect_scroll=True` 且检测到整体位移，或调用方 `scroll=True`）
   → 全量；
6. 其余 → 脏区增量。

滚动为什么默认不自动判全量：`tui_dirty` 的 `REASON_SCROLL` 是为「终端支持
滚动区域、可整屏平移」准备的；本实现没有下发 `ESC[S` 之类的能力，全量并不
比增量省字节。因此自动检测默认关闭，需要时显式打开即可，两种路径都必须
满足 I0（测试对两条路径都做了 200 帧对拍）。

笔状态口径
----------
`tui_dirty.pen_after()` 会把**任何**转义序列都算进「笔」，包括 OSC8 链接。
本模块跟踪的是「SGR 是否回到默认」：只把 ``ESC[...m`` 送入 `pen_after`，
CUP（``ESC[r;cH``）不算笔。这样全量帧与增量帧结束后笔都必须是空元组；
一旦不是，下一帧强制全量并计入 `pen_anomalies`，绝不把泄漏带进下一帧。

零第三方依赖：只用标准库 + 同包 `tui_dirty` / `widths`。
自带可达入口（无需改主循环）::

    python -m xlly_harness.cli.tui_frame_loop verify --frames 200
    python -m xlly_harness.cli.tui_frame_loop bench --frames 200 --json

国际化
------
本模块不产生 TUI 页面文案；CLI 输出是开发者工具文本（英文），
未新增 i18n key。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import deque

from . import tui_dirty as D
from .widths import cluster_end, cw, dw, seq_end, tokens

#: 主题切换原因。`tui_dirty` 没有这个常量，落盘时映射为 `REASON_CLEAR`。
REASON_THEME = "theme"

#: 保留的近期帧字节样本数。帧循环是热路径，样本不能无限增长；
#: p95 的口径是「最近 `SAMPLE_WINDOW` 帧」，总字节/均值/峰值仍是全量累计。
SAMPLE_WINDOW = 4096

#: 基准/对拍场景名（顺序即 CLI 与测试的展示顺序）。
SCENARIOS = ("static", "noop", "scroll1", "scroll10",
             "replace", "color", "resize", "wides")

#: 夹具文本（不是界面文案）：只用于构造含宽字符/组合字符的帧。
_CJK_FIXTURE = "\u4e2d\u6587\u5bbd\u5b57\u7b26\u4e32"
_COMBINING_FIXTURE = "e\u0301"


# ═══════════════════════════════════════════════════════
# 一、纯函数：几何归一 / 笔复算 / 滚动检测 / 百分位
# ═══════════════════════════════════════════════════════


def clip_line(line, cols):
    """按显示宽度把一行截到 ``cols`` 列以内（超宽才会动手）。

    两个必须守住的边界：
    - **不拦腰截断转义序列**：整条序列按 token 保留或整条丢弃；
    - **不劈开宽字符**：放不下就停，剩余宽度交给 `pad_line` 补空格。

    被截断时若 SGR 还没闭合，补一个全重置，避免把颜色带到下一行。
    纯 ASCII 无转义行走 ``str[:cols]`` 快路径（宽度 == 字符数）。
    """
    text = str(line or "")
    limit = int(cols)
    if limit <= 0:
        return ""
    if text.isascii() and "\x1b" not in text:
        return text[:limit]
    if D.text_width(text) <= limit:
        return text
    return _clip_tokens(text, limit)


def _clip_tokens(text, limit):
    """按**字素簇**截断（转义序列零宽、整簇保留或整簇丢弃）。

    [2026-11-10] 原来逐 token 前进：``cw`` 是逐字符口径，``🇨🇳`` 的两个
    区域指示符各算 1 列，剩 1 列时只装得下前半个——落单的区域指示符被终端
    按 2 列画，该行比同帧其它行宽。现在簇边界与 ``ui_text`` 同源
    （``widths.cluster_end``），放不下的整簇直接停，剩余列交给 ``pad_line``。
    """
    toks = list(tokens(text))
    vis = [(k, tok) for k, (is_esc, tok) in enumerate(toks) if not is_esc]
    chars = "".join(tok for _k, tok in vis)
    out = []
    used = 0
    pen = ()
    i = 0
    while i < len(chars):
        j = cluster_end(chars, i)
        start = vis[i - 1][0] + 1 if i else 0
        chunk = toks[start:vis[j - 1][0] + 1]
        w = dw(chars[i:j])
        if used + w > limit:
            break
        for is_esc, tok in chunk:
            if is_esc:
                pen = D.pen_after(pen, tok)
            out.append(tok)
        used += w
        i = j
    if i == len(chars):
        # 只有整行都吃得下时才跟尾随转义：截断点之后的序列属于被丢掉的内容。
        for is_esc, tok in toks[vis[-1][0] + 1 if vis else 0:]:
            if is_esc:
                pen = D.pen_after(pen, tok)
            out.append(tok)
    clipped = "".join(out)
    if pen and not clipped.endswith(D.RESET):
        clipped += D.RESET
    return clipped


def _fit_text(text, cols):
    """单遍把一行变成「恰好 ``cols`` 显示列」：截断 + 补空格。"""
    if cols <= 0:
        return ""
    if text.isascii() and "\x1b" not in text:
        return text[:cols].ljust(cols)
    width = D.text_width(text)
    if width <= cols:
        return text + " " * (cols - width)
    clipped = clip_line(text, cols)
    # 截断可能提前停下（例如宽字符放不下），按实际写入宽度补齐。
    used = _tokens_width(clipped)
    return clipped + " " * max(0, cols - used)


def _tokens_width(text):
    """可见宽度：按**字素簇**累加 ``dw``（不是逐字符 ``cw`` 相加）。

    [2026-11-10] 逐字符相加在 ZWJ 连写上会多算：``👨‍👩‍👧`` 三个基字各 2 列，
    逐字符得 6，``dw`` 得 2。填充空格时用错的数会让整行多 4 列。
    """
    chars = "".join(tok for is_esc, tok in tokens(text) if not is_esc)
    width, i = 0, 0
    while i < len(chars):
        j = cluster_end(chars, i)
        width += dw(chars[i:j])
        i = j
    return width


def normalize_lines(lines, cols, rows):
    """帧循环的输入归一：最多 ``rows`` 行，每行按宽度截断并补到 ``cols``。

    行数少于 `rows` 时不补空行：全量路径会自动擦除多余旧行，增量路径本来
    就只比对有内容的部分；补齐反而会把「帧尾空行」变成真实内容。
    """
    c = max(0, int(cols))
    r = max(0, int(rows))
    out = []
    for raw in list(lines or ())[:r]:
        out.append(_fit_text(str(raw or ""), c))
    return out


def pen_after_stream(pen=(), data=""):
    """把一段终端输出作用到笔状态上；**只认 SGR**，CUP/OSC 不算笔。

    `tui_dirty.pen_after()` 对任何序列都会累积，那是为「行内原样重放」服务
    的。帧循环关心的是「颜色是否回到默认」，所以这里先筛掉非 SGR。
    """
    state = tuple(pen)
    for is_esc, tok in tokens(str(data or "")):
        if is_esc and tok.startswith("\x1b[") and tok.endswith("m"):
            state = D.pen_after(state, tok)
    return state


def scroll_shift(old_lines, new_lines):
    """检测整屏整体位移，返回行数 ``k``（无法解释返回 0）。

    - 内容上移 k 行：``new[:n-k] == old[k:]``（最常见：日志区滚动）；
    - 内容下移 k 行：``new[k:] == old[:n-k]``。

    ``k`` 从大到小找，优先解释更大的位移（滚动 10 行不应被误报成 1 行）。
    内容完全没变时返回 0 —— 否则「所有行都一样的静止界面」会被误判成滚动
    而强制全量。
    """
    a = list(old_lines or ())
    b = list(new_lines or ())
    if not a or not b or len(a) != len(b) or a == b:
        return 0
    n = len(b)
    for k in range(n - 1, 0, -1):
        if b[:n - k] == a[k:]:
            return k
    for k in range(n - 1, 0, -1):
        if b[k:] == a[:n - k]:
            return k
    return 0


def percentile(values, q):
    """最近秩百分位（升序），空序列返回 0.0；与 `tui_perf.percentile` 同口径。"""
    vals = sorted(float(v) for v in values)
    if not vals:
        return 0.0
    n = len(vals)
    rank = int(math.ceil((float(q) / 100.0) * n))
    return vals[min(n - 1, max(0, rank - 1))]


def _summary(values):
    """一维字节序列的摘要：总量/均值/p95/峰值/零字节帧数。"""
    vals = [int(v) for v in values]
    total = sum(vals)
    return {
        "frames": len(vals),
        "total": total,
        "avg": round(total / len(vals), 3) if vals else 0.0,
        "p95": int(percentile(vals, 95)),
        "max": max(vals) if vals else 0,
        "min": min(vals) if vals else 0,
        "zero_frames": sum(1 for v in vals if v == 0),
    }


# ═══════════════════════════════════════════════════════
# 二、一帧的产物与统计
# ═══════════════════════════════════════════════════════


class FrameStep:
    """帧循环一次 `render()` 的输出。

    ``payload`` 是可直接写终端的增量字节流（str），``data`` 是同一内容的
    UTF-8 字节；``reason`` 是本模块视角下的全量/增量原因（见模块 docstring）。
    """

    __slots__ = ("payload", "data", "full", "reason", "commands",
                 "rows", "cols", "bytes")

    def __init__(self, payload, full, reason, commands, rows, cols):
        self.payload = str(payload)
        self.data = self.payload.encode("utf-8")
        self.full = bool(full)
        self.reason = str(reason)
        self.commands = int(commands)
        self.rows = int(rows)
        self.cols = int(cols)
        self.bytes = len(self.data)

    def __repr__(self):                                    # pragma: no cover
        return "FrameStep(full=%s, reason=%s, cmds=%d, bytes=%d)" % (
            self.full, self.reason, self.commands, self.bytes)


class FrameLoopStats:
    """帧循环观测计数；样本窗口有界，累计值不受窗口影响。"""

    __slots__ = ("frames", "full_frames", "dirty_frames", "bytes_total",
                 "full_bytes", "dirty_bytes", "bytes_max", "zero_frames",
                 "pen_anomalies", "_samples")

    def __init__(self):
        self.frames = 0
        self.full_frames = 0
        self.dirty_frames = 0
        self.bytes_total = 0
        self.full_bytes = 0
        self.dirty_bytes = 0
        self.bytes_max = 0
        self.zero_frames = 0
        self.pen_anomalies = 0
        self._samples = deque(maxlen=SAMPLE_WINDOW)

    def record(self, step):
        self.frames += 1
        self.bytes_total += step.bytes
        self.bytes_max = max(self.bytes_max, step.bytes)
        if step.bytes == 0:
            self.zero_frames += 1
        if step.full:
            self.full_frames += 1
            self.full_bytes += step.bytes
        else:
            self.dirty_frames += 1
            self.dirty_bytes += step.bytes
        self._samples.append(step.bytes)

    def summary(self):
        out = {
            "frames": self.frames,
            "full_frames": self.full_frames,
            "dirty_frames": self.dirty_frames,
            "bytes_total": self.bytes_total,
            "full_bytes": self.full_bytes,
            "dirty_bytes": self.dirty_bytes,
            "bytes_max": self.bytes_max,
            "zero_frames": self.zero_frames,
            "pen_anomalies": self.pen_anomalies,
            "avg": round(self.bytes_total / self.frames, 3) if self.frames else 0.0,
            "p95_window": int(percentile(self._samples, 95)),
            "sample_window": len(self._samples),
        }
        return out


# ═══════════════════════════════════════════════════════
# 三、帧循环
# ═══════════════════════════════════════════════════════


class FrameLoop:
    """把「新帧内容 + 终端几何」串成增量字节流的循环。

    典型用法::

        loop = FrameLoop(80, 24)
        for lines in frames:
            step = loop.render(lines, 80, 24)
            out.write(step.payload)

    ``render`` 是同步的：调用一次出一帧，不合并、不缓冲。需要帧合并时由
    上层决定调用频率（`tui_dirty.FrameScheduler` 的合并窗口不在这里启用，
    否则「200 帧」的字节度量会被合并窗口悄悄改写）。

    参数
    ----
    track_pen
        是否每帧复算笔状态。默认开启；关闭只影响诊断，不影响输出字节。
    detect_scroll
        是否自动识别整屏上滚并升级为全量。默认关闭（见模块 docstring）。
    """

    def __init__(self, cols, rows, *, track_pen=True, detect_scroll=False):
        self.cols = max(0, int(cols))
        self.rows = max(0, int(rows))
        self._sched = D.FrameScheduler(self.cols, self.rows, merge_window=0.0)
        self._prev_lines = None
        self._pen = ()
        self._theme = None
        self._theme_pending = False
        self._pending_clear = None
        self._rendered = False
        self._track_pen = bool(track_pen)
        self._detect_scroll = bool(detect_scroll)
        self.stats = FrameLoopStats()

    # ── 状态 ────────────────────────────────────────────
    @property
    def pen(self):
        """上一帧输出结束后终端应处于的 SGR 笔状态（正常为空元组）。"""
        return self._pen

    def resize(self, cols, rows):
        """记录新几何；下一次 `render` 自动走全量。"""
        self.cols = max(0, int(cols))
        self.rows = max(0, int(rows))
        self._sched.resize(self.cols, self.rows)
        return self

    def set_theme(self, name):
        """切换主题；名字变化时下一帧全量（颜色语义整体变了）。"""
        name = str(name)
        if name != self._theme:
            self._theme = name
            if self._rendered:
                self._theme_pending = True
                self.invalidate(D.REASON_CLEAR)
        return self

    def invalidate(self, reason=D.REASON_CLEAR):
        """声明终端内容不再可信（外部清屏/直接写过），下一帧全量。"""
        self._sched.reset()
        self._pending_clear = str(reason)
        return self

    # ── 出帧 ────────────────────────────────────────────
    def render(self, lines, cols=None, rows=None, *, reason=None, scroll=False):
        """产出一帧增量字节流。

        ``cols`` / ``rows`` 省略时沿用当前几何；给了且与当前不同，自动
        resize 并全量。``reason`` / ``scroll`` 是调用方对全量的显式声明。
        """
        c = self.cols if cols is None else max(0, int(cols))
        r = self.rows if rows is None else max(0, int(rows))
        if (c, r) != (self.cols, self.rows):
            self.resize(c, r)

        pending = self._resolve_full_reason(lines, reason, scroll)
        label = REASON_THEME if self._theme_pending else None
        norm = normalize_lines(lines, c, r)
        plan = self._sched.flush(norm, reason=pending or D.REASON_DIRTY)
        payload = plan.payload()
        self._pen = pen_after_stream((), payload) if self._track_pen else ()
        self._prev_lines = norm
        self._rendered = True
        self._theme_pending = False
        self._pending_clear = None

        step = FrameStep(payload, plan.full, label or pending or plan.reason,
                         len(plan.commands), r, c)
        self.stats.record(step)
        return step

    # ── 内部 ────────────────────────────────────────────
    def _resolve_full_reason(self, lines, reason, scroll):
        """决定本帧是否必须全量，返回 `tui_dirty` 认识的原因或 None。"""
        if self._pending_clear is not None:
            return self._pending_clear
        if self._theme_pending:
            self._sched.reset()
            return D.REASON_CLEAR
        if self.pen:
            # 上一帧没有把笔复位（或外部直接写过终端）：基准里的属性不可信。
            self.stats.pen_anomalies += 1
            self._sched.reset()
            self._pen = ()
            return D.REASON_CLEAR
        if reason in (D.REASON_CLEAR, D.REASON_SCROLL):
            return reason
        if scroll:
            return D.REASON_SCROLL
        if self._detect_scroll and self._prev_lines is not None:
            if scroll_shift(self._prev_lines, normalize_lines(
                    lines, self.cols, self.rows)):
                return D.REASON_SCROLL
        return None


# ═══════════════════════════════════════════════════════
# 四、对拍：增量流 vs 每帧整屏重绘
# ═══════════════════════════════════════════════════════


class AnsiScreen:
    """忠实版 ANSI 复算器：宽字符占 2 格，组合字符占 **0 格**（挂在基准格上）。

    为什么要独立于 `tui_dirty.VirtualScreen`
    ----------------------------------------
    起因是组合字符：`VirtualScreen` 原先对零宽字符按 ``max(1, cw(ch))`` 落成
    1 格，与 `cli.widths` 的「组合字符 0 列」口径冲突，按显示列定位的正确
    增量流会被判成错位（实测组合字符场景第 2 帧即分叉）。2026-11-10 中央
    裁决以 `widths` 为准，两条模型现在都按「附加到前一基准格、不推进光标」
    处理，语义一致但仍保留两份独立实现：对拍要求两个**独立**模型同时复算，
    否则 diff 写错时两边一起错、自证通过。测试用 8 场景 × 60 帧交叉对拍钉住。

    两种 cell 结构（同一语义、两种表示；改一处必须同步另一处）
    ----------------------------------------------------------
    - `VirtualScreen.cells[r][c] = [base + tail, pen]`（尾串内联在基准格里）；
    - `AnsiScreen.cells[r][c]    = [base, pen, tail]`（尾串独立第三槽）。

    映射：``base + tail`` 就是对方的基准格字符，``pen`` 同义；宽字符续格
    分别是 ``[None, pen]`` / ``[None, pen, ""]``。`VirtualScreen` 不合并成
    3 元，是因为既有测试按 2 元解包（`tests/tui_dirty_test.py`）；所以两边
    用映射对齐而不是改结构。「谁占几格」的唯一事实源始终是 `cli.widths.cw`，
    结构差异只影响快照方式，`snapshot_bytes()` 必须逐字节相等。

    映射与快照都只有一处实现：`tui_dirty.cell_view()` 把两种 cell 统一成
    ``(base, pen, tail)``，`tui_dirty.snapshot_bytes()` 是唯一编码器；本类的
    `snapshot_bytes()` 只做委托，不再自带第二份解包。

    模型能力：CUP（``ESC[r;cH``）、SGR（``ESC[...m``）、可打印字符
    （窄/宽/零宽）。其余序列整体跳过 —— 与帧循环实际下发的内容一致。
    """

    __slots__ = ("cols", "rows", "cells", "pen", "row", "col")

    def __init__(self, cols, rows):
        self.cols = max(1, int(cols))
        self.rows = max(1, int(rows))
        self.reset()

    @staticmethod
    def blank_cell():
        return [" ", (), ""]

    def reset(self):
        self.cells = [[self.blank_cell() for _ in range(self.cols)]
                      for _ in range(self.rows)]
        self.pen = ()
        self.row = 0
        self.col = 0
        return self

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
            self.pen = D.pen_after(self.pen, seq)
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

    # ── 写入 ────────────────────────────────────────────
    def _blank(self, col):
        line = self.cells[self.row]
        cell = line[col]
        if cell[0] is None:                 # 宽字符续格：连头一起清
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
        """零宽字符：附加到光标前一个基准格，不推进光标。"""
        if self.row < self.rows and self.col > 0:
            line = self.cells[self.row]
            head = self.col - 1
            while head >= 0 and line[head][0] is None:
                head -= 1
            if head >= 0 and line[head][0] is not None:
                line[head][2] += ch
                return
        # 行首孤立零宽字符没有可挂的基准格。`cli.widths.cw` 对它返回 0，
        # 若退回「按 1 格落位」就等于给宽度口径留下第二个答案（同一个字符
        # 一处 0 列、一处 1 列），两个复算器会立刻再分叉。这里不降级，直接
        # 报错：真实帧首列不会以零宽字符起始，出现即说明上游归一化漏了基准
        # 字符 —— 静默兜底只会把缺陷藏到快照比对之外。
        raise ValueError(
            "leading zero-width char %r has no base cell (row=%d, col=%d)"
            % (ch, self.row, self.col))

    def _write(self, ch):
        width = cw(ch)
        if width == 0:
            self._attach(ch)
            return
        if self.row >= self.rows or self.col >= self.cols:
            return
        self._blank(self.col)
        self.cells[self.row][self.col] = [ch, self.pen, ""]
        for k in range(1, max(1, width)):
            if self.col + k < self.cols:
                self.cells[self.row][self.col + k] = [None, self.pen, ""]
        self.col = min(self.cols, self.col + width)

    # ── 输出 ────────────────────────────────────────────
    def snapshot_bytes(self):
        """整屏规范化字节串（委托 `tui_dirty.snapshot_bytes`，映射只此一处）。"""
        return D.snapshot_bytes(self.cells)


def resize_screen(screen, cols, rows):
    """把复算器调整到新几何，**保留左上重叠区**（模拟真终端）。

    真终端 resize 不清屏；因此对拍必须让两个复算器都经历「保留旧内容再被
    新帧覆盖」，而不是新建一块空白屏 —— 后者会掩盖「resize 帧没有写满
    新几何」的缺陷。
    """
    c = max(1, int(cols))
    r = max(1, int(rows))
    if (screen.cols, screen.rows) == (c, r):
        return screen
    old = screen.cells
    blank = screen.blank_cell()      # 各复算器沿用自身 cell 结构（2 元 / 3 元）
    cells = [[list(blank) for _ in range(c)] for _ in range(r)]
    for rr in range(min(r, screen.rows)):
        for cc in range(min(c, screen.cols)):
            cells[rr][cc] = list(old[rr][cc])
    screen.cols, screen.rows, screen.cells = c, r, cells
    screen.row = min(screen.row, r - 1)
    screen.col = min(screen.col, c - 1)
    return screen


def full_redraw_plan(lines, cols, rows):
    """「这一帧从零整屏重绘」的基准计划：每条命令都写满整行。

    与 `tui_dirty._plan_once(None, ...)` 等价，但少一次重复补齐：输入先按
    帧循环口径归一，`full_commands` 内部再补齐时不再改变内容。行数少于
    `rows` 时补擦除命令，保证「全量」的终态与增量一致。
    """
    norm = normalize_lines(lines, cols, rows)
    cmds = D.full_commands(norm, cols)
    stale = max(0, int(rows) - len(norm))
    if stale:
        cmds.extend(D.erase_commands(len(norm), stale, cols))
    return D.FramePlan(cmds, True, D.REASON_FIRST, len(norm), int(cols))


def verify_equivalence(frames=200, scenarios=None, *,
                       detect_scroll=False, force_scroll=False,
                       theme_switch=False):
    """连续 ``frames`` 帧对拍：增量复算屏 == 每帧整屏重绘复算屏（逐帧）。

    ``detect_scroll`` / ``force_scroll`` / ``theme_switch`` 用来把「滚动走
    全量」「主题切换走全量」这两条路径也纳入对拍；默认路径与显式路径都
    必须满足 I0。
    """
    names = list(scenarios or SCENARIOS)
    results = []
    for name in names:
        _first, cols, rows = scenario_frame(name, 0)
        loop = FrameLoop(cols, rows, detect_scroll=detect_scroll)
        inc = AnsiScreen(max(1, cols), max(1, rows))
        ref = AnsiScreen(max(1, cols), max(1, rows))
        inc_bytes = 0
        full_bytes = 0
        ok = True
        bad_frame = None
        for i in range(int(frames)):
            lines, c, r = scenario_frame(name, i)
            if theme_switch and i == max(1, int(frames) // 2):
                loop.set_theme("verify-alt")
            if (max(1, c), max(1, r)) != (inc.cols, inc.rows):
                resize_screen(inc, c, r)
                resize_screen(ref, c, r)
            step = loop.render(lines, c, r, scroll=force_scroll)
            inc.feed(step.payload)
            inc_bytes += step.bytes
            full_plan = full_redraw_plan(lines, c, r)
            full_bytes += full_plan.byte_count()
            ref.feed_plan(full_plan)
            if inc.pen != ():
                ok, bad_frame = False, i
                break
            # 逐帧比 cells（字符 + 笔 + 零宽尾）比逐帧生成快照快一个量级；
            # 最后一帧再按 I0 原文做 snapshot_bytes 逐字节比对。
            if inc.cells != ref.cells:
                ok, bad_frame = False, i
                break
        if ok and inc.snapshot_bytes() != ref.snapshot_bytes():
            ok, bad_frame = False, max(0, int(frames) - 1)
        results.append({
            "scenario": name,
            "ok": ok,
            "frames": int(frames),
            "mismatch_frame": bad_frame,
            "incremental_bytes": inc_bytes,
            "full_bytes": full_bytes,
            "ratio": round(inc_bytes / full_bytes, 6) if full_bytes else 0.0,
        })
    return {"ok": all(x["ok"] for x in results),
            "frames": int(frames), "results": results}


# ═══════════════════════════════════════════════════════
# 五、字节度量
# ═══════════════════════════════════════════════════════


def run_bench(scenario="static", frames=200, cols=80, rows=24):
    """增量与「每帧整屏重绘」的字节对照。

    口径：一帧的字节数 = `FrameStep.bytes`（UTF-8，含光标定位序列）。
    全量基线与增量走同一份 `normalize_lines`，避免「裁列口径不同」造成的
    假差距。
    """
    loop = FrameLoop(cols, rows, track_pen=False)
    inc = []
    full = []
    for i in range(int(frames)):
        lines, c, r = scenario_frame(scenario, i, cols, rows)
        inc.append(loop.render(lines, c, r).bytes)
        full.append(full_redraw_plan(lines, c, r).byte_count())
    total_inc = sum(inc)
    total_full = sum(full)
    steady = inc[1:] if len(inc) > 1 else inc
    return {
        "scenario": str(scenario),
        "frames": int(frames),
        "cols": int(cols),
        "rows": int(rows),
        "incremental": _summary(inc),
        "full": _summary(full),
        "first_frame_bytes": inc[0] if inc else 0,
        "steady": _summary(steady),
        "ratio": round(total_inc / total_full, 6) if total_full else 0.0,
        "saved_bytes": total_full - total_inc,
        "loop": loop.stats.summary(),
    }


def format_bench_table(report):
    """把 `run_bench` 的结果排成人读表格（英文表头，开发者工具输出）。"""
    inc = report["incremental"]
    full = report["full"]
    lines = [
        "scenario=%s frames=%d geometry=%dx%d" % (
            report["scenario"], report["frames"],
            report["cols"], report["rows"]),
        "%-22s %14s %14s" % ("metric", "incremental", "full-redraw"),
        "%-22s %14d %14d" % ("total bytes", inc["total"], full["total"]),
        "%-22s %14.2f %14.2f" % ("avg bytes/frame", inc["avg"], full["avg"]),
        "%-22s %14d %14d" % ("p95 frame bytes", inc["p95"], full["p95"]),
        "%-22s %14d %14d" % ("max frame bytes", inc["max"], full["max"]),
        "%-22s %14d %14d" % ("first frame bytes",
                             report["first_frame_bytes"],
                             full["max"]),
        "%-22s %14.4f%% %14s" % ("incremental / full", report["ratio"] * 100.0,
                                 "100.0000%"),
        "%-22s %14d %14s" % ("saved bytes", report["saved_bytes"], "-"),
    ]
    return "\n".join(lines)


# ═══════════════════════════════════════════════════════
# 六、确定性场景（无随机、无时钟）
# ═══════════════════════════════════════════════════════


def _ascii_row(tag, idx, cols):
    """确定性 ASCII 行：``tag idx`` + 周期填充，超宽由归一化裁掉。"""
    body = "%s %04d " % (tag, idx)
    used = D.text_width(body)
    if used >= cols:
        return body[:cols]
    return body + "abcdefghij" * ((cols - used) // 10 + 1)


def _static_frame(i, cols, rows):
    lines = [_ascii_row("panel", r, cols) for r in range(max(0, rows - 1))]
    lines.append("status frame=%03d" % (int(i) % 1000))
    return lines, cols, rows


def _scroll_frame(i, cols, rows, stride):
    step = int(i) * int(stride)
    return [_ascii_row("line", step + r, cols) for r in range(rows)], cols, rows


def _color_frame(i, cols, rows):
    palette = ("\x1b[31m", "\x1b[32m", "\x1b[33m", "\x1b[35m")
    lines = [_ascii_row("panel", r, cols) for r in range(rows)]
    if lines:
        mid = len(lines) // 2
        lines[mid] = palette[int(i) % len(palette)] + lines[mid] + D.RESET
    return lines, cols, rows


def _resize_frame(i, cols, rows):
    sizes = ((80, 24), (100, 30), (60, 18), (90, 26))
    c, r = sizes[(int(i) // 50) % len(sizes)]
    return ([_ascii_row("resize", int(i) * 1000 + r0, c) for r0 in range(r)],
            c, r)


def _wide_frame(i, cols, rows):
    lines = []
    for r in range(rows):
        if r % 3 == 0:
            lines.append(_CJK_FIXTURE + " %04d " % (int(i) + r))
        elif r % 3 == 1:
            lines.append("combining " + _COMBINING_FIXTURE +
                         " n=%03d" % (int(i) % 100))
        else:
            lines.append(_ascii_row("plain", int(i) + r, cols))
    return lines, cols, rows


def scenario_frame(name, i, cols=80, rows=24):
    """取 ``name`` 场景第 ``i`` 帧的 ``(lines, cols, rows)``。

    场景是纯函数：同一 ``(name, i, cols, rows)`` 永远得到同一帧，
    基准与对拍才能复现。
    """
    key = str(name)
    i = int(i)
    if key == "static":
        return _static_frame(i, cols, rows)
    if key == "noop":
        return _static_frame(0, cols, rows)
    if key == "scroll1":
        return _scroll_frame(i, cols, rows, 1)
    if key == "scroll10":
        return _scroll_frame(i, cols, rows, 10)
    if key == "replace":
        return ([_ascii_row("frame%04d" % i, r, cols)
                 for r in range(rows)], cols, rows)
    if key == "color":
        return _color_frame(i, cols, rows)
    if key == "resize":
        return _resize_frame(i, cols, rows)
    if key == "wides":
        return _wide_frame(i, cols, rows)
    raise KeyError(key)


# ═══════════════════════════════════════════════════════
# 七、可达入口
# ═══════════════════════════════════════════════════════


def _build_parser():
    parser = argparse.ArgumentParser(
        prog="python -m xlly_harness.cli.tui_frame_loop",
        description="TUI frame loop: incremental redraw invariant + byte bench")
    sub = parser.add_subparsers(dest="cmd")
    p_verify = sub.add_parser("verify", help="200-frame equivalence check")
    p_verify.add_argument("--frames", type=int, default=200)
    p_verify.add_argument("--scenario", action="append", default=None,
                          help="limit to one scenario (repeatable)")
    p_verify.add_argument("--detect-scroll", action="store_true",
                          help="auto-detect screen scroll and force full redraw")
    p_verify.add_argument("--force-scroll", action="store_true",
                          help="treat every frame as a scroll (full redraw)")
    p_verify.add_argument("--theme-switch", action="store_true",
                          help="switch theme mid-run to exercise full redraw")
    p_verify.add_argument("--json", action="store_true")
    p_bench = sub.add_parser("bench", help="incremental vs full-redraw bytes")
    p_bench.add_argument("--frames", type=int, default=200)
    p_bench.add_argument("--scenario", default="static", choices=SCENARIOS)
    p_bench.add_argument("--cols", type=int, default=80)
    p_bench.add_argument("--rows", type=int, default=24)
    p_bench.add_argument("--json", action="store_true")
    return parser


def main(argv=None):
    """CLI 入口：``verify`` 校验不变量，``bench`` 出字节表；退出码 0/1。"""
    args = _build_parser().parse_args(argv)
    if args.cmd == "bench":
        report = run_bench(args.scenario, args.frames, args.cols, args.rows)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(format_bench_table(report))
        return 0
    if args.cmd == "verify":
        report = verify_equivalence(args.frames, args.scenario,
                                    detect_scroll=args.detect_scroll,
                                    force_scroll=args.force_scroll,
                                    theme_switch=args.theme_switch)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print("frames=%d scenarios=%d ok=%s" % (
                report["frames"], len(report["results"]),
                "PASS" if report["ok"] else "FAIL"))
            for row in report["results"]:
                print("  %-9s %s bytes=%d full=%d ratio=%.4f%%%s" % (
                    row["scenario"], "PASS" if row["ok"] else "FAIL",
                    row["incremental_bytes"], row["full_bytes"],
                    row["ratio"] * 100.0,
                    "" if row["ok"] else " first_bad=%s" % row["mismatch_frame"]))
        return 0 if report["ok"] else 1
    _build_parser().print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""纯文本逐行正文流 ``BodyStream``（markdown_it 不可用时的默认后端）。

从 ``cli.body_render`` 原样下沉（2026-11-09 按职责拆分，行为逐字节不变）。
"""
from __future__ import annotations

from .. import code_block, ui_spec as U
from ..code_hl import fence_lang as _fence_lang
from .blocks import (
    _HEAD_RE,
    _HR_RE,
    _OL_RE,
    _QUOTE_RE,
    _UL_RE,
    _env_flag,
    _is_table_row,
    _sanitize,
)
from .inline import inline_spans, render_spans
from .tables import _parse_table, _table_confirmed, render_table
from .wrap import wrap_spans


class BodyStream:
    """把正文增量喂进来，逐行输出带颜色/轨道的完整终端行。

    参数
    ----
    cols       终端总列宽（渲染宽度一律以它为准）
    rail       是否画正文左轨道（默认 on；关掉用于复制/窄屏）
    code_rail  代码块是否显示行号栏（默认 on，``XLLY_CLI_CODE_LINES=off`` 可关）
    """

    def __init__(self, cols=80, rail=True, code_rail=None):
        self.cols = max(U.MIN_COLS, int(cols or 80))
        self.rail = bool(rail)
        if code_rail is None:
            code_rail = _env_flag("XLLY_CLI_CODE_LINES", True)
        self.code_rail = bool(code_rail)
        self._buf = ""
        self._fence = None
        self._table = []
        self._last_blank = False
        self._closed = False

    # ── 尺寸 ────────────────────────────────────────────
    @property
    def avail(self):
        """一行正文可用宽度（去掉左轨道）。"""
        return U.body_avail(self.cols)

    @property
    def inner_avail(self):
        """再扣掉正文缩进（代码/表格用）。"""
        return U.core_avail(self.cols)

    # ── 行前缀 ──────────────────────────────────────────
    def _rail(self):
        return U.paint(U.glyph("rail"), "rail") if self.rail else ""

    def _row(self, inner):
        """正文行：``▌ 内容``。"""
        if not self.rail:
            return inner
        return self._rail() + " " + inner

    def _rail_only(self):
        return self._rail()

    # ── 对外 API ────────────────────────────────────────
    def feed(self, chunk):
        """吃一段增量，返回已经完整的显示行（不含未结束的半行）。"""
        if self._closed or chunk is None:
            return []
        self._buf += _sanitize(chunk)
        out = []
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            out.extend(self._render_line(line))
        return out

    def pending(self):
        """当前**还没上屏的半行**（流式预览用：拿到它就能边生成边显示）。

        BodyStream 按完整行出货，所以「一句话还没换行」时这里攒着；CLI 的
        逐字预览就是靠它把半行先画出来，避免用户盯着空白等整段。
        """
        return self._buf

    def flush(self):
        """收尾：吐出半行、未闭合代码块、暂存表格。返回剩余显示行。"""
        if self._closed:
            return []
        out = []
        if self._fence is not None:
            if self._buf:
                out.extend(self._fence_line(self._buf))
                self._buf = ""
            out.extend(self._close_fence())
        else:
            if self._table:
                out.extend(self._flush_table())
            if self._buf:
                out.extend(self._render_line(self._buf))
                self._buf = ""
        # 行尾空轨道没有意义，去掉
        while out and out[-1] in (self._rail_only(), ""):
            out.pop()
        self._closed = True
        return out

    # ── 单行分派 ────────────────────────────────────────
    def _render_line(self, line):
        line = line.rstrip("\r")

        # 1) 代码块内：围栏行收尾，其它行原样进代码块
        if self._fence is not None:
            is_f, flang = _fence_lang(line)
            if is_f and not flang:
                return self._close_fence()
            return self._fence_line(line)

        # 2) 空行（压缩连续空行）
        if not line.strip():
            out = self._flush_table()
            if not out and self._last_blank:
                return []
            self._last_blank = True
            return out + [self._rail_only()]
        self._last_blank = False

        # 3) 围栏开始
        is_f, flang = _fence_lang(line)
        if is_f:
            out = self._flush_table()
            self._fence = code_block.CodeBlock(
                lang=flang, cols=self.cols, show_numbers=self.code_rail)
            out.append(self._row(self._fence.header()))
            return out

        # 4) 表格行（缓冲到表格结束再整块排版）
        if _is_table_row(line):
            self._table.append(line)
            return []

        out = self._flush_table()

        # 5) 标题
        m = _HEAD_RE.match(line)
        if m:
            out.extend(self._heading(len(m.group(1)), m.group(2)))
            return out

        # 6) 分隔线
        if _HR_RE.match(line):
            # [2026-10-31 用户反馈「横线看着像虚线」] 原来写死 min(avail,48)：
            # 宽终端里只画正文宽度的 1/3，配上暗色 hud.line 就像一条断开的短线。
            # 现在铺满正文可用宽度，和 Markdown 分隔线的直觉一致。
            rule = U.paint(U.glyph("horiz") * self.avail, "hud.line")
            out.append(self._row(rule))
            return out

        # 7) 无序列表
        m = _UL_RE.match(line)
        if m:
            out.extend(self._list(m.group(1), None, m.group(2)))
            return out

        # 8) 有序列表
        m = _OL_RE.match(line)
        if m:
            out.extend(self._list(m.group(1), m.group(2), m.group(3)))
            return out

        # 9) 引用
        m = _QUOTE_RE.match(line)
        if m:
            out.extend(self._quote(m.group(1)))
            return out

        # 10) 普通段落
        out.extend(self._paragraph(line.strip()))
        return out

    # ── 元素渲染 ────────────────────────────────────────
    def _heading(self, level, text):
        role = "heading1" if level == 1 else (
            "heading2" if level == 2 else (
                "heading3" if level == 3 else "heading4"))
        bar = U.glyph("heading")
        spans = inline_spans(text)
        rows = wrap_spans(spans, max(4, self.avail - 2))
        out = []
        for i, row in enumerate(rows):
            body = render_spans(row, base=role, base_bold=True)
            if i == 0:
                out.append(self._row(U.paint(bar, role) + " " + body))
            else:
                out.append(self._row("  " + body))
        return out

    def _list(self, lead, num, text):
        indent = min(len(lead.replace("\t", "    ")), 8)
        if num is None:
            head = U.paint(U.glyph("bullet"), "bullet")
        else:
            head = U.paint("%s." % num, "bullet", bold=True)
        head_w = U.dw(head) + 1
        rows = wrap_spans(inline_spans(text), max(4, self.avail - indent - head_w))
        out = []
        for i, row in enumerate(rows):
            body = render_spans(row)
            if i == 0:
                out.append(self._row(" " * indent + head + " " + body))
            else:
                out.append(self._row(" " * (indent + head_w) + body))
        return out

    def _quote(self, text):
        rows = wrap_spans(inline_spans(text), max(4, self.avail - 2))
        out = []
        for row in rows:
            body = render_spans(row, base="text.dim", base_bold=False)
            out.append(self._row(U.paint(U.glyph("quote"), "quote") + " " + body))
        return out

    def _paragraph(self, text):
        rows = wrap_spans(inline_spans(text), self.avail)
        return [self._row(render_spans(row)) for row in rows]

    # ── 代码块 ──────────────────────────────────────────
    def _fence_line(self, line):
        return [self._row(r) for r in self._fence.feed(line)]

    def _close_fence(self):
        fence, self._fence = self._fence, None
        rows = fence.close() if fence is not None else []
        return [self._row(r) for r in rows if r]

    # ── 表格 ────────────────────────────────────────────
    def _flush_table(self):
        if not self._table:
            return []
        lines, self._table = self._table, []
        return self._render_table(lines)

    def _render_table(self, lines):
        # 允许省略首尾竖线的行只有「表头 + 分隔行」成立时才是表格（GFM）；
        # 对不上就把这些行原样当普通段落吐回去，不能把正文里的 `a | b` 当表格。
        if not lines[0].strip().startswith("|") and not _table_confirmed(lines):
            for i in range(1, len(lines)):
                if _table_confirmed(lines[i:]):
                    out = []
                    for ln in lines[:i]:
                        out.extend(self._paragraph(ln.strip()))
                    out.extend(self._render_table(lines[i:]))
                    return out
            out = []
            for ln in lines:
                out.extend(self._paragraph(ln.strip()))
            return out
        rows, aligns = _parse_table(lines)
        if not rows:
            return []
        return [self._row(x) for x in render_table(rows, self.cols, aligns)]

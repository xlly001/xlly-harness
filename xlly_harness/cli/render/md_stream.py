# -*- coding: utf-8 -*-
"""markdown_it 后端的正文流 ``MarkdownBodyStream``（可选依赖）。

从 ``cli.body_render`` 原样下沉（2026-11-09 按职责拆分，行为逐字节不变）。
引擎探测与缓存仍留在 ``cli.body_render``（``_MD_ENGINE`` / ``_md_engine``），
这里在调用时惰性取用，保证 ``body_render._MD_ENGINE`` 的猴补丁契约不变。
"""
from __future__ import annotations

from .. import code_block, ui_spec as U
from ..code_hl import fence_lang as _fence_lang
from .blocks import _is_block_start, _is_table_row, _sanitize
from .inline import inline_spans, render_spans
from .stream import BodyStream
from .tables import render_table
from .wrap import wrap_spans


def _find_close(toks, start, open_type, close_type):
    """找与 ``start`` 处 open 配对的 close 下标（markdown_it 扁平 token 流）。"""
    depth = 0
    for i in range(start, len(toks)):
        if toks[i].type == open_type:
            depth += 1
        elif toks[i].type == close_type:
            depth -= 1
            if depth == 0:
                return i
    return max(0, len(toks) - 1)


class MarkdownBodyStream(BodyStream):
    """markdown_it 后端的正文流（可选依赖；接口与 BodyStream 完全一致）。

    feed(chunk) -> list[str]，flush() -> list[str]，返回的仍是可直接上屏的
    纯文本行（含正文轨道与 ANSI）。块级结构交给 markdown_it；折行 / 上色 /
    行号栏仍走本模块，所以「每行显示宽度 == 老实现口径」不变。

    流式分块策略：按**完整块**缓冲（空行 / 新块起始行 / 围栏闭合为边界），
    未完成的行继续缓冲 —— 与老实现「表格攒够再画」是同一类做法。
    """

    def __init__(self, cols=80, rail=True, code_rail=None):
        super().__init__(cols=cols, rail=rail, code_rail=code_rail)
        self._md_buf = ""
        self._pending = []
        self._in_fence = False

    # ── 对外 API（与 BodyStream 同契约）─────────────────
    def pending(self):
        """库后端按「完整块」缓冲：已成形但还没上屏的块 + 当前半行。

        注意别只返回 `_md_buf` —— 行已换行、块还没闭合时 `_md_buf` 是空的，
        而内容全在 `_pending` 里；只返回它会得到「预览被清掉、正文还没出来」，
        屏幕上就是一段空白（实测过，别退回这一版）。
        """
        tail = chr(10).join(self._pending) if self._pending else ""
        if self._md_buf:
            tail = (tail + chr(10) if tail else "") + self._md_buf
        return tail

    def feed(self, chunk):
        if self._closed or chunk is None:
            return []
        self._md_buf += _sanitize(chunk)
        out = []
        while "\n" in self._md_buf:
            line, self._md_buf = self._md_buf.split("\n", 1)
            out.extend(self._feed_line(line))
        return out

    def flush(self):
        if self._closed:
            return []
        out = self._flush_pending()
        if self._md_buf:
            self._pending.append(self._md_buf)
            self._md_buf = ""
            out.extend(self._flush_pending())
        while out and out[-1] in (self._rail_only(), ""):
            out.pop()
        self._closed = True
        return out

    # ── 分块 ────────────────────────────────────────────
    def _feed_line(self, line):
        line = line.rstrip("\r")

        # 1) 代码围栏内：攒到闭合围栏再整块渲染（保留词法状态）
        if self._in_fence:
            self._pending.append(line)
            if _fence_lang(line)[0]:
                return self._flush_pending()
            return []

        # 2) 空行：块结束
        if not line.strip():
            out = self._flush_pending()
            if not out and self._last_blank:
                return []
            self._last_blank = True
            return out + [self._rail_only()]
        self._last_blank = False

        # 3) 围栏开始：先把上一块吐出来
        if _fence_lang(line)[0]:
            out = self._flush_pending()
            self._pending = [line]
            self._in_fence = True
            return out

        # 4) 表格行：连续缓冲（表格必须整块排版）
        if _is_table_row(line):
            if self._pending and not _is_table_row(self._pending[0]):
                out = self._flush_pending()
                self._pending = [line]
                return out
            self._pending.append(line)
            return []

        # 5) 新块起始行：先收上一块（块边界语义不变，只是提前上屏）
        if self._pending and _is_block_start(line) \
                and not _is_table_row(self._pending[0]):
            out = self._flush_pending()
            self._pending = [line]
            return out

        self._pending.append(line)
        return []

    def _flush_pending(self):
        self._in_fence = False
        if not self._pending:
            return []
        lines, self._pending = self._pending, []
        # 围栏块：首行是围栏，末行可能是闭合围栏（也可能还没来）
        is_f, flang = _fence_lang(lines[0])
        if is_f:
            body = lines[1:]
            if body and _fence_lang(body[-1])[0]:
                body = body[:-1]
            return self._render_code("\n".join(body), flang)
        return self._render_block(lines)

    # ── 块渲染（异常/缺库都回退，绝不丢内容）────────────
    def _render_block(self, lines):
        from ..body_render import _md_engine
        engine = _md_engine()
        if engine is not None:
            try:
                toks = engine.parse("\n".join(lines))
                return self._walk(toks, 0, len(toks))
            except Exception:                     # pragma: no cover - 防御
                pass
        return self._fallback_lines(lines)

    def _fallback_lines(self, lines):
        """逐行回退老实现；表格行攒够后按老表格排版，内容不丢。"""
        out = []
        for line in lines:
            try:
                out.extend(BodyStream._render_line(self, line))
            except Exception:                     # pragma: no cover - 防御
                out.append(self._row(line))
        if self._table:                           # 老实现里悬着的表格
            try:
                out.extend(self._flush_table())
            except Exception:                     # pragma: no cover
                self._table = []
        return out

    # ── token 遍历 ──────────────────────────────────────
    def _walk(self, toks, i, end, depth=0, indent=0):
        out = []
        while i < end:
            t = toks[i]
            typ = t.type
            if typ == "heading_open":
                content = toks[i + 1].content if i + 1 < end else ""
                try:
                    level = int((t.tag or "h1")[1:])
                except (ValueError, IndexError):
                    level = 1
                out.extend(self._heading(level, content))
                i += 3
            elif typ == "fence":
                out.extend(self._render_code(t.content, t.info or ""))
                i += 1
            elif typ == "code_block":
                out.extend(self._render_code(t.content, ""))
                i += 1
            elif typ == "bullet_list_open":
                j = _find_close(toks, i, "bullet_list_open", "bullet_list_close")
                out.extend(self._walk_list(toks, i + 1, j, depth, False, 1, indent))
                i = j + 1
            elif typ == "ordered_list_open":
                j = _find_close(toks, i, "ordered_list_open",
                                "ordered_list_close")
                try:
                    start = int(dict(t.attrs or {}).get("start", 1) or 1)
                except (TypeError, ValueError):
                    start = 1
                out.extend(self._walk_list(toks, i + 1, j, depth, True, start,
                                           indent))
                i = j + 1
            elif typ == "blockquote_open":
                j = _find_close(toks, i, "blockquote_open", "blockquote_close")
                out.extend(self._walk_quote(toks, i + 1, j))
                i = j + 1
            elif typ == "table_open":
                j = _find_close(toks, i, "table_open", "table_close")
                out.extend(self._walk_table(toks, i + 1, j))
                i = j + 1
            elif typ == "paragraph_open":
                content = toks[i + 1].content if i + 1 < end else ""
                out.extend(self._para(content, indent))
                i += 3
            elif typ == "hr":
                # [2026-10-31] 与纯文本路径同一口径：铺满正文可用宽度。
                out.append(self._row(U.paint(
                    U.glyph("horiz") * self.avail, "hud.line")))
                i += 1
            elif typ in ("html_block", "html_inline", "inline"):
                out.extend(self._para(t.content, indent))
                i += 1
            else:
                i += 1
        return out

    def _walk_list(self, toks, i, end, depth, ordered, start, indent):
        out = []
        n = start
        while i < end:
            if toks[i].type != "list_item_open":
                i += 1
                continue
            j = _find_close(toks, i, "list_item_open", "list_item_close")
            mark = ("%d." % n) if ordered else None
            first_done = False
            k = i + 1
            while k < j:
                t = toks[k]
                if t.type == "paragraph_open":
                    content = toks[k + 1].content if k + 1 < j else ""
                    if not first_done:
                        out.extend(self._list(" " * indent, mark, content))
                        first_done = True
                    else:
                        out.extend(self._para(content, indent + 2))
                    k += 3
                    continue
                if t.type in ("bullet_list_open", "ordered_list_open"):
                    close = ("bullet_list_close" if t.type == "bullet_list_open"
                             else "ordered_list_close")
                    j2 = _find_close(toks, k, t.type, close)
                    try:
                        sub_start = int(dict(t.attrs or {}).get("start", 1) or 1)
                    except (TypeError, ValueError):
                        sub_start = 1
                    out.extend(self._walk_list(toks, k + 1, j2, depth + 1,
                                               t.type == "ordered_list_open",
                                               sub_start, indent + 2))
                    k = j2 + 1
                    continue
                if t.type == "fence":
                    out.extend(self._render_code(t.content, t.info or ""))
                    k += 1
                    continue
                out.extend(self._walk(toks, k, k + 1, depth + 1, indent + 2))
                k += 1
            n += 1
            i = j + 1
        return out

    def _walk_quote(self, toks, i, j):
        parts = []
        k = i
        while k < j:
            t = toks[k]
            if t.type == "paragraph_open":
                parts.append(toks[k + 1].content if k + 1 < j else "")
                k += 3
                continue
            if t.type == "fence":
                parts.extend([x for x in (t.content or "").split("\n") if x])
                k += 1
                continue
            if t.type in ("bullet_list_open", "ordered_list_open"):
                close = ("bullet_list_close" if t.type == "bullet_list_open"
                         else "ordered_list_close")
                j2 = _find_close(toks, k, t.type, close)
                for m in range(k + 1, j2):
                    if toks[m].type == "inline" and toks[m].content:
                        parts.append(toks[m].content)
                k = j2 + 1
                continue
            k += 1
        out = []
        for p in parts:
            out.extend(self._quote(p))
        return out

    def _walk_table(self, toks, i, j):
        rows, current = [], []
        for k in range(i, j):
            typ = toks[k].type
            if typ in ("th_open", "td_open"):
                content = ""
                if k + 1 < j and toks[k + 1].type == "inline":
                    content = toks[k + 1].content
                current.append(content)
            elif typ == "tr_close":
                if current:
                    rows.append(current)
                current = []
        if current:
            rows.append(current)
        if not rows:
            return []
        try:
            return [self._row(x) for x in render_table(rows, self.cols)]
        except Exception:                         # pragma: no cover - 防御
            return [self._row(" | ".join(r)) for r in rows]

    # ── 元素 ────────────────────────────────────────────
    def _para(self, text, indent=0):
        text = (text or "").strip()
        if not text:
            return []
        if not indent:
            return self._paragraph(text)
        rows = wrap_spans(inline_spans(text), max(4, self.avail - indent))
        return [self._row(" " * indent + render_spans(r)) for r in rows]

    def _render_code(self, code, info):
        lang = ""
        if (info or "").strip():
            lang = info.strip().split()[0]
        body = str(code or "")
        lines = body.split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        try:
            rows = code_block.render(lines, lang=lang, cols=self.cols,
                                     show_numbers=self.code_rail)
        except Exception:                         # pragma: no cover - 防御
            rows = lines
        return [self._row(r) for r in rows]

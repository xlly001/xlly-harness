# -*- coding: utf-8 -*-
"""HTML -> 可渲染图形 + 文本摘要（标准库 ``html.parser``，零第三方）。

做什么
------
  · 抽取 HTML 里**内联的 ``<svg>``**（含嵌套），以及
    ``<img src="data:image/svg+xml,...">``（base64 / URL 编码两种都认）；
  · 其余内容降级为文本摘要：正文按行保留，块级标签断行，``<li>`` 加 ``- ``，
    ``<h1>~<h6>`` 加 ``#`` 前缀；
  · ``<img>`` 是远程地址 / 位图 data URI 时不抓取、不解码，**进未渲染清单**
    并给出原因——宁可告诉用户「这里有一张图没显示」，也不静默吞掉。

为什么不抓网络
--------------
本模块是渲染器不是爬虫：零第三方 + 零网络是项目硬约束。``<img src="http...">``
只记录地址与 alt，交由用户决定是否另行下载。

降级顺序
--------
能抽出 SVG -> 交给 ``svg.render_svg``（半块 / 文本摘要）；抽不出图形 -> 纯文本
摘要。任何被跳过的元素都必须出现在 ``unsupported`` 里。
"""
from __future__ import annotations

import base64
import re
import urllib.parse
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Dict, List, Optional, Sequence, Tuple
from xml.sax.saxutils import escape, quoteattr

from .. import widths as W
from . import blocks
from .svg import SvgError, render_svg

#: HTML 空元素：不需要闭合，进 SVG 时按自闭合重写。
_VOID = frozenset((
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
))

#: 文本摘要里需要断行的块级标签。
_BLOCK = frozenset((
    "p", "div", "section", "article", "header", "footer", "main", "aside",
    "tr", "table", "thead", "tbody", "ul", "ol", "li", "blockquote", "pre",
    "h1", "h2", "h3", "h4", "h5", "h6", "br", "hr", "figure", "figcaption",
))

#: 不参与摘要的标签（其内部文本是代码/样式，不是正文）。
_SKIP = frozenset(("script", "style", "template", "noscript"))

#: HTML 解析会把属性名小写化；SVG 里只有这个属性大小写敏感。
_CANON_ATTR = {"viewbox": "viewBox", "preserveaspectratio": "preserveAspectRatio"}

_WS_RE = re.compile(r"[ \t\u00a0]+")


@dataclass(frozen=True)
class HtmlImage:
    """``<img>`` 的登记（不下载、不解码位图）。"""

    kind: str          # data-svg / data-raster / remote
    alt: str
    src: str           # 原始地址（data URI 截断展示用 ``short``）
    svg: str = ""      # kind == data-svg 时的 SVG 原文


@dataclass(frozen=True)
class HtmlExtract:
    svgs: Tuple[str, ...]
    images: Tuple[HtmlImage, ...]
    summary_lines: Tuple[str, ...]
    unsupported: Tuple[str, ...]


@dataclass(frozen=True)
class HtmlRender:
    lines: Tuple[str, ...]
    widths: Tuple[int, ...]
    unsupported: Tuple[str, ...]
    summary_lines: Tuple[str, ...]
    graphics: int

    def text(self) -> str:
        return "\n".join(self.lines)


def _short(s: str, limit: int = 48) -> str:
    s = str(s or "")
    return s if len(s) <= limit else s[:limit] + "…"


def _start_tag(tag: str, attrs: Sequence[Tuple[str, Optional[str]]],
               self_closing: bool = False) -> str:
    """把 HTMLParser 的 (标签, 属性) 重写成合法 XML 起始标签。"""
    parts = []
    for k, v in attrs:
        if v is None:                 # 布尔属性在 XML 里非法，且 SVG 用不到
            continue
        key = _CANON_ATTR.get(k.lower(), k)
        parts.append("%s=%s" % (key, quoteattr(v)))
    body = "<" + tag
    if parts:
        body += " " + " ".join(parts)
    body += "/>" if self_closing else ">"
    return body


def _decode_data_uri(src: str) -> Tuple[str, str]:
    """返回 ``(mime, 文本内容)``；只处理文本形态（SVG）。"""
    header, sep, payload = str(src).partition(",")
    if not sep or not header.lower().startswith("data:"):
        raise ValueError("不是合法的 data URI")
    mime = header[5:].split(";")[0].strip().lower()
    if ";base64" in header.lower():
        raw = base64.b64decode(payload, validate=False)
        return mime, raw.decode("utf-8", "replace")
    return mime, urllib.parse.unquote(payload)


class _Collector(HTMLParser):
    """一次遍历：收 SVG、登记 img、攒文本摘要。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.svgs: List[str] = []
        self.images: List[HtmlImage] = []
        self.unsupported: List[str] = []
        self.parts: List[str] = []
        self._svg_stack: List[str] = []
        self._svg_buf: List[str] = []
        self._skip = 0

    # ── 标签 ──────────────────────────────────────────
    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag in _SKIP:
            self._skip += 1
            return
        if self._skip:
            return
        self._block_prefix(tag)
        if tag == "svg" or self._svg_stack:
            self._open_svg_tag(tag, attrs)
            return
        if tag == "img":
            self._img(attrs)

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        if self._skip or tag in _SKIP:
            return
        self._block_prefix(tag)
        if tag == "svg":
            if self._svg_stack:
                self._svg_buf.append(_start_tag(tag, attrs, True))
            else:
                self.svgs.append(_start_tag(tag, attrs, True))
            return
        if self._svg_stack:
            self._svg_buf.append(_start_tag(tag, attrs, True))
            return
        if tag == "img":
            self._img(attrs)

    def _block_prefix(self, tag):
        """块级标签在摘要里断行；列表与标题加轻量标记。"""
        if tag == "li":
            self.parts.append("\n- ")
        elif tag == "br":
            self.parts.append("\n")
        elif tag in _BLOCK:
            if len(tag) == 2 and tag[0] == "h" and tag[1] in "123456":
                self.parts.append("\n" + "#" * int(tag[1]) + " ")
            else:
                self.parts.append("\n")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in _SKIP:
            self._skip = max(0, self._skip - 1)
            return
        if self._skip:
            return
        if self._svg_stack:
            self._close_svg_tag(tag)
            return
        if tag in _BLOCK:
            self.parts.append("\n")

    # ── 文本 / 注释 ───────────────────────────────────
    def handle_data(self, data):
        if self._skip:
            return
        if self._svg_stack:
            self._svg_buf.append(escape(data))
        else:
            self.parts.append(data)

    def handle_comment(self, data):      # 注释无信息量，且可能破坏 XML
        return

    # ── SVG 缓冲 ──────────────────────────────────────
    def _open_svg_tag(self, tag, attrs):
        if tag in _VOID:
            self._svg_buf.append(_start_tag(tag, attrs, True))
            return
        self._svg_buf.append(_start_tag(tag, attrs))
        self._svg_stack.append(tag)

    def _close_svg_tag(self, tag):
        if tag not in self._svg_stack:
            return
        while self._svg_stack:
            top = self._svg_stack.pop()
            self._svg_buf.append("</" + top + ">")
            if top == tag:
                break
        if not self._svg_stack:
            self.svgs.append("".join(self._svg_buf))
            self._svg_buf = []

    def finalize(self):
        """收尾：未闭合的 SVG 按已收内容尽力渲染，并如实登记。"""
        if not self._svg_stack:
            return
        self.svgs.append("".join(self._svg_buf))
        self._svg_buf = []
        self._svg_stack = []
        self.unsupported.append("<svg>：标签未闭合（按已收内容渲染）")

    # ── <img> ────────────────────────────────────────
    def _img(self, attrs):
        d: Dict[str, str] = {k.lower(): (v or "") for k, v in attrs}
        src = d.get("src", "")
        alt = d.get("alt", "")
        if not src:
            self.unsupported.append("<img>：缺少 src（已跳过）")
            return
        low = src[:32].lower()
        if low.startswith("data:"):
            try:
                mime, text = _decode_data_uri(src)
            except (ValueError, TypeError) as e:
                self.unsupported.append("<img>：data URI 解码失败（%s）" % e)
                return
            if mime == "image/svg+xml":
                self.images.append(HtmlImage("data-svg", alt, "data:image/svg+xml", text))
                self.svgs.append(text)
            else:
                self.images.append(HtmlImage("data-raster", alt, "data:%s" % mime))
                self.unsupported.append(
                    "<img>：位图 data URI（%s）未解码（零第三方、无位图解码器）" % mime)
            return
        self.images.append(HtmlImage("remote", alt, src))
        self.unsupported.append("<img>：不抓取外部图片（%s）" % _short(src))


def _summary_lines(parts: Sequence[str]) -> Tuple[str, ...]:
    text = "".join(parts).replace("\r\n", "\n").replace("\r", "\n")
    out = []
    for raw in text.split("\n"):
        line = _WS_RE.sub(" ", raw).strip()
        if line:
            out.append(line)
    return tuple(out)


def extract(html_text) -> HtmlExtract:
    """解析 HTML：抽出可渲染 SVG、登记 img、生成文本摘要。"""
    parser = _Collector()
    parser.feed(str(html_text or ""))
    parser.close()
    parser.finalize()
    return HtmlExtract(
        svgs=tuple(parser.svgs),
        images=tuple(parser.images),
        summary_lines=_summary_lines(parser.parts),
        unsupported=tuple(parser.unsupported),
    )


def render_html(html_text, *, columns: int = 40, color: bool = True,
                text_fallback: bool = False,
                max_graphics: int = 4) -> HtmlRender:
    """HTML 渲染：文本摘要 + 逐个 SVG 半块图（或文本摘要降级）。"""
    ex = extract(html_text)
    cols = max(1, int(columns))
    lines = [W.trunc(line, cols) for line in ex.summary_lines]
    if lines:
        lines.append("")
    unsupported = list(ex.unsupported)
    graphics = 0
    for idx, svg_text in enumerate(ex.svgs, 1):
        if idx > max_graphics:
            unsupported.append("图形 #%d：超出 max_graphics=%d，未渲染"
                               % (idx, max_graphics))
            continue
        try:
            res = render_svg(svg_text, columns=cols, color=color,
                             text_fallback=text_fallback)
        except SvgError as e:
            unsupported.append("图形 #%d：SVG 解析失败（%s）" % (idx, e))
            continue
        lines.append("[图形 %d] %d×%d 像素"
                     % (idx, res.bitmap.width, res.bitmap.height))
        lines.extend(res.lines)
        lines.append("")
        unsupported.extend(res.unsupported)
        graphics += 1
    while lines and lines[-1] == "":
        lines.pop()
    if not lines:
        lines = ["（HTML 中没有可渲染的图形或文本）"]
    return HtmlRender(
        lines=tuple(lines),
        widths=blocks.row_widths(lines),
        unsupported=tuple(unsupported),
        summary_lines=ex.summary_lines,
        graphics=graphics,
    )

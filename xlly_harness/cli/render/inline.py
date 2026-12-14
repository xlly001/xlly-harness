# -*- coding: utf-8 -*-
"""行内 Markdown -> 样式片段，再渲染成带 ANSI 的字符串。

从 ``cli.body_render`` 原样下沉（2026-11-09 按职责拆分，行为逐字节不变）。
"""
from __future__ import annotations

import re

from .. import ui_spec as U

#: 顺序敏感：先匹配代码（反引号里不解析别的），再粗体，再斜体，再链接。
_INLINE_RE = re.compile(
    r"(?P<code>`[^`\n]+`)"
    r"|(?P<strong>\*\*[^*\n]+\*\*)"
    r"|(?P<strong2>__[^_\n]+__)"
    r"|(?P<strike>~~[^~\n]+~~)"
    r"|(?P<em>(?<![\w*])\*[^*\n]+\*(?!\*))"
    r"|(?P<em2>(?<![\w_])_[^_\n]+_(?![\w_]))"
    r"|(?P<link>\[[^\]\n]+\]\([^)\n]+\))"
    r"|(?P<url>https?://[^\s<>()\[\]{}]+)"
)

_URL_TAIL = ".,;:!?)]}>。，；：！？）"


def _merge(spans):
    """合并相邻同样式片段，减少 ANSI 数量。"""
    out = []
    for text, style, url in spans:
        if not text:
            continue
        if out and out[-1][1] == style and out[-1][2] == url:
            out[-1] = (out[-1][0] + text, style, url)
        else:
            out.append((text, style, url))
    return out


def inline_spans(text):
    """把一行文本拆成 [(文字, 样式, url)] 片段。

    样式取值：``text`` / ``strong`` / ``em`` / ``code`` / ``link`` /
    ``strike`` / ``url``。url 仅 link/url 两类有值。
    """
    text = str(text or "")
    spans = []
    pos = 0
    for m in _INLINE_RE.finditer(text):
        if m.start() > pos:
            spans.append((text[pos:m.start()], "text", None))
        tok = m.group(0)
        if m.group("code"):
            spans.append((tok[1:-1], "code", None))
        elif m.group("strong") or m.group("strong2"):
            spans.append((tok[2:-2], "strong", None))
        elif m.group("strike"):
            spans.append((tok[2:-2], "strike", None))
        elif m.group("em"):
            spans.append((tok[1:-1], "em", None))
        elif m.group("em2"):
            spans.append((tok[1:-1], "em", None))
        elif m.group("link"):
            mm = re.match(r"\[([^\]\n]+)\]\(([^)\n]+)\)$", tok)
            if mm:
                label, href = mm.group(1), mm.group(2).strip()
                spans.append((label, "link", href))
                # 不支持 OSC 8 的终端把地址显示出来；支持时可点击，这截由
                # render_spans 丢弃（在 inline_spans 里保留纯函数语义）。
                spans.append((" (%s)" % href, "url.raw", None))
            else:
                spans.append((tok, "text", None))
        elif m.group("url"):
            tail = ""
            url = tok
            while url and url[-1] in _URL_TAIL:
                tail = url[-1] + tail
                url = url[:-1]
            if url:
                spans.append((url, "url", url))
            if tail:
                spans.append((tail, "text", None))
        else:                                   # pragma: no cover
            spans.append((tok, "text", None))
        pos = m.end()
    if pos < len(text):
        spans.append((text[pos:], "text", None))
    return _merge(spans)


def _plain_spans(spans):
    return "".join(t for t, _s, _u in spans)


def render_spans(spans, base=None, base_bold=False):
    """把样式片段渲染成带 ANSI 的字符串。

    ``url`` = 裸链接（可见文本就是地址）；``link`` = Markdown 链接的显示文本；
    ``url.raw`` = 补充的 ``(地址)`` 片段，只在终端不支持 OSC 8 时显示。
    """
    osc = U.osc8_ok()
    out = []
    for text, style, url in spans:
        if not text:
            continue
        if style == "code":
            out.append(U.style(text, "inline.code"))
        elif style == "strong":
            out.append(U.style(text, base or "text.strong", bold=True))
        elif style == "em":
            out.append(U.style(text, base or "text", italic=True))
        elif style == "strike":
            out.append(U.style(text, "text.dim", strike=True))
        elif style == "link":
            out.append(U.hyperlink(url, text) if osc
                       else U.style(text, "link", underline=True))
        elif style == "url":
            out.append(U.hyperlink(url or text, text) if osc
                       else U.style(text, "link", underline=True))
        elif style == "url.raw":
            if not osc:
                out.append(U.style(text, "text.faint"))
        else:
            out.append(U.style(text, base or "text", bold=base_bold))
    return "".join(out)

"""路线 C：把字符帧落盘为 ``.svg`` / ``.html``，终端里只留一句摘要。

用途：当终端字体缺盲文字形、或需要把图表贴到浏览器/文档里时，
把**已经渲染好的字符帧**（含颜色）原样导出，避免再次解析数据。

实现要点：
- 纯标准库字符串拼接，不依赖第三方渲染器；
- HTML 版把 ANSI SGR 转成内联 ``<span style>``，保留前景/背景色；
- SVG 版把每个字符格写成 ``<rect>`` + ``<text>``，浏览器可直接打开；
- 所有文件按 UTF-8 无 BOM 写入，换行统一 ``\\n``。
"""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Iterator, Optional

from .canvas import Canvas, Color

_SGR_RE = re.compile(r"\x1b\[([0-9;]*)m")
_OTHER_CSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

_ANSI16_RGB: tuple[tuple[int, int, int], ...] = (
    (0, 0, 0),
    (128, 0, 0),
    (0, 128, 0),
    (128, 128, 0),
    (0, 0, 128),
    (128, 0, 128),
    (0, 128, 128),
    (192, 192, 192),
    (128, 128, 128),
    (255, 0, 0),
    (0, 255, 0),
    (255, 255, 0),
    (0, 0, 255),
    (255, 0, 255),
    (0, 255, 255),
    (255, 255, 255),
)

_CUBE_LEVELS = (0, 95, 135, 175, 215, 255)


def xterm256_rgb(index: int) -> tuple[int, int, int]:
    """256 色索引 → RGB。"""
    index = max(0, min(255, int(index)))
    if index < 16:
        return _ANSI16_RGB[index]
    if index < 232:
        value = index - 16
        return (
            _CUBE_LEVELS[value // 36],
            _CUBE_LEVELS[(value % 36) // 6],
            _CUBE_LEVELS[value % 6],
        )
    level = 8 + (index - 232) * 10
    return level, level, level


def _rgb_css(rgb: tuple[int, int, int]) -> str:
    return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"


def _apply_sgr(params: list[int], fg: Optional[tuple[int, int, int]], bg: Optional[tuple[int, int, int]]):
    """按 SGR 参数更新前景/背景色，返回新状态。"""
    index = 0
    while index < len(params):
        code = params[index]
        if code == 0:
            fg = bg = None
        elif code == 39:
            fg = None
        elif code == 49:
            bg = None
        elif 30 <= code <= 37:
            fg = _ANSI16_RGB[code - 30]
        elif 90 <= code <= 97:
            fg = _ANSI16_RGB[code - 90 + 8]
        elif 40 <= code <= 47:
            bg = _ANSI16_RGB[code - 40]
        elif 100 <= code <= 107:
            bg = _ANSI16_RGB[code - 100 + 8]
        elif code in (38, 48) and index + 1 < len(params):
            target_fg = code == 38
            kind = params[index + 1]
            if kind == 2 and index + 4 < len(params):
                rgb = (params[index + 2], params[index + 3], params[index + 4])
                if target_fg:
                    fg = rgb
                else:
                    bg = rgb
                index += 4
            elif kind == 5 and index + 2 < len(params):
                rgb = xterm256_rgb(params[index + 2])
                if target_fg:
                    fg = rgb
                else:
                    bg = rgb
                index += 2
        index += 1
    return fg, bg


def ansi_to_html(frame: str, title: str = "", lang: str = "zh") -> str:
    """把带 SGR 的字符帧转成独立 HTML 文档。"""
    parts: list[str] = []
    fg: Optional[tuple[int, int, int]] = None
    bg: Optional[tuple[int, int, int]] = None
    open_span = False
    cursor = 0

    def close_span() -> None:
        nonlocal open_span
        if open_span:
            parts.append("</span>")
            open_span = False

    for match in _SGR_RE.finditer(frame):
        text = frame[cursor:match.start()]
        if text:
            parts.append(html.escape(_OTHER_CSI_RE.sub("", text)))
        close_span()
        raw = match.group(1)
        params = [int(item) for item in raw.split(";") if item != ""] if raw else [0]
        fg, bg = _apply_sgr(params, fg, bg)
        style = []
        if fg is not None:
            style.append(f"color:{_rgb_css(fg)}")
        if bg is not None:
            style.append(f"background:{_rgb_css(bg)}")
        if style:
            parts.append(f'<span style="{";".join(style)}">')
            open_span = True
        cursor = match.end()

    tail = frame[cursor:]
    if tail:
        parts.append(html.escape(_OTHER_CSI_RE.sub("", tail)))
    close_span()

    safe_title = html.escape(title or ("终端字符图表" if lang != "en" else "Terminal character chart"))
    body = "".join(parts)
    return f"""<!DOCTYPE html>
<html lang="{'zh-CN' if lang != 'en' else 'en'}">
<head>
<meta charset="utf-8">
<title>{safe_title}</title>
<style>
  html, body {{ margin: 0; padding: 0; background: #101418; color: #e6edf3; }}
  pre {{
    margin: 0; padding: 16px 20px; white-space: pre; overflow: auto;
    font-family: "Cascadia Mono", Consolas, "DejaVu Sans Mono", "Noto Sans Mono CJK SC", monospace;
    font-size: 13px; line-height: 1.25; letter-spacing: 0;
  }}
</style>
</head>
<body><pre>{body}</pre></body>
</html>
"""


def frame_to_svg(canvas: Canvas, title: str = "", cell_w: int = 8, cell_h: int = 16) -> str:
    """把字符画布写成 SVG：每格一个 ``rect``（背景）+ ``text``（字形）。"""
    width = canvas.width * cell_w
    height = canvas.height * cell_h
    items: list[str] = []
    for y in range(canvas.height):
        for x in range(canvas.width):
            cell = canvas.get(x, y)
            if cell.wide_tail:
                continue
            span = 2 if _is_wide(cell.ch) else 1
            if cell.bg is not None:
                items.append(
                    f'<rect x="{x * cell_w}" y="{y * cell_h}" '
                    f'width="{span * cell_w}" height="{cell_h}" fill="{cell.bg.to_hex()}"/>'
                )
            if cell.ch and cell.ch != " ":
                fill = cell.fg.to_hex() if cell.fg is not None else "#e6edf3"
                items.append(
                    f'<text x="{x * cell_w + (span * cell_w) / 2:.1f}" y="{y * cell_h + cell_h * 0.8:.1f}" '
                    f'fill="{fill}">{html.escape(cell.ch)}</text>'
                )
    safe_title = html.escape(title or "terminal frame")
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" shape-rendering="crispEdges">\n'
        f"<title>{safe_title}</title>\n"
        f'<rect width="{width}" height="{height}" fill="#101418"/>\n'
        f'<g font-family="Cascadia Mono, Consolas, DejaVu Sans Mono, Noto Sans Mono CJK SC, monospace" '
        f'font-size="{int(cell_h * 0.78)}" text-anchor="middle">\n'
        + "\n".join(items)
        + "\n</g>\n</svg>\n"
    )


def _is_wide(char: str) -> bool:
    import unicodedata

    if not char:
        return False
    return unicodedata.east_asian_width(char) in ("W", "F")


def write_text(path: str | Path, content: str) -> Path:
    """UTF-8 无 BOM、``\\n`` 换行写入。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(content)
    return target


def export_frame_html(
    canvas: Canvas,
    path: str | Path,
    title: str = "",
    lang: str = "zh",
) -> Path:
    return write_text(path, ansi_to_html(canvas.to_ansi(), title=title, lang=lang))


def export_frame_svg(canvas: Canvas, path: str | Path, title: str = "") -> Path:
    return write_text(path, frame_to_svg(canvas, title=title))


def export_svg_source(svg_text: str, path: str | Path) -> Path:
    """原样保存 SVG 源文件（先校验是否能被本模块解析）。"""
    from .svg import parse_svg

    parse_svg(svg_text)
    return write_text(path, svg_text if svg_text.endswith("\n") else svg_text + "\n")


def summary_line(path: str | Path, kind: str = "svg", lang: str = "zh") -> str:
    """终端里只保留的一行摘要。"""
    if lang == "en":
        return f"Exported {kind.upper()}: {Path(path)} (terminal shows this summary only)"
    return f"已导出 {kind.upper()}：{Path(path)}（终端仅保留本行摘要）"

# -*- coding: utf-8 -*-
"""本包当前无生产调用方，仅测试覆盖。

终端内联图形渲染（四层分级降级）。

面向的问题
----------
「终端能显示 html 或者 svg 级别的图形化吗？」——能，但取决于终端。本包按
能力从高到低分层，任何一层失败都有下一层接住，绝不静默丢内容：

1. ``capability``：纯函数探测终端等级（Kitty / iTerm2 / Sixel / 真彩 / 纯文本），
   结论附带判定证据；
2. ``blocks``：RGB 位图 -> ``▀▄█`` 半块字符（一字符两像素行），输出逐行文本 +
   每行显式宽度，与 ``cli/widths.py`` 同一把尺子；
3. ``svg``：标准库 ``xml.etree`` 解析 SVG 子集（rect/circle/line/polyline/
   polygon/path 的 M/L/C/Z + fill/stroke/stroke-width），光栅化后交给 blocks；
   不支持的元素/属性进「未渲染清单」；
4. ``html``：标准库 ``html.parser`` 抽出内联 SVG 与 SVG data URI img，其余内容
   降级为文本摘要。

分级表（完整版见 ``capability.TIERS`` / ``capability.describe_tiers()``）
----------------------------------------------------------------------------
  kitty / iterm2 / sixel : 协议可用；帧内统一输出彩色半块（协议序列零宽，
                           不能按行裁切，留给全屏视图使用）
  truecolor              : 彩色半块（24 位 ANSI 双色）
  plain                  : 单色半块（无 ANSI）
  字形不可编码           : 结构化文本摘要（``blocks.describe``）——逐字形探测，
                           不看「是不是 UTF-8」；实测 ``cp936`` 缺 ``▀`` 会降级，
                           ``utf-8`` / ``gb18030`` / ``cp437`` 才全部通过

降级要让用户看见
----------------
``RenderResult.hint`` 带 ``(i18n key, 参数)``：key 固定为
``ENCODING_HINT_KEY``（``tui.gfx.encoding_unsupported``），参数 ``encoding`` /
``glyphs``。TUI 侧用 ``hint_once(hint, seen)`` 去重——同一编码只提示一次，
绝不刷屏；文案本体走 i18n，不在本包里硬编码。

用法::

    from xlly_harness.cli.gfx import render
    out = render(svg_text, columns=60, env={"COLORTERM": "truecolor"})
    print(out.text())          # out.lines / out.widths 交帧渲染裁切
    print(out.unsupported)     # 没画出来的元素，逐条可查
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from .. import widths as W
from . import blocks
from .blocks import Bitmap, BlockFrame, Color, Pixel, render_blocks
from .capability import (ENCODING_HINT_KEY, TIERS, Capability, Level, Tier,
                         degradation_hint, detect, describe_tiers, hint_once)
from .html import HtmlExtract, HtmlImage, HtmlRender, extract, render_html
from .svg import RasterResult, SvgError, SvgRender, rasterize, render_svg

__all__ = [
    "ENCODING_HINT_KEY", "TIERS", "Bitmap", "BlockFrame", "Capability", "Color",
    "HtmlExtract", "HtmlImage", "HtmlRender", "Level", "Pixel", "RasterResult",
    "RenderResult", "SvgError", "SvgRender", "Tier", "degradation_hint",
    "describe_tiers", "detect", "extract", "hint_once", "rasterize", "render",
    "render_blocks", "render_html", "render_svg",
]

_KINDS = ("auto", "svg", "html", "text")


@dataclass(frozen=True)
class RenderResult:
    """一次渲染的最终结果（文本帧 + 宽度 + 没渲染出来的东西）。"""

    kind: str
    level: Level
    evidence: Tuple[str, ...]
    lines: Tuple[str, ...]
    widths: Tuple[int, ...]
    unsupported: Tuple[str, ...]
    notes: Tuple[str, ...]
    #: 降级提示 ``(i18n key, {encoding, glyphs})``；没有降级时为 ``None``。
    hint: Optional[Tuple[str, dict]] = None

    def text(self) -> str:
        return "\n".join(self.lines)


def _kind_of(content) -> str:
    low = str(content or "")[:2000].lower()
    if "<html" in low or "<!doctype" in low:
        return "html"
    if "<svg" in low:
        return "svg"
    if "<" in low:
        return "html"
    return "text"


def _text_lines(content, columns: int) -> Tuple[Tuple[str, ...], Tuple[int, ...]]:
    lines = tuple(W.trunc(line.rstrip(), columns)
                  for line in str(content or "").splitlines() if line.strip())
    if not lines:
        lines = ("（空内容）",)
    return lines, blocks.row_widths(lines)


def render(content, *, kind: str = "auto", columns: int = 40,
           env: Optional[dict] = None, da1: Optional[str] = None,
           encoding: Optional[str] = None,
           color: Optional[bool] = None, max_graphics: int = 4) -> RenderResult:
    """按终端能力渲染 SVG / HTML / 纯文本。

    参数
    ----
    content   : SVG 源码、HTML 源码或纯文本。
    kind      : ``auto`` / ``svg`` / ``html`` / ``text``。
    columns   : 目标字符列数（半块图按此宽度光栅化）。
    env / da1 : 能力探测输入（测试注入；``None`` 时读 ``os.environ`` 快照）。
    encoding  : 输出编码名（生产侧可传 ``sys.stdout.encoding``）；半块可用性按
                该编码逐字形探测：``utf-8`` / ``gb18030`` / ``cp437`` 可用，
                ``cp936``（缺 ``▀``）与 ``cp1252`` 降级为文本摘要。
    color     : 是否出 ANSI；``None`` 时按能力探测结果决定。
    """
    if kind not in _KINDS:
        raise ValueError("kind 必须是 %s：%r" % ("/".join(_KINDS), kind))
    cap = detect(env, da1, encoding)
    k = _kind_of(content) if kind == "auto" else kind
    cols = max(1, int(columns))
    text_fallback = not cap.unicode_blocks
    use_color = cap.ansi_color if color is None else bool(color)
    notes = list(cap.notes)
    if text_fallback:
        notes.append("终端编码缺半块字形：跳过半块，输出结构化文本摘要")
    hint = degradation_hint(cap)

    if k == "svg":
        try:
            res = render_svg(content, columns=cols, color=use_color,
                             text_fallback=text_fallback)
        except SvgError as e:
            lines, widths = _text_lines("SVG 无法渲染：%s" % e, cols)
            return RenderResult(k, cap.level, cap.evidence, lines, widths, (),
                                tuple(notes), hint)
        notes.extend(res.warnings)
        return RenderResult(k, cap.level, cap.evidence, res.lines, res.widths,
                            res.unsupported, tuple(notes), hint)

    if k == "html":
        res = render_html(content, columns=cols, color=use_color,
                          text_fallback=text_fallback, max_graphics=max_graphics)
        return RenderResult(k, cap.level, cap.evidence, res.lines, res.widths,
                            res.unsupported, tuple(notes), hint)

    lines, widths = _text_lines(content, cols)
    return RenderResult(k, cap.level, cap.evidence, lines, widths, (), tuple(notes),
                        hint)

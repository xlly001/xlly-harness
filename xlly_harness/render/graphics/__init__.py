"""termgfx —— 可搬移的终端字符图形模块（纯标准库）。

模块边界（复制到主仓时整体搬走即可，无跨仓依赖）：

- ``canvas``：单元格画布、颜色降级、盲文（2×4）与半块（1×2）点阵后端；
- ``charts``：折线 / 柱状 / 散点 / 热力图，直接吃数据、不经过位图；
- ``svg``：SVG 子集解析与栅格化（矢量 → 字符点阵），路线 A 的新入口；
- ``caps``：终端图形能力探测（Sixel / Kitty / iTerm2），路线 B 只探测不依赖；
- ``export``：把字符帧落盘为 ``.svg`` / ``.html``，路线 C 的导出兜底。

设计约定：所有渲染都是「数据 → 文本帧」的纯函数，不写全局状态、不读环境以外的输入，
便于在 TUI 主渲染链里缓存与逐帧比对。
"""

from __future__ import annotations

from .canvas import (
    BRAILLE,
    HALF,
    BACKENDS,
    Backend,
    Canvas,
    Cell,
    Color,
    ColorMode,
    DotCanvas,
    char_width,
    dot_canvas,
    draw_line,
    fill_dots,
    plot_marker,
    render_dots,
    sgr_bg,
    sgr_fg,
    text_width,
)

__all__ = [
    "BRAILLE",
    "HALF",
    "BACKENDS",
    "Backend",
    "Canvas",
    "Cell",
    "Color",
    "ColorMode",
    "DotCanvas",
    "char_width",
    "dot_canvas",
    "draw_line",
    "fill_dots",
    "plot_marker",
    "render_dots",
    "sgr_bg",
    "sgr_fg",
    "text_width",
]

__version__ = "0.1.0"

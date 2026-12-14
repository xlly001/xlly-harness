"""wui：XLLY 全屏 TUI（纯 ANSI + Unicode，零依赖）。

两层适配里的第二层在这里：同一个程序在不同终端上怎么画。
  第 1 层「跑哪个程序」在 boot/bootstrap.py（termux → repl.py，桌面 → wui）。
  第 2 层「怎么画」在本包：screen.py 探测能力 → layout.py 排区 → renderer.py 出帧。

不引 curses / rich / textual，只用标准库 + ANSI 转义。
"""
from .screen import Capability, Screen, probe_capabilities
from .layout import Layout
from .renderer import Renderer, box, box_top, hline

__all__ = [
    "Capability",
    "Screen",
    "probe_capabilities",
    "Layout",
    "Renderer",
    "box",
    "box_top",
    "hline",
]
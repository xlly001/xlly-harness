# -*- coding: utf-8 -*-
"""半块字符渲染：RGB 位图 -> ``▀▄█`` 双色文本帧。

一个字符单元覆盖**两个像素行**：上半块 ``▀`` 画前景色（上像素），背景色画下
像素；上下同色时用 ``█`` 省掉背景色；只有一边有像素时用 ``▀`` / ``▄``。这是
无图形协议终端上分辨率最高、兼容性最好的近似（80 列 × 40 行像素 = 80×20 字符）。

约定
----
  · 像素是 ``(r, g, b)`` 或 ``None``（透明/无像素）；透明格渲染成空格；
  · 输出**逐行字符串 + 每行显式宽度**，宽度用 ``cli.widths.dw`` 现算，与帧
    渲染同一把尺子（半块字符是 East-Asian ``A`` 类，按 1 列计）；
  · ``color=False`` 时不出 ANSI，只保留单色剪影——这是 truecolor 不可用时的
    第一级降级；
  · 本模块不负责缩放。要适配列宽请在光栅化阶段定尺寸，或用 ``max_columns``
    直接裁切（裁切是「保左丢右」，不做插值，避免造出不存在的像素）。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional, Sequence, Tuple

from .. import widths as W

Color = Tuple[int, int, int]
Pixel = Optional[Color]

_RESET = "\x1b[0m"


def _color(p) -> Color:
    if not (isinstance(p, (tuple, list)) and len(p) == 3):
        raise ValueError("像素必须是 (r, g, b) 三元组或 None：%r" % (p,))
    out = []
    for c in p:
        if isinstance(c, bool) or not isinstance(c, int):
            raise ValueError("颜色分量必须是整数：%r" % (p,))
        if not 0 <= c <= 255:
            raise ValueError("颜色分量必须在 0..255：%r" % (p,))
        out.append(c)
    return (out[0], out[1], out[2])


def normalize_color(value) -> Color:
    """校验并归一化一个 RGB 三元组（包内其他模块复用，避免各写一份）。"""
    return _color(value)


@dataclass(frozen=True)
class Bitmap:
    """不可变 RGB 位图。``rows[y][x]``，原点在左上角。"""

    width: int
    height: int
    rows: Tuple[Tuple[Pixel, ...], ...]

    def __post_init__(self):
        if self.width <= 0 or self.height <= 0:
            raise ValueError("位图尺寸必须为正：%dx%d" % (self.width, self.height))
        if len(self.rows) != self.height:
            raise ValueError("行数 %d != height %d" % (len(self.rows), self.height))
        for y, row in enumerate(self.rows):
            if len(row) != self.width:
                raise ValueError("第 %d 行列数 %d != width %d"
                                 % (y, len(row), self.width))

    @classmethod
    def new(cls, width: int, height: int, fill: Pixel = None) -> "Bitmap":
        return cls(width, height,
                   tuple(tuple(fill for _ in range(width)) for _ in range(height)))

    @classmethod
    def from_rows(cls, rows: Iterable[Iterable[Pixel]]) -> "Bitmap":
        norm = []
        for row in rows:
            norm.append(tuple(None if p is None else _color(p) for p in row))
        if not norm:
            raise ValueError("位图至少要有一行")
        return cls(len(norm[0]), len(norm), tuple(norm))

    def at(self, x: int, y: int) -> Pixel:
        """取像素；越界返回 ``None``（渲染下半块时最后一行越界即「无像素」）。"""
        if 0 <= x < self.width and 0 <= y < self.height:
            return self.rows[y][x]
        return None

    def cropped(self, max_columns: Optional[int]) -> "Bitmap":
        if not max_columns or max_columns >= self.width:
            return self
        n = max(1, int(max_columns))
        return Bitmap(n, self.height, tuple(row[:n] for row in self.rows))

    def visible(self) -> int:
        """非透明像素数（文本摘要用）。"""
        return sum(1 for row in self.rows for p in row if p is not None)


@dataclass(frozen=True)
class BlockFrame:
    """渲染结果：逐行文本 + 每行显式宽度（供调用方按 widths 口径裁切）。"""

    lines: Tuple[str, ...]
    widths: Tuple[int, ...]
    columns: int
    pixel_width: int
    pixel_height: int
    color: bool

    def text(self) -> str:
        return "\n".join(self.lines)

    def __len__(self) -> int:
        return len(self.lines)


def _fg(c: Color) -> str:
    return "\x1b[38;2;%d;%d;%dm" % c


def _bg(c: Color) -> str:
    return "\x1b[48;2;%d;%d;%dm" % c


def _cell(top: Pixel, bottom: Pixel, color: bool) -> Tuple[str, bool]:
    """一个字符单元。返回 ``(片段, 是否含 ANSI)``。"""
    if top is None and bottom is None:
        return " ", False
    if not color:
        if top is not None and bottom is not None:
            return "█", False
        return ("▀" if top is not None else "▄"), False
    if top is None:
        return _fg(bottom) + "▄", True
    if bottom is None:
        return _fg(top) + "▀", True
    if top == bottom:
        return _fg(top) + "█", True
    return _fg(top) + _bg(bottom) + "▀", True


def render_blocks(bitmap: Bitmap, *, color: bool = True,
                  max_columns: Optional[int] = None) -> BlockFrame:
    """把位图渲染成半块字符帧（两像素行 -> 一字符行）。"""
    bmp = bitmap.cropped(max_columns)
    lines, widths = [], []
    for y in range(0, bmp.height, 2):
        buf = []
        used = False
        for x in range(bmp.width):
            seg, ansi = _cell(bmp.at(x, y), bmp.at(x, y + 1), color)
            buf.append(seg)
            used = used or ansi
        line = "".join(buf)
        if used:
            line += _RESET
        lines.append(line)
        widths.append(W.dw(line))       # 半块字符按 1 列计；这里量的是显示宽度
    return BlockFrame(
        lines=tuple(lines),
        widths=tuple(widths),
        columns=max(widths) if widths else 0,
        pixel_width=bmp.width,
        pixel_height=bmp.height,
        color=bool(color),
    )


def _hex(c: Color) -> str:
    return "#%02x%02x%02x" % c


def describe(bitmap: Bitmap, *, columns: int = 60) -> Tuple[str, ...]:
    """结构化文本摘要——半块也不可用时的最后一级降级。

    「图形 80×40 像素；不透明 37%；主色 #ff0000(28%)…」比一行
    「[图片无法显示]」有用得多，也便于用户回报实际内容。
    """
    total = bitmap.width * bitmap.height
    visible = bitmap.visible()
    if visible == 0:
        return ("图形：%d×%d 像素，全部透明" % (bitmap.width, bitmap.height),)
    hist = {}
    for row in bitmap.rows:
        for p in row:
            if p is not None:
                hist[p] = hist.get(p, 0) + 1
    top = sorted(hist.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    parts = ["%s(%d%%)" % (_hex(c), round(n * 100 / visible)) for c, n in top]
    return (
        "图形：%d×%d 像素；不透明 %d%%；主色 %s"
        % (bitmap.width, bitmap.height, round(visible * 100 / total),
           "、".join(parts)),
        "渲染降级：当前终端不可用半块图形，仅输出摘要",
    )


def fit(bitmap: Bitmap, columns: int,
        rows: Optional[int] = None) -> Bitmap:
    """最近邻缩放到目标字符网格（columns 列 × rows 字符行）。

    只做整数步长抽样，不做插值/抗锯齿：终端半块是「两个像素行」的硬约束，
    先缩到 ``columns × rows*2`` 再交给 ``render_blocks`` 才不会二次失真。
    """
    cols = max(1, int(columns))
    char_rows = max(1, int(rows)) if rows else max(1, bitmap.height // 2)
    pix_h = char_rows * 2
    if cols == bitmap.width and pix_h == bitmap.height:
        return bitmap
    out = []
    for y in range(pix_h):
        sy = min(bitmap.height - 1, y * bitmap.height // pix_h)
        src = bitmap.rows[sy]
        out.append(tuple(src[min(bitmap.width - 1, x * bitmap.width // cols)]
                         for x in range(cols)))
    return Bitmap(cols, pix_h, tuple(out))


def row_widths(lines: Sequence[str]) -> Tuple[int, ...]:
    """按 widths 口径逐行量宽（调用方自行拼帧时用）。"""
    return tuple(W.dw(line) for line in lines)

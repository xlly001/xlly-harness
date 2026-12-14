"""路线 B 的共享位图与 PNG 编码（纯标准库）。

三种真协议（Kitty / iTerm2 / Sixel）必须吃**同一份**内部结构，因此这里只做两件事：

1. ``Bitmap``：紧凑的 RGB 像素缓冲（``bytearray``），提供逐点/矩形写入与裁剪；
2. ``canvas_to_bitmap``：把已有的字符画布（``Canvas``）确定性栅格化为位图。

为什么从 ``Canvas`` 出发而不是从数据出发：``charts`` 已经把点阵（``DotCanvas``）
聚合进 ``Canvas``（盲文/半块字符），所以「字符画布 → 位图」这一条转换同时覆盖
柱状图、折线图、散点图与热力图，不需要每个编码器各写一套数据映射。

栅格化范围（诚实边界）：

- 盲文字符（U+2800..U+28FF）按 2×4 点还原为实心小方块，颜色取该格前景色；
- 半块字符 ``▀`` / ``▄`` / ``█`` 按其几何含义还原；
- 制表符（``─│┌┐└┘├┤┬┴┼`` 等）还原为 1 像素直线；
- 其余字符（ASCII / 中日韩文字）**不渲染**：纯标准库没有内嵌字体，硬画会
  把 "300" 与 "200" 画成同样的色块，比留空更误导。文字标签仍由终端里的
  文字表格承载，位图只负责图形本体。

PNG 编码器只写 ``IHDR`` / ``IDAT`` / ``IEND`` 三个块，不带时间戳，因此同一
位图两次编码逐字节相同（确定性是 off 判据与样张复现的前提）。
"""

from __future__ import annotations

import struct
import zlib
from typing import Optional, Tuple

from .canvas import BRAILLE_BITS, Canvas

RGB = Tuple[int, int, int]

#: 与工具卡/终端深色主题一致的默认底色。
DEFAULT_BG: RGB = (16, 20, 24)

#: 一个字符格默认按 8×16 像素栅格化（常见等宽字体度量）。
CELL_W = 8
CELL_H = 16

_BRAILLE_BASE = 0x2800
_HALF_TOP = "▀"
_HALF_BOTTOM = "▄"
_FULL_BLOCK = "█"

#: 制表符 → (左, 右, 上, 下) 四向连线。
_BOX_CONNECT: dict[str, tuple[int, int, int, int]] = {
    "─": (1, 1, 0, 0),
    "│": (0, 0, 1, 1),
    "┌": (0, 1, 0, 1),
    "┐": (1, 0, 0, 1),
    "└": (0, 1, 1, 0),
    "┘": (1, 0, 1, 0),
    "├": (0, 1, 1, 1),
    "┤": (1, 0, 1, 1),
    "┬": (1, 1, 0, 1),
    "┴": (1, 1, 1, 0),
    "┼": (1, 1, 1, 1),
    "╭": (0, 1, 0, 1),
    "╮": (1, 0, 0, 1),
    "╰": (0, 1, 1, 0),
    "╯": (1, 0, 1, 0),
}


class Bitmap:
    """RGB 位图：行优先、每像素 3 字节，无 alpha（终端底色由协议层决定）。"""

    __slots__ = ("width", "height", "data")

    def __init__(self, width: int, height: int, background: Optional[RGB] = DEFAULT_BG) -> None:
        if width <= 0 or height <= 0:
            raise ValueError(f"位图尺寸必须为正：{width}x{height}")
        self.width = int(width)
        self.height = int(height)
        self.data = bytearray(self.width * self.height * 3)
        if background is not None:
            self.fill_rect(0, 0, self.width, self.height, background)

    def inside(self, x: int, y: int) -> bool:
        return 0 <= x < self.width and 0 <= y < self.height

    def set_px(self, x: int, y: int, rgb: RGB) -> None:
        """写一个像素；越界静默忽略（与 ``Canvas.set`` 同策略）。"""
        if not self.inside(x, y):
            return
        offset = (y * self.width + x) * 3
        self.data[offset] = max(0, min(255, int(rgb[0])))
        self.data[offset + 1] = max(0, min(255, int(rgb[1])))
        self.data[offset + 2] = max(0, min(255, int(rgb[2])))

    def get_px(self, x: int, y: int) -> RGB:
        if not self.inside(x, y):
            raise IndexError(f"像素越界：({x}, {y})，位图 {self.width}x{self.height}")
        offset = (y * self.width + x) * 3
        return (self.data[offset], self.data[offset + 1], self.data[offset + 2])

    def fill_rect(self, x: int, y: int, width: int, height: int, rgb: RGB) -> None:
        left = max(0, int(x))
        top = max(0, int(y))
        right = min(self.width, int(x) + max(0, int(width)))
        bottom = min(self.height, int(y) + max(0, int(height)))
        if right <= left or bottom <= top:
            return
        row = bytes((max(0, min(255, int(rgb[0]))),
                     max(0, min(255, int(rgb[1]))),
                     max(0, min(255, int(rgb[2]))))) * (right - left)
        for yy in range(top, bottom):
            offset = (yy * self.width + left) * 3
            self.data[offset:offset + len(row)] = row

    def to_rgb_bytes(self) -> bytes:
        """裸 RGB 行优先字节（Kitty ``f=24`` 可用；本轮编码器走 PNG）。"""
        return bytes(self.data)

    def to_png(self, level: int = 9) -> bytes:
        return png_bytes(self.width, self.height, bytes(self.data), level=level)


def _chunk(tag: bytes, payload: bytes) -> bytes:
    crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)


def png_bytes(width: int, height: int, rgb_data: bytes, level: int = 9) -> bytes:
    """最小 PNG 编码器：8 位 / 真彩 / 无交错，确定性输出。"""
    if width <= 0 or height <= 0:
        raise ValueError(f"PNG 尺寸必须为正：{width}x{height}")
    stride = width * 3
    if len(rgb_data) != stride * height:
        raise ValueError(
            f"RGB 数据长度不匹配：{len(rgb_data)} != {stride * height}")
    raw = bytearray()
    for y in range(height):
        raw.append(0)                       # 过滤类型 0（None），不做行预测
        start = y * stride
        raw += rgb_data[start:start + stride]
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    body = zlib.compress(bytes(raw), level)
    return (b"\x89PNG\r\n\x1a\n"
            + _chunk(b"IHDR", header)
            + _chunk(b"IDAT", body)
            + _chunk(b"IEND", b""))


# ---------------------------------------------------------------------------
# 字符画布 → 位图
# ---------------------------------------------------------------------------


def _draw_braille(bmp: Bitmap, x0: int, y0: int, cw: int, ch: int, bits: int, rgb: RGB) -> None:
    dot_w = max(1, cw // 2)
    dot_h = max(1, ch // 4)
    for ry in range(4):
        for rx in range(2):
            if bits & BRAILLE_BITS[ry][rx]:
                bmp.fill_rect(x0 + rx * dot_w, y0 + ry * dot_h, dot_w, dot_h, rgb)


def _draw_box(bmp: Bitmap, x0: int, y0: int, cw: int, ch: int, ch_key: str, rgb: RGB) -> None:
    left, right, up, down = _BOX_CONNECT[ch_key]
    cx = x0 + cw // 2
    cy = y0 + ch // 2
    if left:
        bmp.fill_rect(x0, cy, cx - x0 + 1, 1, rgb)
    if right:
        bmp.fill_rect(cx, cy, x0 + cw - cx, 1, rgb)
    if up:
        bmp.fill_rect(cx, y0, 1, cy - y0 + 1, rgb)
    if down:
        bmp.fill_rect(cx, cy, 1, y0 + ch - cy, rgb)
    if not (left or right or up or down):   # 理论上不会发生，防御性兜底
        bmp.fill_rect(cx, cy, 1, 1, rgb)


def _draw_glyph(bmp: Bitmap, x0: int, y0: int, cw: int, ch: int, glyph: str, rgb: Optional[RGB]) -> None:
    """按字形语义还原一个字符格；文字字符不渲染（见模块说明）。"""
    if not glyph or glyph == " " or rgb is None:
        return
    code = ord(glyph)
    if _BRAILLE_BASE <= code <= _BRAILLE_BASE + 0xFF:
        _draw_braille(bmp, x0, y0, cw, ch, code - _BRAILLE_BASE, rgb)
        return
    if glyph == _HALF_TOP:
        bmp.fill_rect(x0, y0, cw, (ch + 1) // 2, rgb)
        return
    if glyph == _HALF_BOTTOM:
        top = ch // 2
        bmp.fill_rect(x0, y0 + top, cw, ch - top, rgb)
        return
    if glyph == _FULL_BLOCK:
        bmp.fill_rect(x0, y0, cw, ch, rgb)
        return
    if glyph in _BOX_CONNECT:
        _draw_box(bmp, x0, y0, cw, ch, glyph, rgb)


def canvas_to_bitmap(
    canvas: Canvas,
    *,
    cell_w: int = CELL_W,
    cell_h: int = CELL_H,
    background: Optional[RGB] = DEFAULT_BG,
) -> Bitmap:
    """把字符画布栅格化为 RGB 位图。

    每个字符格先铺自己的背景色（``cell.bg``），再按字形语义画前景墨点。
    宽字符尾格（``wide_tail``）不重复绘制。单元格尺寸必须为正。
    """
    if cell_w <= 0 or cell_h <= 0:
        raise ValueError(f"单元格尺寸必须为正：{cell_w}x{cell_h}")
    bmp = Bitmap(canvas.width * cell_w, canvas.height * cell_h, background)
    for cy in range(canvas.height):
        for cx in range(canvas.width):
            cell = canvas.get(cx, cy)
            if cell.wide_tail:
                continue
            x0 = cx * cell_w
            y0 = cy * cell_h
            if cell.bg is not None:
                bmp.fill_rect(x0, y0, cell_w, cell_h, (cell.bg.r, cell.bg.g, cell.bg.b))
            if cell.fg is None:
                continue
            _draw_glyph(bmp, x0, y0, cell_w, cell_h, cell.ch,
                        (cell.fg.r, cell.fg.g, cell.fg.b))
    return bmp

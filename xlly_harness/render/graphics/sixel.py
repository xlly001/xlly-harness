"""Sixel 编码：调色板量化 + 六像素带编码（纯标准库）。

Sixel 是「每条六像素高的横带、逐色位掩码」的位图协议：

- 引入序列 ``ESC P q``，结束 ``ESC \\``；
- 光栅属性 ``"1;1;<宽>;<高>``（1:1 像素比）；
- 调色板 ``#<索引>;2;<R>;<G>;<B>``，颜色分量是 0..100 的百分比；
- 每个色带内按颜色分别输出：``#<索引>`` + 每列一个 0x3F+6bit 的字符；
- ``$`` 回到本带左端（换下一种颜色），``-`` 进入下一条六像素带；
- 连续相同字符可用 ``!<次数><字符>`` 压缩。

量化用确定性的中位切分（median cut）：颜色集合按 RGB 排序、按加权中位数切分，
同一张图两次编码逐字节相同。为控制纯 Python 的耗时，建立调色板时对超大图按
固定步长抽样；映射阶段按「整幅图不同颜色数」缓存，图表类图片通常只有几十种色。
"""

from __future__ import annotations

from typing import Iterable, Optional, Sequence

from .raster import Bitmap, RGB

SIXEL_START = "\x1bPq"
SIXEL_END = "\x1b\\"

#: 建立调色板时最多采样多少个像素（超出按步长抽样）。
SAMPLE_LIMIT = 8192


def _distance(a: RGB, b: RGB) -> int:
    dr = a[0] - b[0]
    dg = a[1] - b[1]
    db = a[2] - b[2]
    return 2 * dr * dr + 4 * dg * dg + 3 * db * db


def _unique_colors(bitmap: Bitmap, limit: int = SAMPLE_LIMIT) -> list[tuple[RGB, int]]:
    """统计颜色频次；超过 ``limit`` 个像素时按固定步长抽样。"""
    total = bitmap.width * bitmap.height
    step = 1 if total <= limit else max(1, total // limit)
    data = bitmap.data
    counts: dict[RGB, int] = {}
    for index in range(0, total, step):
        offset = index * 3
        rgb = (data[offset], data[offset + 1], data[offset + 2])
        counts[rgb] = counts.get(rgb, 0) + 1
    return [(rgb, counts[rgb]) for rgb in sorted(counts)]


def _widest_channel(box: Sequence[tuple[RGB, int]]) -> int:
    ranges = []
    for channel in range(3):
        values = [rgb[channel] for rgb, _ in box]
        ranges.append(max(values) - min(values))
    best = 0
    for channel in range(1, 3):
        if ranges[channel] > ranges[best]:
            best = channel
    return best


def _average(box: Sequence[tuple[RGB, int]]) -> RGB:
    total = sum(count for _, count in box) or 1
    sums = [0, 0, 0]
    for rgb, count in box:
        for channel in range(3):
            sums[channel] += rgb[channel] * count
    return (sums[0] // total, sums[1] // total, sums[2] // total)


def _split_index(boxes: Sequence[Sequence[tuple[RGB, int]]]) -> int:
    """选「颜色跨度最大、且可分」的盒子切分；并列时取靠前者（确定性）。"""
    best_index = -1
    best_score = -1
    for index, box in enumerate(boxes):
        if len(box) < 2:
            continue
        score = _widest_channel(box) * 1000 + len(box)
        if score > best_score:
            best_score = score
            best_index = index
    return best_index


def build_palette(bitmap: Bitmap, max_colors: int = 256) -> list[RGB]:
    """生成不超过 ``max_colors`` 的调色板；颜色数不超限时原样返回。"""
    if max_colors < 2:
        raise ValueError(f"调色板至少需要 2 色：{max_colors}")
    unique = _unique_colors(bitmap)
    if len(unique) <= max_colors:
        return [rgb for rgb, _ in unique]
    boxes: list[list[tuple[RGB, int]]] = [unique]
    while len(boxes) < max_colors:
        index = _split_index(boxes)
        if index < 0:
            break
        box = boxes[index]
        channel = _widest_channel(box)
        ordered = sorted(box, key=lambda item: (item[0][channel], item[0]))
        total = sum(count for _, count in ordered)
        acc = 0
        cut = 1
        for pos, (_, count) in enumerate(ordered):
            acc += count
            if acc * 2 >= total:
                cut = min(len(ordered) - 1, pos + 1)
                break
        boxes[index:index + 1] = [ordered[:cut], ordered[cut:]]
    return [_average(box) for box in boxes]


def _nearest(rgb: RGB, palette: Sequence[RGB]) -> int:
    best_index = 0
    best_distance: Optional[int] = None
    for index, entry in enumerate(palette):
        distance = _distance(rgb, entry)
        if best_distance is None or distance < best_distance:
            best_distance = distance
            best_index = index
    return best_index


def quantize(bitmap: Bitmap, palette: Sequence[RGB]) -> list[list[int]]:
    """把每个像素映射到调色板索引；按颜色缓存，避免逐像素全表扫描。"""
    if not palette:
        raise ValueError("调色板为空")
    cache: dict[RGB, int] = {}
    data = bitmap.data
    rows: list[list[int]] = []
    for y in range(bitmap.height):
        row: list[int] = []
        for x in range(bitmap.width):
            offset = (y * bitmap.width + x) * 3
            rgb = (data[offset], data[offset + 1], data[offset + 2])
            index = cache.get(rgb)
            if index is None:
                index = _nearest(rgb, palette)
                cache[rgb] = index
            row.append(index)
        rows.append(row)
    return rows


def _rle(text: str) -> str:
    """Sixel 游程压缩：连续 4 个以上才值得写成 ``!n``。"""
    if not text:
        return ""
    out: list[str] = []
    start = 0
    length = len(text)
    while start < length:
        end = start + 1
        while end < length and text[end] == text[start]:
            end += 1
        run = end - start
        if run > 3:
            out.append(f"!{run}{text[start]}")
        else:
            out.append(text[start] * run)
        start = end
    return "".join(out)


def _band_color_text(rows: Sequence[Sequence[int]], color: int, width: int) -> str:
    """一条六像素带里，某颜色的位掩码串（去掉尾部空列）。"""
    chars: list[str] = []
    for x in range(width):
        bits = 0
        for dy, row in enumerate(rows):
            if row[x] == color:
                bits |= 1 << dy
        chars.append(chr(0x3F + bits))
    text = "".join(chars).rstrip("?")
    return text


def _palette_header(palette: Iterable[RGB]) -> list[str]:
    parts: list[str] = []
    for index, (r, g, b) in enumerate(palette):
        parts.append("#%d;2;%d;%d;%d" % (
            index, r * 100 // 255, g * 100 // 255, b * 100 // 255))
    return parts


def encode(bitmap: Bitmap, *, max_colors: int = 256) -> str:
    """把位图编码为一条完整 Sixel 序列。"""
    palette = build_palette(bitmap, max_colors)
    indices = quantize(bitmap, palette)
    width = bitmap.width
    height = bitmap.height
    parts = [SIXEL_START, '"1;1;%d;%d' % (width, height)]
    parts.extend(_palette_header(palette))
    for top in range(0, height, 6):
        band = indices[top:top + 6]
        used = sorted({index for row in band for index in row})
        for pos, color in enumerate(used):
            parts.append("#%d" % color)
            parts.append(_rle(_band_color_text(band, color, width)))
            if pos < len(used) - 1:
                parts.append("$")
        if top + 6 < height:
            parts.append("-")
    parts.append(SIXEL_END)
    return "".join(parts)

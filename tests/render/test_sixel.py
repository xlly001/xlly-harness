# -*- coding: utf-8 -*-
"""Sixel 编码器测试：调色板、六像素带、游程压缩与往返解码。"""

import re
import unittest

from xlly_harness.render.graphics import raster, sixel

PALETTE_DEF = re.compile(r"#(\d+);2;(\d+);(\d+);(\d+)")
COLOR_SELECT = re.compile(r"#(\d+)")


def _stripe_bitmap(width=7, height=9):
    """三色竖条：左红、中绿、右蓝，尺寸故意跨两条六像素带。"""
    bmp = raster.Bitmap(width, height, (0, 0, 0))
    bmp.fill_rect(0, 0, 2, height, (255, 0, 0))
    bmp.fill_rect(2, 0, 2, height, (0, 255, 0))
    bmp.fill_rect(4, 0, width - 4, height, (0, 0, 255))
    return bmp


def decode(sequence: str, width: int, height: int):
    """最小 Sixel 解码器（仅用于测试）：还原每个像素的调色板索引。"""
    assert sequence.startswith(sixel.SIXEL_START)
    assert sequence.endswith(sixel.SIXEL_END)
    body = sequence[len(sixel.SIXEL_START):-len(sixel.SIXEL_END)]
    body = re.sub(r'^"\d+;\d+;\d+;\d+', "", body)   # 去掉光栅属性
    grid = [[0] * width for _ in range(height)]
    color = 0
    x = 0
    band = 0
    index = 0
    while index < len(body):
        char = body[index]
        if char == "#":
            match = PALETTE_DEF.match(body, index)
            if match:
                index = match.end()
                continue
            match = COLOR_SELECT.match(body, index)
            color = int(match.group(1))
            index = match.end()
            continue
        if char == "!":
            match = re.match(r"!(\d+)(.)", body[index:])
            count = int(match.group(1))
            mask = ord(match.group(2)) - 0x3F
            for _ in range(count):
                _paint(grid, band, x, mask, color, height)
                x += 1
            index += len(match.group(0))
            continue
        if char == "$":
            x = 0
            index += 1
            continue
        if char == "-":
            x = 0
            band += 1
            index += 1
            continue
        if 0x3F <= ord(char) <= 0x7E:
            _paint(grid, band, x, ord(char) - 0x3F, color, height)
            x += 1
            index += 1
            continue
        index += 1
    return grid


def _paint(grid, band, x, mask, color, height):
    for bit in range(6):
        if mask & (1 << bit):
            y = band * 6 + bit
            if 0 <= y < height and 0 <= x < len(grid[0]):
                grid[y][x] = color


class SixelEncodeTest(unittest.TestCase):
    def test_structure(self):
        bmp = _stripe_bitmap()
        seq = sixel.encode(bmp)
        self.assertTrue(seq.startswith("\x1bPq"))
        self.assertTrue(seq.endswith("\x1b\\"))
        self.assertIn('"1;1;7;9', seq)
        self.assertEqual(len(PALETTE_DEF.findall(seq)), 3)   # 三条色铺满，底色不出现

    def test_roundtrip_matches_quantization(self):
        bmp = _stripe_bitmap()
        palette = sixel.build_palette(bmp)
        expected = sixel.quantize(bmp, palette)
        decoded = decode(sixel.encode(bmp), bmp.width, bmp.height)
        self.assertEqual(decoded, expected)

    def test_run_length_encoding_used(self):
        seq = sixel.encode(_stripe_bitmap())
        self.assertIn("!", seq)               # 纯色竖条必然出现长游程

    def test_deterministic(self):
        bmp = _stripe_bitmap()
        self.assertEqual(sixel.encode(bmp), sixel.encode(bmp))
        self.assertEqual(sixel.build_palette(bmp), sixel.build_palette(bmp))

    def test_max_colors_is_honored(self):
        bmp = raster.Bitmap(16, 16, (0, 0, 0))
        for y in range(16):
            for x in range(16):
                bmp.set_px(x, y, (x * 16, y * 16, (x * y) % 256))
        palette = sixel.build_palette(bmp, max_colors=4)
        self.assertEqual(len(palette), 4)

    def test_rejects_tiny_palette(self):
        with self.assertRaises(ValueError):
            sixel.build_palette(_stripe_bitmap(), max_colors=1)


if __name__ == "__main__":
    unittest.main(verbosity=2)

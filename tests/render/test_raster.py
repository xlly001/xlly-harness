# -*- coding: utf-8 -*-
"""共享位图与 PNG 编码测试（路线 B 的地基）。"""

import struct
import unittest
import zlib

from xlly_harness.render.graphics import raster
from xlly_harness.render.graphics.canvas import BRAILLE_BITS, Canvas, Color

BG = (10, 20, 30)
RED = Color(255, 0, 0)


def _png_header(data: bytes):
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    length = struct.unpack(">I", data[8:12])[0]
    assert data[12:16] == b"IHDR"
    payload = data[16:16 + length]
    width, height = struct.unpack(">II", payload[:8])
    return width, height, payload[8], payload[9]


class BitmapTest(unittest.TestCase):
    def test_fill_and_read_back(self):
        bmp = raster.Bitmap(3, 2, BG)
        self.assertEqual(bmp.get_px(0, 0), BG)
        bmp.set_px(1, 1, (1, 2, 3))
        self.assertEqual(bmp.get_px(1, 1), (1, 2, 3))
        self.assertEqual(bmp.to_rgb_bytes()[12:15], bytes((1, 2, 3)))   # 像素 (1,1)

    def test_out_of_range_is_ignored_on_write(self):
        bmp = raster.Bitmap(2, 2, BG)
        bmp.set_px(-1, 0, (9, 9, 9))
        bmp.set_px(2, 2, (9, 9, 9))
        self.assertEqual(bmp.get_px(0, 0), BG)
        with self.assertRaises(IndexError):
            bmp.get_px(2, 0)

    def test_fill_rect_clips(self):
        bmp = raster.Bitmap(4, 4, BG)
        bmp.fill_rect(-2, -2, 4, 4, (7, 7, 7))
        self.assertEqual(bmp.get_px(0, 0), (7, 7, 7))
        self.assertEqual(bmp.get_px(1, 1), (7, 7, 7))
        self.assertEqual(bmp.get_px(2, 2), BG)

    def test_rejects_bad_size(self):
        with self.assertRaises(ValueError):
            raster.Bitmap(0, 1)
        with self.assertRaises(ValueError):
            raster.Bitmap(1, -1)


class PngTest(unittest.TestCase):
    def test_header_and_determinism(self):
        bmp = raster.Bitmap(5, 3, (1, 2, 3))
        first = bmp.to_png()
        second = bmp.to_png()
        self.assertEqual(first, second)
        width, height, depth, color_type = _png_header(first)
        self.assertEqual((width, height, depth, color_type), (5, 3, 8, 2))
        self.assertIn(b"IEND", first)

    def test_pixel_bytes_survive_roundtrip(self):
        bmp = raster.Bitmap(2, 1, None)
        bmp.set_px(0, 0, (1, 2, 3))
        bmp.set_px(1, 0, (250, 251, 252))
        png = bmp.to_png()
        # IDAT 解压后是「过滤字节 + RGB 行」，逐字节核对像素。
        idat_at = png.index(b"IDAT")
        length = struct.unpack(">I", png[idat_at - 4:idat_at])[0]
        raw = zlib.decompress(png[idat_at + 4:idat_at + 4 + length])
        self.assertEqual(raw[0], 0)                      # 过滤类型 None
        self.assertEqual(raw[1:], bytes((1, 2, 3, 250, 251, 252)))

    def test_length_mismatch_raises(self):
        with self.assertRaises(ValueError):
            raster.png_bytes(2, 2, b"\x00" * 11)


class CanvasRasterTest(unittest.TestCase):
    def test_braille_dots_are_restored(self):
        bits = BRAILLE_BITS[0][0] | BRAILLE_BITS[3][1]
        canvas = Canvas(1, 1)
        canvas.set(0, 0, chr(0x2800 + bits), fg=RED)
        bmp = raster.canvas_to_bitmap(canvas, cell_w=8, cell_h=16, background=BG)
        self.assertEqual(bmp.get_px(0, 0), (255, 0, 0))
        self.assertEqual(bmp.get_px(4, 12), (255, 0, 0))   # 右下点
        self.assertEqual(bmp.get_px(4, 0), BG)             # 右上点未点亮

    def test_half_block_top(self):
        canvas = Canvas(1, 1)
        canvas.set(0, 0, "▀", fg=RED)
        bmp = raster.canvas_to_bitmap(canvas, cell_w=4, cell_h=8, background=BG)
        self.assertEqual(bmp.get_px(0, 0), (255, 0, 0))
        self.assertEqual(bmp.get_px(0, 7), BG)

    def test_box_drawing_vertical_line(self):
        canvas = Canvas(1, 1)
        canvas.set(0, 0, "│", fg=Color(0, 255, 0))
        bmp = raster.canvas_to_bitmap(canvas, cell_w=8, cell_h=16, background=BG)
        self.assertEqual(bmp.get_px(4, 8), (0, 255, 0))
        self.assertEqual(bmp.get_px(0, 8), BG)

    def test_text_is_not_rasterized(self):
        canvas = Canvas(1, 1)
        canvas.set(0, 0, "3", fg=RED)
        bmp = raster.canvas_to_bitmap(canvas, cell_w=8, cell_h=16, background=BG)
        colors = {bmp.get_px(x, y) for y in range(bmp.height) for x in range(bmp.width)}
        self.assertEqual(colors, {BG})

    def test_cell_background_is_painted(self):
        canvas = Canvas(1, 1)
        canvas.set(0, 0, " ", bg=Color(1, 2, 3))
        bmp = raster.canvas_to_bitmap(canvas, cell_w=2, cell_h=2, background=BG)
        self.assertEqual(bmp.get_px(1, 1), (1, 2, 3))

    def test_rejects_bad_cell_size(self):
        canvas = Canvas(1, 1)
        with self.assertRaises(ValueError):
            raster.canvas_to_bitmap(canvas, cell_w=0, cell_h=16)


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""Kitty graphics 编码器测试。"""

import unittest

from xlly_harness.render.graphics import kitty, raster


def _bitmap(width=10, height=12):
    bmp = raster.Bitmap(width, height, (0, 0, 0))
    bmp.fill_rect(0, 0, width // 2, height, (255, 0, 0))
    return bmp


class KittyEncodeTest(unittest.TestCase):
    def test_single_chunk_header(self):
        bmp = _bitmap()
        seq = kitty.encode(bmp)
        self.assertTrue(seq.startswith("\x1b_G"))
        self.assertTrue(seq.endswith("\x1b\\"))
        header = seq[:seq.index(";")]
        self.assertIn("a=T", header)
        self.assertIn("f=100", header)
        self.assertIn("t=d", header)
        self.assertIn("q=2", header)
        self.assertNotIn("m=", header)          # 单块不带 m
        self.assertEqual(seq.count("\x1b_G"), 1)

    def test_payload_roundtrip_is_png(self):
        bmp = _bitmap()
        seq = kitty.encode(bmp)
        self.assertEqual(kitty.decode_payload(seq), bmp.to_png())

    def test_chunking_marks_continuation(self):
        bmp = _bitmap(24, 24)
        seq = kitty.encode(bmp, chunk_size=40)
        self.assertGreater(seq.count("\x1b_G"), 1)
        self.assertIn(",m=1", seq)
        self.assertIn("\x1b_Gm=1;", seq)
        self.assertIn("\x1b_Gm=0;", seq)
        self.assertEqual(kitty.decode_payload(seq), bmp.to_png())
        # 只有首块带 a=T
        self.assertEqual(seq.count("a=T"), 1)

    def test_image_id_is_deterministic(self):
        bmp = _bitmap()
        self.assertEqual(kitty.image_id(bmp), kitty.image_id(bmp))
        other = _bitmap()
        other.set_px(0, 0, (1, 1, 1))
        self.assertNotEqual(kitty.image_id(bmp), kitty.image_id(other))

    def test_explicit_id_and_placement(self):
        bmp = _bitmap(16, 32)
        seq = kitty.encode(bmp, img_id=7, cell_w=8, cell_h=16)
        self.assertIn("i=7", seq)
        self.assertIn("c=2", seq)
        self.assertIn("r=2", seq)

    def test_cell_size_rounds_up(self):
        self.assertEqual(kitty.cell_size(_bitmap(9, 17), 8, 16), (2, 2))
        self.assertEqual(kitty.cell_size(_bitmap(8, 16), 8, 16), (1, 1))

    def test_rejects_bad_chunk_size(self):
        with self.assertRaises(ValueError):
            kitty.encode(_bitmap(), chunk_size=0)


if __name__ == "__main__":
    unittest.main(verbosity=2)

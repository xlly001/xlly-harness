# -*- coding: utf-8 -*-
"""iTerm2 inline image 编码器测试。"""

import base64
import unittest

from xlly_harness.render.graphics import iterm, raster


def _bitmap(width=8, height=16):
    bmp = raster.Bitmap(width, height, (0, 0, 0))
    bmp.set_px(0, 0, (255, 255, 255))
    return bmp


class ItermEncodeTest(unittest.TestCase):
    def test_structure_and_terminator(self):
        bmp = _bitmap()
        seq = iterm.encode(bmp)
        self.assertTrue(seq.startswith("\x1b]1337;File="))
        self.assertTrue(seq.endswith("\x07"))
        self.assertEqual(seq[seq.index(":"):].count(":"), 1)   # 参数与载荷只有一个分隔冒号

    def test_size_matches_png_length(self):
        bmp = _bitmap()
        seq = iterm.encode(bmp)
        params = seq[len("\x1b]1337;File="):seq.index(":")]
        fields = dict(item.split("=", 1) for item in params.split(";"))
        self.assertEqual(int(fields["size"]), len(bmp.to_png()))
        self.assertEqual(fields["inline"], "1")
        self.assertEqual(fields["preserveAspectRatio"], "1")

    def test_name_is_base64(self):
        seq = iterm.encode(_bitmap(), name="图.png")
        params = seq[len("\x1b]1337;File="):seq.index(":")]
        encoded = [item for item in params.split(";") if item.startswith("name=")][0]
        self.assertEqual(base64.b64decode(encoded[5:]).decode("utf-8"), "图.png")

    def test_payload_is_png(self):
        bmp = _bitmap()
        seq = iterm.encode(bmp)
        payload = seq[seq.index(":") + 1:-1]
        self.assertEqual(base64.b64decode(payload), bmp.to_png())

    def test_placement_in_cells(self):
        seq = iterm.encode(_bitmap(24, 40), cell_w=8, cell_h=16)
        params = seq[len("\x1b]1337;File="):seq.index(":")]
        fields = dict(item.split("=", 1) for item in params.split(";"))
        self.assertEqual(fields["width"], "3")
        self.assertEqual(fields["height"], "3")


if __name__ == "__main__":
    unittest.main(verbosity=2)

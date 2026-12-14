# -*- coding: utf-8 -*-
"""``off`` 硬判据：接入 B 路线前后，输出必须逐字节相同。

探针是**确定性**的：固定数据 + 固定宽度集合 + 固定环境，序列化成 JSON 后取
SHA256。不使用 stdout 哈希（带时间戳/终端宽度的输出同版本两次都不同），也不
依赖当前终端。

基线值 20135 字节 / ``bd4f36ff…`` 取自 B 路线开工**前**的工作树（2026-11-09），
开工后重跑仍相同，因此它是真正的「接入前」快照，而不是事后回填的数字。
"""

import hashlib
import json
import unittest

from xlly_harness.cli import tui_table_gfx
from xlly_harness.render.graphics import bridge

BASELINE_SHA256 = "bd4f36ff7dfbb7fdb356f45dd021583305ec460439079b526a0efe8b7df2f3fa"
BASELINE_BYTES = 20135

BLOCK = {
    "headers": ["m", "v"],
    "rows": [["1", "120.00"], ["2", "168.00"], ["3", "143.00"],
             ["4", "201.00"], ["5", "188.00"], ["6", "233.00"]],
    "aligns": [None, "right"],
    "title": "T",
    "note": "",
    "footer": "",
}

WIDTHS = (40, 60, 80, 100, 200)


def _probe():
    out = []
    for cols in WIDTHS:
        out.append(bridge.table_chart_lines(
            BLOCK, cols, mode="braille", color_mode="truecolor", use_color=True))
        out.append(bridge.table_chart_lines(
            BLOCK, cols, mode="braille", color_mode="truecolor", use_color=False))
        out.append(tui_table_gfx.table_graphics_lines(BLOCK, cols, mode="off"))
        out.append(tui_table_gfx.table_graphics_lines(BLOCK, cols, mode="auto", env={}))
    return json.dumps(out, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


class OffBytesTest(unittest.TestCase):
    def test_frame_probe_matches_pre_route_baseline(self):
        raw = _probe()
        self.assertEqual(len(raw), BASELINE_BYTES)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), BASELINE_SHA256)

    def test_off_produces_no_graphics_lines(self):
        for cols in WIDTHS:
            self.assertEqual(
                tui_table_gfx.table_graphics_lines(BLOCK, cols, mode="off"), [])

    def test_off_and_auto_without_protocol_are_identical(self):
        for cols in WIDTHS:
            off = tui_table_gfx.table_graphics_lines(BLOCK, cols, mode="off")
            auto = tui_table_gfx.table_graphics_lines(BLOCK, cols, mode="auto", env={})
            self.assertEqual(off, auto)

    def test_off_never_contains_escape_sequences(self):
        for cols in WIDTHS:
            for line in tui_table_gfx.table_graphics_lines(BLOCK, cols, mode="off"):
                self.assertNotIn("\x1b", line)

    def test_image_api_refuses_off_and_braille(self):
        self.assertIsNone(tui_table_gfx.table_image(BLOCK, 80, mode="off", env={}))
        self.assertIsNone(tui_table_gfx.table_image(
            BLOCK, 80, mode="braille", env={"KITTY_WINDOW_ID": "1"}))

    def test_image_api_returns_protocol_payload_when_auto_detects(self):
        result = tui_table_gfx.table_image(
            BLOCK, 80, mode="auto",
            env={"KITTY_WINDOW_ID": "1", "TERM": "xterm-kitty"})
        self.assertIsNotNone(result)
        self.assertEqual(result.backend, "kitty")
        self.assertTrue(result.payload.startswith("\x1b_G"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""图形化接入的硬契约：三态开关、数值列识别、窄屏降级、帧缓存。

这些用例不测「图画得好不好看」，只测**接进 TUI 后不许改变 off 行为**：
- off / auto（无图形协议）必须完全不产出图形行；
- braille 只在 ≥40 列且存在数值列时产出，且每行都带工具卡缩进；
- 窄屏、纯文本表、空表一律返回 None，交给调用方回退文字表格。
"""
import unittest

from xlly_harness.render.graphics import bridge, settings

BLOCK = {
    "headers": ["月份", "营收", "同比"],
    "rows": [["1月", "120.00", "12.5%"],
             ["2月", "168.00", "18.2%"],
             ["3月", "143.00", "-4.1%"],
             ["4月", "201.00", "22.0%"],
             ["5月", "188.00", "6.4%"],
             ["6月", "233.00", "15.9%"]],
    "aligns": [None, "right", "right"],
    "title": "上半年的营收",
    "note": "",
    "footer": "",
}


class SettingsTest(unittest.TestCase):
    def test_default_is_off(self):
        self.assertEqual(settings.DEFAULT_MODE, "off")
        self.assertFalse(settings.is_enabled(env={}))

    def test_unknown_value_falls_back_to_off(self):
        for bad in ("", "on", None, "braille!"):
            self.assertEqual(settings.normalize(bad), "off", bad)
        # 大小写与首尾空白属于可接受的书写差异，不当作未知值。
        self.assertEqual(settings.normalize(" Braille "), "braille")

    def test_off_and_braille(self):
        self.assertFalse(settings.is_enabled("off", {}))
        self.assertTrue(settings.is_enabled("braille", {}))

    def test_auto_needs_graphics_protocol(self):
        self.assertFalse(settings.is_enabled("auto", {}))
        self.assertFalse(settings.is_enabled("auto", {"TERM": "xterm-256color"}))
        self.assertTrue(settings.is_enabled("auto", {"TERM_PROGRAM": "iTerm.app"}))
        self.assertTrue(settings.is_enabled("auto", {"KITTY_WINDOW_ID": "1"}))

    def test_backend_name(self):
        self.assertEqual(settings.backend("off", {}), "")
        self.assertEqual(settings.backend("braille", {}), "braille")


class PickSeriesTest(unittest.TestCase):
    def test_picks_first_numeric_column_and_text_labels(self):
        labels, values = bridge.pick_series(BLOCK)
        self.assertEqual(labels, ["1月", "2月", "3月", "4月", "5月", "6月"])
        self.assertEqual([v for v in values], [120.0, 168.0, 143.0, 201.0, 188.0, 233.0])

    def test_text_only_table_has_no_series(self):
        block = {"headers": ["名字"], "rows": [["甲"], ["乙"], ["丙"]]}
        self.assertIsNone(bridge.pick_series(block))

    def test_too_few_rows(self):
        self.assertIsNone(bridge.pick_series({"rows": [["1月", "120"]]}))
        self.assertIsNone(bridge.pick_series({}))

    def test_missing_values_are_skipped_but_ratio_enforced(self):
        block = {"rows": [["1月", "1"], ["2月", "-"], ["3月", "3"], ["4月", "4"]]}
        labels, values = bridge.pick_series(block)
        self.assertEqual(values, [1.0, None, 3.0, 4.0])
        self.assertEqual(labels, ["1月", "2月", "3月", "4月"])
        # 有效值占比不足 60% 时整列放弃。
        sparse = {"rows": [["1月", "1"], ["2月", "-"], ["3月", "3"], ["4月", "--"]]}
        self.assertIsNone(bridge.pick_series(sparse))

    def test_control_chars_are_stripped_from_labels(self):
        block = {"rows": [["1\x1b[31m月", "1"], ["2月", "2"]]}
        labels, _ = bridge.pick_series(block)
        self.assertNotIn("\x1b", labels[0])


class TableChartLinesTest(unittest.TestCase):
    def test_off_and_auto_emit_nothing(self):
        self.assertIsNone(bridge.table_chart_lines(BLOCK, 100, mode="off"))
        self.assertIsNone(bridge.table_chart_lines(BLOCK, 100, mode="auto", env={}))

    def test_braille_emits_indented_lines(self):
        lines = bridge.table_chart_lines(BLOCK, 100, mode="braille", use_color=False)
        self.assertTrue(lines)
        self.assertTrue(all(ln.startswith(bridge.INDENT) for ln in lines))
        self.assertNotIn("\x1b", "\n".join(lines))

    def test_width_follows_real_columns_and_caps_at_80(self):
        narrow = bridge.table_chart_lines(BLOCK, 60, mode="braille", use_color=False)
        wide = bridge.table_chart_lines(BLOCK, 200, mode="braille", use_color=False)
        self.assertLessEqual(max(len(ln) for ln in narrow),
                             max(len(ln) for ln in wide))
        self.assertLessEqual(max(len(ln) for ln in wide), 80)

    def test_narrow_screen_falls_back(self):
        self.assertIsNone(
            bridge.table_chart_lines(BLOCK, bridge.MIN_COLS - 1, mode="braille"))

    def test_cache_returns_equal_copy(self):
        first = bridge.table_chart_lines(BLOCK, 100, mode="braille", use_color=False)
        second = bridge.table_chart_lines(BLOCK, 100, mode="braille", use_color=False)
        self.assertEqual(first, second)
        self.assertIsNot(first, second)
        second.append("mutated")
        third = bridge.table_chart_lines(BLOCK, 100, mode="braille", use_color=False)
        self.assertEqual(first, third)

    def test_unknown_color_mode_returns_none(self):
        self.assertIsNone(bridge.table_chart_lines(
            BLOCK, 100, mode="braille", color_mode="not-a-mode"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

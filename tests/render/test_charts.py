"""四类图表绘制器测试：轴范围、负值、缺值、空数据、单点。"""

import math
import unittest

from xlly_harness.render.graphics.canvas import BRAILLE, HALF, Color
from xlly_harness.render.graphics.charts import (
    BAR_NEG,
    BAR_POS,
    GRID,
    SCATTER,
    _x_to_dot,
    _y_to_dot,
    bar_chart,
    heatmap_chart,
    inner_ticks,
    line_chart,
    line_segments,
    nice_range,
    scatter_chart,
)


class NiceRangeTest(unittest.TestCase):
    def test_basic(self) -> None:
        low, high, step = nice_range(3, 97)
        self.assertEqual((low, high, step), (0.0, 100.0, 20.0))

    def test_negative(self) -> None:
        low, high, step = nice_range(-3, 5)
        self.assertEqual(step, 2.0)
        self.assertLessEqual(low, -3)
        self.assertGreaterEqual(high, 5)

    def test_flat_range_is_expanded(self) -> None:
        low, high, step = nice_range(5, 5)
        self.assertLess(low, 5)
        self.assertGreater(high, 5)
        self.assertGreater(step, 0)
        low, high, _ = nice_range(0, 0)
        self.assertLess(low, 0)
        self.assertGreater(high, 0)

    def test_inner_ticks(self) -> None:
        self.assertEqual(inner_ticks(1, 12, 6), [2, 4, 6, 8, 10, 12])

    def test_nan_falls_back(self) -> None:
        low, high, step = nice_range(math.nan, 5)
        self.assertEqual((low, high, step), (0.0, 1.0, 0.2))


class LineChartTest(unittest.TestCase):
    def test_basic_frame(self) -> None:
        result = line_chart(
            [(0, 1), (1, 3), (2, 2)],
            width=60,
            height=14,
            title="t",
            x_label="x",
            y_label="y",
        )
        self.assertGreater(result.dots.count_dots(), 0)
        text = result.canvas.to_plain()
        self.assertIn("│", text)
        self.assertIn("─", text)
        self.assertIn("└", text)
        self.assertIn("t", text)

    def test_missing_value_creates_gap(self) -> None:
        result = line_chart(
            [(0, 0), (1, 1), (2, None), (3, 0)],
            width=60,
            height=14,
            backend=BRAILLE,
            x_range=(0, 3),
            y_range=(-1, 1),
        )
        dot_width = result.dots.width
        x1 = _x_to_dot(1, 0, 3, dot_width)
        x3 = _x_to_dot(3, 0, 3, dot_width)
        # 缺值两侧之外的大片区域必须没有任何点
        for gx in range(x1 + 4, x3 - 3):
            for gy in range(result.dots.height):
                color, _ = result.dots.get_dot(gx, gy)
                self.assertIsNone(color, f"缺值区间 ({gx}, {gy}) 不应有点")

    def test_empty_data(self) -> None:
        result = line_chart([], width=60, height=14, empty_text="no data")
        self.assertTrue(result.dots.is_empty())
        self.assertIn("no data", result.canvas.to_plain())

    def test_single_point(self) -> None:
        result = line_chart([(5, 5)], width=60, height=14)
        self.assertGreater(result.dots.count_dots(), 0)
        self.assertLess(result.x_range[0], 5)
        self.assertGreater(result.x_range[1], 5)
        self.assertLess(result.y_range[0], 5)
        self.assertGreater(result.y_range[1], 5)

    def test_segments(self) -> None:
        segments = line_segments([(0, 1), (1, None), (2, 2), (3, 3), (4, None)])
        self.assertEqual(len(segments), 2)
        self.assertEqual(segments[0], [(0, 1)])
        self.assertEqual(segments[1], [(2, 2), (3, 3)])


class BarChartTest(unittest.TestCase):
    def test_negative_and_zero_baseline(self) -> None:
        result = bar_chart(["A", "B"], [5, -3], width=60, height=14)
        zero_dot = _y_to_dot(0, *result.y_range, result.dots.height)
        above = {
            color
            for _, y, color, _ in result.dots.iter_set_dots()
            if y < zero_dot
        }
        below = {
            color
            for _, y, color, _ in result.dots.iter_set_dots()
            if y > zero_dot
        }
        self.assertIn(BAR_POS, above)
        self.assertIn(BAR_NEG, below)
        # 最右侧不属于任何柱子，零基线应保持可见
        color, _ = result.dots.get_dot(result.dots.width - 1, zero_dot)
        self.assertEqual(color, GRID)

    def test_all_zero(self) -> None:
        result = bar_chart(["A", "B"], [0, 0], width=60, height=14)
        self.assertGreater(result.dots.count_dots(), 0)
        self.assertLess(result.y_range[0], 0)
        self.assertGreater(result.y_range[1], 0)

    def test_empty(self) -> None:
        result = bar_chart([], [], width=60, height=14, empty_text="no data")
        self.assertTrue(result.dots.is_empty())
        self.assertIn("no data", result.canvas.to_plain())

    def test_length_mismatch(self) -> None:
        with self.assertRaises(ValueError):
            bar_chart(["A"], [1, 2])


class ScatterChartTest(unittest.TestCase):
    def test_overlap_brightens(self) -> None:
        result = scatter_chart(
            [(5, 5), (5, 5)],
            width=60,
            height=14,
            x_range=(0, 10),
            y_range=(0, 10),
        )
        dot_x = _x_to_dot(5, 0, 10, result.dots.width)
        dot_y = _y_to_dot(5, 0, 10, result.dots.height)
        color, hits = result.dots.get_dot(dot_x, dot_y)
        self.assertEqual(hits, 2)
        self.assertNotEqual(color, SCATTER)

    def test_single_point(self) -> None:
        result = scatter_chart(
            [(5, 5)],
            width=60,
            height=14,
            x_range=(0, 10),
            y_range=(0, 10),
        )
        dot_x = _x_to_dot(5, 0, 10, result.dots.width)
        dot_y = _y_to_dot(5, 0, 10, result.dots.height)
        color, hits = result.dots.get_dot(dot_x, dot_y)
        self.assertEqual(hits, 1)
        self.assertEqual(color, SCATTER)

    def test_empty(self) -> None:
        result = scatter_chart([], width=60, height=14, empty_text="no data")
        self.assertTrue(result.dots.is_empty())
        self.assertIn("no data", result.canvas.to_plain())


class HeatmapChartTest(unittest.TestCase):
    def test_colors_labels_and_legend(self) -> None:
        result = heatmap_chart(
            [[0, 50], [100, 25]],
            row_labels=["a", "b"],
            col_labels=["x", "y"],
            width=48,
            height=10,
        )
        colors = {color for _, _, color, _ in result.dots.iter_set_dots()}
        self.assertIn(Color(30, 62, 138), colors)  # 0.0 端
        self.assertIn(Color(228, 74, 58), colors)  # 1.0 端

        text = result.canvas.to_plain()
        self.assertIn("a", text)
        self.assertIn("x", text)
        self.assertIn("100", text)

        legend_row = 9
        gradient_cells = sum(
            1 for x in range(48) if result.canvas.get(x, legend_row).bg is not None
        )
        self.assertGreater(gradient_cells, 10)

    def test_empty(self) -> None:
        result = heatmap_chart([[]], width=48, height=10, empty_text="no data")
        self.assertTrue(result.dots.is_empty())
        self.assertIn("no data", result.canvas.to_plain())

    def test_vmin_vmax(self) -> None:
        result = heatmap_chart(
            [[0, 10]],
            width=48,
            height=10,
            vmin=0,
            vmax=20,
        )
        self.assertEqual(result.y_range, (0.0, 20.0))


class BackendComparisonTest(unittest.TestCase):
    def test_braille_vs_half(self) -> None:
        data = [(0, 1), (1, 4), (2, 2), (3, 5)]
        braille = line_chart(data, width=60, height=14, backend=BRAILLE)
        half = line_chart(data, width=60, height=14, backend=HALF)

        braille_chars = set("".join(braille.plot_rows()))
        half_chars = set("".join(half.plot_rows()))
        self.assertTrue(
            any(0x2800 <= ord(ch) <= 0x28FF for ch in braille_chars if ch),
            "盲文后端应输出 U+2800–28FF 字符",
        )
        self.assertTrue(half_chars & {"▀", "▄", "█"}, "半块后端应输出 ▀▄█")
        self.assertEqual(braille.plot_box, half.plot_box)
        self.assertEqual(braille.dots.width, braille.plot_box[2] * 2)
        self.assertEqual(half.dots.width, half.plot_box[2])

    def test_three_color_modes_emit_expected_sgr(self) -> None:
        truecolor = line_chart([(0, 1), (1, 2)], width=50, height=12, mode="truecolor")
        ansi256 = line_chart([(0, 1), (1, 2)], width=50, height=12, mode="256")
        ansi16 = line_chart([(0, 1), (1, 2)], width=50, height=12, mode="16")

        self.assertIn("\x1b[38;2;", truecolor.canvas.to_ansi())
        self.assertIn("\x1b[38;5;", ansi256.canvas.to_ansi())
        self.assertNotIn("\x1b[38;2;", ansi16.canvas.to_ansi())
        self.assertIn("\x1b[9", ansi16.canvas.to_ansi())


if __name__ == "__main__":
    unittest.main()

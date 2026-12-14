"""单元格画布 / 点阵后端测试。"""

import unittest

from xlly_harness.render.graphics.canvas import (
    BRAILLE,
    HALF,
    Canvas,
    Color,
    ColorMode,
    DotCanvas,
    char_width,
    dot_canvas,
    render_dots,
    sgr_bg,
    sgr_fg,
    text_width,
    to_ansi16,
    to_ansi256,
)


class ColorTest(unittest.TestCase):
    def test_clamp_and_mix(self) -> None:
        color = Color(300, -5, 128)
        self.assertEqual((color.r, color.g, color.b), (255, 0, 128))
        mixed = Color(0, 0, 0).mix(Color(100, 200, 50), 0.5)
        self.assertEqual((mixed.r, mixed.g, mixed.b), (50, 100, 25))

    def test_ansi256(self) -> None:
        self.assertEqual(to_ansi256(Color(255, 0, 0)), 196)
        # 128 灰正好落在灰阶 244 上，比 6x6x6 立方更近
        self.assertEqual(to_ansi256(Color(128, 128, 128)), 244)

    def test_ansi16(self) -> None:
        self.assertEqual(to_ansi16(Color(255, 0, 0)), 9)
        self.assertEqual(to_ansi16(Color(0, 0, 0)), 0)
        self.assertEqual(to_ansi16(Color(255, 255, 255)), 15)

    def test_sgr_three_modes(self) -> None:
        red = Color(255, 0, 0)
        self.assertEqual(sgr_fg(red, "truecolor"), "\x1b[38;2;255;0;0m")
        self.assertEqual(sgr_fg(red, "256"), "\x1b[38;5;196m")
        self.assertEqual(sgr_fg(red, "16"), "\x1b[91m")
        self.assertEqual(sgr_bg(red, "16"), "\x1b[101m")
        self.assertEqual(sgr_fg(None, "truecolor"), "\x1b[39m")
        self.assertEqual(sgr_bg(None, "truecolor"), "\x1b[49m")

    def test_mode_coerce(self) -> None:
        self.assertIs(ColorMode.coerce("24bit"), ColorMode.TRUECOLOR)
        self.assertIs(ColorMode.coerce("8bit"), ColorMode.ANSI256)
        with self.assertRaises(ValueError):
            ColorMode.coerce("orange")


class CanvasTest(unittest.TestCase):
    def test_set_get(self) -> None:
        canvas = Canvas(4, 2)
        fg, bg = Color(1, 2, 3), Color(4, 5, 6)
        canvas.set(1, 0, "A", fg=fg, bg=bg)
        self.assertEqual(canvas.at(1, 0), ("A", fg, bg))
        self.assertEqual(canvas.get(0, 0).ch, " ")

    def test_out_of_bounds(self) -> None:
        canvas = Canvas(2, 2)
        with self.assertRaises(IndexError):
            canvas.get(2, 0)
        canvas.set(9, 9, "X")  # 越界写入静默忽略

    def test_wide_char_columns(self) -> None:
        canvas = Canvas(6, 1)
        used = canvas.put_text(0, 0, "月A")
        self.assertEqual(used, 3)
        self.assertEqual(canvas.get(0, 0).ch, "月")
        self.assertTrue(canvas.get(1, 0).wide_tail)
        self.assertEqual(canvas.get(2, 0).ch, "A")
        self.assertEqual(canvas.row_text(0).rstrip(), "月A")
        self.assertEqual(text_width("月A"), 3)
        self.assertEqual(char_width("A"), 1)

    def test_wide_char_at_right_edge_becomes_space(self) -> None:
        canvas = Canvas(3, 1)
        canvas.put_text(2, 0, "月")
        self.assertEqual(canvas.get(2, 0).ch, " ")

    def test_ansi_coalescing_and_reset(self) -> None:
        canvas = Canvas(3, 1)
        red = Color(255, 0, 0)
        for x in range(3):
            canvas.set(x, 0, "x", fg=red)
        ansi = canvas.to_ansi()
        self.assertEqual(ansi.count("\x1b[38;2;255;0;0m"), 1)
        self.assertEqual(ansi.count("\x1b[0m"), 1)
        self.assertTrue(ansi.endswith("\x1b[0m"))

    def test_fg_restored_to_default(self) -> None:
        canvas = Canvas(2, 1)
        canvas.set(0, 0, "A", fg=Color(255, 0, 0))
        canvas.set(1, 0, "B")
        ansi = canvas.to_ansi()
        self.assertIn("\x1b[39m", ansi)

    def test_blit(self) -> None:
        source = Canvas(2, 1, mode="16")
        source.set(0, 0, "X", fg=Color(255, 0, 0))
        target = Canvas(4, 2)
        target.blit(source, 1, 1)
        self.assertEqual(target.get(1, 1).ch, "X")
        self.assertEqual(target.get(1, 1).fg, Color(255, 0, 0))


class DotCanvasTest(unittest.TestCase):
    def test_braille_bit_mapping(self) -> None:
        cases = {
            (0, 0): 0x01,  # 左上 → 点 1
            (1, 0): 0x08,  # 右上 → 点 4
            (0, 3): 0x40,  # 左下 → 点 7
            (1, 3): 0x80,  # 右下 → 点 8
        }
        for (x, y), bit in cases.items():
            dots = DotCanvas(1, 1, 2, 4)
            dots.set_dot(x, y, Color(255, 255, 255))
            canvas = render_dots(dots, BRAILLE, "truecolor")
            self.assertEqual(canvas.get(0, 0).ch, chr(0x2800 + bit))

    def test_braille_full_cell(self) -> None:
        dots = DotCanvas(1, 1, 2, 4)
        for y in range(4):
            for x in range(2):
                dots.set_dot(x, y, Color(0, 255, 0))
        canvas = render_dots(dots, BRAILLE)
        self.assertEqual(canvas.get(0, 0).ch, chr(0x28FF))

    def test_empty_cell_uses_space(self) -> None:
        dots = DotCanvas(2, 1, 2, 4)
        canvas = render_dots(dots, BRAILLE)
        self.assertEqual(canvas.get(0, 0).ch, " ")
        self.assertEqual(canvas.get(1, 0).ch, " ")

    def test_half_block_variants(self) -> None:
        white = Color(255, 255, 255)
        red = Color(255, 0, 0)

        dots = DotCanvas(1, 1, 1, 2)
        dots.set_dot(0, 0, white)
        self.assertEqual(render_dots(dots, HALF).get(0, 0).ch, "▀")

        dots = DotCanvas(1, 1, 1, 2)
        dots.set_dot(0, 1, white)
        self.assertEqual(render_dots(dots, HALF).get(0, 0).ch, "▄")

        dots = DotCanvas(1, 1, 1, 2)
        dots.set_dot(0, 0, white)
        dots.set_dot(0, 1, white)
        self.assertEqual(render_dots(dots, HALF).get(0, 0).ch, "█")

        dots = DotCanvas(1, 1, 1, 2)
        dots.set_dot(0, 0, red)
        dots.set_dot(0, 1, white)
        cell = render_dots(dots, HALF).get(0, 0)
        self.assertEqual(cell.ch, "▀")
        self.assertEqual(cell.fg, red)
        self.assertEqual(cell.bg, white)

    def test_dot_hits_and_bounds(self) -> None:
        dots = dot_canvas(BRAILLE, 1, 1)
        self.assertEqual((dots.width, dots.height), (2, 4))
        dots.set_dot(0, 0, Color(1, 2, 3))
        dots.set_dot(0, 0, Color(1, 2, 3))
        self.assertEqual(dots.get_hits(0, 0), 2)
        dots.set_dot(99, 99, Color(1, 2, 3))  # 越界忽略
        with self.assertRaises(IndexError):
            dots.get_dot(99, 99)
        self.assertEqual(dots.count_dots(), 1)


if __name__ == "__main__":
    unittest.main()

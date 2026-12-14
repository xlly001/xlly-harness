"""路线 C 导出测试：ANSI→HTML、帧→SVG、文件写入与摘要。"""

import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from xlly_harness.render.graphics.canvas import Canvas, Color
from xlly_harness.render.graphics.export import (
    ansi_to_html,
    export_frame_html,
    export_frame_svg,
    export_svg_source,
    frame_to_svg,
    summary_line,
    write_text,
    xterm256_rgb,
)


class PaletteTest(unittest.TestCase):
    def test_first_cube_entry(self):
        self.assertEqual(xterm256_rgb(16), (0, 0, 0))

    def test_cube_red(self):
        self.assertEqual(xterm256_rgb(196), (255, 0, 0))

    def test_cube_white(self):
        self.assertEqual(xterm256_rgb(231), (255, 255, 255))

    def test_gray_ramp(self):
        self.assertEqual(xterm256_rgb(232), (8, 8, 8))
        self.assertEqual(xterm256_rgb(255), (238, 238, 238))

    def test_out_of_range_clamped(self):
        self.assertEqual(xterm256_rgb(-5), xterm256_rgb(0))
        self.assertEqual(xterm256_rgb(999), xterm256_rgb(255))


class AnsiHtmlTest(unittest.TestCase):
    def test_truecolor_foreground(self):
        doc = ansi_to_html("\x1b[38;2;255;0;0mX\x1b[0m")
        self.assertIn("color:#ff0000", doc)
        self.assertIn(">X<", doc)

    def test_truecolor_background(self):
        doc = ansi_to_html("\x1b[48;2;1;2;3mX")
        self.assertIn("background:#010203", doc)

    def test_256_color(self):
        doc = ansi_to_html("\x1b[38;5;196mX")
        self.assertIn("color:#ff0000", doc)

    def test_ansi16(self):
        doc = ansi_to_html("\x1b[31mX")
        self.assertIn("color:#800000", doc)

    def test_reset_closes_span(self):
        doc = ansi_to_html("\x1b[31mX\x1b[0mY")
        self.assertIn("</span>", doc)
        self.assertTrue(doc.rstrip().endswith("</html>"))

    def test_html_escaped(self):
        doc = ansi_to_html("<b>&</b>")
        self.assertIn("&lt;b&gt;", doc)
        self.assertIn("&amp;", doc)

    def test_title_fallback_and_lang(self):
        self.assertIn("终端字符图表", ansi_to_html("x"))
        self.assertIn("Terminal character chart", ansi_to_html("x", lang="en"))
        self.assertIn('lang="en"', ansi_to_html("x", lang="en"))

    def test_other_csi_stripped(self):
        doc = ansi_to_html("\x1b[2Jtext")
        self.assertNotIn("\x1b[2J", doc)
        self.assertIn("text", doc)


class FrameSvgTest(unittest.TestCase):
    def test_svg_is_well_formed(self):
        canvas = Canvas(4, 2)
        canvas.put_text(0, 0, "⣿⣿⣿⣿")
        root = ET.fromstring(frame_to_svg(canvas))
        self.assertEqual(root.tag, "{http://www.w3.org/2000/svg}svg")
        self.assertEqual(root.get("width"), "32")
        self.assertEqual(root.get("height"), "32")

    def test_glyph_text_present(self):
        canvas = Canvas(2, 1)
        canvas.put_text(0, 0, "⣿ ")
        svg = frame_to_svg(canvas)
        self.assertIn("⣿", svg)
        self.assertIn("<text", svg)

    def test_background_rect_written(self):
        canvas = Canvas(2, 1)
        canvas.set(0, 0, " ", bg=Color(1, 2, 3))
        self.assertIn('fill="#010203"', frame_to_svg(canvas))

    def test_wide_char_spans_two_cells(self):
        canvas = Canvas(4, 1)
        canvas.put_text(0, 0, "中", bg=Color(1, 2, 3))
        svg = frame_to_svg(canvas)
        self.assertIn('width="16"', svg)
        self.assertIn('x="8.0"', svg)


class FileWriteTest(unittest.TestCase):
    def test_write_text_utf8_without_bom(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_text(Path(tmp) / "a" / "b.txt", "盲文⣿")
            raw = path.read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
            self.assertEqual(raw.decode("utf-8"), "盲文⣿")

    def test_export_html_and_svg(self):
        canvas = Canvas(3, 2)
        canvas.put_text(0, 0, "⣿⣿⣿", fg=Color(255, 0, 0))
        with tempfile.TemporaryDirectory() as tmp:
            html_path = export_frame_html(canvas, Path(tmp) / "f.html", title="t")
            svg_path = export_frame_svg(canvas, Path(tmp) / "f.svg", title="t")
            self.assertTrue(html_path.exists())
            self.assertTrue(svg_path.exists())
            ET.fromstring(svg_path.read_text(encoding="utf-8"))

    def test_export_svg_source_validates(self):
        source = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="10" height="10"/></svg>'
        with tempfile.TemporaryDirectory() as tmp:
            path = export_svg_source(source, Path(tmp) / "s.svg")
            self.assertTrue(path.read_text(encoding="utf-8").endswith("\n"))

    def test_export_svg_source_rejects_unsupported(self):
        from xlly_harness.render.graphics.svg import SvgUnsupportedError

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SvgUnsupportedError):
                export_svg_source(
                    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><text>x</text></svg>',
                    Path(tmp) / "s.svg",
                )


class SummaryTest(unittest.TestCase):
    def test_zh_summary(self):
        self.assertIn("已导出 SVG", summary_line("a.svg", "svg", "zh"))
        self.assertIn("终端仅保留本行摘要", summary_line("a.svg", "svg", "zh"))

    def test_en_summary(self):
        text = summary_line("a.svg", "svg", "en")
        self.assertIn("Exported SVG", text)
        self.assertIn("summary only", text)


if __name__ == "__main__":
    unittest.main()

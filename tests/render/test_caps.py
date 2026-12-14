"""终端图形能力探测测试（路线 B：只探测、不依赖）。"""

import io
import unittest

from xlly_harness.render.graphics.caps import (
    DA1_QUERY,
    Caps,
    _caps_from_probe,
    detect,
    parse_da1,
    probe_da1,
)


class DetectTest(unittest.TestCase):
    def test_empty_env_has_no_graphics(self):
        caps = detect({})
        self.assertFalse(caps.has_graphics_protocol)
        self.assertEqual(caps.graphics_name, "none")
        self.assertEqual(caps.color_depth_name, "16")

    def test_kitty_window_id(self):
        caps = detect({"KITTY_WINDOW_ID": "1"})
        self.assertTrue(caps.kitty)
        self.assertTrue(caps.has_graphics_protocol)
        self.assertIn("Kitty", caps.graphics_name)

    def test_iterm2_term_program(self):
        caps = detect({"TERM_PROGRAM": "iTerm.app"})
        self.assertTrue(caps.iterm2)
        self.assertTrue(caps.truecolor)

    def test_sixel_from_term(self):
        caps = detect({"TERM": "xterm-sixel"})
        self.assertTrue(caps.sixel)

    def test_truecolor_from_colorterm(self):
        caps = detect({"COLORTERM": "truecolor"})
        self.assertTrue(caps.truecolor)
        self.assertTrue(caps.ansi256)
        self.assertFalse(caps.has_graphics_protocol)

    def test_windows_terminal_truecolor(self):
        caps = detect({"WT_SESSION": "abc"})
        self.assertTrue(caps.truecolor)
        # Windows Terminal 不支持 sixel，必须退回 A 路线
        self.assertFalse(caps.has_graphics_protocol)

    def test_tmux_detected(self):
        self.assertTrue(detect({"TMUX": "/tmp/tmux,1,0"}).tmux)


class Da1ParseTest(unittest.TestCase):
    def test_plain_response(self):
        self.assertEqual(parse_da1("\x1b[?1;2c"), {"params": [1, 2], "sixel": False})

    def test_sixel_attribute(self):
        self.assertTrue(parse_da1("\x1b[?1;2;4c")["sixel"])

    def test_without_prefix(self):
        self.assertEqual(parse_da1("1;4c")["params"], [1, 4])

    def test_empty_payload(self):
        self.assertEqual(parse_da1(""), {"params": [], "sixel": False})

    def test_non_numeric_chunks_skipped(self):
        self.assertEqual(parse_da1("\x1b[?1;;xc")["params"], [1])


class ProbeTest(unittest.TestCase):
    def test_probe_reads_until_c(self):
        reader = io.StringIO("\x1b[?1;4c")
        writer = io.StringIO()
        payload = probe_da1(reader, writer, timeout=0.2)
        self.assertEqual(payload, "\x1b[?1;4c")
        self.assertEqual(writer.getvalue(), DA1_QUERY)

    def test_probe_empty_returns_none(self):
        self.assertIsNone(probe_da1(io.StringIO(""), io.StringIO(), timeout=0.05))

    def test_probe_writer_failure_returns_none(self):
        class Broken(io.StringIO):
            def write(self, _text):  # noqa: D401 - 故意抛错
                raise OSError("closed")

        self.assertIsNone(probe_da1(io.StringIO(""), Broken(), timeout=0.05))

    def test_caps_from_probe_merges_sixel(self):
        base = detect({})
        merged = _caps_from_probe("\x1b[?1;4c", base)
        self.assertTrue(merged.sixel)
        self.assertTrue(merged.has_graphics_protocol)

    def test_caps_from_probe_none_keeps_base(self):
        base = Caps(term="xterm")
        self.assertIs(_caps_from_probe(None, base), base)


class DescribeTest(unittest.TestCase):
    def test_describe_zh(self):
        text = detect({}).describe("zh")
        self.assertIn("后端=盲文点阵", text)
        self.assertIn("增强=不可用", text)

    def test_describe_en(self):
        text = detect({"KITTY_WINDOW_ID": "1"}).describe("en")
        self.assertIn("backend=braille", text)
        self.assertIn("enhanced=True", text)

    def test_recommended_stays_braille(self):
        caps = detect({"KITTY_WINDOW_ID": "1"})
        self.assertIn("盲文点阵", caps.recommended("zh"))
        self.assertIn("braille", caps.recommended("en"))


if __name__ == "__main__":
    unittest.main()

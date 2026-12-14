# -*- coding: utf-8 -*-
"""降级链与诊断文案测试：真协议 → 盲文 → 纯文本，逐级可判。"""

import unittest

from xlly_harness.render.graphics import chain, messages, raster

KITTY_ENV = {"KITTY_WINDOW_ID": "1", "TERM": "xterm-kitty", "COLORTERM": "truecolor"}
ITERM_ENV = {"TERM_PROGRAM": "iTerm.app", "TERM": "xterm-256color"}
SIXEL_ENV = {"TERM": "xterm-sixel"}
PLAIN_ENV = {"TERM": "xterm-256color"}


def _bitmap():
    bmp = raster.Bitmap(8, 8, (0, 0, 0))
    bmp.fill_rect(0, 0, 4, 8, (255, 0, 0))
    return bmp


class _BrokenPng(raster.Bitmap):
    def to_png(self, level: int = 9) -> bytes:
        raise RuntimeError("png boom")


class MessagesTest(unittest.TestCase):
    def test_all_presets_covered(self):
        self.assertEqual(messages.missing(), [])

    def test_unknown_key_returns_key(self):
        self.assertEqual(messages.text("gfx.no.such.key"), "gfx.no.such.key")

    def test_zh_and_en_differ(self):
        zh = messages.text("gfx.chain.selected", backend="kitty")
        self.assertTrue(zh)
        self.assertIn("kitty", zh)
        self.assertNotEqual(zh, "gfx.chain.selected")


class DecideTest(unittest.TestCase):
    def test_off_has_no_graphics(self):
        decision = chain.decide("off", KITTY_ENV)
        self.assertEqual(decision.backend, "text")
        self.assertFalse(decision.is_image)
        self.assertEqual(decision.reason_key, "gfx.chain.off")

    def test_braille_is_forced(self):
        decision = chain.decide("braille", KITTY_ENV)
        self.assertEqual(decision.backend, "braille")
        self.assertFalse(decision.is_image)

    def test_unknown_mode_falls_back_to_off(self):
        self.assertEqual(chain.decide("kitten", KITTY_ENV).backend, "text")

    def test_auto_without_protocol_is_braille(self):
        self.assertEqual(chain.decide("auto", PLAIN_ENV).backend, "braille")

    def test_protocol_priority(self):
        both = dict(KITTY_ENV, TERM_PROGRAM="iTerm.app")
        self.assertEqual(chain.decide("auto", both).backend, "kitty")
        self.assertEqual(chain.decide("auto", ITERM_ENV).backend, "iterm2")
        self.assertEqual(chain.decide("auto", SIXEL_ENV).backend, "sixel")

    def test_tmux_skips_kitty_and_iterm2(self):
        env = dict(KITTY_ENV, TMUX="/tmp/tmux,1,0")
        decision = chain.decide("auto", env)
        self.assertEqual(decision.backend, "braille")
        self.assertEqual([item.backend for item in decision.skipped], ["kitty"])

    def test_tmux_keeps_sixel(self):
        env = dict(SIXEL_ENV, TMUX="/tmp/tmux,1,0")
        self.assertEqual(chain.decide("auto", env).backend, "sixel")


class RenderImageTest(unittest.TestCase):
    def test_none_for_non_image_modes(self):
        self.assertIsNone(chain.render_image(_bitmap(), "off", KITTY_ENV))
        self.assertIsNone(chain.render_image(_bitmap(), "braille", KITTY_ENV))
        self.assertIsNone(chain.render_image(_bitmap(), "auto", PLAIN_ENV))
        self.assertIsNone(chain.render_image(None, "auto", KITTY_ENV))

    def test_each_protocol_emits_its_prefix(self):
        bmp = _bitmap()
        cases = (
            (KITTY_ENV, "kitty", "\x1b_G"),
            (ITERM_ENV, "iterm2", "\x1b]1337;File="),
            (SIXEL_ENV, "sixel", "\x1bPq"),
        )
        for env, backend, prefix in cases:
            result = chain.render_image(bmp, "auto", env)
            self.assertIsNotNone(result, backend)
            self.assertEqual(result.backend, backend)
            self.assertTrue(result.payload.startswith(prefix), backend)
            self.assertGreater(result.cols, 0)
            self.assertGreater(result.rows, 0)
            self.assertEqual(result.failures, ())

    def test_encoding_failure_degrades_to_next_protocol(self):
        env = {"KITTY_WINDOW_ID": "1", "TERM": "xterm-sixel"}
        result = chain.render_image(_BrokenPng(8, 8, (0, 0, 0)), "auto", env)
        self.assertIsNotNone(result)
        self.assertEqual(result.backend, "sixel")
        self.assertEqual(len(result.failures), 1)
        self.assertIn("kitty", result.failures[0])

    def test_explain_mentions_detection_and_choice(self):
        lines = chain.explain("auto", KITTY_ENV)
        joined = "\n".join(lines)
        self.assertIn("Kitty=yes", joined)
        self.assertIn("kitty", joined)
        self.assertGreaterEqual(len(lines), 3)

    def test_explain_off_reports_off(self):
        joined = "\n".join(chain.explain("off", KITTY_ENV))
        self.assertIn("off", joined.lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)

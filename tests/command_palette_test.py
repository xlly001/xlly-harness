# -*- coding: utf-8 -*-
"""命令面板验收测试。

覆盖：模糊匹配三级排序、命中位置、排序可解释性、键盘全流程（无鼠标）、
选中只改背景（复用模块内可执行断言）、i18n 10 语种齐全、代码预算。

纯标准库；不写磁盘，不需要 XLLY_DATA 私有根。
运行：``python -m unittest tests.command_palette_test -v`` 或
``python tests/command_palette_test.py``
"""
import os
import re
import sys
import unittest
from pathlib import Path

# 颜色档位在调用期读取；这里固定 truecolor，保证选中底真的出现。
os.environ["XLLY_CLI_COLOR"] = "truecolor"
os.environ.pop("NO_COLOR", None)
os.environ.pop("XLLY_NO_COLOR", None)

# [2026-11-10 补引导] `python tests/x.py` 时 sys.path[0] 是 tests/，不含仓库根；
# 只在 `-m unittest` 下能 import 到 xlly_harness。run_quick 用 `python tests/x.py`
# 拉起子进程，少了这段登记后必红。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401  —— 导入即把仓库根放进 sys.path

from xlly_harness import i18n as I18N            # noqa: E402
from xlly_harness.cli import command_palette as C  # noqa: E402
from xlly_harness.cli import ui_spec as U        # noqa: E402

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
MODULE_PATH = (Path(__file__).resolve().parents[1]
               / "xlly_harness" / "cli" / "command_palette.py")


def _strip(text):
    return ANSI_RE.sub("", text)


def _commands(*names):
    return [C.Command(name, name) for name in names]


class FuzzyMatchTest(unittest.TestCase):
    def test_empty_query_matches_all_without_positions(self):
        m = C.fuzzy_match("", "alpha")
        self.assertEqual(m.tier, "all")
        self.assertEqual(m.positions, ())
        self.assertEqual(m.score, 0)

    def test_prefix_hit(self):
        m = C.fuzzy_match("abc", "abcxx")
        self.assertEqual(m.tier, "prefix")
        self.assertEqual(m.positions, (0, 1, 2))
        self.assertEqual(m.start, 0)

    def test_consecutive_hit(self):
        m = C.fuzzy_match("abc", "xxabc")
        self.assertEqual(m.tier, "consecutive")
        self.assertEqual(m.positions, (2, 3, 4))
        self.assertEqual(m.start, 2)

    def test_scattered_hit(self):
        m = C.fuzzy_match("abc", "a-x-b-x-c")
        self.assertEqual(m.tier, "scattered")
        self.assertEqual(m.positions, (0, 4, 8))

    def test_case_insensitive(self):
        m = C.fuzzy_match("AB", "aBc")
        self.assertEqual(m.tier, "prefix")
        self.assertEqual(m.positions, (0, 1))

    def test_no_match_returns_none(self):
        self.assertIsNone(C.fuzzy_match("acb", "abc"))
        self.assertIsNone(C.fuzzy_match("abcd", "abc"))

    def test_scores_are_auditable(self):
        """固定公式：prefix 3000+20 / consecutive 2000-24+20 / scattered 1000-48+20。"""
        self.assertEqual(C.fuzzy_match("abc", "abcxx").score, 3020)
        self.assertEqual(C.fuzzy_match("abc", "xxabc").score, 1996)
        self.assertEqual(C.fuzzy_match("abc", "a-x-b-x-c").score, 972)

    def test_tier_order_is_strict(self):
        prefix = C.fuzzy_match("abc", "abcxx").score
        consec = C.fuzzy_match("abc", "xxabc").score
        scatter = C.fuzzy_match("abc", "a-x-b-x-c").score
        self.assertGreater(prefix, consec)
        self.assertGreater(consec, scatter)

    def test_reason_keys_are_explicit(self):
        self.assertEqual(C.reason_key(C.fuzzy_match("", "a")), "palette.rank.all")
        self.assertEqual(C.reason_key(C.fuzzy_match("a", "abc")),
                         "palette.rank.prefix")
        self.assertEqual(C.reason_key(C.fuzzy_match("b", "abc")),
                         "palette.rank.consecutive")
        self.assertEqual(C.reason_key(C.fuzzy_match("ac", "a-x-c")),
                         "palette.rank.scattered")


class RankTest(unittest.TestCase):
    def test_rank_orders_prefix_consecutive_scattered(self):
        items = _commands("a-x-b-x-c", "xxabc", "abcxx")
        order = [item.title for item, _m in C.rank("abc", items)]
        self.assertEqual(order, ["abcxx", "xxabc", "a-x-b-x-c"])

    def test_rank_keeps_original_order_on_empty_query(self):
        items = _commands("gamma", "alpha", "beta")
        self.assertEqual([i.title for i, _m in C.rank("", items)],
                         ["gamma", "alpha", "beta"])

    def test_rank_tie_break_prefers_shorter_text(self):
        items = _commands("zzabc-long", "zzabc")
        order = [item.title for item, _m in C.rank("abc", items)]
        self.assertEqual(order, ["zzabc", "zzabc-long"])

    def test_rank_is_deterministic(self):
        items = _commands("alpha", "alpine", "alps", "beta")
        first = [m.score for _i, m in C.rank("al", items)]
        second = [m.score for _i, m in C.rank("al", items)]
        self.assertEqual(first, second)


class HighlightTest(unittest.TestCase):
    def test_spans_merge_consecutive_positions(self):
        self.assertEqual(C.highlight_spans("abcxx", (0, 1, 2)), [(0, 3)])
        self.assertEqual(C.highlight_spans("a-x-b-x-c", (0, 4, 8)),
                         [(0, 1), (4, 5), (8, 9)])

    def test_render_title_keeps_visible_text(self):
        m = C.fuzzy_match("abc", "a-x-b-x-c")
        row = C.render_title("a-x-b-x-c", m)
        self.assertEqual(_strip(row), "a-x-b-x-c")

    def test_matched_characters_use_accent_color(self):
        accent = ";".join(U.color_params("accent", "truecolor"))
        m = C.fuzzy_match("abc", "abcxx")
        row = C.render_title("abcxx", m)
        self.assertIn(accent, row)
        # 未命中段不得带 accent 前景
        self.assertNotIn(accent, C.render_title("abcxx", C.fuzzy_match("", "abcxx")))


class KeyboardTest(unittest.TestCase):
    def setUp(self):
        self.items = [
            C.Command("alpha", "alpha", run=lambda: "ran-alpha"),
            C.Command("beta", "beta"),
            C.Command("gamma", "gamma"),
        ]

    def test_down_up_wrap_around(self):
        st = C.PaletteState(self.items)
        self.assertEqual(st.handle_key("\x1b[B").value, 1)   # ↓
        self.assertEqual(st.handle_key("ctrl+n").value, 2)
        self.assertEqual(st.handle_key("down").value, 0)      # 循环
        self.assertEqual(st.handle_key("arrow_up").value, 2)  # 循环

    def test_typing_filters_and_resets_cursor(self):
        st = C.PaletteState(self.items)
        st.handle_key("down")
        res = st.handle_key("b")
        self.assertEqual(res.action, "query")
        self.assertEqual(st.query, "b")
        self.assertEqual([i.title for i, _m in st.matches], ["beta"])
        self.assertEqual(st.index, 0)

    def test_backspace_narrows_then_ignores_empty(self):
        st = C.PaletteState(self.items)
        st.handle_key("b")
        st.handle_key("e")
        self.assertEqual(st.handle_key("backspace").value, "b")
        self.assertEqual(st.handle_key("\x7f").value, "")
        self.assertEqual(st.handle_key("backspace").action, "noop")

    def test_enter_executes_selected_once(self):
        st = C.PaletteState(self.items)
        st.set_query("alp")
        res = st.handle_key("\r")
        self.assertEqual((res.action, res.value), ("execute", "ran-alpha"))
        self.assertTrue(st.closed)
        self.assertEqual(st.handle_key("a").action, "noop")

    def test_enter_without_match_does_not_close(self):
        st = C.PaletteState(self.items)
        st.set_query("zzz")
        res = st.handle_key("enter")
        self.assertEqual((res.action, res.value), ("execute", None))
        self.assertFalse(st.closed)

    def test_esc_cancels_without_executing(self):
        st = C.PaletteState(self.items)
        st.handle_key("e")
        self.assertEqual(st.handle_key("\x1b").action, "cancel")
        self.assertTrue(st.closed)
        self.assertIsNone(st.result)

    def test_non_callable_and_missing_run_fall_back_to_identifiers(self):
        st = C.PaletteState([C.Command("ping", "ping", run="cmd:ping")])
        self.assertEqual(st.execute(), "cmd:ping")
        st2 = C.PaletteState([C.Command("pong", "pong")])
        self.assertEqual(st2.execute(), "pong")

    def test_window_scrolls_to_selection(self):
        st = C.PaletteState(_commands("a", "b", "c", "d", "e"), limit=2)
        for _ in range(4):
            st.handle_key("down")
        self.assertEqual(st.index, 4)
        self.assertEqual(st.offset, 3)
        self.assertEqual([i.title for i, _m in st.visible()], ["d", "e"])

    def test_no_mouse_entry_points(self):
        """键盘优先：模块不提供任何鼠标入口，也不依赖鼠标模块。"""
        source = MODULE_PATH.read_text(encoding="utf-8")
        self.assertNotIn("tui_mouse", source)
        self.assertNotIn("on_mouse", source)
        self.assertFalse([n for n in dir(C.PaletteState) if "mouse" in n.lower()])


class SelectionInvariantTest(unittest.TestCase):
    """选中只改背景：文字、前景、属性逐 cell 不变。"""

    def setUp(self):
        self.items = [
            C.Command("deploy", "deploy"),
            C.Command("describe", "describe"),
            C.Command("destroy", "destroy"),
        ]

    def _rows(self, query=""):
        st = C.PaletteState(self.items)
        st.set_query(query)
        return st, C.render(st)

    def test_selected_row_changes_background_only(self):
        st, lines = self._rows("de")
        self.assertTrue(st.matches)
        row_pos = 1 + (st.index - st.offset)
        item, match = st.selected
        plain = " " + C.render_title(item.title, match)
        problems = C.check_selection_invariant(plain, lines[row_pos])
        self.assertEqual(problems, [])

    def test_all_selected_rows_hold_the_invariant(self):
        st, _lines = self._rows("de")
        for idx, (item, match) in enumerate(st.matches):
            plain = " " + C.render_title(item.title, match)
            selected = C._paint_row(item.title, match, True)
            self.assertEqual(C.check_selection_invariant(plain, selected), [],
                             "row %d (%s)" % (idx, item.title))

    def test_negative_control_foreground_change_is_detected(self):
        """证明断言不是恒真：把 accent 前景换成 error 必须判红。"""
        plain = " " + C.render_title("abc", C.fuzzy_match("abc", "abc"))
        selected = C._paint_row("abc", C.fuzzy_match("abc", "abc"), True)
        bad = selected.replace(";".join(U.color_params("accent", "truecolor")),
                               ";".join(U.color_params("error", "truecolor")))
        self.assertNotEqual(C.check_selection_invariant(plain, bad), [])

    def test_negative_control_missing_background_is_detected(self):
        plain = " " + C.render_title("abc", C.fuzzy_match("abc", "abc"))
        self.assertIn("底色", " ".join(C.check_selection_invariant(plain, plain)))


class RenderAndI18nTest(unittest.TestCase):
    def test_frame_contains_prompt_results_reason_and_hint(self):
        st = C.PaletteState(_commands("alpha", "beta"))
        st.set_query("al")
        lines = C.render(st)
        self.assertIn(C.translate("palette.prompt"), _strip(lines[0]))
        self.assertEqual(_strip(lines[1]).lstrip(), "alpha")
        self.assertIn(C.translate("palette.rank.prefix"), _strip(lines[-2]))
        self.assertIn(C.translate("palette.hint"), _strip(lines[-1]))

    def test_empty_state_uses_i18n_key(self):
        st = C.PaletteState(_commands("alpha"))
        st.set_query("zzz")
        lines = C.render(st, t=lambda key, **kw: "T:" + key)
        self.assertIn("T:palette.empty", _strip(lines[1]))

    def test_injected_translator_drives_reason_line(self):
        st = C.PaletteState(_commands("alpha"))
        st.set_query("a")

        def tr(key, **kw):
            """桩翻译器：保留调用方传入的占位符实参，便于断言依据行。"""
            if kw:
                return "T:%s(%s)" % (key, ",".join(
                    "%s=%s" % (k, kw[k]) for k in sorted(kw)))
            return "T:" + key

        text = _strip(C.render(st, t=tr)[-2])
        self.assertIn("T:palette.reason", text)
        self.assertIn("T:palette.rank.prefix", text)

    def test_translate_formats_placeholders(self):
        text = C.translate("palette.reason", reason="R", score=7)
        self.assertIn("R", text)
        self.assertIn("7", text)
        self.assertNotIn("{score}", text)

    def test_missing_key_returns_key_not_empty(self):
        self.assertEqual(C.translate("palette.nope"), "palette.nope")

    def test_all_entries_cover_all_preset_languages(self):
        self.assertEqual(C.missing_translations(), {})
        for key, entry in C.I18N_ENTRIES.items():
            self.assertEqual(set(entry), set(I18N.LANGS), key)
            for lang, text in entry.items():
                self.assertTrue(str(text).strip(), "%s/%s 为空" % (key, lang))

    def test_reason_placeholders_present_in_every_language(self):
        entry = C.I18N_ENTRIES["palette.reason"]
        for lang, text in entry.items():
            self.assertIn("{reason}", text, lang)
            self.assertIn("{score}", text, lang)

    def test_i18n_keys_match_entry_block(self):
        self.assertEqual(set(C.i18n_keys()), set(C.I18N_ENTRIES))
        self.assertEqual(len(C.i18n_keys()), len(set(C.i18n_keys())))


class BudgetTest(unittest.TestCase):
    def test_module_line_and_function_budget(self):
        source = MODULE_PATH.read_text(encoding="utf-8")
        self.assertLessEqual(len(source.splitlines()), 1200)
        import ast
        tree = ast.parse(source)
        longest = max(node.end_lineno - node.lineno
                      for node in ast.walk(tree)
                      if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)))
        self.assertLessEqual(longest, 120)


if __name__ == "__main__":
    unittest.main()

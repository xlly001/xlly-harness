# -*- coding: utf-8 -*-
"""``cli/progress_bar.py`` 的常驻断言（纯标准库 · unittest）。

为什么要有这份测试
------------------
进度条最容易「看起来对」：截个图是 33%，换一次输入变成 34% 也没人发现。
它真正的风险是三处静默错位——

  · **第二套宽度算法**：百分比字段靠猜字符数对齐，换成 CJK 或将来换成本地化
    数字就错一列；
  · **浮点四舍五入**：同一进度在日志（截断）与界面（进位）里给出两个读数；
  · **未完成显示满格**：``done=2, total=3`` 却画满，用户以为任务已经结束。

所以这里的断言分七组：宽度单源、整数比、``total=0`` 语义、无控制字符、
非 TTY 文本、阶段条逐字符、词条与占位符。每条都对应模块 docstring 的一条契约。

运行：
    cd xlly-harness
    python -m unittest tests.progress_bar_test -v
    python tests/progress_bar_test.py
    python -O -m unittest tests.progress_bar_test -v

[2026-11-10 迁移] 原住 `xlly_harness/tests/progress_bar_test.py`（run_quick 只扫
仓库根 `tests/`，住包内等于「写了没人跑」）。迁到 `tests/` 后取根少剥一层。
与 `tests/panels_progress_bar_test.py` 不是重复：那份测的是
`cli/panels/progress_bar.py`，本份测的是 `cli/progress_bar.py`。

只用 Windows 实跑；本测试不依赖终端是否为 TTY（被测模块无 I/O）。
"""
from __future__ import annotations

import ast
import inspect
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.cli import progress_bar as pb  # noqa: E402
from xlly_harness.cli.widths import dw  # noqa: E402

SOURCE = os.path.join(ROOT, "xlly_harness", "cli", "progress_bar.py")

#: 每个词条 key 必须出现的占位符集合（跨语种必须一致）。
EXPECTED_PLACEHOLDERS = {
    "progress.step": {"done", "total"},
    "progress.unknown": set(),
    "progress.err.not_int": {"field", "got"},
    "progress.err.negative": {"field", "value"},
    "progress.err.current": {"current", "last"},
    "progress.err.lang": set(),
    "progress.err.lang_type": {"got"},
    "progress.err.width": {"width"},
}

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")
_PERCENT_RE = re.compile(r"(\d+)%")


def _read_source() -> str:
    with open(SOURCE, encoding="utf-8") as fh:
        return fh.read()


class WidthSingleSourceTest(unittest.TestCase):
    """契约 1：显示宽度只能来自 ``cli.widths.dw``。"""

    @classmethod
    def setUpClass(cls):
        cls.src = _read_source()
        cls.tree = ast.parse(cls.src, filename=SOURCE)

    def test_dw_is_imported(self):
        found = []
        for node in ast.walk(self.tree):
            if isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name == "dw":
                        found.append((node.level, node.module))
        self.assertTrue(found, "模块必须 import dw，实际没有找到")
        self.assertIn((1, "widths"), found,
                      "dw 必须按包内相对路径从 .widths 导入，实得 %r" % (found,))

    def test_no_second_width_algorithm(self):
        # 注释与 docstring 会被算进来是**故意**的：本模块从设计上就不该出现
        # 这些名字，连“解释为什么不用”都不需要——出现即说明有人想再写一套。
        self.assertNotIn("east_asian_width", self.src)
        self.assertNotIn("unicodedata", self.src)
        self.assertNotIn("wcwidth", self.src)

    def test_no_round_call(self):
        hits = []
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
                if name == "round":
                    hits.append(node.lineno)
        self.assertEqual(hits, [], "禁止 round()：比例一律整数截断，实得行号 %r" % hits)

    def test_ratio_uses_divmod(self):
        names = [n.id for n in ast.walk(self.tree) if isinstance(n, ast.Name)]
        self.assertIn("divmod", names, "比例计算必须走 divmod")

    def test_module_does_no_io(self):
        # 渲染权在 tui/ 一侧：模块内不得 print，也不得自己抓 stdout。
        calls = []
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Call):
                func = node.func
                name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
                if name in ("print", "write", "flush"):
                    calls.append((name, node.lineno))
        self.assertEqual(calls, [], "模块不得输出或写流，实得 %r" % (calls,))
        imported = []
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                imported.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.append(node.module or "")
        self.assertNotIn("sys", imported, "渲染权在 tui/ 一侧，本模块不导入 sys")


class IntegerRatioTest(unittest.TestCase):
    """契约 2：整数比、未完成不满格、完成恰好满格并带标记。"""

    def test_one_of_three_cells_matches_hand_calc(self):
        width = 24
        out = pb.render(1, 3, width=width, lang="zh")
        self.assertEqual(out.count(pb._FILL), width * 1 // 3)
        self.assertEqual(out.count(pb._FILL), 8)

    def test_partial_is_never_full(self):
        width = 20
        for total in (2, 3, 7, 13):
            for done in range(total):
                out = pb.render(done, total, width=width, lang="zh")
                filled = out.count(pb._FILL)
                self.assertEqual(filled, width * done // total,
                                 "done=%d total=%d" % (done, total))
                self.assertLess(filled, width,
                                "done=%d < total=%d 却显示满格" % (done, total))

    def test_complete_is_exactly_full_with_mark(self):
        width = 17
        for total in (1, 3, 8):
            out = pb.render(total, total, width=width, lang="zh")
            self.assertEqual(out.count(pb._FILL), width)
            self.assertEqual(out.count(pb._EMPTY), 0)
            self.assertIn("100%", out)
            self.assertIn(pb._MARK_DONE, out)
            self.assertEqual(out.count(pb._MARK_DONE), 1)

    def test_percent_truncates_instead_of_rounding(self):
        self.assertIn("33%", pb.render(1, 3, lang="zh"))
        self.assertNotIn("34%", pb.render(1, 3, lang="zh"))
        self.assertIn("16%", pb.render(1, 6, lang="zh"))   # 16.67 -> 16
        self.assertIn("83%", pb.render(5, 6, lang="zh"))   # 83.33 -> 83
        self.assertIn("66%", pb.render(2, 3, lang="zh"))   # 66.67 -> 66

    def test_bar_cells_are_one_column_each(self):
        # 「width 个格」必须等于「width 列」；这三个字形若哪天变成宽字符，
        # 这里的 dw 断言会先红，而不是等到终端里排版错位。
        for glyph in (pb._FILL, pb._EMPTY, pb._HEAD):
            self.assertEqual(dw(glyph), 1, "字形 %r 不是单列" % glyph)
        for width in (1, 5, 24):
            body = pb._bar(1, 3, width, 0)
            self.assertEqual(dw(body), width)


class ZeroTotalTest(unittest.TestCase):
    """契约 3：total=0 是「未知」，None / 负值各归各类错误。"""

    def test_zero_total_is_indeterminate(self):
        for width in (1, 2, 9, 30):
            out = pb.render(0, 0, width=width, lang="zh")
            self.assertNotIn("%", out)
            self.assertNotIn(pb._FILL, out, "不确定进度不得出现填充字形（满格）")
            self.assertEqual(out.count(pb._EMPTY) + out.count(pb._HEAD), width)
            self.assertIn(pb._tr("progress.unknown", lang="zh"), out)

    def test_zero_total_scrolls_with_phase(self):
        frames = {pb.render(0, 0, width=12, phase=p, lang="zh") for p in range(6)}
        self.assertGreater(len(frames), 1, "phase 变化必须产生不同的滚动帧")
        for frame in frames:
            self.assertNotIn(pb._FILL, frame)

    def test_total_none_is_type_error(self):
        with self.assertRaises(TypeError):
            pb.render(0, None)

    def test_negative_total_is_value_error(self):
        with self.assertRaises(ValueError):
            pb.render(0, -1)

    def test_negative_done_is_value_error(self):
        with self.assertRaises(ValueError):
            pb.render(-1, 3)

    def test_non_integer_inputs_are_type_errors(self):
        for done, total in ((None, 3), (0.5, 3), (0, "3"), (True, 3)):
            with self.assertRaises(TypeError):
                pb.render(done, total)

    def test_non_positive_width_is_value_error(self):
        for width in (0, -3):
            with self.assertRaises(ValueError):
                pb.render(0, 3, width=width)

    def test_done_beyond_total_clamps_with_marker(self):
        # 裁决：渲染层不得中断长任务，超量一律夹满 + 行尾 +N 显式暴露。
        # 且不得与「正常完成」共用 ✓——done>total 说明任务规模认知已错。
        out = pb.render(5, 3, width=8, lang="zh")
        self.assertEqual(out.count(pb._FILL), 8)
        self.assertIn("100%", out)
        self.assertNotIn(pb._MARK_DONE, out, "超量完成不得盖正常完成的 ✓")
        self.assertIn(pb._MARK_OVER, out)
        self.assertTrue(out.endswith("+2"), "超出量必须显式标出，实得 %r" % out)
        self.assertIn("第 3/3 步", out)
        self.assertNotIn("第 5/3", out)

    def test_normal_completion_keeps_done_mark(self):
        out = pb.render(3, 3, width=8, lang="zh")
        self.assertIn(pb._MARK_DONE, out)
        self.assertNotIn(pb._MARK_OVER, out)
        self.assertNotIn("+", out)

    def test_narrow_width_documents_known_visual_gap(self):
        # 仅此算例（width=4, done=1, total=3）：条形 1/4=25%，百分数 33%。
        # 两者都是同一比值的向下取整，不是两套口径，也不是四舍五入。
        # 这条「不等」只对不能整除的输入成立，不得包装成通用不变量。
        width, done, total = 4, 1, 3
        out = pb.render(done, total, width=width, lang="zh")
        cells = out.count(pb._FILL)
        self.assertEqual(cells, width * done // total)
        self.assertEqual(cells, 1)
        pct = int(_PERCENT_RE.findall(out)[0])
        self.assertEqual(pct, done * 100 // total)
        self.assertEqual(pct, 33)
        self.assertNotEqual(pct, cells * 100 // width,
                            "此算例本就不等，断言此差只为固定已知观感问题")
        self.assertIn("33%", out)

    def test_gap_disappears_when_total_divisible_by_width(self):
        # 反证：已知偏差不是普遍现象。total 能被 width 整除时两种取整相等。
        width, done, total = 3, 1, 3
        out = pb.render(done, total, width=width, lang="zh")
        cells = out.count(pb._FILL)
        self.assertEqual(cells, 1)
        pct = int(_PERCENT_RE.findall(out)[0])
        self.assertEqual(pct, 33)
        self.assertEqual(pct, cells * 100 // width)
        self.assertNotIn("+", out)


class NoControlCharsTest(unittest.TestCase):
    """契约 4：不写 \\r、不移动光标，渲染结果收口干净。"""

    def _samples(self):
        return [
            pb.render(0, 0, lang="zh"),
            pb.render(1, 3, lang="zh"),
            pb.render(3, 3, lang="zh"),
            pb.render(0, 3, label="扫描中", lang="zh"),
            pb.render_plain(0, 0, lang="zh"),
            pb.render_plain(1, 3, lang="zh"),
            pb.render_stages(["a", "b", "c"], 1),
        ]

    def test_no_carriage_return_or_ansi(self):
        for out in self._samples():
            self.assertNotIn("\r", out)
            self.assertNotIn("\x1b[", out)

    def test_render_has_no_newline(self):
        for out in (pb.render(0, 0), pb.render(1, 3), pb.render(3, 3),
                    pb.render_stages(["a", "b"], 0)):
            self.assertNotIn("\n", out, "render() 不得返回换行，覆写权归调用方")

    def test_plain_ends_with_single_complete_line_break(self):
        out = pb.render_plain(1, 3, lang="zh")
        self.assertTrue(out.endswith("\n"))
        self.assertFalse(out.endswith("\n\n"))
        self.assertEqual(out, out.rstrip("\n") + "\n")


class PlainRenderTest(unittest.TestCase):
    """契约 5：非 TTY 文本与单行渲染的百分比读数一致。"""

    def test_two_lines_and_bar_width(self):
        width = 21
        out = pb.render_plain(1, 3, width=width, lang="zh")
        lines = out.splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(dw(lines[1]), width)
        self.assertEqual(lines[1].count(pb._FILL), width * 1 // 3)

    def test_percent_readings_match_render(self):
        for done, total in ((0, 5), (1, 3), (2, 3), (5, 6), (4, 4), (0, 0)):
            inline = _PERCENT_RE.findall(pb.render(done, total, lang="zh"))
            plain = _PERCENT_RE.findall(pb.render_plain(done, total, lang="zh"))
            self.assertEqual(inline, plain, "done=%d total=%d" % (done, total))
        self.assertEqual(_PERCENT_RE.findall(pb.render(1, 3, lang="zh")), ["33"])
        self.assertEqual(_PERCENT_RE.findall(pb.render(0, 0, lang="zh")), [])

    def test_completed_plain_has_full_bar_and_mark(self):
        out = pb.render_plain(3, 3, width=10, lang="zh")
        lines = out.splitlines()
        self.assertEqual(lines[1].count(pb._FILL), 10)
        self.assertIn("100%", out)
        self.assertIn(pb._MARK_DONE, out)
        self.assertEqual(out.count(pb._MARK_DONE), 1)

    def test_line_contract_is_two_lines_in_fixed_order(self):
        # 行数是契约：多写一行或少写一行，日志里多条进度行就永远对不齐。
        text = pb.render_plain(1, 3, width=12, lang="zh")
        parts = text.split("\n")
        self.assertEqual(len(parts), 3, "必须是两行内容 + 末尾换行留下的空段")
        self.assertEqual(parts[2], "")
        self.assertIn("33%", parts[0])
        self.assertIn("第 1/3 步", parts[0])
        self.assertEqual(dw(parts[1]), 12)

    def test_repeated_calls_are_character_identical(self):
        first = pb.render_plain(2, 5, width=9, lang="zh")
        second = pb.render_plain(2, 5, width=9, lang="zh")
        self.assertEqual(first, second)
        self.assertEqual(len(first.split("\n")), 3)

    def test_overshoot_marker_on_plain(self):
        head = pb.render_plain(4, 3, width=6, lang="zh").split("\n")[0]
        self.assertIn("100%", head)
        self.assertIn(pb._MARK_OVER, head)
        self.assertNotIn(pb._MARK_DONE, head)
        self.assertTrue(head.endswith("+1"), "实得 %r" % head)

    def test_long_label_overflows_as_documented(self):
        # width 只约束条形格数，不约束整行；label 过长时第一行必然溢出。
        # 这是已知行为：裁剪权在调用方，本模块不截断、不静默丢字。
        label = "超长阶段名称" * 7
        text = pb.render_plain(1, 3, width=8, label=label, lang="zh")
        first, bar = text.split("\n")[:2]
        self.assertEqual(dw(bar), 8)
        self.assertIn(label, first)
        self.assertGreater(dw(first), 8, "已知行为：第一行溢出 width")

    def test_unknown_total_plain_has_no_percent(self):
        out = pb.render_plain(0, 0, width=8, lang="zh")
        self.assertNotIn("%", out)
        self.assertNotIn(pb._FILL, out)
        self.assertIn(pb._tr("progress.unknown", lang="zh"), out)


class StagesTest(unittest.TestCase):
    """契约 6：阶段标记逐字符，None 与 0 严格分开。"""

    def test_exact_characters(self):
        self.assertEqual(pb.render_stages(["a", "b", "c"], None), "· a  · b  · c")
        self.assertEqual(pb.render_stages(["a", "b", "c"], 0), "▶ a  · b  · c")
        self.assertEqual(pb.render_stages(["a", "b", "c"], 1), "✓ a  ▶ b  · c")
        self.assertEqual(pb.render_stages(["a", "b", "c"], 2), "✓ a  ✓ b  ▶ c")

    def test_none_and_zero_are_distinct(self):
        stages = ["one", "two"]
        self.assertNotEqual(pb.render_stages(stages, None),
                            pb.render_stages(stages, 0))
        self.assertEqual(pb.render_stages(stages, None).count(pb._MARK_CURRENT), 0)
        self.assertEqual(pb.render_stages(stages, 0).count(pb._MARK_CURRENT), 1)

    def test_single_char_icons_at_expected_positions(self):
        out = pb.render_stages(["alpha", "beta"], 1)
        chars = list(out)
        self.assertEqual(chars[0], pb._MARK_DONE)
        self.assertEqual(chars[1], " ")
        self.assertEqual(chars[2:7], list("alpha"))
        self.assertEqual(chars[7], " ")
        self.assertEqual(chars[8], " ")
        self.assertEqual(chars[9], pb._MARK_CURRENT)
        self.assertEqual(chars[10], " ")
        self.assertEqual(chars[11:], list("beta"))

    def test_empty_stage_list(self):
        self.assertEqual(pb.render_stages([], None), "")

    def test_invalid_current(self):
        with self.assertRaises(ValueError):
            pb.render_stages(["a"], -1)
        with self.assertRaises(ValueError):
            pb.render_stages(["a"], 1)
        with self.assertRaises(ValueError):
            pb.render_stages([], 0)
        for bad in ("0", 1.0, True):
            with self.assertRaises(TypeError):
                pb.render_stages(["a"], bad)

    def test_no_control_chars(self):
        out = pb.render_stages(["甲", "乙"], 0)
        self.assertNotIn("\r", out)
        self.assertNotIn("\x1b[", out)
        self.assertNotIn("\n", out)


class I18nTest(unittest.TestCase):
    """契约 7：10 语种词条齐全、占位符一致、助手第一个形参不叫 key。"""

    def test_all_ten_languages_present(self):
        self.assertEqual(len(pb.LANGS), 10)
        for msg, table in pb.MESSAGES.items():
            self.assertEqual(set(table), set(pb.LANGS), "%s 语种缺失" % msg)
            for lang, text in table.items():
                self.assertTrue(str(text).strip(), "%s/%s 文案为空" % (msg, lang))

    def test_placeholders_are_consistent_across_languages(self):
        self.assertEqual(set(pb.MESSAGES), set(EXPECTED_PLACEHOLDERS),
                         "新增词条必须同时在 EXPECTED_PLACEHOLDERS 里登记")
        for msg, want in EXPECTED_PLACEHOLDERS.items():
            for lang, text in pb.MESSAGES[msg].items():
                got = set(_PLACEHOLDER_RE.findall(text))
                self.assertEqual(got, want, "%s/%s 占位符不一致" % (msg, lang))

    def test_helper_first_parameter_is_not_key(self):
        params = list(inspect.signature(pb._tr).parameters)
        self.assertTrue(params)
        self.assertNotEqual(params[0], "key")

    def test_each_language_renders_its_own_label(self):
        for lang in pb.LANGS:
            expected = pb.MESSAGES["progress.step"][lang].format(done=1, total=3)
            out = pb.render(1, 3, lang=lang)
            self.assertIn(expected, out, "语种 %s 未使用自己的词条" % lang)
            self.assertNotIn("progress.", out)

    def test_unknown_language_falls_back_to_default(self):
        self.assertEqual(pb.render(1, 3, lang="xx"), pb.render(1, 3, lang="zh"))
        self.assertEqual(pb._tr("progress.unknown", lang="xx"),
                         pb._tr("progress.unknown", lang="zh"))

    def test_explicit_lang_beats_global_current(self):
        # 纯度断言：显式 lang 优先，且不得反向修改全局语种。
        from xlly_harness import i18n
        try:
            i18n.set_language("zh", persist=False)
            self.assertEqual(i18n.current(), "zh")
            english = pb.render(1, 3, lang="en")
            self.assertIn("step 1/3", english)
            self.assertNotIn("第 1/3 步", english)
            self.assertIn("第 1/3 步", pb.render(1, 3))
            self.assertEqual(i18n.current(), "zh", "显式 lang 不得污染全局状态")
        finally:
            i18n.reset_override()

    def test_empty_lang_is_rejected_not_silently_defaulted(self):
        # 空串几乎总是「配置没读到」，不能与「明确不指定语种」合并。
        for bad in ("", "   "):
            with self.assertRaises(ValueError):
                pb.render(1, 3, lang=bad)
        with self.assertRaises(ValueError):
            pb._tr("progress.unknown", lang="")
        with self.assertRaises(ValueError):
            pb.render_plain(0, 0, lang="")

    def test_non_string_lang_is_rejected(self):
        # 四态分开：None 走全局；0 / False / 浮点不得被当成「没指定」。
        for bad in (0, False, 1.0):
            with self.assertRaises(TypeError):
                pb.render(1, 3, lang=bad)

    def test_none_lang_uses_global_current(self):
        from xlly_harness import i18n
        try:
            i18n.set_language("ja", persist=False)
            self.assertIn("ステップ 1/3", pb.render(1, 3))
            self.assertIn("ステップ 1/3", pb.render(1, 3, lang=None))
        finally:
            i18n.reset_override()

    def test_localized_error_message(self):
        self.assertEqual(pb._tr("progress.unknown", lang="en"), "total unknown")
        self.assertEqual(pb._tr("progress.unknown", lang="ja"), "総数不明")


if __name__ == "__main__":
    unittest.main(verbosity=2)

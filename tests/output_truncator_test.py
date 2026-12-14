# -*- coding: utf-8 -*-
"""output_truncator 回归：头尾保留 / 两种口径 / 宽度委托 / 完整性 / 幂等 / 校验。

运行：
    python -m unittest tests.output_truncator_test -v
    python tests/output_truncator_test.py        # 追加「省略量可复算」实测输出

验收口径（与任务书逐条对应）：
  1. 默认头尾都留（各 40%），标记里的 N 是真实省略量：
     ``len(head) + len(tail) + omitted == len(original)``；
  2. 字符 / 行两种口径各自守预算，行口径的标记占一行且计入行数，
     ``omitted == 原行数 - (结果行数 - 1)``（不许「说省 5 行、实际省 6 行」）；
  3. CJK 宽度只影响 ``truncate_width`` 的预算，不影响字符计数；
     宽度统一委托 ``cli.widths.dw``；
  4. 不切代理对、不切**半个转义序列**、不产生半行（末行无换行符时保留
     「无换行」事实）；含 SGR 时三段各自收口颜色；
  5. 幂等：已截断结果再截一次原样返回，不叠第二层标记；
  6. ``limit`` 负数 -> ValueError，bool / 浮点 / "100" / None -> TypeError；
  7. 不脱敏、不改写：敏感串在头/尾里原样出现，不出现 ``***``。

只读被测模块；本测试不写盘，故不需要数据根；``XLLY_LANG`` 固定 zh，
让标记文案断言可复现（en / 其余语种的用例自行切换并复原）。
"""
import os
import re
import sys
import unittest

os.environ["XLLY_LANG"] = "zh"

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness import i18n as I18N                    # noqa: E402
from xlly_harness.cli.widths import dw, tokens         # noqa: E402
from xlly_harness.core import output_truncator as OT     # noqa: E402

#: 40 行、每行固定宽度的样本；行尾统一带 ``\n``。
LINES = ["step %02d: %s" % (i, "x" * 40) for i in range(40)]
SAMPLE = "\n".join(LINES) + "\n"
TOTAL_LINES = len(LINES)

#: 代理对样本：高位 + 低位分开存放，专门用来验证「不切半个字符」。
PAIR = "\ud83d\ude00"
SURROGATE_SAMPLE = "A" + PAIR * 80 + "Z"


def _split_char_result(res):
    """从结果里还原 head / tail（只用输出本身，不依赖 ``res.omitted``）。"""
    eol = "\r\n" if "\r\n" in res else "\n"
    block = eol + res.marker + eol
    pos = res.find(block)
    assert pos >= 0, "结果里找不到省略标记块：%r" % res.marker
    return res[:pos], res[pos + len(block):]


def _line_parts(res):
    """把行口径结果拆成 (头部行, 尾部行)，跳过唯一的那一行省略标记。"""
    lines = res.splitlines(keepends=True)
    hits = [i for i, line in enumerate(lines) if res.marker in line]
    assert len(hits) == 1, "省略标记应恰好占一行：%r" % hits
    index = hits[0]
    return lines[:index], lines[index + 1:]


def _lone_surrogates(text):
    """列出所有「落单」的代理码点位置（高位后必须跟低位，低位前必须有高位）。"""
    bad = []
    for i, ch in enumerate(text):
        code = ord(ch)
        if 0xD800 <= code <= 0xDBFF:
            if i + 1 >= len(text) or not 0xDC00 <= ord(text[i + 1]) <= 0xDFFF:
                bad.append(i)
        elif 0xDC00 <= code <= 0xDFFF:
            if i == 0 or not 0xD800 <= ord(text[i - 1]) <= 0xDBFF:
                bad.append(i)
    return bad


#: 与模块内同构的 SGR 识别；测试自己数一遍，避免用实现自证实现。
SGR_RE = re.compile(r"\x1b\[([0-9;:]*)m")


def _segments_by_marker(res):
    """按标记把结果切成 (头段, 标记, 尾段) 三段。"""
    head, tail = _split_char_result(res)
    return head, res.marker, tail


def _sgr_counts(segment):
    """数一段里「开色序列」与「复位序列」各多少条。"""
    opens = closes = 0
    for match in SGR_RE.finditer(segment):
        body = match.group(1).strip(";")
        if body in ("", "0"):
            closes += 1
        else:
            opens += 1
    return opens, closes


RESET = "\x1b[0m"


def _strict_partials(text):
    """严格找「ESC 开头但没等到 0x40-0x7E 终止字节」的 CSI 残片。

    与实现里的 ``seq_end`` 不同：``seq_end`` 是宽容口径（遇非法字节即视为
    序列到此为止），这里按 ECMA-48 严格判——拿不到终止符就是半个序列。
    测试不复用实现的判据，避免「用实现证明实现」。
    """
    bad = []
    n = len(text)
    for i, ch in enumerate(text):
        if ch != "\x1b":
            continue
        j = i + 1
        if j >= n:
            bad.append((i, "lone ESC at end"))
            continue
        if text[j] != "[":
            continue
        k = j + 1
        while k < n and 0x20 <= ord(text[k]) <= 0x3F:
            k += 1
        if not (k < n and 0x40 <= ord(text[k]) <= 0x7E):
            bad.append((i, repr(text[i:min(n, i + 8)])))
    return bad


def _strict_complete_spans(text):
    """严格口径下**能成立**的完整 CSI 区间；被中止的半序列不计入。

    与 ``_strict_partials`` 互补：那里找「有 ESC 但没终止字节」的残片，这里找
    「确实拿到了 0x40-0x7E 终止字节」的完整序列。判据独立于实现，用来验证
    「宽容区间只会更大」这条引理，避免拿实现自证实现。
    """
    spans = []
    n, i = len(text), 0
    while i < n:
        if text[i] != "\x1b" or i + 1 >= n or text[i + 1] != "[":
            i += 1
            continue
        k = i + 2
        while k < n and 0x20 <= ord(text[k]) <= 0x3F:
            k += 1
        if k < n and 0x40 <= ord(text[k]) <= 0x7E:
            spans.append((i, k + 1))
            i = k + 1
        else:
            i += 1
    return spans


def _token_spans(src):
    """源文里每个转义序列的 ``[start, end)`` 区间（用共享的 tokens 契约）。"""
    spans, pos = [], 0
    for is_escape, tok in tokens(src):
        if is_escape:
            spans.append((pos, pos + len(tok)))
        pos += len(tok)
    return spans


def _strip_trailing_reset(segment):
    """去掉段末注入的复位，用于按源文片段复算省略量。"""
    if segment.endswith(RESET):
        return segment[:-len(RESET)]
    return segment


class CharMetricTest(unittest.TestCase):
    """字符口径：头尾保留 + 省略量可复算 + 预算内。"""

    def test_01_keeps_head_and_tail(self):
        res = OT.truncate_chars(SAMPLE, 240)
        head, tail = _split_char_result(res)
        self.assertEqual(head, SAMPLE[:len(head)])
        self.assertEqual(tail, SAMPLE[-len(tail):])
        self.assertGreater(len(head), 0)
        self.assertGreater(len(tail), 0)
        self.assertIn("省略", res.marker)
        self.assertIn("字符", res.marker)

    def test_02_omission_recomputable_from_output(self):
        res = OT.truncate_chars(SAMPLE, 240)
        head, tail = _split_char_result(res)
        # 任务书要求的那条等式，只用输出里的 head / tail / omitted 复算。
        self.assertEqual(len(head) + len(tail) + res.omitted, len(SAMPLE))
        self.assertIn(str(res.omitted), res.marker)

    def test_03_result_within_budget_matrix(self):
        for total, limit in ((500, 240), (1200, 300), (300, 120), (80, 60)):
            with self.subTest(total=total, limit=limit):
                source = "".join(chr(97 + i % 26) for i in range(total))
                res = OT.truncate_chars(source, limit)
                self.assertLessEqual(len(res), limit)
                self.assertGreaterEqual(res.omitted, 1)
                head, tail = _split_char_result(res)
                self.assertEqual(head, source[:len(head)])
                self.assertEqual(tail, source[-len(tail):])
                self.assertEqual(len(head) + len(tail) + res.omitted,
                                 len(source))

    def test_04_no_op_when_within_budget(self):
        res = OT.truncate_chars("short text", 100)
        self.assertEqual(res, "short text")
        self.assertEqual(res.omitted, 0)
        self.assertFalse(res.truncated)
        self.assertEqual(res.marker, "")

    def test_05_custom_ratios(self):
        res = OT.truncate_chars(SAMPLE, 240, head_ratio=0.2, tail_ratio=0.6)
        head, tail = _split_char_result(res)
        self.assertGreater(len(tail), len(head))
        self.assertEqual(len(head) + len(tail) + res.omitted, len(SAMPLE))

    def test_06_default_ratios_are_40_40(self):
        self.assertEqual(OT.DEFAULT_HEAD_RATIO, 0.4)
        self.assertEqual(OT.DEFAULT_TAIL_RATIO, 0.4)
        res = OT.truncate_chars(SAMPLE, 400)
        head, tail = _split_char_result(res)
        self.assertLessEqual(abs(len(head) - len(tail)), 1)

    def test_07_custom_marker_is_single_line(self):
        res = OT.truncate_chars(SAMPLE, 120, marker="[...]")
        self.assertIn("\n[...]\n", res)
        self.assertEqual(res.marker, "[...]")
        head, tail = _split_char_result(res)
        self.assertEqual(len(head) + len(tail) + res.omitted, len(SAMPLE))
        self.assertLessEqual(len(res), 120)

    def test_08_never_splits_surrogate_pair(self):
        for limit in range(40, 121, 5):
            with self.subTest(limit=limit):
                res = OT.truncate_chars(SURROGATE_SAMPLE, limit)
                self.assertEqual(_lone_surrogates(res), [])
                head, tail = _split_char_result(res)
                self.assertEqual(len(head) + len(tail) + res.omitted,
                                 len(SURROGATE_SAMPLE))


class LineMetricTest(unittest.TestCase):
    """行口径：标记占一行且计入行数，省略行数不虚报，末行换行事实保留。"""

    def test_01_marker_takes_exactly_one_line(self):
        res = OT.truncate_lines(SAMPLE, 9)
        rendered = res.splitlines()
        self.assertLessEqual(len(rendered), 9)
        self.assertEqual(res.count(res.marker), 1)
        head_lines, tail_lines = _line_parts(res)
        self.assertEqual(len(rendered), len(head_lines) + 1 + len(tail_lines))

    def test_02_omitted_lines_match_result(self):
        for limit in (3, 4, 7, 9, 20):
            with self.subTest(limit=limit):
                res = OT.truncate_lines(SAMPLE, limit)
                result_lines = len(res.splitlines())
                self.assertEqual(res.omitted,
                                 TOTAL_LINES - (result_lines - 1))
                self.assertIn(str(res.omitted), res.marker)

    def test_03_last_line_without_newline_preserved(self):
        source = "l0\nl1\nl2\nl3\nl4"          # 5 行，末行无换行符
        res = OT.truncate_lines(source, 4)
        self.assertFalse(res.endswith("\n"))
        self.assertTrue(res.endswith("l4"))
        self.assertEqual(len(res.splitlines()), 3)   # 1 头 + 1 标记 + 1 尾
        self.assertEqual(res.omitted, 3)

    def test_04_crlf_style_preserved(self):
        source = "l0\r\nl1\r\nl2\r\nl3\r\nl4"
        res = OT.truncate_lines(source, 4)
        self.assertIn(res.marker + "\r\n", res)
        self.assertTrue(res.endswith("l4"))
        self.assertFalse(res.endswith("\n"))
        self.assertEqual(res.omitted, 3)

    def test_05_kept_lines_are_whole_source_lines(self):
        res = OT.truncate_lines(SAMPLE, 8)
        head_lines, tail_lines = _line_parts(res)
        self.assertEqual(head_lines, SAMPLE.splitlines(keepends=True)[:len(head_lines)])
        self.assertEqual(tail_lines,
                         SAMPLE.splitlines(keepends=True)[-len(tail_lines):])

    def test_06_long_single_line_is_not_a_line_problem(self):
        source = "x" * 5000
        res = OT.truncate_lines(source, 5)
        self.assertEqual(res, source)
        self.assertEqual(res.omitted, 0)

    def test_07_no_op_when_fits(self):
        res = OT.truncate_lines("a\nb\nc", 3)
        self.assertEqual(res, "a\nb\nc")
        self.assertEqual(res.omitted, 0)
        self.assertEqual(res.original_units, 3)


class WidthMetricTest(unittest.TestCase):
    """宽度口径：预算单位是列，委托 dw；省略量仍按字符报告。"""

    def test_01_cjk_width_budget(self):
        source = "汉" * 100
        res = OT.truncate_width(source, 41)
        self.assertLessEqual(dw(res), 41)
        self.assertLess(len(res), len(source))
        self.assertTrue(res.startswith("汉"))
        self.assertTrue(res.endswith("汉"))
        self.assertIn("省略", res.marker)

    def test_02_char_and_width_metrics_are_independent(self):
        source = "汉" * 100
        char_res = OT.truncate_chars(source, 60)
        width_res = OT.truncate_width(source, 60)
        # 字符口径只管 len，不管列宽：60 个码点的 CJK 远超 60 列。
        self.assertLessEqual(len(char_res), 60)
        self.assertGreater(dw(char_res), 60)
        # 宽度口径只管列宽：它保留的码点数明显少于 60。
        self.assertLessEqual(dw(width_res), 60)
        self.assertLess(len(width_res), 60)
        self.assertNotEqual(len(char_res), len(width_res))

    def test_03_emoji_width_budget(self):
        source = "👨‍👩‍👧‍👦" * 30
        res = OT.truncate_width(source, 30)
        self.assertLessEqual(dw(res), 30)
        self.assertEqual(_lone_surrogates(res), [])

    def test_04_ansi_sequences_not_cut(self):
        source = "\x1b[31m" + "a" * 300 + "\x1b[0m"
        res = OT.truncate_width(source, 60)
        self.assertLessEqual(dw(res), 60)
        self.assertTrue(res.startswith("\x1b[31m"))
        self.assertTrue(res.endswith("\x1b[0m"))
        head, _mark, tail = _segments_by_marker(res)
        # 原文 2 条 SGR（31m / 0m）+ 头段收口的 1 条注入复位 = 3 条，
        # 且每条都完整，没有半个 ESC 片段。
        self.assertEqual(res.count("\x1b"), 3)
        self.assertTrue(head.endswith("\x1b[0m"))
        self.assertIn("\x1b[0m", tail)

    def test_05_width_omission_recomputable(self):
        source = "汉" * 100
        res = OT.truncate_width(source, 41)
        head, tail = _split_char_result(res)
        self.assertEqual(head, source[:len(head)])
        self.assertEqual(tail, source[-len(tail):])
        self.assertEqual(len(head) + len(tail) + res.omitted, len(source))

    def test_06_no_op_when_fits(self):
        res = OT.truncate_width("汉字abc", 20)
        self.assertEqual(res, "汉字abc")
        self.assertEqual(res.omitted, 0)


class SgrColorTest(unittest.TestCase):
    """宽度口径的 SGR 收口：头段先闭合、尾段从头算、纯净文本不插复位。"""

    RESET = "\x1b[0m"

    def test_01_head_color_closed_before_marker(self):
        source = "\x1b[31m" + "R" * 200          # 整段红，原文没有复位
        res = OT.truncate_width(source, 60)
        head, mark, tail = _segments_by_marker(res)
        self.assertTrue(head.endswith(self.RESET))
        self.assertFalse(OT._sgr_state_after(head))
        self.assertNotIn("\x1b", mark)
        self.assertNotIn("\x1b", tail)           # 尾段原文无 SGR，不该被染色
        self.assertLessEqual(dw(res), 60)
        # 注入的复位是装饰：从源文片段复算，省略量仍然对得上。
        raw_head = head[:-len(self.RESET)]
        self.assertEqual(len(raw_head) + len(tail) + res.omitted, len(source))

    def test_02_tail_unclosed_color_gets_reset(self):
        source = "a" * 100 + "\x1b[32m" + "G" * 5
        res = OT.truncate_width(source, 60)
        head, _mark, tail = _segments_by_marker(res)
        self.assertIn("\x1b[32m", tail)          # 开色指令落在尾段内
        self.assertTrue(tail.endswith(self.RESET))
        self.assertEqual(tail.count(self.RESET), 1)
        self.assertFalse(OT._sgr_state_after(tail))
        self.assertNotIn("\x1b", head)
        self.assertLessEqual(dw(res), 60)
        raw_tail = tail[:-len(self.RESET)]
        self.assertEqual(len(head) + len(raw_tail) + res.omitted, len(source))

    def test_03_plain_text_gets_no_reset(self):
        res = OT.truncate_width("a" * 500, 60)
        self.assertNotIn("\x1b", res)
        self.assertEqual(res.unit, OT.UNIT_COL)

    def test_04_each_segment_is_self_consistent(self):
        source = "\x1b[31m" + "R" * 100 + "\x1b[0m" + "P" * 100
        res = OT.truncate_width(source, 60)
        head, mark, tail = _segments_by_marker(res)
        for name, segment in (("head", head), ("marker", mark), ("tail", tail)):
            with self.subTest(segment=name):
                opens, closes = _sgr_counts(segment)
                self.assertTrue(
                    opens == closes or not OT._sgr_state_after(segment),
                    "%s 段颜色状态没有闭合：%r" % (name, segment))
                self.assertFalse(OT._sgr_state_after(segment))
        self.assertEqual(_sgr_counts(head), (1, 1))   # 开色 + 注入复位
        self.assertLessEqual(dw(res), 60)

    def test_05_tail_does_not_inherit_color_from_omitted_middle(self):
        # 红段的开色指令整个落在被省略的中段里，尾段是红段的尾巴。
        source = "a" * 100 + "\x1b[31m" + "R" * 100
        res = OT.truncate_width(source, 60)
        head, _mark, tail = _segments_by_marker(res)
        self.assertEqual(set(tail), {"R"})
        self.assertNotIn("\x1b", tail)           # 不继承上文 → 不凭空上色
        self.assertNotIn("\x1b", head)
        self.assertNotIn("\x1b", res)            # 开色指令确实被省略掉了
        self.assertEqual(res.omitted, len(source) - len(head) - len(tail))
        self.assertLessEqual(dw(res), 60)


class AnsiBoundaryTest(unittest.TestCase):
    """字符 / 行口径也必须不切半个转义序列，并在段末收口颜色。"""

    def test_01_chars_head_never_halves_escape(self):
        source = "\x1b[31m" + "R" * 100
        for limit in range(27, 61):
            with self.subTest(limit=limit):
                res = OT.truncate_chars(source, limit)
                self.assertEqual(_strict_partials(res), [], repr(str(res)))
                head, _mark, _tail = _segments_by_marker(res)
                raw = _strip_trailing_reset(head)
                self.assertTrue(source.startswith(raw))
                self.assertFalse(any(lo < len(raw) < hi
                                     for lo, hi in _token_spans(source)))
                self.assertLessEqual(len(res), limit)

    def test_02_chars_tail_never_halves_escape(self):
        source = "A" * 100 + "\x1b[31m"
        for limit in range(27, 61):
            with self.subTest(limit=limit):
                res = OT.truncate_chars(source, limit)
                _head, _mark, tail = _segments_by_marker(res)
                raw = _strip_trailing_reset(tail)
                start = len(source) - len(raw)
                self.assertFalse(any(lo < start < hi
                                     for lo, hi in _token_spans(source)),
                                 "尾部从序列内部开始：%r" % (raw,))
                for fragment in ("[31m", "31m", "1m"):
                    self.assertFalse(raw.startswith(fragment),
                                     "尾部含 ESC 残片：%r" % (raw,))
                self.assertLessEqual(len(res), limit)

    def test_03_chars_head_color_closed_before_marker(self):
        source = "\x1b[31m" + "R" * 100
        res = OT.truncate_chars(source, 60)
        head, mark, tail = _segments_by_marker(res)
        self.assertTrue(head.endswith(RESET))
        self.assertFalse(OT._sgr_state_after(head))
        self.assertNotIn("\x1b", mark)
        self.assertNotIn("\x1b", tail)          # 尾段原文无 SGR，不被染色

    def test_04_chars_omission_recomputable_after_strip(self):
        source = "\x1b[31m" + "R" * 100
        for limit in (27, 33, 47, 60):
            with self.subTest(limit=limit):
                res = OT.truncate_chars(source, limit)
                head, _mark, tail = _segments_by_marker(res)
                kept = (len(_strip_trailing_reset(head))
                        + len(_strip_trailing_reset(tail)))
                self.assertEqual(kept + res.omitted, len(source))
                self.assertEqual(res.kept_units, kept)

    def test_05_chars_plain_text_gets_no_reset(self):
        res = OT.truncate_chars("a" * 200, 60)
        self.assertNotIn("\x1b", res)
        self.assertEqual(res.omitted, 200 - len(res) + len(res.marker) + 2)

    def test_06_chars_budget_holds_with_reset(self):
        source = "\x1b[31m" + "R" * 100
        for limit in (27, 28, 33, 47, 60, 99):
            with self.subTest(limit=limit):
                res = OT.truncate_chars(source, limit)
                self.assertLessEqual(len(res), limit)
                self.assertEqual(_strict_partials(res), [])

    def test_07_chars_escape_reserve_raises_earlier(self):
        # 纯文本 19 能过；同样尺寸含转义时要多留 8 个复位额度，因此报太小。
        self.assertLessEqual(len(OT.truncate_chars("R" * 105, 19)), 19)
        with self.assertRaises(ValueError):
            OT.truncate_chars("\x1b[31m" + "R" * 100, 19)

    def test_08_lines_close_color_before_marker(self):
        source = "".join("\x1b[32mline %02d\n" % i for i in range(20))
        res = OT.truncate_lines(source, 5)
        head_lines, tail_lines = _line_parts(res)
        head_text = "".join(head_lines)
        self.assertTrue(head_text.endswith(RESET + "\n"))
        self.assertFalse(OT._sgr_state_after(head_text))
        self.assertFalse(OT._sgr_state_after("".join(tail_lines)))

    def test_09_lines_line_count_and_omission_unchanged(self):
        source = "".join("\x1b[32mline %02d\n" % i for i in range(20))
        res = OT.truncate_lines(source, 5)
        rendered = len(res.splitlines())
        self.assertLessEqual(rendered, 5)
        self.assertEqual(res.omitted, 20 - (rendered - 1))
        self.assertEqual(_strict_partials(res), [])

    def test_10_chars_idempotent_with_sgr(self):
        source = "\x1b[31m" + "R" * 100
        for limit in (27, 40, 60):
            with self.subTest(limit=limit):
                first = OT.truncate_chars(source, limit)
                second = OT.truncate_chars(first, limit)
                self.assertEqual(str(second), str(first))
                self.assertEqual(second.omitted, 0)

    def test_11_chars_tail_collapse_is_intentional(self):
        """尾部预算整段落在文末转义序列内时，尾段塌空是有意行为。

        屏幕上只剩「开头 + 省略 N ...」、没有结尾，读者会先当 bug 报。这里把
        「塌空但账目仍然守恒」钉成断言，免得下一个人改吸附逻辑把它当缺陷修掉。
        """
        source = "A" * 100 + "\x1b[31m"
        for limit in (27, 33):
            with self.subTest(limit=limit):
                res = OT.truncate_chars(source, limit)
                head, mark, tail = _segments_by_marker(res)
                raw_head = _strip_trailing_reset(head)
                raw_tail = _strip_trailing_reset(tail)
                self.assertGreater(len(raw_head), 0)
                self.assertEqual(raw_tail, "")          # 尾段整段塌空
                self.assertTrue(mark)
                self.assertIn(mark, res)                # 标记仍在结果里
                kept = len(raw_head) + len(raw_tail)
                self.assertEqual(res.omitted, len(source) - kept)
                self.assertEqual(kept + res.omitted, len(source))
                self.assertEqual(res.kept_units, kept)
                self.assertLessEqual(len(res), limit)

    def test_12_lenient_span_never_splits_strict_sequence(self):
        """宽容实现判据与严格测试判据分歧时，切点也不会落在完整序列内部。

        输入取「畸形 CSI 前缀 + 换行 + 正文」：实现侧 ``_escape_spans`` 认为
        ``\\x1b[3`` 是一条到此为止的序列 ``[0, 3)``；严格 ECMA-48 认为它没有
        终止字节、压根不是完整序列——两者确实分歧，但严格侧没有「可被劈开的
        完整序列」，分歧因此不产生残片。
        """
        source = "\x1b[3" + "\n" + "R" * 100
        self.assertEqual(OT._escape_spans(source), [(0, 3)])
        self.assertEqual(_strict_complete_spans(source), [])
        self.assertNotEqual(_strict_partials(source), [])   # 分歧确实存在

        # 头切点落进宽容区间内部（limit=27 只够 1 个字符）-> 退回区间起点 0。
        res = OT.truncate_chars(source, 27)
        head, _mark, _tail = _segments_by_marker(res)
        self.assertEqual(_strip_trailing_reset(head), "")

        # 切点正好等于宽容区间终点（limit=33 的预算恰好给头段 3 个字符）：
        # 不吸附，保留的是源文自带的畸形前缀；它后面紧跟注入的换行，终端在
        # C0 控制字节处中止 CSI，不会把标记文字吞成参数。
        res = OT.truncate_chars(source, 33)
        head, _mark, _tail = _segments_by_marker(res)
        self.assertEqual(_strip_trailing_reset(head), source[:3])
        self.assertEqual(source[3], "\n")
        self.assertTrue(str(res)[len(head):].startswith("\n"))
        self.assertLessEqual(len(res), 33)

    def test_13_lenient_span_covers_strict_complete(self):
        """引理：严格完整序列必被某条宽容区间完整覆盖，故吸附不会切出半个。

        宽容区间更大 => 落在 ``(start, stop)`` 内的切点必然也落在某条宽容区间
        内 => 头吸附退到区间起点（≤ start）、尾吸附前移到区间终点（≥ stop）。
        两边都只会把切点推得更外，不会留半个严格完整序列。
        """
        corpus = ["\x1b[31m", "\x1b[m", "\x1b[1 q", "\x1b[?25l",
                  "\x1b[3", "\x1b[", "\x1b[3\n", "\x1b[31"]
        for source in corpus:
            with self.subTest(source=source):
                lenient = OT._escape_spans(source)
                for start, stop in _strict_complete_spans(source):
                    self.assertTrue(
                        any(lo <= start and stop <= hi for lo, hi in lenient),
                        "严格完整序列 %r 未被宽容区间覆盖：%r"
                        % ((start, stop), lenient))
                    for cut in range(start + 1, stop):
                        self.assertLessEqual(
                            OT._snap_head_out(lenient, cut), start)
                        self.assertGreaterEqual(
                            OT._snap_tail_out(lenient, cut), stop)

        # 同一份源文里同时有畸形前缀与完整 SGR：逐 limit 检查真实结果的切点。
        mixed = "\x1b[3" + "\n" + "R" * 100 + "\x1b[32m" + "G" * 20
        complete = _strict_complete_spans(mixed)
        self.assertEqual(complete, [(104, 109)])
        for limit in range(27, 121):
            res = OT.truncate_chars(mixed, limit)
            if not res.omitted:
                continue
            head, _mark, tail = _segments_by_marker(res)
            cut_head = len(_strip_trailing_reset(head))
            cut_tail = len(mixed) - len(_strip_trailing_reset(tail))
            for start, stop in complete:
                self.assertFalse(start < cut_head < stop,
                                 "limit=%d 头切点 %d 落在 %r 内"
                                 % (limit, cut_head, (start, stop)))
                self.assertFalse(start < cut_tail < stop,
                                 "limit=%d 尾切点 %d 落在 %r 内"
                                 % (limit, cut_tail, (start, stop)))
            self.assertLessEqual(len(res), limit)


class IdempotencyTest(unittest.TestCase):
    """已截断结果再截一次：未超预算就原样返回，不叠标记。"""

    def test_01_chars(self):
        first = OT.truncate_chars(SAMPLE, 240)
        second = OT.truncate_chars(first, 240)
        self.assertEqual(second, first)
        self.assertEqual(second.omitted, 0)
        self.assertEqual(second.marker, "")
        self.assertEqual(second.count(first.marker), 1)

    def test_02_lines(self):
        first = OT.truncate_lines(SAMPLE, 8)
        second = OT.truncate_lines(first, 8)
        self.assertEqual(second, first)
        self.assertEqual(second.omitted, 0)
        self.assertEqual(second.count(first.marker), 1)

    def test_03_width(self):
        first = OT.truncate_width("汉" * 100, 41)
        second = OT.truncate_width(first, 41)
        self.assertEqual(second, first)
        self.assertEqual(second.omitted, 0)
        self.assertEqual(second.count(first.marker), 1)


class LimitValidationTest(unittest.TestCase):
    """limit / ratio / marker 的非法输入必须显式报错，不许静默强转。"""

    ENTRIES = ("truncate_chars", "truncate_lines", "truncate_width")

    def test_01_negative_limit_is_value_error(self):
        for name in self.ENTRIES:
            with self.subTest(entry=name):
                fn = getattr(OT, name)
                with self.assertRaises(ValueError):
                    fn(SAMPLE, -1)

    def test_02_bool_limit_is_type_error(self):
        for name in self.ENTRIES:
            with self.subTest(entry=name):
                fn = getattr(OT, name)
                with self.assertRaises(TypeError):
                    fn(SAMPLE, True)

    def test_03_numeric_string_is_type_error(self):
        for name in self.ENTRIES:
            with self.subTest(entry=name):
                fn = getattr(OT, name)
                with self.assertRaises(TypeError):
                    fn(SAMPLE, "100")

    def test_04_float_and_none_are_type_error(self):
        for name in self.ENTRIES:
            for bad in (100.0, None):
                with self.subTest(entry=name, bad=bad):
                    fn = getattr(OT, name)
                    with self.assertRaises(TypeError):
                        fn(SAMPLE, bad)

    def test_05_too_small_budget_is_value_error(self):
        with self.assertRaises(ValueError) as cm:
            OT.truncate_chars(SAMPLE, 5)
        self.assertIn("太小", str(cm.exception))
        with self.assertRaises(ValueError):
            OT.truncate_lines(SAMPLE, 2)
        with self.assertRaises(ValueError):
            OT.truncate_width("汉" * 100, 3)

    def test_06_ratio_validation(self):
        with self.assertRaises(ValueError):
            OT.truncate_chars(SAMPLE, 100, head_ratio=0, tail_ratio=0)
        with self.assertRaises(ValueError):
            OT.truncate_chars(SAMPLE, 100, head_ratio=0.7, tail_ratio=0.5)
        with self.assertRaises(ValueError):
            OT.truncate_chars(SAMPLE, 100, head_ratio=-0.1)
        with self.assertRaises(TypeError):
            OT.truncate_chars(SAMPLE, 100, head_ratio=True)

    def test_07_marker_validation(self):
        with self.assertRaises(ValueError):
            OT.truncate_chars(SAMPLE, 100, marker="a\nb")
        with self.assertRaises(ValueError):
            OT.truncate_chars(SAMPLE, 100, marker="")
        with self.assertRaises(TypeError):
            OT.truncate_chars(SAMPLE, 100, marker=123)


class NoRedactionTest(unittest.TestCase):
    """只负责长度：敏感内容原样保留，不脱敏、不改写。"""

    def test_01_secret_in_head_and_email_in_tail_survive(self):
        secret = "sk-proj-abcdefghijklmnop1234"
        email = "alice@example.com"
        source = secret + "\n" + "y" * 400 + "\n" + email
        res = OT.truncate_chars(source, 140)
        self.assertIn(secret, res)
        self.assertIn(email, res)
        self.assertEqual(res.count(secret), 1)
        self.assertNotIn("***", res)

    def test_02_marker_is_the_only_insertion(self):
        source = "z" * 500
        res = OT.truncate_chars(source, 120)
        head, tail = _split_char_result(res)
        self.assertEqual(head, "z" * len(head))
        self.assertEqual(tail, "z" * len(tail))


class I18nTest(unittest.TestCase):
    """标记文案走 i18n key；10 语种兜底齐全，占位符一致。"""

    def tearDown(self):
        I18N.reset_override()

    def test_01_fallback_covers_all_languages(self):
        for msg_key, table in OT._FALLBACK.items():
            with self.subTest(key=msg_key):
                self.assertEqual(set(table), set(I18N.LANGS))
                for lang, template in table.items():
                    self.assertIn("{n}", template, "%s 缺占位符：%s"
                                  % (lang, msg_key))

    def test_02_zh_marker(self):
        self.assertIn("省略", OT.marker_text(OT.UNIT_CHAR, 7))
        self.assertIn("字符", OT.marker_text(OT.UNIT_CHAR, 7))
        self.assertIn("行", OT.marker_text(OT.UNIT_LINE, 7))

    def test_03_en_marker(self):
        I18N.set_language("en", persist=False)
        self.assertIn("characters omitted", OT.marker_text(OT.UNIT_CHAR, 7))
        self.assertIn("lines omitted", OT.marker_text(OT.UNIT_LINE, 7))

    def test_04_all_languages_render_placeholder(self):
        for lang in I18N.LANGS:
            I18N.set_language(lang, persist=False)
            for unit in (OT.UNIT_CHAR, OT.UNIT_LINE):
                with self.subTest(lang=lang, unit=unit):
                    text = OT.marker_text(unit, 1234)
                    self.assertIn("1234", text)
                    self.assertNotIn("{n}", text)


class ResultObjectTest(unittest.TestCase):
    """结果仍是 str，额外指标只挂在顶层对象上。"""

    def test_01_is_str_with_metrics(self):
        res = OT.truncate_chars(SAMPLE, 240)
        self.assertIsInstance(res, str)
        self.assertEqual(str(res), res)
        self.assertEqual(res.unit, OT.UNIT_CHAR)
        self.assertEqual(res.omitted_unit, OT.UNIT_CHAR)
        self.assertEqual(res.original_units, len(SAMPLE))
        self.assertEqual(res.kept_units, len(res) - len(res.marker) - 2)
        self.assertTrue(res.truncated)

    def test_02_slicing_drops_metrics(self):
        res = OT.truncate_chars(SAMPLE, 240)
        with self.assertRaises(AttributeError):
            _ = res[:10].omitted

    def test_03_unit_is_budget_metric_and_differs_per_entry(self):
        chars = OT.truncate_chars(SAMPLE, 240)
        lines = OT.truncate_lines(SAMPLE, 8)
        width = OT.truncate_width("汉" * 100, 41)
        self.assertEqual(chars.unit, OT.UNIT_CHAR)
        self.assertEqual(lines.unit, OT.UNIT_LINE)
        self.assertEqual(width.unit, OT.UNIT_COL)
        self.assertEqual(len({chars.unit, lines.unit, width.unit}), 3)
        # 宽度入口：预算口径是列，省略量口径是字符，两者可判且不可互换。
        self.assertEqual(width.omitted_unit, OT.UNIT_CHAR)
        self.assertNotEqual(width.unit, width.omitted_unit)
        self.assertEqual(width.original_units, dw("汉" * 100))
        self.assertLessEqual(width.kept_units + dw(width.marker), 41)


def _demo():
    """直接运行时的「省略量可复算」实测输出（不参与断言）。"""
    print("\n" + "=" * 72)
    print("复算口径：chars / width 按字符数复算，lines 按行数复算；"
          "width 的预算另有列数（unit='col'）。")
    cases = (
        ("chars", OT.truncate_chars(SAMPLE, 240), len(SAMPLE)),
        ("lines", OT.truncate_lines(SAMPLE, 9), TOTAL_LINES),
        ("width", OT.truncate_width("汉" * 100, 41), 100),
    )
    for name, res, original in cases:
        if name == "lines":
            head, tail = _line_parts(res)
            kept = len(head) + len(tail)
        else:
            head, tail = _split_char_result(res)
            kept = len(head) + len(tail)
        print("[%s] original=%d kept=%d omitted=%d result_len=%d"
              % (name, original, kept, res.omitted, len(res)))
        print("      len(head)=%d + len(tail)=%d + omitted=%d == %d  -> %s"
              % (len(head), len(tail), res.omitted, original,
                 "OK" if len(head) + len(tail) + res.omitted == original
                 else "MISMATCH"))
        print("      marker=%r" % res.marker)
        print("      unit=%r omitted_unit=%r original_units=%r kept_units=%r"
              % (res.unit, res.omitted_unit, res.original_units,
                 res.kept_units))
    color_res = OT.truncate_width("\x1b[31m" + "R" * 200, 60)
    color_head, _mark, color_tail = _segments_by_marker(color_res)
    print("[sgr] head 段末=%r  head 结束仍开色=%s  tail 含 SGR=%s  总宽=%d"
          % (color_head[-4:], OT._sgr_state_after(color_head),
             "\x1b" in color_tail, dw(color_res)))
    print("=" * 72)


if __name__ == "__main__":
    _RESULT = unittest.main(exit=False, verbosity=2).result
    _demo()
    sys.exit(0 if _RESULT.wasSuccessful() else 1)

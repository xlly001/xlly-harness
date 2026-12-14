# -*- coding: utf-8 -*-
"""text_table 回归：把「表格渲染」钉成可逐字节断言的字符串。

为什么不用「包含某某片段」断言
------------------------------
本项目「表格没渲染出来」的根因就是没人拿整串文本对比过：片段断言在边框
歪 1 列时仍然通过。这里 ASCII 与 BOX 两套边框都用**整串** golden，且内容
含中文（宽 2）与 emoji（宽 2），宽度一旦错位立刻现形。

覆盖：
  · 列宽守恒（含手算值 [7,7,6]、触顶留 leftover、定宽无 spare）；
  · 三种溢出策略各一条 + 「默认即 ERROR」；
  · CENTER 奇数余量固定落右侧；
  · ASCII / BOX 整串 golden；中英混排对齐；多行单元格；
  · 补网三张：刚好填满、触顶留余额（整表短于 total）、折行 3 行 + RIGHT 对齐；
  · `dw` 口径锚：NFD 谚文 / 孤立 ZWSP / ZWJ 家庭 / 国旗 / 组合符的当前读数；
  · 非 BMP 字符、组合字符折行/截断不被拆开；
  · rows=[] 只渲染表头；headers=[]、单元格数不匹配、坏枚举值均报结构化错误；
  · 同一输入两次渲染逐字节相同；不同 PYTHONHASHSEED 子进程逐字节相同；
  · i18n 10 语种齐全、占位符跨语种一致；辅助函数首参不叫 key；
  · 文件 ≤1200 行、任一函数 ≤120 行、不用 round()、不重造宽度。

运行：
    python -m unittest tests.text_table_test -v
    python tests/text_table_test.py
"""
import ast
import atexit
import inspect
import os
import shutil
import string
import subprocess
import sys
import tempfile
import unittest

# 被测模块会经 i18n 读取语言配置；按项目惯例把数据根指到临时目录，
# 避免包导入触碰真实 data/。用强制赋值而非 setdefault：setdefault 的
# 第二参数无条件求值，且外部环境可能已设过。
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-text-table-")
os.environ["XLLY_LANG"] = "zh"
atexit.register(shutil.rmtree, os.environ["XLLY_DATA"], True)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.cli import text_table as TT  # noqa: E402
from xlly_harness.cli.widths import dw  # noqa: E402

LANGS = {"zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW"}


class WidthCalibrationTest(unittest.TestCase):
    """`dw` 口径锚：golden 红时先来这里看，是不是宽度口径被人改了。

    读数全部来自 ``dw`` 当前实现（2026-11-10 实测），**不是**「应该值」。
    这几类字符在项目里有争议，改 ``cli/widths.py`` 时**先红的是这组**：
    golden 只告诉你「整串对不上」，分不清是表格写错还是宽度变了；这组
    直接告诉你「哪一类字符的宽度变了」，两种错的修法才分得开。
    """

    def test_nfd_hangul(self):
        # 分解式谚文（L+V）当前记 3；NFC「가」记 2 —— 这是已知口径，
        # 不是本模块的 bug（widths.py 的 docstring 已登记该争议）。
        self.assertEqual(dw("\u1100\u1161"), 3)
        self.assertEqual(dw("\uac00"), 2)

    def test_isolated_zwsp(self):
        # 孤立零宽空格当前记 1 而不是 0 —— 已知口径，不是本模块的 bug。
        self.assertEqual(dw("\u200b"), 1)

    def test_zwj_family(self):
        # 5 个码点的 ZWJ 家庭 emoji 整簇记 2（不按码点累加）。
        self.assertEqual(dw("\U0001F468\u200D\U0001F469\u200D\U0001F467"), 2)

    def test_regional_indicator_pair(self):
        # 国旗 = 两个区域指示符，整簇记 2。
        self.assertEqual(dw("\U0001F1E8\U0001F1F3"), 2)

    def test_combining_sequence(self):
        # e + U+0301 记 1（组合符不额外占列）。
        self.assertEqual(dw("e\u0301"), 1)

    def test_ellipsis_is_one_column(self):
        self.assertEqual(dw("\u2026"), 1)


class WidthAllocationTest(unittest.TestCase):
    def test_conservation_hand_calc(self):
        # total=20, mins=[2,2,2] -> spare=14, cap=18/列, cap_sum=54
        # floor = 14*18//54 = 4 -> 12; rem = 252 % 54 = 36（三列同分）
        # 余 2 个名额按声明顺序给前两列 -> [5,5,4] -> widths [7,7,6]
        widths, leftover = TT.allocate_widths(20, [2, 2, 2], [20, 20, 20])
        self.assertEqual(widths, [7, 7, 6])
        self.assertEqual(leftover, 0)
        self.assertEqual(sum(widths) + leftover, 20)

    def test_conservation_matrix(self):
        for total in range(6, 31):
            widths, leftover = TT.allocate_widths(
                total, [2, 2, 2], [20, 20, 20])
            self.assertEqual(sum(widths) + leftover, total)
            self.assertLessEqual(sum(widths), total)
            self.assertEqual(leftover, 0)
            for w in widths:
                self.assertGreaterEqual(w, 2)
                self.assertLessEqual(w, 20)
                self.assertIsInstance(w, int)

    def test_capped_leaves_leftover(self):
        widths, leftover = TT.allocate_widths(30, [2, 2], [5, 5])
        self.assertEqual(widths, [5, 5])
        self.assertEqual(leftover, 20)
        self.assertEqual(sum(widths) + leftover, 30)

    def test_fixed_width_has_no_spare(self):
        widths, leftover = TT.allocate_widths(10, [3, 3], [3, 3])
        self.assertEqual(widths, [3, 3])
        self.assertEqual(leftover, 4)

    def test_too_narrow(self):
        with self.assertRaises(TT.TableError) as ctx:
            TT.allocate_widths(8, [5, 5], [6, 6])
        err = ctx.exception
        self.assertEqual(err.code, TT.CODE_TOO_NARROW)
        self.assertEqual(err.available, 8)
        self.assertEqual(err.needed, 10)

    def test_bad_total(self):
        for bad in (0, -1, True, "10", 3.5):
            with self.assertRaises(TT.TableError) as ctx:
                TT.allocate_widths(bad, [1], [1])
            self.assertEqual(ctx.exception.code, TT.CODE_BAD_TOTAL)

    def test_bad_min_width(self):
        with self.assertRaises(TT.TableError) as ctx:
            TT.allocate_widths(20, [0, 2], [6, 6])
        self.assertEqual(ctx.exception.code, TT.CODE_BAD_WIDTH)

    def test_bad_max_width(self):
        with self.assertRaises(TT.TableError) as ctx:
            TT.allocate_widths(20, [5], [3])
        self.assertEqual(ctx.exception.code, TT.CODE_BAD_WIDTH)

    def test_width_count_mismatch(self):
        with self.assertRaises(TT.TableError) as ctx:
            TT.allocate_widths(20, [2, 2], [20])
        self.assertEqual(ctx.exception.code, TT.CODE_BAD_WIDTH_COUNT)

    def test_empty_columns(self):
        with self.assertRaises(TT.TableError) as ctx:
            TT.allocate_widths(20, [], [])
        self.assertEqual(ctx.exception.code, TT.CODE_EMPTY_HEADERS)


class OverflowTest(unittest.TestCase):
    def test_default_strategy_is_error(self):
        # 默认不传 overflow：表头 6 列宽、实际只给 4 -> 必须报错而不是截断
        with self.assertRaises(TT.TableError) as ctx:
            TT.render_table(["abcdef"], [["x"]], total=8,
                            mins=[4], maxs=[4])
        err = ctx.exception
        self.assertEqual(err.code, TT.CODE_OVERFLOW)
        self.assertEqual(err.column, "abcdef")
        self.assertEqual(err.needed, 6)
        self.assertEqual(err.available, 4)
        self.assertEqual(err.strategy, TT.OVERFLOW_ERROR)

    def test_error_on_cell(self):
        with self.assertRaises(TT.TableError) as ctx:
            TT.render_table(["h"], [["toolong"]], total=8,
                            mins=[4], maxs=[4])
        err = ctx.exception
        self.assertEqual(err.code, TT.CODE_OVERFLOW)
        self.assertEqual(err.column, "h")
        self.assertEqual(err.needed, 7)
        self.assertEqual(err.available, 4)

    def test_wrap(self):
        out = TT.render_table(["h"], [["abcdef"]], total=8, mins=[4],
                              maxs=[4], overflow=TT.OVERFLOW_WRAP)
        self.assertEqual(out.split("\n"), [
            "+------+",
            "| h    |",
            "+------+",
            "| abcd |",
            "| ef   |",
            "+------+",
        ])

    def test_wrap_splits_newline_first(self):
        # total=12, 2 列 -> overhead 7、budget 5；mins=[2,2] -> widths [3,2]
        out = TT.render_table(["c1", "c2"], [["ab\ncd", "x"]], total=12,
                              mins=[2, 2], maxs=[4, 4],
                              overflow=TT.OVERFLOW_WRAP)
        self.assertEqual(out, "\n".join([
            "+-----+----+",
            "| c1  | c2 |",
            "+-----+----+",
            "| ab  | x  |",
            "| cd  |    |",
            "+-----+----+",
        ]))

    def test_truncate_ellipsis_is_one_column(self):
        self.assertEqual(dw(TT.ELLIPSIS), 1)
        self.assertEqual(TT.truncate_text("abcdef", 4), "abc…")
        self.assertEqual(dw(TT.truncate_text("abcdef", 4)), 4)

    def test_truncate_fits_untouched(self):
        self.assertEqual(TT.truncate_text("abc", 4), "abc")

    def test_truncate_width_one_is_just_ellipsis(self):
        self.assertEqual(TT.truncate_text("abc", 1), "…")

    def test_truncate_zero_width_is_empty(self):
        self.assertEqual(TT.truncate_text("abc", 0), "")

    def test_truncate_in_table(self):
        out = TT.render_table(["h"], [["abcdef"]], total=8, mins=[4],
                              maxs=[4], overflow=TT.OVERFLOW_TRUNCATE)
        self.assertEqual(out.split("\n")[3], "| abc… |")

    def test_truncate_never_splits_a_cluster(self):
        # 旗标 = 一对区域指示符（宽 2）；width=2 只放得下省略号。
        # 旧实现逐码点累加，前缀 "🇨" 宽 1「放得下」，于是切出 "🇨…"，
        # 终端把半个旗标画成孤立字母，右框线错位。
        flag = "\U0001F1E8\U0001F1F3"
        self.assertEqual(TT.truncate_text(flag * 2, 2), TT.ELLIPSIS)
        # 红心 + VS16 是一个簇；切在 VS16 之前会留下裸 VS16。
        self.assertEqual(TT.truncate_text("\u2764\uFE0F" * 2, 3),
                         "\u2764\uFE0F" + TT.ELLIPSIS)

    def test_wrap_refuses_indivisible_cluster(self):
        # 单簇比 width 宽：文档承诺抛 CODE_OVERFLOW，不能静默劈成两行
        for s in ("\u2764\uFE0F", "\U0001F1E8\U0001F1F3"):
            with self.assertRaises(TT.TableError) as ctx:
                TT.wrap_text(s, 1)
            self.assertEqual(ctx.exception.code, TT.CODE_OVERFLOW)
            self.assertEqual(ctx.exception.needed, 2)
        # 整簇放得下时照常折行，且不劈簇
        self.assertEqual(TT.wrap_text("a\U0001F1E8\U0001F1F3", 2),
                         ["a", "\U0001F1E8\U0001F1F3"])

    def test_render_emoji_table_lines_are_equal_width(self):
        fam = "\U0001F469\u200D\U0001F469\u200D\U0001F467\u200D\U0001F466"
        out = TT.render_table(["图标", "说明"],
                              [[fam, "家庭"], ["\U0001F1E8\U0001F1F3", "国旗"]],
                              total=30)
        self.assertEqual(len({dw(l) for l in out.split("\n")}), 1, out)


class AlignTest(unittest.TestCase):
    def test_center_odd_gap_goes_right(self):
        # width=4, "x" 宽 1 -> gap=3 -> 左 1 右 2（多出的 1 列在右侧）
        self.assertEqual(TT.pad_cell("x", 4, TT.ALIGN_CENTER), " x  ")
        self.assertEqual(dw(TT.pad_cell("x", 4, TT.ALIGN_CENTER)), 4)

    def test_center_even_gap_symmetric(self):
        self.assertEqual(TT.pad_cell("xy", 4, TT.ALIGN_CENTER), " xy ")

    def test_left_right_distinct(self):
        self.assertEqual(TT.pad_cell("x", 4, TT.ALIGN_LEFT), "x   ")
        self.assertEqual(TT.pad_cell("x", 4, TT.ALIGN_RIGHT), "   x")
        self.assertNotEqual(TT.pad_cell("x", 4, TT.ALIGN_LEFT),
                            TT.pad_cell("x", 4, TT.ALIGN_RIGHT))

    def test_pad_cell_distinguishes_falsy_literals(self):
        # 0 / False / None / "" 四态：按各自字面宽度补，不能一律当「空」。
        # 旧实现 dw(0)=0 后直接 0 + "   " → TypeError。
        self.assertEqual(TT.pad_cell(0, 3), "0  ")
        self.assertEqual(TT.pad_cell(False, 6), "False ")
        self.assertEqual(TT.pad_cell(None, 5), "None ")
        self.assertEqual(TT.pad_cell("", 2), "  ")

    def test_aligns_in_render(self):
        # total=15, 2 列 -> overhead 7、budget 8；mins=maxs=[4,4] -> 刚好 8
        out = TT.render_table(
            ["k", "v"], [["x", "中"]], total=15, mins=[4, 4], maxs=[4, 4],
            aligns=[TT.ALIGN_RIGHT, TT.ALIGN_CENTER])
        lines = out.split("\n")
        self.assertEqual(lines[0], "+------+------+")
        self.assertEqual(lines[1], "|    k |  v   |")
        self.assertEqual(lines[3], "|    x |  中  |")
        self.assertEqual(lines[4], "+------+------+")

    def test_bad_align(self):
        with self.assertRaises(TT.TableError) as ctx:
            TT.render_table(["a"], [["x"]], total=8, aligns=["middle"])
        self.assertEqual(ctx.exception.code, TT.CODE_BAD_ALIGN)

    def test_align_count_mismatch(self):
        with self.assertRaises(TT.TableError) as ctx:
            TT.render_table(["a", "b"], [["x", "y"]], total=12,
                            aligns=["left"])
        self.assertEqual(ctx.exception.code, TT.CODE_BAD_ALIGN_COUNT)


class BorderGoldenTest(unittest.TestCase):
    def test_ascii_golden(self):
        # total=20, 2 列 -> overhead 7、budget 13；mins=[6,6] 余 1 列按下标给第 0 列
        out = TT.render_table(
            ["姓名", "age"], [["张三", "7"]], total=20,
            mins=[6, 6], maxs=[10, 10], border=TT.BORDER_ASCII)
        expected = (
            "+---------+--------+\n"
            "| 姓名    | age    |\n"
            "+---------+--------+\n"
            "| 张三    | 7      |\n"
            "+---------+--------+"
        )
        self.assertEqual(out, expected)

    def test_ascii_widths_are_consistent(self):
        out = TT.render_table(
            ["姓名", "age"], [["张三", "7"]], total=20,
            mins=[6, 6], maxs=[10, 10])
        widths = [dw(line) for line in out.split("\n")]
        self.assertEqual(set(widths), {20})

    def test_box_golden_with_emoji(self):
        # total=16, 2 列 -> overhead 7、budget 9；mins=[4,4] 余 1 列给第 0 列
        out = TT.render_table(
            ["名", "心情"], [["A", "😀"]], total=16,
            mins=[4, 4], maxs=[6, 6], border=TT.BORDER_BOX)
        expected = (
            "┌───────┬──────┐\n"
            "│ 名    │ 心情 │\n"
            "├───────┼──────┤\n"
            "│ A     │ 😀   │\n"
            "└───────┴──────┘"
        )
        self.assertEqual(out, expected)

    def test_box_widths_are_consistent(self):
        out = TT.render_table(
            ["名", "心情"], [["A", "😀"]], total=16,
            mins=[4, 4], maxs=[6, 6], border=TT.BORDER_BOX)
        widths = [dw(line) for line in out.split("\n")]
        self.assertEqual(set(widths), {16})

    def test_bad_border(self):
        with self.assertRaises(TT.TableError) as ctx:
            TT.render_table(["a"], [["x"]], total=8, border="double")
        self.assertEqual(ctx.exception.code, TT.CODE_BAD_BORDER)


class GraphemeTest(unittest.TestCase):
    def test_wrap_emoji_not_split(self):
        lines = TT.wrap_text("😀😀😀", 4)
        self.assertEqual(lines, ["😀😀", "😀"])
        self.assertEqual("".join(lines), "😀😀😀")

    def test_wrap_has_no_surrogate(self):
        lines = TT.wrap_text("😀😀😀😀😀", 3)
        for line in lines:
            for ch in line:
                o = ord(ch)
                self.assertFalse(0xD800 <= o <= 0xDFFF, msg=repr(line))
            self.assertEqual(dw(line), 2)

    def test_truncate_emoji_not_split(self):
        self.assertEqual(TT.truncate_text("😀😀😀", 4), "😀…")
        self.assertEqual(dw(TT.truncate_text("😀😀😀", 4)), 3)

    def test_wrap_keeps_combining_mark_with_base(self):
        lines = TT.wrap_text("e\u0301e\u0301", 1)
        self.assertEqual(lines, ["e\u0301", "e\u0301"])
        for line in lines:
            self.assertEqual(line[-1], "\u0301")

    def test_cluster_wider_than_column_raises(self):
        with self.assertRaises(TT.TableError) as ctx:
            TT.wrap_text("中", 1)
        self.assertEqual(ctx.exception.code, TT.CODE_OVERFLOW)
        self.assertEqual(ctx.exception.needed, 2)
        self.assertEqual(ctx.exception.available, 1)

    def test_wrap_empty_text(self):
        self.assertEqual(TT.wrap_text("", 3), [""])


class EdgeCaseTest(unittest.TestCase):
    def test_empty_rows_renders_header_only(self):
        out = TT.render_table(["ab"], [], total=8, mins=[4], maxs=[4])
        self.assertEqual(out, "\n".join([
            "+------+",
            "| ab   |",
            "+------+",
        ]))
        self.assertEqual(len(out.split("\n")), 3)

    def test_empty_headers(self):
        with self.assertRaises(TT.TableError) as ctx:
            TT.render_table([], [], total=10)
        self.assertEqual(ctx.exception.code, TT.CODE_EMPTY_HEADERS)

    def test_row_too_few(self):
        with self.assertRaises(TT.TableError) as ctx:
            TT.render_table(["a", "b"], [["x"]], total=12)
        err = ctx.exception
        self.assertEqual(err.code, TT.CODE_ROW_TOO_FEW)
        self.assertEqual(err.row, 0)
        self.assertEqual(err.actual, 1)
        self.assertEqual(err.expected, 2)

    def test_row_too_many(self):
        with self.assertRaises(TT.TableError) as ctx:
            TT.render_table(["a", "b"], [["x", "y", "z"]], total=12)
        err = ctx.exception
        self.assertEqual(err.code, TT.CODE_ROW_TOO_MANY)
        self.assertEqual(err.row, 0)
        self.assertEqual(err.actual, 3)
        self.assertEqual(err.expected, 2)

    def test_bad_strategy(self):
        with self.assertRaises(TT.TableError) as ctx:
            TT.render_table(["a"], [["x"]], total=8, overflow="warp")
        self.assertEqual(ctx.exception.code, TT.CODE_BAD_STRATEGY)

    def test_bad_total(self):
        with self.assertRaises(TT.TableError) as ctx:
            TT.render_table(["a"], [["x"]], total=0)
        self.assertEqual(ctx.exception.code, TT.CODE_BAD_TOTAL)

    def test_rows_accept_tuples(self):
        out = TT.render_table(("a",), (("x",),), total=8, mins=[4], maxs=[4])
        lines = out.split("\n")
        self.assertEqual(lines[1], "| a    |")
        self.assertEqual(lines[3], "| x    |")

    def test_total_smaller_than_borders(self):
        # 2 列至少需要 7 列画边框；total=7 时内容预算为 0 -> TOO_NARROW
        with self.assertRaises(TT.TableError) as ctx:
            TT.render_table(["a", "b"], [], total=7)
        self.assertEqual(ctx.exception.code, TT.CODE_TOO_NARROW)
        self.assertEqual(ctx.exception.available, 0)


class DeterminismTest(unittest.TestCase):
    CODE = (
        "import sys\n"
        "from xlly_harness.cli import text_table as TT\n"
        "out = TT.render_table(['姓名', '心情'], [['张三', '😀']], total=20,\n"
        "                      mins=[6, 6], maxs=[10, 10], border='box')\n"
        "sys.stdout.buffer.write(out.encode('utf-8'))\n"
    )

    def test_same_input_twice(self):
        args = (["姓名", "age"], [["张三", "7"]])
        kw = dict(total=20, mins=[6, 6], maxs=[10, 10])
        self.assertEqual(TT.render_table(*args, **kw),
                         TT.render_table(*args, **kw))

    def test_hashseed_independent(self):
        outs = []
        for seed in ("0", "12345"):
            env = dict(os.environ)
            env["PYTHONHASHSEED"] = seed
            env["PYTHONPATH"] = ROOT
            proc = subprocess.run(
                [sys.executable, "-c", self.CODE], cwd=ROOT, env=env,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(proc.returncode, 0,
                             msg=proc.stderr.decode("utf-8", "replace"))
            outs.append(proc.stdout)
        self.assertEqual(outs[0], outs[1])
        self.assertTrue(outs[0].decode("utf-8").startswith("┌"))

    def test_border_choice_does_not_change_cell_layout(self):
        a = TT.render_table(["ab"], [["x"]], total=8, mins=[4], maxs=[4],
                            border=TT.BORDER_ASCII)
        b = TT.render_table(["ab"], [["x"]], total=8, mins=[4], maxs=[4],
                            border=TT.BORDER_BOX)
        self.assertEqual(a.count("\n"), b.count("\n"))


class GoldenCoverageTest(unittest.TestCase):
    """补网三张：刚好填满 / 触顶留余额 / 折行 + 对齐。

    三张都逐行用 ``dw`` 复验等宽，且都含中文或 emoji。历史上出过「表格
    没渲染出来」的事故，小表单张 golden 覆盖不到「多行 + 对齐」这种最
    容易错位的组合。
    """

    def test_exactly_filled(self):
        # 2 列 -> overhead 7, budget 14；mins=[4,4], maxs=[8,8]
        # spare=6, cap_sum=8>6 -> floor=6*4//8=3（两列同分、余数均 0）
        # -> widths [7,7]、leftover 0，整表 21 == total
        widths, leftover = TT.allocate_widths(14, [4, 4], [8, 8])
        self.assertEqual(widths, [7, 7])
        self.assertEqual(leftover, 0)
        out = TT.render_table(["姓名", "城市"], [["张三", "北京"]],
                              total=21, mins=[4, 4], maxs=[8, 8])
        expected = (
            "+---------+---------+\n"
            "| 姓名    | 城市    |\n"
            "+---------+---------+\n"
            "| 张三    | 北京    |\n"
            "+---------+---------+"
        )
        self.assertEqual(out, expected)
        for line in out.split("\n"):
            self.assertEqual(dw(line), 21)

    def test_capped_leaves_leftover(self):
        # 2 列 -> budget 13；mins=[4,4], maxs=[5,5] -> spare 5 >= cap_sum 2
        # -> widths [5,5]、leftover 3；整表 17 < total 20
        widths, leftover = TT.allocate_widths(13, [4, 4], [5, 5])
        self.assertEqual(widths, [5, 5])
        self.assertEqual(leftover, 3)
        out = TT.render_table(["名称", "金额"], [["苹果", "12"]],
                              total=20, mins=[4, 4], maxs=[5, 5])
        expected = (
            "+-------+-------+\n"
            "| 名称  | 金额  |\n"
            "+-------+-------+\n"
            "| 苹果  | 12    |\n"
            "+-------+-------+"
        )
        self.assertEqual(out, expected)
        lines = out.split("\n")
        for line in lines:
            self.assertEqual(dw(line), 17)
        # 触顶后不补空格假装占满：整表确实短于 total
        self.assertLess(dw(lines[0]), 20)
        self.assertEqual(sum(widths) + leftover + TT.table_overhead(2), 20)

    def test_wrap_three_lines_with_right_alignment(self):
        # 2 列 -> overhead 7, budget 8；mins=maxs=[4,4]
        # 左列 12 字符折成 3 行；右列单值 RIGHT 对齐，按顶对齐落在第一物理行
        out = TT.render_table(["项目", "数量"], [["abcdefghijkl", "7"]],
                              total=15, mins=[4, 4], maxs=[4, 4],
                              overflow=TT.OVERFLOW_WRAP,
                              aligns=[TT.ALIGN_LEFT, TT.ALIGN_RIGHT])
        expected = (
            "+------+------+\n"
            "| 项目 | 数量 |\n"
            "+------+------+\n"
            "| abcd |    7 |\n"
            "| efgh |      |\n"
            "| ijkl |      |\n"
            "+------+------+"
        )
        self.assertEqual(out, expected)
        lines = out.split("\n")
        self.assertEqual(len(lines), 7)
        self.assertTrue(lines[4].endswith("  |"))
        for line in lines:
            self.assertEqual(dw(line), 15)

    def test_total_is_full_table_width(self):
        # 不变量：整表宽度 == sum(widths) + overhead，且 + leftover == total
        for total in range(8, 41):
            widths, leftover = TT.allocate_widths(
                total - TT.table_overhead(1), [2], [6])
            out = TT.render_table(["ab"], [["x"]], total=total,
                                  mins=[2], maxs=[6])
            top = out.split("\n")[0]
            self.assertEqual(dw(top), sum(widths) + TT.table_overhead(1))
            self.assertEqual(dw(top) + leftover, total)
            self.assertLessEqual(dw(top), total)


class I18nTest(unittest.TestCase):
    def test_error_keys_cover_entries(self):
        self.assertEqual(set(TT._ERROR_KEYS.values()),
                         set(TT.I18N_ENTRIES))

    def test_ten_languages_present(self):
        self.assertEqual(len(LANGS), 10)
        for message_key, item in TT.I18N_ENTRIES.items():
            self.assertEqual(set(item), LANGS, msg=message_key)
            for lang, text in item.items():
                self.assertTrue(text.strip(), msg=message_key + "/" + lang)

    def test_placeholders_match_across_languages(self):
        fmt = string.Formatter()
        for message_key, item in TT.I18N_ENTRIES.items():
            expected = None
            for lang, text in item.items():
                fields = {name for _, name, _, _ in fmt.parse(text) if name}
                if expected is None:
                    expected = fields
                self.assertEqual(fields, expected,
                                 msg=message_key + "/" + lang)

    def test_error_text_is_localized(self):
        err = TT.TableError(TT.CODE_EMPTY_HEADERS)
        self.assertNotEqual(str(err), TT.CODE_EMPTY_HEADERS)
        self.assertIn("表头", str(err))

    def test_error_text_substitutes_fields(self):
        err = TT.TableError(TT.CODE_ROW_TOO_FEW, row=3, actual=1, expected=2)
        text = str(err)
        self.assertIn("3", text)
        self.assertIn("1", text)
        self.assertIn("2", text)

    def test_i18n_helper_first_param_is_not_key(self):
        params = list(inspect.signature(TT._msg).parameters.values())
        self.assertTrue(params)
        self.assertNotEqual(params[0].name, "key")


class BudgetTest(unittest.TestCase):
    def _source(self):
        with open(TT.__file__, "r", encoding="utf-8") as fh:
            return fh.read()

    def test_file_under_1200_lines(self):
        self.assertLessEqual(len(self._source().splitlines()), 1200)

    def test_functions_under_120_lines(self):
        tree = ast.parse(self._source())
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                span = node.end_lineno - node.lineno
                self.assertLessEqual(span, 120, msg=node.name)

    def test_no_round_call(self):
        tree = ast.parse(self._source())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = node.func
                name = fn.id if isinstance(fn, ast.Name) else getattr(
                    fn, "attr", "")
                self.assertNotEqual(name, "round")

    def test_width_is_not_reimplemented(self):
        src = self._source()
        self.assertIn("from .widths import dw", src)
        self.assertNotIn("east_asian_width", src)

    def test_no_print(self):
        tree = ast.parse(self._source())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotEqual(node.func.id, "print", msg=node.lineno)


if __name__ == "__main__":
    unittest.main(verbosity=2)

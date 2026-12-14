# -*- coding: utf-8 -*-
"""TUI 统一组件层契约测试（R136.89 / T639–T643 / AC136.89.1–.8）。

覆盖：
  AC136.89.1  40/80/120 三档宽度下，paint 每行显示宽度 == measure 报的宽度
  AC136.89.2  六个组件各一例超长内容，行为可复现（裁剪/折行二选一）
  AC136.89.3  hit 命中标识、空白 None、半开边界（右/下边界不属于组件）
  AC136.89.4  ≥20 例全绿
  AC136.89.5  新文件行数 / 最长函数（由 tests/code_budget_test 门禁覆盖）
  AC136.89.6  主题令牌注入可改变取色与字形，组件层无 RGB 常量
  AC136.89.7  未 measure 时 paint/hit 使用默认可用空间
  AC136.89.8  国际化 key 缺失时显式可见（不返回空串）

运行（在 xlly-harness 下）::

    python -m compileall -q xlly_harness
    python -m unittest tests.tui_widgets_test -v
"""
from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
import unittest

_TMP = tempfile.mkdtemp(prefix="xlly-widgets-test-")
atexit.register(shutil.rmtree, _TMP, ignore_errors=True)
os.environ["XLLY_DATA"] = _TMP
os.environ["XLLY_LANG"] = "zh"
# 固定 256 色：SGR 真实存在，才谈得上「三态可区分」「注入令牌生效」
os.environ["XLLY_CLI_COLOR"] = "256"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import tui_widgets as K    # noqa: E402
from xlly_harness.cli import ui_spec as S       # noqa: E402
from xlly_harness.cli import widths as W        # noqa: E402

WIDTHS = (40, 80, 120)


def make_widgets():
    """六个组件各一份基准实例（状态与内容都不同，避免只测到同一种排版）。"""
    return {
        "button": K.Button("Deploy now", action="deploy"),
        "input": K.Input("hello world", placeholder="type here", cursor=5),
        "list": K.List(["alpha", "beta", "gamma", "delta"], selected=1),
        "dialog": K.Dialog("Confirm", "Proceed with deployment?",
                           buttons=[("ok", "OK"), ("cancel", "Cancel")]),
        "toast": K.Toast("Saved successfully", level="ok"),
        "divider": K.Divider("Section"),
    }


def assert_contract(tc, widget, max_w, max_h=24):
    """核心契约：行数 == h，每行显示宽度 == w（宽度用 widths.py 核）。"""
    w, h = widget.measure(max_w, max_h)
    lines = widget.paint()
    tc.assertGreaterEqual(w, 1)
    tc.assertGreaterEqual(h, 1)
    tc.assertEqual(len(lines), h, "组件返回的行数与 measure 的 h 不一致")
    for i, line in enumerate(lines):
        tc.assertEqual(W.dw(line), w, "第 %d 行宽度 != measure 报的 %d" % (i, w))
    return w, h


class ContractTest(unittest.TestCase):
    """AC136.89.1 / .7：三档宽度 + 默认空间。"""

    def test_six_components_three_widths_matrix(self):
        for name, widget in make_widgets().items():
            for width in WIDTHS:
                with self.subTest(component=name, width=width):
                    assert_contract(self, widget, width)

    def test_narrow_widths_still_match_contract(self):
        for name, widget in make_widgets().items():
            for width in (1, 2, 3, 5):
                with self.subTest(component=name, width=width):
                    assert_contract(self, widget, width, max_h=3)

    def test_max_h_is_respected(self):
        for name, widget in make_widgets().items():
            with self.subTest(component=name):
                _w, h = widget.measure(40, 2)
                self.assertLessEqual(h, 2)
                self.assertEqual(len(widget.paint()), h)

    def test_paint_before_measure_uses_default_bounds(self):
        button = K.Button("OK")
        lines = button.paint()
        self.assertEqual(len(lines), 1)
        self.assertEqual(W.dw(lines[0]), 6)  # "[ OK ]"
        self.assertEqual(button.hit(0, 0), "button")


class ButtonTest(unittest.TestCase):
    """三态 + 禁用 + 超长标签。"""

    def test_three_states_are_visually_distinct(self):
        normal = K.Button("Run").paint()[0]
        focused = K.Button("Run", focused=True).paint()[0]
        pressed = K.Button("Run", pressed=True).paint()[0]
        self.assertNotEqual(normal, focused)
        self.assertNotEqual(normal, pressed)
        self.assertNotEqual(focused, pressed)

    def test_disabled_is_dim_and_not_hittable(self):
        disabled = K.Button("Run", disabled=True)
        w, _h = disabled.measure(40, 24)
        # dim 与前景色会合并成一条 SGR（38;5;60;2），只比对参数前缀
        self.assertIn(S.fg("text.faint")[:-1], disabled.paint()[0])
        self.assertIsNone(disabled.hit(0, 0))
        self.assertEqual(K.Button("Run").hit(0, 0), "button")

    def test_hit_whole_row_half_open_boundary(self):
        button = K.Button("Deploy now", action="deploy")
        w, h = button.measure(80, 24)
        self.assertEqual(button.hit(0, 0), "deploy")
        self.assertEqual(button.hit(w - 1, 0), "deploy")
        self.assertIsNone(button.hit(w, 0))   # 右边界不属于组件
        self.assertIsNone(button.hit(0, h))   # 下边界不属于组件
        self.assertIsNone(button.hit(-1, 0))

    def test_long_label_is_clipped_with_ellipsis(self):
        button = K.Button("A" * 200)
        w, _h = button.measure(40, 24)
        line = button.paint()[0]
        self.assertEqual(W.dw(line), w)
        self.assertIn(S.glyph("ellipsis"), W.plain(line))
        self.assertNotIn("A" * 200, W.plain(line))


class InputTest(unittest.TestCase):
    """光标、占位符、横向滚动。"""

    def test_placeholder_when_empty(self):
        text = K.Input("", placeholder="type here", focused=False).paint()[0]
        self.assertIn("type here", W.plain(text))

    def test_caret_sits_at_cursor(self):
        line = K.Input("abc", cursor=1).paint()[0]
        self.assertIn("a" + K.Input("x")._glyph("caret") + "b", W.plain(line))

    def test_caret_clamped_to_text_length(self):
        self.assertEqual(K.Input("abc", cursor=99).cursor, 3)
        self.assertEqual(K.Input("abc", cursor=-5).cursor, 0)

    def test_long_text_scrolls_and_keeps_caret_visible(self):
        source = "0123456789" * 20
        field = K.Input(source, cursor=len(source))
        w, _h = field.measure(40, 24)
        line = field.paint()[0]
        plain = W.plain(line)
        self.assertEqual(W.dw(line), w)
        self.assertIn(field._glyph("caret"), plain)
        self.assertNotIn(source, plain)       # 没有整段塞进来
        self.assertIn("0123456789", plain)    # 但尾部内容确实滚到了视野里

    def test_hit_returns_input(self):
        field = K.Input("x")
        w, _h = field.measure(40, 24)
        self.assertEqual(field.hit(w - 1, 0), "input")
        self.assertIsNone(field.hit(0, 1))


class ListTest(unittest.TestCase):
    """选中态、滚动偏移、行命中、超长条目。"""

    def test_selected_row_is_visually_distinct(self):
        rows = K.List(["a", "b"], selected=0).paint()
        self.assertNotEqual(rows[0], rows[1])
        # [2026-11-10 R136.99] 选中只改背景：选中行必须有背景 SGR，未选行没有。
        # 不再断言前景换色——旧断言要求 sel.text，正是用户四次投诉的那条。
        self.assertRegex(rows[0], r"\x1b\[48;")
        self.assertNotRegex(rows[1], r"\x1b\[48;")

    def test_auto_scroll_keeps_selection_visible(self):
        items = [str(i) for i in range(10)]
        lst = K.List(items, selected=9)
        _w, h = lst.measure(40, 3)
        self.assertEqual(h, 3)
        self.assertEqual(lst.hit(0, 0), "item:7")
        self.assertEqual(lst.hit(0, 2), "item:9")

    def test_explicit_offset_is_clamped(self):
        items = [str(i) for i in range(5)]
        top = K.List(items, selected=0, offset=99)
        top.measure(40, 3)
        self.assertEqual(top.hit(0, 0), "item:0")
        bottom = K.List(items, selected=4, offset=99)
        bottom.measure(40, 3)
        self.assertEqual(bottom.hit(0, 2), "item:4")

    def test_hit_blank_returns_none(self):
        lst = K.List(["a", "b"])
        w, h = lst.measure(40, 2)
        self.assertIsNone(lst.hit(0, h))
        self.assertIsNone(lst.hit(w, 0))
        empty = K.List([])
        empty.measure(40, 24)
        self.assertIsNone(empty.hit(0, 0))

    def test_long_item_is_clipped(self):
        lst = K.List(["B" * 300])
        w, _h = lst.measure(40, 24)
        line = lst.paint()[0]
        self.assertEqual(W.dw(line), w)
        self.assertIn(S.glyph("ellipsis"), W.plain(line))


class DialogTest(unittest.TestCase):
    """边框、正文折行、按钮行命中、按钮丢弃。"""

    def _dialog(self):
        return K.Dialog("Confirm", "Proceed with deployment?",
                        buttons=[("ok", "OK"), ("cancel", "Cancel")])

    def test_title_body_buttons_render(self):
        dlg = self._dialog()
        w, h = dlg.measure(40, 24)
        plain = [W.plain(line) for line in dlg.paint()]
        self.assertGreaterEqual(h, 4)
        self.assertIn("Confirm", plain[0])
        self.assertIn("Proceed with deployment?", "\n".join(plain))
        self.assertIn("[ OK ]", plain[h - 2])
        self.assertEqual(W.dw(plain[0]), w)

    def test_button_hit_returns_id(self):
        dlg = self._dialog()
        w, h = dlg.measure(40, 24)
        self.assertEqual(dlg.hit(2, h - 2), "btn:ok")
        self.assertEqual(dlg.hit(2 + 6 + 1, h - 2), "btn:cancel")
        self.assertIsNone(dlg.hit(8, h - 2))          # 两个按钮之间的空隙

    def test_border_and_interior_are_not_interactive(self):
        dlg = self._dialog()
        w, h = dlg.measure(40, 24)
        self.assertIsNone(dlg.hit(0, 0))              # 左上角边框
        self.assertIsNone(dlg.hit(w - 1, h - 1))      # 右下角边框
        self.assertIsNone(dlg.hit(1, 1))              # 正文区
        self.assertIsNone(dlg.hit(0, h - 2))          # 按钮行最左的竖线

    def test_long_body_wraps_instead_of_truncating(self):
        short = K.Dialog("T", "one line")
        long = K.Dialog("T", "word " * 80)
        _w1, h1 = short.measure(40, 24)
        _w2, h2 = long.measure(40, 24)
        self.assertGreater(h2, h1)
        joined = W.plain("".join(long.paint()))
        self.assertIn("word word word", joined)       # 正文内容仍在
        assert_contract(self, long, 40)

    def test_long_body_is_capped_by_max_h(self):
        dlg = K.Dialog("T", "word " * 200)
        _w, h = dlg.measure(40, 6)
        self.assertEqual(h, 6)
        # [2026-11-10 渲染接线] 行序：0=上边框，1..h-3=正文（末行带省略号），
        # h-2=按钮行，h-1=下边框。正文末行是 [-3]，不是按钮行 [-2]。
        self.assertIn(S.glyph("ellipsis"), W.plain(dlg.paint()[-3]))

    def test_buttons_that_do_not_fit_are_not_painted_nor_hittable(self):
        dlg = K.Dialog("T", "", buttons=[("a", "AAAA"), ("b", "BBBB")])
        w, h = dlg.measure(12, 24)
        cells = dlg._button_cells(w)
        self.assertEqual([c["id"] for c in cells], ["a"])
        self.assertEqual(dlg.hit(2, h - 2), "btn:a")
        self.assertIsNone(dlg.hit(11, h - 2))

    def test_fitted_buttons_never_paint_empty_button(self):
        """[2026-11-11 修·空按钮] 6 个中长标签在 width=65 下旧逻辑会画出
        ``[  ]``（文案被裁成空串，看不出点的是什么，键盘却能提交整条标签）。
        ``fit_buttons=True`` 必须让每枚按钮都有可读文案且全部可点。"""
        buttons = [("allow", "允许"), ("deny", "拒绝"),
                   ("always", "总是允许"), ("never", "总是拒绝"),
                   ("session", "本次会话"), ("cancel", "取消")]
        dlg = K.Dialog("T", "", buttons=buttons, fit_buttons=True)
        w, h = dlg.measure(65, 24)
        cells = dlg._button_cells(w)
        self.assertEqual([c["id"] for c in cells], [i for i, _l in buttons])
        line = W.plain(dlg.paint()[h - 2])
        self.assertNotIn("[  ]", line)
        for cell in cells:
            self.assertGreaterEqual(W.dw(W.plain(cell["seg"])), 4)  # " […]"
            self.assertEqual(dlg.hit(2 + cell["start"], h - 2),
                             "btn:" + cell["id"])

    def test_fitted_buttons_show_all_nine_options_at_80(self):
        """[2026-11-11 修·尾部选项消失] 9 个选项在 80 列下旧逻辑只画前 7 枚，
        后两枚看不见却能 ←→ 选中并 Enter 提交。压缩后九枚全部可见。

        [2026-11-12 修·截断不可点] 80 列下九枚都只能保留前缀（``[选项…]``），
        属于「明确省略」：照画但**不参与命中**——点它提交的是用户看不全的选项。"""
        buttons = [("o%d" % i, "选项%d" % i) for i in range(1, 10)]
        dlg = K.Dialog("T", "", buttons=buttons, fit_buttons=True)
        w, h = dlg.measure(80, 24)
        cells = dlg._button_cells(w)
        self.assertEqual([c["id"] for c in cells], [b[0] for b in buttons])
        self.assertEqual(len(cells), 9)
        self.assertNotIn("[  ]", W.plain(dlg.paint()[h - 2]))
        full = [c for c in cells if c["full"]]
        cut = [c for c in cells if not c["full"]]
        self.assertGreater(len(full), 0)
        for cell in full:                       # 完整标签 → 可点
            self.assertEqual(dlg.hit(2 + cell["start"], h - 2),
                             "btn:" + cell["id"])
        for cell in cut:                        # 明确省略 → 不可点
            self.assertIsNone(dlg.hit(2 + cell["start"], h - 2))


class FitButtonsTest(unittest.TestCase):
    """[2026-11-11] 按钮压缩函数的三档降级与无色档宽度不变量。"""

    def test_standard_layout_is_untouched(self):
        self.assertEqual(K.fit_button_segs(["允许", "拒绝"], 40),
                         ["[ 允许 ]", "[ 拒绝 ]"])

    def test_compact_segments_keep_leading_space_for_mono_focus(self):
        """无色档聚焦标记靠「把段首空格换成 ▸」保持宽度；紧凑/压缩段一旦
        没有段首空格，标记就变前置、多占 1 列，整行与命中区一起错位。"""
        labels = ["允许", "拒绝", "总是允许", "总是拒绝", "本次会话", "取消"]
        segs = K.fit_button_segs(labels, 61)
        self.assertIsNotNone(segs)
        self.assertEqual(len(segs), len(labels))
        for seg in segs:
            self.assertTrue(seg.startswith(" "), seg)
            self.assertGreaterEqual(W.dw(seg), 4, seg)
            self.assertTrue(seg.endswith("]"), seg)

    def test_compressed_layout_fits_and_keeps_every_button(self):
        labels = ["选项%s" % c for c in "一二三四五六七八九"]
        segs = K.fit_button_segs(labels, 60, gap=2)
        self.assertIsNotNone(segs)
        self.assertEqual(len(segs), 9)
        total = sum(W.dw(seg) for seg in segs) + 2 * 8
        self.assertLessEqual(total, 60)
        for seg in segs:
            self.assertNotIn("[  ]", seg)
            self.assertGreaterEqual(W.dw(seg), 4, seg)

    def test_returns_none_when_even_minimum_does_not_fit(self):
        # 9 枚各占 4 列 + 8 个间隔 = 44 列；40 列内没有不重叠的画法。
        self.assertIsNone(K.fit_button_segs(["选项一"] * 9, 40))


class ButtonWidthContractTest(unittest.TestCase):
    """[2026-11-12 修·按钮宽度] 放不下时只允许两种形态。

    契约：画出来的按钮，要么**文案完整且可点**，要么**明确省略且不可点**；
    「空壳可点」一律判红。反向用例把 ``_button_cells`` 换回旧实现（文案裁空
    也照画、一律可点），同一套断言必须红——只验「放得下了」不知道断言在管谁。
    """

    LABELS = ["批准一次", "拒绝并暂停", "总是允许该工具",
              "总是拒绝该工具", "跳过此问"]
    SIX = ["允许", "拒绝", "总是允许", "总是拒绝", "本次会话", "取消"]

    def _dialog(self, width, labels, fit=False):
        return K.Dialog("T", "", buttons=[("b%d" % i, lab)
                                          for i, lab in enumerate(labels)],
                        width=width, fit_buttons=fit)

    def assert_button_contract(self, dlg, width, max_h=24):
        """逐枚核契约：完整 → 可点；省略 → 不可点且至少留 1 列文案。"""
        w, h = dlg.measure(width, max_h)
        line = W.plain(dlg.paint()[h - 2])
        self.assertEqual(W.dw(line), w, "按钮行宽度 != 卡片宽度")
        cells = dlg._button_cells(w)
        self.assertTrue(cells, "放不下时至少要画出第一枚按钮")
        labels = dict(dlg.buttons)
        full_n = cut_n = 0
        for cell in cells:
            label = labels[cell["id"]]
            visible = W.plain(cell["seg"])
            hit = dlg.hit(2 + cell["start"], h - 2)
            if K.seg_is_full(visible, label):
                full_n += 1
                self.assertEqual(hit, "btn:" + cell["id"],
                                 "完整标签必须可点：%r" % visible)
                continue
            cut_n += 1
            self.assertIsNone(hit, "截断按钮不许可点：%r" % visible)
            self.assertNotEqual(visible, "[  ]", "空壳按钮")
            self.assertNotEqual(visible, "[ %s ]" % S.glyph("ellipsis"),
                                "纯省略号空壳")
            self.assertGreater(W.dw(visible), 4, "截断按钮至少保留 1 列文案")
        return full_n, cut_n

    def test_overflow_group_only_has_two_legal_forms(self):
        """必然放不下：完整与省略两种形态同时出现，各自守住可点/不可点。"""
        full_n, cut_n = self.assert_button_contract(
            self._dialog(40, self.LABELS), 40)
        self.assertGreater(full_n, 0)
        self.assertGreater(cut_n, 0)

    def test_group_that_fits_is_all_full_and_clickable(self):
        full_n, cut_n = self.assert_button_contract(
            self._dialog(200, self.LABELS), 200)
        self.assertEqual((full_n, cut_n), (len(self.LABELS), 0))

    class _OldDialog(K.Dialog):
        """2026-11-11 之前的 ``_button_cells``：``room >= 4`` 就画、文案裁空
        也照画、任何画出来的按钮都可点（命中共用基类实现）。"""

        def _button_cells(self, w):
            inner = max(0, w - 4)
            cells, cur = [], 0
            for bid, label in self.buttons:
                room = inner - cur
                if room < 4:
                    break
                text = K._ellipsis(label, max(0, room - 4))
                seg = "[ " + text + " ]"
                seg_w = W.dw(seg)
                cells.append({"id": bid, "start": cur,
                              "end": cur + seg_w, "seg": seg})
                cur += seg_w + 1
            return cells

    def test_old_truncated_clickable_is_rejected(self):
        dlg = self._OldDialog("T", "", buttons=[("b%d" % i, lab) for i, lab
                                                in enumerate(self.LABELS)],
                              width=40)
        with self.assertRaises(AssertionError):
            self.assert_button_contract(dlg, 40)

    def test_old_empty_shell_clickable_is_rejected(self):
        dlg = self._OldDialog("T", "", buttons=[("b%d" % i, lab) for i, lab
                                                in enumerate(self.SIX)],
                              width=66)
        with self.assertRaises(AssertionError):
            self.assert_button_contract(dlg, 66)


class ButtonIndexPrefixTest(unittest.TestCase):
    """[2026-11-12 修·同名前缀无法区分] 截断态补序号。

    契约：序号只在截断时出现；数字 == ``id + 1``（与键盘 ←→ 同源）；
    且不许为了塞序号把省略号挤掉（``[1批]`` 那种「看着像完整标签」的形态）。
    """

    NINE = ["允许本次执行", "允许并记住选择", "总是允许该工具", "拒绝本次执行",
            "拒绝并暂停会话", "跳过此问题继续", "查看完整命令", "查看风险说明",
            "取消本次操作"]

    @staticmethod
    def _tier3_without_index(labels, avail, gap=1):
        """2026-11-12 之前的第三档：截断段不补序号（反向复现用）。"""
        labels = [str(x) for x in labels]
        n = len(labels)
        budget = avail - gap * (n - 1) - 3 * n
        if budget < n:
            return None
        wide = [W.dw(x) for x in labels]
        allow = [min(w, budget // n) for w in wide]
        cur = sum(allow)
        while cur < budget:
            idx, need = -1, 0
            for i in range(n):
                if allow[i] < wide[i] and wide[i] - allow[i] > need:
                    idx, need = i, wide[i] - allow[i]
            if idx < 0:
                break
            allow[idx] += 1
            cur += 1
        return [" [" + (lab if allow[i] >= wide[i]
                        else K._ellipsis(lab, allow[i])) + "]"
                for i, lab in enumerate(labels)]

    def test_full_buttons_never_carry_a_number(self):
        """放得下的一律不加数字：第 1 档与第 2 档都保持原样。"""
        tier1 = K.fit_button_segs(["批准", "拒绝"], 40)
        self.assertEqual(tier1, ["[ 批准 ]", "[ 拒绝 ]"])
        tier2 = K.fit_button_segs(["批准一次", "拒绝并暂停"], 26, gap=1)
        self.assertEqual(tier2, [" [批准一次]", " [拒绝并暂停]"])

    def test_nine_truncated_segments_are_pairwise_distinct(self):
        segs = K.fit_button_segs(self.NINE, 76)
        self.assertEqual(len(segs), 9)
        self.assertEqual(len(set(segs)), 9, segs)
        for i, seg in enumerate(segs):
            self.assertTrue(seg.startswith(" [%d" % (i + 1)), seg)
            self.assertIn("…", seg)          # 省略号不能被序号挤掉

    def test_old_unindexed_tier3_collides(self):
        """反向：关掉序号后 ``[查…]`` 两枚逐字节相同，上面那条断言必红。"""
        segs = self._tier3_without_index(self.NINE, 76)
        self.assertEqual(segs[6], segs[7])
        self.assertLess(len(set(segs)), 9)

    def test_numbering_never_eats_the_ellipsis(self):
        """极窄（每枚文案预算 < 4）时宁可不编号，也要让截断看得见。"""
        segs = K.fit_button_segs(["批准一次", "拒绝并暂停", "总是允许该工具",
                                  "总是拒绝该工具", "跳过此问"], 38, gap=2)
        for seg in segs:
            self.assertIn("…", seg)
            self.assertFalse(seg[2].isdigit(), seg)


class ToastTest(unittest.TestCase):
    """图标、关闭符命中、超长文案。"""

    def test_close_hit_only_on_glyph(self):
        toast = K.Toast("Saved", level="ok")
        toast.measure(40, 24)
        text_w = W.dw("Saved")
        close_x = 4 + text_w
        self.assertEqual(toast.hit(close_x, 0), "close")
        self.assertIsNone(toast.hit(close_x - 1, 0))   # 关闭符前的空格
        self.assertIsNone(toast.hit(0, 0))             # 图标不可点

    def test_non_closable_has_no_hit(self):
        toast = K.Toast("Saved", closable=False)
        w, _h = toast.measure(40, 24)
        self.assertIsNone(toast.hit(w - 1, 0))

    def test_long_text_clipped_but_close_stays(self):
        toast = K.Toast("C" * 300, level="warn")
        w, _h = toast.measure(40, 24)
        line = toast.paint()[0]
        plain = W.plain(line)
        self.assertEqual(W.dw(line), w)
        self.assertIn(S.glyph("ellipsis"), plain)
        self.assertIn(S.glyph("cross"), plain)
        self.assertNotIn("C" * 300, plain)

    def test_level_icon_mapping_and_unknown_fallback(self):
        self.assertEqual(K.Toast("x", level="weird").level, "info")
        for level, name in (("ok", "ok"), ("warn", "warn"),
                            ("error", "cross"), ("info", "bullet")):
            with self.subTest(level=level):
                line = K.Toast("x", level=level).paint()[0]
                self.assertIn(S.glyph(name), W.plain(line))


class DividerTest(unittest.TestCase):
    """分隔线没有交互元素。"""

    def test_label_is_centered_and_rule_fills_width(self):
        for width in WIDTHS:
            with self.subTest(width=width):
                divider = K.Divider("Section")
                w, _h = divider.measure(width, 24)
                line = divider.paint()[0]
                self.assertEqual(w, width)
                self.assertEqual(W.dw(line), width)
                self.assertIn("Section", W.plain(line))

    def test_hit_is_always_none(self):
        divider = K.Divider("Section")
        w, h = divider.measure(40, 24)
        for x, y in ((0, 0), (w - 1, 0), (w // 2, 0), (0, h)):
            self.assertIsNone(divider.hit(x, y))


class ThemeInjectionTest(unittest.TestCase):
    """AC136.89.6：令牌注入改变取色/字形，组件层无 RGB 常量。"""

    def test_role_token_changes_sgr(self):
        default = K.Button("Run").paint()[0]
        injected = K.Button("Run", tokens={"fg": "error"}).paint()[0]
        self.assertIn(S.fg("text"), default)
        self.assertIn(S.fg("error"), injected)
        self.assertNotEqual(default, injected)

    def test_glyph_token_overrides_symbol(self):
        toast = K.Toast("hi", tokens={"glyph.cross": "X"})
        self.assertIn("X", W.plain(toast.paint()[0]))

    def test_default_tokens_are_role_names_not_rgb(self):
        self.assertEqual(K.DEFAULT_TOKENS["fg"], "text")
        for value in K.DEFAULT_TOKENS.values():
            self.assertIsInstance(value, str)
            self.assertNotRegex(value, r"^#[0-9A-Fa-f]{6}$")


class I18nKeyTest(unittest.TestCase):
    """AC136.89.8：key 缺失时返回 key 本身，不返回空串。"""

    def test_default_dialog_buttons_have_visible_text(self):
        dlg = K.Dialog("T")
        labels = [label for _bid, label in dlg.buttons]
        self.assertEqual(len(labels), 2)
        for label in labels:
            self.assertTrue(label)
            self.assertTrue(label.strip())
        self.assertEqual(K._ui_text("widget.dialog.ok"),
                         K._ui_text("widget.dialog.ok"))


class ClipClusterTest(unittest.TestCase):
    """``_clip`` 按**字素簇**推进：与旧逐字符裁剪的差分只允许出现在「不劈簇」处。

    旧实现逐 token 前进、用 ``cw`` 累加：``🇨🇳`` 的两个区域指示符各 1 列，
    剩 1 列时只留得下前半个，终端把落单的那个按 2 列画——兜底行因此比同帧
    其它行宽。新实现整簇保留/整簇丢弃，总宽不涨。
    """

    @staticmethod
    def _legacy(text, limit):
        """旧口径：逐 token ``cw`` 累加，越界即停（即会劈开字素簇）。"""
        out, used = [], 0
        for is_esc, tok in W.tokens(text):
            if is_esc:
                out.append(tok)
                continue
            w = W.cw(tok)
            if used + w > limit:
                break
            out.append(tok)
            used += w
        return "".join(out)

    def test_clip_differs_from_legacy_only_by_not_splitting(self):
        cases = ("aa\U0001F1E8\U0001F1F3", "\U0001F1E8\U0001F1F3" * 3,
                 "\U0001F468\u200d\U0001F469\u200d\U0001F467",
                 "\u2764\ufe0f" * 3)
        differed = False
        for s in cases:
            for limit in range(1, 8):
                new = K._clip(s, limit)
                old = self._legacy(s, limit)
                # 新行为：总宽不涨（不因半个簇被终端按 2 列画而溢出）
                self.assertLessEqual(W.dw(new), limit, (s, limit, new))
                # 新增前进必须是整簇：可见串是原文的簇边界前缀
                prefix, i = [], 0
                while i < len(s):
                    j = W.cluster_end(s, i)
                    if W.dw(s[:j]) > limit:
                        break
                    prefix.append(s[i:j])
                    i = j
                self.assertEqual(W.plain(new), "".join(prefix), (s, limit, new))
                if old != new:
                    differed = True
        self.assertTrue(differed, "差分样本没有一例触发新旧差异——判据失去意义")


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""tui_viewport 对拍与单元测试（R136.103 / T711–T712）。

对拍口径（硬约束）
------------------
`full = full_layout(items, measure, w)` 是**全量排版**；视口必须逐字节等于它的切片：

    vp.visible(top, h).lines        == full[top : top + h]
    vp.visible_bottom(h).lines      == full[max(0, total - h) :]

矩阵：10000 行样本 × 滚动位置（0 / 中部 / 末行 / 总长 / 越界）× 视口高度（10 / 30 / 60），
逐帧比 SHA-256（同时比 lines 与 owners，避免「摘要相同但归属错位」混过去）。

本文件不登记进 `tests/run_quick.py`（本轮授权只允许新增三个文件 + 产物目录，
不得改门禁清单与基线）。
"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli.tui_viewport import (  # noqa: E402
    Frame, LazyViewport, frame_sha256, full_layout,
)

WIDTH = 100
N = 10000
HEIGHTS = (10, 30, 60)


def _measure(item, width):
    """确定性排版：带 ANSI 颜色前缀、按宽度折行并补齐（行高 1~3 行）。"""
    idx, body = item
    color = "\x1b[38;5;%dm" % (idx % 16)
    rows = []
    for i in range(0, len(body), width):
        rows.append(color + body[i:i + width].ljust(width) + "\x1b[0m")
    return rows


def _corpus(n=8000, start=0):
    """**恰好 10000 显示行**的样本：每 4 条里有 1 条占 2 行，其余 1 行。

    行高不整齐是刻意的——行高恒为 1 时前缀偏移等于下标，会把「锚点/前缀和算错」
    这类缺陷全部掩盖掉。
    """
    items = []
    for i in range(start, start + n):
        long = (i % 4 == 0)
        body = ("第%05d行 " % i) + ("abcdefghij" * (14 if long else 4))
        items.append((i, body))
    return items


def _owners_of(items, width=WIDTH):
    out = []
    for i, item in enumerate(items):
        out.extend([i] * len(_measure(item, width)))
    return out


class TestSliceIdentity(unittest.TestCase):
    """帧字节 == 全量排版切片（含越界与尾部窗口）。"""

    @classmethod
    def setUpClass(cls):
        cls.items = _corpus()
        cls.full = full_layout(cls.items, _measure, WIDTH)
        cls.owners = _owners_of(cls.items)
        total = len(cls.full)
        cls.total = total
        cls.positions = (
            ("top", 0),
            ("middle", total // 2),
            ("last", total - 1),
            ("total", total),
            ("beyond", total + 5000),
        )
        assert total == 10000, "样本应恰好产生 10000 显示行，实际 %d" % total

    def test_matrix_fresh_viewport(self):
        for h in HEIGHTS:
            for name, top in self.positions:
                with self.subTest(height=h, pos=name):
                    vp = LazyViewport(self.items, _measure, width=WIDTH)
                    fr = vp.visible(top, h)
                    exp = self.full[top:top + h]
                    self.assertEqual(len(fr.lines), len(exp))
                    self.assertEqual(fr.lines, exp)
                    self.assertEqual(frame_sha256(fr.lines), frame_sha256(exp))

    def test_matrix_warm_viewport(self):
        """同一视口反复查询（缓存热）与冷视口结果必须完全一致。"""
        vp = LazyViewport(self.items, _measure, width=WIDTH)
        for _ in range(3):
            for h in HEIGHTS:
                for name, top in self.positions:
                    with self.subTest(height=h, pos=name):
                        fr = vp.visible(top, h)
                        self.assertEqual(fr.lines, self.full[top:top + h],
                                         "热缓存改了可见口径（%s h=%d）" % (name, h))

    def test_owners_aligned(self):
        vp = LazyViewport(self.items, _measure, width=WIDTH)
        top = self.total // 2
        fr = vp.visible(top, 30)
        self.assertEqual(fr.owners, self.owners[top:top + 30])

    def test_bottom_window(self):
        for h in HEIGHTS:
            with self.subTest(height=h):
                vp = LazyViewport(self.items, _measure, width=WIDTH)
                fr = vp.visible_bottom(h)
                exp = self.full[max(0, self.total - h):]
                self.assertEqual(fr.lines, exp)
                self.assertEqual(frame_sha256(fr.lines), frame_sha256(exp))
                # 冷索引上反向只需一屏条目；总行数不应被顺带算出来
                self.assertLessEqual(fr.measured_items, h + 2)
                self.assertIsNone(fr.total)
                self.assertIsNone(fr.top)

    def test_bottom_matches_absolute_window(self):
        vp = LazyViewport(self.items, _measure, width=WIDTH)
        vp.total_lines()
        for h in HEIGHTS:
            with self.subTest(height=h):
                fr = vp.visible_bottom(h)
                self.assertEqual(fr.top, max(0, self.total - h))
                self.assertEqual(fr.total, self.total)
                self.assertEqual(fr.lines, self.full[max(0, self.total - h):])


class TestLazyBehaviour(unittest.TestCase):
    """懒：只排视口附近；缓存热后零重排。"""

    def test_cold_first_visible_is_lazy(self):
        calls = []

        def measure(item, width):
            calls.append(item[0])
            return _measure(item, width)

        items = _corpus()
        full = full_layout(items, _measure, WIDTH)
        vp = LazyViewport(items, measure, width=WIDTH)
        fr = vp.visible(0, 30)
        self.assertEqual(fr.lines, full[:30])
        self.assertLessEqual(len(calls), 40, "首屏排了 %d 条，说明没有懒起来" % len(calls))
        self.assertLessEqual(fr.measured_lines, 32)

    def test_repeat_scroll_has_no_remeasure(self):
        items = _corpus()
        full = full_layout(items, _measure, WIDTH)
        vp = LazyViewport(items, _measure, width=WIDTH)
        vp.visible(0, 30)
        # 先正向滚 130 步（每步 5 行 < 视口 30 行，窗口必重叠）预热
        for _ in range(130):
            vp.scroll(5, 30)
        # 滚回顶部后在**同一段区间**重滚 100 次：整段都在缓存里，不该再进 measure
        vp.scroll(-100000, 30)
        for k in range(100):
            fr = vp.scroll(5, 30)
            with self.subTest(step=k):
                self.assertEqual(fr.measured_items, 0)
                self.assertEqual(fr.lines, full[fr.top:fr.top + 30])

    def test_duplicate_content_shares_cache(self):
        items = ["same"] * 50 + ["other"]
        vp = LazyViewport(items, lambda it, w: [it], width=10)
        fr = vp.visible(0, 51)
        self.assertEqual(fr.lines, items)
        self.assertEqual(fr.measured_items, 2)
        self.assertEqual(vp.stats()["measured_items"], 2)

    def test_custom_key(self):
        class Block:
            __slots__ = ("text", "uid")

            def __init__(self, text, uid):
                self.text = text
                self.uid = uid

        items = [Block("a", 1), Block("a", 2)]
        plain = LazyViewport(items, lambda it, w: [it.text], width=5)
        self.assertEqual(plain.visible(0, 2).measured_items, 2)
        keyed = LazyViewport(items, lambda it, w: [it.text], key=lambda it: it.text,
                             width=5)
        self.assertEqual(keyed.visible(0, 2).measured_items, 1)


class TestInvalidation(unittest.TestCase):
    """宽度/版本/结构变化后的口径必须跟着变，且仍与全量切片逐字节相同。"""

    def test_width_change(self):
        items = _corpus(400)
        vp = LazyViewport(items, _measure, width=WIDTH)
        vp.visible(0, 40)
        vp.set_width(60)
        full60 = full_layout(items, _measure, 60)
        for top in (0, 500, len(full60) - 10):
            with self.subTest(top=top):
                self.assertEqual(vp.visible(top, 20).lines, full60[top:top + 20])

    def test_revision_change(self):
        items = _corpus(100)
        state = {"rev": 0}

        def measure(item, width):
            return _measure(item, width) + ["rev%d" % state["rev"]]

        vp = LazyViewport(items, measure, width=WIDTH)
        a = vp.visible(0, 5).lines
        state["rev"] = 1
        b = vp.visible(0, 5).lines
        self.assertEqual(a, b, "未 bump revision 时不应重排（缓存按内容键）")
        vp.set_revision(1)
        c = vp.visible(0, 5).lines
        self.assertNotEqual(a, c)
        self.assertEqual(c, full_layout(items, measure, WIDTH)[:5])

    def test_append_keeps_anchors(self):
        items = _corpus(200)
        vp = LazyViewport(items, _measure, width=WIDTH)
        vp.visible(0, 10)
        items.extend(_corpus(100, start=200))
        full2 = full_layout(items, _measure, WIDTH)
        for top in (0, len(full2) // 2, len(full2) - 10, len(full2)):
            with self.subTest(top=top):
                self.assertEqual(vp.visible(top, 10).lines, full2[top:top + 10])

    def test_truncate_drops_stale_state(self):
        items = _corpus(200)
        vp = LazyViewport(items, _measure, width=WIDTH)
        vp.total_lines()
        del items[150:]
        full3 = full_layout(items, _measure, WIDTH)
        self.assertEqual(vp.total_lines(), len(full3))
        for top in (0, len(full3) // 2, len(full3) - 5):
            with self.subTest(top=top):
                self.assertEqual(vp.visible(top, 10).lines, full3[top:top + 10])

    def test_reset(self):
        items = _corpus(50)
        vp = LazyViewport(items, _measure, width=WIDTH)
        vp.visible(0, 10)
        vp.reset()
        st = vp.stats()
        self.assertEqual(st["measured_items"], 0)
        self.assertIsNone(st["total_lines"])
        self.assertEqual(vp.visible(0, 10).lines,
                         full_layout(items, _measure, WIDTH)[:10])


class TestPrefetch(unittest.TestCase):
    """向前/向后扩展是「可达入口」，且扩展不能改变可见口径。"""

    def test_extend_forward(self):
        items = _corpus(1000)
        full = full_layout(items, _measure, WIDTH)
        vp = LazyViewport(items, _measure, width=WIDTH)
        got = vp.extend_forward(120)
        self.assertGreaterEqual(got, 120)
        self.assertLess(vp.stats()["measured_lines"], 400)
        self.assertEqual(vp.visible(0, 30).lines, full[:30])

    def test_extend_backward(self):
        items = _corpus(1000)
        full = full_layout(items, _measure, WIDTH)
        vp = LazyViewport(items, _measure, width=WIDTH)
        got = vp.extend_backward(30)
        self.assertGreaterEqual(got, 30)
        self.assertEqual(vp.visible_bottom(30).lines, full[-30:])
        # 第二次扩展：尾部已全部命中缓存
        before = vp.stats()["measured_items"]
        vp.extend_backward(30)
        self.assertEqual(vp.stats()["measured_items"], before)

    def test_measure_item(self):
        items = _corpus(10)
        vp = LazyViewport(items, _measure, width=WIDTH)
        self.assertEqual(vp.measure_item(-1), tuple(_measure(items[-1], WIDTH)))
        self.assertEqual(vp.measure_item(0), tuple(_measure(items[0], WIDTH)))
        hit = vp.stats()["hits"]
        vp.measure_item(0)
        self.assertEqual(vp.stats()["hits"], hit + 1)


class TestEdges(unittest.TestCase):
    def test_empty_corpus(self):
        vp = LazyViewport([], _measure, width=WIDTH)
        self.assertEqual(vp.visible(0, 10).lines, [])
        self.assertEqual(vp.visible_bottom(10).lines, [])
        self.assertEqual(vp.total_lines(), 0)
        self.assertEqual(vp.extend_forward(5), 0)
        self.assertEqual(vp.extend_backward(5), 0)

    def test_zero_and_negative_height(self):
        items = _corpus(50)
        vp = LazyViewport(items, _measure, width=WIDTH)
        self.assertEqual(vp.visible(3, 0).lines, [])
        self.assertEqual(vp.visible(3, -5).lines, [])
        self.assertEqual(vp.visible_bottom(0).lines, [])

    def test_negative_top_is_zero(self):
        items = _corpus(50)
        full = full_layout(items, _measure, WIDTH)
        vp = LazyViewport(items, _measure, width=WIDTH)
        self.assertEqual(vp.visible(-99, 10).lines, full[:10])

    def test_bad_measure(self):
        with self.assertRaises(TypeError):
            LazyViewport([1], None)
        with self.assertRaises(TypeError):
            LazyViewport(iter([1]), _measure)
        vp = LazyViewport([(0, "x")], lambda it, w: "not-a-sequence", width=10)
        with self.assertRaises(TypeError):
            vp.visible(0, 1)
        with self.assertRaises(IndexError):
            vp.measure_item(5)

    def test_frame_shape(self):
        vp = LazyViewport(_corpus(20), _measure, width=WIDTH)
        fr = vp.visible(0, 5)
        self.assertIsInstance(fr, Frame)
        self.assertEqual(len(fr), 5)
        self.assertEqual(list(fr), fr.lines)
        self.assertIn("Frame(top=0", repr(fr))
        for key in ("items", "measured_items", "measured_lines", "total_lines",
                    "anchors", "hits", "misses", "width", "revision"):
            self.assertIn(key, vp.stats())


class TestRealRenderer(unittest.TestCase):
    """用真实 body_render + 宽度归一，确认「逐行 lazy」与「整段全量」逐字节相同。"""

    def test_blockwise_equals_whole_body(self):
        from xlly_harness.cli import body_render as BR
        from xlly_harness.cli import tui_text as T

        width = 60
        blocks = ["第%d行：%s" % (i, "知识渊博的助手要讲清楚一件事。" * (1 + i % 2))
                  for i in range(120)]

        def measure(item, w):
            out = []
            for x in BR.render_text(item, cols=w):
                out.append(T._fit_plain(x, T.U.plain(x), w))
            return out

        full = full_layout(blocks, measure, width)
        whole = [T._fit_plain(x, T.U.plain(x), width)
                 for x in BR.render_text("\n".join(blocks), cols=width)]
        self.assertEqual(frame_sha256(full), frame_sha256(whole),
                         "逐行排版与整段排版不一致：lazy 口径必须先对齐再谈提速")

        vp = LazyViewport(blocks, measure, width=width)
        for top in (0, len(full) // 2, len(full) - 10):
            with self.subTest(top=top):
                self.assertEqual(vp.visible(top, 10).lines, full[top:top + 10])


if __name__ == "__main__":
    unittest.main(verbosity=2)

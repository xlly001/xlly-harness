# -*- coding: utf-8 -*-
"""TUI 帧调度与脏区重绘（R136.92 / T654–T658 / AC136.92.1–.8）。

覆盖：
  AC136.92.1  帧缓冲保存上一帧逐行内容与 SGR 状态，脏行比对只命中变化行
  AC136.92.2  最小重绘指令 (行号, 光标列, 内容)，1 字符改动 → 1 条短指令
  AC136.92.3  行内前后缀裁剪：只输出中间变化段，宽字符列号正确
  AC136.92.4  四种全量兜底（首次 / 尺寸 / 滚动 / 清屏）各有独立用例且可证全量
  AC136.92.5  帧合并：同一循环请求 10 次只出 1 帧，且保留最后一帧内容
  AC136.92.6  SGR 自闭合：每条指令结束回到默认，颜色不泄漏到后续行
  AC136.92.7  局部重绘拼出的整屏与全量重绘**逐字节相同**（真跑比对）
  AC136.92.8  预算：文件 ≤1200 行、函数 ≤120 行；用例 ≥18

运行（在 xlly-harness 下）::

    python -m compileall -q xlly_harness
    python -m unittest tests.tui_dirty_test -v
"""
from __future__ import annotations

import ast
import os
import re
import shutil
import sys
import tempfile
import unittest

_TMP = tempfile.mkdtemp(prefix="xlly-dirty-test-")
os.environ["XLLY_DATA"] = _TMP
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import tui_dirty as D                     # noqa: E402

_MODULE_PATH = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "xlly_harness", "cli", "tui_dirty.py")

#: 光标定位序列：证明指令真的是 (行, 列) 绝对定位。
_CUP_RE = re.compile(r"^\x1b\[(\d+);(\d+)H")
#: 完整 SGR（用于证明没有把转义序列切成半截）。
_SGR_RE = re.compile(r"\x1b\[[0-9;]*m")

_OUT = "\x1b[38;5;208m"
_BLUE = "\x1b[34m"
_MAGENTA = "\x1b[35m"


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


def _frame(cols, rows, fill="row"):
    """确定性文本帧：每行 ``rowNN content...`` 补空格到 cols。"""
    lines = []
    for r in range(rows):
        body = "%s%02d %s" % (fill, r, ".".join(["abcdefghij"] * 8))
        lines.append(body[:cols] if len(body) >= cols else body)
    return [D.pad_line(x, cols) for x in lines]


def _full(lines, cols, rows):
    """全量基线：等价于「首帧」路径。"""
    return D._plan_once(None, lines, cols=cols, rows=rows)


def _dirty(old, new, cols, rows, reason=D.REASON_DIRTY):
    return D._plan_once(old, new, cols=cols, rows=rows, reason=reason)


def _screen_after(plans, cols, rows):
    screen = D.VirtualScreen(cols, rows)
    for plan in plans:
        screen.feed_plan(plan)
    return screen


class FakeClock:
    """可注入时钟：测试帧合并窗口，不 sleep。"""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


# ═══════════════════════════════════════════════════════
# AC136.92.1 帧缓冲与脏行比对
# ═══════════════════════════════════════════════════════
class BufferTest(unittest.TestCase):

    def test_line_states_capture_pen_start_and_end(self):
        """上一行开了颜色没关 → 下一行的 pen_start 必须继承它。"""
        states = D.line_states(["\x1b[35mopen", "plain tail"])
        self.assertEqual(states[0].pen_start, ())
        self.assertEqual(states[0].pen_end, (_MAGENTA,))
        self.assertEqual(states[1].pen_start, (_MAGENTA,))
        self.assertEqual(states[1].pen_end, (_MAGENTA,))
        # 收尾重置后状态必须清空
        closed = D.line_states(["a\x1b[31mb\x1b[0mc"])
        self.assertEqual(closed[0].pen_end, ())

    def test_buffer_load_pads_and_tracks_size(self):
        buf = D.FrameBuffer()
        buf.load(["ab", "中"], cols=6, rows=2)
        self.assertEqual(buf.size(), (6, 2))
        self.assertEqual(buf.lines, ["ab    ", "中    "])
        self.assertEqual(len(buf.states), 2)
        self.assertEqual(buf.generation, 1)
        buf.clear()
        self.assertEqual(buf.lines, [])
        self.assertEqual(buf.generation, 2)

    def test_diff_rows_only_changed(self):
        old = ["aaa", "bbb", "ccc", "ddd"]
        new = ["aaa", "bXb", "ccc", "ddX"]
        self.assertEqual(D.diff_rows(old, new), [1, 3])
        self.assertEqual(D.diff_rows(old, list(old)), [])

    def test_diff_rows_row_count_change(self):
        self.assertEqual(D.diff_rows(["a"], ["a", "b", "c"]), [1, 2])
        self.assertEqual(D.diff_rows(["a", "b", "c"], ["a"]), [1, 2])

    def test_buffer_records_pens_per_row(self):
        buf = D.FrameBuffer().load(["\x1b[31mred", "plain"], cols=8, rows=2)
        pens = buf.pens()
        self.assertEqual(pens[0], ((), ("\x1b[31m",)))
        self.assertEqual(pens[1], (("\x1b[31m",), ("\x1b[31m",)))


# ═══════════════════════════════════════════════════════
# AC136.92.2 / .3 最小重绘指令与前后缀裁剪
# ═══════════════════════════════════════════════════════
class CommandTest(unittest.TestCase):

    def test_one_char_single_command(self):
        old = D.pad_line("hello world", 20)
        new = D.pad_line("hellX world", 20)
        cmds = D.build_row_commands(old, new, 7, cols=20)
        self.assertEqual(cmds, [(7, 5, "X")])

    def test_prefix_suffix_trim_only_middle(self):
        old = D.pad_line("HEAD-aaaa-TAIL", 30)
        new = D.pad_line("HEAD-bbbb-TAIL", 30)
        cmds = D.build_row_commands(old, new, 1, cols=30)
        self.assertEqual(len(cmds), 1)
        row, col, text = cmds[0]
        self.assertEqual((row, col), (1, 6))
        self.assertEqual(text, "bbbb")
        self.assertEqual(D.text_width(text), 4)

    def test_length_change_still_starts_after_common_prefix(self):
        """行长变化时后缀对不齐，但公共前缀仍要跳过（不能整行重画）。"""
        old = D.pad_line("HEAD-middle-TAIL", 30)
        new = D.pad_line("HEAD-CHANGED-TAIL", 30)
        cmds = D.build_row_commands(old, new, 1, cols=30)
        self.assertEqual(len(cmds), 1)
        self.assertEqual(cmds[0][1], 6)

    def test_wide_char_column_accounts_for_width(self):
        old = D.pad_line("中文变更前ABC", 20)
        new = D.pad_line("中文变更后ABC", 20)
        cmds = D.build_row_commands(old, new, 2, cols=20)
        self.assertEqual(len(cmds), 1)
        _row, col, text = cmds[0]
        # 「中文变更」= 4 个宽字符 = 8 列，所以变化字符从第 9 列开始
        self.assertEqual(col, 9)
        self.assertEqual(text, "后")

    def test_sgr_carry_at_cut(self):
        old = "\x1b[32mabcXYZdef\x1b[0m"
        new = "\x1b[32mabcQQQdef\x1b[0m"
        cmds = D.build_row_commands(old, new, 1, cols=0)
        self.assertEqual(len(cmds), 1)
        _row, col, text = cmds[0]
        self.assertEqual(col, 4)
        self.assertTrue(text.startswith("\x1b[32m"), text)
        self.assertTrue(text.endswith(D.RESET), text)

    def test_commands_self_close_sgr(self):
        """任何含 SGR 的指令都必须以重置收尾（否则污染后续行）。"""
        cases = [
            ("\x1b[31mAAA\x1b[0m", "\x1b[31mBBB\x1b[0m"),
            ("plain", "\x1b[1;4mstyled\x1b[0m"),
            ("\x1b[35mopen", "\x1b[35mclosed\x1b[0m"),
        ]
        for old, new in cases:
            for _row, _col, text in D.build_row_commands(old, new, 1, cols=20):
                if "\x1b[" in text:
                    self.assertTrue(text.endswith(D.RESET), repr(text))
                    # 不允许半截序列
                    self.assertEqual(len(_SGR_RE.findall(text)), text.count("\x1b["))

    def test_color_only_change_rewrites_line(self):
        """只改颜色不改字：不能因为「字都相同」就跳过重画。"""
        old = "\x1b[31mALERT\x1b[0m tail"
        new = "\x1b[32mALERT\x1b[0m tail"
        cmds = D.build_row_commands(old, new, 1, cols=0)
        self.assertEqual(len(cmds), 1)
        _row, col, text = cmds[0]
        self.assertEqual(col, 1)
        self.assertIn("ALERT", text)
        self.assertIn("\x1b[32m", text)

    def test_shorter_line_erases_tail(self):
        old = D.pad_line("abcdefghij", 10)
        new = D.pad_line("abc", 10)
        cmds = D.build_row_commands(old, new, 3, cols=10)
        self.assertEqual(len(cmds), 1)
        self.assertEqual(cmds[0][1], 4)
        self.assertEqual(cmds[0][2], " " * 7)

    def test_no_change_no_commands(self):
        line = D.pad_line("\x1b[32m同色同字\x1b[0m", 20)
        self.assertEqual(D.build_row_commands(line, line, 1, cols=20), [])


# ═══════════════════════════════════════════════════════
# AC136.92.7 局部重绘 ≡ 全量重绘（逐字节）
# ═══════════════════════════════════════════════════════
class EquivalenceTest(unittest.TestCase):

    def test_local_matches_full_bytes(self):
        cols, rows = 40, 8
        old = _frame(cols, rows)
        new = list(old)
        new[3] = D.pad_line("row03 CHANGED middle part", cols)
        dirty = _dirty(old, new, cols, rows)
        self.assertFalse(dirty.full)

        composed = _screen_after([_full(old, cols, rows), dirty], cols, rows)
        expected = _screen_after([_full(new, cols, rows)], cols, rows)
        self.assertEqual(composed.snapshot_bytes(), expected.snapshot_bytes())
        self.assertEqual(composed.pen, ())

    def test_local_matches_full_with_sgr_and_cjk(self):
        cols, rows = 46, 6
        old = [
            D.pad_line(_OUT + "警告 温度偏高" + D.RESET + " 其余正常", cols),
            D.pad_line("第二行 中文内容 " + _BLUE + "蓝色段" + D.RESET, cols),
            D.pad_line("第三行 plain", cols),
            D.pad_line(_MAGENTA + "open color no reset", cols),
            D.pad_line("第五行 tail", cols),
            D.pad_line("第六行 tail", cols),
        ]
        new = list(old)
        new[0] = D.pad_line(_BLUE + "警告 温度偏高" + D.RESET + " 其余正常", cols)
        new[1] = D.pad_line("第二行 中文内容 " + _BLUE + "绿色段" + D.RESET, cols)
        new[3] = D.pad_line(_MAGENTA + "open color no reset!!", cols)
        new[5] = D.pad_line("第六行 短", cols)

        plan = _dirty(old, new, cols, rows)
        composed = _screen_after([_full(old, cols, rows), plan], cols, rows)
        expected = _screen_after([_full(new, cols, rows)], cols, rows)
        self.assertEqual(composed.snapshot_bytes(), expected.snapshot_bytes())
        self.assertEqual(composed.pen, ())

    def test_multi_frame_accumulation(self):
        cols, rows = 36, 5
        f0 = _frame(cols, rows)
        f1 = list(f0)
        f1[1] = D.pad_line(_OUT + "frame1 change" + D.RESET, cols)
        f2 = list(f1)
        f2[2] = D.pad_line("frame2 变更 中文字", cols)
        f2[4] = D.pad_line("frame2 last", cols)

        composed = _screen_after(
            [_full(f0, cols, rows), _dirty(f0, f1, cols, rows), _dirty(f1, f2, cols, rows)],
            cols, rows)
        expected = _screen_after([_full(f2, cols, rows)], cols, rows)
        self.assertEqual(composed.snapshot_bytes(), expected.snapshot_bytes())
        self.assertEqual(composed.text_rows(), expected.text_rows())

    def test_no_color_leak_pen_default(self):
        """写完一帧后终端笔必须回到默认；下一帧不做全量也不会串色。"""
        cols, rows = 30, 4
        old = [D.pad_line(x, cols) for x in ("a", "b", "c", "d")]
        new = list(old)
        new[1] = D.pad_line(_OUT + "colored" + D.RESET, cols)
        screen = _screen_after([_full(old, cols, rows), _dirty(old, new, cols, rows)],
                               cols, rows)
        self.assertEqual(screen.pen, ())
        # 第 3 行完全没被碰过，属性必须仍是默认
        for ch, state in screen.cells[2]:
            self.assertEqual(state, (), ch)
        self.assertEqual(D.pad_line("c", cols), screen.text_rows()[2])


# ═══════════════════════════════════════════════════════
# AC136.92.4 四种全量兜底
# ═══════════════════════════════════════════════════════
class FullRedrawTest(unittest.TestCase):

    def _assert_full(self, plan, rows):
        self.assertTrue(plan.full)
        self.assertEqual(plan.rows_drawn(), rows)
        self.assertEqual([c[1] for c in plan.commands], [1] * rows)
        self.assertEqual([c[0] for c in plan.commands], list(range(1, rows + 1)))

    def test_first_render_is_full(self):
        cols, rows = 24, 4
        plan = _full(_frame(cols, rows), cols, rows)
        self.assertEqual(plan.reason, D.REASON_FIRST)
        self._assert_full(plan, rows)

    def test_resize_is_full(self):
        cols, rows = 24, 4
        lines = _frame(cols, rows)
        sched = D.FrameScheduler(cols, rows, merge_window=0.0)
        first = sched.flush(lines)
        self.assertEqual(first.reason, D.REASON_FIRST)
        sched.resize(cols + 6, rows)
        widened = [D.pad_line(x, cols + 6) for x in lines]
        plan = sched.flush(widened)
        self.assertEqual(plan.reason, D.REASON_RESIZE)
        self._assert_full(plan, rows)

    def test_scroll_is_full(self):
        cols, rows = 24, 4
        old = _frame(cols, rows)
        new = old[1:] + [D.pad_line("new bottom line", cols)]
        plan = _dirty(old, new, cols, rows, reason=D.REASON_SCROLL)
        self.assertEqual(plan.reason, D.REASON_SCROLL)
        self._assert_full(plan, rows)

    def test_clear_is_full(self):
        cols, rows = 24, 4
        old = _frame(cols, rows)
        new = list(old)
        plan = _dirty(old, new, cols, rows, reason=D.REASON_CLEAR)
        self.assertEqual(plan.reason, D.REASON_CLEAR)
        self._assert_full(plan, rows)

    def test_resize_beats_dirty_request(self):
        """请求只说 dirty，但尺寸变了也要升级成全量（兜底优先）。"""
        cols, rows = 20, 3
        sched = D.FrameScheduler(cols, rows, merge_window=0.0)
        sched.flush(_frame(cols, rows))
        sched.resize(cols, rows + 2)
        plan = sched.flush([D.pad_line(x, cols) for x in _frame(cols, rows)])
        self.assertEqual(plan.reason, D.REASON_RESIZE)

    def test_shrink_erases_stale_rows(self):
        cols, rows = 16, 4
        old = _frame(cols, rows)
        new = old[:3]
        plan = _dirty(old, new, cols, rows)
        self.assertFalse(plan.full)
        self.assertEqual(plan.commands[-1][0], 4)
        composed = _screen_after([_full(old, cols, rows), plan], cols, rows)
        expected = _screen_after([_full(new, cols, rows)], cols, rows)
        self.assertEqual(composed.snapshot_bytes(), expected.snapshot_bytes())


# ═══════════════════════════════════════════════════════
# AC136.92.5 帧合并
# ═══════════════════════════════════════════════════════
class SchedulerTest(unittest.TestCase):

    def test_ten_requests_one_frame(self):
        clock = FakeClock()
        cols, rows = 20, 3
        sched = D.FrameScheduler(cols, rows, clock=clock, merge_window=0.016)
        for i in range(10):
            sched.request([D.pad_line("frame %d" % i, cols)] * rows)
            clock.t += 0.001
        self.assertEqual(sched.stats.requests, 10)
        self.assertIsNone(sched.poll())                 # 窗口未到期：先不出帧
        self.assertEqual(sched.stats.frames, 0)
        clock.t = 0.026                                 # 越过最后一个请求 + 窗口
        plan = sched.poll()
        self.assertIsNotNone(plan)
        self.assertEqual(sched.stats.frames, 1)
        self.assertEqual(sched.stats.requests, 10)
        self.assertIsNone(sched.poll())                 # 出过就不再重复出

    def test_latest_frame_wins_in_merge(self):
        clock = FakeClock()
        cols, rows = 20, 2
        sched = D.FrameScheduler(cols, rows, clock=clock, merge_window=0.01)
        for i in range(5):
            sched.request([D.pad_line("try %d" % i, cols)] * rows)
        clock.t = 0.02
        plan = sched.poll()
        self.assertIn("try 4", plan.payload())
        self.assertNotIn("try 3", plan.payload())

    def test_zero_window_emits_immediately(self):
        sched = D.FrameScheduler(10, 2, merge_window=0.0)
        sched.request(["abc", "def"])
        plan = sched.poll()
        self.assertIsNotNone(plan)
        self.assertEqual(sched.stats.frames, 1)

    def test_stats_split_full_and_dirty(self):
        cols, rows = 20, 3
        sched = D.FrameScheduler(cols, rows, merge_window=0.0)
        lines = _frame(cols, rows)
        sched.flush(lines)
        changed = list(lines)
        changed[1] = D.pad_line("changed", cols)
        sched.request(changed)
        sched.poll()
        self.assertEqual(sched.stats.full_frames, 1)
        self.assertEqual(sched.stats.dirty_frames, 1)
        self.assertGreater(sched.stats.full_bytes, sched.stats.dirty_bytes)
        self.assertEqual(sched.stats.bytes_total,
                         sched.stats.full_bytes + sched.stats.dirty_bytes)


# ═══════════════════════════════════════════════════════
# AC136.92.1 四场景字节对比（可证伪证据）
# ═══════════════════════════════════════════════════════
class ByteReportTest(unittest.TestCase):

    def test_four_scenarios_byte_comparison(self):
        cols, rows = 80, 24
        base = _frame(cols, rows)
        full = _full(base, cols, rows)
        scenarios = {}

        one_char = list(base)
        one_char[12] = D.pad_line(base[12][:40] + "X" + base[12][41:], cols)
        scenarios["change_1_char"] = _dirty(base, one_char, cols, rows)

        one_row = list(base)
        one_row[12] = D.pad_line("rewritten whole line " + "y" * 40, cols)
        scenarios["change_1_row"] = _dirty(base, one_row, cols, rows)

        ten_rows = list(base)
        for r in range(5, 15):
            ten_rows[r] = D.pad_line("rewritten row %02d " % r + "z" * 40, cols)
        scenarios["change_10_rows"] = _dirty(base, ten_rows, cols, rows)

        scrolled = base[1:] + [D.pad_line("brand new bottom line", cols)]
        scenarios["scroll"] = _dirty(base, scrolled, cols, rows, reason=D.REASON_SCROLL)

        table = {"full": full.byte_count()}
        table.update({k: v.byte_count() for k, v in scenarios.items()})
        print("\n[R136.92] 一帧 %d 行 × %d 列，字节数（含光标定位）:" % (rows, cols))
        for key in ("full", "change_1_char", "change_1_row", "change_10_rows", "scroll"):
            print("  %-16s %6d bytes" % (key, table[key]))

        self.assertLess(table["change_1_char"], table["full"] // 10)
        self.assertLess(table["change_1_row"], table["full"])
        self.assertLess(table["change_10_rows"], table["full"])
        self.assertLess(table["change_1_char"], table["change_1_row"])
        self.assertLess(table["change_1_row"], table["change_10_rows"])
        # 滚动必须全量：字节数等于全量帧（不是「差不多」，是逐字节口径相等）
        self.assertTrue(scenarios["scroll"].full)
        self.assertEqual(table["scroll"], table["full"])
        self.assertEqual(scenarios["change_1_char"].rows_drawn(), 1)
        self.assertEqual(scenarios["change_1_row"].rows_drawn(), 1)
        self.assertEqual(scenarios["change_10_rows"].rows_drawn(), 10)


# ═══════════════════════════════════════════════════════
# AC136.92.2 / .8 契约与预算
# ═══════════════════════════════════════════════════════
class ContractTest(unittest.TestCase):

    def test_payload_cursor_format(self):
        plan = _full(["abc", "def"], 5, 2)
        payload = plan.payload()
        parts = payload.split("\x1b[")
        self.assertEqual(parts[0], "")
        first = "\x1b[" + parts[1]
        m = _CUP_RE.match(first)
        self.assertIsNotNone(m, first)
        self.assertEqual((int(m.group(1)), int(m.group(2))), (1, 1))
        self.assertEqual(plan.byte_count(), len(payload.encode("utf-8")))

    def test_plan_as_dict_is_self_describing(self):
        plan = _full(["abc"], 3, 1)
        info = plan.as_dict()
        self.assertTrue(info["full"])
        self.assertEqual(info["reason"], D.REASON_FIRST)
        self.assertEqual(info["commands"], 1)
        self.assertGreaterEqual(info["bytes"], info["content_bytes"])

    def test_module_budget(self):
        with open(_MODULE_PATH, "r", encoding="utf-8") as fh:
            src = fh.read()
        self.assertLessEqual(len(src.splitlines()), 1200)
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                span = node.end_lineno - node.lineno
                self.assertLessEqual(span, 120, "%s 有 %d 行" % (node.name, span))

    def test_module_has_no_hardcoded_ui_text(self):
        """本模块不产生用户可见文案：除 docstring 外不应出现中文字面量。"""
        with open(_MODULE_PATH, "r", encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        docstrings = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                                 ast.AsyncFunctionDef)):
                body = getattr(node, "body", [])
                if (body and isinstance(body[0], ast.Expr)
                        and isinstance(body[0].value, ast.Constant)
                        and isinstance(body[0].value.value, str)):
                    docstrings.add(id(body[0].value))
        bad = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if id(node) in docstrings:
                    continue
                if re.search(r"[\u4e00-\u9fff]", node.value):
                    bad.append(node.value)
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)

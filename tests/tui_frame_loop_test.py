# -*- coding: utf-8 -*-
"""R137.1 / T728–T731：tui_frame_loop 帧循环对拍与字节度量。

唯一验收标准（I0）：把连续 200 帧的增量字节流按顺序喂给 ANSI 复算器，
每一帧结束时的整屏 == 同一帧每帧都整屏重绘的结果（逐字节相同）。

覆盖：滚动 1 行、滚动 10 行、整屏替换、只改颜色、中途 resize、
含宽字符 / 组合字符的行，以及「滚动强制全量」的两条路径。
"""
import ast
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.cli import tui_dirty as D            # noqa: E402
from xlly_harness.cli import tui_frame_loop as F      # noqa: E402
from xlly_harness.cli import widths as W              # noqa: E402

_TMP = tempfile.TemporaryDirectory(prefix="xlly-frameloop-test-")
os.environ["XLLY_DATA"] = _TMP.name


def tearDownModule():
    _TMP.cleanup()


def _render(loop, name, i, **kwargs):
    lines, cols, rows = F.scenario_frame(name, i)
    return loop.render(lines, cols, rows, **kwargs)


def _feed_both(inc, ref, step, lines, cols, rows):
    inc.feed(step.payload)
    ref.feed_plan(D._plan_once(None, F.normalize_lines(lines, cols, rows),
                               cols=cols, rows=rows))


class FrameLoopBasicsTest(unittest.TestCase):
    """全量/增量切换条件与笔状态。"""

    def test_first_frame_is_full(self):
        loop = F.FrameLoop(80, 24)
        step = _render(loop, "static", 0)
        self.assertTrue(step.full)
        self.assertEqual(step.reason, D.REASON_FIRST)
        self.assertGreater(step.bytes, 0)
        self.assertEqual(step.bytes, len(step.data))
        # 24x80 整屏重绘的既有事实值，作为跨模块回归锚点。
        self.assertEqual(step.bytes, 2079)

    def test_unchanged_frame_costs_zero_bytes(self):
        loop = F.FrameLoop(80, 24)
        _render(loop, "static", 0)
        step = _render(loop, "noop", 0)
        self.assertFalse(step.full)
        self.assertEqual(step.reason, D.REASON_DIRTY)
        self.assertEqual(step.commands, 0)
        self.assertEqual(step.bytes, 0)
        self.assertEqual(step.payload, "")

    def test_single_char_change_is_one_minimal_command(self):
        loop = F.FrameLoop(80, 24)
        base = ["a" * 80 for _ in range(24)]
        loop.render(base, 80, 24)
        changed = list(base)
        changed[5] = "b" + base[5][1:]
        step = loop.render(changed, 80, 24)
        self.assertFalse(step.full)
        self.assertEqual(step.commands, 1)
        self.assertEqual(step.payload, "\x1b[6;1Hb")
        self.assertEqual(step.bytes, 7)

    def test_resize_forces_full(self):
        loop = F.FrameLoop(80, 24)
        _render(loop, "static", 0)
        step = loop.render(["x" * 100 for _ in range(30)], 100, 30)
        self.assertTrue(step.full)
        self.assertEqual(step.reason, D.REASON_RESIZE)
        self.assertEqual((step.cols, step.rows), (100, 30))

    def test_theme_switch_forces_full(self):
        loop = F.FrameLoop(80, 24)
        _render(loop, "static", 0)
        loop.set_theme("light")
        step = _render(loop, "static", 0)
        self.assertTrue(step.full)
        self.assertEqual(step.reason, F.REASON_THEME)

    def test_invalidate_forces_full(self):
        loop = F.FrameLoop(80, 24)
        _render(loop, "static", 0)
        loop.invalidate()
        step = _render(loop, "static", 0)
        self.assertTrue(step.full)
        self.assertEqual(step.reason, D.REASON_CLEAR)

    def test_scroll_hint_forces_full(self):
        loop = F.FrameLoop(80, 24)
        _render(loop, "scroll1", 0)
        step = _render(loop, "scroll1", 1, scroll=True)
        self.assertTrue(step.full)
        self.assertEqual(step.reason, D.REASON_SCROLL)

    def test_pen_is_default_after_every_frame(self):
        loop = F.FrameLoop(80, 24)
        for i in range(30):
            _render(loop, "color", i)
            self.assertEqual(loop.pen, ())
        self.assertEqual(loop.stats.pen_anomalies, 0)

    def test_pen_leak_forces_full_next_frame(self):
        loop = F.FrameLoop(80, 24)
        _render(loop, "static", 0)
        loop._pen = ("\x1b[31m",)          # 模拟外部直接写终端后遗留颜色
        step = _render(loop, "static", 1)
        self.assertTrue(step.full)
        self.assertEqual(step.reason, D.REASON_CLEAR)
        self.assertEqual(loop.pen, ())
        self.assertEqual(loop.stats.pen_anomalies, 1)

    def test_stats_accounting(self):
        loop = F.FrameLoop(80, 24)
        _render(loop, "static", 0)
        for i in range(1, 5):
            _render(loop, "static", i)
        summary = loop.stats.summary()
        self.assertEqual(summary["frames"], 5)
        self.assertEqual(summary["full_frames"], 1)
        self.assertEqual(summary["dirty_frames"], 4)
        self.assertEqual(summary["bytes_total"],
                         summary["full_bytes"] + summary["dirty_bytes"])


class GeometryTest(unittest.TestCase):
    """几何归一：截断、补空格、缩行，且不劈开宽字符/转义序列。"""

    def test_clip_keeps_display_width_and_drops_partial_wide_char(self):
        line = "a" * 79 + "\u4e2d" + "zz"
        clipped = F.clip_line(line, 80)
        self.assertEqual(D.text_width(clipped), 79)
        self.assertNotIn("\u4e2d", clipped)

    def test_clip_closes_open_sgr(self):
        line = "\x1b[31m" + "a" * 100
        clipped = F.clip_line(line, 10)
        self.assertTrue(clipped.endswith(D.RESET))
        self.assertEqual(D.text_width(clipped), 10)

    def test_clip_does_not_split_flag_in_last_column(self):
        """剩 1 列时不能只留半面旗：旧的逐 token 口径会留一个落单区域指示符。"""
        clipped = F.clip_line("a" * 79 + "\U0001F1E8\U0001F1F3", 80)
        self.assertEqual(clipped, "a" * 79)
        self.assertEqual(D.text_width(clipped), 79)

    def test_tokens_width_counts_zwj_as_one_cluster(self):
        """``👨‍👩‍👧`` 是 1 簇 2 列；逐字符 ``cw`` 相加会得 6（填充多 4 列）。"""
        fam = "\U0001F468\u200d\U0001F469\u200d\U0001F467"
        self.assertEqual(F._tokens_width(fam), W.dw(fam))
        self.assertEqual(F._tokens_width(fam), 2)

    def test_clip_token_differs_from_legacy_only_by_not_splitting(self):
        """差分：旧逐字符裁剪 vs 新簇裁剪——总宽不涨、且只在劈簇处分歧。"""
        def legacy(text, limit):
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

        cases = ("aa\U0001F1E8\U0001F1F3", "\U0001F1E8\U0001F1F3" * 3,
                 "\U0001F468\u200d\U0001F469\u200d\U0001F467",
                 "\u2764\ufe0f" * 3)
        differed = False
        for s in cases:
            for limit in range(1, 8):
                new = F._clip_tokens(s, limit)
                old = legacy(s, limit)
                self.assertLessEqual(W.dw(new), limit, (s, limit, new))
                # 新增前进必须是整簇：可见串是原文的簇边界前缀
                vis, i = [], 0
                while i < len(s):
                    j = W.cluster_end(s, i)
                    if W.dw(s[:j]) > limit:
                        break
                    vis.append(s[i:j])
                    i = j
                self.assertEqual(W.plain(new), "".join(vis), (s, limit, new))
                if old != new:
                    differed = True
        self.assertTrue(differed, "差分样本没有一例触发新旧差异——判据失去意义")

    def test_normalize_truncates_rows_and_pads_cols(self):
        lines = ["abc"] * 30
        norm = F.normalize_lines(lines, 6, 24)
        self.assertEqual(len(norm), 24)
        self.assertTrue(all(len(row) == 6 for row in norm))

    def test_scroll_shift_does_not_flag_identical_screen(self):
        lines = ["same"] * 24
        self.assertEqual(F.scroll_shift(lines, list(lines)), 0)

    def test_scroll_shift_detects_ten_rows(self):
        old = ["row-%02d" % i for i in range(24)]
        new = old[10:] + ["fresh-%02d" % i for i in range(10)]
        self.assertEqual(F.scroll_shift(old, new), 10)


class Equivalence200Test(unittest.TestCase):
    """I0：200 帧增量流与每帧整屏重绘逐帧逐字节相同。"""

    def test_all_scenarios_200_frames(self):
        report = F.verify_equivalence(200)
        self.assertTrue(report["ok"], report)
        self.assertEqual(len(report["results"]), len(F.SCENARIOS))
        for row in report["results"]:
            self.assertTrue(row["ok"], row)
            self.assertIsNone(row["mismatch_frame"], row)

    def test_detect_scroll_path_200_frames(self):
        report = F.verify_equivalence(200, ["scroll1", "scroll10"],
                                      detect_scroll=True)
        self.assertTrue(report["ok"], report)

    def test_forced_scroll_path_200_frames(self):
        report = F.verify_equivalence(200, ["scroll1", "scroll10", "wides"],
                                      force_scroll=True)
        self.assertTrue(report["ok"], report)

    def test_faithful_model_matches_legacy_screen_all_scenarios(self):
        """60 帧内，AnsiScreen 与既有 VirtualScreen 必须逐字节同解（含组合字符）。"""
        for name in F.SCENARIOS:
            _first, cols, rows = F.scenario_frame(name, 0)
            loop = F.FrameLoop(cols, rows)
            faithful = F.AnsiScreen(cols, rows)
            legacy = D.VirtualScreen(cols, rows)
            for i in range(60):
                lines, c, r = F.scenario_frame(name, i)
                if (max(1, c), max(1, r)) != (faithful.cols, faithful.rows):
                    F.resize_screen(faithful, c, r)
                    F.resize_screen(legacy, c, r)
                step = loop.render(lines, c, r)
                faithful.feed(step.payload)
                legacy.feed(step.payload)
                self.assertEqual(faithful.snapshot_bytes(),
                                 legacy.snapshot_bytes(),
                                 "%s frame %d" % (name, i))

    def test_legacy_screen_attaches_zero_width_without_advancing(self):
        """零宽字符附加前一基准格、不推进光标（2026-11-10 与 widths 对齐）。"""
        legacy = D.VirtualScreen(20, 2)
        faithful = F.AnsiScreen(20, 2)
        legacy.feed("a\u0301b")
        faithful.feed("a\u0301b")
        self.assertEqual(legacy.col, 2)
        self.assertEqual(faithful.col, 2)
        self.assertEqual(legacy.text_rows()[0][:3], "a\u0301b")
        self.assertEqual(legacy.snapshot_bytes(), faithful.snapshot_bytes())

    def test_leading_zero_width_raises_in_both_models(self):
        """行首孤立零宽字符不降级成 1 格：宽度口径只允许一个答案，直接报错。"""
        for cls in (F.AnsiScreen, D.VirtualScreen):
            screen = cls(20, 2)
            with self.assertRaises(ValueError):
                screen.feed("\u0301a")

    def test_cell_shapes_map_across_models(self):
        """统一映射 `cell_view` 对两种结构产出同一三元组（映射唯一实现）。"""
        legacy = D.VirtualScreen(20, 2)
        faithful = F.AnsiScreen(20, 2)
        legacy.feed("a\u0301b")
        faithful.feed("a\u0301b")
        self.assertEqual(list(D.cell_view(legacy.cells)),
                         list(D.cell_view(faithful.cells)))
        base, _pen, tail = next(iter(D.cell_view(faithful.cells)))
        self.assertEqual((base, tail), ("a", "\u0301"))

    def test_resize_keeps_each_model_cell_shape(self):
        """resize 后每个格子仍是本模型结构、快照可解码 —— 结构错在当场暴露。"""
        for cls, size in ((F.AnsiScreen, 3), (D.VirtualScreen, 2)):
            screen = cls(10, 3)
            screen.feed("abc")
            F.resize_screen(screen, 12, 5)
            shapes = {len(cell) for line in screen.cells for cell in line}
            self.assertEqual(shapes, {size}, cls.__name__)
            self.assertTrue(screen.snapshot_bytes())   # 解包错会在这里抛异常

    def test_checker_rejects_corrupted_stream(self):
        """负向对照：少写一个字符，复算屏必须与全量结果分叉。"""
        lines = ["same-%02d" % r for r in range(24)]
        loop = F.FrameLoop(80, 24)
        inc = F.AnsiScreen(80, 24)
        ref = F.AnsiScreen(80, 24)
        _feed_both(inc, ref, loop.render(lines, 80, 24), lines, 80, 24)
        changed = list(lines)
        changed[3] = "DIFF"
        step = loop.render(changed, 80, 24)
        inc.feed(step.payload[:-1])
        ref.feed_plan(D._plan_once(None, F.normalize_lines(changed, 80, 24),
                                   cols=80, rows=24))
        self.assertNotEqual(inc.snapshot_bytes(), ref.snapshot_bytes())


class ByteReportTest(unittest.TestCase):
    """静态界面 200 帧的增量/整屏字节对照。"""

    def test_static_200_frame_byte_table(self):
        report = F.run_bench("static", 200, 80, 24)
        table = F.format_bench_table(report)
        print("\n" + table)
        inc = report["incremental"]
        full = report["full"]
        self.assertEqual(inc["frames"], 200)
        self.assertEqual(full["frames"], 200)
        self.assertLess(inc["total"], full["total"])
        self.assertLess(inc["avg"], full["avg"])
        self.assertLessEqual(inc["p95"], full["p95"])
        self.assertGreater(report["first_frame_bytes"], inc["avg"])
        self.assertGreater(report["saved_bytes"], 0)

    def test_noop_is_not_more_expensive_than_static(self):
        noop = F.run_bench("noop", 200, 80, 24)
        static = F.run_bench("static", 200, 80, 24)
        self.assertLessEqual(noop["incremental"]["total"],
                             static["incremental"]["total"])

    def test_full_redraw_baseline_is_stable(self):
        report = F.run_bench("static", 200, 80, 24)
        self.assertEqual(report["full"]["min"], report["full"]["max"])


class EntryTest(unittest.TestCase):
    """自带可达入口：python -m xlly_harness.cli.tui_frame_loop。"""

    def _run(self, *args):
        env = dict(os.environ)
        env["XLLY_DATA"] = _TMP.name
        return subprocess.run(
            [sys.executable, "-m", "xlly_harness.cli.tui_frame_loop"] + list(args),
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)

    def test_cli_verify_reachable(self):
        proc = self._run("verify", "--frames", "20")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("PASS", proc.stdout)

    def test_cli_bench_reachable(self):
        proc = self._run("bench", "--frames", "20")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("incremental / full", proc.stdout)


class BudgetTest(unittest.TestCase):
    """新模块自身也要守住项目预算：行数、函数长度、无平台特判。"""

    MODULE = os.path.join(ROOT, "xlly_harness", "cli", "tui_frame_loop.py")

    def test_module_line_budget(self):
        with open(self.MODULE, "r", encoding="utf-8") as handle:
            self.assertLessEqual(len(handle.readlines()), 1200)

    def test_functions_within_line_budget(self):
        with open(self.MODULE, "r", encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.assertLessEqual(node.end_lineno - node.lineno + 1, 120,
                                     node.name)

    def test_no_platform_branch(self):
        with open(self.MODULE, "r", encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn("os.name", source)
        self.assertNotIn("platform.system", source)


if __name__ == "__main__":
    unittest.main(verbosity=2)

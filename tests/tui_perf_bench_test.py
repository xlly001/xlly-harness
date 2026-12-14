# -*- coding: utf-8 -*-
"""`cli.tui_perf` 基准工具的验收测试（R136.93 / T659–T663）。

覆盖：六场景构造、指标口径（字节/SGR/行数）、统计口径（p50/p95/p99/max、
样本数、预热标记）、字节确定性（同场景 ≥3 次完全一致）、规模效应指数、
基线对比（绝对差 + 百分比）、JSON 往返、文本表格、六场景端到端渲染。

运行：
    python tests/tui_perf_bench_test.py -v
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_TMP = tempfile.TemporaryDirectory(prefix="xlly-tui-perf-test-")
os.environ["XLLY_DATA"] = _TMP.name

from xlly_harness.cli import tui_perf as P  # noqa: E402


def _fake_report(p50=10.0, bytes_=1000, body_bytes=10000, scenarios=None):
    """构造最小报告骨架，供对比/格式化测试使用。"""
    names = scenarios or ["msgs-100"]
    sc = {}
    for name in names:
        sc[name] = {
            "scenario": name,
            "samples": 3,
            "ms": {"n": 3, "warmup": False, "p50": p50, "p95": p50 * 1.2,
                   "p99": p50 * 1.3, "max": p50 * 1.3, "mean": p50, "stdev": 1.0},
            "warm_ms": {"n": 3, "warmup": True, "p50": p50 / 2, "p95": p50,
                        "p99": p50, "max": p50, "mean": p50 / 2, "stdev": 0.5},
            "bytes": bytes_,
            "sgr": 100,
            "lines": 30,
            "peak_kb": 512.0,
            "body": {"lines": 500, "bytes": body_bytes, "sgr": 50},
        }
    return {"schema": P.SCHEMA, "env": {"color_level": "truecolor", "theme": "dark",
                                       "python": "3.x"},
            "samples": 3, "cols": 100, "rows": 30, "scenarios": sc,
            "determinism": {}}


class ScenarioTest(unittest.TestCase):
    def test_six_scenarios_exact(self):
        self.assertEqual(len(P.SCENARIOS), 6)
        self.assertEqual(set(P.SCENARIOS), set(P.SCENARIO_SPECS))
        for name in ("msgs-100", "msgs-1000", "msgs-10000",
                     "table-2000x30", "code-5000", "mixed"):
            self.assertIn(name, P.SCENARIOS)

    def test_scenario_state_is_fresh(self):
        a = P.scenario_state("msgs-100")
        b = P.scenario_state("msgs-100")
        self.assertIsNot(a, b)
        self.assertIsNot(a.msgs, b.msgs)
        self.assertIsNot(a.msgs[0], b.msgs[0])
        self.assertEqual(a.msgs[0].text, b.msgs[0].text)

    def test_scenario_text_deterministic(self):
        for name in ("msgs-100", "table-2000x30", "code-5000"):
            first = P.scenario_text(name)
            second = P.scenario_text(name)
            self.assertEqual(first, second)
            self.assertIs(first, second)  # 进程内文本缓存复用

    def test_scenario_line_counts(self):
        self.assertEqual(len(P.scenario_text("msgs-100").splitlines()), 100)
        self.assertEqual(len(P.scenario_text("msgs-1000").splitlines()), 1000)
        self.assertEqual(len(P.scenario_text("msgs-10000").splitlines()), 10000)
        # 表格 = 1 表头 + 1 分隔 + 2000 数据行
        self.assertEqual(len(P.scenario_text("table-2000x30").splitlines()), 2002)
        # 代码块 = ``` + 5000 行 + ```
        self.assertEqual(len(P.scenario_text("code-5000").splitlines()), 5002)

    def test_all_six_states_build(self):
        for name in P.SCENARIOS:
            st = P.scenario_state(name)
            self.assertTrue(st.msgs, name)
            self.assertTrue(st._prefetching, name)

    def test_unknown_scenario_raises(self):
        with self.assertRaises(KeyError):
            P.scenario_text("nope")
        with self.assertRaises(KeyError):
            P.scenario_state("nope")


class MetricTest(unittest.TestCase):
    def test_frame_bytes_utf8(self):
        self.assertEqual(P.frame_bytes(["a", "中"]), 1 + 3)
        self.assertEqual(P.frame_bytes([]), 0)

    def test_sgr_count_basic(self):
        frame = ["\x1b[31mred\x1b[0m plain \x1b[1;38;2;1;2;3mbold"]
        self.assertEqual(P.count_sgr(frame), 3)

    def test_sgr_ignores_osc8_and_apc(self):
        frame = [
            "\x1b]8;;https://example.com\x1b\\link\x1b]8;;\x1b\\",  # OSC 8
            "\x1b_Gi=1;AAAA\x1b\\",                                   # kitty APC
            "\x1b[32mgreen\x1b[0m",
        ]
        self.assertEqual(P.count_sgr(frame), 2)

    def test_signature_tuple(self):
        sig = P.frame_signature(["\x1b[31mab\x1b[0m", "cd"])
        self.assertEqual(sig[0], 2)
        self.assertEqual(sig[1], P.frame_bytes(["\x1b[31mab\x1b[0m", "cd"]))
        self.assertEqual(sig[2], 2)


class StatsTest(unittest.TestCase):
    def test_percentile_known(self):
        vals = list(range(1, 101))
        self.assertEqual(P.percentile(vals, 50), 50)
        self.assertEqual(P.percentile(vals, 95), 95)
        self.assertEqual(P.percentile(vals, 99), 99)
        self.assertEqual(P.percentile(vals, 100), 100)

    def test_percentile_small_sample_is_max(self):
        vals = [1.0, 2.0, 3.0]
        self.assertEqual(P.percentile(vals, 95), 3.0)
        self.assertEqual(P.percentile(vals, 99), 3.0)

    def test_percentile_empty(self):
        self.assertEqual(P.percentile([], 95), 0.0)

    def test_summarize_reports_n_and_warmup(self):
        out = P.summarize([1.0, 2.0, 3.0], warmup=True)
        self.assertEqual(out["n"], 3)
        self.assertTrue(out["warmup"])
        self.assertEqual(out["mean"], 2.0)
        self.assertAlmostEqual(out["stdev"], 0.816, places=3)
        self.assertEqual(out["max"], 3.0)

    def test_growth_exponent_linear(self):
        self.assertAlmostEqual(P.growth_exponent(1.0, 10.0, 100, 1000), 1.0, places=6)

    def test_classify_growth(self):
        self.assertEqual(P.classify_growth(1.0), "linear")
        self.assertEqual(P.classify_growth(1.5), "superlinear")
        self.assertEqual(P.classify_growth(0.5), "sublinear")


class MeasureTest(unittest.TestCase):
    def test_measure_small_scenario_fields(self):
        sc = P.measure_scenario("msgs-100", samples=2)
        for key in ("ms", "warm_ms", "bytes", "sgr", "lines", "peak_kb", "body"):
            self.assertIn(key, sc)
        self.assertEqual(sc["ms"]["n"], 2)
        self.assertFalse(sc["ms"]["warmup"])
        self.assertTrue(sc["warm_ms"]["warmup"])
        self.assertEqual(sc["lines"], 30)
        self.assertGreater(sc["bytes"], 0)
        self.assertGreater(sc["sgr"], 0)
        self.assertTrue(sc["cold_stable"])

    def test_bytes_identical_across_samples(self):
        sc = P.measure_scenario("msgs-100", samples=4, body=False, peak=False)
        self.assertEqual(sc["cold_signatures"], 1)
        self.assertTrue(sc["cold_stable"])

    def test_determinism_three_runs(self):
        det = P.check_determinism("msgs-1000", runs=3)
        self.assertTrue(det["identical"])
        self.assertEqual(len(set(det["bytes"])), 1)
        self.assertEqual(det["runs"], 3)

    def test_peak_kb_non_negative(self):
        peak, kept = P.measure_peak_kb("msgs-100")
        self.assertGreaterEqual(peak, 0.0)
        self.assertEqual(kept, 30)

    def test_body_grows_with_lines(self):
        small = P.measure_body("msgs-100")
        large = P.measure_body("msgs-1000")
        self.assertGreater(large["lines"], small["lines"] * 5)
        self.assertGreater(large["bytes"], small["bytes"] * 5)

    def test_scale_curve_numbers(self):
        rep = _fake_report(p50=10.0, body_bytes=10000,
                           scenarios=["msgs-100", "msgs-10000"])
        rep["scenarios"]["msgs-10000"]["ms"]["p50"] = 1000.0
        rep["scenarios"]["msgs-10000"]["body"]["bytes"] = 1000000
        curve = P.scale_curve(rep)
        self.assertEqual(curve["size_ratio"], 100.0)
        self.assertEqual(curve["time_ratio"], 100.0)
        self.assertAlmostEqual(curve["time_exponent"], 1.0, places=6)
        self.assertEqual(curve["body_bytes_ratio"], 100.0)
        self.assertEqual(P.classify_growth(curve["time_exponent"]), "linear")


class BaselineTest(unittest.TestCase):
    def test_compare_identical(self):
        rep = _fake_report()
        diffs = P.compare_reports(rep, rep)
        self.assertTrue(all(d["status"] == "same" for d in diffs))
        self.assertTrue(all(d["diff"] == 0 for d in diffs))

    def test_compare_modified(self):
        base = _fake_report(bytes_=1000)
        cur = _fake_report(bytes_=1200)
        diffs = P.compare_reports(cur, base)
        row = [d for d in diffs if d["metric"] == "bytes"][0]
        self.assertEqual(row["status"], "changed")
        self.assertEqual(row["diff"], 200.0)
        self.assertEqual(row["pct"], 20.0)

    def test_compare_missing_scenario(self):
        base = _fake_report(scenarios=["msgs-100"])
        cur = _fake_report(scenarios=["msgs-100", "code-5000"])
        diffs = P.compare_reports(cur, base)
        missing = [d for d in diffs if d["scenario"] == "code-5000"]
        self.assertTrue(missing)
        self.assertTrue(all(d["status"] == "missing_scenario" for d in missing))

    def test_json_roundtrip(self):
        rep = _fake_report(scenarios=["msgs-100", "msgs-1000"])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "base.json")
            P.save_json(rep, path)
            loaded = P.load_json(path)
        self.assertEqual(loaded["schema"], P.SCHEMA)
        self.assertEqual(sorted(loaded["scenarios"]), ["msgs-100", "msgs-1000"])
        self.assertEqual(loaded["scenarios"]["msgs-100"]["bytes"], 1000)


class FormatTest(unittest.TestCase):
    def test_metrics_table_columns(self):
        rep = _fake_report(scenarios=list(P.SCENARIOS))
        text = P.format_metrics_table(rep)
        lines = text.splitlines()
        self.assertEqual(len(lines), 1 + len(P.SCENARIOS))
        for col in ("scenario", "p50ms", "p95ms", "p99ms", "maxms",
                    "bytes", "sgr", "lines", "peakKB", "bodyKB"):
            self.assertIn(col, lines[0])

    def test_diffs_table_percent(self):
        base = _fake_report(bytes_=1000)
        cur = _fake_report(bytes_=1200)
        text = P.format_diffs(P.compare_reports(cur, base))
        self.assertIn("+20.00%", text)
        self.assertIn("+200.000", text)

    def test_format_scale_line(self):
        rep = _fake_report(p50=10.0, body_bytes=10000,
                           scenarios=["msgs-100", "msgs-1000", "msgs-10000"])
        for name in ("msgs-100", "msgs-1000", "msgs-10000"):
            rep["scenarios"][name]["body"]["bytes"] = 10000
        text = P.format_scale(rep)
        self.assertIn("msgs-100 -> msgs-10000", text)
        self.assertIn("frame bytes", text)


class HeavySmokeTest(unittest.TestCase):
    def test_all_six_scenarios_render_once(self):
        """六场景端到端：每个只跑 1 个冷帧，证明没有场景是空壳。"""
        rep = P.run_bench(samples=1, determinism_runs=0, body=False, peak=False)
        self.assertEqual(sorted(rep["scenarios"]), sorted(P.SCENARIOS))
        for name, sc in rep["scenarios"].items():
            self.assertEqual(sc["lines"], 30, name)
            self.assertGreater(sc["bytes"], 0, name)
            self.assertGreaterEqual(sc["sgr"], 0, name)


if __name__ == "__main__":
    unittest.main(verbosity=2)

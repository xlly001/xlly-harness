# -*- coding: utf-8 -*-
"""``core/resource_quota`` 回归：三轴配额 + 结构化拒绝 + 单调时钟 + 预算解耦。

运行：
    python -m unittest tests.resource_quota_test -v

覆盖：
  · 并发轴：到限拒绝、release 释放槽位、零额度（0 = 零额度）；
  · 速率轴：窗口内到限拒绝、窗口滑动后放行、被拒调用不入账；
  · 耗时轴：release 收尾判定、probe 运行中巡检、边界严格大于才拒绝、
    时钟回拨时耗时夹到 0；
  · 结构化契约：allowed=False 必带 axis/limit/observed，不抛异常；
  · 单调时钟：默认 ``time.monotonic``，源码里不存在 ``time.time`` 调用；
  · 与预算线解耦：不 import 预算模块，判定对象不含花费/token 账本字段；
  · 线程安全：10 线程抢 3 个并发额度，恰好放行 3 个；
  · 50 会话 / 1000 次判定的 benchmark 结构（小规模冒烟，不设时间硬阈值）。
"""
import ast
import inspect
import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402,F401  （确保仓库根在 sys.path）

from xlly_harness.core import resource_quota as RQ  # noqa: E402


class FakeClock(object):
    """可前进/回拨的假时钟：测试不睡觉、不读真实时间。"""

    def __init__(self, now=1000.0):
        self.now = float(now)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)


def _denied(testcase, decision, axis, limit, observed):
    """结构化拒绝三要素统一断言。"""
    testcase.assertFalse(decision.allowed)
    testcase.assertEqual(decision.axis, axis)
    testcase.assertAlmostEqual(decision.limit, float(limit))
    testcase.assertAlmostEqual(decision.observed, float(observed))
    testcase.assertEqual(decision.message_key, RQ.MESSAGE_KEYS[axis])
    testcase.assertIsInstance(decision.to_dict(), dict)


class ConcurrencyAxisTest(unittest.TestCase):
    def test_limit_then_release_frees_slot(self):
        quota = RQ.ResourceQuota(RQ.QuotaLimits(max_concurrent=1))
        first = quota.acquire("s1", tool="read_file")
        self.assertTrue(first.allowed)
        self.assertIsNotNone(first.token)
        second = quota.acquire("s1", tool="read_file")
        _denied(self, second, RQ.AXIS_CONCURRENCY, 1, 1)
        quota.release("s1", first.token)
        self.assertTrue(quota.acquire("s1").allowed)

    def test_zero_quota_rejects_immediately(self):
        quota = RQ.ResourceQuota(RQ.QuotaLimits(max_concurrent=0))
        _denied(self, quota.acquire("s1"), RQ.AXIS_CONCURRENCY, 0, 0)

    def test_count_axis_emits_int_not_float(self):
        # 冒烟里出现过 1.0 的问题：计数轴必须输出 int，否则边界看起来像连续量。
        quota = RQ.ResourceQuota(RQ.QuotaLimits(max_concurrent=1))
        quota.acquire("s")
        denied = quota.acquire("s")
        self.assertIsInstance(denied.limit, int)
        self.assertIsInstance(denied.observed, int)
        self.assertEqual((denied.limit, denied.observed), (1, 1))

    def test_integral_float_count_normalized_to_int(self):
        limits = RQ.QuotaLimits(max_concurrent=2.0, max_calls_per_window=3.0)
        self.assertIsInstance(limits.max_concurrent, int)
        self.assertIsInstance(limits.max_calls_per_window, int)
        self.assertEqual(limits.max_concurrent, 2)
        self.assertEqual(limits.max_calls_per_window, 3)

    def test_fractional_count_limit_rejected(self):
        # 1.5 若按 float 比较，实际会放行 2 个：这是「ceil 多放一个」的边界歧义。
        for key in ("max_concurrent", "max_calls_per_window"):
            with self.assertRaises(RQ.QuotaConfigError):
                RQ.QuotaLimits(**{key: 1.5})

    def test_sessions_are_isolated(self):
        quota = RQ.ResourceQuota(RQ.QuotaLimits(max_concurrent=1))
        self.assertTrue(quota.acquire("a").allowed)
        self.assertTrue(quota.acquire("b").allowed)
        self.assertFalse(quota.acquire("a").allowed)
        self.assertFalse(quota.acquire("b").allowed)

    def test_threads_never_over_admit(self):
        quota = RQ.ResourceQuota(RQ.QuotaLimits(max_concurrent=3))
        barrier = threading.Barrier(10)
        decisions = []
        guard = threading.Lock()

        def worker():
            barrier.wait()
            decision = quota.acquire("shared", tool="bench")
            with guard:
                decisions.append(decision)

        threads = [threading.Thread(target=worker) for _ in range(10)]
        for item in threads:
            item.start()
        for item in threads:
            item.join()
        allowed = [d for d in decisions if d.allowed]
        denied = [d for d in decisions if not d.allowed]
        self.assertEqual(len(allowed), 3)
        self.assertEqual(len(denied), 7)
        for decision in denied:
            self.assertEqual(decision.axis, RQ.AXIS_CONCURRENCY)


class RateAxisTest(unittest.TestCase):
    def test_window_limit_and_slide(self):
        clock = FakeClock(100.0)
        quota = RQ.ResourceQuota(
            RQ.QuotaLimits(max_calls_per_window=2, rate_window_s=10.0),
            clock=clock)
        self.assertTrue(quota.acquire("s").allowed)
        clock.advance(1)
        self.assertTrue(quota.acquire("s").allowed)
        clock.advance(1)
        _denied(self, quota.acquire("s"), RQ.AXIS_RATE, 2, 2)
        clock.advance(8.5)  # now=110.5，cutoff=100.5，前两条都过期
        self.assertTrue(quota.acquire("s").allowed)

    def test_rejected_call_is_not_recorded(self):
        clock = FakeClock(0.0)
        quota = RQ.ResourceQuota(
            RQ.QuotaLimits(max_calls_per_window=1, rate_window_s=10.0),
            clock=clock)
        self.assertTrue(quota.acquire("s").allowed)
        for _ in range(5):
            self.assertFalse(quota.acquire("s").allowed)
        self.assertEqual(quota.snapshot("s")["calls_in_window"], 1)

    def test_unlimited_rate_keeps_no_window(self):
        quota = RQ.ResourceQuota(RQ.QuotaLimits(max_concurrent=100))
        for _ in range(20):
            self.assertTrue(quota.acquire("s").allowed)
        self.assertIsNone(quota.snapshot("s")["calls_in_window"])
        # None = 该轴未启用、没有记录；0 才是「启用了但窗口内确实 0 次」。
        self.assertIsNone(quota.stats()["calls_tracked"])

    def test_backwards_clock_cannot_fail_open(self):
        clock = FakeClock(1000.0)
        quota = RQ.ResourceQuota(
            RQ.QuotaLimits(max_calls_per_window=1, rate_window_s=10.0),
            clock=clock)
        self.assertTrue(quota.acquire("s").allowed)
        clock.now = 500.0  # 注入时钟回拨（monotonic 正常不会发生）
        decision = quota.acquire("s")
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.axis, RQ.AXIS_RATE)

    def test_expired_entries_pruned_on_next_acquire(self):
        # 逻辑口径（snapshot）先归零，物理条目（stats）留到下一次 acquire 才清。
        clock = FakeClock(0.0)
        quota = RQ.ResourceQuota(
            RQ.QuotaLimits(max_calls_per_window=2, rate_window_s=10.0),
            clock=clock)
        self.assertTrue(quota.acquire("s").allowed)
        self.assertTrue(quota.acquire("s").allowed)
        self.assertEqual(quota.stats()["calls_tracked"], 2)
        clock.advance(11.0)
        self.assertEqual(quota.snapshot("s")["calls_in_window"], 0)
        self.assertEqual(quota.stats()["calls_tracked"], 2)
        self.assertTrue(quota.acquire("s").allowed)  # 先 prune 再入账
        self.assertEqual(quota.stats()["calls_tracked"], 1)


class DurationAxisTest(unittest.TestCase):
    def test_release_within_limit_reports_elapsed(self):
        clock = FakeClock(10.0)
        quota = RQ.ResourceQuota(RQ.QuotaLimits(max_duration_s=2.0),
                                 clock=clock)
        token = quota.acquire("s", tool="slow").token
        clock.advance(2.0)  # 恰好等于上限：不算超
        decision = quota.release("s", token)
        self.assertTrue(decision.allowed)
        self.assertAlmostEqual(decision.observed, 2.0)

    def test_release_over_limit_is_structured_denial(self):
        clock = FakeClock(10.0)
        quota = RQ.ResourceQuota(RQ.QuotaLimits(max_duration_s=2.0),
                                 clock=clock)
        token = quota.acquire("s", tool="slow").token
        clock.advance(2.5)
        _denied(self, quota.release("s", token), RQ.AXIS_DURATION, 2.0, 2.5)

    def test_probe_catches_running_overrun(self):
        clock = FakeClock(0.0)
        quota = RQ.ResourceQuota(RQ.QuotaLimits(max_duration_s=5.0),
                                 clock=clock)
        quota.acquire("s", tool="hang")
        clock.advance(6.0)
        _denied(self, quota.probe("s"), RQ.AXIS_DURATION, 5.0, 6.0)

    def test_backwards_clock_clamps_elapsed_to_zero(self):
        clock = FakeClock(100.0)
        quota = RQ.ResourceQuota(RQ.QuotaLimits(max_duration_s=1.0),
                                 clock=clock)
        token = quota.acquire("s").token
        clock.now = 90.0
        decision = quota.release("s", token)
        self.assertTrue(decision.allowed)
        self.assertEqual(decision.observed, 0.0)


class StructuredContractTest(unittest.TestCase):
    def test_unknown_token_is_harmless(self):
        quota = RQ.ResourceQuota(RQ.QuotaLimits(max_concurrent=1))
        token = quota.acquire("s").token
        decision = quota.release("s", 999)
        self.assertTrue(decision.allowed)
        self.assertEqual(decision.reason, "unknown_token")
        self.assertFalse(quota.acquire("s").allowed)  # 计数未被误减
        self.assertTrue(quota.release("s", token).allowed)

    def test_empty_session_id_is_config_error(self):
        quota = RQ.ResourceQuota()
        with self.assertRaises(RQ.QuotaConfigError):
            quota.acquire("   ")

    def test_duplicate_token_is_config_error(self):
        quota = RQ.ResourceQuota()
        quota.acquire("s", token=7)
        with self.assertRaises(RQ.QuotaConfigError):
            quota.acquire("s", token=7)

    def test_invalid_limits_rejected(self):
        for bad in (-1, float("nan"), float("inf"), True, "3x"):
            with self.assertRaises(RQ.QuotaConfigError):
                RQ.QuotaLimits(max_concurrent=bad)
        with self.assertRaises(RQ.QuotaConfigError):
            RQ.QuotaLimits(rate_window_s=0)
        with self.assertRaises(RQ.QuotaConfigError):
            RQ.QuotaLimits.from_mapping({"max_concurrant": 3})

    def test_snapshot_and_forget(self):
        quota = RQ.ResourceQuota(RQ.QuotaLimits(max_concurrent=2,
                                                max_calls_per_window=5))
        quota.acquire("s", tool="x")
        snap = quota.snapshot("s")
        self.assertTrue(snap["exists"])
        self.assertEqual(snap["inflight"], 1)
        self.assertEqual(snap["calls_in_window"], 1)
        self.assertIsNotNone(snap["oldest_elapsed"])
        self.assertTrue(quota.forget("s"))
        self.assertFalse(quota.forget("s"))
        self.assertFalse(quota.snapshot("s")["exists"])


class MonotonicAndDecouplingTest(unittest.TestCase):
    def test_default_clock_is_monotonic(self):
        self.assertIs(RQ.ResourceQuota().clock, time.monotonic)

    def test_source_has_no_wall_clock_call(self):
        tree = ast.parse(inspect.getsource(RQ))
        hits = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if (isinstance(func, ast.Attribute) and func.attr == "time"
                    and isinstance(func.value, ast.Name)
                    and func.value.id == "time"):
                hits.append(node.lineno)
        self.assertEqual(hits, [], "配额时间窗不得使用 time.time（会受系统跳变影响）")

    def test_no_budget_imports(self):
        tree = ast.parse(inspect.getsource(RQ))
        modules = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                modules.append(node.module or "")
        bad = [m for m in modules if "budget" in m.lower()]
        self.assertEqual(bad, [], "本模块必须与预算线解耦，不得 import 预算模块")

    def test_decision_has_no_budget_fields(self):
        fields = set(RQ.QuotaDecision.__dataclass_fields__)
        for name in fields:
            lowered = name.lower()
            self.assertNotIn("cost", lowered)
            self.assertNotIn("spend", lowered)
            self.assertNotIn("budget", lowered)


class BenchmarkSmokeTest(unittest.TestCase):
    def test_benchmark_returns_measurements(self):
        result = RQ.benchmark(sessions=5, decisions=50)
        self.assertEqual(result["sessions"], 5)
        self.assertEqual(result["decisions"], 50)
        for key in ("total_s", "median_us", "mean_us", "p95_us", "memory_kb"):
            self.assertGreaterEqual(result[key], 0.0, key)
        self.assertGreater(result["total_s"], 0.0)

    def test_rate_windows_bounded_and_pruned(self):
        result = RQ.benchmark_rate_windows(sessions=5, windows=3,
                                           calls_per_window=7)
        self.assertEqual(result["entry_bound"], 35)
        self.assertEqual(result["max_entries"], 35)  # 跨 3 个窗口不增长
        self.assertEqual(len(result["rows"]), 3)
        for row in result["rows"]:
            self.assertEqual(row["entries_after_fill"], 35)
            self.assertEqual(row["entries_after_prune"], 0)
            self.assertGreaterEqual(row["memory_after_fill_kb"], 0.0)
            self.assertGreaterEqual(row["memory_after_prune_kb"], 0.0)


if __name__ == "__main__":
    unittest.main()

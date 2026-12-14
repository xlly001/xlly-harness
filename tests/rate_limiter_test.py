# -*- coding: utf-8 -*-
"""``core/rate_limiter`` 回归：令牌桶 + 固定窗口 + 三态 + 可重放。

运行：
    python -m unittest tests.rate_limiter_test -v
    python tests/rate_limiter_test.py

覆盖：
  · 令牌桶：突发容量、整数速率（2/s）、小数速率（0.5/s）、精确分数
    （1/3）、桶满不攒零头、deferred 的 until_ts 可复算；
  · 固定窗口：窗口内到限、跨窗口边界（边界时刻属于新窗口）、
    「窗口边界双倍突发」这一已知偏差被显式验证而非掩盖；
  · 拒绝码：零速率、负速率、负容量、零容量、n<=0、n>容量、时间回退、
    非法 now，全部走返回值，不抛裸异常；
  · 整数轴：requested/remaining/capacity 均为 int，且 0.29/s 跑 100 秒
    恰好补 29 个（float 累加只会得到 28.999999999999996）；
  · 可重放：同一 (now, n) 序列跑两遍，Decision.to_dict() 逐字段相等；
  · 源码纪律：不 import/call ``time``，无 ``os.name`` / ``sys.platform``；
  · 线程安全：10 线程抢 3 个额度，恰好 3 个 granted；
  · i18n：11 个 key × 10 语种齐全，占位符跨语种一致且可渲染。

被测模块无 I/O；仍按项目惯例把数据根指到临时目录，避免包导入触碰真实 data/。
"""
import ast
import atexit
import inspect
import os
import shutil
import string
import sys
import tempfile
import threading
import unittest
from fractions import Fraction

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-rate-limiter-")
os.environ.setdefault("XLLY_LANG", "zh")
atexit.register(shutil.rmtree, os.environ["XLLY_DATA"], True)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness import i18n as I18N  # noqa: E402
from xlly_harness.core import rate_limiter as RL  # noqa: E402


def _fixed(limit, window_s):
    return RL.FixedWindowCounter(limit, window_s)


class TokenBucketGrantTest(unittest.TestCase):
    def test_burst_capacity_grants_up_to_capacity(self):
        bucket = RL.TokenBucket(1, 3)
        for _ in range(3):
            decision = bucket.acquire(0.0, 1)
            self.assertTrue(decision.granted)
        exhausted = bucket.acquire(0.0, 1)
        self.assertTrue(exhausted.deferred)
        self.assertEqual(exhausted.remaining, 0)

    def test_remaining_and_capacity_are_int(self):
        bucket = RL.TokenBucket(1, 2)
        decision = bucket.acquire(0.0, 1)
        self.assertIsInstance(decision.requested, int)
        self.assertIsInstance(decision.remaining, int)
        self.assertIsInstance(decision.capacity, int)
        self.assertEqual((decision.requested, decision.remaining,
                          decision.capacity), (1, 1, 2))

    def test_integer_rate_two_per_second(self):
        bucket = RL.TokenBucket(2, 2)
        self.assertTrue(bucket.acquire(0.0, 2).granted)
        deferred = bucket.acquire(0.0, 1)
        self.assertTrue(deferred.deferred)
        self.assertAlmostEqual(deferred.retry_after_s, 0.5)
        self.assertAlmostEqual(deferred.until_ts, 0.5)
        self.assertTrue(bucket.acquire(0.5, 1).granted)

    def test_fractional_rate_half_per_second(self):
        bucket = RL.TokenBucket(0.5, 1)
        self.assertTrue(bucket.acquire(0.0, 1).granted)
        deferred = bucket.acquire(0.0, 1)
        self.assertTrue(deferred.deferred)
        self.assertAlmostEqual(deferred.retry_after_s, 2.0)
        self.assertAlmostEqual(deferred.until_ts, 2.0)
        self.assertTrue(bucket.acquire(2.0, 1).granted)

    def test_exact_fraction_rate_third_per_second(self):
        bucket = RL.TokenBucket(Fraction(1, 3), 1)
        self.assertTrue(bucket.acquire(0.0, 1).granted)
        self.assertTrue(bucket.acquire(3.0, 1).granted)

    def test_full_bucket_does_not_accumulate_residual(self):
        bucket = RL.TokenBucket(0.5, 2)
        self.assertTrue(bucket.acquire(0.0, 2).granted)
        # 10 秒本应补 5 个，但桶满只保留 2 个，零头清零。
        self.assertTrue(bucket.acquire(10.0, 2).granted)
        self.assertTrue(bucket.acquire(10.0, 1).deferred)

    def test_fractional_rate_is_exact_not_float(self):
        bucket = RL.TokenBucket(0.29, 100)
        self.assertTrue(bucket.acquire(0.0, 100).granted)
        # float 累加 0.29*100 = 28.999999999999996，floor 后只补 28 个。
        self.assertLess(0.29 * 100, 29)
        decision = bucket.acquire(100.0, 29)
        self.assertTrue(decision.granted, decision.to_dict())
        self.assertEqual(decision.remaining, 0)


class TokenBucketDeferredTest(unittest.TestCase):
    def test_until_ts_is_recomputable(self):
        bucket = RL.TokenBucket(0.5, 1)
        bucket.acquire(0.0, 1)
        deferred = bucket.acquire(0.0, 1)
        self.assertTrue(deferred.deferred)
        self.assertAlmostEqual(
            deferred.until_ts, deferred.now + 1 / 0.5)
        self.assertAlmostEqual(
            deferred.until_ts - deferred.now, deferred.retry_after_s)

    def test_two_tokens_need_double_wait(self):
        bucket = RL.TokenBucket(1, 2)
        bucket.acquire(0.0, 2)
        deferred = bucket.acquire(0.0, 2)
        self.assertTrue(deferred.deferred)
        self.assertAlmostEqual(deferred.retry_after_s, 2.0)
        self.assertAlmostEqual(deferred.until_ts, 2.0)

    def test_deferred_does_not_consume_tokens(self):
        bucket = RL.TokenBucket(1, 1)
        bucket.acquire(0.0, 1)
        self.assertTrue(bucket.acquire(0.0, 1).deferred)
        decision = bucket.acquire(1.0, 1)
        self.assertTrue(decision.granted)
        self.assertEqual(decision.remaining, 0)

    def test_deferred_carries_reason_code(self):
        bucket = RL.TokenBucket(1, 1)
        bucket.acquire(0.0, 1)
        decision = bucket.acquire(0.0, 1)
        self.assertEqual(decision.state, RL.STATE_DEFERRED)
        self.assertEqual(decision.reason, RL.REASON_INSUFFICIENT_TOKENS)
        self.assertEqual(decision.message_key,
                         RL._MESSAGE_KEYS[RL.REASON_INSUFFICIENT_TOKENS])


class TokenBucketRejectTest(unittest.TestCase):
    def test_zero_rate_serves_initial_burst_then_rejects(self):
        bucket = RL.TokenBucket(0, 2)
        self.assertTrue(bucket.acquire(0.0, 2).granted)
        decision = bucket.acquire(100.0, 1)
        self.assertTrue(decision.rejected)
        self.assertEqual(decision.reason, RL.REASON_RATE_ZERO)
        self.assertTrue(math_is_inf(decision.retry_after_s))
        self.assertIsNone(decision.until_ts)

    def test_negative_capacity_rejected(self):
        decision = RL.TokenBucket(1, -1).acquire(0.0, 1)
        self.assertTrue(decision.rejected)
        self.assertEqual(decision.reason, RL.REASON_CAPACITY_NEGATIVE)
        self.assertTrue(math_is_inf(decision.retry_after_s))

    def test_negative_rate_rejected(self):
        decision = RL.TokenBucket(-1, 1).acquire(0.0, 1)
        self.assertTrue(decision.rejected)
        self.assertEqual(decision.reason, RL.REASON_RATE_NEGATIVE)
        self.assertTrue(math_is_inf(decision.retry_after_s))

    def test_capacity_zero_rejected(self):
        decision = RL.TokenBucket(1, 0).acquire(0.0, 1)
        self.assertTrue(decision.rejected)
        self.assertEqual(decision.reason, RL.REASON_CAPACITY_ZERO)

    def test_n_non_positive_rejected(self):
        bucket = RL.TokenBucket(1, 2)
        for bad in (0, -3):
            decision = bucket.acquire(0.0, bad)
            self.assertTrue(decision.rejected, bad)
            self.assertEqual(decision.reason, RL.REASON_N_NON_POSITIVE)
            self.assertEqual(decision.retry_after_s, 0.0)

    def test_n_exceeds_capacity_rejected(self):
        decision = RL.TokenBucket(1, 2).acquire(0.0, 3)
        self.assertTrue(decision.rejected)
        self.assertEqual(decision.reason, RL.REASON_N_EXCEEDS_CAPACITY)
        self.assertTrue(math_is_inf(decision.retry_after_s))

    def test_clock_regression_rejected_without_state_change(self):
        bucket = RL.TokenBucket(1, 2)
        bucket.acquire(10.0, 1)
        backward = bucket.acquire(5.0, 1)
        self.assertTrue(backward.rejected)
        self.assertEqual(backward.reason, RL.REASON_CLOCK_REGRESSION)
        self.assertAlmostEqual(backward.retry_after_s, 5.0)
        self.assertTrue(bucket.acquire(10.0, 1).granted)

    def test_now_invalid_rejected(self):
        bucket = RL.TokenBucket(1, 1)
        for bad in (float("nan"), float("inf"), None, "1.0"):
            decision = bucket.acquire(bad, 1)
            self.assertTrue(decision.rejected, bad)
            self.assertEqual(decision.reason, RL.REASON_NOW_INVALID)
            self.assertIsNone(decision.now)

    def test_fractional_n_is_type_error(self):
        with self.assertRaises(RL.RateLimitConfigError):
            RL.TokenBucket(1, 2).acquire(0.0, 1.5)

    def test_float_counterexample_is_real(self):
        # 这两条是「计数不能用 float 累加」的直接依据。
        self.assertNotEqual(0.1 + 0.2, 0.3)
        self.assertLess(0.29 * 100, 29)


class ConfigErrorTest(unittest.TestCase):
    def test_capacity_must_be_integer(self):
        for bad in (1.5, True, "2", float("nan")):
            with self.assertRaises(RL.RateLimitConfigError, msg=repr(bad)):
                RL.TokenBucket(1, bad)

    def test_rate_must_be_finite_number(self):
        for bad in (True, "1", float("nan"), float("inf")):
            with self.assertRaises(RL.RateLimitConfigError, msg=repr(bad)):
                RL.TokenBucket(bad, 1)

    def test_window_must_be_positive(self):
        for bad in (0, -1, float("nan")):
            with self.assertRaises(RL.RateLimitConfigError, msg=repr(bad)):
                _fixed(1, bad)

    def test_integral_float_capacity_normalized(self):
        self.assertEqual(RL.TokenBucket(1, 2.0).capacity, 2)
        self.assertEqual(_fixed(2.0, 10.0).capacity, 2)


class FixedWindowTest(unittest.TestCase):
    def test_within_window_grants_then_defers(self):
        counter = _fixed(2, 10)
        self.assertTrue(counter.acquire(0.0, 2).granted)
        deferred = counter.acquire(0.0, 1)
        self.assertTrue(deferred.deferred)
        self.assertEqual(deferred.reason, RL.REASON_WINDOW_EXHAUSTED)
        self.assertAlmostEqual(deferred.until_ts, 10.0)
        self.assertAlmostEqual(deferred.retry_after_s, 10.0)

    def test_cross_window_boundary_resets(self):
        counter = _fixed(1, 10)
        self.assertTrue(counter.acquire(0.0, 1).granted)
        deferred = counter.acquire(9.999, 1)
        self.assertTrue(deferred.deferred)
        self.assertAlmostEqual(deferred.until_ts, 10.0)
        self.assertTrue(counter.acquire(10.0, 1).granted)

    def test_boundary_instant_belongs_to_new_window(self):
        counter = _fixed(1, 10)
        self.assertTrue(counter.acquire(0.0, 1).granted)
        self.assertTrue(counter.acquire(10.0, 1).granted)
        deferred = counter.acquire(10.0, 1)
        self.assertTrue(deferred.deferred)
        self.assertAlmostEqual(deferred.until_ts, 20.0)

    def test_boundary_double_burst_is_known_bias(self):
        # 固定窗口不是滑动窗口：窗口末尾 2 个 + 新窗口开头 2 个。
        counter = _fixed(2, 10)
        self.assertTrue(counter.acquire(9.999, 2).granted)
        self.assertTrue(counter.acquire(10.0, 2).granted)

    def test_retry_after_is_recomputable(self):
        counter = _fixed(1, 10)
        counter.acquire(3.0, 1)
        deferred = counter.acquire(3.0, 1)
        self.assertAlmostEqual(deferred.until_ts, 10.0)
        self.assertAlmostEqual(
            deferred.until_ts - deferred.now, deferred.retry_after_s)

    def test_clock_regression_across_windows(self):
        counter = _fixed(2, 10)
        counter.acquire(15.0, 1)
        backward = counter.acquire(5.0, 1)
        self.assertTrue(backward.rejected)
        self.assertEqual(backward.reason, RL.REASON_CLOCK_REGRESSION)
        self.assertAlmostEqual(backward.retry_after_s, 5.0)

    def test_backward_within_same_window_keeps_count(self):
        counter = _fixed(2, 10)
        self.assertTrue(counter.acquire(15.0, 1).granted)
        self.assertTrue(counter.acquire(12.0, 1).granted)
        self.assertTrue(counter.acquire(15.0, 1).deferred)

    def test_counts_are_int(self):
        decision = _fixed(3, 10).acquire(0.0, 2)
        self.assertIsInstance(decision.remaining, int)
        self.assertIsInstance(decision.capacity, int)
        self.assertEqual((decision.requested, decision.remaining), (2, 1))

    def test_rejections_do_not_mutate_state(self):
        counter = _fixed(2, 10)
        self.assertTrue(counter.acquire(0.0, 3).rejected)
        self.assertTrue(counter.acquire(0.0, 2).granted)
        self.assertTrue(counter.acquire(0.0, 1).deferred)

    def test_fixed_window_rejection_codes(self):
        self.assertEqual(_fixed(-1, 10).acquire(0.0, 1).reason,
                         RL.REASON_CAPACITY_NEGATIVE)
        self.assertEqual(_fixed(0, 10).acquire(0.0, 1).reason,
                         RL.REASON_CAPACITY_ZERO)
        self.assertEqual(_fixed(2, 10).acquire(0.0, 0).reason,
                         RL.REASON_N_NON_POSITIVE)
        self.assertEqual(_fixed(2, 10).acquire(0.0, 3).reason,
                         RL.REASON_N_EXCEEDS_CAPACITY)


class DecisionContractTest(unittest.TestCase):
    def test_states_are_exactly_three(self):
        self.assertEqual(set(RL.STATES),
                         {"granted", "deferred", "rejected"})

    def test_to_dict_has_all_contract_fields(self):
        decision = RL.TokenBucket(1, 1).acquire(0.0, 1)
        payload = decision.to_dict()
        for key in ("state", "reason", "kind", "now", "requested",
                    "remaining", "capacity", "retry_after_s", "until_ts",
                    "message_key", "message_params"):
            self.assertIn(key, payload)
        self.assertEqual(payload["state"], RL.STATE_GRANTED)

    def test_state_properties_are_mutually_exclusive(self):
        granted = RL.TokenBucket(1, 1).acquire(0.0, 1)
        self.assertTrue(granted.granted)
        self.assertFalse(granted.deferred)
        self.assertFalse(granted.rejected)
        rejected = RL.TokenBucket(1, 0).acquire(0.0, 1)
        self.assertTrue(rejected.rejected)
        self.assertFalse(rejected.granted)


class ReplayTest(unittest.TestCase):
    @staticmethod
    def _sequence():
        times = (0.0, 0.0, 0.5, 1.0, 2.0, 5.0, 4.0, 100.0)
        bucket = RL.TokenBucket(0.5, 2)
        counter = _fixed(2, 10)
        rows = []
        for now in times:
            rows.append(bucket.acquire(now, 1).to_dict())
            rows.append(counter.acquire(now, 1).to_dict())
        return rows

    def test_same_sequence_twice_is_field_identical(self):
        self.assertEqual(self._sequence(), self._sequence())

    def test_no_time_module_usage_in_source(self):
        tree = ast.parse(inspect.getsource(RL))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                self.assertNotIn("time", [a.name for a in node.names])
            elif isinstance(node, ast.ImportFrom):
                self.assertNotEqual(node.module, "time")
            elif isinstance(node, ast.Attribute) and isinstance(
                    node.value, ast.Name):
                self.assertNotIn(
                    (node.value.id, node.attr),
                    {("time", "time"), ("time", "monotonic"),
                     ("time", "perf_counter")})

    def test_no_platform_branches_in_source(self):
        tree = ast.parse(inspect.getsource(RL))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(
                    node.value, ast.Name):
                self.assertNotIn((node.value.id, node.attr),
                                 {("os", "name"), ("sys", "platform")})


class ThreadSafetyTest(unittest.TestCase):
    def test_concurrent_acquire_never_oversells(self):
        bucket = RL.TokenBucket(1, 3)
        barrier = threading.Barrier(10)
        results = []
        lock = threading.Lock()

        def worker():
            barrier.wait()
            decision = bucket.acquire(0.0, 1)
            with lock:
                results.append(decision.state)

        threads = [threading.Thread(target=worker) for _ in range(10)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(results.count(RL.STATE_GRANTED), 3)
        self.assertEqual(results.count(RL.STATE_DEFERRED), 7)


class I18nTest(unittest.TestCase):
    def test_entries_cover_every_reason_key(self):
        self.assertEqual(set(RL.I18N_ENTRIES),
                         set(RL._MESSAGE_KEYS.values()))
        self.assertEqual(set(RL.REASON_CODES), set(RL._MESSAGE_KEYS))

    def test_all_ten_languages_present(self):
        for key, item in RL.I18N_ENTRIES.items():
            self.assertEqual(set(item), set(I18N.LANGS), msg=key)
            for lang, text in item.items():
                self.assertTrue(text.strip(), msg="%s/%s" % (key, lang))

    def test_placeholders_match_across_languages(self):
        fmt = string.Formatter()
        for key, item in RL.I18N_ENTRIES.items():
            expected = None
            for lang, text in item.items():
                fields = {name for _, name, _, _ in fmt.parse(text) if name}
                if expected is None:
                    expected = fields
                self.assertEqual(fields, expected,
                                 msg="%s/%s" % (key, lang))

    def test_entry_renders_with_decision_params(self):
        fmt = string.Formatter()
        bucket_grant = RL.TokenBucket(1, 1)
        granted = bucket_grant.acquire(0.0, 1)
        deferred = bucket_grant.acquire(0.0, 1)
        window_grant = _fixed(1, 10)
        window_grant.acquire(0.0, 1)
        window_deferred = window_grant.acquire(0.0, 1)
        zero_rate = RL.TokenBucket(0, 1)
        zero_rate.acquire(0.0, 1)
        cases = [
            granted,
            deferred,
            window_deferred,
            zero_rate.acquire(1.0, 1),
            RL.TokenBucket(-1, 1).acquire(0.0, 1),
            RL.TokenBucket(1, -1).acquire(0.0, 1),
            RL.TokenBucket(1, 0).acquire(0.0, 1),
            RL.TokenBucket(1, 2).acquire(0.0, 3),
            RL.TokenBucket(1, 2).acquire(0.0, 0),
            RL.TokenBucket(1, 2).acquire(0.0, 1),
            RL.TokenBucket(1, 1).acquire("bad", 1),
        ]
        for decision in cases:
            text = RL.I18N_ENTRIES[decision.message_key]["zh"]
            fields = {name for _, name, _, _ in fmt.parse(text) if name}
            self.assertTrue(fields.issubset(set(decision.message_params)),
                            msg="%s: %r" % (decision.message_key,
                                            dict(decision.message_params)))
            self.assertTrue(text.format(**decision.message_params))

    def test_message_key_present_on_every_decision(self):
        for decision in (RL.TokenBucket(1, 1).acquire(0.0, 1),
                         _fixed(1, 10).acquire(0.0, 2)):
            self.assertTrue(decision.message_key.startswith(
                "core.rate_limiter.reason."))


def math_is_inf(value):
    """局部小工具：避免测试顶部 import math 与源码扫描口径混淆。"""
    return value is not None and value == float("inf")


if __name__ == "__main__":
    unittest.main()

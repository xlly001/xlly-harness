# -*- coding: utf-8 -*-
"""``core.metrics_aggregate`` 回归：三类指标的内存聚合与分片合并。

运行：
    python -m unittest tests.metrics_aggregate_test -v

覆盖：
  · Counter 单调递增、负增量结构化错误、合并相加、名字不一致拒绝；
  · Gauge 覆盖写、合并默认拒绝、三种显式策略、未知策略拒绝；
  · Histogram 上界闭区间命中、桶计数为 int、边界严格递增校验；
  · 两分片合并与单片等价（桶计数 + 总数 + 分位数）；
  · nearest-rank 分位数：空样本返回 None（不是 0）、单样本、不插值、
    浮点秩噪声修正、参数区间校验；
  · 所有快照可 ``json.dumps(..., allow_nan=False)``，不出现 NaN / Infinity。
"""
import json
import math
import os
import sys
import tempfile
import unittest

# 数据根隔离：被测模块纯内存，但按项目约定仍指向进程私有根。
# 这里只拼路径、不建目录，避免测试自身留下孤儿临时目录。
os.environ["XLLY_DATA"] = os.path.join(
    tempfile.gettempdir(), "xlly-metrics-aggregate-test-%d" % os.getpid()
)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import metrics_aggregate as M  # noqa: E402


def _json_ok(payload):
    """快照必须能在严格模式下序列化。

    ``allow_nan=False`` 是权威判据：payload 里只要有一个非有限 float，
    ``json.dumps`` 就直接抛 ``ValueError``，不可能写出 ``NaN`` / ``Infinity``。
    这里不再对文本做子串断言——错误兜底文案里本来就会出现「NaN/Infinity」
    这些字样，子串匹配会把说明文字误判成非法字面量。
    """
    return json.dumps(payload, allow_nan=False, sort_keys=True)


class CounterTestCase(unittest.TestCase):
    """计数器：只增不减，合并相加。"""

    def test_initial_value_and_zero_delta(self):
        counter = M.Counter("requests")
        self.assertEqual(counter.value, 0)
        self.assertEqual(counter.add(), 1)
        self.assertEqual(counter.add(0), 1)
        self.assertEqual(counter.value, 1)

    def test_add_accumulates(self):
        counter = M.Counter("requests", 5)
        counter.add(2)
        counter.add(3.5)
        self.assertEqual(counter.value, 10.5)

    def test_negative_initial_rejected(self):
        with self.assertRaises(M.MetricsValueError) as caught:
            M.Counter("requests", -1)
        self.assertEqual(caught.exception.code, "metrics.value_invalid")
        self.assertEqual(caught.exception.detail["field"], "initial")

    def test_negative_delta_raises_structured_error(self):
        counter = M.Counter("requests", 4)
        with self.assertRaises(M.NegativeCounterDelta) as caught:
            counter.add(-1)
        error = caught.exception
        self.assertEqual(error.code, "metrics.counter.negative_delta")
        self.assertEqual(error.message_key, "metrics.err.counter_negative_delta")
        self.assertEqual(error.detail["name"], "requests")
        self.assertEqual(error.detail["delta"], -1)
        self.assertEqual(error.detail["current"], 4)
        # 拒绝后状态不变：失败不能留下一半的累加。
        self.assertEqual(counter.value, 4)

    def test_non_numeric_delta_rejected(self):
        counter = M.Counter("requests")
        for bad in ("1", None, True, [], {}):
            with self.subTest(bad=bad):
                with self.assertRaises(M.MetricsValueError) as caught:
                    counter.add(bad)
                self.assertEqual(caught.exception.detail["field"], "delta")
        self.assertEqual(counter.value, 0)

    def test_non_finite_delta_rejected(self):
        counter = M.Counter("requests")
        for bad in (float("inf"), float("-inf"), float("nan")):
            with self.subTest(bad=bad):
                with self.assertRaises(M.MetricsValueError):
                    counter.add(bad)
        self.assertEqual(counter.value, 0)

    def test_float_overflow_rejected(self):
        counter = M.Counter("bytes")
        counter.add(1e308)
        with self.assertRaises(M.MetricsValueError) as caught:
            counter.add(1e308)
        self.assertEqual(caught.exception.detail["field"], "value")
        self.assertTrue(math.isfinite(counter.value))

    def test_merge_sums_two_shards(self):
        left = M.Counter("requests")
        left.add(3)
        right = M.Counter("requests")
        right.add(4)
        merged = left.merge(right)
        self.assertEqual(merged.value, 7)
        # 入参保持不变：merge 返回新对象。
        self.assertEqual(left.value, 3)
        self.assertEqual(right.value, 4)
        self.assertIsNot(merged, left)

    def test_merge_name_mismatch_rejected(self):
        with self.assertRaises(M.MetricsNameMismatch) as caught:
            M.Counter("a").merge(M.Counter("b"))
        self.assertEqual(caught.exception.code, "metrics.name_mismatch")
        self.assertEqual(caught.exception.detail["left"], "a")
        self.assertEqual(caught.exception.detail["right"], "b")

    def test_merge_wrong_type_rejected(self):
        with self.assertRaises(M.MetricsValueError) as caught:
            M.Counter("a").merge(M.Gauge("a", 1))
        self.assertEqual(caught.exception.detail["field"], "other")

    def test_snapshot_is_json_safe(self):
        counter = M.Counter("requests")
        counter.add(2)
        payload = counter.snapshot()
        self.assertEqual(
            payload, {"kind": "counter", "name": "requests", "value": 2})
        self.assertEqual(json.loads(_json_ok(payload)), payload)

    def test_empty_name_rejected(self):
        for bad in ("", "   ", None, 123):
            with self.subTest(bad=bad):
                with self.assertRaises(M.MetricsValueError):
                    M.Counter(bad)


class GaugeTestCase(unittest.TestCase):
    """仪表：覆盖写；合并必须显式给策略。"""

    def test_set_overwrites(self):
        gauge = M.Gauge("cpu", 0.5)
        self.assertEqual(gauge.value, 0.5)
        self.assertEqual(gauge.set(0.9), 0.9)
        self.assertEqual(gauge.value, 0.9)

    def test_merge_without_policy_is_rejected(self):
        left = M.Gauge("cpu", 0.2)
        right = M.Gauge("cpu", 0.8)
        with self.assertRaises(M.GaugeMergePolicyRequired) as caught:
            left.merge(right)
        error = caught.exception
        self.assertEqual(error.code, "metrics.gauge.policy_required")
        self.assertEqual(error.message_key, "metrics.err.gauge_policy_required")
        self.assertEqual(error.detail["left"], 0.2)
        self.assertEqual(error.detail["right"], 0.8)
        self.assertEqual(
            tuple(error.detail["policies"]), M.GAUGE_MERGE_POLICIES)

    def test_merge_take_left(self):
        merged = M.Gauge("cpu", 0.2).merge(M.Gauge("cpu", 0.8),
                                           policy=M.POLICY_TAKE_LEFT)
        self.assertEqual(merged.value, 0.2)

    def test_merge_take_right(self):
        merged = M.Gauge("cpu", 0.2).merge(M.Gauge("cpu", 0.8),
                                           policy=M.POLICY_TAKE_RIGHT)
        self.assertEqual(merged.value, 0.8)

    def test_merge_max(self):
        merged = M.Gauge("cpu", 0.2).merge(M.Gauge("cpu", 0.8),
                                           policy=M.POLICY_MAX)
        self.assertEqual(merged.value, 0.8)
        # max 与合并方向无关。
        reverse = M.Gauge("cpu", 0.8).merge(M.Gauge("cpu", 0.2),
                                            policy=M.POLICY_MAX)
        self.assertEqual(reverse.value, 0.8)

    def test_merge_unknown_policy_rejected(self):
        with self.assertRaises(M.GaugeMergePolicyUnknown) as caught:
            M.Gauge("cpu", 0.2).merge(M.Gauge("cpu", 0.8), policy="last_wins")
        error = caught.exception
        self.assertEqual(error.code, "metrics.gauge.policy_unknown")
        self.assertIn("last_wins", error.detail["policy"])
        self.assertEqual(
            tuple(error.detail["policies"]), M.GAUGE_MERGE_POLICIES)

    def test_merge_does_not_mutate_inputs(self):
        left = M.Gauge("cpu", 0.2)
        right = M.Gauge("cpu", 0.8)
        merged = left.merge(right, policy=M.POLICY_TAKE_RIGHT)
        self.assertEqual((left.value, right.value), (0.2, 0.8))
        self.assertIsNot(merged, right)

    def test_non_finite_value_rejected(self):
        for bad in (float("inf"), float("-inf"), float("nan")):
            with self.subTest(bad=bad):
                with self.assertRaises(M.MetricsValueError):
                    M.Gauge("cpu", bad)
        gauge = M.Gauge("cpu", 0)
        with self.assertRaises(M.MetricsValueError):
            gauge.set(float("nan"))
        self.assertEqual(gauge.value, 0)

    def test_merge_name_mismatch_rejected(self):
        with self.assertRaises(M.MetricsNameMismatch):
            M.Gauge("a", 0).merge(M.Gauge("b", 1), policy=M.POLICY_MAX)

    def test_snapshot_is_json_safe(self):
        payload = M.Gauge("cpu", 0.25).snapshot()
        self.assertEqual(payload, {"kind": "gauge", "name": "cpu", "value": 0.25})
        self.assertEqual(json.loads(_json_ok(payload)), payload)


class HistogramBucketTestCase(unittest.TestCase):
    """直方图：上界闭区间分桶、边界校验、按桶合并。"""

    def test_boundary_hit_lands_in_upper_closed_bucket(self):
        hist = M.Histogram("latency", [1, 2, 3])
        self.assertEqual(hist.observe(0.5), 0)
        self.assertEqual(hist.observe(1), 0)  # 恰好命中上界 1，留在第 0 桶
        self.assertEqual(hist.observe(2), 1)  # 恰好命中 2，进第 1 桶
        self.assertEqual(hist.observe(3), 2)
        self.assertEqual(hist.observe(4), 3)  # 越过最后边界，进兜底桶
        self.assertEqual(hist.counts, (2, 1, 1, 1))
        self.assertEqual(hist.count, 5)

    def test_counts_are_int(self):
        hist = M.Histogram("latency", [1])
        hist.observe(0.1)
        hist.observe(10)
        for value in hist.counts:
            self.assertIsInstance(value, int)
        self.assertIsInstance(hist.count, int)

    def test_empty_bounds_have_single_catchall_bucket(self):
        hist = M.Histogram("latency", [])
        self.assertEqual(hist.observe(5), 0)
        self.assertEqual(hist.counts, (1,))

    def test_non_monotonic_bounds_rejected(self):
        with self.assertRaises(M.BucketBoundsInvalid) as caught:
            M.Histogram("latency", [1, 3, 2])
        error = caught.exception
        self.assertEqual(error.code, "metrics.histogram.bounds_invalid")
        self.assertEqual(error.message_key, "metrics.err.bounds_invalid")
        self.assertEqual(error.detail["index"], 2)
        self.assertEqual(error.detail["previous"], 3)
        self.assertEqual(error.detail["current"], 2)

    def test_duplicate_bounds_rejected(self):
        with self.assertRaises(M.BucketBoundsInvalid) as caught:
            M.Histogram("latency", [1, 1])
        self.assertEqual(caught.exception.detail["index"], 1)

    def test_non_finite_or_non_numeric_bounds_rejected(self):
        for bad_bounds in ([1, float("inf")], [float("nan")], [1, "2"], [True]):
            with self.subTest(bad_bounds=bad_bounds):
                with self.assertRaises(M.BucketBoundsInvalid):
                    M.Histogram("latency", bad_bounds)

    def test_non_iterable_bounds_rejected(self):
        with self.assertRaises(M.BucketBoundsInvalid) as caught:
            M.Histogram("latency", 5)
        self.assertEqual(caught.exception.detail["index"], -1)

    def test_merge_adds_per_bucket_and_equals_single_shard(self):
        shard_a = M.Histogram("latency", [1, 2, 3])
        for value in (0.1, 0.5, 2.5):
            shard_a.observe(value)
        shard_b = M.Histogram("latency", [1, 2, 3])
        for value in (1.5, 9):
            shard_b.observe(value)

        merged = shard_a.merge(shard_b)

        single = M.Histogram("latency", [1, 2, 3])
        for value in (0.1, 0.5, 2.5, 1.5, 9):
            single.observe(value)

        self.assertEqual(merged.snapshot(), single.snapshot())
        self.assertEqual(merged.counts, single.counts)
        self.assertEqual(merged.count, single.count)
        for q in (0.1, 0.25, 0.5, 0.9, 1.0):
            with self.subTest(q=q):
                self.assertEqual(merged.quantile(q), single.quantile(q))

    def test_merge_bounds_mismatch_rejected(self):
        left = M.Histogram("latency", [1, 2])
        right = M.Histogram("latency", [1, 3])
        with self.assertRaises(M.BucketBoundsMismatch) as caught:
            left.merge(right)
        error = caught.exception
        self.assertEqual(error.code, "metrics.histogram.bounds_mismatch")
        self.assertEqual(error.detail["left"], [1, 2])
        self.assertEqual(error.detail["right"], [1, 3])

    def test_merge_name_mismatch_rejected(self):
        with self.assertRaises(M.MetricsNameMismatch):
            M.Histogram("a", [1]).merge(M.Histogram("b", [1]))

    def test_merge_does_not_mutate_inputs(self):
        left = M.Histogram("latency", [1])
        left.observe(0.5)
        right = M.Histogram("latency", [1])
        right.observe(2)
        before = (left.snapshot(), right.snapshot())
        left.merge(right)
        self.assertEqual((left.snapshot(), right.snapshot()), before)

    def test_snapshot_shape_and_json_safe(self):
        hist = M.Histogram("latency", [1, 2])
        hist.observe(0.5)
        hist.observe(3)
        payload = hist.snapshot()
        self.assertEqual(payload["kind"], "histogram")
        self.assertEqual(payload["bounds"], [1, 2])
        self.assertEqual(payload["counts"], [1, 0, 1])
        self.assertEqual(payload["count"], 2)
        self.assertEqual(len(payload["counts"]), len(payload["bounds"]) + 1)
        self.assertEqual(json.loads(_json_ok(payload)), payload)


class QuantileTestCase(unittest.TestCase):
    """最近秩分位数：不插值，空样本为 None。"""

    def test_empty_samples_return_none_not_zero(self):
        hist = M.Histogram("latency", [1])
        self.assertIsNone(hist.quantile(0.5))
        self.assertIsNone(M.nearest_rank([], 0.9))
        # 「样本数为 0」与「分位数为 0」是两件事：前者是 None，后者是真实读数。
        self.assertEqual(hist.count, 0)
        hist.observe(0)
        self.assertEqual(hist.quantile(0.5), 0)

    def test_single_sample(self):
        for q in (0.0001, 0.5, 1.0):
            with self.subTest(q=q):
                self.assertEqual(M.nearest_rank([42], q), 42)

    def test_nearest_rank_does_not_interpolate(self):
        # 线性插值会给出 15，但 15 从未被观测到。
        self.assertEqual(M.nearest_rank([10, 20], 0.5), 10)
        self.assertNotEqual(M.nearest_rank([10, 20], 0.5), 15)
        self.assertEqual(M.nearest_rank([10, 20], 0.51), 20)
        self.assertEqual(M.nearest_rank([10, 20, 30, 40], 0.5), 20)

    def test_rank_one_is_min_and_last_rank_is_max(self):
        values = [5, 1, 9, 3]
        self.assertEqual(M.nearest_rank(values, 0.01), 1)
        self.assertEqual(M.nearest_rank(values, 1.0), 9)
        # 不修改入参顺序。
        self.assertEqual(values, [5, 1, 9, 3])

    def test_float_rank_noise_does_not_inflate_rank(self):
        # 0.07 * 100 = 7.000000000000001，直接 ceil 会多报一个更大的读数。
        values = list(range(1, 101))
        self.assertEqual(M.nearest_rank(values, 0.07), 7)
        self.assertEqual(M.nearest_rank(values, 0.95), 95)

    def test_invalid_q_rejected(self):
        for bad in (0, -0.1, 1.0001, float("nan"), float("inf"), True, "0.5"):
            with self.subTest(bad=bad):
                with self.assertRaises(M.QuantileRangeError) as caught:
                    M.nearest_rank([1, 2], bad)
                self.assertEqual(
                    caught.exception.code,
                    "metrics.histogram.quantile_range",
                )

    def test_quantile_does_not_mutate_samples(self):
        hist = M.Histogram("latency", [1])
        for value in (3, 1, 2):
            hist.observe(value)
        before = hist.snapshot()
        self.assertEqual(hist.quantile(1.0), 3)
        self.assertEqual(hist.quantile(0.01), 1)
        self.assertEqual(hist.snapshot(), before)


class JsonSafetyTestCase(unittest.TestCase):
    """汇总对象（含合并结果）可直接 json.dumps，禁止 NaN / Infinity。"""

    def test_merged_snapshots_are_strict_json(self):
        counter = M.Counter("requests")
        counter.add(3)
        counter_merged = counter.merge(M.Counter("requests"))

        gauge_left = M.Gauge("cpu", 0.2)
        gauge_right = M.Gauge("cpu", 0.8)
        gauge_merged = gauge_left.merge(gauge_right, policy=M.POLICY_MAX)

        hist_left = M.Histogram("latency", [0.1, 1.0])
        hist_left.observe(0.05)
        hist_right = M.Histogram("latency", [0.1, 1.0])
        hist_right.observe(2.0)
        hist_merged = hist_left.merge(hist_right)

        for metric in (counter, counter_merged, gauge_left, gauge_merged,
                       hist_left, hist_merged):
            with self.subTest(kind=metric.kind, name=metric.name):
                payload = metric.snapshot()
                decoded = json.loads(_json_ok(payload))
                self.assertEqual(decoded, payload)
                if metric.kind == "histogram":
                    self.assertEqual(sum(payload["counts"]), payload["count"])

    def test_error_to_dict_is_json_safe(self):
        with self.assertRaises(M.NegativeCounterDelta) as caught:
            M.Counter("requests").add(-2.5)
        payload = caught.exception.to_dict()
        self.assertEqual(payload["code"], "metrics.counter.negative_delta")
        self.assertEqual(payload["message_key"],
                         "metrics.err.counter_negative_delta")
        self.assertEqual(payload["delta"], -2.5)
        self.assertEqual(json.loads(_json_ok(payload)), payload)

    def test_non_finite_error_detail_does_not_leak_nan(self):
        with self.assertRaises(M.MetricsValueError) as caught:
            M.Gauge("cpu", float("nan"))
        payload = caught.exception.to_dict()
        # detail 里落的是 repr 字符串，不是 NaN 字面量。
        self.assertIsInstance(payload["value_repr"], str)
        self.assertEqual(json.loads(_json_ok(payload)), payload)


if __name__ == "__main__":
    unittest.main()

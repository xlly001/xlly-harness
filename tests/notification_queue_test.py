# -*- coding: utf-8 -*-
"""``core/notification_queue`` 回归测试。

运行：
    python tests/notification_queue_test.py -v

覆盖（逐条对应本批任务书）：
  A. 构造与参数校验：容量、去重窗口、优先级、时间戳、载荷、去重键、limit；
  B. 优先级：高 -> 普通 -> 低出队，同优先级严格 FIFO，drain 与 peek 同序；
  C. 容量：满时淘汰「最低优先级里最旧」，同级淘汰最旧，size 永不超过容量，
     dropped 逐次累加且被淘汰条目经 ``EnqueueResult.evicted`` 显式交还；
  D. 去重：窗口内合并（count/first_ts/last_ts）、窗口右端闭区间、窗口外新建
     并改指新条目、``dedupe_window=0`` 不合并（0 不是永远合并）、负窗口不合并、
     空键不合并、时钟回拨不合并、被淘汰的键不再合并；
  E. 副本：空 drain 返回 ``[]`` 而非 None、drain 后 size 归零、累计计数不归零、
     peek 不清空、返回列表与 payload 深拷贝不可穿透、快照不可变；
  F. 纯内存：模块源码不含时钟/IO/打印/平台分支。

本文件只测单个新模块，不接真实事件总线与真实时钟；``XLLY_DATA`` 在导入前
钉到独立临时目录，结束即删。
"""
import dataclasses
import inspect
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402,F401  （确保仓库根在 sys.path）

_BOOT = tempfile.mkdtemp(prefix="xlly-notification-queue-test-")
os.environ["XLLY_DATA"] = _BOOT

from xlly_harness.core import notification_queue as C  # noqa: E402


def tearDownModule():
    shutil.rmtree(_BOOT, ignore_errors=True)


class ConfigValidationTest(unittest.TestCase):
    """A. 构造参数与入队参数必须是显式报错，不做静默降级。"""

    def test_capacity_must_be_positive_int(self):
        for bad in (0, -1, True, "3", 2.5, None):
            with self.assertRaises(C.NotificationQueueError):
                C.NotificationQueue(bad)
        self.assertEqual(C.NotificationQueue(1).capacity, 1)

    def test_dedupe_window_validation(self):
        for bad in ("abc", None, float("nan"), float("inf"), True):
            with self.assertRaises(C.NotificationQueueError):
                C.NotificationQueue(2, dedupe_window=bad)
        self.assertEqual(C.NotificationQueue(2, dedupe_window=0).dedupe_window, 0.0)
        self.assertEqual(C.NotificationQueue(2, dedupe_window=-5).dedupe_window, -5.0)

    def test_priority_validation_and_normalization(self):
        queue = C.NotificationQueue(4)
        for bad in ("urgent", "", None, 1):
            with self.assertRaises(C.NotificationQueueError):
                queue.enqueue(bad, now=0.0)
        got = queue.enqueue(" HIGH ", now=0.0).notification
        self.assertEqual(got.priority, C.PRIORITY_HIGH)

    def test_now_validation(self):
        queue = C.NotificationQueue(4)
        for bad in (None, "1.0", float("nan"), float("inf"), True):
            with self.assertRaises(C.NotificationQueueError):
                queue.enqueue("normal", now=bad)

    def test_payload_validation(self):
        queue = C.NotificationQueue(4)
        for bad in ([], "x", 3, object()):
            with self.assertRaises(C.NotificationQueueError):
                queue.enqueue("normal", bad, now=0.0)
        self.assertEqual(queue.enqueue("normal", None, now=0.0).notification.payload, {})

    def test_dedupe_key_validation(self):
        queue = C.NotificationQueue(4, dedupe_window=100)
        for bad in (1, b"k", object()):
            with self.assertRaises(C.NotificationQueueError):
                queue.enqueue("normal", now=0.0, dedupe_key=bad)
        # None 与纯空白都归一为空键（空键不去重），不报错
        queue.enqueue("normal", now=0.0, dedupe_key=None)
        queue.enqueue("normal", now=0.0, dedupe_key="   ")
        self.assertEqual(len(queue), 2)

    def test_peek_limit_validation(self):
        queue = C.NotificationQueue(4)
        queue.enqueue("normal", now=0.0)
        for bad in (0, -1, True, "2"):
            with self.assertRaises(C.NotificationQueueError):
                queue.peek(limit=bad)
        self.assertEqual(len(queue.peek(limit=None)), 1)
        self.assertEqual(len(queue.peek(limit=1)), 1)


class PriorityOrderTest(unittest.TestCase):
    """B. 高 -> 普通 -> 低；同优先级严格 FIFO。"""

    def test_peek_orders_by_priority_then_fifo(self):
        queue = C.NotificationQueue(10)
        queue.enqueue("low", {"n": "l1"}, now=1.0)
        queue.enqueue("normal", {"n": "m1"}, now=2.0)
        queue.enqueue("high", {"n": "h1"}, now=3.0)
        queue.enqueue("low", {"n": "l2"}, now=4.0)
        queue.enqueue("normal", {"n": "m2"}, now=5.0)
        names = [item.payload["n"] for item in queue.peek()]
        self.assertEqual(names, ["h1", "m1", "m2", "l1", "l2"])

    def test_same_priority_is_strict_fifo(self):
        queue = C.NotificationQueue(10)
        for index in range(3):
            queue.enqueue("normal", {"i": index}, now=float(index))
        got = queue.peek()
        self.assertEqual([item.payload["i"] for item in got], [0, 1, 2])
        self.assertEqual([item.seq for item in got], [1, 2, 3])
        self.assertEqual([item.notification_id for item in got],
                         ["nq-1", "nq-2", "nq-3"])

    def test_drain_order_matches_peek(self):
        queue = C.NotificationQueue(10)
        queue.enqueue("normal", {"n": "n1"}, now=1.0)
        queue.enqueue("high", {"n": "h1"}, now=2.0)
        queue.enqueue("low", {"n": "l1"}, now=3.0)
        peeked = [item.payload["n"] for item in queue.peek()]
        drained = [item.payload["n"] for item in queue.drain()]
        self.assertEqual(drained, peeked)
        self.assertEqual(drained, ["h1", "n1", "l1"])

    def test_merge_keeps_original_position(self):
        queue = C.NotificationQueue(10, dedupe_window=10)
        queue.enqueue("normal", {"n": "a"}, now=0.0, dedupe_key="k")
        queue.enqueue("normal", {"n": "b"}, now=1.0)
        queue.enqueue("normal", {"n": "a2"}, now=2.0, dedupe_key="k")
        got = queue.peek()
        self.assertEqual([item.payload["n"] for item in got], ["a", "b"])
        self.assertEqual(got[0].count, 2)
        self.assertEqual(len(queue), 2)


class CapacityEvictionTest(unittest.TestCase):
    """C. 有界淘汰：最低优先级里最旧的一条，dropped 显式计数。"""

    def test_overflow_evicts_oldest_of_lowest_priority(self):
        queue = C.NotificationQueue(2)
        first = queue.enqueue("low", {"n": "low-old"}, now=1.0).notification
        queue.enqueue("normal", {"n": "normal"}, now=2.0)
        result = queue.enqueue("normal", {"n": "normal-2"}, now=3.0)
        self.assertIsNotNone(result.evicted)
        self.assertEqual(result.evicted.payload["n"], "low-old")
        self.assertEqual(result.evicted.notification_id, first.notification_id)
        self.assertEqual(queue.snapshot().dropped, 1)
        self.assertEqual(len(queue), 2)

    def test_low_evicted_before_older_normal(self):
        queue = C.NotificationQueue(2)
        queue.enqueue("normal", {"n": "normal-old"}, now=1.0)
        queue.enqueue("low", {"n": "low-new"}, now=2.0)
        result = queue.enqueue("high", {"n": "high"}, now=3.0)
        self.assertEqual(result.evicted.payload["n"], "low-new")
        names = [item.payload["n"] for item in queue.peek()]
        self.assertIn("normal-old", names)
        self.assertNotIn("low-new", names)

    def test_same_priority_overflow_evicts_oldest(self):
        queue = C.NotificationQueue(2)
        queue.enqueue("low", {"i": 1}, now=1.0)
        queue.enqueue("low", {"i": 2}, now=2.0)
        result = queue.enqueue("low", {"i": 3}, now=3.0)
        self.assertEqual(result.evicted.payload["i"], 1)
        self.assertEqual([item.payload["i"] for item in queue.peek()], [2, 3])

    def test_size_never_exceeds_capacity(self):
        queue = C.NotificationQueue(3)
        for index in range(50):
            queue.enqueue("normal", {"i": index}, now=float(index))
            self.assertLessEqual(len(queue), 3)
        stats = queue.snapshot()
        self.assertEqual(stats.size, 3)
        self.assertEqual(stats.dropped, 47)

    def test_no_eviction_when_not_full(self):
        queue = C.NotificationQueue(3)
        self.assertIsNone(queue.enqueue("low", now=0.0).evicted)
        self.assertIsNone(queue.enqueue("low", now=1.0).evicted)
        self.assertIsNone(queue.enqueue("low", now=2.0).evicted)
        self.assertEqual(queue.snapshot().dropped, 0)


class DedupeTest(unittest.TestCase):
    """D. 去重窗口内合并、窗口外新建；0/负窗口不合并。"""

    def test_merge_within_window_accumulates_count(self):
        queue = C.NotificationQueue(5, dedupe_window=10)
        first = queue.enqueue("normal", {"v": 1}, now=100.0, dedupe_key="k")
        second = queue.enqueue("normal", {"v": 2}, now=105.0, dedupe_key="k")
        self.assertFalse(first.merged)
        self.assertTrue(second.merged)
        got = second.notification
        self.assertEqual(got.notification_id, first.notification.notification_id)
        self.assertEqual(got.count, 2)
        self.assertEqual(got.first_ts, 100.0)
        self.assertEqual(got.last_ts, 105.0)
        self.assertEqual(got.payload["v"], 1)   # 合并保留首次载荷
        self.assertEqual(len(queue), 1)
        self.assertEqual(queue.snapshot().merged, 1)

    def test_window_right_edge_is_inclusive(self):
        queue = C.NotificationQueue(5, dedupe_window=10)
        queue.enqueue("normal", now=100.0, dedupe_key="k")
        at_edge = queue.enqueue("normal", now=110.0, dedupe_key="k")
        self.assertTrue(at_edge.merged)
        self.assertEqual(at_edge.notification.count, 2)

    def test_outside_window_creates_new_and_reindexes(self):
        queue = C.NotificationQueue(5, dedupe_window=10)
        queue.enqueue("normal", {"n": "old"}, now=0.0, dedupe_key="k")
        second = queue.enqueue("normal", {"n": "new"}, now=11.0, dedupe_key="k")
        self.assertFalse(second.merged)
        self.assertEqual(len(queue), 2)
        third = queue.enqueue("normal", {"n": "new2"}, now=12.0, dedupe_key="k")
        self.assertTrue(third.merged)
        self.assertEqual(third.notification.payload["n"], "new")
        self.assertEqual(third.notification.count, 2)
        self.assertEqual(len(queue), 2)

    def test_zero_window_never_merges(self):
        queue = C.NotificationQueue(5, dedupe_window=0)
        queue.enqueue("normal", now=1.0, dedupe_key="k")
        result = queue.enqueue("normal", now=1.0, dedupe_key="k")
        self.assertFalse(result.merged)
        self.assertEqual(len(queue), 2)
        self.assertEqual(queue.snapshot().merged, 0)

    def test_negative_window_never_merges(self):
        queue = C.NotificationQueue(5, dedupe_window=-1)
        queue.enqueue("normal", now=1.0, dedupe_key="k")
        result = queue.enqueue("normal", now=1.0, dedupe_key="k")
        self.assertFalse(result.merged)
        self.assertEqual(len(queue), 2)

    def test_empty_dedupe_key_never_merges(self):
        queue = C.NotificationQueue(5, dedupe_window=100)
        queue.enqueue("normal", now=0.0, dedupe_key="")
        queue.enqueue("normal", now=0.0, dedupe_key="")
        queue.enqueue("normal", now=0.0, dedupe_key="   ")
        self.assertEqual(len(queue), 3)
        self.assertEqual(queue.snapshot().merged, 0)

    def test_backwards_clock_is_outside_window(self):
        queue = C.NotificationQueue(5, dedupe_window=10)
        queue.enqueue("normal", now=100.0, dedupe_key="k")
        result = queue.enqueue("normal", now=99.0, dedupe_key="k")
        self.assertFalse(result.merged)
        self.assertEqual(len(queue), 2)

    def test_evicted_key_does_not_merge_later(self):
        queue = C.NotificationQueue(1, dedupe_window=100)
        queue.enqueue("normal", {"n": "a"}, now=0.0, dedupe_key="k")
        out = queue.enqueue("normal", {"n": "b"}, now=1.0)
        self.assertEqual(out.evicted.payload["n"], "a")
        result = queue.enqueue("normal", {"n": "c"}, now=2.0, dedupe_key="k")
        self.assertFalse(result.merged)
        self.assertEqual(result.notification.count, 1)

    def test_dropped_and_merged_are_independent(self):
        queue = C.NotificationQueue(1, dedupe_window=100)
        queue.enqueue("normal", {"n": "a"}, now=0.0, dedupe_key="a")
        queue.enqueue("normal", {"n": "a2"}, now=1.0, dedupe_key="a")
        queue.enqueue("normal", {"n": "c"}, now=2.0)
        stats = queue.snapshot()
        self.assertEqual(stats.size, 1)
        self.assertEqual(stats.merged, 1)
        self.assertEqual(stats.dropped, 1)
        self.assertEqual(stats.capacity, 1)


class DrainPeekCopyTest(unittest.TestCase):
    """E. 空 drain 返回 []、drain 后 size 归零、返回副本不可穿透。"""

    def test_empty_drain_returns_list_not_none(self):
        queue = C.NotificationQueue(2)
        out = queue.drain()
        self.assertIsInstance(out, list)
        self.assertIsNotNone(out)
        self.assertEqual(out, [])

    def test_drain_clears_size_but_keeps_cumulative_counters(self):
        queue = C.NotificationQueue(2, dedupe_window=10)
        queue.enqueue("normal", now=0.0, dedupe_key="k")
        queue.enqueue("normal", now=1.0, dedupe_key="k")   # merged=1
        queue.enqueue("normal", now=2.0)                   # size=2
        queue.enqueue("normal", now=3.0)                   # 淘汰 seq1 -> dropped=1
        drained = queue.drain()
        self.assertEqual(len(drained), 2)
        self.assertEqual(len(queue), 0)
        stats = queue.snapshot()
        self.assertEqual(stats.size, 0)
        self.assertEqual(stats.dropped, 1)
        self.assertEqual(stats.merged, 1)
        self.assertEqual(queue.drain(), [])

    def test_peek_does_not_clear(self):
        queue = C.NotificationQueue(4)
        queue.enqueue("normal", now=0.0)
        queue.enqueue("normal", now=1.0)
        self.assertEqual(len(queue.peek()), 2)
        self.assertEqual(len(queue.peek()), 2)
        self.assertEqual(len(queue), 2)

    def test_returned_list_is_a_copy(self):
        queue = C.NotificationQueue(4)
        queue.enqueue("normal", now=0.0)
        queue.enqueue("normal", now=1.0)
        peeked = queue.peek()
        peeked.append("external")
        peeked.pop(0)
        self.assertEqual(len(queue), 2)
        self.assertEqual(len(queue.peek()), 2)

    def test_payload_is_deep_copied_both_ways(self):
        queue = C.NotificationQueue(4)
        nested = {"tags": ["a"], "meta": {"n": 1}}
        queue.enqueue("normal", nested, now=0.0)
        nested["tags"].append("mutated-after-enqueue")
        first = queue.peek()[0]
        self.assertEqual(first.payload["tags"], ["a"])
        first.payload["tags"].append("mutated-by-caller")
        first.payload["meta"]["n"] = 99
        again = queue.peek()[0]
        self.assertEqual(again.payload["tags"], ["a"])
        self.assertEqual(again.payload["meta"]["n"], 1)

    def test_notification_snapshot_is_frozen(self):
        queue = C.NotificationQueue(2)
        queue.enqueue("normal", now=0.0)
        got = queue.peek()[0]
        with self.assertRaises(dataclasses.FrozenInstanceError):
            got.count = 5

    def test_snapshot_is_a_point_in_time_value(self):
        queue = C.NotificationQueue(2)
        before = queue.snapshot()
        queue.enqueue("normal", now=0.0)
        self.assertEqual(before.size, 0)
        self.assertEqual(queue.snapshot().size, 1)

    def test_snapshot_exposes_three_independent_counters(self):
        queue = C.NotificationQueue(2)
        queue.enqueue("normal", now=0.0)
        stats = queue.snapshot()
        self.assertEqual((stats.size, stats.dropped, stats.merged), (1, 0, 0))
        data = stats.as_dict()
        for key in ("size", "dropped", "merged", "capacity", "schema"):
            self.assertIn(key, data)
        self.assertEqual(data["schema"], C.SCHEMA)

    def test_stats_describe_renders_placeholders(self):
        stats = C.QueueStats(size=1, dropped=2, merged=3, capacity=4)
        text = stats.describe()
        self.assertIn("1/4", text)
        self.assertIn("2", text)
        self.assertIn("3", text)


class PurityTest(unittest.TestCase):
    """F. 纯内存、无平台分支：源码级检查。"""

    def test_module_has_no_clock_io_or_print(self):
        source = inspect.getsource(C)
        for marker in ("import time", "time.time", "datetime.now", "print(", "open("):
            self.assertNotIn(marker, source)

    def test_module_has_no_platform_branches(self):
        source = inspect.getsource(C)
        self.assertNotIn("os.name", source)
        self.assertNotIn("sys.platform", source)


if __name__ == "__main__":
    unittest.main(verbosity=2)

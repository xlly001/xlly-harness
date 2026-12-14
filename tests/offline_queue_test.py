# -*- coding: utf-8 -*-
"""offline_queue 回归：显式协同结果 + 持久化 + 幂等重放 + 三类不重放原因。

运行：
    python -m unittest tests.offline_queue_test -v
    python tests/offline_queue_test.py

覆盖：
  · 协同端不可达 / 无通道 -> collaborated=False + reason，本机单跑不谎报；
  · 协同端成功 -> collaborated=True，且不产生离线条目；
  · JSONL 持久化：新实例能按入队顺序读到未重放条目；
  · 重放幂等：第二次重放不再调用执行器；
  · 过期 / 能力变化 / 用户取消 -> 逐条给出稳定 reason，不静默消失；
  · 同幂等键第二条不重复执行；
  · 坏行容忍且计数；写盘失败显式上报（queued=False，不假装入队）；
  · 完整演练：入队 3 条 -> 恢复重放 -> 第 2 条因过期被丢弃。

只读被测模块；数据根与队列路径全部指向临时目录。
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

_TMP = tempfile.TemporaryDirectory(prefix="xlly-offline-queue-test-")
os.environ["XLLY_DATA"] = _TMP.name
os.environ["XLLY_LANG"] = "zh"

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import offline_queue as OQ  # noqa: E402

NOW = 1_700_000_000.0


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="xlly-oq-case-")
        self.path = os.path.join(self.tmp.name, "queue.jsonl")
        self.clock = {"t": NOW}
        self.queue = OQ.OfflineQueue(self.path, clock=lambda: self.clock["t"])

    def tearDown(self):
        self.tmp.cleanup()

    def _local(self, text):
        return "local:" + str(text)

    def _boom(self, _peer, _prompt):
        raise OSError("connect refused")


class CollaborationDegradeTest(_Base):
    def test_01_unreachable_degrades_with_explicit_false(self):
        out = OQ.run_with_fallback(
            "t1", "hello", delegate=self._boom, peer="peer-a",
            local_run=self._local, queue=self.queue, ttl=3600, now=NOW)

        self.assertFalse(out.collaborated)
        self.assertTrue(out.degraded)
        self.assertEqual(out.where, "local")
        self.assertEqual(out.result, "local:hello")
        self.assertTrue(out.reason)
        self.assertIn("connect refused", out.reason)
        self.assertTrue(out.queued)
        self.assertIn("未协同成功", out.notice)
        self.assertEqual(len(self.queue.snapshot(now=NOW)), 1)

    def test_02_no_channel_degrades_without_pretending(self):
        out = OQ.run_with_fallback(
            "t2", "hello", delegate=None, local_run=self._local,
            queue=self.queue, now=NOW)

        self.assertFalse(out.collaborated)
        self.assertTrue(out.degraded)
        self.assertTrue(out.queued)
        self.assertTrue(out.reason)

    def test_03_success_is_collaborated_true_and_not_queued(self):
        def _ok(peer, prompt):
            return "%s:%s" % (peer, prompt)

        out = OQ.run_with_fallback(
            "t3", "hello", delegate=_ok, peer="peer-b",
            local_run=self._local, queue=self.queue, now=NOW)

        self.assertTrue(out.collaborated)
        self.assertFalse(out.degraded)
        self.assertFalse(out.queued)
        self.assertEqual(out.where, "peer:peer-b")
        self.assertEqual(out.result, "peer-b:hello")
        self.assertEqual(self.queue.snapshot(now=NOW), [])


class QueuePersistenceTest(_Base):
    def test_10_new_instance_reads_entries_in_order(self):
        self.queue.enqueue("a", "A", ttl=3600, now=NOW)
        self.queue.enqueue("b", "B", ttl=3600, now=NOW)
        self.queue.enqueue("c", "C", ttl=3600, now=NOW)

        reader = OQ.OfflineQueue(self.path, clock=lambda: NOW)
        snap = reader.snapshot(now=NOW)

        self.assertEqual([e.task_id for e in snap], ["a", "b", "c"])
        self.assertEqual([e.seq for e in snap], [1, 2, 3])
        self.assertTrue(all(e.status == OQ.STATUS_QUEUED for e in snap))
        self.assertEqual(reader.summary(now=NOW)["counts"][OQ.STATUS_QUEUED], 3)

    def test_11_corrupt_line_skipped_and_counted(self):
        self.queue.enqueue("a", "A", ttl=3600, now=NOW)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write("{not-json\n")
        self.queue.enqueue("b", "B", ttl=3600, now=NOW)

        summary = self.queue.summary(now=NOW)
        self.assertEqual(summary["total"], 2)
        self.assertGreaterEqual(summary["skipped_lines"], 1)


class ReplayTest(_Base):
    def test_20_replay_is_idempotent(self):
        self.queue.enqueue("a", "A", ttl=3600, now=NOW)
        calls = []

        def _run(entry):
            calls.append(entry.task_id)
            return "done:" + entry.task_id

        first = self.queue.replay(_run, now=NOW)
        second = self.queue.replay(_run, now=NOW)

        self.assertEqual(calls, ["a"])
        self.assertEqual(first.counts()[OQ.STATUS_REPLAYED], 1)
        self.assertEqual(second.counts()[OQ.STATUS_REPLAYED], 1)
        self.assertEqual(second.items[0].reason, "already_replayed")
        self.assertFalse(second.items[0].executed)

    def test_21_expired_is_reported_not_forgotten(self):
        self.queue.enqueue("a", "A", ttl=10, now=NOW)
        report = self.queue.replay(lambda e: "x", now=NOW + 60)

        self.assertEqual(report.counts()[OQ.STATUS_EXPIRED], 1)
        item = report.items[0]
        self.assertEqual(item.reason, OQ.SKIP_EXPIRED)
        self.assertFalse(item.executed)
        self.assertIn(item, report.not_replayed())
        self.assertEqual(self.queue.snapshot(now=NOW + 60)[0].status,
                         OQ.STATUS_EXPIRED)

    def test_22_capability_change_is_reported(self):
        self.queue.enqueue("a", "A", required_caps={"gpu"}, ttl=3600, now=NOW)
        report = self.queue.replay(
            lambda e: "x", capability={"shell"}, now=NOW)

        self.assertEqual(report.counts()[OQ.STATUS_CAPABILITY_CHANGED], 1)
        self.assertEqual(report.items[0].reason, OQ.SKIP_CAPABILITY_CHANGED)

    def test_23_user_cancel_is_reported(self):
        entry = self.queue.enqueue("a", "A", ttl=3600, now=NOW)
        self.assertTrue(self.queue.cancel(entry.entry_id, now=NOW))
        report = self.queue.replay(lambda e: "x", now=NOW)

        self.assertEqual(report.counts()[OQ.STATUS_CANCELLED], 1)
        self.assertEqual(report.items[0].reason, OQ.SKIP_CANCELLED)
        self.assertFalse(report.items[0].executed)

    def test_24_duplicate_idem_is_not_executed_twice(self):
        self.queue.enqueue("a", "A", idem_key="same", ttl=3600, now=NOW)
        self.queue.enqueue("b", "B", idem_key="same", ttl=3600, now=NOW)
        calls = []
        report = self.queue.replay(
            lambda e: calls.append(e.task_id) or "ok", now=NOW)

        self.assertEqual(calls, ["a"])
        self.assertEqual(report.counts()[OQ.STATUS_DUPLICATE_IDEM], 1)
        self.assertEqual(report.items[1].reason, OQ.SKIP_DUPLICATE_IDEM)

    def test_25_interrupted_not_auto_retried(self):
        entry = self.queue.enqueue("a", "A", ttl=3600, now=NOW)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"op": "replay_start", "entry_id": entry.entry_id,
                                 "attempt": 1}) + "\n")
        calls = []
        report = self.queue.replay(
            lambda e: calls.append(e.task_id) or "ok", now=NOW)

        self.assertEqual(calls, [])
        self.assertEqual(report.items[0].status, OQ.STATUS_INTERRUPTED)
        self.assertEqual(report.items[0].reason, OQ.SKIP_INTERRUPTED_UNKNOWN)

        retried = self.queue.replay(
            lambda e: calls.append(e.task_id) or "ok", now=NOW,
            allow_uncertain_retry=True)
        self.assertEqual(calls, ["a"])
        self.assertTrue(retried.items[0].executed)


class WriteFailureTest(_Base):
    def test_30_write_failure_is_explicit_and_local_still_runs(self):
        with mock.patch("xlly_harness.utils.io.append_text",
                        return_value=(False, "disk full")):
            out = OQ.run_with_fallback(
                "t", "hello", delegate=self._boom, local_run=self._local,
                queue=self.queue, now=NOW)

        self.assertFalse(out.collaborated)
        self.assertFalse(out.queued)
        self.assertEqual(out.entry_id, "")
        self.assertIn("disk full", out.error)
        self.assertIn("disk full", out.notice)
        self.assertEqual(out.result, "local:hello")


class DrillTest(_Base):
    def test_40_drill_second_entry_dropped_by_expiry(self):
        result = OQ.drill(path=self.path)

        self.assertEqual([x["collaborated"] for x in result["offline"]],
                         [False, False, False])
        self.assertTrue(all(x["queued"] for x in result["offline"]))
        self.assertEqual(result["executor_calls"], ["task-1", "task-3"])
        self.assertTrue(result["idempotent"])

        statuses = [(e["seq"], e["status"], e["reason"]) for e in result["entries"]]
        self.assertEqual(statuses, [
            (1, OQ.STATUS_REPLAYED, ""),
            (2, OQ.STATUS_EXPIRED, OQ.SKIP_EXPIRED),
            (3, OQ.STATUS_REPLAYED, ""),
        ])
        self.assertEqual(result["dropped_second_entry"]["task_id"], "task-2")
        self.assertEqual(result["dropped_second_entry"]["reason"], OQ.SKIP_EXPIRED)
        self.assertEqual(result["summary"]["counts"][OQ.STATUS_REPLAYED], 2)
        self.assertEqual(result["summary"]["counts"][OQ.STATUS_EXPIRED], 1)
        self.assertEqual(result["second_pass"]["counts"][OQ.STATUS_REPLAYED], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)

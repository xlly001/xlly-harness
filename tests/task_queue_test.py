# -*- coding: utf-8 -*-
"""``core/task_queue`` 跨设备待办队列回归测试。

运行（在 ``xlly-harness`` 目录）::

    python -m unittest tests.task_queue_test -v
    python tests/task_queue_test.py
    python -O -m unittest tests.task_queue_test -v

[2026-11-10 迁移] 原住 `xlly_harness/tests/`（run_quick 只扫仓库根 `tests/`），
迁到 `tests/` 后取根少剥一层。

覆盖与任务书逐条对应：

1. 四态 + 租约：``QUEUED`` / ``RUNNING`` / ``DONE`` / ``FAILED``；租约带
   ``owner`` 与 ``expires_at_ms``；模块命名空间里没有 ``time``（额外用 AST
   断言源码没有 ``import time``、没有 ``round`` 调用）。
2. 超时两分：同一次扫描、同一到期时刻、剩余时长都为 0 的两条租约，只因
   ``lease_expiries`` 是否越过 ``max_lease_expiries`` 分别得到 ``requeued``
   与 ``abandoned``；每条过期租约都出现在报告里，不静默丢弃。该字段口径是
   「租约已过期的次数」，认领本身不增加（刻意不叫 ``attempts``，避免与另一
   条线「认领即计一次」的累计尝试次数串语义）。
3. 同优先级稳定序：20 条同优先级乱序入队，``claim_next`` 顺序严格等于入队
   顺序；``seq`` 从显式声明的 :data:`FIRST_SEQ` 起递增。
4. 入队幂等：同 ``dedupe_key`` 返回既有 id 且不新增；``None`` 不去重；显式
   空串报 ``invalid_dedupe_key``。
5. 容量：满了抛 ``QueueFull``（带 ``current`` / ``capacity``）且不淘汰最旧；
   ``None`` 不限与 ``0`` 一条不许入分开。
6. 不可变快照：条目冻结；状态变更 N 次后 ``len(events) == N``；旧事件字段
   逐字未变。
7. i18n：10 语种齐全、占位符跨语种一致、取词函数第一个形参不叫 ``key``。

测试只用 ``self.assert*``，不使用裸 ``assert``，因此 ``python -O`` 下断言
不会被剥离。本模块不写盘；数据根仍钉到独立临时目录后还原，避免连带读取
真实配置。
"""
import ast
import inspect
import os
import random
import re
import shutil
import sys
import tempfile
import unittest
from dataclasses import FrozenInstanceError

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from xlly_harness.core import task_queue as C  # noqa: E402

_OLD_DATA = os.environ.get("XLLY_DATA")
_BOOT = tempfile.mkdtemp(prefix="xlly-task-queue-test-")
os.environ["XLLY_DATA"] = _BOOT


def tearDownModule():
    """还原数据根环境变量并删除临时目录（测试本身不依赖它）。"""
    if _OLD_DATA is None:
        os.environ.pop("XLLY_DATA", None)
    else:
        os.environ["XLLY_DATA"] = _OLD_DATA
    shutil.rmtree(_BOOT, ignore_errors=True)


class StateAndLeaseTest(unittest.TestCase):
    """契约 1：四态 + 租约（owner / expires_at_ms / 调用方时钟）。"""

    def test_four_states_are_distinct(self):
        self.assertEqual(len(C.STATES), 4)
        self.assertEqual(len(set(C.STATES)), 4)
        self.assertEqual(
            set(C.STATES),
            {C.STATE_QUEUED, C.STATE_RUNNING, C.STATE_DONE, C.STATE_FAILED})

    def test_new_entry_is_queued_and_seq_starts_at_declared_origin(self):
        queue = C.TaskQueue()
        entry = queue.enqueue("买牛奶", now_ms=1000).entry
        self.assertEqual(entry.state, C.STATE_QUEUED)
        self.assertEqual(entry.seq, C.FIRST_SEQ)
        self.assertEqual(entry.lease_expiries, 0)
        self.assertEqual(entry.events, ())
        self.assertIsNone(entry.lease)

    def test_lease_carries_owner_and_caller_supplied_expiry(self):
        queue = C.TaskQueue()
        entry = queue.enqueue("写周报", now_ms=1000).entry
        leased = queue.lease(entry.entry_id, "phone", now_ms=1000, ttl_ms=500)
        self.assertEqual(leased.state, C.STATE_RUNNING)
        self.assertEqual(leased.owner, "phone")
        self.assertEqual(leased.lease_expires_at_ms, 1500)
        self.assertIsNotNone(leased.lease)
        self.assertEqual(leased.lease.owner, "phone")
        self.assertEqual(leased.lease.expires_at_ms, 1500)
        self.assertFalse(leased.lease.is_expired(1499))
        self.assertTrue(leased.lease.is_expired(1500))

    def test_complete_and_fail_reach_done_and_failed(self):
        queue = C.TaskQueue()
        first = queue.enqueue("A", now_ms=0).entry
        second = queue.enqueue("B", now_ms=0).entry
        queue.lease(first.entry_id, "phone", now_ms=0, ttl_ms=100)
        queue.lease(second.entry_id, "laptop", now_ms=0, ttl_ms=100)
        done = queue.complete(first.entry_id, now_ms=10)
        failed = queue.fail(second.entry_id, now_ms=10, reason="boom")
        self.assertEqual(done.state, C.STATE_DONE)
        self.assertEqual(done.owner, "")
        self.assertEqual(done.lease_expires_at_ms, 0)
        self.assertEqual(failed.state, C.STATE_FAILED)
        self.assertEqual(failed.reason, "boom")

    def test_conflicts_are_explicit_not_silent(self):
        queue = C.TaskQueue()
        entry = queue.enqueue("A", now_ms=0).entry
        with self.assertRaises(C.LeaseConflict) as unknown:
            queue.lease("tq-missing", "phone", now_ms=0, ttl_ms=10)
        self.assertEqual(unknown.exception.code, "conflict")
        with self.assertRaises(C.LeaseConflict) as not_running:
            queue.complete(entry.entry_id, now_ms=0)
        self.assertEqual(not_running.exception.entry_id, entry.entry_id)
        self.assertEqual(not_running.exception.state, C.STATE_QUEUED)
        queue.lease(entry.entry_id, "phone", now_ms=0, ttl_ms=10)
        with self.assertRaises(C.LeaseConflict) as twice:
            queue.lease(entry.entry_id, "laptop", now_ms=1, ttl_ms=10)
        self.assertEqual(twice.exception.state, C.STATE_RUNNING)


class LeaseExpiryTest(unittest.TestCase):
    """契约 2：过期不是静默丢弃，而是 requeued / abandoned 两分。"""

    def test_requeued_and_abandoned_differ_by_expiries_not_remaining_time(self):
        queue = C.TaskQueue(max_lease_expiries=1)
        b = queue.enqueue("B", now_ms=0).entry
        queue.lease(b.entry_id, "laptop", now_ms=0, ttl_ms=10)
        first = queue.expire_leases(now_ms=10)
        self.assertEqual(first.requeued, (b.entry_id,))
        self.assertEqual(queue.get(b.entry_id).lease_expiries, 1)
        self.assertEqual(queue.get(b.entry_id).state, C.STATE_QUEUED)

        a = queue.enqueue("A", now_ms=1000).entry
        queue.lease(a.entry_id, "laptop", now_ms=1000, ttl_ms=100)
        queue.lease(b.entry_id, "laptop", now_ms=1000, ttl_ms=100)
        report = queue.expire_leases(now_ms=1100)

        self.assertEqual(len(report), 2)
        by_id = {outcome.entry_id: outcome for outcome in report.outcomes}
        self.assertEqual(by_id[a.entry_id].decision, C.DECISION_REQUEUED)
        self.assertEqual(by_id[b.entry_id].decision, C.DECISION_ABANDONED)
        # 余额/时长完全相似：同一到期时刻、同一检查时刻、剩余都为 0。
        self.assertEqual(by_id[a.entry_id].expires_at_ms,
                         by_id[b.entry_id].expires_at_ms)
        self.assertEqual(by_id[a.entry_id].checked_at_ms,
                         by_id[b.entry_id].checked_at_ms)
        self.assertEqual(by_id[a.entry_id].remaining_ms, 0)
        self.assertEqual(by_id[b.entry_id].remaining_ms, 0)
        # 结论不同只因为 lease_expiries 越过了同一个 max_lease_expiries。
        self.assertEqual(queue.max_lease_expiries, 1)
        self.assertEqual(by_id[a.entry_id].lease_expiries, 1)
        self.assertEqual(by_id[b.entry_id].lease_expiries, 2)

        self.assertEqual(queue.get(a.entry_id).state, C.STATE_QUEUED)
        self.assertEqual(queue.get(b.entry_id).state, C.STATE_FAILED)
        self.assertEqual(queue.get(b.entry_id).reason,
                         C.REASON_ATTEMPTS_EXHAUSTED)

    def test_not_yet_expired_stays_running_and_writes_no_event(self):
        queue = C.TaskQueue()
        entry = queue.enqueue("A", now_ms=0).entry
        queue.lease(entry.entry_id, "phone", now_ms=0, ttl_ms=100)
        report = queue.expire_leases(now_ms=99)
        self.assertEqual(len(report), 0)
        self.assertEqual(queue.get(entry.entry_id).state, C.STATE_RUNNING)
        self.assertEqual(len(queue.get(entry.entry_id).events), 1)

    def test_boundary_is_expired(self):
        queue = C.TaskQueue(max_lease_expiries=3)
        entry = queue.enqueue("A", now_ms=0).entry
        queue.lease(entry.entry_id, "phone", now_ms=0, ttl_ms=100)
        report = queue.expire_leases(now_ms=100)
        self.assertEqual(report.requeued, (entry.entry_id,))

    def test_requeue_event_keeps_the_expired_lease_facts(self):
        queue = C.TaskQueue(max_lease_expiries=3)
        entry = queue.enqueue("A", now_ms=0).entry
        queue.lease(entry.entry_id, "phone", now_ms=0, ttl_ms=50)
        queue.expire_leases(now_ms=50)
        snap = queue.get(entry.entry_id)
        self.assertEqual(snap.owner, "")
        self.assertEqual(snap.lease_expires_at_ms, 0)
        event = snap.events[-1]
        self.assertEqual(event.op, "requeue")
        self.assertEqual(event.owner, "phone")
        self.assertEqual(event.expires_at_ms, 50)


class FifoOrderTest(unittest.TestCase):
    """契约 3：同优先级严格按 seq 出队，不依赖 dict/set 迭代顺序。"""

    def test_twenty_same_priority_entries_keep_enqueue_order(self):
        queue = C.TaskQueue()
        order = ["task-%02d" % index for index in range(20)]
        random.Random(20261110).shuffle(order)
        self.assertNotEqual(order, sorted(order))
        seqs = []
        for task in order:
            seqs.append(queue.enqueue(task, now_ms=0).entry.seq)
        self.assertEqual(seqs, list(range(C.FIRST_SEQ, C.FIRST_SEQ + 20)))
        claimed = [
            queue.claim_next("laptop", now_ms=1000, ttl_ms=500).task
            for _ in range(20)
        ]
        self.assertEqual(claimed, order)

    def test_priority_dominates_seq(self):
        queue = C.TaskQueue()
        low = queue.enqueue("low", priority=0, now_ms=0).entry
        high = queue.enqueue("high", priority=10, now_ms=0).entry
        self.assertEqual(
            queue.claim_next("laptop", now_ms=1, ttl_ms=10).entry_id,
            high.entry_id)
        self.assertEqual(
            queue.claim_next("laptop", now_ms=1, ttl_ms=10).entry_id,
            low.entry_id)

    def test_claim_next_on_empty_queue_returns_none(self):
        self.assertIsNone(
            C.TaskQueue().claim_next("laptop", now_ms=0, ttl_ms=10))


class EnqueueIdempotencyTest(unittest.TestCase):
    """契约 4：同 key 不新增；None 与空串分开处理。"""

    def test_same_key_returns_existing_entry_without_growth(self):
        queue = C.TaskQueue()
        first = queue.enqueue("想到一件事", dedupe_key="idea-1", now_ms=0)
        self.assertTrue(first.created)
        self.assertFalse(first.merged)
        count = len(queue)
        second = queue.enqueue("换个说法", dedupe_key="idea-1", now_ms=1)
        self.assertFalse(second.created)
        self.assertTrue(second.merged)
        self.assertEqual(second.entry_id, first.entry_id)
        self.assertEqual(len(queue), count)
        kept = queue.get(first.entry_id)
        self.assertEqual(kept.task, "想到一件事")
        self.assertEqual(kept.lease_expiries, 0)

    def test_none_key_does_not_dedupe(self):
        queue = C.TaskQueue()
        first = queue.enqueue("A", dedupe_key=None, now_ms=0)
        second = queue.enqueue("A", dedupe_key=None, now_ms=0)
        self.assertNotEqual(first.entry_id, second.entry_id)
        self.assertEqual(len(queue), 2)
        self.assertEqual(first.entry.seq + 1, second.entry.seq)

    def test_empty_key_is_rejected_with_explicit_code(self):
        queue = C.TaskQueue()
        with self.assertRaises(C.InvalidDedupeKey) as caught:
            queue.enqueue("A", dedupe_key="", now_ms=0)
        self.assertEqual(caught.exception.code, "invalid_dedupe_key")
        self.assertEqual(caught.exception.dedupe_key, "")
        self.assertEqual(len(queue), 0)

    def test_dedupe_hit_at_capacity_is_still_allowed(self):
        queue = C.TaskQueue(capacity=1)
        first = queue.enqueue("A", dedupe_key="k", now_ms=0)
        second = queue.enqueue("B", dedupe_key="k", now_ms=0)
        self.assertTrue(second.merged)
        self.assertEqual(second.entry_id, first.entry_id)
        self.assertEqual(len(queue), 1)


class CapacityTest(unittest.TestCase):
    """契约 5：容量上限显式拒绝，不淘汰最旧；None 与 0 分开。"""

    def test_full_raises_with_current_and_capacity_and_keeps_oldest(self):
        queue = C.TaskQueue(capacity=2)
        first = queue.enqueue("one", now_ms=0).entry
        queue.enqueue("two", now_ms=0)
        with self.assertRaises(C.QueueFull) as caught:
            queue.enqueue("three", now_ms=0)
        self.assertEqual(caught.exception.current, 2)
        self.assertEqual(caught.exception.capacity, 2)
        self.assertEqual(caught.exception.code, "queue_full")
        self.assertEqual(len(queue), 2)
        self.assertIsNotNone(queue.get(first.entry_id))
        self.assertEqual([entry.task for entry in queue.entries()],
                         ["one", "two"])

    def test_none_capacity_is_unlimited(self):
        queue = C.TaskQueue(capacity=None)
        for index in range(5):
            queue.enqueue("task-%d" % index, now_ms=0)
        self.assertEqual(len(queue), 5)

    def test_zero_capacity_rejects_every_enqueue(self):
        queue = C.TaskQueue(capacity=0)
        with self.assertRaises(C.QueueFull) as caught:
            queue.enqueue("A", now_ms=0)
        self.assertEqual(caught.exception.current, 0)
        self.assertEqual(caught.exception.capacity, 0)
        self.assertEqual(len(queue), 0)


class ImmutableSnapshotTest(unittest.TestCase):
    """契约 6：冻结快照 + 只追加事件，旧事件字段逐字不变。"""

    def test_snapshot_entry_is_frozen(self):
        queue = C.TaskQueue()
        entry = queue.enqueue("A", now_ms=0).entry
        with self.assertRaises(FrozenInstanceError):
            entry.state = C.STATE_DONE
        with self.assertRaises(FrozenInstanceError):
            entry.events = ()

    def test_state_changes_n_times_yield_n_events(self):
        queue = C.TaskQueue(max_lease_expiries=3)
        entry = queue.enqueue("A", now_ms=0).entry
        self.assertEqual(len(entry.events), 0)
        queue.lease(entry.entry_id, "phone", now_ms=0, ttl_ms=10)
        queue.expire_leases(now_ms=10)
        queue.lease(entry.entry_id, "laptop", now_ms=20, ttl_ms=10)
        queue.complete(entry.entry_id, now_ms=25)
        snap = queue.get(entry.entry_id)
        self.assertEqual(len(snap.events), 4)
        self.assertEqual([event.index for event in snap.events], [1, 2, 3, 4])
        self.assertEqual([event.op for event in snap.events],
                         ["lease", "requeue", "lease", "complete"])
        self.assertEqual([event.state for event in snap.events],
                         [C.STATE_RUNNING, C.STATE_QUEUED, C.STATE_RUNNING,
                          C.STATE_DONE])

    def test_old_event_fields_are_verbatim_unchanged(self):
        queue = C.TaskQueue(max_lease_expiries=3)
        entry = queue.enqueue("A", now_ms=0).entry
        queue.lease(entry.entry_id, "phone", now_ms=0, ttl_ms=10)
        first_event = queue.get(entry.entry_id).events[0]
        first_dict = first_event.as_dict()
        queue.expire_leases(now_ms=10)
        queue.lease(entry.entry_id, "laptop", now_ms=20, ttl_ms=10)
        queue.fail(entry.entry_id, now_ms=30, reason="boom")
        latest = queue.get(entry.entry_id).events[0]
        self.assertIs(latest, first_event)
        self.assertEqual(latest.as_dict(), first_dict)
        self.assertEqual(latest.op, "lease")
        self.assertEqual(latest.owner, "phone")
        self.assertEqual(latest.expires_at_ms, 10)

    def test_snapshot_is_a_tuple_of_independent_entries(self):
        queue = C.TaskQueue()
        queue.enqueue("A", now_ms=0)
        queue.enqueue("B", now_ms=0)
        snap = queue.snapshot()
        self.assertIsInstance(snap, tuple)
        self.assertEqual([entry.task for entry in snap], ["A", "B"])
        with self.assertRaises(FrozenInstanceError):
            snap[0].priority = 99


class ValidationTest(unittest.TestCase):
    """参数非法必须显式报错，不做隐式强转。"""

    def test_invalid_capacity_is_rejected(self):
        for value in (-1, True, 1.5, "3"):
            with self.assertRaises(C.TaskQueueConfigError):
                C.TaskQueue(capacity=value)

    def test_invalid_max_lease_expiries_is_rejected(self):
        for value in (0, -1, True, 2.5):
            with self.assertRaises(C.TaskQueueConfigError):
                C.TaskQueue(max_lease_expiries=value)

    def test_invalid_time_and_ttl_are_rejected(self):
        queue = C.TaskQueue()
        entry = queue.enqueue("A", now_ms=0).entry
        for value in (1.5, True, "10"):
            with self.assertRaises(C.TaskQueueConfigError):
                queue.enqueue("B", now_ms=value)
        with self.assertRaises(C.TaskQueueConfigError):
            queue.lease(entry.entry_id, "phone", now_ms=0, ttl_ms=0)
        with self.assertRaises(C.TaskQueueConfigError):
            queue.claim_next("phone", now_ms=0, ttl_ms=-5)

    def test_invalid_owner_and_task_are_rejected(self):
        queue = C.TaskQueue()
        entry = queue.enqueue("A", now_ms=0).entry
        for owner in ("", "   ", None):
            with self.assertRaises(C.TaskQueueConfigError):
                queue.lease(entry.entry_id, owner, now_ms=0, ttl_ms=10)
        with self.assertRaises(C.TaskQueueConfigError):
            queue.enqueue(123, now_ms=0)

    def test_non_string_dedupe_key_is_rejected(self):
        queue = C.TaskQueue()
        with self.assertRaises(C.InvalidDedupeKey):
            queue.enqueue("A", dedupe_key=123, now_ms=0)


class I18nTest(unittest.TestCase):
    """契约 7：10 语种齐全、占位符一致、取词函数首参不叫 key。"""

    _PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")

    def test_every_key_has_all_ten_languages(self):
        expected = set(C.SUPPORTED_LANGS)
        self.assertEqual(len(C.SUPPORTED_LANGS), 10)
        for message_key, texts in C.MESSAGE_TEXTS.items():
            self.assertEqual(set(texts), expected, message_key)

    def test_placeholders_match_across_languages(self):
        for message_key, texts in C.MESSAGE_TEXTS.items():
            placeholder_sets = {
                frozenset(self._PLACEHOLDER.findall(text))
                for text in texts.values()
            }
            self.assertEqual(len(placeholder_sets), 1, message_key)

    def test_helper_first_parameter_is_not_named_key(self):
        parameters = list(inspect.signature(C.render_message).parameters.values())
        self.assertNotEqual(parameters[0].name, "key")
        self.assertEqual(parameters[0].kind,
                         inspect.Parameter.POSITIONAL_ONLY)

    def test_keyword_named_key_does_not_collide(self):
        text = C.render_message(
            "task_queue.expire.abandoned", lang="en", key="collision",
            entry_id="tq-1", expires_at_ms=10, now_ms=10, lease_expiries=2,
            max_lease_expiries=1, reason=C.REASON_ATTEMPTS_EXHAUSTED)
        self.assertIn("tq-1", text)
        self.assertIn(C.REASON_ATTEMPTS_EXHAUSTED, text)

    def test_status_text_covers_four_states(self):
        labels = [C.status_text(state, lang="zh") for state in C.STATES]
        self.assertEqual(len(set(labels)), 4)
        self.assertEqual(C.status_text("unknown-state"), "unknown-state")


class PurgeAndCapacityPressureTest(unittest.TestCase):
    """评审整改：长跑容量的显式出路 + 活跃/历史分账，绝不静默淘汰。"""

    def test_purge_only_removes_finished_and_reports_ids(self):
        queue = C.TaskQueue()
        running = queue.enqueue("running", now_ms=0).entry
        queued = queue.enqueue("queued", now_ms=0).entry
        done = queue.enqueue("done", now_ms=0).entry
        failed = queue.enqueue("failed", now_ms=0).entry
        queue.lease(running.entry_id, "phone", now_ms=0, ttl_ms=100)
        queue.lease(done.entry_id, "phone", now_ms=0, ttl_ms=100)
        queue.complete(done.entry_id, now_ms=1)
        queue.lease(failed.entry_id, "phone", now_ms=0, ttl_ms=100)
        queue.fail(failed.entry_id, now_ms=1)
        report = queue.purge_finished()
        self.assertIsInstance(report, C.PurgeReport)
        self.assertEqual(report.removed_count, 2)
        self.assertEqual(set(report.removed_ids),
                         {done.entry_id, failed.entry_id})
        self.assertEqual(report.kept_finished, 0)
        self.assertEqual(len(report), 2)
        self.assertIsNotNone(queue.get(running.entry_id))
        self.assertIsNotNone(queue.get(queued.entry_id))
        self.assertIsNone(queue.get(done.entry_id))
        self.assertIsNone(queue.get(failed.entry_id))
        self.assertEqual(len(queue), 2)

    def test_purge_releases_dedupe_key(self):
        queue = C.TaskQueue()
        first = queue.enqueue("A", dedupe_key="k", now_ms=0).entry
        queue.lease(first.entry_id, "phone", now_ms=0, ttl_ms=10)
        queue.complete(first.entry_id, now_ms=1)
        queue.purge_finished()
        again = queue.enqueue("A", dedupe_key="k", now_ms=2)
        self.assertTrue(again.created)
        self.assertNotEqual(again.entry_id, first.entry_id)

    def test_keep_last_keeps_most_recent_finished(self):
        queue = C.TaskQueue()
        finished = []
        for index in range(4):
            entry = queue.enqueue("t%d" % index, now_ms=0).entry
            queue.lease(entry.entry_id, "phone", now_ms=0, ttl_ms=10)
            queue.complete(entry.entry_id, now_ms=index + 1)
            finished.append(entry.entry_id)
        report = queue.purge_finished(keep_last=2)
        self.assertEqual(report.removed_count, 2)
        self.assertEqual(report.removed_ids, (finished[0], finished[1]))
        self.assertEqual(report.kept_finished, 2)
        self.assertIsNone(queue.get(finished[0]))
        self.assertIsNotNone(queue.get(finished[2]))
        self.assertIsNotNone(queue.get(finished[3]))

    def test_purge_with_nothing_finished_returns_empty_report(self):
        queue = C.TaskQueue()
        queue.enqueue("A", now_ms=0)
        report = queue.purge_finished()
        self.assertEqual(report.removed_ids, ())
        self.assertEqual(report.removed_count, 0)
        self.assertEqual(report.kept_finished, 0)
        self.assertEqual(len(queue), 1)

    def test_invalid_keep_last_is_rejected(self):
        queue = C.TaskQueue()
        for value in (-1, True, 1.5, "2"):
            with self.assertRaises(C.TaskQueueConfigError):
                queue.purge_finished(keep_last=value)

    def test_none_keep_last_is_an_error_not_zero(self):
        """``None``（忘了传）与 ``0``（要求全删）意图不同，绝不能合并。"""
        queue = C.TaskQueue()
        entry = queue.enqueue("A", now_ms=0).entry
        queue.lease(entry.entry_id, "phone", now_ms=0, ttl_ms=10)
        queue.complete(entry.entry_id, now_ms=1)
        with self.assertRaises(C.TaskQueueConfigError) as caught:
            queue.purge_finished(keep_last=None)
        self.assertIsInstance(caught.exception, ValueError)
        self.assertEqual(caught.exception.code, "config")
        self.assertEqual(caught.exception.field, "keep_last")
        # 报错即无副作用：那条终态条目仍在，没有被「替调用方删光」。
        self.assertIsNotNone(queue.get(entry.entry_id))
        self.assertEqual(len(queue), 1)
        # 对照：0 是合法边界，表示全删。
        report = queue.purge_finished(keep_last=0)
        self.assertEqual(report.removed_ids, (entry.entry_id,))
        self.assertEqual(len(queue), 0)

    def test_active_and_finished_counts_split_the_pressure(self):
        queue = C.TaskQueue()
        queue.enqueue("q", now_ms=0)
        running = queue.enqueue("r", now_ms=0).entry
        done = queue.enqueue("d", now_ms=0).entry
        queue.lease(running.entry_id, "phone", now_ms=0, ttl_ms=10)
        queue.lease(done.entry_id, "phone", now_ms=0, ttl_ms=10)
        queue.complete(done.entry_id, now_ms=1)
        self.assertEqual(queue.active_count, 2)
        self.assertEqual(queue.finished_count, 1)
        self.assertEqual(queue.active_count + queue.finished_count,
                         len(queue))

    def test_purge_frees_capacity_for_new_work(self):
        queue = C.TaskQueue(capacity=2)
        first = queue.enqueue("A", now_ms=0).entry
        queue.enqueue("B", now_ms=0)
        queue.lease(first.entry_id, "phone", now_ms=0, ttl_ms=10)
        queue.complete(first.entry_id, now_ms=1)
        with self.assertRaises(C.QueueFull):
            queue.enqueue("C", now_ms=0)
        report = queue.purge_finished()
        self.assertEqual(report.removed_ids, (first.entry_id,))
        self.assertTrue(queue.enqueue("C", now_ms=0).created)
        self.assertEqual(len(queue), 2)


class NoLockNoConcurrencyTest(unittest.TestCase):
    """评审整改：并发安全明确表态——非线程安全、非协程安全，调用方串行化。"""

    def test_runtime_objects_have_no_lock(self):
        self.assertNotIn("threading", vars(C))
        self.assertNotIn("asyncio", vars(C))
        self.assertFalse(hasattr(C.TaskQueue(), "_lock"))

    def test_source_imports_no_concurrency_primitives(self):
        tree = ast.parse(inspect.getsource(C))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertNotIn("threading", imported)
        self.assertNotIn("asyncio", imported)
        lock_calls = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("Lock", "RLock", "Semaphore")
        ]
        self.assertEqual(lock_calls, [])

    def test_docstrings_state_the_serialization_requirement(self):
        class_doc = C.TaskQueue.__doc__ or ""
        module_doc = C.__doc__ or ""
        for text in (class_doc, module_doc):
            self.assertIn("非线程安全", text)
            self.assertIn("串行化", text)


class NoClockNoRoundTest(unittest.TestCase):
    """红线：不 import time、不调用 round，时间一律由调用方给整数毫秒。"""

    def test_module_namespace_has_no_time(self):
        self.assertNotIn("time", vars(C))
        self.assertFalse(hasattr(C, "time"))

    def test_source_has_no_time_import_and_no_round_call(self):
        tree = ast.parse(inspect.getsource(C))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertNotIn("time", imported)
        round_calls = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "round"
        ]
        self.assertEqual(round_calls, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""``core/idempotency_ledger`` 回归测试。

运行：
    python tests/idempotency_ledger_test.py -v

覆盖（逐条对应任务书）：
  A. 键编码：``1`` / ``True`` / ``"1"`` 三条 ``assertNotEqual``；浮点用
     repr；结构稳定；非有限浮点 / 环引用 / 非字符串键 / 不支持类型显式报错；
  B. 三态：``NEVER_SEEN`` / ``IN_FLIGHT`` / ``COMPLETED`` 互不相等且都不是
     ``None``；进行中的重复请求返回「等它」且不重复计数；
  C. 过期与容量分账：``expired`` 与 ``evicted`` 各自独立计数；
  D. 对账：``attempts == completed + in_flight + failed`` 全生命周期成立
     （含重试后，``failed`` 不回退）；``entries == completed + in_flight +
     failed`` 在有重试时**不**成立，只能拿 ``entries`` 看存量；
  E. 失败：不算完成；三态策略（未声明 / allow / deny）给出三个互不相同的
     结论，未声明不替调用方拍板且 ``failed`` 照常记账；
  F. 时间：``now`` 必填、非法值抛 ``LedgerClockError``；源码不含 ``time``
     导入，也不 import / 调用 ``checkpoint_store``（不读时钟、不持久化）。

本文件只测单个新模块，不接真实工具注册表与真实时钟；``XLLY_DATA`` 在
导入前钉到独立临时目录，结束即删。
"""
import inspect
import os
import shutil
import sys
import tempfile
import threading
import unittest
from dataclasses import FrozenInstanceError

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402,F401  （确保仓库根在 sys.path）

_BOOT = tempfile.mkdtemp(prefix="xlly-idempotency-ledger-test-")
os.environ["XLLY_DATA"] = _BOOT

from xlly_harness.core import idempotency_ledger as C  # noqa: E402


def tearDownModule():
    shutil.rmtree(_BOOT, ignore_errors=True)


class KeyEncodingTest(unittest.TestCase):
    def test_int_bool_str_are_distinct(self):
        """任务书要求的三条断言：1 / True / "1" 两两不同键。"""
        key_int = C.encode_key(1)
        key_bool = C.encode_key(True)
        key_str = C.encode_key("1")
        self.assertNotEqual(key_int, key_bool)
        self.assertNotEqual(key_int, key_str)
        self.assertNotEqual(key_bool, key_str)

    def test_type_labels_are_explicit(self):
        self.assertEqual(C.encode_key(1), "int:1")
        self.assertEqual(C.encode_key(True), "bool:1")
        self.assertEqual(C.encode_key(False), "bool:0")
        self.assertEqual(C.encode_key("1"), "str:1:1")
        self.assertEqual(C.encode_key(None), "nil")

    def test_float_repr_collapses_and_stays_distinct_from_int(self):
        self.assertEqual(C.encode_key(1.0), C.encode_key(1.00))
        self.assertEqual(C.encode_key(1.0), C.encode_key(float("1.0")))
        self.assertEqual(C.encode_key(1.0), "float:1.0")
        self.assertNotEqual(C.encode_key(1.0), C.encode_key(1))

    def test_string_length_prefix_avoids_collision(self):
        self.assertNotEqual(C.encode_key("a:b"), C.encode_key("a"))
        self.assertNotEqual(C.encode_key("1:1"), C.encode_key("11"))

    def test_mapping_order_does_not_matter(self):
        left = C.encode_key({"path": "a", "limit": 10})
        right = C.encode_key({"limit": 10, "path": "a"})
        self.assertEqual(left, right)

    def test_tuple_matches_list(self):
        self.assertEqual(C.encode_key([1, 2]), C.encode_key((1, 2)))

    def test_non_finite_float_rejected(self):
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(C.LedgerKeyError):
                C.encode_key({"v": bad})

    def test_reference_cycle_rejected(self):
        loop = {}
        loop["self"] = loop
        with self.assertRaises(C.LedgerKeyError):
            C.encode_key(loop)

    def test_non_string_mapping_key_rejected(self):
        with self.assertRaises(C.LedgerKeyError):
            C.encode_key({1: "x"})

    def test_unsupported_type_rejected(self):
        for bad in ({1, 2}, object(), b"raw"):
            with self.assertRaises(C.LedgerKeyError):
                C.encode_key(bad)


class TriStateTest(unittest.TestCase):
    def test_never_seen_is_explicit_not_none(self):
        ledger = C.IdempotencyLedger()
        state = ledger.lookup("no-such", now=1.0)
        self.assertIs(state, C.State.NEVER_SEEN)
        self.assertIsNotNone(state)
        self.assertIsInstance(state, C.State)

    def test_three_states_are_distinct(self):
        ledger = C.IdempotencyLedger()
        ledger.begin("k", now=1.0)
        in_flight = ledger.lookup("k", now=1.0)
        ledger.complete("k", now=2.0)
        completed = ledger.lookup("k", now=2.0)
        never = ledger.lookup("other", now=2.0)
        self.assertNotEqual(never, in_flight)
        self.assertNotEqual(never, completed)
        self.assertNotEqual(in_flight, completed)
        for state in (never, in_flight, completed):
            self.assertIsNotNone(state)

    def test_duplicate_in_flight_waits_instead_of_executing(self):
        ledger = C.IdempotencyLedger()
        first = ledger.begin("m", now=1.0)
        second = ledger.begin("m", now=1.0)
        self.assertIs(first.outcome, C.Outcome.NEW)
        self.assertIs(second.outcome, C.Outcome.IN_FLIGHT)
        self.assertTrue(second.must_wait)
        self.assertFalse(second.should_execute)
        self.assertEqual(ledger.stats().attempts, 1)

    def test_completed_duplicate_is_skipped(self):
        ledger = C.IdempotencyLedger()
        ledger.begin("m", now=1.0)
        ledger.complete("m", now=2.0)
        again = ledger.begin("m", now=3.0)
        self.assertIs(again.outcome, C.Outcome.COMPLETED)
        self.assertFalse(again.should_execute)
        self.assertEqual(ledger.stats().attempts, 1)

    def test_lookup_is_read_only(self):
        ledger = C.IdempotencyLedger()
        ledger.lookup("ghost", now=1.0)
        ledger.lookup("ghost", now=2.0)
        stats = ledger.stats()
        self.assertEqual((stats.attempts, stats.entries), (0, 0))
        self.assertEqual(len(ledger), 0)


class RetryPolicyTest(unittest.TestCase):
    def test_failed_is_never_reported_as_completed(self):
        ledger = C.IdempotencyLedger()
        ledger.begin("order-1", now=1.0)
        ledger.fail("order-1", now=2.0, reason="gateway 502")
        state = ledger.lookup("order-1", now=2.0)
        self.assertIs(state, C.State.FAILED)
        self.assertIsNot(state, C.State.COMPLETED)
        stats = ledger.stats()
        self.assertEqual((stats.completed, stats.failed), (0, 1))

    def test_reason_is_carried_on_denial(self):
        ledger = C.IdempotencyLedger(retry_policy=C.RETRY_DENIED)
        ledger.begin("order-1", now=1.0)
        ledger.fail("order-1", now=2.0, reason="gateway 502")
        decision = ledger.begin("order-1", now=3.0)
        self.assertEqual(decision.reason, "gateway 502")

    def test_default_policy_is_explicitly_unspecified(self):
        """默认既不是 allow 也不是 deny，而是「未声明」。"""
        self.assertIs(C.IdempotencyLedger().retry_policy,
                      C.RETRY_POLICY_UNSPECIFIED)

    def test_three_policies_are_distinct(self):
        """任务书要求：三种策略两两不同。"""
        self.assertNotEqual(C.RETRY_POLICY_UNSPECIFIED, C.RETRY_ALLOWED)
        self.assertNotEqual(C.RETRY_POLICY_UNSPECIFIED, C.RETRY_DENIED)
        self.assertNotEqual(C.RETRY_ALLOWED, C.RETRY_DENIED)

    def test_explicit_allow_reenters_in_flight(self):
        ledger = C.IdempotencyLedger(retry_policy=C.RETRY_ALLOWED)
        ledger.begin("order-1", now=1.0)
        ledger.fail("order-1", now=2.0)
        decision = ledger.begin("order-1", now=3.0)
        self.assertIs(decision.outcome, C.Outcome.RETRY)
        self.assertTrue(decision.should_execute)
        self.assertEqual(decision.state, C.State.FAILED)
        self.assertTrue(decision.policy_reason)
        self.assertIs(ledger.lookup("order-1", now=3.0), C.State.IN_FLIGHT)

    def test_unspecified_is_not_collapsed_into_deny(self):
        """未声明策略与显式 deny 必须是两种不同结论（不能翻默认值了事）。"""
        soft = C.IdempotencyLedger()
        hard = C.IdempotencyLedger(retry_policy="deny")
        for ledger in (soft, hard):
            ledger.begin("order-1", now=1.0)
            ledger.fail("order-1", now=2.0)
        unspecified = soft.begin("order-1", now=3.0)
        denied = hard.begin("order-1", now=3.0)
        self.assertIs(unspecified.outcome, C.Outcome.RETRY_UNSPECIFIED)
        self.assertIs(denied.outcome, C.Outcome.RETRY_DENIED)
        self.assertNotEqual(unspecified.outcome, denied.outcome)
        self.assertNotEqual(unspecified.policy, denied.policy)
        self.assertTrue(unspecified.needs_retry_decision)
        self.assertFalse(denied.needs_retry_decision)
        self.assertTrue(unspecified.policy_reason)
        self.assertTrue(denied.policy_reason)
        self.assertFalse(unspecified.should_execute)
        self.assertFalse(denied.should_execute)

    def test_unspecified_does_not_mutate_failed_entry(self):
        ledger = C.IdempotencyLedger()
        ledger.begin("order-1", now=1.0)
        ledger.fail("order-1", now=2.0)
        ledger.begin("order-1", now=3.0)
        self.assertIs(ledger.lookup("order-1", now=3.0), C.State.FAILED)
        stats = ledger.stats()
        self.assertEqual((stats.attempts, stats.failed), (1, 1))
        self.assertTrue(stats.balanced)

    def test_fail_still_accounted_without_policy(self):
        """未声明策略时 fail() 照常记账，只是不下发重试结论。"""
        ledger = C.IdempotencyLedger()
        ledger.begin("k", now=1.0)
        ledger.fail("k", now=2.0)
        stats = ledger.stats()
        self.assertEqual(
            (stats.attempts, stats.completed, stats.in_flight, stats.failed),
            (1, 0, 0, 1))
        self.assertTrue(stats.balanced)

    def test_deny_policy_blocks_retry_and_keeps_state(self):
        ledger = C.IdempotencyLedger(retry_policy="deny")
        ledger.begin("order-1", now=1.0)
        ledger.fail("order-1", now=2.0)
        decision = ledger.begin("order-1", now=3.0)
        self.assertIs(decision.outcome, C.Outcome.RETRY_DENIED)
        self.assertFalse(decision.should_execute)
        self.assertIs(ledger.lookup("order-1", now=3.0), C.State.FAILED)
        self.assertEqual(ledger.stats().attempts, 1)

    def test_bad_retry_policy_rejected(self):
        with self.assertRaises(C.IdempotencyLedgerError):
            C.IdempotencyLedger(retry_policy="sometimes")

    def test_source_has_no_retry_policy_dependency(self):
        """与并行线的 ``core/retry_policy.py`` 零耦合：一行 import 都不许有。"""
        source = inspect.getsource(C)
        imports = [line.strip() for line in source.splitlines()
                   if line.strip().startswith(("import ", "from "))]
        self.assertTrue(imports)
        for line in imports:
            self.assertNotIn("retry_policy", line)

    def test_complete_on_failed_key_raises(self):
        ledger = C.IdempotencyLedger()
        ledger.begin("k", now=1.0)
        ledger.fail("k", now=2.0)
        with self.assertRaises(C.LedgerStateError):
            ledger.complete("k", now=3.0)

    def test_complete_on_unknown_key_raises(self):
        with self.assertRaises(C.LedgerStateError):
            C.IdempotencyLedger().complete("ghost", now=1.0)


class ExpiryAndCapacityTest(unittest.TestCase):
    def _finished(self, ledger, key, now):
        ledger.begin(key, now=now)
        ledger.complete(key, now=now + 1.0)
        return now + 1.0

    def test_ttl_expiry_counts_only_expired(self):
        ledger = C.IdempotencyLedger(ttl_s=10.0)
        done_at = self._finished(ledger, "a", 100.0)
        self.assertIs(ledger.lookup("a", now=done_at + 9.0), C.State.COMPLETED)
        self.assertIs(ledger.lookup("a", now=done_at + 10.0),
                      C.State.NEVER_SEEN)
        stats = ledger.stats()
        self.assertEqual((stats.expired, stats.evicted), (1, 0))

    def test_capacity_eviction_counts_only_evicted(self):
        ledger = C.IdempotencyLedger(max_entries=2, ttl_s=0.0)
        self._finished(ledger, "a", 1.0)
        self._finished(ledger, "b", 3.0)
        self.assertIs(ledger.begin("c", now=5.0).outcome, C.Outcome.NEW)
        stats = ledger.stats()
        self.assertEqual((stats.expired, stats.evicted), (0, 1))
        self.assertEqual((stats.entries, stats.attempts), (2, 3))
        self.assertIs(ledger.lookup("a", now=6.0), C.State.NEVER_SEEN)

    def test_in_flight_never_expires(self):
        ledger = C.IdempotencyLedger(ttl_s=1.0)
        ledger.begin("slow", now=1.0)
        self.assertIs(ledger.lookup("slow", now=10 ** 9), C.State.IN_FLIGHT)
        self.assertEqual(ledger.stats().expired, 0)

    def test_capacity_full_of_in_flight_raises(self):
        ledger = C.IdempotencyLedger(max_entries=1)
        ledger.begin("a", now=1.0)
        with self.assertRaises(C.LedgerCapacityError):
            ledger.begin("b", now=2.0)
        stats = ledger.stats()
        self.assertEqual((stats.attempts, stats.evicted), (1, 0))
        self.assertTrue(stats.balanced)

    def test_expire_sweeps_only_terminal_entries(self):
        ledger = C.IdempotencyLedger(ttl_s=10.0)
        self._finished(ledger, "a", 100.0)
        self._finished(ledger, "b", 100.0)
        ledger.begin("slow", now=100.0)
        removed = ledger.expire(now=1000.0)
        self.assertEqual(removed, 2)
        self.assertEqual(ledger.stats().expired, 2)
        self.assertIs(ledger.lookup("slow", now=1000.0), C.State.IN_FLIGHT)


class AccountingTest(unittest.TestCase):
    def assert_balanced(self, ledger, attempts, completed, in_flight, failed):
        stats = ledger.stats()
        self.assertEqual(
            (stats.attempts, stats.completed, stats.in_flight, stats.failed),
            (attempts, completed, in_flight, failed))
        self.assertTrue(stats.balanced)

    def test_identity_holds_across_full_lifecycle(self):
        ledger = C.IdempotencyLedger(ttl_s=0.0,
                                     retry_policy=C.RETRY_ALLOWED)
        self.assert_balanced(ledger, 0, 0, 0, 0)
        ledger.begin("m", now=10.0)
        self.assert_balanced(ledger, 1, 0, 1, 0)
        ledger.complete("m", now=11.0)
        self.assert_balanced(ledger, 1, 1, 0, 0)
        ledger.begin("n", now=12.0)
        self.assert_balanced(ledger, 2, 1, 1, 0)
        ledger.fail("n", now=13.0)
        self.assert_balanced(ledger, 2, 1, 0, 1)
        ledger.begin("n", now=14.0)
        self.assert_balanced(ledger, 3, 1, 1, 1)
        ledger.complete("n", now=15.0)
        self.assert_balanced(ledger, 3, 2, 0, 1)

    def test_identity_holds_when_retry_is_unspecified(self):
        ledger = C.IdempotencyLedger(ttl_s=0.0)
        ledger.begin("m", now=1.0)
        ledger.fail("m", now=2.0)
        ledger.begin("m", now=3.0)   # 未声明：不换状态、不重计 attempts
        self.assert_balanced(ledger, 1, 0, 0, 1)

    def test_retry_path_readings_before_and_after(self):
        """重试前/后各一组四元数：等式成立，且 ``failed`` 不回退。

        该成立的：``attempts == completed + in_flight + failed``（每一次尝试
        恰好落进一个桶，失败过就永远算在 ``failed`` 里）。
        不该成立的：``entries == completed + in_flight + failed``——重试不新增
        条目，重试后 ``1 != 2``，拿它当对账式会得出「账不平」的假警报。
        """
        ledger = C.IdempotencyLedger(ttl_s=0.0,
                                     retry_policy=C.RETRY_ALLOWED)
        ledger.begin("k", now=1.0)
        self.assert_balanced(ledger, 1, 0, 1, 0)    # 初次准入
        ledger.fail("k", now=2.0)
        self.assert_balanced(ledger, 1, 0, 0, 1)    # 重试前：1 == 0+0+1
        retry = ledger.begin("k", now=3.0)
        self.assertIs(retry.outcome, C.Outcome.RETRY)
        self.assert_balanced(ledger, 2, 0, 1, 1)    # 重试后：2 == 0+1+1
        stats = ledger.stats()
        self.assertEqual((stats.attempts, stats.entries), (2, 1))
        self.assertNotEqual(stats.entries,
                            stats.completed + stats.in_flight + stats.failed)
        self.assertNotEqual(stats.attempts, stats.entries)
        ledger.complete("k", now=4.0)
        self.assert_balanced(ledger, 2, 1, 0, 1)    # 收尾后：2 == 1+0+1

    def test_attempts_counts_attempts_not_entries(self):
        """``attempts`` 是累计尝试次数；``entries`` 是按幂等键去重的存量。"""
        ledger = C.IdempotencyLedger(ttl_s=0.0,
                                     retry_policy=C.RETRY_ALLOWED)
        ledger.begin("k", now=1.0)
        ledger.fail("k", now=2.0)
        ledger.begin("k", now=3.0)
        stats = ledger.stats()
        self.assertEqual((stats.attempts, stats.entries), (2, 1))
        self.assertEqual(stats.failed, 1)   # 失败过一次的事实被保留
        self.assertTrue(stats.balanced)

    def test_stats_snapshot_is_frozen(self):
        stats = C.IdempotencyLedger().stats()
        with self.assertRaises(FrozenInstanceError):
            stats.attempts = 99

    def test_stats_dict_carries_schema_and_balance(self):
        data = C.IdempotencyLedger().stats().as_dict()
        self.assertEqual(data["schema"], C.SCHEMA)
        self.assertTrue(data["balanced"])
        self.assertIn("in_flight", data)

    def test_describe_is_a_non_empty_single_line(self):
        text = C.IdempotencyLedger().stats().describe()
        self.assertIsInstance(text, str)
        self.assertTrue(text.strip())
        self.assertNotIn("\n", text)


class NoClockNoPersistenceTest(unittest.TestCase):
    def test_now_is_required_everywhere(self):
        ledger = C.IdempotencyLedger()
        for call in (ledger.begin, ledger.lookup, ledger.complete,
                     ledger.fail):
            with self.assertRaises(C.LedgerClockError):
                call("k")
        with self.assertRaises(C.LedgerClockError):
            ledger.expire()

    def test_now_rejects_bool_and_non_finite(self):
        ledger = C.IdempotencyLedger()
        for bad in (True, float("nan"), float("inf"), "12", None):
            with self.assertRaises(C.IdempotencyLedgerError):
                ledger.begin("k", now=bad)

    def test_source_does_not_import_time(self):
        source = inspect.getsource(C)
        for probe in ("\nimport time", "from time import", "time.monotonic",
                      "time.time"):
            self.assertNotIn(probe, source)

    def test_source_does_not_touch_checkpoint_store(self):
        """docstring 可以提到它，但 import 行与写文件调用一个都不许有。"""
        source = inspect.getsource(C)
        imports = [line.strip() for line in source.splitlines()
                   if line.strip().startswith(("import ", "from "))]
        self.assertTrue(imports)
        for line in imports:
            self.assertNotIn("checkpoint_store", line)
        for probe in ("open(", "write_text", "os.replace", "json.dump"):
            self.assertNotIn(probe, source)

    def test_has_no_persistence_surface(self):
        for probe in ("save", "load", "persist", "flush", "path"):
            self.assertFalse(
                hasattr(C.IdempotencyLedger, probe),
                "ledger must stay in-memory, found %r" % probe)


class ConcurrencyTest(unittest.TestCase):
    def test_single_winner_under_concurrent_begin(self):
        ledger = C.IdempotencyLedger()
        outcomes = []
        guard = threading.Lock()
        barrier = threading.Barrier(8)

        def worker():
            barrier.wait()
            decision = ledger.begin("shared", now=1.0)
            with guard:
                outcomes.append(decision.outcome)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(outcomes.count(C.Outcome.NEW), 1)
        self.assertEqual(outcomes.count(C.Outcome.IN_FLIGHT), 7)
        self.assertEqual(ledger.stats().attempts, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)

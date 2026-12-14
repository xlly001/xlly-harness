# -*- coding: utf-8 -*-
"""``core/approval_ticket`` 回归测试。

运行（在 ``xlly-harness`` 下）::

    python tests/approval_ticket_test.py -v
    python -O -m unittest tests.approval_ticket_test -v

覆盖（逐条对应任务书）：
  A. 指纹：``1`` / ``True`` / ``"1"`` 三指纹互不相同（三条 ``assertNotEqual``）；
     sha256 形状；嵌套 dict/list 键顺序打乱后指纹不变；列表顺序影响指纹；
     元组等价于列表；环引用 / 非字符串键 / NaN / Inf / 非映射参数显式报错；
     两种 ``PYTHONHASHSEED`` 子进程下指纹逐字节一致；
  B. 五态：``VALID`` / ``EXPIRED`` / ``CONSUMED`` / ``REVOKED`` / ``UNKNOWN``
     各一；五态两两不相等；``UNKNOWN`` 与 ``EXPIRED`` 不同源；
  C. 顺序：先用掉、后过期仍报 ``CONSUMED``；过期票不能被兑现；
     撤销过期票之后报 ``REVOKED``（撤销压过过期）；撤销已兑现票不改口；
     三重叠加（兑现 → 撤销 → 过期）仍报 ``CONSUMED``；
  D. 作用域：工具名不符 / 参数不符 / ``1`` 与 ``"1"`` 不符均拒绝兑现，
     且票据保持 ``VALID``；嵌套参数换键顺序仍可兑现；非 ``VALID`` 不再比对
     作用域（返回状态而不是抛错）；反向锁住「``VALID`` 必比对」；
  E. 一次性：同 ID 二次消费得到 ``CONSUMED``；消费 A 不影响 B；
     8 线程并发消费同一张票，恰好 1 个拿到 ``VALID``、7 个拿到 ``CONSUMED``；
     读-判-写在同一把锁内（AST 取证，不靠 GIL）；
  F. 撤销：二次撤销得到 ``REVOKED``；撤销后旧 ID 不复活；重新签发是新 ID；
     100 张票 ID 互不相同；``revoke`` 返回值对三种状态均与 ``lookup`` 一致；
  G. 时间：``now`` 缺失 / ``None`` / ``bool`` / 字符串 / NaN / Inf 抛
     ``TicketClockError``；模块源码不 import ``time``；
  H. 源码契约：无裸 ``assert``、不用内置 ``hash()``、不 import
     ``os`` / ``sys`` / ``platform``、无平台分支；文件 ≤1200 行、函数 ≤120 行；
  I. i18n：10 语种齐全、占位符跨语种一致、每个 key 都有词条、
     ``format_message`` 首形参叫 ``msg_key``。

本文件只测单个新模块，不接真实工具注册表与真实时钟；``XLLY_DATA`` 在导入前
钉到独立临时目录，结束即删。测试不做任何网络 / 磁盘写入（临时目录除外）。
"""
import ast
import inspect
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402,F401  （确保仓库根在 sys.path）

_BOOT = tempfile.mkdtemp(prefix="xlly-approval-ticket-test-")
os.environ["XLLY_DATA"] = _BOOT

from xlly_harness.core import approval_ticket as C  # noqa: E402
from xlly_harness.i18n import LANGS  # noqa: E402

ROOT = _testpath.ROOT
MODULE_PATH = os.path.join(ROOT, "xlly_harness", "core", "approval_ticket.py")
TEST_PATH = os.path.abspath(__file__)


def tearDownModule():
    shutil.rmtree(_BOOT, ignore_errors=True)


def _store(ttl_s=60.0):
    """新建一张独立的票据库（用例之间不共享状态）。"""
    return C.ApprovalTicketStore(ttl_s=ttl_s)


def _read(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def _parse(path):
    return ast.parse(_read(path))


def _find_function(tree, name):
    """按名字取模块级函数 / 方法定义（取第一个匹配）。"""
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name == name:
                return node
    raise LookupError(name)


# ── A. 作用域指纹 ─────────────────────────────────────────────────
class FingerprintTest(unittest.TestCase):
    def test_int_bool_str_are_distinct(self):
        """任务书要求的三条断言：1 / True / "1" 两两不同指纹。"""
        fp_int = C.args_fingerprint({"n": 1})
        fp_bool = C.args_fingerprint({"n": True})
        fp_str = C.args_fingerprint({"n": "1"})
        self.assertNotEqual(fp_int, fp_bool)
        self.assertNotEqual(fp_int, fp_str)
        self.assertNotEqual(fp_bool, fp_str)

    def test_type_labels_are_explicit(self):
        canonical = C.normalize_args({"n": 1})
        self.assertIn("int:1", canonical)
        self.assertIn("bool:1", C.normalize_args({"n": True}))
        self.assertIn("bool:0", C.normalize_args({"n": False}))
        self.assertIn("str:1:1", C.normalize_args({"n": "1"}))
        self.assertIn("nil", C.normalize_args({"n": None}))

    def test_fingerprint_is_sha256_hex(self):
        fp = C.args_fingerprint({"path": "x"})
        self.assertEqual(len(fp), 64)
        self.assertRegex(fp, r"\A[0-9a-f]{64}\Z")
        self.assertEqual(fp, C.args_fingerprint({"path": "x"}))

    def test_nested_mapping_order_does_not_matter(self):
        left = {"m": {"y": 2, "x": 1}, "l": [1, {"b": True, "a": "z"}]}
        right = {"l": [1, {"a": "z", "b": True}], "m": {"x": 1, "y": 2}}
        self.assertEqual(C.args_fingerprint(left), C.args_fingerprint(right))
        self.assertEqual(C.normalize_args(left), C.normalize_args(right))

    def test_list_order_matters(self):
        self.assertNotEqual(C.args_fingerprint({"l": [1, 2]}),
                            C.args_fingerprint({"l": [2, 1]}))

    def test_tuple_matches_list(self):
        self.assertEqual(C.args_fingerprint({"l": (1, 2)}),
                         C.args_fingerprint({"l": [1, 2]}))

    def test_none_and_empty_mapping_agree(self):
        self.assertEqual(C.args_fingerprint(None), C.args_fingerprint({}))

    def test_float_repr_collapses(self):
        self.assertEqual(C.args_fingerprint({"n": 1.0}),
                         C.args_fingerprint({"n": 1.00}))
        self.assertNotEqual(C.args_fingerprint({"n": 1.0}),
                            C.args_fingerprint({"n": 1}))

    def test_string_length_prefix_avoids_collision(self):
        self.assertNotEqual(C.args_fingerprint({"s": "a:b"}),
                            C.args_fingerprint({"s": "a"}))

    def test_non_finite_rejected(self):
        with self.assertRaises(C.TicketConfigError):
            C.args_fingerprint({"n": float("nan")})
        with self.assertRaises(C.TicketConfigError):
            C.args_fingerprint({"n": float("inf")})

    def test_cycle_rejected(self):
        loop = {}
        loop["self"] = loop
        with self.assertRaises(C.TicketConfigError):
            C.args_fingerprint(loop)

    def test_non_string_key_rejected(self):
        with self.assertRaises(C.TicketConfigError):
            C.args_fingerprint({1: "x"})

    def test_unsupported_type_rejected(self):
        with self.assertRaises(C.TicketConfigError):
            C.args_fingerprint({"when": object()})

    def test_args_must_be_mapping(self):
        with self.assertRaises(C.TicketConfigError):
            C.args_fingerprint(["not", "a", "mapping"])
        with self.assertRaises(C.TicketConfigError):
            C.normalize_args("nope")

    def test_hashseed_independent(self):
        """两种 PYTHONHASHSEED 子进程下的指纹必须逐字节一致。"""
        payload = {"outer": [1, {"y": True, "x": "1"}], "n": 1, "f": False}
        script = (
            "import sys\n"
            "sys.path.insert(0, %r)\n"
            "from xlly_harness.core import approval_ticket as C\n"
            "print(C.args_fingerprint(%r))\n" % (ROOT, payload)
        )
        outputs = []
        for seed in ("0", "12345"):
            env = os.environ.copy()
            env["PYTHONHASHSEED"] = seed
            env["PYTHONIOENCODING"] = "utf-8"
            proc = subprocess.run(
                [sys.executable, "-c", script], cwd=ROOT, env=env,
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            outputs.append(proc.stdout.strip())
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(outputs[0], C.args_fingerprint(payload))


# ── B. 五态与判定顺序 ─────────────────────────────────────────────
class FiveStatesTest(unittest.TestCase):
    def test_valid(self):
        store = _store(ttl_s=60.0)
        ticket = store.issue("run_shell", {"cmd": "ls"}, now=100.0)
        self.assertEqual(store.lookup(ticket.ticket_id, now=100.0),
                         C.TICKET_VALID)
        self.assertEqual(store.lookup(ticket.ticket_id, now=159.999),
                         C.TICKET_VALID)

    def test_expired_at_boundary(self):
        store = _store(ttl_s=60.0)
        ticket = store.issue("run_shell", {"cmd": "ls"}, now=100.0)
        self.assertEqual(ticket.expires_at, 160.0)
        self.assertEqual(store.lookup(ticket.ticket_id, now=160.0),
                         C.TICKET_EXPIRED)
        self.assertEqual(store.lookup(ticket.ticket_id, now=1e9),
                         C.TICKET_EXPIRED)

    def test_consumed(self):
        store = _store(ttl_s=60.0)
        ticket = store.issue("run_shell", {"cmd": "ls"}, now=100.0)
        self.assertEqual(
            store.consume(ticket.ticket_id, "run_shell", {"cmd": "ls"},
                          now=101.0),
            C.TICKET_VALID)
        self.assertEqual(store.lookup(ticket.ticket_id, now=102.0),
                         C.TICKET_CONSUMED)

    def test_revoked(self):
        store = _store(ttl_s=60.0)
        ticket = store.issue("run_shell", {"cmd": "ls"}, now=100.0)
        self.assertEqual(store.revoke(ticket.ticket_id, now=101.0),
                         C.TICKET_REVOKED)
        self.assertEqual(store.lookup(ticket.ticket_id, now=102.0),
                         C.TICKET_REVOKED)

    def test_unknown(self):
        store = _store()
        self.assertEqual(store.lookup("tk-never-issued", now=1.0),
                         C.TICKET_UNKNOWN)
        self.assertEqual(store.revoke("tk-never-issued", now=1.0),
                         C.TICKET_UNKNOWN)
        self.assertEqual(
            store.consume("tk-never-issued", "run_shell", {}, now=1.0),
            C.TICKET_UNKNOWN)

    def test_states_are_pairwise_distinct(self):
        self.assertEqual(len(C.TICKET_STATES), 5)
        for index, left in enumerate(C.TICKET_STATES):
            for right in C.TICKET_STATES[index + 1:]:
                self.assertNotEqual(left, right)
        self.assertIsNot(C.TICKET_UNKNOWN, C.TICKET_EXPIRED)
        self.assertNotEqual(C.TICKET_UNKNOWN, C.TICKET_EXPIRED)

    def test_unknown_is_not_none(self):
        self.assertIsNotNone(C.TICKET_UNKNOWN)
        self.assertIsInstance(C.TICKET_UNKNOWN, str)

    def test_default_ttl_and_per_issue_override(self):
        store = C.ApprovalTicketStore()
        self.assertEqual(store.ttl_s, C.DEFAULT_TTL_S)
        short = store.issue("run_shell", {}, now=0.0, ttl_s=5.0)
        self.assertEqual(short.expires_at, 5.0)
        self.assertEqual(store.lookup(short.ticket_id, now=4.999),
                         C.TICKET_VALID)
        self.assertEqual(store.lookup(short.ticket_id, now=5.0),
                         C.TICKET_EXPIRED)

    def test_ticket_fields(self):
        store = _store(ttl_s=30.0)
        args = {"cmd": "rm -rf /tmp/x", "timeout": 5}
        ticket = store.issue("run_shell", args, now=7.0)
        self.assertEqual(ticket.issued_at, 7.0)
        self.assertEqual(ticket.expires_at, 37.0)
        self.assertEqual(ticket.tool_name, "run_shell")
        self.assertEqual(ticket.fingerprint, C.args_fingerprint(args))
        self.assertIsNone(ticket.consumed_at)
        self.assertIsNone(ticket.revoked_at)
        self.assertEqual(ticket.state_at(8.0), C.TICKET_VALID)


class PrecedenceTest(unittest.TestCase):
    def test_consumed_beats_expired(self):
        """先用掉、后过期，仍必须报 CONSUMED（不许因为时间到了就改口）。"""
        store = _store(ttl_s=10.0)
        ticket = store.issue("run_shell", {"cmd": "ls"}, now=100.0)
        self.assertEqual(
            store.consume(ticket.ticket_id, "run_shell", {"cmd": "ls"},
                          now=105.0),
            C.TICKET_VALID)
        self.assertEqual(store.lookup(ticket.ticket_id, now=9_999.0),
                         C.TICKET_CONSUMED)
        self.assertEqual(
            store.consume(ticket.ticket_id, "run_shell", {"cmd": "ls"},
                          now=9_999.0),
            C.TICKET_CONSUMED)
        self.assertEqual(store.revoke(ticket.ticket_id, now=9_999.0),
                         C.TICKET_CONSUMED)
        self.assertEqual(store.lookup(ticket.ticket_id, now=9_999.0),
                         C.TICKET_CONSUMED)

    def test_expired_cannot_be_consumed(self):
        store = _store(ttl_s=10.0)
        ticket = store.issue("run_shell", {"cmd": "ls"}, now=100.0)
        self.assertEqual(
            store.consume(ticket.ticket_id, "run_shell", {"cmd": "ls"},
                          now=200.0),
            C.TICKET_EXPIRED)
        self.assertEqual(store.lookup(ticket.ticket_id, now=200.0),
                         C.TICKET_EXPIRED)

    def test_revoke_beats_expiry_after_the_fact(self):
        """撤销已过期票：返回值与 ``lookup`` 都必须是 ``REVOKED``（语义 A）。"""
        store = _store(ttl_s=10.0)
        ticket = store.issue("run_shell", {"cmd": "ls"}, now=100.0)
        self.assertEqual(store.revoke(ticket.ticket_id, now=200.0),
                         C.TICKET_REVOKED)
        self.assertEqual(store.lookup(ticket.ticket_id, now=201.0),
                         C.TICKET_REVOKED)

    def test_triple_overlap_stays_consumed(self):
        """兑现 → 撤销 → 过期 三重叠加，最终仍报 ``CONSUMED``。

        ``CONSUMED`` 在判定顺序最前，因此后发生的撤销与过期都不能改口。
        """
        store = _store(ttl_s=10.0)
        ticket = store.issue("run_shell", {"cmd": "ls"}, now=100.0)
        self.assertEqual(
            store.consume(ticket.ticket_id, "run_shell", {"cmd": "ls"},
                          now=101.0),
            C.TICKET_VALID)
        self.assertEqual(store.revoke(ticket.ticket_id, now=102.0),
                         C.TICKET_CONSUMED)
        self.assertEqual(store.lookup(ticket.ticket_id, now=9_999.0),
                         C.TICKET_CONSUMED)
        self.assertEqual(
            store.consume(ticket.ticket_id, "run_shell", {"cmd": "ls"},
                          now=9_999.0),
            C.TICKET_CONSUMED)

    def test_revoking_consumed_stays_consumed(self):
        store = _store(ttl_s=10.0)
        ticket = store.issue("run_shell", {"cmd": "ls"}, now=100.0)
        store.consume(ticket.ticket_id, "run_shell", {"cmd": "ls"}, now=101.0)
        self.assertEqual(store.revoke(ticket.ticket_id, now=102.0),
                         C.TICKET_CONSUMED)
        self.assertEqual(store.lookup(ticket.ticket_id, now=102.0),
                         C.TICKET_CONSUMED)

    def test_state_at_requires_clock(self):
        store = _store()
        ticket = store.issue("run_shell", {}, now=0.0)
        self.assertEqual(ticket.state_at(1.0), C.TICKET_VALID)
        with self.assertRaises(C.TicketClockError):
            ticket.state_at()


# ── D. 作用域 ─────────────────────────────────────────────────────
class ScopeTest(unittest.TestCase):
    def test_matching_scope_is_accepted(self):
        store = _store()
        ticket = store.issue("run_shell", {"cmd": "ls"}, now=0.0)
        self.assertEqual(
            store.consume(ticket.ticket_id, "run_shell", {"cmd": "ls"},
                          now=1.0),
            C.TICKET_VALID)

    def test_wrong_tool_is_rejected_without_consuming(self):
        store = _store()
        ticket = store.issue("run_shell", {"cmd": "ls"}, now=0.0)
        with self.assertRaises(C.TicketScopeError) as ctx:
            store.consume(ticket.ticket_id, "write_file", {"cmd": "ls"},
                          now=1.0)
        self.assertIn(ticket.ticket_id, str(ctx.exception))
        self.assertEqual(store.lookup(ticket.ticket_id, now=1.0),
                         C.TICKET_VALID)
        self.assertEqual(
            store.consume(ticket.ticket_id, "run_shell", {"cmd": "ls"},
                          now=2.0),
            C.TICKET_VALID)

    def test_wrong_args_are_rejected_without_consuming(self):
        store = _store()
        ticket = store.issue("run_shell", {"cmd": "ls"}, now=0.0)
        with self.assertRaises(C.TicketScopeError):
            store.consume(ticket.ticket_id, "run_shell", {"cmd": "rm -rf /"},
                          now=1.0)
        self.assertEqual(store.lookup(ticket.ticket_id, now=1.0),
                         C.TICKET_VALID)

    def test_type_difference_is_a_scope_mismatch(self):
        store = _store()
        ticket = store.issue("run_shell", {"n": 1}, now=0.0)
        with self.assertRaises(C.TicketScopeError):
            store.consume(ticket.ticket_id, "run_shell", {"n": "1"}, now=1.0)
        with self.assertRaises(C.TicketScopeError):
            store.consume(ticket.ticket_id, "run_shell", {"n": True}, now=1.0)
        self.assertEqual(store.lookup(ticket.ticket_id, now=1.0),
                         C.TICKET_VALID)
        self.assertEqual(
            store.consume(ticket.ticket_id, "run_shell", {"n": 1}, now=1.0),
            C.TICKET_VALID)

    def test_nested_key_order_is_same_scope(self):
        store = _store()
        ticket = store.issue("run_shell", {"opt": {"b": 2, "a": 1}}, now=0.0)
        self.assertEqual(
            store.consume(ticket.ticket_id, "run_shell",
                          {"opt": {"a": 1, "b": 2}}, now=1.0),
            C.TICKET_VALID)

    def test_non_valid_state_skips_scope_check(self):
        """已过期/已撤销的票不再比对作用域：返回状态，不抛作用域错误。"""
        store = _store(ttl_s=10.0)
        ticket = store.issue("run_shell", {"cmd": "ls"}, now=0.0)
        self.assertEqual(
            store.consume(ticket.ticket_id, "other_tool", {"cmd": "ls"},
                          now=50.0),
            C.TICKET_EXPIRED)
        store.revoke(ticket.ticket_id, now=51.0)
        self.assertEqual(
            store.consume(ticket.ticket_id, "other_tool", {"cmd": "ls"},
                          now=52.0),
            C.TICKET_REVOKED)

    def test_scope_does_not_leak_across_tickets(self):
        store = _store()
        first = store.issue("run_shell", {"cmd": "ls"}, now=0.0)
        second = store.issue("write_file", {"path": "x"}, now=0.0)
        with self.assertRaises(C.TicketScopeError):
            store.consume(first.ticket_id, "write_file", {"path": "x"},
                          now=1.0)
        self.assertEqual(store.lookup(second.ticket_id, now=1.0),
                         C.TICKET_VALID)
        self.assertEqual(
            store.consume(second.ticket_id, "write_file", {"path": "x"},
                          now=2.0),
            C.TICKET_VALID)


# ── E. 一次性 ─────────────────────────────────────────────────────
class OneShotTest(unittest.TestCase):
    def test_second_consume_reports_consumed(self):
        store = _store()
        ticket = store.issue("run_shell", {"cmd": "ls"}, now=0.0)
        self.assertEqual(
            store.consume(ticket.ticket_id, "run_shell", {"cmd": "ls"},
                          now=1.0),
            C.TICKET_VALID)
        self.assertEqual(
            store.consume(ticket.ticket_id, "run_shell", {"cmd": "ls"},
                          now=2.0),
            C.TICKET_CONSUMED)
        self.assertEqual(store.lookup(ticket.ticket_id, now=3.0),
                         C.TICKET_CONSUMED)

    def test_consuming_one_ticket_leaves_the_other_valid(self):
        store = _store()
        first = store.issue("run_shell", {"cmd": "ls"}, now=0.0)
        second = store.issue("run_shell", {"cmd": "ls"}, now=0.0)
        self.assertNotEqual(first.ticket_id, second.ticket_id)
        store.consume(first.ticket_id, "run_shell", {"cmd": "ls"}, now=1.0)
        self.assertEqual(store.lookup(second.ticket_id, now=1.0),
                         C.TICKET_VALID)
        self.assertEqual(
            store.consume(second.ticket_id, "run_shell", {"cmd": "ls"},
                          now=2.0),
            C.TICKET_VALID)

    def test_len_counts_tickets_not_redemptions(self):
        store = _store()
        self.assertEqual(len(store), 0)
        ticket = store.issue("run_shell", {"cmd": "ls"}, now=0.0)
        self.assertEqual(len(store), 1)
        store.consume(ticket.ticket_id, "run_shell", {"cmd": "ls"}, now=1.0)
        self.assertEqual(len(store), 1)

    def test_concurrent_consume_grants_exactly_once(self):
        store = _store()
        ticket = store.issue("run_shell", {"cmd": "ls"}, now=0.0)
        results = []
        results_lock = threading.Lock()
        barrier = threading.Barrier(8)

        def worker():
            barrier.wait()
            state = store.consume(ticket.ticket_id, "run_shell",
                                  {"cmd": "ls"}, now=1.0)
            with results_lock:
                results.append(state)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertEqual(len(results), 8)
        self.assertEqual(results.count(C.TICKET_VALID), 1)
        self.assertEqual(results.count(C.TICKET_CONSUMED), 7)


# ── F. 撤销 ───────────────────────────────────────────────────────
class RevokeTest(unittest.TestCase):
    def test_second_revoke_reports_revoked(self):
        store = _store()
        ticket = store.issue("run_shell", {"cmd": "ls"}, now=0.0)
        self.assertEqual(store.revoke(ticket.ticket_id, now=1.0),
                         C.TICKET_REVOKED)
        self.assertEqual(store.revoke(ticket.ticket_id, now=2.0),
                         C.TICKET_REVOKED)
        self.assertEqual(store.lookup(ticket.ticket_id, now=2.0),
                         C.TICKET_REVOKED)

    def test_revoke_returns_match_lookup_for_three_states(self):
        """三种状态下 ``revoke`` 的返回值必须与随后 ``lookup`` 一致。

        这正是「两套语义各取一半」会暴露的地方：返回 ``EXPIRED`` 而状态是
        ``REVOKED`` 属于自相矛盾，调用方会据此判断「撤销没生效」。
        """
        store = _store(ttl_s=10.0)
        # 1. VALID 票
        valid = store.issue("run_shell", {"cmd": "ls"}, now=0.0)
        self.assertEqual(store.revoke(valid.ticket_id, now=1.0),
                         C.TICKET_REVOKED)
        self.assertEqual(store.lookup(valid.ticket_id, now=1.0),
                         C.TICKET_REVOKED)
        # 2. 已过期票（语义 A：内部记账，返回值也必须是 REVOKED）
        expired = store.issue("run_shell", {"cmd": "ls"}, now=0.0)
        self.assertEqual(store.lookup(expired.ticket_id, now=50.0),
                         C.TICKET_EXPIRED)
        self.assertEqual(store.revoke(expired.ticket_id, now=51.0),
                         C.TICKET_REVOKED)
        self.assertEqual(store.lookup(expired.ticket_id, now=51.0),
                         C.TICKET_REVOKED)
        # 3. 已兑现票：no-op，返回 CONSUMED，且不产生 revoked_at 记账
        consumed = store.issue("run_shell", {"cmd": "ls"}, now=0.0)
        store.consume(consumed.ticket_id, "run_shell", {"cmd": "ls"}, now=1.0)
        self.assertEqual(store.revoke(consumed.ticket_id, now=2.0),
                         C.TICKET_CONSUMED)
        self.assertEqual(store.lookup(consumed.ticket_id, now=2.0),
                         C.TICKET_CONSUMED)
        self.assertIsNone(store._tickets[consumed.ticket_id].revoked_at)

    def test_old_ticket_never_revives_after_reissue(self):
        store = _store()
        old = store.issue("run_shell", {"cmd": "ls"}, now=0.0)
        store.revoke(old.ticket_id, now=1.0)
        new = store.issue("run_shell", {"cmd": "ls"}, now=2.0)
        self.assertNotEqual(old.ticket_id, new.ticket_id)
        self.assertEqual(store.lookup(old.ticket_id, now=3.0),
                         C.TICKET_REVOKED)
        self.assertEqual(
            store.consume(old.ticket_id, "run_shell", {"cmd": "ls"},
                          now=3.0),
            C.TICKET_REVOKED)
        self.assertEqual(
            store.consume(new.ticket_id, "run_shell", {"cmd": "ls"},
                          now=3.0),
            C.TICKET_VALID)

    def test_revoke_after_consume_does_not_resurrect(self):
        store = _store()
        ticket = store.issue("run_shell", {"cmd": "ls"}, now=0.0)
        store.consume(ticket.ticket_id, "run_shell", {"cmd": "ls"}, now=1.0)
        store.revoke(ticket.ticket_id, now=2.0)
        self.assertEqual(
            store.consume(ticket.ticket_id, "run_shell", {"cmd": "ls"},
                          now=3.0),
            C.TICKET_CONSUMED)

    def test_ids_are_unique(self):
        store = _store(ttl_s=10_000.0)
        ids = {store.issue("run_shell", {"i": i}, now=0.0).ticket_id
               for i in range(100)}
        self.assertEqual(len(ids), 100)
        self.assertEqual(len(store), 100)

    def test_ids_are_not_sequential_guessable(self):
        store = _store()
        ticket = store.issue("run_shell", {}, now=0.0)
        self.assertTrue(ticket.ticket_id.startswith("tk-"))
        self.assertGreater(len(ticket.ticket_id), len("tk-1-") + 16)
        self.assertNotEqual(store.issue("run_shell", {}, now=0.0).ticket_id,
                            store.issue("run_shell", {}, now=0.0).ticket_id)


# ── G. 时间与配置校验 ─────────────────────────────────────────────
class ClockAndConfigTest(unittest.TestCase):
    def test_missing_now_on_every_entry_point(self):
        store = _store()
        with self.assertRaises(C.TicketClockError):
            store.issue("run_shell", {})
        with self.assertRaises(C.TicketClockError):
            store.lookup("tk-x")
        with self.assertRaises(C.TicketClockError):
            store.consume("tk-x", "run_shell", {})
        with self.assertRaises(C.TicketClockError):
            store.revoke("tk-x")

    def test_invalid_now_values(self):
        store = _store()
        for bad in (None, True, False, "100", float("nan"), float("inf")):
            with self.assertRaises(C.TicketClockError):
                store.issue("run_shell", {}, now=bad)
        self.assertEqual(len(store), 0)

    def test_issue_requires_tool_name(self):
        store = _store()
        for bad in ("", "   ", 123, None):
            with self.assertRaises(C.TicketConfigError):
                store.issue(bad, {}, now=0.0)

    def test_ticket_id_must_be_string(self):
        store = _store()
        for bad in (123, None, "", "  "):
            with self.assertRaises(C.TicketConfigError):
                store.lookup(bad, now=0.0)

    def test_ttl_must_be_finite_and_positive(self):
        for bad in (0, -1, 0.0, -0.5, True, float("nan"), float("inf"),
                    "60"):
            with self.assertRaises(C.TicketConfigError):
                C.ApprovalTicketStore(ttl_s=bad)
        store = _store()
        with self.assertRaises(C.TicketConfigError):
            store.issue("run_shell", {}, now=0.0, ttl_s=0)

    def test_source_does_not_import_time(self):
        tree = _parse(MODULE_PATH)
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0]
                                for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertNotIn("time", imported)
        self.assertNotIn("datetime", imported)

    def test_source_does_not_use_builtin_hash(self):
        for node in ast.walk(_parse(MODULE_PATH)):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotEqual(node.func.id, "hash")


# ── H. 源码契约 ───────────────────────────────────────────────────
class SourceContractTest(unittest.TestCase):
    def test_no_bare_assert_in_module(self):
        nodes = [node for node in ast.walk(_parse(MODULE_PATH))
                 if isinstance(node, ast.Assert)]
        self.assertEqual(nodes, [])

    def test_no_platform_branching_in_module(self):
        source = _read(MODULE_PATH)
        for token in ("os.name", "sys.platform", "platform.system",
                      "import os", "import sys", "import platform"):
            self.assertNotIn(token, source)
        imported = set()
        for node in ast.walk(_parse(MODULE_PATH)):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0]
                                for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        for name in ("os", "sys", "platform"):
            self.assertNotIn(name, imported)

    def test_module_has_no_print_calls(self):
        """库代码不向 stdout 输出（``args_fingerprint(`` 这类子串不算 print 调用）。"""
        for node in ast.walk(_parse(MODULE_PATH)):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotEqual(node.func.id, "print")

    def test_consume_read_judge_write_holds_one_lock(self):
        """``consume`` 的读-判-写必须在同一次 ``with self._lock`` 内。

        不靠 GIL 的单步原子性：``dict`` 单次操作原子，但
        「读状态 + 判断 + 写状态」三步复合不是。
        """
        func = _find_function(_parse(MODULE_PATH), "consume")
        blocks = [node for node in ast.walk(func) if isinstance(node, ast.With)]
        self.assertEqual(len(blocks), 1)
        context = blocks[0].items[0].context_expr
        self.assertIsInstance(context, ast.Attribute)
        self.assertEqual(context.attr, "_lock")
        inside = ast.dump(ast.Module(body=blocks[0].body, type_ignores=[]))
        self.assertIn("_tickets", inside)           # 读
        self.assertIn("state_at", inside)            # 判
        self.assertIn("replace", inside)             # 写
        self.assertIn("TicketScopeError", inside)    # 作用域比对也在锁内

    def test_scope_error_raised_only_behind_valid_gate(self):
        """``TicketScopeError`` 只允许在「非 ``VALID`` 已提前 return」之后抛出。

        反向锁：跳过作用域比对只能发生在非 ``VALID`` 分支，不许扩散成
        「全都不比对」。

        **保护范围仅限 ``consume``**：将来若新增第二个写入口（``consume_many``、
        批量核销之类），必须把这条断言按同一形状复制过去——否则新入口里漏掉
        作用域比对，本用例仍会全绿，等于没有守卫。
        """
        func = _find_function(_parse(MODULE_PATH), "consume")
        block = next(node for node in ast.walk(func)
                     if isinstance(node, ast.With))
        body = block.body
        index = None
        for position, statement in enumerate(body):
            if not isinstance(statement, ast.If):
                continue
            raises = [item for item in ast.walk(statement)
                      if isinstance(item, ast.Raise)]
            if raises:
                self.assertEqual(len(raises), 1)
                index = position
        self.assertIsNotNone(index)
        self.assertGreater(index, 0)
        gate = body[index - 1]
        self.assertIsInstance(gate, ast.If)
        self.assertIsInstance(gate.test, ast.Compare)
        self.assertIsInstance(gate.test.ops[0], ast.IsNot)
        self.assertIsInstance(gate.test.left, ast.Name)
        self.assertEqual(gate.test.left.id, "state")
        self.assertIsInstance(gate.test.comparators[0], ast.Name)
        self.assertEqual(gate.test.comparators[0].id, "TICKET_VALID")
        self.assertEqual(len(gate.body), 1)
        self.assertIsInstance(gate.body[0], ast.Return)
        self.assertIsInstance(gate.body[0].value, ast.Name)
        self.assertEqual(gate.body[0].value.id, "state")

    def test_docstrings_lock_operation_view_and_lifetime(self):
        """裁定要求写死进 docstring 的几句，必须能在这里断言到。"""
        module_doc = C.__doc__ or ""
        store_doc = C.ApprovalTicketStore.__doc__ or ""
        consume_doc = inspect.getdoc(C.ApprovalTicketStore.consume) or ""
        revoke_doc = inspect.getdoc(C.ApprovalTicketStore.revoke) or ""
        self.assertIn("本次操作结论", consume_doc)
        self.assertIn("lookup", consume_doc)
        self.assertIn("no-op", revoke_doc)
        self.assertIn("审计", revoke_doc)
        self.assertIn("会话结束即丢弃", module_doc)
        self.assertIn("不得跨会话或长期驻留复用", module_doc)
        self.assertIn("按实测单条外推", module_doc)
        self.assertIn("24992", module_doc)
        self.assertIn("进程内唯一", module_doc)
        self.assertIn("一张永不过期的同意票据，正是本模块要消灭的形态", store_doc)

    def test_schema_constant(self):
        self.assertEqual(C.SCHEMA, "xlly.approval_ticket/1")
        self.assertEqual(C.DEFAULT_TTL_S, 300.0)

    def test_file_and_function_budget(self):
        for path in (MODULE_PATH, TEST_PATH):
            with open(path, "r", encoding="utf-8") as handle:
                lines = handle.readlines()
            self.assertLessEqual(len(lines), 1200, path)
            for node in ast.walk(ast.parse("".join(lines))):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    length = (node.end_lineno or node.lineno) - node.lineno
                    self.assertLessEqual(length, 120,
                                         "%s::%s" % (path, node.name))


# ── I. i18n ───────────────────────────────────────────────────────
class I18nTest(unittest.TestCase):
    def test_ten_languages_per_entry(self):
        self.assertEqual(len(C.I18N_ENTRIES), len(C.MESSAGE_KEYS))
        for msg_key, table in C.I18N_ENTRIES.items():
            self.assertEqual(set(table), set(C.I18N_LANGS), msg_key)
            self.assertEqual(len(table), 10, msg_key)

    def test_langs_match_project_i18n(self):
        self.assertEqual(tuple(C.I18N_LANGS), tuple(LANGS))

    def test_every_message_key_has_an_entry(self):
        for name, msg_key in C.MESSAGE_KEYS.items():
            self.assertIn(msg_key, C.I18N_ENTRIES, name)

    def test_placeholders_match_across_languages(self):
        pattern = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
        for msg_key, table in C.I18N_ENTRIES.items():
            expected = set(pattern.findall(table["zh"]))
            for lang, template in table.items():
                self.assertEqual(set(pattern.findall(template)), expected,
                                 "%s/%s" % (msg_key, lang))

    def test_format_message_first_parameter_is_msg_key(self):
        params = list(inspect.signature(C.format_message).parameters)
        self.assertEqual(params[0], "msg_key")
        self.assertNotEqual(params[0], "key")

    def test_format_message_accepts_key_kwarg(self):
        text = C.format_message(C.MESSAGE_KEYS["scope"], ticket_id="tk-1",
                                tool_name="run_shell", key="no-collision")
        self.assertIn("tk-1", text)
        self.assertIn("run_shell", text)

    def test_format_message_renders_every_key(self):
        samples = {
            C.MESSAGE_KEYS["now"]: {"value": "<missing>"},
            C.MESSAGE_KEYS["config"]: {"field": "now", "value": "None",
                                       "expectation": "a finite number"},
            C.MESSAGE_KEYS["tool_name"]: {"type": "int"},
            C.MESSAGE_KEYS["ticket_id"]: {"type": "int"},
            C.MESSAGE_KEYS["args_type"]: {"type": "list"},
            C.MESSAGE_KEYS["args_value"]: {"path": "$.x", "type": "object"},
            C.MESSAGE_KEYS["cycle"]: {"path": "$.self"},
            C.MESSAGE_KEYS["non_finite"]: {"path": "$.n", "value": "nan"},
            C.MESSAGE_KEYS["scope"]: {"ticket_id": "tk-1",
                                      "tool_name": "run_shell"},
        }
        for lang in C.I18N_LANGS:
            for msg_key, params in samples.items():
                text = C.format_message(msg_key, lang=lang, **params)
                self.assertNotIn("{", text, "%s/%s" % (msg_key, lang))
                self.assertTrue(text.strip())

    def test_format_message_unknown_key_returns_key(self):
        self.assertEqual(C.format_message("no.such.key"), "no.such.key")


if __name__ == "__main__":
    unittest.main(verbosity=2)

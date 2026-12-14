# -*- coding: utf-8 -*-
"""audit_trace 回归：只追加、票据缺省二分、因果链、重放、脱敏、时钟与 i18n。

运行：
    python -m unittest tests.audit_trace_test -v
    python -O -m unittest tests.audit_trace_test -v
    python tests/audit_trace_test.py

覆盖：
  · 写 5 条后历史长度 5，逐条 ``dataclasses.asdict`` 深比较与写入时一致；
  · ``ticket_id=None``（不需要审批）与 ``ticket_id=""``（本该有票却没票）
    严格区分，后者抛 ``MissingTicket``；失败写入不消耗序号；
  · ``parent_id`` 链：多根合法、悬空父报位置、自引用/双条目环均被拒绝；
  · ``replay()`` 按 ``(decided_at, seq)`` 排序，已按序写入时与存储顺序逐字相同；
  · 脱敏：密钥键 + 长度 ≥16 才掩码，原文不出现在 ``dumps``；``password:
    hunter2`` 因值短于 16 **当前不命中**（既有安全口径，不偷偷放宽）；
  · 模块不 import time，``decided_at`` 必填且拒绝 bool / NaN / inf；
  · i18n 词条 10 语种齐全、占位符一致、helper 第一个形参叫 msg_key；
  · 摘要：sha256 + canonical JSON，与 handoff_protocol 复算逐字节相同；
    乱序 ``from_entries`` 与顺序 ``append`` 得到同一份摘要（输入面是按
    ``seq`` 排序的记录集合，入参顺序无语义）；
  · 门槛两处对照：只读 ``secret_redactor.py`` 源码文本取长度门槛，与本模块
    ``MIN_SECRET_LENGTH`` 比对，文件缺失时带可见理由 skip，绝不 import 它；
  · 文件 ≤1200 行、任一函数跨度 ≤120 行、无平台分支、无时钟调用、无 round 调用。

被测模块无 I/O，但仍按项目惯例把数据根指到临时目录，避免包导入触碰真实 data/。
"""
import atexit
import dataclasses
import hashlib
import inspect
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-audit-trace-")
os.environ.setdefault("XLLY_LANG", "zh")
atexit.register(shutil.rmtree, os.environ["XLLY_DATA"], True)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import audit_trace as AT  # noqa: E402

_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)(?::[^{}]*)?\}")


def fresh():
    """每个用例一条全新轨迹，避免跨用例状态残留。"""
    return AT.AuditTrace()


def sample_entry(entry_id, seq, parent_id=None, ticket_id=None, detail=None,
                 decided_at=1, policy=None):
    """直接构造条目（用于模拟从日志恢复 / 绕过库做链校验）。"""
    return AT.AuditEntry(
        entry_id=entry_id,
        seq=seq,
        actor="dev-1",
        action="step",
        decided_at=decided_at,
        policy_decision=AT.POLICY_LOCAL_OK if policy is None else policy,
        parent_id=parent_id,
        ticket_id=ticket_id,
        detail={} if detail is None else detail,
    )


class AppendOnlyTest(unittest.TestCase):
    """写接口只能追加；历史条目不可变、不可删。"""

    def test_five_appends_keep_all_history(self):
        trace = fresh()
        written = []
        for tick in range(5):
            entry = trace.append("dev-1", "step-%d" % tick, tick,
                                 AT.POLICY_LOCAL_OK)
            written.append(dataclasses.asdict(entry))
        self.assertEqual(len(trace), 5)
        self.assertEqual(len(trace.entries()), 5)
        self.assertEqual([dataclasses.asdict(item) for item in trace.entries()],
                         written)

    def test_entries_snapshot_is_tuple(self):
        trace = fresh()
        trace.append("dev-1", "a", 1, AT.POLICY_LOCAL_OK)
        self.assertIsInstance(trace.entries(), tuple)
        self.assertIsInstance(trace.replay(), tuple)

    def test_history_is_not_rewritten_by_later_appends(self):
        trace = fresh()
        first = trace.append("dev-1", "a", 1, AT.POLICY_LOCAL_OK,
                             detail={"path": "a/b", "nested": {"n": 1}})
        before = dataclasses.asdict(first)
        for tick in range(2, 6):
            trace.append("dev-1", "a%d" % tick, tick, AT.POLICY_LOCAL_OK)
        self.assertEqual(dataclasses.asdict(trace.get(first.entry_id)), before)
        self.assertEqual(trace.get(first.entry_id).detail["nested"], {"n": 1})

    def test_detail_is_deep_copied_on_write(self):
        trace = fresh()
        source = {"path": "a/b", "nested": {"n": 1}}
        entry = trace.append("dev-1", "a", 1, AT.POLICY_LOCAL_OK, detail=source)
        source["path"] = "changed"
        source["nested"]["n"] = 2
        self.assertEqual(trace.get(entry.entry_id).detail,
                         {"path": "a/b", "nested": {"n": 1}})

    def test_no_mutation_api_exists(self):
        trace = fresh()
        for name in ("update", "delete", "remove", "pop", "clear", "insert",
                     "purge", "truncate"):
            self.assertFalse(hasattr(trace, name), name)

    def test_entry_ids_and_seq_are_monotonic(self):
        trace = fresh()
        entries = [trace.append("dev-1", "a", tick, AT.POLICY_LOCAL_OK)
                   for tick in range(3)]
        self.assertEqual([item.entry_id for item in entries],
                         ["at-000001", "at-000002", "at-000003"])
        self.assertEqual([item.seq for item in entries], [1, 2, 3])
        self.assertEqual(trace.entries(), tuple(entries))

    def test_no_ring_buffer_truncation(self):
        """模块不封顶：写 200 条仍保留 200 条，首条不被淘汰。"""
        trace = fresh()
        for tick in range(200):
            trace.append("dev-1", "step-%d" % tick, tick, AT.POLICY_LOCAL_OK)
        self.assertEqual(len(trace), 200)
        self.assertEqual(trace.entries()[0].action, "step-0")
        self.assertEqual(trace.entries()[-1].action, "step-199")
        self.assertEqual(trace.entries()[0].seq, 1)


class TicketDistinctionTest(unittest.TestCase):
    """``None`` 与 ``""`` 必须分开：前者是不需要，后者是漏洞。"""

    def test_none_means_no_ticket_needed(self):
        trace = fresh()
        entry = trace.append("dev-1", "read_status", 1, AT.POLICY_LOCAL_OK,
                             ticket_id=None)
        self.assertIsNone(entry.ticket_id)
        self.assertEqual(len(trace), 1)

    def test_empty_string_raises_missing_ticket(self):
        trace = fresh()
        with self.assertRaises(AT.MissingTicket) as ctx:
            trace.append("dev-1", "rm_rf", 1, AT.POLICY_MUST_ASK, ticket_id="")
        self.assertEqual(ctx.exception.message_key,
                         AT.MESSAGE_KEYS["missing_ticket"])
        self.assertIn("rm_rf", str(ctx.exception))
        self.assertEqual(len(trace), 0)

    def test_whitespace_only_ticket_is_missing(self):
        with self.assertRaises(AT.MissingTicket):
            fresh().append("dev-1", "a", 1, AT.POLICY_MUST_ASK, ticket_id="   ")

    def test_non_string_ticket_is_config_error(self):
        trace = fresh()
        with self.assertRaises(AT.TraceConfigError) as ctx:
            trace.append("dev-1", "a", 1, AT.POLICY_MUST_ASK, ticket_id=123)
        self.assertEqual(ctx.exception.field, "ticket_id")
        self.assertEqual(len(trace), 0)

    def test_direct_construction_also_rejects_empty_ticket(self):
        with self.assertRaises(AT.MissingTicket):
            sample_entry("at-000001", 1, ticket_id="")

    def test_failed_append_does_not_consume_seq(self):
        trace = fresh()
        trace.append("dev-1", "a", 1, AT.POLICY_LOCAL_OK)
        with self.assertRaises(AT.MissingTicket):
            trace.append("dev-1", "b", 2, AT.POLICY_MUST_ASK, ticket_id="")
        entry = trace.append("dev-1", "c", 3, AT.POLICY_LOCAL_OK)
        self.assertEqual(entry.seq, 2)
        self.assertEqual(len(trace), 2)


class CausalChainTest(unittest.TestCase):
    """``parent_id`` 构链：多根合法，悬空与环都要带位置报错。"""

    def test_multiple_roots_are_allowed(self):
        trace = fresh()
        trace.append("dev-1", "a", 1, AT.POLICY_LOCAL_OK)
        trace.append("dev-1", "b", 2, AT.POLICY_LOCAL_OK)
        self.assertIsNone(trace.check())

    def test_valid_chain_passes(self):
        trace = fresh()
        root = trace.append("dev-1", "root", 1, AT.POLICY_LOCAL_OK)
        child = trace.append("dev-1", "child", 2, AT.POLICY_LOCAL_OK,
                             parent_id=root.entry_id)
        leaf = trace.append("dev-1", "leaf", 3, AT.POLICY_LOCAL_OK,
                            parent_id=child.entry_id)
        self.assertEqual(leaf.parent_id, child.entry_id)
        self.assertIsNone(trace.check())

    def test_dangling_parent_reports_position(self):
        trace = fresh()
        trace.append("dev-1", "root", 1, AT.POLICY_LOCAL_OK)
        with self.assertRaises(AT.DanglingParentError) as ctx:
            trace.append("dev-1", "orphan", 2, AT.POLICY_LOCAL_OK,
                         parent_id="at-999999")
        error = ctx.exception
        self.assertEqual(error.position, "at-000002")
        self.assertEqual(error.parent_id, "at-999999")
        self.assertIn("at-999999", str(error))
        self.assertEqual(len(trace), 1)

    def test_self_parent_is_cycle(self):
        with self.assertRaises(AT.ChainCycleError) as ctx:
            sample_entry("at-000001", 1, parent_id="at-000001")
        self.assertEqual(ctx.exception.position, "at-000001")
        self.assertEqual(ctx.exception.path, ("at-000001", "at-000001"))

    def test_two_entry_cycle_is_detected(self):
        first = sample_entry("at-a", 1, parent_id="at-b")
        second = sample_entry("at-b", 2, parent_id="at-a")
        with self.assertRaises(AT.ChainCycleError) as ctx:
            AT.check_chain([first, second])
        error = ctx.exception
        self.assertIn(error.position, ("at-a", "at-b"))
        self.assertIn("at-a", error.path)
        self.assertIn("at-b", error.path)

    def test_from_entries_rejects_cycle(self):
        first = sample_entry("at-a", 1, parent_id="at-b")
        second = sample_entry("at-b", 2, parent_id="at-a")
        with self.assertRaises(AT.ChainCycleError):
            AT.AuditTrace.from_entries([first, second])

    def test_from_entries_rejects_dangling_parent(self):
        root = sample_entry("at-a", 1)
        orphan = sample_entry("at-b", 2, parent_id="at-ghost")
        with self.assertRaises(AT.DanglingParentError) as ctx:
            AT.AuditTrace.from_entries([root, orphan])
        self.assertEqual(ctx.exception.position, "at-b")
        self.assertEqual(ctx.exception.parent_id, "at-ghost")

    def test_check_chain_rejects_duplicate_id_and_seq(self):
        with self.assertRaises(AT.TraceConfigError) as ctx:
            AT.check_chain([sample_entry("at-a", 1),
                            sample_entry("at-a", 2)])
        self.assertEqual(ctx.exception.field, "entry_id")
        with self.assertRaises(AT.TraceConfigError) as ctx:
            AT.check_chain([sample_entry("at-a", 1),
                            sample_entry("at-b", 1)])
        self.assertEqual(ctx.exception.field, "seq")

    def test_from_entries_sorts_by_seq(self):
        trace = AT.AuditTrace.from_entries(
            [sample_entry("at-b", 2), sample_entry("at-a", 1)])
        self.assertEqual([item.entry_id for item in trace.entries()],
                         ["at-a", "at-b"])
        resumed = trace.append("dev-1", "next", 3, AT.POLICY_LOCAL_OK)
        self.assertEqual((resumed.entry_id, resumed.seq), ("at-000003", 3))


class ReplayTest(unittest.TestCase):
    """重放必须确定：时间优先、同一时刻按序号。"""

    def test_ordered_writes_replay_byte_identical(self):
        trace = fresh()
        for tick in range(4):
            trace.append("dev-1", "step-%d" % tick, tick, AT.POLICY_LOCAL_OK,
                         detail={"n": tick})
        self.assertEqual(trace.replay(), trace.entries())
        self.assertEqual(trace.dumps(), trace.render(trace.replay()))
        self.assertEqual(
            [dataclasses.asdict(item) for item in trace.replay()],
            [dataclasses.asdict(item) for item in trace.entries()])

    def test_replay_sorts_by_time(self):
        trace = fresh()
        trace.append("dev-1", "late", 5, AT.POLICY_LOCAL_OK)
        trace.append("dev-1", "early", 1, AT.POLICY_LOCAL_OK)
        trace.append("dev-1", "middle", 3, AT.POLICY_LOCAL_OK)
        self.assertEqual([item.action for item in trace.replay()],
                         ["early", "middle", "late"])
        self.assertEqual([item.action for item in trace.entries()],
                         ["late", "early", "middle"])

    def test_same_decided_at_uses_seq(self):
        trace = fresh()
        trace.append("dev-1", "first", 7, AT.POLICY_LOCAL_OK)
        trace.append("dev-1", "second", 7, AT.POLICY_LOCAL_OK)
        self.assertEqual([item.action for item in trace.replay()],
                         ["first", "second"])
        self.assertEqual([item.seq for item in trace.replay()], [1, 2])

    def test_replay_is_a_new_tuple_each_call(self):
        trace = fresh()
        trace.append("dev-1", "a", 1, AT.POLICY_LOCAL_OK)
        self.assertIsNot(trace.replay(), trace.replay())
        self.assertEqual(trace.replay(), trace.replay())


class DigestTest(unittest.TestCase):
    """摘要口径：sha256 + canonical JSON，与既有模块同一算法、同一编码。"""

    PAYLOAD = {"b": 2, "a": [1, {"c": "值"}], "n": None}

    def test_digest_is_lowercase_sha256_hex(self):
        trace = fresh()
        trace.append("dev-1", "a", 1, AT.POLICY_LOCAL_OK)
        value = trace.digest()
        self.assertEqual(len(value), 64)
        self.assertIsNotNone(re.fullmatch(r"[0-9a-f]{64}", value))

    def test_digest_matches_sha256_of_dumps(self):
        trace = fresh()
        trace.append("dev-1", "a", 1, AT.POLICY_LOCAL_OK,
                     detail={"note": "plain"})
        expected = hashlib.sha256(trace.dumps().encode("utf-8")).hexdigest()
        self.assertEqual(trace.digest(), expected)

    def test_payload_digest_matches_existing_canonical_convention(self):
        """同一份内容按 handoff_protocol 的 canonical 公式复算，逐字节相同。"""
        text = json.dumps(self.PAYLOAD, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False)
        expected = hashlib.sha256(text.encode("utf-8")).hexdigest()
        self.assertEqual(AT.payload_digest(self.PAYLOAD), expected)
        self.assertNotIn("=", AT.payload_digest(self.PAYLOAD))

    def test_payload_digest_ignores_dict_insertion_order(self):
        left = {"x": 1, "y": {"m": 2, "n": 3}}
        right = {"y": {"n": 3, "m": 2}, "x": 1}
        self.assertEqual(AT.payload_digest(left), AT.payload_digest(right))

    def test_digest_changes_with_content(self):
        first = fresh()
        first.append("dev-1", "a", 1, AT.POLICY_LOCAL_OK)
        second = fresh()
        second.append("dev-1", "b", 1, AT.POLICY_LOCAL_OK)
        self.assertNotEqual(first.digest(), second.digest())

    def test_digest_is_stable_across_instances(self):
        first = fresh()
        second = fresh()
        for trace in (first, second):
            trace.append("dev-1", "a", 1, AT.POLICY_LOCAL_OK,
                         detail={"api_key": "sk-live-ABCDEFGHIJKLMNOP"})
        self.assertEqual(first.digest(), second.digest())

    def test_ordered_replay_has_same_digest_content(self):
        trace = fresh()
        for tick in range(3):
            trace.append("dev-1", "step-%d" % tick, tick, AT.POLICY_LOCAL_OK)
        replayed = AT.payload_digest(json.loads(trace.render(trace.replay())))
        self.assertEqual(trace.digest(), replayed)

    def test_digest_binds_to_seq_ordered_record_set(self):
        """乱序 from_entries 与顺序 append 的同一批记录，摘要必须相同。"""
        sequential = fresh()
        for tick in range(3):
            sequential.append("dev-1", "step", 10 + tick, AT.POLICY_LOCAL_OK,
                              detail={"n": tick})
        shuffled = [
            sample_entry("at-000003", 3, decided_at=12, detail={"n": 2}),
            sample_entry("at-000001", 1, decided_at=10, detail={"n": 0}),
            sample_entry("at-000002", 2, decided_at=11, detail={"n": 1}),
        ]
        restored = AT.AuditTrace.from_entries(shuffled)
        self.assertNotEqual([item.seq for item in shuffled],
                            [item.seq for item in restored.entries()])
        self.assertEqual(restored.entries()[0].entry_id, "at-000001")
        self.assertEqual(restored.digest(), sequential.digest())

    def test_from_entries_rejects_duplicate_seq_in_any_order(self):
        """重复 seq 一律拒绝：摘要不靠稳定排序，靠 seq 唯一性。

        若 `from_entries` 静默接受重复 seq，同一批内容按不同入参顺序重建会
        得到不同 digest，docstring 的「入参顺序无语义」就被打破。
        """
        first = sample_entry("at-000002", 2, decided_at=20, detail={"n": 0})
        second = sample_entry("at-000002b", 2, decided_at=21, detail={"n": 1})
        for order in ([first, second], [second, first]):
            with self.assertRaises(AT.TraceConfigError) as ctx:
                AT.AuditTrace.from_entries(order)
            self.assertEqual(ctx.exception.field, "seq")
            self.assertEqual(ctx.exception.message_key,
                             "core.audit_trace.error.bad_field")


class RedactionTest(unittest.TestCase):
    """输出脱敏：密钥键 + 长值 -> ***；已知限制如实保留。"""

    SECRET = "sk-live-ABCDEFGHIJKLMNOP"

    def test_long_secret_is_masked(self):
        trace = fresh()
        trace.append("dev-1", "call", 1, AT.POLICY_MUST_ASK, ticket_id="tk-1",
                     detail={"api_key": self.SECRET})
        text = trace.dumps()
        self.assertNotIn(self.SECRET, text)
        self.assertIn(AT.REDACTION_MASK, text)

    def test_original_value_not_in_dumps(self):
        trace = fresh()
        trace.append("dev-1", "call", 1, AT.POLICY_LOCAL_OK,
                     detail={"nested": {"access_token": self.SECRET}})
        text = trace.dumps()
        self.assertNotIn(self.SECRET, text)
        self.assertIn("***", text)
        self.assertIn("access_token", text)

    def test_non_secret_long_value_is_kept(self):
        note = "this is a perfectly public note"
        trace = fresh()
        trace.append("dev-1", "call", 1, AT.POLICY_LOCAL_OK,
                     detail={"note": note})
        self.assertIn(note, trace.dumps())

    def test_marker_matching_is_case_insensitive(self):
        trace = fresh()
        trace.append("dev-1", "call", 1, AT.POLICY_LOCAL_OK,
                     detail={"API_KEY": self.SECRET,
                             "ClientSecret": self.SECRET,
                             "PASSWORD": self.SECRET})
        text = trace.dumps()
        self.assertNotIn(self.SECRET, text)
        self.assertEqual(text.count("***"), 3)

    def test_threshold_boundary(self):
        fifteen = "x" * 15
        sixteen = "y" * 16
        self.assertEqual(AT.default_redact("api_key", fifteen), fifteen)
        self.assertEqual(AT.default_redact("api_key", sixteen), "***")

    def test_short_password_is_known_limitation(self):
        """已知限制：值短于 16 不命中；这里断言「当前不命中」，不改口径。"""
        self.assertEqual(len("hunter2"), 7)
        self.assertEqual(AT.default_redact("password", "hunter2"), "hunter2")
        trace = fresh()
        trace.append("dev-1", "login", 1, AT.POLICY_LOCAL_OK,
                     detail={"password": "hunter2"})
        self.assertIn("hunter2", trace.dumps())

    def test_dumps_does_not_mutate_stored_detail(self):
        trace = fresh()
        trace.append("dev-1", "call", 1, AT.POLICY_LOCAL_OK,
                     detail={"api_key": self.SECRET})
        trace.dumps()
        self.assertEqual(trace.entries()[0].detail["api_key"], self.SECRET)
        self.assertEqual(trace.get("at-000001").detail["api_key"],
                         self.SECRET)

    def test_custom_redactor_hook(self):
        calls = []

        def hook(field_name, value):
            calls.append((field_name, value))
            return "###" if field_name == "custom" else value

        trace = AT.AuditTrace(redactor=hook)
        trace.append("dev-1", "call", 1, AT.POLICY_LOCAL_OK,
                     detail={"custom": 5, "plain": "v"})
        text = trace.dumps()
        self.assertIn("###", text)
        self.assertNotIn("custom\":5", text.replace(" ", ""))
        self.assertIn(("custom", 5), calls)
        self.assertEqual(trace.redact("custom", 7), "###")

    def test_non_callable_redactor_is_rejected(self):
        with self.assertRaises(AT.TraceConfigError) as ctx:
            AT.AuditTrace(redactor="nope")
        self.assertEqual(ctx.exception.field, "redactor")


class FieldContractTest(unittest.TestCase):
    """策略四态、时间必填、类型严格。"""

    def test_policy_decisions_are_four_distinct_strings(self):
        self.assertEqual(len(AT.POLICY_DECISIONS), 4)
        self.assertEqual(len(set(AT.POLICY_DECISIONS)), 4)
        for value in AT.POLICY_DECISIONS:
            self.assertIsInstance(value, str)
            self.assertTrue(value)
        self.assertEqual(set(AT.POLICY_DECISIONS),
                         {AT.POLICY_LOCAL_OK, AT.POLICY_NEED_REPORT,
                          AT.POLICY_MUST_ASK, AT.POLICY_UNKNOWN})
        # 与 core/autonomy_policy.py 的四态逐字对齐（只镜像字符串，不 import）。
        self.assertEqual(set(AT.POLICY_DECISIONS),
                         {"LOCAL_OK", "NEED_REPORT", "MUST_ASK", "UNKNOWN"})

    def test_unknown_policy_is_rejected(self):
        trace = fresh()
        with self.assertRaises(AT.TraceConfigError) as ctx:
            trace.append("dev-1", "a", 1, "maybe")
        self.assertEqual(ctx.exception.field, "policy_decision")
        self.assertEqual(len(trace), 0)

    def test_decided_at_is_required(self):
        params = inspect.signature(AT.AuditTrace.append).parameters
        self.assertIn("decided_at", params)
        self.assertIs(params["decided_at"].default, inspect.Parameter.empty)

    def test_decided_at_rejects_bool_nan_and_infinity(self):
        for value in (True, False, float("nan"), float("inf"),
                      float("-inf"), "5"):
            with self.subTest(value=value):
                with self.assertRaises(AT.TraceConfigError) as ctx:
                    fresh().append("dev-1", "a", value, AT.POLICY_LOCAL_OK)
                self.assertEqual(ctx.exception.field, "decided_at")

    def test_actor_and_action_must_be_non_empty(self):
        for field_name, args in (
                ("actor", ("", "a", 1, AT.POLICY_LOCAL_OK)),
                ("action", ("dev-1", "  ", 1, AT.POLICY_LOCAL_OK))):
            with self.subTest(field=field_name):
                with self.assertRaises(AT.TraceConfigError) as ctx:
                    fresh().append(*args)
                self.assertEqual(ctx.exception.field, field_name)

    def test_detail_must_be_json_like(self):
        with self.assertRaises(AT.TraceConfigError) as ctx:
            fresh().append("dev-1", "a", 1, AT.POLICY_LOCAL_OK,
                           detail={"bad": {1, 2}})
        self.assertIn("detail.bad", ctx.exception.field)

    def test_module_does_not_import_time(self):
        source = Path(AT.__file__).read_text(encoding="utf-8")
        self.assertIsNone(re.search(
            r"(?m)^\s*(?:import\s+time\b|from\s+time\s+import\b)", source))
        imported = [name for name, module
                    in inspect.getmembers(AT, inspect.ismodule)]
        self.assertNotIn("time", imported)


class I18nTest(unittest.TestCase):
    """文案一律走 key；占位符与语种必须整齐。"""

    SAMPLES = {
        "missing_ticket": {"actor": "dev-1", "action": "rm_rf"},
        "dangling_parent": {"position": "at-000002", "parent": "at-9"},
        "cycle": {"position": "at-a", "path": ("at-a", "at-b")},
        "bad_field": {"field": "actor", "value": "''",
                      "expectation": "a non-empty string"},
    }

    def test_all_keys_have_ten_languages(self):
        self.assertEqual(len(AT.LANG_KEYS), 10)
        self.assertEqual(set(AT.LANG_KEYS),
                         {"zh", "en", "ja", "ko", "es", "fr", "de",
                          "ru", "pt", "zh-TW"})
        for key, entry in AT.I18N_ENTRIES.items():
            self.assertEqual(set(entry), set(AT.LANG_KEYS), key)
            for lang in AT.LANG_KEYS:
                self.assertTrue(entry[lang].strip(), (key, lang))

    def test_placeholders_are_consistent_across_languages(self):
        for key, entry in AT.I18N_ENTRIES.items():
            base = None
            for lang in AT.LANG_KEYS:
                found = set(_PLACEHOLDER_RE.findall(entry[lang]))
                if base is None:
                    base = found
                self.assertEqual(found, base, (key, lang))

    def test_every_message_key_exists(self):
        for msg_key in AT.MESSAGE_KEYS.values():
            self.assertIn(msg_key, AT.I18N_ENTRIES)

    def test_helper_first_parameter_is_msg_key(self):
        params = list(inspect.signature(AT.format_message).parameters)
        self.assertEqual(params[0], "msg_key")

    def test_format_message_renders_every_key(self):
        for msg_key in AT.MESSAGE_KEYS.values():
            name = msg_key.rsplit(".", 1)[-1]
            for lang in AT.LANG_KEYS:
                text = AT.format_message(msg_key, lang,
                                         **self.SAMPLES[name])
                self.assertTrue(text)
                self.assertNotEqual(text, msg_key, (msg_key, lang))

    def test_format_message_unknown_key_returns_key(self):
        self.assertEqual(AT.format_message("no.such.key", "en"),
                         "no.such.key")

    def test_format_message_unknown_language_falls_back(self):
        key = AT.MESSAGE_KEYS["missing_ticket"]
        text = AT.format_message(key, "xx", actor="dev-1", action="go")
        self.assertTrue(text)
        self.assertNotEqual(text, key)
        self.assertIn("dev-1", text)


class ThresholdAlignmentTest(unittest.TestCase):
    """本地 16 与 secret_redactor 源码门槛对照；只读文本，绝不 import。

    只对**赋值上下文**那条规则（``_RE_API_KEY_ASSIGN`` 的 ``(?P<value>...{n,})``）
    取门槛：它就是决定 ``password: hunter2`` 命不命中的那一条。厂商前缀类规则
    各有自己的最小长度（``gh[pous]_`` 20、``github_pat_`` 22、``xox`` 10、
    URL 查询 token 6），与本模块的键名判据不是同一回事，不参与对照。全文件
    扫 ``{n,}`` 会把这些一起抓进来，得到 ``[6, 8, ...]`` 这种无意义集合。
    """

    def test_secret_redactor_threshold_matches_local_constant(self):
        path = Path(ROOT) / "xlly_harness" / "core" / "secret_redactor.py"
        if not path.is_file():
            self.skipTest("secret_redactor.py 不在本子仓，无法做门槛对照：%s"
                          % path)
        source = path.read_text(encoding="utf-8")

        named = re.search(r"(?m)^\s*MIN_SECRET_LENGTH\s*=\s*(\d+)\b", source)
        if named is not None:
            found = int(named.group(1))
            where = "MIN_SECRET_LENGTH"
        else:
            block = re.search(
                r"_RE_API_KEY_ASSIGN\s*=\s*re\.compile\((.*?)re\.IGNORECASE\)",
                source, re.S)
            value = (None if block is None else
                     re.search(r"\(\?P<value>\[[^\]]*\]\{(\d+),\}\)",
                               block.group(1)))
            if value is None:
                self.fail(
                    "secret_redactor.py 存在但取不到长度门槛：既没有 "
                    "MIN_SECRET_LENGTH 常量，也没有 _RE_API_KEY_ASSIGN 的 "
                    "(?P<value>[...]{n,}) —— 门槛口径可能已被改写，请人工核对")
            found = int(value.group(1))
            where = "_RE_API_KEY_ASSIGN 内联 {n,}"

        self.assertEqual(found, AT.MIN_SECRET_LENGTH,
                         "secret_redactor 门槛 %d（%s）与本地 %d 不一致："
                         "两处必须同时改，否则会出现一处脱敏、一处裸奔"
                         % (found, where, AT.MIN_SECRET_LENGTH))


class BudgetTest(unittest.TestCase):
    """文件规模、平台集中度、时钟纪律与禁用写法的静态自查。"""

    def test_file_line_budget(self):
        text = Path(AT.__file__).read_text(encoding="utf-8")
        self.assertLessEqual(len(text.splitlines()), 1200)

    def test_function_span_budget(self):
        targets = (
            AT.format_message,
            AT.default_redact,
            AT._looks_secret,
            AT._redact_tree,
            AT._index_entries,
            AT.check_chain,
            AT._copy_detail,
            AT._canonical_json,
            AT.payload_digest,
            AT._check_text,
            AT._check_int,
            AT._check_number,
            AT._check_parent,
            AT._check_ticket,
            AT._check_detail,
            AT.AuditEntry.__post_init__,
            AT.AuditTrace.__init__,
            AT.AuditTrace.append,
            AT.AuditTrace._check_parent_chain,
            AT.AuditTrace.entries,
            AT.AuditTrace.get,
            AT.AuditTrace.replay,
            AT.AuditTrace.check,
            AT.AuditTrace.from_entries,
            AT.AuditTrace.redact,
            AT.AuditTrace.render,
            AT.AuditTrace.dumps,
            AT.AuditTrace.digest,
            AT.AuditTrace._record,
            AT.AuditTraceError.__init__,
            AT.MissingTicket.__init__,
            AT.ChainError.__init__,
            AT.ChainCycleError.__init__,
            AT.DanglingParentError.__init__,
            AT.TraceConfigError.__init__,
        )
        for target in targets:
            lines, _ = inspect.getsourcelines(target)
            self.assertLessEqual(len(lines) - 1, 120, target.__qualname__)

    def test_no_platform_branches(self):
        source = Path(AT.__file__).read_text(encoding="utf-8")
        for marker in ("os.name", "sys.platform", "platform.system"):
            self.assertNotIn(marker, source)

    def test_no_clock_calls(self):
        source = Path(AT.__file__).read_text(encoding="utf-8")
        for marker in ("time.time(", "time.monotonic(", "datetime.now("):
            self.assertNotIn(marker, source)

    def test_no_round_call(self):
        source = Path(AT.__file__).read_text(encoding="utf-8")
        self.assertNotIn("round(", source)

    def test_module_uses_no_bare_assert(self):
        source = Path(AT.__file__).read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"(?m)^\s*assert\b", source))


if __name__ == "__main__":
    unittest.main(verbosity=2)

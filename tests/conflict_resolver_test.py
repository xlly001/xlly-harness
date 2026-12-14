# -*- coding: utf-8 -*-
"""``core/conflict_resolver`` 回归：三态、因果、原文、墓碑、多方、i18n、纪律。

运行（仓库根为 ``xlly-harness``，本文件位于根 ``tests/``）：
    python -m unittest tests.conflict_resolver_test -v
    python tests\\conflict_resolver_test.py
    python -O -m unittest tests.conflict_resolver_test -v

覆盖（逐条对应任务书）：
  1. 三态 NO_CONFLICT / AUTO_MERGED / NEEDS_HUMAN 互斥；``invalid_input``
     不属于三态；默认禁止静默 LWW，显式声明才出 AUTO_MERGED 并自证
     「策略裁决，非内容合并」（「向量相同但值不同」除外，见第 2 条）；
  2. 只用版本向量判因果：严格支配取后者、互不支配真冲突、向量相同但值
     不同单列 ``equal_version_diverged``；源码不读墙钟；
  3. NEEDS_HUMAN 带 left/right 完整原值（同一对象、逐字符相等）与各自
     device / version；摘要只进 evidence；
  4. ``None``（删除）与缺失（无操作）成对断言，结果不同；
  5. 多方两两聚合、frozenset 排序输出、参与者 <2 → invalid_input；
  6. 不用内置 hash()（AST 断言）、摘要用 sha256、不 import time/os/网络；
  7. i18n 10 语种、占位符一致、helper 第一个形参叫 msg_key；
  8. 文件 ≤1200 行、函数 ≤120 行、无平台分支、不用 round()。

被测模块无 I/O；仍按项目惯例把数据根指到临时目录，避免包导入触碰真实 data/。
"""
import atexit
import hashlib
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_BOOT = tempfile.mkdtemp(prefix="xlly-conflict-resolver-test-")
os.environ["XLLY_DATA"] = _BOOT
os.environ.setdefault("XLLY_LANG", "zh")
atexit.register(shutil.rmtree, _BOOT, True)

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from xlly_harness.core import conflict_resolver as CR  # noqa: E402

_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
_SOURCE = Path(CR.__file__).read_text(encoding="utf-8")
KEY_LWW = "core.conflict_resolver.reason.lww_applied"
KEY_EQUAL = "core.conflict_resolver.reason.equal_version_diverged"


def rev(device, version, value):
    """构造一个提交；``value=None`` 表示删除（刻意要求显式传第三参）。"""
    return CR.Revision(device=device, version=version, value=value)


def divergent_pair():
    """互不支配的一对：各写各的，值不同。"""
    return rev("A", {"A": 1}, "alpha"), rev("B", {"B": 1}, "beta")


class ThreeOutcomeTest(unittest.TestCase):
    """三态必须彼此可分，invalid 不能冒充其中任何一个。"""

    def test_three_outcomes_are_distinct(self):
        self.assertEqual(CR.OUTCOMES, (CR.OUTCOME_NO_CONFLICT,
                                       CR.OUTCOME_AUTO_MERGED,
                                       CR.OUTCOME_NEEDS_HUMAN))
        self.assertEqual(len(set(CR.OUTCOMES)), 3)

    def test_invalid_is_not_one_of_the_three(self):
        self.assertNotIn(CR.OUTCOME_INVALID, CR.OUTCOMES)
        self.assertIsNone(CR.OUTCOME_INVALID)
        result = CR.resolve([])
        self.assertFalse(result.ok)
        self.assertIsNone(result.outcome)
        self.assertIsNone(result.policy)
        self.assertIsNone(result.cause)
        self.assertIsNot(result.outcome, "")
        self.assertNotIn(result.outcome, CR.OUTCOMES)
        self.assertEqual(result.reason, CR.REASON_INVALID_INPUT)

    def test_no_conflict_result(self):
        left = rev("A", {"A": 2, "B": 1}, "new")
        right = rev("B", {"A": 1, "B": 1}, "old")
        result = CR.resolve_pair(left, right)
        self.assertTrue(result.ok)
        self.assertEqual(result.outcome, CR.OUTCOME_NO_CONFLICT)
        self.assertIs(result.chosen, left)
        self.assertFalse(result.needs_human)

    def test_needs_human_result_has_no_winner(self):
        left, right = divergent_pair()
        result = CR.resolve_pair(left, right)
        self.assertEqual(result.outcome, CR.OUTCOME_NEEDS_HUMAN)
        self.assertIsNone(result.chosen)
        self.assertTrue(result.needs_human)

    def test_identical_content_is_no_conflict_even_if_concurrent(self):
        left = rev("A", {"A": 1}, "same")
        right = rev("B", {"B": 1}, "same")
        result = CR.resolve_pair(left, right)
        self.assertEqual(result.outcome, CR.OUTCOME_NO_CONFLICT)
        self.assertEqual(result.reason, CR.REASON_IDENTICAL)
        self.assertTrue(result.ok)


class NoSilentLastWriteWinsTest(unittest.TestCase):
    """默认必须叫人；只有显式 policy 才允许 AUTO_MERGED，且必须自证。"""

    def test_default_is_never_auto_merged(self):
        left, right = divergent_pair()
        result = CR.resolve_pair(left, right)
        self.assertNotEqual(result.outcome, CR.OUTCOME_AUTO_MERGED)
        self.assertEqual(result.outcome, CR.OUTCOME_NEEDS_HUMAN)
        self.assertEqual(result.policy, CR.POLICY_NONE)
        self.assertEqual(result.decided_by, "")
        self.assertFalse(result.is_lww)
        self.assertFalse(result.content_merged)

    def test_explicit_lww_yields_auto_merged_and_discloses_policy(self):
        left, right = divergent_pair()
        result = CR.resolve_pair(left, right, policy="last_write_wins")
        self.assertEqual(result.outcome, CR.OUTCOME_AUTO_MERGED)
        self.assertEqual(result.reason, CR.REASON_LWW_APPLIED)
        self.assertEqual(result.policy, CR.POLICY_LWW)
        self.assertEqual(result.decided_by, CR.POLICY_LWW)
        self.assertTrue(result.is_lww)
        self.assertFalse(result.content_merged)
        self.assertEqual(result.message_key, KEY_LWW)
        self.assertIsNotNone(result.chosen)

    def test_lww_alias_is_accepted(self):
        left, right = divergent_pair()
        result = CR.resolve_pair(left, right, policy="lww")
        self.assertEqual(result.outcome, CR.OUTCOME_AUTO_MERGED)
        self.assertEqual(result.policy, CR.POLICY_LWW)

    def test_unknown_policy_is_rejected_not_silently_treated_as_lww(self):
        left, right = divergent_pair()
        result = CR.resolve_pair(left, right, policy="force_overwrite")
        self.assertFalse(result.ok)
        self.assertIsNone(result.outcome)
        self.assertIsNone(result.policy)
        self.assertIsNone(result.cause)
        self.assertEqual(result.reason, CR.REASON_INVALID_POLICY)
        result = CR.resolve([left, right], policy=123)
        self.assertEqual(result.reason, CR.REASON_INVALID_POLICY)

    def test_lww_winner_is_deterministic_not_clock_based(self):
        left, right = divergent_pair()
        first = CR.resolve_pair(left, right, policy="last_write_wins")
        second = CR.resolve_pair(left, right, policy="last_write_wins")
        self.assertIs(first.chosen, second.chosen)
        self.assertEqual(first.chosen.device, "B")

    def test_lww_never_masks_equal_version_divergence(self):
        # LWW 是排序策略；「因果上同时」不是顺序问题，显式声明也不改变。
        left = rev("A", {"A": 2}, "alpha")
        right = rev("B", {"A": 2}, "beta")
        result = CR.resolve_pair(left, right, policy="last_write_wins")
        self.assertEqual(result.outcome, CR.OUTCOME_NEEDS_HUMAN)
        self.assertEqual(result.reason, CR.REASON_EQUAL_VERSION_DIVERGED)
        self.assertEqual(result.cause, CR.CAUSE_EQUAL_VERSION)
        self.assertEqual(result.policy, CR.POLICY_NONE)
        self.assertFalse(result.is_lww)
        self.assertIsNone(result.chosen)
        self.assertEqual(result.left_value, "alpha")
        self.assertEqual(result.right_value, "beta")


class VectorCausalityTest(unittest.TestCase):
    """因果只由版本向量决定；墙钟不进任何判定。"""

    def test_left_dominates_right(self):
        left = rev("A", {"A": 3, "B": 2}, "left")
        right = rev("B", {"A": 1, "B": 2}, "right")
        result = CR.resolve_pair(left, right)
        self.assertEqual(result.outcome, CR.OUTCOME_NO_CONFLICT)
        self.assertEqual(result.reason, CR.REASON_CAUSALLY_SUPERSEDED)
        self.assertIs(result.chosen, left)

    def test_right_dominates_left(self):
        left = rev("A", {"A": 1, "B": 2}, "left")
        right = rev("B", {"A": 3, "B": 2}, "right")
        result = CR.resolve_pair(left, right)
        self.assertEqual(result.outcome, CR.OUTCOME_NO_CONFLICT)
        self.assertIs(result.chosen, right)

    def test_missing_device_counts_as_zero(self):
        left = rev("A", {"A": 2}, "left")
        right = rev("B", {"A": 2, "B": 1}, "right")
        result = CR.resolve_pair(left, right)
        self.assertIs(result.chosen, right)

    def test_incomparable_is_true_conflict(self):
        left, right = divergent_pair()
        result = CR.resolve_pair(left, right)
        self.assertEqual(result.outcome, CR.OUTCOME_NEEDS_HUMAN)
        self.assertEqual(result.reason, CR.REASON_CONCURRENT_DIVERGED)
        self.assertEqual(result.cause, CR.CAUSE_CONCURRENT)

    def test_equal_vectors_with_different_values_is_singled_out(self):
        left = rev("A", {"A": 2}, "alpha")
        right = rev("B", {"A": 2}, "beta")
        result = CR.resolve_pair(left, right)
        self.assertEqual(result.outcome, CR.OUTCOME_NEEDS_HUMAN)
        self.assertEqual(result.reason, CR.REASON_EQUAL_VERSION_DIVERGED)
        self.assertEqual(result.cause, CR.CAUSE_EQUAL_VERSION)
        self.assertEqual(result.message_key, KEY_EQUAL)
        self.assertNotEqual(result.reason, CR.REASON_CONCURRENT_DIVERGED)

    def test_equal_vectors_with_equal_values_is_fine(self):
        left = rev("A", {"A": 2}, "same")
        right = rev("B", {"A": 2}, "same")
        result = CR.resolve_pair(left, right)
        self.assertEqual(result.outcome, CR.OUTCOME_NO_CONFLICT)
        self.assertEqual(result.reason, CR.REASON_IDENTICAL)

    def test_one_versus_true_is_not_the_same_content(self):
        left = rev("A", {"A": 1}, 1)
        right = rev("B", {"B": 1}, True)
        result = CR.resolve_pair(left, right)
        self.assertEqual(result.outcome, CR.OUTCOME_NEEDS_HUMAN)
        self.assertEqual(result.cause, CR.CAUSE_CONCURRENT)

    def test_module_never_reads_wall_clock(self):
        self.assertIsNone(re.search(
            r"(?m)^\s*(?:import\s+time\b|from\s+time\s+import\b)", _SOURCE))
        for marker in ("time.time(", "time.monotonic(", "datetime.now(",
                       "datetime.utcnow("):
            self.assertNotIn(marker, _SOURCE)
        for target in (CR.resolve, CR.resolve_pair):
            self.assertNotIn("now", inspect.signature(target).parameters)


class OriginalValuesTest(unittest.TestCase):
    """合并失败必须原样交回两边正文，不许摘要/截断/替换。"""

    TEXT_LEFT = "第一行\n第二行\t含制表符 \"引号\" \\ 反斜杠 \u00e9\u4e2d"
    TEXT_RIGHT = ("B" * 900) + "\n长正文不得截断……"

    def test_values_are_character_identical(self):
        left = rev("A", {"A": 1}, self.TEXT_LEFT)
        right = rev("B", {"B": 1}, self.TEXT_RIGHT)
        result = CR.resolve_pair(left, right)
        self.assertEqual(result.outcome, CR.OUTCOME_NEEDS_HUMAN)
        self.assertEqual(result.left_value, self.TEXT_LEFT)
        self.assertEqual(result.right_value, self.TEXT_RIGHT)
        self.assertEqual(len(result.right_value), len(self.TEXT_RIGHT))
        for index, char in enumerate(self.TEXT_LEFT):
            self.assertEqual(result.left_value[index], char)

    def test_values_are_the_same_objects_not_copies(self):
        payload_left = {"path": "a/b", "body": ["x", "y"]}
        payload_right = ["z"]
        left = rev("A", {"A": 1}, payload_left)
        right = rev("B", {"B": 1}, payload_right)
        result = CR.resolve_pair(left, right)
        self.assertIs(result.left_value, payload_left)
        self.assertIs(result.right_value, payload_right)

    def test_result_carries_device_and_version(self):
        left = rev("A", {"A": 2}, "alpha")
        right = rev("B", {"B": 1}, "beta")
        result = CR.resolve_pair(left, right)
        self.assertEqual(result.left.device, "A")
        self.assertEqual(result.right.device, "B")
        self.assertEqual(dict(result.left.version), {"A": 2})
        self.assertEqual(dict(result.right.version), {"B": 1})
        self.assertEqual(result.message_params["left"], "A")
        self.assertEqual(result.message_params["right"], "B")

    def test_digest_is_sha256_and_never_replaces_text(self):
        left, right = divergent_pair()
        result = CR.resolve_pair(left, right)
        digest = result.evidence["left_digest"]
        self.assertEqual(len(digest), 64)
        self.assertNotEqual(digest, left.value)
        self.assertEqual(digest, CR.content_digest("alpha"))
        self.assertEqual(
            digest, hashlib.sha256(
                CR._canonical("alpha").encode("utf-8")).hexdigest())
        self.assertEqual(result.left_value, "alpha")

    def test_evidence_marks_deletion_side(self):
        deletion = rev("A", {"A": 1}, None)
        written = rev("B", {"B": 1}, "body")
        result = CR.resolve_pair(deletion, written)
        self.assertEqual(result.evidence["deleted_devices"], ("A",))
        self.assertEqual(result.evidence["written_devices"], ("B",))
        self.assertTrue(result.evidence["left_deleted"])
        self.assertFalse(result.evidence["right_deleted"])


class NoneVersusAbsentTest(unittest.TestCase):
    """``None`` 是删除操作；缺失是「没有操作」，两者必须成对且结论不同。"""

    def test_absent_side_is_not_an_operation(self):
        present = rev("A", {"A": 1}, "body")
        result = CR.resolve_pair(None, present)
        self.assertTrue(result.ok)
        self.assertEqual(result.outcome, CR.OUTCOME_NO_CONFLICT)
        self.assertEqual(result.reason, CR.REASON_SINGLE_SIDE)
        self.assertIs(result.chosen, present)
        self.assertIsNone(result.left)
        self.assertIs(result.right, present)
        self.assertIsNone(result.left_value)
        self.assertEqual(result.right_value, "body")

    def test_mirror_absent_side(self):
        present = rev("A", {"A": 1}, "body")
        result = CR.resolve_pair(present, None)
        self.assertEqual(result.reason, CR.REASON_SINGLE_SIDE)
        self.assertIs(result.left, present)
        self.assertIsNone(result.right)
        self.assertEqual(result.left_value, "body")
        self.assertIsNone(result.right_value)

    def test_both_absent_is_invalid(self):
        result = CR.resolve_pair(None, None)
        self.assertFalse(result.ok)
        self.assertIsNone(result.outcome)
        self.assertIsNone(result.policy)
        self.assertIsNone(result.cause)
        self.assertIsNone(result.chosen)

    def test_deletion_participates_in_causality(self):
        deletion = rev("A", {"A": 3, "B": 2}, None)
        written = rev("B", {"A": 1, "B": 2}, "body")
        result = CR.resolve_pair(deletion, written)
        self.assertEqual(result.outcome, CR.OUTCOME_NO_CONFLICT)
        self.assertIs(result.chosen, deletion)
        self.assertTrue(result.chosen.is_deleted)
        self.assertIsNone(result.chosen.value)

    def test_deletion_versus_concurrent_write_needs_human(self):
        deletion = rev("A", {"A": 1}, None)
        written = rev("B", {"B": 1}, "body")
        result = CR.resolve_pair(deletion, written)
        self.assertEqual(result.outcome, CR.OUTCOME_NEEDS_HUMAN)
        self.assertEqual(result.cause, CR.CAUSE_CONCURRENT)
        self.assertIsNone(result.left_value)
        self.assertEqual(result.right_value, "body")
        self.assertTrue(result.left.is_deleted)
        self.assertFalse(result.right.is_deleted)

    def test_deletion_and_absence_have_different_verdicts(self):
        deletion = rev("A", {"A": 1}, None)
        written = rev("B", {"B": 1}, "body")
        absent = CR.resolve_pair(None, written)
        deleted = CR.resolve_pair(deletion, written)
        self.assertNotEqual(absent.outcome, deleted.outcome)
        self.assertNotEqual(absent.reason, deleted.reason)
        self.assertEqual(absent.reason, CR.REASON_SINGLE_SIDE)
        self.assertEqual(deleted.reason, CR.REASON_CONCURRENT_DIVERGED)

    def test_both_deleted_is_identical(self):
        left = rev("A", {"A": 1}, None)
        right = rev("B", {"B": 1}, None)
        result = CR.resolve_pair(left, right)
        self.assertEqual(result.outcome, CR.OUTCOME_NO_CONFLICT)
        self.assertEqual(result.reason, CR.REASON_IDENTICAL)
        self.assertTrue(result.left.is_deleted)
        self.assertTrue(result.right.is_deleted)


class MissingSideSentinelTest(unittest.TestCase):
    """「没传」与「传了 None」必须可区分；删除是第三种，由 value=None 表达。"""

    def test_sentinel_is_not_none(self):
        self.assertIsNot(CR._MISSING, None)
        self.assertIsInstance(CR._MISSING, object)
        self.assertNotIn(CR._MISSING, (None, "", False, 0))

    def test_missing_right_is_invalid_not_absent(self):
        present = rev("A", {"A": 1}, "body")
        result = CR.resolve_pair(left=present)
        self.assertFalse(result.ok)
        self.assertIsNone(result.outcome)
        self.assertIsNone(result.policy)
        self.assertIsNone(result.cause)
        self.assertEqual(result.reason, CR.REASON_INVALID_INPUT)
        self.assertIn("right side was not provided",
                      result.message_params["detail"])

    def test_missing_left_is_invalid(self):
        present = rev("A", {"A": 1}, "body")
        result = CR.resolve_pair(right=present)
        self.assertFalse(result.ok)
        self.assertIn("left side was not provided",
                      result.message_params["detail"])

    def test_no_arguments_is_invalid(self):
        result = CR.resolve_pair()
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, CR.REASON_INVALID_INPUT)

    def test_explicit_none_right_is_absent_side_not_missing(self):
        present = rev("A", {"A": 1}, "body")
        result = CR.resolve_pair(left=present, right=None)
        self.assertTrue(result.ok)
        self.assertEqual(result.outcome, CR.OUTCOME_NO_CONFLICT)
        self.assertEqual(result.reason, CR.REASON_SINGLE_SIDE)
        self.assertIs(result.chosen, present)

    def test_three_states_side_by_side(self):
        present = rev("A", {"A": 1}, "body")
        deletion = rev("B", {"B": 1}, None)
        missing = CR.resolve_pair(left=present)
        absent = CR.resolve_pair(left=present, right=None)
        deleted = CR.resolve_pair(left=present, right=deletion)
        self.assertIsNone(missing.outcome)
        self.assertEqual(absent.reason, CR.REASON_SINGLE_SIDE)
        self.assertEqual(deleted.outcome, CR.OUTCOME_NEEDS_HUMAN)
        self.assertIsNone(deleted.right_value)
        self.assertIsNone(deleted.right.value)


class MultiPartyTest(unittest.TestCase):
    """多方先两两比较再聚合；冲突对方集合必须有序、可复现。"""

    def three_way(self):
        return [rev("A", {"A": 1}, "a1"),
                rev("B", {"B": 1}, "b1"),
                rev("C", {"C": 1}, "c1")]

    def test_fewer_than_two_participants_is_invalid(self):
        for participants in ([], [rev("A", {"A": 1}, "a")]):
            with self.subTest(count=len(participants)):
                result = CR.resolve(participants)
                self.assertFalse(result.ok)
                self.assertEqual(result.reason, CR.REASON_INVALID_INPUT)
                self.assertIsNone(result.outcome)
                self.assertEqual(result.participants, ())

    def test_non_revision_participant_is_invalid(self):
        result = CR.resolve([rev("A", {"A": 1}, "a"), "B"])
        self.assertEqual(result.reason, CR.REASON_INVALID_INPUT)
        result = CR.resolve("not-a-list")
        self.assertEqual(result.reason, CR.REASON_INVALID_INPUT)

    def test_duplicate_device_is_invalid(self):
        result = CR.resolve([rev("A", {"A": 1}, "a"),
                             rev("A", {"A": 2}, "b")])
        self.assertEqual(result.reason, CR.REASON_INVALID_INPUT)
        self.assertIn("duplicate device", result.message_params["detail"])

    def test_three_way_conflict_lists_sorted_frozensets(self):
        result = CR.resolve(self.three_way())
        self.assertEqual(result.outcome, CR.OUTCOME_NEEDS_HUMAN)
        self.assertEqual(result.conflicts,
                         (frozenset(("A", "B")),
                          frozenset(("A", "C")),
                          frozenset(("B", "C"))))
        for pair in result.conflicts:
            self.assertIsInstance(pair, frozenset)
            self.assertEqual(len(pair), 2)
        self.assertEqual(result.evidence["conflict_pairs"],
                         [["A", "B"], ["A", "C"], ["B", "C"]])

    def test_conflict_order_is_independent_of_input_order(self):
        forward = CR.resolve(self.three_way())
        backward = CR.resolve(list(reversed(self.three_way())))
        self.assertEqual(forward.conflicts, backward.conflicts)
        self.assertEqual(forward.evidence["conflict_pairs"],
                         backward.evidence["conflict_pairs"])
        self.assertEqual({forward.left_value, forward.right_value},
                         {backward.left_value, backward.right_value})
        self.assertEqual(forward.cause, CR.CAUSE_CONCURRENT)

    def test_full_originals_of_conflicting_pair_are_present(self):
        result = CR.resolve(self.three_way())
        self.assertEqual(result.left_value, "a1")
        self.assertEqual(result.right_value, "b1")
        self.assertEqual(result.left.device, "A")
        self.assertEqual(result.right.device, "B")
        self.assertEqual(len(result.participants), 3)

    def test_total_causal_order_is_no_conflict(self):
        result = CR.resolve([rev("A", {"A": 3}, "v3"),
                             rev("B", {"A": 1}, "v1"),
                             rev("C", {"A": 2}, "v2")])
        self.assertEqual(result.outcome, CR.OUTCOME_NO_CONFLICT)
        self.assertEqual(result.reason, CR.REASON_CAUSALLY_SUPERSEDED)
        self.assertEqual(result.chosen.device, "A")
        self.assertEqual(result.evidence["resolved_pairs"], 3)

    def test_all_identical_contents_are_no_conflict(self):
        result = CR.resolve([rev("A", {"A": 1}, "same"),
                             rev("B", {"B": 1}, "same"),
                             rev("C", {"C": 1}, "same")])
        self.assertEqual(result.outcome, CR.OUTCOME_NO_CONFLICT)
        self.assertEqual(result.reason, CR.REASON_IDENTICAL)
        self.assertIsNotNone(result.chosen)

    def test_multi_party_lww_is_marked_as_policy_only(self):
        result = CR.resolve(self.three_way(), policy="last_write_wins")
        self.assertEqual(result.outcome, CR.OUTCOME_AUTO_MERGED)
        self.assertEqual(result.policy, CR.POLICY_LWW)
        self.assertEqual(result.decided_by, CR.POLICY_LWW)
        self.assertFalse(result.content_merged)
        self.assertEqual(len(result.lww_pairs), 3)
        self.assertTrue(all(isinstance(pair, frozenset)
                            for pair in result.lww_pairs))
        self.assertEqual(list(result.lww_pairs),
                         sorted(result.lww_pairs,
                                key=lambda pair: tuple(sorted(pair))))

    def test_multi_party_lww_still_needs_human_on_equal_vectors(self):
        result = CR.resolve([rev("A", {"A": 2}, "alpha"),
                             rev("B", {"A": 2}, "beta")],
                            policy="last_write_wins")
        self.assertEqual(result.outcome, CR.OUTCOME_NEEDS_HUMAN)
        self.assertEqual(result.reason, CR.REASON_EQUAL_VERSION_DIVERGED)
        self.assertEqual(result.cause, CR.CAUSE_EQUAL_VERSION)
        self.assertFalse(result.is_lww)


class RevisionValidationTest(unittest.TestCase):
    """类型级错误在构造时抛；版本向量必须被复制且排序。"""

    def test_bad_device_rejected(self):
        for device in ("", "   ", None, 7, b"A"):
            with self.subTest(device=device):
                with self.assertRaises(CR.ConflictInputError) as ctx:
                    rev(device, {"A": 1}, "v")
                self.assertEqual(ctx.exception.reason, "bad_device")

    def test_bad_version_rejected(self):
        cases = (None, [], {}, {"A": True}, {"A": 1.0}, {"A": -1},
                 {"A": "1"}, {1: 1})
        for version in cases:
            with self.subTest(version=version):
                with self.assertRaises(CR.ConflictInputError) as ctx:
                    rev("A", version, "v")
                self.assertEqual(ctx.exception.reason, "bad_version")

    def test_version_is_copied_and_sorted(self):
        original = {"B": 2, "A": 1}
        revision = rev("A", original, "v")
        original["A"] = 99
        original["C"] = 3
        self.assertEqual(dict(revision.version), {"A": 1, "B": 2})
        self.assertEqual(list(revision.version), ["A", "B"])

    def test_to_dict_has_metadata_but_no_value(self):
        revision = rev("A", {"A": 1}, "secret-body")
        data = revision.to_dict()
        self.assertEqual(data["device"], "A")
        self.assertEqual(data["version"], {"A": 1})
        self.assertFalse(data["deleted"])
        self.assertNotIn("value", data)
        self.assertNotIn("secret-body", json.dumps(data, ensure_ascii=False))
        self.assertTrue(rev("A", {"A": 1}, None).to_dict()["deleted"])


class I18nTest(unittest.TestCase):
    """文案只走 key；10 语种齐全，占位符跨语种一致。"""

    def test_all_entries_have_ten_languages(self):
        self.assertEqual(len(CR.LANG_KEYS), 10)
        self.assertEqual(set(CR.LANG_KEYS),
                         {"zh", "en", "ja", "ko", "es", "fr", "de",
                          "ru", "pt", "zh-TW"})
        for key, entry in CR.I18N_ENTRIES.items():
            self.assertEqual(set(entry), set(CR.LANG_KEYS), key)
            for lang in CR.LANG_KEYS:
                self.assertTrue(entry[lang].strip(), (key, lang))

    def test_placeholders_are_consistent_across_languages(self):
        for key, entry in CR.I18N_ENTRIES.items():
            base = None
            for lang in CR.LANG_KEYS:
                found = set(_PLACEHOLDER_RE.findall(entry[lang]))
                if base is None:
                    base = found
                self.assertEqual(found, base, (key, lang))

    def test_every_reason_has_a_message_key_and_entry(self):
        for reason in CR.REASON_CODES:
            self.assertIn(reason, CR._MESSAGE_KEYS)
            self.assertIn(CR._MESSAGE_KEYS[reason], CR.I18N_ENTRIES)

    def test_helper_first_parameter_is_msg_key(self):
        params = list(inspect.signature(CR.format_message).parameters)
        self.assertEqual(params[0], "msg_key")

    def test_format_message_renders_every_language(self):
        for lang in CR.LANG_KEYS:
            with self.subTest(lang=lang):
                text = CR.format_message(KEY_LWW, lang, left="A", right="B")
                self.assertNotEqual(text, KEY_LWW)
                self.assertIn("A", text)
                self.assertIn("B", text)
                self.assertNotIn("{left}", text)
                self.assertNotIn("{right}", text)

    def test_format_message_unknown_key_returns_key(self):
        self.assertEqual(CR.format_message("no.such.key", "en"), "no.such.key")

    def test_format_message_unknown_language_falls_back_to_zh(self):
        text = CR.format_message(KEY_EQUAL, "xx", left="A", right="B")
        self.assertNotEqual(text, KEY_EQUAL)
        self.assertIn("A", text)
        self.assertIn("B", text)

    def test_format_message_rejects_non_string_key(self):
        self.assertEqual(CR.format_message(None, "en"), "")


class DisciplineTest(unittest.TestCase):
    """文件/函数预算、无内置 hash()、无墙钟、无平台分支、无 I/O。"""

    def test_file_line_budget(self):
        self.assertLessEqual(len(_SOURCE.splitlines()), 1200)

    def test_function_span_budget(self):
        targets = (
            CR.format_message, CR.content_digest, CR.canonical_conflicts,
            CR.resolve, CR.resolve_pair, CR._decide, CR._causal,
            CR._single_side, CR._pick_winner, CR._needs_human_result,
            CR._evidence, CR._deletion_evidence, CR._canonical, CR._invalid,
            CR.Revision.__post_init__, CR.Revision.to_dict,
        )
        for target in targets:
            lines, _ = inspect.getsourcelines(target)
            self.assertLessEqual(len(lines) - 1, 120, target.__qualname__)

    def test_no_builtin_hash_round_or_open_calls(self):
        import ast

        tree = ast.parse(_SOURCE)
        called = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                called.add(node.func.id)
        self.assertNotIn("hash", called)
        self.assertNotIn("round", called)
        self.assertNotIn("open", called)
        self.assertIn("hashlib.sha256", _SOURCE)

    def test_module_imports_are_minimal_and_offline(self):
        import ast

        tree = ast.parse(_SOURCE)
        roots = set()
        for node in tree.body:
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                roots.add(node.module.split(".")[0])
        self.assertEqual(roots, {"__future__", "hashlib", "dataclasses",
                                 "typing"})
        for banned in ("os", "time", "socket", "http", "urllib", "ssl",
                       "subprocess", "threading", "requests"):
            self.assertNotIn(banned, roots)

    def test_no_platform_branches(self):
        for marker in ("os.name", "sys.platform", "platform.system"):
            self.assertNotIn(marker, _SOURCE)

    def test_public_outcome_constants_are_the_three(self):
        self.assertIsInstance(CR.OUTCOMES, tuple)
        self.assertNotIn(CR.OUTCOME_INVALID, CR.OUTCOMES)
        self.assertIsNone(CR.OUTCOME_INVALID)
        for banned in ("", "invalid_input"):
            self.assertNotIn(banned, CR.OUTCOMES)

    def test_conflict_sets_keep_frozenset_type_but_serialize_canonically(self):
        result = CR.resolve([rev("A", {"A": 1}, "a1"),
                             rev("B", {"B": 1}, "b1"),
                             rev("C", {"C": 1}, "c1")])
        self.assertTrue(all(isinstance(pair, frozenset)
                            for pair in result.conflicts))
        canonical = CR.canonical_conflicts(result.conflicts)
        self.assertEqual(canonical, (("A", "B"), ("A", "C"), ("B", "C")))
        self.assertTrue(all(isinstance(pair, tuple) for pair in canonical))
        self.assertEqual(CR.canonical_conflicts(()), ())
        self.assertEqual(CR.canonical_conflicts(None), ())


class DeterminismTest(unittest.TestCase):
    """换 PYTHONHASHSEED 跑同一场冲突，冲突集合与证据逐字节一致。"""

    SCRIPT = (
        "import json\n"
        "from xlly_harness.core import conflict_resolver as CR\n"
        "parts = [CR.Revision('A', {'A': 1}, 'a1'),\n"
        "         CR.Revision('B', {'B': 1}, 'b1'),\n"
        "         CR.Revision('C', {'C': 1}, 'c1')]\n"
        "res = CR.resolve(parts)\n"
        "print(json.dumps({\n"
        "    'outcome': res.outcome,\n"
        "    'conflicts': [sorted(pair) for pair in res.conflicts],\n"
        "    'canonical': [list(pair) for pair in\n"
        "                  CR.canonical_conflicts(res.conflicts)],\n"
        "    'pairs': res.evidence['conflict_pairs'],\n"
        "    'types': sorted({type(pair).__name__ for pair in res.conflicts}),\n"
        "    'left': res.left.device,\n"
        "    'right': res.right.device,\n"
        "    'left_value': res.left_value,\n"
        "    'right_value': res.right_value,\n"
        "}, ensure_ascii=False, sort_keys=True))\n"
    )

    def test_conflict_aggregation_is_byte_identical_across_hashseeds(self):
        outputs = []
        for seed in ("0", "12345"):
            env = os.environ.copy()
            env["PYTHONHASHSEED"] = seed
            proc = subprocess.run([sys.executable, "-c", self.SCRIPT],
                                  cwd=ROOT, env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE)
            self.assertEqual(proc.returncode, 0,
                             proc.stderr.decode("utf-8", "replace"))
            self.assertTrue(proc.stdout)
            outputs.append(proc.stdout)
        self.assertEqual(outputs[0], outputs[1])
        data = json.loads(outputs[0].decode("utf-8"))
        self.assertEqual(data["outcome"], CR.OUTCOME_NEEDS_HUMAN)
        self.assertEqual(data["pairs"], [["A", "B"], ["A", "C"],
                                         ["B", "C"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)

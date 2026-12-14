# -*- coding: utf-8 -*-
"""``core/time_budget_slicer`` 回归：切分可复算、保底拒绝、回收、超时夹零、三态、i18n。

运行：
    python -m unittest tests.time_budget_slicer_test -v

覆盖点与任务语义一一对应：
  1. 份额可逐条复算：``sum(shares) + reserve == total``（Fraction 精确比较）、
     向下取整 + 余数按小数部分大者优先、同分按声明顺序；
  2. 最小保底不可让：``sum(min_floor) > total`` 整体拒绝并给出 required/available；
  3. 余量回收：``reclaim`` 入池、重复回收 ``already_reclaimed``、声明量不符
     ``reclaim_mismatch``；
  4. 超时不许负数：``overrun`` + 余额夹到 0；
  5. 无 ``import time``、无 ``os.name`` / ``sys.platform`` / ``platform.system``、
     无 ``round()``（AST 判据）；
  6. 三态分开：unallocated / allocated_zero / exhausted 是三个不同状态；
     ``reclaimed`` 与 ``exhausted`` 余额同为 0，靠显式 ``reclaimed`` 标记区分；
  7. 决策是数据：稳定 code + 参数；只有参数非法才抛结构化配置错误；
     未分配节点（``share is None``）操作返回 ``node_unallocated``，不当 0 份额；
  8. 词条块 10 语种齐全、占位符一致，且取词函数不受 ``key=``/``code=`` 撞名影响。
"""
import ast
import json
import os
import re
import sys
import unittest
from fractions import Fraction

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402,F401  （确保仓库根在 sys.path）

from xlly_harness.core import time_budget_slicer as TBS  # noqa: E402

MODULE_PATH = os.path.join(_testpath.ROOT, "xlly_harness", "core",
                           "time_budget_slicer.py")
_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")


def _slicer(total, specs):
    return TBS.TimeBudgetSlicer(total, specs)


def _plan(total, specs):
    return _slicer(total, specs).plan


def _shares(plan):
    return dict(plan.shares)


class SliceMathTest(unittest.TestCase):
    """份额切分：可复算、整秒、最大余数、保底先行。"""

    def assert_invariant(self, plan):
        self.assertEqual(
            sum(plan.shares.values()) + plan.reserve_exact, plan.total_exact)
        self.assertTrue(plan.invariant_holds)

    def test_equal_split_remainder_goes_to_declaration_order(self):
        plan = _plan(10, ["a", "b", "c"])
        self.assertTrue(plan.ok)
        self.assertEqual(plan.code, TBS.CODE_OK)
        self.assertEqual(_shares(plan), {"a": 4, "b": 3, "c": 3})
        self.assertEqual(plan.reserve_exact, Fraction(0))
        self.assert_invariant(plan)

    def test_weighted_split_lands_on_exact_integers(self):
        specs = [TBS.NodeSpec("a", weight=1), TBS.NodeSpec("b", weight=2),
                 TBS.NodeSpec("c", weight=3)]
        plan = _plan(12, specs)
        self.assertEqual(_shares(plan), {"a": 2, "b": 4, "c": 6})
        self.assert_invariant(plan)

    def test_largest_remainder_prefers_bigger_fraction(self):
        # 5 秒按 1:2 切 -> 1.667 / 3.333；余数 1 给小数部分更大的 a。
        specs = [TBS.NodeSpec("a", weight=1), TBS.NodeSpec("b", weight=2)]
        plan = _plan(5, specs)
        self.assertEqual(_shares(plan), {"a": 2, "b": 3})
        self.assert_invariant(plan)

    def test_remainder_tie_uses_declaration_order(self):
        plan = _plan(1, ["a", "b", "c"])
        self.assertEqual(_shares(plan), {"a": 1, "b": 0, "c": 0})
        self.assert_invariant(plan)

    def test_subsecond_total_goes_to_reserve(self):
        plan = _plan(10.5, ["a", "b"])
        self.assertEqual(_shares(plan), {"a": 5, "b": 5})
        self.assertEqual(plan.reserve_exact, Fraction(1, 2))
        self.assert_invariant(plan)

    def test_fractional_total_mixes_units_and_reserve(self):
        plan = _plan(7.25, ["a", "b", "c"])
        self.assertEqual(_shares(plan), {"a": 3, "b": 2, "c": 2})
        self.assertEqual(plan.reserve_exact, Fraction(1, 4))
        self.assert_invariant(plan)

    def test_total_accepts_fraction_object(self):
        plan = _plan(Fraction(21, 2), ["a", "b"])
        self.assertEqual(plan.total_exact, Fraction(21, 2))
        self.assertEqual(_shares(plan), {"a": 5, "b": 5})
        self.assertEqual(plan.reserve_exact, Fraction(1, 2))
        self.assert_invariant(plan)

    def test_floor_is_guaranteed_then_excess_is_weighted(self):
        specs = [TBS.NodeSpec("a", weight=1, min_floor=80),
                 TBS.NodeSpec("b", weight=1, min_floor=0)]
        plan = _plan(100, specs)
        self.assertEqual(_shares(plan), {"a": 90, "b": 10})
        self.assert_invariant(plan)

    def test_zero_weight_node_keeps_only_floor(self):
        specs = [TBS.NodeSpec("a", weight=1, min_floor=0),
                 TBS.NodeSpec("b", weight=0, min_floor=3)]
        plan = _plan(10, specs)
        self.assertEqual(_shares(plan), {"a": 7, "b": 3})
        self.assert_invariant(plan)

    def test_floor_exceeding_budget_is_rejected_as_a_whole(self):
        specs = [TBS.NodeSpec("a", min_floor=6), TBS.NodeSpec("b", min_floor=6)]
        slicer = _slicer(10, specs)
        plan = slicer.plan
        self.assertFalse(plan.ok)
        self.assertEqual(plan.code, TBS.CODE_FLOOR_EXCEEDS)
        self.assertEqual(plan.required, 12)
        self.assertEqual(plan.available, Fraction(10))
        self.assertEqual(_shares(plan), {})
        self.assertEqual(plan.reserve_exact, Fraction(10))
        self.assertEqual(plan.message_key,
                         "time_budget.plan.floor_exceeds_budget")
        self.assertEqual(plan.params["required"], "12")
        self.assertEqual(plan.params["available"], "10")

    def test_floor_equal_to_budget_is_accepted(self):
        specs = [TBS.NodeSpec("a", min_floor=5), TBS.NodeSpec("b", min_floor=5)]
        plan = _plan(10, specs)
        self.assertTrue(plan.ok)
        self.assertEqual(_shares(plan), {"a": 5, "b": 5})
        self.assertEqual(plan.reserve_exact, Fraction(0))
        self.assert_invariant(plan)

    def test_empty_specs_keeps_everything_in_reserve(self):
        plan = _plan(3, [])
        self.assertTrue(plan.ok)
        self.assertEqual(_shares(plan), {})
        self.assertEqual(plan.reserve, 3.0)
        self.assert_invariant(plan)

    def test_plan_is_deterministic_on_replay(self):
        specs = [TBS.NodeSpec("a", weight=3), TBS.NodeSpec("b", weight=5),
                 TBS.NodeSpec("c", weight=7)]
        first = _plan(23, specs)
        second = _plan(23, specs)
        self.assertEqual(_shares(first), _shares(second))
        self.assertEqual(dict(first.params), dict(second.params))

    def test_share_of_distinguishes_none_from_zero(self):
        slicer = _slicer(1, ["a", "b", "c"])
        self.assertEqual(slicer.plan.share_of("a"), 1)
        self.assertEqual(slicer.plan.share_of("b"), 0)
        self.assertIsNone(slicer.plan.share_of("nope"))

    def test_plan_to_dict_is_json_serializable(self):
        plan = _plan(10.5, ["a", "b"])
        payload = plan.to_dict()
        self.assertEqual(payload["reserve_exact"], "1/2")
        self.assertTrue(payload["invariant_holds"])
        self.assertEqual(json.loads(json.dumps(payload))["shares"],
                         {"a": 5, "b": 5})


class ConfigErrorTest(unittest.TestCase):
    """参数非法才抛异常，且异常是结构化的。"""

    def assert_config_error(self, callable_obj, field_name, reason):
        with self.assertRaises(TBS.TimeBudgetConfigError) as ctx:
            callable_obj()
        self.assertEqual(ctx.exception.field, field_name)
        self.assertEqual(ctx.exception.reason, reason)
        self.assertIn("field", ctx.exception.to_dict())

    def test_bool_total_rejected(self):
        self.assert_config_error(lambda: _slicer(True, ["a"]),
                                 "total_seconds", "bool_not_number")

    def test_numeric_string_total_rejected(self):
        self.assert_config_error(lambda: _slicer("5", ["a"]),
                                 "total_seconds", "not_number")

    def test_nan_and_inf_rejected(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                self.assert_config_error(lambda: _slicer(value, ["a"]),
                                         "total_seconds", "not_finite")

    def test_negative_total_rejected(self):
        self.assert_config_error(lambda: _slicer(-1, ["a"]),
                                 "total_seconds", "negative")

    def test_fractional_floor_rejected(self):
        self.assert_config_error(lambda: TBS.NodeSpec("a", min_floor=1.5),
                                 "min_floor", "not_integer")

    def test_negative_weight_rejected(self):
        self.assert_config_error(lambda: TBS.NodeSpec("a", weight=-2),
                                 "weight", "negative")

    def test_all_zero_weights_rejected(self):
        specs = [TBS.NodeSpec("a", weight=0), TBS.NodeSpec("b", weight=0)]
        self.assert_config_error(lambda: _slicer(10, specs),
                                 "weight", "all_zero_weights")

    def test_duplicate_node_ids_rejected(self):
        self.assert_config_error(lambda: _slicer(10, ["a", "a"]),
                                 "node_id", "duplicate")

    def test_empty_node_id_rejected(self):
        self.assert_config_error(lambda: TBS.NodeSpec("  "),
                                 "node_id", "empty_node_id")

    def test_specs_as_bare_string_rejected(self):
        self.assert_config_error(lambda: _slicer(10, "ab"),
                                 "specs", "not_a_sequence")

    def test_invalid_seconds_rejected_on_every_operation(self):
        slicer = _slicer(10, ["a", "b"])
        for value in (-1, True, "5", float("nan")):
            with self.subTest(value=value):
                with self.assertRaises(TBS.TimeBudgetConfigError) as ctx:
                    slicer.consume("a", value)
                self.assertEqual(ctx.exception.field, "seconds")
        for value in (-1, True, "5", float("inf")):
            with self.subTest(value=value):
                with self.assertRaises(TBS.TimeBudgetConfigError):
                    slicer.reclaim("a", value)
                with self.assertRaises(TBS.TimeBudgetConfigError):
                    slicer.grant("a", value)


class ConsumeTest(unittest.TestCase):
    """消耗：超时返回 overrun，余额永不为负。"""

    def test_consume_within_share(self):
        slicer = _slicer(10, ["a", "b"])
        decision = slicer.consume("a", 3)
        self.assertTrue(decision.ok)
        self.assertEqual(decision.code, TBS.CODE_OK)
        self.assertEqual(decision.consumed, 3.0)
        self.assertEqual(decision.remaining, 2.0)
        self.assertEqual(decision.status, TBS.STATE_ALLOCATED)

    def test_consume_exactly_exhausts(self):
        slicer = _slicer(10, ["a", "b"])
        decision = slicer.consume("a", 5)
        self.assertTrue(decision.ok)
        self.assertEqual(decision.remaining, 0.0)
        self.assertEqual(decision.status, TBS.STATE_EXHAUSTED)

    def test_overrun_clamps_balance_to_zero(self):
        slicer = _slicer(10, ["a", "b"])
        decision = slicer.consume("a", 8)
        self.assertFalse(decision.ok)
        self.assertEqual(decision.code, TBS.CODE_OVERRUN)
        self.assertEqual(decision.consumed, 5.0)
        self.assertEqual(decision.overrun, 3.0)
        self.assertEqual(decision.remaining, 0.0)
        self.assertGreaterEqual(decision.remaining, 0.0)

    def test_consume_after_exhaustion_reports_overrun_not_negative(self):
        slicer = _slicer(10, ["a", "b"])
        slicer.consume("a", 5)
        decision = slicer.consume("a", 1)
        self.assertEqual(decision.code, TBS.CODE_OVERRUN)
        self.assertEqual(decision.consumed, 0.0)
        self.assertEqual(decision.overrun, 1.0)
        self.assertEqual(decision.remaining, 0.0)

    def test_fractional_consumption(self):
        slicer = _slicer(10, ["a", "b"])
        decision = slicer.consume("a", 2.5)
        self.assertEqual(decision.remaining, 2.5)
        self.assertEqual(decision.status, TBS.STATE_ALLOCATED)

    def test_consume_unknown_node(self):
        slicer = _slicer(10, ["a"])
        decision = slicer.consume("ghost", 1)
        self.assertFalse(decision.ok)
        self.assertEqual(decision.code, TBS.CODE_NODE_UNALLOCATED)
        self.assertEqual(decision.status, TBS.STATE_UNALLOCATED)

    def test_consume_on_rejected_plan_explains_reason(self):
        slicer = _slicer(10, [TBS.NodeSpec("a", min_floor=6),
                              TBS.NodeSpec("b", min_floor=6)])
        decision = slicer.consume("a", 1)
        self.assertFalse(decision.ok)
        self.assertEqual(decision.code, TBS.CODE_PLAN_REJECTED)
        self.assertEqual(decision.params["plan_code"],
                         TBS.CODE_FLOOR_EXCEEDS)

    def test_three_states_are_distinct_values(self):
        slicer = _slicer(1, ["a", "b", "c"])
        unallocated = slicer.node_state("ghost")
        zero = slicer.node_state("b")
        live = slicer.node_state("a")
        self.assertEqual(unallocated.status, TBS.STATE_UNALLOCATED)
        self.assertIsNone(unallocated.share)
        self.assertEqual(zero.status, TBS.STATE_ALLOCATED_ZERO)
        self.assertEqual(zero.share, 0)
        self.assertEqual(live.status, TBS.STATE_ALLOCATED)
        slicer.consume("a", 1)
        exhausted = slicer.node_state("a")
        self.assertEqual(exhausted.status, TBS.STATE_EXHAUSTED)
        statuses = {unallocated.status, zero.status, live.status,
                    exhausted.status}
        self.assertEqual(len(statuses), 4)

    def test_consume_on_zero_share_node_stays_allocated_zero(self):
        slicer = _slicer(1, ["a", "b", "c"])
        decision = slicer.consume("b", 1)
        self.assertEqual(decision.code, TBS.CODE_OVERRUN)
        self.assertEqual(decision.consumed, 0.0)
        self.assertEqual(decision.status, TBS.STATE_ALLOCATED_ZERO)

    def test_consume_unallocated_differs_from_zero_share(self):
        """``share is None`` 与「已分配为 0」必须是两种结论，不能都读成耗尽。"""
        slicer = _slicer(1, ["a", "b", "c"])
        self.assertIsNone(slicer.node_state("ghost").share)
        self.assertEqual(slicer.node_state("b").share, 0)
        unallocated = slicer.consume("ghost", 1)
        zero_share = slicer.consume("b", 1)
        # 码不同：未分配是「节点不在计划里」，0 份额是「计划里但没额度」。
        self.assertEqual(unallocated.code, TBS.CODE_NODE_UNALLOCATED)
        self.assertEqual(zero_share.code, TBS.CODE_OVERRUN)
        self.assertNotEqual(unallocated.code, zero_share.code)
        # 状态不同：未分配不得被显示成「已分配为 0」，更不得显示成「已耗尽」。
        self.assertEqual(unallocated.status, TBS.STATE_UNALLOCATED)
        self.assertEqual(zero_share.status, TBS.STATE_ALLOCATED_ZERO)
        self.assertNotEqual(unallocated.status, zero_share.status)
        self.assertNotEqual(unallocated.status, TBS.STATE_EXHAUSTED)
        self.assertFalse(unallocated.ok)
        # 两者的 remaining 都是 0，所以区分不靠余额，只靠 code/status。
        self.assertEqual(unallocated.remaining, 0.0)
        self.assertEqual(zero_share.remaining, 0.0)

    def test_decision_to_dict_is_json_serializable(self):
        decision = _slicer(10, ["a"]).consume("a", 1)
        payload = json.loads(json.dumps(decision.to_dict()))
        self.assertEqual(payload["code"], TBS.CODE_OK)
        self.assertEqual(payload["message_key"], "time_budget.consume.ok")


class ReclaimTest(unittest.TestCase):
    """回收：入池、重复即错、声明量必须与账面一致。"""

    def test_reclaim_returns_unused_seconds_to_pool(self):
        slicer = _slicer(10, ["a", "b"])
        slicer.consume("a", 1)
        decision = slicer.reclaim("a", 4)
        self.assertTrue(decision.ok)
        self.assertEqual(decision.reclaimed, 4.0)
        self.assertEqual(decision.pool, 4.0)
        self.assertEqual(decision.status, TBS.STATE_RECLAIMED)
        self.assertEqual(slicer.pool_seconds, 4.0)

    def test_duplicate_reclaim_is_rejected(self):
        slicer = _slicer(10, ["a", "b"])
        self.assertTrue(slicer.reclaim("a", 5).ok)
        decision = slicer.reclaim("a", 0)
        self.assertFalse(decision.ok)
        self.assertEqual(decision.code, TBS.CODE_ALREADY_RECLAIMED)
        self.assertEqual(slicer.pool_seconds, 5.0)

    def test_reclaim_mismatch_keeps_state_untouched(self):
        slicer = _slicer(10, ["a", "b"])
        slicer.consume("a", 1)
        decision = slicer.reclaim("a", 3)
        self.assertFalse(decision.ok)
        self.assertEqual(decision.code, TBS.CODE_RECLAIM_MISMATCH)
        self.assertEqual(decision.params["declared"], "3")
        self.assertEqual(decision.params["expected"], "4")
        self.assertEqual(slicer.pool_seconds, 0.0)
        state = slicer.node_state("a")
        self.assertEqual(state.remaining, 4.0)
        self.assertFalse(state.reclaimed)
        self.assertTrue(slicer.reclaim("a", 4).ok)

    def test_reclaim_unknown_node(self):
        decision = _slicer(10, ["a"]).reclaim("ghost", 1)
        self.assertEqual(decision.code, TBS.CODE_NODE_UNALLOCATED)

    def test_consume_after_reclaim_is_blocked(self):
        slicer = _slicer(10, ["a", "b"])
        slicer.reclaim("a", 5)
        decision = slicer.consume("a", 1)
        self.assertEqual(decision.code, TBS.CODE_NODE_RECLAIMED)
        self.assertEqual(slicer.node_state("a").status, TBS.STATE_RECLAIMED)

    def test_reclaimed_state_differs_from_exhausted_despite_zero_balance(self):
        """回收态 vs 耗尽态：remaining 都是 0，区分只能靠显式 reclaimed 标记。"""
        # 分 5s、只用 2s 就被提前收回：它没跑完，不是「预算用完了」。
        reclaimed_slicer = _slicer(5, ["a"])
        reclaimed_slicer.consume("a", 2)
        reclaim_decision = reclaimed_slicer.reclaim("a", 3)
        self.assertTrue(reclaim_decision.ok)
        self.assertEqual(reclaim_decision.reclaimed, 3.0)
        self.assertEqual(reclaim_decision.status, TBS.STATE_RECLAIMED)
        reclaimed = reclaimed_slicer.node_state("a")
        # 真·耗尽：5s 全部用掉。
        exhausted_slicer = _slicer(5, ["b"])
        exhausted_slicer.consume("b", 5)
        exhausted = exhausted_slicer.node_state("b")
        self.assertEqual(reclaimed.status, TBS.STATE_RECLAIMED)
        self.assertEqual(exhausted.status, TBS.STATE_EXHAUSTED)
        self.assertNotEqual(reclaimed.status, exhausted.status)
        # 两者余额都是 0 —— 所以「区分不能靠 remaining」是断言，不是注释。
        self.assertEqual(reclaimed.remaining, 0.0)
        self.assertEqual(exhausted.remaining, 0.0)
        # 唯一可靠区分：显式 reclaimed 标记（NodeState 与 SlicerDecision 都有）。
        self.assertTrue(reclaimed.reclaimed)
        self.assertFalse(exhausted.reclaimed)
        self.assertIn("reclaimed", reclaimed.to_dict())
        # 三态原语义不变：share=None 只表示未分配，两种终止态都有真实份额。
        self.assertEqual(reclaimed.share, 5)
        self.assertEqual(exhausted.share, 5)

    def test_reclaim_on_rejected_plan(self):
        slicer = _slicer(10, [TBS.NodeSpec("a", min_floor=6),
                              TBS.NodeSpec("b", min_floor=6)])
        decision = slicer.reclaim("a", 0)
        self.assertEqual(decision.code, TBS.CODE_PLAN_REJECTED)


class GrantTest(unittest.TestCase):
    """余量拨给后续节点，且记账恒等式始终成立。"""

    def test_reclaimed_time_can_be_granted_to_later_node(self):
        slicer = _slicer(10, ["a", "b"])
        slicer.reclaim("a", 5)
        decision = slicer.grant("b", 5)
        self.assertTrue(decision.ok)
        self.assertEqual(decision.granted, 5.0)
        self.assertEqual(decision.remaining, 10.0)
        self.assertEqual(slicer.node_state("b").share, 5)
        self.assertEqual(slicer.consume("b", 10).status, TBS.STATE_EXHAUSTED)
        snapshot = slicer.snapshot()
        self.assertTrue(snapshot["accounts_balanced"])
        self.assertEqual(snapshot["spent_total"], 10.0)
        self.assertEqual(snapshot["pool"], 0.0)
        self.assertEqual(snapshot["remaining_total"], 0.0)

    def test_grant_more_than_pool_is_insufficient(self):
        slicer = _slicer(10, ["a", "b"])
        decision = slicer.grant("b", 1)
        self.assertFalse(decision.ok)
        self.assertEqual(decision.code, TBS.CODE_POOL_INSUFFICIENT)
        self.assertEqual(decision.params["available"], "0")
        self.assertEqual(decision.remaining, 5.0)
        self.assertEqual(slicer.node_state("b").remaining, 5.0)

    def test_grant_unknown_node(self):
        slicer = _slicer(10, ["a"])
        slicer.reclaim("a", 5)
        decision = slicer.grant("ghost", 1)
        self.assertEqual(decision.code, TBS.CODE_NODE_UNALLOCATED)

    def test_grant_turns_allocated_zero_into_allocated(self):
        slicer = _slicer(1, ["a", "b", "c"])
        self.assertEqual(slicer.node_state("b").status,
                         TBS.STATE_ALLOCATED_ZERO)
        slicer.reclaim("a", 1)
        decision = slicer.grant("b", 1)
        self.assertTrue(decision.ok)
        self.assertEqual(slicer.node_state("b").status, TBS.STATE_ALLOCATED)
        self.assertEqual(slicer.node_state("b").remaining, 1.0)

    def test_grant_on_reclaimed_node_is_blocked(self):
        slicer = _slicer(10, ["a", "b"])
        slicer.reclaim("a", 5)
        decision = slicer.grant("a", 1)
        self.assertEqual(decision.code, TBS.CODE_NODE_RECLAIMED)

    def test_grant_on_rejected_plan(self):
        slicer = _slicer(10, [TBS.NodeSpec("a", min_floor=6),
                              TBS.NodeSpec("b", min_floor=6)])
        decision = slicer.grant("a", 1)
        self.assertEqual(decision.code, TBS.CODE_PLAN_REJECTED)

    def test_snapshot_of_rejected_plan_is_not_balanced_by_claim(self):
        slicer = _slicer(10, [TBS.NodeSpec("a", min_floor=6),
                              TBS.NodeSpec("b", min_floor=6)])
        snapshot = slicer.snapshot()
        self.assertFalse(snapshot["planned"])
        self.assertIsNone(snapshot["accounts_balanced"])
        self.assertEqual(snapshot["pool"], 0.0)
        self.assertEqual(snapshot["reserve"], 10.0)


class I18nTest(unittest.TestCase):
    """词条块：10 语种齐全、占位符一致、取词不被关键字撞名。"""

    def test_catalog_matches_used_keys_exactly(self):
        expected = {
            TBS.message_key_for("plan", TBS.CODE_OK),
            TBS.message_key_for("plan", TBS.CODE_FLOOR_EXCEEDS),
            TBS.message_key_for("consume", TBS.CODE_OK),
            TBS.message_key_for("consume", TBS.CODE_OVERRUN),
            TBS.message_key_for("consume", TBS.CODE_NODE_UNALLOCATED),
            TBS.message_key_for("consume", TBS.CODE_NODE_RECLAIMED),
            TBS.message_key_for("consume", TBS.CODE_PLAN_REJECTED),
            TBS.message_key_for("reclaim", TBS.CODE_OK),
            TBS.message_key_for("reclaim", TBS.CODE_ALREADY_RECLAIMED),
            TBS.message_key_for("reclaim", TBS.CODE_RECLAIM_MISMATCH),
            TBS.message_key_for("reclaim", TBS.CODE_NODE_UNALLOCATED),
            TBS.message_key_for("reclaim", TBS.CODE_PLAN_REJECTED),
            TBS.message_key_for("grant", TBS.CODE_OK),
            TBS.message_key_for("grant", TBS.CODE_POOL_INSUFFICIENT),
            TBS.message_key_for("grant", TBS.CODE_NODE_UNALLOCATED),
            TBS.message_key_for("grant", TBS.CODE_NODE_RECLAIMED),
            TBS.message_key_for("grant", TBS.CODE_PLAN_REJECTED),
        }
        self.assertEqual(expected, set(TBS.MESSAGE_TEXTS))

    def test_every_key_has_all_ten_languages(self):
        self.assertEqual(len(TBS.SUPPORTED_LANGS), 10)
        for key, texts in TBS.MESSAGE_TEXTS.items():
            self.assertEqual(set(texts), set(TBS.SUPPORTED_LANGS), key)
            for lang, text in texts.items():
                self.assertTrue(text.strip(), "%s:%s 为空" % (key, lang))

    def test_placeholders_are_identical_across_languages(self):
        for key, texts in TBS.MESSAGE_TEXTS.items():
            baseline = set(_PLACEHOLDER.findall(texts[TBS.DEFAULT_LANG]))
            for lang, text in texts.items():
                self.assertEqual(set(_PLACEHOLDER.findall(text)), baseline,
                                 "%s:%s" % (key, lang))

    def test_render_switches_language(self):
        key = "time_budget.consume.ok"
        zh = TBS.render_message(key, lang="zh", node="a", consumed="1",
                                remaining="4")
        en = TBS.render_message(key, lang="en", node="a", consumed="1",
                                remaining="4")
        self.assertNotEqual(zh, en)
        self.assertIn("a", zh)
        self.assertIn("a", en)

    def test_render_unknown_key_returns_key(self):
        self.assertEqual(TBS.render_message("time_budget.nope.nope"),
                         "time_budget.nope.nope")

    def test_render_survives_keyword_collision(self):
        # 两次事故的形态：调用方用 key= / code= 传格式化参数撞上形参名。
        text = TBS.render_message("time_budget.plan.ok", lang="en",
                                  key="K", code="C", nodes="2", total="10",
                                  reserve="0")
        self.assertIsInstance(text, str)
        self.assertIn("2", text)

    def test_decision_message_renders_text_not_key(self):
        decision = _slicer(10, ["a", "b"]).consume("a", 1)
        self.assertTrue(decision.message)
        self.assertNotEqual(decision.message, decision.message_key)


class SourceHygieneTest(unittest.TestCase):
    """源码判据：无 time / 平台分支 / round()，且符合行数预算。"""

    @classmethod
    def setUpClass(cls):
        with open(MODULE_PATH, "r", encoding="utf-8") as handle:
            cls.source = handle.read()
        cls.tree = ast.parse(cls.source)

    def test_no_time_module_import(self):
        imported = set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
        self.assertNotIn("time", imported)
        self.assertNotIn("os", imported)
        self.assertNotIn("platform", imported)

    def test_no_round_call(self):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotEqual(node.func.id, "round")

    def test_no_platform_branch(self):
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Attribute):
                if node.attr in ("name", "platform", "system"):
                    value = node.value
                    if isinstance(value, ast.Name):
                        self.assertNotIn(value.id, ("os", "sys", "platform"))

    def test_file_and_function_budget(self):
        self.assertLessEqual(len(self.source.splitlines()), 1200)
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                span = node.end_lineno - node.lineno
                self.assertLessEqual(span, 120, node.name)


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""``core/cost_model.py`` 回归：三轴计价、缺价即未测、前置拒绝。

运行::

    python -m unittest tests.test_cost_model -v

覆盖：
  · ``None`` 与 ``0`` 的两条路径必须分开（0 = 显式免费，None = 未测缺席）；
  · 缺价 / 缺量 / 两者都缺三种未测原因，以及 ``untested_axes`` 的固定顺序；
  · 部分计价时 ``total_usd`` 是下界、``complete`` 为 False，全未测时为 None；
  · ``precheck`` 三态：allow / reject（含 shortfall）/ unknown（fail-closed）；
  · 边界：恰好等于余额放行、余额 0 且成本 0 放行、余额非法显式报错；
  · i18n key 只产出键名，未知代码报错；
  · 模块内三个算例（``WORKED_EXAMPLES``）与实现逐字段对账。

数据根隔离用 ``_testpath.tmpdir``（仓库内固定目录，不产生 mkdtemp 孤儿）。
本模块不落盘，设置 ``XLLY_DATA`` 只是防御：防止将来误加写盘点时污染真实 data/。
"""
import dataclasses
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from _testpath import ROOT, tmpdir  # noqa: E402

os.environ["XLLY_DATA"] = tmpdir("cost-model")
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import cost_model as CM  # noqa: E402

DELTA = 1e-12


def book(**kwargs):
    return CM.PriceBook(**kwargs)


def est(**kwargs):
    return CM.Estimate(**kwargs)


class ZeroVersusNoneTest(unittest.TestCase):
    """``0`` 与 ``None`` 必须产生不同结果——本模块的第一原则。"""

    def test_explicit_zero_price_is_priced_free_not_untested(self):
        cost = CM.estimate_cost(book(tool_call_usd=0.0), est(tool_calls=4))
        self.assertEqual(cost.untested_axes, (CM.TOKENS, CM.WALL_TIME_S))
        self.assertIn(CM.TOOL_CALLS, cost.per_axis)
        self.assertEqual(cost.per_axis[CM.TOOL_CALLS], 0.0)
        self.assertNotIn(CM.TOOL_CALLS, cost.untested_reasons)

    def test_missing_price_is_absent_not_zero(self):
        cost = CM.estimate_cost(book(tool_call_usd=None), est(tool_calls=4))
        self.assertNotIn(CM.TOOL_CALLS, cost.per_axis)
        self.assertIn(CM.TOOL_CALLS, cost.untested_axes)
        self.assertEqual(cost.untested_reasons[CM.TOOL_CALLS], CM.PRICE_MISSING)

    def test_all_zero_prices_are_complete_and_total_zero(self):
        prices = CM.PriceBook(0.0, 0.0, 0.0)
        cost = CM.estimate_cost(
            prices, est(tokens=1000, tool_calls=2, wall_time_s=5))
        self.assertTrue(cost.complete)
        self.assertEqual(cost.total_usd, 0.0)
        self.assertEqual(set(cost.per_axis), set(CM.AXES))


class UntestedAxisTest(unittest.TestCase):

    def test_quantity_missing(self):
        cost = CM.estimate_cost(book(token_per_1k_usd=1.0), est())
        self.assertEqual(cost.untested_reasons[CM.TOKENS],
                         CM.QUANTITY_MISSING)

    def test_price_and_quantity_missing(self):
        cost = CM.estimate_cost(CM.PriceBook(), est())
        self.assertEqual(cost.untested_reasons[CM.TOOL_CALLS],
                         CM.PRICE_AND_QUANTITY_MISSING)
        self.assertIsNone(cost.total_usd)
        self.assertFalse(cost.complete)

    def test_untested_axes_keep_declared_order(self):
        cost = CM.estimate_cost(
            book(token_per_1k_usd=0.001), est(tokens=10))
        self.assertEqual(cost.untested_axes, (CM.TOOL_CALLS, CM.WALL_TIME_S))

    def test_partial_total_is_lower_bound(self):
        cost = CM.estimate_cost(
            book(token_per_1k_usd=0.003, tool_call_usd=0.01),
            est(tokens=12000, tool_calls=4, wall_time_s=30))
        self.assertAlmostEqual(cost.total_usd, 0.076, delta=DELTA)
        self.assertFalse(cost.complete)
        self.assertEqual(cost.untested_axes, (CM.WALL_TIME_S,))

    def test_units(self):
        prices = CM.PriceBook(0.003, 0.01, 0.0005)
        cost = CM.estimate_cost(
            prices, est(tokens=2000, tool_calls=3, wall_time_s=8))
        self.assertAlmostEqual(cost.per_axis[CM.TOKENS], 0.006, delta=DELTA)
        self.assertAlmostEqual(cost.per_axis[CM.TOOL_CALLS], 0.03, delta=DELTA)
        self.assertAlmostEqual(cost.per_axis[CM.WALL_TIME_S], 0.004,
                               delta=DELTA)
        self.assertAlmostEqual(cost.total_usd, 0.04, delta=DELTA)


class ValidationTest(unittest.TestCase):

    def test_bool_rejected(self):
        for cls in (CM.PriceBook, CM.Estimate):
            with self.assertRaises(CM.CostModelError):
                cls(**{"tokens" if cls is CM.Estimate
                       else "token_per_1k_usd": True})

    def test_negative_rejected(self):
        with self.assertRaises(CM.CostModelError):
            CM.Estimate(tokens=-1)
        with self.assertRaises(CM.CostModelError):
            CM.PriceBook(tool_call_usd=-0.01)

    def test_nan_and_inf_rejected(self):
        for bad in (float("nan"), float("inf")):
            with self.assertRaises(CM.CostModelError):
                CM.PriceBook(wall_time_per_s_usd=bad)
            with self.assertRaises(CM.CostModelError):
                CM.Estimate(wall_time_s=bad)

    def test_unknown_axis_key_rejected(self):
        with self.assertRaises(CM.CostModelError):
            CM.PriceBook.from_mapping({"token": 0.003})
        with self.assertRaises(CM.CostModelError):
            CM.Estimate.from_mapping({"seconds": 3})

    def test_non_mapping_rejected(self):
        with self.assertRaises(CM.CostModelError):
            CM.PriceBook.from_mapping([("tokens", 1.0)])

    def test_wrong_object_types_rejected(self):
        with self.assertRaises(CM.CostModelError):
            CM.estimate_cost({"tokens": 1.0}, est(tokens=1))  # type: ignore[arg-type]
        with self.assertRaises(CM.CostModelError):
            CM.estimate_cost(book(), {"tokens": 1})  # type: ignore[arg-type]
        with self.assertRaises(CM.CostModelError):
            CM.CostModel({"tokens": 1.0})  # type: ignore[arg-type]

    def test_mapping_roundtrip_keeps_missing_as_none(self):
        prices = CM.PriceBook.from_mapping({"tokens": 0.003})
        self.assertEqual(prices.as_dict()[CM.TOOL_CALLS], None)
        self.assertEqual(prices.priced_axes(), (CM.TOKENS,))
        estimate = CM.Estimate.from_mapping({"tokens": 1})
        self.assertEqual(estimate.as_dict()[CM.WALL_TIME_S], None)
        self.assertEqual(estimate.measured_axes(), (CM.TOKENS,))


class PrecheckTest(unittest.TestCase):

    def setUp(self):
        self.full = CM.PriceBook(0.003, 0.01, 0.0005)
        self.estimate = est(tokens=12000, tool_calls=4, wall_time_s=30)

    def test_allow(self):
        decision = CM.precheck(self.full, self.estimate, 0.10)
        self.assertEqual(decision.status, CM.STATUS_ALLOW)
        self.assertTrue(decision.allowed)
        self.assertEqual(decision.reason_code, CM.REASON_WITHIN_BUDGET)
        self.assertEqual(decision.shortfall_usd, 0.0)
        self.assertAlmostEqual(decision.cost_usd, 0.091, delta=DELTA)

    def test_reject_with_shortfall(self):
        decision = CM.precheck(self.full, self.estimate, 0.05)
        self.assertEqual(decision.status, CM.STATUS_REJECT)
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason_code, CM.REASON_OVER_BUDGET)
        self.assertAlmostEqual(decision.shortfall_usd, 0.041, delta=DELTA)

    def test_unknown_is_fail_closed(self):
        prices = CM.PriceBook(0.003)
        decision = CM.precheck(prices, self.estimate, 100.0)
        self.assertEqual(decision.status, CM.STATUS_UNKNOWN)
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason_code, CM.REASON_UNTESTED)
        self.assertEqual(decision.untested_axes, (CM.TOOL_CALLS, CM.WALL_TIME_S))
        self.assertIsNone(decision.shortfall_usd)
        # 已知部分仍如实给出（下界），不因未测就抹成 None。
        self.assertAlmostEqual(decision.cost_usd, 0.036, delta=DELTA)

    def test_exact_boundary_allows(self):
        decision = CM.precheck(self.full, self.estimate, 0.091)
        self.assertTrue(decision.allowed)

    def test_zero_remaining_with_zero_cost_allows(self):
        free = CM.CostModel(CM.PriceBook(0.0, 0.0, 0.0))
        decision = free.precheck(self.estimate, remaining=0)
        self.assertTrue(decision.allowed)
        self.assertEqual(decision.cost_usd, 0.0)

    def test_zero_remaining_with_cost_rejects(self):
        decision = CM.precheck(self.full, self.estimate, 0.0)
        self.assertEqual(decision.status, CM.STATUS_REJECT)
        self.assertAlmostEqual(decision.shortfall_usd, 0.091, delta=DELTA)

    def test_invalid_remaining_rejected(self):
        for bad in (-1, float("nan"), float("inf"), True, "10", None):
            with self.assertRaises(CM.CostModelError):
                CM.precheck(self.full, self.estimate, bad)

    def test_model_wrapper_matches_functions(self):
        model = CM.CostModel(self.full)
        self.assertIs(model.prices, self.full)
        self.assertEqual(model.quote(self.estimate).as_dict(),
                         CM.estimate_cost(self.full, self.estimate).as_dict())
        self.assertEqual(model.precheck(self.estimate, 0.05).as_dict(),
                         CM.precheck(self.full, self.estimate, 0.05).as_dict())
        payload = model.precheck(self.estimate, 0.05).as_dict()
        self.assertTrue(payload["reason_key"].startswith("cost.reason."))
        self.assertFalse(payload["allowed"])


class I18nKeyTest(unittest.TestCase):

    def test_keys_are_stable_names_not_translations(self):
        self.assertEqual(CM.reason_i18n_key(CM.REASON_OVER_BUDGET),
                         "cost.reason.over_budget")
        self.assertEqual(CM.axis_i18n_key(CM.WALL_TIME_S),
                         "cost.axis.wall_time_s")
        self.assertEqual(CM.untested_i18n_key(CM.PRICE_MISSING),
                         "cost.untested.price_missing")

    def test_unknown_codes_raise(self):
        with self.assertRaises(CM.CostModelError):
            CM.reason_i18n_key("budget_low")
        with self.assertRaises(CM.CostModelError):
            CM.axis_i18n_key("seconds")
        with self.assertRaises(CM.CostModelError):
            CM.untested_i18n_key("dunno")


class WorkedExamplesTest(unittest.TestCase):
    """模块 docstring 的三个算例必须能由实现复算出来（防文档漂移）。"""

    def test_examples_match_implementation(self):
        self.assertEqual(set(CM.WORKED_EXAMPLES),
                         {"token_only", "all_axes", "one_axis_unpriced"})
        for name, case in CM.WORKED_EXAMPLES.items():
            with self.subTest(example=name):
                prices = CM.PriceBook.from_mapping(case["prices"])
                estimate = CM.Estimate.from_mapping(case["estimate"])
                cost = CM.estimate_cost(prices, estimate)
                self.assertEqual(cost.untested_axes, case["untested_axes"])
                self.assertEqual(dict(cost.untested_reasons),
                                 dict(case["untested_reasons"]))
                self.assertEqual(set(cost.per_axis), set(case["per_axis"]))
                for axis, usd in case["per_axis"].items():
                    self.assertAlmostEqual(cost.per_axis[axis], usd,
                                           delta=DELTA)
                self.assertAlmostEqual(cost.total_usd, case["total_usd"],
                                       delta=DELTA)
                decision = CM.precheck(prices, estimate, case["remaining_usd"])
                self.assertEqual(decision.status, case["status"])
                self.assertEqual(decision.reason_code, case["reason_code"])
                self.assertTrue(case["title_key"].startswith("cost.example."))

    def test_all_axes_example_rejects_when_remaining_is_short(self):
        case = CM.WORKED_EXAMPLES["all_axes"]
        prices = CM.PriceBook.from_mapping(case["prices"])
        estimate = CM.Estimate.from_mapping(case["estimate"])
        decision = CM.precheck(prices, estimate, 0.05)
        self.assertEqual(decision.status, CM.STATUS_REJECT)
        self.assertAlmostEqual(decision.shortfall_usd, 0.041, delta=DELTA)


class ImmutabilityTest(unittest.TestCase):

    def test_breakdown_mappings_are_read_only(self):
        cost = CM.estimate_cost(book(token_per_1k_usd=1.0), est(tokens=1000))
        with self.assertRaises(TypeError):
            cost.per_axis[CM.TOOL_CALLS] = 0.0  # type: ignore[index]
        with self.assertRaises(TypeError):
            cost.untested_reasons[CM.TOKENS] = CM.PRICE_MISSING  # type: ignore[index]

    def test_price_book_is_frozen(self):
        prices = book(token_per_1k_usd=1.0)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            prices.token_per_1k_usd = 2.0  # type: ignore[misc]


if __name__ == "__main__":
    unittest.main(verbosity=2)

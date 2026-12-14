# -*- coding: utf-8 -*-
"""spend_predictor 回归：Decimal 分口径、区间三值、四态、时间戳纪律、边界。

运行：
    python -m unittest tests.spend_predictor_test -v
    python -O -m unittest tests.spend_predictor_test -v
    python tests/spend_predictor_test.py

覆盖：
  · 金额只认 Decimal 整分：float / int / str / bool / 负 / 非整分 / NaN 全部拒；
  · ``Decimal("0.1") + Decimal("0.2") == Decimal("0.3")`` 成立，``0.1+0.2`` 不成立；
  · 区间 ``lower <= typical <= upper``；均值按窗口总增量/总时长加权；
  · 四态各一，``INSUFFICIENT`` 不退化 ``ALLOW``；
  · 空数据 → ``INSUFFICIENT``；按点数单点 → ``INSUFFICIENT``；
  · 按秒取窗单点 → 区间退化为一点（显式假设，见模块 docstring）；
  · 时间戳回拨 / 乱序 / 重复 → 结构化错误并指出两点；
  · 累计金额回退 → 结构化错误；窗口口径必须显式传入；
  · 预算 == 下界 → STOP，== 上界 → ALLOW，介于两者 → WARN；
  · 源码 AST 中不存在 ``round`` 调用；无平台特判字符串；
  · i18n 4 条 × 10 语种，占位符集合跨语种一致。

被测模块纯计算无 I/O，但仍按项目惯例把数据根指到私有临时目录，
避免包导入触碰真实 data/。
"""
import ast
import atexit
import os
import pathlib
import re
import shutil
import sys
import tempfile
import unittest
from decimal import Decimal

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-spend-predictor-")
atexit.register(shutil.rmtree, os.environ["XLLY_DATA"], True)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import spend_predictor as SP  # noqa: E402

D = Decimal
LANGUAGES = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")
PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")

#: 三段速率：10 分/秒、20 分/秒；窗口总增量 300 分 / 20 秒 = 15 分/秒。
SAMPLES = ((0, D("0")), (10, D("100")), (20, D("300")))
LAST3 = SP.Window.last_points(3)


class DecimalDisciplineTest(unittest.TestCase):
    """钱只能是 Decimal 整分；float 与 int 都不许混进来。"""

    def test_decimal_arithmetic_is_exact(self):
        self.assertEqual(D("0.1") + D("0.2"), D("0.3"))
        self.assertNotEqual(0.1 + 0.2, 0.3)
        self.assertNotEqual(D("0.1") + D("0.2"), D("0.30000000000000004"))

    def _assert_money_error(self, bad, expected_type):
        with self.assertRaises(SP.MoneyInputError) as caught:
            SP.predict(((0, bad), (10, D("100"))), LAST3, 10)
        err = caught.exception
        self.assertEqual(err.code, "money_must_be_decimal_cents")
        self.assertEqual(err.fields["received_type"], expected_type)
        self.assertEqual(err.fields["field"], "samples[0].amount")

    def test_float_amount_rejected(self):
        self._assert_money_error(0.1, "float")
        self._assert_money_error(0.1 + 0.2, "float")

    def test_int_amount_rejected_not_treated_as_cents(self):
        self._assert_money_error(100, "int")

    def test_str_amount_rejected(self):
        self._assert_money_error("100", "str")

    def test_bool_amount_rejected(self):
        self._assert_money_error(True, "bool")

    def test_none_amount_rejected(self):
        self._assert_money_error(None, "NoneType")

    def test_negative_amount_rejected(self):
        with self.assertRaises(SP.MoneyInputError) as caught:
            SP.predict(((0, D("-1")), (10, D("100"))), LAST3, 10)
        self.assertEqual(caught.exception.fields["received"], "-1")
        self.assertEqual(caught.exception.fields["received_type"], "Decimal")

    def test_fractional_cent_rejected(self):
        with self.assertRaises(SP.MoneyInputError) as caught:
            SP.predict(((0, D("1.5")), (10, D("100"))), LAST3, 10)
        self.assertIn("整分", caught.exception.message)
        self.assertEqual(caught.exception.fields["received"], "1.5")

    def test_nan_and_infinity_rejected(self):
        for bad in (D("NaN"), D("Infinity"), D("-Infinity")):
            with self.assertRaises(SP.MoneyInputError):
                SP.predict(((0, bad), (10, D("100"))), LAST3, 10)

    def test_budget_and_spent_must_be_decimal(self):
        with self.assertRaises(SP.MoneyInputError):
            SP.advise((), LAST3, 10, 1000)  # int 预算
        with self.assertRaises(SP.MoneyInputError):
            SP.advise((), LAST3, 10, D("1000"), 0.0)  # float 已花


class IntervalTest(unittest.TestCase):
    """预测必须给区间，且三值有序。"""

    def test_three_values_are_exact_cents(self):
        pred = SP.predict(SAMPLES, LAST3, 10)
        self.assertEqual(pred.lower, D("100"))
        self.assertEqual(pred.typical, D("150"))
        self.assertEqual(pred.upper, D("200"))
        self.assertEqual(pred.used_samples, 3)
        self.assertEqual(pred.span_seconds, 20)
        self.assertFalse(pred.degenerate)
        self.assertEqual(pred.basis, SP.BASIS_SEGMENTS)
        self.assertEqual(pred.basis, "observed_segments")
        self.assertEqual(pred.horizon_seconds, 10)
        self.assertEqual(pred.window, LAST3)

    def test_lower_typical_upper_ordering(self):
        pred = SP.predict(SAMPLES, LAST3, 10)
        self.assertLessEqual(pred.lower, pred.typical)
        self.assertLessEqual(pred.typical, pred.upper)
        self.assertEqual(SP.predict(((0, D("0")), (1, D("0")), (4, D("3"))),
                                    SP.Window.last_points(3), 4).typical,
                         D("3"))

    def test_typical_is_weighted_mean(self):
        # 三段窗口整体速率 3/4 分/秒；外推 4 秒 = 3 分。
        pred = SP.predict(((0, D("0")), (1, D("0")), (4, D("3"))),
                          SP.Window.last_points(3), 4)
        self.assertEqual(pred.lower, D("0"))
        self.assertEqual(pred.typical, D("3"))
        self.assertEqual(pred.upper, D("4"))

    def test_half_up_rounding_not_bankers(self):
        # 0.5 分在 ROUND_HALF_UP 下进 1；银行家舍入会得到 0。
        pred = SP.predict(((0, D("0")), (2, D("1"))),
                          SP.Window.last_points(2), 1)
        self.assertEqual(pred.lower, D("1"))
        self.assertEqual(pred.typical, D("1"))
        self.assertEqual(pred.upper, D("1"))

    def test_weighted_mean_differs_from_arithmetic_mean(self):
        # 段一 10 秒 100 分（10 分/秒），段二 100 秒 200 分（2 分/秒）。
        samples = ((0, D("0")), (10, D("100")), (110, D("300")))
        pred = SP.predict(samples, SP.Window.last_points(3), 110)
        weighted_rate = D("300") / D("110")
        arithmetic_rate = (D("100") / D("10") + D("200") / D("100")) / 2
        self.assertNotEqual(weighted_rate, arithmetic_rate)
        self.assertEqual(weighted_rate, D("300") / D("110"))
        self.assertEqual(arithmetic_rate, D("6"))
        self.assertEqual(pred.typical, D("300"))
        self.assertEqual(arithmetic_rate * D("110"), D("660"))
        self.assertNotEqual(pred.typical, D("660"))
        self.assertEqual(pred.lower, D("220"))
        self.assertEqual(pred.upper, D("1100"))

    def test_as_dict_keeps_money_as_strings(self):
        data = SP.predict(SAMPLES, LAST3, 10).as_dict()
        self.assertEqual(data["lower"], "100")
        self.assertEqual(data["typical"], "150")
        self.assertEqual(data["upper"], "200")
        self.assertEqual(data["window"], {"kind": "count", "value": 3})
        self.assertFalse(data["degenerate"])
        self.assertEqual(data["basis"], "observed_segments")
        self.assertEqual(data["adjustments"], [])


class WindowTest(unittest.TestCase):
    """窗口必须显式选择，两种口径在采样不均时结果不同。"""

    UNEVEN = ((0, D("0")), (10, D("100")), (100, D("200")))

    def test_count_window_uses_tail_points(self):
        pred = SP.predict(self.UNEVEN, SP.Window.last_points(2), 90)
        self.assertEqual(pred.used_samples, 2)
        self.assertEqual(pred.span_seconds, 90)
        self.assertEqual(pred.lower, D("100"))
        self.assertEqual(pred.upper, D("100"))

    def test_seconds_window_uses_time_floor(self):
        # 窗口只剩一个点：必须显式声明起点才允许外推，否则是 INSUFFICIENT。
        pred = SP.predict(self.UNEVEN, SP.Window.last_seconds(50), 50,
                          origin_declared=True)
        self.assertEqual(pred.used_samples, 1)
        self.assertEqual(pred.span_seconds, 50)
        self.assertTrue(pred.degenerate)
        self.assertEqual(pred.basis, SP.BASIS_DECLARED_ORIGIN)
        self.assertEqual(pred.lower, D("200"))
        self.assertNotEqual(pred.lower, D("100"))  # 两种口径必须可区分

    def test_seconds_window_includes_boundary(self):
        pred = SP.predict(((0, D("0")), (50, D("50")), (100, D("100"))),
                          SP.Window.last_seconds(50), 100)
        self.assertEqual(pred.used_samples, 2)
        self.assertEqual(pred.span_seconds, 50)
        self.assertEqual(pred.typical, D("100"))

    def test_window_has_no_default(self):
        with self.assertRaises(TypeError):
            SP.predict(SAMPLES, horizon_seconds=10)

    def test_invalid_windows_rejected(self):
        factories = (
            lambda: SP.Window("hours", 1),
            lambda: SP.Window("count", 0),
            lambda: SP.Window("count", -1),
            lambda: SP.Window("count", True),
            lambda: SP.Window("count", 1.5),
            lambda: SP.Window.last_points("3"),
        )
        for factory in factories:
            with self.assertRaises(SP.SpendPredictorError):
                factory()

    def test_window_as_dict(self):
        self.assertEqual(SP.Window.last_seconds(60).as_dict(),
                         {"kind": "seconds", "value": 60})


class StatusTest(unittest.TestCase):
    """四态各一，INSUFFICIENT 不许退化成 ALLOW。"""

    def test_allow(self):
        advice = SP.advise(SAMPLES, LAST3, 10, D("250"))
        self.assertEqual(advice.status, SP.STATUS_ALLOW)
        self.assertEqual(advice.reason_code, SP.REASON_UPPER_WITHIN_BUDGET)
        self.assertEqual(advice.shortfall_cents, D("0"))
        self.assertIsNotNone(advice.prediction)

    def test_warn(self):
        advice = SP.advise(SAMPLES, LAST3, 10, D("150"))
        self.assertEqual(advice.status, SP.STATUS_WARN)
        self.assertEqual(advice.reason_code, SP.REASON_INSIDE_BAND)
        self.assertEqual(advice.shortfall_cents, D("50"))
        self.assertEqual(advice.remaining, D("150"))
        self.assertIsNone(advice.detail_key)

    def test_stop_when_lower_bound_exceeds_budget(self):
        advice = SP.advise(SAMPLES, LAST3, 10, D("50"))
        self.assertEqual(advice.status, SP.STATUS_STOP)
        self.assertEqual(advice.reason_code, SP.REASON_AT_OR_BELOW_LOWER)
        self.assertEqual(advice.shortfall_cents, D("150"))
        self.assertEqual(advice.detail_key,
                         "core.spend_predictor.stop.predicted_over")
        self.assertIn(advice.detail_key, SP.I18N_ENTRIES)

    def test_stop_when_already_over_budget(self):
        advice = SP.advise(SAMPLES, LAST3, 10, D("100"), D("120"))
        self.assertEqual(advice.status, SP.STATUS_STOP)
        self.assertEqual(advice.reason_code, SP.REASON_ALREADY_OVER)
        self.assertEqual(advice.remaining, D("-20"))
        self.assertIsNone(advice.prediction)
        self.assertEqual(advice.detail_key,
                         "core.spend_predictor.stop.already_over")
        self.assertIn(advice.detail_key, SP.I18N_ENTRIES)

    def test_already_over_wins_even_without_samples(self):
        advice = SP.advise((), LAST3, 10, D("100"), D("100"))
        self.assertEqual(advice.status, SP.STATUS_STOP)
        self.assertEqual(advice.reason_code, SP.REASON_ALREADY_OVER)
        self.assertEqual(advice.remaining, D("0"))

    def test_insufficient_is_not_allow(self):
        advice = SP.advise((), LAST3, 10, D("100000"))
        self.assertEqual(advice.status, SP.STATUS_INSUFFICIENT)
        self.assertNotEqual(advice.status, SP.STATUS_ALLOW)
        self.assertEqual(advice.reason_code, SP.REASON_INSUFFICIENT)
        self.assertIsNone(advice.prediction)
        self.assertEqual(advice.message_key,
                         "core.spend_predictor.status.insufficient")

    def test_all_statuses_are_declared(self):
        self.assertEqual(set(SP.STATUSES),
                         {"allow", "warn", "stop", "insufficient"})
        self.assertEqual(len(SP.STATUSES), 4)


class TimestampDisciplineTest(unittest.TestCase):
    """回拨 / 乱序 / 重复一律结构化报错并指出两点，禁止排序后继续。"""

    def test_rollback_names_both_points(self):
        with self.assertRaises(SP.TimestampOrderError) as caught:
            SP.predict(((100, D("10")), (90, D("20"))), LAST3, 10)
        err = caught.exception
        self.assertEqual(err.code, "timestamp_out_of_order")
        self.assertEqual(err.earlier_index, 0)
        self.assertEqual(err.later_index, 1)
        self.assertEqual(err.earlier_ts, 100)
        self.assertEqual(err.later_ts, 90)
        self.assertEqual(err.fields["order_violation"],
                         "timestamp_out_of_order")

    def test_out_of_order_names_both_points(self):
        with self.assertRaises(SP.TimestampOrderError) as caught:
            SP.predict(((100, D("10")), (200, D("20")), (150, D("30"))),
                       LAST3, 10)
        err = caught.exception
        self.assertEqual(err.earlier_index, 1)
        self.assertEqual(err.later_index, 2)
        self.assertEqual(err.earlier_ts, 200)
        self.assertEqual(err.later_ts, 150)

    def test_duplicate_timestamp_has_its_own_code(self):
        with self.assertRaises(SP.TimestampOrderError) as caught:
            SP.predict(((100, D("10")), (100, D("20"))), LAST3, 10)
        err = caught.exception
        self.assertEqual(err.code, "timestamp_duplicate")
        self.assertEqual(err.earlier_index, 0)
        self.assertEqual(err.later_index, 1)

    def test_float_timestamp_rejected(self):
        with self.assertRaises(SP.SampleInputError) as caught:
            SP.predict(((100.5, D("10")), (200, D("20"))), LAST3, 10)
        self.assertEqual(caught.exception.fields["received_type"], "float")
        self.assertEqual(caught.exception.fields["index"], 0)

    def test_bool_timestamp_rejected(self):
        with self.assertRaises(SP.SampleInputError) as caught:
            SP.predict(((True, D("10")), (200, D("20"))), LAST3, 10)
        self.assertEqual(caught.exception.fields["received_type"], "bool")

    def test_amount_decrease_rejected(self):
        with self.assertRaises(SP.AmountOrderError) as caught:
            SP.predict(((0, D("100")), (10, D("50"))), LAST3, 10)
        err = caught.exception
        self.assertEqual(err.code, "amount_decreased")
        self.assertEqual(err.earlier_index, 0)
        self.assertEqual(err.later_index, 1)
        self.assertEqual(err.fields["earlier_amount"], "100")
        self.assertEqual(err.fields["later_amount"], "50")

    def test_bad_sample_shapes_rejected(self):
        for bad in (None, 42, "abc", {"ts": 1}, [(0,)]):
            with self.assertRaises(SP.SampleInputError):
                SP.predict(bad, LAST3, 10)

    def test_structured_errors_are_value_errors(self):
        self.assertTrue(issubclass(SP.SpendPredictorError, ValueError))
        self.assertTrue(issubclass(SP.MoneyInputError,
                                   SP.SpendPredictorError))
        self.assertTrue(issubclass(SP.TimestampOrderError,
                                   SP.SpendPredictorError))
        self.assertTrue(issubclass(SP.AmountOrderError,
                                   SP.SpendPredictorError))


class InsufficientAndSinglePointTest(unittest.TestCase):
    """空数据/单点的口径必须显式：不知道不能当安全。"""

    def test_empty_samples_is_insufficient(self):
        with self.assertRaises(SP.InsufficientSamplesError) as caught:
            SP.predict((), LAST3, 10)
        err = caught.exception
        self.assertEqual(err.code, "insufficient_samples")
        self.assertEqual(err.sample_count, 0)
        self.assertEqual(err.window_kind, "count")

    def test_count_window_single_point_is_insufficient(self):
        with self.assertRaises(SP.InsufficientSamplesError) as caught:
            SP.predict(((1000, D("50")),), SP.Window.last_points(3), 20)
        err = caught.exception
        self.assertEqual(err.sample_count, 1)
        self.assertEqual(err.required, 2)
        self.assertEqual(err.window_kind, "count")

    def test_seconds_window_single_point_defaults_to_insufficient(self):
        with self.assertRaises(SP.InsufficientSamplesError):
            SP.predict(((1000, D("50")),), SP.Window.last_seconds(10), 20)
        advice = SP.advise(((1000, D("50")),), SP.Window.last_seconds(10),
                           20, D("500"))
        self.assertEqual(advice.status, SP.STATUS_INSUFFICIENT)
        self.assertIsNone(advice.prediction)

    def test_seconds_single_point_with_declared_origin(self):
        pred = SP.predict(((1000, D("50")),), SP.Window.last_seconds(10), 20,
                          origin_declared=True)
        self.assertTrue(pred.degenerate)
        self.assertEqual(pred.basis, SP.BASIS_DECLARED_ORIGIN)
        self.assertEqual(pred.basis, "declared_origin")
        self.assertEqual(pred.lower, D("100"))
        self.assertEqual(pred.typical, D("100"))
        self.assertEqual(pred.upper, D("100"))
        self.assertEqual(pred.lower, pred.typical)
        self.assertEqual(pred.typical, pred.upper)
        self.assertEqual(pred.used_samples, 1)
        self.assertEqual(pred.span_seconds, 10)

    def test_insufficient_advice_keeps_budget_facts(self):
        advice = SP.advise((), SP.Window.last_seconds(60), 30, D("500"), D("80"))
        self.assertEqual(advice.status, SP.STATUS_INSUFFICIENT)
        self.assertEqual(advice.budget, D("500"))
        self.assertEqual(advice.spent, D("80"))
        self.assertEqual(advice.remaining, D("420"))
        self.assertEqual(advice.sample_count, 0)


class BudgetBoundaryTest(unittest.TestCase):
    """预算 == 下界 / == 上界 / 介于两者，三种不同建议。"""

    def test_budget_equals_lower_bound_is_stop(self):
        advice = SP.advise(SAMPLES, LAST3, 10, D("100"))
        self.assertEqual(advice.status, SP.STATUS_STOP)
        self.assertEqual(advice.reason_code, SP.REASON_AT_OR_BELOW_LOWER)

    def test_budget_equals_upper_bound_is_allow(self):
        advice = SP.advise(SAMPLES, LAST3, 10, D("200"))
        self.assertEqual(advice.status, SP.STATUS_ALLOW)
        self.assertEqual(advice.reason_code, SP.REASON_UPPER_WITHIN_BUDGET)

    def test_budget_between_bounds_is_warn(self):
        for budget in (D("101"), D("150"), D("199")):
            advice = SP.advise(SAMPLES, LAST3, 10, budget)
            self.assertEqual(advice.status, SP.STATUS_WARN)
            self.assertEqual(advice.reason_code, SP.REASON_INSIDE_BAND)

    def test_three_boundary_cases_give_three_statuses(self):
        statuses = {
            SP.advise(SAMPLES, LAST3, 10, D("100")).status,
            SP.advise(SAMPLES, LAST3, 10, D("150")).status,
            SP.advise(SAMPLES, LAST3, 10, D("200")).status,
        }
        self.assertEqual(statuses,
                         {SP.STATUS_STOP, SP.STATUS_WARN, SP.STATUS_ALLOW})

    def test_spent_shifts_boundary(self):
        advice = SP.advise(SAMPLES, LAST3, 10, D("300"), D("100"))
        self.assertEqual(advice.remaining, D("200"))
        self.assertEqual(advice.status, SP.STATUS_ALLOW)

    def test_degenerate_interval_exact_budget_is_allow(self):
        samples = ((1000, D("50")),)
        window = SP.Window.last_seconds(10)
        pred = SP.predict(samples, window, 20, origin_declared=True)
        advice = SP.advise(samples, window, 20, pred.upper,
                           origin_declared=True)
        self.assertEqual(advice.status, SP.STATUS_ALLOW)

    def test_horizon_must_be_positive_int(self):
        for bad in (0, -1, 1.5, True, "10"):
            with self.assertRaises(SP.SampleInputError):
                SP.predict(SAMPLES, LAST3, bad)

    def test_flags_must_be_real_bool(self):
        for bad in (1, 0, "true", None):
            with self.assertRaises(SP.SpendPredictorError):
                SP.predict(SAMPLES, LAST3, 10, allow_decrease=bad)
            with self.assertRaises(SP.SpendPredictorError):
                SP.predict(SAMPLES, LAST3, 10, origin_declared=bad)

    def test_advice_as_dict_is_json_safe(self):
        data = SP.advise(SAMPLES, LAST3, 10, D("150")).as_dict()
        self.assertEqual(data["status"], "warn")
        self.assertEqual(data["remaining"], "150")
        self.assertEqual(data["shortfall_cents"], "50")
        self.assertEqual(data["prediction"]["upper"], "200")
        self.assertIsInstance(data["prediction"], dict)
        self.assertEqual(data["message_key"], "core.spend_predictor.status.warn")


class RefundAdjustmentTest(unittest.TestCase):
    """退款/账单修正：默认拒绝，allow_decrease 显式放行并留审计事件。"""

    REFUND = ((0, D("1000")), (10, D("900")), (20, D("1000")))

    def test_default_still_rejects_decrease(self):
        with self.assertRaises(SP.AmountOrderError) as caught:
            SP.predict(self.REFUND, SP.Window.last_points(3), 10)
        self.assertEqual(caught.exception.code, "amount_decreased")

    def test_allow_decrease_records_event_and_skips_segment(self):
        pred = SP.predict(self.REFUND, SP.Window.last_points(3), 10,
                          allow_decrease=True)
        self.assertEqual(pred.lower, D("100"))
        self.assertEqual(pred.typical, D("100"))
        self.assertEqual(pred.upper, D("100"))
        self.assertEqual(pred.span_seconds, 10)
        self.assertEqual(len(pred.adjustments), 1)
        event = pred.adjustments[0]
        self.assertEqual(event.code, SP.ADJUSTMENT_SEEN)
        self.assertEqual(event.code, "adjustment_seen")
        self.assertEqual(event.earlier_index, 0)
        self.assertEqual(event.later_index, 1)
        self.assertEqual(event.delta, D("-100"))
        self.assertEqual(pred.as_dict()["adjustments"][0]["delta"], "-100")

    def test_all_refund_segments_are_insufficient(self):
        samples = ((0, D("1000")), (10, D("900")), (20, D("800")))
        with self.assertRaises(SP.InsufficientSamplesError):
            SP.predict(samples, SP.Window.last_points(3), 10,
                       allow_decrease=True)

    def test_advice_keeps_adjustments_even_when_insufficient(self):
        samples = ((0, D("1000")), (10, D("900")))
        advice = SP.advise(samples, SP.Window.last_points(3), 10, D("5000"),
                           allow_decrease=True)
        self.assertEqual(advice.status, SP.STATUS_INSUFFICIENT)
        self.assertEqual(len(advice.adjustments), 1)
        self.assertEqual(advice.as_dict()["adjustments"][0]["code"],
                         "adjustment_seen")

    def test_adjustment_as_dict_uses_strings(self):
        pred = SP.predict(self.REFUND, SP.Window.last_points(3), 10,
                          allow_decrease=True)
        data = pred.adjustments[0].as_dict()
        self.assertEqual(data["earlier_amount"], "1000")
        self.assertEqual(data["later_amount"], "900")
        self.assertEqual(data["delta"], "-100")


class I18nTest(unittest.TestCase):
    """词条：4 态标题 + 2 条 STOP 细分 × 10 语种，占位符跨语种一致。"""

    def test_status_keys_cover_all_statuses(self):
        expected = {"core.spend_predictor.status." + s for s in SP.STATUSES}
        expected |= {
            "core.spend_predictor.stop.already_over",
            "core.spend_predictor.stop.predicted_over",
        }
        self.assertEqual(set(SP.I18N_ENTRIES), expected)

    def test_stop_details_carry_different_facts(self):
        already = SP.I18N_ENTRIES["core.spend_predictor.stop.already_over"]
        predicted = SP.I18N_ENTRIES["core.spend_predictor.stop.predicted_over"]
        self.assertEqual(set(PLACEHOLDER.findall(already["zh"])),
                         {"spent", "budget"})
        self.assertEqual(set(PLACEHOLDER.findall(predicted["zh"])),
                         {"remaining", "lower"})
        self.assertNotEqual(set(PLACEHOLDER.findall(already["en"])),
                            set(PLACEHOLDER.findall(predicted["en"])))

    def test_every_entry_has_ten_languages(self):
        for table in SP.I18N_ENTRIES.values():
            self.assertEqual(set(table), set(LANGUAGES))

    def test_placeholders_match_across_languages(self):
        for key, table in SP.I18N_ENTRIES.items():
            groups = [set(PLACEHOLDER.findall(text))
                      for text in table.values()]
            self.assertTrue(groups[0], key)
            for group in groups[1:]:
                self.assertEqual(group, groups[0], key)

    def test_no_empty_translation(self):
        for table in SP.I18N_ENTRIES.values():
            for text in table.values():
                self.assertTrue(text.strip())

    def test_status_i18n_key_and_unknown(self):
        for status in SP.STATUSES:
            self.assertEqual(SP.status_i18n_key(status),
                             "core.spend_predictor.status." + status)
        with self.assertRaises(SP.SpendPredictorError):
            SP.status_i18n_key("nope")


class SourceDisciplineTest(unittest.TestCase):
    """源码 AST：没有 round 调用，也没有平台特判。"""

    SOURCE = pathlib.Path(SP.__file__).read_text(encoding="utf-8")
    TREE = ast.parse(SOURCE)

    def test_no_round_call(self):
        calls = []
        for node in ast.walk(self.TREE):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name) and func.id == "round":
                calls.append(node.lineno)
            if isinstance(func, ast.Attribute) and func.attr == "round":
                calls.append(node.lineno)
        self.assertEqual(calls, [])

    def test_no_platform_branch(self):
        self.assertNotIn("os.name", self.SOURCE)
        self.assertNotIn("sys.platform", self.SOURCE)
        self.assertNotIn("platform.system", self.SOURCE)

    def test_file_and_function_budget(self):
        self.assertLessEqual(len(self.SOURCE.splitlines()), 1200)
        for node in ast.walk(self.TREE):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                self.assertLessEqual(node.end_lineno - node.lineno, 120,
                                     node.name)

    def test_no_bare_assert_in_module(self):
        asserts = [n.lineno for n in ast.walk(self.TREE)
                   if isinstance(n, ast.Assert)]
        self.assertEqual(asserts, [])


if __name__ == "__main__":
    unittest.main()


# -*- coding: utf-8 -*-
"""``core/device_clock.py`` 的契约测试（纯标准库，Windows 实跑）。

运行（在 ``xlly-harness`` 下）：
    python -m unittest tests.device_clock_test -v
    python tests/device_clock_test.py
    python -O -m unittest tests.device_clock_test -v

[2026-11-10 迁移] 原住 `xlly_harness/tests/`（run_quick 只扫仓库根 `tests/`），
迁到 `tests/` 后取根少剥一层。

本文件不使用裸 ``assert``，全部走 ``self.assert*``，因此 ``-O`` 下不会失效。
"""
import ast
import dataclasses
import json
import os
import string
import sys
import tempfile
import unittest
import warnings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_OLD_DATA = os.environ.get("XLLY_DATA")
_TMP_DATA = tempfile.TemporaryDirectory(prefix="xlly-dc-test-")
os.environ["XLLY_DATA"] = _TMP_DATA.name

from xlly_harness.core import device_clock as DC          # noqa: E402
from xlly_harness.i18n import LANGS                       # noqa: E402

T0 = "2026-11-10T10:00:00+00:00"


def tearDownModule():
    """恢复环境变量并删除临时数据根，不留孤儿目录。"""
    if _OLD_DATA is None:
        os.environ.pop("XLLY_DATA", None)
    else:
        os.environ["XLLY_DATA"] = _OLD_DATA
    _TMP_DATA.cleanup()


def _clocks(**meta):
    return {name: DC.DeviceClock(name, *args) for name, args in meta.items()}


def _pair(left, right, clocks):
    return DC.compare_observations(left, right, clocks)


class DeviceModelTest(unittest.TestCase):
    """入参校验与 None / 0 的语义分界。"""

    def test_uncertainty_none_and_zero_are_different(self):
        unknown = DC.DeviceClock("laptop", uncertainty_ms=None)
        exact = DC.DeviceClock("laptop", uncertainty_ms=0)
        self.assertFalse(unknown.uncertainty_known)
        self.assertTrue(exact.uncertainty_known)
        self.assertIsNone(unknown.to_dict()["uncertainty_ms"])
        self.assertEqual(exact.to_dict()["uncertainty_ms"], 0)

    def test_rejects_bool_and_negative_metadata(self):
        with self.assertRaises(DC.DeviceClockError) as ctx:
            DC.DeviceClock("laptop", offset_ms=True)
        self.assertEqual(ctx.exception.msg_key,
                         "core.device_clock.err.int_field")
        with self.assertRaises(DC.DeviceClockError) as ctx:
            DC.DeviceClock("laptop", uncertainty_ms=-1)
        self.assertEqual(ctx.exception.msg_key, "core.device_clock.err.range")

    def test_rejects_empty_device_and_bad_clock_kind(self):
        with self.assertRaises(DC.DeviceClockError) as ctx:
            DC.DeviceClock("   ")
        self.assertEqual(ctx.exception.msg_key, "core.device_clock.err.name")
        with self.assertRaises(DC.DeviceClockError) as ctx:
            DC.Observation("laptop", "clockwork", T0)
        self.assertEqual(ctx.exception.msg_key,
                         "core.device_clock.err.clock_kind")


class MonotonicContractTest(unittest.TestCase):
    """立身之本：单调钟不能跨设备比较。"""

    def test_cross_device_monotonic_is_refused_not_forced(self):
        clocks = _clocks(laptop=(0, 0), cloud=(0, 0))
        order = _pair(DC.Observation("laptop", "monotonic", 100),
                      DC.Observation("cloud", "monotonic", 200), clocks)
        self.assertEqual(order.verdict, DC.ORDER_REFUSED)
        self.assertEqual(order.reason, DC.REASON_MONOTONIC_CROSS_DEVICE)
        self.assertFalse(order.determinate)
        self.assertIsNone(order.delta_ms)
        self.assertIsNone(order.possible_low_ms)
        self.assertIn("refused", order.to_dict()["verdict"])

    def test_same_device_monotonic_only_compares_locally(self):
        clocks = _clocks(laptop=(0, 0))
        order = _pair(DC.Observation("laptop", "monotonic", 100),
                      DC.Observation("laptop", "monotonic", 200), clocks)
        self.assertEqual(order.verdict, DC.ORDER_BEFORE)
        self.assertEqual(order.reason, DC.REASON_MONOTONIC_LOCAL)
        self.assertIsNone(order.delta_ms)          # 单位未知，不硬换算
        equal = _pair(DC.Observation("laptop", "monotonic", 200),
                      DC.Observation("laptop", "monotonic", 200), clocks)
        self.assertEqual(equal.verdict, DC.ORDER_SAME)

    def test_wall_and_monotonic_are_different_coordinates(self):
        clocks = _clocks(laptop=(0, 0))
        order = _pair(DC.Observation("laptop", "wall", T0),
                      DC.Observation("laptop", "monotonic", 1), clocks)
        self.assertEqual(order.verdict, DC.ORDER_REFUSED)
        self.assertEqual(order.reason, DC.REASON_CLOCK_KIND_MISMATCH)

    def test_align_never_merges_monotonic_into_wall_timeline(self):
        clocks = _clocks(laptop=(0, 0))
        result = DC.align([
            DC.Observation("laptop", "wall", T0),
            DC.Observation("laptop", "monotonic", 10),
        ], clocks)
        self.assertEqual(result.stats.total, 2)
        self.assertEqual(result.stats.merged, 1)
        self.assertEqual(result.stats.refused, 1)
        self.assertEqual(result.refused[0].clock, DC.CLOCK_MONOTONIC)
        self.assertEqual(result.refused[0].reason,
                         DC.REASON_MONOTONIC_CROSS_DEVICE)

    def test_module_docstring_states_the_foundation(self):
        text = DC.__doc__ or ""
        self.assertIn("跨设备不可比", text)
        self.assertIn("monotonic", text)
        self.assertIn("refused", text)

    def test_nonzero_uncertainty_on_monotonic_observation_warns(self):
        """给单调钟观测配不确定度是无效旋钮：必须可观测，不能静默。"""
        clocks = _clocks(laptop=(0, 500))
        with self.assertWarns(UserWarning) as caught:
            DC.align([DC.Observation("laptop", "monotonic", 10)], clocks)
        text = str(caught.warning)
        self.assertIn("laptop", text)
        self.assertIn("500", text)

    def test_zero_uncertainty_on_monotonic_observation_is_silent(self):
        clocks = _clocks(laptop=(0, 0))
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            DC.align([DC.Observation("laptop", "monotonic", 10)], clocks)
        self.assertEqual(
            [w for w in caught if issubclass(w.category, UserWarning)], [])


class UncertaintyContractTest(unittest.TestCase):
    """闭区间、边界相等、None 与 0 的成对行为。"""

    def test_diff_inside_sum_is_uncertain_and_interval_is_closed(self):
        clocks = _clocks(laptop=(0, 10), cloud=(0, 10))
        left = DC.Observation("laptop", "wall", T0)
        right = DC.Observation("cloud", "wall",
                               "2026-11-10T10:00:00.015000+00:00")
        order = _pair(left, right, clocks)
        self.assertEqual(order.verdict, DC.ORDER_UNCERTAIN)
        self.assertEqual(order.reason, DC.REASON_WITHIN_UNCERTAINTY)
        self.assertEqual(order.delta_ms, -15)       # 左减右
        self.assertEqual(order.uncertainty_ms, 20)
        self.assertEqual(order.possible_low_ms, -35)
        self.assertEqual(order.possible_high_ms, 5)
        self.assertFalse(order.determinate)
        self.assertIn("无法确定先后",
                      DC.I18N_ENTRIES["core.device_clock.conclusion.uncertain"]["zh"])

    def test_boundary_equality_is_still_uncertain(self):
        clocks = _clocks(laptop=(0, 10), cloud=(0, 10))
        exactly = _pair(
            DC.Observation("laptop", "wall", T0),
            DC.Observation("cloud", "wall",
                           "2026-11-10T10:00:00.020000+00:00"), clocks)
        beyond = _pair(
            DC.Observation("laptop", "wall", T0),
            DC.Observation("cloud", "wall",
                           "2026-11-10T10:00:00.020001+00:00"), clocks)
        self.assertEqual(exactly.verdict, DC.ORDER_UNCERTAIN)  # diff == u_a + u_b
        self.assertEqual(beyond.verdict, DC.ORDER_BEFORE)

    def test_closed_interval_boundary_pinned_on_both_sides(self):
        """u_a=10, u_b=5：diff 恰好 -15 不确定，-16 必须确定（防写成 ``<``）。"""
        clocks = _clocks(laptop=(0, 10), cloud=(0, 5))
        exactly = _pair(
            DC.Observation("laptop", "wall", T0),
            DC.Observation("cloud", "wall",
                           "2026-11-10T10:00:00.015000+00:00"), clocks)
        beyond = _pair(
            DC.Observation("laptop", "wall", T0),
            DC.Observation("cloud", "wall",
                           "2026-11-10T10:00:00.016000+00:00"), clocks)
        self.assertEqual(exactly.delta_ms, -15)
        self.assertEqual(exactly.uncertainty_ms, 15)
        self.assertEqual(exactly.verdict, DC.ORDER_UNCERTAIN)
        self.assertFalse(exactly.determinate)
        self.assertEqual(exactly.possible_low_ms, -30)
        self.assertEqual(exactly.possible_high_ms, 0)
        self.assertEqual(beyond.delta_ms, -16)
        self.assertEqual(beyond.verdict, DC.ORDER_BEFORE)
        self.assertTrue(beyond.determinate)

    def test_none_uncertainty_never_yields_definite_order(self):
        unknown = _clocks(laptop=(0, None), cloud=(0, 0))
        order = _pair(DC.Observation("laptop", "wall", T0),
                      DC.Observation("cloud", "wall",
                                     "2026-11-10T10:01:00+00:00"), unknown)
        self.assertEqual(order.verdict, DC.ORDER_UNCERTAIN)
        self.assertEqual(order.reason, DC.REASON_UNCERTAINTY_UNKNOWN)
        self.assertIsNone(order.uncertainty_ms)
        self.assertIsNone(order.possible_low_ms)

    def test_zero_uncertainty_gives_definite_order_for_distinct_instants(self):
        exact = _clocks(laptop=(0, 0), cloud=(0, 0))
        order = _pair(DC.Observation("laptop", "wall", T0),
                      DC.Observation("cloud", "wall",
                                     "2026-11-10T10:00:00.001000+00:00"),
                      exact)
        self.assertEqual(order.verdict, DC.ORDER_BEFORE)
        self.assertTrue(order.determinate)
        self.assertEqual(order.uncertainty_ms, 0)

    def test_same_instant_with_zero_uncertainty_is_still_not_ordered(self):
        exact = _clocks(laptop=(0, 0), cloud=(0, 0))
        order = _pair(DC.Observation("laptop", "wall", T0),
                      DC.Observation("cloud", "wall", T0), exact)
        self.assertEqual(order.verdict, DC.ORDER_UNCERTAIN)
        self.assertEqual(order.possible_low_ms, 0)
        self.assertEqual(order.possible_high_ms, 0)

    def test_offset_moves_instant_and_flips_verdict(self):
        clocks = _clocks(laptop=(1500, 0), cloud=(0, 0))
        ahead = _pair(DC.Observation("laptop", "wall", T0),
                      DC.Observation("cloud", "wall",
                                     "2026-11-10T10:00:01+00:00"), clocks)
        behind = _pair(DC.Observation("laptop", "wall", T0),
                       DC.Observation("cloud", "wall",
                                      "2026-11-10T10:00:01+00:00"),
                       _clocks(laptop=(-1500, 0), cloud=(0, 0)))
        self.assertEqual(ahead.verdict, DC.ORDER_AFTER)
        self.assertEqual(ahead.delta_ms, 500)
        self.assertEqual(behind.verdict, DC.ORDER_BEFORE)
        self.assertEqual(behind.delta_ms, -2500)

    def test_adjacent_uncertain_makes_alignment_not_fully_determined(self):
        clocks = _clocks(laptop=(0, 10000), cloud=(0, 10000))
        result = DC.align([
            DC.Observation("laptop", "wall", T0),
            DC.Observation("cloud", "wall",
                           "2026-11-10T10:00:00.005000+00:00"),
        ], clocks)
        self.assertEqual(result.stats.adjacent_pairs, 1)
        self.assertEqual(result.stats.uncertain_pairs, 1)
        self.assertFalse(result.fully_determined)
        self.assertEqual(result.uncertain_pairs[0].verdict,
                         DC.ORDER_UNCERTAIN)


class StepBackAndDisorderTest(unittest.TestCase):
    """回拨与乱序必须报出具体位置，不靠排序掩盖。"""

    def test_same_device_step_back_has_index_and_both_raw_instants(self):
        clocks = _clocks(laptop=(0, 0))
        found = DC.detect_step_backs([
            DC.Observation("laptop", "wall", "2026-11-10T10:00:02+00:00"),
            DC.Observation("laptop", "wall", "2026-11-10T10:00:01+00:00"),
        ], clocks)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].device, "laptop")
        self.assertEqual(found[0].prev_index, 0)
        self.assertEqual(found[0].index, 1)
        self.assertEqual(found[0].rollback_ms, 1000)
        self.assertEqual(found[0].rollback_us, 1000000)
        self.assertIn("2026-11-10T10:00:02", found[0].prev_ts)
        self.assertIn("2026-11-10T10:00:01", found[0].curr_ts)

    def test_timezone_equivalent_step_back_is_detected(self):
        clocks = _clocks(laptop=(0, 0))
        found = DC.detect_step_backs([
            DC.Observation("laptop", "wall", "2026-11-10T10:00:02+00:00"),
            DC.Observation("laptop", "wall", "2026-11-10T18:00:01+08:00"),
        ], clocks)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].rollback_ms, 1000)

    def test_sub_millisecond_rollback_is_not_hidden_as_zero(self):
        clocks = _clocks(laptop=(0, 0))
        found = DC.detect_step_backs([
            DC.Observation("laptop", "wall",
                           "2026-11-10T10:00:00.001000+00:00"),
            DC.Observation("laptop", "wall",
                           "2026-11-10T10:00:00.000500+00:00"),
        ], clocks)
        self.assertEqual(found[0].rollback_ms, 0)
        self.assertEqual(found[0].rollback_us, 500)

    def test_align_reports_step_back_and_cross_device_disorder(self):
        clocks = _clocks(laptop=(0, 0), cloud=(0, 0))
        result = DC.align([
            DC.Observation("laptop", "wall", "2026-11-10T10:00:03+00:00"),
            DC.Observation("cloud", "wall", "2026-11-10T10:00:01+00:00"),
            DC.Observation("laptop", "wall", "2026-11-10T10:00:02+00:00"),
        ], clocks)
        self.assertEqual(result.stats.merged, 3)
        self.assertEqual(result.stats.step_backs, 1)
        self.assertEqual(result.stats.out_of_order, 1)
        self.assertEqual(result.step_backs[0].prev_index, 0)
        self.assertEqual(result.step_backs[0].index, 2)
        disorder = result.out_of_order[0]
        self.assertEqual(disorder.prev_index, 0)
        self.assertEqual(disorder.curr_index, 1)
        self.assertEqual(disorder.prev_position, 2)
        self.assertEqual(disorder.curr_position, 0)
        self.assertEqual(disorder.step_ms, 2000)
        self.assertEqual([e.index for e in result.events], [1, 2, 0])

    def test_same_device_backwards_is_not_double_reported_as_disorder(self):
        clocks = _clocks(laptop=(0, 0))
        result = DC.align([
            DC.Observation("laptop", "wall", "2026-11-10T10:00:02+00:00"),
            DC.Observation("laptop", "wall", "2026-11-10T10:00:01+00:00"),
        ], clocks)
        self.assertEqual(result.stats.step_backs, 1)
        self.assertEqual(result.stats.out_of_order, 0)


class ParseContractTest(unittest.TestCase):
    """三态口径复用，不重复实现、不猜本地时区。"""

    def test_parse_is_reused_from_event_replay(self):
        from xlly_harness.core import event_replay as ER
        self.assertIs(DC.parse_ts, ER.parse_ts)

    def test_naive_timestamp_is_rejected_with_explicit_message_key(self):
        clocks = _clocks(laptop=(0, 0))
        with self.assertRaises(DC.DeviceClockError) as ctx:
            DC.align([DC.Observation("laptop", "wall",
                                     "2026-11-10T10:00:00")], clocks)
        self.assertEqual(ctx.exception.msg_key,
                         "core.device_clock.err.tz_naive")
        self.assertIn("没带时区的时间不许参与跨设备排序", str(ctx.exception))

    def test_invalid_timestamp_is_rejected(self):
        clocks = _clocks(laptop=(0, 0))
        with self.assertRaises(DC.DeviceClockError) as ctx:
            DC.align([DC.Observation("laptop", "wall", "not-a-time")], clocks)
        self.assertEqual(ctx.exception.msg_key,
                         "core.device_clock.err.ts_invalid")

    def test_zulu_timestamp_is_accepted(self):
        clocks = _clocks(laptop=(0, 0))
        result = DC.align([DC.Observation("laptop", "wall",
                                          "2026-11-10T10:00:00Z")], clocks)
        self.assertEqual(result.stats.merged, 1)
        self.assertIn("+00:00", result.events[0].ts_utc)


class I18nContractTest(unittest.TestCase):
    """十语种齐全、占位符一致、辅助函数首参不叫 key。"""

    def test_every_entry_has_all_ten_languages(self):
        self.assertEqual(len(LANGS), 10)
        for msg_key, table in DC.I18N_ENTRIES.items():
            self.assertEqual(set(table), set(LANGS), msg_key)

    def test_placeholders_match_across_languages(self):
        formatter = string.Formatter()
        for msg_key, table in DC.I18N_ENTRIES.items():
            def fields(text):
                return set(part[1] for part in formatter.parse(text)
                           if part[1] is not None)
            expected = fields(table["zh"])
            for lang in LANGS:
                self.assertEqual(fields(table[lang]), expected,
                                 "%s/%s" % (msg_key, lang))

    def test_msg_helper_first_parameter_is_not_key(self):
        import inspect
        params = list(inspect.signature(DC._msg).parameters)
        self.assertEqual(params[0], "msg_key")
        self.assertNotIn("key", params)

    def test_verdict_and_reason_text_are_non_empty(self):
        for verdict in DC.ORDER_VERDICTS:
            text = DC.verdict_text(verdict)
            self.assertIsInstance(text, str)
            self.assertTrue(text)
            self.assertNotEqual(text, "core.device_clock.verdict." + verdict)
        for reason in (DC.REASON_EXACT, DC.REASON_WITHIN_UNCERTAINTY,
                       DC.REASON_UNCERTAINTY_UNKNOWN,
                       DC.REASON_MONOTONIC_LOCAL,
                       DC.REASON_MONOTONIC_CROSS_DEVICE,
                       DC.REASON_CLOCK_KIND_MISMATCH):
            self.assertTrue(DC.reason_text(reason))

    def test_conclusion_and_summary_render(self):
        clocks = _clocks(laptop=(0, 10), cloud=(0, 10))
        order = _pair(DC.Observation("laptop", "wall", T0),
                      DC.Observation("cloud", "wall", T0), clocks)
        self.assertEqual(order.verdict, DC.ORDER_UNCERTAIN)
        self.assertTrue(order.conclusion())
        self.assertNotIn("{left}", order.conclusion())
        result = DC.align([DC.Observation("laptop", "wall", T0)], clocks)
        self.assertTrue(result.summary())
        self.assertNotIn("{total}", result.summary())

    def test_fallback_hits_counter_is_queryable(self):
        """静默回退会漏掉 i18n 收口：必须能查询「有多少次走了模块内词条」。"""
        before = DC.fallback_hits()
        self.assertIsInstance(before, int)
        probed = DC._msg("core.device_clock.__probe__.missing")
        self.assertEqual(probed, "core.device_clock.__probe__.missing")
        self.assertEqual(DC.fallback_hits(), before + 1)


class DocContractTest(unittest.TestCase):
    """评审要求写死的口径必须真的落在 docstring 里，而不是只在对话里。"""

    def test_module_reason_is_dimensional_not_precision(self):
        text = DC.__doc__ or ""
        self.assertIn("计数原点随设备启动", text)
        self.assertIn("没有物理意义", text)
        self.assertIn("量纲", text)

    def test_uncertainty_is_wall_clock_only(self):
        text = DC.DeviceClock.__doc__ or ""
        self.assertIn("墙钟校正的误差界", text)
        self.assertIn("单调钟读数是本机计数器精确值", text)
        self.assertIn("比较不使用本字段", text)

    def test_delta_direction_is_signed(self):
        text = DC.PairOrder.__doc__ or ""
        self.assertIn("有符号", text)
        self.assertIn("不是绝对差", text)
        self.assertIn("正值表示 left 更晚", text)

    def test_rollback_us_is_not_swallowed(self):
        text = DC.ClockStepBack.__doc__ or ""
        self.assertIn("判定用的精确值", text)
        self.assertIn("「0 毫秒」不等于「没有回拨」", text)


class AsdictSerializationContractTest(unittest.TestCase):
    """锁住 ``asdict`` 改造：``asdict`` 是递归深拷贝，不能只靠推理。"""

    def _assert_contract(self, cls, obj):
        out = obj.to_dict()
        self.assertEqual(list(out.keys()),
                         [f.name for f in dataclasses.fields(cls)])
        for name in out:
            self.assertIs(type(out[name]), type(getattr(obj, name)),
                          msg="%s.%s 被 asdict 改了类型" % (cls.__name__, name))
        first = json.dumps(obj.to_dict(), ensure_ascii=False)
        second = json.dumps(obj.to_dict(), ensure_ascii=False)
        self.assertEqual(first.encode("utf-8"), second.encode("utf-8"))

    def test_pair_order_contract(self):
        clocks = _clocks(laptop=(0, 10), cloud=(0, 10))
        obj = _pair(DC.Observation("laptop", "wall", T0),
                    DC.Observation("cloud", "wall", T0), clocks)
        self._assert_contract(DC.PairOrder, obj)
        self.assertIsInstance(obj.determinate, bool)

    def test_clock_step_back_contract(self):
        obj = DC.ClockStepBack("laptop", 0, 1, T0,
                               "2026-11-10T09:59:59.999500+00:00", 0, 500)
        self._assert_contract(DC.ClockStepBack, obj)

    def test_disorder_contract(self):
        obj = DC.Disorder(0, 1, "laptop", "cloud", T0,
                          "2026-11-10T09:59:59+00:00", 1, 0, -1000, -1000000)
        self._assert_contract(DC.Disorder, obj)

    def test_refused_observation_contract(self):
        obj = DC.RefusedObservation(0, "phone", "monotonic", "123.5",
                                    DC.REASON_MONOTONIC_CROSS_DEVICE)
        self._assert_contract(DC.RefusedObservation, obj)

    def test_aligned_event_contract(self):
        obj = DC.AlignedEvent(0, 0, "laptop", "wall", T0,
                              1762768800000, 0, 10)
        self._assert_contract(DC.AlignedEvent, obj)


class SourceDisciplineTest(unittest.TestCase):
    """不读现在、禁 round、行数预算、纯标准库。"""

    @classmethod
    def setUpClass(cls):
        with open(DC.__file__, "r", encoding="utf-8") as handle:
            cls.source = handle.read()
        cls.tree = ast.parse(cls.source)

    def test_module_namespace_has_no_time_module(self):
        import inspect
        names = {name for name, _value in inspect.getmembers(DC)}
        self.assertNotIn("time", names)
        self.assertNotIn("time", vars(DC))
        self.assertFalse(hasattr(DC, "time"))
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertNotEqual(alias.name, "time")
            if isinstance(node, ast.ImportFrom):
                self.assertNotEqual(node.module, "time")

    def test_no_now_like_attribute_and_no_round_call(self):
        forbidden = {"now", "utcnow", "today"}
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Attribute):
                self.assertNotIn(node.attr, forbidden)
                if node.attr in ("monotonic", "perf_counter"):
                    self.assertNotIsInstance(node.value, ast.Name)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotEqual(node.func.id, "round")
        self.assertEqual(self.source.count("utcnow"), 0)
        self.assertEqual(self.source.count(".now("), 0)
        self.assertEqual(self.source.count("datetime.now"), 0)
        self.assertEqual(self.source.count("datetime.datetime.now"), 0)

    def test_no_bare_assert_statement_in_module(self):
        for node in ast.walk(self.tree):
            self.assertNotIsInstance(node, ast.Assert)

    def test_file_and_function_line_budget(self):
        self.assertLessEqual(len(self.source.splitlines()), 1200)
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                length = node.end_lineno - node.lineno + 1
                self.assertLessEqual(length, 120,
                                     "%s is %d lines" % (node.name, length))

    def test_imports_are_stdlib_or_project_relative(self):
        allowed = set(sys.stdlib_module_names) | {"xlly_harness", "__future__"}
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name.split(".")[0], allowed)
            if isinstance(node, ast.ImportFrom) and node.level == 0:
                self.assertIn((node.module or "").split(".")[0], allowed)


class EdgeAndDeterminismTest(unittest.TestCase):
    """边界输入与确定性快照。"""

    def test_empty_input_is_empty_not_error(self):
        result = DC.align([], {})
        self.assertTrue(result.empty)
        self.assertTrue(result.fully_determined)
        self.assertEqual(result.stats.total, 0)
        self.assertEqual(result.to_dict()["events"], [])

    def test_unknown_device_and_bad_container_are_explicit(self):
        with self.assertRaises(DC.DeviceClockError) as ctx:
            DC.align([DC.Observation("ghost", "wall", T0)], {})
        self.assertEqual(ctx.exception.msg_key,
                         "core.device_clock.err.unknown_device")
        with self.assertRaises(DC.DeviceClockError) as ctx:
            DC.align([object()], {})
        self.assertEqual(ctx.exception.msg_key,
                         "core.device_clock.err.observations_type")
        with self.assertRaises(DC.DeviceClockError) as ctx:
            DC.align([], [])
        self.assertEqual(ctx.exception.msg_key,
                         "core.device_clock.err.clocks_type")

    def test_non_finite_monotonic_reading_is_rejected(self):
        clocks = _clocks(laptop=(0, 0))
        for bad in (float("nan"), float("inf"), True, "100"):
            with self.assertRaises(DC.DeviceClockError) as ctx:
                DC.align([DC.Observation("laptop", "monotonic", bad)], clocks)
            self.assertEqual(ctx.exception.msg_key,
                             "core.device_clock.err.monotonic_value")

    def test_snapshot_is_deterministic_across_runs(self):
        clocks = _clocks(laptop=(0, 10), cloud=(0, 10))
        observations = [
            DC.Observation("laptop", "wall", "2026-11-10T10:00:03+00:00"),
            DC.Observation("cloud", "wall", "2026-11-10T10:00:01+00:00"),
            DC.Observation("laptop", "wall", "2026-11-10T10:00:02+00:00"),
            DC.Observation("laptop", "monotonic", 7),
        ]
        first = json.dumps(DC.align(observations, clocks).to_dict(),
                           sort_keys=True, ensure_ascii=False)
        second = json.dumps(DC.align(observations, clocks).to_dict(),
                            sort_keys=True, ensure_ascii=False)
        self.assertEqual(first, second)
        self.assertEqual(DC.align(observations, clocks).stats.refused, 1)

    def test_offset_is_reflected_in_merged_instant(self):
        clocks = _clocks(laptop=(1000, 0))
        result = DC.align([DC.Observation("laptop", "wall", T0)], clocks)
        raw = DC.align([DC.Observation("laptop", "wall", T0)],
                       _clocks(laptop=(0, 0)))
        self.assertEqual(result.events[0].instant_ms
                         - raw.events[0].instant_ms, 1000)

    def test_observation_to_dict_keeps_machine_readable_fields(self):
        obs = DC.Observation("laptop", "monotonic", 42)
        self.assertEqual(obs.to_dict(),
                         {"device": "laptop", "clock": "monotonic",
                          "ts": "42"})


if __name__ == "__main__":
    unittest.main()

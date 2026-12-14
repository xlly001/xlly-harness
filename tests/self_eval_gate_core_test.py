# -*- coding: utf-8 -*-
"""``core/self_eval_gate.py`` 判定层（三态 / 硬门槛 / 整数基点）的回归测试。

覆盖用户点名的七条契约：

1. 三态结论：``PASS`` / ``REJECT`` / ``INSUFFICIENT_EVIDENCE``；基线缺项
   时即使候选侧全绿也必须是 ``INSUFFICIENT_EVIDENCE``（绝不等于 ``PASS``）；
2. 硬门槛先判：同一份高分数据，门槛干净 -> ``PASS``，门槛脏 -> ``REJECT``，
   且两次的总分字段完全相同，报告写明「被硬门槛拦下，与总分无关」；
3. 等分默认不合入（docstring 写死并给理由），``allow_equal`` 的
   ``None`` / ``False`` / ``True`` 三态可区分；
4. ``deltas`` 逐项给出 baseline / candidate / delta / direction / regressed，
   总分上升但单项下降时该项被标记 ``down`` 且出现在 ``regressions`` 里；
5. 分数一律整数、不调用 ``round()``（用 AST 扫 ``ast.Call``，不做字符串搜索）；
6. ``baseline_id`` 必填、回显，缺失是配置错误而非「默认空基线」；
7. 10 语种词条齐全、占位符跨语种一致，``translate`` 第一个形参是
   ``language`` 而不是 ``key``；
8. 评估面可选钉住（``expected_items``）：给了就要求两侧逐项相等，不符
   -> ``INSUFFICIENT_EVIDENCE`` + ``evidence_surface_mismatch``；不给则
   行为不变，``surface_pinned`` 只承诺「钉住了、对上了」。

运行（三选一，都在仓库根 ``xlly-harness/`` 执行）：

    python -m unittest tests.self_eval_gate_core_test -v
    python tests\\self_eval_gate_core_test.py -v
    python -O -m unittest tests.self_eval_gate_core_test -v

与 ``tests/self_eval_gate_test.py`` 的分工
------------------------------------------
两者名字相近，但**不是重复**，删任何一份都会丢覆盖：

* ``tests/self_eval_gate_test.py``（R136.59）测 ``scripts/self_eval.py`` 与
  ``evals/gate.py`` 的真实流水线闸门（跑评测、比补丁、看 merge_gate）；
* 本文件测 ``xlly_harness/core/self_eval_gate.py`` 的纯函数判定层（三态结论 /
  硬门槛优先 / 整数基点 / 评估面钉住），不跑真实评测。

本套件是纯函数测试：不写盘、不读环境变量、不起子进程。
"""
import ast
import inspect
import json
import os
import string
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
from _testpath import ROOT  # noqa: E402

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import self_eval_gate as G  # noqa: E402

HIGH_BASE = {"correctness": 8000, "tests": 9000}
HIGH_CANDIDATE = {"correctness": 9600, "tests": 9800}
EQUAL_SCORES = {"correctness": 8500, "tests": 8600}


def clean_gates(**overrides):
    """三条硬门槛都上报且为 0；overrides 用来单独弄脏一条。"""
    gates = {"regression_failures": 0, "crashes": 0, "security_hits": 0}
    gates.update(overrides)
    return gates


def run_gate(baseline, candidate, *, baseline_id="base-2026-11-10",
             hard_gates=None, **kwargs):
    """默认给干净硬门槛；需要测「未上报」时请直接调 ``G.evaluate``。"""
    if hard_gates is None:
        hard_gates = clean_gates()
    return G.evaluate(baseline, candidate, baseline_id=baseline_id,
                      hard_gates=hard_gates, **kwargs)


class ThreeStateTest(unittest.TestCase):
    """契约 1：三态，且证据不足绝不算通过。"""

    def test_pass_when_total_improves(self):
        decision = run_gate(HIGH_BASE, HIGH_CANDIDATE)
        self.assertEqual(decision.outcome, G.PASS)
        self.assertTrue(decision.merged)
        self.assertEqual(decision.reason, G.REASON_IMPROVED)

    def test_reject_when_total_decreases(self):
        decision = run_gate(HIGH_CANDIDATE, HIGH_BASE)
        self.assertEqual(decision.outcome, G.REJECT)
        self.assertFalse(decision.merged)
        self.assertEqual(decision.reason, G.REASON_DECREASED)

    def test_baseline_missing_item_is_insufficient_even_if_candidate_green(self):
        # 候选侧两项都是高分（9500 / 10000），基线只有一项。
        decision = run_gate({"correctness": 9000},
                             {"correctness": 9500, "tests": 10000})
        self.assertEqual(decision.outcome, G.INSUFFICIENT_EVIDENCE)
        self.assertNotEqual(decision.outcome, G.PASS)
        self.assertFalse(decision.merged)
        self.assertEqual(decision.reason, G.REASON_INCOMPLETE)
        self.assertEqual(decision.missing_baseline, ("tests",))
        self.assertEqual(decision.missing_items, ("tests",))
        self.assertIsNone(decision.delta_points)
        self.assertIsNone(decision.total_candidate)

    def test_candidate_missing_item_is_insufficient(self):
        decision = run_gate({"correctness": 8000, "tests": 9000},
                            {"correctness": 9900})
        self.assertEqual(decision.outcome, G.INSUFFICIENT_EVIDENCE)
        self.assertEqual(decision.missing_candidate, ("tests",))

    def test_candidate_absent_is_insufficient(self):
        decision = run_gate(HIGH_BASE, None)
        self.assertEqual(decision.outcome, G.INSUFFICIENT_EVIDENCE)
        self.assertEqual(decision.reason, G.REASON_CANDIDATE_MISSING)
        self.assertFalse(decision.merged)
        self.assertIsNone(decision.total_baseline)

    def test_empty_sides_are_insufficient(self):
        decision = run_gate({}, {})
        self.assertEqual(decision.outcome, G.INSUFFICIENT_EVIDENCE)
        self.assertEqual(decision.reason, G.REASON_EMPTY)
        self.assertFalse(decision.merged)

    def test_outcome_is_always_one_of_three_states(self):
        scenarios = (
            (HIGH_BASE, HIGH_CANDIDATE, clean_gates()),
            (HIGH_CANDIDATE, HIGH_BASE, clean_gates()),
            (EQUAL_SCORES, dict(EQUAL_SCORES), clean_gates()),
            (HIGH_BASE, HIGH_CANDIDATE, clean_gates(crashes=1)),
            ({"a": 1}, {"a": 2, "b": 3}, clean_gates()),
            (HIGH_BASE, None, clean_gates()),
            ({}, {}, clean_gates()),
        )
        for baseline, candidate, gates in scenarios:
            with self.subTest(baseline=baseline, candidate=candidate):
                decision = run_gate(baseline, candidate, hard_gates=gates)
                self.assertIn(decision.outcome, G.OUTCOMES)
                self.assertEqual(decision.merged, decision.outcome == G.PASS)


class HardGatePrecedenceTest(unittest.TestCase):
    """契约 2：硬门槛先判，结论与总分无关，总分字段仍完整保留。"""

    def test_same_scores_pass_when_gates_clean(self):
        decision = run_gate(HIGH_BASE, HIGH_CANDIDATE)
        self.assertEqual(decision.outcome, G.PASS)
        self.assertEqual(decision.hard_gate_failures, ())
        self.assertEqual(decision.unreported_hard_gates, ())

    def test_same_scores_reject_when_gates_dirty(self):
        clean = run_gate(HIGH_BASE, HIGH_CANDIDATE)
        dirty = run_gate(HIGH_BASE, HIGH_CANDIDATE,
                         hard_gates=clean_gates(regression_failures=3))
        self.assertEqual(clean.outcome, G.PASS)
        self.assertEqual(dirty.outcome, G.REJECT)
        self.assertEqual(dirty.reason, G.REASON_HARD_GATE)
        self.assertFalse(dirty.merged)
        # 对照组：总分字段必须完全相同，差异只在硬门槛。
        for name in ("weight_total", "total_baseline", "total_candidate",
                     "total_delta", "baseline_remainder",
                     "candidate_remainder", "delta_points"):
            self.assertEqual(getattr(dirty, name), getattr(clean, name), name)
        self.assertEqual(dirty.deltas, clean.deltas)
        self.assertEqual(dirty.hard_gate_failures,
                         (("regression_failures", 3),))

    def test_each_mandatory_gate_blocks(self):
        for gate in G.MANDATORY_HARD_GATES:
            with self.subTest(gate=gate):
                decision = run_gate(
                    HIGH_BASE, HIGH_CANDIDATE,
                    hard_gates=clean_gates(**{gate: 1}))
                self.assertEqual(decision.outcome, G.REJECT)
                self.assertEqual(decision.reason, G.REASON_HARD_GATE)
                self.assertEqual(
                    [pair[0] for pair in decision.hard_gate_failures], [gate])

    def test_hard_gate_precedes_missing_evidence(self):
        decision = run_gate(
            {"correctness": 9000},
            {"correctness": 9500, "tests": 10000},
            hard_gates=clean_gates(crashes=1))
        self.assertEqual(decision.outcome, G.REJECT)
        self.assertEqual(decision.reason, G.REASON_HARD_GATE)

    def test_unreported_hard_gates_are_insufficient(self):
        decision = run_gate(HIGH_BASE, HIGH_CANDIDATE,
                            hard_gates={"regression_failures": 0})
        self.assertEqual(decision.outcome, G.INSUFFICIENT_EVIDENCE)
        self.assertEqual(decision.reason, G.REASON_HARD_GATE_UNREPORTED)
        self.assertEqual(decision.unreported_hard_gates,
                         ("crashes", "security_hits"))

    def test_omitted_hard_gates_are_insufficient(self):
        decision = G.evaluate(HIGH_BASE, HIGH_CANDIDATE, baseline_id="base-7")
        self.assertEqual(decision.outcome, G.INSUFFICIENT_EVIDENCE)
        self.assertEqual(decision.reason, G.REASON_HARD_GATE_UNREPORTED)
        self.assertEqual(decision.unreported_hard_gates,
                         G.MANDATORY_HARD_GATES)

    def test_extra_gate_also_blocks(self):
        decision = run_gate(HIGH_BASE, HIGH_CANDIDATE,
                            hard_gates=clean_gates(lint_errors=2))
        self.assertEqual(decision.outcome, G.REJECT)
        self.assertEqual(decision.hard_gate_failures, (("lint_errors", 2),))

    def test_hard_gate_message_states_independence_from_total(self):
        decision = run_gate(HIGH_BASE, HIGH_CANDIDATE,
                            hard_gates=clean_gates(security_hits=1))
        text = G.translate("zh", decision.message_id,
                           **decision.message_params)
        self.assertIn("被硬门槛拦下，与总分无关", text)
        self.assertIn("security_hits=1", text)


class AllowEqualPolicyTest(unittest.TestCase):
    """契约 3：等分默认不合入；None / False / True 三态分开。"""

    def test_default_rejects_equal_scores(self):
        decision = run_gate(EQUAL_SCORES, dict(EQUAL_SCORES))
        self.assertEqual(decision.outcome, G.REJECT)
        self.assertEqual(decision.reason, G.REASON_EQUAL_REJECTED)
        self.assertFalse(decision.allow_equal)
        self.assertEqual(decision.allow_equal_source, G.ALLOW_EQUAL_DEFAULT)

    def test_explicit_false_rejects_equal_scores(self):
        decision = run_gate(EQUAL_SCORES, dict(EQUAL_SCORES),
                            allow_equal=False)
        self.assertEqual(decision.outcome, G.REJECT)
        self.assertEqual(decision.allow_equal_source, G.ALLOW_EQUAL_FALSE)
        self.assertFalse(decision.allow_equal)

    def test_explicit_true_allows_equal_scores(self):
        decision = run_gate(EQUAL_SCORES, dict(EQUAL_SCORES),
                            allow_equal=True)
        self.assertEqual(decision.outcome, G.PASS)
        self.assertEqual(decision.reason, G.REASON_EQUAL_ALLOWED)
        self.assertTrue(decision.merged)
        self.assertEqual(decision.allow_equal_source, G.ALLOW_EQUAL_TRUE)

    def test_three_states_are_distinguishable(self):
        default = run_gate(EQUAL_SCORES, dict(EQUAL_SCORES))
        forced = run_gate(EQUAL_SCORES, dict(EQUAL_SCORES),
                          allow_equal=False)
        allowed = run_gate(EQUAL_SCORES, dict(EQUAL_SCORES),
                           allow_equal=True)
        sources = {default.allow_equal_source, forced.allow_equal_source,
                   allowed.allow_equal_source}
        self.assertEqual(len(sources), 3)
        self.assertEqual(default.outcome, forced.outcome)
        self.assertNotEqual(default.outcome, allowed.outcome)

    def test_non_bool_allow_equal_is_config_error(self):
        for bad in (1, 0, "yes", [], 1.0):
            with self.subTest(value=bad):
                with self.assertRaises(G.GateConfigError) as ctx:
                    run_gate(EQUAL_SCORES, dict(EQUAL_SCORES),
                             allow_equal=bad)
                self.assertEqual(ctx.exception.code, "invalid_allow_equal")

    def test_default_policy_is_written_in_docstring(self):
        doc = G.__doc__ or ""
        self.assertIn("默认不合入", doc)
        self.assertIn("等分不代表有收益", doc)
        self.assertIn("allow_equal", G.evaluate.__doc__ or "")


class DeltaDetailTest(unittest.TestCase):
    """契约 4：必须给明细；总分上升时单项下降也要看得见。"""

    def test_total_up_but_item_down_is_flagged(self):
        baseline = {"correctness": 7000, "tests": 8000}
        candidate = {"correctness": 9000, "tests": 7000}
        decision = run_gate(baseline, candidate)
        self.assertEqual(decision.outcome, G.PASS)
        by_item = {item.item: item for item in decision.deltas}
        self.assertEqual(by_item["correctness"].direction, G.DIRECTION_UP)
        self.assertFalse(by_item["correctness"].regressed)
        self.assertEqual(by_item["tests"].direction, G.DIRECTION_DOWN)
        self.assertTrue(by_item["tests"].regressed)
        self.assertEqual(by_item["tests"].delta, -1000)
        self.assertEqual(decision.regressions, ("tests",))
        text = G.translate("zh", decision.message_id,
                           **decision.message_params)
        self.assertIn("tests", text)
        payload = decision.as_dict()
        regressed = [row["item"] for row in payload["deltas"]
                     if row["regressed"]]
        self.assertEqual(regressed, ["tests"])

    def test_direction_covers_up_down_and_same(self):
        baseline = {"a": 1000, "b": 1000, "c": 1000}
        candidate = {"a": 2000, "b": 500, "c": 1000}
        decision = run_gate(baseline, candidate)
        by_item = {item.item: item for item in decision.deltas}
        self.assertEqual(by_item["a"].direction, G.DIRECTION_UP)
        self.assertEqual(by_item["b"].direction, G.DIRECTION_DOWN)
        self.assertEqual(by_item["c"].direction, G.DIRECTION_SAME)
        self.assertEqual(decision.regressions, ("b",))

    def test_deltas_are_sorted_and_deterministic(self):
        decision = run_gate({"z": 100, "a": 200}, {"z": 200, "a": 300})
        self.assertEqual([item.item for item in decision.deltas], ["a", "z"])
        second = run_gate({"z": 100, "a": 200}, {"z": 200, "a": 300})
        self.assertEqual(decision.as_dict(), second.as_dict())

    def test_delta_fields_are_integers(self):
        decision = run_gate({"a": 100, "b": 200}, {"a": 300, "b": 150})
        for item in decision.deltas:
            for value in (item.baseline, item.candidate, item.delta):
                self.assertIsInstance(value, int)
                self.assertNotIsInstance(value, bool)


class IntegerScoreTest(unittest.TestCase):
    """契约 5：整数基点、divmod 拆比例、源码里不许出现 round() 调用。"""

    def test_no_round_call_in_module_ast(self):
        with open(G.__file__, "r", encoding="utf-8") as handle:
            tree = ast.parse(handle.read(), filename=G.__file__)
        calls = [node for node in ast.walk(tree)
                 if isinstance(node, ast.Call)]
        self.assertGreater(len(calls), 0)
        called = []
        for node in calls:
            func = node.func
            if isinstance(func, ast.Name):
                called.append(func.id)
            elif isinstance(func, ast.Attribute):
                called.append(func.attr)
        self.assertNotIn("round", called)

    def test_non_integer_scores_are_config_errors(self):
        cases = (
            {"a": 88.0},
            {"a": "88"},
            {"a": True},
            {"a": -1},
            {"a": 10001},
        )
        for baseline in cases:
            with self.subTest(baseline=baseline):
                with self.assertRaises(G.GateConfigError):
                    run_gate(baseline, {"a": 9000})

    def test_weight_bool_and_float_are_rejected(self):
        cases = (
            {"a": 1, "b": True},
            {"a": 1.5, "b": 1},
        )
        for weights in cases:
            with self.subTest(weights=weights):
                with self.assertRaises(G.GateConfigError):
                    run_gate({"a": 1, "b": 1}, {"a": 2, "b": 2},
                             weights=weights)

    def test_weight_keys_must_match_items(self):
        cases = (
            {"a": 1},
            {"a": 1, "b": 1, "c": 1},
            {"a": 0, "b": 0},
            {"a": 1, "b": -1},
        )
        for weights in cases:
            with self.subTest(weights=weights):
                with self.assertRaises(G.GateConfigError) as ctx:
                    run_gate({"a": 1, "b": 1}, {"a": 2, "b": 2},
                             weights=weights)
                self.assertEqual(ctx.exception.code, "invalid_weights")

    def test_divmod_split_keeps_remainders(self):
        decision = run_gate({"a": 1, "b": 0}, {"a": 2, "b": 0},
                            weights={"a": 1, "b": 2})
        self.assertEqual(decision.weight_total, 3)
        self.assertEqual(divmod(1, 3), (0, 1))
        self.assertEqual(decision.total_baseline, 0)
        self.assertEqual(decision.baseline_remainder, 1)
        self.assertEqual(decision.total_candidate, 0)
        self.assertEqual(decision.candidate_remainder, 2)
        self.assertEqual(decision.total_delta, 0)
        self.assertEqual(decision.delta_points, 1)

    def test_exact_points_decide_below_display_resolution(self):
        # 显示总分都是 0，但精确加权和从 1 涨到 2：应判 PASS。
        decision = run_gate({"a": 1, "b": 0}, {"a": 2, "b": 0},
                            weights={"a": 1, "b": 2})
        self.assertEqual(decision.total_delta, 0)
        self.assertEqual(decision.delta_points, 1)
        self.assertEqual(decision.outcome, G.PASS)

    def test_reported_scores_are_plain_integers(self):
        decision = run_gate(HIGH_BASE, HIGH_CANDIDATE)
        for name in ("weight_total", "total_baseline", "total_candidate",
                     "total_delta", "baseline_remainder",
                     "candidate_remainder", "delta_points"):
            value = getattr(decision, name)
            self.assertIsInstance(value, int, name)
            self.assertNotIsInstance(value, bool, name)


class BaselineIdTest(unittest.TestCase):
    """契约 6：baseline_id 必填、回显；缺失是配置错误。"""

    def test_missing_baseline_id_is_config_error(self):
        for bad in (None, "", "   ", 123, b"base"):
            with self.subTest(value=bad):
                with self.assertRaises(G.GateConfigError) as ctx:
                    G.evaluate({"a": 1}, {"a": 2}, baseline_id=bad,
                               hard_gates=clean_gates())
                self.assertEqual(ctx.exception.code, "baseline_id_missing")

    def test_baseline_id_is_echoed(self):
        decision = run_gate({"a": 1}, {"a": 2}, baseline_id="  base-7  ")
        self.assertEqual(decision.baseline_id, "base-7")
        self.assertEqual(decision.as_dict()["baseline_id"], "base-7")

    def test_none_baseline_is_config_error_not_empty_baseline(self):
        with self.assertRaises(G.GateConfigError) as ctx:
            G.evaluate(None, {"a": 1}, baseline_id="base-7",
                       hard_gates=clean_gates())
        self.assertEqual(ctx.exception.code, "baseline_missing")

    def test_baseline_id_is_keyword_only(self):
        with self.assertRaises(TypeError):
            G.evaluate({"a": 1}, {"a": 2})


class I18NTest(unittest.TestCase):
    """契约 7：10 语种、占位符一致、辅助函数首参不是 key。"""

    EXPECTED = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")

    @staticmethod
    def _placeholders(template):
        fields = set()
        for _literal, name, _spec, _conversion in string.Formatter().parse(
                template):
            if name is not None:
                fields.add(name)
        return fields

    def test_exactly_ten_languages(self):
        self.assertEqual(G.SUPPORTED_LANGUAGES, self.EXPECTED)
        self.assertEqual(set(G.I18N), set(self.EXPECTED))

    def test_every_language_covers_every_message(self):
        for language in self.EXPECTED:
            with self.subTest(language=language):
                self.assertEqual(set(G.I18N[language]), set(G.MESSAGE_IDS))

    def test_placeholders_match_across_languages(self):
        for message_id in G.MESSAGE_IDS:
            expected = self._placeholders(G.I18N["zh"][message_id])
            for language in self.EXPECTED[1:]:
                with self.subTest(message_id=message_id, language=language):
                    self.assertEqual(
                        self._placeholders(G.I18N[language][message_id]),
                        expected)

    def test_every_message_renders_in_every_language(self):
        for language in self.EXPECTED:
            for message_id in G.MESSAGE_IDS:
                with self.subTest(language=language, message_id=message_id):
                    fields = self._placeholders(G.I18N[language][message_id])
                    text = G.translate(
                        language, message_id,
                        **{name: "X" for name in fields})
                    self.assertIsInstance(text, str)
                    self.assertNotIn("{", text)

    def test_translate_first_parameter_is_language(self):
        params = list(inspect.signature(G.translate).parameters)
        self.assertEqual(params[0], "language")
        self.assertNotEqual(params[0], "key")

    def test_zh_hard_gate_message(self):
        text = G.translate(
            "zh", G.MSG_HARD_GATE,
            gates="crashes=1", baseline="8000", candidate="9000")
        self.assertIn("被硬门槛拦下，与总分无关", text)

    def test_unknown_language_falls_back_to_en(self):
        fields = self._placeholders(G.I18N["en"][G.MSG_IMPROVED])
        params = {name: "X" for name in fields}
        self.assertEqual(
            G.translate("xx-unknown", G.MSG_IMPROVED, **params),
            G.translate("en", G.MSG_IMPROVED, **params))

    def test_unknown_message_id_raises(self):
        with self.assertRaises(G.GateConfigError) as ctx:
            G.translate("zh", "self_eval_gate.msg.not_exists")
        self.assertEqual(ctx.exception.code, "unknown_message_id")


class ExpectedSurfaceTest(unittest.TestCase):
    """评估面（``expected_items``）：钉住时两侧逐项相等，不钉时行为不变。

    边界也要断言：``surface_pinned`` 只承诺「钉住了、对上了」，不承诺
    「这份评估面本身是对的」。三个差集字段互不重叠：``missing`` 只装
    两侧都没有的项，只有一侧有的进 ``asymmetric``。
    """

    def test_without_expected_items_behaviour_is_unchanged(self):
        # 只给一项也照旧比较（这是本模块的既有语义，不该被新参数改动）。
        decision = run_gate({"correctness": 8000}, {"correctness": 9600})
        self.assertEqual(decision.outcome, G.PASS)
        self.assertFalse(decision.surface_pinned)
        self.assertEqual(decision.missing, ())
        self.assertEqual(decision.asymmetric, ())
        self.assertEqual(decision.extra, ())
        self.assertEqual(decision.total_baseline, 8000)
        self.assertEqual(decision.total_candidate, 9600)

    def test_expected_items_missing_on_both_sides(self):
        decision = run_gate(
            {"correctness": 8000}, {"correctness": 9600},
            expected_items=("correctness", "regression"))
        self.assertEqual(decision.outcome, G.INSUFFICIENT_EVIDENCE)
        self.assertEqual(decision.reason, G.REASON_SURFACE_MISMATCH)
        self.assertEqual(decision.missing, ("regression",))
        self.assertEqual(decision.asymmetric, ())
        self.assertEqual(decision.extra, ())
        self.assertFalse(decision.merged)
        self.assertFalse(decision.surface_pinned)
        # 评估面不符时不评分：给日志一个对照不成立的总分只会被误读。
        self.assertIsNone(decision.total_baseline)
        self.assertIsNone(decision.delta_points)

    def test_expected_items_extra_on_one_side(self):
        decision = run_gate(
            {"correctness": 8000},
            {"correctness": 9600, "performance": 9000},
            expected_items=("correctness",))
        self.assertEqual(decision.outcome, G.INSUFFICIENT_EVIDENCE)
        self.assertEqual(decision.reason, G.REASON_SURFACE_MISMATCH)
        self.assertEqual(decision.missing, ())
        self.assertEqual(decision.asymmetric, ())
        self.assertEqual(decision.extra, ("performance",))
        self.assertFalse(decision.surface_pinned)

    def test_expected_items_missing_on_one_side_only(self):
        decision = run_gate(
            {"correctness": 8000},
            {"correctness": 9600, "regression": 9000},
            expected_items=("correctness", "regression"))
        self.assertEqual(decision.reason, G.REASON_SURFACE_MISMATCH)
        # 只有基线缺 regression：它不是「两侧都没有」，不能进 missing。
        self.assertEqual(decision.missing, ())
        self.assertEqual(decision.asymmetric, ("regression",))

    def test_two_sided_gaps_are_not_conflated_into_missing(self):
        # 期望 a/b/c，基线缺 c、候选缺 b：两侧各缺一个，且缺的不是同一个。
        # 若把两者都塞进 missing，字段名会让读者以为两侧都没有 b 和 c。
        decision = run_gate({"a": 8000, "b": 9000},
                            {"a": 9600, "c": 9100},
                            expected_items=("a", "b", "c"))
        self.assertEqual(decision.outcome, G.INSUFFICIENT_EVIDENCE)
        self.assertEqual(decision.reason, G.REASON_SURFACE_MISMATCH)
        self.assertEqual(decision.missing, ())
        self.assertEqual(decision.asymmetric, ("b", "c"))
        self.assertEqual(decision.extra, ())
        self.assertFalse(decision.surface_pinned)

    def test_surface_pinned_when_both_sides_match(self):
        decision = run_gate(
            {"correctness": 8000, "regression": 7000},
            {"correctness": 9600, "regression": 9800},
            expected_items=("correctness", "regression"),
            weights={"correctness": 1, "regression": 1})
        self.assertEqual(decision.outcome, G.PASS)
        self.assertTrue(decision.surface_pinned)
        self.assertEqual(decision.missing, ())
        self.assertEqual(decision.asymmetric, ())
        self.assertEqual(decision.extra, ())
        self.assertEqual(decision.weight_total, 2)

    def test_surface_pinned_does_not_claim_the_surface_is_correct(self):
        # 故意钉一个漏项的面：只剩 correctness，regression 被完全排除。
        # pinned 仍为 True —— 它只承诺「钉住了、对上了」，不承诺「评对了」。
        decision = run_gate(
            {"correctness": 8000}, {"correctness": 9600},
            expected_items=("correctness",))
        self.assertTrue(decision.surface_pinned)
        self.assertEqual(decision.outcome, G.PASS)
        self.assertEqual(decision.missing, ())
        self.assertEqual(decision.asymmetric, ())
        self.assertEqual(decision.extra, ())

    def test_expected_items_key_order_does_not_matter(self):
        first = run_gate(
            HIGH_BASE, HIGH_CANDIDATE,
            expected_items=("correctness", "tests"))
        second = run_gate(
            HIGH_BASE, HIGH_CANDIDATE,
            expected_items=("tests", "correctness"))
        self.assertTrue(first.surface_pinned)
        self.assertEqual(first.as_dict(), second.as_dict())

    def test_expected_items_without_candidate_reports_candidate_missing(self):
        # 候选侧整段没跑时，「没读数」比「面不符」更根本，先报前者。
        decision = run_gate(HIGH_BASE, None,
                            expected_items=("correctness", "tests"))
        self.assertEqual(decision.reason, G.REASON_CANDIDATE_MISSING)
        self.assertFalse(decision.surface_pinned)

    def test_weights_must_match_expected_items_exactly(self):
        with self.assertRaises(G.GateConfigError) as ctx:
            run_gate(HIGH_BASE, HIGH_CANDIDATE,
                     expected_items=("correctness", "tests"),
                     weights={"correctness": 1})
        self.assertEqual(ctx.exception.code, "weights_surface_mismatch")

    def test_expected_items_rejects_string_and_duplicates(self):
        with self.assertRaises(G.GateConfigError) as ctx:
            run_gate(HIGH_BASE, HIGH_CANDIDATE, expected_items="correctness")
        self.assertEqual(ctx.exception.code, "invalid_expected_items")
        with self.assertRaises(G.GateConfigError) as dup:
            run_gate(HIGH_BASE, HIGH_CANDIDATE,
                     expected_items=("tests", "tests"))
        self.assertEqual(dup.exception.code, "invalid_expected_items")

    def test_surface_fields_are_json_safe(self):
        decision = run_gate(
            {"correctness": 8000}, {"correctness": 9600},
            expected_items=("correctness", "regression"))
        payload = decision.as_dict()
        self.assertEqual(payload["missing"], ["regression"])
        self.assertEqual(payload["asymmetric"], [])
        self.assertEqual(payload["extra"], [])
        self.assertFalse(payload["surface_pinned"])
        json.dumps(payload, ensure_ascii=False, sort_keys=True)


class DecisionSurfaceTest(unittest.TestCase):
    """报告本身：JSON 安全、可复现、三态与 merged 一致。"""

    def test_as_dict_is_json_safe(self):
        decision = run_gate({"a": 7000, "b": 8000},
                            {"a": 9000, "b": 7000})
        payload = decision.as_dict()
        rendered = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        self.assertIsInstance(rendered, str)
        self.assertEqual(payload["outcome"], decision.outcome)
        self.assertEqual(payload["regressions"], ["b"])

    def test_same_input_gives_same_report(self):
        first = run_gate(HIGH_BASE, HIGH_CANDIDATE).as_dict()
        second = run_gate(HIGH_BASE, HIGH_CANDIDATE).as_dict()
        self.assertEqual(first, second)

    def test_insufficient_is_never_merged(self):
        decisions = (
            run_gate(HIGH_BASE, None),
            run_gate({"a": 1}, {"a": 2, "b": 3}),
            run_gate({}, {}),
            run_gate(HIGH_BASE, HIGH_CANDIDATE,
                     hard_gates={"crashes": 0}),
        )
        for decision in decisions:
            with self.subTest(outcome=decision.outcome,
                              reason=decision.reason):
                self.assertFalse(decision.merged)
                self.assertEqual(decision.outcome,
                                 G.INSUFFICIENT_EVIDENCE)

    def test_scorer_surface_shared_but_scales_not(self):
        # 评分器的函数/类必须能从判定层取到（测试与旧调用点按此路径引用）。
        for name in ("score", "compare", "should_merge", "MergeDecision",
                     "DimensionDelta", "GateInputError"):
            with self.subTest(name=name):
                self.assertTrue(hasattr(G, name))
        # 此处刻意**不**再导出评分器的 SCORE_MIN / SCORE_MAX：两层同名不同
        # 标尺（判定层整数万分位，评分器浮点 0..100）。判定层自己的同名常量
        # 必须原样保留 —— 一旦被评分器的 0.0 / 100.0 覆盖，等于悄悄换了标尺。
        self.assertEqual(G.SCORE_MIN, 0)
        self.assertEqual(G.SCORE_MAX, 10000)
        self.assertIsInstance(G.SCORE_MAX, int)
        self.assertNotEqual(G.SCORE_MAX, 100)


if __name__ == "__main__":
    unittest.main(verbosity=2)

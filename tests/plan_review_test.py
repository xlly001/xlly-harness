# -*- coding: utf-8 -*-
"""``core/plan_review.py`` 的单测（2026-11-10）。

运行（在 ``xlly-harness`` 下）::

    python -m unittest tests.plan_review_test -v
    python -O -m unittest tests.plan_review_test -v

钉住契约里的七件事：
  1. **四态结论**与固定优先级 ``BLOCKED > NEEDS_INPUT > RISKY > READY``，
     含「环 + 缺料同时存在 ⇒ BLOCKED」的组合断言；
  2. **逐项 findings**：``step_id`` 必属真实步骤或 ``0``（计划级），
     不允许「整体评分」式的无定位结论；
  3. **不可逆**：``True`` 必出 ``irreversible_step`` 且不低于 ``RISKY``；
     ``None`` 与 ``False`` 分开，``None`` 出 ``undeclared_reversibility``；
  4. **缺料**：``provided=None``（未声明）与 ``provided=frozenset()``（明确为空）
     分开，后者不产 ``provided_unknown``；
  5. **环**：给出首尾相接的 step_id 序列，起点取环中最小 id；自环单独报；
  6. **预算**：整数分求和，超预算给「超出多少分」实测值；负成本报
     ``invalid_cost``，缺失报 ``unknown_cost`` 且 ``cost_complete=False``；
  7. **i18n**：10 语种词条齐全、占位符跨语种一致，``_tr`` 首参不叫 ``key``。

另做静态断言：无 ``round()``、无平台分支、单函数 ≤120 行、文件 ≤1200 行、
不同 ``PYTHONHASHSEED`` 下输出逐字节一致。
"""
import ast
import inspect
import itertools
import json
import os
import shutil
import string
import subprocess
import sys
import tempfile
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from xlly_harness.core import plan_review as P  # noqa: E402

_MODULE_PATH = os.path.join(_ROOT, "xlly_harness", "core", "plan_review.py")
_LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")
_SAVED_DATA = []


def setUpModule():
    """隔离数据根：模块本身不落盘，但 ``i18n`` 会读配置，按全仓约定隔离。"""
    _SAVED_DATA.append(os.environ.get("XLLY_DATA"))
    os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-planreview-")


def tearDownModule():
    tmp = os.environ.get("XLLY_DATA", "")
    old = _SAVED_DATA.pop() if _SAVED_DATA else None
    if old is None:
        os.environ.pop("XLLY_DATA", None)
    else:
        os.environ["XLLY_DATA"] = old
    if tmp:
        shutil.rmtree(tmp, ignore_errors=True)


def codes_of(result):
    """findings 的 code 列表（保持结果顺序）。"""
    return [item["code"] for item in result["findings"]]


def pick(result, code):
    """按 code 过滤 findings。"""
    return [item for item in result["findings"] if item["code"] == code]


def clean_step(**over):
    """一个「已声明可逆、成本已知」的干净步骤，便于只测单个变量。"""
    step = {"requires": frozenset(), "produces": frozenset(),
            "irreversible": False, "est_cost": 0}
    step.update(over)
    return step


class TestVerdictAndInputs(unittest.TestCase):
    """四态基线、缺料判定、``provided`` 两种空。"""

    def test_ready_plan_has_no_findings(self):
        plan = {
            "steps": [
                {"produces": {"a"}, "est_cost": 100, "irreversible": False},
                {"requires": {"a"}, "produces": {"b"}, "est_cost": 200,
                 "irreversible": False},
            ],
            "provided": frozenset(),
            "budget": 1000,
        }
        result = P.review_plan(plan)
        self.assertEqual(result["verdict"], P.READY)
        self.assertEqual(result["findings"], [])
        self.assertEqual(result["finding_count"], 0)
        self.assertEqual(result["codes"], [])
        self.assertEqual(result["step_count"], 2)
        self.assertEqual(result["total_cost"], 300)
        self.assertEqual(result["budget"], 1000)
        self.assertEqual(result["over_by"], 0)
        self.assertTrue(result["cost_complete"])
        self.assertEqual(result["message_key"], "plan.review.verdict.ready")
        self.assertTrue(result["message"])
        self.assertNotEqual(result["message"], result["message_key"])

    def test_empty_plan_is_ready(self):
        result = P.review_plan([], provided=frozenset())
        self.assertEqual(result["verdict"], P.READY)
        self.assertEqual(result["step_count"], 0)
        self.assertEqual(result["findings"], [])

    def test_missing_input_needs_input(self):
        plan = {"steps": [clean_step(requires={"seed.sql"})],
                "provided": frozenset()}
        result = P.review_plan(plan)
        self.assertEqual(result["verdict"], P.NEEDS_INPUT)
        self.assertEqual(codes_of(result), ["missing_input"])
        finding = result["findings"][0]
        self.assertEqual(finding["step_id"], 1)
        self.assertEqual(finding["severity"], P.SEVERITY_WARNING)
        self.assertIn("seed.sql", finding["detail"])
        self.assertEqual(finding["message_key"],
                         "plan.review.finding.missing_input")

    def test_missing_input_satisfied_by_provided(self):
        plan = {"steps": [clean_step(requires={"seed.sql"})],
                "provided": frozenset({"seed.sql"})}
        result = P.review_plan(plan)
        self.assertEqual(result["verdict"], P.READY)
        self.assertEqual(codes_of(result), [])

    def test_missing_input_satisfied_by_kw_override(self):
        plan = {"steps": [clean_step(requires={"seed.sql"})]}
        result = P.review_plan(plan, provided=frozenset({"seed.sql"}))
        self.assertEqual(result["verdict"], P.READY)
        self.assertNotIn("provided_unknown", codes_of(result))

    def test_provided_none_and_empty_frozenset_are_distinct(self):
        plan = {"steps": [clean_step(requires={"seed.sql"})]}
        undeclared = P.review_plan(plan)
        explicit = P.review_plan(dict(plan, provided=frozenset()))
        self.assertIn("provided_unknown", codes_of(undeclared))
        self.assertNotIn("provided_unknown", codes_of(explicit))
        self.assertIn("missing_input", codes_of(undeclared))
        self.assertIn("missing_input", codes_of(explicit))
        unknown = pick(undeclared, "provided_unknown")[0]
        self.assertEqual(unknown["step_id"], 0)
        self.assertEqual(unknown["severity"], P.SEVERITY_WARNING)

    def test_provided_empty_list_counts_as_declared(self):
        plan = {"steps": [clean_step()]}
        result = P.review_plan(dict(plan, provided=[]))
        self.assertEqual(result["verdict"], P.READY)
        self.assertNotIn("provided_unknown", codes_of(result))

    def test_step_ids_follow_position_when_omitted(self):
        result = P.review_plan(
            {"steps": [clean_step(), clean_step(requires={"x"}),
                       clean_step(requires={"y"})],
             "provided": frozenset()})
        ids = sorted(item["step_id"] for item in result["findings"])
        self.assertEqual(ids, [2, 3])


class TestReversibility(unittest.TestCase):
    """``True`` / ``False`` / ``None`` 三态必须互不混淆。"""

    def test_irreversible_true_is_at_least_risky(self):
        result = P.review_plan([clean_step(irreversible=True)],
                               provided=frozenset())
        self.assertEqual(result["verdict"], P.RISKY)
        self.assertEqual(codes_of(result), ["irreversible_step"])
        finding = result["findings"][0]
        self.assertEqual(finding["step_id"], 1)
        self.assertEqual(finding["severity"], P.SEVERITY_WARNING)

    def test_none_reports_undeclared_and_false_is_silent(self):
        undeclared = P.review_plan([clean_step(irreversible=None)],
                                   provided=frozenset())
        declared = P.review_plan([clean_step(irreversible=False)],
                                 provided=frozenset())
        self.assertEqual(codes_of(undeclared), ["undeclared_reversibility"])
        self.assertEqual(codes_of(declared), [])
        self.assertNotIn("irreversible_step", codes_of(undeclared))
        # 契约只要求「未声明必须报出」，不要求它升级结论；这里钉住这一点。
        self.assertEqual(undeclared["verdict"], P.READY)

    def test_missing_field_equals_none_not_false(self):
        result = P.review_plan([{"est_cost": 0}], provided=frozenset())
        self.assertEqual(codes_of(result), ["undeclared_reversibility"])

    def test_irreversible_step_id_points_to_the_step(self):
        steps = [clean_step(), clean_step(irreversible=True)]
        result = P.review_plan(steps, provided=frozenset())
        found = pick(result, "irreversible_step")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["step_id"], 2)


class TestBudget(unittest.TestCase):
    """整数分求和；超预算给实测差额；成本不可信必须显式暴露。"""

    def test_over_budget_reports_exact_delta(self):
        plan = {
            "steps": [
                clean_step(produces={"a"}, est_cost=400),
                clean_step(requires={"a"}, est_cost=700),
            ],
            "provided": frozenset(),
            "budget": 1000,
        }
        result = P.review_plan(plan)
        self.assertEqual(result["verdict"], P.RISKY)
        self.assertEqual(result["total_cost"], 1100)
        self.assertEqual(result["over_by"], 100)
        found = pick(result, "over_budget")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["step_id"], 0)
        for token in ("100", "1100", "1000"):
            self.assertIn(token, found[0]["detail"])

    def test_no_budget_means_no_over_budget_finding(self):
        result = P.review_plan([clean_step(est_cost=999)], provided=frozenset())
        self.assertEqual(result["verdict"], P.READY)
        self.assertNotIn("over_budget", codes_of(result))
        self.assertEqual(result["total_cost"], 999)
        self.assertEqual(result["budget"], None)
        self.assertEqual(result["over_by"], 0)

    def test_negative_cost_is_invalid_and_excluded(self):
        steps = [clean_step(est_cost=100), clean_step(est_cost=-5)]
        result = P.review_plan(steps, provided=frozenset())
        self.assertEqual(result["verdict"], P.RISKY)
        self.assertEqual(result["total_cost"], 100)
        self.assertTrue(result["cost_complete"])
        found = pick(result, "invalid_cost")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["step_id"], 2)
        self.assertIn("-5", found[0]["detail"])

    def test_unknown_cost_makes_total_incomplete(self):
        steps = [clean_step(est_cost=100), {"irreversible": False}]
        result = P.review_plan(steps, provided=frozenset())
        self.assertEqual(result["verdict"], P.RISKY)
        self.assertEqual(result["total_cost"], 100)
        self.assertFalse(result["cost_complete"])
        found = pick(result, "unknown_cost")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["step_id"], 2)

    def test_all_costs_declared_means_complete(self):
        result = P.review_plan([clean_step(est_cost=0)], provided=frozenset())
        self.assertTrue(result["cost_complete"])
        self.assertNotIn("unknown_cost", codes_of(result))

    def test_budget_verdict_within(self):
        result = P.review_plan([clean_step(est_cost=100)],
                               provided=frozenset(), budget=100)
        self.assertEqual(result["budget_verdict"], P.BUDGET_WITHIN)
        self.assertEqual(result["over_by"], 0)

    def test_budget_verdict_over(self):
        result = P.review_plan([clean_step(est_cost=101)],
                               provided=frozenset(), budget=100)
        self.assertEqual(result["budget_verdict"], P.BUDGET_OVER)
        self.assertEqual(result["over_by"], 1)

    def test_budget_verdict_unlimited(self):
        result = P.review_plan([clean_step(est_cost=10 ** 9)],
                               provided=frozenset())
        self.assertEqual(result["budget_verdict"], P.BUDGET_UNLIMITED)
        self.assertEqual(result["over_by"], 0)
        self.assertNotIn("over_budget", codes_of(result))

    def test_budget_verdict_indeterminate_when_cost_unknown(self):
        steps = [clean_step(est_cost=100), {"irreversible": False}]
        result = P.review_plan(steps, provided=frozenset(), budget=1000)
        self.assertFalse(result["cost_complete"])
        self.assertEqual(result["budget_verdict"],
                         P.BUDGET_INDETERMINATE)
        self.assertIsNone(result["over_by"])
        self.assertNotIn("over_budget", codes_of(result))

    def test_known_subtotal_over_budget_is_still_over(self):
        steps = [clean_step(est_cost=2000), {"irreversible": False}]
        result = P.review_plan(steps, provided=frozenset(), budget=1000)
        self.assertEqual(result["budget_verdict"], P.BUDGET_OVER)
        self.assertEqual(result["over_by"], 1000)
        self.assertIn("over_budget", codes_of(result))
        self.assertFalse(result["cost_complete"])

    def test_budget_verdict_and_over_by_are_consistent(self):
        """三段读数：``within`` / ``over`` / ``indeterminate`` 的字段组合自洽。"""
        cases = [
            ("within", [clean_step(est_cost=100)], 100,
             P.BUDGET_WITHIN, 0),
            ("over", [clean_step(est_cost=150)], 100,
             P.BUDGET_OVER, 50),
            ("indeterminate",
             [clean_step(est_cost=100), {"irreversible": False}], 1000,
             P.BUDGET_INDETERMINATE, None),
        ]
        for name, steps, budget, want_verdict, want_over in cases:
            with self.subTest(case=name):
                result = P.review_plan(steps, provided=frozenset(),
                                       budget=budget)
                self.assertEqual(result["budget_verdict"], want_verdict)
                self.assertEqual(result["over_by"], want_over)
                if want_verdict == P.BUDGET_OVER:
                    self.assertIsInstance(result["over_by"], int)
                    self.assertGreater(result["over_by"], 0)
                    self.assertIn("over_budget", codes_of(result))
                else:
                    self.assertNotIn("over_budget", codes_of(result))

    def test_over_by_is_nonempty_only_when_verdict_is_over(self):
        """``budget_verdict == 'over'`` ⟺ ``over_by`` 非空；indeterminate 必为 None。"""
        samples = [
            P.review_plan([clean_step(est_cost=100)], provided=frozenset(),
                          budget=100),
            P.review_plan([clean_step(est_cost=150)], provided=frozenset(),
                          budget=100),
            P.review_plan([clean_step(est_cost=100), {"irreversible": False}],
                          provided=frozenset(), budget=1000),
            P.review_plan([clean_step(est_cost=10)], provided=frozenset()),
        ]
        for result in samples:
            with self.subTest(budget_verdict=result["budget_verdict"]):
                self.assertIn(result["budget_verdict"], P.BUDGET_VERDICTS)
                if result["budget_verdict"] == P.BUDGET_OVER:
                    self.assertIsInstance(result["over_by"], int)
                    self.assertGreater(result["over_by"], 0)
                elif result["budget_verdict"] == P.BUDGET_INDETERMINATE:
                    self.assertIsNone(result["over_by"])
                    self.assertNotEqual(result["over_by"], 0)
                else:
                    self.assertEqual(result["over_by"], 0)


class TestCycles(unittest.TestCase):
    """环检测：具体序列、最小 id 起点、自环单列、规模上限。"""

    def test_cycle_plus_missing_input_is_blocked(self):
        plan = {
            "steps": [
                clean_step(id=1, produces={"a"}, requires={"b"}),
                clean_step(id=2, produces={"b"}, requires={"a"}),
                clean_step(id=3, requires={"nowhere"}),
            ],
            "provided": frozenset(),
        }
        result = P.review_plan(plan)
        self.assertEqual(result["verdict"], P.BLOCKED)
        self.assertIn("dependency_cycle", codes_of(result))
        self.assertIn("missing_input", codes_of(result))
        cycle = pick(result, "dependency_cycle")[0]
        self.assertEqual(cycle["step_id"], 1)
        self.assertEqual(cycle["cycle"], [1, 2, 1])
        self.assertIn("1 -> 2 -> 1", cycle["detail"])
        self.assertNotIn("self_dependency", codes_of(result))

    def test_cycle_starts_at_smallest_step_id(self):
        plan = {
            "steps": [
                clean_step(id=5, produces={"c"}, requires={"b"}),
                clean_step(id=2, produces={"a"}, requires={"c"}),
                clean_step(id=9, produces={"b"}, requires={"a"}),
            ],
            "provided": frozenset(),
        }
        result = P.review_plan(plan)
        self.assertEqual(result["verdict"], P.BLOCKED)
        cycle = pick(result, "dependency_cycle")[0]
        self.assertEqual(cycle["cycle"], [2, 5, 9, 2])
        self.assertEqual(cycle["step_id"], 2)

    def test_self_dependency_is_reported_separately(self):
        plan = {"steps": [clean_step(produces={"x"}, requires={"x"})],
                "provided": frozenset()}
        result = P.review_plan(plan)
        self.assertEqual(result["verdict"], P.BLOCKED)
        self.assertEqual(codes_of(result), ["self_dependency"])
        finding = result["findings"][0]
        self.assertEqual(finding["step_id"], 1)
        self.assertIn("x", finding["detail"])

    def test_multiple_producers_do_not_create_cycle(self):
        plan = {
            "steps": [
                clean_step(id=1, produces={"x"}),
                clean_step(id=2, produces={"x"}),
                clean_step(id=3, requires={"x"}),
            ],
            "provided": frozenset(),
        }
        result = P.review_plan(plan)
        self.assertEqual(result["verdict"], P.READY)
        self.assertEqual(codes_of(result), [])

    def test_too_large_short_circuits(self):
        steps = [clean_step() for _ in range(P.MAX_STEPS + 1)]
        result = P.review_plan(steps, provided=frozenset(), budget=500)
        self.assertEqual(result["verdict"], P.BLOCKED)
        self.assertEqual(result["finding_count"], 1)
        finding = result["findings"][0]
        self.assertEqual(finding["code"], "too_large")
        self.assertEqual(finding["step_id"], 0)
        self.assertIn(str(P.MAX_STEPS + 1), finding["detail"])
        self.assertIn(str(P.MAX_STEPS), finding["detail"])
        self.assertEqual(result["budget"], 500)
        self.assertEqual(result["step_count"], P.MAX_STEPS + 1)
        self.assertFalse(result["cost_complete"])
        self.assertEqual(result["budget_verdict"],
                         P.BUDGET_INDETERMINATE)
        self.assertIsNone(result["over_by"])

    def test_limit_boundary_is_not_too_large(self):
        steps = [clean_step() for _ in range(P.MAX_STEPS)]
        result = P.review_plan(steps, provided=frozenset())
        self.assertEqual(result["verdict"], P.READY)
        self.assertEqual(result["step_count"], P.MAX_STEPS)

    def test_max_steps_can_be_overridden(self):
        steps = [clean_step() for _ in range(3)]
        result = P.review_plan(steps, provided=frozenset(), max_steps=2)
        self.assertEqual(result["verdict"], P.BLOCKED)
        self.assertEqual(codes_of(result), ["too_large"])
        finding = result["findings"][0]
        self.assertIn("3", finding["detail"])
        self.assertIn("2", finding["detail"])

    def test_too_large_with_budget_is_indeterminate(self):
        steps = [clean_step() for _ in range(P.MAX_STEPS + 1)]
        result = P.review_plan(steps, provided=frozenset(), budget=500)
        self.assertEqual(result["budget_verdict"],
                         P.BUDGET_INDETERMINATE)
        self.assertIsNone(result["over_by"])

    def test_too_large_without_budget_is_unlimited(self):
        steps = [clean_step() for _ in range(P.MAX_STEPS + 1)]
        result = P.review_plan(steps, provided=frozenset())
        self.assertEqual(result["budget_verdict"], P.BUDGET_UNLIMITED)
        self.assertEqual(result["over_by"], 0)


class TestPriorityAndLocality(unittest.TestCase):
    """优先级矩阵 + findings 必须可定位到真实步骤。"""

    def test_input_beats_risk(self):
        plan = {"steps": [clean_step(requires={"missing"},
                                     irreversible=True)],
                "provided": frozenset()}
        result = P.review_plan(plan)
        self.assertEqual(result["verdict"], P.NEEDS_INPUT)
        self.assertIn("missing_input", codes_of(result))
        self.assertIn("irreversible_step", codes_of(result))

    def test_blocked_beats_input_and_risk(self):
        plan = {
            "steps": [
                clean_step(id=1, produces={"a"}, requires={"b"},
                           irreversible=True),
                clean_step(id=2, produces={"b"}, requires={"a"}),
                clean_step(id=3, requires={"missing"}),
            ],
            "provided": frozenset(),
            "budget": 0,
        }
        result = P.review_plan(plan)
        self.assertEqual(result["verdict"], P.BLOCKED)

    def test_missing_plus_over_budget_is_needs_input(self):
        plan = {"steps": [clean_step(requires={"api_key"}, est_cost=200)],
                "provided": frozenset(), "budget": 100}
        result = P.review_plan(plan)
        self.assertEqual(result["verdict"], P.NEEDS_INPUT)
        self.assertIn("missing_input", codes_of(result))
        self.assertIn("over_budget", codes_of(result))
        self.assertEqual(result["budget_verdict"], P.BUDGET_OVER)

    def test_irreversible_plus_over_budget_is_risky(self):
        """契约把 RISKY 定义为「不可逆**或**超预算」；两者叠加仍是 RISKY。

        不升为 BLOCKED 的理由见模块 docstring：这两项在计划层都有可操作的
        解法（人工确认 / 调预算或缩范围），不属于「改计划也绕不开」。
        """
        plan = {"steps": [clean_step(irreversible=True, est_cost=200)],
                "provided": frozenset(), "budget": 100}
        result = P.review_plan(plan)
        self.assertEqual(result["verdict"], P.RISKY)
        self.assertIn("irreversible_step", codes_of(result))
        self.assertIn("over_budget", codes_of(result))
        self.assertEqual(result["over_by"], 100)
        self.assertEqual(result["budget_verdict"], P.BUDGET_OVER)

    def test_risky_keeps_both_reasons_as_separate_findings(self):
        """不可逆与超预算各留一条 finding、各带自己的 code，不合并成一条。"""
        plan = {"steps": [clean_step(irreversible=True, est_cost=200)],
                "provided": frozenset(), "budget": 100}
        result = P.review_plan(plan)
        self.assertEqual(result["verdict"], P.RISKY)
        irreversible = pick(result, "irreversible_step")
        over = pick(result, "over_budget")
        self.assertEqual(len(irreversible), 1)
        self.assertEqual(len(over), 1)
        self.assertEqual(irreversible[0]["step_id"], 1)
        self.assertEqual(over[0]["step_id"], 0)
        self.assertEqual({item["message_key"] for item in result["findings"]},
                         {"plan.review.finding.irreversible_step",
                          "plan.review.finding.over_budget"})

    def test_risky_never_returns_budget_authorization(self):
        """``RISKY`` 只标注超预算：预算原样返回，差额只是差额，不是许可。"""
        plan = {"steps": [clean_step(irreversible=True, est_cost=200)],
                "provided": frozenset(), "budget": 100}
        result = P.review_plan(plan)
        self.assertEqual(result["verdict"], P.RISKY)
        self.assertEqual(result["budget"], 100)
        self.assertEqual(result["over_by"], 100)
        self.assertEqual(result["budget_verdict"], P.BUDGET_OVER)
        self.assertNotIn("approved", result)
        self.assertNotIn("authorized", result)

    def test_verdict_takes_aggregated_codes(self):
        params = list(inspect.signature(P._verdict).parameters)
        self.assertEqual(params, ["codes"])

    def test_verdict_is_order_independent(self):
        plan = {"steps": [clean_step(requires={"missing"},
                                     irreversible=True, est_cost=200)],
                "provided": frozenset(), "budget": 100}
        result = P.review_plan(plan)
        self.assertEqual(len(result["findings"]), 3)
        baseline = P._verdict({item["code"] for item in result["findings"]})
        self.assertEqual(baseline, P.NEEDS_INPUT)
        for order in itertools.permutations(result["findings"]):
            with self.subTest(order=[item["code"] for item in order]):
                codes = {item["code"] for item in order}
                self.assertEqual(P._verdict(codes), baseline)

    def test_zero_findings_verdict_is_ready(self):
        self.assertEqual(P._verdict(frozenset()), P.READY)
        self.assertEqual(P._verdict(set()), P.READY)
        result = P.review_plan([], provided=frozenset())
        self.assertEqual(result["findings"], [])
        self.assertEqual(result["verdict"], P.READY)

    def test_every_finding_is_locatable(self):
        plan = {
            "steps": [
                {"id": 1, "produces": {"a"}, "requires": {"b"},
                 "irreversible": True, "est_cost": 100},
                {"id": 2, "produces": {"b"}, "requires": {"a"},
                 "irreversible": None, "est_cost": None},
                {"id": 3, "requires": {"missing"}, "irreversible": False,
                 "est_cost": -5},
            ],
            "provided": frozenset(),
            "budget": 50,
        }
        result = P.review_plan(plan)
        self.assertEqual(result["verdict"], P.BLOCKED)
        real_ids = {1, 2, 3}
        for item in result["findings"]:
            with self.subTest(code=item["code"], step=item["step_id"]):
                self.assertIn(item["step_id"], real_ids | {0})
                self.assertIn(item["code"], P.FINDING_CODES)
                self.assertIn(item["severity"], P.SEVERITIES)
                self.assertIsInstance(item["detail"], str)
                self.assertTrue(item["detail"])
                self.assertFalse(item["detail"].startswith("plan.review."))
                self.assertEqual(item["message_key"],
                                 "plan.review.finding." + item["code"])
                if "cycle" in item:
                    self.assertEqual(item["cycle"][0], item["step_id"])
                    self.assertEqual(item["cycle"][0], item["cycle"][-1])

    def test_result_envelope_is_fixed(self):
        result = P.review_plan([clean_step()], provided=frozenset())
        self.assertEqual(set(result), {
            "verdict", "findings", "finding_count", "codes", "step_count",
            "total_cost", "budget", "budget_verdict", "over_by",
            "cost_complete", "message_key", "message",
        })
        for item in result["findings"]:
            self.assertEqual(set(item), {"step_id", "code", "detail",
                                         "severity", "message_key"})

    def test_repeated_calls_are_identical(self):
        plan = {
            "steps": [
                clean_step(id=1, produces={"a"}, requires={"b"},
                           irreversible=True, est_cost=100),
                clean_step(id=2, produces={"b"}, requires={"a"},
                           est_cost=None),
            ],
            "provided": frozenset(),
            "budget": 10,
        }
        self.assertEqual(P.review_plan(plan), P.review_plan(plan))


class TestCriterionBoundaries(unittest.TestCase):
    """「缺外部输入」与「上游产出链断裂」的读数必须能区分原因。

    模块本身不区分这两件事（都报 ``missing_input``），但 finding 定位在
    **缺口本身**：A 指向索要外部料的步骤，链路断裂指向真正缺料的根步骤，
    而不是沿链把所有消费者都报一遍。
    """

    def test_case_a_external_input_missing(self):
        result = P.review_plan(
            {"steps": [clean_step(requires={"api_key"})],
             "provided": frozenset()})
        self.assertEqual(result["verdict"], P.NEEDS_INPUT)
        found = pick(result, "missing_input")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["step_id"], 1)
        self.assertIn("api_key", found[0]["detail"])

    def test_case_b_oversized_plan_is_blocked(self):
        steps = [clean_step(id=1, requires={"x"}),
                 clean_step(id=2, produces={"x"})]
        steps += [clean_step() for _ in range(P.MAX_STEPS)]
        result = P.review_plan(steps, provided=frozenset())
        self.assertEqual(result["verdict"], P.BLOCKED)
        self.assertEqual(codes_of(result), ["too_large"])
        # 同叫 BLOCKED，但原因可由 code 区分：这里是规模超限短路，
        # 不是「找不到产出者」。
        self.assertNotIn("missing_input", codes_of(result))

    def test_upstream_chain_break_points_at_root_step(self):
        steps = [clean_step(id=1, requires={"x"}, produces={"y"}),
                 clean_step(id=2, produces={"x"}, requires={"seed"})]
        result = P.review_plan(steps, provided=frozenset())
        self.assertEqual(result["verdict"], P.NEEDS_INPUT)
        found = pick(result, "missing_input")
        self.assertEqual([item["step_id"] for item in found], [2])
        self.assertIn("seed", found[0]["detail"])
        # 消费者 step1 不报缺料：x 有产出者，只是产出者自己缺料。
        self.assertNotIn(1, [item["step_id"] for item in found])


class TestI18n(unittest.TestCase):
    """10 语种词条齐全、占位符跨语种一致、辅助函数首参不叫 key。"""

    def test_every_code_has_copy(self):
        for code in P.FINDING_CODES:
            self.assertIn("plan.review.finding." + code, P.MESSAGES)
        for verdict in P.VERDICT_ORDER:
            self.assertIn("plan.review.verdict." + verdict.lower(),
                          P.MESSAGES)
        self.assertIn("plan.review.err.invalid", P.MESSAGES)

    def test_all_ten_languages_present(self):
        for msg_key, block in P.MESSAGES.items():
            with self.subTest(msg_key=msg_key):
                self.assertEqual(set(block), set(_LANGS))
                for lang in _LANGS:
                    self.assertIsInstance(block[lang], str)
                    self.assertTrue(block[lang].strip())

    def test_placeholders_match_across_languages(self):
        formatter = string.Formatter()
        for msg_key, block in P.MESSAGES.items():
            expected = None
            for lang in _LANGS:
                fields = [name for _, name, _, _ in
                          formatter.parse(block[lang]) if name is not None]
                with self.subTest(msg_key=msg_key, lang=lang):
                    self.assertNotIn("", fields)
                    if expected is None:
                        expected = sorted(set(fields))
                    self.assertEqual(sorted(set(fields)), expected)

    def test_copy_is_formattable_with_placeholders(self):
        formatter = string.Formatter()
        for msg_key, block in P.MESSAGES.items():
            fields = {name for _, name, _, _ in
                      formatter.parse(block["zh"]) if name}
            filled = {name: 1 for name in fields}
            for lang in _LANGS:
                with self.subTest(msg_key=msg_key, lang=lang):
                    self.assertTrue(block[lang].format(**filled))

    def test_helper_first_parameter_is_not_key(self):
        params = list(inspect.signature(P._tr).parameters)
        self.assertEqual(params[0], "msg_key")
        self.assertNotIn("key", params)


class TestStaticGuard(unittest.TestCase):
    """零第三方、无平台分支、无 round、行数预算。"""

    @classmethod
    def setUpClass(cls):
        with open(_MODULE_PATH, "r", encoding="utf-8") as handle:
            cls.source = handle.read()
        cls.tree = ast.parse(cls.source)

    def test_no_round_call(self):
        called = [node.func.id for node in ast.walk(self.tree)
                  if isinstance(node, ast.Call)
                  and isinstance(node.func, ast.Name)]
        self.assertNotIn("round", called)

    def test_no_platform_branch(self):
        imported = set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif (isinstance(node, ast.ImportFrom) and node.module
                  and not node.level):
                imported.add(node.module.split(".")[0])
        self.assertFalse({"os", "sys", "platform"} & imported)
        for token in ("os.name", "sys.platform", "platform.system"):
            self.assertNotIn(token, self.source)

    def test_functions_stay_under_budget(self):
        for node in ast.walk(self.tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                length = node.end_lineno - node.lineno + 1
                with self.subTest(function=node.name):
                    self.assertLessEqual(length, 120)

    def test_file_stays_under_budget(self):
        self.assertLessEqual(len(self.source.splitlines()), 1200)

    def test_docstring_denies_budget_authorization(self):
        """``RISKY`` 的授权边界必须写死在 docstring，不能只靠口头约定。"""
        self.assertIn("不表示预算已获批", P.__doc__)
        self.assertIn("spend_predictor", P.__doc__)
        self.assertIn("over_by", P.__doc__)

    def test_docstring_marks_max_steps_as_uncalibrated(self):
        """200 只作默认值：标注未标定，且明确鼓励调用方覆盖。"""
        self.assertIn("默认 200（未标定，调用方应按任务规模覆盖）",
                      P.__doc__)
        self.assertIn("合法且被鼓励", P.__doc__)
        self.assertIn("合法且被鼓励", P.review_plan.__doc__)

    def test_only_standard_library_imports(self):
        allowed = {"collections", "__future__"}
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    with self.subTest(module=alias.name):
                        self.assertIn(alias.name.split(".")[0], allowed)
            elif (isinstance(node, ast.ImportFrom) and node.module
                  and not node.level):
                with self.subTest(module=node.module):
                    self.assertIn(node.module.split(".")[0], allowed)


class TestConfigErrors(unittest.TestCase):
    """只有结构/类型错误抛异常；业务结论一律是数据。"""

    def _assert_code(self, expected, **kwargs):
        with self.assertRaises(P.PlanReviewConfigError) as caught:
            P.review_plan(**kwargs)
        self.assertEqual(caught.exception.code, expected)
        self.assertEqual(caught.exception.message_key,
                         "plan.review.err.invalid")
        self.assertTrue(caught.exception.message)

    def test_plan_type(self):
        self._assert_code("e_plan_type", plan=123)

    def test_steps_type(self):
        self._assert_code("e_steps_type", plan={"steps": "abc"})

    def test_step_type(self):
        self._assert_code("e_step_type", plan={"steps": [1]})

    def test_step_id_not_positive(self):
        self._assert_code(
            "e_step_id",
            plan={"steps": [{"id": 0, "irreversible": False, "est_cost": 0}]})

    def test_duplicate_step_id(self):
        self._assert_code("e_step_id", plan={"steps": [
            {"id": 1, "irreversible": False, "est_cost": 0},
            {"id": 1, "irreversible": False, "est_cost": 0},
        ]})

    def test_requires_string_rejected(self):
        self._assert_code("e_requires_type", plan={"steps": [
            {"requires": "abc", "irreversible": False, "est_cost": 0}]})

    def test_requires_non_string_item(self):
        self._assert_code("e_requires_item", plan={"steps": [
            {"requires": [1], "irreversible": False, "est_cost": 0}]})

    def test_provided_type(self):
        self._assert_code("e_provided_type", plan=[], provided=7)

    def test_provided_non_string_item(self):
        self._assert_code("e_provided_item", plan=[], provided=[1])

    def test_negative_budget(self):
        self._assert_code("e_budget", plan=[], budget=-1)

    def test_bool_cost_rejected(self):
        self._assert_code("e_est_cost", plan={"steps": [
            {"est_cost": True, "irreversible": False}]})

    def test_irreversible_must_be_bool(self):
        self._assert_code("e_irreversible", plan={"steps": [
            {"irreversible": "yes", "est_cost": 0}]})

    def test_max_steps_must_be_positive_int(self):
        for bad in (0, -1, True, "200", 2.5):
            with self.subTest(bad=bad):
                self._assert_code("e_max_steps", plan=[], max_steps=bad)


class TestDeterminism(unittest.TestCase):
    """不同 ``PYTHONHASHSEED`` 下输出逐字节一致（找环不靠字典顺序）。"""

    def test_output_is_stable_across_hash_seeds(self):
        script = (
            "import json, sys\n"
            "sys.path.insert(0, %r)\n"
            "from xlly_harness.core import plan_review as P\n"
            "plan = {'steps': [\n"
            "  {'id': 3, 'produces': {'c'}, 'requires': {'b'},"
            " 'irreversible': True, 'est_cost': 500},\n"
            "  {'id': 1, 'produces': {'b'}, 'requires': {'a'},"
            " 'irreversible': False, 'est_cost': None},\n"
            "  {'id': 2, 'produces': {'a'}, 'requires': {'c', 'seed'},"
            " 'irreversible': None, 'est_cost': -1},\n"
            "], 'provided': frozenset(), 'budget': 100}\n"
            "print(json.dumps(P.review_plan(plan),"
            " ensure_ascii=False, sort_keys=True))\n"
        ) % _ROOT
        outputs = []
        for seed in ("0", "1"):
            env = dict(os.environ)
            env["PYTHONHASHSEED"] = seed
            proc = subprocess.run(
                [sys.executable, "-c", script], cwd=_ROOT, env=env,
                capture_output=True, text=True, timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            outputs.append(proc.stdout)
        self.assertEqual(outputs[0], outputs[1])
        payload = json.loads(outputs[0])
        self.assertEqual(payload["verdict"], P.BLOCKED)
        self.assertIn("dependency_cycle", payload["codes"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

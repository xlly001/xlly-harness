# -*- coding: utf-8 -*-
"""``core/rollback_plan`` 回归测试。

运行（在 ``xlly-harness`` 下，三种跑法等价）：

    python -m unittest tests.rollback_plan_test -v
    python tests\rollback_plan_test.py -v
    python -O -m unittest tests.rollback_plan_test -v

覆盖（逐条对应任务书与评审意见）：
  1. 每步带逆操作：``step_id`` 从 1 起、``irreversible`` 必须显式；
     ``None``（没说）与 ``False``（明确可逆）分开，``None`` 直接报
     ``undeclared_reversibility``；
  2. 职责边界：``rollback`` 只产计划，签名里没有 ``runner``，模块从不调用
     ``inverse``；执行结果由上层用 ``StepReport`` 回报给 ``settle``；
  3. 只回滚已执行的、严格逆序：``executed={1,2}`` 时计划恰为 ``(2, 1)``；
     把 ``executed`` 打乱/传集合，顺序仍锚定声明顺序的逆序；
  4. 中途失败保留现场：第 2 步失败后立即停手，第 1 步没被撤，后续回报被拒；
  5. 幂等：同一集合第二次 ``rollback`` 返回 ``NONE``，执行侧只被要求跑 1 次；
  6. 不可逆步骤在结构上可见：独立的 ``irreversible_steps`` 字段，且不中止
     其余可逆步骤；
  7. 不 import ``time`` / ``os`` / ``subprocess``（AST + 命名空间双重断言），
     不调用 ``round``；
  8. i18n：20 个 key、10 语种齐全、占位符跨语种一致、首形参不叫 ``key``。

本文件只测单个新模块，不接真实工具注册表；``XLLY_DATA`` 在导入前钉到独立
临时目录，结束即删。全部断言用 ``self.assert*``，可在 ``python -O`` 下复跑。
"""
import ast
import inspect
import os
import re
import shutil
import sys
import tempfile
import unittest

# 本文件位于 ``<repo>/tests/``：向上剥两层就是仓库根。``python tests/x.py`` 时
# ``sys.path[0]`` 是 ``tests/``，不含仓库根，所以必须自己补引导，否则
# ``from xlly_harness.core import ...`` 直接 ImportError。
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

_BOOT = tempfile.mkdtemp(prefix="xlly-rollback-plan-test-")
os.environ["XLLY_DATA"] = _BOOT

from xlly_harness.core import rollback_plan as C  # noqa: E402


def tearDownModule():
    shutil.rmtree(_BOOT, ignore_errors=True)


def _steps(*specs):
    """按 ``(step_id, action, inverse, irreversible)`` 造步骤。"""
    return [C.Step(sid, action, inverse, rev) for sid, action, inverse, rev in specs]


def _three_reversible():
    return _steps(
        (1, "写配置文件", "删掉配置文件", False),
        (2, "创建目录", "删除目录", False),
        (3, "下载资源", "删除资源", False),
    )


class StepContractTest(unittest.TestCase):
    """第 1 条：步骤字段与显式可逆性。"""

    def test_step_id_starts_at_one_and_rejects_zero_or_bool(self):
        self.assertEqual(C.Step(1, "a", "undo a", False).step_id, 1)
        for bad in (0, -1, True, False, "1", 1.0):
            with self.assertRaises(C.InvalidStepError) as ctx:
                C.Step(bad, "a", "undo a", False)
            self.assertEqual(ctx.exception.code, "invalid_step")

    def test_inverse_accepts_text_or_callable_and_rejects_others(self):
        self.assertEqual(C.Step(1, "a", "undo a", False).inverse, "undo a")
        marker = lambda: None  # noqa: E731 - 只作为数据存放，不会被调用
        self.assertTrue(callable(C.Step(1, "a", marker, False).inverse))
        with self.assertRaises(C.InvalidStepError) as ctx:
            C.Step(1, "a", 42, False)
        self.assertEqual(ctx.exception.code, "invalid_step")

    def test_irreversible_must_be_bool_or_none(self):
        for bad in (0, 1, "yes", [], {}):
            with self.assertRaises(C.InvalidStepError) as ctx:
                C.Step(1, "a", "undo a", bad)
            self.assertEqual(ctx.exception.code, "invalid_step")

    def test_reversibility_keeps_none_and_false_distinct(self):
        self.assertEqual(C.Step(1, "a", "u", None).reversibility, "unspecified")
        self.assertEqual(C.Step(1, "a", "u", False).reversibility, "reversible")
        self.assertEqual(C.Step(1, "a", "u", True).reversibility, "irreversible")
        self.assertNotEqual(
            C.Step(1, "a", "u", None).reversibility,
            C.Step(1, "a", "u", False).reversibility,
        )

    def test_step_report_validates_fields(self):
        self.assertTrue(C.StepReport(1, True).ok)
        for sid, ok, err in ((0, True, None), (True, True, None), (1, 1, None), (1, True, 5)):
            with self.assertRaises(C.InvalidStepError) as ctx:
                C.StepReport(sid, ok, err)
            self.assertEqual(ctx.exception.code, "invalid_step")


class UndeclaredReversibilityTest(unittest.TestCase):
    """第 1 条的关键断言：``None`` 不许被当成 ``False``。"""

    def test_none_plan_raises_undeclared(self):
        with self.assertRaises(C.UndeclaredReversibilityError) as ctx:
            C.RollbackPlan(_steps((1, "a", "undo a", None)))
        self.assertEqual(ctx.exception.code, "undeclared_reversibility")
        self.assertEqual(ctx.exception.params.get("step"), 1)
        self.assertEqual(ctx.exception.message_key,
                         "core.rollback_plan.error.undeclared_reversibility")

    def test_false_plan_builds_and_is_fully_reversible(self):
        plan = C.RollbackPlan(_steps((1, "a", "undo a", False)))
        result = plan.rollback(executed={1})
        self.assertIs(result.outcome, C.RollbackOutcome.FULL)
        self.assertEqual(result.to_revert, (1,))
        self.assertEqual(result.irreversible_steps, ())

    def test_true_plan_builds_but_is_partial(self):
        plan = C.RollbackPlan(_steps((1, "a", "undo a", True)))
        result = plan.rollback(executed={1})
        self.assertIs(result.outcome, C.RollbackOutcome.PARTIAL)
        self.assertEqual(result.to_revert, ())
        self.assertEqual(result.irreversible_steps, (1,))


class ResponsibilityBoundaryTest(unittest.TestCase):
    """第 2 条：计划器不持有执行权。"""

    def test_rollback_signature_has_no_runner(self):
        params = list(inspect.signature(C.RollbackPlan.rollback).parameters)
        self.assertEqual(params, ["self", "executed"])
        self.assertNotIn("runner", vars(C))

    def test_inverse_is_data_and_never_invoked(self):
        invoked = []

        def inverse():
            invoked.append(True)
            raise AssertionError("本模块不该调用 inverse")

        plan = C.RollbackPlan([C.Step(1, "写文件", inverse, False)])
        result = plan.rollback(executed={1})
        self.assertIs(result.outcome, C.RollbackOutcome.FULL)
        self.assertEqual(invoked, [])
        plan.settle({1}, C.StepReport(1, True))
        self.assertEqual(invoked, [])

    def test_planning_is_pure(self):
        plan = C.RollbackPlan(_three_reversible())
        first = plan.rollback({1, 2})
        second = plan.rollback({1, 2})
        self.assertEqual(first.to_revert, second.to_revert)
        self.assertEqual(plan.settled_steps, ())


class RollbackOrderTest(unittest.TestCase):
    """第 3 条：只回滚已执行的，且逆序锚定声明顺序。"""

    def test_executed_one_two_plans_two_then_one_only(self):
        plan = C.RollbackPlan(_three_reversible())
        result = plan.rollback(executed={1, 2})
        self.assertIs(result.outcome, C.RollbackOutcome.FULL)
        self.assertEqual(result.to_revert, (2, 1))
        self.assertNotIn(3, result.to_revert)
        self.assertEqual(result.already_settled, ())

    def test_scrambled_executed_input_keeps_declaration_reverse_order(self):
        # 声明顺序 1,2,3；输入顺序 3,1,2。若实现反转的是输入列表，会得到 (2,1,3)。
        plan = C.RollbackPlan(_three_reversible())
        for payload in ([3, 1, 2], (2, 3, 1), {1, 2, 3}):
            self.assertEqual(plan.rollback(payload).to_revert, (3, 2, 1), repr(payload))
        self.assertEqual(plan.rollback([1, 3]).to_revert, (3, 1))

    def test_empty_executed_is_none_with_empty_tuples(self):
        plan = C.RollbackPlan(_three_reversible())
        for empty in ((), set(), [], None):
            result = plan.rollback(executed=empty)
            self.assertIs(result.outcome, C.RollbackOutcome.NONE)
            self.assertEqual(result.reason_code, "nothing_executed")
            self.assertEqual(result.to_revert, ())
            self.assertEqual(result.irreversible_steps, ())

    def test_step_accessor_rejects_unknown_id(self):
        plan = C.RollbackPlan(_three_reversible())
        self.assertEqual(plan.step(2).action, "创建目录")
        with self.assertRaises(C.UnknownStepError) as ctx:
            plan.step(99)
        self.assertEqual(ctx.exception.code, "unknown_step")


class FailureStopTest(unittest.TestCase):
    """第 4 条：中途失败立即停手并保留现场。"""

    def _half_done_plan(self):
        plan = C.RollbackPlan(_three_reversible())
        plan.settle({1, 2, 3}, C.StepReport(3, True))
        result = plan.settle({1, 2, 3}, C.StepReport(2, False, "disk full"))
        return plan, result

    def test_stops_at_step_two_and_step_one_is_untouched(self):
        plan, result = self._half_done_plan()
        self.assertIs(result.outcome, C.RollbackOutcome.PARTIAL)
        self.assertEqual(result.reverted_steps, (3,))
        self.assertEqual(result.pending_steps, ())
        self.assertEqual(result.stopped_at, 2)
        self.assertIn("disk full", result.error)
        self.assertEqual(result.skipped_steps, (2, 1))
        self.assertEqual(result.blocked_steps, ())
        self.assertNotIn(1, result.reverted_steps)
        self.assertIsNotNone(result.reverted_steps)
        self.assertIsNotNone(result.skipped_steps)

    def test_halted_plan_issues_no_more_steps_and_refuses_reports(self):
        plan, _ = self._half_done_plan()
        after = plan.rollback({1, 2, 3})
        self.assertIs(after.outcome, C.RollbackOutcome.PARTIAL)
        self.assertEqual(after.to_revert, ())
        self.assertEqual(after.halted_at, 2)
        self.assertEqual(after.reason_code, "halted")
        with self.assertRaises(C.RollbackPlanError) as ctx:
            plan.settle({1, 2, 3}, C.StepReport(1, True))
        self.assertEqual(ctx.exception.code, "halted_plan")

    def test_error_summary_is_single_line_and_bounded(self):
        plan = C.RollbackPlan(_steps((1, "a", "u", False)))
        result = plan.settle({1}, C.StepReport(1, False, "line one\nline two " + "x" * 400))
        self.assertEqual(result.reverted_steps, ())
        self.assertEqual(result.skipped_steps, (1,))
        self.assertNotIn("\n", result.error)
        self.assertLessEqual(len(result.error), 200)

    def test_blocked_is_a_strict_subset_of_skipped_when_halted(self):
        """停手与不可逆同时出现：skipped 是并集，blocked 只装不可逆。"""
        plan = C.RollbackPlan(_steps(
            (1, "a", "ua", False),
            (2, "b", "ub", False),
            (3, "c", "无法恢复", True),
            (4, "d", "ud", False),
        ))
        plan.settle({1, 2, 3, 4}, C.StepReport(4, True))
        result = plan.settle({1, 2, 3, 4}, C.StepReport(2, False, "denied"))
        self.assertEqual(result.reverted_steps, (4,))
        self.assertEqual(result.stopped_at, 2)
        self.assertEqual(result.blocked_steps, (3,))
        self.assertEqual(result.skipped_steps, (3, 2, 1))
        self.assertLessEqual(set(result.blocked_steps), set(result.skipped_steps))
        self.assertNotIn(2, result.blocked_steps)


class IrreversibleTest(unittest.TestCase):
    """第 6 条：不可逆在结构上可见，且不中止其余可逆步骤。"""

    def setUp(self):
        self.plan = C.RollbackPlan(_steps(
            (1, "写配置文件", "删掉配置文件", False),
            (2, "覆盖远端数据", "无法恢复", True),
            (3, "创建临时目录", "删除临时目录", False),
        ))

    def test_plan_puts_irreversible_in_its_own_field(self):
        result = self.plan.rollback({1, 2, 3})
        self.assertIs(result.outcome, C.RollbackOutcome.PARTIAL)
        self.assertEqual(result.to_revert, (3, 1))
        self.assertEqual(result.irreversible_steps, (2,))
        self.assertEqual(result.reason_code, "irreversible_present")

    def test_settled_view_keeps_irreversible_in_skipped(self):
        self.plan.settle({1, 2, 3}, C.StepReport(3, True))
        mid = self.plan.result({1, 2, 3})
        self.assertEqual(mid.reverted_steps, (3,))
        self.assertEqual(mid.skipped_steps, (2,))
        self.assertEqual(mid.blocked_steps, (2,))
        self.assertEqual(mid.pending_steps, (1,))
        done = self.plan.settle({1, 2, 3}, C.StepReport(1, True))
        self.assertIs(done.outcome, C.RollbackOutcome.PARTIAL)
        self.assertEqual(done.reverted_steps, (3, 1))
        self.assertEqual(done.skipped_steps, (2,))
        self.assertEqual(done.blocked_steps, (2,))
        self.assertEqual(done.pending_steps, ())
        self.assertIsNone(done.stopped_at)

    def test_irreversible_stays_visible_on_replan(self):
        self.plan.settle({1, 2, 3}, C.StepReport(3, True))
        self.plan.settle({1, 2, 3}, C.StepReport(1, True))
        again = self.plan.rollback({1, 2, 3})
        self.assertIs(again.outcome, C.RollbackOutcome.PARTIAL)
        self.assertEqual(again.to_revert, ())
        self.assertEqual(again.irreversible_steps, (2,))

    def test_cannot_report_irreversible_step_as_reversible(self):
        self.plan.settle({1, 2, 3}, C.StepReport(3, True))
        with self.assertRaises(C.RollbackPlanError) as ctx:
            self.plan.settle({1, 2, 3}, C.StepReport(2, True))
        self.assertEqual(ctx.exception.code, "not_reversible")


class IdempotencyTest(unittest.TestCase):
    """第 5 条：重复调用不重放逆操作。"""

    def test_second_plan_returns_none_and_executor_runs_once(self):
        plan = C.RollbackPlan(_steps((1, "a", "undo a", False)))
        executed_by_caller = []
        first = plan.rollback({1})
        executed_by_caller.extend(first.to_revert)
        plan.settle({1}, C.StepReport(1, True))
        second = plan.rollback({1})
        executed_by_caller.extend(second.to_revert)
        self.assertEqual(executed_by_caller, [1])
        self.assertIs(second.outcome, C.RollbackOutcome.NONE)
        self.assertEqual(second.reason_code, "already_reverted")
        self.assertEqual(second.to_revert, ())
        text = C.format_message(second.message_key, "zh", **second.message_params)
        self.assertIn("已回滚", text)

    def test_duplicate_settle_is_an_explicit_error(self):
        plan = C.RollbackPlan(_steps((1, "a", "undo a", False)))
        plan.settle({1}, C.StepReport(1, True))
        with self.assertRaises(C.RollbackPlanError) as ctx:
            plan.settle({1}, C.StepReport(1, True))
        self.assertEqual(ctx.exception.code, "duplicate_settle")

    def test_outcome_members_are_three_explicit_values(self):
        values = {member.value for member in C.RollbackOutcome}
        self.assertEqual(values, {"full", "partial", "none"})
        self.assertNotIn(None, values)


class LifecycleTest(unittest.TestCase):
    """实例账本只属于一次回滚会话。

    ``test_shared_instance_ledger_bleeds`` 断言的是**反例读数**：同一个对象被两个
    执行器共享时，乙看到的清单会少。这不是期望行为，而是把「共享会串账」这件事
    变成可复现的证据；正解永远是新建实例并重新回报已结算步骤。
    """

    def test_shared_instance_ledger_bleeds_across_sessions(self):
        plan = C.RollbackPlan(_three_reversible())
        self.assertEqual(plan.rollback({1, 2, 3}).to_revert, (3, 2, 1))
        # 会话 A 撤掉第 3 步并回报
        plan.settle({1, 2, 3}, C.StepReport(3, True))
        # 会话 B 拿同一个对象再问：3 消失，B 会以为自己已经撤过它
        seen_by_b = plan.rollback({1, 2, 3})
        self.assertEqual(seen_by_b.to_revert, (2, 1))
        self.assertEqual(seen_by_b.already_settled, (3,))
        # 正解：跨会话新建实例，清单完整
        fresh = C.RollbackPlan(_three_reversible())
        self.assertEqual(fresh.rollback({1, 2, 3}).to_revert, (3, 2, 1))

    def test_fresh_instance_must_be_told_what_was_settled(self):
        done = C.RollbackPlan(_three_reversible())
        done.settle({1, 2, 3}, C.StepReport(3, True))
        fresh = C.RollbackPlan(_three_reversible())
        before = fresh.result({1, 2, 3})
        self.assertEqual(before.reverted_steps, ())
        self.assertEqual(before.pending_steps, (3, 2, 1))
        fresh.settle({1, 2, 3}, C.StepReport(3, True))  # 重新回报已结算步骤
        self.assertEqual(fresh.result({1, 2, 3}).reverted_steps, (3,))


class InvariantTest(unittest.TestCase):
    """五字段守恒：由 ``RollbackResult.__post_init__`` 直接校验。"""

    def _assert_conserved(self, result: "C.RollbackResult") -> None:
        total = (len(result.reverted_steps) + len(result.skipped_steps)
                 + len(result.pending_steps))
        self.assertEqual(total, len(result.asked_steps))
        covered = (set(result.reverted_steps) | set(result.skipped_steps)
                   | set(result.pending_steps))
        self.assertEqual(covered, set(result.asked_steps))
        self.assertFalse(set(result.reverted_steps) & set(result.skipped_steps))
        self.assertFalse(set(result.reverted_steps) & set(result.pending_steps))
        self.assertFalse(set(result.skipped_steps) & set(result.pending_steps))
        self.assertLessEqual(set(result.blocked_steps), set(result.skipped_steps))

    def test_all_success(self):
        plan = C.RollbackPlan(_three_reversible())
        for sid in (3, 2, 1):
            result = plan.settle({1, 2, 3}, C.StepReport(sid, True))
        self.assertEqual((len(result.reverted_steps), len(result.skipped_steps),
                          len(result.pending_steps)), (3, 0, 0))
        self._assert_conserved(result)

    def test_second_step_failure(self):
        plan = C.RollbackPlan(_three_reversible())
        plan.settle({1, 2, 3}, C.StepReport(3, True))
        result = plan.settle({1, 2, 3}, C.StepReport(2, False, "denied"))
        self.assertEqual((len(result.reverted_steps), len(result.skipped_steps),
                          len(result.pending_steps)), (1, 2, 0))
        self._assert_conserved(result)

    def test_irreversible_present(self):
        plan = C.RollbackPlan(_steps(
            (1, "a", "ua", False), (2, "b", "无法恢复", True), (3, "c", "uc", False)))
        plan.settle({1, 2, 3}, C.StepReport(3, True))
        result = plan.settle({1, 2, 3}, C.StepReport(1, True))
        self.assertEqual((len(result.reverted_steps), len(result.skipped_steps),
                          len(result.pending_steps)), (2, 1, 0))
        self._assert_conserved(result)

    def test_halt_with_irreversible_present(self):
        plan = C.RollbackPlan(_steps(
            (1, "a", "ua", False), (2, "b", "ub", False),
            (3, "c", "无法恢复", True), (4, "d", "ud", False)))
        plan.settle({1, 2, 3, 4}, C.StepReport(4, True))
        result = plan.settle({1, 2, 3, 4}, C.StepReport(2, False, "denied"))
        self.assertEqual((len(result.reverted_steps), len(result.skipped_steps),
                          len(result.pending_steps)), (1, 3, 0))
        self._assert_conserved(result)

    def test_inconsistent_result_is_rejected(self):
        cases = (
            ("同一编号被算两次",
             dict(outcome=C.RollbackOutcome.FULL,
                  reverted_steps=(1,), skipped_steps=(1,), asked_steps=(1,))),
            ("算漏一步",
             dict(outcome=C.RollbackOutcome.FULL,
                  reverted_steps=(1,), asked_steps=(1, 2))),
            ("blocked 不在 skipped 里",
             dict(outcome=C.RollbackOutcome.PARTIAL,
                  skipped_steps=(1,), blocked_steps=(2,), asked_steps=(1, 2))),
            ("清单内自身重复",
             dict(outcome=C.RollbackOutcome.FULL,
                  reverted_steps=(1, 1), asked_steps=(1,))),
        )
        for why, kwargs in cases:
            with self.subTest(why=why):
                with self.assertRaises(C.InconsistentResultError) as ctx:
                    C.RollbackResult(**kwargs)
                self.assertEqual(ctx.exception.code, "inconsistent_result")


class SettleValidationTest(unittest.TestCase):
    """回报面：顺序、越界、非 StepReport。"""

    def test_out_of_order_report_is_rejected(self):
        plan = C.RollbackPlan(_three_reversible())
        with self.assertRaises(C.RollbackPlanError) as ctx:
            plan.settle({1, 2, 3}, C.StepReport(1, True))
        self.assertEqual(ctx.exception.code, "out_of_order")
        self.assertEqual(ctx.exception.params.get("expected"), 3)

    def test_report_for_unexecuted_step_is_rejected(self):
        plan = C.RollbackPlan(_three_reversible())
        with self.assertRaises(C.RollbackPlanError) as ctx:
            plan.settle({1, 2}, C.StepReport(3, True))
        self.assertEqual(ctx.exception.code, "not_executed")

    def test_report_must_be_step_report(self):
        plan = C.RollbackPlan(_three_reversible())
        with self.assertRaises(C.InvalidStepError) as ctx:
            plan.settle({1, 2, 3}, {"step_id": 3, "ok": True})
        self.assertEqual(ctx.exception.code, "invalid_step")


class ValidationErrorTest(unittest.TestCase):
    """结构校验：未知步骤 / 重复步骤 / 首号非 1 / 非法 executed。"""

    def test_unknown_step_in_executed_raises(self):
        plan = C.RollbackPlan(_three_reversible())
        with self.assertRaises(C.UnknownStepError) as ctx:
            plan.rollback(executed={1, 9})
        self.assertEqual(ctx.exception.code, "unknown_step")

    def test_duplicate_step_id_raises(self):
        with self.assertRaises(C.RollbackPlanError) as ctx:
            C.RollbackPlan(_steps((1, "a", "u", False), (1, "b", "v", False)))
        self.assertEqual(ctx.exception.code, "duplicate_step")

    def test_first_step_id_must_be_one(self):
        with self.assertRaises(C.InvalidStepError) as ctx:
            C.RollbackPlan(_steps((2, "a", "u", False)))
        self.assertEqual(ctx.exception.code, "invalid_step")

    def test_non_step_in_plan_raises(self):
        with self.assertRaises(C.InvalidStepError) as ctx:
            C.RollbackPlan(["not-a-step"])
        self.assertEqual(ctx.exception.code, "invalid_step")

    def test_invalid_executed_payloads(self):
        plan = C.RollbackPlan(_three_reversible())
        for payload in ("12", b"12", 5, [2, True], {"1"}, [1.0]):
            with self.assertRaises(C.RollbackPlanError) as ctx:
                plan.rollback(executed=payload)
            self.assertEqual(ctx.exception.code, "invalid_executed", repr(payload))


class IsolationTest(unittest.TestCase):
    """第 7 条：不读时钟、不碰系统、不执行命令。"""

    def test_forbidden_modules_absent_from_namespace_and_ast(self):
        namespace = vars(C)
        for forbidden in ("time", "os", "subprocess"):
            self.assertNotIn(forbidden, namespace)
        roots = set()
        for node in ast.walk(ast.parse(inspect.getsource(C))):
            if isinstance(node, ast.Import):
                roots.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                roots.add(node.module.split(".")[0])
        self.assertEqual(roots & {"time", "os", "subprocess"}, set())

    def test_no_round_calls(self):
        calls = []
        for node in ast.walk(ast.parse(inspect.getsource(C))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                calls.append(node.func.id)
        self.assertNotIn("round", calls)

    def test_file_and_function_budgets(self):
        source = inspect.getsource(C)
        self.assertLessEqual(len(source.splitlines()), 1200)
        for name, member in inspect.getmembers(C, inspect.isfunction):
            if member.__module__ != C.__name__:
                continue
            self.assertLessEqual(len(inspect.getsource(member).splitlines()), 120, name)
        for cname, cls in inspect.getmembers(C, inspect.isclass):
            if cls.__module__ != C.__name__:
                continue
            for mname, method in inspect.getmembers(cls, inspect.isfunction):
                code = getattr(method, "__code__", None)
                # dataclass 生成的 __init__/__eq__/__repr__ 没有源文件，跳过
                if code is None or code.co_filename != C.__file__:
                    continue
                self.assertLessEqual(
                    len(inspect.getsource(method).splitlines()), 120, "%s.%s" % (cname, mname))


class I18nTest(unittest.TestCase):
    """第 8 条：10 语种词条块。"""

    def test_ten_languages_present_and_non_empty(self):
        self.assertEqual(
            C.LANG_KEYS,
            ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW"),
        )
        for msg_key, entry in C.I18N_ENTRIES.items():
            self.assertEqual(set(entry), set(C.LANG_KEYS), msg_key)
            for lang in C.LANG_KEYS:
                self.assertTrue(entry[lang].strip(), "%s/%s" % (msg_key, lang))

    def test_placeholders_match_across_languages(self):
        pattern = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
        for msg_key, entry in C.I18N_ENTRIES.items():
            base = set(pattern.findall(entry["zh"]))
            for lang in C.LANG_KEYS:
                self.assertEqual(set(pattern.findall(entry[lang])), base,
                                 "%s/%s" % (msg_key, lang))

    def test_key_inventory_is_complete(self):
        self.assertEqual(len(C.MESSAGE_KEYS), 20)
        self.assertEqual(len(C.I18N_ENTRIES), 20)
        for msg_key in C.MESSAGE_KEYS:
            self.assertIn(msg_key, C.I18N_ENTRIES)
        for reason in C.REASON_CODES:
            self.assertIn(reason, C.RESULT_MESSAGE_KEYS)
            self.assertIn(C.RESULT_MESSAGE_KEYS[reason], C.I18N_ENTRIES)
        for code in C.ERROR_MESSAGE_KEYS:
            self.assertIn(C.ERROR_MESSAGE_KEYS[code], C.I18N_ENTRIES)

    def test_format_message_first_parameter_is_not_key(self):
        params = list(inspect.signature(C.format_message).parameters)
        self.assertNotEqual(params[0], "key")
        self.assertEqual(params[0], "msg_key")

    def test_format_message_tolerates_keyword_named_key(self):
        text = C.format_message(C.RESULT_FULL, "zh", count=2, steps="2, 1", key="x")
        self.assertIn("2", text)
        self.assertIsInstance(text, str)

    def test_unknown_lang_falls_back_to_zh_and_unknown_key_returns_key(self):
        zh = C.format_message(C.RESULT_NONE_NOTHING, "zh")
        self.assertEqual(C.format_message(C.RESULT_NONE_NOTHING, "xx"), zh)
        self.assertEqual(C.format_message("no.such.key", "zh"), "no.such.key")

    def test_all_languages_render_plan_and_result(self):
        plan = C.RollbackPlan(_steps(
            (1, "a", "u1", False),
            (2, "b", "u2", True),
        ))
        planned = plan.rollback({1, 2})
        self.assertIn("1", C.format_message(
            planned.message_key, "zh", **planned.message_params))
        plan.settle({1, 2}, C.StepReport(1, True))
        settled = plan.result({1, 2})
        for lang in C.LANG_KEYS:
            for item in (planned, settled):
                text = C.format_message(item.message_key, lang, **item.message_params)
                self.assertNotIn("{", text)
                self.assertTrue(text.strip())


if __name__ == "__main__":
    unittest.main(verbosity=2)

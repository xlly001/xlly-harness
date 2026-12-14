"""ModeOrchestrator 单元/集成测试：解析、叠加、约束合并、默认放行。

运行：python tests/test_mode_orchestrator.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.modes.orchestrator import ORCH          # noqa: E402
from xlly_harness.modes.base import ModeContext           # noqa: E402


class T(unittest.TestCase):
    def test_parse_stack_order(self):
        r = ORCH.dispatch('/plan /team /goal "修表格"')
        self.assertEqual(r["modes"], ["plan", "team", "goal"])   # 按优先级
        self.assertEqual(r["rest"], "修表格")                     # 引号已去

    def test_order_independent(self):
        r = ORCH.dispatch('/goal /team /plan "x"')
        self.assertEqual(r["modes"], ["plan", "team", "goal"])

    def test_single_mode(self):
        r = ORCH.dispatch('/team "做点事"')
        self.assertEqual(r["modes"], ["team"])
        self.assertTrue(r["allow_write"])       # team 允许写
        self.assertFalse(r["needs_approval"])

    def test_default_passthrough(self):
        r = ORCH.dispatch("今天天气怎么样")
        self.assertFalse(r["activated"])
        self.assertTrue(r["allow_write"])
        self.assertEqual(r["prompt_extension"], "")

    def test_constraint_merge_write(self):
        # plan 禁写，叠加后整体禁写（取最严）
        self.assertFalse(ORCH.intercept(["plan", "team", "goal"], "write_file"))
        self.assertFalse(ORCH.intercept(["plan"], "run_shell"))
        # 没有 plan 时允许写
        self.assertTrue(ORCH.intercept(["team", "goal"], "write_file"))

    def test_constraint_merge_read(self):
        self.assertTrue(ORCH.intercept(["plan", "team", "goal"], "read_file"))

    def test_prompt_extension_concat(self):
        r = ORCH.dispatch('/plan /team /goal "x"')
        for tag in ("【计划模式】", "【专家团模式】", "【目标模式】"):
            self.assertIn(tag, r["prompt_extension"])

    def test_enter_sets_plan_drafting(self):
        from xlly_harness.modes import plan_mode as P
        ORCH.dispatch('/plan "任务"')
        self.assertEqual(P.PlanMode().status().get("state"), P.PLAN_DRAFTING)

    def test_unknown_prefix_passthrough(self):
        r = ORCH.dispatch("/foobar 你好")
        self.assertFalse(r["activated"])

    def tearDown(self):
        try:
            from xlly_harness.modes.base import state_file
            os.remove(state_file("plan_state.json"))
        except Exception:
            pass


if __name__ == "__main__":
    unittest.main(verbosity=2)

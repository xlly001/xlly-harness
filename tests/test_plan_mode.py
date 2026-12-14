"""PlanMode 单元测试。

运行：python tests/test_plan_mode.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.modes.base import ModeContext            # noqa: E402
from xlly_harness.modes import plan_mode as P              # noqa: E402


class T(unittest.TestCase):
    def setUp(self):
        self.pm = P.PlanMode()
        self.ctx = ModeContext(goal="优化表格渲染")
        self.pm.enter(self.ctx)

    def test_enter_sets_drafting(self):
        self.assertEqual(self.pm.status().get("state"), P.PLAN_DRAFTING)

    def test_blocks_write(self):
        self.assertFalse(self.pm.intercept_tool("write_file"))
        self.assertFalse(self.pm.intercept_tool("edit_file"))
        self.assertFalse(self.pm.intercept_tool("append_file"))

    def test_blocks_shell(self):
        self.assertFalse(self.pm.intercept_tool("run_shell"))
        self.assertFalse(self.pm.intercept_tool("run_shell_bg"))

    def test_allows_read(self):
        self.assertTrue(self.pm.intercept_tool("read_file"))
        self.assertTrue(self.pm.intercept_tool("search_files"))
        self.assertTrue(self.pm.intercept_tool("web_search"))

    def test_approve_flow(self):
        self.pm.set_plan("1. 先看渲染代码\n2. 改宽度算法")
        self.assertEqual(self.pm.status().get("state"), P.PLAN_AWAITING_APPROVAL)
        r = self.pm.approve()
        self.assertTrue(r["ok"])
        self.assertEqual(r["state"], P.PLAN_APPROVED)
        # 批准后写操作放行
        self.assertTrue(self.pm.intercept_tool("write_file"))
        self.assertTrue(self.pm.intercept_tool("run_shell"))

    def test_reject_flow(self):
        self.pm.set_plan("计划内容")
        self.pm.reject()
        self.assertEqual(self.pm.status().get("state"), P.PLAN_REJECTED)
        # 拒绝后仍是草案期，写操作继续被拦
        self.assertFalse(self.pm.intercept_tool("write_file"))

    def test_approve_without_plan(self):
        r = self.pm.approve()
        self.assertFalse(r["ok"])   # 没计划就批，应被拒

    def test_prompt_extension(self):
        self.assertIn("计划模式", self.pm.prompt_extension())

    def test_lifecycle(self):
        self.assertEqual(self.pm.lifecycle(), list(P.ALL_PLAN_STATES))

    def tearDown(self):
        # 清理测试写入的状态，避免污染真实运行
        try:
            from xlly_harness.modes.base import state_file
            os.remove(state_file("plan_state.json"))
        except Exception:
            pass


if __name__ == "__main__":
    unittest.main(verbosity=2)

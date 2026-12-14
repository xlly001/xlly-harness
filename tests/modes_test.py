"""模块化多模式架构测试：解析 / 叠加 / 默认放行 / 熔断 / 持久化。

运行：python tests/modes_test.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.modes import router                      # noqa: E402
from xlly_harness.modes import state as mstate             # noqa: E402
from xlly_harness.modes.mode_registry import allow_tool, list_modes, apply_stack  # noqa: E402
from xlly_harness.goal_mode import guard                   # noqa: E402


class T(unittest.TestCase):
    # ── 解析 ──────────────────────────────────────────
    def test_single(self):
        r = router.route('/plan "优化渲染"')
        self.assertTrue(r["activated"])
        self.assertEqual(r["modes"], ["plan"])
        self.assertEqual(r["rest"], "优化渲染")
        self.assertFalse(r["allow_write"])       # plan 拦截写操作
        self.assertTrue(r["needs_approval"])

    def test_stack_all_three(self):
        r = router.route('/plan /team /goal "修复终端表格渲染错位"')
        self.assertEqual(r["modes"], ["plan", "team", "goal"])   # 按优先级
        self.assertEqual(r["rest"], "修复终端表格渲染错位")
        self.assertIn("【计划模式】", r["prompt_extension"])
        self.assertIn("【专家团模式】", r["prompt_extension"])
        self.assertIn("【目标模式】", r["prompt_extension"])

    def test_stack_order_independent(self):
        a = router.route('/goal /plan /team "x"')["modes"]
        self.assertEqual(a, ["plan", "team", "goal"])   # 输入顺序不影响编排

    def test_no_prefix_passthrough(self):
        r = router.route("你好，今天天气怎么样")
        self.assertFalse(r["activated"])
        self.assertEqual(r["modes"], [])
        self.assertTrue(r["allow_write"])        # 默认放行
        self.assertFalse(r["needs_approval"])

    def test_unquote_variants(self):
        self.assertEqual(router.route("/team 直接干活")["rest"], "直接干活")

    # ── 工具拦截 ──────────────────────────────────────
    def test_allow_tool(self):
        self.assertFalse(allow_tool(["plan"], "write_file"))
        self.assertFalse(allow_tool(["plan", "goal"], "edit_file"))  # 取最严
        self.assertTrue(allow_tool(["team", "goal"], "write_file"))
        self.assertTrue(allow_tool([], "write_file"))                # 无模式=默认放行

    # ── 注册表 ────────────────────────────────────────
    def test_builtin_modes(self):
        names = [m["name"] for m in list_modes()]
        self.assertEqual(names, ["plan", "team", "goal"])   # 已按优先级

    # ── 状态持久化 ────────────────────────────────────
    def test_state_roundtrip(self):
        st = mstate.load_mode_state()
        st["modes"] = ["plan", "goal"]
        st["phase"] = "awaiting_approval"
        st["goal"] = "测试目标"
        mstate.save_mode_state(st)
        again = mstate.load_mode_state()
        self.assertEqual(again["modes"], ["plan", "goal"])
        self.assertEqual(again["phase"], "awaiting_approval")
        mstate.reset_mode_state()

    # ── Goal 熔断 ─────────────────────────────────────
    def test_guard_tokens(self):
        st = {"tokens": 999999, "started_at": 0}
        self.assertIn("Token", guard.check(st))

    def test_guard_time(self):
        import time
        st = {"tokens": 0, "started_at": time.time() - 99999, "consec_fails": 0}
        self.assertIn("时间", guard.check(st))

    def test_guard_consec_fails(self):
        st = {"tokens": 0, "consec_fails": 5, "started_at": 0}
        self.assertTrue(guard.check(st))

    def test_guard_safe(self):
        import time
        self.assertEqual(guard.check({"tokens": 1, "consec_fails": 0,
                                      "started_at": time.time()}), "")

    def test_guard_warn(self):
        import time
        w = guard.warn({"tokens": 450000, "started_at": time.time(),
                        "consec_fails": 0})
        self.assertIn("逼近", w)


if __name__ == "__main__":
    unittest.main(verbosity=2)

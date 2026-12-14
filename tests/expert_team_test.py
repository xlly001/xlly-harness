"""Expert Team Mode 测试：拆解 / 协作 / 交叉审查 / 熔断 / 共享上下文压缩。

无需网络与模型：runner 用桩函数注入。
运行：python tests/expert_team_test.py
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# [2026-10-09] 数据目录隔离：专家团现在每跑完一位专家就落盘 team_state.json，
# 不隔离的话跑一次测试就往用户真实 data/ 里塞一份团队进度。
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_team_test_")

from xlly_harness.agents import expert_registry as reg          # noqa: E402
from xlly_harness.agents.shared_context import SharedContext     # noqa: E402
from xlly_harness.agents.team_engine import ExpertTeam, run_team  # noqa: E402


def _stub(reject_forever=False, reject_times=0):
    """构造桩 runner。返回 (spec) -> (tid, text)。"""
    state = {"review": 0}

    def runner(spec):
        role = spec.get("role")
        if role == "architect":
            return "a", "方案：拆成 3 步……风险：X"
        if role == "coder":
            return "c", "已改 file_a.py / file_b.py，自测通过"
        if role == "tester":
            return "t", "PASS，跑了 12 个用例"
        if role == "reviewer":
            state["review"] += 1
            if reject_forever:
                return "r", "打回：代码专家只改了注释，没实现核心逻辑"
            if state["review"] <= reject_times:
                return "r", "打回：测试覆盖不足，重做"
            return "r", "通过：代码与测试对应，无阻塞问题"
        if role == "summarizer":
            return "s", ("【任务结论】\n完成。\n\n【各专家意见摘要】\n"
                         "- 架构师：OK\n- 测试：PASS\n\n【最终实施方案】\n发版。")
        return "g", "ok"

    return runner


class T(unittest.TestCase):
    def test_registry_permissions(self):
        """[2026-10-11 改·能力对齐] 默认放开；锁开着才回到旧的最小权限口径。

        用户定调：专家团成员也是子 Agent，跟主 Agent 一样干活 —— 不该按角色
        锁工具。所以默认断言"都能用"；旧口径（TEAM_ROLE_TOOL_LOCK=True）
        仍然要有用，否则等于把安全开关删了，这里两边都钉。
        """
        from xlly_harness import config as cfg
        old = getattr(cfg, "TEAM_ROLE_TOOL_LOCK", None)
        try:
            cfg.TEAM_ROLE_TOOL_LOCK = False
            # 默认：与主 Agent 同工具面（角色只是分工，不是权限）
            self.assertTrue(reg.is_allowed("tester", "write_file"))
            self.assertTrue(reg.is_allowed("tester", "edit_file"))
            self.assertTrue(reg.is_allowed("coder", "write_file"))
            self.assertTrue(reg.is_allowed("tester", "run_shell"))
            self.assertTrue(reg.is_allowed("coder", "run_team"))
            self.assertTrue(reg.is_allowed("architect", "spawn_subagent"))
            self.assertEqual(reg.effective_hard_deny(), set())
            self.assertIsNone(reg.role_allowed_tools("tester"))

            # 旧口径：角色白名单 + 硬禁名单照旧生效
            cfg.TEAM_ROLE_TOOL_LOCK = True
            self.assertFalse(reg.is_allowed("tester", "write_file"))
            self.assertFalse(reg.is_allowed("tester", "edit_file"))
            self.assertTrue(reg.is_allowed("coder", "write_file"))
            self.assertTrue(reg.is_allowed("tester", "run_shell"))
            # 任何专家都不能递归开团
            self.assertFalse(reg.is_allowed("coder", "run_team"))
            self.assertFalse(reg.is_allowed("architect", "spawn_subagent"))
            self.assertTrue(reg.effective_hard_deny())
            self.assertIsInstance(reg.role_allowed_tools("tester"), list)
        finally:
            if old is None:
                try:
                    delattr(cfg, "TEAM_ROLE_TOOL_LOCK")
                except Exception:
                    pass
            else:
                cfg.TEAM_ROLE_TOOL_LOCK = old

    def test_registry_dynamic_extend(self):
        self.assertTrue(reg.register("designer", label="设计师", prompt="你是设计师"))
        self.assertFalse(reg.register("designer", label="重复", prompt="x"))  # 不覆盖
        self.assertEqual(reg.get_expert("designer")["label"], "设计师")
        reg.unregister("designer")

    def test_shared_context_compress(self):
        sc = SharedContext("目标")
        for i in range(6):
            sc.put("e%d" % i, "x" * 3000, role="coder")
        d = sc.digest(budget=2000)
        self.assertLessEqual(len(d), 2200)      # 压缩后受预算约束
        self.assertIn("团队总目标", d)

    def test_full_pass(self):
        r = run_team("优化渲染逻辑", runner=_stub())
        self.assertEqual(r["status"], "COMPLETED")
        self.assertTrue(r["ok"])
        self.assertIn("【任务结论】", r["report"])
        self.assertIn("【最终实施方案】", r["report"])

    def test_reject_then_pass(self):
        r = run_team("改 bug", runner=_stub(reject_times=1))
        self.assertEqual(r["status"], "COMPLETED")
        self.assertEqual(r["rounds"], 2)        # 第一轮打回，第二轮通过

    def test_circuit_breaker_max_rounds(self):
        # 审查员永远打回 -> 必须在轮次上限内停，不能死循环
        r = run_team("无尽任务", runner=_stub(reject_forever=True))
        self.assertIn(r["status"], ("PAUSED", "FAILED"))
        self.assertLessEqual(r["rounds"], 5)
        self.assertTrue(r["reason"])            # 有中止原因

    def test_circuit_breaker_max_tokens(self):
        r = run_team("烧 token", runner=_stub(reject_forever=True),
                     max_tokens=500)
        self.assertIn(r["status"], ("PAUSED", "FAILED"))

    def test_no_internal_noise_in_report(self):
        r = run_team("任务", runner=_stub())
        # 报告里不该出现内部 run id / 调用栈样式
        for bad in ("tool_call_id", "Traceback", "s1-"):
            self.assertNotIn(bad, r["report"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

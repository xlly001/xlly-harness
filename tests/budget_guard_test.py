# -*- coding: utf-8 -*-
"""L16 预算守卫回归（纯标准库、离线、不依赖真实时间与真实花费）。

运行：
    python -m unittest tests.budget_guard_test -v

覆盖：
  · 四类预算（token / 工具次数 / 墙钟 / 花费）各一例触发；
  · 三层作用域（task / session / global）优先级与跨层取最严；
  · 三档策略行为：warn 继续、degrade 只禁新的高成本工具、hard_stop 中止并
    产出可续跑 checkpoint；
  · 注入时钟下的墙钟判定，以及恢复后不把停机时间算进已用时长；
  · checkpoint 的墙钟是相对秒数，可跨设备迁移（monotonic 起点不同）；
  · 单价缺失：整表缺价 → 花费维度不限制 + 显式 unknown 事件，绝不为 0；
    显式配置 unknown_per_1k_usd 才启用兜底；
  · 配置层 0（不限额）与本模块 0（零额度）通过 limit_from_config 分流；
  · 自检能区分上限 0、「无限制」与「花费维度未启用」；
  · 超限绝不静默（无回调也有事件），回调抛错不吞事件。
"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import budget_guard as BG  # noqa: E402


class FakeClock:
    """可推进的假时钟：测试不睡觉、不读真实时间。"""

    def __init__(self, now=1000.0):
        self.now = float(now)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += float(seconds)


def limit_events(guard):
    """只取「预算越线」事件，过滤缺价上报等旁路事件。"""
    return [ev for ev in guard.events() if ev.get("event") == "budget_limit"]


class FourDimensionsTest(unittest.TestCase):
    """四类预算各一例：确认每一类都能真正触发，而不是只存在于配置里。"""

    def test_tokens_budget_triggers_hard_stop(self):
        guard = BG.BudgetGuard(
            limits={"tokens": {"task": 100}},
            policies={"tokens": {"task": "hard_stop"}},
        )
        guard.begin_task("t1")
        guard.record_tokens(task_id="t1", prompt_tokens=80,
                            completion_tokens=40)
        decision = guard.check(task_id="t1")
        self.assertIs(decision.tier, BG.Tier.HARD_STOP)
        self.assertTrue(decision.must_stop)
        self.assertEqual(decision.trigger.dimension, BG.TOKENS)
        self.assertEqual(decision.trigger.scope, "task")
        self.assertEqual(decision.values["tokens/task"], 120.0)
        self.assertTrue(any(ev["phase"] == "limit"
                            for ev in limit_events(guard)))

    def test_tool_calls_budget_triggers_degrade(self):
        guard = BG.BudgetGuard(
            limits={"tool_calls": {"task": 2}},
            policies={"tool_calls": {"task": "degrade"}},
        )
        guard.record_tool_call(task_id="t1", tool_name="run_shell")
        guard.record_tool_call(task_id="t1", tool_name="write_file")
        decision = guard.check(task_id="t1")
        self.assertIs(decision.tier, BG.Tier.DEGRADE)
        self.assertFalse(decision.must_stop)
        self.assertFalse(decision.allow_new_tool(high_cost=True))
        self.assertTrue(decision.allow_new_tool(high_cost=False))
        self.assertEqual(decision.values["tool_calls/task"], 2.0)

    def test_wall_time_budget_triggers_with_injected_clock(self):
        clock = FakeClock(500.0)
        guard = BG.BudgetGuard(
            limits={"wall_time_s": {"task": 10}},
            policies={"wall_time_s": {"task": "warn"}},
            clock=clock,
        )
        guard.begin_task("t1")
        clock.advance(10)
        decision = guard.check(task_id="t1")
        self.assertIs(decision.tier, BG.Tier.WARN)
        self.assertFalse(decision.must_stop)
        self.assertEqual(decision.values["wall_time_s/task"], 10.0)
        self.assertTrue(decision.trigger.at_limit)

    def test_cost_budget_triggers_hard_stop(self):
        guard = BG.BudgetGuard(
            limits={"cost_usd": {"global": 1.0}},
            policies={"cost_usd": {"global": "hard_stop"}},
            prices=BG.PriceTable(input_per_1k_usd=1.0,
                                 output_per_1k_usd=1.0),
        )
        billed = guard.record_tokens(prompt_tokens=1000,
                                     completion_tokens=1000)
        self.assertAlmostEqual(billed["cost_usd"], 2.0)
        decision = guard.check()
        self.assertIs(decision.tier, BG.Tier.HARD_STOP)
        self.assertEqual(decision.trigger.dimension, BG.COST_USD)
        self.assertAlmostEqual(decision.values["cost_usd/global"], 2.0)


class ScopePriorityTest(unittest.TestCase):
    """三层作用域：任一层触顶即触发该层策略；多层并列取最严。"""

    def test_session_layer_triggers_when_task_still_ok(self):
        guard = BG.BudgetGuard(
            limits={"tokens": {"task": 1000, "session": 50}},
            policies={"tokens": {"task": "hard_stop",
                                 "session": "degrade"}},
        )
        guard.begin_session("s1")
        guard.record_tokens(task_id="t1", session_id="s1", prompt_tokens=60)
        decision = guard.check(task_id="t1", session_id="s1")
        self.assertIs(decision.tier, BG.Tier.DEGRADE)
        self.assertEqual(decision.trigger.scope, "session")
        self.assertLess(decision.values["tokens/task"],
                        decision.limits["tokens/task"])

    def test_global_hard_stop_beats_task_warn(self):
        guard = BG.BudgetGuard(
            limits={"tokens": {"task": 50, "global": 100}},
            policies={"tokens": {"task": "warn", "global": "hard_stop"}},
        )
        guard.record_tokens(task_id="t1", prompt_tokens=120)
        decision = guard.check(task_id="t1")
        self.assertIs(decision.tier, BG.Tier.HARD_STOP)
        self.assertEqual(decision.trigger.scope, "global")
        scopes = {(v.scope, v.tier) for v in decision.violations}
        self.assertIn(("task", BG.Tier.WARN), scopes)
        self.assertIn(("global", BG.Tier.HARD_STOP), scopes)

    def test_same_tier_narrowest_scope_wins(self):
        guard = BG.BudgetGuard(
            limits={"tokens": {"task": 50, "global": 50}},
            policies={"tokens": {"task": "degrade",
                                 "global": "degrade"}},
        )
        guard.record_tokens(task_id="t1", prompt_tokens=60)
        decision = guard.check(task_id="t1")
        self.assertIs(decision.tier, BG.Tier.DEGRADE)
        self.assertEqual(decision.trigger.scope, "task")


class PolicyTierTest(unittest.TestCase):
    """三档策略行为必须互不混淆。"""

    def test_warn_continues_and_invokes_hook(self):
        seen = []
        guard = BG.BudgetGuard(
            limits={"tokens": {"task": 10}},
            policies={"tokens": {"task": "warn"}},
            event_hook=seen.append,
        )
        guard.record_tokens(task_id="t1", prompt_tokens=10)
        decision = guard.check(task_id="t1")
        self.assertIs(decision.tier, BG.Tier.WARN)
        self.assertFalse(decision.must_stop)
        self.assertTrue(decision.allow_finish_current_step)
        self.assertTrue(decision.allow_new_tool(high_cost=True))
        self.assertTrue(seen)
        self.assertEqual(seen[-1]["tier"], "warn")
        self.assertEqual(seen[-1]["phase"], "limit")

    def test_degrade_blocks_only_new_high_cost_tools(self):
        guard = BG.BudgetGuard(
            limits={"tool_calls": {"task": 1}},
            policies={"tool_calls": {"task": "degrade"}},
        )
        guard.record_tool_call(task_id="t1")
        decision = guard.check(task_id="t1")
        self.assertIs(decision.tier, BG.Tier.DEGRADE)
        self.assertFalse(decision.must_stop)
        self.assertTrue(decision.allow_finish_current_step)
        self.assertFalse(decision.allow_new_tool(high_cost=True))
        self.assertTrue(decision.allow_new_tool(high_cost=False))
        self.assertIsNone(decision.checkpoint)
        self.assertEqual(len(limit_events(guard)), 1)

    def test_hard_stop_yields_resumable_checkpoint(self):
        guard = BG.BudgetGuard(
            limits={"tokens": {"task": 100}},
            policies={"tokens": {"task": "hard_stop"}},
        )
        guard.begin_task("t1")
        guard.record_tokens(task_id="t1", prompt_tokens=120)
        decision = guard.check(task_id="t1")
        self.assertIs(decision.tier, BG.Tier.HARD_STOP)
        self.assertFalse(decision.allow_finish_current_step)
        self.assertFalse(decision.allow_new_tool(high_cost=False))
        checkpoint = decision.checkpoint
        self.assertIsNotNone(checkpoint)
        self.assertTrue(checkpoint["resumable"])
        json.dumps(checkpoint)  # 纯 JSON，可直接落盘/跨设备
        resumed = BG.BudgetGuard.resume(checkpoint, clock=FakeClock())
        again = resumed.check(task_id="t1")
        self.assertIs(again.tier, BG.Tier.HARD_STOP)
        self.assertEqual(again.values["tokens/task"], 120.0)


class WallClockTest(unittest.TestCase):
    """墙钟只认注入时钟：不 sleep，也不把恢复期间的停机时间算进去。"""

    def test_wall_time_is_exactly_driven_by_clock(self):
        clock = FakeClock(100.0)
        guard = BG.BudgetGuard(
            limits={"wall_time_s": {"task": 10}},
            policies={"wall_time_s": {"task": "hard_stop"}},
            clock=clock,
        )
        guard.begin_task("t1")
        clock.advance(9.5)
        first = guard.check(task_id="t1")
        self.assertIs(first.tier, BG.Tier.WARN)  # 95%：提前预警
        self.assertAlmostEqual(first.values["wall_time_s/task"], 9.5)
        clock.advance(0.5)
        second = guard.check(task_id="t1")
        self.assertIs(second.tier, BG.Tier.HARD_STOP)
        self.assertAlmostEqual(second.values["wall_time_s/task"], 10.0)

    def test_resume_does_not_count_downtime(self):
        clock = FakeClock(200.0)
        guard = BG.BudgetGuard(
            limits={"wall_time_s": {"task": 10}},
            policies={"wall_time_s": {"task": "hard_stop"}},
            clock=clock,
        )
        guard.begin_task("t1")
        clock.advance(8)
        guard.check(task_id="t1")
        checkpoint = guard.checkpoint(task_id="t1")
        later = FakeClock(99999.0)
        resumed = BG.BudgetGuard.resume(checkpoint, clock=later)
        decision = resumed.check(task_id="t1")
        self.assertAlmostEqual(decision.values["wall_time_s/task"], 8.0)


class CrossDeviceCheckpointTest(unittest.TestCase):
    """裁决 3：checkpoint 的墙钟是相对秒数，不是绝对 monotonic 时刻。"""

    def test_checkpoint_declares_relative_seconds(self):
        clock = FakeClock(1000.0)
        guard = BG.BudgetGuard(
            limits={"wall_time_s": {"task": 60}},
            clock=clock,
        )
        guard.begin_task("t1")
        clock.advance(8)
        checkpoint = guard.checkpoint(task_id="t1")
        self.assertEqual(checkpoint["wall_time_unit"], "relative_seconds")
        task_wall = [row for row in checkpoint["wall"]
                     if row["scope"] == "task" and row["key"] == "t1"][0]
        self.assertAlmostEqual(task_wall["elapsed"], 8.0)

    def test_elapsed_survives_device_migration(self):
        """设备 A 已跑 8 秒；迁到起点完全不同的设备 B 后仍是 8 秒。"""
        device_a = FakeClock(1000.0)
        guard = BG.BudgetGuard(
            limits={"wall_time_s": {"task": 60}},
            clock=device_a,
        )
        guard.begin_task("t1")
        device_a.advance(8)
        checkpoint = guard.checkpoint(task_id="t1")

        # 设备 B 的 monotonic 起点是 5_000_000，与 A 毫无可比性。
        device_b = FakeClock(5_000_000.0)
        resumed = BG.BudgetGuard.resume(checkpoint, clock=device_b)
        first = resumed.check(task_id="t1")
        self.assertAlmostEqual(first.values["wall_time_s/task"], 8.0)
        device_b.advance(2)
        second = resumed.check(task_id="t1")
        self.assertAlmostEqual(second.values["wall_time_s/task"], 10.0)
        # 10/60 远低于预警阈值：迁移本身不产生任何越线事件。
        self.assertEqual(limit_events(resumed), [])

    def test_absolute_wall_time_unit_is_rejected(self):
        checkpoint = {
            "schema": BG.CHECKPOINT_SCHEMA,
            "version": BG.CHECKPOINT_VERSION,
            "wall_time_unit": "absolute_monotonic",
            "wall": [],
        }
        with self.assertRaises(BG.BudgetConfigError):
            BG.BudgetGuard.resume(checkpoint)


class MissingPriceTest(unittest.TestCase):
    """缺价不得等价于 0 单价，也不得内置会误杀正常使用的兜底价。"""

    def test_default_price_table_has_no_builtin_fallback(self):
        """裁决 1：代码不得自带兜底单价（1.0 USD/千 token 高估 60–300 倍）。"""
        table = BG.PriceTable()
        self.assertIsNone(table.unknown_per_1k_usd)
        self.assertFalse(table.can_price())
        self.assertFalse(hasattr(BG, "UNKNOWN_PRICE_PER_1K_USD"))

    def test_whole_table_missing_disables_cost_dimension(self):
        """整表缺价 → 花费维度不限制、cost_usd=unknown、必须发事件且自检明示。"""
        guard = BG.BudgetGuard(
            limits={"cost_usd": {"global": 0.001}},
            policies={"cost_usd": {"global": "hard_stop"}},
        )
        billed = guard.record_tokens(prompt_tokens=10, completion_tokens=0)
        self.assertIsNone(billed["cost_usd"])
        self.assertEqual(set(billed["unknown_prices"]), {"input", "output"})
        decision = guard.check()
        # 不是 hard_stop：缺价不允许把正常使用判死。
        self.assertIs(decision.tier, BG.Tier.OK)
        # 未测 ≠ 测了为 0：values 里必须缺席，disabled_dimensions 里必须出现。
        self.assertNotIn("cost_usd/global", decision.values)
        self.assertIn("cost_usd", decision.disabled_dimensions)
        self.assertIn("花费维度未测", decision.summary)
        # disabled_dimensions 装维度名，不装 values 的键：两个命名空间严格分离。
        self.assertNotIn("cost_usd/global", decision.disabled_dimensions)
        self.assertIn(decision.disabled_dimensions[0], BG.DIMENSIONS)
        self.assertEqual(set(decision.disabled_dimensions) & set(decision.values),
                         set())
        # 诊断串里不许出现 "None" / "unknown" 这类占位字面量。
        self.assertNotIn("None", decision.summary)
        self.assertNotIn("unknown", decision.summary)
        unknown = [ev for ev in guard.events()
                   if ev.get("event") == "price_unknown"]
        self.assertEqual(len(unknown), 1)
        self.assertEqual(unknown[0]["sides"], ["input", "output"])
        self.assertEqual(unknown[0]["cost_dimension"], "disabled")
        self.assertEqual(unknown[0]["policy"], "disabled_no_price")
        self.assertEqual(unknown[0]["unit_price_per_1k_usd"], {})
        report = guard.self_check()
        self.assertFalse(report.cost_enabled)
        self.assertIn("花费维度未启用（缺单价）", report.render())
        row = [r for r in report.rows
               if r["dimension"] == BG.COST_USD and r["scope"] == "global"][0]
        self.assertIsNone(row["value"])  # 未测，不是 0，也不是字符串
        self.assertAlmostEqual(row["limit"], 0.001)
        self.assertIsNone(row["remaining"])  # 未启用 ≠ 余量 0
        self.assertEqual(row["tier"], "disabled")

    def test_explicit_unknown_price_enables_cost_dimension(self):
        """只有用户显式给 unknown_per_1k_usd 时才启用「未知即最贵」。"""
        prices = BG.PriceTable(unknown_per_1k_usd=0.002)
        self.assertTrue(prices.can_price())
        guard = BG.BudgetGuard(
            limits={"cost_usd": {"global": 0.001}},
            prices=prices,
        )
        billed = guard.record_tokens(prompt_tokens=1000)
        self.assertAlmostEqual(billed["cost_usd"], 0.002)
        decision = guard.check()
        self.assertIs(decision.tier, BG.Tier.HARD_STOP)
        # 正向对照：显式兜底单价后，花费维度恢复为「已测」。
        self.assertEqual(decision.disabled_dimensions, ())
        self.assertIn("cost_usd/global", decision.values)
        self.assertAlmostEqual(decision.values["cost_usd/global"], 0.002)
        self.assertNotIn("花费维度未测", decision.summary)
        event = [ev for ev in guard.events()
                 if ev.get("event") == "price_unknown"][0]
        self.assertEqual(event["cost_dimension"], "estimated")
        self.assertEqual(event["policy"], "unknown_is_most_expensive")
        self.assertGreater(event["unit_price_per_1k_usd"]["input"], 0.0)
        self.assertTrue(guard.self_check().cost_enabled)

    def test_partial_table_uses_most_expensive_known(self):
        prices = BG.PriceTable(input_per_1k_usd=0.5, output_per_1k_usd=None)
        self.assertTrue(prices.can_price())
        billed = BG.BudgetGuard(prices=prices).record_tokens(
            prompt_tokens=0, completion_tokens=1000)
        self.assertAlmostEqual(billed["cost_usd"], 0.5)
        self.assertEqual(billed["unknown_prices"], ["output"])

    def test_explicit_prices_are_exact(self):
        prices = BG.PriceTable(input_per_1k_usd=0.002,
                               output_per_1k_usd=0.008)
        billed = BG.BudgetGuard(prices=prices).record_tokens(
            prompt_tokens=1000, completion_tokens=500)
        self.assertAlmostEqual(billed["cost_usd"], 0.006)
        self.assertEqual(billed["unknown_prices"], [])

    def test_zero_unknown_price_is_rejected(self):
        with self.assertRaises(BG.BudgetConfigError):
            BG.PriceTable(unknown_per_1k_usd=0)
        with self.assertRaises(BG.BudgetConfigError):
            BG.PriceTable(input_per_1k_usd=-1)

    def test_zero_usage_does_not_emit_price_noise(self):
        guard = BG.BudgetGuard()
        billed = guard.record_tokens(prompt_tokens=0, completion_tokens=0)
        self.assertEqual(billed["tokens"], 0.0)
        self.assertEqual(guard.events(), [])

    def test_self_check_reports_unknown_price_sides(self):
        guard = BG.BudgetGuard()
        guard.record_tokens(prompt_tokens=5)
        report = guard.self_check()
        self.assertEqual(report.unknown_price_sides, ("input", "output"))
        self.assertIn("缺价侧=input, output", report.render())
        self.assertIn("花费维度未启用（缺单价）", report.render())

    def test_recorded_cost_works_without_prices(self):
        """外部回填的花费不依赖单价：有计数就继续评估花费上限。"""
        guard = BG.BudgetGuard(
            limits={"cost_usd": {"global": 1.0}},
            policies={"cost_usd": {"global": "hard_stop"}},
        )
        guard.record_cost(usd=1.5)
        decision = guard.check()
        self.assertIs(decision.tier, BG.Tier.HARD_STOP)
        self.assertAlmostEqual(decision.values["cost_usd/global"], 1.5)


class ConfigZeroMappingTest(unittest.TestCase):
    """裁决 2：配置层 0（不限额）与本模块 0（零额度）必须分流。"""

    def test_config_zero_means_unlimited(self):
        self.assertIsNone(BG.limit_from_config(0))

    def test_config_none_and_infinity_mean_unlimited(self):
        for value in (None, "unlimited", "none", "inf", float("inf")):
            self.assertIsNone(BG.limit_from_config(value), value)

    def test_config_negative_means_unlimited_per_project_semantics(self):
        # 项目口径 daily_usd <= 0 = 未设预算；不得翻译成零额度。
        self.assertIsNone(BG.limit_from_config(-1))
        self.assertIsNone(BG.limit_from_config(-0.01))

    def test_config_positive_is_kept(self):
        self.assertEqual(BG.limit_from_config(10), 10.0)
        self.assertEqual(BG.limit_from_config("2.5"), 2.5)

    def test_config_bad_values_rejected(self):
        for value in (True, False, float("nan"), object(), "ten"):
            with self.assertRaises(BG.BudgetConfigError):
                BG.limit_from_config(value)

    def test_bool_is_rejected_not_coerced_to_one(self):
        """bool 是 int 子类；不拦就会把 True 悄悄变成上限 1。"""
        with self.assertRaises(BG.BudgetConfigError):
            BG.limit_from_config(True)
        with self.assertRaises(BG.BudgetConfigError):
            BG.limit_from_config(False)
        self.assertEqual(BG.limit_from_config(1), 1.0)

    def test_zero_float_and_negative_zero_mean_unlimited(self):
        # -0.0 与 0.0 数值相等且都属于「未设预算」，不得翻译成零额度。
        self.assertIsNone(BG.limit_from_config(0.0))
        self.assertIsNone(BG.limit_from_config(-0.0))

    def test_direct_zero_limit_is_zero_quota(self):
        """与本模块相反：直接构造 limits 的 0 是零额度，立即触发。"""
        guard = BG.BudgetGuard(
            limits={"tokens": {"task": 0}},
            policies={"tokens": {"task": "hard_stop"}},
        )
        decision = guard.check(task_id="t1")
        self.assertIs(decision.tier, BG.Tier.HARD_STOP)
        self.assertEqual(decision.trigger.dimension, BG.TOKENS)
        self.assertEqual(decision.values["tokens/task"], 0.0)
        self.assertEqual(decision.limits["tokens/task"], 0.0)

    def test_mapping_result_never_triggers_zero_quota(self):
        guard = BG.BudgetGuard(
            limits={"cost_usd": {"global": BG.limit_from_config(0)}},
        )
        guard.record_tokens(prompt_tokens=10 ** 6)
        decision = guard.check()
        self.assertIs(decision.tier, BG.Tier.OK)
        # 只读 tier 不是证据：缺价时花费维度未测，必须同时看 disabled_dimensions。
        self.assertIn(BG.COST_USD, decision.disabled_dimensions)
        row = [r for r in guard.self_check().rows
               if r["dimension"] == BG.COST_USD and r["scope"] == "global"][0]
        self.assertEqual(row["limit_label"], BG.UNLIMITED_LABEL)


class ModuleContractTest(unittest.TestCase):
    """裁决 2/4：docstring 首行必须同时声明「无生产调用方」与「0 语义相反」。"""

    def test_docstring_first_line_states_two_warnings(self):
        first = (BG.__doc__ or "").splitlines()[0]
        self.assertIn("本模块当前无生产调用方，仅测试覆盖", first)
        self.assertIn("本模块的 0 ≠ 配置层的 0", first)

    def test_module_docstring_declares_summary_is_log_only(self):
        """裁决①：summary 只进日志/诊断、永不渲染，这条口径必须写在文档里。"""
        doc = BG.__doc__ or ""
        self.assertIn("只进日志/诊断，永不渲染", doc)
        self.assertIn("不走 i18n", doc)

    def test_decision_docstring_marks_tier_as_insufficient(self):
        """裁决②：BudgetDecision 首部必须写明只读 tier 不是证据。"""
        doc = BG.BudgetDecision.__doc__ or ""
        self.assertIn("只读 ``tier`` 不是证据", doc)
        # 裁决③：字段语义写死在 docstring 里，防止两个命名空间混用。
        self.assertIn("维度名", doc)
        self.assertIn("``values`` 的键", doc)

    def test_render_is_developer_diagnostic_not_ui(self):
        """本轮：render()/_fmt_used() 只面向开发者诊断，上屏前必须先换 t() key。"""
        used = BG._fmt_used.__doc__ or ""
        self.assertIn("仅面向开发者诊断", used)
        self.assertIn("budget.dimension.untested", used)
        render = BG.BudgetSelfCheck.render.__doc__ or ""
        self.assertIn("仅面向开发者诊断", render)
        self.assertIn("budget.dimension.untested", render)


class RenderNoneValueTest(unittest.TestCase):
    """裁决④：value=None 走渲染函数不得抛 TypeError，且只能印「未测」。"""

    def test_self_check_render_handles_none_value(self):
        guard = BG.BudgetGuard(limits={"cost_usd": {"global": 1.0}})
        guard.record_tokens(prompt_tokens=10)
        report = guard.self_check()
        row = [r for r in report.rows
               if r["dimension"] == BG.COST_USD and r["scope"] == "global"][0]
        self.assertIsNone(row["value"])
        out = report.render()
        self.assertIn("未测", out)
        self.assertNotIn("None", out)

    def test_none_value_without_disabled_flag_does_not_raise(self):
        """即使没打 cost_disabled 标记，value=None 也只能渲染成「未测」。"""
        report = BG.BudgetSelfCheck(rows=({
            "dimension": BG.TOKENS,
            "scope": "global",
            "key": "global",
            "value": None,
            "limit": 100.0,
            "limit_label": "100",
            "remaining": 0.0,
            "ratio": 0.0,
            "tier": "ok",
            "unlimited": False,
        },))
        out = report.render()
        self.assertIn("当前=未测", out)
        self.assertNotIn("None", out)

    def test_summary_never_contains_none_literal(self):
        decision = BG.BudgetGuard().check()
        self.assertIn("花费维度未测", decision.summary)
        self.assertNotIn("None", decision.summary)
        self.assertNotIn("unknown", decision.summary)


class SelfCheckTest(unittest.TestCase):
    """自检的核心信息量：0 与「无限制」必须一眼可分。"""

    def test_zero_and_unlimited_are_distinguishable(self):
        guard = BG.BudgetGuard(limits={"tokens": {"task": 100,
                                                  "session": None,
                                                  "global": 0}})
        report = guard.self_check(task_id="t1", session_id="s1")
        rows = {(row["dimension"], row["scope"]): row
                for row in report.rows}
        self.assertEqual(rows[("tokens", "task")]["limit_label"], "100")
        self.assertFalse(rows[("tokens", "task")]["unlimited"])
        self.assertIsNone(rows[("tokens", "session")]["limit"])
        self.assertEqual(rows[("tokens", "session")]["limit_label"],
                         BG.UNLIMITED_LABEL)
        self.assertIsNone(rows[("tokens", "session")]["remaining"])
        self.assertTrue(rows[("tokens", "session")]["unlimited"])
        self.assertEqual(rows[("tokens", "global")]["limit"], 0.0)
        self.assertEqual(rows[("tokens", "global")]["limit_label"], "0")
        self.assertFalse(rows[("tokens", "global")]["unlimited"])
        self.assertEqual(rows[("tokens", "global")]["remaining"], 0.0)
        self.assertEqual(rows[("tokens", "global")]["tier"], "hard_stop")
        text = report.render()
        self.assertIn("上限=无限制", text)
        self.assertIn("上限=0", text)
        self.assertNotIn("None", text)

    def test_unlimited_never_triggers_even_at_huge_usage(self):
        guard = BG.BudgetGuard()
        guard.record_tokens(task_id="t1", prompt_tokens=10 ** 9)
        decision = guard.check(task_id="t1")
        self.assertIs(decision.tier, BG.Tier.OK)
        self.assertIn(BG.COST_USD, decision.disabled_dimensions)
        self.assertEqual(limit_events(guard), [])
        row = [r for r in guard.self_check(task_id="t1").rows
               if r["dimension"] == BG.TOKENS and r["scope"] == "task"][0]
        self.assertEqual(row["limit_label"], BG.UNLIMITED_LABEL)
        self.assertEqual(row["value"], float(10 ** 9))

    def test_self_check_declares_skipped_scopes(self):
        guard = BG.BudgetGuard()
        partial = guard.self_check(task_id="t1")
        self.assertEqual(partial.skipped_scopes, ("session",))
        self.assertIn("[skipped]", partial.render())
        self.assertIn("未提供 session 标识", partial.render())
        full = guard.self_check(task_id="t1", session_id="s1")
        self.assertEqual(full.skipped_scopes, ())
        self.assertNotIn("[skipped]", full.render())


class NeverSilentTest(unittest.TestCase):
    """「超限至少一条事件」不能依赖调用方注入回调。"""

    def test_warn_stage_emits_event_without_hook(self):
        guard = BG.BudgetGuard(
            limits={"tokens": {"task": 100}},
            policies={"tokens": {"task": "hard_stop"}},
        )
        guard.record_tokens(task_id="t1", prompt_tokens=85)
        decision = guard.check(task_id="t1")
        self.assertIs(decision.tier, BG.Tier.WARN)
        self.assertEqual([ev["phase"] for ev in limit_events(guard)], ["warn"])

    def test_limit_event_not_swallowed_by_earlier_warn(self):
        guard = BG.BudgetGuard(
            limits={"tokens": {"task": 100}},
            policies={"tokens": {"task": "hard_stop"}},
        )
        guard.record_tokens(task_id="t1", prompt_tokens=85)
        guard.check(task_id="t1")
        guard.record_tokens(task_id="t1", prompt_tokens=20)
        decision = guard.check(task_id="t1")
        self.assertIs(decision.tier, BG.Tier.HARD_STOP)
        self.assertEqual([ev["phase"] for ev in limit_events(guard)],
                         ["warn", "limit"])

    def test_hook_exception_does_not_swallow_event(self):
        def boom(_event):
            raise RuntimeError("hook-boom")

        guard = BG.BudgetGuard(
            limits={"tokens": {"task": 10}},
            policies={"tokens": {"task": "hard_stop"}},
            event_hook=boom,
        )
        guard.record_tokens(task_id="t1", prompt_tokens=10)
        decision = guard.check(task_id="t1")
        self.assertIs(decision.tier, BG.Tier.HARD_STOP)
        # 每条事件都尝试过回调，回调全抛错 => 错误计数与内部事件账本相等。
        self.assertEqual(guard.hook_errors, len(guard.events()))
        self.assertGreater(guard.hook_errors, 0)
        self.assertEqual(len(limit_events(guard)), 1)

    def test_repeated_checks_do_not_duplicate_same_event(self):
        guard = BG.BudgetGuard(
            limits={"tokens": {"task": 10}},
            policies={"tokens": {"task": "hard_stop"}},
        )
        guard.record_tokens(task_id="t1", prompt_tokens=20)
        guard.check(task_id="t1")
        guard.check(task_id="t1")
        guard.check(task_id="t1")
        self.assertEqual(len(limit_events(guard)), 1)


class ResetTest(unittest.TestCase):
    """reset 只清被点名的层：清任务不能顺手把全局计数抹掉。"""

    def test_reset_task_does_not_clear_global(self):
        guard = BG.BudgetGuard(
            limits={"tokens": {"task": 100, "global": 100}},
        )
        guard.record_tokens(task_id="t1", prompt_tokens=30)
        guard.reset(task_id="t1")
        decision = guard.check(task_id="t1")
        self.assertEqual(decision.values["tokens/task"], 0.0)
        self.assertEqual(decision.values["tokens/global"], 30.0)

    def test_reset_without_ids_clears_global(self):
        guard = BG.BudgetGuard()
        guard.record_tokens(prompt_tokens=7)
        guard.reset()
        self.assertEqual(guard.check().values["tokens/global"], 0.0)

    def test_reset_allows_same_threshold_to_emit_again(self):
        guard = BG.BudgetGuard(
            limits={"tokens": {"task": 10}},
            policies={"tokens": {"task": "hard_stop"}},
        )
        guard.record_tokens(task_id="t1", prompt_tokens=10)
        guard.check(task_id="t1")
        guard.reset(task_id="t1")
        guard.record_tokens(task_id="t1", prompt_tokens=10)
        guard.check(task_id="t1")
        self.assertEqual(len(limit_events(guard)), 2)


class InjectionTest(unittest.TestCase):
    """计数累计器必须可替换：守卫只依赖 get/add，不依赖具体存储。"""

    def test_custom_counter_receives_and_reports(self):
        class SpyCounters:
            def __init__(self):
                self.data = {}

            def get(self, scope, key, dimension):
                return self.data.get((scope, key, dimension), 0.0)

            def add(self, scope, key, dimension, amount):
                slot = (scope, key, dimension)
                self.data[slot] = self.data.get(slot, 0.0) + float(amount)
                return self.data[slot]

        spy = SpyCounters()
        guard = BG.BudgetGuard(
            limits={"tokens": {"task": 100}},
            counters=spy,
        )
        guard.record_tokens(task_id="t1", prompt_tokens=40)
        self.assertEqual(spy.data[("task", "t1", BG.TOKENS)], 40.0)
        decision = guard.check(task_id="t1")
        self.assertEqual(decision.values["tokens/task"], 40.0)
        self.assertIs(decision.tier, BG.Tier.OK)
        self.assertIn(BG.COST_USD, decision.disabled_dimensions)


class ConfigValidationTest(unittest.TestCase):
    """坏配置显式报错，不退化成「无限跑」。"""

    def test_bad_limits_rejected(self):
        for limits in ({"tokens": {"task": -1}},
                       {"nope": {"task": 1}},
                       {"tokens": {"galaxy": 1}}):
            with self.assertRaises(BG.BudgetConfigError):
                BG.BudgetGuard(limits=limits)

    def test_bad_policy_and_ratio_rejected(self):
        with self.assertRaises(BG.BudgetConfigError):
            BG.BudgetGuard(policies={"tokens": {"task": "ignore"}})
        with self.assertRaises(BG.BudgetConfigError):
            BG.BudgetGuard(warn_ratio=1.0)

    def test_bad_checkpoint_rejected(self):
        with self.assertRaises(BG.BudgetConfigError):
            BG.BudgetGuard.resume({"schema": "other", "version": 1})
        with self.assertRaises(BG.BudgetConfigError):
            BG.BudgetGuard.resume({
                "schema": BG.CHECKPOINT_SCHEMA,
                "version": BG.CHECKPOINT_VERSION + 1,
            })

    def test_bad_counters_and_amounts_rejected(self):
        with self.assertRaises(TypeError):
            BG.BudgetGuard(counters=object())
        guard = BG.BudgetGuard()
        with self.assertRaises(BG.BudgetConfigError):
            guard.record_tokens(prompt_tokens=-1)
        with self.assertRaises(BG.BudgetConfigError):
            guard.begin_task("")


if __name__ == "__main__":
    unittest.main(verbosity=2)

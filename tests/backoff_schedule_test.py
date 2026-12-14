# -*- coding: utf-8 -*-
"""``core/backoff_schedule.py`` 回归（纯标准库）。

运行：
    cd xlly-harness
    python -m unittest tests.backoff_schedule_test -v
    python tests/backoff_schedule_test.py
    python -O -m unittest tests.backoff_schedule_test -v

[2026-11-10 迁移] 原住 `xlly_harness/tests/`（run_quick 只扫仓库根 `tests/`，
住包内等于「写了没人跑」）。迁出后补 `_testpath` 引导：`python tests/x.py` 时
`sys.path[0]` 是 `tests/`，不含仓库根，只有 `-m unittest` 才能 import 到
`xlly_harness` —— 少了这段，登记进 run_quick 必红。

覆盖契约的七条：
  1. 纯函数：命名空间无 ``time`` / ``asyncio`` / ``sleep``，AST 无这两个 import、
     无 ``/`` 真除法、无浮点字面量、无 ``round()`` / 内置 ``hash()`` 调用；
  2. 整数退避：30 次迭代与手算整数表逐项相等，``factor`` 为有理数，结果恒为 ``int``；
  3. 抖动确定性：同参数两次逐值相同、``key`` / ``seed`` 改变会改变抖动，
     并用 AST 断言「不调用 ``hash()``」替代跨进程验证——理由见
     :meth:`PurityTest.test_jitter_never_uses_builtin_hash` 的说明；
  4. 熔断三态与 ``threshold`` / ``cooldown_ms`` 必须显式、``threshold=0`` 的语义；
  5. 与 ``idempotency_ledger`` 的边界写进 docstring（按源码文本断言，``-O`` 下仍有效）；
  6. 状态机可回放：三组手写期望表逐项相等（全成功 / 连续失败开断 / 半开探测成功闭合），
     另加半开探测失败重开一组；
  7. i18n 10 语种齐全、占位符跨语种一致、辅助函数首参不叫 ``key``。
"""
import ast
import inspect
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401  —— 导入即把仓库根放进 sys.path

from xlly_harness.core import backoff_schedule as bs  # noqa: E402

SOURCE_PATH = os.path.abspath(bs.__file__)
LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")


def _source():
    with open(SOURCE_PATH, "r", encoding="utf-8") as handle:
        return handle.read()


def cfg(**over):
    """基准配置：100ms 起、因子 3/2、上限 10^12、阈值 3、冷却 1s、无抖动。"""
    base = dict(base_ms=100, factor_num=3, factor_den=2, cap_ms=10 ** 12,
                threshold=3, cooldown_ms=1000)
    base.update(over)
    return bs.ScheduleConfig(**base)


class PurityTest(unittest.TestCase):
    """契约 1、3：纯函数与确定性抖动（不碰时间、不用内置 hash）。"""

    def test_namespace_has_no_time_or_asyncio(self):
        for name in ("time", "asyncio", "sleep", "monotonic"):
            self.assertNotIn(name, dir(bs))

    def test_ast_imports_exclude_time_and_asyncio(self):
        tree = ast.parse(_source())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imported.add(node.module.split(".")[0])
        self.assertEqual(set(), imported & {"time", "asyncio"})

    def test_ast_has_no_true_division(self):
        tree = ast.parse(_source())
        for node in ast.walk(tree):
            if isinstance(node, ast.BinOp):
                self.assertNotIsInstance(
                    node.op, ast.Div, "不允许真除法（会引入浮点）")

    def test_ast_has_no_float_literal(self):
        tree = ast.parse(_source())
        floats = [node.value for node in ast.walk(tree)
                  if isinstance(node, ast.Constant)
                  and isinstance(node.value, float)]
        self.assertEqual([], floats)

    def test_ast_has_no_round_or_builtin_hash_call(self):
        tree = ast.parse(_source())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotIn(node.func.id, ("round", "hash"))

    def test_jitter_never_uses_builtin_hash(self):
        """用「不调用 ``hash()``」的 AST 断言替代跨进程 ``PYTHONHASHSEED`` 对照。

        理由：内置 ``hash()`` 对 ``str`` 的盐值由 ``PYTHONHASHSEED`` 决定，跨进程
        才能观察到差异；而本机并行期起子进程带自定义环境变量属于额外不稳定因素
        （便携运行时、编码、PATH 都可能干扰）。源码层面「一次都没调用 ``hash()``」
        是比抽两三个种子更强的证据：没有调用点，就不可能受盐值影响。
        """
        tree = ast.parse(_source())
        called = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                called.add(node.func.id)
        self.assertNotIn("hash", called)

    def test_no_sleep_call(self):
        tree = ast.parse(_source())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                self.assertNotEqual("sleep", node.func.attr)


class BackoffTest(unittest.TestCase):
    """契约 2：整数退避与有理数因子。"""

    #: 手算整数表：``100 * 3**(n-1) // 2**(n-1)``，n = 1..30。
    #: 第 30 项：100 * 68630377364883 // 536870912 = 12783403（整数算术，非浮点）。
    HAND = [
        100, 150, 225, 337, 506, 759, 1139, 1708, 2562, 3844,
        5766, 8649, 12974, 19461, 29192, 43789, 65684, 98526, 147789, 221683,
        332525, 498788, 748182, 1122274, 1683411, 2525116, 3787675, 5681512,
        8522269, 12783403,
    ]

    def test_thirty_iterations_match_hand_table(self):
        config = cfg(cap_ms=10 ** 12)
        got = [bs.raw_delay_ms(n, config) for n in range(1, 31)]
        self.assertEqual(self.HAND, got)

    def test_each_value_is_int_not_float(self):
        config = cfg()
        for n in range(1, 31):
            value = bs.raw_delay_ms(n, config)
            self.assertIsInstance(value, int)
            self.assertNotIsInstance(value, bool)

    def test_first_attempt_is_base(self):
        self.assertEqual(100, bs.raw_delay_ms(1, cfg()))

    def test_cap_clamps(self):
        config = cfg(cap_ms=1000)
        self.assertEqual(506, bs.raw_delay_ms(5, config))
        self.assertEqual(1000, bs.raw_delay_ms(8, config))
        self.assertEqual(1000, bs.raw_delay_ms(30, config))

    def test_cap_zero_means_never_wait(self):
        self.assertEqual(0, bs.raw_delay_ms(5, cfg(cap_ms=0)))

    def test_factor_one_is_constant(self):
        config = cfg(factor_num=7, factor_den=7)
        self.assertEqual([100, 100, 100], [bs.raw_delay_ms(n, config)
                                           for n in (1, 5, 30)])

    def test_invalid_attempt_raises(self):
        for bad in (0, -1, True, 1.0, "1", None):
            with self.assertRaises(bs.BackoffAttemptError):
                bs.raw_delay_ms(bad, cfg())

    def test_attempt_above_hard_limit_raises(self):
        """``MAX_ATTEMPT`` 拦截超线性大整数幂的耗时悬崖（实测见模块 docstring）。"""
        self.assertEqual(10000, bs.MAX_ATTEMPT)
        self.assertIsInstance(bs.raw_delay_ms(bs.MAX_ATTEMPT, cfg()), int)
        with self.assertRaises(bs.BackoffAttemptError):
            bs.raw_delay_ms(bs.MAX_ATTEMPT + 1, cfg())

    def test_base_and_cap_zero_are_different_numbers(self):
        """``cap=0`` 是「禁止等待」：任意次都是 0；``base`` 是首次退避，不可为 0。"""
        capped = cfg(base_ms=1000, cap_ms=0)
        normal = cfg(base_ms=1, cap_ms=1000, factor_num=2, factor_den=1)
        self.assertEqual([0, 0], [bs.raw_delay_ms(n, capped) for n in (1, 3)])
        self.assertEqual([1, 4], [bs.raw_delay_ms(n, normal) for n in (1, 3)])
        with self.assertRaises(bs.BackoffConfigError):
            cfg(base_ms=0, cap_ms=1000)

    def test_base_zero_error_points_to_cap(self):
        """``base=0`` 必须报错并指路到 ``cap=0``，否则调用方会去调错的旋钮。"""
        with self.assertRaises(bs.BackoffConfigError) as caught:
            cfg(base_ms=0, cap_ms=1000)
        self.assertIn("cap_ms=0", str(caught.exception))

    def test_base_zero_float_still_reports_integer_error(self):
        with self.assertRaises(bs.BackoffConfigError) as caught:
            cfg(base_ms=0.0, cap_ms=1000)
        self.assertIn("integer", str(caught.exception))


class JitterTest(unittest.TestCase):
    """契约 3：抖动由 (seed, attempt, key) 决定。"""

    def test_same_inputs_same_values(self):
        config = cfg(jitter_num=1, jitter_den=4)
        first = [bs.delay_ms(n, 42, "tool.llm", config) for n in range(1, 11)]
        second = [bs.delay_ms(n, 42, "tool.llm", config) for n in range(1, 11)]
        self.assertEqual(first, second)

    def test_key_changes_jitter(self):
        config = cfg(jitter_num=1, jitter_den=4)
        left = [bs.delay_ms(n, 42, "tool.a", config) for n in range(1, 9)]
        right = [bs.delay_ms(n, 42, "tool.b", config) for n in range(1, 9)]
        self.assertNotEqual(left, right)

    def test_seed_changes_jitter(self):
        config = cfg(jitter_num=1, jitter_den=4)
        left = [bs.delay_ms(n, 1, "k", config) for n in range(1, 9)]
        right = [bs.delay_ms(n, 2, "k", config) for n in range(1, 9)]
        self.assertNotEqual(left, right)

    def test_delay_stays_inside_jitter_band(self):
        config = cfg(jitter_num=1, jitter_den=4)
        for n in range(1, 21):
            raw = bs.raw_delay_ms(n, config)
            width = raw * 1 // 4
            value = bs.delay_ms(n, 7, "band", config)
            self.assertGreaterEqual(value, max(0, raw - width))
            self.assertLessEqual(value, min(raw + width, config.cap_ms))

    def test_zero_jitter_is_exact_raw(self):
        config = cfg(jitter_num=0, jitter_den=4)
        for n in range(1, 16):
            self.assertEqual(bs.raw_delay_ms(n, config),
                             bs.delay_ms(n, 123, "exact", config))

    def test_zero_width_offset_is_zero(self):
        self.assertEqual(0, bs.jitter_offset_ms(1, 1, "k", 0))

    def test_clamped_jitter_is_one_sided(self):
        """``raw + W > cap`` 时上半边被削平：分布不对称，属设计。

        读数：``raw = 900``、``cap = 1000``、``W = 900``，对称带本应是
        ``[0, 1800]``；夹紧后实际落在 ``[0, 1000]``，``> 1000`` 的部分全部堆到
        1000。所以 ``max == cap``、``min < raw``、并且存在「原始值超上限」的键。
        """
        config = cfg(base_ms=900, cap_ms=1000, jitter_num=1, jitter_den=1)
        raw = bs.raw_delay_ms(1, config)
        width = raw * 1 // 1
        self.assertEqual(900, raw)
        self.assertEqual(900, width)
        self.assertGreater(raw + width, config.cap_ms)      # 对称带越界

        keys = ["k%d" % n for n in range(64)]
        offsets = [bs.jitter_offset_ms(0, 1, key, width) for key in keys]
        clamped = [key for key, offset in zip(keys, offsets)
                   if raw + offset > config.cap_ms]
        self.assertTrue(clamped, "至少有一个键的原始值应超过 cap")
        for key in clamped[:8]:
            offset = bs.jitter_offset_ms(0, 1, key, width)
            self.assertGreater(raw + offset, config.cap_ms)
            self.assertEqual(config.cap_ms,
                             bs.delay_ms(1, 0, key, config))

        delays = [bs.delay_ms(1, 0, key, config) for key in keys]
        self.assertEqual(config.cap_ms, max(delays))
        self.assertLess(min(delays), raw, "下半边未被削，分布整体偏小")


class ConfigTest(unittest.TestCase):
    """契约 4：阈值与冷却显式、threshold=0 的独立语义。"""

    def test_threshold_none_is_config_error(self):
        with self.assertRaises(bs.BackoffConfigError):
            cfg(threshold=None)

    def test_threshold_and_cooldown_have_no_defaults(self):
        with self.assertRaises(TypeError):
            bs.ScheduleConfig(base_ms=100, factor_num=3, factor_den=2,
                              cap_ms=1000, threshold=3)
        with self.assertRaises(TypeError):
            bs.ScheduleConfig(base_ms=100, factor_num=3, factor_den=2,
                              cap_ms=1000, cooldown_ms=1000)

    def test_negative_threshold_rejected(self):
        with self.assertRaises(bs.BackoffConfigError):
            cfg(threshold=-1)

    def test_boolean_threshold_rejected(self):
        with self.assertRaises(bs.BackoffConfigError):
            cfg(threshold=True)

    def test_float_rejected_not_truncated(self):
        with self.assertRaises(bs.BackoffConfigError):
            cfg(base_ms=100.0)

    def test_factor_below_one_rejected(self):
        with self.assertRaises(bs.BackoffConfigError):
            cfg(factor_num=3, factor_den=4)

    def test_jitter_ratio_above_one_rejected(self):
        with self.assertRaises(bs.BackoffConfigError):
            cfg(jitter_num=3, jitter_den=2)

    def test_base_must_be_positive(self):
        with self.assertRaises(bs.BackoffConfigError):
            cfg(base_ms=0)

    def test_zero_threshold_trips_on_first_failure(self):
        config = cfg(threshold=0, cooldown_ms=10000)
        rows = bs.replay(config, [{"ok": False, "now_ms": 0},
                                  {"ok": False, "now_ms": 0}])
        self.assertEqual(((1, "closed", 0, True),
                          (2, "open", 0, False)), rows)


class ReplayTest(unittest.TestCase):
    """契约 6：状态序列可回放，与手写期望表逐项相等。"""

    def test_all_success(self):
        config = cfg(threshold=3, cooldown_ms=0, factor_num=2,
                     factor_den=1, cap_ms=10000)
        rows = bs.replay(config, [True, True, True])
        self.assertEqual(((1, "closed", 0, True),
                          (2, "closed", 0, True),
                          (3, "closed", 0, True)), rows)

    def test_consecutive_failures_open_the_circuit(self):
        config = cfg(threshold=2, cooldown_ms=1000, factor_num=2,
                     factor_den=1, cap_ms=10000)
        steps = [{"ok": False, "now_ms": 0} for _ in range(4)]
        rows = bs.replay(config, steps)
        self.assertEqual(((1, "closed", 100, True),
                          (2, "closed", 0, True),
                          (3, "open", 0, False),
                          (4, "open", 0, False)), rows)

    def test_half_open_probe_success_closes(self):
        config = cfg(threshold=2, cooldown_ms=1000, factor_num=2,
                     factor_den=1, cap_ms=10000)
        steps = [
            {"ok": False, "now_ms": 0},
            {"ok": False, "now_ms": 10},
            {"ok": False, "now_ms": 500},     # 冷却未到，被拒绝，ok 不消费
            {"ok": True, "now_ms": 1010},     # 冷却到点，半开探测成功
            {"ok": True, "now_ms": 1011},
        ]
        rows = bs.replay(config, steps)
        self.assertEqual(((1, "closed", 100, True),
                          (2, "closed", 0, True),
                          (3, "open", 0, False),
                          (4, "half_open", 0, True),
                          (5, "closed", 0, True)), rows)

    def test_half_open_probe_failure_reopens(self):
        config = cfg(threshold=1, cooldown_ms=100, factor_num=2,
                     factor_den=1, cap_ms=10000)
        steps = [
            {"ok": False, "now_ms": 0},       # 阈值 1，立即打开
            {"ok": False, "now_ms": 50},      # 冷却未到
            {"ok": False, "now_ms": 100},     # 半开探测失败 -> 重新打开
            {"ok": False, "now_ms": 150},     # 距 100 只过 50ms
            {"ok": False, "now_ms": 200},     # 再次半开探测
        ]
        rows = bs.replay(config, steps)
        self.assertEqual(((1, "closed", 0, True),
                          (2, "open", 0, False),
                          (3, "half_open", 0, True),
                          (4, "open", 0, False),
                          (5, "half_open", 0, True)), rows)

    def test_steps_are_tuple_comparable(self):
        config = cfg(threshold=2, cooldown_ms=0)
        row = bs.replay(config, [True])[0]
        self.assertEqual((1, "closed", 0, True), row)
        self.assertEqual("closed", row.state)
        self.assertIsInstance(row.step, int)

    def test_bool_steps_require_zero_cooldown(self):
        """``cooldown_ms > 0`` 配纯 bool 必须报错，不许当成「时钟恒为 0」。"""
        open_now = cfg(threshold=1, cooldown_ms=0)
        rows = bs.replay(open_now, [False, False])
        self.assertEqual(((1, "closed", 0, True),
                          (2, "half_open", 0, True)), rows)

        with self.assertRaises(bs.BackoffConfigError):
            bs.replay(cfg(threshold=1, cooldown_ms=30000), [False, False])

    def test_bool_clock_error_names_the_cooldown(self):
        with self.assertRaises(bs.BackoffConfigError) as caught:
            bs.replay(cfg(cooldown_ms=30000), [True])
        self.assertIn("30000", str(caught.exception))

    def test_success_resets_failure_count(self):
        config = cfg(threshold=2, cooldown_ms=0, factor_num=2,
                     factor_den=1, cap_ms=10000)
        rows = bs.replay(config, [False, True, False])
        self.assertEqual(((1, "closed", 100, True),
                          (2, "closed", 0, True),
                          (3, "closed", 100, True)), rows)

    def test_invalid_step_rejected(self):
        with self.assertRaises(bs.BackoffConfigError):
            bs.replay(cfg(), ["yes"])
        with self.assertRaises(bs.BackoffConfigError):
            bs.replay(cfg(), [{"now_ms": 0}])

    def test_advance_returns_new_state(self):
        config = cfg(threshold=3, cooldown_ms=1000, factor_num=2,
                     factor_den=1, cap_ms=10000)
        state, wait = bs.advance(bs.BreakerState(), False, 0, config)
        self.assertEqual(bs.CircuitState.CLOSED, state.state)
        self.assertEqual(1, state.consecutive_failures)
        self.assertEqual(100, wait)
        self.assertEqual(bs.CircuitState.CLOSED, bs.BreakerState().state)


class BoundaryTest(unittest.TestCase):
    """契约 5：与既有模块的分工写进 docstring（按源码文本断言）。"""

    def test_docstring_records_retry_policy_split(self):
        text = _source()
        for needle in ("core/retry_policy.py", "round(delay, 6)",
                       "random.Random(seed)", "hashlib.sha256",
                       "整数毫秒", "有理数"):
            self.assertIn(needle, text)
        self.assertIn("两条并存期间，本模块不得被接线到 L20 的调用点，"
                      "接线决策留中央。", text)

    def test_docstring_records_ledger_boundary(self):
        text = _source()
        for needle in ("idempotency_ledger", "这次能不能重试",
                       "等多久 / 是否熔断", "不判断业务上的\n可重试性"):
            self.assertIn(needle, text)

    def test_docstring_records_design_notes(self):
        """夹紧不对称、bool+冷却禁令、MAX_ATTEMPT 三条设计注记必须留在 docstring。"""
        text = _source()
        for needle in ("单边截断", "MAX_ATTEMPT", "只在 ``cooldown_ms == 0`` 时被接受",
                       "防呆上界", "忙等", "set_int_max_str_digits"):
            self.assertIn(needle, text)

    def test_module_does_not_import_neighbours(self):
        tree = ast.parse(_source())
        modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                modules.add(node.module)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    modules.add(alias.name)
        for name in modules:
            self.assertNotIn("retry_policy", name)
            self.assertNotIn("idempotency_ledger", name)


class I18nTest(unittest.TestCase):
    """契约 7：10 语种齐全、占位符一致、辅助函数首参不叫 key。"""

    def test_every_entry_has_ten_languages(self):
        self.assertTrue(bs.I18N_ENTRIES)
        for msg_key, entry in bs.I18N_ENTRIES.items():
            self.assertEqual(set(LANGS), set(entry), msg_key)

    def test_placeholders_identical_across_languages(self):
        pattern = re.compile(r"\{(\w+)\}")
        for msg_key, entry in bs.I18N_ENTRIES.items():
            sets = {lang: set(pattern.findall(text))
                    for lang, text in entry.items()}
            first = sets["en"]
            for lang, got in sets.items():
                self.assertEqual(first, got, "%s/%s" % (msg_key, lang))

    def test_message_keys_are_registered(self):
        for msg_key in bs.MESSAGE_KEYS.values():
            self.assertIn(msg_key, bs.I18N_ENTRIES)

    def test_helper_first_param_is_not_key(self):
        first = list(inspect.signature(bs._t).parameters)[0]
        self.assertEqual("msg_key", first)
        self.assertNotEqual("key", first)
        self.assertEqual("state_value",
                         list(inspect.signature(bs.state_message).parameters)[0])

    def test_state_message_renders_params(self):
        text = bs.state_message("open", remaining_ms=500)
        self.assertIsInstance(text, str)
        self.assertIn("500", text)
        self.assertTrue(bs.state_message(bs.CircuitState.CLOSED))
        self.assertTrue(bs.state_message("half_open", cooldown_ms=1000))


class SizeTest(unittest.TestCase):
    """尺寸红线：单文件 <= 1200 行，单函数 <= 120 行。"""

    def test_file_line_budget(self):
        self.assertLessEqual(len(_source().splitlines()), 1200)

    def test_function_line_budget(self):
        tree = ast.parse(_source())
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                span = node.end_lineno - node.lineno + 1
                self.assertLessEqual(span, 120, node.name)


if __name__ == "__main__":
    unittest.main(verbosity=2)

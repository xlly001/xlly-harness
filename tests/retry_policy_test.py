# -*- coding: utf-8 -*-
"""retry_policy 回归（L20）：退避可复算、熔断三态、单函数纯判定。

运行：
    python -m unittest tests.retry_policy_test -v
    python tests/retry_policy_test.py

覆盖：
  · 指数退避 + 抖动带：``raw = min(B*F**(n-1), M)``，``delay`` 落在
    ``[raw*(1-R), raw*(1+R)]`` 且被 ``M`` 硬夹；
  · 用 ``Decision.evidence`` 里的种子/单位逐位复算 ``delay_s``；
  · 同一输入两次判定完全相同；不同节点类型/尝试次数种子不同；
  · 判定全程不触碰全局 ``random`` 状态（证明用的是带种子的 ``Random`` 实例）；
  · closed：首试直通、触阈开熔断、次数耗尽失败、边界 attempt=max_attempts；
  · open：冷却中拒绝、冷却到点放行半开、缺时间戳放行并留证、时钟回拨按冷却；
  · half_open：失败重开、成功关闭、试探耗尽重开、剩余额度继续试探；
  · 不可重试类型直接失败；
  · 策略参数非法在构造时报错；
  · 每次判定都带 reason + evidence + i18n key，10 语种齐全且占位符一致；
  · 入参不被改写；坏 attempt 报错；未知熔断状态/非映射 history 降级留证。

被测模块无 I/O，但仍按项目惯例把数据根指到临时目录，避免包导入触碰真实 data/。
"""
import atexit
import copy
import os
import random
import shutil
import string
import sys
import tempfile
import unittest

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-retry-policy-")
os.environ.setdefault("XLLY_LANG", "zh")
atexit.register(shutil.rmtree, os.environ["XLLY_DATA"], True)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import retry_policy as RP  # noqa: E402


def closed(**kw):
    h = {"failures": 0, "circuit": "closed"}
    h.update(kw)
    return h


class BackoffFormulaTest(unittest.TestCase):
    """退避公式必须能拿 evidence 逐位复算。"""

    def test_raw_grows_and_caps(self):
        pol = RP.RetryPolicy(base_delay_s=1.0, factor=2.0, max_delay_s=10.0,
                             jitter_ratio=0.0, failure_threshold=99,
                             max_attempts=99)
        got = []
        for n in range(1, 6):
            d = RP.decide("tool", n + 1, closed(failures=n), policy=pol)
            self.assertEqual(d.action, RP.ACTION_SLEEP)
            got.append(d.evidence["backoff_raw_s"])
        # 1, 2, 4, 8, 然后被 max_delay_s=10 夹住
        self.assertEqual(got, [1.0, 2.0, 4.0, 8.0, 10.0])
        self.assertEqual(
            [RP.decide("tool", n + 1, closed(failures=n), policy=pol).delay_s
             for n in range(1, 6)],
            [1.0, 2.0, 4.0, 8.0, 10.0],
        )

    def test_delay_stays_in_jitter_band(self):
        pol = RP.RetryPolicy(failure_threshold=99, max_attempts=99)
        for n in range(1, 7):
            d = RP.decide("tool", n + 1, closed(failures=n), policy=pol)
            raw = d.evidence["backoff_raw_s"]
            ratio = d.evidence["jitter_ratio"]
            self.assertGreaterEqual(d.delay_s, max(0.0, raw * (1 - ratio)) - 1e-6)
            self.assertLessEqual(d.delay_s, min(pol.max_delay_s,
                                                raw * (1 + ratio)) + 1e-6)

    def test_recompute_from_evidence_exact(self):
        """按 docstring 公式复算，必须与 delay_s 完全一致（6 位小数）。"""
        pol = RP.RetryPolicy(base_delay_s=0.37, factor=1.7, max_delay_s=8.0,
                             jitter_ratio=0.4, failure_threshold=99,
                             max_attempts=99)
        for n in range(1, 8):
            d = RP.decide("net", n + 1, closed(failures=n), policy=pol)
            ev = d.evidence
            raw = ev["backoff_raw_s"]
            unit = ev["backoff_unit"]
            ratio = ev["jitter_ratio"]
            expected = round(
                min(max(raw * (1 - ratio + 2 * ratio * unit), 0.0),
                    pol.max_delay_s), 6)
            self.assertEqual(d.delay_s, expected)

    def test_same_input_same_decision(self):
        h = closed(failures=2)
        self.assertEqual(RP.decide("tool", 3, h), RP.decide("tool", 3, h))

    def test_seed_depends_on_kind_attempt_and_n(self):
        base = RP.decide("tool", 2, closed(failures=1)).evidence["backoff_seed"]
        self.assertNotEqual(
            base, RP.decide("llm", 2, closed(failures=1)).evidence["backoff_seed"])
        self.assertNotEqual(
            base, RP.decide("tool", 3, closed(failures=1)).evidence["backoff_seed"])
        self.assertNotEqual(
            base, RP.decide("tool", 2, closed(failures=2)).evidence["backoff_seed"])

    def test_global_random_state_untouched(self):
        """退避用 random.Random(seed) 实例，不消费全局随机流。"""
        before = random.getstate()
        for n in range(0, 20):
            RP.decide("tool", n + 1, closed(failures=n))
        self.assertEqual(before, random.getstate())


class ClosedCircuitTest(unittest.TestCase):
    def test_first_attempt_retries_immediately(self):
        d = RP.decide("tool", 1, closed())
        self.assertEqual((d.action, d.reason, d.delay_s),
                         (RP.ACTION_RETRY, RP.REASON_FIRST_ATTEMPT, 0.0))
        self.assertEqual(d.evidence["failures"], 0)

    def test_threshold_opens_circuit(self):
        pol = RP.DEFAULT_POLICY
        d = RP.decide("tool", pol.failure_threshold + 1,
                      closed(failures=pol.failure_threshold), policy=pol)
        self.assertEqual(d.action, RP.ACTION_OPEN_CIRCUIT)
        self.assertEqual(d.reason, RP.REASON_CIRCUIT_THRESHOLD)
        self.assertEqual(d.evidence["failures"], pol.failure_threshold)
        self.assertEqual(d.evidence["failure_threshold"], pol.failure_threshold)
        self.assertEqual(d.evidence["next_circuit"], RP.CIRCUIT_OPEN)

    def test_attempt_budget_exhausted(self):
        pol = RP.DEFAULT_POLICY
        d = RP.decide("tool", pol.max_attempts + 1,
                      closed(failures=1), policy=pol)
        self.assertEqual((d.action, d.reason), (RP.ACTION_FAIL, RP.REASON_EXHAUSTED))
        self.assertEqual(d.delay_s, 0.0)
        self.assertEqual(d.evidence["max_attempts"], pol.max_attempts)

    def test_last_allowed_attempt_still_sleeps(self):
        pol = RP.DEFAULT_POLICY
        d = RP.decide("tool", pol.max_attempts, closed(failures=1), policy=pol)
        self.assertEqual(d.action, RP.ACTION_SLEEP)

    def test_threshold_wins_over_exhaustion(self):
        """两条同时命中时，先报「打开熔断」，顺序写死在 docstring。"""
        pol = RP.RetryPolicy(max_attempts=2, failure_threshold=2)
        d = RP.decide("tool", 3, closed(failures=2), policy=pol)
        self.assertEqual(d.reason, RP.REASON_CIRCUIT_THRESHOLD)

    def test_attempt_failures_mismatch_is_recorded(self):
        d = RP.decide("tool", 5, closed(failures=1))
        self.assertEqual(d.evidence["attempt_failures_mismatch"], 3)


class OpenCircuitTest(unittest.TestCase):
    def setUp(self):
        self.pol = RP.RetryPolicy(cooldown_s=60.0)

    def test_cooling_blocks_retry(self):
        d = RP.decide("tool", 2, {"circuit": "open", "opened_at": 100.0,
                                  "now": 130.0}, policy=self.pol)
        self.assertEqual((d.action, d.reason),
                         (RP.ACTION_OPEN_CIRCUIT, RP.REASON_CIRCUIT_COOLDOWN))
        self.assertAlmostEqual(d.evidence["remaining_s"], 30.0, places=6)
        self.assertFalse(d.evidence["clock_skew"])

    def test_cooldown_boundary_allows_probe(self):
        d = RP.decide("tool", 2, {"circuit": "open", "opened_at": 100.0,
                                  "now": 160.0}, policy=self.pol)
        self.assertEqual((d.action, d.reason),
                         (RP.ACTION_RETRY, RP.REASON_HALF_OPEN_PROBE))
        self.assertEqual(d.evidence["next_circuit"], RP.CIRCUIT_HALF_OPEN)
        self.assertEqual(d.evidence["probe_index"], 1)

    def test_missing_opened_at_allows_probe_and_flags(self):
        d = RP.decide("tool", 2, {"circuit": "open"}, policy=self.pol)
        self.assertEqual(d.action, RP.ACTION_RETRY)
        self.assertTrue(d.evidence["opened_at_missing"])

    def test_clock_skew_counts_as_cooling(self):
        d = RP.decide("tool", 2, {"circuit": "open", "opened_at": 200.0,
                                  "now": 100.0}, policy=self.pol)
        self.assertEqual(d.reason, RP.REASON_CIRCUIT_COOLDOWN)
        self.assertTrue(d.evidence["clock_skew"])

    def test_stale_half_open_counters_are_flagged(self):
        d = RP.decide("tool", 2, {"circuit": "open", "opened_at": 100.0,
                                  "now": 200.0, "half_open_trials": 2},
                      policy=self.pol)
        self.assertEqual(d.evidence["stale_half_open_counters"], 2)


class HalfOpenCircuitTest(unittest.TestCase):
    def setUp(self):
        self.pol = RP.RetryPolicy(half_open_trials=2, half_open_successes=1)

    def test_probe_failure_reopens(self):
        d = RP.decide("tool", 2, {"circuit": "half_open",
                                  "half_open_failures": 1}, policy=self.pol)
        self.assertEqual((d.action, d.reason),
                         (RP.ACTION_OPEN_CIRCUIT, RP.REASON_HALF_OPEN_TRIPPED))
        self.assertEqual(d.evidence["next_circuit"], RP.CIRCUIT_OPEN)

    def test_success_closes_circuit(self):
        d = RP.decide("tool", 2, {"circuit": "half_open",
                                  "half_open_successes": 1}, policy=self.pol)
        self.assertEqual((d.action, d.reason),
                         (RP.ACTION_RETRY, RP.REASON_CIRCUIT_RECOVERED))
        self.assertEqual(d.evidence["next_circuit"], RP.CIRCUIT_CLOSED)

    def test_trial_budget_exhausted_reopens(self):
        d = RP.decide("tool", 2, {"circuit": "half_open", "half_open_trials": 2,
                                  "half_open_successes": 0}, policy=self.pol)
        self.assertEqual((d.action, d.reason),
                         (RP.ACTION_OPEN_CIRCUIT, RP.REASON_HALF_OPEN_EXHAUSTED))
        self.assertEqual(d.evidence["half_open_successes"], 0)
        self.assertEqual(d.evidence["half_open_successes_required"], 1)

    def test_probe_budget_left_allows_next_probe(self):
        d = RP.decide("tool", 2, {"circuit": "half_open", "half_open_trials": 1},
                      policy=self.pol)
        self.assertEqual(d.reason, RP.REASON_HALF_OPEN_PROBE)
        self.assertEqual(d.evidence["probe_index"], 2)
        self.assertEqual(d.evidence["next_circuit"], RP.CIRCUIT_HALF_OPEN)

    def test_failure_wins_over_recovery(self):
        """失败与成功同时达标时按「先失败」处理。"""
        d = RP.decide("tool", 2, {"circuit": "half_open", "half_open_failures": 1,
                                  "half_open_successes": 1}, policy=self.pol)
        self.assertEqual(d.reason, RP.REASON_HALF_OPEN_TRIPPED)


class NotRetryableTest(unittest.TestCase):
    def test_configured_kind_fails_immediately(self):
        pol = RP.RetryPolicy(non_retryable_kinds=frozenset({"publish"}))
        d = RP.decide("publish", 1, closed(), policy=pol)
        self.assertEqual((d.action, d.reason),
                         (RP.ACTION_FAIL, RP.REASON_NOT_RETRYABLE))
        self.assertEqual(d.evidence["non_retryable_kind"], "publish")
        self.assertEqual(d.evidence["non_retryable_configured"], ["publish"])

    def test_other_kind_unaffected(self):
        pol = RP.RetryPolicy(non_retryable_kinds=frozenset({"publish"}))
        d = RP.decide("tool", 1, closed(), policy=pol)
        self.assertEqual(d.action, RP.ACTION_RETRY)


class PolicyValidationTest(unittest.TestCase):
    def test_rejects_bad_numeric_config(self):
        for kwargs in (
            {"base_delay_s": -1},
            {"factor": 0.5},
            {"max_delay_s": -0.1},
            {"jitter_ratio": 1.5},
            {"cooldown_s": -1},
            {"base_delay_s": float("nan")},
        ):
            with self.assertRaises(ValueError, msg=str(kwargs)):
                RP.RetryPolicy(**kwargs)

    def test_rejects_bad_integer_config(self):
        for kwargs in (
            {"max_attempts": 0},
            {"failure_threshold": 0},
            {"half_open_trials": 0},
            {"half_open_successes": 0},
            {"half_open_failure_threshold": 0},
            {"max_attempts": True},
            {"max_attempts": 2.5},
            {"cooldown_s": True},
        ):
            with self.assertRaises(ValueError, msg=str(kwargs)):
                RP.RetryPolicy(**kwargs)

    def test_successes_must_not_exceed_trials(self):
        with self.assertRaises(ValueError):
            RP.RetryPolicy(half_open_trials=2, half_open_successes=3)

    def test_defaults_are_usable(self):
        self.assertGreater(RP.DEFAULT_POLICY.max_attempts, 0)
        self.assertGreater(RP.DEFAULT_POLICY.half_open_trials, 0)


class PurityAndBoundaryTest(unittest.TestCase):
    def test_history_is_not_mutated(self):
        h = {"failures": 2, "circuit": "closed", "opened_at": 1.0, "now": 2.0,
             "half_open_trials": 0, "half_open_successes": 0,
             "half_open_failures": 0}
        snapshot = copy.deepcopy(h)
        d = RP.decide("tool", 3, h)
        self.assertEqual(h, snapshot)
        self.assertIsNot(d.evidence, h)
        d.evidence["failures"] = 999
        self.assertEqual(h, snapshot)

    def test_bad_attempt_raises(self):
        for bad in (0, -1, "abc", None, 2.5, True):
            with self.assertRaises(ValueError, msg=repr(bad)):
                RP.decide("tool", bad, closed())

    def test_unknown_circuit_defaults_closed_with_flag(self):
        d = RP.decide("tool", 1, {"circuit": "banana"})
        self.assertEqual(d.action, RP.ACTION_RETRY)
        self.assertEqual(d.evidence["circuit_unknown"], "banana")
        self.assertEqual(d.evidence["circuit"], RP.CIRCUIT_CLOSED)

    def test_half_open_alias_variants(self):
        for raw in ("half-open", "HALF_OPEN", "halfopen", " half-open "):
            d = RP.decide("tool", 2, {"circuit": raw, "half_open_failures": 1})
            self.assertEqual(d.reason, RP.REASON_HALF_OPEN_TRIPPED, msg=raw)

    def test_non_mapping_history_is_empty_with_flag(self):
        d = RP.decide("tool", 1, ["not", "a", "mapping"])
        self.assertEqual(d.reason, RP.REASON_FIRST_ATTEMPT)
        self.assertTrue(d.evidence["history_not_mapping"])

    def test_none_history_is_empty_without_flag(self):
        d = RP.decide("tool", 1, None)
        self.assertEqual(d.reason, RP.REASON_FIRST_ATTEMPT)
        self.assertNotIn("history_not_mapping", d.evidence)

    def test_negative_counters_clamped(self):
        d = RP.decide("tool", 1, {"failures": -5, "half_open_trials": -1})
        self.assertEqual(d.reason, RP.REASON_FIRST_ATTEMPT)
        self.assertEqual(d.evidence["failures"], 0)

    def test_should_wait_projects_sleep(self):
        d = RP.decide("tool", 2, closed(failures=1))
        self.assertTrue(d.should_wait)
        self.assertFalse(RP.decide("tool", 1, closed()).should_wait)

    def test_to_dict_is_json_friendly(self):
        import json
        payload = json.loads(json.dumps(RP.decide("tool", 2, closed(failures=1)).to_dict()))
        self.assertEqual(payload["action"], "sleep")
        self.assertIn("evidence", payload)


class I18nEntriesTest(unittest.TestCase):
    """词条块：10 语种齐全，占位符跨语种一致，key 与分支一一对应。"""

    LANGS = ("zh", "en", "ja", "ko", "es", "fr", "de", "ru", "pt", "zh-TW")

    def _observed_keys(self):
        seen = {
            RP.decide("tool", 1, closed()).message_key,
            RP.decide("tool", 2, closed(failures=1)).message_key,
            RP.decide("tool", 99, closed(failures=1)).message_key,
            RP.decide("publish", 1, closed(),
                      policy=RP.RetryPolicy(non_retryable_kinds=frozenset({"publish"}))).message_key,
            RP.decide("tool", 6, closed(failures=5)).message_key,
            RP.decide("tool", 2, {"circuit": "open", "opened_at": 10.0,
                                  "now": 20.0}).message_key,
            RP.decide("tool", 2, {"circuit": "open", "opened_at": 10.0,
                                  "now": 999.0}).message_key,
            RP.decide("tool", 2, {"circuit": "half_open",
                                  "half_open_failures": 1}).message_key,
            RP.decide("tool", 2, {"circuit": "half_open",
                                  "half_open_trials": 2}).message_key,
            RP.decide("tool", 2, {"circuit": "half_open",
                                  "half_open_successes": 1}).message_key,
        }
        return seen

    def test_every_branch_key_has_entries(self):
        observed = self._observed_keys()
        self.assertEqual(len(observed), 10)
        self.assertEqual(observed, set(RP.I18N_ENTRIES))
        self.assertEqual(set(RP.I18N_ENTRIES), set(RP._MESSAGE_KEYS.values()))

    def test_all_ten_languages_present(self):
        for key, item in RP.I18N_ENTRIES.items():
            self.assertEqual(set(item), set(self.LANGS), msg=key)
            for lang, text in item.items():
                self.assertTrue(text.strip(), msg=f"{key}/{lang}")

    def test_placeholders_match_across_languages(self):
        fmt = string.Formatter()
        for key, item in RP.I18N_ENTRIES.items():
            expected = None
            for lang, text in item.items():
                fields = {name for _, name, _, _ in fmt.parse(text) if name}
                if expected is None:
                    expected = fields
                self.assertEqual(fields, expected, msg=f"{key}/{lang}")
            self.assertTrue(expected, msg=f"{key} 至少应有一个占位符")

    def test_message_params_cover_placeholders(self):
        fmt = string.Formatter()
        cases = [
            RP.decide("tool", 2, closed(failures=1)),
            RP.decide("tool", 2, {"circuit": "open", "opened_at": 10.0,
                                  "now": 20.0}),
            RP.decide("tool", 2, {"circuit": "half_open",
                                  "half_open_trials": 2}),
        ]
        for d in cases:
            text = RP.I18N_ENTRIES[d.message_key]["zh"]
            fields = {name for _, name, _, _ in fmt.parse(text) if name}
            self.assertTrue(fields.issubset(set(d.message_params)),
                            msg=f"{d.message_key}: {fields} vs {d.message_params}")
            # 用真实参数渲染一次，证明词条可被 t(...) 直接消费
            self.assertTrue(text.format(**d.message_params))


class StdlibOnlyTest(unittest.TestCase):
    """纯标准库：模块顶层不许出现第三方 import。"""

    ALLOWED = {"__future__", "hashlib", "math", "random",
               "collections.abc", "dataclasses", "typing"}

    def test_imports_are_stdlib_only(self):
        import ast
        with open(RP.__file__, "r", encoding="utf-8") as fh:
            src = fh.read()
        names = set()
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.Import):
                names.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names.add(node.module or "")
        self.assertTrue(names.issubset(self.ALLOWED), msg=sorted(names - self.ALLOWED))


if __name__ == "__main__":
    unittest.main(verbosity=2)

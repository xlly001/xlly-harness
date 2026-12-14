# -*- coding: utf-8 -*-
"""failure_ledger 回归：三态互斥、双计数分离、时钟注入、类型严格、确定性快照。

运行：
    python -m unittest tests.failure_ledger_test -v
    python tests/failure_ledger_test.py

覆盖：
  · 三态 unseen / cooling / ready 互斥，``invalid`` 不属于三态；
  · ``cooldown_s=0``（记过失败、立刻可重试）与「未记录」严格区分；
  · ``now`` 必填且模块不 import time；时钟回拨返回 clock_backwards 且不改状态；
  · ``consecutive`` 与 ``total`` 分离：失败 3 次 → reset → 0 / 3；
  · ``reset`` 的 reason_code 进历史，重复 reset 幂等，未记录主体不凭空建档；
  · bool / 浮点 / "5" / NaN / inf 全部拒绝并给明确错误码；
  · ``prune`` 原样交还条目对象、稳定排序、``empty_before_s=0`` 与不传区分；
  · ``snapshot`` 按 subject 排序，两种 PYTHONHASHSEED 子进程逐字节一致；
  · i18n 词条 10 语种齐全、占位符一致、helper 第一个形参叫 msg_key；
  · 文件 ≤1200 行、任一函数跨度 ≤120 行、无平台分支、无时钟调用。

被测模块无 I/O，但仍按项目惯例把数据根指到临时目录，避免包导入触碰真实 data/。
"""
import atexit
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-failure-ledger-")
os.environ.setdefault("XLLY_LANG", "zh")
atexit.register(shutil.rmtree, os.environ["XLLY_DATA"], True)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import failure_ledger as FL  # noqa: E402

KEY_COOLING = "core.failure_ledger.state.cooling"
_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)(?::[^{}]*)?\}")


def fresh():
    """每个用例一个全新台账，避免跨用例状态残留。"""
    return FL.FailureLedger()


class ThreeStateTest(unittest.TestCase):
    """三态必须彼此可分，且不能用 None 兼任。"""

    def test_empty_ledger_is_unseen(self):
        status = fresh().status("svc", 0)
        self.assertTrue(status.ok)
        self.assertEqual(status.state, FL.STATE_UNSEEN)
        self.assertEqual(status.reason, FL.REASON_UNSEEN)
        self.assertIsNone(status.remaining_s)
        self.assertEqual((status.consecutive, status.total), (0, 0))

    def test_cooling_reports_remaining_seconds(self):
        ledger = fresh()
        ledger.record_failure("svc", 100, cooldown_s=10)
        status = ledger.status("svc", 103)
        self.assertEqual(status.state, FL.STATE_COOLING)
        self.assertAlmostEqual(status.remaining_s, 7.0)
        self.assertGreater(status.remaining_s, 0.0)

    def test_ready_after_cooldown(self):
        ledger = fresh()
        ledger.record_failure("svc", 100, cooldown_s=10)
        status = ledger.status("svc", 110)
        self.assertEqual(status.state, FL.STATE_READY)
        self.assertEqual(status.remaining_s, 0.0)

    def test_cooldown_zero_is_ready_not_unseen(self):
        """``cooldown_s=0`` 是「记过失败、立刻可重试」，不是「从没记过」。"""
        ledger = fresh()
        ledger.record_failure("hot", 5, cooldown_s=0)
        hot = ledger.status("hot", 5)
        cold = ledger.status("cold", 5)
        self.assertEqual(hot.state, FL.STATE_READY)
        self.assertEqual(cold.state, FL.STATE_UNSEEN)
        self.assertNotEqual(hot.state, cold.state)
        self.assertEqual(hot.remaining_s, 0.0)
        self.assertIsNone(cold.remaining_s)

    def test_three_states_are_pairwise_distinct(self):
        ledger = fresh()
        seen = {ledger.status("svc", 0).state}
        ledger.record_failure("svc", 0, cooldown_s=10)
        seen.add(ledger.status("svc", 1).state)
        seen.add(ledger.status("svc", 11).state)
        self.assertEqual(seen, {FL.STATE_UNSEEN, FL.STATE_COOLING, FL.STATE_READY})
        self.assertEqual(len(seen), 3)

    def test_invalid_state_is_not_one_of_the_three(self):
        self.assertNotIn(FL.STATE_INVALID, FL.STATES)
        self.assertEqual(FL.STATES,
                         (FL.STATE_UNSEEN, FL.STATE_COOLING, FL.STATE_READY))


class ClockInjectionTest(unittest.TestCase):
    """``now`` 必填、模块不读时钟、回拨必须报错且零写入。"""

    def test_now_is_required_on_every_public_entry(self):
        for func in (FL.FailureLedger.status, FL.FailureLedger.record_failure,
                     FL.FailureLedger.prune):
            params = inspect.signature(func).parameters
            self.assertIn("now", params, func.__qualname__)
            self.assertIs(params["now"].default, inspect.Parameter.empty,
                          func.__qualname__)

    def test_module_does_not_import_time(self):
        source = Path(FL.__file__).read_text(encoding="utf-8")
        self.assertIsNone(re.search(
            r"(?m)^\s*(?:import\s+time\b|from\s+time\s+import\b)", source))
        self.assertNotIn("time.time(", source)
        self.assertNotIn("time.monotonic(", source)

    def test_clock_backwards_status_is_structured_error(self):
        ledger = fresh()
        ledger.record_failure("svc", 10, cooldown_s=5)
        before = ledger.snapshot()
        status = ledger.status("svc", 9)
        self.assertFalse(status.ok)
        self.assertEqual(status.reason, FL.REASON_CLOCK_BACKWARDS)
        self.assertEqual(status.state, FL.STATE_INVALID)
        self.assertNotIn(status.state, FL.STATES)
        self.assertEqual(ledger.snapshot(), before)
        self.assertEqual(ledger.snapshot()["svc"]["cooldown_until"], 15.0)

    def test_clock_backwards_record_does_not_mutate(self):
        ledger = fresh()
        ledger.record_failure("svc", 10, cooldown_s=5)
        before = ledger.snapshot()
        result = ledger.record_failure("svc", 9, attempts=5, cooldown_s=99)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, FL.REASON_CLOCK_BACKWARDS)
        self.assertEqual(result.state, FL.STATE_INVALID)
        self.assertEqual(ledger.snapshot(), before)

    def test_clock_backwards_prune_removes_nothing(self):
        ledger = fresh()
        ledger.record_failure("future", 100, cooldown_s=0)
        ledger.record_failure("old", 10, cooldown_s=0)
        result = ledger.prune(50, 0)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, FL.REASON_CLOCK_BACKWARDS)
        self.assertEqual(result.removed, ())
        self.assertEqual(len(ledger), 2)

    def test_nan_and_infinity_are_rejected_as_now(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                ledger = fresh()
                self.assertEqual(ledger.status("a", value).reason,
                                 FL.REASON_BAD_NOW)
                self.assertEqual(ledger.record_failure("a", value).reason,
                                 FL.REASON_BAD_NOW)
                self.assertEqual(ledger.prune(value, 0).reason,
                                 FL.REASON_BAD_NOW)

    def test_bool_is_rejected_as_now(self):
        self.assertEqual(fresh().status("a", True).reason, FL.REASON_BAD_NOW)
        self.assertEqual(fresh().record_failure("a", True).reason,
                         FL.REASON_BAD_NOW)


class CounterSeparationTest(unittest.TestCase):
    """连续失败与累计失败必须是两本账。"""

    def test_three_failures_then_success(self):
        """失败 3 次 → 成功 1 次：consecutive==0 且 total==3。"""
        ledger = fresh()
        for tick in (0, 1, 2):
            ledger.record_failure("svc", tick, cooldown_s=30, reason_code="io")
        self.assertEqual(ledger.status("svc", 2).consecutive, 3)
        result = ledger.reset("svc", "recovered")
        self.assertTrue(result.ok)
        self.assertEqual(result.entry.consecutive, 0)
        self.assertEqual(result.entry.total, 3)
        status = ledger.status("svc", 3)
        self.assertEqual((status.consecutive, status.total), (0, 3))
        self.assertEqual(status.state, FL.STATE_READY)

    def test_attempts_accumulates_both_counters(self):
        ledger = fresh()
        ledger.record_failure("svc", 0, attempts=2)
        ledger.record_failure("svc", 1, attempts=1)
        entry = ledger.status("svc", 1)
        self.assertEqual((entry.consecutive, entry.total), (3, 3))
        self.assertIsInstance(entry.consecutive, int)
        self.assertIsInstance(entry.total, int)

    def test_reset_appends_reason_to_history(self):
        ledger = fresh()
        ledger.record_failure("svc", 0, cooldown_s=9, reason_code="io")
        ledger.record_failure("svc", 1, cooldown_s=9, reason_code="io")
        result = ledger.reset("svc", "operator_ok")
        self.assertEqual(result.entry.resets,
                         (FL.ResetRecord("operator_ok", 2),))
        self.assertEqual(result.entry.reason_code, "io")

    def test_repeat_reset_is_idempotent(self):
        ledger = fresh()
        ledger.record_failure("svc", 0, cooldown_s=9)
        ledger.record_failure("svc", 1, cooldown_s=9)
        first = ledger.reset("svc", "ok")
        second = ledger.reset("svc", "ok")
        self.assertTrue(first.changed)
        self.assertFalse(second.changed)
        self.assertEqual(len(second.entry.resets), 1)
        self.assertEqual((second.entry.consecutive, second.entry.total), (0, 2))
        self.assertEqual(second.state, FL.STATE_READY)

    def test_reset_unknown_subject_creates_nothing(self):
        ledger = fresh()
        result = ledger.reset("ghost", "ok")
        self.assertTrue(result.ok)
        self.assertEqual(result.state, FL.STATE_UNSEEN)
        self.assertIsNone(result.entry)
        self.assertEqual(len(ledger), 0)

    def test_reset_rejects_bad_arguments(self):
        ledger = fresh()
        self.assertEqual(ledger.reset("", "ok").reason, FL.REASON_BAD_SUBJECT)
        self.assertEqual(ledger.reset(5, "ok").reason, FL.REASON_BAD_SUBJECT)
        self.assertEqual(ledger.reset("svc", "").reason,
                         FL.REASON_BAD_REASON_CODE)
        self.assertEqual(ledger.reset("svc", None).reason,
                         FL.REASON_BAD_REASON_CODE)

    def test_subjects_are_isolated(self):
        ledger = fresh()
        ledger.record_failure("a", 0, cooldown_s=1)
        ledger.record_failure("a", 1, cooldown_s=1)
        ledger.record_failure("b", 1, cooldown_s=1)
        self.assertEqual(ledger.status("a", 1).total, 2)
        self.assertEqual(ledger.status("b", 1).total, 1)
        ledger.reset("a", "ok")
        self.assertEqual(ledger.status("a", 2).consecutive, 0)
        self.assertEqual(ledger.status("b", 2).consecutive, 1)
        self.assertEqual(ledger.subjects(), ("a", "b"))


class TypeStrictnessTest(unittest.TestCase):
    """bool 是 int 的子类；这里先证明这个坑，再证明模块拒绝它。"""

    def test_bool_is_an_int_subclass(self):
        self.assertIsInstance(True, int)
        self.assertEqual(1, True)
        result = fresh().record_failure("svc", 1, attempts=True)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, FL.REASON_BAD_ATTEMPTS)
        self.assertEqual(result.state, FL.STATE_INVALID)

    def test_attempts_rejects_float_and_numeric_string(self):
        for value in (2.0, "5", "1"):
            with self.subTest(value=value):
                result = fresh().record_failure("svc", 1, attempts=value)
                self.assertFalse(result.ok)
                self.assertEqual(result.reason, FL.REASON_BAD_ATTEMPTS)

    def test_attempts_rejects_zero_and_negative(self):
        for value in (0, -1):
            with self.subTest(value=value):
                self.assertEqual(
                    fresh().record_failure("svc", 1, attempts=value).reason,
                    FL.REASON_BAD_ATTEMPTS)

    def test_cooldown_rejects_bool_float_and_negative(self):
        for value in (True, False, 1.5, "3", -1):
            with self.subTest(value=value):
                result = fresh().record_failure("svc", 1, cooldown_s=value)
                self.assertFalse(result.ok)
                self.assertEqual(result.reason, FL.REASON_BAD_COOLDOWN_S)

    def test_subject_rejects_empty_and_non_string(self):
        for value in ("", "   ", None, 7, b"svc"):
            with self.subTest(value=value):
                self.assertEqual(fresh().status(value, 1).reason,
                                 FL.REASON_BAD_SUBJECT)

    def test_reason_code_rejects_empty_and_non_string(self):
        for value in ("", "  ", None, 7):
            with self.subTest(value=value):
                self.assertEqual(
                    fresh().record_failure("svc", 1, reason_code=value).reason,
                    FL.REASON_BAD_REASON_CODE)

    def test_entry_validates_counters_and_times(self):
        entry = fresh().record_failure("svc", 1, cooldown_s=2).entry
        cases = (
            ({"consecutive": True}, FL.REASON_BAD_CONSECUTIVE),
            ({"total": 1.5}, FL.REASON_BAD_TOTAL),
            ({"cooldown_s": True}, FL.REASON_BAD_COOLDOWN_S),
            ({"last_at": float("nan")}, FL.REASON_BAD_NOW),
            ({"cooldown_until": float("inf")}, FL.REASON_BAD_NOW),
        )
        for changes, reason in cases:
            with self.subTest(changes=changes):
                with self.assertRaises(FL.LedgerConfigError) as ctx:
                    replace(entry, **changes)
                self.assertEqual(ctx.exception.reason, reason)

    def test_rejected_input_never_creates_entry(self):
        ledger = fresh()
        self.assertFalse(ledger.record_failure("svc", 1, attempts=True).ok)
        self.assertEqual(len(ledger), 0)
        self.assertEqual(ledger.status("svc", 1).state, FL.STATE_UNSEEN)


class PruneTest(unittest.TestCase):
    """prune 交还条目本身、区分 ``0`` 与不传，且冷却期条目绝不删除。"""

    def test_prune_returns_entry_objects_sorted(self):
        ledger = fresh()
        for name in ("c", "a", "b"):
            ledger.record_failure(name, 0, cooldown_s=0)
        result = ledger.prune(10, 0)
        self.assertTrue(result.ok)
        self.assertEqual([item.subject for item in result.removed],
                         ["a", "b", "c"])
        self.assertTrue(all(isinstance(item, FL.FailureEntry)
                            for item in result.removed))
        self.assertEqual(result.removed[0].total, 1)
        self.assertEqual(result.remaining_entries, 0)
        self.assertEqual(len(ledger), 0)

    def test_prune_requires_explicit_empty_before(self):
        ledger = fresh()
        ledger.record_failure("svc", 0, cooldown_s=0)
        result = ledger.prune(10)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, FL.REASON_EMPTY_BEFORE_S_REQUIRED)
        self.assertEqual(result.removed, ())
        self.assertEqual(len(ledger), 1)

    def test_prune_zero_and_omitted_are_different(self):
        ledger = fresh()
        ledger.record_failure("svc", 0, cooldown_s=0)
        omitted = ledger.prune(10)
        self.assertEqual(omitted.reason, FL.REASON_EMPTY_BEFORE_S_REQUIRED)
        explicit = ledger.prune(10, 0)
        self.assertTrue(explicit.ok)
        self.assertEqual([item.subject for item in explicit.removed], ["svc"])

    def test_prune_respects_empty_before_threshold(self):
        ledger = fresh()
        ledger.record_failure("svc", 0, cooldown_s=0)
        kept = ledger.prune(10, 20)
        self.assertTrue(kept.ok)
        self.assertEqual(kept.removed, ())
        self.assertEqual(len(ledger), 1)
        removed = ledger.prune(20, 20)
        self.assertEqual([item.subject for item in removed.removed], ["svc"])

    def test_prune_boundaries_are_inclusive(self):
        ledger = fresh()
        ledger.record_failure("svc", 0, cooldown_s=5)
        result = ledger.prune(5, 5)
        self.assertTrue(result.ok)
        self.assertEqual([item.subject for item in result.removed], ["svc"])

    def test_prune_never_removes_cooling_entry(self):
        """仍在冷却期的条目，``empty_before_s`` 给到 10**9 也一条都不删。"""
        ledger = fresh()
        ledger.record_failure("svc", 0, cooldown_s=60, reason_code="io")
        result = ledger.prune(30, 10 ** 9)
        self.assertTrue(result.ok)
        self.assertEqual(result.removed, ())
        self.assertEqual(len(ledger), 1)
        status = ledger.status("svc", 30)
        self.assertEqual(status.state, FL.STATE_COOLING)
        self.assertEqual(status.total, 1)

    def test_prune_keeps_entry_when_idle_time_insufficient(self):
        """冷却已过但空闲不足也要保留：两个条件必须同时满足。"""
        ledger = fresh()
        ledger.record_failure("svc", 0, cooldown_s=5)
        result = ledger.prune(10, 20)
        self.assertTrue(result.ok)
        self.assertEqual(result.removed, ())
        self.assertEqual(len(ledger), 1)
        status = ledger.status("svc", 10)
        self.assertEqual(status.state, FL.STATE_READY)
        self.assertEqual(status.total, 1)

    def test_prune_removes_only_when_both_conditions_are_met(self):
        ledger = fresh()
        recorded = ledger.record_failure(
            "svc", 0, cooldown_s=5, reason_code="io").entry
        result = ledger.prune(30, 20)
        self.assertTrue(result.ok)
        self.assertEqual(result.removed, (recorded,))
        self.assertEqual(result.removed[0].reason_code, "io")
        self.assertEqual(result.removed[0].cooldown_until, 5.0)
        self.assertEqual(len(ledger), 0)

    def test_prune_empty_ledger_is_ok(self):
        result = fresh().prune(10, 0)
        self.assertTrue(result.ok)
        self.assertEqual(result.removed, ())
        self.assertEqual(result.remaining_entries, 0)

    def test_prune_rejects_bad_empty_before(self):
        for value in (True, 1.5, "3", -1):
            with self.subTest(value=value):
                result = fresh().prune(10, value)
                self.assertFalse(result.ok)
                self.assertEqual(result.reason, FL.REASON_BAD_EMPTY_BEFORE_S)


class SnapshotTest(unittest.TestCase):
    """快照必须确定、可拷贝、跨 PYTHONHASHSEED 一致。"""

    def test_snapshot_keys_are_sorted(self):
        ledger = fresh()
        for name in ("zeta", "alpha", "mid"):
            ledger.record_failure(name, 1, cooldown_s=2)
        self.assertEqual(list(ledger.snapshot()), ["alpha", "mid", "zeta"])

    def test_snapshot_is_a_copy(self):
        ledger = fresh()
        ledger.record_failure("svc", 1, cooldown_s=2)
        snapshot = ledger.snapshot()
        snapshot["svc"]["consecutive"] = 99
        snapshot.pop("svc")
        self.assertEqual(ledger.snapshot()["svc"]["consecutive"], 1)
        self.assertEqual(len(ledger), 1)

    def test_snapshot_never_carries_state_or_invalid(self):
        """``invalid`` 只是 status 的结论，不会写进条目或快照。"""
        ledger = fresh()
        ledger.record_failure("svc", 5, cooldown_s=10)
        self.assertEqual(ledger.status("svc", 4).state, FL.STATE_INVALID)
        data = ledger.snapshot()
        self.assertNotIn("state", data["svc"])
        for value in data["svc"].values():
            self.assertNotEqual(value, FL.STATE_INVALID)
        self.assertNotIn(FL.STATE_INVALID,
                         json.dumps(data, ensure_ascii=False))

    def test_snapshot_is_byte_identical_across_hashseeds(self):
        script = (
            "import json\n"
            "from xlly_harness.core import failure_ledger as FL\n"
            "led = FL.FailureLedger()\n"
            "for name in ('zeta', 'alpha', 'mid', 'beta'):\n"
            "    led.record_failure(name, 1, cooldown_s=3, reason_code='boom')\n"
            "led.reset('mid', 'operator')\n"
            "led.record_failure('mid', 4, cooldown_s=1, reason_code='again')\n"
            "print(json.dumps(led.snapshot(), ensure_ascii=False, sort_keys=False))\n"
        )
        outputs = []
        for seed in ("0", "12345"):
            env = os.environ.copy()
            env["PYTHONHASHSEED"] = seed
            proc = subprocess.run([sys.executable, "-c", script], cwd=ROOT,
                                  env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE)
            self.assertEqual(proc.returncode, 0,
                             proc.stderr.decode("utf-8", "replace"))
            self.assertTrue(proc.stdout)
            outputs.append(proc.stdout)
        self.assertEqual(outputs[0], outputs[1])
        data = json.loads(outputs[0].decode("utf-8"))
        self.assertEqual(list(data), sorted(data))


class I18nTest(unittest.TestCase):
    """文案一律走 key；占位符与语种必须整齐。"""

    def test_all_keys_have_ten_languages(self):
        self.assertEqual(len(FL.LANG_KEYS), 10)
        self.assertEqual(set(FL.LANG_KEYS),
                         {"zh", "en", "ja", "ko", "es", "fr", "de",
                          "ru", "pt", "zh-TW"})
        for key, entry in FL.I18N_ENTRIES.items():
            self.assertEqual(set(entry), set(FL.LANG_KEYS), key)
            for lang in FL.LANG_KEYS:
                self.assertTrue(entry[lang].strip(), (key, lang))

    def test_placeholders_are_consistent_across_languages(self):
        for key, entry in FL.I18N_ENTRIES.items():
            base = None
            for lang in FL.LANG_KEYS:
                found = set(_PLACEHOLDER_RE.findall(entry[lang]))
                if base is None:
                    base = found
                self.assertEqual(found, base, (key, lang))

    def test_every_reason_has_a_message_key(self):
        for reason in FL.REASON_CODES:
            self.assertIn(reason, FL._MESSAGE_KEYS)
            self.assertIn(FL._MESSAGE_KEYS[reason], FL.I18N_ENTRIES)

    def test_helper_first_parameter_is_msg_key(self):
        params = list(inspect.signature(FL.format_message).parameters)
        self.assertEqual(params[0], "msg_key")

    def test_format_message_renders(self):
        text = FL.format_message(KEY_COOLING, "en", subject="svc",
                                 remaining=1.5, consecutive=2, total=3)
        self.assertIn("svc", text)
        self.assertIn("1.50", text)
        self.assertIn("2", text)
        self.assertIn("3", text)

    def test_format_message_unknown_key_returns_key(self):
        self.assertEqual(FL.format_message("no.such.key", "en"), "no.such.key")

    def test_format_message_unknown_language_falls_back(self):
        text = FL.format_message(KEY_COOLING, "xx", subject="svc",
                                 remaining=0.5, consecutive=1, total=1)
        self.assertTrue(text)
        self.assertNotEqual(text, KEY_COOLING)
        self.assertIn("svc", text)


class BudgetTest(unittest.TestCase):
    """文件规模、平台集中度与时钟纪律的静态自查。"""

    def test_file_line_budget(self):
        text = Path(FL.__file__).read_text(encoding="utf-8")
        self.assertLessEqual(len(text.splitlines()), 1200)

    def test_function_span_budget(self):
        targets = (
            FL.format_message,
            FL.FailureLedger.status,
            FL.FailureLedger.record_failure,
            FL.FailureLedger.reset,
            FL.FailureLedger.prune,
            FL.FailureLedger.snapshot,
            FL.FailureEntry.__post_init__,
            FL.FailureEntry.to_dict,
            FL.ResetRecord.__post_init__,
            FL.ResetRecord.to_dict,
            FL.LedgerConfigError.__str__,
        )
        for target in targets:
            lines, _ = inspect.getsourcelines(target)
            self.assertLessEqual(len(lines) - 1, 120, target.__qualname__)

    def test_no_platform_branches(self):
        source = Path(FL.__file__).read_text(encoding="utf-8")
        for marker in ("os.name", "sys.platform", "platform.system"):
            self.assertNotIn(marker, source)

    def test_no_clock_calls(self):
        source = Path(FL.__file__).read_text(encoding="utf-8")
        for marker in ("time.time(", "time.monotonic(", "datetime.now("):
            self.assertNotIn(marker, source)


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""``core/step_ledger`` 回归：四态、None/0 分离、合并幂等、闭区间断层、重复保留。

运行：
    python -m unittest tests.step_ledger_test -v
    python -O -m unittest tests.step_ledger_test

覆盖：
  · 四态各一；``EXHAUSTED`` 与 ``RECLAIMED`` 余额同为 0 时状态不同；
  · 回收后仍有余额也必须是 ``RECLAIMED``（显式标记压过余额）；
  · ``last_step`` 的 ``None``（没记录）与 ``0``（走了第 0 步）分开；
  · ``merge`` 同一份远端应用两次：条目、``merge_marks``、``to_dict()`` 全同；
  · 重复合并不抬高 ``step_no``、不填平既有断层；
  · 断层用闭区间 ``[3,5]``，按设备各自判定，不把不同起点当缺口；
  · 重复条目原样保留，``duplicates`` 列出每一条；
  · 设备级 / 全局级上限各自触发，``levels`` 写明触发级别；
  · 空台账、单设备单步、非法入参、回收幂等；
  · ``to_dict()`` 两种 ``PYTHONHASHSEED`` 逐字节一致；
  · i18n 10 语种齐全、占位符一致、helper 第一个形参叫 ``msg_key``；
  · 文件 ≤1200 行、函数跨度 ≤120 行、无平台分支、无时钟调用、无裸 ``assert``。

被测模块无 I/O，仍按项目惯例把数据根指到临时目录，结束即删。
"""
import dataclasses
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

_BOOT = tempfile.mkdtemp(prefix="xlly-step-ledger-test-")
os.environ["XLLY_DATA"] = _BOOT


def tearDownModule():
    shutil.rmtree(_BOOT, ignore_errors=True)


from xlly_harness.core import step_ledger as SL  # noqa: E402

_PLACEHOLDER_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)(?::[^{}]*)?\}")


def fresh(device_limit=10, global_limit=100, warn_remaining=3):
    return SL.StepLedger(device_limit, global_limit, warn_remaining)


class FourStateTest(unittest.TestCase):
    """四态必须彼此可分，且耗尽与回收不能靠余额数字区分。"""

    def test_ok_state(self):
        led = fresh()
        status = led.status("dev-a")
        self.assertTrue(status.ok)
        self.assertEqual(status.state, SL.STEP_OK)
        self.assertEqual(status.balance, 10)
        self.assertEqual(status.levels, ())
        self.assertIsNone(status.limit_level)

    def test_warn_state(self):
        led = fresh(device_limit=5, warn_remaining=2)
        led.record("dev-a", 1)
        led.record("dev-a", 2)
        led.record("dev-a", 3)
        status = led.status("dev-a")
        self.assertEqual(status.state, SL.STEP_WARN)
        self.assertEqual(status.balance, 2)
        self.assertEqual(status.levels, ())
        self.assertTrue(led.can_step("dev-a"))

    def test_exhausted_state(self):
        led = fresh(device_limit=2)
        led.record("dev-a", 1)
        result = led.record("dev-a", 2)
        self.assertTrue(result.ok)
        status = led.status("dev-a")
        self.assertEqual(status.state, SL.STEP_EXHAUSTED)
        self.assertEqual(status.balance, 0)
        self.assertEqual(status.levels, (SL.LEVEL_DEVICE,))
        self.assertEqual(status.limit_level, SL.LEVEL_DEVICE)
        self.assertFalse(led.can_step("dev-a"))

    def test_reclaimed_state_keeps_positive_balance(self):
        led = fresh()
        result = led.reclaim("dev-a", "operator")
        self.assertTrue(result.ok)
        self.assertTrue(result.changed)
        status = led.status("dev-a")
        self.assertEqual(status.state, SL.STEP_RECLAIMED)
        self.assertTrue(status.reclaimed)
        self.assertEqual(status.balance, 10)
        self.assertEqual(status.levels, (SL.LEVEL_RECLAIMED,))
        self.assertFalse(led.can_step("dev-a"))

    def test_same_zero_balance_but_different_state(self):
        """余额都是 0，但一个是耗尽、一个是回收：必须靠显式标记区分。"""
        exhausted = fresh(device_limit=1)
        exhausted.record("dev", 0)
        reclaimed = fresh(device_limit=1)
        reclaimed.record("dev", 0)
        reclaimed.reclaim("dev", "quota-taken")

        left = exhausted.status("dev")
        right = reclaimed.status("dev")
        self.assertEqual(left.balance, 0)
        self.assertEqual(right.balance, 0)
        self.assertEqual(left.state, SL.STEP_EXHAUSTED)
        self.assertEqual(right.state, SL.STEP_RECLAIMED)
        self.assertNotEqual(left.state, right.state)
        self.assertFalse(left.reclaimed)
        self.assertTrue(right.reclaimed)
        self.assertIn(SL.LEVEL_DEVICE, left.levels)
        self.assertIn(SL.LEVEL_RECLAIMED, right.levels)
        self.assertEqual(len({left.state, right.state}), 2)

    def test_four_states_are_distinct(self):
        self.assertEqual(len(set(SL.STEP_STATES)), 4)
        self.assertNotIn(SL.STEP_INVALID, SL.STEP_STATES)


class NoneVsZeroTest(unittest.TestCase):
    """``None`` 是「没记录」，``0`` 是「确实走了第 0 步」。"""

    def test_no_record_is_none(self):
        led = fresh()
        self.assertIsNone(led.last_step("dev-a"))
        self.assertEqual(led.entries("dev-a"), ())
        self.assertEqual(led.status("dev-a").used_device, 0)

    def test_zero_is_a_record(self):
        led = fresh()
        result = led.record("dev-a", 0)
        self.assertTrue(result.ok)
        self.assertEqual(led.last_step("dev-a"), 0)
        self.assertIsNotNone(led.last_step("dev-a"))
        self.assertEqual(len(led.entries("dev-a")), 1)
        self.assertEqual(led.entries("dev-a")[0].step_no, 0)
        self.assertEqual(led.status("dev-a").used_device, 1)
        self.assertNotEqual(led.last_step("dev-a"), None)


class MergeIdempotencyTest(unittest.TestCase):
    """同一份远端载荷应用两次，内部状态与快照必须完全相同。"""

    def test_merge_same_ledger_twice_is_identical(self):
        local = fresh()
        local.record("dev-a", 1)
        remote = fresh()
        remote.record("dev-b", 10)
        remote.record("dev-b", 11)

        first = local.merge(remote)
        self.assertTrue(first.ok)
        self.assertTrue(first.applied)
        self.assertEqual(first.added, 2)
        snapshot = local.to_dict()
        entries = local.entries()

        second = local.merge(remote)
        self.assertTrue(second.ok)
        self.assertFalse(second.applied)
        self.assertEqual(second.added, 0)
        self.assertEqual(second.reason, SL.REASON_ALREADY_MERGED)
        self.assertEqual(local.to_dict(), snapshot)
        self.assertEqual(local.entries(), entries)
        self.assertEqual(snapshot["merge_marks"], local.to_dict()["merge_marks"])

    def test_merge_snapshot_mapping_twice_is_identical(self):
        remote = fresh()
        remote.record("dev-c", 5)
        remote.record("dev-c", 7)
        payload = remote.to_dict()

        local = fresh()
        local.merge(payload)
        snapshot = local.to_dict()
        local.merge(payload)
        self.assertEqual(local.to_dict(), snapshot)
        self.assertEqual(len(local.entries("dev-c")), 2)

    def test_repeated_merge_does_not_raise_last_step(self):
        local = fresh()
        local.record("dev-a", 7)
        remote = fresh()
        remote.record("dev-a", 9)

        local.merge(remote)
        self.assertEqual(local.last_step("dev-a"), 9)
        before = len(local.entries("dev-a"))
        local.merge(remote)
        self.assertEqual(local.last_step("dev-a"), 9)
        self.assertEqual(len(local.entries("dev-a")), before)

    def test_repeated_merge_does_not_fill_existing_gap(self):
        local = fresh()
        local.record("dev-a", 1)
        local.record("dev-a", 3)
        self.assertEqual([str(gap) for gap in local.gaps("dev-a")], ["[2,2]"])

        remote = fresh()
        remote.record("dev-a", 3)
        local.merge(remote)
        self.assertEqual([str(gap) for gap in local.gaps("dev-a")], ["[2,2]"])
        local.merge(remote)
        self.assertEqual([str(gap) for gap in local.gaps("dev-a")], ["[2,2]"])
        self.assertEqual(len(local.duplicates("dev-a")), 2)


class MergeDigestCoverageTest(unittest.TestCase):
    """摘要必须覆盖条目的全部字段；额外远端键在边界丢弃，不进入台账。"""

    def test_entry_schema_is_exactly_two_fields(self):
        names = [item.name for item in dataclasses.fields(SL.StepEntry)]
        self.assertEqual(names, ["device_id", "step_no"])
        entry = SL.StepEntry("dev-a", 3)
        self.assertEqual(list(entry.to_dict()), ["device_id", "step_no"])

    def test_digest_changes_with_either_field(self):
        base = SL._payload_digest((SL.StepEntry("dev-a", 3),))
        other_device = SL._payload_digest((SL.StepEntry("dev-b", 3),))
        other_step = SL._payload_digest((SL.StepEntry("dev-a", 4),))
        self.assertNotEqual(base, other_device)
        self.assertNotEqual(base, other_step)

    def test_extra_remote_keys_are_dropped_at_boundary(self):
        first = {"devices": [{"device_id": "dev-a", "entries": [
            {"device_id": "dev-a", "step_no": 3,
             "reason": "x", "at": "2026-11-10T00:00:00Z"}]}]}
        second = {"devices": [{"device_id": "dev-a", "entries": [
            {"device_id": "dev-a", "step_no": 3, "reason": "y"}]}]}
        led = fresh()
        result = led.merge(first)
        self.assertTrue(result.ok)
        self.assertEqual(led.entries(), (SL.StepEntry("dev-a", 3),))
        self.assertEqual(list(led.entries()[0].to_dict()),
                         ["device_id", "step_no"])
        # 额外键不属于事实模型：两个载荷都只折成 (dev-a, 3)，第二次判已合并
        again = led.merge(second)
        self.assertFalse(again.applied)
        self.assertEqual(again.reason, SL.REASON_ALREADY_MERGED)


class GapTest(unittest.TestCase):
    """断层用闭区间，只找同设备内部缺口。"""

    def test_single_step_gap_is_closed_interval(self):
        led = fresh()
        for step in (1, 3, 4):
            led.record("dev-a", step)
        gaps = led.gaps("dev-a")
        self.assertEqual(len(gaps), 1)
        gap = gaps[0]
        self.assertEqual((gap.start, gap.end), (2, 2))
        self.assertEqual(gap.count, 1)
        self.assertEqual(str(gap), "[2,2]")
        self.assertEqual(gap.device_id, "dev-a")

    def test_multi_step_gap_is_one_interval(self):
        led = fresh()
        led.record("dev-a", 1)
        led.record("dev-a", 5)
        gaps = led.gaps("dev-a")
        self.assertEqual(len(gaps), 1)
        self.assertEqual((gaps[0].start, gaps[0].end), (2, 4))
        self.assertEqual(gaps[0].count, 3)
        self.assertEqual(gaps[0].end - gaps[0].start + 1, gaps[0].count)

    def test_no_leading_gap_before_first_step(self):
        led = fresh()
        led.record("dev-a", 10)
        led.record("dev-a", 11)
        self.assertEqual(led.gaps("dev-a"), ())

    def test_gap_to_dict_keeps_closed_endpoints(self):
        led = fresh()
        led.record("dev-a", 1)
        led.record("dev-a", 5)
        data = led.gaps("dev-a")[0].to_dict()
        self.assertEqual(data["start"], 2)
        self.assertEqual(data["end"], 4)
        self.assertEqual(data["count"], 3)


class DuplicateTest(unittest.TestCase):
    """重复条目原样保留，不自动去重。"""

    def test_duplicate_entries_are_retained(self):
        led = fresh()
        for step in (1, 2, 1):
            led.record("dev-a", step)
        self.assertEqual([item.step_no for item in led.entries("dev-a")],
                         [1, 2, 1])
        self.assertEqual(len(led.entries("dev-a")), 3)
        duplicates = led.duplicates("dev-a")
        self.assertEqual(len(duplicates), 2)
        self.assertEqual({item.step_no for item in duplicates}, {1})
        self.assertEqual(led.gaps("dev-a"), ())

    def test_merge_overlap_is_reported_as_duplicate(self):
        local = fresh()
        local.record("dev-a", 4)
        remote = fresh()
        remote.record("dev-a", 4)

        result = local.merge(remote)
        self.assertEqual(result.added, 1)
        self.assertEqual(len(local.entries("dev-a")), 2)
        self.assertEqual(len(local.duplicates("dev-a")), 2)
        self.assertEqual(len(result.duplicates), 2)


class CrossDeviceStartTest(unittest.TestCase):
    """不同设备的起点差异不是断层。"""

    def test_different_starts_do_not_create_gaps(self):
        led = fresh()
        for step in range(1, 21):
            led.record("dev-a", step)
        for step in range(10, 21):
            led.record("dev-b", step)

        self.assertEqual(led.gaps(), ())
        self.assertEqual(led.gaps("dev-a"), ())
        self.assertEqual(led.gaps("dev-b"), ())
        self.assertFalse(any(gap.device_id == "dev-b" for gap in led.gaps()))

    def test_gaps_are_judged_per_device(self):
        led = fresh()
        led.record("dev-b", 10)
        led.record("dev-b", 11)
        led.record("dev-b", 13)
        self.assertEqual([str(gap) for gap in led.gaps("dev-b")], ["[12,12]"])
        self.assertEqual(led.gaps("dev-a"), ())
        self.assertEqual(led.report().devices, ("dev-b",))


class TwoLevelLimitTest(unittest.TestCase):
    """设备级与全局级各自触发，结论写明级别。"""

    def test_device_level_trigger(self):
        led = fresh(device_limit=2, global_limit=100)
        led.record("dev-a", 1)
        led.record("dev-a", 2)
        status = led.status("dev-a")
        self.assertEqual(status.state, SL.STEP_EXHAUSTED)
        self.assertEqual(status.levels, (SL.LEVEL_DEVICE,))
        self.assertEqual(status.limit_level, SL.LEVEL_DEVICE)
        self.assertEqual(status.device_balance, 0)
        self.assertEqual(status.global_balance, 98)

    def test_global_level_trigger(self):
        led = fresh(device_limit=100, global_limit=3)
        led.record("dev-a", 0)
        led.record("dev-a", 1)
        led.record("dev-b", 0)
        status = led.status("dev-a")
        self.assertEqual(status.state, SL.STEP_EXHAUSTED)
        self.assertEqual(status.levels, (SL.LEVEL_GLOBAL,))
        self.assertEqual(status.limit_level, SL.LEVEL_GLOBAL)
        self.assertEqual(status.balance, 0)
        self.assertEqual(status.global_balance, 0)
        self.assertEqual(status.device_balance, 98)

    def test_both_levels_are_reported(self):
        led = fresh(device_limit=1, global_limit=1)
        led.record("dev-a", 0)
        status = led.status("dev-a")
        self.assertEqual(status.state, SL.STEP_EXHAUSTED)
        self.assertEqual(status.levels, (SL.LEVEL_DEVICE, SL.LEVEL_GLOBAL))
        self.assertEqual(status.limit_level, SL.LEVEL_DEVICE)
        self.assertEqual(status.balance, 0)

    def test_global_limit_affects_warn(self):
        led = fresh(device_limit=10, global_limit=3, warn_remaining=1)
        led.record("dev-a", 0)
        led.record("dev-b", 0)
        status = led.status("dev-a")
        self.assertEqual(status.state, SL.STEP_WARN)
        self.assertEqual(status.global_balance, 1)
        self.assertEqual(status.device_balance, 9)
        self.assertEqual(status.balance, 1)
        self.assertEqual(status.levels, ())

    def test_global_status_ignores_device_level(self):
        led = fresh(device_limit=10, global_limit=2)
        led.record("dev-a", 0)
        led.record("dev-b", 0)
        status = led.global_status()
        self.assertIsNone(status.device_id)
        self.assertEqual(status.state, SL.STEP_EXHAUSTED)
        self.assertEqual(status.levels, (SL.LEVEL_GLOBAL,))
        self.assertIsNone(status.device_balance)
        self.assertEqual(status.used_global, 2)


class EmptyAndSingleTest(unittest.TestCase):
    """空台账与单设备单步。"""

    def test_empty_ledger(self):
        led = fresh()
        self.assertEqual(len(led), 0)
        self.assertEqual(led.devices(), ())
        self.assertEqual(led.gaps(), ())
        self.assertEqual(led.duplicates(), ())
        self.assertEqual(led.report().entries, 0)
        self.assertEqual(led.report().used_global, 0)
        self.assertEqual(led.report().to_dict()["devices"], [])
        self.assertIsNone(led.last_step("nobody"))
        self.assertEqual(led.status("nobody").used_device, 0)
        self.assertEqual(led.to_dict()["used_global"], 0)
        self.assertEqual(led.to_dict()["devices"], [])

    def test_single_device_single_step(self):
        led = fresh()
        result = led.record("dev-a", 0)
        self.assertTrue(result.ok)
        self.assertEqual(result.reason, SL.REASON_RECORDED)
        self.assertEqual(result.entry.step_no, 0)
        self.assertEqual(led.last_step("dev-a"), 0)
        self.assertEqual(led.devices(), ("dev-a",))
        self.assertEqual(led.report().entries, 1)
        self.assertEqual(led.report().gaps, ())
        self.assertEqual(led.report().duplicates, ())
        self.assertEqual(led.status("dev-a").state, SL.STEP_OK)


class ReclaimAndValidationTest(unittest.TestCase):
    """回收硬拦截、重复回收幂等、非法入参结构化返回。"""

    def test_record_refused_after_reclaim(self):
        led = fresh()
        led.reclaim("dev-a", "ops")
        before = len(led)
        result = led.record("dev-a", 0)
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, SL.REASON_RECLAIMED_REFUSED)
        self.assertIsNone(result.entry)
        self.assertEqual(len(led), before)
        self.assertEqual(led.status("dev-a").state, SL.STEP_RECLAIMED)

    def test_reclaim_is_idempotent(self):
        led = fresh()
        first = led.reclaim("dev-a", "ops")
        second = led.reclaim("dev-a", "again")
        self.assertTrue(first.changed)
        self.assertFalse(second.changed)
        self.assertEqual(second.reason, SL.REASON_RECLAIM_NOOP)
        self.assertEqual(second.reclaim_reason, "ops")
        self.assertTrue(led.status("dev-a").reclaimed)

    def test_invalid_record_inputs(self):
        led = fresh()
        for bad in ("", "   ", None):
            result = led.record(bad, 0)
            self.assertFalse(result.ok)
            self.assertEqual(result.reason, SL.REASON_BAD_DEVICE)
        for bad in (-1, True, 1.5, "5"):
            result = led.record("dev-a", bad)
            self.assertFalse(result.ok)
            self.assertEqual(result.reason, SL.REASON_BAD_STEP)
        self.assertEqual(len(led), 0)

    def test_invalid_limits_raise_config_error(self):
        with self.assertRaises(SL.StepLedgerConfigError):
            SL.StepLedger(0, 10)
        with self.assertRaises(SL.StepLedgerConfigError):
            SL.StepLedger(10, 0)
        with self.assertRaises(SL.StepLedgerConfigError):
            SL.StepLedger(True, 10)
        with self.assertRaises(SL.StepLedgerConfigError):
            SL.StepLedger(10, 10, warn_remaining=-1)

    def test_bad_remote_is_structured(self):
        led = fresh()
        for bad in (123, None, {"devices": "nope"},
                    {"devices": [{"device_id": "a",
                                  "entries": [{"step_no": -1}]}]},
                    [("a", True)]):
            result = led.merge(bad)
            self.assertFalse(result.ok)
            self.assertEqual(result.reason, SL.REASON_BAD_REMOTE)
        self.assertEqual(len(led), 0)


class ReclaimQuotaTest(unittest.TestCase):
    """回收只封未来，不抹历史；两种「不能走」的理由必须不同。"""

    def test_reclaimed_history_still_counts_global_quota(self):
        led = SL.StepLedger(device_limit=100, global_limit=12,
                            warn_remaining=2)
        for step in range(8):
            led.record("dev-a", step)
        before = led.status("dev-a")
        self.assertEqual(before.used_global, 8)
        self.assertEqual(before.balance, 4)

        led.reclaim("dev-a", "operator")
        middle = led.status("dev-a")
        self.assertEqual(middle.state, SL.STEP_RECLAIMED)
        self.assertEqual(middle.used_global, 8)
        self.assertEqual(middle.balance, 4)

        for step in range(4):
            led.record("dev-b", step)
        after = led.status("dev-b")
        self.assertEqual(after.used_global, 12)
        self.assertEqual(after.used_device, 4)
        self.assertEqual(after.balance, 0)
        self.assertEqual(after.levels, (SL.LEVEL_GLOBAL,))
        self.assertEqual(after.state, SL.STEP_EXHAUSTED)
        # 若回收能抹掉 dev-a 的 8 步，dev-b 记 4 步不会触发全局上限
        self.assertEqual(led.status("dev-a").used_global, 12)

    def test_can_step_false_for_both_but_reason_differs(self):
        exhausted = SL.StepLedger(device_limit=1, global_limit=100)
        exhausted.record("dev-x", 0)
        reclaimed = SL.StepLedger(device_limit=1, global_limit=100)
        reclaimed.record("dev-y", 0)
        reclaimed.reclaim("dev-y", "ops")

        left = exhausted.status("dev-x")
        right = reclaimed.status("dev-y")
        self.assertFalse(exhausted.can_step("dev-x"))
        self.assertFalse(reclaimed.can_step("dev-y"))
        self.assertEqual(left.balance, 0)
        self.assertEqual(right.balance, 0)
        self.assertEqual(left.reason, SL.STEP_EXHAUSTED)
        self.assertEqual(right.reason, SL.STEP_RECLAIMED)
        self.assertNotEqual(left.reason, right.reason)


class SnapshotTest(unittest.TestCase):
    """``to_dict()`` 跨 ``PYTHONHASHSEED`` 逐字节稳定。"""

    def test_two_hashseeds_produce_identical_output(self):
        script = (
            "import json\n"
            "from xlly_harness.core import step_ledger as SL\n"
            "led = SL.StepLedger(50, 200)\n"
            "for n in (0, 1, 3):\n"
            "    led.record('dev-a', n)\n"
            "led.record('dev-a', 3)\n"
            "for n in range(10, 15):\n"
            "    led.record('dev-b', n)\n"
            "remote = SL.StepLedger(50, 200)\n"
            "remote.record('dev-c', 5)\n"
            "remote.record('dev-c', 7)\n"
            "led.merge(remote)\n"
            "led.reclaim('dev-b', 'operator')\n"
            "print(json.dumps(led.to_dict(), ensure_ascii=False))\n"
        )
        outputs = []
        for seed in ("0", "12345"):
            env = os.environ.copy()
            env["PYTHONHASHSEED"] = seed
            proc = subprocess.run(
                [sys.executable, "-c", script], cwd=ROOT, env=env,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(proc.returncode, 0,
                             proc.stderr.decode("utf-8", "replace"))
            self.assertTrue(proc.stdout)
            outputs.append(proc.stdout)
        self.assertEqual(outputs[0], outputs[1])
        data = json.loads(outputs[0].decode("utf-8"))
        device_ids = [block["device_id"] for block in data["devices"]]
        self.assertEqual(device_ids, sorted(device_ids))
        self.assertEqual(data["merge_marks"], sorted(data["merge_marks"]))
        # dev-a: 0,1,3,3（4 条）；dev-b: 10..14（5 条）；远端 dev-c: 5,7（2 条）
        self.assertEqual(data["used_global"], 11)


class I18nTest(unittest.TestCase):
    """文案一律走 key；语种与占位符必须整齐。"""

    def test_all_keys_have_ten_languages(self):
        self.assertEqual(len(SL.LANG_KEYS), 10)
        self.assertEqual(set(SL.LANG_KEYS),
                         {"zh", "en", "ja", "ko", "es", "fr", "de",
                          "ru", "pt", "zh-TW"})
        for msg_key, entry in SL.I18N_ENTRIES.items():
            self.assertEqual(set(entry), set(SL.LANG_KEYS), msg_key)
            for lang in SL.LANG_KEYS:
                self.assertTrue(entry[lang].strip(), (msg_key, lang))

    def test_placeholders_are_consistent_across_languages(self):
        for msg_key, entry in SL.I18N_ENTRIES.items():
            base = None
            for lang in SL.LANG_KEYS:
                found = set(_PLACEHOLDER_RE.findall(entry[lang]))
                if base is None:
                    base = found
                self.assertEqual(found, base, (msg_key, lang))

    def test_every_state_and_reason_has_a_message_key(self):
        for state in SL.STEP_STATES:
            self.assertIn(state, SL.MESSAGE_KEYS)
            self.assertIn(SL.MESSAGE_KEYS[state], SL.I18N_ENTRIES)
        for reason in SL.REASON_CODES:
            self.assertIn(reason, SL.MESSAGE_KEYS)
            self.assertIn(SL.MESSAGE_KEYS[reason], SL.I18N_ENTRIES)
        self.assertIn(SL.REPORT_SUMMARY_KEY, SL.I18N_ENTRIES)

    def test_helper_first_parameter_is_msg_key(self):
        params = list(inspect.signature(SL.format_message).parameters)
        self.assertEqual(params[0], "msg_key")

    def test_format_message_renders_and_falls_back(self):
        text = SL.format_message(SL.MESSAGE_KEYS[SL.STEP_RECLAIMED], "en",
                                 device="d1", reason="ops")
        self.assertIn("d1", text)
        self.assertIn("ops", text)
        self.assertEqual(SL.format_message("no.such.key", "en"),
                         "no.such.key")
        fallback = SL.format_message(SL.MESSAGE_KEYS[SL.STEP_OK], "xx",
                                     device="d1", balance=3)
        self.assertTrue(fallback)
        self.assertIn("d1", fallback)


class BudgetTest(unittest.TestCase):
    """文件规模、平台集中度、时钟纪律与裸 assert 的静态自查。"""

    def test_file_line_budget(self):
        text = Path(SL.__file__).read_text(encoding="utf-8")
        self.assertLessEqual(len(text.splitlines()), 1200)

    def test_function_span_budget(self):
        targets = (
            SL.format_message,
            SL.StepLedger.__init__,
            SL.StepLedger.status,
            SL.StepLedger.global_status,
            SL.StepLedger.record,
            SL.StepLedger.reclaim,
            SL.StepLedger.merge,
            SL.StepLedger.to_dict,
            SL.StepLedger.gaps,
            SL.StepLedger.duplicates,
            SL.StepLedger.report,
            SL.StepLedger._status_for,
            SL._coerce_remote,
            SL._entries_from_snapshot,
            SL._entry_from_any,
            SL._payload_digest,
            SL.StepEntry.to_dict,
            SL.Gap.to_dict,
            SL.LedgerReport.to_dict,
            SL.LedgerReport.describe,
        )
        for target in targets:
            lines, _ = inspect.getsourcelines(target)
            self.assertLessEqual(len(lines) - 1, 120, target.__qualname__)

    def test_no_platform_branches(self):
        source = Path(SL.__file__).read_text(encoding="utf-8")
        for marker in ("os.name", "sys.platform", "platform.system"):
            self.assertNotIn(marker, source)

    def test_no_clock_calls(self):
        source = Path(SL.__file__).read_text(encoding="utf-8")
        for marker in ("import time", "time.time(", "time.monotonic(",
                       "datetime.now("):
            self.assertNotIn(marker, source)

    def test_no_bare_assert_in_module(self):
        source = Path(SL.__file__).read_text(encoding="utf-8")
        bare = [line for line in source.splitlines()
                if line.strip().startswith("assert ")]
        self.assertEqual(bare, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)

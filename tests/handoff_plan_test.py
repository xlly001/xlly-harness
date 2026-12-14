# -*- coding: utf-8 -*-
"""``core.handoff_plan`` 回归：交接计划的三态结论、显式丢弃、有序步骤与预算门。

运行：
    python -m unittest tests.handoff_plan_test -v
    python -O -m unittest tests.handoff_plan_test -v
    python tests/handoff_plan_test.py

覆盖：
  · 三态各一（full / partial / blocked），且结果里不存在布尔 ``ok``；
  · ``partial`` 结论必然带非空 ``dropped``（不变量逐条断言）；
  · ``blocked`` 的判定依据 ``blocked_by`` 可读（reason_code + 人话 detail）；
  · 步骤顺序确定性：同输入两次一致、输入乱序一致、两种 ``PYTHONHASHSEED`` 子进程一致；
  · 首步 ``rollback_to is None``，后续每步指向前一个已存在的 ``step_id``；
  · 超预算降级为 ``partial`` 并点名被舍弃项；关键项自己超预算则 ``blocked``；
  · 目标缺能力的两种处理：给了 ``fallback`` 保留步骤（degraded），没给则整步 ``dropped``；
  · 计划里不存在「目标缺能力且无替代方案」的步骤（不变量）；
  · 空任务、单步任务；未知类型、源能力缺失；
  · i18n 10 语种齐全、占位符跨语种一致、可格式化、切语种生效；
  · 纯函数边界：源码不含 ``os.name`` / ``sys.platform`` / ``platform.system``，
    不 import ``os`` / ``time``，不使用裸 ``assert``。

被测模块无 IO，仍按项目惯例把数据根指到临时目录，避免包导入触碰真实 data/。
"""
import atexit
import itertools
import json
import os
import re
import shutil
import string
import subprocess
import sys
import tempfile
import unittest

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-handoff-plan-")
atexit.register(shutil.rmtree, os.environ["XLLY_DATA"], True)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import handoff_plan as HP  # noqa: E402

LANGS = HP.LANGUAGES
CAPS = ("disk", "process")


# ── 夹具构造 ─────────────────────────────────────────────────────────

def make_item(name, kind="context", **extra):
    data = {"item": name, "kind": kind}
    data.update(extra)
    return data


def make_request(items, **extra):
    data = {
        "handoff_id": "h-20261110",
        "origin": "laptop",
        "target": "cloud",
        "items": items,
        "source_caps": list(CAPS),
        "target_caps": list(CAPS),
    }
    data.update(extra)
    return data


def full_request():
    return make_request([
        make_item("session-ctx", "context", size_bytes=1000, duration_ms=100,
                  priority=5),
        make_item("workdir", "workspace", size_bytes=2000, duration_ms=200,
                  priority=3),
        make_item("warm-cache", "cache", size_bytes=500, duration_ms=50,
                  priority=1),
    ])


def partial_request():
    return make_request([
        make_item("session-ctx", "context", size_bytes=100, duration_ms=10),
        make_item("gpu-trace", "artifact", size_bytes=100, duration_ms=10,
                  requires=["gpu"], priority=1),
    ])


def blocked_request():
    return make_request([
        make_item("session-ctx", "context", size_bytes=100, duration_ms=10),
        make_item("gpu-trace", "artifact", size_bytes=100, duration_ms=10,
                  requires=["gpu"], critical=True),
    ])


def budget_request():
    return make_request([
        make_item("keep-high", "context", size_bytes=1000, duration_ms=10,
                  priority=10),
        make_item("mid", "context", size_bytes=1000, duration_ms=10,
                  priority=5),
        make_item("low-prio", "cache", size_bytes=1000, duration_ms=10,
                  priority=1),
    ], budget={"size_bytes": 2500})


def time_budget_request():
    return make_request([
        make_item("small-fast", "context", size_bytes=10, duration_ms=100,
                  priority=10),
        make_item("big-slow", "artifact", size_bytes=10, duration_ms=1000,
                  priority=1),
    ], budget={"duration_ms": 1200})


def fallback_request():
    return make_request([
        make_item("session-ctx", "context", size_bytes=100, duration_ms=10),
        make_item("gpu-trace", "artifact", size_bytes=100, duration_ms=10,
                  requires=["gpu"],
                  fallback="stream-trace-to-file"),
    ], target_caps=["disk", "process"])


def budget_critical_request():
    return make_request([
        make_item("must-have", "context", size_bytes=1000, duration_ms=10,
                  critical=True),
    ], budget={"size_bytes": 500})


def nothing_transferable_request():
    return make_request([
        make_item("weird", "quantum", size_bytes=10, duration_ms=1),
    ])


def single_request():
    return make_request([
        make_item("only-one", "context", size_bytes=10, duration_ms=1),
    ])


def single_over_budget_request():
    """单条任务但超预算（非关键）：唯一一条被舍弃，整单不可执行。"""
    return make_request([
        make_item("only-one", "context", size_bytes=1000, duration_ms=10),
    ], budget={"size_bytes": 500})


def single_critical_over_budget_request():
    """单条关键任务超预算：``dropped`` 必须点名这条关键项。"""
    return make_request([
        make_item("must-have", "context", size_bytes=1000, duration_ms=10,
                  critical=True),
    ], budget={"size_bytes": 500})


def partial_with_fallback_request():
    """partial 与 fallback 正交：既丢了一项，也有一项走了替代方案。"""
    return make_request([
        make_item("session-ctx", "context", size_bytes=100, duration_ms=10),
        make_item("gpu-trace", "artifact", size_bytes=100, duration_ms=10,
                  requires=["gpu"], priority=1),
        make_item("gpu-fallback", "artifact", size_bytes=100, duration_ms=10,
                  requires=["gpu"], fallback="stream-to-file"),
    ])


def contract(plan):
    """把四个独立承诺摊成一行，供真值表逐行比对。"""
    return (plan["conclusion"], len(plan["dropped"]), plan["is_empty"],
            plan["fallback_used"])


class ConclusionTest(unittest.TestCase):
    """三态结论与显式丢弃。"""

    def test_empty_task_is_full_with_no_steps(self):
        plan = HP.plan_handoff(make_request([]))
        self.assertEqual(plan["conclusion"], HP.HANDOFF_FULL)
        self.assertEqual(plan["steps"], [])
        self.assertEqual(plan["dropped"], [])
        self.assertEqual(plan["total_units"], 0)
        self.assertIs(plan["is_empty"], True)
        self.assertIs(plan["fallback_used"], False)
        self.assertEqual(plan["message_key"], "handoff.plan.empty")
        self.assertTrue(plan["notice"])

    def test_full_plan_keeps_every_item(self):
        plan = HP.plan_handoff(full_request())
        self.assertEqual(plan["conclusion"], HP.HANDOFF_FULL)
        self.assertEqual(len(plan["steps"]), 3)
        self.assertEqual(plan["dropped"], [])
        self.assertEqual(plan["total_units"], 3)
        self.assertIs(plan["is_empty"], False)
        self.assertIs(plan["fallback_used"], False)
        self.assertEqual(plan["counts"]["items"], 3)
        self.assertEqual(plan["counts"]["steps"], 3)
        self.assertEqual(plan["counts"]["dropped"], 0)

    def test_no_boolean_ok_field(self):
        plan = HP.plan_handoff(full_request())
        self.assertNotIn("ok", plan)
        self.assertIn(plan["conclusion"], HP.CONCLUSIONS)

    def test_partial_has_non_empty_dropped(self):
        plan = HP.plan_handoff(partial_request())
        self.assertEqual(plan["conclusion"], HP.HANDOFF_PARTIAL)
        self.assertTrue(plan["dropped"])
        self.assertEqual(len(plan["steps"]), 1)
        self.assertEqual(plan["dropped"][0]["item"], "gpu-trace")

    def test_partial_invariant_holds_for_all_partial_fixtures(self):
        for build in (partial_request, budget_request, time_budget_request):
            plan = HP.plan_handoff(build())
            self.assertEqual(plan["conclusion"], HP.HANDOFF_PARTIAL)
            self.assertTrue(plan["dropped"], msg=build.__name__)
            self.assertEqual(plan["counts"]["dropped"], len(plan["dropped"]))

    def test_dropped_record_is_explicit_and_readable(self):
        plan = HP.plan_handoff(partial_request())
        row = plan["dropped"][0]
        self.assertEqual(row["reason_code"], HP.REASON_CAPABILITY_MISSING)
        self.assertIn(row["reason_code"], HP.REASON_CODES)
        self.assertTrue(row["detail_key"])
        self.assertTrue(row["detail"].strip())
        self.assertIn("gpu-trace", row["detail"])
        self.assertFalse(row["critical"])

    def test_blocked_on_critical_capability(self):
        plan = HP.plan_handoff(blocked_request())
        self.assertEqual(plan["conclusion"], HP.HANDOFF_BLOCKED)
        self.assertEqual(plan["blocked_code"], "critical_dropped")
        self.assertTrue(plan["blocked_by"])
        self.assertTrue(plan["blocked_by"][0]["detail"].strip())
        self.assertEqual(plan["blocked_by"][0]["summary_key"],
                         "handoff.blocked.critical_dropped")
        self.assertTrue(plan["blocked_by"][0]["summary"].strip())
        self.assertNotIn("gpu-trace", [step["item"] for step in plan["steps"]])

    def test_blocked_reason_codes_are_known(self):
        plan = HP.plan_handoff(blocked_request())
        known = set(HP.REASON_CODES)
        for row in plan["blocked_by"]:
            self.assertIn(row["reason_code"], known)
            self.assertTrue(row["detail_key"])

    def test_blocked_when_critical_items_over_budget(self):
        plan = HP.plan_handoff(budget_critical_request())
        self.assertEqual(plan["conclusion"], HP.HANDOFF_BLOCKED)
        self.assertEqual(plan["blocked_code"], "critical_items_over_budget")
        self.assertEqual(plan["message_key"], "handoff.blocked.budget_critical")
        self.assertEqual(plan["steps"], [])
        self.assertTrue(plan["dropped"][0]["critical"])

    def test_blocked_when_nothing_transferable(self):
        plan = HP.plan_handoff(nothing_transferable_request())
        self.assertEqual(plan["conclusion"], HP.HANDOFF_BLOCKED)
        self.assertEqual(plan["blocked_code"], HP.REASON_NOTHING_TRANSFERABLE)
        self.assertEqual(plan["steps"], [])
        self.assertTrue(plan["blocked_by"])


class ContractTest(unittest.TestCase):
    """状态词只承诺一件事：conclusion / is_empty / fallback_used 三者正交。"""

    def test_three_readings_empty_single_and_over_budget(self):
        readings = {
            "empty": contract(HP.plan_handoff(make_request([]))),
            "single": contract(HP.plan_handoff(single_request())),
            "single_over_budget": contract(
                HP.plan_handoff(single_over_budget_request())),
        }
        self.assertEqual(readings["empty"], (HP.HANDOFF_FULL, 0, True, False))
        self.assertEqual(readings["single"], (HP.HANDOFF_FULL, 0, False, False))
        self.assertEqual(readings["single_over_budget"][0], HP.HANDOFF_BLOCKED)
        self.assertEqual(readings["single_over_budget"][1], 1)
        self.assertIs(readings["single_over_budget"][2], False)
        self.assertIs(readings["single_over_budget"][3], False)

    def test_is_empty_is_independent_of_full_status(self):
        empty = HP.plan_handoff(make_request([]))
        non_empty = HP.plan_handoff(full_request())
        self.assertEqual(empty["conclusion"], non_empty["conclusion"])
        self.assertNotEqual(empty["is_empty"], non_empty["is_empty"])
        self.assertEqual(empty["total_units"], 0)
        self.assertEqual(non_empty["total_units"], 3)

    def test_fallback_used_is_independent_of_full_status(self):
        plain = HP.plan_handoff(full_request())
        degraded = HP.plan_handoff(fallback_request())
        self.assertEqual(plain["conclusion"], HP.HANDOFF_FULL)
        self.assertEqual(degraded["conclusion"], HP.HANDOFF_FULL)
        self.assertIs(plain["fallback_used"], False)
        self.assertIs(degraded["fallback_used"], True)

    def test_partial_row_measured(self):
        plan = HP.plan_handoff(partial_request())
        self.assertEqual(contract(plan), (HP.HANDOFF_PARTIAL, 1, False, False))

    def test_partial_with_fallback_is_orthogonal(self):
        plan = HP.plan_handoff(partial_with_fallback_request())
        self.assertEqual(plan["conclusion"], HP.HANDOFF_PARTIAL)
        self.assertTrue(plan["dropped"])
        self.assertIs(plan["fallback_used"], True)
        self.assertIs(plan["is_empty"], False)

    def test_blocked_row_dropped_names_the_critical_item(self):
        for build in (blocked_request, budget_critical_request,
                      single_critical_over_budget_request):
            plan = HP.plan_handoff(build())
            self.assertEqual(plan["conclusion"], HP.HANDOFF_BLOCKED,
                             msg=build.__name__)
            self.assertTrue(plan["dropped"], msg=build.__name__)
            self.assertTrue(any(row["critical"] for row in plan["dropped"]),
                            msg=build.__name__)
            self.assertIs(plan["is_empty"], False, msg=build.__name__)

    def test_truth_table_contract(self):
        table = [
            ("empty", make_request([]), (HP.HANDOFF_FULL, 0, True, False)),
            ("all_fit", full_request(), (HP.HANDOFF_FULL, 0, False, False)),
            ("fallback_only", fallback_request(),
             (HP.HANDOFF_FULL, 0, False, True)),
            ("partial", partial_request(),
             (HP.HANDOFF_PARTIAL, 1, False, False)),
            ("blocked_critical", blocked_request(),
             (HP.HANDOFF_BLOCKED, 1, False, False)),
            ("blocked_budget", budget_critical_request(),
             (HP.HANDOFF_BLOCKED, 1, False, False)),
        ]
        for label, request, expected in table:
            self.assertEqual(contract(HP.plan_handoff(request)), expected,
                             msg=label)


class StepOrderTest(unittest.TestCase):
    """有序步骤、回滚指针与确定性。"""

    def test_first_step_has_no_rollback(self):
        plan = HP.plan_handoff(full_request())
        self.assertIsNone(plan["steps"][0]["rollback_to"])

    def test_rollback_points_to_previous_existing_step(self):
        plan = HP.plan_handoff(full_request())
        seen = []
        for step in plan["steps"]:
            if seen:
                self.assertEqual(step["rollback_to"], seen[-1])
                self.assertIn(step["rollback_to"], seen)
            seen.append(step["step_id"])

    def test_step_ids_are_contiguous_from_one(self):
        plan = HP.plan_handoff(full_request())
        self.assertEqual([step["step_id"] for step in plan["steps"]], [1, 2, 3])

    def test_steps_sorted_by_priority(self):
        plan = HP.plan_handoff(full_request())
        self.assertEqual(plan["steps"][0]["item"], "session-ctx")
        self.assertEqual(plan["steps"][-1]["item"], "warm-cache")

    def test_precondition_is_sorted_and_unique(self):
        plan = HP.plan_handoff(full_request())
        for step in plan["steps"]:
            values = step["precondition"]
            self.assertEqual(values, sorted(set(values)))
            self.assertIn("origin_readable", values)
            self.assertIn("target_accepting", values)

    def test_same_request_twice_is_byte_identical(self):
        first = HP.plan_json(full_request())
        second = HP.plan_json(full_request())
        self.assertEqual(first, second)
        self.assertTrue(first)

    def test_input_permutations_are_byte_identical(self):
        items = full_request()["items"]
        baseline = HP.plan_json(make_request(items))
        for order in itertools.permutations(items):
            self.assertEqual(HP.plan_json(make_request(list(order))), baseline)

    def test_hashseed_subprocess_outputs_agree(self):
        """两种 PYTHONHASHSEED 子进程输出必须逐字节一致。"""
        payload = json.dumps(full_request(), ensure_ascii=False)
        script = (
            "import json, sys\n"
            "sys.path.insert(0, %r)\n"
            "from xlly_harness.core import handoff_plan as H\n"
            "request = json.loads(%r)\n"
            "print(H.plan_json(request))\n"
        ) % (ROOT, payload)
        outputs = []
        for seed in ("0", "12345"):
            env = dict(os.environ)
            env["PYTHONHASHSEED"] = seed
            env["PYTHONIOENCODING"] = "utf-8"
            env["PYTHONPATH"] = ROOT
            env["XLLY_DATA"] = os.environ["XLLY_DATA"]
            proc = subprocess.run(
                [sys.executable, "-c", script], cwd=ROOT, env=env,
                capture_output=True, text=True, encoding="utf-8", timeout=180)
            self.assertEqual(proc.returncode, 0, msg=proc.stderr[-2000:])
            outputs.append(proc.stdout.strip())
        self.assertTrue(outputs[0])
        self.assertEqual(outputs[0], outputs[1])


class BudgetTest(unittest.TestCase):
    """估计值 + 上界，以及超预算的显式降级。"""

    def test_every_step_reports_estimate_and_upper(self):
        plan = HP.plan_handoff(full_request())
        for step in plan["steps"]:
            self.assertGreaterEqual(step["size_bytes"]["upper"],
                                    step["size_bytes"]["estimate"])
            self.assertGreaterEqual(step["duration_ms"]["upper"],
                                    step["duration_ms"]["estimate"])

    def test_totals_report_estimate_and_upper(self):
        plan = HP.plan_handoff(full_request())
        budget = plan["budget"]
        self.assertGreaterEqual(budget["size_bytes"]["upper"],
                                budget["size_bytes"]["estimate"])
        self.assertGreaterEqual(budget["duration_ms"]["upper"],
                                budget["duration_ms"]["estimate"])
        self.assertTrue(budget["size_bytes"]["fits"])
        self.assertFalse(budget["overflowed"])

    def test_overflow_degrades_to_partial_and_names_the_drop(self):
        plan = HP.plan_handoff(budget_request())
        self.assertEqual(plan["conclusion"], HP.HANDOFF_PARTIAL)
        self.assertEqual([row["item"] for row in plan["dropped"]], ["low-prio"])
        self.assertEqual(plan["dropped"][0]["reason_code"],
                         HP.REASON_BUDGET_SIZE)
        self.assertEqual(plan["budget"]["dropped_for_budget"], ["low-prio"])
        self.assertTrue(plan["budget"]["overflowed"])
        self.assertTrue(plan["budget"]["size_bytes"]["fits"])

    def test_time_overflow_uses_time_reason(self):
        plan = HP.plan_handoff(time_budget_request())
        self.assertEqual(plan["conclusion"], HP.HANDOFF_PARTIAL)
        self.assertEqual(plan["dropped"][0]["item"], "big-slow")
        self.assertEqual(plan["dropped"][0]["reason_code"],
                         HP.REASON_BUDGET_TIME)
        self.assertTrue(plan["budget"]["duration_ms"]["fits"])
        self.assertEqual(plan["budget"]["dropped_for_budget"], ["big-slow"])

    def test_budget_drop_detail_mentions_overflow_amount(self):
        plan = HP.plan_handoff(budget_request())
        row = plan["dropped"][0]
        self.assertTrue(row["detail"].strip())
        self.assertIn(row["item"], row["detail"])
        self.assertIn("1100", row["detail"])


class CapabilityTest(unittest.TestCase):
    """目标缺能力的两种合法处理。"""

    def test_fallback_keeps_step_and_marks_degraded(self):
        plan = HP.plan_handoff(fallback_request())
        self.assertEqual(plan["conclusion"], HP.HANDOFF_FULL)
        self.assertEqual(len(plan["steps"]), 2)
        step = [row for row in plan["steps"]
                if row["item"] == "gpu-trace"][0]
        self.assertTrue(step["degraded"])
        self.assertEqual(step["fallback"], "stream-trace-to-file")
        self.assertEqual(step["capabilities"]["resolved_by"], "fallback")
        self.assertEqual(step["capabilities"]["missing"], ["gpu"])
        self.assertTrue(step["fallback_note"])
        self.assertEqual(plan["counts"]["degraded_steps"], 1)

    def test_no_step_without_capability_or_fallback(self):
        for build in (full_request, partial_request, blocked_request,
                      fallback_request, budget_request):
            plan = HP.plan_handoff(build())
            for step in plan["steps"]:
                missing = step["capabilities"]["missing"]
                if missing:
                    self.assertTrue(step["fallback"], msg=step["item"])
                    self.assertEqual(step["capabilities"]["resolved_by"],
                                     "fallback")

    def test_unknown_kind_is_dropped_not_guessed(self):
        plan = HP.plan_handoff(nothing_transferable_request())
        self.assertEqual(plan["dropped"][0]["reason_code"],
                         HP.REASON_UNSUPPORTED_KIND)
        self.assertIn("quantum", plan["dropped"][0]["detail"])

    def test_source_capability_missing_is_dropped(self):
        req = make_request([
            make_item("tape-archive", "artifact", source_requires=["tape"]),
            make_item("session-ctx", "context"),
        ])
        plan = HP.plan_handoff(req)
        self.assertEqual(plan["conclusion"], HP.HANDOFF_PARTIAL)
        self.assertEqual(plan["dropped"][0]["item"], "tape-archive")
        self.assertEqual(plan["dropped"][0]["reason_code"],
                         HP.REASON_SOURCE_CAPABILITY_MISSING)


class EdgeCaseTest(unittest.TestCase):
    """空任务、单步任务与输出可序列化。"""

    def test_single_step_task(self):
        plan = HP.plan_handoff(single_request())
        self.assertEqual(len(plan["steps"]), 1)
        self.assertEqual(plan["steps"][0]["step_id"], 1)
        self.assertIsNone(plan["steps"][0]["rollback_to"])
        self.assertEqual(plan["conclusion"], HP.HANDOFF_FULL)

    def test_missing_duration_defaults_to_zero(self):
        plan = HP.plan_handoff(make_request([make_item("x", "context")]))
        self.assertEqual(plan["steps"][0]["duration_ms"]["estimate"], 0)

    def test_duration_supported_in_seconds(self):
        plan = HP.plan_handoff(make_request([
            make_item("x", "context", duration_s=1.5)]))
        self.assertEqual(plan["steps"][0]["duration_ms"]["estimate"], 1500)

    def test_plan_is_json_native(self):
        plan = HP.plan_handoff(full_request())
        text = json.dumps(plan, ensure_ascii=False, sort_keys=True)
        self.assertTrue(text)
        self.assertEqual(json.loads(text)["schema"], HP.SCHEMA)
        self.assertEqual(json.loads(text)["version"], HP.VERSION)

    def test_plan_json_uses_compact_separators(self):
        text = HP.plan_json(full_request())
        self.assertNotIn('": ', text)
        self.assertIn('","', text)


class I18nTest(unittest.TestCase):
    """词条完整性、占位符一致性与切语种。"""

    def test_every_entry_has_all_languages(self):
        for entry_key, entry in HP.I18N_ENTRIES.items():
            self.assertEqual(set(entry), set(LANGS), msg=entry_key)

    def test_every_translation_is_non_empty(self):
        for entry_key, entry in HP.I18N_ENTRIES.items():
            for lang in LANGS:
                self.assertTrue(entry[lang].strip(), msg=(entry_key, lang))

    def test_placeholders_consistent_across_languages(self):
        formatter = string.Formatter()
        for entry_key, entry in HP.I18N_ENTRIES.items():
            reference = None
            for lang in LANGS:
                fields = {field for _literal, field, _spec, _conv
                          in formatter.parse(entry[lang]) if field}
                if reference is None:
                    reference = fields
                self.assertEqual(fields, reference, msg=(entry_key, lang))

    def test_placeholders_are_formattable(self):
        formatter = string.Formatter()
        for entry_key, entry in HP.I18N_ENTRIES.items():
            fields = {field for _literal, field, _spec, _conv
                      in formatter.parse(entry["zh"]) if field}
            sample = {field: "X" for field in fields}
            for lang in LANGS:
                self.assertTrue(entry[lang].format(**sample), msg=(entry_key, lang))

    def test_keys_are_ascii_dotted(self):
        for entry_key in HP.I18N_ENTRIES:
            self.assertRegex(entry_key, r"^[a-z0-9]+(\.[a-z0-9_]+)+$")
            self.assertIsNone(re.search(r"[\u4e00-\u9fff]", entry_key))

    def test_localize_switches_language(self):
        zh = HP.localize("handoff.plan.full", "zh", items=1, steps=1)
        en = HP.localize("handoff.plan.full", "en", items=1, steps=1)
        self.assertNotEqual(zh, en)
        self.assertIn("1", zh)
        self.assertIn("1", en)
        self.assertEqual(HP.localize("handoff.plan.full", "xx", items=1, steps=1),
                         zh)

    def test_notice_uses_message_key(self):
        plan = HP.plan_handoff(partial_request())
        self.assertIn(plan["message_key"], HP.I18N_ENTRIES)
        self.assertEqual(HP.localize(plan["message_key"], "zh",
                                     **plan["message_params"]),
                         plan["notice"])
        self.assertTrue(plan["notice"])


class PurityTest(unittest.TestCase):
    """纯函数边界：无平台分支、无时钟、无 IO、无裸断言。"""

    def test_has_no_platform_branch_strings(self):
        with open(os.path.join(ROOT, "xlly_harness", "core", "handoff_plan.py"),
                  "r", encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn("os.name", source)
        self.assertNotIn("sys.platform", source)
        self.assertNotIn("platform.system", source)

    def test_has_no_clock_or_os_import(self):
        with open(os.path.join(ROOT, "xlly_harness", "core", "handoff_plan.py"),
                  "r", encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn("import os", source)
        self.assertNotIn("import time", source)
        self.assertNotIn("from time", source)

    def test_has_no_bare_assert_statement(self):
        with open(os.path.join(ROOT, "xlly_harness", "core", "handoff_plan.py"),
                  "r", encoding="utf-8") as handle:
            lines = handle.readlines()
        offenders = [line for line in lines
                     if line.lstrip().startswith("assert ")]
        self.assertEqual(offenders, [])

    def test_does_not_touch_filesystem(self):
        with open(os.path.join(ROOT, "xlly_harness", "core", "handoff_plan.py"),
                  "r", encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn("open(", source)
        self.assertNotIn("save_json", source)
        self.assertNotIn("load_json", source)


if __name__ == "__main__":
    unittest.main(verbosity=2)

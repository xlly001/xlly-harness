# -*- coding: utf-8 -*-
"""审批记忆（动作类别 × 风险等级）回归（2026-11-10）。

锁死的事实
----------
1. 粒度是「动作类别」，不是具体命令：``write_file`` 批准后 ``apply_patch`` 命中；
2. 同类别风险升高必须重新询问（``risk_raised``），降级与超上限同理；
3. ``critical`` 永不记忆，上限配成 ``critical`` 也会被压回 ``dangerous``；
4. 三种失效条件都实测：用户撤销、会话结束、超过 N 天；
5. 审计 JSONL 每次「记住 / 命中 / 降级」都有记录，且带时间戳与会话 id；
6. 文件与函数行数门禁（单文件 ≤1200 行、单函数 ≤120 行）由源码 AST 自检。

用法：``python tests/approval_memory_core_test.py``（退出码 0 表示通过）。
"""
from __future__ import annotations

import ast
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_DATA_ROOT = tempfile.mkdtemp(prefix="xlly-approval-memory-core-")
os.environ["XLLY_DATA"] = _DATA_ROOT       # 强制赋值：不用 setdefault
os.environ.pop("XLLY_APPROVAL_MEMORY_MAX_RISK", None)
os.environ.pop("XLLY_APPROVAL_MEMORY_MAX_AGE_DAYS", None)
os.environ.pop("XLLY_APPROVAL_MEMORY_ENABLED", None)

from xlly_harness.core import approval_memory as am   # noqa: E402
from xlly_harness import i18n as _i18n                # noqa: E402


def tearDownModule():
    shutil.rmtree(_DATA_ROOT, ignore_errors=True)


class FakeClock:
    def __init__(self, start=1000.0):
        self.t = float(start)

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += float(seconds)
        return self.t


def _log(name):
    return os.path.join(_DATA_ROOT, name)


class TestI18nAndStructure(unittest.TestCase):
    def test_all_languages_complete(self):
        self.assertEqual(am.missing_translations(), {})
        self.assertEqual(tuple(am.LANGS), tuple(_i18n.LANGS))
        for key in am.i18n_keys():
            self.assertTrue(key.startswith(am.I18N_PREFIX), key)

    def test_no_platform_branch_or_third_party(self):
        tree = ast.parse(Path(am.__file__).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value,
                                                              ast.Name):
                self.assertFalse(
                    (node.value.id, node.attr) in (("os", "name"),
                                                   ("platform", "system")),
                    "出现平台分支：%s.%s" % (node.value.id, node.attr))
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertIn(alias.name.split(".")[0],
                                  ("json", "os", "threading", "time"))
            if isinstance(node, ast.ImportFrom) and node.level == 0:
                self.assertIn((node.module or "").split(".")[0],
                              ("__future__",))

    def test_line_and_function_budget(self):
        path = Path(am.__file__)
        lines = path.read_text(encoding="utf-8").splitlines()
        self.assertLessEqual(len(lines), 1200, "单文件超过 1200 行")
        tree = ast.parse("\n".join(lines))
        worst = []
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                body = node.end_lineno - node.lineno
                worst.append((body, node.name))
        worst.sort(reverse=True)
        self.assertTrue(worst, "没有解析到任何函数")
        self.assertLessEqual(worst[0][0], 120,
                             "函数 %s 函数体 %d 行超过 120" % (worst[0][1],
                                                               worst[0][0]))


class TestCategoryGranularity(unittest.TestCase):
    """粒度断言：同类别不同命令命中；不同类别不命中。"""

    def setUp(self):
        self.path = _log("granularity.jsonl")
        self.m = am.ApprovalMemory("sess-g", audit_path=self.path)

    def test_same_category_different_tool_hits(self):
        self.assertEqual(am.category_for(tool="write_file"), "write")
        self.assertEqual(am.category_for(tool="apply_patch"), "write")
        self.assertEqual(
            self.m.evaluate(tool="write_file", risk="caution")["basis"],
            "first_time")
        self.assertTrue(self.m.remember(tool="write_file",
                                        risk="caution")["ok"])
        got = self.m.evaluate(tool="apply_patch", risk="caution")
        self.assertEqual(got["action"], "allow")
        self.assertEqual(got["basis"], "memory")

    def test_different_category_misses(self):
        self.m.remember(tool="write_file", risk="caution")
        got = self.m.evaluate(tool="delete_file", risk="caution")
        self.assertEqual(got["action"], "confirm")
        self.assertEqual(got["basis"], "first_time")

    def test_unknown_tool_does_not_share_category(self):
        self.assertEqual(am.category_for(tool="weird_alpha_tool"),
                         "tool:weird_alpha_tool")
        self.m.remember(tool="write_file", risk="caution")
        got = self.m.evaluate(tool="weird_alpha_tool", risk="caution")
        self.assertEqual(got["action"], "confirm")


class TestRiskEscalation(unittest.TestCase):
    """风险升高 / 超上限 / critical 三条重问路径。"""

    def setUp(self):
        self.path = _log("risk.jsonl")
        self.m = am.ApprovalMemory("sess-r", max_risk="dangerous",
                                   audit_path=self.path)

    def test_higher_risk_asks_again(self):
        self.m.remember(tool="run_shell", risk="caution")
        self.assertEqual(
            self.m.evaluate(tool="run_shell", risk="caution")["action"],
            "allow")
        got = self.m.evaluate(tool="run_shell", risk="dangerous")
        self.assertEqual(got["action"], "confirm")
        self.assertEqual(got["basis"], "risk_raised")
        self.assertEqual(got["remembered_risk"], "caution")

    def test_lower_risk_still_hits(self):
        self.m.remember(tool="run_shell", risk="dangerous")
        got = self.m.evaluate(tool="run_shell", risk="safe")
        self.assertEqual(got["action"], "allow")

    def test_over_cap_never_remembered(self):
        m = am.ApprovalMemory("sess-cap", max_risk="caution",
                              audit_path=_log("cap.jsonl"))
        self.assertEqual(m.evaluate(tool="write_file", risk="dangerous")["basis"],
                         "over_cap")
        got = m.remember(tool="write_file", risk="dangerous")
        self.assertFalse(got["ok"])
        self.assertEqual(got["why"], "over_cap")
        self.assertEqual(m.snapshot()["entries"], [])

    def test_critical_never_remembered_even_if_cap_is_critical(self):
        m = am.ApprovalMemory("sess-crit", max_risk="critical",
                              audit_path=_log("crit.jsonl"))
        self.assertEqual(m.max_risk, "dangerous")     # 上限天花板
        got = m.remember(tool="write_file", risk="critical")
        self.assertFalse(got["ok"])
        self.assertEqual(got["why"], "red_line_critical")
        self.assertEqual(m.evaluate(tool="write_file",
                                    risk="critical")["basis"],
                         "red_line_critical")

    def test_unknown_risk_fails_closed(self):
        got = self.m.evaluate(tool="write_file", risk="Ultra")
        self.assertEqual(got["action"], "confirm")
        self.assertEqual(got["basis"], "unknown_risk")
        self.assertFalse(self.m.remember(tool="write_file", risk="Ultra")["ok"])

    def test_default_cap_is_caution(self):
        m = am.ApprovalMemory("sess-default", audit_path=_log("def.jsonl"))
        self.assertEqual(m.max_risk, am.DEFAULT_MAX_RISK)
        self.assertEqual(m.max_risk, "caution")


class TestInvalidation(unittest.TestCase):
    """三种失效条件：撤销 / 会话结束 / 超过 N 天。"""

    def test_user_revoke(self):
        path = _log("revoke.jsonl")
        m = am.ApprovalMemory("sess-rv", audit_path=path)
        m.remember(tool="write_file", risk="caution")
        self.assertEqual(m.evaluate(tool="write_file", risk="caution")["action"],
                         "allow")
        self.assertEqual(m.revoke(category="write"), 1)
        self.assertEqual(m.evaluate(tool="write_file", risk="caution")["basis"],
                         "first_time")
        events = [r["event"] for r in am.read_records(path=path)]
        self.assertIn(am.EVENT_REVOKE, events)

    def test_session_end_and_registry(self):
        m = am.ApprovalMemory.for_session("sess-end",
                                          audit_path=_log("end.jsonl"))
        m.remember(tool="write_file", risk="caution")
        self.assertTrue(am.ApprovalMemory.is_session_active("sess-end"))
        self.assertTrue(am.ApprovalMemory.end_session("sess-end"))
        self.assertFalse(am.ApprovalMemory.is_session_active("sess-end"))
        fresh = am.ApprovalMemory.for_session("sess-end",
                                              audit_path=_log("end2.jsonl"))
        self.assertEqual(fresh.evaluate(tool="write_file",
                                        risk="caution")["basis"],
                         "first_time")

    def test_close_invalidates_and_audits(self):
        path = _log("close.jsonl")
        m = am.ApprovalMemory("sess-close", audit_path=path)
        m.remember(tool="write_file", risk="caution")
        self.assertTrue(m.close())
        self.assertEqual(m.evaluate(tool="write_file", risk="caution")["basis"],
                         "session_closed")
        events = [r["event"] for r in am.read_records(path=path)]
        self.assertIn(am.EVENT_SESSION_END, events)
        self.assertFalse(m.close())                   # 幂等

    def test_max_age_days_expiry(self):
        clock = FakeClock()
        path = _log("age.jsonl")
        m = am.ApprovalMemory("sess-age", max_age_days=2, clock=clock,
                              audit_path=path)
        m.remember(tool="write_file", risk="caution")
        self.assertEqual(m.evaluate(tool="write_file", risk="caution")["action"],
                         "allow")
        clock.advance(2 * 86400 + 1)
        got = m.evaluate(tool="write_file", risk="caution")
        self.assertEqual(got["action"], "confirm")
        self.assertEqual(got["basis"], "first_time")
        events = [r["event"] for r in am.read_records(path=path)]
        self.assertIn(am.EVENT_EXPIRE, events)

    def test_empty_session_never_remembers(self):
        m = am.ApprovalMemory("", audit_path=_log("no.jsonl"))
        self.assertEqual(m.evaluate(tool="write_file", risk="caution")["basis"],
                         "no_session")
        self.assertFalse(m.remember(tool="write_file", risk="caution")["ok"])

    def test_disabled_never_remembers(self):
        m = am.ApprovalMemory("sess-off", enabled=False,
                              audit_path=_log("off.jsonl"))
        self.assertEqual(m.evaluate(tool="write_file", risk="caution")["basis"],
                         "disabled")
        self.assertFalse(m.remember(tool="write_file", risk="caution")["ok"])


class TestAuditTrail(unittest.TestCase):
    def test_remember_hit_downgrade_are_recorded(self):
        path = _log("audit.jsonl")
        m = am.ApprovalMemory("sess-audit", max_risk="dangerous",
                              audit_path=path)
        m.remember(tool="write_file", risk="caution")
        m.evaluate(tool="apply_patch", risk="caution")       # hit
        m.evaluate(tool="apply_patch", risk="dangerous")     # downgrade

        records = am.read_records(path=path)
        events = [r["event"] for r in records]
        self.assertEqual(events, [am.EVENT_REMEMBER, am.EVENT_HIT,
                                  am.EVENT_DOWNGRADE])
        for record in records:
            self.assertTrue(record["ts"])
            self.assertIsInstance(record["ts_epoch"], float)
            self.assertEqual(record["session"], "sess-audit")
            self.assertEqual(record["category"], "write")
        self.assertEqual(records[2]["basis"], "risk_raised")
        self.assertEqual(records[1]["remembered_risk"], "caution")

    def test_audit_failure_is_explicit(self):
        bad = os.path.join(_DATA_ROOT, "audit-is-a-dir")
        os.makedirs(bad, exist_ok=True)
        m = am.ApprovalMemory("sess-bad", audit_path=bad)
        got = m.remember(tool="write_file", risk="caution")
        self.assertTrue(got["ok"])                 # 记忆本身成功
        self.assertFalse(got["audit_ok"])          # 但审计失败必须显式
        self.assertTrue(got["audit_error"])
        self.assertTrue(m.last_audit_error)


class TestSnapshot(unittest.TestCase):
    def test_snapshot_has_no_command_text(self):
        m = am.ApprovalMemory("sess-snap", audit_path=_log("snap.jsonl"))
        m.remember(category="write", risk="caution")
        snap = m.snapshot()
        self.assertEqual(snap["session"], "sess-snap")
        self.assertEqual(len(snap["entries"]), 1)
        self.assertEqual(snap["entries"][0]["category"], "write")
        self.assertEqual(snap["entries"][0]["risk"], "caution")


if __name__ == "__main__":
    unittest.main(verbosity=2)

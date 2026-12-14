# -*- coding: utf-8 -*-
"""审批记忆与批量审批测试（AC136.84.1–.8）。

- 使用独立临时数据根，绝不读写真实用户目录；
- 不 skip、不依赖网络、不依赖第三方库；
- 四条核心反例全部是「实测断言」，不是注释宣称。
"""
import ast
import os
import shutil
import sys
import tempfile
import unittest

_ROOT = tempfile.mkdtemp(prefix="xlly-approval-memory-")
os.environ["XLLY_DATA"] = _ROOT       # 强制赋值：不用 setdefault，避免落到真实根
os.environ.pop("XLLY_APPROVAL_MEMORY_MAX_RISK", None)
os.environ.pop("XLLY_APPROVAL_MEMORY_BATCH_LIMIT", None)
os.environ.pop("XLLY_APPROVAL_MEMORY_TTL", None)

# [2026-11-10 补引导] `python tests/x.py` 时 sys.path[0] 是 tests/，不含仓库根；
# 只在 `-m unittest` 下能 import 到 xlly_harness。run_quick 用 `python tests/x.py`
# 拉起子进程，少了这段登记后必红。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401  —— 导入即把仓库根放进 sys.path

from xlly_harness.safety import approval_memory as am          # noqa: E402
from xlly_harness import i18n as _i18n                        # noqa: E402


def tearDownModule():
    shutil.rmtree(_ROOT, ignore_errors=True)


class FakeClock:
    def __init__(self, start=1000.0):
        self.t = float(start)

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += float(seconds)
        return self.t


class TestI18nAndStatic(unittest.TestCase):
    """AC136.84.8 附带：文案齐全、零第三方、无平台分支。"""

    def test_all_languages_complete(self):
        self.assertEqual(am._missing_translations(), {})
        self.assertEqual(tuple(am.LANGS), tuple(_i18n.LANGS))
        for key in am._i18n_keys():
            self.assertTrue(key.startswith("safety.approval_memory."), key)

    def test_source_has_no_platform_or_third_party(self):
        with open(am.__file__, "r", encoding="utf-8") as f:
            src = f.read()
        for bad in ("os.name", "platform.system", "textual", "import rich"):
            self.assertNotIn(bad, src)
        for mod in ("hashlib", "json", "os", "threading", "time"):
            self.assertIn("import %s" % mod, src)

    def test_top_level_imports_are_stdlib_only(self):
        # 字符串搜 "import rich" 只能抓已知名字；这里按 AST 检查顶层导入全集，
        # 第三方 import 只允许写在函数体内（AGENTS.md 可选依赖纪律）。
        with open(am.__file__, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read())
        allowed = {"__future__", "hashlib", "json", "os", "threading", "time"}
        mods = set()
        for node in tree.body:
            if isinstance(node, ast.Import):
                mods.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                mods.add(str(node.module or "").split(".")[0])
        self.assertEqual(mods - allowed, set(),
                         "顶层出现非标准库导入：%s" % sorted(mods - allowed))

    def test_local_catalog_wins_over_duplicate_global_keys(self):
        # i18n.py 里有同名 key（语义不同，本轮不可改）；本地表必须优先，
        # 不能让全局表静默覆盖本模块文案（判据 7 的运行时证据）。
        dup = [k for k in am._i18n_keys() if k in _i18n._MESSAGES]
        self.assertTrue(dup, "预期存在与 i18n.py 同名的 key，否则本用例失去意义")
        lang = _i18n.current() or "zh"
        if lang not in am.LANGS:
            lang = "zh"
        for key in dup:
            self.assertEqual(am._t(key), am._MESSAGES[key][lang], key)


class TestMemoryHitAndChange(unittest.TestCase):
    """AC136.84.1 / .2：记忆命中与参数特征失效。"""

    def setUp(self):
        self.m = am.ApprovalMemory("sess-hit", max_risk="caution",
                                   audit_path=os.path.join(_ROOT, "am-hit.log"))

    def test_first_then_remembered(self):
        args = {"path": "/tmp/a"}
        first = self.m.evaluate("write_file", args)
        self.assertEqual(first["action"], "confirm")
        self.assertEqual(first["basis"], "first_time")
        self.assertTrue(first["eligible"])

        approved = self.m.approve("write_file", args)
        self.assertTrue(approved["approved"])

        second = self.m.evaluate("write_file", args)
        self.assertEqual(second["action"], "allow")
        self.assertEqual(second["basis"], "memory")
        # 行为对照：第一次 confirm / 第二次 allow
        self.assertNotEqual(first["action"], second["action"])

    def test_changed_path_must_ask_again(self):
        a = {"path": "/tmp/a"}
        self.m.approve("write_file", a)
        self.assertEqual(self.m.evaluate("write_file", a)["action"], "allow")

        b = {"path": "/tmp/b"}
        self.assertNotEqual(am._digest("write_file", a),
                            am._digest("write_file", b))
        again = self.m.evaluate("write_file", b)
        self.assertEqual(again["action"], "confirm")
        self.assertEqual(again["basis"], "args_changed")

    def test_sensitive_path_from_tmp_a_is_never_memory(self):
        args = {"path": "/tmp/a"}
        self.m.approve("write_file", args)
        self.assertEqual(self.m.evaluate("write_file", args)["action"], "allow")

        sensitive = {"path": "/etc/passwd"}
        got = self.m.evaluate("write_file", sensitive)
        self.assertEqual(got["action"], "confirm")
        # 用真实分类器时 /etc/passwd 应被抬到 dangerous（超过默认上限）
        self.assertIn(got["risk"], ("dangerous", "critical"))
        self.assertFalse(got["eligible"])

    def test_critical_asked_even_if_same_digest_remembered(self):
        args = {"path": "/tmp/a"}
        self.m.approve("write_file", args)
        self.assertEqual(self.m.evaluate("write_file", args)["action"], "allow")

        raised = self.m.evaluate("write_file", args, risk="critical")
        self.assertEqual(raised["action"], "confirm")
        self.assertEqual(raised["basis"], "red_line_critical")
        self.assertFalse(raised["eligible"])


class TestHardRedLines(unittest.TestCase):
    """AC136.84.3 / .4：critical 与未登记工具永不记忆。"""

    def setUp(self):
        self.m = am.ApprovalMemory("sess-red", max_risk="dangerous",
                                   audit_path=os.path.join(_ROOT, "am-red.log"))

    def test_critical_never_stored(self):
        got = self.m.remember("write_file", {"path": "/tmp/a"}, risk="critical")
        self.assertFalse(got["ok"])
        self.assertEqual(got["why"], "red_line_critical")
        self.assertEqual(self.m.snapshot()["entries"], [])
        self.assertEqual(
            self.m.evaluate("write_file", {"path": "/tmp/a"},
                            risk="critical")["basis"], "red_line_critical")

    def test_critical_cap_is_clamped(self):
        # 即使配置上限写成 critical，记忆上限也只到 dangerous
        self.assertEqual(am._effective_cap("critical"), "dangerous")

    def test_programmatic_approve_refuses_critical_by_default(self):
        d = self.m.approve("write_file", {"path": "/tmp/c"}, risk="critical")
        self.assertFalse(d["approved"])
        self.assertEqual(d["basis"], "red_line_critical")

    def test_single_human_approval_of_critical_allowed_but_not_remembered(self):
        d = self.m.handle_choice("write_file", {"path": "/tmp/c"}, "approve",
                                 risk="critical")
        self.assertTrue(d["approved"])
        self.assertFalse(d.get("remembered"))
        self.assertEqual(
            self.m.evaluate("write_file", {"path": "/tmp/c"},
                            risk="critical")["action"], "confirm")

    def test_unregistered_tool_never_stored(self):
        tool = "totally_unregistered_tool_xyz"
        got = self.m.remember(tool, {"x": 1}, risk="safe")
        self.assertFalse(got["ok"])
        self.assertEqual(got["why"], "red_line_unregistered")
        d = self.m.evaluate(tool, {"x": 1}, risk="safe")
        self.assertEqual(d["action"], "confirm")
        self.assertEqual(d["basis"], "red_line_unregistered")

    def test_over_cap_is_not_remembered(self):
        m = am.ApprovalMemory("sess-cap", max_risk="caution",
                              audit_path=os.path.join(_ROOT, "am-cap.log"))
        d = m.evaluate("write_file", {"path": "/tmp/a"}, risk="dangerous")
        self.assertEqual(d["action"], "confirm")
        self.assertEqual(d["basis"], "over_cap")
        self.assertFalse(m.remember("write_file", {"path": "/tmp/a"},
                                    risk="dangerous")["ok"])

    def test_closed_session_cannot_approve(self):
        self.m.close()
        got = self.m.approve("write_file", {"path": "/tmp/a"}, risk="safe",
                             allow_red_line=True)
        self.assertFalse(got["approved"])
        self.assertEqual(got["basis"], "session_closed")


class TestBatchApproval(unittest.TestCase):
    """AC136.84.5：批量审批不构成红线旁路。"""

    def setUp(self):
        self.m = am.ApprovalMemory("sess-batch", max_risk="caution",
                                   batch_limit=8,
                                   audit_path=os.path.join(_ROOT, "am-batch.log"))
        self.items = [
            ("write_file", {"path": "/tmp/ok1"}, "safe"),
            ("write_file", {"path": "/tmp/ok2"}, "safe"),
            ("run_shell", {"command": "rm -rf /"}, "critical"),
            ("totally_unregistered_tool_xyz", {"x": 1}, "safe"),
        ]

    def test_queue_limit_and_red_line_preview(self):
        items = [("write_file", {"path": "/tmp/q%d" % i}, "safe")
                 for i in range(10)]
        q = self.m.build_queue(items, limit=3)
        self.assertEqual(q["listed"], 3)
        self.assertEqual(q["remaining"], 7)
        self.assertTrue(q["truncated"])
        self.assertTrue(q["notice"])

    def test_allow_all_does_not_pass_red_lines(self):
        q = self.m.build_queue(self.items)
        out = self.m.apply_batch(q, choice="allow_all")
        by_index = {r["index"]: r for r in out["results"]}

        self.assertTrue(by_index[0]["approved"])
        self.assertTrue(by_index[1]["approved"])
        self.assertFalse(by_index[2]["approved"])
        self.assertEqual(by_index[2]["basis"], "red_line_critical")
        self.assertFalse(by_index[3]["approved"])
        self.assertEqual(by_index[3]["basis"], "red_line_unregistered")
        self.assertEqual(out["summary"]["deferred"], 2)
        self.assertEqual(sorted(out["red_line_deferred"]), [2, 3])

        # 关键断言：批量走完后 critical 仍然没有记忆，下一次还要问
        again = self.m.evaluate("run_shell", {"command": "rm -rf /"},
                                risk="critical")
        self.assertEqual(again["action"], "confirm")
        self.assertEqual(again["basis"], "red_line_critical")

    def test_deny_all(self):
        q = self.m.build_queue(self.items)
        out = self.m.apply_batch(q, choice="deny_all")
        self.assertTrue(all(not r["approved"] for r in out["results"]))
        self.assertEqual(out["summary"]["denied"], 4)

    def test_per_item_critical_requires_explicit_true_and_is_not_remembered(self):
        q = self.m.build_queue(self.items)
        out = self.m.apply_batch(q, choice="per_item",
                                 per_item={0: True, 1: False, 2: True, 3: True})
        by_index = {r["index"]: r for r in out["results"]}
        self.assertTrue(by_index[0]["approved"])
        self.assertFalse(by_index[1]["approved"])
        self.assertTrue(by_index[2]["approved"])
        self.assertEqual(by_index[2]["basis"], "human_explicit")
        self.assertFalse(by_index[2]["remembered"])
        self.assertTrue(by_index[3]["approved"])   # 未登记工具，人工显式放行
        self.assertFalse(by_index[3]["remembered"])

        # 显式放行也不写记忆：下一次 critical 仍然要问
        self.assertEqual(
            self.m.evaluate("run_shell", {"command": "rm -rf /"},
                            risk="critical")["action"], "confirm")

    def test_per_item_missing_defaults_to_deny(self):
        q = self.m.build_queue(self.items)
        out = self.m.apply_batch(q, choice="per_item", per_item={0: True})
        by_index = {r["index"]: r for r in out["results"]}
        for idx in (1, 2, 3):
            self.assertFalse(by_index[idx]["approved"])
            self.assertEqual(by_index[idx]["basis"], "per_item_missing")

    def test_memory_hit_is_traced_in_batch(self):
        self.m.approve("write_file", {"path": "/tmp/ok1"}, risk="safe")
        q = self.m.build_queue(self.items[:2])
        out = self.m.apply_batch(q, choice="allow_all")
        self.assertEqual(out["results"][0]["basis"], "memory")
        self.assertTrue(out["results"][0]["approved"])

    def test_truncated_batch_reports_untouched_items(self):
        # 截断不是「全部处理完」：未列出的条目必须显式计数，不能被静默吞掉
        items = [("write_file", {"path": "/tmp/t%d" % i}, "safe")
                 for i in range(10)]
        q = self.m.build_queue(items, limit=3)
        self.assertEqual(q["remaining"], 7)
        out = self.m.apply_batch(q, choice="deny_all")
        self.assertEqual(len(out["results"]), 3)
        self.assertEqual(out["summary"]["denied"], 3)
        self.assertEqual(out["summary"]["not_listed"], 7)
        self.assertEqual(out["remaining"], 7)

    def test_allow_all_over_cap_is_deferred_but_not_labelled_red_line(self):
        # over_cap 是策略上限，不是红线：必须 deferred，但不能冒充红线延迟
        items = [("write_file", {"path": "/tmp/over"}, "dangerous")]
        q = self.m.build_queue(items)
        out = self.m.apply_batch(q, choice="allow_all")
        r = out["results"][0]
        self.assertFalse(r["approved"])
        self.assertEqual(r["basis"], "over_cap")
        self.assertEqual(out["summary"]["deferred"], 1)
        self.assertEqual(out["red_line_deferred"], [])
        # 再次判定仍然要问，且没有被写进记忆
        self.assertEqual(self.m.evaluate("write_file", {"path": "/tmp/over"},
                                         risk="dangerous")["basis"], "over_cap")

    def test_per_item_none_means_unspecified_not_false(self):
        # {index: None} 是「没指定」，不是「点了拒绝」：basis 必须是 missing
        q = self.m.build_queue(self.items[:2])
        out = self.m.apply_batch(q, choice="per_item",
                                 per_item={0: True, 1: None})
        by_index = {r["index"]: r for r in out["results"]}
        self.assertTrue(by_index[0]["approved"])
        self.assertFalse(by_index[1]["approved"])
        self.assertEqual(by_index[1]["basis"], "per_item_missing")


class TestTimeoutFailClosed(unittest.TestCase):
    """AC136.84.6：超时按拒绝处理，并说明任务状态与可续性。"""

    def setUp(self):
        self.m = am.ApprovalMemory("sess-timeout",
                                   audit_path=os.path.join(_ROOT, "am-to.log"))

    def test_timeout_is_denial(self):
        d = self.m.handle_choice("write_file", {"path": "/tmp/a"},
                                 choice="timeout", risk="safe", timeout=5)
        self.assertEqual(d["action"], "deny")
        self.assertEqual(d["basis"], "timeout")
        self.assertFalse(d["approved"])
        self.assertEqual(d["task_state"], "paused")
        self.assertFalse(d["executed"])
        self.assertTrue(d["resumable"])
        self.assertIn("5", d["reason"])
        self.assertTrue(d["resume_hint"])

    def test_timeout_is_audited(self):
        path = os.path.join(_ROOT, "am-to-audit.log")
        m = am.ApprovalMemory("sess-timeout-audit", audit_path=path)
        d = m.handle_choice("write_file", {"path": "/tmp/t"},
                            choice="timeout", risk="safe", timeout=7)
        recs = am._records(session="sess-timeout-audit", event="deny", path=path)
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["basis"], "timeout")
        self.assertTrue(recs[0]["fail_closed"])
        self.assertEqual(recs[0]["task_state"], "paused")
        self.assertTrue(recs[0]["resumable"])
        self.assertEqual(recs[0]["timeout_seconds"], 7)
        self.assertEqual(d["digest"], recs[0]["digest"])

    def test_empty_or_cancelled_is_denial(self):
        for choice in ("", None, "cancelled"):
            d = self.m.handle_choice("write_file", {"path": "/tmp/%s" % choice},
                                     choice=choice, risk="safe")
            self.assertEqual(d["action"], "deny")
            self.assertFalse(d["approved"])
            self.assertEqual(d["task_state"], "paused")

    def test_no_answer_has_its_own_semantics_not_timeout(self):
        # 「无回答」不是「超时」，也不是「人拒绝」：三套状态各有独立语义
        d = self.m.handle_choice("write_file", {"path": "/tmp/na"},
                                 choice="cancelled", risk="safe")
        self.assertEqual(d["action"], "deny")
        self.assertEqual(d["basis"], "no_answer")
        self.assertEqual(d["reason_key"], "safety.approval_memory.no_answer")
        self.assertEqual(d["resume_hint"], d["reason"])
        self.assertNotIn("timeout_seconds", d)
        self.assertTrue(d["fail_closed"])
        self.assertEqual(d["task_state"], "paused")
        self.assertFalse(d["executed"])
        self.assertTrue(d["resumable"])
        self.assertIn("safety.approval_memory.no_answer", am._i18n_keys())

    def test_bad_timeout_value_falls_back_instead_of_crashing(self):
        # 非法超时值必须回退默认值并照常 fail-closed，不能 500 / 静默放行
        for bad in ("not-a-number", None, -5):
            d = self.m.handle_choice("write_file", {"path": "/tmp/bad-%s" % bad},
                                     choice="timeout", risk="safe", timeout=bad)
            self.assertEqual(d["basis"], "timeout")
            self.assertFalse(d["approved"])
            self.assertEqual(d["timeout_seconds"], am.DEFAULT_CONFIRM_TIMEOUT)
            self.assertIn(str(am.DEFAULT_CONFIRM_TIMEOUT), d["reason"])


class TestDenyRevokesMemory(unittest.TestCase):
    """显式拒绝撤销记忆；非人拒绝（超时 / 无回答）不得撤销。"""

    def setUp(self):
        self.path = os.path.join(_ROOT, "am-revoke.log")
        self.m = am.ApprovalMemory("sess-revoke", audit_path=self.path)

    def test_explicit_deny_revokes_remembered_entry(self):
        args = {"path": "/tmp/revoke"}
        self.m.approve("write_file", args, risk="safe")
        self.assertEqual(self.m.evaluate("write_file", args,
                                         risk="safe")["action"], "allow")

        d = self.m.deny("write_file", args, risk="safe", approver="alice")
        self.assertFalse(d["approved"])
        self.assertEqual(d["basis"], "human")

        # 记忆被撤销：下一次必须重新问
        again = self.m.evaluate("write_file", args, risk="safe")
        self.assertEqual(again["action"], "confirm")
        self.assertNotEqual(again["basis"], "memory")
        self.assertEqual(self.m.snapshot()["entries"], [])

        forget = am._records(session="sess-revoke", event="forget", path=self.path)
        self.assertEqual(len(forget), 1)
        self.assertEqual(forget[0]["basis"], "revoked_by_deny")
        self.assertEqual(forget[0]["digest"], again["digest"])

    def test_timeout_and_no_answer_do_not_revoke(self):
        # 超时 / 无回答是通道侧失败，不是「人不同意」，不能顺手清掉记忆
        for choice in ("timeout", "cancelled"):
            m = am.ApprovalMemory("sess-keep-%s" % choice,
                                  audit_path=os.path.join(_ROOT, "am-keep.log"))
            args = {"path": "/tmp/keep"}
            m.approve("write_file", args, risk="safe")
            d = m.handle_choice("write_file", args, choice=choice, risk="safe")
            self.assertFalse(d["approved"])
            self.assertIn(d["basis"], ("timeout", "no_answer"))
            self.assertEqual(m.evaluate("write_file", args,
                                        risk="safe")["action"], "allow")


class TestSessionScopeAndExpiry(unittest.TestCase):
    """AC136.84.7：会话作用域与过期。"""

    def test_sessions_are_isolated(self):
        a = am.ApprovalMemory.for_session("sess-A")
        b = am.ApprovalMemory.for_session("sess-B")
        a.approve("write_file", {"path": "/tmp/a"}, risk="safe")
        self.assertEqual(a.evaluate("write_file", {"path": "/tmp/a"},
                                    risk="safe")["action"], "allow")
        self.assertEqual(b.evaluate("write_file", {"path": "/tmp/a"},
                                    risk="safe")["basis"], "first_time")

    def test_end_session_invalidates(self):
        a = am.ApprovalMemory.for_session("sess-END")
        a.approve("write_file", {"path": "/tmp/a"}, risk="safe")
        self.assertTrue(am.ApprovalMemory.is_session_active("sess-END"))
        self.assertTrue(am.ApprovalMemory.end_session("sess-END"))
        self.assertFalse(am.ApprovalMemory.is_session_active("sess-END"))
        fresh = am.ApprovalMemory.for_session("sess-END")
        self.assertEqual(fresh.evaluate("write_file", {"path": "/tmp/a"},
                                        risk="safe")["action"], "confirm")

    def test_ttl_expiry(self):
        clock = FakeClock()
        m = am.ApprovalMemory("sess-TTL", ttl=60, clock=clock,
                              audit_path=os.path.join(_ROOT, "am-ttl.log"))
        m.approve("write_file", {"path": "/tmp/a"}, risk="safe")
        self.assertEqual(m.evaluate("write_file", {"path": "/tmp/a"},
                                    risk="safe")["action"], "allow")
        clock.advance(61)
        self.assertEqual(m.evaluate("write_file", {"path": "/tmp/a"},
                                    risk="safe")["action"], "confirm")

    def test_empty_session_never_remembers(self):
        m = am.ApprovalMemory("", audit_path=os.path.join(_ROOT, "am-nos.log"))
        self.assertEqual(m.evaluate("write_file", {"path": "/tmp/a"},
                                    risk="safe")["basis"], "no_session")
        self.assertFalse(m.remember("write_file", {"path": "/tmp/a"},
                                    risk="safe")["ok"])

    def test_disabled_never_remembers(self):
        m = am.ApprovalMemory("sess-off", enabled=False,
                              audit_path=os.path.join(_ROOT, "am-off.log"))
        self.assertEqual(m.evaluate("write_file", {"path": "/tmp/a"},
                                    risk="safe")["basis"], "disabled")
        self.assertFalse(m.remember("write_file", {"path": "/tmp/a"},
                                    risk="safe")["ok"])


class TestAuditTrail(unittest.TestCase):
    """AC136.84.8：结构化留痕可查询。"""

    def test_allow_and_deny_records_are_queryable(self):
        path = os.path.join(_ROOT, "am-audit.log")
        m = am.ApprovalMemory("sess-AUD", audit_path=path)
        m.approve("write_file", {"path": "/tmp/a"}, risk="safe",
                  approver="alice")
        m.deny("write_file", {"path": "/tmp/b"}, risk="safe", approver="bob")

        recs = am._records(session="sess-AUD", path=path)
        self.assertEqual([r["event"] for r in recs],
                         ["remember", "allow", "deny"])
        allow = am._records(session="sess-AUD", event="allow", path=path)[0]
        for field in ("ts", "event", "session", "tool", "digest", "risk",
                      "basis", "approver"):
            self.assertIn(field, allow)
        self.assertEqual(allow["approver"], "alice")
        self.assertEqual(allow["basis"], "human")
        self.assertTrue(allow["digest"].startswith("sha256:"))

        deny = am._records(session="sess-AUD", event="deny", path=path)[0]
        self.assertEqual(deny["approver"], "bob")

        write_file_recs = am._records(tool="write_file", session="sess-AUD",
                                     path=path)
        self.assertEqual(len(write_file_recs), 3)

    def test_audit_failure_is_explicit(self):
        # 把留痕路径指向一个目录：写入必然失败，必须如实返回 False
        bad = os.path.join(_ROOT, "not-a-file")
        os.makedirs(bad, exist_ok=True)
        ok, why = am._write_record({"event": "x"}, path=bad)
        self.assertFalse(ok)
        self.assertTrue(why)

    def test_records_limit_distinguishes_zero_from_unset(self):
        # None / "" = 不限制；0 / False = 明确要 0 条；非法值 = 不过滤（不崩）
        path = os.path.join(_ROOT, "am-limit.log")
        for i in range(3):
            am._write_record({"event": "x", "session": "s-limit", "n": i},
                             path=path)
        base = am._records(session="s-limit", path=path)
        self.assertEqual(len(base), 3)
        for unset in (None, ""):
            self.assertEqual(len(am._records(limit=unset, session="s-limit",
                                             path=path)), 3)
        self.assertEqual(len(am._records(limit=2, session="s-limit",
                                         path=path)), 2)
        for zero in (0, False):
            self.assertEqual(am._records(limit=zero, session="s-limit",
                                         path=path), [])
        self.assertEqual(len(am._records(limit="abc", session="s-limit",
                                         path=path)), 3)

    def test_close_reason_follows_interface_language(self):
        # close() 的留痕文案必须走 i18n，不能写死中文
        path = os.path.join(_ROOT, "am-close.log")
        key = "safety.approval_memory.session_closed"
        old = _i18n.current()
        try:
            _i18n.set_language("en", persist=False)
            m = am.ApprovalMemory("sess-close-en", audit_path=path)
            m.close()
            rec = am._records(session="sess-close-en",
                              event="session_close", path=path)[0]
            self.assertEqual(rec["reason_key"], "")
            self.assertEqual(rec["reason"], am._MESSAGES[key]["en"])
            self.assertNotEqual(rec["reason"], am._MESSAGES[key]["zh"])
        finally:
            _i18n.set_language(old or "zh", persist=False)


class TestConfigAndHelpers(unittest.TestCase):
    """配置读取与工具函数边界。"""

    def test_effective_cap_defaults(self):
        self.assertEqual(am._effective_cap(None), "caution")
        self.assertEqual(am._effective_cap("unknown-level"), "caution")
        self.assertEqual(am._effective_cap("dangerous"), "dangerous")

    def test_canonical_is_order_insensitive(self):
        self.assertEqual(am._canonical({"a": 1, "b": 2}),
                         am._canonical({"b": 2, "a": 1}))
        self.assertNotEqual(am._digest("t", {"path": "/tmp/a"}),
                            am._digest("t", {"path": "/etc/passwd"}))
        self.assertNotEqual(am._digest("a", {}), am._digest("b", {}))

    def test_unpack_item(self):
        self.assertEqual(am._unpack_item(("t", {"a": 1}, "safe")),
                         ("t", {"a": 1}, "safe"))
        self.assertEqual(am._unpack_item(("t", {"a": 1})),
                         ("t", {"a": 1}, None))
        self.assertEqual(am._unpack_item({"tool": "t", "args": {"a": 1}}),
                         ("t", {"a": 1}, None))

    def test_handle_choice_approve_and_deny(self):
        m = am.ApprovalMemory("sess-CH",
                              audit_path=os.path.join(_ROOT, "am-ch.log"))
        a = m.handle_choice("write_file", {"path": "/tmp/a"}, "approve",
                            risk="safe")
        self.assertTrue(a["approved"])
        self.assertEqual(m.handle_choice("write_file", {"path": "/tmp/a"},
                                         "approve", risk="safe")["basis"],
                         "memory")
        d = m.handle_choice("write_file", {"path": "/tmp/b"}, "reject",
                            risk="safe")
        self.assertFalse(d["approved"])
        self.assertEqual(d["action"], "deny")


if __name__ == "__main__":
    unittest.main(verbosity=2)

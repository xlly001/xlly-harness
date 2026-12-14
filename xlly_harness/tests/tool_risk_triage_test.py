# -*- coding: utf-8 -*-
"""R136.74 工具风险复核回归测试（纯标准库）。

背景
----
2026-11-09 的普查（R136.57）把「未登记工具」从兜底 safe 改成 critical 之后，
有 122 个工具卡在「静态分析只看到 UNRESOLVED、没有已证实副作用」的队列里：
名字解析不出来，没人敢登记，全自动模式对它们只能一直弹确认。

本测试锁定 R136.74 的复核结论，防止后续改动把这些结论悄悄回退：

1. 121 个复核对象（122 减去被并发会话登记为 safe 的 search_files）逐个定级；
2. 12 条失效登记名已从 TOOL_RISK / READONLY_TOOLS 删除；
3. 至少 7 个「看着只读、实际有副作用」的反例保持非 safe，且源码证据仍在；
4. 别名不降级：5 个 win_uia_* 与 win_record_start 与基名**同级登记**
   （2026-11-15 L1 起，此前是「保持未登记」）；
5. 普查脚本的 --triage 分组口径可复现（模块加载失败 / 装饰器参数动态 /
   外部 shell 包装 / 源码可读但名字拼不出 / 其他）。

运行：
    cd xlly-harness
    python -m unittest tests.tool_risk_triage_test -v
"""
import importlib.util
import os
import unittest

from xlly_harness.safety import classifier
from xlly_harness.safety.classifier import TOOL_RISK
from xlly_harness.safety.permission import READONLY_TOOLS

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# ── 复核结论（与 outputs/REPORT.md 的 121 行清单一一对应）────────────────
# safe：只读或纯内存，不写盘 / 不触网 / 不起子进程 / 不改系统状态 / 不委派执行
SAFE = [
    "uuid_gen", "csv_tool", "url_tool", "regex_tool", "jwt_decode",
    "random_gen", "time_conv", "todo_scan", "cron_parse", "table_query",
    "log_slice", "auto_learn_stats", "hack_codec", "sec_mask", "sec_hmac",
    "sec_kdf", "sec_webshell_scan", "sec_obfuscation", "sec_secrets",
    "sec_entropy", "sec_url_audit", "common_knowledge", "data_table", "render",
    "styled_output", "context_pack", "memory_audit", "route_tasks",
    "batch_list", "self_progress", "search_sessions", "watch_dir", "ask_user",
]

# caution：有界副作用（写盘 / 子进程 / 触网 / 建库 / 改本机状态）
CAUTION = [
    "host_caps", "proc_list", "host_ports", "clipboard_rw", "screen_capture",
    "window_list", "browser_ctl", "open_path", "open_url", "list_installed",
    "notify_send", "speak", "volume_get", "volume_mute", "peer_caps",
    "peer_route", "android_uia_connect", "android_uia_find", "android_uia_wait",
    "autopilot_plan", "autopilot_status", "ckg_build", "ckg_query", "ckg_clear",
    "context_layers", "android_ask_dialog", "linux_ask_dialog",
    "macos_ask_dialog", "win_ask_dialog", "lock_all_tools", "find_skill",
    "clear_queue", "auto_learn_now", "pick_media", "pick_file",
    "memory_layer_hint", "memory_hygiene", "memory_graph", "db_query",
    "episode_remember", "episode_prune", "memory_layers", "persona_delete",
    "rag_index_dir", "record_stop", "win_record_stop", "resume_cancel",
    "skill_upgrade", "skill_status", "skill_stats", "skill_delete",
    "agent_send", "agent_wait", "agent_list", "agent_result",
    "team_task_create", "team_task_list", "team_task_get", "team_task_claim",
    "team_task_complete", "team_task_update",
]

# dangerous：不可逆或扩大执行面
DANGEROUS = [
    "proc_kill", "mouse_control", "sleep", "logout", "install_pkg",
    "set_auto_approve", "autopilot_run", "autopilot_resume", "batch_run",
    "unlock_all_tools", "hot_reload", "parallel_subagents",
    "pipeline_subagents", "set_permission", "resume_now", "route_execute",
    "spawn_subagent", "run_team", "win_path", "win_startup", "win_reg",
]

# 别名表：别名 -> 基名。L1 起两者都登记，等级必须相同（别名不得降级）
ALIASES = {
    "win_uia_click": "uia_click",
    "win_uia_dump": "uia_dump",
    "win_uia_find": "uia_find",
    "win_uia_input": "uia_input",
    "win_uia_wait": "uia_wait",
    "win_record_start": "record_start",
}

STALE_NAMES = [
    # TOOL_RISK 4 条
    "send_sms", "serial_open", "serial_send", "serial_read",
    # READONLY_TOOLS 8 条
    "bt_status", "bt_paired", "bt_dump", "bt_tui",
    "list_models", "list_model_providers", "permission_status", "token_quota",
]


def _load_census_module():
    path = os.path.join(ROOT, "scripts", "tool_risk_census.py")
    spec = importlib.util.spec_from_file_location("tool_risk_census", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TriageConclusionTest(unittest.TestCase):

    def test_queue_size_and_no_overlap(self):
        all_names = SAFE + CAUTION + DANGEROUS
        self.assertEqual(115, len(all_names))
        self.assertEqual(115, len(set(all_names)))
        self.assertEqual(121, len(all_names) + len(ALIASES))

    def test_safe_entries_registered_as_safe(self):
        for name in SAFE:
            with self.subTest(tool=name):
                self.assertIn(name, TOOL_RISK)
                self.assertEqual("safe", TOOL_RISK[name][0])
                self.assertTrue(classifier.is_registered(name))
                self.assertEqual("safe", classifier.classify(name, {})[0])

    def test_caution_entries_never_degrade_to_safe(self):
        for name in CAUTION:
            with self.subTest(tool=name):
                self.assertIn(name, TOOL_RISK)
                self.assertEqual("caution", TOOL_RISK[name][0])
                self.assertNotEqual("safe", classifier.classify(name, {})[0])

    def test_dangerous_entries_registered(self):
        for name in DANGEROUS:
            with self.subTest(tool=name):
                self.assertIn(name, TOOL_RISK)
                self.assertEqual("dangerous", TOOL_RISK[name][0])
                self.assertTrue(classifier.is_registered(name))

    def test_aliases_do_not_bypass_their_base_tool(self):
        """别名必须与基名同级：既不能被登记成更低等级，也不能一方漏登记。"""
        for name, base in ALIASES.items():
            with self.subTest(tool=name):
                self.assertTrue(classifier.is_registered(name))
                self.assertTrue(classifier.is_registered(base))
                self.assertEqual(TOOL_RISK[base][0], TOOL_RISK[name][0])
                self.assertEqual(classifier.classify(base, {})[0],
                                 classifier.classify(name, {})[0])

    def test_stale_registration_names_removed(self):
        for name in STALE_NAMES:
            with self.subTest(name=name):
                self.assertNotIn(name, TOOL_RISK)
                self.assertNotIn(name, READONLY_TOOLS)

    def test_rejections_keep_code_evidence(self):
        """7 个反例：看着只读，实际写盘 / 建库 / 改名留档 / 触网。"""
        cases = [
            ("screen_capture", "xlly_harness/capabilities/host/guiauto.py",
             "def screenshot("),
            ("memory_graph", "xlly_harness/memory/graph.py",
             "def delete_entity("),
            ("context_layers", "xlly_harness/storage/sessions.py",
             'p + ".corrupt-"'),
            ("skill_stats", "xlly_harness/skills/store.py", "os.makedirs("),
            ("ckg_query", "xlly_harness/ckg/store.py", "sqlite_conn.get("),
            ("team_task_get", "xlly_harness/storage/team_board.py",
             "os.replace(p, bad)"),
            ("autopilot_status", "xlly_harness/agents/autopilot.py",
             "os.makedirs("),
        ]
        for name, rel, marker in cases:
            with self.subTest(tool=name):
                self.assertIn(name, TOOL_RISK)
                self.assertIn(TOOL_RISK[name][0], ("caution", "dangerous"))
                path = os.path.join(ROOT, rel)
                with open(path, encoding="utf-8") as f:
                    body = f.read()
                self.assertIn(marker, body,
                              "%s 的副作用证据 %r 在 %s 中找不到了，"
                              "说明实现可能已变，必须重新复核" % (name, marker, rel))


class TriageGroupingTest(unittest.TestCase):
    """锁定 --triage 的分组口径，避免数字漂移后无法复现。"""

    @staticmethod
    def _row(name, module="m", file="", line=0, cats=("UNRESOLVED",),
             calls=("local_alias",)):
        return {
            "name": name,
            "module": module,
            "file": file,
            "line": line,
            "bucket": "unregistered",
            "effects": {
                "categories": list(cats),
                "clean": False,
                "evidence": [{"call": c} for c in calls],
            },
        }

    def _data(self, rows, load_failed=None):
        return {
            "tools": rows,
            "load_failed": load_failed or {},
            "total": len(rows),
            "counts": {"safe": 0, "other": 0, "unregistered": len(rows)},
            "coverage_safe_pct": 0.0,
            "stale": {"tool_risk": [], "readonly": []},
        }

    def test_group_counts(self):
        census = _load_census_module()
        rows = [
            self._row("loadfail"),
            self._row("dyn_a", file="d.py", line=9),
            self._row("dyn_b", file="d.py", line=9),
            self._row("shell", module="xlly_harness.capabilities.host.tools"),
            self._row("plain"),
            self._row("no_evidence", calls=()),
            # 有已证实副作用的不进队
            self._row("writer", cats=("W", "UNRESOLVED")),
        ]
        t = census.triage(self._data(rows, {"loadfail": "boom"}))
        self.assertEqual(6, t["queue_total"])
        self.assertEqual(1, t["group_counts"]["module_load_failed"])
        self.assertEqual(2, t["group_counts"]["dynamic_registration"])
        self.assertEqual(1, t["group_counts"]["external_shell"])
        self.assertEqual(1, t["group_counts"]["source_unresolved"])
        self.assertEqual(1, t["group_counts"]["other"])
        self.assertEqual(6, sum(t["group_counts"].values()))

    def test_source_snapshot_groups_while_baseline_is_current(self):
        census = _load_census_module()
        before = self._data([self._row("plain")])
        current = self._data([self._row("plain2")])
        current["counts"] = {"safe": 1, "other": 2, "unregistered": 3}
        current["coverage_safe_pct"] = 16.7
        t = census.triage(current, before)
        self.assertEqual(1, t["queue_total"])       # 快照里的原始队列
        self.assertEqual(1, t["queue_remaining"])   # 当前还剩
        self.assertEqual(3, t["baseline"]["unregistered"])

    def test_render_triage_does_not_crash(self):
        census = _load_census_module()
        data = self._data([self._row("plain")])
        text = census.render_triage(data)
        self.assertIn("[tool-risk triage]", text)
        self.assertIn("[baseline]", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)

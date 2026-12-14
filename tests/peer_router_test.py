# -*- coding: utf-8 -*-
"""peer_router 回归（R136.78）：判定纯函数 + 四条核心反例 + 降级不谎报。

运行：
    python -m unittest tests.peer_router_test -v
    python tests/peer_router_test.py

覆盖：
  · 本机能做 -> local（不把简单活推给远端）；
  · 本机缺摄像头、有在线节点 -> delegate 且理由点名 camera；
  · 全节点离线 -> 降级本机，提示含「未协同成功」，任务仍执行完；
  · 能力信息冲突 / 心跳在未来 -> ask_user，不执行；
  · 连接失败 / 对方拒收 / 无通道 -> 降级本机并如实告知，不假成功；
  · 负载满载 / 禁用 / 无具备能力节点 -> 降级并给出对应原因；
  · 能力 schema 前向兼容（未知字段、未来版本、脏类型）；
  · Termux 默认无桌面，任务需要桌面时会转给有桌面的节点。

只读被测模块，不写真实 data/：数据根已重定向到临时目录。
"""
import os
import sys
import tempfile
import unittest

# 数据根隔离 + 固定中文文案，避免机器上的 config.toml 影响断言。
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-peer-router-")
os.environ["XLLY_LANG"] = "zh"

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import peer_router as PR  # noqa: E402

NOW = 1_700_000_000.0


def cap(node_id, **kw):
    """构造一台在线节点；默认 5 秒前刚心跳。"""
    kw.setdefault("heartbeat_ts", NOW - 5.0)
    return PR.Capability(node_id=node_id, **kw)


def task(**kw):
    return PR.TaskProfile(**kw)


class DecideCoreCounterexamplesTest(unittest.TestCase):
    """任务书点名的四条核心反例。"""

    def test_01_local_capable_stays_local(self):
        """本机能做却转派出去 -> 必须 local。"""
        local = cap("local", tool_categories={"shell", "browser"})
        peers = [cap("far", tool_categories={"shell", "browser"}, has_gpu=True, load=0.0)]
        d = PR.decide(task(required_categories={"shell"}), local, peers, now=NOW)

        self.assertEqual(d.kind, PR.DECISION_LOCAL)
        self.assertEqual(d.rule, PR.RULE_LOCAL_CAPABLE)
        self.assertFalse(d.degraded)
        self.assertEqual(d.peer, "")
        self.assertNotIn("未协同成功", d.notice)

    def test_02_missing_camera_delegates_and_names_it(self):
        """本机缺摄像头且有在线节点 -> delegate，理由点名缺哪项能力。"""
        local = cap("local")
        peer = cap("phone", has_camera=True, load=0.2)
        d = PR.decide(task(needs_camera=True), local, [peer], now=NOW)

        self.assertEqual(d.kind, PR.DECISION_DELEGATE)
        self.assertEqual(d.rule, PR.RULE_DELEGATE)
        self.assertEqual(d.peer, "phone")
        self.assertTrue("camera" in d.reason or "摄像头" in d.reason)
        self.assertIn("phone", d.reason)
        self.assertIn("phone", d.notice)

    def test_03_all_offline_degrades_and_still_executes(self):
        """全节点离线 -> 降级本机，提示含未协同成功，任务仍然执行完。"""
        local = cap("local")
        peers = [
            cap("p1", has_camera=True, heartbeat_ts=NOW - 9999),
            cap("p2", has_camera=True, heartbeat_ts=0.0),
        ]
        d = PR.decide(task(needs_camera=True), local, peers, now=NOW)
        self.assertEqual(d.kind, PR.DECISION_LOCAL)
        self.assertEqual(d.rule, PR.RULE_DEGRADED)
        self.assertTrue(d.degraded)
        self.assertIn("未协同成功", d.notice)

        calls = []
        out = PR.route_and_run(
            task(needs_camera=True, task_id="t-3"), local, peers,
            delegate=lambda pid, prof: self.fail("离线节点不应被转派"),
            local_run=lambda prof: (calls.append(prof.task_id) or "local-ok"),
            now=NOW)
        self.assertTrue(out.executed)
        self.assertEqual(out.where, "local")
        self.assertTrue(out.degraded)
        self.assertEqual(out.result, "local-ok")
        self.assertIn("未协同成功", out.notice)
        self.assertEqual(calls, ["t-3"])

    def test_04_conflicting_info_asks_user(self):
        """同一节点两套能力指纹 -> ask_user，不自作主张。"""
        local = cap("local")
        peers = [
            cap("dup", has_camera=True, tool_categories={"a"}),
            cap("dup", has_camera=False, tool_categories={"b"}),
        ]
        d = PR.decide(task(needs_camera=True), local, peers, now=NOW)
        self.assertEqual(d.kind, PR.DECISION_ASK_USER)
        self.assertEqual(d.rule, PR.RULE_DATA_CONFLICT)
        self.assertIn("dup", d.reason)

        ran = []
        out = PR.route_and_run(
            task(needs_camera=True), local, peers,
            delegate=lambda pid, prof: self.fail("冲突时不应转派"),
            local_run=lambda prof: ran.append(prof) or "x",
            now=NOW)
        self.assertFalse(out.executed)
        self.assertEqual(out.where, "")
        self.assertEqual(ran, [])

    def test_05_future_heartbeat_asks_user(self):
        """心跳时间在未来超过容忍 -> 时钟不可信，ask_user。"""
        local = cap("local")
        peers = [cap("clock", has_camera=True, heartbeat_ts=NOW + 3600)]
        d = PR.decide(task(needs_camera=True), local, peers, now=NOW)
        self.assertEqual(d.kind, PR.DECISION_ASK_USER)
        self.assertEqual(d.rule, PR.RULE_DATA_CONFLICT)
        self.assertIn("clock", d.reason)

    def test_06_unknown_task_asks_user(self):
        """调用方承认说不清任务特征 -> ask_user，而不是猜。"""
        d = PR.decide(task(unknown_requirements=True), cap("local"),
                      [cap("phone", has_camera=True)], now=NOW)
        self.assertEqual(d.kind, PR.DECISION_ASK_USER)
        self.assertEqual(d.rule, PR.RULE_TASK_UNCERTAIN)

        d2 = PR.decide(task(required_categories={"unknown"}), cap("local"),
                       [cap("phone")], now=NOW)
        self.assertEqual(d2.kind, PR.DECISION_ASK_USER)
        self.assertEqual(d2.rule, PR.RULE_TASK_UNCERTAIN)


class DeployFailureTest(unittest.TestCase):
    """转派失败必须降级本机并如实提示，禁止假成功。"""

    def _delegating(self, peers=None):
        peers = peers or [cap("phone", has_camera=True)]
        return peers, task(needs_camera=True, task_id="t-fail")

    def test_connection_error_degrades(self):
        peers, prof = self._delegating()

        def boom(pid, p):
            raise ConnectionError("network is unreachable")

        out = PR.route_and_run(
            prof, cap("local"), peers, delegate=boom,
            local_run=lambda p: "fallback-ok", now=NOW)
        self.assertTrue(out.executed)
        self.assertTrue(out.degraded)
        self.assertEqual(out.where, "local")
        self.assertEqual(out.result, "fallback-ok")
        self.assertIn("未协同成功", out.notice)
        self.assertIn("ConnectionError", out.error)

    def test_peer_rejected_degrades(self):
        peers, prof = self._delegating()

        def reject(pid, p):
            raise PR.PeerRejected("busy")

        out = PR.route_and_run(
            prof, cap("local"), peers, delegate=reject,
            local_run=lambda p: "fallback-ok", now=NOW)
        self.assertTrue(out.degraded)
        self.assertIn("未协同成功", out.notice)
        self.assertEqual(out.result, "fallback-ok")
        self.assertIn("PeerRejected", out.error)

    def test_missing_delegate_channel_degrades(self):
        peers, prof = self._delegating()
        out = PR.route_and_run(
            prof, cap("local"), peers, delegate=None,
            local_run=lambda p: "fallback-ok", now=NOW)
        self.assertTrue(out.degraded)
        self.assertIn("未协同成功", out.notice)
        self.assertEqual(out.result, "fallback-ok")

    def test_successful_delegate_is_not_marked_degraded(self):
        peers, prof = self._delegating()
        seen = []

        def ok(pid, p):
            seen.append(pid)
            return "peer-ok"

        out = PR.route_and_run(
            prof, cap("local"), peers, delegate=ok,
            local_run=lambda p: self.fail("转派成功时不应本机跑"), now=NOW)
        self.assertFalse(out.degraded)
        self.assertEqual(out.where, "peer:phone")
        self.assertEqual(out.result, "peer-ok")
        self.assertEqual(seen, ["phone"])
        self.assertNotIn("未协同成功", out.notice)

    def test_local_run_failure_propagates(self):
        """本机兜底也失败时不许吞异常伪装成功。"""
        peers, prof = self._delegating()

        def boom(pid, p):
            raise TimeoutError("peer timeout")

        with self.assertRaises(RuntimeError):
            PR.route_and_run(
                prof, cap("local"), peers, delegate=boom,
                local_run=lambda p: (_ for _ in ()).throw(RuntimeError("disk full")),
                now=NOW)


class EligibilityTest(unittest.TestCase):
    """负载 / 禁用 / 能力缺失三类不可派活原因。"""

    def test_busy_peer_degrades(self):
        local = cap("local")
        peers = [cap("busy", has_camera=True, load=PR.DEFAULT_LOAD_THRESHOLD)]
        d = PR.decide(task(needs_camera=True), local, peers, now=NOW)
        self.assertEqual(d.kind, PR.DECISION_LOCAL)
        self.assertTrue(d.degraded)
        self.assertIn("85%", d.notice)

    def test_disabled_peer_degrades(self):
        local = cap("local")
        peers = [cap("off", has_camera=True, enabled=False)]
        d = PR.decide(task(needs_camera=True), local, peers, now=NOW)
        self.assertTrue(d.degraded)
        self.assertIn("禁用", d.notice)

    def test_online_but_incapable_degrades(self):
        local = cap("local")
        peers = [cap("plain", tool_categories={"shell"})]
        d = PR.decide(task(needs_camera=True), local, peers, now=NOW)
        self.assertTrue(d.degraded)
        self.assertIn("未协同成功", d.notice)

    def test_picks_lowest_load_peer(self):
        local = cap("local")
        peers = [
            cap("heavy", has_camera=True, load=0.7),
            cap("light", has_camera=True, load=0.1),
        ]
        d = PR.decide(task(needs_camera=True), local, peers, now=NOW)
        self.assertEqual(d.peer, "light")

    def test_does_not_delegate_to_self(self):
        local = cap("local")
        peers = [cap("local", has_camera=True)]
        d = PR.decide(task(needs_camera=True), local, peers, now=NOW)
        self.assertEqual(d.kind, PR.DECISION_LOCAL)
        self.assertTrue(d.degraded)

    def test_heartbeat_boundaries(self):
        self.assertTrue(PR.is_online(cap("x", heartbeat_ts=NOW - 60), now=NOW))
        self.assertFalse(PR.is_online(cap("x", heartbeat_ts=NOW - 61), now=NOW))
        self.assertFalse(PR.is_online(cap("x", heartbeat_ts=0.0), now=NOW))
        self.assertTrue(PR.is_online(cap("x", heartbeat_ts=NOW + 5), now=NOW))


class ForwardCompatibilityTest(unittest.TestCase):
    """能力 schema：未知字段保留、未来版本可读、脏类型不炸。"""

    def test_unknown_fields_round_trip(self):
        raw = {
            "schema_version": 99,
            "node_id": "future",
            "tool_categories": ["Shell", "gpu"],
            "has_camera": "yes",
            "load": "0.42",
            "heartbeat_ts": NOW - 1,
            "future_field": {"x": 1},
        }
        got = PR.Capability.from_dict(raw)
        self.assertEqual(got.schema_version, 99)
        self.assertEqual(got.tool_categories, frozenset({"shell", "gpu"}))
        self.assertTrue(got.has_camera)
        self.assertAlmostEqual(got.load, 0.42)
        self.assertEqual(got.extra["future_field"], {"x": 1})
        again = got.to_dict()
        self.assertEqual(again["future_field"], {"x": 1})
        self.assertEqual(again["schema_version"], 99)

    def test_dirty_types_are_tolerated(self):
        got = PR.Capability.from_dict({
            "node_id": None,
            "tool_categories": 123,
            "load": "not-a-number",
            "heartbeat_ts": None,
            "enabled": "maybe",
        }, default_node_id="fallback")
        self.assertEqual(got.node_id, "fallback")
        self.assertEqual(got.tool_categories, frozenset())
        self.assertEqual(got.load, 0.0)
        self.assertEqual(got.heartbeat_ts, 0.0)
        self.assertTrue(got.enabled)          # 脏值保留默认「启用」
        self.assertFalse(PR.is_online(got, now=NOW))

    def test_fingerprint_ignores_runtime_fields(self):
        a = cap("n", has_camera=True, load=0.1, heartbeat_ts=NOW - 1)
        b = cap("n", has_camera=True, load=0.9, heartbeat_ts=NOW - 50,
                schema_version=7, enabled=False)
        self.assertEqual(PR.fingerprint(a), PR.fingerprint(b))

    def test_future_version_node_is_usable(self):
        local = cap("local")
        peer = PR.Capability.from_dict({
            "schema_version": 99,
            "node_id": "future",
            "has_camera": True,
            "heartbeat_ts": NOW - 2,
            "brand_new": True,
        })
        d = PR.decide(task(needs_camera=True), local, [peer], now=NOW)
        self.assertEqual(d.kind, PR.DECISION_DELEGATE)
        self.assertEqual(d.peer, "future")


class PlatformCapabilityTest(unittest.TestCase):
    """四端可跑：Termux 无桌面必须被正确判定。"""

    def test_termux_has_no_desktop(self):
        base = PR.platform_defaults("termux")
        self.assertFalse(base["desktop"])
        self.assertFalse(base["camera"])
        self.assertFalse(base["gpu"])
        self.assertTrue(base["resident"])

    def test_unknown_platform_is_conservative(self):
        base = PR.platform_defaults("haiku")
        self.assertEqual(base, {"desktop": False, "camera": False,
                                "gpu": False, "resident": False})

    def test_probe_termux_and_delegate_desktop_task(self):
        local = PR.probe_local_capability(
            node_id="android", platform_key="termux",
            tool_categories={"shell"}, load=0.1, heartbeat_ts=NOW - 1)
        self.assertFalse(local.has_desktop)
        peer = cap("desktop-pc", has_desktop=True)
        d = PR.decide(task(needs_desktop=True), local, [peer], now=NOW)
        self.assertEqual(d.kind, PR.DECISION_DELEGATE)
        self.assertEqual(d.peer, "desktop-pc")

    def test_probe_explicit_override_beats_platform_default(self):
        local = PR.probe_local_capability(
            node_id="linux-desktop", platform_key="linux",
            has_desktop=True, has_gpu=True, heartbeat_ts=NOW - 1)
        self.assertTrue(local.has_desktop)
        self.assertTrue(local.has_gpu)
        self.assertEqual(local.platform, "linux")


if __name__ == "__main__":
    unittest.main(verbosity=2)

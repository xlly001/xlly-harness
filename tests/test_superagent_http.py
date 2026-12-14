# -*- coding: utf-8 -*-
"""Superagent HTTP 最小接入的回归：四条路由 + EventBus -> SSE 桥。

运行：
    python -m unittest tests.test_superagent_http -v

覆盖：
  · 建会话 / 提交 DAG 的成功路径（真实 SuperagentRuntime，假工具目录）；
  · 参数缺失、类型错误、节点缺 id 的 400；
  · 审批 id 不存在 404、approval_id 不匹配 409、正常同意 200；
  · 快照恢复：成功、越界路径 400、文件不存在 404、目标已存在 409；
  · 恢复即增代：同一份快照连续恢复必须是 2 -> 3，不是幂等；
  · 鉴权面：未配 token 时非回环 POST 面 401 / GET 面 403，回环放行；
  · SSE：按 topic 订阅命中/不命中、断开后精确退订、重复退订不残留；
  · 运行时启动失败时路由回 503（不假装可用）。

数据根用临时 XLLY_DATA，不写真实 data/。
"""
import os
import queue
import shutil
import sys
import tempfile
import time
import unittest

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-sa-http-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.core import superagent_runtime as SR  # noqa: E402
from xlly_harness.core.events import TokenEvent, ToolCallEvent  # noqa: E402
from xlly_harness.server import routes_superagent as RA  # noqa: E402
from xlly_harness.server.superagent_service import SuperagentService  # noqa: E402


class _FakeCatalog:
    """内存工具目录：不加载真实注册表，执行结果确定。"""

    loaded = True
    load_error = ""

    def __init__(self):
        self.calls = []

    def ensure_loaded(self):
        return self

    def count(self):
        return 2

    def names(self):
        return ["fast", "danger"]

    def has(self, name):
        return name in ("fast", "danger")

    def resolve(self, name):
        return lambda **kw: self.execute(name, kw)

    def execute(self, name, args=None):
        self.calls.append((name, dict(args or {})))
        if name == "fast":
            return "fast-ok"
        if name == "danger":
            return "danger-ok"
        raise SR.ToolCatalogError("未知工具：%s" % name)


def _fake_agent(prompt, history, hook=None):
    """假模型入口：agent 节点不发网络请求，返回确定文本。"""
    return "fake-agent-ok"


def _unpack(result):
    """路由函数可能返回 dict，也可能返回 (dict, code)。"""
    if isinstance(result, tuple):
        return result[0], result[1]
    return result, 200


def _wait_until(predicate, timeout=5.0, interval=0.02):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    return None


class _AuthProbe:
    """把 ``server.app.Handler`` 的鉴权判定摘出来跑，不监听端口。

    只覆盖 ``_host_check`` / ``_authorized`` / ``_deny`` / ``_remote_allowed``
    这几条纯判定路径：``_send`` 改成记账，socket 相关属性一概不碰。
    """

    def __init__(self, handler_cls, client_host, path, headers=None):
        self._h = handler_cls
        # _remote_allowed 直接读类属性，这里等价透传，避免复制白名单本身
        self._REMOTE_OK_EXACT = handler_cls._REMOTE_OK_EXACT
        self._REMOTE_OK_PREFIX = handler_cls._REMOTE_OK_PREFIX
        self.client_address = (client_host, 45999)
        self.path = path
        self.headers = dict(headers or {})
        self.sent = []

    def _send(self, code, ctype, body):
        self.sent.append((code, ctype, body))

    def _is_loopback_client(self):
        return self._h._is_loopback_client(self)

    def _host_allowed(self):
        return self._h._host_allowed(self)

    def _host_check(self):
        return self._h._host_check(self)

    def _origin_cross_site(self):
        return self._h._origin_cross_site(self)

    def _remote_allowed(self, p):
        return self._h._remote_allowed(self, p)

    def _authorized(self, p):
        return self._h._authorized(self, p)

    def _deny(self):
        return self._h._deny(self)

    def last_status(self):
        return self.sent[-1][0] if self.sent else None


class SuperagentHttpTest(unittest.TestCase):

    def _service(self, decider=None, approval_timeout=10.0):
        catalog = _FakeCatalog()
        policy = SR.ApprovalPolicy(
            decider or (lambda tool, args: {"action": "allow"}))
        snapshot_dir = tempfile.mkdtemp(prefix="xlly-sa-snap-")
        self.addCleanup(shutil.rmtree, snapshot_dir, True)

        def factory(bus):
            return SR.SuperagentRuntime(
                bus=bus,
                catalog=catalog,
                policy=policy,
                snapshot_dir=snapshot_dir,
                agent_entry=_fake_agent,
                approval_timeout=approval_timeout,
                tool_timeout=5.0,
                agent_timeout=5.0,
            )

        service = SuperagentService(factory, start_timeout=30.0)
        self.addCleanup(service.shutdown)
        return service

    @staticmethod
    def _tool_node(node_id, tool, **meta):
        payload = {"kind": "tool", "tool": tool, "args": {}}
        payload.update(meta)
        return {"id": node_id, "meta": payload}

    def _wait_state(self, service, session_id, state, timeout=6.0):
        def _check():
            body, _ = _unpack(RA.status(service=service))
            for row in body.get("summary", {}).get("sessions", []):
                if row.get("session_id") == session_id:
                    return row if row.get("state") == state else None
            return None
        return _wait_until(_check, timeout=timeout)

    # ── 1. 创建 / 提交 ─────────────────────────────────────────
    def test_create_and_submit(self):
        service = self._service()

        body, code = _unpack(RA.create_or_submit(
            {"session_id": "s-create"}, service=service))
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertTrue(body["created"])
        self.assertFalse(body["submitted"])
        self.assertEqual(body["session"]["session_id"], "s-create")
        self.assertTrue(body["process_scoped"])

        # 重复建同名会话：明确 409，不静默复用
        body, code = _unpack(RA.create_or_submit(
            {"session_id": "s-create"}, service=service))
        self.assertEqual(code, 409)
        self.assertEqual(body["code"], "session_exists")

        # 提交一个确定能跑完的工具节点
        body, code = _unpack(RA.create_or_submit({
            "session_id": "s-run",
            "nodes": [self._tool_node("n1", "fast")],
        }, service=service))
        self.assertEqual(code, 200)
        self.assertTrue(body["submitted"])
        self.assertEqual(body["nodes"], 1)

        row = self._wait_state(service, "s-run", "done")
        self.assertIsNotNone(row, "s-run 未在超时内完成")
        self.assertGreaterEqual(row["steps"], 1)

        # prompt 退化单节点也走 submit；假 agent 入口保证不碰网络
        body, code = _unpack(RA.create_or_submit(
            {"session_id": "s-prompt", "prompt": "hi"}, service=service))
        self.assertEqual(code, 200)
        self.assertTrue(body["submitted"])
        row = self._wait_state(service, "s-prompt", "done")
        self.assertIsNotNone(row, "s-prompt 未在超时内完成")

    # ── 2. 参数缺失 / 类型错误 ─────────────────────────────────
    def test_bad_parameters(self):
        service = self._service()

        cases = [
            ({"nodes": []}, "session_id 缺失"),
            ({"session_id": "x", "nodes": "not-a-list"}, "nodes 不是数组"),
            ({"session_id": "x", "nodes": [{"id": ""}]}, "节点 id 为空"),
            ({"session_id": "x", "nodes": [{"id": "n1", "deps": "oops"}]},
             "deps 不是数组"),
            ({"session_id": "x", "nodes": [{"id": "n1",
                                            "timeout_s": "abc"}]},
             "timeout_s 非数字"),
        ]
        for payload, why in cases:
            body, code = _unpack(RA.create_or_submit(payload, service=service))
            self.assertEqual(code, 400, "%s 应该 400，实际 %s" % (why, code))
            self.assertFalse(body["ok"])

        body, code = _unpack(RA.approve({}, service=service))
        self.assertEqual(code, 400)
        body, code = _unpack(RA.approve(
            {"session_id": "x", "approved": "maybe"}, service=service))
        self.assertEqual(code, 400)
        self.assertIn("布尔", body["error"])

        body, code = _unpack(RA.restore({}, service=service))
        self.assertEqual(code, 400)
        # replace 只接受严格布尔字面量，非法值必须 400
        body, code = _unpack(RA.restore(
            {"path": "x.json", "replace": "maybe"}, service=service))
        self.assertEqual(code, 400)
        self.assertIn("布尔", body["error"])
        # 越界路径必须在碰文件系统之前就被挡住
        body, code = _unpack(RA.restore(
            {"path": os.path.join(os.pardir, "evil.json")}, service=service))
        self.assertEqual(code, 400)
        self.assertEqual(body["code"], "bad_request")

    # ── 3. 审批 ───────────────────────────────────────────────
    def test_approve_unknown_and_id_mismatch(self):
        service = self._service(
            decider=lambda tool, args: {"action": "confirm", "risk": "high"})

        # 本进程没有等待项 -> 404（不是静默成功）
        body, code = _unpack(RA.approve(
            {"session_id": "nope", "approved": True}, service=service))
        self.assertEqual(code, 404)
        self.assertEqual(body["code"], "no_pending_approval")
        self.assertTrue(body["process_scoped"])

        body, code = _unpack(RA.create_or_submit({
            "session_id": "s-hitl",
            "nodes": [self._tool_node("n1", "danger")],
        }, service=service))
        self.assertEqual(code, 200)

        pending = _wait_until(
            lambda: _unpack(RA.status(service=service))[0]
            .get("pending_approvals") or None, timeout=6.0)
        self.assertIsNotNone(pending, "等待项没有出现")
        row = [x for x in pending if x["session_id"] == "s-hitl"][0]
        actual_id = row["approval_id"]
        self.assertTrue(actual_id)

        # approval_id 不匹配 -> 409，并告知当前 id
        body, code = _unpack(RA.approve(
            {"session_id": "s-hitl", "approved": True,
             "approval_id": "wrong-id"}, service=service))
        self.assertEqual(code, 409)
        self.assertEqual(body["code"], "approval_id_mismatch")
        self.assertEqual(body["approval_id"], actual_id)

        # 正确同意 -> 200，响应带 approval_id
        body, code = _unpack(RA.approve(
            {"session_id": "s-hitl", "approved": True,
             "approval_id": actual_id}, service=service))
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["approval_id"], actual_id)

        self.assertIsNotNone(self._wait_state(service, "s-hitl", "done"))

        # 已处理完再点一次 -> 404
        body, code = _unpack(RA.approve(
            {"session_id": "s-hitl", "approved": True}, service=service))
        self.assertEqual(code, 404)

    # ── 4. 快照恢复 ───────────────────────────────────────────
    def test_restore_snapshot(self):
        service = self._service()
        runtime = service.ensure_started()

        body, code = _unpack(RA.create_or_submit({
            "session_id": "s-snap",
            "nodes": [self._tool_node("n1", "fast")],
        }, service=service))
        self.assertEqual(code, 200)
        self.assertIsNotNone(self._wait_state(service, "s-snap", "done"))

        path = service.call_async(runtime.save("s-snap"), timeout=10.0)
        self.assertTrue(os.path.isfile(path))
        name = os.path.basename(path)

        # 目标会话还在 -> 409（不静默覆盖）
        body, code = _unpack(RA.restore({"path": name}, service=service))
        self.assertEqual(code, 409)
        self.assertEqual(body["code"], "session_exists")

        # 摘掉原会话后恢复成功；快照 epoch=1 -> 恢复即增代得到 2
        service.call_async(runtime.manager.remove("s-snap", save=False),
                           timeout=10.0)
        body, code = _unpack(RA.restore({"path": name}, service=service))
        self.assertEqual(code, 200)
        self.assertTrue(body["restored"])
        self.assertEqual(body["session"]["session_id"], "s-snap")
        self.assertTrue(body["process_scoped"])
        self.assertEqual(body["session"]["epoch"], 2)
        self.assertFalse(body["replace"])

        # 未显式 replace 时仍拒绝覆盖（409），绝不静默接管
        body, code = _unpack(RA.restore({"path": name}, service=service))
        self.assertEqual(code, 409)
        self.assertEqual(body["code"], "session_exists")

        # 恢复不是幂等：同一份快照再恢复一次必须继续增代 2 -> 3
        body, code = _unpack(RA.restore(
            {"path": name, "replace": True}, service=service))
        self.assertEqual(code, 200)
        self.assertTrue(body["replace"])
        self.assertEqual(body["session"]["epoch"], 3)

        body, code = _unpack(RA.restore(
            {"path": "definitely-missing.json"}, service=service))
        self.assertEqual(code, 404)
        self.assertEqual(body["code"], "snapshot_not_found")

    # ── 4b. 鉴权面：401 / 403 ─────────────────────────────────
    def test_auth_401_403_surface(self):
        """未配 token 时非回环被拒：POST 面 401、GET 面 403；回环放行。

        直接调用 ``server.app.Handler`` 的真实判定函数，不监听端口：
        ``client_address`` 模拟来源，``_send`` 只记账。
        """
        from unittest import mock

        from xlly_harness.server import app as SAPP

        loop_hdrs = {"Host": "127.0.0.1:8765"}
        path = "/v1/superagent/status"
        post_path = "/v1/superagent/sessions"

        def probe(client_host, p, headers=None):
            return _AuthProbe(SAPP.Handler, client_host, p,
                              headers or loop_hdrs)

        with mock.patch.object(SAPP, "_server_token", lambda: ""), \
                mock.patch.dict(os.environ, {"XLLY_REMOTE_API": ""}):
            # 回环：未配 token 时沿用「本机信任」，两条面都放行
            self.assertTrue(probe("127.0.0.1", path)._authorized(path))
            self.assertTrue(probe("127.0.0.1", post_path)._authorized(post_path))

            # 非回环：POST 面走 _authorized -> _deny，回 401
            remote_post = probe("203.0.113.9", post_path)
            self.assertFalse(remote_post._authorized(post_path))
            SAPP.Handler.do_POST(remote_post)
            self.assertEqual(remote_post.last_status(), 401)

            # 非回环：GET 面在 _remote_allowed 就被 403 挡下
            self.assertFalse(
                probe("203.0.113.9", path)._remote_allowed(path))
            remote_get = probe("203.0.113.9", path)
            SAPP.Handler.do_GET(remote_get)
            self.assertEqual(remote_get.last_status(), 403)

        # 配了 token：回环也要带令牌；非回环仅显式放开时才认令牌
        with mock.patch.object(SAPP, "_server_token", lambda: "sekrit"), \
                mock.patch.dict(os.environ, {"XLLY_REMOTE_API": ""}):
            self.assertFalse(probe("127.0.0.1", post_path)._authorized(post_path))
            with_tok = probe("203.0.113.9", post_path,
                             {"Host": "127.0.0.1:8765",
                              "X-XLLY-Token": "sekrit"})
            self.assertFalse(with_tok._authorized(post_path))
            SAPP.Handler.do_POST(with_tok)
            self.assertEqual(with_tok.last_status(), 401)

        with mock.patch.object(SAPP, "_server_token", lambda: "sekrit"), \
                mock.patch.dict(os.environ, {"XLLY_REMOTE_API": "1"}):
            ok = probe("203.0.113.9", post_path,
                       {"Host": "127.0.0.1:8765", "X-XLLY-Token": "sekrit"})
            self.assertTrue(ok._authorized(post_path))
            bad = probe("203.0.113.9", post_path,
                        {"Host": "127.0.0.1:8765", "X-XLLY-Token": "wrong"})
            self.assertFalse(bad._authorized(post_path))
            SAPP.Handler.do_POST(bad)
            self.assertEqual(bad.last_status(), 401)

    # ── 5. SSE 订阅 / 断开 ────────────────────────────────────
    def test_sse_subscribe_and_detach(self):
        service = self._service()
        runtime = service.ensure_started()

        q, detach = RA.open_event_stream("token", service=service)
        try:
            # topic 不匹配的 tool_call 事件不应该进队列
            service.call(runtime.bus.publish_nowait, ToolCallEvent(
                session_id="s-1", task_id="n1",
                payload={"tool": "fast", "phase": "start"}))
            with self.assertRaises(queue.Empty):
                q.get(timeout=0.4)

            service.call(runtime.bus.publish_nowait,
                         TokenEvent(session_id="s-1", payload={"text": "x"}))
            frame = q.get(timeout=2.0)
            self.assertTrue(frame.startswith("event: token"))
            self.assertIn('"session_id": "s-1"', frame)
        finally:
            self.assertTrue(detach())
            self.assertFalse(detach(), "重复退订必须返回 False")

        self.assertEqual(service.stats()["sse_subscribers"], 0)

        # 断开后总线不再往这个队列投递
        service.call(runtime.bus.publish_nowait,
                     TokenEvent(session_id="s-1", payload={"text": "after"}))
        with self.assertRaises(queue.Empty):
            q.get(timeout=0.5)

        # 没断开时 stats 能反映订阅数
        q2 = service.attach_sse("*")
        try:
            self.assertEqual(service.stats()["sse_subscribers"], 1)
        finally:
            self.assertTrue(service.detach_sse(q2))

    # ── 6. 运行时起不来 -> 503 ────────────────────────────────
    def test_runtime_unavailable(self):
        def boom(_bus):
            raise RuntimeError("模拟启动失败")

        service = SuperagentService(boom, start_timeout=10.0)
        self.addCleanup(service.shutdown)
        body, code = _unpack(RA.status(service=service))
        self.assertEqual(code, 503)
        self.assertEqual(body["code"], "runtime_unavailable")
        self.assertIn("模拟启动失败", body["error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""跨设备检查点 HTTP 传输层端到端测试（同机双数据根模拟两台设备）。

运行：
    python -m unittest tests.handoff_transport_test -v

覆盖三种「必须有确定行为」的异常分支：
  1. 对端不可达      -> degraded=True + 非空 notice，调用方本机单跑；
  2. 版本/格式不一致 -> schema_mismatch / protocol_mismatch，不降级；
  3. 检查点被截断    -> 400 truncated，按 Content-Length 对账实收字节数。

以及主链路：设备 A 导出 -> HTTP push -> 设备 B 落盘 -> B 从断点续跑，
断言续跑侧**没有重复执行** A 上已成功的节点。

不属于 QUICK：真实起 HTTP 服务 + 线程池 + DAG + HITL 等待，单跑约 1s。
"""
import asyncio
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest

# 数据根隔离：避免误写真实 data/
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-transport-")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness import i18n                                # noqa: E402
from xlly_harness.core import checkpoint_bundle as CK        # noqa: E402
from xlly_harness.core import handoff_transport as HT        # noqa: E402
from xlly_harness.core import session_manager as SM          # noqa: E402
from xlly_harness.core import superagent_runtime as SR       # noqa: E402
from xlly_harness.core.types import NodeSpec                 # noqa: E402


BIG_PREFIX = "BIG-"
BIG_LEN = 2600


class CountingCatalog:
    """确定性工具目录：记录调用序列，big 返回超长结果。"""

    loaded = True
    load_error = ""

    def __init__(self):
        self.calls = []
        self.lock = threading.Lock()

    def ensure_loaded(self):
        return self

    def count(self):
        return 3

    def names(self):
        return ["big", "danger", "fast"]

    def has(self, name):
        return name in ("big", "danger", "fast")

    def resolve(self, name):
        return lambda **kw: self.execute(name, kw)

    def execute(self, name, args=None):
        with self.lock:
            self.calls.append(str(name))
        if name == "big":
            return BIG_PREFIX + ("x" * BIG_LEN) + "-END"
        if name == "danger":
            return "danger-done"
        if name == "fast":
            return "fast-done"
        raise SR.ToolCatalogError("未知工具：%s" % name)


def handoff_decider(tool, args):
    if tool == "danger":
        return {"action": "confirm", "risk": "dangerous",
                "reason": "测试：高危写操作", "dev": True}
    return {"action": "allow", "risk": "safe", "reason": "测试放行"}


class CountingAgent:
    """模型替身；``fail-once`` 的 prompt 第一次必失败。"""

    def __init__(self):
        self.calls = 0
        self.seen = {}
        self.lock = threading.Lock()

    def __call__(self, prompt, history, hook=None):
        with self.lock:
            self.calls += 1
            seq = self.calls
            seen = self.seen.get(str(prompt), 0)
            self.seen[str(prompt)] = seen + 1
        if "fail-once" in prompt and seen == 0:
            raise RuntimeError("模拟模型调用失败（第一次）")
        history.append({"role": "user", "content": str(prompt)})
        history.append({
            "role": "assistant", "content": "",
            "tool_calls": [{
                "id": "call-%d-1" % seq,
                "type": "function",
                "function": {"name": "search",
                             "arguments": json.dumps({"q": str(prompt)},
                                                     ensure_ascii=False)},
            }],
        })
        history.append({"role": "tool", "tool_call_id": "call-%d-1" % seq,
                        "name": "search", "content": "hit-%d" % seq})
        history.append({"role": "assistant", "content": "done:%s" % prompt})
        return "reply:%s" % prompt


def tool_node(node_id, tool, deps=(), **args):
    return NodeSpec(id=node_id, prompt="", deps=tuple(deps),
                    meta={"kind": "tool", "tool": tool, "args": dict(args)})


def agent_node(node_id, prompt, deps=(), max_retries=0):
    return NodeSpec(id=node_id, prompt=prompt, deps=tuple(deps),
                    max_retries=max_retries, meta={"kind": "agent"})


def raw_post(url_host, port, *, body=b"", headers=None,
             path=HT.PATH_PUSH, timeout=5.0):
    """裸 socket 发 POST：用来构造「声明长度 > 实收」的截断请求。"""
    hdrs = dict(headers or {})
    if not any(k.lower() == "content-length" for k in hdrs):
        hdrs["Content-Length"] = str(len(body))
    lines = ["POST %s HTTP/1.1" % path, "Host: %s:%d" % (url_host, port)]
    lines += ["%s: %s" % (k, v) for k, v in hdrs.items()]
    sock = socket.create_connection((url_host, int(port)), timeout=timeout)
    try:
        sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1") + body)
        sock.shutdown(socket.SHUT_WR)                 # 半关：模拟客户端中途断流
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
        head, _, rest = data.partition(b"\r\n\r\n")
        status = int(head.split(b" ")[1])
        length = 0
        for line in head.split(b"\r\n"):
            if line.lower().startswith(b"content-length:"):
                length = int(line.split(b":", 1)[1])
        while len(rest) < length:
            chunk = sock.recv(4096)
            if not chunk:
                break
            rest += chunk
    finally:
        sock.close()
    payload = json.loads(rest.decode("utf-8")) if rest else {}
    return status, payload


def post_then_drain(url_host, port, *, body=b"", headers=None,
                    path=HT.PATH_PUSH, timeout=3.0):
    """发一个 POST，按 Content-Length 读完**一份**响应，再读到 EOF。

    返回 ``(status, payload, extra, closed)``：
      · ``extra``  —— 第一份响应正文之后多出来的字节；
      · ``closed`` —— 服务端是否主动关掉了连接（读到 EOF 才会是 True）。

    为什么这样测：正文未读就拒绝时，残留正文会被 ``handle_one_request`` 当成下一个
    请求行（没有版本号 → 按 HTTP/0.9 处理），``send_error(400)`` 因此**不写状态行**，
    只把一份 HTML 正文追加到同一连接。这份 HTML 来自**已经在内核缓冲区里的正文**，
    不依赖后续网络的合包时机，所以「多出来的字节为 0」是确定性断言，不是概率断言。
    """
    hdrs = dict(headers or {})
    if not any(k.lower() == "content-length" for k in hdrs):
        hdrs["Content-Length"] = str(len(body))
    lines = ["POST %s HTTP/1.1" % path, "Host: %s:%d" % (url_host, port)]
    lines += ["%s: %s" % (k, v) for k, v in hdrs.items()]
    sock = socket.create_connection((url_host, int(port)), timeout=timeout)
    extra = b""
    closed = False
    try:
        sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1") + body)
        sock.shutdown(socket.SHUT_WR)
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
        head, _, rest = data.partition(b"\r\n\r\n")
        status = int(head.split(b" ")[1]) if head else 0
        length = 0
        for line in head.split(b"\r\n"):
            if line.lower().startswith(b"content-length:"):
                length = int(line.split(b":", 1)[1])
        while len(rest) < length:
            chunk = sock.recv(4096)
            if not chunk:
                break
            rest += chunk
        body_bytes, extra = rest[:length], rest[length:]
        sock.settimeout(timeout)
        while True:
            try:
                chunk = sock.recv(4096)
            except (socket.timeout, TimeoutError):
                break
            if not chunk:
                closed = True
                break
            extra += chunk
    finally:
        sock.close()
    payload = json.loads(body_bytes.decode("utf-8")) if body_bytes else {}
    return status, payload, extra, closed


class HandoffTransportTest(unittest.IsolatedAsyncioTestCase):

    # ── 通用装配 ─────────────────────────────────────────────────

    def make_runtime(self, root, catalog, agent):
        return SR.SuperagentRuntime(
            snapshot_dir=os.path.join(root, "snapshots"),
            catalog=catalog,
            policy=SR.ApprovalPolicy(decider=handoff_decider),
            agent_entry=agent,
            approval_timeout=8.0,
            policy_timeout=1.0,
            progress_interval=0.0,
        )

    async def wait_for(self, predicate, timeout=8.0, interval=0.01):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            await asyncio.sleep(interval)
        return False

    def build_plan(self):
        return SR.SessionPlan(
            "HANDOFF-TX-1",
            nodes=[
                tool_node("n1", "big"),
                agent_node("n2", "step-two", deps=("n1",)),
                tool_node("n3", "danger", deps=("n2",), amount=42),
                agent_node("n4", "fail-once-please", deps=("n3",),
                           max_retries=1),
            ],
            labels={"goal": "跨设备传输", "owner": "device-A"},
        )

    @staticmethod
    def _host_port(server):
        host, port = server.url.rsplit(":", 1)
        return host.replace("http://", ""), int(port)

    @staticmethod
    def _under(path, root):
        return os.path.normcase(os.path.abspath(path)).startswith(
            os.path.normcase(os.path.abspath(root)) + os.sep)

    # ── 主链路：导出 → HTTP 传输 → 对端续跑 ─────────────────────

    async def test_http_handoff_and_resume_on_peer(self):
        root_a = tempfile.mkdtemp(prefix="xlly-htA-")
        root_b = tempfile.mkdtemp(prefix="xlly-htB-")
        path_a = os.path.join(root_a, "snapshots", "handoff.json")
        artifact = os.path.join(root_a, "out", "report.md")

        catalog_a, agent_a = CountingCatalog(), CountingAgent()
        rt_a = self.make_runtime(root_a, catalog_a, agent_a)
        inbox = ""
        bundle = {}

        async with rt_a:
            rt_a.submit(self.build_plan())
            hit = await self.wait_for(
                lambda: len(rt_a.waiting_approvals()) == 1, timeout=8.0)
            self.assertTrue(hit, "设备 A 没有进入待审批（HITL）状态")
            sid = str(rt_a.waiting_approvals()[0]["session_id"])

            await rt_a.export_checkpoint(
                sid, path_a, origin="device-A", data_root=root_a,
                artifacts=[artifact], note="去上课前交棒")
            bundle = CK.load(path_a)

            # 对端监听（B 的数据根），走真实 HTTP；阻塞调用放到线程里，
            # 免得 HTTP 服务启停阻塞事件循环（否则 asyncio 会告警慢回调）。
            server = HT.HandoffServer(root_b)
            await asyncio.to_thread(server.start)
            try:
                # 运行时一步完成「导出 → 传输」，证明不是只有裸接口
                res = await rt_a.handoff_to(
                    sid, server.url, origin="device-A", data_root=root_a,
                    artifacts=[artifact], note="去上课前交棒", timeout=3.0)
                # handoff_to 自己导出的那份才是真正发出去的包（时间戳以它为准）
                bundle = CK.load(os.path.join(
                    root_a, "snapshots", "handoff-%s.json" % sid))
                self.assertTrue(res.get("ok"), res)
                self.assertFalse(res["degraded"])
                self.assertEqual(res["protocol"], HT.PROTOCOL_VERSION)
                self.assertTrue(res["peer"].startswith("http://127.0.0.1:"))
                received = res["received"]
                inbox = received["path"]
                self.assertTrue(self._under(inbox, root_b),
                                "落盘必须在 B 的数据根内：%s" % inbox)
                self.assertFalse(self._under(inbox, root_a),
                                 "不许落到 A 的数据根（等于没传输）")
                self.assertEqual(received["session_id"], sid)
                self.assertEqual(received["data_root"], root_b)
                # 逐字段相等：真的搬过去了，不是「响应看起来 ok」
                self.assertEqual(CK.load(inbox), bundle)
                self.assertEqual(CK.summary(CK.load(inbox)), CK.summary(bundle))
                self.assertEqual(CK.summary(bundle)["data_root"], root_a)
                # A 的导出文件仍在：复制语义，不是移动，A 侧不被污染
                self.assertTrue(os.path.exists(path_a))
                # A 自己继续跑完（证明包是冻结副本）
                self.assertTrue(rt_a.approve(sid, True))
                await rt_a.manager.join(sid, timeout=15.0)
                self.assertEqual(rt_a.manager.get(sid).state,
                                 SM.SessionState.DONE)
            finally:
                await asyncio.to_thread(server.stop)

        # 服务已停：B 只用手里的包续跑（不再依赖 A 的目录）
        self.assertFalse(self._under(inbox, root_a))
        catalog_b, agent_b = CountingCatalog(), CountingAgent()
        rt_b = self.make_runtime(root_b, catalog_b, agent_b)
        async with rt_b:
            await rt_b.restore_session(inbox)
            report = dict(rt_b.last_restore or {})
            session_b = rt_b.manager.get(sid)

            self.assertEqual(session_b.context.get("messages"),
                             CK.messages_of(bundle))
            self.assertEqual(session_b.context.get("tool_calls"),
                             CK.tool_calls_of(bundle))
            self.assertEqual(set(session_b.dag), set(bundle["dag"]))
            self.assertEqual(session_b.cursor.get("interrupted_approvals")
                             and list(session_b.cursor["interrupted_approvals"]
                                      .values())[0]["args"], {"amount": 42})
            self.assertTrue(report.get("resumable"))

            # 续跑：B 重新发起审批（原始参数随包过来）
            resume = asyncio.create_task(
                rt_b.resume_restored(sid, timeout=20.0))
            hit_b = await self.wait_for(
                lambda: len(rt_b.waiting_approvals()) == 1, timeout=8.0)
            self.assertTrue(hit_b, "设备 B 续跑没有重新发起审批")
            self.assertTrue(rt_b.approve(sid, True))
            await resume
            self.assertEqual(rt_b.manager.get(sid).state, SM.SessionState.DONE)

            # 续跑侧不重复执行 A 上已完成的工作
            self.assertEqual(catalog_b.calls, ["danger"],
                             "B 只该跑未完成的 n3；n1(big) 不得重跑")
            self.assertEqual(agent_b.calls, 2, "n4 应失败一次后重试成功")
            self.assertEqual(catalog_a.calls, ["big", "danger"])
            states = {k: v["state"] for k, v in session_b.results.items()}
            self.assertEqual([states[k] for k in ("n1", "n2", "n3", "n4")],
                             ["success"] * 4)
            self.assertEqual(int(session_b.results["n4"]["attempts"]), 2)
            # 上下文是「A 的旧消息 + B 的新消息」
            msgs_b = session_b.context["messages"]
            self.assertEqual(msgs_b[:len(CK.messages_of(bundle))],
                             CK.messages_of(bundle))
            self.assertGreater(len(msgs_b), len(CK.messages_of(bundle)))

    # ── 分支 1：对端不可达 → 本机单跑 + 明确告知 ────────────────

    async def test_unreachable_peer_degrades_to_local_run(self):
        root = tempfile.mkdtemp(prefix="xlly-htLocal-")
        server = HT.HandoffServer(root)
        url = await asyncio.to_thread(server.start)
        await asyncio.to_thread(server.stop)           # 端口随即关闭

        bundle = CK.build({"session_id": "DEGRADE-1", "dag": {}, "results": {},
                           "context": {}, "cursor": {},
                           "pending_approvals": {}, "epoch": 0},
                          origin="device-A", data_root=root)
        res = await asyncio.to_thread(
            HT.HandoffClient(url, timeout=1.0).push, bundle)

        self.assertFalse(res["ok"])
        self.assertTrue(res["degraded"], "不可达必须显式降级")
        self.assertTrue(res["local"])
        self.assertEqual(res["code"], "unreachable")
        self.assertTrue(res["notice"])
        self.assertNotEqual(res["notice"], "handoff.transport.unreachable")
        self.assertIn("peer", res)

        # 降级语义：本机继续跑，且不撒谎说自己分布式成功
        catalog, agent = CountingCatalog(), CountingAgent()
        rt = self.make_runtime(root, catalog, agent)
        async with rt:
            rt.submit(SR.SessionPlan("LOCAL-1",
                                     nodes=[tool_node("n1", "fast")]))
            await rt.manager.join("LOCAL-1", timeout=10.0)
            self.assertEqual(rt.manager.get("LOCAL-1").state,
                             SM.SessionState.DONE)
            self.assertEqual(catalog.calls, ["fast"])

    # ── 分支 2：版本 / 格式不一致 → 明确失败，不降级 ────────────

    def test_schema_and_protocol_mismatch_are_explicit(self):
        root = tempfile.mkdtemp(prefix="xlly-htMix-")
        with HT.HandoffServer(root) as server:
            host, port = self._host_port(server)

            # 服务端：协议版本不一致
            status, payload = raw_post(
                host, port, body=b'{"session_id":"X"}',
                headers={HT.PROTOCOL_HEADER: "999"})
            self.assertEqual(status, 400)
            self.assertEqual(payload.get("code"), "protocol_mismatch")
            self.assertEqual(payload.get("peer"), 999)
            self.assertEqual(payload.get("expect"), HT.PROTOCOL_VERSION)

            # 服务端：包格式不一致（缺 checkpoint 元信息）
            status, payload = raw_post(
                host, port, body=b'{"session_id":"X"}',
                headers={HT.PROTOCOL_HEADER: "1"})
            self.assertEqual(status, 400)
            self.assertEqual(payload.get("code"), "schema_mismatch")
            self.assertTrue(payload.get("notice"))

            # 客户端：本地校验同样拒，且绝不降级成「本机单跑」
            res = HT.HandoffClient(server.url).push({"session_id": "X"})
            self.assertFalse(res["ok"])
            self.assertFalse(res["degraded"])
            self.assertEqual(res["code"], "schema_mismatch")

            # 版本过高走同一支
            bundle = CK.build({"session_id": "V-1"}, origin="A")
            bundle["checkpoint"]["version"] = CK.VERSION + 1
            res = HT.HandoffClient(server.url).push(bundle)
            self.assertFalse(res["ok"])
            self.assertFalse(res["degraded"])
            self.assertEqual(res["code"], "schema_mismatch")

    # ── 分支 3：检查点被截断 → 按声明长度拒收 ──────────────────

    def test_truncated_body_is_rejected(self):
        root = tempfile.mkdtemp(prefix="xlly-htTrunc-")
        with HT.HandoffServer(root, read_timeout=2.0) as server:
            host, port = self._host_port(server)
            body = b'{"session_id":"TRUNC-1","checkpoint":{"schema":"xlly.'
            status, payload = raw_post(
                host, port, body=body,
                headers={HT.PROTOCOL_HEADER: "1",
                         "Content-Length": str(len(body) + 4000)})
            self.assertEqual(status, 400)
            self.assertEqual(payload.get("code"), "truncated")
            self.assertEqual(payload.get("got"), len(body))
            self.assertGreater(payload.get("expect"), len(body))
            self.assertTrue(payload.get("notice"))
            # 截断的包没有被落盘（inbox 里不许出现半个包）
            self.assertEqual(os.listdir(server.inbox), [])

    # ── 分支 4：正文未读就拒绝 → 必须断开连接（2026-11-13 分帧缺陷）──

    def test_reject_before_body_closes_connection(self):
        """协议不匹配时正文没被消费，同一连接上不许再写出第二份响应。

        修复前实测（探针 `probe_handoff_framing.py` A 段，20/20）：
        一份 233 字节 JSON 之后恒定多出约 400 字节 HTML
        （`Bad request syntax ('{"session_id":"FRAME-1"}')`），
        且 `raw_post` 的读法会把两份拼起来交给 `json.loads` → `Extra data`。
        修复后：服务端置 `close_connection`，第一份响应之后立刻 EOF，多出字节为 0。
        """
        root = tempfile.mkdtemp(prefix="xlly-htFrame-")
        with HT.HandoffServer(root) as server:
            host, port = self._host_port(server)
            body = b'{"session_id":"FRAME-1"}'
            status, payload, extra, closed = post_then_drain(
                host, port, body=body, headers={HT.PROTOCOL_HEADER: "999"})
            self.assertEqual(status, 400)
            self.assertEqual(payload.get("code"), "protocol_mismatch")
            self.assertEqual(extra, b"",
                             "拒绝后同一连接上又写了一份正文：%r" % extra[:80])
            self.assertTrue(closed, "拒绝后服务端没有断开连接")
            # 正常请求不受影响（新连接仍然 200）
            bundle = CK.build({"session_id": "FRAME-OK"}, origin="A")
            res = HT.HandoffClient(server.url).push(bundle)
            self.assertTrue(res["ok"], res)

    # ── i18n：新增 key 必须 zh/en 齐全 ─────────────────────────

    def test_transport_i18n_keys_cover_all_langs(self):
        keys = [
            "handoff.transport.unreachable",
            "handoff.transport.protocol_mismatch",
            "handoff.transport.schema_mismatch",
            "handoff.transport.truncated",
            "handoff.transport.remote_error",
        ]
        missing = i18n.missing_keys()
        self.assertEqual([m for m in missing
                          if m.startswith("handoff.transport.")], [])
        old = i18n.current()
        try:
            for lang in i18n.LANGS:
                ok, err = i18n.set_language(lang, persist=False)
                self.assertTrue(ok, err)
                for key in keys:
                    text = i18n.t(key, peer="127.0.0.1:1", expect=1, got=0,
                                  detail="d", err="e")
                    self.assertTrue(text)
                    self.assertNotEqual(text, key,
                                        "%s 在 %s 下缺文案" % (key, lang))
        finally:
            i18n.set_language(old, persist=False)


if __name__ == "__main__":
    unittest.main()

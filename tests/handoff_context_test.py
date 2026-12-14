# -*- coding: utf-8 -*-
"""交接上下文层（``core/handoff_context``）测试：schema / 摘要 / 裁剪 / 丢失清单 / 续跑。

运行：
    python -m unittest tests.handoff_context_test -v

核心是三类反例（对应验收 AC136.69.3/4/5）：
  1. 完整交接 → 接收端续跑结果与「本地断点续跑」逐项一致；
  2. 故意截断历史尾部 → 明确报 ``context_incomplete`` 且说清缺哪段，不硬跑；
  3. digest 被篡改 → ``digest_mismatch`` 拒绝，并给出可读原因。

另含：传输层接收点（``/v1/handoff/context``）的 200/400 端到端；
窄屏纯文本渲染（Termux）；构造/校验全程不碰网络。

数据根隔离：``XLLY_DATA`` 指向本测试私有目录，避免污染真实 ``data/``。
"""
import asyncio
import json
import os
import shutil
import socket
import sys
import tempfile
import unittest
from http.client import HTTPConnection

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

PORTABLE = os.path.dirname(ROOT)
TMP_ROOT = os.path.join(PORTABLE, "runtime", "tmp", "handoff-context")
os.makedirs(TMP_ROOT, exist_ok=True)
os.environ["XLLY_DATA"] = os.path.join(TMP_ROOT, "data")

from xlly_harness.core import handoff_context as HC            # noqa: E402
from xlly_harness.core import handoff_transport as HT         # noqa: E402
from xlly_harness.core import task_graph as TG                # noqa: E402
from xlly_harness.core.types import NodeSpec                  # noqa: E402


def _msgs(n):
    rows = []
    for i in range(n):
        role = "user" if i % 4 == 0 else "assistant"
        rows.append({"role": role, "content": "message-%03d" % i})
    return rows


def _node(nid, deps=(), files=None):
    return NodeSpec(id=nid, prompt="do-" + nid, deps=tuple(deps),
                    max_retries=0, meta={"files": list(files or [])})


def _recompute_digest(bundle):
    bundle["digest"]["value"] = HC.payload_digest(bundle["payload"])
    return bundle


class HandoffContextSchemaTest(unittest.TestCase):
    """schema / 裁剪 / 丢失清单 / 量化 / 窄屏。"""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="hctx-schema-", dir=TMP_ROOT)
        self.text = os.path.join(self.dir, "plan.txt")
        with open(self.text, "w", encoding="utf-8") as f:
            f.write("hello context\n" * 20)
        self.binary = os.path.join(self.dir, "blob.bin")
        with open(self.binary, "wb") as f:
            f.write(b"\x00\x01\x02BINARY\x00DATA" * 50)
        self.missing = os.path.join(self.dir, "gone.txt")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _bundle(self):
        tasks = {
            "nodes": [
                {"id": "n1", "deps": [], "state": "SUCCESS", "output": "a-out"},
                {"id": "n2", "deps": ["n1"], "state": "PENDING"},
                {"id": "n3", "deps": ["n2"], "state": "PENDING",
                 "files": ["gone.txt"]},
            ]
        }
        return HC.build(
            session_id="S-SCHEMA",
            messages=_msgs(100),
            goal={"id": "G1", "objective": "ship it", "state": "running"},
            tasks=tasks,
            tool_results=[{"tool": "search", "status": "success",
                           "output": "x" * 1000}],
            files=[self.text, self.binary, self.missing],
            inflight=[{"tool": "run_shell", "bytes": 4096}],
            history_window=10,
            max_summary_chars=100,
            origin="laptop-A",
            now=1794200000.0,
        )

    def test_schema_version_and_digest(self):
        b = self._bundle()
        self.assertEqual(b["schema"], HC.SCHEMA)
        self.assertEqual(b["version"], HC.VERSION)
        self.assertEqual(b["digest"]["algo"], "sha256")
        self.assertEqual(b["digest"]["value"],
                         HC.payload_digest(b["payload"]))
        info = HC.verify(b)
        self.assertTrue(info["ok"])
        self.assertEqual(info["session_id"], "S-SCHEMA")

    def test_trim_ratio_and_quantification(self):
        b = self._bundle()
        meta = b["payload"]["meta"]
        self.assertEqual(meta["history_total"], 100)
        self.assertEqual(meta["history_kept"], 10)
        self.assertEqual(meta["history_dropped"], 90)
        self.assertAlmostEqual(meta["trimmed_ratio"], 0.9, places=4)
        self.assertGreater(meta["payload_bytes"], 0)
        self.assertGreater(b["stats"]["bundle_bytes"], 0)
        # 量化口径：完整包字节 >= payload 字节；文件正文一律未携带。
        self.assertGreaterEqual(b["stats"]["bundle_bytes"],
                                b["stats"]["payload_bytes"])
        self.assertEqual(b["stats"]["files_without_body"], 3)

    def test_loss_report_is_explicit_for_all_required_kinds(self):
        b = self._bundle()
        kinds = {row["kind"] for row in b["loss_report"]}
        for kind in ("history_trimmed", "file_body", "binary_file",
                     "file_unreadable", "inflight_tool_output",
                     "tool_result_truncated"):
            self.assertIn(kind, kinds, "缺少丢失项类别：%s" % kind)
        for row in b["loss_report"]:
            self.assertTrue(row["reason"])
            self.assertTrue(row["receiver_sees"],
                            "每个丢失项都必须说明接收端看到什么")
            self.assertTrue(row["resumable_after"])

    def test_trim_never_starts_with_orphan_tool_result(self):
        rows = [{"role": "assistant", "content": "a"},
                {"role": "assistant", "content": "b", "tool_calls": [{}]},
                {"role": "tool", "content": "t1"},
                {"role": "tool", "content": "t2"},
                {"role": "assistant", "content": "c"}]
        kept, info = HC.trim_history(rows, 4)
        # start=1 是 assistant(tool_calls)，保留合法；换一个让起点落在 tool 的例子：
        kept2, info2 = HC.trim_history(rows, 3)
        self.assertEqual(HC._role(kept2[0]), "assistant")
        self.assertNotEqual(HC._role(kept2[0]), "tool")
        self.assertEqual(info2["kept"], len(kept2))
        self.assertGreater(info["dropped"], 0)

    def test_resume_plan_blocks_missing_files(self):
        b = self._bundle()
        plan = b["payload"]["resume_plan"]
        self.assertEqual(plan["reusable_done"], ["n1"])
        # n3 声明依赖 gone.txt，而指纹 exists=false → 显式阻塞
        self.assertEqual([x["node"] for x in plan["blocked_by_missing_files"]],
                         ["n3"])
        self.assertFalse(plan["can_continue_immediately"])

    def test_render_summary_narrow_screen(self):
        b = self._bundle()
        for width in (24, 32, 80):
            lines = HC.render_summary(b, width=width)
            self.assertTrue(lines)
            for line in lines:
                self.assertLessEqual(HC.display_width(line), width,
                                     "窄屏溢出：%r @%d" % (line, width))

    def test_build_verify_render_need_no_network(self):
        real_socket = socket.socket

        def _boom(*a, **k):
            raise AssertionError("交接包构造/校验不应打开网络")

        socket.socket = _boom
        try:
            b = self._bundle()
            self.assertTrue(HC.verify_result(b)["ok"])
            HC.render_summary(b, width=28)
        finally:
            socket.socket = real_socket


class HandoffContextCounterexampleTest(unittest.TestCase):
    """三态反例：截断、篡改、版本/清单缺失。"""

    def _base(self, n=60, window=40):
        return HC.build(session_id="S-NEG", messages=_msgs(n),
                        history_window=window, now=1794200001.0)

    def test_truncated_tail_is_reported_not_run(self):
        b = self._base(n=60, window=40)          # 丢 20 条，保留 40
        # 模拟「生产者把尾部 5 条弄丢，但摘要按残缺内容重算」——
        # 摘要对得上，只能靠完整性账本发现问题。
        del b["payload"]["session"]["history"][-5:]
        _recompute_digest(b)
        outcome = HC.verify_result(b)
        self.assertFalse(outcome["ok"])
        self.assertEqual(outcome["code"], "context_incomplete")
        self.assertEqual(outcome["missing"]["side"], "tail")
        self.assertEqual(outcome["missing"]["count"], 5)
        self.assertIn("不完整", outcome["notice"])
        with self.assertRaises(HC.IncompleteContext):
            HC.verify(b)
        with self.assertRaises(HC.IncompleteContext):
            HC.save(b, os.path.join(TMP_ROOT, "should-not-exist.json"))

    def test_digest_tamper_is_rejected_with_reason(self):
        b = self._base()
        b["payload"]["goal"] = {"id": "G", "objective": "tampered",
                                "state": "running", "progress": {}}
        outcome = HC.verify_result(b)
        self.assertFalse(outcome["ok"])
        self.assertEqual(outcome["code"], "digest_mismatch")
        self.assertIn("摘要", outcome["notice"])
        self.assertIn("拒绝", outcome["notice"])
        with self.assertRaises(HC.DigestMismatch):
            HC.verify(b)

    def test_version_newer_is_rejected_not_best_effort(self):
        b = self._base()
        b["version"] = HC.VERSION + 1
        outcome = HC.verify_result(b)
        self.assertEqual(outcome["code"], "version_mismatch")
        self.assertIn("升级", outcome["notice"])

    def test_version_older_is_rejected(self):
        b = self._base()
        b["version"] = HC.MIN_VERSION - 1
        outcome = HC.verify_result(b)
        self.assertEqual(outcome["code"], "version_mismatch")

    def test_schema_mismatch(self):
        b = self._base()
        b["schema"] = "xlly.session.checkpoint"
        self.assertEqual(HC.verify_result(b)["code"], "schema_mismatch")

    def test_missing_loss_report_is_rejected(self):
        b = self._base()
        del b["loss_report"]
        _recompute_digest(b)
        outcome = HC.verify_result(b)
        self.assertEqual(outcome["code"], "loss_report_missing")
        self.assertIn("丢失清单", outcome["notice"])

    def test_unknown_field_is_forward_compatible(self):
        b = self._base()
        b["payload"]["future_field"] = {"hint": "ignored-but-safe"}
        _recompute_digest(b)
        self.assertTrue(HC.verify_result(b)["ok"])


class HandoffContextResumeTest(unittest.TestCase):
    """完整交接 vs 本地断点续跑：结果必须一致（可比对判据）。"""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="hctx-resume-", dir=TMP_ROOT)
        self.state = os.path.join(self.dir, "state.json")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _nodes(self):
        return [_node("n1"), _node("n2", deps=("n1",)),
                _node("n3", deps=("n2",))]

    def _run(self, *, executor, **kw):
        return asyncio.run(TG.TaskGraph(self._nodes()).run(
            executor=executor, session_id="S-RESUME", **kw))

    def test_full_handoff_matches_local_resume(self):
        # 阶段 1：n2 失败一次，留下断点（n1 成功 / n3 跳过）。
        def phase1(node, ctx):
            if node.id == "n2":
                raise RuntimeError("boom-on-n2")
            return node.id + "-out"

        first = self._run(executor=phase1, state_path=self.state)
        self.assertEqual(first.state_counts()["ok"], 1)
        self.assertEqual(first.state_counts()["failed"], 1)
        self.assertEqual(first.state_counts()["skipped"], 1)
        with open(self.state, encoding="utf-8") as f:
            snapshot = json.load(f)

        # 路线 A：本地按断点文件续跑。
        local_exec = []

        def local_ok(node, ctx):
            local_exec.append(node.id)
            return node.id + "-out"

        local = self._run(executor=local_ok, state_path=self.state)
        # 路线 B：把同一份快照打成交接包，接收端按 bundle 续跑。
        bundle = HC.build(session_id="S-RESUME", messages=_msgs(20),
                          tasks=snapshot, origin="laptop-A")
        rows = HC.resume_results(bundle)
        self.assertEqual([r.task_id for r in rows], ["n1"])
        handoff_exec = []

        def handoff_ok(node, ctx):
            handoff_exec.append(node.id)
            return node.id + "-out"

        handoff = self._run(executor=handoff_ok, resume_from=rows)

        # 判据 1：状态计数逐项一致。
        self.assertEqual(local.state_counts(), handoff.state_counts())
        # 判据 2：每节点输出一致。
        lp = {k: v.output for k, v in local.by_id().items()}
        hp = {k: v.output for k, v in handoff.by_id().items()}
        self.assertEqual(lp, hp)
        # 判据 3：都不重复执行已成功节点 n1。
        self.assertEqual(local_exec, ["n2", "n3"])
        self.assertEqual(handoff_exec, ["n2", "n3"])
        self.assertTrue(local.ok and handoff.ok)

    def test_resume_capability_statement(self):
        """「不带文件正文」时用户实际能接续到哪一步。"""
        snapshot = {
            "dag": {"n1": {"deps": []}, "n2": {"deps": ["n1"]},
                    "n3": {"deps": ["n2"], "files": ["missing.py"]}},
            "cursor": {"results": {
                "n1": {"state": "SUCCESS", "output": "done-1"},
                "n2": {"state": "PENDING"},
                "n3": {"state": "PENDING"},
            }},
        }
        b = HC.build(session_id="S-CAP", messages=_msgs(5), tasks=snapshot)
        plan = b["payload"]["resume_plan"]
        self.assertEqual(plan["reusable_done"], ["n1"])
        self.assertEqual(plan["next_ready"], ["n2"])
        self.assertEqual([x["node"] for x in plan["blocked_by_missing_files"]],
                         ["n3"])
        self.assertFalse(plan["can_continue_immediately"])


class HandoffContextTransportTest(unittest.TestCase):
    """传输层最小接收点：/v1/handoff/context 的 200/400。"""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="hctx-http-", dir=TMP_ROOT)
        self.root = os.path.join(self.dir, "device-B")
        os.makedirs(self.root, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def _post(self, url, body):
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        host, port = url.replace("http://", "").split(":")
        conn = HTTPConnection(host, int(port), timeout=5.0)
        try:
            conn.request("POST", HT.PATH_CONTEXT, body=raw, headers={
                HT.PROTOCOL_HEADER: str(HT.PROTOCOL_VERSION),
                "Content-Type": "application/json",
            })
            resp = conn.getresponse()
            data = resp.read()
            return resp.status, json.loads(data.decode("utf-8"))
        finally:
            conn.close()

    def test_accept_valid_bundle(self):
        b = HC.build(session_id="S-HTTP", messages=_msgs(12),
                     history_window=10)
        with HT.HandoffServer(self.root, host="127.0.0.1", port=0) as server:
            status, payload = self._post(server.url, b)
        self.assertEqual(status, 200, payload)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["digest"]["value"], b["digest"]["value"])
        self.assertEqual(payload["loss_count"], len(b["loss_report"]))
        saved = payload["received"]["path"]
        self.assertTrue(os.path.exists(saved))
        self.assertEqual(HC.load(saved)["digest"]["value"],
                         b["digest"]["value"])

    def test_reject_digest_tamper(self):
        b = HC.build(session_id="S-HTTP-BAD", messages=_msgs(5))
        b["payload"]["session"]["history"][0]["content"] = "evil"
        with HT.HandoffServer(self.root, host="127.0.0.1", port=0) as server:
            status, payload = self._post(server.url, b)
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "digest_mismatch")
        self.assertTrue(payload["notice"])

    def test_reject_incomplete_tail(self):
        b = HC.build(session_id="S-HTTP-CUT", messages=_msgs(60),
                     history_window=40)
        del b["payload"]["session"]["history"][-5:]
        _recompute_digest(b)
        with HT.HandoffServer(self.root, host="127.0.0.1", port=0) as server:
            status, payload = self._post(server.url, b)
        self.assertEqual(status, 400)
        self.assertEqual(payload["code"], "context_incomplete")
        self.assertEqual(payload["missing"]["count"], 5)

    def test_ping_still_works(self):
        with HT.HandoffServer(self.root, host="127.0.0.1", port=0) as server:
            host, port = server.url.replace("http://", "").split(":")
            conn = HTTPConnection(host, int(port), timeout=5.0)
            try:
                conn.request("GET", HT.PATH_PING)
                resp = conn.getresponse()
                self.assertEqual(resp.status, 200)
                data = json.loads(resp.read().decode("utf-8"))
            finally:
                conn.close()
        self.assertEqual(data["schema"], "xlly.session.checkpoint")


if __name__ == "__main__":
    unittest.main(verbosity=2)

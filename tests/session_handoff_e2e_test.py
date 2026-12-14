# -*- coding: utf-8 -*-
"""跨设备会话交接 / 断点续跑端到端回归（两个独立数据根模拟两台设备）。

运行：
    python -m unittest tests.session_handoff_e2e_test -v

场景（设备 A）：
  n1 工具节点（超长结果，验证不被 2000 字截断）
  n2 模型节点（多步工具调用：assistant.tool_calls + tool 结果）
  n3 工具节点（触发 HITL，跑到这里挂起 —— 就在此刻导出检查点）
  n4 模型节点（首次调用抛错、重试后成功）

随后把检查点拷到设备 B（另一个数据根）→ 恢复 → 续跑：

  · 已成功的 n1/n2 不再执行（工具与模型调用计数为 0）；
  · 挂起的 n3 在 B 重新发起审批，批准后完成；
  · n4 在 B 上失败一次后重试成功（attempts == 2）；
  · 消息序列 / 工具调用对 / DAG 节点与依赖 / 逐节点状态 / 待审批原始参数 /
    会话级配置 / 原数据根 —— 逐字段对比，不是「能启动就算成功」。

不属于 QUICK：真实起线程池 + DAG + HITL 等待，单跑约 1~2s（见 REPORT）。
"""
import asyncio
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

# 数据根隔离：避免误写真实 data/
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-handoff-")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import checkpoint_bundle as CK   # noqa: E402
from xlly_harness.core import session_manager as SM     # noqa: E402
from xlly_harness.core import superagent_runtime as SR  # noqa: E402
from xlly_harness.core.types import NodeSpec, TaskState  # noqa: E402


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
    """模型替身：写多步工具调用消息；``fail_once`` 的 prompt 第一次必失败。"""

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


class SessionHandoffE2ETestCase(unittest.IsolatedAsyncioTestCase):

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
            "HANDOFF-1",
            nodes=[
                tool_node("n1", "big"),
                agent_node("n2", "step-two", deps=("n1",)),
                tool_node("n3", "danger", deps=("n2",), amount=42),
                agent_node("n4", "fail-once-please", deps=("n3",),
                           max_retries=1),
            ],
            labels={"goal": "跨设备交接", "owner": "device-A"},
        )

    async def test_two_device_handoff_resumes_without_context_loss(self):
        root_a = tempfile.mkdtemp(prefix="xlly-devA-")
        root_b = tempfile.mkdtemp(prefix="xlly-devB-")
        wire = tempfile.mkdtemp(prefix="xlly-wire-")
        bundle_path = os.path.join(wire, "checkpoint.json")
        artifact = os.path.join(root_a, "out", "report.md")

        catalog_a, agent_a = CountingCatalog(), CountingAgent()
        rt_a = self.make_runtime(root_a, catalog_a, agent_a)

        async with rt_a:
            rt_a.submit(self.build_plan())
            hit = await self.wait_for(
                lambda: len(rt_a.waiting_approvals()) == 1, timeout=8.0)
            self.assertTrue(hit, "设备 A 没有进入待审批（HITL）状态")
            pending = rt_a.waiting_approvals()[0]
            sid = str(pending["session_id"])
            self.assertEqual(rt_a.manager.get(sid).state,
                             SM.SessionState.WAITING_APPROVAL)

            # ── 就在挂起处导出检查点 ──────────────────────────────
            brief = await rt_a.export_checkpoint(
                sid, bundle_path, origin="device-A",
                data_root=root_a, artifacts=[artifact],
                note="笔记本关机前交棒")
            self.assertEqual(brief["session_id"], sid)

            with open(bundle_path, "r", encoding="utf-8") as fh:
                exported = json.load(fh)

            # 导出即固化：A 之后再跑，不影响已写出的包
            self.assertTrue(rt_a.approve(sid, True))
            await rt_a.manager.join(sid, timeout=15.0)
            session_a = rt_a.manager.get(sid)
            self.assertEqual(session_a.state, SM.SessionState.DONE)

        # ── 包自检：不可续项必须显式登记，不许静默 ─────────────────
        ok, why = CK.validate(exported)
        self.assertTrue(ok, why)
        kinds = {x["kind"] for x in CK.unresumable_of(exported)}
        self.assertIn("pending_approval", kinds)
        self.assertIn("host_path_artifact", kinds)
        self.assertIn("file_handle", kinds)
        for item in CK.unresumable_of(exported):
            self.assertEqual(item["status"], "unresumable")
            self.assertTrue(item["reason"])
        self.assertEqual(exported["checkpoint"]["data_root"], root_a)

        # 拷贝到「另一台设备」的数据根
        shutil.copy2(bundle_path, os.path.join(root_b, "checkpoint.json"))

        # ── 设备 B：恢复 + 逐字段对账 ─────────────────────────────
        catalog_b, agent_b = CountingCatalog(), CountingAgent()
        rt_b = self.make_runtime(root_b, catalog_b, agent_b)
        async with rt_b:
            restored = await rt_b.restore_session(
                os.path.join(root_b, "checkpoint.json"))
            report = dict(getattr(rt_b, "last_restore", {}) or {})
            session_b = rt_b.manager.get(sid)

            # 1) 会话级配置与数据根
            self.assertEqual(session_b.workspace, session_a.workspace)
            self.assertEqual(dict(session_b.labels), dict(session_a.labels))
            self.assertEqual(exported["checkpoint"]["config"]["workspace"],
                             session_a.workspace)
            self.assertEqual(exported["checkpoint"]["config"]["labels"],
                             dict(session_a.labels))
            self.assertNotEqual(root_a, root_b)

            # 2) 恢复即增代（交棒方向单一）
            self.assertEqual(int(session_b.epoch), int(exported["epoch"]) + 1)

            # 3) 消息序列（顺序 + 角色 + 内容）逐条相等
            exp_msgs = CK.messages_of(exported)
            self.assertEqual(session_b.context.get("messages"), exp_msgs)
            self.assertEqual(len(exp_msgs), 4,
                             "导出时只跑到 n2（n3 挂起、n4 未跑）")
            self.assertEqual([m["role"] for m in exp_msgs][:4],
                             ["user", "assistant", "tool", "assistant"])

            # 4) 工具调用与结果（含未被 2000 字截断的全量结果）
            exp_calls = CK.tool_calls_of(exported)
            self.assertEqual(session_b.context.get("tool_calls"), exp_calls)
            self.assertIn("n1", exp_calls)
            self.assertTrue(exp_calls["n1"]["result"].endswith("-END"))
            self.assertGreater(len(exp_calls["n1"]["result"]), BIG_LEN)

            # 5) DAG 节点与依赖关系
            exp_dag = exported["dag"]
            self.assertEqual(set(session_b.dag), set(exp_dag))
            for nid, spec in exp_dag.items():
                self.assertEqual(session_b.dag[nid]["deps"], spec["deps"])
                self.assertEqual(session_b.dag[nid]["meta"], spec["meta"])
            self.assertEqual(session_b.dag["n4"]["deps"], ["n3"])

            # 6) 逐节点状态：成功节点保留，挂起/未跑节点不得伪造成功
            exp_results = exported["results"]
            self.assertEqual(set(session_b.results), set(exp_results))
            self.assertEqual(exp_results["n1"]["state"], "success")
            self.assertEqual(exp_results["n2"]["state"], "success")
            self.assertNotIn("n3", exp_results)
            self.assertNotIn("n4", exp_results)

            # 7) 待审批项原始请求参数（快照按 approval_id 归档，不按节点 id）
            interrupted = session_b.cursor.get("interrupted_approvals") or {}
            self.assertEqual(len(interrupted), 1)
            entry = list(interrupted.values())[0]
            self.assertEqual(entry["tool"], "danger")
            self.assertEqual(entry["args"], {"amount": 42})
            exp_pending = list(exported["pending_approvals"].values())[0]
            self.assertEqual(exp_pending["tool"], "danger")
            self.assertEqual(exp_pending["args"], {"amount": 42})

            # 8) 运行态回灌摘要
            self.assertEqual(report.get("messages_restored"), len(exp_msgs))
            self.assertEqual(report.get("dag_nodes"), len(exp_dag))
            self.assertTrue(report.get("resumable"))

            # ── 在 B 上续跑 ─────────────────────────────────────
            resume = asyncio.create_task(
                rt_b.resume_restored(sid, timeout=20.0))
            hit_b = await self.wait_for(
                lambda: len(rt_b.waiting_approvals()) == 1, timeout=8.0)
            self.assertTrue(hit_b, "设备 B 续跑没有重新发起审批")
            self.assertTrue(rt_b.approve(sid, True))
            await resume

            session_b = rt_b.manager.get(sid)
            self.assertEqual(session_b.state, SM.SessionState.DONE)

            # 9) 已成功节点不重复执行
            self.assertEqual(catalog_b.calls, ["danger"])
            self.assertEqual(catalog_a.calls, ["big", "danger"])
            self.assertEqual(agent_b.calls, 2, "n4 应失败一次后重试成功")
            self.assertEqual(agent_a.calls, 3, "n2 一次 + n4 失败重试两次")

            # 10) 续跑后的逐节点状态与尝试次数
            states = {k: v["state"] for k, v in session_b.results.items()}
            self.assertEqual(states["n1"], "success")
            self.assertEqual(states["n2"], "success")
            self.assertEqual(states["n3"], "success")
            self.assertEqual(states["n4"], "success")
            self.assertEqual(int(session_b.results["n4"]["attempts"]), 2)

            # 11) 上下文是「A 的旧消息 + B 的新消息」，前缀不丢
            msgs_b = session_b.context["messages"]
            self.assertEqual(msgs_b[:len(exp_msgs)], exp_msgs)
            self.assertGreater(len(msgs_b), len(exp_msgs))

            # 12) 工具调用对累计：n1 旧记录仍在，n3 新增
            calls_b = session_b.context["tool_calls"]
            self.assertEqual(calls_b["n1"], exp_calls["n1"])
            self.assertEqual(calls_b["n3"]["tool"], "danger")
            self.assertEqual(calls_b["n3"]["args"], {"amount": 42})

    async def test_restore_rejects_corrupt_bundle_explicitly(self):
        root = tempfile.mkdtemp(prefix="xlly-devX-")
        path = os.path.join(root, "bad.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write('{"session_id": "X", "checkpoint": {"schema": "nope"}}')
        with self.assertRaises(CK.CheckpointError):
            CK.load(path)


if __name__ == "__main__":
    unittest.main(verbosity=2)

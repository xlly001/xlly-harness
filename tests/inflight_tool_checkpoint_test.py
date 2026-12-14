# -*- coding: utf-8 -*-
"""工具执行中断（inflight_tool）检查点续跑的实测与语义测试。

覆盖：
  · 真子进程执行中 kill 后，盘上检查点到底留下了什么（改前后两态）；
  · 台账已完成 / 只读幂等 / 有副作用不可判定 三路续跑语义及反例；
  · 运行时 ``resume_restored`` 的拦截与显式放行。

数据根与临时产物全部落在 ``runtime/tmp/inflight-ckpt``，不碰真实 ``data/``。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

BASE_TMP = os.path.join(REPO, "runtime", "tmp", "inflight-ckpt")
os.makedirs(BASE_TMP, exist_ok=True)

# 导入 xlly_harness 前先钉住私有数据根，避免污染真实 data/。
_BOOT_ROOT = tempfile.mkdtemp(prefix="boot-", dir=BASE_TMP)
os.environ["XLLY_DATA"] = _BOOT_ROOT

from xlly_harness.core import checkpoint_bundle as CK          # noqa: E402
from xlly_harness.core import inflight_tool as IT              # noqa: E402
from xlly_harness.core import superagent_runtime as SR         # noqa: E402
from xlly_harness.core.types import NodeSpec                   # noqa: E402


def tearDownModule():
    shutil.rmtree(_BOOT_ROOT, ignore_errors=True)


def allow_decider(tool, args):
    return {"action": "allow", "risk": "safe", "reason": "test"}


def tool_node(nid, tool, deps=(), **args):
    return NodeSpec(id=nid, prompt="", deps=tuple(deps),
                    meta={"kind": "tool", "tool": tool, "args": args})


class RecordingCatalog:
    loaded = True
    load_error = ""

    def __init__(self, result="ok"):
        self.calls = []
        self.result = result

    def ensure_loaded(self):
        return self

    def count(self):
        return 10

    def names(self):
        return ["read_probe", "side_write", "slow_side", "fast"]

    def has(self, name):
        return True

    def resolve(self, name):
        return lambda **kw: self.execute(name, kw)

    def execute(self, name, args=None):
        self.calls.append(name)
        return self.result


class FakeSession:
    """只实现 inflight 判定需要的最小会话面。"""

    def __init__(self):
        self.cursor = {}
        self.context = {}
        self.results = {}

    def mark_dag_node(self, tid, state, output="", error=None, attempts=1):
        self.results[tid] = {"state": state, "output": output,
                             "error": error, "attempts": attempts}


CHILD_SRC = r'''
import asyncio
import os
import sys
import time

data_root, snap_dir, sentinel, mode, repo = sys.argv[1:6]
sys.path.insert(0, repo)
os.environ["XLLY_DATA"] = data_root

from xlly_harness.core import superagent_runtime as SR
from xlly_harness.core.types import NodeSpec


class Catalog:
    loaded = True
    load_error = ""

    def ensure_loaded(self):
        return self

    def count(self):
        return 2

    def names(self):
        return ["fast", "slow_side"]

    def has(self, name):
        return name in ("fast", "slow_side")

    def resolve(self, name):
        return lambda **kw: self.execute(name, kw)

    def execute(self, name, args=None):
        if name == "fast":
            return "one"
        if name == "slow_side":
            with open(sentinel, "w", encoding="utf-8") as fh:
                fh.write("started")
            time.sleep(60)
            return "never"
        raise RuntimeError(name)


def node(nid, tool, deps=()):
    return NodeSpec(id=nid, prompt="", deps=tuple(deps),
                    meta={"kind": "tool", "tool": tool, "args": {}})


async def main():
    rt = SR.SuperagentRuntime(
        snapshot_dir=snap_dir,
        catalog=Catalog(),
        policy=SR.ApprovalPolicy(
            decider=lambda t, a: {"action": "allow", "risk": "safe",
                                  "reason": "probe"}),
        approval_timeout=1.0,
        policy_timeout=1.0,
        progress_interval=0.0,
        tool_timeout=120.0,
    )
    async with rt:
        if mode == "first":
            sid = "CKPT-FIRST"
            nodes = [node("n1", "slow_side")]
        else:
            sid = "CKPT-SECOND"
            nodes = [node("n1", "fast"),
                     node("n2", "slow_side", deps=("n1",))]
        rt.submit(SR.SessionPlan(sid, nodes=nodes))
        await rt.manager.join(sid, timeout=120.0)


asyncio.run(main())
'''


class InflightUnitTest(unittest.TestCase):
    """三路语义的最小单元验证（含“错的那条路”反例）。"""

    def test_mark_started_then_finished_clears_marker_and_running(self):
        session = FakeSession()
        entry = IT.mark_started(session, "n2", "side_write", {"a": 1},
                                now=100.0)
        self.assertEqual(entry["tool"], "side_write")
        self.assertEqual(entry["effect"], IT.EFFECT_SIDE_EFFECT)
        session.cursor["running"] = ["n2"]
        self.assertTrue(IT.mark_finished(session, "n2"))
        self.assertEqual(session.cursor.get("inflight_tools"), {})
        self.assertEqual(session.cursor.get("running"), [])
        self.assertFalse(IT.mark_finished(session, "n2"))

    def test_three_semantics_and_counterexamples(self):
        # 1) 台账 ok=True → 直接取结果，不重跑
        done = FakeSession()
        done.cursor = {"inflight_tools": {
            "n2": {"task_id": "n2", "tool": "side_write",
                   "effect": IT.EFFECT_SIDE_EFFECT}}}
        done.context = {"tool_calls": {
            "n2": {"tool": "side_write", "ok": True, "result": "cached"}}}
        decisions = IT.plan_resume(done)
        self.assertEqual(decisions[0]["action"], IT.ACTION_ALREADY_DONE)
        self.assertEqual(decisions[0]["result"], "cached")

        # 反例：ok=False 不能当已完成，必须走人工确认
        failed = FakeSession()
        failed.cursor = {"inflight_tools": {
            "n2": {"task_id": "n2", "tool": "side_write",
                   "effect": IT.EFFECT_SIDE_EFFECT}}}
        failed.context = {"tool_calls": {
            "n2": {"tool": "side_write", "ok": False, "error": "boom"}}}
        self.assertEqual(IT.plan_resume(failed)[0]["action"],
                         IT.ACTION_NEEDS_CONFIRMATION)

        # 2) 只读幂等 → 允许重放
        read_only = FakeSession()
        read_only.cursor = {"inflight_tools": {
            "n3": {"task_id": "n3", "tool": "read_file",
                   "effect": IT.EFFECT_READ_ONLY}}}
        self.assertEqual(IT.plan_resume(read_only)[0]["action"],
                         IT.ACTION_REPLAY)

        # 反例：标记自称只读，但当前白名单不认它 → 仍按不可自动重放处理
        self.assertEqual(
            IT.plan_resume(read_only, readonly_tools={"other"})[0]["action"],
            IT.ACTION_NEEDS_CONFIRMATION)

        # 3) 有副作用且无证据 → 人工确认，且 apply 不得清标记
        side = FakeSession()
        side.cursor = {"inflight_tools": {
            "n4": {"task_id": "n4", "tool": "side_write",
                   "effect": IT.EFFECT_SIDE_EFFECT}}}
        decisions = IT.plan_resume(side)
        self.assertEqual(decisions[0]["action"], IT.ACTION_NEEDS_CONFIRMATION)
        outcome = IT.apply_decisions(side, decisions)
        self.assertEqual([x["task_id"] for x in outcome["kept"]], ["n4"])
        self.assertIn("n4", side.cursor["inflight_tools"])
        self.assertNotIn("n4", side.results)

    def test_legacy_running_is_conservative(self):
        legacy = FakeSession()
        legacy.cursor = {"running": ["n9"]}       # 旧格式：没有 inflight_tools 键
        decision = IT.plan_resume(legacy)[0]
        self.assertEqual(decision["action"], IT.ACTION_NEEDS_CONFIRMATION)
        self.assertEqual(decision["tool"], "")


class InflightCheckpointTest(unittest.IsolatedAsyncioTestCase):
    """真 kill 边界 + 运行时续跑接线验证。"""

    # ── 公共工具 ─────────────────────────────────────────────
    def _kill_probe(self, mode):
        root = tempfile.mkdtemp(prefix="kill-%s-" % mode, dir=BASE_TMP)
        self.addCleanup(shutil.rmtree, root, True)
        data = os.path.join(root, "data")
        snap = os.path.join(root, "snapshots")
        sentinel = os.path.join(root, "slow.started")
        os.makedirs(data, exist_ok=True)
        os.makedirs(snap, exist_ok=True)
        child = os.path.join(root, "child.py")
        with open(child, "w", encoding="utf-8") as fh:
            fh.write(CHILD_SRC)
        env = dict(os.environ)
        env["XLLY_DATA"] = data
        env["PYTHONPATH"] = REPO
        proc = subprocess.Popen(
            [sys.executable, child, data, snap, sentinel, mode, REPO],
            cwd=REPO, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        deadline = time.time() + 30.0
        while time.time() < deadline and not os.path.exists(sentinel):
            if proc.poll() is not None:
                break
            time.sleep(0.01)
        if not os.path.exists(sentinel):
            out = proc.communicate(timeout=10)[0].decode("utf-8", "replace")
            self.fail("子进程未进入慢工具；输出：\n" + out)
        time.sleep(0.2)
        proc.kill()
        proc.communicate(timeout=15)
        return snap

    async def _seed_snapshot(self, sid, nodes, *, done_ids=(),
                             tool_calls=None, inflight=None,
                             legacy_running=None):
        snapdir = tempfile.mkdtemp(prefix="seed-", dir=BASE_TMP)
        self.addCleanup(shutil.rmtree, snapdir, True)
        rt = SR.SuperagentRuntime(
            snapshot_dir=snapdir,
            catalog=RecordingCatalog(),
            policy=SR.ApprovalPolicy(decider=allow_decider),
            approval_timeout=1.0, policy_timeout=1.0,
            progress_interval=0.0, tool_timeout=5.0)
        async with rt:
            session = rt.ensure_session(sid)
            rt._register_nodes(session, nodes)
            for nid in done_ids:
                session.mark_dag_node(nid, "success", output="done", attempts=1)
            session.context["tool_calls"] = dict(tool_calls or {})
            if inflight is not None:
                session.cursor["inflight_tools"] = dict(inflight)
            if legacy_running is not None:
                session.cursor["running"] = list(legacy_running)
            else:
                session.cursor["running"] = sorted(dict(inflight or {}))
            path = await rt.manager.save(sid)
        return snapdir, path

    async def _restored_runtime(self, snapdir, catalog, *, readonly=None):
        rt = SR.SuperagentRuntime(
            snapshot_dir=snapdir,
            catalog=catalog,
            policy=SR.ApprovalPolicy(decider=allow_decider),
            approval_timeout=1.0, policy_timeout=1.0,
            progress_interval=0.0, tool_timeout=5.0,
            readonly_tools=readonly)
        await rt.start()
        return rt

    @staticmethod
    def _inflight_entry(tid, tool, effect):
        return {"task_id": tid, "tool": tool, "effect": effect,
                "args_digest": "seed", "started_at": 1.0}

    # ── 实测：真 kill ────────────────────────────────────────
    def test_measured_first_node_kill_now_leaves_write_ahead_marker(self):
        snap = self._kill_probe("first")
        path = os.path.join(snap, "CKPT-FIRST.json")
        self.assertTrue(os.path.isfile(path),
                        "改后应在首个工具执行前就落盘前向标记")
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        entry = data["cursor"]["inflight_tools"]["n1"]
        self.assertEqual(entry["tool"], "slow_side")
        self.assertEqual(entry["effect"], IT.EFFECT_SIDE_EFFECT)
        self.assertEqual(data["cursor"]["running"], ["n1"])
        self.assertEqual(data.get("results") or {}, {})

    def test_measured_second_node_kill_records_real_inflight_not_stale_running(self):
        snap = self._kill_probe("second")
        path = os.path.join(snap, "CKPT-SECOND.json")
        self.assertTrue(os.path.isfile(path))
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        cursor = data["cursor"]
        self.assertEqual(sorted(cursor["inflight_tools"]), ["n2"])
        self.assertEqual(cursor["inflight_tools"]["n2"]["tool"], "slow_side")
        # 改前快照把已完成的 n1 误标成 running；改后 running 只反映真正在途的 n2。
        self.assertEqual(cursor["running"], ["n2"])
        calls = (data.get("context") or {}).get("tool_calls") or {}
        self.assertTrue(calls.get("n1", {}).get("ok"))
        self.assertNotIn("n2", calls)
        # 改后在 n2 开始执行时会再落一次盘，此时 n1 的 terminal 已写入 results。
        self.assertEqual((data.get("results") or {}).get("n1", {}).get("state"),
                         "success")

        items = [x for x in CK.compute_unresumable(data)
                 if x["kind"] == "inflight_tool"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["items"], ["n2"])
        self.assertEqual(items[0]["status"], "conditional")
        self.assertEqual(items[0]["resumable_after"],
                         "replay_if_readonly_else_confirm")

    # ── 运行时：三路续跑接线 ─────────────────────────────────
    async def test_runtime_read_only_replays_but_unlisted_tool_blocks(self):
        sid = "RO"
        nodes = [tool_node("n1", "fast"), tool_node("n2", "read_probe",
                                                    deps=("n1",))]
        snapdir, path = await self._seed_snapshot(
            sid, nodes, done_ids=("n1",),
            inflight={"n2": self._inflight_entry(
                "n2", "read_probe", IT.EFFECT_READ_ONLY)})

        # 白名单认可 → 无需确认，重放一次
        cat = RecordingCatalog("replayed")
        rt = await self._restored_runtime(snapdir, cat,
                                          readonly={"read_probe"})
        try:
            await rt.restore_session(path)
            self.assertTrue(await rt.resume_restored(sid, timeout=10))
            self.assertEqual(cat.calls, ["read_probe"])
            self.assertEqual(rt.manager.get(sid).results["n2"]["state"],
                             "success")
        finally:
            await rt.aclose()

        # 反例：白名单不认可 → 按不可自动重放拦截，工具一次都不许跑
        # 用一份全新的种子快照，避免上一轮续跑把标记清掉后产生假绿。
        snapdir2, path2 = await self._seed_snapshot(
            sid, nodes, done_ids=("n1",),
            inflight={"n2": self._inflight_entry(
                "n2", "read_probe", IT.EFFECT_READ_ONLY)})
        cat2 = RecordingCatalog("must-not-run")
        rt2 = await self._restored_runtime(snapdir2, cat2, readonly={"other"})
        try:
            await rt2.restore_session(path2)
            with self.assertRaises(SR.InflightToolBlocked):
                await rt2.resume_restored(sid, timeout=10)
            self.assertEqual(cat2.calls, [])
        finally:
            await rt2.aclose()

    async def test_runtime_side_effect_blocks_until_explicit_confirmation(self):
        sid = "SIDE"
        nodes = [tool_node("n1", "fast"), tool_node("n2", "side_write",
                                                    deps=("n1",))]
        snapdir, path = await self._seed_snapshot(
            sid, nodes, done_ids=("n1",),
            inflight={"n2": self._inflight_entry(
                "n2", "side_write", IT.EFFECT_SIDE_EFFECT)})
        cat = RecordingCatalog("side-effect")
        rt = await self._restored_runtime(snapdir, cat)
        try:
            await rt.restore_session(path)
            with self.assertRaises(SR.InflightToolBlocked) as ctx:
                await rt.resume_restored(sid, timeout=10)
            self.assertIn("side_write", str(ctx.exception))
            self.assertEqual(cat.calls, [], "拦截时绝不能偷偷重跑副作用工具")

            # 显式确认后才允许重放，且只跑一次
            self.assertTrue(await rt.resume_restored(
                sid, timeout=10, confirm_inflight=True))
            self.assertEqual(cat.calls, ["side_write"])
        finally:
            await rt.aclose()

    async def test_runtime_already_done_takes_ledger_result_without_rerun(self):
        sid = "DONE"
        nodes = [tool_node("n1", "fast"), tool_node("n2", "side_write",
                                                    deps=("n1",))]
        snapdir, path = await self._seed_snapshot(
            sid, nodes, done_ids=("n1",),
            tool_calls={"n2": {"tool": "side_write", "ok": True,
                               "result": "cached-by-ledger", "attempts": 1}},
            inflight={"n2": self._inflight_entry(
                "n2", "side_write", IT.EFFECT_SIDE_EFFECT)})
        cat = RecordingCatalog("must-not-run")
        rt = await self._restored_runtime(snapdir, cat)
        try:
            await rt.restore_session(path)
            self.assertTrue(await rt.resume_restored(sid, timeout=10))
            self.assertEqual(cat.calls, [])
            row = rt.manager.get(sid).results["n2"]
            self.assertEqual(row["state"], "success")
            self.assertEqual(row["output"], "cached-by-ledger")
        finally:
            await rt.aclose()

    async def test_runtime_ledger_recovers_completed_node_without_rerun(self):
        sid = "LEDGER"
        nodes = [tool_node("n1", "side_write"),
                 tool_node("n2", "side_write", deps=("n1",))]
        # n1 已完成、results 未落（实测盘上形态），n2 在途且不可判定
        snapdir, path = await self._seed_snapshot(
            sid, nodes,
            tool_calls={"n1": {"tool": "side_write", "ok": True,
                               "result": "one-done", "attempts": 1}},
            inflight={"n2": self._inflight_entry(
                "n2", "side_write", IT.EFFECT_SIDE_EFFECT)})
        cat = RecordingCatalog("two")
        rt = await self._restored_runtime(snapdir, cat)
        try:
            await rt.restore_session(path)
            with self.assertRaises(SR.InflightToolBlocked):
                await rt.resume_restored(sid, timeout=10)
            self.assertEqual(cat.calls, [])

            self.assertTrue(await rt.resume_restored(
                sid, timeout=10, confirm_inflight=True))
            # n1 只从台账补回，绝不重跑；n2 经确认后只跑一次
            self.assertEqual(cat.calls, ["side_write"])
            session = rt.manager.get(sid)
            self.assertEqual(session.results["n1"]["state"], "success")
            self.assertEqual(session.results["n1"]["output"], "one-done")
            self.assertEqual(session.results["n2"]["state"], "success")
        finally:
            await rt.aclose()

    async def test_runtime_legacy_running_snapshot_is_blocked(self):
        sid = "LEGACY"
        nodes = [tool_node("n1", "fast")]
        snapdir, path = await self._seed_snapshot(
            sid, nodes, legacy_running=["n1"])   # 旧格式，无 inflight_tools 键
        cat = RecordingCatalog("must-not-run")
        rt = await self._restored_runtime(snapdir, cat)
        try:
            await rt.restore_session(path)
            with self.assertRaises(SR.InflightToolBlocked):
                await rt.resume_restored(sid, timeout=10)
            self.assertEqual(cat.calls, [])
        finally:
            await rt.aclose()


if __name__ == "__main__":
    unittest.main()

"""模块 B：SessionManager 工程级回归测试。

运行（在 ``xlly-harness`` 下）::

    python -m compileall -q xlly_harness
    python -m unittest tests.test_session_manager -v

所有落盘都指向临时目录：``XLLY_DATA`` 在 import 前就设成临时根，
``SessionManager(snapshot_dir=...)`` 再显式收窄到用例自己的目录。
"""
import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

# 必须在 import xlly_harness 之前设置，避免任何默认路径写进真实 data/。
_TEST_DATA = tempfile.mkdtemp(prefix="xlly-sm-root-")
os.environ["XLLY_DATA"] = _TEST_DATA

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from xlly_harness.core.event_bus import EventBus
from xlly_harness.core.events import Event
from xlly_harness.core.session_manager import (
    SessionManager,
    EpochFencedError,
    SessionBusyError,
    SessionExistsError,
    SessionState,
    SnapshotWriteError,
    SCHEDULER_STATES,
    load_snapshot,
    read_disk_fence,
)
from xlly_harness.core.task_graph import TaskGraph
from xlly_harness.core.types import NodeSpec, TaskState


async def _wait_until(pred, timeout=3.0, interval=0.005):
    """轮询直到条件成立；测试里只用来等真实异步状态，不做 sleep 猜测。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        await asyncio.sleep(interval)
    return bool(pred())


def _drain(queue):
    items = []
    while True:
        try:
            items.append(queue.get_nowait())
        except asyncio.QueueEmpty:
            return items


class SessionManagerTestBase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="xlly-sm-case-")
        self.logs = []
        self.bus = EventBus()
        self.bus.start()
        self.mgr = SessionManager(
            bus=self.bus,
            snapshot_dir=self.tmpdir,
            approval_timeout=5.0,
            progress_interval=0.05,
            log=self.logs.append,
        )
        await self.mgr.__aenter__()

    async def asyncTearDown(self):
        await self.mgr.__aexit__(None, None, None)
        await self.bus.aclose()
        shutil.rmtree(self.tmpdir, ignore_errors=True)


class IsolationTest(SessionManagerTestBase):
    async def test_30plus_sessions_are_fully_isolated(self):
        """32 个并发 Session：上下文 / 工具队列 / 事件流互不串台。"""
        count = 32
        observed = {}

        def make_runner(index, sid):
            async def runner(session):
                session.context["owner"] = session.session_id
                session.context["hits"] = session.context.get("hits", 0) + 1
                await session.tool_queue.put("tool:%s" % session.session_id)
                await asyncio.sleep(0.002 * (index % 7))
                got = await session.tool_queue.get()
                observed[sid] = {
                    "tool": got,
                    "context_id": id(session.context),
                    "queue_id": id(session.tool_queue),
                    "events_id": id(session.event_queue),
                    "index": index,
                }
                session.add_tokens(10 + index)
                session.add_step()
                session.define_node("n1", "demo")
                session.mark_dag_node("n1", TaskState.SUCCESS, output="ok")
                await session.emit(Event(
                    kind="progress",
                    session_id=session.session_id,
                    payload={"index": index},
                ))
                return {"ok": True, "index": index}
            return runner

        for index in range(count):
            sid = "s%02d" % index
            self.mgr.create_session(sid, context={"seed": index})
            self.mgr.spawn(sid, make_runner(index, sid))

        for index in range(count):
            sid = "s%02d" % index
            self.assertTrue(await self.mgr.join(sid, 5), sid)

        for index in range(count):
            sid = "s%02d" % index
            session = self.mgr.get(sid)
            self.assertEqual(session.state, SessionState.DONE,
                             session.last_error)
            self.assertEqual(session.context["owner"], sid)
            self.assertEqual(session.context["hits"], 1)
            self.assertEqual(session.context["seed"], index)
            self.assertEqual(observed[sid]["tool"], "tool:%s" % sid)
            self.assertEqual(session.tokens, 10 + index)
            self.assertEqual(session.cursor["done"], ["n1"])
            events = _drain(session.event_queue)
            self.assertTrue(events)
            self.assertTrue(all(getattr(ev, "session_id", "") == sid
                                for ev in events))
            self.assertEqual(session.result.get("index"), index)

        # 物理隔离：没有任何两个 Session 共用上下文 / 队列对象。
        self.assertEqual(len({v["context_id"] for v in observed.values()}), count)
        self.assertEqual(len({v["queue_id"] for v in observed.values()}), count)
        self.assertEqual(len({v["events_id"] for v in observed.values()}), count)

        stats = self.mgr.stats()
        self.assertEqual(stats["count"], count)
        self.assertEqual(stats["tokens"], sum(10 + i for i in range(count)))
        self.assertEqual(stats["running"], 0)

    async def test_duplicate_spawn_is_rejected(self):
        gate = asyncio.Event()

        async def runner(session):
            await gate.wait()
            return {"ok": True}

        self.mgr.create_session("busy")
        self.mgr.spawn("busy", runner)
        with self.assertRaises(SessionBusyError):
            self.mgr.spawn("busy", runner)
        gate.set()
        self.assertTrue(await self.mgr.join("busy", 3))

    async def test_duplicate_session_id_is_rejected(self):
        self.mgr.create_session("dup")
        with self.assertRaises(SessionExistsError):
            self.mgr.create_session("dup")


class HitlApprovalTest(SessionManagerTestBase):
    async def test_approval_suspends_only_target_session(self):
        """A 挂起审批时，B 必须真实跑完；批准经 EventBus 真实链路回传。"""
        received = []
        seen = asyncio.Event()

        async def on_approval(ev):
            received.append(ev)
            seen.set()

        token = self.bus.subscribe("approval_request", on_approval)
        self.addCleanup(self.bus.unsubscribe, token)

        progress = []

        async def waiting_runner(session):
            approved = await session.request_approval(
                "shell.exec", {"cmd": "rm -rf /tmp/x"}, timeout=5.0)
            return {"ok": True, "approved": approved}

        async def fast_runner(session):
            for i in range(20):
                progress.append(i)
                await asyncio.sleep(0.005)
            return {"ok": True}

        self.mgr.create_session("hitl")
        self.mgr.create_session("fast")
        self.mgr.spawn("hitl", waiting_runner)

        self.assertTrue(await _wait_until(
            lambda: self.mgr.get("hitl").state is SessionState.WAITING_APPROVAL))
        self.mgr.spawn("fast", fast_runner)

        self.assertTrue(await self.mgr.join("fast", 3))
        self.assertEqual(self.mgr.get("fast").state, SessionState.DONE)
        self.assertEqual(len(progress), 20)

        # 关键证据：B 已完成后，A 仍停在审批门，且没有阻塞事件循环。
        self.assertEqual(self.mgr.get("hitl").state,
                         SessionState.WAITING_APPROVAL)
        self.assertFalse(self.mgr.get("hitl").task.done())
        self.assertEqual(self.mgr.stats()["waiting_approval"], 1)
        self.assertEqual(len(self.mgr.waiting_approvals()), 1)

        self.assertTrue(await asyncio.wait_for(seen.wait(), 2))
        ev = received[0]
        self.assertEqual(ev.session_id, "hitl")
        self.assertEqual(ev.payload["tool"], "shell.exec")
        self.assertTrue(ev.payload["approval_id"])

        self.assertTrue(self.mgr.resolve_approval(
            "hitl", True, ev.payload["approval_id"]))
        self.assertTrue(await self.mgr.join("hitl", 3))
        self.assertEqual(self.mgr.get("hitl").state, SessionState.DONE)
        self.assertTrue(self.mgr.get("hitl").result["approved"])

    async def test_approval_timeout_defaults_to_deny_with_progress_logs(self):
        case_dir = tempfile.mkdtemp(prefix="xlly-sm-timeout-")
        self.addCleanup(shutil.rmtree, case_dir, True)
        logs = []
        manager = SessionManager(
            snapshot_dir=case_dir,
            approval_timeout=0.2,
            progress_interval=0.03,
            log=logs.append,
        )
        await manager.__aenter__()
        try:
            outcome = {}

            async def runner(session):
                started = time.monotonic()
                ok = await session.request_approval("danger.write", {},
                                                    timeout=0.2)
                outcome["approved"] = ok
                outcome["elapsed"] = time.monotonic() - started
                return {"ok": True}

            manager.create_session("timeout")
            manager.spawn("timeout", runner)
            self.assertTrue(await manager.join("timeout", 5))
            session = manager.get("timeout")
            self.assertEqual(session.state, SessionState.DONE)
            self.assertFalse(outcome["approved"])
            self.assertGreaterEqual(outcome["elapsed"], 0.18)
            self.assertTrue(session.result.get("ok"))
            self.assertTrue(any("审批等待中" in line for line in logs),
                            "长阻塞等待必须打周期性进度日志")
        finally:
            await manager.__aexit__(None, None, None)


class SnapshotTest(SessionManagerTestBase):
    async def test_context_is_deep_copied_from_caller(self):
        """调用方与 Session 不得共享嵌套可变对象（顶层浅拷贝不够）。"""
        source = {"nested": {"items": [1, 2]}, "label": "caller"}
        session = self.mgr.create_session("ctx-iso", context=source)

        source["nested"]["items"].append(3)
        source["label"] = "mutated"
        self.assertEqual(session.context,
                         {"nested": {"items": [1, 2]}, "label": "caller"})

        session.context["nested"]["items"].append(9)
        self.assertEqual(source["nested"]["items"], [1, 2, 3])

    async def test_snapshot_roundtrip_and_cross_device_cursor(self):
        session = self.mgr.create_session(
            "snap", context={"topic": "demo", "nested": {"k": [1, 2]}})
        session.define_node("a", "第一步")
        session.define_node("b", "第二步", deps=["a"])
        session.mark_dag_node("a", TaskState.SUCCESS, output="A")
        session.bind_device("laptop-01")
        session.take_over("tablet-02")
        session.add_tokens(42)
        session.context["summary"] = "已完成 a"

        path = await self.mgr.save("snap")
        self.assertTrue(os.path.exists(path))

        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        for key in ("schema_version", "session_id", "state", "created_at",
                    "updated_at", "device_id", "epoch", "dag", "results",
                    "context", "cursor"):
            self.assertIn(key, raw)
        self.assertEqual(raw["session_id"], "snap")
        self.assertEqual(raw["device_id"], "tablet-02")
        self.assertEqual(raw["epoch"], 2)
        self.assertEqual(raw["cursor"]["dag_node"], "a")

        loaded = load_snapshot(path)
        self.assertEqual(loaded.to_dict(),
                         self.mgr.get("snap").snapshot().to_dict())

        # 新管理器 = 模拟新进程/新设备；只靠文件恢复。
        other_dir = tempfile.mkdtemp(prefix="xlly-sm-restore-")
        self.addCleanup(shutil.rmtree, other_dir, True)
        other = SessionManager(snapshot_dir=other_dir)
        await other.__aenter__()
        try:
            restored = await other.restore(path)
            self.assertEqual(restored.session_id, "snap")
            self.assertEqual(restored.context, session.context)
            self.assertEqual(restored.dag, session.dag)
            self.assertEqual(restored.results, session.results)
            self.assertEqual(restored.cursor["dag_node"], "a")
            self.assertEqual(restored.cursor["done"], ["a"])
            self.assertEqual(restored.cursor["seq"], session.cursor["seq"])
            self.assertEqual(restored.device_id, "tablet-02")
            # 恢复即增代：快照 epoch=2 -> 恢复后必须为 3。
            self.assertEqual(restored.epoch, 3)
            self.assertEqual(restored.event_seq, session.event_seq)
            # 已成功节点可直接注入 TaskGraph 续跑。
            self.assertEqual(restored.results["a"]["state"], "success")
        finally:
            await other.__aexit__(None, None, None)

    async def test_snapshot_restores_in_new_process(self):
        session = self.mgr.create_session(
            "xproc", context={"device": "usb-stick", "step": 7})
        session.mark_dag_node("node-x", TaskState.SUCCESS, output="done")
        path = await self.mgr.save("xproc")

        code = (
            "import json, sys;"
            "from xlly_harness.core.session_manager import load_snapshot;"
            "s = load_snapshot(sys.argv[1]);"
            "print(json.dumps({'session_id': s.session_id,"
            "'state': s.state.value, 'context': s.context,"
            "'cursor': s.cursor, 'results': s.results}))"
        )
        env = dict(os.environ)
        env["PYTHONPATH"] = _ROOT + os.pathsep + env.get("PYTHONPATH", "")
        proc = subprocess.run(
            [sys.executable, "-c", code, path],
            cwd=_ROOT, env=env, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(payload["session_id"], "xproc")
        self.assertEqual(payload["state"], "idle")
        self.assertEqual(payload["context"]["device"], "usb-stick")
        self.assertEqual(payload["context"]["step"], 7)
        self.assertEqual(payload["results"]["node-x"]["state"], "success")
        self.assertEqual(payload["cursor"]["dag_node"], "node-x")

    async def test_corrupt_snapshot_is_quarantined_then_defaulted(self):
        path = os.path.join(self.tmpdir, "broken.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write("{this is not json")

        snap = load_snapshot(path)
        self.assertEqual(snap.session_id, "broken")
        self.assertEqual(snap.state, SessionState.IDLE)
        self.assertTrue(snap.extra.get("corrupt"))
        self.assertFalse(os.path.exists(path))
        names = os.listdir(self.tmpdir)
        self.assertTrue(any(n.startswith("broken.json.corrupt-") for n in names),
                        names)

    async def test_restore_of_corrupt_file_delivers_default_session(self):
        path = os.path.join(self.tmpdir, "broken2.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps({"session_id": "broken2",
                                "state": "not-a-state"}))

        restored = await self.mgr.restore(path)
        self.assertEqual(restored.session_id, "broken2")
        self.assertEqual(restored.state, SessionState.IDLE)
        self.assertTrue(restored.cursor.get("corrupt"))
        self.assertFalse(os.path.exists(path))
        self.assertTrue(any(n.startswith("broken2.json.corrupt-")
                            for n in os.listdir(self.tmpdir)))

    async def test_write_failure_is_explicit(self):
        self.mgr.create_session("wf")
        blocker = os.path.join(self.tmpdir, "blocker")
        with open(blocker, "w", encoding="utf-8") as f:
            f.write("x")
        with self.assertRaises(SnapshotWriteError):
            await self.mgr.save("wf",
                                os.path.join(blocker, "nested", "wf.json"))


class LifecycleTest(SessionManagerTestBase):
    async def test_graceful_shutdown_cancels_without_bare_cancelled_error(self):
        forever = asyncio.Event()

        async def runner(session):
            await forever.wait()
            return {"ok": True}

        for i in range(12):
            sid = "stop-%02d" % i
            self.mgr.create_session(sid)
            self.mgr.spawn(sid, runner)
        await asyncio.sleep(0.05)

        result = await self.mgr.aclose()
        self.assertEqual(result["sessions"], 12)
        self.assertEqual(result["saved"], 12)
        self.assertEqual(result["failed"], 0)
        for session in self.mgr.list_sessions():
            self.assertEqual(session.state, SessionState.PAUSED,
                             session.last_error)
            self.assertTrue(session.task.done())
            self.assertTrue(os.path.exists(
                self.mgr.snapshot_path(session.session_id)))

    async def test_dynamic_add_and_remove(self):
        gate = asyncio.Event()

        async def slow(session):
            await gate.wait()
            return {"ok": True}

        async def quick(session):
            return {"ok": True}

        self.mgr.create_session("keep-1")
        self.mgr.create_session("keep-2")
        self.mgr.create_session("drop")
        self.mgr.spawn("keep-1", quick)
        self.mgr.spawn("keep-2", quick)
        self.mgr.spawn("drop", slow)
        await asyncio.sleep(0)

        self.assertTrue(await self.mgr.remove("drop"))
        self.assertIsNone(self.mgr.find("drop"))
        self.assertTrue(os.path.exists(
            os.path.join(self.tmpdir, "drop.json")))

        self.assertTrue(await self.mgr.join("keep-1", 3))
        self.assertTrue(await self.mgr.join("keep-2", 3))
        self.assertEqual(self.mgr.get("keep-1").state, SessionState.DONE)
        self.assertEqual(self.mgr.get("keep-2").state, SessionState.DONE)
        gate.set()

    async def test_stats_shape_for_tui_dashboard(self):
        async def runner(session):
            session.add_tokens(128)
            session.add_step()
            session.bind_device("desk-01")
            return {"ok": True}

        self.mgr.create_session("stats")
        self.mgr.spawn("stats", runner)
        self.assertTrue(await self.mgr.join("stats", 3))
        stats = self.mgr.stats()
        self.assertEqual(stats["count"], 1)
        row = stats["sessions"][0]
        for key in ("session_id", "state", "tokens", "run_seconds",
                    "started_at", "finished_at", "queue_depth",
                    "waiting_approval", "cursor_seq", "device_id", "epoch"):
            self.assertIn(key, row)
        self.assertEqual(row["tokens"], 128)
        self.assertEqual(row["state"], "done")
        self.assertEqual(row["device_id"], "desk-01")
        self.assertGreaterEqual(row["run_seconds"], 0.0)


class RealTaskGraphTest(unittest.IsolatedAsyncioTestCase):
    async def test_task_graph_execution_and_resume_from_snapshot(self):
        """真实 ``TaskGraph``：跑通 DAG，再 spawn 时复用 SUCCESS 结果不重跑。"""
        case_dir = tempfile.mkdtemp(prefix="xlly-sm-graph-")
        self.addCleanup(shutil.rmtree, case_dir, True)
        calls = []

        def executor(node, ctx):
            calls.append(node.id)
            time.sleep(0.005)
            return "out:%s" % node.id

        graph = TaskGraph([
            NodeSpec(id="a", prompt="first"),
            NodeSpec(id="b", prompt="second", deps=("a",)),
            NodeSpec(id="c", prompt="third", deps=("b",)),
        ])
        manager = SessionManager(
            graph_factory=lambda session: graph,
            executor=executor,
            snapshot_dir=case_dir,
        )
        await manager.__aenter__()
        try:
            session = manager.create_session("dag")
            manager.spawn("dag")
            self.assertTrue(await manager.join("dag", 10))
            self.assertEqual(session.state, SessionState.DONE,
                             session.last_error)
            self.assertEqual(sorted(calls), ["a", "b", "c"])
            for nid in ("a", "b", "c"):
                self.assertEqual(session.results[nid]["state"], "success")
            self.assertEqual(sorted(session.cursor["done"]), ["a", "b", "c"])
            self.assertEqual(session.result["succeeded"], 3)

            before = list(calls)
            manager.spawn("dag")
            self.assertTrue(await manager.join("dag", 10))
            self.assertEqual(session.state, SessionState.DONE,
                             session.last_error)
            self.assertEqual(calls, before, "resume_from 不应重跑已成功节点")
        finally:
            await manager.__aexit__(None, None, None)


class EpochFencingTest(SessionManagerTestBase):
    async def test_bind_device_cannot_rewind_epoch(self):
        """``bind_device(epoch=低值)`` 必须报错，不能像旧实现那样被 clamp 回 1。"""
        session = self.mgr.create_session("fence-bind", device_id="dev-a")
        session.take_over("dev-b")
        self.assertEqual(session.epoch, 2)

        with self.assertRaises(EpochFencedError) as ctx:
            session.bind_device("dev-c", epoch=1)
        self.assertEqual(ctx.exception.own_epoch, 1)
        self.assertEqual(ctx.exception.disk_epoch, 2)
        self.assertEqual(session.epoch, 2)
        self.assertEqual(session.device_id, "dev-b")

    async def test_stale_epoch_write_back_is_rejected(self):
        """A（epoch 1）写盘 -> B 交棒到 epoch 2 写盘 -> A 回写必须被拒绝。"""
        session = self.mgr.create_session("fence", device_id="dev-a")
        path = await self.mgr.save("fence")
        self.assertEqual(read_disk_fence(path), (1, "dev-a"))
        self.assertEqual(session.epoch, 1)

        rival = SessionManager(snapshot_dir=self.tmpdir)
        await rival.__aenter__()
        try:
            other = await rival.restore(path)
            other.take_over("dev-b")
            await rival.save("fence")
        finally:
            await rival.__aexit__(None, None, None)
        self.assertEqual(read_disk_fence(path), (3, "dev-b"))

        with self.assertRaises(EpochFencedError) as ctx:
            await self.mgr.save("fence")
        self.assertEqual(ctx.exception.own_epoch, 1)
        self.assertEqual(ctx.exception.disk_epoch, 3)
        # 盘上内容保持 B 的版本，没有被旧设备覆盖。
        self.assertEqual(read_disk_fence(path), (3, "dev-b"))

    async def test_same_epoch_on_two_named_devices_is_rejected(self):
        """同 epoch 但盘上/本次是不同的已命名设备，属于 fencing 冲突。"""
        self.mgr.create_session("fence-conflict", device_id="dev-a")
        path = await self.mgr.save("fence-conflict")

        rival = SessionManager(snapshot_dir=self.tmpdir)
        await rival.__aenter__()
        try:
            # 直接构造同代异设备会话；restore 现在会增代，不能再用它构造该场景。
            rival.create_session("fence-conflict", device_id="dev-c", epoch=1)
            with self.assertRaises(EpochFencedError):
                await rival.save("fence-conflict")
        finally:
            await rival.__aexit__(None, None, None)

    async def test_same_device_repeated_saves_still_work(self):
        """节点边界重复落盘（同设备同 epoch）不能被 fencing 误伤。"""
        self.mgr.create_session("fence-repeat", device_id="dev-a")
        first = await self.mgr.save("fence-repeat")
        second = await self.mgr.save("fence-repeat")
        self.assertEqual(first, second)
        self.assertEqual(read_disk_fence(first), (1, "dev-a"))

    async def test_restore_always_advances_epoch(self):
        """恢复不是幂等：重复恢复必须连续增代，且取现有与快照的较大者。"""
        self.mgr.create_session("fence-restore", device_id="dev-a")
        path = await self.mgr.save("fence-restore")
        self.assertEqual(read_disk_fence(path), (1, "dev-a"))

        other_dir = tempfile.mkdtemp(prefix="xlly-sm-restore-epoch-")
        self.addCleanup(shutil.rmtree, other_dir, True)
        rival = SessionManager(snapshot_dir=other_dir)
        await rival.__aenter__()
        try:
            first = await rival.restore(path)
            self.assertEqual(first.epoch, 2)
            second = await rival.restore(path, replace=True)
            self.assertEqual(second.epoch, 3)
        finally:
            await rival.__aexit__(None, None, None)


class EventDropObservabilityTest(SessionManagerTestBase):
    async def test_queue_overflow_is_counted_logged_and_exposed(self):
        """容量满时丢最旧事件，但必须计数 + 留日志 + 进 stats()。"""
        session = self.mgr.create_session("evt")
        session.event_queue = asyncio.Queue(maxsize=4)

        with self.assertLogs("xlly.session_manager", level="WARNING") as captured:
            for i in range(10):
                await session.emit(Event(
                    kind="progress", session_id="evt", payload={"i": i}))

        row = session.stats()
        self.assertEqual(row["event_backlog"], 4)
        self.assertEqual(row["event_capacity"], 4)
        self.assertEqual(row["event_dropped"], 6)
        self.assertEqual(self.mgr.stats()["event_dropped"], 6)
        self.assertTrue(any("事件队列已满" in line for line in captured.output),
                        captured.output)
        # 队列里保留的是最新的 4 个事件，旧事件被顶掉而不是新事件被拒。
        kept = _drain(session.event_queue)
        self.assertEqual([ev.payload["i"] for ev in kept], [6, 7, 8, 9])


class ReclaimTest(SessionManagerTestBase):
    async def test_reclaim_finished_keeps_snapshot_and_allows_restore(self):
        async def quick(session):
            return {"ok": True}

        self.mgr.create_session("done-1")
        self.mgr.spawn("done-1", quick)
        self.assertTrue(await self.mgr.join("done-1", 3))
        self.assertEqual(self.mgr.get("done-1").state, SessionState.DONE)

        result = await self.mgr.reclaim_finished()
        self.assertIn("done-1", result["reclaimed"])
        self.assertEqual(result["saved"], 1)
        self.assertEqual(result["failed"], {})
        self.assertIsNone(self.mgr.find("done-1"))

        path = os.path.join(self.tmpdir, "done-1.json")
        self.assertTrue(os.path.exists(path))
        restored = await self.mgr.restore(path)
        self.assertEqual(restored.session_id, "done-1")
        self.assertEqual(restored.state, SessionState.DONE)

    async def test_reclaim_skips_running_and_pending_approval(self):
        gate = asyncio.Event()

        async def slow(session):
            await gate.wait()
            return {"ok": True}

        self.mgr.create_session("running-1")
        self.mgr.spawn("running-1", slow)
        await asyncio.sleep(0)

        result = await self.mgr.reclaim_finished()
        self.assertNotIn("running-1", result["reclaimed"])
        self.assertIsNotNone(self.mgr.find("running-1"))

        gate.set()
        self.assertTrue(await self.mgr.join("running-1", 3))


class SnapshotPruneTest(SessionManagerTestBase):
    def _write_snapshot(self, sid, age_days, now):
        path = os.path.join(self.tmpdir, "%s.json" % sid)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"session_id": sid, "epoch": 1}, f)
        stamp = now - age_days * 86400.0
        os.utime(path, (stamp, stamp))
        return path

    async def test_prune_requires_explicit_criteria(self):
        with self.assertRaises(ValueError):
            self.mgr.prune_snapshots()

    async def test_prune_by_count_keeps_live_and_newest(self):
        now = time.time()
        self._write_snapshot("old-3", 10, now)
        self._write_snapshot("old-2", 9, now)
        self._write_snapshot("old-1", 8, now)
        self._write_snapshot("new-1", 7, now)

        self.mgr.create_session("live-1")
        live_path = await self.mgr.save("live-1")

        result = self.mgr.prune_snapshots(keep_last=2)
        deleted = {os.path.basename(p) for p in result["deleted"]}
        self.assertEqual(deleted, {"old-2.json", "old-3.json"})
        self.assertIn(live_path, result["skipped_live"])
        self.assertTrue(os.path.exists(live_path))
        for name in ("new-1.json", "old-1.json"):
            self.assertTrue(os.path.exists(os.path.join(self.tmpdir, name)))

    async def test_prune_by_age_supports_dry_run(self):
        now = time.time()
        stale = self._write_snapshot("stale", 10, now)
        fresh = self._write_snapshot("fresh", 1, now)

        preview = self.mgr.prune_snapshots(older_than_days=5, dry_run=True)
        self.assertIn(stale, preview["deleted"])
        self.assertTrue(os.path.exists(stale))

        result = self.mgr.prune_snapshots(older_than_days=5)
        self.assertIn(stale, result["deleted"])
        self.assertFalse(os.path.exists(stale))
        self.assertIn(fresh, result["kept"])
        self.assertTrue(os.path.exists(fresh))


class SpawnStateEventFidelityTest(SessionManagerTestBase):
    """判据 3：``session_state`` 事件的 ``prev_state`` 必须是真实前一态。

    回归（本轮）：``spawn`` 为了「先校验再改统计字段」提前置了 ``RUNNING``，
    而 ``_run_once`` 又拿 ``_apply_state`` 的返回值当 ``prev_state``——此时
    ``_set_state_sync`` 返回的「前一态」已经是 ``running``，事件退化成
    ``running -> running``，监控侧看不到任何迁移。改前本用例取到 ``running``，
    改后取到 ``idle`` / ``done``。
    """

    async def test_prev_state_is_the_state_before_spawn(self):
        async def runner(session):
            return {"ok": True}

        session = self.mgr.create_session("evt-prev")
        self.assertEqual(session.state, SessionState.IDLE)

        await self.mgr.spawn("evt-prev", runner)
        self.assertTrue(await self.mgr.join("evt-prev", 3))
        first = [e for e in _drain(session.event_queue)
                 if e.kind == "session_state"][0]
        self.assertEqual(first.payload["state"], "running")
        self.assertEqual(first.payload["prev_state"], "idle",
                         "首次 spawn 的真实前一态是 idle，不是 running")

        # 第二次 spawn（DONE -> RUNNING）：同样要报出真实前一态。
        await self.mgr.spawn("evt-prev", runner)
        self.assertTrue(await self.mgr.join("evt-prev", 3))
        again = [e for e in _drain(session.event_queue)
                 if e.kind == "session_state"][0]
        self.assertEqual(again.payload["prev_state"], "done")


class OutcomeContractTest(SessionManagerTestBase):
    """判据 3：``None`` 只代表「没报告结果」，不得被收敛成 done。

    改前 ``_normalize_outcome`` 把 ``None`` 归一成 ``(True, {"ok": True}, "")``：
    回调什么都没说，会话却报 ``done``，调用方据此认为任务成功。改后落 ``failed``，
    ``last_error`` 带 ``outcome_missing`` 机器码（不谎报完成，也不编造原因）。
    """

    async def test_none_outcome_is_not_success(self):
        async def runner(session):
            return None

        session = self.mgr.create_session("no-report")
        task = self.mgr.spawn("no-report", runner)
        self.assertTrue(await self.mgr.join("no-report", 3))
        self.assertTrue(task.done())
        self.assertEqual(session.state, SessionState.FAILED,
                         "None 不是成功信号，不能被写成 done")
        self.assertIn("outcome_missing", session.last_error)
        self.assertEqual(self.mgr.state_of("no-report"), "failed")
        # 诊断信息必须落到上层可见面：监控快照的 error 与终态事件的 reason。
        snap = self.mgr.global_snapshot()["sessions"]["no-report"]
        self.assertIn("outcome_missing", str(snap.get("error") or ""),
                      "机器码要出现在 global_snapshot 里，不能被通用文案覆盖")
        final = [e for e in _drain(session.event_queue)
                 if e.kind == "session_state"][-1]
        self.assertEqual(final.payload["reason"], session.last_error)

    async def test_dict_without_ok_is_not_success(self):
        """dict 缺 ``ok`` 键 = 没报告结果，不能落到默认 True。"""

        async def runner(session):
            return {"result": "x"}

        session = self.mgr.create_session("dict-no-ok")
        self.mgr.spawn("dict-no-ok", runner)
        self.assertTrue(await self.mgr.join("dict-no-ok", 3))
        self.assertEqual(session.state, SessionState.FAILED,
                         "dict 缺 ok 不能被当成成功")
        self.assertIn("outcome_missing: dict without ok", session.last_error)

    async def test_dict_ok_must_be_a_real_bool(self):
        """``"ok": "false"`` 不是 bool；``bool("false") is True`` 是典型坑。"""

        async def runner(session):
            return {"ok": "false"}

        session = self.mgr.create_session("dict-string-ok")
        self.mgr.spawn("dict-string-ok", runner)
        self.assertTrue(await self.mgr.join("dict-string-ok", 3))
        self.assertEqual(session.state, SessionState.FAILED,
                         "ok 只接受真 bool，字符串必须判非法")
        self.assertIn("outcome_invalid: ok='false'", session.last_error)


class SchedulerViewContractTest(SessionManagerTestBase):
    """判据 3：``state_of`` 的承诺必须覆盖它真实会返回的每一种取值。

    ``paused`` 是可达的恢复态（``set_state(PAUSED)`` / 节点边界暂停），却不在
    六态 ``SCHEDULER_STATES`` 里；改前 docstring 声称「只返回六态之一」，
    与实现不符（实现是对的，声明是错的）。现在声明收敛为显式 ``VIEW_STATES``
    并在本用例里钉住，返回值一旦越界立刻判红。
    """

    async def test_view_stays_inside_declared_set(self):
        from xlly_harness.core.session_manager import VIEW_STATES
        self.assertEqual(set(VIEW_STATES), set(SCHEDULER_STATES) | {"paused"})

        self.mgr.create_session("view-pending")
        self.assertEqual(self.mgr.state_of("view-pending"), "pending")

        self.mgr.create_session("view-paused")
        await self.mgr.set_state("view-paused", SessionState.PAUSED)
        paused_view = self.mgr.state_of("view-paused")
        self.assertEqual(paused_view, "paused")
        self.assertIn(paused_view, VIEW_STATES,
                      "state_of 的返回值必须落在声明的视图集合里")


if __name__ == "__main__":
    unittest.main(verbosity=2)

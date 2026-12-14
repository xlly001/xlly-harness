# -*- coding: utf-8 -*-
"""Superagent 运行时（集成层）端到端回归：真实并发 + HITL + 快照 + 关停。

运行：
    python -m unittest tests.test_superagent_runtime -v

覆盖：
  · 工具目录真实解析既有注册表（装饰器懒加载）；
  · 审批策略真实复用 ``safety.permission.decide``，异常时按最严处理；
  · DAG 并发 + 单点失败隔离 + 下游跳过；
  · 12 个 Session 并发，1 个触发 HITL 挂起，其它 Session 持续推进；
  · 审批恢复后该 Session 跑完剩余节点；
  · 暂停 / 恢复（节点边界）；
  · 节点级快照落盘（原子写）与恢复；
  · 事件全部经总线，运行时不写 stdout；CLI writer / TUI 帧可消费；
  · 优雅关停：取消在飞任务、落快照、关闭总线。
"""
import asyncio
import atexit
import io
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout

# 数据根隔离：避免误写真实 data/
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-superagent-")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import session_manager as SM    # noqa: E402
from xlly_harness.core import superagent_runtime as SR  # noqa: E402
from xlly_harness.core.types import NodeSpec, TaskState  # noqa: E402
from _tmpclean import close_quiet, rmtree_report  # noqa: E402

atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根


# ── 测试替身（可注入依赖，不是缺模块 mock）──────────────────────
class FakeCatalog:
    """内存工具目录：给并发/审批用例提供确定性耗时与调用计数。"""

    loaded = True
    load_error = ""

    def __init__(self):
        self.calls = []
        self.lock = None

    def ensure_loaded(self):
        return self

    def count(self):
        return 3

    def names(self):
        return ["fast", "slow", "danger"]

    def has(self, name):
        return name in ("fast", "slow", "danger")

    def resolve(self, name):
        return lambda **kw: self.execute(name, kw)

    def execute(self, name, args=None):
        args = dict(args or {})
        self.calls.append((name, args))
        if name == "fast":
            return "fast-ok"
        if name == "slow":
            time.sleep(float(args.get("seconds", 0.05)))
            return "slow-ok"
        if name == "danger":
            return "danger-ok"
        if name == "boom":
            raise RuntimeError("模拟工具崩溃")
        raise SR.ToolCatalogError("未知工具：%s" % name)


def safe_decider(tool, args):
    """只让 danger 走确认；其余放行（模拟既有规则裁决结果）。"""
    if tool == "danger":
        return {"action": "confirm", "risk": "dangerous",
                "reason": "测试：高危写操作", "dev": True}
    return {"action": "allow", "risk": "safe", "reason": "测试放行"}


def tool_node(node_id, tool, deps=(), **args):
    return NodeSpec(id=node_id, prompt="", deps=tuple(deps),
                    meta={"kind": "tool", "tool": tool, "args": dict(args)})


def graph_of(*nodes):
    return list(nodes)


class RuntimeTestBase(unittest.IsolatedAsyncioTestCase):

    def make_runtime(self, **kwargs):
        snapshot_dir = kwargs.get("snapshot_dir")
        if not snapshot_dir:
            snapshot_dir = tempfile.mkdtemp(prefix="xlly-sr-snap-")
            atexit.register(rmtree_report, snapshot_dir)
            kwargs["snapshot_dir"] = snapshot_dir
        kwargs.setdefault("approval_timeout", 5.0)
        kwargs.setdefault("policy_timeout", 0.5)
        kwargs.setdefault("progress_interval", 0.0)
        return SR.SuperagentRuntime(**kwargs)

    async def wait_for(self, predicate, timeout=5.0, interval=0.01):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            await asyncio.sleep(interval)
        return False


# ── 1. 真实注册表 / 真实审批链路 ────────────────────────────────
class RealIntegrationTestCase(RuntimeTestBase):

    async def test_tool_catalog_loads_real_registry(self):
        catalog = SR.ToolCatalog()
        catalog.ensure_loaded()
        # 注册表是装饰器懒加载的，规模在数百量级（文档口径 500+）。
        self.assertGreaterEqual(catalog.count(), 500)
        self.assertTrue(catalog.loaded)
        first = catalog.names[0]
        self.assertTrue(catalog.has(first))
        with self.assertRaises(SR.ToolCatalogError):
            catalog.resolve("__definitely_not_a_tool__")

    async def test_approval_policy_reuses_safety_chain(self):
        policy = SR.ApprovalPolicy()
        decision = policy.decide("read_file", {"path": "README.md"})
        self.assertEqual(decision["action"], "allow")
        self.assertEqual(decision["source"], "safety.permission")

    async def test_approval_policy_fails_closed(self):
        def boom(tool, args):
            raise RuntimeError("裁决器炸了")

        policy = SR.ApprovalPolicy(decider=boom)
        decision = policy.decide("anything", {})
        self.assertEqual(decision["action"], "confirm")
        self.assertEqual(decision["source"], "fail-closed")

        async_decision = await policy.adecide("anything", {}, timeout=0.2)
        self.assertEqual(async_decision["action"], "confirm")

    async def test_real_tool_execution_inside_dag(self):
        """真实工具经 registry.execute 跑通，不是假数据。"""
        workdir = tempfile.mkdtemp(prefix="xlly-sr-tool-")
        atexit.register(rmtree_report, workdir)
        target = os.path.join(workdir, "hello.txt")
        with open(target, "w", encoding="utf-8") as fh:
            fh.write("superagent")

        rt = self.make_runtime()
        async with rt:
            result = await rt.run_dag(
                "REAL-1",
                [tool_node("read", "read_file", path=target)],
                max_concurrency=1,
            )
        self.assertTrue(result.ok, [r.error for r in result.results])
        self.assertEqual(result.succeeded, 1)
        self.assertIn("superagent", result.results[0].output)

    async def test_submit_isolates_plan_context_from_session(self):
        """SessionPlan.context 允许嵌套 JSON，submit 后不得与调用方共享引用。"""
        rt = self.make_runtime(catalog=FakeCatalog(),
                               policy=SR.ApprovalPolicy(decider=safe_decider))
        plan = SR.SessionPlan(
            "CTX-ISO",
            nodes=[tool_node("a", "fast")],
            context={"nested": {"items": [1]}},
        )
        async with rt:
            rt.submit(plan)
            session = rt.manager.get("CTX-ISO")
            self.assertIsNotNone(session)

            plan.context["nested"]["items"].append(2)
            self.assertEqual(session.context["nested"]["items"], [1])

            session.context["nested"]["items"].append(9)
            self.assertEqual(plan.context["nested"]["items"], [1, 2])

    async def test_dag_failure_isolated_and_downstream_skipped(self):
        rt = self.make_runtime(catalog=FakeCatalog(),
                               policy=SR.ApprovalPolicy(decider=safe_decider))
        async with rt:
            result = await rt.run_dag(
                "DAG-FAIL",
                graph_of(
                    tool_node("a", "slow", seconds=0.05),
                    tool_node("b", "fast"),
                    tool_node("c", "fast", deps=("a", "b")),
                    tool_node("bad", "boom", deps=("a",)),
                    tool_node("after-bad", "fast", deps=("bad",)),
                ),
                max_concurrency=4,
            )
        states = {r.task_id: r.state for r in result.results}
        self.assertEqual(states["a"], TaskState.SUCCESS)
        self.assertEqual(states["c"], TaskState.SUCCESS)
        self.assertEqual(states["bad"], TaskState.FAILED)
        self.assertEqual(states["after-bad"], TaskState.SKIPPED)
        self.assertFalse(result.ok)          # 有失败：整体不成功
        self.assertEqual(result.failed, 1)
        self.assertEqual(result.skipped, 1)
        # 无关分支仍然完成
        self.assertEqual(result.succeeded, 3)


# ── 2. 12 Session 并发 + HITL 挂起/恢复 ─────────────────────────
class ConcurrencyHitlTestCase(RuntimeTestBase):

    def build_plans(self, total=12):
        plans = []
        for index in range(total):
            sid = "S-%02d" % index
            if index == 0:
                nodes = [
                    tool_node("pre", "fast"),
                    tool_node("guard", "danger", deps=("pre",)),
                    tool_node("post", "fast", deps=("guard",)),
                ]
            else:
                nodes = [
                    tool_node("n%d" % i, "slow", seconds=0.05,
                              deps=(() if i == 0 else ("n%d" % (i - 1),)))
                    for i in range(8)
                ]
            plans.append(SR.SessionPlan(
                session_id=sid, nodes=nodes, max_concurrency=2,
                context={"role": "hitl" if index == 0 else "worker"}))
        return plans

    async def test_hitl_suspends_only_one_session_then_resumes(self):
        catalog = FakeCatalog()
        rt = self.make_runtime(
            catalog=catalog,
            policy=SR.ApprovalPolicy(decider=safe_decider),
            approval_timeout=10.0,
        )
        kinds = {"approval_request": 0, "approval_result": 0,
                 "session_state": 0, "token": 0, "tool_call": 0,
                 "task_state": 0}

        with redirect_stdout(io.StringIO()) as captured:
            async with rt:
                def on_event(event):
                    kind = str(getattr(event, "kind", "") or "")
                    if kind in kinds:
                        kinds[kind] += 1
                rt.subscribe("*", on_event)

                plans = self.build_plans(12)
                for plan in plans:
                    rt.submit(plan)

                # 1) HITL 真的挂起了
                hit = await self.wait_for(
                    lambda: len(rt.waiting_approvals()) == 1, timeout=5.0)
                self.assertTrue(hit, "S-00 没有进入待审批状态")
                pending = rt.waiting_approvals()[0]
                self.assertEqual(pending["session_id"], "S-00")
                self.assertEqual(rt.manager.get("S-00").state,
                                 SM.SessionState.WAITING_APPROVAL)

                # 2) 其它 Session 在等待期间持续推进（不是全局阻塞）。
                # 不用固定 0.12s 窗口：慢节点、快照 I/O 或繁忙 CI 都可能让
                # 第一个完成点落在窗口之后。等待“出现增量”本身仍是强断言，
                # 并保留 5s 上限；S-00 必须始终停在审批态。
                worker = rt.manager.get("S-05")
                before = int(worker.steps)
                progressed = await self.wait_for(
                    lambda: int(worker.steps) > before, timeout=5.0)
                self.assertTrue(progressed,
                                "HITL 期间其它 Session 没有推进")
                self.assertGreater(int(worker.steps), before)
                self.assertEqual(rt.manager.get("S-00").state,
                                 SM.SessionState.WAITING_APPROVAL)

                # 3) 人工同意 -> 挂起的协程继续跑完
                self.assertTrue(rt.approve("S-00", True))
                for plan in plans:
                    await rt.manager.join(plan.session_id, timeout=8.0)

                summary = rt.summary()

        self.assertTrue(summary["ok"], summary)
        self.assertEqual(summary["total"], 12)
        self.assertEqual(summary["done"], 12)
        self.assertEqual(summary["waiting_approvals"], 0)
        self.assertGreaterEqual(kinds["approval_request"], 1)
        self.assertGreaterEqual(kinds["approval_result"], 1)
        self.assertGreaterEqual(kinds["session_state"], 1)
        self.assertGreater(kinds["token"], 0)
        self.assertGreater(kinds["tool_call"], 0)
        self.assertGreater(kinds["task_state"], 0)

        # HITL 会话恢复后确实跑了审批之后的节点
        done = {s["session_id"]: s for s in summary["sessions"]}
        self.assertEqual(done["S-00"]["steps"], 3)
        self.assertIn("danger", [c[0] for c in catalog.calls])
        self.assertEqual(captured.getvalue(), "", "运行时应零 stdout 输出")


# ── 3. 暂停 / 恢复 ──────────────────────────────────────────────
class PauseResumeTestCase(RuntimeTestBase):

    async def test_pause_stops_at_node_boundary_and_resume_finishes(self):
        catalog = FakeCatalog()
        rt = self.make_runtime(catalog=catalog,
                               policy=SR.ApprovalPolicy(decider=safe_decider))
        async with rt:
            nodes = [
                tool_node("n%d" % i, "slow", seconds=0.08,
                          deps=(() if i == 0 else ("n%d" % (i - 1),)))
                for i in range(6)
            ]
            rt.submit(SR.SessionPlan("P-1", nodes=nodes, max_concurrency=1))
            await asyncio.sleep(0.12)          # 至少完成 1 个节点
            await rt.pause("P-1")
            self.assertEqual(rt.manager.get("P-1").state,
                             SM.SessionState.PAUSED)

            await asyncio.sleep(0.30)          # 允许在飞节点落地
            calls_a = len(catalog.calls)
            await asyncio.sleep(0.30)
            calls_b = len(catalog.calls)
            self.assertEqual(calls_a, calls_b, "暂停期间不应再开新节点")
            self.assertLess(calls_a, 6)

            await rt.resume("P-1")
            await rt.manager.join("P-1", timeout=6.0)
            self.assertEqual(len(catalog.calls), 6)
            self.assertEqual(rt.manager.get("P-1").state,
                             SM.SessionState.DONE)


# ── 4. 快照 / 恢复 / 优雅关停 ────────────────────────────────────
class SnapshotLifecycleTestCase(RuntimeTestBase):

    async def test_snapshot_written_atomically_and_restorable(self):
        snapdir = tempfile.mkdtemp(prefix="xlly-sr-snapdir-")
        atexit.register(rmtree_report, snapdir)
        rt = self.make_runtime(snapshot_dir=snapdir, catalog=FakeCatalog(),
                               policy=SR.ApprovalPolicy(decider=safe_decider))
        async with rt:
            rt.submit(SR.SessionPlan(
                "SNAP-1",
                nodes=[tool_node("a", "fast"),
                       tool_node("b", "fast", deps=("a",))]))
            await rt.manager.join("SNAP-1", timeout=5.0)
            path = await rt.save("SNAP-1")

            self.assertTrue(os.path.isfile(path))
            self.assertTrue(os.path.abspath(path).startswith(
                os.path.abspath(snapdir)))
            snapshot = rt.snapshot("SNAP-1")
            self.assertEqual(snapshot.session_id, "SNAP-1")
            # SessionManager 拒绝覆盖同名会话：恢复前先卸载（模拟新进程接管）
            await rt.manager.remove("SNAP-1", save=False)
            restored = await rt.restore_session(path)
            self.assertEqual(restored.session_id, "SNAP-1")
            self.assertEqual(restored.state, SM.SessionState.DONE)
            self.assertIn("tool_outputs", restored.context)

    async def test_graceful_shutdown_cancels_and_saves(self):
        snapdir = tempfile.mkdtemp(prefix="xlly-sr-close-")
        atexit.register(rmtree_report, snapdir)
        rt = self.make_runtime(snapshot_dir=snapdir, catalog=FakeCatalog(),
                               policy=SR.ApprovalPolicy(decider=safe_decider))
        await rt.start()
        for index in range(3):
            rt.submit(SR.SessionPlan(
                "C-%d" % index,
                nodes=[tool_node("long", "slow", seconds=0.8)]))
        await asyncio.sleep(0.05)

        result = await rt.aclose()
        self.assertTrue(result.get("closed"))
        self.assertFalse(rt.started)
        self.assertTrue(rt.stats()["closed"])
        states = {s["session_id"]: s["state"]
                  for s in rt.summary()["sessions"]}
        self.assertEqual(set(states), {"C-0", "C-1", "C-2"})
        for state in states.values():
            self.assertIn(state, ("paused", "done", "failed"))
        for index in range(3):
            self.assertTrue(os.path.isfile(
                os.path.join(snapdir, "C-%d.json" % index)))
        # 幂等：重复关停不抛
        again = await rt.aclose()
        self.assertTrue(again.get("closed"))


# ── 5. 唯一入口 run_agent / 模式开关 / 展示接入 ─────────────────
class EntryAndConsumersTestCase(RuntimeTestBase):

    async def test_agent_turn_uses_injected_run_agent_only(self):
        calls = []
        tokens = []

        def fake_run_agent(prompt, history, hook=None):
            calls.append({"prompt": prompt, "history": history})
            if hook:
                hook("content", {"text": "思考中"})
                hook("tool_call", {"tool": "fast", "args": {}})
            history.append({"role": "user", "content": prompt})
            return "fake-reply"

        rt = self.make_runtime(
            catalog=FakeCatalog(),
            policy=SR.ApprovalPolicy(decider=safe_decider),
            agent_entry=fake_run_agent,
        )
        async with rt:
            rt.subscribe("token", lambda e: tokens.append(e))
            output = await rt.agent_turn("A-1", "你好")
            await asyncio.sleep(0.05)          # 等线程池里的 hook 投递完

        self.assertEqual(output, "fake-reply")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["prompt"], "你好")
        self.assertGreaterEqual(len(tokens), 1)
        self.assertEqual(rt.manager.get("A-1").steps, 1)
        self.assertIn("fake_run_agent",
                      rt.stats()["agent_entry"])

    async def test_mode_off_refuses_to_start(self):
        rt = SR.SuperagentRuntime(mode="off",
                                  catalog=FakeCatalog(),
                                  policy=SR.ApprovalPolicy(decider=safe_decider))
        with self.assertRaises(SR.RuntimeDisabledError):
            await rt.start()

    async def test_console_and_tui_consumers_receive_events(self):
        lines = []
        rt = self.make_runtime(catalog=FakeCatalog(),
                               policy=SR.ApprovalPolicy(decider=safe_decider))
        async with rt:
            rt.attach_console(lines.append)
            monitor = rt.attach_tui(fps=4.0)
            self.assertIsNotNone(monitor, rt.tui_error)
            rt.submit(SR.SessionPlan(
                "UI-1",
                nodes=[tool_node("a", "fast"),
                       tool_node("b", "fast", deps=("a",))]))
            await rt.manager.join("UI-1", timeout=5.0)
            frame = rt.tui_frame(120, 40)

        self.assertTrue(lines, "CLI 输出通道没有收到任何行")
        self.assertTrue(all(line.startswith("[") for line in lines))
        self.assertTrue(any("tool_call" in line for line in lines))
        self.assertIsInstance(frame, str)
        self.assertGreater(len(frame), 0)
        self.assertIn("UI-1", frame)

    async def test_session_plan_validation(self):
        with self.assertRaises(SR.SuperagentError):
            SR.SessionPlan(session_id="")
        with self.assertRaises(SR.SuperagentError):
            SR.SessionPlan(session_id="x")
        plan = SR.SessionPlan(session_id="x", prompt="hi")
        self.assertEqual(len(plan.nodes), 1)
        self.assertEqual(plan.nodes[0].meta.get("kind"), "agent")


# ── 6. 历史有界 / 真实 token / 参数校验 ─────────────────────────
class HistoryBoundTestCase(RuntimeTestBase):

    async def test_history_is_bounded_and_trims_are_traced(self):
        seen = []

        def fake_run_agent(prompt, history, hook=None):
            seen.append((prompt, len(history)))
            # 模拟 run_agent 往同一个 list 追加消息
            history.append({"role": "user", "content": prompt})
            history.append({"role": "assistant", "content": "reply-" + prompt})
            return "ok"

        rt = self.make_runtime(
            catalog=FakeCatalog(),
            policy=SR.ApprovalPolicy(decider=safe_decider),
            agent_entry=fake_run_agent,
            max_history_messages=4,
        )
        events = []
        async with rt:
            rt.subscribe("token", lambda e: events.append(e))
            for index in range(5):
                await rt.agent_turn("H-1", "turn-%d" % index)
            await asyncio.sleep(0.02)

        # 每次进 run_agent 时上下文都不超过上限
        self.assertTrue(all(length <= 4 for _, length in seen), seen)
        self.assertLessEqual(len(rt._history["H-1"]), 4)
        contents = [m.get("content") for m in rt._history["H-1"]
                    if isinstance(m, dict)]
        self.assertIn("turn-4", contents, "最近消息必须优先保留")

        entry = {s["session_id"]: s
                 for s in rt.summary()["sessions"]}["H-1"]
        self.assertGreater(entry["history_trimmed"], 0)
        texts = [str((getattr(e, "payload", {}) or {}).get("text") or "")
                 for e in events]
        self.assertTrue(any("[history]" in text and "裁剪" in text
                            for text in texts),
                        "截断必须在事件里留痕")

    async def test_system_message_survives_trimming(self):
        def fake_run_agent(prompt, history, hook=None):
            return "ok"

        rt = self.make_runtime(
            catalog=FakeCatalog(),
            policy=SR.ApprovalPolicy(decider=safe_decider),
            agent_entry=fake_run_agent,
            max_history_messages=4,
        )
        rt._history["H-2"] = (
            [{"role": "system", "content": "SYS"}]
            + [{"role": "user", "content": "old-%d" % i} for i in range(9)])
        async with rt:
            await rt.agent_turn("H-2", "new")

        self.assertEqual(rt._history["H-2"][0]["content"], "SYS")
        self.assertLessEqual(len(rt._history["H-2"]), 4)


class RealTokenAccountingTestCase(RuntimeTestBase):

    async def test_hook_usage_accumulates_real_tokens(self):
        def fake_run_agent(prompt, history, hook=None):
            if hook:
                hook("usage", {"prompt_tokens": 10, "completion_tokens": 5,
                               "total_tokens": 15})
            return "ok"

        rt = self.make_runtime(
            catalog=FakeCatalog(),
            policy=SR.ApprovalPolicy(decider=safe_decider),
            agent_entry=fake_run_agent,
        )
        async with rt:
            await rt.agent_turn("T-1", "a")
            await rt.agent_turn("T-1", "b")

        self.assertEqual(int(rt.manager.get("T-1").tokens), 30)
        entry = {s["session_id"]: s
                 for s in rt.summary()["sessions"]}["T-1"]
        self.assertEqual(entry["tokens"], 30)
        self.assertTrue(entry["tokens_known"])
        self.assertEqual(entry["usage_unknown_turns"], 0)

    async def test_missing_usage_marks_tokens_unknown(self):
        def fake_run_agent(prompt, history, hook=None):
            return "ok"

        rt = self.make_runtime(
            catalog=FakeCatalog(),
            policy=SR.ApprovalPolicy(decider=safe_decider),
            agent_entry=fake_run_agent,
        )
        async with rt:
            await rt.agent_turn("T-2", "x")

        entry = {s["session_id"]: s
                 for s in rt.summary()["sessions"]}["T-2"]
        self.assertEqual(entry["tokens"], -1, "拿不到 usage 必须标为未知")
        self.assertFalse(entry["tokens_known"])
        self.assertEqual(entry["usage_unknown_turns"], 1)
        # Session 自身只累加真实值，绝不按字符估算
        self.assertEqual(int(rt.manager.get("T-2").tokens), 0)

    async def test_mixed_usage_reports_known_lower_bound(self):
        def fake_run_agent(prompt, history, hook=None):
            if "with-usage" in prompt and hook:
                hook("usage", {"total": 7})
            return "ok"

        rt = self.make_runtime(
            catalog=FakeCatalog(),
            policy=SR.ApprovalPolicy(decider=safe_decider),
            agent_entry=fake_run_agent,
        )
        async with rt:
            await rt.agent_turn("T-3", "with-usage")
            await rt.agent_turn("T-3", "without-usage")

        entry = {s["session_id"]: s
                 for s in rt.summary()["sessions"]}["T-3"]
        self.assertEqual(entry["tokens"], 7)
        self.assertFalse(entry["tokens_known"])
        self.assertEqual(entry["usage_unknown_turns"], 1)

    async def test_usage_from_return_value_is_preferred(self):
        class _Result:
            usage = {"prompt": 3, "completion": 4, "total": 7}

            def __str__(self):
                return "obj-reply"

        def fake_run_agent(prompt, history, hook=None):
            if hook:
                # 返回值带 usage 时应优先采用，不能和 hook 用量重复累加
                hook("usage", {"total": 100})
            return _Result()

        rt = self.make_runtime(
            catalog=FakeCatalog(),
            policy=SR.ApprovalPolicy(decider=safe_decider),
            agent_entry=fake_run_agent,
        )
        async with rt:
            output = await rt.agent_turn("T-4", "y")

        self.assertEqual(output, "obj-reply")
        self.assertEqual(int(rt.manager.get("T-4").tokens), 7)


class ToolArgumentValidationTestCase(RuntimeTestBase):
    """``_trusted=True`` 会跳过注册表校验，这里验证运行时自己补上了。"""

    async def test_missing_required_args_raise_readable_error(self):
        catalog = SR.ToolCatalog()
        catalog.ensure_loaded()
        with self.assertRaises(SR.ToolCatalogError) as ctx:
            catalog.execute("write_file", {"path": "only-path.txt"})
        self.assertIn("缺少必填参数", str(ctx.exception))
        self.assertIn("content", str(ctx.exception))

    async def test_wrong_arg_type_raises_readable_error(self):
        catalog = SR.ToolCatalog()
        catalog.ensure_loaded()
        with self.assertRaises(SR.ToolCatalogError) as ctx:
            catalog.execute("write_file", {"path": 123, "content": "x"})
        self.assertIn("参数类型", str(ctx.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)

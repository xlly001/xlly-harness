"""模块 A：DAG 任务编排引擎单元测试。

运行：``python -m unittest tests.test_task_graph -v``（在 `xlly-harness` 下）
覆盖：并发批 / 依赖链 / 环与悬空依赖 / 单点失败不拖垮全局 / 重试 /
超时 / 断点续跑（内存结果集 + 真实落盘）/ 事件 / 契约切换 / 内核执行器接入。

`XLLY_DATA` 指向临时目录，测试不污染真实数据根。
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

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.core import task_graph as TG                   # noqa: E402
from xlly_harness.core.events import TaskStateEvent as ContractEvent  # noqa: E402
from xlly_harness.core.types import (                            # noqa: E402
    NodeSpec as ContractNodeSpec,
    TaskResult as ContractResult,
    TaskState as ContractState,
)


def node(nid, deps=(), **kw):
    return ContractNodeSpec(id=nid, prompt="运行:" + nid,
                            deps=tuple(deps), **kw)


def run_async(coro):
    return asyncio.run(coro)


def state_of(result, nid):
    return TG._state_name(result.by_id()[nid].state).lower()


class Base(unittest.TestCase):
    def setUp(self):
        self._old_data = os.environ.get("XLLY_DATA")
        self.tmp = tempfile.mkdtemp(prefix="xlly_task_graph_")
        os.environ["XLLY_DATA"] = self.tmp

    def tearDown(self):
        if self._old_data is None:
            os.environ.pop("XLLY_DATA", None)
        else:
            os.environ["XLLY_DATA"] = self._old_data
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestContractAndValidation(Base):
    def test_contract_types_are_real(self):
        """契约落地后必须直接用真实类型，不能再吃 stub。"""
        self.assertIs(TG.NodeSpec, ContractNodeSpec)
        self.assertIs(TG.TaskResult, ContractResult)
        self.assertIs(TG.TaskState, ContractState)
        self.assertIs(TG.TaskStateEvent, ContractEvent)
        self.assertIs(TG.SessionSnapshot.__name__, "SessionSnapshot")

    def test_rejects_cycle_with_path(self):
        with self.assertRaises(TG.CycleError) as ctx:
            TG.TaskGraph([node("a", ["b"]), node("b", ["a"])])
        self.assertIn("->", str(ctx.exception))
        self.assertIn("a", str(ctx.exception))

    def test_rejects_self_cycle(self):
        with self.assertRaises(TG.CycleError):
            TG.TaskGraph([node("a", ["a"])])

    def test_rejects_dangling_dependency(self):
        with self.assertRaises(TG.DanglingDependencyError) as ctx:
            TG.TaskGraph([node("a", ["ghost"])])
        self.assertIn("ghost", str(ctx.exception))

    def test_rejects_duplicate_id(self):
        with self.assertRaises(TG.DuplicateNodeError):
            TG.TaskGraph([node("a"), node("a")])

    def test_rejects_empty_id(self):
        with self.assertRaises(TG.TaskGraphError):
            TG.TaskGraph([node("")])

    def test_topological_order_is_stable(self):
        graph = TG.TaskGraph([node("a"), node("b"), node("c", ["a", "b"]),
                              node("d", ["c"])])
        self.assertEqual(graph.topological_order(), ["a", "b", "c", "d"])

    def test_empty_graph(self):
        result = run_async(TG.TaskGraph([]).run(lambda n, c: "x"))
        self.assertEqual(len(result.results), 0)
        self.assertTrue(result.ok)


class TestExecution(Base):
    def test_independent_nodes_run_concurrently(self):
        """同步执行器走 to_thread：三个无依赖节点必须真正并跑。"""
        lock = threading.Lock()
        live = {"now": 0, "max": 0}

        def ex(n, ctx):
            with lock:
                live["now"] += 1
                live["max"] = max(live["max"], live["now"])
            time.sleep(0.15)
            with lock:
                live["now"] -= 1
            return n.id

        graph = TG.TaskGraph([node("a"), node("b"), node("c")])
        started = time.time()
        result = run_async(graph.run(ex, max_concurrency=3))
        elapsed = time.time() - started
        self.assertEqual(live["max"], 3)
        self.assertLess(elapsed, 0.40)          # 串行需要 ~0.45s
        self.assertEqual(result.succeeded, 3)

    def test_max_concurrency_limits_batch(self):
        live = {"now": 0, "max": 0}

        async def ex(n, ctx):
            live["now"] += 1
            live["max"] = max(live["max"], live["now"])
            await asyncio.sleep(0.05)
            live["now"] -= 1
            return n.id

        graph = TG.TaskGraph([node("a"), node("b"), node("c"), node("d")])
        result = run_async(graph.run(ex, max_concurrency=2))
        self.assertEqual(live["max"], 2)
        self.assertEqual(result.succeeded, 4)

    def test_dependency_chain_order_and_outputs(self):
        order = []
        lock = threading.Lock()

        def ex(n, ctx):
            with lock:
                order.append(n.id)
            if n.id == "a":
                return "A"
            return "%s(%s)" % (n.id, ctx["dep_outputs"][n.deps[0]])

        graph = TG.TaskGraph([node("c", ["b"]), node("a"),
                              node("b", ["a"])])
        result = run_async(graph.run(ex, max_concurrency=4))
        self.assertEqual(order[0], "a")
        self.assertLess(order.index("b"), order.index("c"))
        self.assertEqual(result.by_id()["c"].output, "c(b(A))")

    def test_single_failure_isolated_and_downstream_skipped(self):
        def ex(n, ctx):
            if n.id == "bad":
                raise RuntimeError("boom")
            return n.id

        graph = TG.TaskGraph([
            node("bad", max_retries=0),
            node("child", ["bad"]),
            node("other"),
            node("tail", ["other"]),
        ])
        result = run_async(graph.run(ex))
        self.assertEqual(state_of(result, "bad"), "failed")
        self.assertEqual(result.by_id()["bad"].attempts, 1)
        self.assertIn("boom", result.by_id()["bad"].error)
        self.assertEqual(state_of(result, "child"), "skipped")
        self.assertEqual(state_of(result, "other"), "success")
        self.assertEqual(state_of(result, "tail"), "success")
        self.assertEqual((result.succeeded, result.failed, result.skipped),
                         (2, 1, 1))
        self.assertFalse(result.ok)

    def test_retry_then_success(self):
        hits = {"bad": 0}

        def ex(n, ctx):
            if n.id == "flaky":
                hits["bad"] += 1
                if hits["bad"] < 3:
                    raise RuntimeError("第%d次失败" % hits["bad"])
            return "ok"

        graph = TG.TaskGraph([node("flaky", max_retries=2)])
        result = run_async(graph.run(ex))
        self.assertEqual(state_of(result, "flaky"), "success")
        self.assertEqual(result.by_id()["flaky"].attempts, 3)

    def test_retry_exhausted(self):
        def ex(n, ctx):
            raise RuntimeError("always")

        graph = TG.TaskGraph([node("dead", max_retries=1)])
        result = run_async(graph.run(ex))
        self.assertEqual(state_of(result, "dead"), "failed")
        self.assertEqual(result.by_id()["dead"].attempts, 2)

    def test_timeout_counts_as_retry(self):
        async def ex(n, ctx):
            await asyncio.sleep(0.2)
            return "too-late"

        graph = TG.TaskGraph([node("slow", max_retries=1, timeout_s=0.02)])
        result = run_async(graph.run(ex))
        row = result.by_id()["slow"]
        self.assertEqual(state_of(result, "slow"), "failed")
        self.assertEqual(row.attempts, 2)
        self.assertIn("timeout", (row.error or "").lower())

    def test_events_are_real_task_state_events(self):
        events = []
        graph = TG.TaskGraph([node("a"), node("b", ["a"])])
        run_async(graph.run(lambda n, c: n.id, session_id="s1",
                            on_event=events.append))
        self.assertTrue(events)
        self.assertTrue(all(isinstance(e, ContractEvent) for e in events))
        seqs = [e.seq for e in events]
        self.assertEqual(seqs, sorted(seqs))
        self.assertEqual(len(seqs), len(set(seqs)))
        states = [e.payload["state"] for e in events]
        self.assertIn("running", states)
        self.assertIn("success", states)
        json.dumps([e.to_dict() for e in events])   # 契约要求纯 JSON


class TestResume(Base):
    NODES = [node("a"), node("b", ["a"], max_retries=0),
             node("c", ["b"], max_retries=0)]

    def _executor(self, calls, fail_b):
        def ex(n, ctx):
            calls.append(n.id)
            if n.id == "b" and fail_b["on"]:
                raise RuntimeError("b down")
            return "out-" + n.id
        return ex

    def test_resume_from_results_only_runs_unfinished(self):
        calls, fail_b = [], {"on": True}
        first = run_async(TG.TaskGraph(self.NODES).run(
            self._executor(calls, fail_b)))
        self.assertEqual(state_of(first, "b"), "failed")
        self.assertEqual(state_of(first, "c"), "skipped")

        calls.clear()
        fail_b["on"] = False
        second = run_async(TG.TaskGraph(self.NODES).run(
            self._executor(calls, fail_b), resume_from=first.results))
        self.assertNotIn("a", calls)                 # 已完成节点不重跑
        self.assertEqual(calls, ["b", "c"])
        self.assertTrue(second.ok)
        self.assertEqual(second.succeeded, 3)

    def test_state_file_drives_resume(self):
        path = os.path.join(self.tmp, "dag_state.json")
        calls, fail_b = [], {"on": True}
        first = run_async(TG.TaskGraph(self.NODES).run(
            self._executor(calls, fail_b), state_path=path))
        self.assertFalse(first.ok)
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual(raw["context"]["schema"], TG._SCHEMA)
        self.assertEqual(raw["cursor"]["results"]["b"]["state"], "failed")
        self.assertEqual(raw["session_id"], "")

        calls.clear()
        fail_b["on"] = False
        second = run_async(TG.TaskGraph(self.NODES).run(
            self._executor(calls, fail_b), state_path=path))
        self.assertNotIn("a", calls)
        self.assertEqual(calls, ["b", "c"])
        self.assertTrue(second.ok)
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        self.assertEqual(raw["state"], "done")
        self.assertEqual(raw["cursor"]["results"]["c"]["state"], "success")

    def test_corrupt_state_file_is_quarantined(self):
        path = os.path.join(self.tmp, "broken.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write("{not-json")
        calls = []
        result = run_async(TG.TaskGraph([node("a")]).run(
            lambda n, c: calls.append(n.id) or "ok", state_path=path))
        self.assertTrue(result.ok)
        self.assertEqual(calls, ["a"])
        leftovers = [n for n in os.listdir(self.tmp)
                     if n.startswith("broken.json.corrupt-")]
        self.assertEqual(len(leftovers), 1)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["state"], "done")

    def test_persist_failure_is_explicit(self):
        blocker = os.path.join(self.tmp, "not_a_dir")
        with open(blocker, "w", encoding="utf-8") as f:
            f.write("x")
        with self.assertRaises(TG.TaskGraphStateError):
            run_async(TG.TaskGraph([node("a")]).run(
                lambda n, c: "ok", state_path=os.path.join(blocker, "s.json")))


class TestIntegration(Base):
    def test_default_executor_leaves_todo(self):
        with self.assertRaises(NotImplementedError) as ctx:
            TG.default_executor(node("a"), {})
        self.assertIn("TODO", str(ctx.exception))

    def test_agent_executor_wires_real_dispatch(self):
        """走真实 core.dispatch.call_loop；loop_runner 注入替身避免真调模型。"""
        seen = {}

        def fake_runner(prompt, history):
            seen["prompt"] = prompt
            seen["history"] = history
            return "done:" + prompt

        out = TG.agent_executor(node("a"), {"loop_runner": fake_runner})
        self.assertEqual(out, "done:运行:a")
        self.assertEqual(seen["history"], [])

    def test_agent_executor_fits_graph(self):
        def fake_runner(prompt, history):
            return "内核:" + prompt

        graph = TG.TaskGraph([node("a"), node("b", ["a"])])
        result = run_async(graph.run(
            TG.agent_executor, ctx={"loop_runner": fake_runner}))
        self.assertTrue(result.ok)
        self.assertEqual(result.by_id()["a"].output, "内核:运行:a")


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""DAG 失败隔离 / 熔断 / 取消传播的反例与正例实测。

运行：``python -m unittest tests.task_graph_isolation_test -v``（在 `xlly-harness` 下）

四个必测反例：
1. 裸 ``asyncio.TaskGroup``：一个节点抛异常 → 兄弟节点被取消（collapsed=True）；
2. 加 ``_guarded`` 后：兄弟节点跑完、失败节点标记 failed；
3. 取消传播：中止后无孤儿协程（``tasks_after == tasks_base``），
   已完成结果保留、inflight 落盘、可续跑；
4. 重试耗尽 → 熔断 → 下游按配置跳过。

另含三种依赖失败策略（skip / placeholder / fail）与 8 节点实测状态表。

``XLLY_DATA`` 指向临时目录，测试不污染真实数据根。
"""
import asyncio
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.core import task_graph as TG                   # noqa: E402


def node(nid, deps=(), **kw):
    return TG.NodeSpec(id=nid, prompt="run:" + nid, deps=tuple(deps), **kw)


def state_of(result, nid):
    return TG._state_name(result.by_id()[nid].state).lower()


def read_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


class Base(unittest.TestCase):
    def setUp(self):
        self._old_data = os.environ.get("XLLY_DATA")
        self.tmp = tempfile.mkdtemp(prefix="xlly_dag_isolation_")
        os.environ["XLLY_DATA"] = self.tmp
        self.state_file = os.path.join(self.tmp, "dag_state.json")

    def tearDown(self):
        if self._old_data is None:
            os.environ.pop("XLLY_DATA", None)
        else:
            os.environ["XLLY_DATA"] = self._old_data
        shutil.rmtree(self.tmp, ignore_errors=True)


# ── 反例 1/2：裸 TaskGroup vs _guarded vs TaskGraph ─────────────────

class TestTaskGroupCounterexample(unittest.TestCase):
    def test_bare_taskgroup_cancels_siblings(self):
        """裸 TaskGroup 的默认行为：一个任务失败，同组兄弟被取消。"""
        async def scenario():
            marks = {"sibling_done": False, "sibling_cancelled": False}

            async def boom():
                await asyncio.sleep(0.01)
                raise RuntimeError("node exploded")

            async def sibling():
                try:
                    await asyncio.sleep(0.2)
                    marks["sibling_done"] = True
                except asyncio.CancelledError:
                    marks["sibling_cancelled"] = True
                    raise

            collapsed = False
            try:
                async with asyncio.TaskGroup() as tg:
                    tg.create_task(boom())
                    tg.create_task(sibling())
            except BaseException as exc:                     # noqa: BLE001
                collapsed = True
                marks["exc_type"] = type(exc).__name__
            return marks, collapsed

        marks, collapsed = asyncio.run(scenario())
        self.assertTrue(collapsed, "裸 TaskGroup 本应整体塌陷")
        self.assertTrue(marks["sibling_cancelled"],
                        "裸 TaskGroup 本应取消无依赖兄弟节点")
        self.assertFalse(marks["sibling_done"])

    def test_guarded_wrapper_keeps_siblings(self):
        """加 _guarded 后：异常被节点级吞掉，兄弟跑完，失败节点可标记。"""
        async def _guarded(coro):
            try:
                await coro
            except asyncio.CancelledError:
                raise
            except Exception:                                # noqa: BLE001
                return "failed"
            return "ok"

        async def scenario():
            marks = {"sibling_done": False}

            async def boom():
                await asyncio.sleep(0.01)
                raise RuntimeError("node exploded")

            async def sibling():
                await asyncio.sleep(0.05)
                marks["sibling_done"] = True

            async with asyncio.TaskGroup() as tg:
                bad = tg.create_task(_guarded(boom()))
                good = tg.create_task(_guarded(sibling()))
            return marks, bad.result(), good.result()

        marks, bad, good = asyncio.run(scenario())
        self.assertTrue(marks["sibling_done"], "_guarded 后兄弟必须跑完")
        self.assertEqual(bad, "failed")
        self.assertEqual(good, "ok")

    def test_task_graph_isolates_and_marks_failed(self):
        """同一语义走 TaskGraph：失败节点 failed，无依赖兄弟成功。"""
        def ex(node_obj, ctx):
            if node_obj.id == "bad":
                raise RuntimeError("boom")
            return "ok:" + node_obj.id

        graph = TG.TaskGraph([node("bad"), node("good")])
        result = asyncio.run(graph.run(ex, max_concurrency=2))
        self.assertEqual(state_of(result, "bad"), "failed")
        self.assertEqual(state_of(result, "good"), "success")
        self.assertEqual(result.failed, 1)
        self.assertEqual(result.succeeded, 1)


# ── 重试：退避 + 白名单 ─────────────────────────────────────────────

class TestRetrySemantics(Base):
    def test_exponential_backoff_measured(self):
        stamps = []

        def ex(node_obj, ctx):
            stamps.append(time.monotonic())
            if len(stamps) < 3:
                raise OSError("transient")
            return "done"

        graph = TG.TaskGraph([node("flaky", max_retries=2)])
        result = asyncio.run(graph.run(
            ex, retry_backoff_s=0.04, retry_backoff_max_s=0.2))

        self.assertEqual(state_of(result, "flaky"), "success")
        self.assertEqual(result.by_id()["flaky"].attempts, 3)
        first_gap = stamps[1] - stamps[0]
        second_gap = stamps[2] - stamps[1]
        # Windows 定时器粒度约 15ms，取「明显大于 0 且第二次更大」的稳健判据，
        # 不把平台相关的绝对睡眠精度钉死。
        self.assertGreaterEqual(first_gap, 0.02,
                                "第一次退避 ~0.04s，实测 %.4f" % first_gap)
        self.assertGreaterEqual(second_gap, 0.05,
                                "第二次退避应翻倍 ~0.08s，实测 %.4f" % second_gap)
        self.assertGreater(second_gap, first_gap * 1.3,
                           "退避必须指数增长：%.4f -> %.4f"
                           % (first_gap, second_gap))

    def test_non_retryable_whitelist_fails_immediately(self):
        calls = {"n": 0}

        def ex(node_obj, ctx):
            calls["n"] += 1
            raise ValueError("bad input")

        graph = TG.TaskGraph([node("x", max_retries=5)])
        result = asyncio.run(graph.run(ex, retry_on=("OSError",)))

        self.assertEqual(calls["n"], 1, "白名单外异常不得重试")
        self.assertEqual(result.by_id()["x"].attempts, 1)
        self.assertEqual(state_of(result, "x"), "failed")
        self.assertIn("non-retryable", result.by_id()["x"].error or "")

    def test_retry_on_accepts_class_name_string(self):
        calls = {"n": 0}

        def ex(node_obj, ctx):
            calls["n"] += 1
            if calls["n"] < 2:
                raise OSError("transient")
            return "ok"

        graph = TG.TaskGraph([node("x", max_retries=1)])
        result = asyncio.run(graph.run(ex, retry_on=["OSError"]))
        self.assertEqual(calls["n"], 2)
        self.assertEqual(state_of(result, "x"), "success")


# ── 反例 4：重试耗尽 → 熔断 → 下游按配置跳过 ───────────────────────

class TestCircuitBreaker(Base):
    def test_retry_exhausted_then_breaker_then_downstream_skipped(self):
        calls = {"a": 0, "b": 0, "c": 0, "d": 0}

        def ex(node_obj, ctx):
            calls[node_obj.id] = calls.get(node_obj.id, 0) + 1
            raise RuntimeError("always fails:" + node_obj.id)

        graph = TG.TaskGraph([
            node("a", max_retries=0),
            node("b", max_retries=0),
            node("c", max_retries=0),
            # d 依赖失败上游；placeholder 让它在熔断打开后仍有首次尝试机会。
            node("d", deps=("a",), max_retries=5,
                 meta={"on_upstream_failure": TG.UPSTREAM_PLACEHOLDER}),
            # e 使用默认 skip：上游 a 失败即跳过。
            node("e", deps=("a",)),
        ])
        result = asyncio.run(graph.run(
            ex, max_concurrency=3, breaker_threshold=2))

        self.assertEqual(state_of(result, "a"), "failed")
        self.assertEqual(state_of(result, "b"), "failed")
        self.assertEqual(state_of(result, "c"), "failed")
        self.assertEqual(state_of(result, "e"), "skipped")
        self.assertGreaterEqual(result.breaker_trips, 1)
        self.assertTrue(result.breaker_opened)
        self.assertEqual(result.by_id()["d"].attempts, 1,
                         "熔断打开后不得再重试")
        self.assertEqual(state_of(result, "d"), "failed")
        self.assertEqual(calls["d"], 1)

    def test_breaker_zero_disables_retry_suppression(self):
        calls = {"n": 0}

        def ex(node_obj, ctx):
            calls["n"] += 1
            if calls["n"] < 3:
                raise RuntimeError("transient")
            return "ok"

        graph = TG.TaskGraph([node("x", max_retries=2)])
        result = asyncio.run(graph.run(ex, breaker_threshold=0))
        self.assertEqual(state_of(result, "x"), "success")
        self.assertEqual(result.by_id()["x"].attempts, 3)
        self.assertEqual(result.breaker_trips, 0)


# ── 依赖语义边界：skip / placeholder / fail ────────────────────────

class TestUpstreamPolicies(Base):
    def _run_chain(self, policy, bad_meta=None):
        seen = {}

        def ex(node_obj, ctx):
            if node_obj.id == "a":
                raise RuntimeError("a failed")
            seen[node_obj.id] = {
                "dep_outputs": dict(ctx.get("dep_outputs") or {}),
                "upstream_failed": list(ctx.get("upstream_failed") or []),
            }
            return "ok:" + node_obj.id

        meta = {"on_upstream_failure": policy}
        if bad_meta:
            meta.update(bad_meta)
        graph = TG.TaskGraph([
            node("a", max_retries=0),
            node("b", deps=("a",), meta=meta),
            node("c", deps=("b",)),
        ])
        result = asyncio.run(graph.run(ex, on_upstream_failure=policy))
        return result, seen

    def test_default_policy_is_skip(self):
        result, seen = self._run_chain(TG.UPSTREAM_SKIP)
        self.assertEqual(result.upstream_policy, "skip")
        self.assertEqual(state_of(result, "b"), "skipped")
        self.assertEqual(state_of(result, "c"), "skipped")
        self.assertNotIn("b", seen, "skip 下游不得执行")

    def test_placeholder_policy_continues_with_marker(self):
        result, seen = self._run_chain(TG.UPSTREAM_PLACEHOLDER)
        self.assertEqual(state_of(result, "b"), "success")
        self.assertEqual(state_of(result, "c"), "success")
        self.assertEqual(seen["b"]["upstream_failed"], ["a"])
        self.assertIn("upstream_failed:a", seen["b"]["dep_outputs"]["a"])
        self.assertEqual(seen["b"]["dep_outputs"]["a"],
                         seen["b"]["dep_outputs"]["a"].strip())

    def test_placeholder_can_be_customized_per_node(self):
        result, seen = self._run_chain(
            TG.UPSTREAM_PLACEHOLDER, {"placeholder": "<a-missing>"})
        self.assertEqual(seen["b"]["dep_outputs"]["a"], "<a-missing>")

    def test_fail_policy_cascades_and_graph_fails(self):
        result, seen = self._run_chain(TG.UPSTREAM_FAIL)
        self.assertEqual(state_of(result, "b"), "failed")
        self.assertEqual(state_of(result, "c"), "failed")
        self.assertFalse(result.ok)
        self.assertNotIn("b", seen, "fail 下游不得执行")

    def test_invalid_policy_is_rejected(self):
        graph = TG.TaskGraph([node("a")])
        with self.assertRaises(ValueError):
            asyncio.run(graph.run(lambda n, c: "x",
                                  on_upstream_failure="explode"))


# ── 反例 3：取消传播 + 落盘 + 续跑 + 无孤儿协程 ────────────────────

class TestCancellationPropagation(Base):
    def test_external_cancel_keeps_done_persists_inflight_and_resumes(self):
        calls = {"done": 0, "slow": 0}

        async def scenario():
            done_evt = asyncio.Event()
            base_tasks = set(asyncio.all_tasks())

            async def ex(node_obj, ctx):
                calls[node_obj.id] = calls.get(node_obj.id, 0) + 1
                if node_obj.id == "done":
                    return "done-ok"
                await asyncio.sleep(5)
                return "slow-ok"

            def on_event(ev):
                payload = getattr(ev, "payload", {}) or {}
                if (getattr(ev, "task_id", "") == "done"
                        and str(payload.get("state", "")).lower() == "success"):
                    done_evt.set()

            graph = TG.TaskGraph([node("done"), node("slow")])
            task = asyncio.ensure_future(graph.run(
                ex, max_concurrency=2, state_path=self.state_file,
                on_event=on_event))
            await asyncio.wait_for(done_evt.wait(), timeout=2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            await asyncio.sleep(0.05)
            return base_tasks, set(asyncio.all_tasks()), graph.last_result

        base, after, last = asyncio.run(scenario())
        self.assertEqual(after, base, "取消后不得留下孤儿协程")
        self.assertEqual(state_of(last, "done"), "success")
        self.assertEqual(state_of(last, "slow"), "cancelled")

        raw = read_json(self.state_file)
        self.assertEqual(raw["state"], "paused")
        self.assertEqual(raw["cursor"]["results"]["done"]["state"], "success")
        self.assertEqual(raw["results"]["done"]["state"], "success",
                         "顶层 results 供 checkpoint_bundle 摘要口径使用")
        self.assertIn("slow", raw["cursor"]["running"])
        self.assertIn("slow", raw["cursor"]["inflight_tools"],
                      "inflight_tools 必须与 checkpoint_bundle 口径对接")
        self.assertEqual(raw["cursor"]["results"]["slow"]["state"],
                         "cancelled")

        async def resume():
            def ex(node_obj, ctx):
                calls[node_obj.id] = calls.get(node_obj.id, 0) + 1
                return node_obj.id + "-ok"

            graph = TG.TaskGraph([node("done"), node("slow")])
            return await graph.run(ex, state_path=self.state_file)

        resumed = asyncio.run(resume())
        self.assertEqual(state_of(resumed, "done"), "success")
        self.assertEqual(state_of(resumed, "slow"), "success")
        self.assertEqual(calls["done"], 1, "已完成节点续跑时不得重跑")
        self.assertEqual(calls["slow"], 2, "被取消节点续跑时必须重跑")

    def test_cancel_event_stops_running_nodes_without_orphans(self):
        async def scenario():
            event = asyncio.Event()
            base_tasks = set(asyncio.all_tasks())

            async def ex(node_obj, ctx):
                await asyncio.sleep(5)
                return "late:" + node_obj.id

            async def setter():
                await asyncio.sleep(0.05)
                event.set()

            graph = TG.TaskGraph([node("a"), node("b")])
            setter_task = asyncio.ensure_future(setter())
            result = await graph.run(
                ex, max_concurrency=2, cancel_event=event,
                state_path=self.state_file)
            await setter_task
            await asyncio.sleep(0.05)
            return base_tasks, set(asyncio.all_tasks()), result

        base, after, result = asyncio.run(scenario())
        self.assertEqual(after, base, "cancel_event 路径不得留下孤儿协程")
        self.assertFalse(result.ok)
        self.assertEqual(result.cancelled, 2)
        self.assertEqual(result.state_counts()["cancelled"], 2)

        raw = read_json(self.state_file)
        self.assertEqual(raw["state"], "paused")
        self.assertIn("a", raw["cursor"]["inflight_tools"])
        self.assertIn("b", raw["cursor"]["inflight_tools"])

    def test_pre_set_cancel_event_is_a_noop_run(self):
        calls = {"n": 0}

        async def scenario():
            event = asyncio.Event()
            event.set()

            async def ex(node_obj, ctx):
                calls["n"] += 1
                return "x"

            graph = TG.TaskGraph([node("a"), node("b")])
            return await graph.run(ex, cancel_event=event)

        result = asyncio.run(scenario())
        self.assertEqual(calls["n"], 0)
        self.assertEqual(result.cancelled, 2)
        self.assertFalse(result.ok)


# ── 可观测：8 节点实测状态表 ───────────────────────────────────────

class TestObservabilityTable(Base):
    def test_eight_node_final_state_table(self):
        def ex(node_obj, ctx):
            if node_obj.id == "n4":
                raise RuntimeError("n4 boom")
            time.sleep(0.005)
            return "ok:" + node_obj.id

        graph = TG.TaskGraph([
            node("n1"),
            node("n2"),
            node("n3", deps=("n1",)),
            node("n4", deps=("n1",), max_retries=1),
            node("n5", deps=("n2",)),
            node("n6", deps=("n3", "n4")),
            node("n7", deps=("n5",)),
            node("n8", deps=("n6",)),
        ])
        result = asyncio.run(graph.run(
            ex, max_concurrency=4, breaker_threshold=0))
        table = result.node_table()

        print("\n| node | state | attempts | duration_s |")
        print("| --- | --- | --- | --- |")
        for row in table:
            print("| %s | %s | %d | %.6f |"
                  % (row["task_id"], row["state"], row["attempts"],
                     row["duration_s"]))

        self.assertEqual(len(table), 8)
        self.assertEqual(
            [row["task_id"] for row in table],
            ["n1", "n2", "n3", "n4", "n5", "n6", "n7", "n8"])
        self.assertEqual(result.state_counts(), {
            "pending": 0, "running": 0, "ok": 5,
            "failed": 1, "skipped": 2, "cancelled": 0,
        })
        self.assertEqual(state_of(result, "n4"), "failed")
        self.assertEqual(state_of(result, "n6"), "skipped")
        self.assertEqual(state_of(result, "n8"), "skipped")
        for row in table:
            self.assertGreaterEqual(row["duration_s"], 0.0)
        self.assertGreater(result.duration_s, 0.0)


if __name__ == "__main__":
    unittest.main()

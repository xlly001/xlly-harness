# -*- coding: utf-8 -*-
"""L11 · DAG 任务编排执行器验收测试。

运行：``python -m unittest tests.task_graph_test -v``（在 `xlly-harness` 下）

覆盖（逐条对应本批任务书）：
1. 菱形依赖：汇聚节点等两条分支都完成，分支真正并发；
2. 构图期静态校验：环 / 悬空依赖 / 重复 id 立即报错并点名节点；
3. 单节点重试耗尽后标记失败，下游标记 skipped（不是 failed）；
4. 并发上限生效：计数器断言峰值不超过上限；
5. 整体取消后无残留协程（``asyncio.all_tasks`` 断言）；
6. 执行报告字段完整：每节点终态/尝试次数/耗时/失败原因/被跳过原因，
   以及「总节点数 / 成功 / 失败 / 跳过 / 因阻断而跳过」；
7. 重试策略（次数 / 退避基数 / 最大退避）可按节点覆盖；
8. 「失败是否阻断下游」可按节点配置（placeholder 策略下下游照跑）；
9. 报告口径硬约束：每个产出 `GraphRunResult` 的用例都断言
   ``0 <= skipped_by_block <= skipped``，并用两例分别钉住
   ``skipped_by_block == skipped``（全部跳过皆上游阻断）与
   ``skipped_by_block < skipped``（阻断跳过与重试预算跳过并存）。

注：构图期报错（环 / 悬空 / 重复 id / 空 id）与纯函数用例不产出
`GraphRunResult`，无 `skipped` 可断言；其余可产出报告的用例逐例断言上述子集关系，
不做「为凑用例数而伪造报告」的假断言。

本文件只测 ``core/task_graph.py``，不接真实模型：执行器全部注入替身。
``XLLY_DATA`` 指向临时目录，测试不污染真实数据根。
"""
import asyncio
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.core import task_graph as TG                   # noqa: E402


def node(nid, deps=(), **kw):
    """构造契约里的真实 NodeSpec（不手搓 stub）。"""
    return TG.NodeSpec(id=nid, prompt="run:" + nid, deps=tuple(deps), **kw)


def state_of(result, nid):
    return TG._state_name(result.by_id()[nid].state).lower()


def assert_block_subset(case, result):
    """报告口径硬约束：因阻断而跳过必须是 skipped 的子集。

    注释不会失败，断言才会；子集关系若失守，``skipped_by_block`` 一旦恒等于
    ``skipped`` 也能全绿，故还须配合下面两例的「相等 / 严格小于」双钉。
    """
    summary = result.summary()
    case.assertGreaterEqual(summary["skipped_by_block"], 0)
    case.assertLessEqual(summary["skipped_by_block"], summary["skipped"])
    return summary


class Base(unittest.TestCase):
    def setUp(self):
        self._old_data = os.environ.get("XLLY_DATA")
        self.tmp = tempfile.mkdtemp(prefix="xlly_task_graph_l11_")
        os.environ["XLLY_DATA"] = self.tmp

    def tearDown(self):
        if self._old_data is None:
            os.environ.pop("XLLY_DATA", None)
        else:
            os.environ["XLLY_DATA"] = self._old_data
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestDiamondDependency(Base):
    def test_diamond_runs_branches_concurrently_and_joins(self):
        """菱形 a -> (b, c) -> d：b/c 并发，d 拿到两路输出。"""
        live = {"now": 0, "max": 0}
        order = []

        async def ex(n, ctx):
            order.append(n.id)
            live["now"] += 1
            live["max"] = max(live["max"], live["now"])
            try:
                if n.id in ("b", "c"):
                    await asyncio.sleep(0.05)
            finally:
                live["now"] -= 1
            if n.id == "a":
                return "A"
            if n.id in ("b", "c"):
                return "%s<%s>" % (n.id, ctx["dep_outputs"]["a"])
            return "D[%s,%s]" % (ctx["dep_outputs"]["b"], ctx["dep_outputs"]["c"])

        graph = TG.TaskGraph([
            node("a"),
            node("b", ["a"]),
            node("c", ["a"]),
            node("d", ["b", "c"]),
        ])
        result = asyncio.run(graph.run(ex, max_concurrency=4, breaker_threshold=0))

        summary = assert_block_subset(self, result)
        self.assertEqual(summary["skipped_by_block"], 0)
        self.assertEqual(live["max"], 2, "b/c 必须真正并发")
        self.assertEqual(order[0], "a")
        self.assertEqual(order[-1], "d")
        self.assertLess(max(order.index("b"), order.index("c")), order.index("d"))
        self.assertEqual(result.by_id()["d"].output, "D[b<A>,c<A>]")
        self.assertEqual(
            result.state_counts(),
            {"pending": 0, "running": 0, "ok": 4,
             "failed": 0, "skipped": 0, "cancelled": 0})


class TestStaticValidation(Base):
    def test_cycle_is_rejected_with_named_nodes(self):
        with self.assertRaises(TG.CycleError) as ctx:
            TG.TaskGraph([node("a", ["b"]), node("b", ["a"])])
        message = str(ctx.exception)
        self.assertIn("->", message)
        self.assertIn("a", message)
        self.assertIn("b", message)

    def test_self_cycle_is_rejected(self):
        with self.assertRaises(TG.CycleError):
            TG.TaskGraph([node("a", ["a"])])

    def test_dangling_dependency_is_rejected_with_names(self):
        with self.assertRaises(TG.DanglingDependencyError) as ctx:
            TG.TaskGraph([node("a", ["ghost"])])
        message = str(ctx.exception)
        self.assertIn("a", message)
        self.assertIn("ghost", message)

    def test_duplicate_id_is_rejected_with_name(self):
        with self.assertRaises(TG.DuplicateNodeError) as ctx:
            TG.TaskGraph([node("dup"), node("dup")])
        self.assertIn("dup", str(ctx.exception))

    def test_empty_id_is_rejected(self):
        with self.assertRaises(TG.TaskGraphError):
            TG.TaskGraph([node("")])


class TestFailureIsolation(Base):
    def test_retry_exhausted_marks_failed_and_downstream_skipped(self):
        """重试耗尽 → failed；下游 skipped（与 failed 区分）；旁支照常成功。"""
        calls = {"bad": 0}

        def ex(n, ctx):
            if n.id == "bad":
                calls["bad"] += 1
                raise RuntimeError("boom")
            return n.id

        graph = TG.TaskGraph([
            node("bad", max_retries=2),
            node("mid", ["bad"]),
            node("leaf", ["mid"]),
            node("side"),
        ])
        result = asyncio.run(graph.run(ex, breaker_threshold=0))

        self.assertEqual(calls["bad"], 3, "1 次首跑 + 2 次重试")
        self.assertEqual(state_of(result, "bad"), "failed")
        self.assertEqual(result.by_id()["bad"].attempts, 3)
        self.assertIn("boom", result.by_id()["bad"].error)
        self.assertEqual(state_of(result, "mid"), "skipped")
        self.assertEqual(state_of(result, "leaf"), "skipped")
        self.assertEqual(state_of(result, "side"), "success")
        self.assertFalse(result.ok)

        summary = assert_block_subset(self, result)
        self.assertEqual(summary["total_nodes"], 4)
        self.assertEqual(summary["succeeded"], 1)
        self.assertEqual(summary["failed"], 1)
        self.assertEqual(summary["skipped"], 2)
        self.assertEqual(summary["skipped_by_block"], 2,
                         "本图全部跳过皆为上游阻断：应相等")
        self.assertEqual(summary["cancelled"], 0)

    def test_blocked_and_budget_skips_are_counted_separately(self):
        """阻断跳过与重试预算跳过并存：``skipped_by_block`` 必须严格小于 ``skipped``。

        执行顺序：第 1 批 gate/bad0 → bad0 失败；第 2 批开局 settle 把
        ``blocked_child`` 标成 SKIPPED（阻断）；同批 bad1 耗尽一星点预算后
        ``_skip_after_budget`` 再把 ``budget_leaf`` 标成 SKIPPED（预算）。
        两类跳过同轮并存，才能证明两个口径真的分开，而不是恒等。
        """
        def ex(n, ctx):
            if n.id in ("bad0", "bad1"):
                raise RuntimeError(n.id + " down")
            return n.id

        graph = TG.TaskGraph([
            node("gate"),
            node("bad0", max_retries=0),
            node("bad1", ["gate"], max_retries=2),
            node("blocked_child", ["bad0"]),
            node("budget_leaf", ["bad1"]),
        ])
        result = asyncio.run(graph.run(
            ex, max_concurrency=2, breaker_threshold=0, max_total_retries=1))

        summary = assert_block_subset(self, result)
        self.assertTrue(summary["stopped_reason"], "预算触顶必须有可读停因")
        self.assertEqual(state_of(result, "blocked_child"), "skipped")
        self.assertEqual(state_of(result, "budget_leaf"), "skipped")
        self.assertEqual(summary["skipped"], 2)
        self.assertEqual(summary["skipped_by_block"], 1, "只有 blocked_child 属阻断")

        rows = {row["task_id"]: row for row in result.node_table()}
        self.assertEqual(rows["budget_leaf"]["skip_reason"],
                         summary["stopped_reason"], "预算跳过的原因应等于停因")
        self.assertNotEqual(rows["blocked_child"]["skip_reason"],
                            summary["stopped_reason"], "阻断跳过不得借用预算停因")

    def test_upstream_failure_can_be_non_blocking_per_node(self):
        """节点声明 on_upstream_failure=placeholder 时，上游失败不阻断自己。"""
        def ex(n, ctx):
            if n.id == "bad":
                raise RuntimeError("boom")
            return "%s|%s" % (n.id, ctx["dep_outputs"]["bad"])

        graph = TG.TaskGraph([
            node("bad", max_retries=0),
            node("child", ["bad"], meta={"on_upstream_failure": "placeholder"}),
        ])
        result = asyncio.run(graph.run(ex, breaker_threshold=0))

        self.assertEqual(state_of(result, "bad"), "failed")
        self.assertEqual(state_of(result, "child"), "success")
        self.assertIn("upstream_failed", result.by_id()["child"].output)
        self.assertEqual(assert_block_subset(self, result)["skipped_by_block"], 0)


class TestConcurrencyLimit(Base):
    def test_peak_never_exceeds_limit(self):
        live = {"now": 0, "max": 0}

        async def ex(n, ctx):
            live["now"] += 1
            live["max"] = max(live["max"], live["now"])
            try:
                await asyncio.sleep(0.02)
            finally:
                live["now"] -= 1
            return n.id

        graph = TG.TaskGraph([node(str(i)) for i in range(6)])
        result = asyncio.run(graph.run(ex, max_concurrency=3,
                                       breaker_threshold=0))
        summary = assert_block_subset(self, result)
        self.assertEqual(live["max"], 3, "峰值应恰好等于上限")
        self.assertEqual(result.succeeded, 6)
        self.assertEqual(summary["skipped"], 0)

    def test_rejects_non_positive_limit(self):
        graph = TG.TaskGraph([node("a")])
        with self.assertRaises(ValueError):
            asyncio.run(graph.run(lambda n, c: "x", max_concurrency=0))


class TestCancellation(Base):
    def test_cancel_leaves_no_orphan_tasks(self):
        async def scenario():
            base = len(asyncio.all_tasks())
            gate = asyncio.Event()
            started = {"n": 0}

            async def ex(n, ctx):
                started["n"] += 1
                if started["n"] >= 2:
                    gate.set()
                await asyncio.sleep(30)
                return n.id

            graph = TG.TaskGraph([node("a"), node("b")])
            run_task = asyncio.create_task(
                graph.run(ex, max_concurrency=2, breaker_threshold=0))
            await asyncio.wait_for(gate.wait(), timeout=5)
            run_task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await run_task
            # 让被取消的子协程跑完清理逻辑。
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            return base, len(asyncio.all_tasks()), graph

        base, after, graph = asyncio.run(scenario())
        self.assertEqual(after, base, "取消后不得留下悬挂 task")

        report = graph.last_result
        self.assertIsNotNone(report)
        summary = assert_block_subset(self, report)
        self.assertEqual(summary["skipped"], 0)
        self.assertEqual(report.cancelled, 2)
        self.assertFalse(report.ok)
        self.assertEqual(
            {state_of(report, nid) for nid in ("a", "b")}, {"cancelled"})


class TestReportContract(Base):
    NODES = [
        node("ok1"),
        node("bad", max_retries=1),
        node("blocked", ["bad"]),
        node("ok2", ["ok1"]),
    ]

    @staticmethod
    def _executor(n, ctx):
        if n.id == "bad":
            raise RuntimeError("kaboom")
        return n.id

    def test_summary_and_node_table_fields_are_stable(self):
        graph = TG.TaskGraph(self.NODES)
        result = asyncio.run(graph.run(self._executor, breaker_threshold=0))

        summary = assert_block_subset(self, result)
        for key in ("total_nodes", "succeeded", "failed", "skipped",
                    "skipped_by_block", "cancelled", "pending", "running",
                    "duration_s", "ok", "stopped_reason"):
            self.assertIn(key, summary)
        self.assertEqual(summary["total_nodes"], 4)
        self.assertEqual(summary["succeeded"], 2)
        self.assertEqual(summary["failed"], 1)
        self.assertEqual(summary["skipped"], 1)
        self.assertEqual(summary["skipped_by_block"], 1)
        self.assertEqual(summary["pending"], 0)
        self.assertEqual(summary["running"], 0)
        self.assertGreaterEqual(summary["duration_s"], 0.0)

        table = result.node_table()
        self.assertEqual([row["task_id"] for row in table],
                         ["ok1", "bad", "blocked", "ok2"])
        required = {"task_id", "state", "attempts", "duration_s", "error",
                    "failure_reason", "skip_reason"}
        for row in table:
            self.assertEqual(required - set(row), set())
            self.assertIsInstance(row["attempts"], int)
            self.assertGreaterEqual(row["duration_s"], 0.0)

        rows = {row["task_id"]: row for row in table}
        self.assertEqual(rows["bad"]["state"], "failed")
        self.assertEqual(rows["bad"]["attempts"], 2)
        self.assertIn("kaboom", rows["bad"]["failure_reason"])
        self.assertIsNone(rows["bad"]["skip_reason"])
        self.assertEqual(rows["blocked"]["state"], "skipped")
        self.assertIsNotNone(rows["blocked"]["skip_reason"])
        self.assertIsNone(rows["blocked"]["failure_reason"])
        self.assertIsNone(rows["ok1"]["failure_reason"])
        self.assertIsNone(rows["ok1"]["skip_reason"])


class TestRetryPolicy(Base):
    def test_backoff_grows_exponentially_and_caps(self):
        self.assertEqual(TG._backoff_delay(0.5, 10.0, 1), 0.5)
        self.assertEqual(TG._backoff_delay(0.5, 10.0, 2), 1.0)
        self.assertEqual(TG._backoff_delay(0.5, 10.0, 3), 2.0)
        self.assertEqual(TG._backoff_delay(0.5, 2.0, 10), 2.0, "必须封顶")
        self.assertEqual(TG._backoff_delay(0.0, 10.0, 3), 0.0, "基数为 0 不等待")

    def test_node_meta_overrides_graph_retry_defaults(self):
        graph = TG.TaskGraph([
            node("a", meta={"retry_backoff_s": 0.25,
                            "retry_backoff_max_s": 1.0}),
            node("b"),
        ])
        cfg = graph._retry_configs(5.0, 30.0, None)
        self.assertEqual(cfg["a"]["backoff_s"], 0.25)
        self.assertEqual(cfg["a"]["backoff_max_s"], 1.0)
        self.assertEqual(cfg["b"]["backoff_s"], 5.0)
        self.assertEqual(cfg["b"]["backoff_max_s"], 30.0)


class TestCancelCleanupDoesNotSwallow(Base):
    """回归（本轮）：``_run_batch`` 的 finally 曾把清理期的取消吞掉。

    ``await asyncio.gather(abort_task, return_exceptions=True)`` 本身**只有**
    在当前任务被取消时才会抛 ``CancelledError``（子任务取消会被当成结果返回）。
    改前的 ``except asyncio.CancelledError: pass`` 恰好吞掉唯一真正需要上抛的
    那种情况：取消落在清理等待里 → ``_run_batch`` 照常返回「批次成功」→
    ``run()`` 既不重抛也不落 paused，调用方以为整图跑完了。

    用替身 ``cancel_event`` 把「清理期」变成可观测的确定时刻（真实
    ``asyncio.Event`` 的这个窗口只有一拍，无法稳定复现）。
    """

    def test_cancel_arriving_during_cleanup_is_re_raised(self):
        async def scenario():
            cleanup_entered = asyncio.Event()

            class _StubbornEvent:
                """``wait()`` 永不自然完成；被取消时通知测试并再让出两拍。"""

                def is_set(self):
                    return False

                async def wait(self):
                    try:
                        await asyncio.sleep(30)
                    except asyncio.CancelledError:
                        cleanup_entered.set()
                        await asyncio.sleep(0)
                        await asyncio.sleep(0)

            async def ex(n, ctx):
                return n.id

            graph = TG.TaskGraph([node("a")])
            run_task = asyncio.create_task(
                graph.run(ex, cancel_event=_StubbornEvent(),
                          breaker_threshold=0))
            await asyncio.wait_for(cleanup_entered.wait(), timeout=5)
            run_task.cancel()          # 取消恰好落在 finally 的清理等待里
            swallowed = False
            try:
                await run_task
            except asyncio.CancelledError:
                pass
            else:
                swallowed = True
            return graph, swallowed

        graph, swallowed = asyncio.run(scenario())
        self.assertFalse(swallowed,
                         "清理期的取消被吞掉了：run() 正常返回，调用方以为成功")
        # 取消路径必须留下可续跑的 paused 结果，而不是「什么都没发生」。
        self.assertIsNotNone(graph.last_result)


if __name__ == "__main__":
    unittest.main(verbosity=2)

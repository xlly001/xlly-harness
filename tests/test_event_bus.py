# -*- coding: utf-8 -*-
"""模块 C：全局事件总线回归（asyncio，纯标准库，离线）。

运行：
    python -m unittest tests.test_event_bus -v

覆盖：
  · 多订阅者扇出与投递顺序；
  · 通配 ``"*"`` 订阅；
  · 退订后不再投递、重复退订返回 False；
  · handler 异常隔离（同步 + 异步）与错误计数、日志钩子；
  · 队列满背压：``drop_oldest`` / ``drop_newest`` 与丢弃计数；
  · 入口队列满时发布方不阻塞；
  · 历史回放（最近 N 条、按 kind 过滤）；
  · 事件 ``session_id / task_id / parent_id / ts / seq`` 原样透传（同一对象）；
  · ``StdoutEventSink`` 把文本转成 TokenEvent。
"""
import asyncio
import atexit
import os
import sys
import tempfile
import unittest

# 数据根隔离：即使被测模块当前不落盘，也避免误写真实 data/
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-eventbus-")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness.core import event_bus as EB  # noqa: E402


def make_event(kind="token", text="x", session_id="s-1", task_id="t-1",
               parent_id="p-1", ts=1000.5, seq=0):
    """按契约字段构造事件（seq=0 表示交给总线编号）。"""
    return EB.Event(kind=kind, session_id=session_id, task_id=task_id,
                    parent_id=parent_id, ts=ts, seq=seq,
                    payload={"text": text})


class EventBusTestCase(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.logs = []
        self.bus = EB.EventBus(
            max_inbound=64,
            max_queue=8,
            history_size=32,
            log_hook=self.logs.append,
        )
        self.bus.start()

    async def asyncTearDown(self):
        await self.bus.aclose()
        self.assertTrue(self.bus.closed)

    # ── 扇出 / 通配 / 退订 ──────────────────────────────────────
    async def test_fanout_to_multiple_subscribers_in_order(self):
        got = {"a": [], "b": [], "c": []}
        for name in got:
            self.bus.subscribe("token", lambda ev, n=name: got[n].append(ev))
        for i in range(3):
            self.assertTrue(await self.bus.publish(make_event(text=str(i))))
        self.assertTrue(await self.bus.drain())
        for name in got:
            self.assertEqual([ev.payload["text"] for ev in got[name]],
                             ["0", "1", "2"])
        self.assertEqual(self.bus.stats()["delivered"], 9)

    async def test_wildcard_subscription(self):
        star, only = [], []
        self.bus.subscribe("*", star.append)
        self.bus.subscribe("tool_call", only.append)
        await self.bus.publish(make_event(kind="token"))
        await self.bus.publish(make_event(kind="tool_call"))
        await self.bus.publish(make_event(kind="approval_request"))
        self.assertTrue(await self.bus.drain())
        self.assertEqual([ev.kind for ev in star],
                         ["token", "tool_call", "approval_request"])
        self.assertEqual([ev.kind for ev in only], ["tool_call"])

    async def test_prefix_wildcard(self):
        got = []
        self.bus.subscribe("tool.*", got.append)
        await self.bus.publish(make_event(kind="tool.call"))
        await self.bus.publish(make_event(kind="tool_call"))
        await self.bus.publish(make_event(kind="token"))
        self.assertTrue(await self.bus.drain())
        self.assertEqual([ev.kind for ev in got], ["tool.call"])

    async def test_unsubscribe_stops_delivery(self):
        got = []
        token = self.bus.subscribe("token", got.append)
        token2 = self.bus.subscribe("token", lambda ev: None)
        self.assertNotEqual(token, token2)

        await self.bus.publish(make_event(text="before"))
        self.assertTrue(await self.bus.drain())
        self.assertTrue(self.bus.unsubscribe(token))
        await self.bus.publish(make_event(text="after"))
        self.assertTrue(await self.bus.drain())

        self.assertEqual([ev.payload["text"] for ev in got], ["before"])
        self.assertFalse(self.bus.unsubscribe(token))

    # ── handler 异常隔离 ────────────────────────────────────────
    async def test_handler_exception_is_isolated(self):
        good = []

        def boom(ev):
            raise RuntimeError("boom-sync")

        async def boom_async(ev):
            raise ValueError("boom-async")

        self.bus.subscribe("token", boom)
        self.bus.subscribe("token", boom_async)
        self.bus.subscribe("token", good.append)

        await self.bus.publish(make_event(text="1"))
        await self.bus.publish(make_event(text="2"))
        self.assertTrue(await self.bus.drain())

        # 坏 handler 不影响好 handler，也不打断总线
        self.assertEqual([ev.payload["text"] for ev in good], ["1", "2"])
        self.assertEqual(self.bus.stats()["handler_errors"], 4)
        self.assertTrue(any("boom-sync" in line for line in self.logs))
        self.assertTrue(any("boom-async" in line for line in self.logs))

        # 总线仍然可用
        await self.bus.publish(make_event(text="3"))
        self.assertTrue(await self.bus.drain())
        self.assertEqual(len(good), 3)
        per_sub = self.bus.stats()["subscriptions"]
        self.assertEqual(sum(s["errors"] for s in per_sub), 6)
        self.assertEqual(sum(s["handled"] for s in per_sub), 3)

    # ── 真实内核事件承接 ────────────────────────────────────────
    async def test_carries_real_kernel_event_kinds(self):
        """token 流 / 工具调用 / 审批请求 / 任务态 / 会话结束都能原样过总线。"""
        got = []
        self.bus.subscribe("*", got.append)
        sid, tid = "sess-real", "task-real"
        await self.bus.publish(EB.TokenEvent(
            session_id=sid, task_id=tid, payload={"text": "你"}))
        await self.bus.publish(EB.ToolCallEvent(
            session_id=sid, task_id=tid,
            payload={"tool": "read_file", "args": {"path": "a"},
                     "ok": True}))
        await self.bus.publish(EB.ApprovalRequestEvent(
            session_id=sid, task_id=tid,
            payload={"action": "shell", "approval_id": "ap-1"}))
        await self.bus.publish(EB.TaskStateEvent(
            session_id=sid, task_id=tid, payload={"state": "running"}))
        await self.bus.publish(EB.SessionStateEvent(
            session_id=sid, payload={"state": "done", "reason": "finished"}))
        self.assertTrue(await self.bus.drain())

        self.assertEqual([ev.kind for ev in got],
                         ["token", "tool_call", "approval_request",
                          "task_state", "session_state"])
        self.assertTrue(all(ev.session_id == sid for ev in got))
        self.assertEqual([ev.seq for ev in got], [1, 2, 3, 4, 5])
        self.assertEqual(got[0].payload["text"], "你")
        self.assertEqual(got[1].payload["tool"], "read_file")

    async def test_seq_is_monotonic_and_preserves_caller_value(self):
        got = []
        self.bus.subscribe("*", got.append)
        await self.bus.publish(make_event(text="a"))
        await self.bus.publish(make_event(text="b"))
        await self.bus.publish(make_event(text="c", seq=100))
        await self.bus.publish(make_event(text="d"))
        self.assertTrue(await self.bus.drain())
        self.assertEqual([ev.seq for ev in got], [1, 2, 100, 101])

    # ── 背压 ────────────────────────────────────────────────────
    async def _saturate(self, bus, received, drops_expected,
                        policy, max_queue, extra=5):
        """让消费者卡在第一条事件上，然后一次性灌满订阅队列。"""
        gate = asyncio.Event()
        entered = asyncio.Event()

        async def slow(ev):
            received.append(ev)
            if len(received) == 1:
                entered.set()
                await gate.wait()

        token = bus.subscribe("token", slow)
        await bus.publish(make_event(text="e0"))
        await asyncio.wait_for(entered.wait(), 1.0)

        for i in range(1, extra + 1):
            bus.publish_nowait(make_event(text="e%d" % i))
        for _ in range(3):
            await asyncio.sleep(0)

        stats = bus.stats()
        self.assertEqual(stats["dropped"], drops_expected, stats)
        self.assertEqual(bus.dropped_for(token), drops_expected)
        self.assertEqual(stats["inbound_dropped"], 0)
        self.assertEqual(stats["policy"], policy)
        self.assertEqual(stats["subscribers"], 1)
        self.assertEqual(bus._subs[token].queue.qsize(), max_queue)

        gate.set()
        self.assertTrue(await bus.drain(2.0))
        return token, received

    async def test_backpressure_drop_oldest_keeps_newest(self):
        bus = EB.EventBus(max_inbound=64, max_queue=2,
                          policy="drop_oldest", history_size=8)
        bus.start()
        received = []
        try:
            await self._saturate(bus, received, 3, "drop_oldest", 2)
            # 队列容量 2：e1,e2 入队后，e3/e4/e5 各挤掉最旧一条
            self.assertEqual([ev.payload["text"] for ev in received],
                             ["e0", "e4", "e5"])
        finally:
            await bus.aclose()

    async def test_backpressure_drop_newest_counts(self):
        bus = EB.EventBus(max_inbound=64, max_queue=1,
                          policy="drop_newest", history_size=8)
        bus.start()
        received = []
        try:
            await self._saturate(bus, received, 4, "drop_newest", 1)
            self.assertEqual([ev.payload["text"] for ev in received],
                             ["e0", "e1"])
        finally:
            await bus.aclose()

    async def test_drop_hook_reports_subscriber_and_total(self):
        reports = []
        bus = EB.EventBus(max_inbound=64, max_queue=1, policy="drop_newest",
                          history_size=4,
                          drop_hook=lambda token, ev, total:
                          reports.append((token, ev.payload["text"], total)))
        bus.start()
        received = []
        try:
            token, _ = await self._saturate(bus, received, 4, "drop_newest", 1)
            self.assertEqual(len(reports), 4)
            self.assertTrue(all(r[0] == token for r in reports))
            self.assertEqual([r[2] for r in reports], [1, 2, 3, 4])
        finally:
            await bus.aclose()

    async def test_publish_never_blocks_when_inbound_full(self):
        bus = EB.EventBus(max_inbound=1, policy="drop_newest")
        try:
            self.assertTrue(await bus.publish(make_event(text="1")))
            # 分发协程尚未被调度，入口队列仍是满的
            self.assertFalse(await bus.publish(make_event(text="2")))
            self.assertEqual(bus.stats()["inbound_dropped"], 1)
        finally:
            await bus.aclose()

    # ── 历史回放 ────────────────────────────────────────────────
    async def test_replay_last_n_events(self):
        for i in range(5):
            await self.bus.publish(make_event(text=str(i)))
        self.assertTrue(await self.bus.drain())

        got = []
        self.bus.subscribe("token", got.append, replay=2)
        self.assertTrue(await self.bus.drain())
        self.assertEqual([ev.payload["text"] for ev in got], ["3", "4"])

        # 回放之后的新事件继续投递
        await self.bus.publish(make_event(text="5"))
        self.assertTrue(await self.bus.drain())
        self.assertEqual([ev.payload["text"] for ev in got], ["3", "4", "5"])

    async def test_replay_filters_by_kind(self):
        await self.bus.publish(make_event(kind="token", text="tok"))
        await self.bus.publish(make_event(kind="tool_call", text="tool"))
        self.assertTrue(await self.bus.drain())

        got = []
        self.bus.subscribe("tool_call", got.append, replay=5)
        self.assertTrue(await self.bus.drain())
        self.assertEqual([(ev.kind, ev.payload["text"]) for ev in got],
                         [("tool_call", "tool")])

    async def test_replay_zero_receives_no_history(self):
        await self.bus.publish(make_event(text="old"))
        self.assertTrue(await self.bus.drain())
        got = []
        self.bus.subscribe("token", got.append)
        self.assertTrue(await self.bus.drain())
        self.assertEqual(got, [])

    # ── 字段原样透传 ────────────────────────────────────────────
    async def test_event_fields_pass_through_unchanged(self):
        got = []
        self.bus.subscribe("*", got.append)
        ev = make_event(session_id="sess-9", task_id="task-9",
                        parent_id="parent-9", ts=123.456, seq=42)
        await self.bus.publish(ev)
        self.assertTrue(await self.bus.drain())

        self.assertEqual(len(got), 1)
        self.assertIs(got[0], ev)  # 同一对象，总线不改写
        self.assertEqual(
            (got[0].session_id, got[0].task_id, got[0].parent_id,
             got[0].ts, got[0].seq),
            ("sess-9", "task-9", "parent-9", 123.456, 42),
        )
        # 历史里也是同一对象，回放不会重建
        self.assertIs(self.bus.history(kind="token")[-1], ev)

    # ── StdoutEventSink ─────────────────────────────────────────
    async def test_stdout_sink_emits_token_event(self):
        got = []
        self.bus.subscribe("token", got.append)
        sink = EB.StdoutEventSink(self.bus, session_id="sink-s",
                                  task_id="sink-t", parent_id="sink-p")
        self.assertTrue(sink.write("hello"))
        self.assertTrue(sink.write(" world"))
        self.assertTrue(await self.bus.drain())

        self.assertEqual(len(got), 2)
        self.assertEqual([ev.payload["text"] for ev in got],
                         ["hello", " world"])
        for ev in got:
            self.assertEqual(ev.kind, "token")
            self.assertEqual((ev.session_id, ev.task_id, ev.parent_id),
                             ("sink-s", "sink-t", "sink-p"))
        self.assertEqual(sink.written, 2)
        self.assertEqual(sink.accepted, 2)


class EventBusConfigTestCase(unittest.TestCase):
    """构造参数校验（不需要事件循环）。"""

    def test_invalid_policy(self):
        with self.assertRaises(ValueError):
            EB.EventBus(policy="explode")

    def test_invalid_limits(self):
        with self.assertRaises(ValueError):
            EB.EventBus(max_queue=0)
        with self.assertRaises(ValueError):
            EB.EventBus(max_inbound=0)
        with self.assertRaises(ValueError):
            EB.EventBus(history_size=-1)

    def test_subscribe_validation(self):
        bus = EB.EventBus(history_size=0)
        with self.assertRaises(ValueError):
            bus.subscribe("", lambda ev: None)
        with self.assertRaises(TypeError):
            bus.subscribe("*", "not-callable")
        with self.assertRaises(ValueError):
            bus.subscribe("*", lambda ev: None, replay=-1)


if __name__ == "__main__":
    unittest.main(verbosity=2)

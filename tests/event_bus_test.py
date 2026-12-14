# -*- coding: utf-8 -*-
"""L10 全局事件总线契约回归（asyncio，纯标准库，离线）。

运行：
    python -m unittest tests.event_bus_test -v

覆盖契约：
  · 一个事件广播给所有匹配订阅者，不被第一个消费者独占；
  · 按 session 过滤（字符串 / 集合），且与 kind 条件同时生效；
  · seq 单调、无重复，10 个发布者并发不丢事件；
  · 慢消费者触发丢弃时计数准确，且每条丢弃产出一条 BusDropEvent；
  · 丢弃诊断不污染主事件流，诊断回调异常被隔离；
  · 关闭时未处理事件有明确去处（leftovers / aclose 分类报告）；
  · publish_sync 在循环启动前缓存、循环启动后灌入，跨线程发布安全；
  · 契约要求的 7 类事件语义全部可透传；
  · 未知 kind 不拒绝但计数 + warning（每个 kind 只告警首次一条）；
  · deferred 丢弃账本同时给 total（永不清零）与 since_start（start() 归零）；
  · aclose() 后重启是「运维重置」：订阅与积压都不复活。

与 ``tests/test_event_bus.py`` 的分工（两套测同一模块，必须说清）
--------------------------------------------------------------
- ``test_event_bus.py``（19 例，**已登记进 run_quick**）：模块 C 的存量契约——
  扇出/通配/退订、handler 异常隔离、两种丢弃策略、replay、信封原样透传、
  ``StdoutEventSink``；与 ``event_bus_backpressure_test.py`` 互补。
- 本文件（20 例，**未登记**）：L10 线的**增量**契约——session 过滤、丢弃诊断
  通道、aclose 遗留账本、publish_sync 四态、未知 kind 去重、deferred 双口径、
  重启语义、按订阅容量覆盖；以及入口层丢弃记账（``drop_oldest`` 挤掉的旧事件
  必须进账、``coalesce_same_kind`` 在入口层显式退化为 ``drop_newest``）和
  「循环内 ``publish_sync`` 不死锁」。
- **run_quick 只能登记其中一套**（当前是 ``test_event_bus.py``）。两套同时登记
  等于「同一件事两个值」，漂移时回归网会自相矛盾；本文件的
  ``SuiteRegistrationTestCase`` 就是钉这条的。合并或替换登记由集成 owner 决定：
  推荐把本文件的增量用例并入存量套件，只留一个入口。
"""
import asyncio
import os
import shutil
import sys
import tempfile
import threading
import unittest

# 数据根隔离：被测模块当前不落盘，也避免误写真实 data/
_DATA_ROOT = tempfile.mkdtemp(prefix="xlly-eventbus-contract-")
os.environ["XLLY_DATA"] = _DATA_ROOT

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.core import event_bus as EB  # noqa: E402


def tearDownModule():
    """清理本文件创建的临时数据根，避免长期残留。"""
    shutil.rmtree(_DATA_ROOT, ignore_errors=True)


def make_token(session_id="s-1", i=0, *, task_id="t-1", parent_id="p-1"):
    """构造一条带完整信封字段的 token 增量事件。"""
    return EB.TokenEvent(
        session_id=session_id,
        task_id=task_id,
        parent_id=parent_id,
        ts=1000.0 + i,
        payload={"text": str(i), "i": i},
    )


class EventBusContractTestCase(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self.bus = EB.EventBus(
            max_inbound=1024,
            max_queue=512,
            history_size=0,
        )
        self.bus.start()

    async def asyncTearDown(self):
        await self.bus.aclose()

    # ── 广播 ────────────────────────────────────────────────────
    async def test_broadcast_reaches_every_matching_subscriber(self):
        all_a, all_b, token_only = [], [], []
        self.bus.subscribe("*", all_a.append)
        self.bus.subscribe("*", all_b.append)
        self.bus.subscribe("token", token_only.append)

        for i in range(5):
            self.bus.publish_sync(make_token(i=i))
        self.bus.publish_sync(EB.ToolCallEvent(session_id="s-1",
                                               payload={"tool": "x"}))
        self.assertTrue(await self.bus.drain(2.0))

        self.assertEqual(len(all_a), 6)
        self.assertEqual(len(all_b), 6)
        self.assertEqual(len(token_only), 5)
        self.assertEqual([id(e) for e in all_a], [id(e) for e in all_b])

    # ── session 过滤 ────────────────────────────────────────────
    async def test_session_filter_is_applied_with_kind_and_wildcard(self):
        s1, s2_s3, wild, token_s2 = [], [], [], []
        self.bus.subscribe("*", s1.append, session_id="s1")
        self.bus.subscribe("*", s2_s3.append, session_id=["s2", "s3"])
        self.bus.subscribe("*", wild.append)
        self.bus.subscribe("token", token_s2.append, session_id="s2")

        for sid in ("s1", "s2", "s3", "s4"):
            self.bus.publish_sync(make_token(session_id=sid, i=0))
        self.bus.publish_sync(EB.ToolCallEvent(
            session_id="s2", payload={"phase": "start"}))
        self.assertTrue(await self.bus.drain(2.0))

        self.assertEqual([e.session_id for e in s1], ["s1"])
        self.assertEqual([e.session_id for e in s2_s3], ["s2", "s3", "s2"])
        self.assertEqual(len(wild), 5)
        # kind 与 session 必须同时满足：s2 的 tool_call 不投给 token_s2
        self.assertEqual([e.session_id for e in token_s2], ["s2"])
        self.assertEqual(self.bus.stats()["subscribers"], 4)

    # ── 并发发布 / 序号 ─────────────────────────────────────────
    async def test_ten_concurrent_publishers_have_unique_monotonic_seq(self):
        got = []
        self.bus.subscribe("*", got.append)

        async def publisher(tag):
            for i in range(20):
                self.bus.publish_sync(make_token(session_id=tag, i=i))
                await asyncio.sleep(0)

        await asyncio.gather(*[publisher("p%d" % k) for k in range(10)])
        self.assertTrue(await self.bus.drain(5.0))

        self.assertEqual(len(got), 200)
        seqs = [e.seq for e in got]
        self.assertEqual(seqs, list(range(1, 201)))
        self.assertEqual(len(set(seqs)), 200)
        self.assertEqual(len({e.session_id for e in got}), 10)
        stats = self.bus.stats()
        self.assertEqual(stats["published"], 200)
        self.assertEqual(stats["dropped"], 0)

    # ── 慢消费者 / 丢弃事件 ─────────────────────────────────────
    async def test_slow_consumer_drop_is_counted_and_emits_drop_event(self):
        bus = EB.EventBus(max_inbound=64, max_queue=1,
                          policy="drop_newest", history_size=0)
        bus.start()
        received, notices, other_session = [], [], []
        gate, entered = asyncio.Event(), asyncio.Event()

        async def slow(ev):
            received.append(ev)
            entered.set()
            await gate.wait()

        token = bus.subscribe("token", slow)
        bus.subscribe_drops(notices.append)
        bus.subscribe_drops(other_session.append, session_id="other")

        bus.publish_sync(make_token(i=0))
        await asyncio.wait_for(entered.wait(), 2.0)
        for i in range(1, 6):
            bus.publish_sync(make_token(i=i))
            await asyncio.sleep(0)
        await asyncio.sleep(0)

        # e0 在 handler 中，e1 入队，e2..e5 被 drop_newest 拒绝
        self.assertEqual(bus.dropped_for(token), 4)
        self.assertEqual(bus.stats()["drop_events_emitted"], 4)
        self.assertEqual(len(notices), 4)
        self.assertEqual(other_session, [])
        self.assertEqual([n.kind for n in notices], ["bus_drop"] * 4)
        self.assertEqual([n.seq for n in notices], [1, 2, 3, 4])
        self.assertEqual([n.payload["dropped_seq"] for n in notices],
                         [3, 4, 5, 6])
        self.assertEqual([n.payload["total"] for n in notices], [1, 2, 3, 4])
        self.assertTrue(all(n.payload["dropped_kind"] == "token" for n in notices))
        self.assertTrue(all(n.payload["token"] == token for n in notices))
        self.assertTrue(all(n.session_id == "s-1" for n in notices))

        # 诊断事件不进主事件流，也不进主事件流的丢弃账本
        self.assertTrue(all(e.kind == "token" for e in received))
        self.assertNotIn("bus_drop", bus.stats()["dropped_by_kind"])

        gate.set()
        self.assertTrue(await bus.drain(2.0))
        await bus.aclose()

    async def test_drop_diagnostic_callback_error_is_isolated(self):
        bus = EB.EventBus(max_inbound=8, max_queue=1,
                          policy="drop_newest", history_size=0)
        bus.start()
        gate, entered = asyncio.Event(), asyncio.Event()

        def broken_observer(_ev):
            raise ValueError("observer down")

        async def slow(_ev):
            entered.set()
            await gate.wait()

        bus.subscribe_drops(broken_observer)
        bus.subscribe("token", slow)

        bus.publish_sync(make_token(i=0))
        await asyncio.wait_for(entered.wait(), 2.0)
        bus.publish_sync(make_token(i=1))       # 入队
        await asyncio.sleep(0)
        bus.publish_sync(make_token(i=2))       # 队列满 -> 丢弃
        await asyncio.sleep(0)

        stats = bus.stats()
        self.assertEqual(stats["dropped"], 1)
        self.assertEqual(stats["drop_events_emitted"], 1)
        self.assertEqual(stats["drop_notice_errors"], 1)

        gate.set()
        self.assertTrue(await bus.drain(2.0))
        await bus.aclose()

    # ── 关闭语义 ────────────────────────────────────────────────
    async def test_shutdown_leftovers_are_explicit_not_silent(self):
        bus = EB.EventBus(max_inbound=64, max_queue=8, history_size=0)
        bus.start()
        gate, entered = asyncio.Event(), asyncio.Event()

        async def slow(_ev):
            entered.set()
            await gate.wait()

        bus.subscribe("token", slow)
        published = [make_token(i=i) for i in range(5)]
        for ev in published:
            bus.publish_sync(ev)
        await asyncio.wait_for(entered.wait(), 2.0)

        report = await bus.aclose()
        self.assertEqual(report["total"], 5)
        self.assertEqual(report["inflight"], 1)
        self.assertEqual(report["queued"], 4)
        self.assertEqual(len(bus.leftovers()), 5)
        self.assertEqual([id(e) for e in bus.leftovers()],
                         [id(e) for e in published])
        self.assertEqual(bus.leftover_reasons(),
                         ("inflight", "queued", "queued", "queued", "queued"))
        ledger = bus.drop_stats()
        self.assertEqual(ledger["shutdown_discarded"], 5)
        self.assertEqual(ledger["shutdown_by_kind"], {"token": 5})
        self.assertEqual(bus.stats()["leftovers"], 5)

        # 重复关闭不重复记账
        again = await bus.aclose()
        self.assertEqual(again["total"], 5)
        self.assertEqual(len(bus.leftovers()), 5)

    # ── 契约事件类型 ────────────────────────────────────────────
    async def test_required_event_kinds_survive_the_bus(self):
        got = []
        self.bus.subscribe("*", got.append)
        events = [
            EB.TokenEvent(session_id="s", payload={"text": "hi"}),
            EB.ToolCallEvent(session_id="s",
                             payload={"phase": "start", "tool": "run_shell"}),
            EB.ToolCallEvent(session_id="s",
                             payload={"phase": "end", "ok": True}),
            EB.ApprovalRequestEvent(session_id="s",
                                    payload={"action": "write_file"}),
            EB.SessionStateEvent(session_id="s", payload={"state": "running"}),
            EB.Event(kind="error", session_id="s", payload={"message": "boom"}),
            EB.Event(kind="session_end", session_id="s",
                     payload={"reason": "done"}),
        ]
        self.assertEqual(len(EB.REQUIRED_EVENTS), 7)
        for ev in events:
            self.bus.publish_sync(ev)
        self.assertTrue(await self.bus.drain(2.0))

        self.assertEqual(
            [e.kind for e in got],
            ["token", "tool_call", "tool_call", "approval_request",
             "session_state", "error", "session_end"],
        )
        self.assertEqual([e.seq for e in got], list(range(1, 8)))
        self.assertTrue(all(e.session_id == "s" for e in got))
        self.assertTrue(all(e.task_id is None for e in got))
        self.assertTrue(all(e.parent_id is None for e in got))

    # ── kind 契约 / 容量 ────────────────────────────────────────
    async def test_unknown_kind_is_counted_and_warned(self):
        logs = []
        bus = EB.EventBus(history_size=0, log_hook=logs.append)
        bus.start()
        try:
            got = []
            bus.subscribe("*", got.append)
            self.assertTrue(EB.validate_kind("tool_call"))
            self.assertFalse(EB.validate_kind("tool-call"))
            await bus.publish(EB.Event(kind="tool-call", session_id="s"))
            self.assertTrue(await bus.drain(2.0))
            # 不拒绝发布（自定义 kind 仍可用），但必须可观测
            self.assertEqual(len(got), 1)
            self.assertEqual(bus.stats()["unknown_kinds"], {"tool-call": 1})
            self.assertTrue(any("未知事件 kind" in line for line in logs))
        finally:
            await bus.aclose()

    async def test_unknown_kind_warns_once_but_counts_every_time(self):
        """同一拼错 kind 连发 50 次：计数 50 次累加，warning 只打首次一条。

        20 个会话并发时，同一条拼写错误会跟着 token 把日志刷满，最后人只能
        关掉日志——那就等于又回到静默。因此警告必须**按 kind 去重**。
        """
        logs = []
        bus = EB.EventBus(history_size=0, log_hook=logs.append)
        bus.start()
        try:
            for _ in range(50):
                await bus.publish(EB.Event(kind="x", session_id="s"))
            self.assertEqual(bus.stats()["unknown_kinds"], {"x": 50})
            warnings = [ln for ln in logs if "未知事件 kind" in ln]
            self.assertEqual(len(warnings), 1)
            self.assertIn("后续同类只计数不再告警", warnings[0])
        finally:
            await bus.aclose()

    async def test_per_subscription_queue_capacity_overrides_default(self):
        self.bus.subscribe("*", lambda ev: None, max_queue=7)
        self.bus.subscribe("token", lambda ev: None)
        capacities = {
            s["kind"]: s["capacity"]
            for s in self.bus.stats()["subscriptions"]
        }
        self.assertEqual(capacities["*"], 7)
        self.assertEqual(capacities["token"], 512)
        with self.assertRaises(ValueError):
            self.bus.subscribe("*", lambda ev: None, max_queue=0)

    # ── 跨线程发布 ──────────────────────────────────────────────
    async def test_publish_sync_from_worker_thread_is_safe(self):
        got, failures = [], []
        self.bus.subscribe("*", got.append)

        def worker():
            for i in range(25):
                try:
                    if not self.bus.publish_sync(
                            make_token(session_id="thr", i=i)):
                        failures.append(i)
                except Exception as exc:       # pragma: no cover - 失败即断言
                    failures.append(exc)

        thread = threading.Thread(target=worker, name="eventbus-publisher")
        thread.start()
        thread.join(5.0)
        self.assertFalse(thread.is_alive())
        await asyncio.sleep(0)
        self.assertTrue(await self.bus.drain(5.0))

        self.assertEqual(failures, [])
        self.assertEqual(len(got), 25)
        self.assertEqual([e.payload["i"] for e in got], list(range(25)))
        self.assertEqual([e.seq for e in got], list(range(1, 26)))


class EventBusSyncContextTestCase(unittest.TestCase):
    """非 async 代码路径：循环启动前缓存、关闭后拒绝、诊断回调必须同步。"""

    def test_publish_before_loop_is_deferred_then_flushed(self):
        bus = EB.EventBus(history_size=0)
        ev = make_token(session_id="boot", i=7)
        self.assertTrue(bus.publish_sync(ev))
        self.assertEqual(bus.stats()["deferred"], 1)

        got = []

        async def scenario():
            bus.subscribe("*", got.append)
            bus.start()
            self.assertTrue(await bus.drain(2.0))
            await bus.aclose()

        asyncio.run(scenario())
        self.assertEqual(len(got), 1)
        self.assertIs(got[0], ev)
        self.assertEqual(got[0].seq, 1)
        self.assertEqual(bus.stats()["deferred"], 0)

    def test_deferred_dropped_is_queryable_after_start(self):
        """启动前缓冲溢出只计数；start() 之后该计数仍可查询（不是丢了就查不到）。"""
        bus = EB.EventBus(max_inbound=2, max_queue=4, history_size=0)
        self.assertTrue(bus.publish_sync(make_token(i=0)))
        self.assertTrue(bus.publish_sync(make_token(i=1)))
        self.assertFalse(bus.publish_sync(make_token(i=2)))
        self.assertEqual(bus.stats()["deferred_dropped"], 1)
        self.assertEqual(bus.drop_stats()["deferred_dropped"], 1)

        got = []

        async def scenario():
            bus.subscribe("*", got.append)
            bus.start()
            # 启动后仍能读到启动前的累计值
            self.assertEqual(bus.stats()["deferred_dropped"], 1)
            self.assertTrue(await bus.drain(2.0))
            await bus.aclose()

        asyncio.run(scenario())
        self.assertEqual([e.payload["i"] for e in got], [0, 1])
        self.assertEqual(bus.stats()["deferred_dropped"], 1)

    def test_restart_semantics_and_deferred_counters(self):
        """重启 = 运维重置：订阅/积压都不复活的，两个 deferred 口径各自归位。

        **为什么预启动发布写在 ``asyncio.run`` 之外**：``publish_sync`` 是四态
        分派，只要当前有运行中的循环且总线尚未绑定循环，它就走「立即入队」而
        不是「循环未启动缓冲」，``deferred_dropped`` 根本不会动。我第一版自查
        脚本就把这三行写在 ``async def`` 里，结果三次全 True、deferred 为 0，
        差点把「分支没被执行」读成「功能正常」——读数先怀疑工具，这是留档。
        """
        bus = EB.EventBus(max_inbound=2, max_queue=8, history_size=0)
        self.assertTrue(bus.publish_sync(make_token(i=0)))
        self.assertTrue(bus.publish_sync(make_token(i=1)))
        self.assertFalse(bus.publish_sync(make_token(i=2)))   # 缓冲溢出
        st = bus.stats()
        self.assertEqual(st["deferred_dropped_total"], 1)
        self.assertEqual(st["deferred_dropped_since_start"], 1)
        self.assertEqual(st["deferred_dropped"], 1)           # total 的别名

        round1 = []

        async def scenario():
            # ── 第一轮 ──────────────────────────────────────────
            bus.start()
            self.assertEqual(bus.stats()["deferred_dropped_since_start"], 0)
            self.assertEqual(bus.stats()["deferred_dropped_total"], 1)
            token1 = bus.subscribe("*", round1.append)
            self.assertTrue(await bus.drain(2.0))
            self.assertEqual([e.payload["i"] for e in round1], [0, 1])
            await bus.aclose()

            # ── 第二轮：同一事件循环内重启 ──────────────────────
            bus.start()
            st2 = bus.stats()
            # ② `_pending` 已被 aclose 清空：旧积压不会在新一轮被冲成 deferred
            self.assertEqual(st2["deferred"], 0)
            self.assertEqual(st2["deferred_dropped_since_start"], 0)
            self.assertEqual(st2["deferred_dropped_total"], 1)
            self.assertEqual(st2["deferred_dropped"], 1)
            self.assertEqual(
                bus.drop_stats()["deferred_dropped_since_start"], 0)
            self.assertEqual(bus.drop_stats()["deferred_dropped_total"], 1)

            # ① 订阅者不保留：已销毁的消费者不会收到新事件，旧 token 也不复活
            self.assertEqual(st2["subscribers"], 0)
            self.assertEqual(st2["subscriptions"], [])
            await bus.publish(make_token(i=9))
            self.assertTrue(await bus.drain(2.0))
            self.assertEqual(len(round1), 2)          # 没有多收到第 3 条
            self.assertFalse(bus.unsubscribe(token1))

            # 重新订阅才收得到；token 只增不复用
            round2 = []
            token2 = bus.subscribe("*", round2.append)
            self.assertGreater(token2, token1)
            await bus.publish(make_token(i=10))
            self.assertTrue(await bus.drain(2.0))
            self.assertEqual([e.payload["i"] for e in round2], [10])
            await bus.aclose()

        asyncio.run(scenario())

    def test_publish_sync_after_close_raises(self):
        bus = EB.EventBus(history_size=0)

        async def scenario():
            await bus.aclose()

        asyncio.run(scenario())
        with self.assertRaises(RuntimeError):
            bus.publish_sync(make_token())

    def test_subscribe_drops_rejects_async_handler(self):
        bus = EB.EventBus(history_size=0)

        async def observer(_ev):
            pass

        with self.assertRaises(TypeError):
            bus.subscribe_drops(observer)
        bus.unsubscribe(0)


class EventBusIngressAccountingTestCase(unittest.IsolatedAsyncioTestCase):
    """入口队列满时的「谁被丢、丢了算谁的」必须可对账。

    入口队列是全体订阅者共享的单一队列。``drop_oldest`` 挤掉的是**旧事件**，
    这一条最容易在拆模块时被漏记：发布方以为自己成功了（``published`` 累加），
    被挤掉的事件却既没进 ``dropped`` 也没进 ``inbound_dropped``，账本上凭空
    少一条。这里的断言把 ``published == delivered + inbound_dropped`` 钉死。
    """

    async def test_inbound_drop_oldest_books_the_evicted_event(self):
        bus = EB.EventBus(max_inbound=2, max_queue=8,
                          policy="drop_oldest", history_size=0)
        bus.start()
        got, notices = [], []
        bus.subscribe("*", got.append)
        bus.subscribe_drops(notices.append)
        # 中间不 await：_dispatch 没机会跑，入口队列必然溢出。
        for i in range(5):
            self.assertTrue(bus.publish_nowait(make_token(i=i)))
        self.assertTrue(await bus.drain(2.0))

        st = bus.stats()
        self.assertEqual([e.payload["i"] for e in got], [3, 4])
        self.assertEqual(st["published"], 5)
        self.assertEqual(st["inbound_dropped"], 3)
        self.assertEqual(st["dropped"], 0)
        self.assertEqual(st["published"],
                         len(got) + st["inbound_dropped"],
                         "入口挤掉旧事件却没记账：published 对不上投递+丢弃")
        self.assertEqual(
            [n.payload["reason"] for n in notices], ["drop_oldest"] * 3)
        self.assertEqual(
            sorted(n.payload["dropped_seq"] for n in notices), [1, 2, 3])
        self.assertEqual({n.payload["token"] for n in notices}, {None})
        await bus.aclose()

    async def test_inbound_coalesce_degrades_to_drop_newest(self):
        """入口层没有「同一订阅者的同键积压」，合并策略必须显式退化为丢新。"""
        bus = EB.EventBus(max_inbound=2, max_queue=8,
                          policy="coalesce_same_kind", history_size=0)
        bus.start()
        got, notices = [], []
        bus.subscribe("*", got.append)
        bus.subscribe_drops(notices.append)
        for i in range(4):
            bus.publish_nowait(make_token(i=i))
        self.assertTrue(await bus.drain(2.0))

        st = bus.stats()
        self.assertEqual([e.payload["i"] for e in got], [0, 1])
        self.assertEqual(st["inbound_dropped"], 2)
        self.assertEqual(
            [n.payload["reason"] for n in notices],
            ["drop_newest", "drop_newest"])
        await bus.aclose()

    async def test_publish_sync_inside_running_loop_does_not_deadlock(self):
        """循环内调用 publish_sync 必须同步返回，不能等自己被调度。"""
        bus = EB.EventBus(history_size=0)
        bus.start()
        got = []
        bus.subscribe("*", got.append)

        async def scenario():
            for i in range(20):
                self.assertTrue(bus.publish_sync(make_token(i=i)))
            return "returned"

        self.assertEqual(
            await asyncio.wait_for(scenario(), 2.0), "returned")
        self.assertTrue(await bus.drain(2.0))
        self.assertEqual([e.payload["i"] for e in got], list(range(20)))
        self.assertEqual([e.seq for e in got], list(range(1, 21)))
        await bus.aclose()


class SuiteRegistrationTestCase(unittest.TestCase):
    """钉住「同一模块只准有一套测试进 run_quick」这条纪律。

    两套同时登记时，同一条契约会出现两个读数；一旦其中一边忘了跟改，回归网
    会自相矛盾——那时最难查的不是 bug，是「到底哪个值算数」。当前 run_quick
    登记的是 ``test_event_bus.py``，本文件不重复登记。

    断言必须是「**恰好一套**」而不是「至多一套」：``<=1`` 把「两套都没登记」
    也判绿，于是删掉唯一入口后回归网静默漏测，门禁还显示通过。

    方法名沿用历史 ``..._at_most_one_...``：``tests/run_quick.py`` 的注释按
    这个名字交叉引用，改名会让那份说明指向不存在的用例；名字里的「至多」只
    描述历史判据，**当前判据是恰好一套**，以本方法的断言为准。
    """

    def test_run_quick_registers_at_most_one_bus_suite(self):
        path = os.path.join(ROOT, "tests", "run_quick.py")
        with open(path, "r", encoding="utf-8") as fh:
            src = fh.read()
        registered = {
            name for name in ("test_event_bus.py", "event_bus_test.py")
            if '("%s"' % name in src
        }
        self.assertEqual(
            len(registered), 1,
            "run_quick 必须恰好登记一套事件总线套件，当前登记了 %s"
            % sorted(registered))


if __name__ == "__main__":
    unittest.main(verbosity=2)

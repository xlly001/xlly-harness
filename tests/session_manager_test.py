# -*- coding: utf-8 -*-
"""L12 · 多会话隔离调度器的验收套件（``core/session_manager.py``）。

与既有的 ``tests/test_session_manager.py`` 的分工：

- 旧套件测「持久化 / 快照 / fencing / 回收」这一面；
- 本套件只钉本批任务书的四条硬要求，每条都配**可失败**的判据：

1. **等待审批是协程级挂起**：阻塞会话仍在等审批时，其余 8 个会话必须在
   200ms 内全部跑完。用真实墙钟断言，不用 ``sleep`` 猜。
2. **上下文隔离可验证**：两个会话读同一份初始上下文，各自改写互不可见；
   并额外做一次「共享可变默认值」的负向对照 —— 如果真的共享，同一条
   「不可见」断言必须判假。负向对照用来证明正向断言不是恒真的。
3. **状态迁移显式化**：非法迁移（如 ``IDLE -> DONE``）必须抛
   ``IllegalTransitionError``，且失败后状态保持原样（不静默改一半）。
4. **优雅关闭 / 查询 / 全局快照**：关停后所有会话收敛、无悬挂 task、
   快照可读；``state_of`` 与 ``global_snapshot`` 可被监控侧直接消费。

三审追加（2026-11-10，三条回归/对账判据）：

5. ``Session.set_state`` 自身校验（不是只有 manager 校验）：复现序列
   ``spawn -> DONE -> set_state(PAUSED) -> set_state(RUNNING)`` 必须抛错且
   状态不动，虚拟的「幽灵 running」不再产生。
6. ``global_snapshot()["inconsistencies"]`` 必须点名「state=running 但任务
   已结束」的会话 id，并恰好记一条 WARNING（机器可判定的绕过形态）。
7. 两轴终态各留一个唯一源，UI 那份抄写（``monitor_v2.TERMINAL_STATES``）
   用对账用例钉住，允许抄写、不许漂移。

四审追加（2026-11-10，取消终态与访问控制）：

8. **取消是终态**：``session_cancelled`` 事件的 ``state`` 仍是 ``paused``、
   ``view`` 是 ``cancelled``（两者不同是设计），``resumable`` 为 ``False``；
   取消标记是独立布尔 ``cursor["cancelled"] is True``，``cursor["resume"]``
   归 ``None``（不承载字符串哨兵）；所有恢复入口必须抛
   ``SessionCancelledError``，不改状态、不发事件。
9. **原始写入口的访问控制**：全包扫描 ``_set_state_sync(``，命中集合必须恰好
   等于白名单（``set_state`` + ``request_approval`` 两处 + ``_apply_state``）。
10. **暂停门顺序**：``pause`` 先迁移后 ``gate.clear()``；对 ``DONE`` 调
    ``pause`` 抛 ``IllegalTransitionError`` 且门保持 ``is_set()``。

运行（在 ``xlly-harness`` 下）::

    python -m compileall -q xlly_harness
    python -m unittest tests.session_manager_test -v

隔离纪律：``XLLY_DATA`` 在 import ``xlly_harness`` 之前就指向临时根，
每个用例再把自己的快照目录收窄到独立临时目录，结束后删除。

国际化：本文件是测试代码，不新增任何用户可见文案，无多语言 key 变更。
"""
import asyncio
import atexit
import json
import logging
import os
import shutil
import sys
import tempfile
import time
import unittest

# 必须在 import xlly_harness 之前设置，避免默认快照路径落到真实 data/。
_TEST_DATA = tempfile.mkdtemp(prefix="xlly-sm-l12-root-")
atexit.register(shutil.rmtree, _TEST_DATA, True)
os.environ["XLLY_DATA"] = _TEST_DATA

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from xlly_harness.core.session_manager import (  # noqa: E402
    IllegalTransitionError,
    SCHEDULER_STATES,
    SessionCancelledError,
    SessionManager,
    SessionState,
    can_transition,
    load_snapshot,
    validate_transition,
)


async def _wait_until(pred, timeout=3.0, interval=0.005):
    """轮询直到条件成立；只等真实异步状态，不做固定 sleep 猜测。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        await asyncio.sleep(interval)
    return bool(pred())


class _EmptyCatalog:
    """空工具目录：只验证状态守卫的用例用它，避免加载真实 registry。"""

    loaded = True
    load_error = ""

    def ensure_loaded(self):
        return self

    def count(self):
        return 0

    def names(self):
        return []

    def has(self, name):
        return False

    def resolve(self, name):
        raise AssertionError("本用例不执行工具：%s" % name)


class _SharingSession:
    """负向对照用的「坏会话」：直接持有调用方 dict，模拟共享可变默认值。

    它不是产品代码，只用来证明隔离断言可失败 —— 如果两个对象共享同一个
    ``context`` 引用，那么「A 改了 B 不可见」这条断言就应当判假。
    """

    def __init__(self, context):
        self.context = context


def _visible(writer_ctx, reader_ctx, token):
    """写一个 token 后，检查它对 reader 是否可见。返回 True 表示发生了泄漏。"""
    writer_ctx["profile"]["tags"].append(token)
    return token in reader_ctx["profile"]["tags"]


class SessionManagerTestBase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="xlly-sm-l12-case-")
        self.logs = []
        self.mgr = SessionManager(
            snapshot_dir=self.tmpdir,
            approval_timeout=30.0,
            progress_interval=0.05,
            log=self.logs.append,
        )
        await self.mgr.__aenter__()

    async def asyncTearDown(self):
        await self.mgr.shutdown()
        await self.mgr.__aexit__(None, None, None)
        shutil.rmtree(self.tmpdir, ignore_errors=True)


class ApprovalDoesNotBlockOthersTest(SessionManagerTestBase):
    """判据 1：审批挂起只作用于本会话的协程，不拖慢其它会话。"""

    async def test_blocked_approval_does_not_delay_other_sessions(self):
        fast_done = {}
        blocked_start = time.monotonic()

        async def blocked_runner(session):
            approved = await session.request_approval(
                "shell.exec", {"cmd": "rm -rf /tmp/x"}, timeout=10.0)
            return {"ok": True, "approved": approved}

        async def fast_runner(session):
            await asyncio.sleep(0.02)
            fast_done[session.session_id] = time.monotonic() - blocked_start
            return {"ok": True}

        self.mgr.create_session("blocked")
        self.mgr.spawn("blocked", blocked_runner)
        self.assertTrue(await _wait_until(
            lambda: self.mgr.get("blocked").state is SessionState.WAITING_APPROVAL),
            "阻塞会话必须真正进入 waiting_approval")

        # —— 关键测量：阻塞会话仍在等审批时，另外 8 个会话的完成耗时 ——
        started = time.monotonic()
        names = ["fast-%02d" % i for i in range(8)]
        for sid in names:
            self.mgr.create_session(sid)
            self.mgr.spawn(sid, fast_runner)
        for sid in names:
            self.assertTrue(await self.mgr.join(sid, 2), sid)
        elapsed = time.monotonic() - started

        for sid in names:
            self.assertEqual(self.mgr.get(sid).state, SessionState.DONE)
        self.assertLess(elapsed, 0.2,
                        "其余会话被审批阻塞拖慢了：%.3fs（阈值 0.2s）" % elapsed)

        # 反向证据：此刻阻塞会话仍未完成，说明 0.2s 内完成的是一组真实并发，
        # 而不是「大家都还没开始跑」。
        blocked = self.mgr.get("blocked")
        self.assertEqual(blocked.state, SessionState.WAITING_APPROVAL)
        self.assertFalse(blocked.task.done())
        self.assertEqual(self.mgr.state_of("blocked"), "waiting_approval")
        self.assertEqual(len(self.mgr.waiting_approvals()), 1)
        # [2026-11-13 修·计时断言] 原为 `fast_snapshot_time >= 0.02`：它测的是
        # `asyncio.sleep(0.02)` 在事件循环里的实际耗时下界，属于**调度器实现细节**，
        # 不是本用例的行为判据 —— Windows 上实测得 0.016（select 轮询精度不保证
        # "睡得比要求更久"），于是稳定偶发失败。行为判据是：8 个 fast 会话都真的
        # 跑完了自己那段 await（各自 elapsed > 0），且此刻阻塞会话仍未完成
        # （上面 191-194 已断言它是 WAITING_APPROVAL 且 task 未 done）。
        self.assertEqual(len(fast_done), len(names), sorted(fast_done))
        for sid in names:
            self.assertGreater(fast_done[sid], 0.0, sid)

        # 批准后阻塞会话收敛为 DONE，证明挂起是可恢复的、不是死等。
        self.assertTrue(self.mgr.resolve_approval("blocked", True))
        self.assertTrue(await self.mgr.join("blocked", 3))
        self.assertEqual(self.mgr.get("blocked").state, SessionState.DONE)
        self.assertTrue(self.mgr.get("blocked").result["approved"])


class ContextIsolationTest(SessionManagerTestBase):
    """判据 2：上下文深拷贝隔离 + 共享默认值的负向对照。"""

    async def test_two_sessions_reading_same_seed_are_mutually_invisible(self):
        seed = {"profile": {"tags": ["seed"], "count": 0}, "notes": []}
        a = self.mgr.create_session("iso-a", context=seed)
        b = self.mgr.create_session("iso-b", context=seed)

        # 物理层：顶层与嵌套都不许共享引用。
        self.assertIsNot(a.context, b.context)
        self.assertIsNot(a.context, seed)
        self.assertIsNot(a.context["profile"], b.context["profile"])
        self.assertIsNot(a.context["profile"], seed["profile"])

        # 正向外键：A 改写后 B 与调用方都不可见。
        self.assertFalse(_visible(a.context, b.context, "a-only"))
        a.context["profile"]["count"] += 1
        a.context["notes"].append("from-a")

        self.assertEqual(b.context["profile"], {"tags": ["seed"], "count": 0})
        self.assertEqual(b.context["notes"], [])
        self.assertEqual(seed["profile"], {"tags": ["seed"], "count": 0})
        self.assertEqual(seed["notes"], [])

        # 双向隔离：调用方在会话创建后再改 seed，也不得回灌进会话。
        seed["profile"]["tags"].append("caller-only")
        seed["profile"]["count"] = 999
        self.assertEqual(a.context["profile"], {"tags": ["seed", "a-only"],
                                                "count": 1})
        self.assertEqual(b.context["profile"], {"tags": ["seed"], "count": 0})

    def test_negative_control_shared_default_would_fail_the_same_assertion(self):
        """负向对照：真的共享时，上一条「不可见」断言必须判假。

        这条用例不测产品行为，它证明的是**判据本身有效** —— 如果两个对象
        共享同一份可变默认值，``_visible`` 会返回 True，正向断言就站不住。
        """
        shared = {"profile": {"tags": []}}
        bad_a = _SharingSession(shared)
        bad_b = _SharingSession(shared)

        self.assertTrue(_visible(bad_a.context, bad_b.context, "leak"),
                        "共享可变默认值必须被检出；否则隔离断言是恒真的")

        # 同一个探针放到真实 Session 上必须判假：两种结果不同，判据才可区分。
        seed = {"profile": {"tags": []}}
        real_a = self.mgr.create_session("neg-a", context=seed)
        real_b = self.mgr.create_session("neg-b", context=seed)
        self.assertFalse(_visible(real_a.context, real_b.context, "probe"))


class ExplicitStateMachineTest(SessionManagerTestBase):
    """判据 3：迁移必须显式；非法迁移抛错且不留下半截状态。"""

    async def test_transition_table_rejects_illegal_edges(self):
        self.assertEqual(SCHEDULER_STATES,
                         ("pending", "running", "waiting_approval",
                          "done", "failed", "cancelled"))
        self.assertTrue(can_transition(SessionState.IDLE, SessionState.RUNNING))
        self.assertTrue(can_transition(SessionState.WAITING_APPROVAL,
                                       SessionState.DONE))
        # superagent_runtime 的节点边界暂停：PAUSED 期间 runner 仍可能收尾。
        self.assertTrue(can_transition(SessionState.PAUSED, SessionState.DONE))
        self.assertTrue(can_transition(SessionState.PAUSED, SessionState.FAILED))
        self.assertFalse(can_transition(SessionState.IDLE, SessionState.DONE))
        self.assertFalse(can_transition(SessionState.FAILED, SessionState.DONE))

        with self.assertRaises(IllegalTransitionError) as ctx:
            validate_transition(SessionState.IDLE, SessionState.DONE,
                                session_id="unit")
        self.assertEqual(ctx.exception.session_id, "unit")
        self.assertEqual(ctx.exception.prev_state, "idle")
        self.assertEqual(ctx.exception.new_state, "done")

        # 同态是显式空操作，不是非法迁移（spawn 与 _run_once 都会重复置 RUNNING）。
        self.assertTrue(can_transition(SessionState.RUNNING, SessionState.RUNNING))

    async def test_set_state_raises_and_leaves_state_untouched(self):
        session = self.mgr.create_session("sm")
        before = session.state

        with self.assertRaises(IllegalTransitionError):
            await self.mgr.set_state("sm", SessionState.DONE)
        self.assertEqual(session.state, before, "非法迁移不得改状态")

        self.assertEqual(await self.mgr.set_state("sm", SessionState.RUNNING),
                         SessionState.RUNNING)
        self.assertEqual(await self.mgr.set_state("sm", SessionState.DONE),
                         SessionState.DONE)

        # DONE 只能回到 RUNNING（显式续跑），不能回跳到审批门。
        with self.assertRaises(IllegalTransitionError):
            await self.mgr.set_state("sm", SessionState.WAITING_APPROVAL)
        self.assertEqual(session.state, SessionState.DONE)

        # 字符串与枚举等价；未知状态显式报错。
        self.assertEqual(await self.mgr.set_state("sm", "running"),
                         SessionState.RUNNING)
        with self.assertRaises(IllegalTransitionError):
            await self.mgr.set_state("sm", "zombie")

        # 迁移成功会发事件，监控侧无需轮询。
        events = []
        while not session.event_queue.empty():
            events.append(session.event_queue.get_nowait())
        self.assertTrue(any(getattr(ev, "kind", "") == "session_state"
                            for ev in events))

    async def test_illegal_convergence_warning_is_externally_observable(self):
        """非法收敛的 warning 必须能被外部读到：logger record 恰好 +1。

        判据刻意不用「返回值」自证：``_try_transition`` 的 bool 只是给调用方
        分流用，真正要求的是**外部**（运维/测试/日志采集）能读到这条告警，
        且文本点名会话 id 与前后两个状态，便于事后定位。
        """
        records = []

        class _Sink(logging.Handler):
            def emit(self, record):
                records.append(record)

        logger = logging.getLogger("xlly.session_manager")
        sink = _Sink()
        logger.addHandler(sink)
        try:
            session = self.mgr.create_session("warn-probe")
            await self.mgr.set_state("warn-probe", SessionState.RUNNING)
            await self.mgr.set_state("warn-probe", SessionState.DONE)
            self.assertEqual(len(records), 0, "合法迁移不得产生告警")

            # DONE -> PAUSED 非法：走收敛分支，保留 DONE。
            self.assertFalse(self.mgr._try_transition(session,
                                                      SessionState.PAUSED))
            self.assertEqual(session.state, SessionState.DONE)
            self.assertEqual(len(records), 1, "非法收敛必须恰好 +1 条 record")
        finally:
            logger.removeHandler(sink)

        record = records[0]
        self.assertEqual(record.levelno, logging.WARNING)
        text = record.getMessage()
        self.assertIn("warn-probe", text)
        self.assertIn("done", text)
        self.assertIn("paused", text)

    async def test_cancelled_session_reports_cancelled_view(self):
        started = asyncio.Event()
        gate = asyncio.Event()

        async def runner(session):
            started.set()
            await gate.wait()
            return {"ok": True}

        session = self.mgr.create_session("to-cancel")
        self.mgr.spawn("to-cancel", runner)
        # 必须等协程真正开跑再取消：Task.cancel() 打在「尚未调度的 task」上时，
        # 协程体一行都不会执行，_guarded 的收敛分支自然也不会触发。
        self.assertTrue(await asyncio.wait_for(started.wait(), 2))
        self.assertEqual(self.mgr.state_of("to-cancel"), "running")
        session.task.cancel()
        self.assertTrue(await _wait_until(lambda: session.task.done()))
        self.assertTrue(await _wait_until(
            lambda: session.state is SessionState.PAUSED))
        # 取消标记是**独立布尔键**，不寄生在 ``resume`` 上：``resume`` 只承载
        # 恢复游标（dict/None），读方不必猜类型。
        self.assertIs(session.cursor.get("cancelled"), True,
                      "取消标记必须是独立布尔键")
        self.assertIsNone(session.cursor.get("resume"),
                          "取消时 resume 归 None，不得承载字符串哨兵")
        self.assertEqual(self.mgr.state_of("to-cancel"), "cancelled")

        # 取消语义（方案 a）：事件本身必须说清「这是取消」，消费方不该再靠
        # ``state == paused`` + 游标去二次推断。
        events = []
        while not session.event_queue.empty():
            events.append(session.event_queue.get_nowait())
        cancelled = [ev for ev in events
                     if getattr(ev, "kind", "") == "session_cancelled"]
        self.assertEqual(len(cancelled), 1, "取消必须恰好发一条 cancelled 事件")
        self.assertEqual(cancelled[0].session_id, "to-cancel")
        payload = cancelled[0].payload
        # ③ 机器态 / 视图态允许不同，这条必须钉住：将来有人「顺手统一」成
        # ``cancelled``，checkpoint 的恢复语义会跟着变，而那时没人记得这是
        # 有意的设计。
        self.assertEqual(payload["state"], "paused",
                         "机器态必须仍是调度器六态里的 paused")
        self.assertEqual(payload["view"], "cancelled",
                         "视图态必须是用户语义的 cancelled")
        self.assertEqual(payload["reason"], "cancelled")
        # ② ``resumable`` 用独立布尔表达「不可恢复」；``resume`` 字段保持原
        # 类型，不得出现字符串哨兵（否则下游会把它当游标解析）。
        self.assertIs(payload["resumable"], False, "取消事件必须声明不可恢复")
        self.assertNotIn("resume", payload,
                         "不得把字符串哨兵塞进 resume 字段（字段语义污染）")

    async def test_cancelled_session_refuses_every_resume_entry(self):
        """①：取消是终态 —— 所有恢复入口都必须拒绝，且不改状态、不发事件。

        判据不是 ``state``（取消后机器态仍是 ``paused``，只看它会把「已取消」
        复活），而是 ``cursor["cancelled"] is True``。本条覆盖四条入口：
        ``SuperagentRuntime.resume``（只看 state 会误放行的那条）、
        ``SessionManager.set_state``、``SessionManager.spawn``
        （``resume_restored`` 走同一条 ``_apply_state``）、
        ``SuperagentRuntime.submit``（重新提交即复活）。
        """
        from xlly_harness.core.superagent_runtime import (
            SessionPlan,
            SuperagentRuntime,
        )

        rt = SuperagentRuntime(snapshot_dir=self.tmpdir,
                               catalog=_EmptyCatalog())
        async with rt:
            session = rt.manager.create_session("cancel-terminal")
            rt.manager._apply_state(session, SessionState.PAUSED)
            session.cursor["cancelled"] = True
            self.assertEqual(rt.manager.state_of("cancel-terminal"), "cancelled")
            before = session.event_seq

            with self.assertRaises(SessionCancelledError) as ctx:
                await rt.resume("cancel-terminal")
            self.assertEqual(ctx.exception.code, "session_cancelled")
            self.assertEqual(ctx.exception.session_id, "cancel-terminal")
            self.assertEqual(session.state, SessionState.PAUSED,
                             "拒绝恢复不得改状态")
            self.assertEqual(session.event_seq, before,
                             "拒绝恢复不得产生新事件")

            with self.assertRaises(SessionCancelledError):
                await rt.manager.set_state("cancel-terminal",
                                           SessionState.RUNNING)
            with self.assertRaises(SessionCancelledError):
                rt.manager.spawn("cancel-terminal", lambda s: {"ok": True})
            with self.assertRaises(SessionCancelledError):
                rt.submit(SessionPlan(session_id="cancel-terminal", prompt="x"))

            self.assertEqual(session.state, SessionState.PAUSED)
            self.assertEqual(session.event_seq, before,
                             "四条恢复入口都不得产生事件")

    async def test_pause_on_done_raises_and_leaves_gate_set(self):
        """③：``pause`` 必须先迁移、后关门——非法迁移不得留下关闭的暂停门。

        只断言「抛错」测不出顺序问题：先 ``gate.clear()`` 再抛错，门已经关了。
        此后会话若被 ``resume`` / ``resume_restored`` 复活，节点会挂在一个永不
        会被 set 的 Event 上，表现是「卡住」而不是报错，排查成本远高于换序。
        """
        from xlly_harness.core.superagent_runtime import SuperagentRuntime

        rt = SuperagentRuntime(snapshot_dir=self.tmpdir,
                               catalog=_EmptyCatalog())
        async with rt:
            session = rt.ensure_session("pause-done")
            await rt.manager.set_state("pause-done", SessionState.RUNNING)
            await rt.manager.set_state("pause-done", SessionState.DONE)
            gate = rt._gates["pause-done"]
            self.assertTrue(gate.is_set(), "前提：暂停门初始是开的")

            with self.assertRaises(IllegalTransitionError):
                await rt.pause("pause-done")

            self.assertEqual(session.state, SessionState.DONE)
            self.assertTrue(gate.is_set(), "非法迁移不得先关门（换序守卫）")

    async def test_done_session_cannot_be_rewound_through_pause(self):
        """回归（三审第 1 条）：复现序列必须被 ``Session.set_state`` 自身拦下。

        原复现：``spawn -> DONE -> session.set_state(PAUSED) -> set_state(RUNNING)``，
        结果是 ``state=running`` 而 ``task.done() is True``（幽灵 running）：
        ``stats()["running"]`` 把它算作活跃，恢复链路却按 PAUSED 整图重跑。
        修复不是「终态白名单」，而是让**写入口**读同一张 ``LEGAL_TRANSITIONS``。
        """

        async def runner(session):
            return {"ok": True}

        session = self.mgr.create_session("ghost-write")
        task = self.mgr.spawn("ghost-write", runner)
        self.assertTrue(await self.mgr.join("ghost-write", 2))
        self.assertTrue(task.done())
        self.assertEqual(session.state, SessionState.DONE)

        with self.assertRaises(IllegalTransitionError) as ctx:
            await session.set_state(SessionState.PAUSED)
        self.assertEqual(ctx.exception.session_id, "ghost-write")
        self.assertEqual(ctx.exception.prev_state, "done")
        self.assertEqual(ctx.exception.new_state, "paused")
        self.assertEqual(session.state, SessionState.DONE, "非法直写不得改状态")
        self.assertIsNone(session.cursor.get("resume"),
                          "失败路径不得留下恢复游标")
        self.assertIsNot(session.cursor.get("cancelled"), True,
                          "失败路径不得留下取消标记")
        self.assertEqual(self.mgr.stats()["running"], 0)
        self.assertEqual(self.mgr.global_snapshot()["inconsistencies"], [])

        # 管理器入口同样被拦：它只是转调 ``Session.set_state``，不另写规则。
        with self.assertRaises(IllegalTransitionError):
            await self.mgr.set_state("ghost-write", "paused")
        self.assertEqual(session.state, SessionState.DONE)


class ShutdownAndSnapshotTest(SessionManagerTestBase):
    """判据 4：优雅关闭收敛无悬挂 task；状态查询与全局快照可用。"""

    async def test_graceful_shutdown_converges_all_sessions(self):
        async def waiter(session):
            await session.request_approval("danger.write", {}, timeout=30.0)
            return {"ok": True}

        async def sleeper(session):
            await asyncio.sleep(30)
            return {"ok": True}

        self.mgr.create_session("waiter")
        self.mgr.create_session("sleeper-a")
        self.mgr.create_session("sleeper-b")
        self.mgr.spawn("waiter", waiter)
        self.mgr.spawn("sleeper-a", sleeper)
        self.mgr.spawn("sleeper-b", sleeper)
        self.assertTrue(await _wait_until(
            lambda: self.mgr.get("waiter").state is SessionState.WAITING_APPROVAL))
        self.assertTrue(await _wait_until(
            lambda: self.mgr.get("sleeper-a").state is SessionState.RUNNING))

        tasks = {sid: self.mgr.get(sid).task for sid in
                 ("waiter", "sleeper-a", "sleeper-b")}
        result = await self.mgr.shutdown()

        self.assertEqual(result["sessions"], 3)
        for sid, task in tasks.items():
            self.assertTrue(task.done(), "%s 的任务仍悬挂" % sid)
            self.assertEqual(self.mgr.get(sid).state, SessionState.PAUSED)
            self.assertEqual(self.mgr.state_of(sid), "cancelled")

        dangling = [t for t in asyncio.all_tasks()
                    if t.get_name().startswith("session:") and not t.done()]
        self.assertEqual(dangling, [])

        # 关停必须留下可读快照，恢复链路才有依据。
        for sid in tasks:
            snap = load_snapshot(self.mgr.snapshot_path(sid))
            self.assertEqual(snap.session_id, sid)
            self.assertEqual(snap.state, SessionState.PAUSED)

        # 幂等：重复关停不重复计数、不抛异常。
        again = await self.mgr.shutdown()
        self.assertEqual(again["sessions"], 0)

    async def test_state_query_and_global_snapshot_are_monitor_ready(self):
        async def done_runner(session):
            return {"ok": True, "value": 7}

        self.mgr.create_session("done-s", context={"k": "v"})

        async def waiting_runner(session):
            await session.request_approval("shell.exec", {}, timeout=30.0)
            return {"ok": True}

        self.mgr.create_session("wait-s")
        self.mgr.spawn("done-s", done_runner)
        self.mgr.spawn("wait-s", waiting_runner)
        self.assertTrue(await self.mgr.join("done-s", 2))
        self.assertTrue(await _wait_until(
            lambda: self.mgr.get("wait-s").state is SessionState.WAITING_APPROVAL))

        self.assertEqual(self.mgr.state_of("done-s"), "done")
        self.assertEqual(self.mgr.state_of("wait-s"), "waiting_approval")

        snap = self.mgr.global_snapshot()
        # 监控大屏的硬要求：整个快照必须能被 json.dumps 直接编码。
        encoded = json.dumps(snap, ensure_ascii=False)
        self.assertIn("done-s", encoded)
        self.assertEqual(snap["sessions"]["done-s"]["view"], "done")
        self.assertEqual(snap["sessions"]["done-s"]["context"], {"k": "v"})
        self.assertEqual(snap["sessions"]["wait-s"]["view"], "waiting_approval")
        self.assertEqual(snap["stats"]["count"], 2)
        self.assertEqual(snap["stats"]["waiting_approval"], 1)


class GhostRunningReconciliationTest(SessionManagerTestBase):
    """三审第 2 条：「running 但没在跑」必须由机器报出并点名会话 id。

    这条对账存在的前提：状态机的非法迁移修好一次，下一处绕过仍可能以同样
    形态出现（例如直接写 ``session.state``）。而「state=running + task 已
    done」是可以被机器判定的，所以不靠人看，靠快照自报。
    """

    async def test_direct_state_write_is_exposed_by_global_snapshot(self):
        async def runner(session):
            return {"ok": True}

        session = self.mgr.create_session("ghost-flag")
        task = self.mgr.spawn("ghost-flag", runner)
        self.assertTrue(await self.mgr.join("ghost-flag", 2))
        self.assertTrue(task.done())
        # 正常完成态不得误报。
        self.assertEqual(self.mgr.global_snapshot()["inconsistencies"], [])

        records = []

        class _Sink(logging.Handler):
            def emit(self, record):
                records.append(record)

        logger = logging.getLogger("xlly.session_manager")
        sink = _Sink()
        logger.addHandler(sink)
        try:
            # 模拟「下一处绕过」：不走 set_state，直接改属性。
            session.state = SessionState.RUNNING
            snap = self.mgr.global_snapshot()
        finally:
            logger.removeHandler(sink)

        json.dumps(snap, ensure_ascii=False)
        self.assertEqual(len(snap["inconsistencies"]), 1)
        row = snap["inconsistencies"][0]
        self.assertEqual(row["session_id"], "ghost-flag")
        self.assertEqual(row["code"], "ghost_running_task_done")
        self.assertEqual(row["state"], "running")
        self.assertTrue(row["task_done"])
        self.assertFalse(row["task_missing"])
        self.assertIn("已结束", row["reason"])
        self.assertTrue(snap["sessions"]["ghost-flag"]["inconsistent"])
        # 计数被幽灵会话骗到的事实也要能看到，否则大屏「活跃 1」无从解释。
        self.assertEqual(snap["stats"]["running"], 1)

        self.assertEqual(len(records), 1, "不一致必须恰好报一条 WARNING")
        self.assertEqual(records[0].levelno, logging.WARNING)
        self.assertIn("ghost-flag", records[0].getMessage())


class TerminalStateSourceReconciliationTest(unittest.TestCase):
    """三审第 3 条：两轴终态各留一个唯一源，UI 那份「抄写」用对账钉住。

    ``cli/tui/monitor_v2.py`` 刻意不 import core（只依赖 dataclasses），因此
    必须抄一份 ``TERMINAL_STATES``。抄写可以接受，漂移不可以：本用例把这份
    抄写同时钉在两个唯一源上——会话轴 ``session_manager.SCHEDULER_STATES``、
    节点轴 ``checkpoint.TERMINAL_STATES``。
    """

    def test_ui_copy_stays_reconciled_with_both_single_sources(self):
        from xlly_harness.cli.tui.monitor_v2 import TERMINAL_STATES as UI_TERMINAL
        from xlly_harness.cli.tui_supervisor import _INACTIVE_STATES
        from xlly_harness.core.checkpoint import TERMINAL_STATES as NODE_TERMINAL

        # 会话轴：done/failed 必须来自 SCHEDULER_STATES；error 是旧事件别名。
        self.assertEqual(UI_TERMINAL, ("done", "failed", "error"))
        # ``- {"error"}`` 的豁免理由：``error`` 不是调度器六态之一，而是旧
        # ``session_error`` 事件沿用下来的 UI 别名；它没有对应的机器态，所以
        # 只能在 UI 侧保留，不能并入 SCHEDULER_STATES。减掉它之后，剩下的
        # 每一项都必须能在会话轴里找到出处。
        self.assertEqual(set(UI_TERMINAL) - {"error"}, {"done", "failed"})
        self.assertLessEqual(set(UI_TERMINAL) - {"error"},
                             set(SCHEDULER_STATES))
        # 节点轴：UI 追加的非活跃态必须恰好是节点终态去掉 failed。
        # ``- {"failed"}`` 的豁免理由：``failed`` 已包含在 UI_TERMINAL 里
        # （上一行断言钉住了），两边取差集前必须先减掉，否则同一个词被算两次，
        # 恒等式永远为假。这不是放宽口径，是把两轴的交集让出去。
        self.assertEqual(set(_INACTIVE_STATES) - set(UI_TERMINAL),
                         set(NODE_TERMINAL) - {"failed"})
        self.assertLessEqual(set(_INACTIVE_STATES) - {"error"},
                             set(SCHEDULER_STATES) | set(NODE_TERMINAL))
        # 故意的 tripwire（不是「已知缺口」的备注）：L12 已把 cancelled 定为
        # 终态，L15 的 UI 口径还没跟上。这条断言在等那次进度——红了不代表
        # 你弄坏了什么，而是提醒你同步更新两轴映射。
        self.assertNotIn(
            "cancelled", UI_TERMINAL,
            "你把 cancelled 纳入了 UI 终态——这是本条测试在等的进度，"
            "请同步更新两轴映射后再改这条断言")


class SetStateSyncWhitelistTest(unittest.TestCase):
    """四审第 4 条：``_set_state_sync`` 的白名单必须可执行，不能只是注释。

    Python 没有 private：留一个原始写入口靠 docstring 约定，等于把状态机交给
    下一位作者的记性。本用例全包扫描 ``_set_state_sync(``，命中集合必须
    **恰好等于**白名单，多一处、少一处都红。键用 ``文件::函数`` 而非行号：
    行号会随无关改动漂移，守卫要钉的是「谁在调」，不是「调在第几行」。
    """

    #: 唯一允许调用原始写入口的位置（``request_approval`` 进入/退出各一处）。
    _WHITELIST = [
        "xlly_harness/core/session.py::request_approval",
        "xlly_harness/core/session.py::request_approval",
        "xlly_harness/core/session.py::set_state",
        "xlly_harness/core/session_manager.py::_apply_state",
    ]

    @staticmethod
    def _func_name(stripped: str) -> str:
        """从 ``def name(`` / ``async def name(`` 里取函数名。"""
        text = (stripped[len("async "):]
                if stripped.startswith("async ") else stripped)
        return text[len("def "):].split("(", 1)[0].strip()

    def test_only_whitelisted_callers_touch_raw_state_writer(self):
        root = os.path.join(_ROOT, "xlly_harness")
        hits = []
        for dirpath, _dirnames, filenames in os.walk(root):
            for name in sorted(filenames):
                if not name.endswith(".py"):
                    continue
                path = os.path.join(dirpath, name)
                rel = os.path.relpath(path, _ROOT).replace(os.sep, "/")
                with open(path, "r", encoding="utf-8",
                          errors="replace") as fh:
                    lines = fh.read().splitlines()
                func = "<module>"
                for line in lines:
                    stripped = line.strip()
                    if (stripped.startswith("def ")
                            or stripped.startswith("async def ")):
                        func = self._func_name(stripped)
                        continue
                    if "_set_state_sync(" in line:
                        hits.append("%s::%s" % (rel, func))
        self.assertEqual(
            sorted(hits), sorted(self._WHITELIST),
            "原始写入口的调用方漂移了：新增/删除一处都必须同步白名单与 "
            "``core/session.py::_set_state_sync`` 的 docstring")


if __name__ == "__main__":
    unittest.main(verbosity=2)

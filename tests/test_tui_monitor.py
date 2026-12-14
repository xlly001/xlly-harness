# -*- coding: utf-8 -*-
"""`cli/tui_monitor.py` 的离线 + 真总线 + 真终端挂载测试。

覆盖要求（任务书）：
  1. 三区渲染快照（顶栏 / 焦点视图 / 任务面板 + 底部提示）
  2. 多 Session 事件分流（同一条总线按 session_id 归属）
  3. Tab / Shift+Tab 焦点切换（不重排、不重置面板滚动）
  4. 长事件流不溢出（有界队列 + 行宽/行数预算）
  5. 无 Session 空态
  6. 真实 `core.event_bus.EventBus` 接入（同循环 + 跨线程桥），非 Mock
  7. `mount_monitor` 用真实 `TerminalSession` + `FakeTerminalAdapter` 挂载
  8. 帧率节流、渲染纯函数、i18n 完整性与英文渲染

运行（在 xlly-harness 下）::

    python -m compileall -q xlly_harness
    python -m unittest tests.test_tui_monitor -v
"""
from __future__ import annotations

import asyncio
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

# 数据根必须隔离：i18n 的 current() 会读 config，测试不能碰真实用户目录。
_TMP = tempfile.mkdtemp(prefix="xlly-monitor-test-")
os.environ["XLLY_DATA"] = _TMP
os.environ["XLLY_LANG"] = "zh"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import tui_i18n as I                       # noqa: E402
from xlly_harness.cli import tui_monitor as M                   # noqa: E402
from xlly_harness.cli import ui_spec as U                       # noqa: E402
from xlly_harness.cli.tui.terminal.base import KeyEvent          # noqa: E402
from xlly_harness.cli.tui.terminal.session import TerminalSession  # noqa: E402
from xlly_harness.cli.tui.terminal.testing import FakeTerminalAdapter  # noqa: E402
from xlly_harness.core import events as EV                       # noqa: E402
from xlly_harness.core.event_bus import EventBus                 # noqa: E402


def tearDownModule():
    I.reset_override()
    shutil.rmtree(_TMP, ignore_errors=True)


def _token(sid, n=None, text=None, seq=1, ts=1000.0, task_id=None):
    payload = {}
    if n is not None:
        payload["tokens"] = n
    if text is not None:
        payload["text"] = text
    return EV.TokenEvent(session_id=sid, payload=payload, seq=seq, ts=ts,
                         task_id=task_id)


def _frame_text(frame):
    return [U.plain(line).rstrip() for line in frame]


class RenderSnapshotTest(unittest.TestCase):
    """三区布局、分流、焦点、空态、溢出、节流、纯函数。"""

    def setUp(self):
        I.set_language("zh", persist=False)
        self.state = M.MonitorState(started_at=1000.0)

    def tearDown(self):
        I.reset_override()

    def _seed_two_sessions(self):
        M.apply_event(self.state, _token("sess-a", n=1250, seq=1, ts=1000.0),
                      now=1000.0)
        M.apply_event(self.state,
                      EV.ToolCallEvent(session_id="sess-a", task_id="t1",
                                       payload={"tool": "bash"},
                                       seq=2, ts=1001.0),
                      now=1001.0)
        M.apply_event(self.state,
                      EV.SessionStateEvent(session_id="sess-a",
                                           payload={"state": "running"},
                                           seq=3, ts=1002.0),
                      now=1002.0)
        M.apply_event(self.state, _token("sess-b", n=30, seq=4, ts=1003.0),
                      now=1003.0)

    def test_three_region_snapshot(self):
        self._seed_two_sessions()
        rows, cols = 30, 100
        frame = M.render_monitor(self.state, cols, rows, now=1060.0)
        plain = _frame_text(frame)

        # 尺寸契约：行数严格相等、每行显示宽度不超列
        self.assertEqual(len(frame), rows)
        for line in frame:
            self.assertLessEqual(U.dw(line), cols, repr(U.plain(line)))

        # 顶栏快照（固定 started_at / now，内容完全确定）
        sep = " " + U.glyph("kv") + " "
        expected_top = (" " + "多会话监控" + sep + "活跃会话 2" + sep
                        + "累计 token 1,280" + sep + "运行时长 00:01:00" + sep
                        + "焦点 sess-a")
        self.assertEqual(plain[0], expected_top)
        self.assertIn(U.glyph("horiz"), plain[1])

        # 焦点视图快照：标题条 + 会话 + 状态 + 累计 token
        expected_focus = (" " + U.glyph("heading") + " 焦点会话  sess-a  "
                          "运行中  累计 1,250 token")
        self.assertEqual(plain[2], expected_focus)
        # 事件流按时间顺序、只属于焦点会话
        self.assertTrue(any("#1" in line and "token" in line
                            for line in plain[3:18]))
        self.assertTrue(any("#2" in line and "工具调用" in line
                            for line in plain[3:18]))
        self.assertTrue(any("#3" in line and "运行中" in line
                            for line in plain[3:18]))

        # 任务面板：标题在焦点之后、提示在最后一行
        task_idx = next(i for i, line in enumerate(plain) if "并发会话" in line)
        self.assertGreater(task_idx, 2)
        self.assertIn("行 1/2", plain[task_idx])
        self.assertTrue(any("sess-a" in line for line in plain[task_idx:]))
        self.assertTrue(any("sess-b" in line for line in plain[task_idx:]))
        self.assertIn("Tab/Shift+Tab", plain[-1])
        self.assertIn("q 返回", plain[-1])

    def test_events_routed_by_session_id(self):
        M.apply_event(self.state, _token("s1", n=10, seq=1))
        M.apply_event(self.state, _token("s2", n=5, seq=2))
        M.apply_event(self.state,
                      EV.ToolCallEvent(session_id="s1",
                                       payload={"tool": "read_file"},
                                       seq=3))
        M.apply_event(self.state,
                      EV.ApprovalRequestEvent(session_id="s3",
                                              payload={"detail": "delete file"},
                                              seq=4))

        self.assertEqual(self.state.order, ["s1", "s2", "s3"])
        self.assertEqual(self.state.sessions["s1"].tokens, 10)
        self.assertEqual(self.state.sessions["s2"].tokens, 5)
        self.assertEqual(self.state.total_tokens, 15)
        self.assertEqual(len(self.state.sessions["s1"].events), 2)
        self.assertEqual(len(self.state.sessions["s2"].events), 1)
        self.assertEqual(self.state.sessions["s1"].events[-1].name, "read_file")
        self.assertEqual(self.state.sessions["s3"].state, "waiting_approval")
        self.assertEqual(self.state.sessions["s3"].pending_approvals, 1)

    def test_task_state_does_not_overwrite_session_state(self):
        M.apply_event(self.state,
                      EV.SessionStateEvent(session_id="s",
                                           payload={"state": "running"}, seq=1))
        M.apply_event(self.state,
                      EV.TaskStateEvent(session_id="s", task_id="t2",
                                        payload={"state": "success"}, seq=2))
        sess = self.state.sessions["s"]
        self.assertEqual(sess.state, "running")
        self.assertEqual(sess.task_id, "t2")
        self.assertEqual(sess.events[-1].state, "success")

        M.apply_event(self.state,
                      EV.SessionStateEvent(session_id="s",
                                           payload={"state": "done"}, seq=3))
        self.assertEqual(sess.state, "done")
        self.assertEqual(M.active_count(self.state), 0)

    def test_tab_focus_cycles_without_reorder(self):
        for i in range(30):
            M.apply_event(self.state, _token("session-%02d" % i, n=1,
                                             seq=i + 1))
        order_before = list(self.state.order)
        self.state.panel_scroll = 3

        self.assertTrue(M.handle_key(self.state, "tab"))
        self.assertEqual(self.state.focus, 1)
        self.assertTrue(M.handle_key(self.state, "tab"))
        self.assertEqual(self.state.focus, 2)

        # Shift+Tab：字符串与真实 KeyEvent（mods={"shift"}）两种形态
        self.assertTrue(M.handle_key(self.state, "shift+tab"))
        self.assertEqual(self.state.focus, 1)
        self.assertTrue(M.handle_key(
            self.state, KeyEvent(key="tab", mods=frozenset({"shift"}))))
        self.assertEqual(self.state.focus, 0)
        self.assertTrue(M.handle_key(self.state, "shift+tab"))
        self.assertEqual(self.state.focus, 29)          # 反向环绕

        # Tab 不重排、不动面板滚动
        self.assertEqual(self.state.order, order_before)
        self.assertEqual(self.state.panel_scroll, 3)

        # j/k 与 ↑↓ 只动面板滚动；j 到边界后钳制
        self.assertTrue(M.handle_key(self.state, ("char", "j"), panel_rows=9))
        self.assertEqual(self.state.panel_scroll, 4)
        self.assertTrue(M.handle_key(self.state, ("char", "k"), panel_rows=9))
        self.assertEqual(self.state.panel_scroll, 3)
        M.handle_key(self.state, "down", panel_rows=9)
        M.handle_key(self.state, "up", panel_rows=9)
        self.assertEqual(self.state.panel_scroll, 3)

        for _ in range(50):
            M.handle_key(self.state, "j", panel_rows=9)
        self.assertEqual(self.state.panel_scroll, 30 - 9)
        M.handle_key(self.state, "g", panel_rows=9)
        self.assertEqual(self.state.panel_scroll, 0)
        M.handle_key(self.state, "G", panel_rows=9)
        self.assertEqual(self.state.panel_scroll, 30 - 9)

        # 真实终端把 Ctrl+C / Esc 作为 char 事件送入，也必须识别为退出键
        self.assertTrue(M._is_quit_key(("char", "\x03")))
        self.assertTrue(M._is_quit_key(KeyEvent(key="char", char="\x1b")))
        self.assertEqual(M._normalize_key(("char", "G")), "shift+g")

    def test_long_event_stream_does_not_overflow(self):
        self.state.max_events = 120
        for i in range(500):
            M.apply_event(self.state, _token("hot", n=1, seq=i + 1,
                                             ts=1000.0 + i))
        sess = self.state.sessions["hot"]
        self.assertEqual(len(sess.events), 120)          # 有界
        self.assertEqual(sess.events[0].seq, 381)        # 丢最旧
        self.assertEqual(sess.events[-1].seq, 500)
        self.assertEqual(sess.tokens, 500)

        frame = M.render_monitor(self.state, 80, 24, now=2000.0)
        self.assertEqual(len(frame), 24)
        for line in frame:
            self.assertLessEqual(U.dw(line), 80)
        plain = "\n".join(_frame_text(frame))
        self.assertIn("#500", plain)                     # 最新事件可见
        self.assertNotIn("#1 ", plain)                   # 老事件已滚出

    def test_empty_state(self):
        # [2026-11-15 Z4] 空态分两种：已接入但没事件（本用例）vs 没有发布者
        # （见 tests/monitor_no_source_test.py）。订阅成功即置真。
        self.state.source_connected = True
        frame = M.render_monitor(self.state, 80, 24, now=1000.0)
        self.assertEqual(len(frame), 24)
        for line in frame:
            self.assertLessEqual(U.dw(line), 80)
        plain = "\n".join(_frame_text(frame))
        self.assertIn("暂无会话，等待事件总线推送", plain)
        self.assertIn("没有并发会话", plain)
        self.assertIn("活跃会话 0", plain)
        self.assertIn("累计 token 0", plain)
        self.assertNotIn("焦点", plain.splitlines()[0])

    def test_render_is_pure(self):
        self._seed_two_sessions()
        before = (self.state.focus, self.state.panel_scroll,
                  self.state.total_tokens, self.state.events_received,
                  list(self.state.order),
                  tuple((s, len(self.state.sessions[s].events))
                        for s in self.state.order))
        for _ in range(3):
            M.render_monitor(self.state, 90, 28, now=1200.0)
        after = (self.state.focus, self.state.panel_scroll,
                 self.state.total_tokens, self.state.events_received,
                 list(self.state.order),
                 tuple((s, len(self.state.sessions[s].events))
                       for s in self.state.order))
        self.assertEqual(before, after)

    def test_fps_throttle(self):
        mon = M.Monitor(fps=10.0, state=self.state)
        self.assertIsNotNone(mon.tick(80, 24, now=10.0))
        self.assertEqual(self.state.frames, 1)
        self.assertIsNone(mon.tick(80, 24, now=10.05))   # 未到 100ms
        self.assertEqual(self.state.frames, 1)
        self.assertIsNotNone(mon.tick(80, 24, now=10.11))
        self.assertEqual(self.state.frames, 2)

        mon.set_fps(0)                                   # 0 = 不节流
        self.assertTrue(mon.due(now=10.12))

    def test_i18n_keys_complete_and_english_render(self):
        self.assertEqual(I.missing_keys(), [])
        keys = [k for k in I._MESSAGES if k.startswith("monitor.")]
        self.assertGreaterEqual(len(keys), 40)

        I.set_language("en", persist=False)
        # [2026-11-15 Z4] 本用例断言的是「已接入、暂无事件」的英文渲染。
        self.state.source_connected = True
        frame = M.render_monitor(self.state, 100, 30, now=1000.0)
        plain = "\n".join(_frame_text(frame))
        self.assertIn("Multi-session monitor", plain)
        self.assertIn("No sessions yet; waiting for event bus", plain)
        self.assertIn("Tab/Shift+Tab", plain)
        self.assertIn("q back", plain)


class RealEventBusTest(unittest.TestCase):
    """真实 `core.event_bus.EventBus` 接入（同循环 + 跨线程桥）。"""

    def setUp(self):
        I.set_language("zh", persist=False)

    def tearDown(self):
        I.reset_override()

    def test_same_loop_subscription_receives_real_events(self):
        async def scenario():
            bus = EventBus(history_size=32)
            mon = M.Monitor(bus=bus, fps=0)
            bus.start()
            await bus.publish(EV.TokenEvent(
                session_id="live", payload={"text": "hello"}, ts=1.0, seq=1))
            await bus.publish(EV.ToolCallEvent(
                session_id="live", payload={"tool": "read_file"},
                ts=2.0, seq=2))
            await bus.publish(EV.SessionStateEvent(
                session_id="live", payload={"state": "running"},
                ts=3.0, seq=3))
            drained = await bus.drain(timeout=3.0)
            await bus.aclose()
            return mon, drained

        mon, drained = asyncio.run(scenario())
        self.assertTrue(drained)
        self.assertEqual(mon.subscription_count, 1)
        sess = mon.state.sessions["live"]
        # "hello" = 5 ASCII 字符 / 4 = 1.25 -> 1 token，余量留在 token_frac
        self.assertEqual(sess.tokens, 1)
        self.assertAlmostEqual(sess.token_frac, 0.25, places=6)
        self.assertEqual(sess.last_kind, "session_state")
        self.assertEqual(sess.state, "running")
        self.assertTrue(any(e.name == "read_file" for e in sess.events))

    def test_threadsafe_bridge_with_real_bus(self):
        loop = asyncio.new_event_loop()
        bus = EventBus(history_size=32)
        thread = threading.Thread(target=loop.run_forever, daemon=True)
        thread.start()
        try:
            loop.call_soon_threadsafe(bus.start)
            mon = M.Monitor(fps=0)
            mon.attach_threadsafe(bus, loop)

            deadline = time.time() + 3.0
            while mon.subscription_count < 1 and time.time() < deadline:
                time.sleep(0.01)
            self.assertEqual(mon.subscription_count, 1)

            fut = asyncio.run_coroutine_threadsafe(
                bus.publish(EV.TokenEvent(
                    session_id="remote", payload={"tokens": 9},
                    ts=1.0, seq=1)),
                loop)
            self.assertTrue(fut.result(3.0))

            deadline = time.time() + 3.0
            while mon.state.total_tokens < 9 and time.time() < deadline:
                mon.pump()
                time.sleep(0.01)
            # 状态只在 TUI 线程（本测试线程）由 pump() 写入
            self.assertEqual(mon.state.sessions["remote"].tokens, 9)
            self.assertEqual(mon.dropped_events, 0)

            mon.detach_threadsafe(bus, loop)
            deadline = time.time() + 3.0
            while mon.subscription_count and time.time() < deadline:
                time.sleep(0.01)
            self.assertEqual(mon.subscription_count, 0)
        finally:
            asyncio.run_coroutine_threadsafe(bus.aclose(), loop).result(3.0)
            loop.call_soon_threadsafe(loop.stop)
            thread.join(3.0)
            loop.close()


class MountTest(unittest.TestCase):
    """真实终端挂载：TerminalSession + FakeTerminalAdapter。"""

    def setUp(self):
        I.set_language("zh", persist=False)

    def tearDown(self):
        I.reset_override()

    def test_mount_draws_and_handles_keys(self):
        state = M.MonitorState(started_at=1000.0)
        for i in range(20):
            M.apply_event(state, _token("s%02d" % i, n=i + 1, seq=i + 1),
                          now=1000.0)
        mon = M.Monitor(fps=0, state=state)
        adapter = FakeTerminalAdapter(size=(100, 30))
        session = TerminalSession(adapter=adapter,
                                  capabilities=adapter.capabilities)
        adapter.queue(KeyEvent(key="tab"))               # 焦点 0 -> 1
        adapter.queue(KeyEvent(key="char", char="j"))    # 面板滚动 +1
        adapter.queue(KeyEvent(key="char", char="j"))    # 面板滚动 +2
        adapter.queue(KeyEvent(key="char", char="q"))    # 退出

        result = M.mount_monitor(term=session, monitor=mon, max_ticks=500)

        self.assertIs(result, mon)
        self.assertGreaterEqual(len(getattr(adapter, "frames", [])), 1)
        self.assertEqual(mon.state.focus, 1)
        self.assertEqual(mon.state.panel_scroll, 2)
        drawn = adapter.frames[0][0]
        self.assertEqual(len(drawn), 30)
        for line in drawn:
            self.assertLessEqual(U.dw(line), 100)
        self.assertIn("多会话监控", U.plain(drawn[0]))

    def test_mount_requires_terminal(self):
        with self.assertRaises(ValueError):
            M.mount_monitor(term=None)


class WiringTest(unittest.TestCase):
    """R97 接线：`/monitor` 命令、Tab 前置拦截、真实总线进入/退出路径。

    这三条断言的是**主包接线**而不是监控模块本身：
      · 非激活状态 `_monitor_key` 恒 False（既有按键语义不变）；
      · 激活后 Tab/Shift+Tab 在 `_key_edit`（补全/架构循环）之前被消费；
      · `/monitor` 走真实 `App` + 真实 `EventBus` 进入并退出，退出后主循环可重绘。
    """

    def setUp(self):
        I.set_language("zh", persist=False)

    def tearDown(self):
        I.reset_override()

    def test_monitor_key_only_takes_tab_when_active(self):
        from xlly_harness.cli import tui_loop as L

        class _Bare:
            _monitor = None
            _monitor_active = False
            dirty = False

            def _size(self):
                return (100, 30)

        app = _Bare()
        app._monitor = M.Monitor()
        for sid in ("a", "b"):
            M.apply_event(app._monitor.state, _token(sid, n=1, seq=1), now=1000.0)

        # 未激活：任何键都不该被监控吃掉
        self.assertFalse(L.App._monitor_key(app, "tab"))
        self.assertFalse(L.App._monitor_key(app, "j"))
        self.assertEqual(app._monitor.state.focus, 0)

        # 激活：Tab / Shift+Tab 切焦点（环绕），其它键仍交回主分发
        app._monitor_active = True
        self.assertTrue(L.App._monitor_key(app, "tab"))
        self.assertEqual(app._monitor.state.focus, 1)
        self.assertTrue(L.App._monitor_key(app, "shift+tab"))
        self.assertEqual(app._monitor.state.focus, 0)
        self.assertFalse(L.App._monitor_key(app, "j"))
        self.assertFalse(L.App._monitor_key(app, "enter"))

    def test_tab_is_consumed_before_edit_and_mode_cycle(self):
        from xlly_harness.cli import tui_keys as K

        class _Host(K.KeysMixin):
            def __init__(self, active):
                self.active = active
                self.calls = []

            def _monitor_key(self, k):
                self.calls.append("monitor")
                return self.active

            def _key_overlays(self, k):
                return False

            def _key_panels(self, k):
                return False

            def _key_scroll(self, k):
                return False

            def _key_buttons(self, k):
                return False

            def _key_ctrl(self, k):
                self.calls.append("ctrl")
                return False

            def _key_edit(self, k):
                self.calls.append("edit")
                return True

        active = _Host(True)
        active.handle_key("tab")
        self.assertIn("monitor", active.calls)
        self.assertNotIn("edit", active.calls, "监控激活时 Tab 不能被补全/架构循环吃掉")

        idle = _Host(False)
        idle.handle_key("tab")
        self.assertIn("edit", idle.calls, "非激活状态必须保持原有分发路径")

    def test_slash_monitor_enters_and_exits_with_real_bus(self):
        from xlly_harness.cli import tui_loop as L

        class _Term:
            """等价于既有 `FakeTerm` 的最小终端：draw 记账、read_key 回放按键。"""

            def __init__(self, keys, size=(100, 30)):
                import io as _io
                self.keys = list(keys)
                self._size = size
                self.frames = []
                self.out = _io.StringIO()

            def size(self):
                return self._size

            def read_key(self, timeout=0.06):
                return self.keys.pop(0) if self.keys else None

            def draw(self, frame, cursor=None):
                self.frames.append(frame)

        term = _Term(["tab", "q"])          # 先按一次 Tab，再 q 退出
        app = L.App(client=None, term=term)
        app._last_size = (1, 1)

        self.assertFalse(app._monitor_active)
        self.assertTrue(app._run_native_alias("/monitor"))
        self.assertFalse(app._monitor_active, "退出后必须复位")
        self.assertIsNone(app._monitor)
        self.assertTrue(app.dirty, "退出后主循环需要整帧重绘")
        self.assertIsNone(app._last_size, "退出后必须作废尺寸缓存以触发 invalidate")
        self.assertGreaterEqual(len(term.frames), 1, "进入期间至少应画出一帧")
        self.assertIsInstance(app.event_bus, EventBus, "必须是真实事件总线，不是 Mock")
        self.assertTrue(hasattr(app.event_bus, "publish"))
        self.assertIsNotNone(app.event_bus_loop)

        # 收尾：停掉自建的守护循环，避免测试进程留线程
        app.event_bus_loop.call_soon_threadsafe(app.event_bus_loop.stop)


if __name__ == "__main__":
    unittest.main(verbosity=2)

# -*- coding: utf-8 -*-
"""多会话监控大屏 v2：切换焦点不破坏状态（R136.73 / AC136.73.1-.8）。

覆盖：
  AC136.73.1  Tab/Shift+Tab 逐项保持（选中态/滚动/跟随/草稿/弹窗/分页）
  AC136.73.2  「原来是什么 / 回来是什么」逐项对照（同一测试内快照）
  AC136.73.3  节流与帧率：底部可慢、焦点必须实时，记录单帧耗时
  AC136.73.4  8 会话快照：会话数/待审批/错误数/焦点与真实状态一致
  AC136.73.5  反例一：切走后大量输出，切回不错位、不丢行
  AC136.73.6  反例二：切走期间 DONE/ERROR，切回不得显示成运行中
  AC136.73.7  选中态只改背景色，前景色逐字节不变（红线断言）
  AC136.73.8  渲染纯函数 + 旧调用签名向后兼容（增量而非重写）

运行（在 xlly-harness 下）::

    python -m compileall -q xlly_harness
    python -m unittest tests.tui_monitor_v2_test -v
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import unittest

_TMP = tempfile.mkdtemp(prefix="xlly-monitor-v2-test-")
os.environ["XLLY_DATA"] = _TMP
os.environ["XLLY_LANG"] = "zh"
# 固定 256 色，保证选中背景在测试中真实存在（否则 none 档没有背景可断言）
os.environ["XLLY_CLI_COLOR"] = "256"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import tui_i18n as I                       # noqa: E402
from xlly_harness.cli import tui_monitor as M                   # noqa: E402
from xlly_harness.cli import ui_spec as U                       # noqa: E402
from xlly_harness.cli.tui import monitor_v2 as V                # noqa: E402
from xlly_harness.core import events as EV                      # noqa: E402


def tearDownModule():
    I.reset_override()
    shutil.rmtree(_TMP, ignore_errors=True)


def _token(sid, seq, ts=1000.0, n=1, text=None):
    payload = {"tokens": n}
    if text is not None:
        payload["text"] = text
    return EV.TokenEvent(session_id=sid, payload=payload, seq=seq, ts=ts)


def _session_state(sid, state, seq, ts=1000.0):
    return EV.SessionStateEvent(session_id=sid, payload={"state": state},
                                seq=seq, ts=ts)


def _approval(sid, seq, ts=1000.0, text="deploy?"):
    return EV.ApprovalRequestEvent(
        session_id=sid,
        payload={"text": text, "approval_id": "ap-%s" % seq},
        seq=seq, ts=ts)


def _seed(state, sid, count, base_seq=1, base_ts=1000.0):
    for i in range(count):
        M.apply_event(state, _token(sid, base_seq + i, ts=base_ts + i),
                      now=base_ts + i)


def _plain(frame):
    return [U.plain(line).rstrip() for line in frame]


def _focus_region(frame):
    """焦点视图的事件区文本（不含标题、不含任务面板/状态栏）。"""
    plain = _plain(frame)
    title = M.t("monitor.tasks.title")
    panel = next((i for i, line in enumerate(plain)
                  if line.strip().startswith(title)), len(plain))
    return plain[2:panel]


_SGR = re.compile(r"\x1b\[([0-9;]*)m")


def _strip_bg(text):
    """去掉所有 SGR 里的背景参数（48;5;n / 48;2;r;g;b），只留前景与文本。"""
    def repl(match):
        params = [p for p in match.group(1).split(";") if p]
        kept, i = [], 0
        while i < len(params):
            if params[i] == "48":
                if i + 1 < len(params) and params[i + 1] == "5":
                    i += 3
                    continue
                if i + 1 < len(params) and params[i + 1] == "2":
                    i += 5
                    continue
                i += 1
                continue
            kept.append(params[i])
            i += 1
        return ("\x1b[" + ";".join(kept) + "m") if kept else ""
    return _SGR.sub(repl, text)


def _ui_snapshot(state, sid):
    ui = V.session_ui(state, sid)
    return {
        "follow": ui.follow,
        "anchor": ui.scroll_anchor_seq,
        "selected_seq": ui.selected_seq,
        "selection": ui.selection,
        "draft": ui.draft,
        "cursor": ui.cursor,
        "editing": ui.editing,
        "popup": dict(ui.popup),
        "page": ui.page,
        "pages": ui.pages,
    }


class FocusSwitchPreservationTest(unittest.TestCase):
    """AC136.73.1 / .2 / .7：切走再切回，五项状态逐项不变。"""

    def setUp(self):
        I.set_language("zh", persist=False)
        self.state = M.MonitorState(started_at=1000.0)
        _seed(self.state, "sess-a", 30, 1, 1000.0)
        _seed(self.state, "sess-b", 30, 101, 1100.0)
        _seed(self.state, "sess-c", 5, 201, 1200.0)
        self.state.focus = 0

    def tearDown(self):
        I.reset_override()

    def _configure_a(self):
        # 滚动：先关跟随钉在尾部窗口首行，再上滚 5 行
        V.set_follow(self.state, False, "sess-a", body_rows=8)
        V.scroll_focus(self.state, -5, 8, "sess-a")
        V.select_event(self.state, 20, "sess-a")
        V.set_draft(self.state, "还没发出去的一句话", cursor=4, session_id="sess-a")
        V.session_ui(self.state, "sess-a").editing = True
        V.set_popup(self.state, {"kind": "ask", "prompt": "是否继续部署？",
                                 "options": ["继续", "取消"], "index": 1},
                    session_id="sess-a")
        V.set_pagination(self.state, 1, 3, "sess-a")

    def test_ac1_five_items_survive_tab_roundtrip(self):
        self._configure_a()
        before_ui = _ui_snapshot(self.state, "sess-a")
        before_frame = _plain(M.render_monitor(self.state, 100, 30, now=1300.0))

        # Tab -> B，故意把 B 改成另一套值，证明两套状态互不串
        self.assertTrue(M.handle_key(self.state, "tab", 8, 8))
        self.assertEqual(self.state.focus, 1)
        V.set_draft(self.state, "B 的草稿", cursor=1, session_id="sess-b")
        V.select_event(self.state, 110, "sess-b")
        V.set_popup(self.state, {"kind": "confirm", "prompt": "B 的弹窗"},
                    session_id="sess-b")
        V.set_pagination(self.state, 0, 2, "sess-b")
        b_snapshot = _ui_snapshot(self.state, "sess-b")

        # Tab -> C -> Shift+Tab -> B -> Shift+Tab -> A
        M.handle_key(self.state, "tab", 8, 8)
        M.handle_key(self.state, "shift+tab", 8, 8)
        M.handle_key(self.state, "shift+tab", 8, 8)
        self.assertEqual(self.state.focus, 0)

        self.assertEqual(_ui_snapshot(self.state, "sess-a"), before_ui)
        self.assertEqual(_ui_snapshot(self.state, "sess-b"), b_snapshot)
        after_frame = _plain(M.render_monitor(self.state, 100, 30, now=1300.0))
        self.assertEqual(after_frame, before_frame)

        # 逐项对照表（实测值；REPORT 直接引用本断言的数据）
        checks = {
            "选中块/选中态": (before_ui["selected_seq"], before_ui["selection"],
                              _ui_snapshot(self.state, "sess-a")["selected_seq"],
                              _ui_snapshot(self.state, "sess-a")["selection"]),
            "滚动位置": (before_ui["anchor"], before_ui["follow"],
                         _ui_snapshot(self.state, "sess-a")["anchor"],
                         _ui_snapshot(self.state, "sess-a")["follow"]),
            "草稿/光标": (before_ui["draft"], before_ui["cursor"],
                          _ui_snapshot(self.state, "sess-a")["draft"],
                          _ui_snapshot(self.state, "sess-a")["cursor"]),
            "弹窗/询问": (before_ui["popup"], before_ui["popup"],
                          _ui_snapshot(self.state, "sess-a")["popup"],
                          _ui_snapshot(self.state, "sess-a")["popup"]),
            "未完成分页": (before_ui["page"], before_ui["pages"],
                           _ui_snapshot(self.state, "sess-a")["page"],
                           _ui_snapshot(self.state, "sess-a")["pages"]),
        }
        for name, pair in checks.items():
            self.assertEqual(pair[0], pair[2], name)
            self.assertEqual(pair[1], pair[3], name)

    def test_ac2_tab_works_while_editing_and_keeps_draft(self):
        V.set_draft(self.state, "abc", cursor=3, session_id="sess-a")
        V.session_ui(self.state, "sess-a").editing = True
        self.assertTrue(M.handle_key(self.state, "tab", 8, 8))
        self.assertEqual(self.state.focus, 1)
        self.assertTrue(V.session_ui(self.state, "sess-a").editing)
        self.assertEqual(V.session_ui(self.state, "sess-a").draft, "abc")
        M.handle_key(self.state, "shift+tab", 8, 8)
        self.assertEqual(self.state.focus, 0)
        self.assertEqual(V.session_ui(self.state, "sess-a").cursor, 3)

    def test_ac2_edit_keys_keep_draft_and_cursor_per_session(self):
        # 编辑态：输入/退格/左右移动只作用于焦点会话
        M.handle_key(self.state, "i", 8, 8)
        self.assertTrue(V.session_ui(self.state, "sess-a").editing)
        for ch in ("h", "i"):
            M.handle_key(self.state, ch, 8, 8)
        self.assertEqual(V.session_ui(self.state, "sess-a").draft, "hi")
        M.handle_key(self.state, "left", 8, 8)
        M.handle_key(self.state, "backspace", 8, 8)
        self.assertEqual(V.session_ui(self.state, "sess-a").draft, "i")
        M.handle_key(self.state, "esc", 8, 8)
        self.assertFalse(V.session_ui(self.state, "sess-a").editing)
        self.assertEqual(V.session_ui(self.state, "sess-a").draft, "i")

    def test_ac7_selection_changes_background_only(self):
        # 选一个当前可见的尾部块（30 行终端下焦点区只显示尾部 14 条）
        frame_off = M.render_monitor(self.state, 100, 30, now=1300.0)
        self.assertTrue(V.select_event(self.state, 20, "sess-a"))
        frame_on = M.render_monitor(self.state, 100, 30, now=1300.0)

        # 前景色 + 文本逐字节不变（去掉背景参数后整帧相等）
        self.assertEqual([_strip_bg(line) for line in frame_off],
                         [_strip_bg(line) for line in frame_on])
        # 但确实出现了背景差异，且差异行就是被选中的块
        diff = [i for i, (a, b) in enumerate(zip(frame_off, frame_on)) if a != b]
        self.assertTrue(diff)
        selected = [i for i in diff if "#20 " in U.plain(frame_on[i])]
        self.assertTrue(selected)
        self.assertIn("48;", frame_on[selected[0]])
        self.assertEqual(U.plain(frame_off[selected[0]]),
                         U.plain(frame_on[selected[0]]))


class ThrottleAndRealtimeTest(unittest.TestCase):
    """AC136.73.3：几十会话同时刷时，底部可节流，焦点必须实时。"""

    def setUp(self):
        I.set_language("zh", persist=False)

    def tearDown(self):
        I.reset_override()

    def _many_sessions(self):
        state = M.MonitorState(started_at=1000.0)
        _seed(state, "focus", 50, 1, 1000.0)
        for j in range(40):
            sid = "s%02d" % j
            for i in range(20):
                M.apply_event(state, _token(sid, i + 1, ts=1000.0),
                              now=1000.0)
        state.focus = 0
        return state

    def test_ac3_focus_forces_frame_other_sessions_do_not(self):
        state = self._many_sessions()
        mon = M.Monitor(fps=12.0, state=state)
        self.assertIsNotNone(mon.tick(120, 30, now=100.0))

        # 非焦点事件：未到 1/12 秒，必须返回 None（状态栏可慢半拍）
        M.apply_event(state, _token("s00", 9001, ts=100.01), now=100.01)
        self.assertIsNone(mon.tick(120, 30, now=100.01))
        # 焦点事件：同样未到期，但必须强制出帧（焦点视图实时）
        M.apply_event(state, _token("focus", 9002, ts=100.02), now=100.02)
        self.assertIsNotNone(mon.tick(120, 30, now=100.02))
        self.assertEqual(mon.forced_frames, 1)
        self.assertGreaterEqual(mon.last_frame_ms, 0.0)
        self.assertEqual(mon.rendered_frames, 2)

        # 2 秒背景流量（40 会话，120Hz tick）：出帧次数应贴着 12fps
        mon2 = M.Monitor(fps=12.0, state=state)
        mon2.tick(120, 30, now=200.0)
        emitted = 0
        for k in range(1, 241):
            now = 200.0 + k / 120.0
            M.apply_event(state, _token("s00", 10000 + k, ts=now), now=now)
            if mon2.tick(120, 30, now=now) is not None:
                emitted += 1
        self.assertGreaterEqual(emitted, 20)
        self.assertLessEqual(emitted, 30)
        self.assertGreater(mon2.throttled_ticks, 150)
        bg_rate = emitted / 2.0

        # 1 秒焦点流量（60Hz tick）：每次都强制，焦点重绘率 ~60fps
        mon3 = M.Monitor(fps=12.0, state=state)
        mon3.tick(120, 30, now=300.0)
        emitted_focus = 0
        for k in range(1, 61):
            now = 300.0 + k / 60.0
            M.apply_event(state, _token("focus", 20000 + k, ts=now), now=now)
            if mon3.tick(120, 30, now=now) is not None:
                emitted_focus += 1
        self.assertGreaterEqual(emitted_focus, 58)
        self.assertGreater(mon3.forced_frames, 50)

        # 实测数字留给 REPORT（单帧耗时取真实 perf_counter）
        type(self).metrics = {
            "background_redraws_per_sec": bg_rate,
            "focus_redraws_per_sec": emitted_focus,
            "last_frame_ms": mon3.last_frame_ms,
            "avg_frame_ms": mon3.avg_frame_ms,
            "max_frame_ms": mon3.max_frame_ms,
            "throttled_ticks": mon2.throttled_ticks,
        }


class StatusBarSnapshotTest(unittest.TestCase):
    """AC136.73.4：8 会话（1 待审批、1 报错）快照与真实状态一致。"""

    def setUp(self):
        I.set_language("zh", persist=False)
        self.state = M.MonitorState(started_at=1000.0)

    def tearDown(self):
        I.reset_override()

    def test_ac4_eight_session_status_bar(self):
        for i in range(8):
            _seed(self.state, "sess-%d" % i, 3, 1 + i * 10, 1000.0)
        # 1 个待审批、1 个报错、1 个已完成
        M.apply_event(self.state, _approval("sess-2", 300, 1300.0), now=1300.0)
        M.apply_event(self.state, _session_state("sess-5", "error", 301, 1301.0),
                      now=1301.0)
        M.apply_event(self.state, _session_state("sess-7", "done", 302, 1302.0),
                      now=1302.0)
        self.state.focus = 2

        counts = V.status_counts(self.state)
        self.assertEqual(counts["sessions"], 8)
        self.assertEqual(counts["pending"], 1)
        self.assertEqual(counts["errors"], 1)
        self.assertEqual(counts["focus"], "sess-2")
        self.assertEqual(M.active_count(self.state), 6)

        frame = M.render_monitor(self.state, 120, 30, now=1400.0)
        plain = _plain(frame)
        self.assertEqual(len(frame), 30)
        for line in frame:
            self.assertLessEqual(U.dw(line), 120, repr(U.plain(line)))

        status = plain[-2]
        self.assertIn(M.t("monitor.status.sessions", n=8), status)
        self.assertIn(M.t("monitor.hint.approval_pending", n=1), status)
        self.assertIn(M.t("monitor.status.errors", n=1), status)
        self.assertIn(M.t("monitor.top.focus", id="sess-2"), status)
        # 顶栏活跃数 = 8 - 1 error - 1 done = 6
        self.assertIn(M.t("monitor.top.sessions", n=6), plain[0])


class CounterexampleTest(unittest.TestCase):
    """AC136.73.5 / .6：两个反例。"""

    def setUp(self):
        I.set_language("zh", persist=False)
        self.state = M.MonitorState(started_at=1000.0)

    def tearDown(self):
        I.reset_override()

    def test_ac5_backlog_while_unfocused_no_misalign_no_loss(self):
        _seed(self.state, "sess-a", 10, 1, 1000.0)
        _seed(self.state, "sess-b", 5, 100, 1100.0)
        self.state.focus = 0
        # 切到 B
        M.handle_key(self.state, "tab", 8, 10)
        self.assertEqual(self.state.focus, 1)

        # A 在后台狂刷 180 条（仍在 200 条有界窗内）
        for i in range(180):
            M.apply_event(self.state, _token("sess-a", 11 + i,
                                             ts=1200.0 + i),
                          now=1200.0 + i)
        M.handle_key(self.state, "shift+tab", 8, 10)
        self.assertEqual(self.state.focus, 0)

        frame = M.render_monitor(self.state, 100, 24, now=1500.0)
        plain = _plain(frame)
        self.assertEqual(len(frame), 24)
        for line in frame:
            self.assertLessEqual(U.dw(line), 100, repr(U.plain(line)))
        self.assertIn("#190", "\n".join(plain))
        self.assertTrue(V.session_ui(self.state, "sess-a").follow)
        seqs = [line.seq for line in self.state.sessions["sess-a"].events]
        self.assertEqual(len(seqs), 190)
        self.assertEqual(seqs, list(range(1, 191)))

    def test_ac5_follow_off_keeps_window_stable_as_backlog_grows(self):
        _seed(self.state, "sess-a", 30, 1, 1000.0)
        _seed(self.state, "sess-b", 5, 500, 1100.0)
        self.state.focus = 0
        V.set_follow(self.state, False, "sess-a", body_rows=10)
        V.scroll_focus(self.state, -3, 10, "sess-a")
        anchor = V.session_ui(self.state, "sess-a").scroll_anchor_seq

        M.handle_key(self.state, "tab", 8, 10)
        for i in range(100):
            M.apply_event(self.state, _token("sess-a", 31 + i,
                                             ts=1200.0 + i),
                          now=1200.0 + i)
        M.handle_key(self.state, "shift+tab", 8, 10)

        region = "\n".join(_focus_region(
            M.render_monitor(self.state, 100, 24, now=1500.0)))
        self.assertIn("#%d" % anchor, region)
        self.assertNotIn("#130", region)          # 新输出没有把窗口顶走
        self.assertEqual(V.session_ui(self.state, "sess-a").scroll_anchor_seq,
                         anchor)

    def test_ac6_done_while_unfocused_is_not_rendered_running(self):
        _seed(self.state, "sess-a", 5, 1, 1000.0)
        _seed(self.state, "sess-b", 5, 100, 1100.0)
        self.state.focus = 0
        M.handle_key(self.state, "tab", 8, 10)          # 焦点在 B
        M.apply_event(self.state, _session_state("sess-a", "done", 200, 1200.0),
                      now=1200.0)
        self.assertEqual(M.active_count(self.state), 1)
        M.handle_key(self.state, "shift+tab", 8, 10)    # 切回 A
        plain = _plain(M.render_monitor(self.state, 100, 24, now=1300.0))
        title = plain[2]
        self.assertIn(M.t("monitor.state.done"), title)
        self.assertNotIn(M.t("monitor.state.running"), title)

    def test_ac6_error_while_unfocused_is_not_rendered_running(self):
        _seed(self.state, "sess-a", 5, 1, 1000.0)
        _seed(self.state, "sess-b", 5, 100, 1100.0)
        self.state.focus = 0
        M.handle_key(self.state, "tab", 8, 10)
        M.apply_event(self.state, _session_state("sess-a", "error", 200, 1200.0),
                      now=1200.0)
        M.handle_key(self.state, "shift+tab", 8, 10)
        plain = _plain(M.render_monitor(self.state, 100, 24, now=1300.0))
        self.assertIn(M.t("monitor.state.failed"), plain[2])
        self.assertNotIn(M.t("monitor.state.running"), plain[2])
        self.assertEqual(V.status_counts(self.state)["errors"], 1)
        self.assertEqual(M.active_count(self.state), 1)


class IncrementalContractTest(unittest.TestCase):
    """AC136.73.8：渲染纯函数、旧调用签名仍可用（增量不是重写）。"""

    def setUp(self):
        I.set_language("zh", persist=False)
        self.state = M.MonitorState(started_at=1000.0)
        _seed(self.state, "sess-a", 12, 1, 1000.0)
        _seed(self.state, "sess-b", 4, 100, 1100.0)

    def tearDown(self):
        I.reset_override()

    def test_ac8_render_is_pure_and_ui_untouched(self):
        V.set_draft(self.state, "draft", cursor=2, session_id="sess-a")
        V.select_event(self.state, 5, "sess-a")
        before = _ui_snapshot(self.state, "sess-a")
        first = M.render_monitor(self.state, 100, 30, now=1200.0)
        second = M.render_monitor(self.state, 100, 30, now=1200.0)
        self.assertEqual(first, second)
        self.assertEqual(_ui_snapshot(self.state, "sess-a"), before)

    def test_ac8_old_handle_key_signature_still_works(self):
        self.assertTrue(M.handle_key(self.state, "tab", 8))
        self.assertEqual(self.state.focus, 1)
        self.assertTrue(M.handle_key(self.state, "shift+tab", 8, 4))
        self.assertEqual(self.state.focus, 0)


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
"""tests/tui_supervisor_test.py — [L15] 多会话监控大屏单测。

钉住六件事（与任务验收逐条对应）：

  T1 纯函数渲染    ``len(lines) == rows`` 且每行 ``U.dw(line) == cols``；
                   光标落在可视区内，空快照/最小尺寸不崩。
  T2 差量重绘      首帧全量；只改一个会话尾行时，计划里只有那一行；
                   画面不变时计划为空。
  T3 节流合并      假时钟；窗口内多次 ``request`` 只出一帧，
                   合并数 ``coalesced`` 与事件数/帧数闭合。
  T4 Tab 循环      ``\\t`` 前进、``\\x1b[Z`` 后退，首尾循环；其他键不消费。
  T5 选中不变前景  比较对是**同一条会话**：它在聚焦位置与普通位置渲染时，
                   前景 ``\\x1b[38;`` 段逐字节相同，只有背景 SGR 变化（项目硬约束）。
  T6 带顺序        按「要不要人动手」排序（waiting_approval / failed 最先），
                   且顺序只由会话集合决定：窗口变窄只从尾部截断，不重排。

运行：cd xlly-harness && python tests/tui_supervisor_test.py
"""
import atexit
import os
import re
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# 独立数据根 + 固定语言/配色：不污染用户目录，也不让颜色档位漂移。
_DATA = tempfile.mkdtemp(prefix="xlly-sup-test-")
atexit.register(shutil.rmtree, _DATA, True)
os.environ["XLLY_DATA"] = _DATA
os.environ["XLLY_LANG"] = "zh"
os.environ["XLLY_CLI_COLOR"] = "256"

from xlly_harness.cli import tui_supervisor as S   # noqa: E402
from xlly_harness.cli import ui_spec as U          # noqa: E402
from xlly_harness.i18n import missing_keys, t       # noqa: E402


def _sess(sid, state="idle", lines=("boot",), tokens=0, pending=0):
    return S.SessionView(sid=sid, state=state, tokens=tokens,
                         pending=pending, lines=tuple(lines))


def _snap(sessions, focus=0, now=0.0):
    return S.SupervisorSnapshot(sessions=tuple(sessions), focus=focus, now=now)


def _marker_count(line):
    glyphs = {U.glyph(name) for name in
              ("tool_dot", "warn", "bullet", "ok", "cross")}
    plain = U.plain(line)
    return sum(plain.count(g) for g in glyphs)


#: 会话带里每个 chip 由 ``U.style`` 上色，**恒以 ``U._RST`` 收尾**，所以按
#: reset 切段：每段恰好是一个 chip 的「上色前缀 + 文本」。焦点态在 reset 之后
#: 回注的背景会落到下一段开头，不参与本段的前景比较（这正是要证明的点：
#: 焦点只增加背景，前景段一字不改）。SGR 序列里不含空格，双空格切分不可靠
#: 就是因为回注的背景正好插在两个 chip 之间的那两个空格之间。
_FG_38 = re.compile(r"\x1b\[38;[0-9;]*m")


def _chip_of(line, sid):
    """取出会话带里包含 ``sid`` 的那个 chip 原文（含它的前景 SGR）。"""
    for part in line.split(U._RST):
        if sid in U.plain(part):
            return part
    raise AssertionError("会话带里找不到 %r：%r" % (sid, line))


def _non_bg(params):
    """去掉背景参数（40-47 / 100-107 / 48;… / 49），保留其余 SGR。"""
    kept, i = [], 0
    while i < len(params):
        item = params[i]
        if item == "48":
            i += 3 if (i + 1 < len(params) and params[i + 1] == "5") else 5
            continue
        if item == "49":
            i += 1
            continue
        if item.isdigit() and (40 <= int(item) <= 47 or 100 <= int(item) <= 107):
            i += 1
            continue
        kept.append(item)
        i += 1
    return kept


def _strip_bg(text):
    """移除所有背景 SGR；前景/重置/文本原样保留。"""
    def repl(match):
        kept = _non_bg([p for p in match.group(1).split(";") if p])
        return ("\x1b[" + ";".join(kept) + "m") if kept else ""
    return re.sub(r"\x1b\[([0-9;]*)m", repl, text)


def _band_sids(band, sids):
    """按在带上出现的列位置，返回实际可见的 sid 顺序。"""
    seen = [(U.plain(band).index(s), s) for s in sids if s in U.plain(band)]
    return [s for _pos, s in sorted(seen)]


class FakeClock:
    def __init__(self, now=0.0):
        self.now = now

    def __call__(self):
        return self.now


class ShapeTest(unittest.TestCase):
    """T1：行数 / 宽度 / 光标 / 边界尺寸。"""

    def setUp(self):
        self.snap = _snap([
            _sess("alpha", "running", ("a1", "a2"), tokens=120),
            _sess("beta", "waiting_approval", ("b1",), pending=1, tokens=80),
            _sess("gamma", "idle", (), tokens=10),
            _sess("delta", "done", ("d1",), tokens=40),
            _sess("eps", "failed", ("e1",), tokens=5),
        ], focus=1, now=0.0)

    def test_rows_and_widths_match_request(self):
        for cols, rows in ((80, 24), (40, 8), (20, 3), (10, 2), (5, 1), (1, 1)):
            with self.subTest(cols=cols, rows=rows):
                frame = S.render(self.snap, cols, rows)
                self.assertEqual(len(frame.lines), rows)
                for line in frame.lines:
                    self.assertEqual(U.dw(line), cols)
                row, col = frame.cursor
                self.assertGreaterEqual(row, 1)
                self.assertLessEqual(row, rows)
                self.assertGreaterEqual(col, 1)
                self.assertLessEqual(col, max(1, cols))

    def test_empty_snapshot_is_safe(self):
        frame = S.render(_snap(()), 30, 6)
        self.assertEqual(len(frame.lines), 6)
        self.assertIn(t("tui.supervisor.focus.empty"),
                      U.plain("\n".join(frame.lines)))
        self.assertEqual(frame.cursor, (6, 1))

    def test_top_bar_counts_and_clock(self):
        frame = S.render(self.snap, 100, 8)
        top = U.plain(frame.lines[0])
        # idle/running/waiting_approval 都是「还活着」；done/failed 才是终态
        self.assertIn(t("tui.supervisor.top.sessions", n=3), top)
        self.assertIn(t("tui.supervisor.top.approvals", n=1), top)
        self.assertIn(t("tui.supervisor.top.tokens", n=255), top)
        self.assertRegex(top, r"\d{2}:\d{2}:\d{2}")

    def test_focus_view_follows_tail(self):
        long_lines = tuple("row-%02d" % i for i in range(50))
        snap = _snap([_sess("x", "running", long_lines)], focus=0)
        frame = S.render(snap, 40, 10)
        body = "\n".join(U.plain(x) for x in frame.lines[2:-1])
        self.assertIn("row-49", body)
        self.assertNotIn("row-00", body)

    def test_multiline_event_text_stays_one_physical_line(self):
        snap = _snap([_sess("multi", "running", ("a\nb\tc\rd", "tail"))], focus=0)
        frame = S.render(snap, 30, 8)
        for line in frame.lines:
            self.assertEqual(U.dw(line), 30)
            for ctrl in ("\n", "\r", "\t"):
                self.assertNotIn(ctrl, line)
        joined = "\n".join(U.plain(x) for x in frame.lines)
        # 换行拆成两条事件行；制表/回车压成空格（仍为同一物理行）
        self.assertIn("a", joined)
        self.assertIn("b c d", joined)
        self.assertIn("tail", joined)

    def test_band_sid_with_control_chars_is_sanitized(self):
        frame = S.render(_snap([_sess("bad\nid\tx")], focus=0), 30, 4)
        band = frame.lines[-1]
        self.assertEqual(U.dw(band), 30)
        self.assertNotIn("\n", band)
        self.assertNotIn("\t", band)


class FocusTest(unittest.TestCase):
    """T4：Tab / Shift-Tab 循环。"""

    def setUp(self):
        self.snap = _snap([_sess("s%d" % i) for i in range(4)], focus=0)

    def test_tab_cycles_forward_and_wraps(self):
        seen, cur = [], self.snap
        for _ in range(4):
            cur, used = S.handle_key(cur, "\t")
            self.assertTrue(used)
            seen.append(S.focus_index(cur))
        self.assertEqual(seen, [1, 2, 3, 0])

    def test_shift_tab_cycles_backward(self):
        cur, used = S.handle_key(self.snap, "\x1b[Z")
        self.assertTrue(used)
        self.assertEqual(S.focus_index(cur), 3)
        cur = S.cycle_focus(cur, -1)
        self.assertEqual(S.focus_index(cur), 2)

    def test_other_keys_not_consumed(self):
        cur, used = S.handle_key(self.snap, "q")
        self.assertFalse(used)
        self.assertEqual(S.focus_index(cur), 0)

    def test_empty_sessions_keep_zero(self):
        empty = _snap(())
        self.assertEqual(S.focus_index(empty), -1)
        self.assertEqual(S.focus_index(S.cycle_focus(empty, 1)), -1)


class BandTest(unittest.TestCase):
    """T6：会话带顺序 / 干预优先 / 截断只删尾部 / 省略数。"""

    def test_band_keeps_order_without_overflow(self):
        snap = _snap([_sess("aa"), _sess("bb"), _sess("cc")], focus=0)
        band = U.plain(S.render(snap, 80, 6).lines[-1])
        positions = [band.index(x) for x in ("aa", "bb", "cc")]
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn(t("tui.supervisor.band.more", n=1), band)

    def test_intervention_states_rank_first(self):
        """裁决④：需要人动手的（waiting_approval / failed）排在能自走的前面。"""
        order = ["running", "pending", "paused", "failed", "waiting_approval", "done"]
        # sid 必须 ≤ ``_SID_MAX``（16 列），否则会被 chip 截断，这里取不到。
        names = ["run", "pend", "pause", "fail", "wa", "done"]
        sessions = [_sess("s-%s" % n, st) for st, n in zip(order, names)]
        band = S.render(_snap(sessions, focus=0), 80, 6).lines[-1]
        seen = _band_sids(band, [s.sid for s in sessions])
        self.assertEqual(seen, ["s-wa", "s-fail", "s-pause",
                                "s-pend", "s-run", "s-done"])

    def test_truncation_only_drops_tail(self):
        """裁决⑤：会话集合不变时，窗口变窄只从尾部删，前缀顺序一字不动。"""
        states = ["idle", "done", "failed", "running", "waiting_approval",
                  "idle", "done", "failed", "running", "idle", "done", "idle"]
        sessions = [_sess("sess-%02d" % i, st) for i, st in enumerate(states)]
        sids = [s.sid for s in sessions]
        snap = _snap(sessions, focus=4)
        wide = _band_sids(S.render(snap, 200, 8).lines[-1], sids)
        narrow = _band_sids(S.render(snap, 40, 8).lines[-1], sids)
        self.assertEqual(len(wide), 12)                  # 宽屏全部可见
        self.assertLess(len(narrow), 12)                 # 窄屏确实截断
        # 截断 = 取宽屏序列的前缀；不是重排后取前几个
        self.assertEqual(narrow, wide[:len(narrow)])

    def test_band_overflow_sorts_and_counts(self):
        states = ["idle", "done", "failed", "running", "waiting_approval",
                  "idle", "done", "failed", "running", "idle", "done", "idle"]
        sessions = [_sess("sess-%02d" % i, st) for i, st in enumerate(states)]
        snap = _snap(sessions, focus=4)
        frame = S.render(snap, 40, 8)
        band = U.plain(frame.lines[-1])
        match = re.search(r"另 (\d+) 个", band)
        self.assertIsNotNone(match, band)
        omitted = int(match.group(1))
        self.assertEqual(_marker_count(frame.lines[-1]) + omitted, 12)
        # 溢出时按状态优先级：waiting_approval 必须排到最前
        self.assertTrue(band.lstrip().startswith(U.glyph("warn")), band)
        # 焦点项可见时光标落在带上、且指向它的标记列
        self.assertEqual(frame.cursor[0], 8)
        self.assertGreater(frame.cursor[1], 1)


class RedrawTest(unittest.TestCase):
    """T2 / T3：差量 + 节流。"""

    def _snapshot(self, tick):
        return _snap([_sess("only", "running", ("head", "tick-%d" % tick))],
                     focus=0, now=0.0)

    def test_first_frame_is_full(self):
        redrawer = S.SupervisorRedrawer(40, 8, min_interval=0.0,
                                        clock=FakeClock())
        plan = redrawer.force(self._snapshot(0))
        self.assertTrue(plan.full)
        self.assertEqual(len(plan.rows), 8)

    def test_only_changed_rows_are_planned(self):
        redrawer = S.SupervisorRedrawer(40, 8, min_interval=0.0,
                                        clock=FakeClock())
        redrawer.force(self._snapshot(0))
        plan = redrawer.force(self._snapshot(1))
        self.assertFalse(plan.full)
        self.assertEqual(len(plan.rows), 1)
        # rows=8 → 正文 5 行（下标 2..6），尾行下标 6
        self.assertEqual(plan.rows[0].row, 6)
        self.assertIn("tick-1", plan.rows[0].text)

    def test_unchanged_frame_is_empty(self):
        redrawer = S.SupervisorRedrawer(40, 8, min_interval=0.0,
                                        clock=FakeClock())
        redrawer.force(self._snapshot(3))
        plan = redrawer.force(self._snapshot(3))
        self.assertFalse(plan)
        self.assertEqual(plan.rows, ())

    def test_throttle_merges_events(self):
        clock = FakeClock(0.0)
        redrawer = S.SupervisorRedrawer(40, 8, min_interval=0.1, clock=clock)
        for tick in range(3):
            redrawer.request(self._snapshot(tick))
        first = redrawer.poll()                 # 首帧立即出
        self.assertIsNotNone(first)
        self.assertEqual(redrawer.frames, 1)
        self.assertEqual(redrawer.coalesced, 2)

        clock.now = 0.05
        redrawer.request(self._snapshot(3))
        redrawer.request(self._snapshot(4))
        self.assertIsNone(redrawer.poll())      # 窗口内合并，不出帧
        self.assertEqual(redrawer.frames, 1)

        clock.now = 0.20
        second = redrawer.poll()
        self.assertIsNotNone(second)
        self.assertEqual(redrawer.frames, 2)
        self.assertEqual(redrawer.events, 5)
        self.assertEqual(redrawer.coalesced, 3)  # 5 个事件 -> 2 帧
        text = "\n".join(redrawer.last_frame.lines)
        self.assertIn("tick-4", text)           # 合并后取最新快照
        self.assertIsNone(redrawer.poll())      # 没有待处理事件

    def test_resize_forces_full_redraw(self):
        redrawer = S.SupervisorRedrawer(40, 8, min_interval=0.0,
                                        clock=FakeClock())
        redrawer.force(self._snapshot(0))
        redrawer.resize(30, 6)
        plan = redrawer.force(self._snapshot(0))
        self.assertTrue(plan.full)
        self.assertEqual(len(plan.rows), 6)


class SelectionTest(unittest.TestCase):
    """T5：选中只改背景，前景 SGR 一字节不动。

    [2026-11-10 裁决②] 比较对必须是**同一条会话**：它在「自己被聚焦」与
    「焦点在别处」两种渲染下的 ``\\x1b[38;`` 段。旧断言比的是「两张整行图的
    前景序列集合」——两个会话只是互相换了角色，集合自然相等，属于自证。
    """

    def setUp(self):
        self.sessions = [
            _sess("alpha", "running", ("a",)),
            _sess("beta", "idle", ("b",)),
            _sess("gamma", "done", ("c",)),
        ]

    def _band(self, focus):
        return S.render(_snap(self.sessions, focus=focus), 60, 6).lines[-1]

    def _fg_of(self, sid, focused):
        """同一条 chip 在聚焦 / 普通位置下的 ``\\x1b[38;`` 段（逐字节）。

        普通位置的做法是「把焦点挪到相邻会话」——同一个会话于是回到非选中
        渲染，两条结果只差一次 ``focus()`` 调用。
        """
        idx = [s.sid for s in self.sessions].index(sid)
        focus = idx if focused else (idx + 1) % len(self.sessions)
        return _FG_38.findall(_chip_of(self._band(focus), sid))

    def test_selected_session_fg_bytes_identical(self):
        for sid in ("alpha", "beta", "gamma"):
            with self.subTest(sid=sid):
                focused, normal = self._fg_of(sid, True), self._fg_of(sid, False)
                self.assertTrue(focused, "前景 SGR 为空，这条比对没有意义")
                self.assertEqual(focused, normal)

    def test_selected_session_only_background_differs(self):
        focused = _chip_of(self._band(0), "alpha") + U._RST   # alpha 被聚焦
        normal = _chip_of(self._band(1), "alpha") + U._RST    # alpha 在普通位置
        self.assertNotEqual(focused, normal)
        self.assertIn("\x1b[48;", focused)                    # 多了背景
        self.assertNotIn("\x1b[48;", normal)                  # 普通态没有背景
        # 最强的说法：把背景整段去掉后，两条的原始字节**完全相同**。
        self.assertEqual(_strip_bg(focused), _strip_bg(normal))
        self.assertEqual(U.plain(focused), U.plain(normal))

    def test_selected_text_unchanged(self):
        first, second = self._band(0), self._band(1)
        self.assertEqual(U.plain(first), U.plain(second))


class I18nTest(unittest.TestCase):
    """新增文案必须 10 语种齐全，且 key 真的存在于目录。"""

    KEYS = (
        "tui.supervisor.top.sessions",
        "tui.supervisor.top.approvals",
        "tui.supervisor.top.tokens",
        "tui.supervisor.top.clock",
        "tui.supervisor.focus.title",
        "tui.supervisor.focus.empty",
        "tui.supervisor.focus.stream_empty",
        "tui.supervisor.band.more",
    )

    def test_keys_have_all_languages(self):
        missing = set(missing_keys())
        for key in self.KEYS:
            self.assertNotIn(key, missing)
            self.assertNotEqual(t(key), key)


if __name__ == "__main__":
    unittest.main(verbosity=2)

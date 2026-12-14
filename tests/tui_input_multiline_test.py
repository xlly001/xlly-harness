# -*- coding: utf-8 -*-
"""R136.81 TUI 输入框：多行编辑 / 粘贴 / 历史 / 选中红线。

跑法（独立数据根，不污染真实目录）::

    set XLLY_DATA=%TEMP%\\xlly-ml-test
    python tests/tui_input_multiline_test.py -v

对应验收：AC136.81.1 ~ AC136.81.8。
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
import unicodedata
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

_TMP = tempfile.mkdtemp(prefix="xlly-ml-")
os.environ["XLLY_DATA"] = _TMP
os.environ["XLLY_CLI_COLOR"] = "truecolor"
os.environ.setdefault("XLLY_QUIET", "1")

from xlly_harness.cli import tui_composer_multiline as ML          # noqa: E402
from xlly_harness.cli import tui_composer_view as CV              # noqa: E402
from xlly_harness.cli import tui_frame as F                       # noqa: E402
from xlly_harness.cli import ui_spec as U                         # noqa: E402
from xlly_harness.cli import history as H                         # noqa: E402
from xlly_harness.cli.tui_composer import ComposerMixin           # noqa: E402
from xlly_harness.cli.tui_keys import KeysMixin                   # noqa: E402
from xlly_harness.cli.tui.terminal.input import (                 # noqa: E402
    PASTE_START, PASTE_END, posix_key, take_paste,
)
from xlly_harness.cli.tui.terminal.readers import win_console_keys  # noqa: E402

FAMILY = "\U0001F469\u200D\U0001F469\u200D\U0001F467\u200D\U0001F466"  # 👩‍👩‍👧‍👦
E_ACUTE = "e\u0301"                                                   # e + 组合附标


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


class _St:
    """最小状态桩：只放输入框/对话框/历史需要的字段。"""

    def __init__(self, text="", cur=None):
        self.composer = text
        self.cur = len(text) if cur is None else cur
        self.dialog = None
        self.mode = "normal"
        self.ph_idx = 0
        self.selection = None
        self.toast = ""
        self.toast_until = 0.0
        self.hint = ""
        self.hint_until = 0.0
        self.msgs = []
        self.cwd = "."


class _Host(KeysMixin, ComposerMixin):
    """把两个 mixin 拼成测试宿主；外部依赖全部留桩计数。"""

    def __init__(self, text="", cur=None):
        self.st = _St(text, cur)
        self.dirty = False
        self.history = []
        self.hist_pos = 0
        self._hist_draft = ""
        self.shell_hist = []
        self.shell_pos = 0
        self._paste_store = {}
        self._paste_seq = 0
        self._last_paste_key = None
        self._last_paste_at = 0.0
        self._composer_undo = []
        self._composer_redo = []
        self.submitted = []
        self.interrupted = 0
        self.handle_key_calls = 0
        self.notices = []
        self.commands_opened = 0
        self.files_opened = 0
        self.models_opened = 0
        self._persist_history = False

    # ── 宿主接口桩 ──
    def submit(self, text):
        self.submitted.append(text)

    def _notice(self, text, **kw):
        self.notices.append(str(text))

    def _toast(self, text, seconds=2.2):
        self.notices.append(str(text))

    def _open_commands(self):
        self.commands_opened += 1

    def _open_files(self):
        self.files_opened += 1

    def _open_models(self):
        self.models_opened += 1

    def _size(self):
        return (80, 24)

    def _cycle_model(self):
        pass

    def handle_key(self, k):
        self.handle_key_calls += 1


# ══════════════════════════════════════════════════════════
# AC136.81.1 多行编辑
# ══════════════════════════════════════════════════════════
class MultilineEditTest(unittest.TestCase):

    def test_newline_keys_insert_break_not_submit(self):
        for key in ("\x1b[13;2u", "\x0a"):
            self.assertEqual(posix_key(key.encode()), "newline", key)
        h = _Host("第一行")
        h._key_edit("newline")
        self.assertEqual(h.st.composer, "第一行\n")
        self.assertEqual(h.st.cur, len("第一行\n"))
        self.assertEqual(h.submitted, [], "换行不得触发提交")

    def test_windows_console_shift_enter_and_ctrl_j(self):
        # (down, repeat, vk, ch, state)
        shift_enter = [(True, 1, 13, "\r", 0x0010)]
        ctrl_j = [(True, 1, 74, "\n", 0x0008)]
        plain_enter = [(True, 1, 13, "\r", 0)]
        self.assertEqual(win_console_keys(shift_enter), ["newline"])
        self.assertEqual(win_console_keys(ctrl_j), ["newline"])
        self.assertEqual(win_console_keys(plain_enter), ["enter"])

    def test_home_end_are_line_scoped(self):
        text = "abc\ndefg\nhi"
        # 第 2 行中间
        cur = text.index("ef") + 1
        self.assertEqual(ML.edit(text, cur, "home"), ("abc\ndefg\nhi",
                                                      text.index("defg"), True))
        self.assertEqual(ML.edit(text, cur, "end"), ("abc\ndefg\nhi",
                                                     text.index("\nhi"), True))
        # Ctrl+A / Ctrl+E 与 Home/End 同义（单行时与旧行为一致）
        self.assertEqual(ML.edit(text, cur, "ctrl_a")[1], text.index("defg"))
        self.assertEqual(ML.edit(text, cur, "ctrl_e")[1], text.index("\nhi"))

    def test_ctrl_home_end_are_buffer_scoped(self):
        text = "abc\ndef"
        self.assertEqual(ML.edit(text, 5, "ctrl_home")[1], 0)
        self.assertEqual(ML.edit(text, 5, "ctrl_end")[1], len(text))
        # 键路由：Ctrl+Home/End → buf_home/buf_end
        h = _Host(text, 5)
        h._key_edit("ctrl+home")
        self.assertEqual(h.st.cur, 0)
        h._key_edit("ctrl+end")
        self.assertEqual(h.st.cur, len(text))

    def test_ctrl_u_k_are_line_scoped(self):
        text = "abc\ndef"
        self.assertEqual(ML.edit(text, 6, "ctrl_u"), ("abc\nf", 4, True))
        self.assertEqual(ML.edit(text, 6, "ctrl_k"), ("abc\nde", 6, True))

    def test_grapheme_delete(self):
        # 退格一次吃掉整个 ZWJ 家族（不能只删最后一个码点）
        text = "a" + FAMILY
        b, c, _ = ML.edit(text, len(text), "backspace")
        self.assertEqual(b, "a")
        self.assertEqual(c, 1)
        # Delete 同理
        b, c, _ = ML.edit("a" + FAMILY, 1, "delete")
        self.assertEqual(b, "a")
        # 组合附标整体删除（"xé" 的 é = e + U+0301，共 3 个码点）
        b, _, _ = ML.edit("x" + E_ACUTE, 3, "backspace")
        self.assertEqual(b, "x")


# ══════════════════════════════════════════════════════════
# AC136.81.2 显示宽度与光标列号（80/100/120 实测）
# ══════════════════════════════════════════════════════════
class WidthCursorTest(unittest.TestCase):

    def test_zwj_and_combining_are_not_miscounted(self):
        self.assertEqual(ML.cells(FAMILY), 2)
        self.assertEqual(ML.cells(E_ACUTE), 1)
        self.assertEqual(ML.cells("中文ab"), 6)
        # 反例：逐码点相加会把 ZWJ 每个算 1 列（旧算法 11 列）——证明修复不是空谈
        naive = sum(U.cw(ch) for ch in FAMILY)
        self.assertGreater(naive, 2, "旧算法应高估 ZWJ 序列宽度")

    def test_cursor_never_splits_cluster(self):
        text = "a" + FAMILY + "b"
        # 从 b 处左移一次，落在家族之前或之后都不能落在序列中间
        cur = len(text)
        b, cur, _ = ML.edit(text, cur, "left")
        self.assertEqual(text[cur:], "b")
        _, cur2, _ = ML.edit(text, cur, "left")
        self.assertEqual(cur2, 1)

    def test_cursor_columns_at_80_100_120(self):
        # 60 个汉字 = 120 列；再跟 "ab" 共 122 列，三种宽度都会折行
        text = "中" * 60 + "ab"
        rows = []
        for cols in (80, 100, 120):
            st = _St(text)
            comp = CV.composer_layout(st, cols)
            rows.append((cols, comp["w"], comp["avail"],
                         comp["line"], comp["col"], len(comp["lines"])))
            self.assertEqual(comp["col"], ML.cursor_pos(
                text, len(text), comp["avail"])[1])
        print("\n[80/100/120 列光标实测] cols, w, avail, line, col, 可见行数")
        for r in rows:
            print("  " + ", ".join(str(x) for x in r))
        got = {r[0]: (r[3], r[4]) for r in rows}
        self.assertEqual(got[80], (1, 44))    # 120-78=42，再 +2
        self.assertEqual(got[100], (1, 24))   # 120-98=22，再 +2
        self.assertEqual(got[120], (1, 4))    # 120-118=2，再 +2

    def test_emoji_cursor_column(self):
        # 3 个家族 = 6 列，后接 "x"
        text = FAMILY * 3 + "x"
        self.assertEqual(ML.cursor_pos(text, len(text), 0), (0, 7))
        st = _St(text)
        comp = CV.composer_layout(st, 80)
        self.assertEqual(comp["col"], 7)


# ══════════════════════════════════════════════════════════
# AC136.81.3 / .4 括号粘贴与注入反例
# ══════════════════════════════════════════════════════════
class PasteTest(unittest.TestCase):

    def test_bracketed_paste_is_one_paste_event(self):
        payload = "第一行\n第二行".encode("utf-8")
        seq = PASTE_START + payload + PASTE_END
        got, used = take_paste(seq)
        self.assertEqual(got, ("paste", payload.decode("utf-8")))
        self.assertEqual(used, len(seq))
        self.assertEqual(take_paste(b"plain-key"), (None, 0))

    def test_paste_is_never_dispatched_as_keys(self):
        payload = b"a\r\nb"
        seq = PASTE_START + payload + PASTE_END
        k, _ = take_paste(seq)
        host = _Host()
        # 复刻 tui_render 的分派顺序：paste 先走 _insert_paste，绝不进 handle_key
        if isinstance(k, tuple) and k and k[0] == "paste":
            host._insert_paste(str(k[1]))
        else:
            host.handle_key(k)
        self.assertEqual(host.handle_key_calls, 0)
        self.assertEqual(host.st.composer, "a\nb")
        self.assertEqual(host.submitted, [])

    def test_injection_bytes_cannot_become_commands(self):
        payload = (b"echo hi\x1b[31m\r\nnext\x03line"
                   b"\x1b]0;title\x07tail")
        seq = PASTE_START + payload + PASTE_END
        k, used = take_paste(seq)
        self.assertEqual(k[0], "paste")
        self.assertEqual(used, len(seq))

        host = _Host()
        host._insert_paste(str(k[1]))
        text = host.st.composer
        # 反例红线：ESC / CR / Ctrl+C / BEL 一个都不许留在正文里
        for bad in ("\x1b", "\r", "\x03", "\x07"):
            self.assertNotIn(bad, text)
        # 换行保留、可见文字保留
        self.assertEqual(text.count("\n"), 1)
        self.assertIn("echo hi", text)
        self.assertIn("nextline", text)
        self.assertIn("tail", text)
        # 没有被解释成命令 / 中断 / 提交
        self.assertEqual(host.submitted, [])
        self.assertEqual(host.interrupted, 0)
        self.assertEqual(host.handle_key_calls, 0)

    def test_paste_multiline_keeps_newlines(self):
        text = ML.sanitize_paste("a\r\nb\rc\n\nd")
        self.assertEqual(text, "a\nb\nc\n\nd")
        host = _Host()
        host._insert_paste(text)
        self.assertEqual(host.st.composer, "a\nb\nc\n\nd")

    def test_bracketed_paste_is_enabled_in_terminal_host(self):
        with open(os.path.join(_ROOT, "xlly_harness", "cli", "tui",
                               "terminal", "host.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn("?2004h", src)
        self.assertIn("?2004l", src)


# ══════════════════════════════════════════════════════════
# AC136.81.5 历史
# ══════════════════════════════════════════════════════════
class HistoryTest(unittest.TestCase):

    def test_dedupe_keeps_newest_and_cap(self):
        self.assertEqual(ML.normalize_history(["a", "b", "a", "c", "b"]),
                         ["a", "c", "b"])
        self.assertEqual(ML.normalize_history(["a", "b", "c", "d"], cap=2),
                         ["c", "d"])
        self.assertEqual(ML.normalize_history(["", " ", "x"]), ["x"])
        self.assertEqual(ML.HISTORY_CAP, H.MAX_ITEMS)

    def test_up_down_navigation(self):
        h = _Host()
        h.history = ["一", "二", "二", "三"]
        h.hist_pos = len(h.history)
        h._hist_move(-1)
        self.assertEqual(h.st.composer, "三")
        h._hist_move(-1)
        self.assertEqual(h.st.composer, "二")
        h._hist_move(-1)
        self.assertEqual(h.st.composer, "一", "重复条目不得再出现一次")
        h._hist_move(-1)
        self.assertEqual(h.st.composer, "一")
        h._hist_move(+1)
        self.assertEqual(h.st.composer, "二")
        h._hist_move(+1)
        h._hist_move(+1)
        self.assertEqual(h.st.composer, "", "回到末尾应恢复草稿")

    def test_ctrl_r_prefix_search(self):
        h = _Host("/bu")
        h.history = ["/build", "/help", "/build all", "/bug"]
        h._open_histsearch()
        labels = [it["label"] for it in h.st.dialog["items"]]
        self.assertEqual(labels, ["/bug", "/build all", "/build"])
        for it in h.st.dialog["items"]:
            self.assertTrue(it["label"].startswith("/bu"))

    def test_ctrl_r_falls_back_when_no_prefix_match(self):
        h = _Host("zzz")
        h.history = ["/build", "/help"]
        h._open_histsearch()
        self.assertEqual(len(h.st.dialog["items"]), 2)

    def test_history_is_shared_across_sessions_via_cli_history(self):
        H.append(["新二", "新一"])       # 新在前
        h = _Host()
        h._load_persistent_history()
        self.assertEqual(h.history, ["新一", "新二"])
        self.assertTrue(h._persist_history)
        # 落盘前归一：重复条目只写一次
        h.history = ["a", "b", "a"]
        h._save_history()
        # 文件是"旧在前、新在后"；load() 反过来给"新在前"
        self.assertEqual(H.load(), ["a", "b"])


# ══════════════════════════════════════════════════════════
# AC136.81.6 输入法 / 快捷键冲突
# ══════════════════════════════════════════════════════════
class ImeAndBindingTest(unittest.TestCase):

    def test_ime_multi_char_commit_never_triggers_command(self):
        for chunk in ("你好", "ni3", "!请解释", "/help 一下", "@文件"):
            h = _Host()
            h._key_char(("char", chunk))
            self.assertEqual(h.commands_opened, 0, chunk)
            self.assertEqual(h.files_opened, 0, chunk)
            self.assertEqual(h.st.mode, "normal", chunk)
            self.assertEqual(h.st.composer, chunk)
            self.assertEqual(h.submitted, [])

    def test_single_char_triggers_still_work(self):
        h = _Host()
        h._key_char(("char", "!"))
        self.assertEqual(h.st.mode, "shell")
        h2 = _Host()
        h2._key_char(("char", "/"))
        self.assertEqual(h2.commands_opened, 1)
        h3 = _Host()
        h3._key_char(("char", "@"))
        self.assertEqual(h3.files_opened, 1)

    def test_no_duplicate_or_conflicting_bindings(self):
        with open(os.path.join(_ROOT, "xlly_harness", "cli", "tui_keys.py"),
                  encoding="utf-8") as f:
            src = f.read()
        for key in ('k == "newline"', '"ctrl+home"', '"ctrl+end"'):
            self.assertEqual(src.count(key), 1, "键 %s 出现次数应恰为 1" % key)
        # 新旧编辑键集合（Ctrl+W/U/K/A/E 均已有唯一落点）
        from xlly_harness.cli.lineedit import _SIMPLE
        for name in ("ctrl_w", "ctrl_u", "ctrl_k", "ctrl_a", "ctrl_e"):
            self.assertIn(name, _SIMPLE)
        # ^W 仍是删前一个词，^U 已改为删到**本行**行首（多行语义）
        self.assertEqual(ML.edit("abc def", 7, "ctrl_w"), ("abc ", 4, True))
        self.assertEqual(ML.edit("abc\ndef", 6, "ctrl_u"), ("abc\nf", 4, True))


# ══════════════════════════════════════════════════════════
# AC136.81.8 选中红线
# ══════════════════════════════════════════════════════════
class SelectionRedLineTest(unittest.TestCase):

    def _line(self):
        return "\x1b[48;5;17m\x1b[38;5;250mhello world\x1b[0m"

    def test_strip_bg_removes_only_background(self):
        s = "\x1b[48;5;240m\x1b[38;5;250mX\x1b[49m\x1b[0m"
        self.assertEqual(ML.strip_bg_sgr(s), "\x1b[38;5;250mX\x1b[0m")

    def test_selection_changes_background_only(self):
        U.set_theme("dark")
        frame = [self._line(), "\x1b[38;5;200msecond\x1b[0m"]
        st = _St()
        st.selection = {"y0": 1, "y1": 1, "x0": 2, "x1": 6}
        out = F.apply_selection(list(frame), st)
        # y=1 对应 frame[0]
        self.assertEqual(out[1], frame[1], "未选中行必须逐字节不变")
        self.assertNotEqual(out[0], frame[0], "选中行应有背景高亮")
        # 红线：去掉背景后整帧逐字节相等
        self.assertEqual(ML.strip_bg_sgr(out[0]),
                         ML.strip_bg_sgr(frame[0]))
        # 前景序列一个不多一个不少
        fg = re.compile(r"\x1b\[(?:38;[0-9;]+|3[0-9]|9[0-9]|0|m)")
        self.assertEqual(fg.findall(out[0]), fg.findall(frame[0]))

    def test_selected_bg_sequence_is_background_only(self):
        U.set_theme("dark")
        line = self._line()
        seq = F._sel_bg_for_segments([(line, 2, 6)])
        self.assertRegex(seq, r"^\x1b\[(?:4[0-7]|10[0-7]|49|48;[0-9;]+)m$")

    def test_wide_char_selection_keeps_text_identical(self):
        U.set_theme("dark")
        line = U.style("中文" * 3, "text")
        st = _St()
        st.selection = {"y0": 1, "y1": 1, "x0": 1, "x1": 5}
        out = F.apply_selection([line], st)
        self.assertEqual(U.plain(out[0]), U.plain(line))
        self.assertEqual(ML.strip_bg_sgr(out[0]), ML.strip_bg_sgr(line))


if __name__ == "__main__":
    unittest.main(verbosity=2)

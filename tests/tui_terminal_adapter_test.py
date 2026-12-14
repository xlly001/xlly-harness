# -*- coding: utf-8 -*-
"""终端适配层契约测试（不依赖真终端）。

覆盖：profile/能力探测与覆盖、ANSI 构造、dumb 降级、legacy 兼容适配器、
TerminalSession services 委派、registry 选择。
运行：python tests/tui_terminal_adapter_test.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from xlly_harness.cli.tui.terminal import ansi
from xlly_harness.cli.tui.terminal.base import (
    KeyEvent, MouseEvent, PasteEvent, ResizeEvent, TerminalCapabilities,
    TerminalServices,
)
from xlly_harness.cli.tui.terminal.capabilities import (
    detect_capabilities, detect_profile, terminal_summary,
)
from xlly_harness.cli.tui.terminal.dumb import DumbTerminalAdapter
from xlly_harness.cli.tui.terminal.registry import build_terminal_session
from xlly_harness.cli.tui.terminal.session import TerminalSession
from xlly_harness.cli.tui.terminal.testing import FakeTerminalAdapter

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


def _caps(env, platform="linux", tty=True, config=None):
    return detect_capabilities(env=env, platform_key=platform, is_tty=tty,
                               config=config)


def t1_profiles():
    print("T1 终端 profile/能力矩阵")
    cases = [
        ("wt", {"WT_SESSION": "x"}, "win", "wt", "windows-vt", True, True),
        ("vscode", {"TERM_PROGRAM": "vscode", "TERM": "xterm-256color"},
         "linux", "vscode", "posix", True, True),
        ("kitty", {"KITTY_WINDOW_ID": "1", "TERM": "xterm-kitty",
                   "COLORTERM": "truecolor"}, "linux", "kitty", "posix", True, True),
        ("tmux", {"TMUX": "1", "TERM": "screen-256color"}, "linux",
         "tmux", "posix", True, True),
        ("ssh", {"SSH_CONNECTION": "a b c d", "TERM": "xterm-256color"},
         "linux", "ssh", "posix", True, True),
        ("termux", {"TERMUX_VERSION": "1", "PREFIX": "/data/data/com.termux"},
         "termux", "termux", "termux", True, True),
    ]
    for name, env, platform, want_profile, want_backend, want_mouse, want_paste in cases:
        c = _caps(env, platform)
        check("%s profile" % name, c.profile == want_profile, (c.profile, want_profile))
        check("%s backend" % name, c.backend == want_backend, (c.backend, want_backend))
        check("%s 鼠标" % name, c.mouse is want_mouse, c.mouse)
        check("%s bracketed paste" % name, c.bracketed_paste is want_paste,
              c.bracketed_paste)
    c = _caps({"TMUX": "1", "TERM": "screen-256color"})
    check("tmux 保留 OSC52", c.osc52 is True, c)
    c = _caps({"SSH_CONNECTION": "a b c d", "TERM": "xterm-256color"})
    check("ssh 不发桌面通知", c.notifications is False, c)
    c = _caps({"KITTY_WINDOW_ID": "1", "TERM": "xterm-kitty"})
    check("kitty 图片协议", c.image_protocol == "kitty", c.image_protocol)
    check("kitty 同步输出", c.sync_output is True, c)
    c = _caps({"TERM": "dumb"})
    check("TERM=dumb 全降级",
          not c.ansi and not c.mouse and not c.bracketed_paste and not c.osc52,
          c)
    c = _caps({"TERM": "xterm-256color"}, tty=False)
    check("非 TTY 降级", not c.ansi and c.profile == "dumb", c)


def t2_overrides():
    print("T2 显式能力覆盖")
    c = _caps({"TERM": "xterm-256color", "XLLY_TUI_MOUSE": "off"})
    check("MOUSE=off", c.mouse is False and c.mouse_hover is False, c)
    c = _caps({"TERM": "xterm-256color", "XLLY_TUI_MOUSE": "click"})
    check("MOUSE=click 无 hover", c.mouse is True and c.mouse_hover is False, c)
    c = _caps({"TERM": "xterm-256color", "XLLY_TUI_PASTE": "raw"})
    check("PASTE=raw", c.bracketed_paste is False, c)
    c = _caps({"TERM": "xterm-256color", "XLLY_TUI_PASTE": "bracketed"})
    check("PASTE=bracketed", c.bracketed_paste is True, c)
    c = _caps({"TERM": "xterm-256color", "XLLY_TUI_OSC52": "on"})
    check("OSC52=on", c.osc52 is True, c)
    c = _caps({"TERM": "xterm-256color", "NO_COLOR": "1"})
    check("NO_COLOR 只关颜色", c.truecolor is False and c.ansi is True, c)
    c = _caps({"TERM": "xterm-256color", "XLLY_CLI_ASCII": "1"})
    check("ASCII 关闭 unicode", c.unicode is False, c)
    c = _caps({"TERM": "xterm-256color", "XLLY_TUI_MOUSE": "bogus"})
    check("未知覆盖有记录", any("XLLY_TUI_MOUSE" in n for n in c.notes), c.notes)
    c = _caps({"TERM": "xterm-256color", "XLLY_TUI_BACKEND": "dumb"})
    check("BACKEND=dumb 全降级", not c.ansi and c.backend == "dumb", c)
    check("summary 可读", "backend=" in terminal_summary(c), terminal_summary(c))


def t3_ansi_dumb():
    print("T3 ANSI 构造 / dumb 适配器")
    check("鼠标 off 关闭 1003", ansi.mouse("off").endswith("1003l\x1b[?1006l"))
    check("鼠标 hover 开 1003", "1003h" in ansi.mouse("hover"))
    check("bracketed on", ansi.bracketed_paste(True) == "\x1b[?2004h")
    check("光标样式", ansi.cursor_style("bar", False) == "\x1b[6 q")
    out = []
    d = DumbTerminalAdapter(out=type("O", (), {
        "write": lambda self, s: out.append(s),
        "flush": lambda self: None})())
    d.start()
    d.write("hello")
    d.stop()
    check("dumb 写纯文本", out == ["hello"], out)
    check("dumb 无能力", not d.capabilities.ansi, d.capabilities)
    check("dumb read_event 空", d.read_event() is None)
    check("dumb size 可用", d.size() == (80, 24), d.size())


class _Legacy:
    def __init__(self):
        self.out = type("O", (), {"write": lambda s, x: None,
                                  "flush": lambda s: None})()
        self.keys = []
        self.entered = self.left = 0

    def enter(self):
        self.entered += 1

    def leave(self):
        self.left += 1

    def size(self):
        return (120, 40)

    def read_key(self, timeout=0.06):
        return self.keys.pop(0) if self.keys else None

    def set_mouse(self, on):
        self.mouse = on

    def set_cursor_style(self, style, blink=True):
        self.cursor = (style, blink)


def t4_legacy_session_services():
    print("T4 legacy 事件转换 / TerminalSession services")
    from xlly_harness.cli.tui.terminal.legacy import LegacyTerminalAdapter
    term = _Legacy()
    term.keys = [("char", "中"), "esc", ("mouse_click", 3, 4),
                 ("wheel_up", 5, 6)]
    ad = LegacyTerminalAdapter(term)
    ad.start()
    check("legacy 启动", term.entered == 1)
    check("legacy char 事件",
          ad.read_event() == KeyEvent(key="char", char="中"))
    check("legacy esc 事件", ad.read_event() == KeyEvent(key="esc"))
    ev = ad.read_event()
    check("legacy 鼠标事件",
          isinstance(ev, MouseEvent) and ev.action == "click" and ev.x == 3
          and ev.y == 4, ev)
    check("legacy 滚轮事件",
          ad.read_event().action == "wheel_up", ad.read_event())
    ad.stop()
    check("legacy 停止", term.left == 1)

    class Clip:
        def copy(self, text):
            return text == "ok"

        def paste(self):
            return "paste"

    class Not:
        def notify(self, title, body=""):
            return title == "t"

    caps = TerminalCapabilities(ansi=True, mouse=False)
    session = TerminalSession(ad, caps,
                              TerminalServices(clipboard=Clip(), notifier=Not()))
    check("session copy 委派", session.copy("ok") is True)
    check("session paste 委派", session.paste() == "paste")
    check("session notify 委派", session.notify("t") is True)
    session.set_mouse("hover")
    check("能力不支持时鼠标强制 off", getattr(term, "mouse", None) is False,
          getattr(term, "mouse", None))
    session.stop()


def t5_registry():
    print("T5 backend 工厂/回退")
    term = _Legacy()
    s = build_terminal_session(term=term, env={"TERM": "xterm-256color"},
                               platform_key="linux", is_tty=True)
    check("posix 工厂", s.name == "posix" and s.capabilities.profile == "linux",
          (s.name, s.capabilities.profile))
    s = build_terminal_session(term=term, env={"XLLY_TUI_BACKEND": "dumb"},
                               platform_key="linux", is_tty=True)
    check("dumb 工厂", isinstance(s.adapter, DumbTerminalAdapter), s.adapter)
    s = build_terminal_session(term=term, env={"WT_SESSION": "x"},
                               platform_key="win", is_tty=True)
    check("Windows 默认 windows-vt", s.name == "windows-vt", s.name)
    s = build_terminal_session(term=term,
                               env={"XLLY_TUI_BACKEND": "posix"},
                               platform_key="linux", is_tty=True)
    check("显式 posix 后端", s.name == "posix", s.name)


def t6_services():
    print("T6 TerminalServices：剪贴板/通知")
    from xlly_harness.cli.tui.terminal.services.clipboard import TuiClipboard
    from xlly_harness.cli.tui.terminal.services.notifier import TuiTerminalNotifier
    import xlly_harness.cli.tui_loop as L
    old_w, old_r = L.write_clipboard, L.read_clipboard
    got = []
    try:
        L.write_clipboard = lambda s: (got.append(s), True)[1]
        L.read_clipboard = lambda: "clip-text"
        c = TuiClipboard()
        check("剪贴板 copy 委派", c.copy("复制") is True and got == ["复制"], got)
        check("剪贴板 paste 委派", c.paste() == "clip-text", c.paste())

        class Out:
            def __init__(self):
                self.buf = ""

            def write(self, s):
                self.buf += s

            def flush(self):
                pass
        out = Out()
        n = TuiTerminalNotifier(lambda: out)
        check("通知写 OSC9", n.notify("xlly", "注意") is True
              and "\x1b]9;" in out.buf and "注意" in out.buf, out.buf)
        check("无输出流时如实失败", TuiTerminalNotifier(lambda: None).notify("x") is False)
    finally:
        L.write_clipboard, L.read_clipboard = old_w, old_r


def t7_app_event_bridge():
    print("T7 App 兼容桥：TerminalEvent → 旧键格式")
    from xlly_harness.cli.tui_loop import App
    check("char 桥", App._legacy_key_from_event(KeyEvent(key="char", char="中"))
          == ("char", "中"))
    check("esc 桥", App._legacy_key_from_event(KeyEvent(key="esc")) == "esc")
    check("鼠标桥", App._legacy_key_from_event(
        MouseEvent(action="click", x=3, y=4)) == ("mouse_click", 3, 4))
    check("滚轮桥", App._legacy_key_from_event(
        MouseEvent(action="wheel_up", x=5, y=6)) == ("wheel_up", 5, 6))
    check("粘贴桥", App._legacy_key_from_event(PasteEvent(text="x"))
          == ("paste", "x"))
    check("resize 桥", App._legacy_key_from_event(
        ResizeEvent(cols=100, rows=30)) == "resize")
    check("空事件桥", App._legacy_key_from_event(None) is None)


def t8_adapter_resize_event():
    print("T8 适配器尺寸事件（不依赖 SIGWINCH）")
    from xlly_harness.cli.tui.terminal.legacy import LegacyTerminalAdapter

    class T:
        def __init__(self):
            self.size_value = (100, 30)

        def size(self):
            return self.size_value

        def read_key(self, timeout=0.06):
            return None

    t = T()
    ad = LegacyTerminalAdapter(t)
    check("同尺寸无事件", ad.read_event() is None)
    t.size_value = (120, 40)
    ev = ad.read_event()
    check("尺寸变化返回 ResizeEvent",
          isinstance(ev, ResizeEvent) and ev.cols == 120 and ev.rows == 40, ev)


def t9_config_overrides():
    print("T9 配置覆盖：backend/鼠标/粘贴/通知（环境变量优先）")
    c = _caps({"TERM": "xterm-256color"}, config={"backend": "dumb"})
    check("配置 backend=dumb", c.backend == "dumb" and not c.ansi, c)
    c = _caps({"TERM": "xterm-256color"}, config={"mouse": "off"})
    check("配置 mouse=off", c.mouse is False and c.mouse_hover is False, c)
    c = _caps({"TERM": "xterm-256color"}, config={"paste": "bracketed"})
    check("配置 paste=bracketed", c.bracketed_paste is True, c)
    c = _caps({"TERM": "xterm-256color", "XLLY_TUI_MOUSE": "hover"},
              config={"mouse": "off"})
    check("环境变量覆盖配置", c.mouse is True and c.mouse_hover is True, c)
    c = _caps({"TERM": "xterm-256color"}, config={"notify": "off"})
    check("配置 notify=off", c.notifications is False, c)


def t10_posix_reader():
    print("T10 POSIX reader 路径（不依赖真 termios）")
    from xlly_harness.cli.tui.terminal import readers as R

    class Out:
        def fileno(self):
            return 0

    class T:
        out = Out()
        _buf = b""
        _drop_seq = False
        _torn = False
        _esc_t = 0.0
        _in_enc = "utf-8"

    old_wait, old_read = R._posix_wait_readable, R.os.read
    try:
        R._posix_wait_readable = lambda fd, timeout: True
        R.os.read = lambda fd, n: b"a"
        ev = R.read_key_posix(T(), 0.1)
        check("POSIX reader 返回字符", ev == ("char", "a"), ev)
        R.os.read = lambda fd, n: b"\x1b[A"
        ev = R.read_key_posix(T(), 0.1)
        check("POSIX reader 解析方向键", ev == "up", ev)
        # [2026-11-07] DEC 1004 焦点上报：失焦事件要能被解出来交给上层
        T._buf, T._drop_seq, T._esc_t = b"", False, 0.0
        R.os.read = lambda fd, n: b"\x1b[I"
        check("POSIX reader 解析获得焦点",
              R.read_key_posix(T(), 0.1) == "focus_in")
        T._buf, T._drop_seq, T._esc_t = b"", False, 0.0
        R.os.read = lambda fd, n: b"\x1b[O"
        check("POSIX reader 解析失去焦点",
              R.read_key_posix(T(), 0.1) == "focus_out")
    finally:
        R._posix_wait_readable = old_wait
        R.os.read = old_read


def t11_adapter_capability_start():
    print("T11 适配器 start 按能力设置 bracketed paste")
    from xlly_harness.cli.tui.terminal.legacy import LegacyTerminalAdapter

    class T:
        def __init__(self):
            self.entered = False
            self._bracketed_paste = None

        def enter(self):
            self.entered = True

        def leave(self):
            pass

    t1 = T()
    LegacyTerminalAdapter(
        t1, TerminalCapabilities(bracketed_paste=False)).start()
    check("不支持时关闭 DEC2004", t1.entered and t1._bracketed_paste is False,
          t1._bracketed_paste)
    t2 = T()
    LegacyTerminalAdapter(
        t2, TerminalCapabilities(bracketed_paste=True)).start()
    check("支持时开启 DEC2004", t2.entered and t2._bracketed_paste is True,
          t2._bracketed_paste)


def t12_adapter_mouse_capability():
    print("T12 适配器 start 按能力设置鼠标")
    from xlly_harness.cli.tui.terminal.legacy import LegacyTerminalAdapter

    class T:
        def __init__(self):
            self._mouse_on = None

        def enter(self):
            pass

        def leave(self):
            pass

    t1 = T()
    LegacyTerminalAdapter(t1, TerminalCapabilities(mouse=False)).start()
    check("mouse=False 关闭终端鼠标", t1._mouse_on is False, t1._mouse_on)
    t2 = T()
    LegacyTerminalAdapter(t2, TerminalCapabilities(mouse=True)).start()
    check("mouse=True 开启终端鼠标", t2._mouse_on is True, t2._mouse_on)


def t13_capability_notes():
    print("T13 能力覆盖来源写进 notes（/doctor 可解释）")
    c = _caps({"TERM": "xterm-256color"}, config={"mouse": "off"})
    check("配置来源有说明", any("mouse=off" in n for n in c.notes), c.notes)
    c = _caps({"TERM": "xterm-256color", "XLLY_TUI_PASTE": "raw"})
    check("环境来源有说明", any("PASTE=raw" in n for n in c.notes), c.notes)


def t14_input_state():
    print("T14 InputState 可独立承载读循环状态")
    from xlly_harness.cli.tui.terminal.readers import InputState
    import queue as _q

    st = InputState()
    st._vt_in = True
    st._vt_q = _q.Queue()
    st._vt_q.put(b"a")
    check("字符", st.read_key_win(0.2) == ("char", "a"), st._buf)
    st._buf = b"\x1b"
    check("Esc 超时", st.escape_timed_out() == "esc", st._buf)
    check("进入吞残段", st._drop_seq is True, st._drop_seq)
    st._drop_seq = True
    check("吞残段", st.strip_torn_seq(b"[<35;1;2M") == b"", st._drop_seq)


def t15_platform_detection_import_depth():
    print("T15 平台探测相对导入深度（Windows 不能被误判成 linux）")
    from xlly_harness.platforms import detect_platform_key
    pk = detect_platform_key()
    c = detect_capabilities(env={}, is_tty=True)
    expect = {"win": "windows-vt", "termux": "termux"}.get(pk, "posix")
    check("backend 与实际平台一致", c.backend == expect,
          (pk, c.backend))
    if pk == "win":
        check("Windows 不落到 linux profile", c.profile != "linux", c.profile)


def t16_torn_sequences_burst():
    print("T16 连续鼠标残段一次吞净（Termux 触摸）")
    from xlly_harness.cli.tui_loop import Terminal
    t = Terminal()
    t._drop_seq = True
    rest = t._strip_torn_seq(b"[<35;1;2M[<65;3;4M5;64;70M")
    check("连续 body 全部吞掉", rest == b"", rest)
    check("吞完复位", t._drop_seq is False and t._torn is False,
          (t._drop_seq, t._torn))
    t._drop_seq = True
    rest = t._strip_torn_seq(b"[<35;1;2Mhi")
    check("吞残段后保留正常文本", rest == b"hi", rest)
    t._drop_seq = True
    t._torn = True
    rest = t._strip_torn_seq(b"29M5;64;70Mhi")
    check("torn 后连续 body 也吞净", rest == b"hi", rest)


def t17_abnormal_exit_cleanup():
    print("T17 异常退出恢复终端（atexit/SIGTERM/SIGHUP）")
    from pathlib import Path as _P
    src = (_P(__file__).resolve().parent.parent
           / "xlly_harness/cli/tui/terminal/host.py").read_text(encoding="utf-8")
    check("注册 atexit", "atexit.register" in src)
    check("处理 SIGTERM", "SIGTERM" in src)
    check("处理 SIGHUP", "SIGHUP" in src)
    check("leave 幂等", "_host_entered" in src and "return" in src)


def t18_startup_mouse_reset():
    print("T18 启动时先复位残留鼠标模式（Termux 崩溃后恢复）")
    from pathlib import Path as _P
    src = (_P(__file__).resolve().parent.parent
           / "xlly_harness/cli/tui/terminal/host.py").read_text(encoding="utf-8")
    check("enter 先发 1000l", src.index("1000l") < src.index("1049h"))
    check("四个关闭序列都在",
          all(x in src for x in ("?1000l", "?1002l", "?1003l", "?1006l")))


def t19_bulk_paste_fallback():
    print("T19 无 bracketed paste 时多行整段兜底")
    from xlly_harness.cli.tui.terminal import readers as R

    class Out:
        def fileno(self):
            return 0

    class T:
        out = Out()
        _buf = b""
        _drop_seq = False
        _torn = False
        _esc_t = 0.0
        _in_enc = "utf-8"

    old_wait, old_read = R._posix_wait_readable, R.os.read
    try:
        R._posix_wait_readable = lambda fd, timeout: True
        R.os.read = lambda fd, n: "第一行\r\n第二行\r\n第三行".encode("utf-8")
        ev = R.read_key_posix(T(), 0.1)
        check("整段多行转 paste", isinstance(ev, tuple) and ev[0] == "paste"
              and "第一行" in ev[1] and "第三行" in ev[1], ev)
    finally:
        R._posix_wait_readable, R.os.read = old_wait, old_read


def t20_win_console_batch():
    """[2026-11-07 用户反馈] msvcrt 逐字符投递 → 按 KEY_EVENT 成批读。

    非 VT 回退路径要靠「同一批事件里有没有换行」区分粘贴与手敲回车。
    这里只测纯解析函数（不碰真控制台），钉死：
      · 多行粘贴整块变成一个 paste，不产生 enter；
      · 两行粘贴（首行 + 换行 + 第二行）不把首行提发送；
      · 单敲回车仍然是 enter；
      · 普通打字逐键返回，不被误判成粘贴；
      · Shift+Tab 还原成 shift+tab。
    """
    print("T20 Windows 回退路径：按 KEY_EVENT 成批读 + 粘贴识别")
    from xlly_harness.cli.tui.terminal import readers as R

    def _ch(ch, down=True, repeat=1):
        return (down, repeat, 0, ch, 0)

    def _vk(vk, state=0, down=True):
        return (down, 1, vk, "", state)

    # 1) 多行粘贴：一批里 3 行
    recs = [_ch("第"), _ch("一"), _ch("行"), _ch("\r"), _ch("\n"),
            _ch("第"), _ch("二"), _ch("行"), _ch("\r"), _ch("\n")]
    ev = R.win_console_keys(recs)
    check("多行粘贴整块返回 paste",
          isinstance(ev, tuple) and ev[0] == "paste", repr(ev))
    check("多行粘贴内容完整且换行归一",
          isinstance(ev, tuple)
          and ev[1] == "第一行\n第二行\n", repr(ev))

    # 2) 两行粘贴（首行 + 单个 \r + 第二行）不得提前发送
    ev2 = R.win_console_keys([_ch("l"), _ch("1"), _ch("\r"),
                              _ch("l"), _ch("2")])
    check("两行粘贴不产生 enter",
          isinstance(ev2, tuple) and ev2[0] == "paste", ev2)
    check("两行粘贴文本顺序正确",
          isinstance(ev2, tuple) and ev2[1] == "l1\nl2", ev2)

    # 3) 真正的单回车仍是 enter
    check("单敲回车仍是 enter",
          R.win_console_keys([_ch("\r")]) == ["enter"],
          R.win_console_keys([_ch("\r")]))

    # 4) 普通打字逐键返回
    typed = R.win_console_keys([_ch("a"), _ch("b"), _ch("c")])
    check("普通打字逐键返回",
          typed == [("char", "a"), ("char", "b"), ("char", "c")], typed)

    # 5) 短文本 + 回车（手敲节奏）不判成粘贴
    fast = R.win_console_keys([_ch("a"), _ch("b"), _ch("\r")])
    check("短打字+回车不误判粘贴",
          fast == [("char", "a"), ("char", "b"), "enter"], fast)

    # 6) 非 KEY 键与 Shift+Tab
    check("方向键映射为语义键",
          R.win_console_keys([_vk(0x26)]) == ["up"],
          R.win_console_keys([_vk(0x26)]))
    check("Shift+Tab 还原为 shift+tab",
          R.win_console_keys([_vk(0x09, R._SHIFT_PRESSED)]) == ["shift+tab"],
          R.win_console_keys([_vk(0x09, R._SHIFT_PRESSED)]))

    # 7) 松键（bKeyDown=0）必须忽略，否则一次按键会出现两次
    check("松键事件被忽略",
          R.win_console_keys([_ch("x", down=False)]) == [],
          R.win_console_keys([_ch("x", down=False)]))

    # 8) 重复次数展开（按住键的 repeat count）
    rep = R.win_console_keys([_ch("z", repeat=3)])
    check("repeat count 展开为多个字符",
          rep == [("char", "z")] * 3, rep)


def t21_win_no_vt_click_only():
    """[2026-11-08] Windows 无 VT 输入 → 降级为仅点击上报，而不是全关。

    同时钉住读取端：非 VT 回退批里混入的 MOUSE_EVENT 必须能被译成
    `mouse_click` / `mouse_release`，否则「开了上报也点不动」。
    """
    print("T21 Windows 无 VT 输入：仅点击上报 + 读取端消费 MOUSE_EVENT")
    from io import StringIO
    from xlly_harness.cli.tui.terminal import host as H
    from xlly_harness.cli.tui.terminal import readers as R

    class T:
        def __init__(self, allowed=True):
            self.out = StringIO()
            self._vt_in = False
            self._focus_events = False
            self._bracketed_paste = True
            self._mouse_allowed = allowed
            self._saved = None
            self._host_entered = False
            self._prev = []

    old_win, old_vt = H.WIN, H._win_set_vt_input
    try:
        H.WIN = True
        H._win_set_vt_input = lambda: (False, 0)   # 模拟拿不到 VT 输入
        t = T()
        H.enter(t)
        out = t.out.getvalue()
        check("鼠标没有被全关", t._mouse_on is True, t._mouse_on)
        check("标记为仅点击", t._mouse_clicks_only is True, t._mouse_clicks_only)
        check("发出 1000h 点击上报", "\x1b[?1000h" in out)
        check("发出 1006h SGR 编码", "\x1b[?1006h" in out)
        check("不发 1002h 拖动", "\x1b[?1002h" not in out)
        check("不发 1003h 悬停", "\x1b[?1003h" not in out)

        t_off = T(allowed=False)                   # 能力层显式 mouse=off
        H.enter(t_off)
        check("能力禁用时仍完全关闭", t_off._mouse_on is False)
        check("能力禁用时不发任何开启序列",
              "\x1b[?1000h" not in t_off.out.getvalue())
    finally:
        H.WIN, H._win_set_vt_input = old_win, old_vt

    # 读取端：MOUSE_EVENT 混在键盘事件里
    press = ("mouse", 4, 1, R._WIN_MOUSE_BTN1, 0)
    release = ("mouse", 4, 1, 0, 0)
    move = ("mouse", 9, 9, R._WIN_MOUSE_BTN1, R._WIN_MOUSE_MOVED)
    wheel = ("mouse", 4, 1, 0, R._WIN_MOUSE_WHEEL)
    keys = [(True, 1, 0, "a", 0)]
    check("键解析跳过鼠标条目",
          R.win_console_keys(keys + [press]) == [("char", "a")],
          R.win_console_keys(keys + [press]))
    evs, st = R.win_console_mouse(keys + [press], 0)
    check("左键按下 → mouse_click（坐标 1 基）",
          evs == [("mouse_click", 5, 2)], evs)
    evs2, st2 = R.win_console_mouse([release], st)
    check("左键释放 → mouse_release", evs2 == [("mouse_release", 5, 2)], evs2)
    evs3, _ = R.win_console_mouse([move, wheel], st2)
    check("移动/滚轮不产出点击事件", evs3 == [], evs3)


def t22_adapter_paste_convert():
    """[2026-11-10 修·TUI 输入框什么都粘贴不了] 适配器必须把粘贴**文本**带过界。

    这是 T7 的盲区：T7 只测 `App._legacy_key_from_event` 这一侧（PasteEvent →
    ("paste", text)），却没人测 `_convert` 到底会不会**产出** PasteEvent。
    漏写分支时 T7 全绿、用户侧粘贴全哑 —— 所以本用例**直接调 `_convert`**，
    不复用读层，避免被上游解析掩盖。
    """
    print("T22 适配器 _convert：粘贴文本逐字节穿过事件层")
    from xlly_harness.cli.tui.terminal.legacy import LegacyTerminalAdapter

    text = "第一行\r\n第二行\t列\r\nemoji🙂"
    ev = LegacyTerminalAdapter._convert(("paste", text))
    check("paste → PasteEvent", isinstance(ev, PasteEvent), ev)
    check("文本逐字节相同（含 \\r\\n / \\t / 中文 / emoji）",
          isinstance(ev, PasteEvent) and ev.text == text,
          repr(getattr(ev, "text", None)))
    # 反向：不能被降级成 KeyEvent(key="paste")——那会让文本整段消失。
    check("不得降级成 KeyEvent(key='paste')",
          not isinstance(ev, KeyEvent), ev)
    # 空文本也要如实穿过（由 _insert_paste 决定是否忽略），不许变成按键。
    ev2 = LegacyTerminalAdapter._convert(("paste", ""))
    check("空粘贴仍是 PasteEvent", isinstance(ev2, PasteEvent), ev2)


def t23_ctrl_v_byte_parity():
    """[2026-11-10 修] 0x16 两条读路径必须一致落到 ctrl+v（共用 _WIN_CTRL）。"""
    print("T23 裸 Ctrl+V（0x16）：win_key / posix_key 同步映射")
    from xlly_harness.cli.tui.terminal import input as I

    check("win_key('\\x16') == ctrl+v", I.win_key("\x16") == "ctrl+v",
          I.win_key("\x16"))
    check("posix_key(b'\\x16') == ctrl+v", I.posix_key(b"\x16") == "ctrl+v",
          I.posix_key(b"\x16"))
    check("0x16 不再退化成普通字符",
          I.win_key("\x16") != ("char", "\x16"), I.win_key("\x16"))


if __name__ == "__main__":
    t1_profiles()
    t2_overrides()
    t3_ansi_dumb()
    t4_legacy_session_services()
    t5_registry()
    t6_services()
    t7_app_event_bridge()
    t8_adapter_resize_event()
    t9_config_overrides()
    t10_posix_reader()
    t11_adapter_capability_start()
    t12_adapter_mouse_capability()
    t13_capability_notes()
    t14_input_state()
    t15_platform_detection_import_depth()
    t16_torn_sequences_burst()
    t17_abnormal_exit_cleanup()
    t18_startup_mouse_reset()
    t19_bulk_paste_fallback()
    t20_win_console_batch()
    t21_win_no_vt_click_only()
    t22_adapter_paste_convert()
    t23_ctrl_v_byte_parity()
    print("\\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("终端适配层契约测试全部通过")

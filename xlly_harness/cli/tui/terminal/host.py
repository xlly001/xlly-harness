"""Terminal 的主机生命周期：备用屏/raw mode/VT 输入/尺寸。

这些是唯一需要直接碰控制台/termios 的主机代码；Terminal 只做兼容委托。
Windows 低层 API 在 windows_console.py，POSIX 在 posix_console.py。
"""
from __future__ import annotations

import atexit
import io
import os
import queue
import signal
import threading
import weakref

from .posix_console import enter_raw as _posix_enter_raw
from .posix_console import restore_raw as _posix_restore_raw
from .windows_console import console_cp
from .windows_console import restore_input as _win_restore_input
from .windows_console import set_vt_input as _win_set_vt_input
from .ansi import SYNC_BEGIN, SYNC_END

WIN = os.name == "nt"

#: 已注册过退出清理的 Terminal（避免 enter 多次重复挂 atexit/信号）。
_CLEANED = weakref.WeakSet()

#: 鼠标上报序列三态：全量（点击/拖动/悬停）、仅点击、关闭。
#: [2026-11-08] Windows 没有 VT 输入时，1002/1003 的拖动/悬停事件依赖 VT
#: 字节流解析，开了也到不了上层；1000（按下/释放）仍可用于点击。降级时只发
#: 仅点击序列，而不是像旧实现那样把鼠标整个关掉。
_MOUSE_ON_FULL = "\x1b[?1000h\x1b[?1002h\x1b[?1003h\x1b[?1006h"
_MOUSE_ON_CLICK = "\x1b[?1000h\x1b[?1006h"
_MOUSE_OFF = "\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1006l"


def _install_cleanup(term):
    """异常退出也要还原终端：atexit + SIGTERM/SIGHUP。

    [2026-10-21 用户反馈·Termux 输入框乱码] TUI 正常退出会走 leave()，但进程
    被 kill / 崩溃 / 终端断开时不会执行；终端会一直停留在鼠标上报模式，
    之后每次触摸/按键都以 `ESC[<65;67;67M` 这种鼠标序列送到 shell，被当成
    文本输入。这里保证异常退出至少跑一次 leave()。
    """
    try:
        if term in _CLEANED:
            return
        _CLEANED.add(term)
    except TypeError:
        pass

    def _atexit_leave():
        leave(term)

    atexit.register(_atexit_leave)
    try:
        if threading.current_thread() is not threading.main_thread():
            return
        for sig in (getattr(signal, "SIGTERM", None),
                    getattr(signal, "SIGHUP", None)):
            if sig is None:
                continue
            old = signal.getsignal(sig)

            def _handler(signum, frame, _term=term, _old=old):
                leave(_term)
                if callable(_old):
                    return _old(signum, frame)
                raise SystemExit(128 + int(signum))

            signal.signal(sig, _handler)
    except Exception:  # noqa: BLE001
        pass




def enter(term):
    term._host_entered = True
    _install_cleanup(term)
    if WIN:
        try:
            from ... import _win_compat  # noqa: F401  启用 VT / 修 uname
        except Exception:  # noqa: BLE001
            pass
    else:
        try:
            fd = term.out.fileno() if hasattr(term.out, "fileno") else 0
            term._saved = _posix_enter_raw(fd)
            if term._saved is not None:
                term._mouse_on = True
        except Exception:  # noqa: BLE001
            term._saved = None
    if WIN:
        ok, old = _win_set_vt_input()
        if ok:
            term._vt_in = True
            term._win_mode_old = old
            try:
                cp = console_cp()
                term._win_cp_old = cp
                term._in_enc = ("utf-8" if cp in (65001, 1200)
                                else "cp%d" % cp)
            except Exception:  # noqa: BLE001
                term._in_enc = "utf-8"
            term._vt_stop = False
            term._vt_q = queue.Queue()
            threading.Thread(target=term._vt_read_loop,
                             daemon=True).start()
    # [2026-11-08 修复·Windows 无 VT 输入时鼠标被全关] 旧实现是
    # `_mouse_on = bool(_vt_in or not WIN)`：Windows 拿不到 VT 输入就把鼠标
    # 上报整个关掉，用户「点一下都没有」。点击（1000/1006）不依赖 VT 输入
    # 解析，仍应可用；只有拖动/悬停（1002/1003）才需要 VT 字节流。因此降级为
    # 「仅点击上报」，并尊重能力层显式禁用（`_mouse_allowed`）。
    if WIN and not term._vt_in:
        term._mouse_clicks_only = bool(getattr(term, "_mouse_allowed", True))
        term._mouse_on = term._mouse_clicks_only
    else:
        term._mouse_clicks_only = False
        term._mouse_on = bool(term._vt_in or not WIN)
    term._paste_on = bool(getattr(term, "_bracketed_paste", True))
    # 先无条件关闭鼠标上报：上一次 TUI 异常退出/被 kill 时终端可能还停在
    # 1000/1002/1003/1006 模式，新 TUI 必须先复位，否则触摸事件继续变成
    # `ESC[<65;67;67M` 灌进输入框。
    seq = _MOUSE_OFF + "\x1b[?1049h\x1b[?25l\x1b[2J\x1b[H"
    if term._paste_on:
        seq += "\x1b[?2004h"
    if term._mouse_on:
        seq += _MOUSE_ON_CLICK if term._mouse_clicks_only else _MOUSE_ON_FULL
    # [2026-11-07] 焦点上报：窗口失焦时上层据此结束拖拽（指针移出窗口后
    # 松手不会再有 release 事件）。能力不支持时不发这条序列。
    if getattr(term, "_focus_events", False):
        seq += "\x1b[?1004h"
    term.out.write(seq)
    term.out.flush()
    term._prev = []


def leave(term):
    # 正常 finally 已恢复过一次；atexit/信号兜底再调时必须无副作用。
    entered = bool(getattr(term, "_host_entered", False))
    if not entered and not getattr(term, "_saved", None) \
            and not getattr(term, "_vt_in", False):
        return
    term._host_entered = False
    try:
        seq = "\x1b[?25h"
        if getattr(term, "_paste_on", False):
            seq += "\x1b[?2004l"
        if getattr(term, "_mouse_on", False):
            seq += _MOUSE_OFF
        if getattr(term, "_focus_events", False):
            seq += "\x1b[?1004l"
        term.out.write(seq + "\x1b[?1049l")
        term.out.flush()
    except Exception:  # noqa: BLE001
        pass
    term._vt_stop = True
    if getattr(term, "_vt_in", False):
        _win_restore_input(term._win_mode_old)
        term._vt_in = False
    if term._saved is not None:
        try:
            fd = term.out.fileno() if hasattr(term.out, "fileno") else 0
            _posix_restore_raw(fd, term._saved)
        except Exception:  # noqa: BLE001
            pass
        term._saved = None


def size(term):
    cols = rows = 0
    try:
        from ....utils import os_compat as _osc
        cols = int(_osc.get_terminal_width(default=0) or 0)
    except Exception:  # noqa: BLE001
        cols = 0
    try:
        s = os.get_terminal_size()
        if cols <= 0:
            cols = int(s.columns)
        rows = int(s.lines)
    except Exception:  # noqa: BLE001
        pass
    if cols <= 0:
        try:
            cols = int(os.environ.get("COLUMNS") or 0)
        except (TypeError, ValueError):
            cols = 0
    if rows <= 0:
        try:
            rows = int(os.environ.get("LINES") or 0)
        except (TypeError, ValueError):
            rows = 0
    # [2026-10-25 审计] 以前向上夹到 40×12：真实终端更小时 App 仍按 12 行排版，
    # 于是第 9~12 行被写到不存在的屏幕行（终端钳到末行/整屏上滚），
    # footer 与 composer 出屏 —— 用户看到的就是「底部/输入框消失」。
    # 布局下限交给 render_frame 内部裁剪，这里必须如实上报真实尺寸。
    # 上限 200：Windows conhost 的 `os.get_terminal_size()` 可能报**缓冲区**
    # 高度（上万行），照抄会把一帧画到屏幕外；200 行远超任何真实窗口。
    # [2026-10-29 修复·列宽被行宽上限连坐] 上面那个 200 上限的本意是**行数**
    # （Windows conhost 的 `os.get_terminal_size()` 可能报缓冲区高度，上万行）。
    # 但同一句 return 也把**列宽**夹到了 200：窗口 260 列时 TUI 只按 200 列排版，
    # 右侧 60 列（约 23%）永远空着；而底部 footer 另走真实宽度仍铺满 ——
    # 用户看到的正是「底部条到边缘、正文只占 77%、右边一片黑」。
    # 列宽单独给一个宽松上限（1000 列远超任何真实窗口），行数仍锁 200。
    cols = max(1, min(1000, cols or 100))
    rows = max(1, min(200, rows or 30))
    return cols, rows


def set_mouse(term, on):
    """运行时开关鼠标上报（不重建终端）。

    Windows 没有 VT 输入时只开点击（1000+1006）：1002/1003 的拖动/悬停依赖
    VT 字节流，开了也解析不出来；但点击必须保留（与 enter 的降级口径一致）。
    """
    term._mouse_on = bool(on)
    term._mouse_clicks_only = bool(on and WIN
                                   and not getattr(term, "_vt_in", False))
    try:
        if not on:
            seq = _MOUSE_OFF
        elif term._mouse_clicks_only:
            seq = _MOUSE_ON_CLICK
        else:
            seq = _MOUSE_ON_FULL
        # [2026-11-07] 重开鼠标时焦点上报也必须一起恢复：漏掉 1004 后
        # focus_out 再也不来，指针移出窗口松手的拖选就只能靠按键/watchdog
        # 兜底。关鼠标时同步关掉，避免残留。
        if getattr(term, "_focus_events", False):
            seq += "\x1b[?1004h" if on else "\x1b[?1004l"
        term.out.write(seq)
        term.out.flush()
    except Exception:  # noqa: BLE001
        pass


def clear(term):
    try:
        term.out.write("\x1b[2J\x1b[H")
        term.out.flush()
    except Exception:  # noqa: BLE001
        pass
    term._prev = []


def set_cursor_style(term, style, blink=True):
    base = {"block": 1, "underline": 3, "bar": 5}.get(str(style), 1)
    n = base if blink else base + 1
    try:
        term.out.write("\x1b[%d q" % n)
        term.out.flush()
    except Exception:  # noqa: BLE001
        pass


def draw(term, frame, cursor=None):
    dump = os.environ.get("XLLY_TUI_DUMP")
    if dump:
        try:
            io.open(dump, "w", encoding="utf-8",
                    newline="\n").write("\n".join(frame) + "\n")
        except OSError:
            pass
    body = []
    for i, ln in enumerate(frame):
        if i >= len(term._prev) or term._prev[i] != ln:
            # [2026-10-26 用户反馈「中间一行像快速打字/闪烁」] 原来是
            # `\x1b[2K` 先清整行再写：清完到写完之间那一瞬是空白，行越宽
            # （大屏）越容易被人眼看到，看起来就是那行在闪/在敲字。
            # 改成「先写到行首、写完再清行尾残留」（EL = \x1b[K），
            # 用户看到的是内容直接替换，不再有中间空白态。
            body.append("\x1b[%d;1H%s\x1b[K" % (i + 1, ln))
    shrunk = len(frame) < len(term._prev)
    if shrunk:
        for i in range(len(frame), len(term._prev)):
            body.append("\x1b[%d;1H\x1b[2K" % (i + 1))
    # [2026-10-26 用户反馈「屏幕大了会闪烁」] 光标没动 + 内容没变 -> 一帧零输出。
    # 以前每帧都写一次光标序列并 flush，大屏高频轮询下会让终端反复重绘。
    cur_changed = getattr(term, "_prev_cursor", None) != cursor
    term._prev = list(frame)
    if not body and not cur_changed:
        return
    term._prev_cursor = cursor
    if cursor:
        r, c = cursor
        body.append("\x1b[%d;%dH\x1b[?25h" % (r, c))
    else:
        body.append("\x1b[?25l")
    if body:
        # [2026-10-26] 用同步更新（BSU/ESU）把整帧包起来：终端在同一帧里
        # 原子提交这些行，不再逐行可见地刷。不支持的终端会忽略该私有序列（无害）。
        # 想关掉：设 XLLY_NO_SYNC=1。
        seq = "".join(body)
        if os.environ.get("XLLY_NO_SYNC"):
            term.out.write(seq)
        else:
            term.out.write(SYNC_BEGIN + seq + SYNC_END)
        term.out.flush()

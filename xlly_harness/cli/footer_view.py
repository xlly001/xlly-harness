"""终端几何、光标/鼠标序列与重绘组件（原 ``cli/footer.py``，R136.96 下沉）。

``Footer``（单行状态栏 + 底部提示）、``StdoutProxy``（跨线程整行写）以及
它们依赖的转义序列、宽度/裁剪 helper 都在这里。``cli/footer.py`` 原样
重导出，``from .footer import Footer`` 等既有调用点零改动。

输入侧 ``RawInput`` 留在 ``footer.py``；本模块不反向导入它（无循环）。
``os.name`` 平台特判仍逐条登记在 ``tests/platform_concentration_test.py``
的锚点基线里（本轮只做路径平移，条数不变）。
"""
from __future__ import annotations

import atexit
import os
import shutil
import sys
import threading
import time

from ..quiet import note as _qnote
from .tui_box import Box, column, layout

ESC = "\x1b"

# ── 光标 / 屏幕 ───────────────────────────────────────
ALT_ON = ESC + "[?1049h"
ALT_OFF = ESC + "[?1049l"
CUR_HIDE = ESC + "[?25l"
CUR_SHOW = ESC + "[?25h"
MOUSE_ON = ESC + "[?1000h" + ESC + "[?1006h"      # SGR 扩展坐标
MOUSE_OFF = ESC + "[?1006l" + ESC + "[?1000l"
RESET = ESC + "[0m"
CLEAR_EOL = ESC + "[2K"

# 内容缓冲上限（备用屏模式自己维护视口，必须有上限防止内存涨）
CONTENT_MAX = 4000

def cw(ch: str) -> int:
    from .widths import cw as _cw
    return _cw(ch)

def dw(s) -> int:
    from .widths import dw as _dw
    return _dw(s)

def clip(s, width: int) -> str:
    """按显示宽度截断到 width（保留 ANSI）。调用方传 cols-1，绝不写满。"""
    s = str(s)
    if dw(s) <= width:
        return s
    out, n, i = [], 0, 0
    while i < len(s):
        if s[i] == ESC:
            j = i + 1
            while j < len(s) and s[j] not in ("[",) and not s[j].isalpha():
                j += 1
            out.append(s[i:j + 1])
            i = j + 1
            continue
        k = cw(s[i])
        if n + k > width:
            break
        out.append(s[i])
        n += k
        i += 1
    return "".join(out)

def _env_flag(name: str) -> bool:
    v = os.environ.get(name)
    return bool(v) and v.strip().lower() not in ("0", "off", "false", "no", "")

def _win_console_mode(enable_vt: bool = False):
    """返回 (句柄, 原模式) 或 None。enable_vt=True 时顺带打开 VT。"""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetStdHandle.restype = wintypes.HANDLE
        k32.GetStdHandle.argtypes = [wintypes.DWORD]
        k32.GetConsoleMode.argtypes = [wintypes.HANDLE,
                                       ctypes.POINTER(wintypes.DWORD)]
        k32.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        h = k32.GetStdHandle(-11)
        if not h:
            return None
        mode = wintypes.DWORD()
        if not k32.GetConsoleMode(h, ctypes.byref(mode)):
            return None
        saved = mode.value
        if enable_vt:
            k32.SetConsoleMode(h, saved | 0x0004)
        return h, saved
    except Exception:
        return None

def _win_console_size():
    """Windows 控制台可见窗口尺寸，失败返回 None。"""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class COORD(ctypes.Structure):
            _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]

        class SMALL_RECT(ctypes.Structure):
            _fields_ = [("Left", ctypes.c_short), ("Top", ctypes.c_short),
                        ("Right", ctypes.c_short), ("Bottom", ctypes.c_short)]

        class CSBI(ctypes.Structure):
            _fields_ = [("dwSize", COORD), ("dwCursorPosition", COORD),
                        ("wAttributes", ctypes.c_ushort),
                        ("srWindow", SMALL_RECT),
                        ("dwMaximumWindowSize", COORD)]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetStdHandle.restype = wintypes.HANDLE
        h = k32.GetStdHandle(-11)
        if not h:
            return None
        info = CSBI()
        if not k32.GetConsoleScreenBufferInfo(h, ctypes.byref(info)):
            return None
        cols = info.srWindow.Right - info.srWindow.Left + 1
        rows = info.srWindow.Bottom - info.srWindow.Top + 1
        return (int(cols), int(rows)) if cols >= 20 and rows >= 8 else None
    except Exception:
        return None

class Footer:
    """底部固定区管理器。

    alt_screen=True（默认）：进备用屏，屏幕内容完全由我们钉住；滚轮由
    调用方通过 `scroll(delta)` 转给内容缓冲，底部物理上不可能被顶掉。

    alt_screen=False：用 DECSTBM 滚动区，保留终端原生滚动；但鼠标滚轮
    会滚动整个屏幕，此时必须开鼠标接管（mouse=True）才能保住底部。
    """

    HEAD_ROWS = 0
    FOOT_ROWS = 4

    def __init__(self, stream=None, force: bool = False,
                 alt_screen: bool = True, mouse: bool | None = None,
                 content_lock=None):
        self._stream = stream if stream is not None else sys.stdout
        self._force = force
        self._alt = alt_screen
        # 备用屏下我们自己管滚轮；滚动区模式下也必须开鼠标，否则底部被顶掉
        self._mouse = alt_screen if mouse is None else mouse
        # 外部（如流式渲染器）可用同一把锁串行化整段输出
        self.content_lock = content_lock
        self._installed = False
        self._orig_stdout = None
        self._cache = {}
        self._status = ""
        self._hint = ""
        self._input = ""
        self._cursor = 0          # 光标在 _input 中的字符下标
        self._last_cur = -1       # 上次画到的光标列（用于只移光标的快路径）
        self._active = False
        self._entered_alt = False
        self._entered_mouse = False
        # 备用屏模式的内容缓冲与视口
        self._content = []
        self._off = 0
        # 尺寸查询节流（关键：每帧查会拖慢输入）
        self._size_cache = None
        self._size_ts = 0.0
        self._size_poll = 0.5
        # 线程安全：流式回复在 worker 线程 emit，输入在主线程 render。
        # content_lock 让外部渲染器与底部共用同一把锁，串行化整段输出。
        self.lock = content_lock if content_lock is not None else threading.RLock()
        self.enabled = force or self._is_tty()
        self.cols, self.rows = self._size(force_refresh=True)
        self.g = self._geom(self.rows)

    # ── 能力 ──────────────────────────────────────────
    def _is_tty(self) -> bool:
        """只认输出流的 isatty（stdout 非 TTY 时吐转义码会污染日志）。"""
        if _env_flag("XLLY_FOOTER_FORCE"):
            return True
        if _env_flag("XLLY_FOOTER_OFF"):
            return False
        try:
            if self._stream is not None and self._stream.isatty():
                return True
        except Exception as _e:
            _qnote(_e, "cli/footer.py:775")
        if os.name == "nt" and self._stream is sys.stdout:
            try:
                return _win_console_mode() is not None
            except Exception as _e:
                _qnote(_e, "cli/footer.py:780")
        return False

    def _size(self, force_refresh: bool = False):
        """终端尺寸，带节流与校验。

        实测教训：
          · shutil.get_terminal_size 可能返回 0x0 —— 必须校验，否则几何非法。
          · 每帧都查一次会让输入明显发顿，所以带 0.5s 节流。

        [2026-10-08 审计修复] 取值顺序与渲染层（cli/widths.term_width）对齐：
        XLLY_COLUMNS/XLLY_WIDTH -> 真实 tty winsize -> COLUMNS/LINES 快照
        -> Windows CONOUT$ -> shutil -> (80,24)。原来 COLUMNS/LINES 排在最前，
        而渲染层把 tty 排在最前；COLUMNS 只是启动快照（widths.py 自己记过
        「实测读到过 81，而真实终端只有 45 列」），一旦陈旧，底栏按 81 列画、
        正文按 45 列画，分隔线越界折行会把固定底栏顶走。
        """
        now = time.time()
        if (not force_refresh and self._size_cache is not None
                and now - self._size_ts < self._size_poll):
            return self._size_cache
        out = None
        # 1) 显式覆盖：唯一允许压过实况的入口（与 widths.term_width 一致）
        for _key in ("XLLY_COLUMNS", "XLLY_WIDTH"):
            try:
                _c = int((os.environ.get(_key) or "").strip())
            except Exception:
                continue
            if _c >= 20:
                try:
                    _r = int((os.environ.get("LINES") or "").strip())
                except Exception:
                    _r = 0
                out = (_c, _r if _r >= 8 else 24)
                break
        # 2) 真实终端 winsize：优先于 COLUMNS/LINES 快照，resize 后立刻反映
        if out is None:
            for _st in (self._stream, sys.__stdout__,
                        sys.__stderr__, sys.__stdin__):
                if _st is None:
                    continue
                try:
                    _sz = os.get_terminal_size(_st.fileno())
                except Exception:
                    continue
                if _sz.columns >= 20 and _sz.lines >= 8:
                    out = (_sz.columns, _sz.lines)
                    break
        # 3) COLUMNS/LINES 快照：只在拿不到真实终端时才用
        # [2026-10-08 补] COLUMNS 与 LINES 必须**各自**独立校验：只设 COLUMNS、
        # 没设 LINES 是极常见的（CI、管道、`COLUMNS=120 python ...`）。
        # 原来两个条件用 and 串在一起，缺 LINES 就把有效的 COLUMNS 一起丢掉，
        # 直接掉到 (80,24) —— 而渲染层 widths.term_width 只认 COLUMNS，
        # 于是又变成「正文 120 列、底栏 80 列」的不一致，正是本次要修的病。
        if out is None:
            try:
                c = int((os.environ.get("COLUMNS") or "").strip())
            except Exception:
                c = 0
            if c >= 20:
                try:
                    r = int((os.environ.get("LINES") or "").strip())
                except Exception:
                    r = 0
                out = (c, r if r >= 8 else 24)
        if out is None:
            try:
                t = shutil.get_terminal_size((0, 0))
                if t.columns >= 20 and t.lines >= 8:
                    out = (t.columns, t.lines)
            except Exception as _e:
                _qnote(_e, "cli/footer.py:851")
        if out is None and os.name == "nt":
            out = _win_console_size()
        if out is None:
            out = (80, 24)
        self._size_cache = out
        self._size_ts = now
        return out

    def _geom(self, rows: int) -> dict:
        """底部固定区行几何（行号 1-based），交给 tui_box 的 column 主轴。

        [2026-11-10 TUI 几何收口] 原手算式保留为 :meth:`_geom_legacy`。
        语义映射：column 容器高 = ``rows``，内容区自上而下是
        ``scroll(flex:1) + sep(1) + inp(1) + sta(1) + hint(1)``；四行固定
        高度把滚动区挤到 ``rows - FOOT_ROWS``，与旧式
        ``r_sep = rows - FOOT_ROWS + 1`` 同解。

        已知坑：column 容器的主轴是**高**，交叉轴才是宽；引擎早期按
        width 取主轴会把两轴读反，这里只传 height 规格即可避开。

        退化输入（``rows < FOOT_ROWS``）保持旧口径：终端尺寸查询本身拒绝
        <8 行（见 :meth:`_size`），这条分支只为不改变极小值的旧行为。
        """
        rows = max(0, int(rows))
        if rows < self.FOOT_ROWS:
            return self._geom_legacy(rows)
        tree = layout(column(
            Box(height="flex:1", name="scroll"),
            Box(height=1, name="sep"),
            Box(height=1, name="inp"),
            Box(height=1, name="sta"),
            Box(height=1, name="hint"),
        ), 1, rows)
        sep0 = tree.find("sep").y          # 0-based；1-based 行号 +1
        return {
            "scroll_top": self.HEAD_ROWS + 1,
            "scroll_bot": max(self.HEAD_ROWS + 1, sep0),
            "sep": sep0 + 1,
            "inp": sep0 + 2,
            "sta": sep0 + 3,
            "hint": sep0 + 4,
        }

    def _geom_legacy(self, rows: int) -> dict:
        """底部固定区行几何旧实现（对照用，保持原样，不参与生产调用）。"""
        r_sep = rows - self.FOOT_ROWS + 1
        return {
            "scroll_top": self.HEAD_ROWS + 1,
            "scroll_bot": max(self.HEAD_ROWS + 1, r_sep - 1),
            "sep": r_sep,
            "inp": r_sep + 1,
            "sta": r_sep + 2,
            "hint": rows,
        }

    # ── 底层写 ────────────────────────────────────────
    def _write(self, s: str) -> None:
        try:
            self._stream.write(s)
        except Exception as _e:
            _qnote(_e, "cli/footer.py:876")

    def _flush(self) -> None:
        try:
            self._stream.flush()
        except Exception as _e:
            _qnote(_e, "cli/footer.py:882")

    # ── 生命周期 ──────────────────────────────────────
    def setup(self) -> None:
        if not self.enabled or self._active:
            return
        _win_console_mode(enable_vt=True)
        g = self.g
        buf = []
        if self._alt and not self._entered_alt:
            buf.append(ALT_ON)                 # 进备用屏（关键）
            self._entered_alt = True
        if self._mouse and not self._entered_mouse:
            buf.append(MOUSE_ON)
            self._entered_mouse = True
        if not self._installed:
            buf.append(CUR_HIDE + ESC + "[2J" + ESC + "[H")
        if not self._alt:
            # 滚动区模式：底部 FOOT_ROWS 行排除在滚动区外
            buf.append(ESC + "[%d;%dr" % (g["scroll_top"], g["scroll_bot"]))
            buf.append(ESC + "[%d;1H" % g["scroll_bot"])
        buf.append(CUR_SHOW)
        self._write("".join(buf))
        self._flush()
        self._active = True
        self.render()

    def shutdown(self) -> None:
        """退出兜底：复位滚动区/鼠标/备用屏。"""
        try:
            if self._active or self._entered_alt or self._entered_mouse:
                self._write(ESC + "[r" + CUR_SHOW)
                if self._entered_mouse:
                    self._write(MOUSE_OFF)
                    self._entered_mouse = False
                if self._entered_alt:
                    self._write(ALT_OFF)
                    self._entered_alt = False
                self._flush()
                self._active = False
        except Exception as _e:
            _qnote(_e, "cli/footer.py:923")

    def uninstall(self) -> None:
        if self._installed and self._orig_stdout is not None:
            try:
                sys.stdout = self._orig_stdout
            except Exception as _e:
                _qnote(_e, "cli/footer.py:930")
            self._installed = False
        self.shutdown()

    def close(self) -> None:
        """收尾：恢复 stdout + 复位滚动区/鼠标/备用屏。"""
        self.uninstall()

    def install(self) -> None:
        """接管 sys.stdout：所有 print() 自动落进内容区。"""
        if not self.enabled or self._installed:
            return
        self._orig_stdout = sys.stdout
        try:
            atexit.register(self.shutdown)
        except Exception as _e:
            _qnote(_e, "cli/footer.py:946")
        sys.stdout = StdoutProxy(self)
        self._installed = True
        self.setup()

    # ── 内容区输出 ────────────────────────────────────
    def emit(self, text: str = "", end: str = "\n") -> None:
        """写一行内容。

        备用屏模式：追加进自维护缓冲，然后只重画可视窗口（视口）。
        滚动区模式：定位滚动区底 -> 写 -> 换行，让终端自己滚。
        """
        if not self.enabled:
            self._write(str(text) + (end or ""))
            self._flush()
            return
        with self.lock:
            if self._alt:
                full = str(text) + (end or "")
                parts = full.split("\n")
                if parts and parts[-1] == "":
                    parts.pop()               # 结尾换行不产生空行
                if not parts:
                    parts = [""]
                self._content.extend(parts)
                # 超过上限就丢最旧的，同时把视口偏移一起调整
                if len(self._content) > CONTENT_MAX:
                    drop = len(self._content) - CONTENT_MAX
                    del self._content[:drop]
                    self._off = max(0, self._off - drop)
                self._off = 0                 # 新输出 -> 回到尾部
                self._paint_content()
                return
            # ── 滚动区模式 ──
            c, g = self.cols, self.g
            full = str(text) + (end or "")
            lines = full.split("\n")
            if lines and lines[-1] == "":
                lines.pop()
            if not lines:
                lines = [""]
            buf = []
            for ln in lines:
                buf.append(ESC + "[%d;1H" % g["scroll_bot"] + CLEAR_EOL +
                           clip(ln, c - 1))
                buf.append("\n")
            self._write("".join(buf))
            self._flush()

    def _paint_content(self) -> None:
        """把可视窗口画进内容区（备用屏模式）。调用方需持有 self.lock。"""
        if not self._alt or not self._active:
            return
        c, g = self.cols, self.g
        top, bot = g["scroll_top"], g["scroll_bot"]
        h = bot - top + 1
        if h <= 0:
            return
        n = len(self._content)
        end = max(0, n - self._off)
        start = max(0, end - h)
        view = self._content[start:end]
        buf = [CUR_HIDE]
        row = top
        for ln in view:
            buf.append(ESC + "[%d;1H" % row + CLEAR_EOL +
                       clip(ln, c - 1))
            row += 1
        while row <= bot:                       # 清掉余下的空行
            buf.append(ESC + "[%d;1H" % row + CLEAR_EOL)
            row += 1
        buf.append(CUR_SHOW)
        self._write("".join(buf))
        self._flush()

    def scroll(self, delta: int) -> bool:
        """滚轮：正数向上看历史。备用屏模式下由我们处理。"""
        if not self._alt:
            return False
        with self.lock:
            n = len(self._content)
            g = self.g
            h = max(1, g["scroll_bot"] - g["scroll_top"] + 1)
            max_off = max(0, n - h)
            new = min(max_off, max(0, self._off + int(delta)))
            if new == self._off:
                return False
            self._off = new
            self._paint_content()
            return True

    def scroll_percent(self) -> int:
        n = len(self._content)
        g = self.g
        h = max(1, g["scroll_bot"] - g["scroll_top"] + 1)
        max_off = max(0, n - h)
        if max_off == 0:
            return 100
        return int((max_off - self._off) / max_off * 100)

    def clear(self) -> None:
        """清空内容区（底部保持不动）。"""
        with self.lock:
            self._content.clear()
            self._off = 0
            if self._alt:
                self._paint_content()
            else:
                self._write(ESC + "[2J" + ESC + "[H")
                self._flush()

    # ── 底部 ──────────────────────────────────────────
    def _put(self, row: int, content: str, buf: list) -> bool:
        if self._cache.get(row) == content:
            return False
        self._cache[row] = content
        buf.append(ESC + "[%d;1H" % row + CLEAR_EOL + content)
        return True

    def set_status(self, text: str) -> None:
        self._status = str(text)
        self.render()

    def set_hint(self, text: str) -> None:
        """设置提示行文本。

        [2026-10-05] 加变化守卫：Ctrl+R 搜索时每敲一个字符都会调用，
        无脑 render() 会白刷（差异刷新会挡住写屏，但收集缓存仍有开销）。
        """
        s = str(text)
        if s == self._hint:
            return
        self._hint = s
        self.render()

    def set_input(self, text: str, cursor: int | None = None) -> None:
        """设置输入框内容；(可选) 光标在 text 中的字符下标。

        [2026-10-05] 加 cursor：左右方向键 / Home / End 需要把光标放在
        行中间，原来恒等于行尾。
        """
        self._input = str(text)
        self._cursor = len(self._input) if cursor is None else max(
            0, min(int(cursor), len(self._input)))
        self.render()

    def render(self) -> None:
        if not self.enabled or not self._active:
            return
        with self.lock:
            self._render_locked()

    def _render_locked(self) -> None:
        c, g = self.cols, self.g
        if self._alt:
            # 尺寸变了要把内容重排到新宽度，所以整窗重画
            self._paint_content()
        sep = "\x1b[90m" + "─" * (c - 1) + RESET
        buf, moved = [], False
        moved |= self._put(g["sep"], sep, buf)
        moved |= self._put(g["inp"], "\x1b[36m❯ " + RESET +
                           clip(self._input, c - 3), buf)
        moved |= self._put(g["sta"], clip(self._status, c - 1), buf)
        moved |= self._put(g["hint"], clip(self._hint, c - 1), buf)
        # [2026-10-05] 光标列：按**显示宽度**算（CJK 双宽），并夹在可见区内
        cur_chars = self._cursor if self._cursor is not None else len(self._input)
        cur_col = 3 + min(dw(self._input[:cur_chars]), max(0, c - 3))
        if moved:
            buf.insert(0, CUR_HIDE)
            buf.append(ESC + "[%d;%dH" % (g["inp"], cur_col))
            buf.append(CUR_SHOW)
            self._write("".join(buf))
            self._flush()
            self._last_cur = cur_col
        elif cur_col != self._last_cur:
            # 内容没变但光标动了（左右键/Home/End）——只移光标，不重画整行
            self._write(CUR_HIDE + ESC + "[%d;%dH" % (g["inp"], cur_col)
                        + CUR_SHOW)
            self._flush()
            self._last_cur = cur_col

    # ── 自愈 ──────────────────────────────────────────
    def reflow(self) -> str:
        """把底部重新钉回原位。返回 '' | 'resize' | 'redraw'。"""
        if not self.enabled:
            return ""
        with self.lock:
            cols, rows = self._size()
            if (cols, rows) != (self.cols, self.rows):
                self.cols, self.rows = cols, rows
                self.g = self._geom(rows)
                self._cache.clear()
                self._active = False
                self.setup()
                return "resize"
            if not self._active:
                self.setup()
                return "redraw"
            return ""

    def invalidate_size(self) -> None:
        """尺寸可能变了（收到 resize 信号时调用），下次 _size 强制重查。"""
        self._size_ts = 0.0

class StdoutProxy:
    """最小 stdout 替身：让既有 print() 落进内容区。"""

    def __init__(self, footer: Footer):
        self._f = footer
        self._real = (footer._orig_stdout if footer._orig_stdout
                      else sys.__stdout__)

    def write(self, s):
        if not s:
            return 0
        self._f.emit(str(s), end="")
        return len(s)

    def writelines(self, lines):
        for ln in lines:
            self.write(ln)

    def flush(self):
        try:
            self._real.flush()
        except Exception as _e:
            _qnote(_e, "cli/footer.py:1173")

    def __getattr__(self, name):
        return getattr(self._real, name)

    def isatty(self):
        try:
            return bool(self._real.isatty())
        except Exception:
            return False

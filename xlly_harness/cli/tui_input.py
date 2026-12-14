"""底部三行固定：上边框 + 输入行 + 下边框。逐行清行，不用 save/restore。

注意：当前 REPL 走原生 input() + readline（见 repl._init_readline），
本模块是早期自绘输入框，尚未接到主流程。改输入体验请优先改 repl.py。
"""

from ..utils import os_compat
import sys
import os
import signal


def _size():
    try:
        cols, rows = os_compat.get_terminal_size()
        return max(cols, 20), max(rows, 6)
    except Exception:
        return 80, 24


def _width(c):
    """[2026-10-04] 收敛到 cli.widths 单一事实源。"""
    from .widths import cw as _wcw
    return _wcw(c)


def _dw(s):
    """显示宽度。"[2026-10-02] 宽度计算收敛：委托 cli.widths 单一事实源。"委托 cli.widths，单一事实源。"""
    from . import widths as _widths
    return _widths.dw(s)

def _truncate_tail(text, max_cols):
    """按显示宽度从尾部截断（保留最后的内容）。"""
    if _dw(text) <= max_cols:
        return text
    acc = []
    w = 0
    for c in reversed(text):
        cw = _width(c)
        if w + cw > max_cols:
            break
        acc.append(c)
        w += cw
    return "".join(reversed(acc))


def _truncate_head(text, max_cols):
    """从头部截断。"""
    if _dw(text) <= max_cols:
        return text
    acc = []
    w = 0
    for c in text:
        cw = _width(c)
        if w + cw > max_cols:
            break
        acc.append(c)
        w += cw
    return "".join(acc)


class BottomInput:
    def __init__(self, prompt="> "):
        self.prompt = prompt
        self.buf = ""
        self._setup_done = False
        self._orig_winch = None

    # ── 行位置 ──────────────────────────────
    def _scroll_bottom(self):
        _, rows = _size()
        return max(1, rows - 3)

    def _border_row(self):
        _, rows = _size()
        return rows - 2

    def _input_row(self):
        _, rows = _size()
        return rows - 1

    def _bottom_row(self):
        _, rows = _size()
        return rows

    # ── 建立 ────────────────────────────────
    def setup(self):
        if self._setup_done:
            return
        cols, rows = _size()
        sb = self._scroll_bottom()
        try:
            sys.stdout.write(f"\033[{1};{sb}r")
            sys.stdout.write(f"\033[{sb};1H")
            sys.stdout.write("\033[J")
            sys.stdout.flush()
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "cli/tui_input:93")
        self._setup_done = True
        self._draw_borders()
        self._redraw_input()
        try:
            self._orig_winch = signal.getsignal(signal.SIGWINCH)
            signal.signal(signal.SIGWINCH, self._on_winch)
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "cli/tui_input:101")

    def teardown(self):
        try:
            sys.stdout.write("\033[r")
            cols, rows = _size()
            sys.stdout.write(f"\033[{rows};1H")
            sys.stdout.write("\n")
            sys.stdout.flush()
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "cli/tui_input:111")
        self._setup_done = False

    def _on_winch(self, signum, frame):
        try:
            cols, rows = _size()
            sb = self._scroll_bottom()
            sys.stdout.write(f"\033[{1};{sb}r")
            self._draw_borders()
            self._redraw_input()
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "cli/tui_input:122")

    # ── 绘制 ────────────────────────────────
    def _draw_borders(self):
        cols, _ = _size()
        line = "─" * max(1, cols - 1)
        try:
            # 上边框
            sys.stdout.write(f"\033[{self._border_row()};1H")
            sys.stdout.write("\033[2K")
            sys.stdout.write(line)
            # 下边框
            sys.stdout.write(f"\033[{self._bottom_row()};1H")
            sys.stdout.write("\033[2K")
            sys.stdout.write(line)
            # 光标回输入行
            sys.stdout.write(f"\033[{self._input_row()};1H")
            sys.stdout.flush()
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "cli/tui_input:141")

    def _redraw_input(self):
        cols, _ = _size()
        text = self.prompt + self.buf
        text = _truncate_tail(text, cols - 1)
        try:
            sys.stdout.write(f"\033[{self._input_row()};1H")
            sys.stdout.write("\033[2K")
            sys.stdout.write(text)
            sys.stdout.flush()
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "cli/tui_input:153")

    def _clear_input(self):
        try:
            sys.stdout.write(f"\033[{self._input_row()};1H")
            sys.stdout.write("\033[2K")
            sys.stdout.flush()
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "cli/tui_input:161")

    # ── 输出到滚动区 ────────────────────────
    def print_above(self, text="", end="\n"):
        sb = self._scroll_bottom()
        full = text + (end if end else "")
        lines = full.split("\n")
        if lines and lines[-1] == "":
            lines = lines[:-1]
        if not lines:
            lines = [""]

        cols, _ = _size()
        try:
            for line in lines:
                # 超宽的手动截断（避免自动换行破坏滚动）
                line = _truncate_head(line, cols - 1)
                # 定位到滚动区底部
                sys.stdout.write(f"\033[{sb};1H")
                sys.stdout.write("\033[2K")
                sys.stdout.write(line)
                # 换行触发滚动（光标留在 sb 行首）
                sys.stdout.write("\n")
            sys.stdout.flush()
        except Exception:
            try:
                print(text, end=end)
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "cli/tui_input:189")
        # 重画输入行
        self._redraw_input()

    def print(self, *args, **kwargs):
        end = kwargs.pop("end", "\n")
        sep = kwargs.pop("sep", " ")
        text = sep.join(str(a) for a in args)
        self.print_above(text, end)

    def update_prompt(self, prompt):
        self.prompt = prompt
        self._redraw_input()

    # ── 读一行 ──────────────────────────────
    def readline(self):
        self.setup()
        self.buf = ""
        self._redraw_input()

        import termios
        import tty
        fd = sys.stdin.fileno()

        try:
            old = termios.tcgetattr(fd)
        except Exception:
            try:
                return input(self.prompt)
            except (EOFError, KeyboardInterrupt):
                return None

        try:
            tty.setraw(fd)
            while True:
                ch = sys.stdin.read(1)
                if not ch:
                    return None
                o = ord(ch)
                if o == 3:      # Ctrl+C
                    self.buf = ""
                    self._clear_input()
                    raise KeyboardInterrupt
                if o == 4:      # Ctrl+D
                    return None
                if o in (10, 13):   # Enter
                    text = self.buf
                    self.buf = ""
                    return text
                if o in (127, 8):   # Backspace
                    if self.buf:
                        self.buf = self.buf[:-1]
                        self._redraw_input()
                    continue
                if o == 21:     # Ctrl+U
                    self.buf = ""
                    self._redraw_input()
                    continue
                if o == 23:     # Ctrl+W
                    self.buf = self.buf.rstrip()
                    i = self.buf.rfind(" ")
                    self.buf = self.buf[:i + 1] if i >= 0 else ""
                    self._redraw_input()
                    continue
                if o == 27:     # ESC 序列
                    try:
                        nxt = sys.stdin.read(1)
                        if nxt == "[":
                            sys.stdin.read(1)
                    except Exception as _e:
                        from ..quiet import note as _qnote
                        _qnote(_e, "cli/tui_input:259")
                    continue
                if 32 <= o < 127 or o > 127:
                    self.buf += ch
                    self._redraw_input()
        finally:
            try:
                termios.tcsetattr(fd, termios.TCSADRAIN, old)
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "cli/tui_input:268")


_INPUT = None


def get_input():
    global _INPUT
    if _INPUT is None:
        _INPUT = BottomInput()
    return _INPUT

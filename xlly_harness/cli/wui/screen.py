"""screen.py：终端能力探测 + 备用屏/光标控制 + 三档降级判定。

探测顺序（每项独立、互不阻塞，任何一步失败都不影响后续）：
  环境变量（零成本） -> DSR 主动查询（100ms 超时，拿不到就放弃） -> 保守默认

结果只算一次，装进 Capability；layout / renderer 只读它，不各自判断。

依据 docs/RESEARCH.md §1.1：
  * DECSTBM 支持矩阵：主流终端 full，cmd.exe / conhost 只 partial
  * decstbm-persistent-no-reset 陷阱：崩溃后滚动区不会自动消失，
    必须在 try/finally 与信号处理器里发 ESC[r —— 这是本模块 cleanup() 的由来
"""
from __future__ import annotations

from ...utils import os_compat
import os
import re
import signal
import sys
import time
from ...quiet import note as _qnote

# ── ANSI 序列 ────────────────────────────────────────────
CSI = "\x1b["
ENTER_ALT = CSI + "?1049h"
EXIT_ALT = CSI + "?1049l"
HIDE_CURSOR = CSI + "?25l"
SHOW_CURSOR = CSI + "?25h"
RESET_SCROLL = CSI + "r"          # DECSTBM 复位（等价 ESC[1;rows r）
SAVE_CURSOR = CSI + "s"
RESTORE_CURSOR = CSI + "u"
DSR = CSI + "6n"                  # 设备状态报告：问光标位置，期望 ESC[<r>;<c>R

DSR_TIMEOUT = 0.1                 # 100ms；无响应立即放弃，绝不挂死
DEFAULT_SIZE = (80, 24)

# DECSTBM 判定表（docs/RESEARCH.md §1.1 的终端支持矩阵）
DECSTBM_FULL_TERMS = (
    "xterm", "kitty", "alacritty", "wezterm", "ghostty", "foot",
    "tmux", "screen", "rxvt", "konsole", "linux",
)
DECSTBM_FULL_PROGRAMS = (
    "Apple_Terminal",   # macOS Terminal.app
    "iTerm.app",
    "WezTerm",
    "ghostty",
    "vscode",           # VS Code 集成终端底层是 xterm.js，支持 DECSTBM
)


class Capability:
    """一次探测的结论。layout / renderer 只读这个对象。"""

    def __init__(self):
        self.term = ""
        self.term_program = ""
        self.decstbm = "unknown"      # full | partial | unknown
        self.colors = 16              # 24 | 256 | 16
        self.alt_screen = True
        self.size = DEFAULT_SIZE      # (cols, rows)
        self.unicode_wide = False
        self.strategy = "B"           # A | B | C
        self.notes = []               # 探测过程中的说明，demo 里会打印

    def summary_line(self) -> str:
        """可 grep 的一行摘要，供脚本/日志核对。"""
        return (
            f"[cap] term={self.term or '-'} term_program={self.term_program or '-'} "
            f"decstbm={self.decstbm} colors={self.colors} "
            f"alt_screen={self.alt_screen} size={self.size[0]}x{self.size[1]} "
            f"unicode_wide={self.unicode_wide} strategy={self.strategy}"
        )

    def detail_lines(self) -> list:
        """给人看的多行摘要（demo 主区里显示）。"""
        return [
            f"term          : {self.term or '(未设置)'}",
            f"term_program  : {self.term_program or '(未识别)'}",
            f"decstbm       : {self.decstbm}",
            f"colors        : {self.colors}bit",
            f"alt_screen    : {self.alt_screen}",
            f"size          : {self.size[0]}x{self.size[1]}",
            f"unicode_wide  : {self.unicode_wide}",
            f"strategy      : {self.strategy}",
        ]


# ── 探测 ─────────────────────────────────────────────────

def _detect_term_program() -> str:
    e = os.environ
    if e.get("WT_SESSION"):
        return "Windows Terminal"
    if (e.get("ConEmuANSI") or "").upper() == "ON":
        return "ConEmu"
    if e.get("KONSOLE_VERSION"):
        return "Konsole"
    if e.get("VTE_VERSION"):
        return "GNOME Terminal (VTE)"
    if e.get("TERM_PROGRAM"):
        return e["TERM_PROGRAM"]
    return ""


def _detect_decstbm(term: str, term_program: str, notes: list) -> str:
    """三档判定：已知完整 / 已知部分 / 未知时用 DSR 问一句。

    优先级很关键：Windows 必须**先**判「是否已知完整终端」，再考虑 TERM 字符串。
    因为在 Windows 上 TERM 往往是被环境（Git Bash / MSYS / 用户自己）设成
    xterm-256color 之类的通用值，而真正的渲染器可能是 conhost —— 后者按
    RESEARCH §1.1 只 partial。先把 TERM 当依据会让 conhost 误判成 full。
    """
    low_term = (term or "").lower()
    if os.environ.get("WT_SESSION"):
        notes.append("WT_SESSION 存在 -> Windows Terminal，DECSTBM 完整")
        return "full"
    if term_program in DECSTBM_FULL_PROGRAMS:
        notes.append(f"term_program={term_program} 在完整支持列表")
        return "full"
    if os.name == "nt":
        # 已排除 Windows Terminal / xterm.js 系（上面两条），剩下的是
        # conhost / cmd.exe 一类的 legacy 控制台：保守判 partial（策略 B 到处能跑）
        if any(h in low_term for h in DECSTBM_FULL_TERMS):
            notes.append(
                f"Windows 且无 WT_SESSION，但 TERM={term} 看似通用值 -> 保守判 partial"
            )
        else:
            notes.append("Windows 且无 WT_SESSION -> 视为 conhost/cmd.exe（DECSTBM partial）")
        return "partial"
    if any(h in low_term for h in DECSTBM_FULL_TERMS):
        notes.append(f"TERM={term} 命中完整支持列表")
        return "full"
    resp = _dsr_probe()
    if resp:
        notes.append(f"DSR 有响应（{resp.strip()}）-> DECSTBM 完整")
        return "full"
    notes.append("DSR 无响应（100ms 超时）-> 按 partial 处理")
    return "partial"


def _detect_colors(term: str) -> int:
    colorterm = (os.environ.get("COLORTERM") or "").lower()
    if colorterm in ("truecolor", "24bit"):
        return 24
    if "256color" in (term or "").lower():
        return 256
    return 16


def _detect_alt_screen(notes: list, trusted: bool = False) -> bool:
    """备用屏探测。

    规格：发 ESC[?1049h 后读一次光标位置，无响应则降级。
    工程补充（实测得来）：Windows 控制台默认不把 DSR 回包送进输入流，必须先开
    ENABLE_VIRTUAL_TERMINAL_INPUT（见 _win_console_mode），否则会把「收不到回包」
    误判成「不支持备用屏」——实测 Windows Terminal 就踩了这个假阴性，
    导致本该走策略 A 的终端被降级成 B。
    因此：对**已知现代终端**（trusted=True）探测无响应不视为失败。
    """
    if not _can_probe():
        notes.append("非 tty，跳过备用屏实测 -> 假定支持")
        return True
    restore = _win_console_mode(True)
    try:
        resp = _dsr_probe(prefix=ENTER_ALT + HIDE_CURSOR)
    finally:
        if restore:
            restore()
        # 探测不留副作用：无论结果如何都先退出备用屏，交给 Screen.enter() 正式进入
        try:
            sys.stdout.write(EXIT_ALT + SHOW_CURSOR)
            sys.stdout.flush()
        except Exception as _e:
            _qnote(_e, "cli/wui/screen.py:172")
    if resp:
        notes.append("备用屏实测通过（ESC[?1049h 后 DSR 有响应）")
        return True
    if trusted:
        notes.append("已知现代终端，备用屏探测无响应不视为失败 -> 假定支持")
        return True
    notes.append("备用屏实测无响应 -> alt_screen=False")
    return False


def _win_console_mode(enable_vt: bool):
    """Windows：临时关掉行缓冲/回显并开启 VT 输入，让 DSR 回包能作为输入读到。

    返回「还原函数」；平台不支持或任何一步失败都返回 None（调用方按探测不可用处理）。
    """
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetStdHandle.restype = wintypes.HANDLE
        k32.GetStdHandle.argtypes = [wintypes.DWORD]
        k32.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        k32.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]

        ENABLE_PROCESSED_INPUT = 0x0001
        ENABLE_LINE_INPUT = 0x0002
        ENABLE_ECHO_INPUT = 0x0004
        ENABLE_VIRTUAL_TERMINAL_INPUT = 0x0200

        handle = k32.GetStdHandle(-10)  # STD_INPUT_HANDLE
        mode = wintypes.DWORD()
        if not k32.GetConsoleMode(handle, ctypes.byref(mode)):
            return None
        saved = mode.value
        new = (saved & ~(ENABLE_LINE_INPUT | ENABLE_ECHO_INPUT | ENABLE_PROCESSED_INPUT))
        if enable_vt:
            new |= ENABLE_VIRTUAL_TERMINAL_INPUT
        if not k32.SetConsoleMode(handle, new):
            return None

        def _restore():
            try:
                k32.SetConsoleMode(handle, saved)
            except Exception as _e:
                _qnote(_e, "cli/wui/screen.py:220")

        return _restore
    except Exception:
        return None


def detect_size() -> tuple:
    """三级取尺寸：ioctl -> COLUMNS/LINES -> 80x24。"""
    try:
        s = os_compat.get_terminal_size()
        if s.columns > 0 and s.lines > 0:
            return (int(s.columns), int(s.lines))
    except Exception as _e:
        _qnote(_e, "cli/wui/screen.py:234")
    try:
        c = int((os.environ.get("COLUMNS") or "").strip())
        r = int((os.environ.get("LINES") or "").strip())
        if c > 0 and r > 0:
            return (c, r)
    except Exception as _e:
        _qnote(_e, "cli/wui/screen.py:241")
    return DEFAULT_SIZE


def detect_unicode_wide() -> bool:
    """能否按 CJK 双宽排版。

    规格：LANG/LC_ALL 含 UTF-8 -> True。
    补充：Windows 上 LANG 通常为空，但控制台按 UTF-8 输出时（chcp 65001 /
    PYTHONUTF8）Unicode 边框实测可靠（repl.py 的横幅就是证据），所以这里
    额外看一次 stdout 编码，避免在 Windows 上无谓退化成 ASCII 边框。
    """
    for k in ("LC_ALL", "LC_CTYPE", "LANG"):
        v = (os.environ.get(k) or "").upper()
        if "UTF-8" in v or "UTF8" in v:
            return True
    if os.name == "nt":
        enc = (getattr(sys.stdout, "encoding", "") or "").lower()
        if "utf" in enc:
            return True
    return False


def _can_probe() -> bool:
    """DSR 查询要能读写 tty 才有意义，否则直接跳过（不挂死）。"""
    try:
        return bool(sys.stdin.isatty() and sys.stdout.isatty())
    except Exception:
        return False


def _dsr_probe(prefix: str = "") -> str:
    """发 ESC[6n 问光标位置，DSR_TIMEOUT 内拿不到 ESC[<r>;<c>R 就返回空串。

    POSIX 用 termios 切 cbreak（否则整行缓冲读不到回包）；
    Windows 控制台没有 termios，用 msvcrt 尽力而为，失败即返回空串。
    """
    if not _can_probe():
        return ""
    buf = ""
    pattern = re.compile(r"\x1b\[\d+;\d+R")
    try:
        if os.name == "nt":
            import msvcrt
            sys.stdout.write(prefix + DSR)
            sys.stdout.flush()
            deadline = time.time() + DSR_TIMEOUT
            while time.time() < deadline:
                if msvcrt.kbhit():
                    buf += msvcrt.getwch()
                    m = pattern.search(buf)
                    if m:
                        return m.group(0)
                else:
                    time.sleep(0.005)
            return ""
        # [2026-10-02 win] termios/tty 是 POSIX 专属；Windows 上没有。
        # 这套 DSR 查询本来就是为了探测终端能力，探不到就老实返回空串，
        # 由上层走保守策略——绝不能因为缺模块把整个界面炸掉。
        if os.name == "nt":
            return ""
        try:
            import select
            import termios
            import tty
        except Exception:
            return ""
        try:
            fd = sys.stdin.fileno()
            saved = termios.tcgetattr(fd)
        except Exception:
            return ""
        try:
            tty.setcbreak(fd)
            sys.stdout.write(prefix + DSR)
            sys.stdout.flush()
            deadline = time.time() + DSR_TIMEOUT
            while time.time() < deadline:
                left = deadline - time.time()
                if left <= 0:
                    break
                r, _, _ = select.select([sys.stdin], [], [], left)
                if not r:
                    break
                chunk = os.read(fd, 64).decode("utf-8", errors="replace")
                if not chunk:
                    break
                buf += chunk
                m = pattern.search(buf)
                if m:
                    return m.group(0)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, saved)
    except Exception:
        return ""
    return ""


def derive_strategy(cap: Capability) -> str:
    """三档判定：A 首选 / B 降级 / C 极端兜底。"""
    term = (cap.term or "").strip().lower()
    if term in ("", "dumb") or cap.colors < 16:
        return "C"
    if cap.decstbm == "full" and cap.alt_screen:
        return "A"
    return "B"


def probe_capabilities() -> Capability:
    cap = Capability()
    cap.term = os.environ.get("TERM", "")
    cap.term_program = _detect_term_program()

    # TERM=dumb / 空 -> 直接 C，不再探测（省掉无谓的 DSR 等待）
    low = cap.term.strip().lower()
    if low in ("", "dumb"):
        cap.notes.append(f"TERM={cap.term or '(空)'} -> 能力不足，直接策略 C")
        cap.decstbm = "unknown"
        cap.alt_screen = False
        cap.colors = _detect_colors(cap.term)
        cap.size = detect_size()
        cap.unicode_wide = detect_unicode_wide()
        cap.strategy = derive_strategy(cap)
        return cap

    cap.decstbm = _detect_decstbm(cap.term, cap.term_program, cap.notes)
    cap.colors = _detect_colors(cap.term)
    # 已知现代终端（DECSTBM 完整）对备用屏探测的失败不做降级，见 _detect_alt_screen
    trusted = (cap.decstbm == "full") or bool(os.environ.get("WT_SESSION"))
    cap.alt_screen = _detect_alt_screen(cap.notes, trusted=trusted)
    cap.size = detect_size()
    cap.unicode_wide = detect_unicode_wide()
    cap.strategy = derive_strategy(cap)
    return cap


# ── 屏幕控制 ─────────────────────────────────────────────

class Screen:
    """备用屏 / 光标 / 清理 / 信号。

    cleanup() 幂等：信号处理器与 finally 都会调它，重复调用安全。
    """

    def __init__(self, cap: Capability = None, stream=None):
        self.cap = cap or probe_capabilities()
        self.out = stream or sys.stdout
        self._cleaned = False
        self._entered = False
        self._prev_handlers = {}

    # -- 基础输出 --
    def write(self, s: str) -> None:
        try:
            self.out.write(s)
        except Exception as _e:
            _qnote(_e, "cli/wui/screen.py:397")

    def flush(self) -> None:
        try:
            self.out.flush()
        except Exception as _e:
            _qnote(_e, "cli/wui/screen.py:403")

    # -- 备用屏 / 光标 --
    def enter(self) -> None:
        if self._entered or self.cap.strategy == "C":
            return
        self.write(ENTER_ALT + HIDE_CURSOR)
        self.flush()
        self._entered = True

    def exit(self) -> None:
        if not self._entered:
            return
        self.write(EXIT_ALT + SHOW_CURSOR)
        self.flush()
        self._entered = False

    def cleanup(self) -> None:
        """【关键】复位滚动区 + 退出备用屏 + 恢复光标。幂等。"""
        if self._cleaned:
            return
        self._cleaned = True
        self.write(RESET_SCROLL + EXIT_ALT + SHOW_CURSOR)
        self.flush()

    # -- 光标与清屏 --
    def move(self, row: int, col: int) -> None:
        self.write(f"{CSI}{int(row)};{int(col)}H")

    def clear_line(self) -> None:
        self.write(CSI + "2K")

    def clear_screen(self) -> None:
        self.write(CSI + "2J")

    def get_size(self) -> tuple:
        return detect_size()

    # -- 信号 --
    def setup_signals(self) -> None:
        """SIGINT/SIGTERM/SIGHUP -> 先 cleanup 再退出（双保险之一）。"""

        def _handler(signum, _frame):
            self.cleanup()
            try:
                signal.signal(signum, signal.SIG_DFL)
            except Exception as _e:
                _qnote(_e, "cli/wui/screen.py:450")
            # 抛 SystemExit 让 finally 也走一遍（cleanup 幂等，不会重复发序列）
            raise SystemExit(128 + int(signum))

        for name in ("SIGINT", "SIGTERM", "SIGHUP"):
            sig = getattr(signal, name, None)
            if sig is None:
                continue
            try:
                self._prev_handlers[sig] = signal.getsignal(sig)
                signal.signal(sig, _handler)
            except Exception as _e:
                # 非主线程 / 平台不支持：跳过，finally 仍是兜底
                _qnote(_e, "cli/wui/screen.py:462")

    def restore_signals(self) -> None:
        for sig, old in self._prev_handlers.items():
            try:
                signal.signal(sig, old)
            except Exception as _e:
                _qnote(_e, "cli/wui/screen.py:470")
        self._prev_handlers.clear()
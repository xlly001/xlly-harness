"""跨平台兼容层（唯一收口）。

[2026-10-02 新增 · 跨平台移植]

目的：把散落在各处的系统差异（终端宽度、临时目录、shell 调用方式、
后台进程启动参数、Windows 垫片）收进这里，业务代码只调本模块，
不再各自 import platform / 裸调 os.get_terminal_size。

零第三方依赖，纯标准库。POSIX / Android / Windows 三态都覆盖。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from ..quiet import note as _qnote

# ── 系统探测 ─────────────────────────────────────────────
def is_windows() -> bool:
    return os.name == "nt"


def is_android() -> bool:
    return ("ANDROID_ROOT" in os.environ
            or "com.termux" in os.environ.get("PREFIX", "")
            or os.path.exists("/data/data/com.termux"))


def system_name() -> str:
    try:
        import platform
        return platform.system() or ""
    except Exception:
        return "Windows" if is_windows() else "Linux"


# ── 终端宽度（替代裸调 os.get_terminal_size）─────────────
def _windows_console_width() -> int:
    """Windows 专有：直接问控制台窗口宽度，stdout 被重定向也能拿到。

    为什么需要它：os.get_terminal_size 要求那个流本身是真控制台。
    一旦输出被重定向（`> log.txt`、`| more`），三种标准流都不是
    tty，于是整条链退到 shutil —— 而 shutil 优先读 COLUMNS 环境
    变量（进程启动快照，窗口 resize 后是死值），没有就回退 80。
    结果就是「明明有 140 列的窗口，程序按 80 排版」。

    Windows 始终留着一个 CONOUT$ 设备，拿它问窗口宽度与重定向无关。
    """
    if not is_windows():
        return 0
    try:
        import ctypes
        from ctypes import wintypes
        k = ctypes.windll.kernel32
        k.CreateFileW.restype = wintypes.HANDLE
        k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                  wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD,
                                  wintypes.HANDLE]
        h = k.CreateFileW("CONOUT$", 0x80000000 | 0x40000000, 1 | 2,
                          None, 3, 0, None)
        if not h or h == ctypes.c_void_p(-1).value:
            return 0

        class COORD(ctypes.Structure):
            _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]

        class SMALL_RECT(ctypes.Structure):
            _fields_ = [("Left", ctypes.c_short), ("Top", ctypes.c_short),
                        ("Right", ctypes.c_short), ("Bottom", ctypes.c_short)]

        class CSBI(ctypes.Structure):
            _fields_ = [("dwSize", COORD), ("dwCursorPosition", COORD),
                        ("wAttributes", ctypes.c_ushort), ("srWindow", SMALL_RECT),
                        ("dwMaximumWindowSize", COORD)]

        info = CSBI()
        ok = k.GetConsoleScreenBufferInfo(h, ctypes.byref(info))
        k.CloseHandle(h)
        if not ok:
            return 0
        w = info.srWindow.Right - info.srWindow.Left + 1
        return int(w) if w > 0 else 0
    except Exception:
        return 0


def get_terminal_size(default=(80, 20)):
    """实时终端尺寸（对齐窗口 resize）。四层探测，逐层退让。

    [2026-10-02 加固] 原实现只问 stdout：一旦输出被重定向就整条链失守。
    现在按下面顺序试，每层都覆盖不同环境：

        0) XLLY_COLUMNS / XLLY_WIDTH 环境变量——显式覆盖，
           CI、截图对齐、强制宽度时用。这是唯一允许压过实况的入口。
        1) stdout / stderr / stdin 三个流依次问——哪个是 tty 用哪个，
           覆盖「只重定向了 stdout」这种最常见的情况。
        2) Windows：CONOUT$ 直问控制台窗口宽——覆盖 Windows 全流重定向、
           MinTTY / Git Bash 这类非真控制台的环境。
        3) shutil——读 COLUMNS（进程启动快照）或 fallback。
           放在最后是因为 COLUMNS 不会随 resize 更新，只能当兜底。

    各平台实测口径：
        Linux / macOS 原生终端：走 1)，resize 实时
        Termux：走 1)（有 pty），拿不到时退 3)
        Windows Terminal / conhost：走 1)，重定向时走 2)
        Git Bash / MSYS / Cygwin：1) 常失败，2) 兜住
        管道 / 重定向全部失效的极端情况：3) 给 fallback
    """
    for key in ("XLLY_COLUMNS", "XLLY_WIDTH"):
        v = os.environ.get(key)
        if v:
            try:
                n = int(str(v).strip())
                if n > 0:
                    return (n, default[1])
            except Exception as _e:
                _qnote(_e, "utils/os_compat.py:117")
    for stream in (sys.__stdout__, sys.__stderr__, sys.__stdin__):
        if stream is None:
            continue
        try:
            sz = os.get_terminal_size(stream.fileno())
            if sz.columns > 0:
                return (sz.columns, sz.lines)
        except Exception:
            continue
    # 三条流都不是 tty 时，COLUMNS 是外界唯一明确的宽度声明——
    # CI、容器、以及 block_audit 这类模拟窄屏的测试都靠它。
    # 位置很关键：放在 tty 之后（有真终端时以终端实况为准），
    # 但放在 CONOUT$ 之前（没终端时尊重显式声明，别自作聪明去问控制台）。
    # 实测教训：这段曾经排在 CONOUT$ 后面，直接把 block_audit 的窄屏
    # 模拟盖掉，审计从「全通过」变成 196 处溢出，看起来像渲染全坏了。
    _c = os.environ.get("COLUMNS")
    if _c:
        try:
            _n = int(str(_c).strip())
            if _n > 0:
                return (_n, default[1])
        except Exception as _e:
            _qnote(_e, "utils/os_compat.py:140")
    w = _windows_console_width()
    if w > 0:
        return (w, default[1])
    try:
        return shutil.get_terminal_size(default)
    except Exception:
        return default


def get_terminal_width(default: int = 80) -> int:
    """安全取终端宽度，取不到回退 default（实时，见 get_terminal_size）。"""
    cols, _ = get_terminal_size((default, 20))
    return int(cols) or default


# ── 端口解析（替代各处裸 int(env/argv)）──────────────────
def parse_port(value, default=None):
    """把"环境变量/命令行给的端口"解析成 int，返回 (port, error)。

    [2026-10-18 修·坏输入直接崩] 原来 server/app.py 与 webapp/app.py 都是
    `int(os.environ.get("XLLY_PORT"))`：环境变量写错（比如误写成 "https"、空串、
    带引号）时启动**直接抛 ValueError traceback**，人只看到一堆栈，不知道该改哪。
    现在统一返回可读错误，调用方打印后按非零退出。

    合法范围 1..65535；非法返回 (None, 说明)。
    """
    if value is None or (isinstance(value, str) and not value.strip()):
        return (default, "") if default is not None else (None, "端口为空")
    try:
        p = int(str(value).strip())
    except (TypeError, ValueError):
        # [2026-10-18] 先把原因算出来再返回：审计靠"返回值里带原因"判断
        # 不是"把失败伪装成空结果"，内联字符串格式化（BinOp）它认不出来。
        _why = "端口不是整数：%r" % (value,)
        return None, _why
    if not (1 <= p <= 65535):
        return None, "端口越界：%d（应为 1-65535）" % p
    return p, ""


# ── adb 发现（替代各处 shutil.which("adb")）──────────────
def find_adb() -> str:
    """找 adb：$ADB > PATH > 常见 SDK 位置 > **项目便携目录**。失败返回空串。

    [2026-10-18 修·产品侧与测试侧不一致] 便携版的 adb 在
    `<项目根>/runtime/platform-tools/adb(.exe)`，**故意不进 PATH**。但产品代码里
    多处只 `shutil.which("adb")` —— 明明有 adb 也报"本机没装 adb"（体检误报、
    跨设备工具不可用）。这里收口：谁要 adb 都调这个函数。
    """
    env = (os.environ.get("ADB") or "").strip()
    if env and os.path.isfile(env):
        return env
    w = shutil.which("adb")
    if w:
        return w
    cands = []
    local = os.environ.get("LOCALAPPDATA") or ""
    names = ("adb.exe", "adb")
    if local:
        cands += [os.path.join(local, "Android", "Sdk", "platform-tools", n)
                  for n in names]
    cands += [os.path.join(os.path.expanduser("~"), "Android", "Sdk",
                           "platform-tools", n) for n in names]
    # 项目便携目录：<repo>/../runtime/platform-tools/adb 或 <repo>/runtime/...
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    for base in (os.path.dirname(here), here):
        cands += [os.path.join(base, "runtime", "platform-tools", n)
                  for n in names]
    for c in cands:
        if os.path.isfile(c):
            return c
    return ""


def ensure_adb_on_path() -> str:
    """把 adb 所在目录前插进 PATH（幂等），返回 adb 路径或空串。

    为什么改 PATH：大量调用点写的是 `["adb", ...]`（按名字解析），逐个改成绝对路径
    既啰嗦又容易漏。前插一个目录即可让这些调用全部生效，且不污染系统安装。
    """
    adb = find_adb()
    if not adb:
        return ""
    d = os.path.dirname(adb)
    if d and d not in (os.environ.get("PATH") or "").split(os.pathsep):
        os.environ["PATH"] = d + os.pathsep + (os.environ.get("PATH") or "")
    return adb


# ── 临时目录（替代硬编码 /tmp）──────────────────────────
def get_temp_dir() -> str:
    """统一的临时目录。Windows -> %TEMP%，Android -> TMPDIR，其余 /tmp。"""
    d = os.environ.get("TMPDIR")
    if not d:
        try:
            d = tempfile.gettempdir()
        except Exception:
            d = ""
    if not d:
        d = os.path.expanduser("~")
    try:
        os.makedirs(d, exist_ok=True)
    except Exception as _e:
        _qnote(_e, "utils/os_compat.py:170")
    return d


def normalize_path(path: str) -> str:
    """把 /tmp 一类 Unix 惯用路径归一到本平台可写位置。

    Android/Termux 没有可写 /tmp；Windows 同理。其余保持原样。
    """
    p = os.path.expanduser(str(path or ""))
    if is_windows() or is_android():
        if p == "/tmp" or p.startswith("/tmp/"):
            p = get_temp_dir().rstrip("/") + p[4:]
    return p


# ── shell 调用 ───────────────────────────────────────────
def shell_popen(command: str):
    """返回 (argv, shell_flag)，供 subprocess 使用。

    [2026-10-02 W2] 委托平台适配层（单一事实源）：
    - win:  '"<COMSPEC>" /c command' —— 完整命令行**字符串**，False
      [0.28 fix] 原来给的是 [COMSPEC, "/c", command] 列表，而 Popen 对列表会走
      subprocess.list2cmdline() 重新加引号，把命令里的 " 转义成 \"，cmd.exe
      解析不了：`python -c "print(1)"` 直接 SyntaxError。详见
      platforms/win/adapter.shell_argv 的实测记录。
    - posix:["/bin/bash", "-c", command], False（统一 bash，消除 sh/dash 差异）
    适配层不可用（极早期启动）时回落旧实现，兼容层自己绝不炸。
    """
    try:
        from ..platforms import get_platform_adapter
        return get_platform_adapter().shell_argv(command), False
    except Exception as _e:
        _qnote(_e, "utils/os_compat.py:203")
    if is_windows():
        comspec = os.environ.get("COMSPEC") or "cmd.exe"
        # [0.28 fix] 与 win 适配器保持同一种形态：完整命令行字符串 + 整条命令
        # 再包一层引号。列表会被 list2cmdline 二次转义，且 cmd /c 会剥掉首尾
        # 引号，导致带引号的程序路径识别失败（详见 win/adapter.shell_argv）。
        return '"%s" /c "%s"' % (comspec, command), False
    return command, True


def popen_platform_kwargs() -> dict:
    """平台相关的 Popen 参数。

    [2026-10-02 W2] 委托 adapter.foreground_kwargs()（单一事实源）；
    适配层不可用时回落旧实现。
    """
    try:
        from ..platforms import get_platform_adapter
        return get_platform_adapter().foreground_kwargs()
    except Exception as _e:
        _qnote(_e, "utils/os_compat.py:223")
    if is_windows():
        flags = 0
        try:
            flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            flags |= getattr(subprocess, "CREATE_NO_WINDOW", 0)
        except Exception:
            flags = 0
        return {"creationflags": flags} if flags else {}
    return {"start_new_session": True}


def decode_bytes(b) -> str:
    """字节流解码：先严格试 UTF-8，失败再试 GBK（Windows 系统命令多为 GBK）。

    [2026-10-02 修 · 静默丢字 bug] 原实现两个分支都带 errors="ignore"，
    看着像「两个编码都兜住了」，实际上 GBK 那一支**永远走不到**：
    UTF-8 解码 GBK 字节不会抛异常，只会丢字符或出乱码——于是
    「先试 A 再试 B」的退让逻辑名存实亡，中文就这么静默消失了。
    现在第一遍用严格模式，让异常来告诉我们「这张表不对」。

    注意：调用方若在 Windows 上跑系统命令（ipconfig/netsh 等），
    拿到的是 GBK 字节，这里会走第二支正确解码。
    """
    if isinstance(b, str):
        return b
    b = b or b""
    for enc in ("utf-8", "gbk"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode("utf-8", "replace")


# ── Windows 垫片（从 cli/_win_compat.py 收口而来）────────
def enable_windows_vt() -> bool:
    """打开 cmd.exe 的 VT 转义支持（颜色必需）。"""
    if not is_windows():
        return False
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-11)
        m = ctypes.c_ulong()
        if not k.GetConsoleMode(h, ctypes.byref(m)):
            return False
        return bool(k.SetConsoleMode(h, m.value | 0x0004))
    except Exception:
        return False


def patch_posix_modules() -> list:
    """在 Windows 上补 termios/tty/fcntl 的空模块，防顶层 import 炸链。"""
    patched = []
    for name in ("termios", "tty", "fcntl"):
        if name in sys.modules:
            continue
        try:
            __import__(name)
            continue
        except Exception as _e:
            _qnote(_e, "utils/os_compat.py:285")
        mod = type(sys)(name)
        mod.error = OSError
        sys.modules[name] = mod
        patched.append(name)
    return patched


def init() -> dict:
    """启动时调用一次：逐项执行垫片，任一失败不影响其余。"""
    info = {"vt": False, "patched": []}
    try:
        info["vt"] = enable_windows_vt()
    except Exception as _e:
        _qnote(_e, "utils/os_compat.py:299")
    try:
        info["patched"] = patch_posix_modules()
    except Exception as _e:
        _qnote(_e, "utils/os_compat.py:303")
    return info

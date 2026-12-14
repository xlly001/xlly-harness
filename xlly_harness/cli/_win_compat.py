"""Windows 兼容垫片。只在需要时生效，POSIX 上是一组空操作。

[2026-10-01 新增] 目的：让 `python -m xlly_harness.cli.repl` 能在原生
cmd.exe 里跑起来。不改业务逻辑、不引第三方依赖。

诊断结论（见提交说明）：repl 的 12 个直接依赖顶层都没有 POSIX 导入，
os.uname / SIGWINCH 两处已有守卫，select 已有 nt 分支。所以严格来说
只有 (a) 激活 VT 是必需的；(b)(c)(d) 是兜底，留着是为了以后换 wui
或新增模块时不用回头补。
"""
import os
import sys
from ..quiet import note as _qnote


def _enable_vt():
    """(a) 打开 cmd.exe 的 VT 转义支持。

    必需项。cmd.exe 默认不解析 ANSI 转义，不开这个的话屏幕上会是
    裸露的 `←[36m` 而不是颜色。
    """
    if os.name != "nt":
        return False
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-11)          # STD_OUTPUT_HANDLE
        m = ctypes.c_ulong()
        if not k.GetConsoleMode(h, ctypes.byref(m)):
            return False
        return bool(k.SetConsoleMode(h, m.value | 0x0004))  # ENABLE_VT
    except Exception:
        return False


def _patch_uname():
    """(b) 补 os.uname（POSIX only）。

    cli/banner.py:150 已经写了 `hasattr(os, "uname")` 守卫，所以这层
    目前是冗余的。留着防止以后有代码直接调 os.uname()。
    """
    if hasattr(os, "uname"):
        return False
    try:
        from collections import namedtuple

        # POSIX 的 os.uname() 返回 unpacks 成 5 项的对象；platform.uname()
        # 正是执行 `system, node, release, version, machine = os.uname()`。
        # 所以这里必须返回同样可解包的具名元组，不能是普通对象。
        _UnameResult = namedtuple(
            "uname_result", "system node release version machine"
        )

        def _uname():
            # 关键：绝不能调用 platform.machine()/platform.uname()。
            # Python 3.13+ 的 platform.machine() 内部就是调 os.uname()，
            # 而 os.uname 已指向本函数 —— 再回头调 platform 就会无限递归
            # （RecursionError: maximum recursion depth exceeded）。
            # 所以只从环境变量 / sys 取值，绕开 platform 的 uname 链路。
            arch = (os.environ.get("PROCESSOR_ARCHITECTURE") or "").lower()
            machine = {
                "amd64": "x86_64",
                "x86": "i386",
                "arm64": "aarch64",
                "arm": "armv7l",
            }.get(arch, arch or "AMD64")
            try:
                _v = sys.getwindowsversion()
                release = "{}.{}.{}".format(_v.major, _v.minor, _v.build)
            except Exception:
                release = sys.platform
            node = (
                os.environ.get("COMPUTERNAME")
                or os.environ.get("HOSTNAME")
                or ""
            )
            return _UnameResult("Windows", node, release, release, machine)

        os.uname = _uname
        return True
    except Exception:
        return False


def _patch_sigwinch():
    """(c) 补 signal.SIGWINCH（Windows 无）。

    repl.py:522 已有 try/except 包裹，所以这层也是冗余的。
    占位成 SIGINT 只是让 `signal.SIGWINCH` 这个名字可解析；
    代码里对它的处理本来就该是可忽略的。
    """
    try:
        import signal
    except Exception:
        return False
    if hasattr(signal, "SIGWINCH"):
        return False
    try:
        signal.SIGWINCH = getattr(signal, "SIGINT", 2)
        return True
    except Exception:
        return False


def _patch_posix_modules():
    """(d) 补 termios / tty / fcntl 的空模块。

    仅当原代码顶层 import 且无法延迟导入时才需要。实测 repl 路径上
    12 个依赖顶层都干净，所以这里插进去的只是空模块，防止将来某个
    模块顶层裸 import 时整条链炸掉。
    """
    patched = []
    for name in ("termios", "tty", "fcntl"):
        if name in sys.modules:
            continue
        try:
            __import__(name)
            continue          # 真的存在（非 Windows），不覆盖
        except Exception as _e:
            _qnote(_e, "cli/_win_compat.py:118")
        mod = type(sys)(name)
        mod.error = OSError          # 常见用法：except termios.error
        sys.modules[name] = mod
        patched.append(name)
    return patched


# 逐项执行；任何一项失败都不影响其余项，也不抛出——它就垫片，
# 垫不上顶多回到原来的报错，不该让启动本身失败。
VT_OK = _enable_vt()
_patch_uname()
_patch_sigwinch()
_PATCHED_MODULES = _patch_posix_modules()

# 需要时才提示，避免污染正常输出
if os.name == "nt" and not VT_OK and os.environ.get("XLLY_DEBUG"):
    sys.stderr.write("[win_compat] VT 激活失败，颜色会显示成转义码\n")

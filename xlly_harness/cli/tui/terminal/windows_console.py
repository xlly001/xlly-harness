"""Windows 控制台低层：VT 输入模式 / 原始字节读取。

只允许本模块出现 Windows 控制台 API；Terminal/适配器通过这里的函数访问。
"""
from __future__ import annotations


def stdin_handle():
    import ctypes
    return ctypes.windll.kernel32.GetStdHandle(-10)


def set_vt_input():
    """打开 ENABLE_VIRTUAL_TERMINAL_INPUT（读 VT 字节流）。返回 (ok, old_mode)。"""
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = stdin_handle()
        mode = ctypes.c_ulong()
        if not k.GetConsoleMode(h, ctypes.byref(mode)):
            return False, 0
        old = mode.value
        new = (old | 0x0200) & ~0x0001 & ~0x0002 & ~0x0004
        if not k.SetConsoleMode(h, new):
            return False, old
        return True, old
    except Exception:  # noqa: BLE001
        return False, 0


def restore_input(old):
    if not old:
        return
    try:
        import ctypes
        ctypes.windll.kernel32.SetConsoleMode(stdin_handle(), old)
    except Exception:  # noqa: BLE001
        pass


def read_bytes(timeout_ms):
    """等最多 timeout_ms 毫秒，读原始字节（VT 输入模式）。无数据返回 b""。"""
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = stdin_handle()
        if k.WaitForSingleObject(h, int(timeout_ms)) != 0:
            return b""
        buf = ctypes.create_string_buffer(512)
        n = ctypes.c_ulong(0)
        if not k.ReadFile(h, buf, 512, ctypes.byref(n), None):
            return b""
        return buf.raw[:n.value]
    except Exception:  # noqa: BLE001
        return b""


def console_cp():
    """当前控制台输入代码页（失败返回 0）。"""
    try:
        import ctypes
        return int(ctypes.windll.kernel32.GetConsoleCP())
    except Exception:  # noqa: BLE001
        return 0

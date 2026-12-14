"""input_win.py：Windows 原生终端的逐键输入（非阻塞轮询）。

wui 的 Composer 直接在真终端里打字：
  可打印字符 -> 追加；Backspace -> 删除；Enter -> 提交；
  Up/Down -> 历史翻页；Ctrl+C -> 中断/退出（不再触发 KeyboardInterrupt）。

原理：msvcrt.getwch 逐键读 + SetConsoleMode 关掉行缓冲/回显/ProcessedInput
（关掉后 Ctrl+C 会作为 "\\x03" 返回而不是抛异常——和 screen.py 的探测同一手法）。
非 Windows 返回空实现（本步只做 Windows 原生；浏览器字节流模式在第 4 步接 ws.go）。
"""
from __future__ import annotations
from ...quiet import note as _qnote

if __import__("os").name != "nt":  # pragma: no cover
    def poll_key():
        return None

    def open_raw():
        return None

    def close_raw(_restore):
        return None
else:
    import msvcrt

    def _set_mode():
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetStdHandle.restype = wintypes.HANDLE
        k32.GetStdHandle.argtypes = [wintypes.DWORD]
        k32.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        k32.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        h = k32.GetStdHandle(-10)
        mode = wintypes.DWORD()
        if not k32.GetConsoleMode(h, ctypes.byref(mode)):
            return None, None
        saved = mode.value
        ENABLE_QUICK_EDIT = 0x0040
        new = saved & ~0x0002 & ~0x0004 & ~0x0001  # 关 LINE_INPUT / ECHO / PROCESSED
        new &= ~ENABLE_QUICK_EDIT                   # 关快速编辑（点击会冻结读循环）
        new |= 0x0200                               # 开 VIRTUAL_TERMINAL_INPUT
        if not k32.SetConsoleMode(h, new):
            return None, None
        return h, saved

    def open_raw():
        """进入逐键模式。返回还原句柄（交给 close_raw）。"""
        h, saved = _set_mode()
        return (h, saved)

    def close_raw(state):
        if not state:
            return
        h, saved = state
        try:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.SetConsoleMode(h, wintypes.DWORD(saved))
        except Exception as _e:
            _qnote(_e, "cli/wui/input_win.py:60")

    # 扩展键码的第二字节（getwch 在按下方向键等时会先吐 \\x00 或 \\xe0）
    _EXT_PREFIX = ("\x00", "\xe0")
    _EXT_MAP = {
        "H": "up", "P": "down", "K": "left", "M": "right",
        "G": "home", "O": "end", "S": "delete",
    }

    def poll_key():
        """非阻塞读一键。返回 (kind, value)：
        ("char", "a") / ("enter", None) / ("backspace", None) / ("up", None)...
        无键返回 None。Ctrl+C -> ("ctrl_c", None)，Ctrl+D -> ("ctrl_d", None)。
        """
        if not msvcrt.kbhit():
            return None
        ch = msvcrt.getwch()
        if ch in _EXT_PREFIX:
            if not msvcrt.kbhit():
                return None
            code = msvcrt.getwch()
            kind = _EXT_MAP.get(code)
            return (kind, None) if kind else None
        if ch == "\r":
            return ("enter", None)
        if ch == "\n":
            return ("enter", None)
        if ch in ("\b", "\x7f"):
            return ("backspace", None)
        if ch == "\x03":
            return ("ctrl_c", None)
        if ch == "\x04":
            return ("ctrl_d", None)
        if ch == "\t":
            return ("tab", None)
        if ch < " ":
            return None
        return ("char", ch)
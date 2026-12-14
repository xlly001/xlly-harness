"""Windows VT/ConPTY 适配器（Phase 1a：包住现有 Terminal，行为不变）。

真正的输入线程/控制台句柄仍在 ``tui_loop.Terminal``；本适配器只把旧的
``enter/leave/read_key/set_mouse`` 统一成 ``TerminalAdapter`` 契约，并在这里
集中处理“子进程结束后恢复控制台”等 Windows 细节。
"""
from __future__ import annotations

from .base import TerminalCapabilities
from .legacy import LegacyTerminalAdapter


class WindowsVtAdapter(LegacyTerminalAdapter):
    name = "windows-vt"

    def __init__(self, term, capabilities: TerminalCapabilities | None = None):
        super().__init__(term, capabilities)
        self.is_interactive = True

    def set_mouse(self, mode: str = "off") -> None:
        on = bool(self.capabilities.mouse) and str(mode) != "off"
        try:
            self.term.set_mouse(on)
        except Exception:  # noqa: BLE001
            pass

    def restore_after_child(self) -> None:
        """shell/编辑器返回后恢复 VT 输入与鼠标（Windows 控制台模式会被子进程改掉）。"""
        try:
            from ... import tui_loop as _L
            ok, old = _L._win_set_vt_input()
            if ok and hasattr(self.term, "_vt_in"):
                self.term._vt_in = True
                self.term._mouse_on = bool(self.capabilities.mouse)
                self.term._buf = b""
                self.term._esc_t = 0.0
                self.term._drop_seq = False
                self.term._torn = False
        except Exception:  # noqa: BLE001
            pass

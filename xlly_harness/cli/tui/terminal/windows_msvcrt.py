"""无 VT 老控制台的兼容适配器（Phase 1a）。

只保证基本按键；无鼠标、无 bracketed paste。能力由 capabilities 显式降级。
"""
from __future__ import annotations

from .base import TerminalCapabilities
from .legacy import LegacyTerminalAdapter


class WindowsMsvcrtAdapter(LegacyTerminalAdapter):
    name = "windows-msvcrt"

    def __init__(self, term, capabilities: TerminalCapabilities | None = None):
        super().__init__(term, capabilities)
        self.is_interactive = True

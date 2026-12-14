"""POSIX（Linux/macOS）termios 适配器（Phase 1a）。"""
from __future__ import annotations

from .base import TerminalCapabilities
from .legacy import LegacyTerminalAdapter


class PosixAdapter(LegacyTerminalAdapter):
    name = "posix"

    def __init__(self, term, capabilities: TerminalCapabilities | None = None):
        super().__init__(term, capabilities)
        self.is_interactive = True

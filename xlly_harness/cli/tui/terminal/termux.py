"""Termux（Android）适配器：POSIX 输入 + Termux 能力 profile。"""
from __future__ import annotations

from .base import TerminalCapabilities
from .posix import PosixAdapter


class TermuxAdapter(PosixAdapter):
    name = "termux"

    def __init__(self, term, capabilities: TerminalCapabilities | None = None):
        super().__init__(term, capabilities)
        self.is_interactive = True

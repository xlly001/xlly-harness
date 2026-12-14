"""终端后端选择/工厂。

Phase 0 只实现 ``legacy`` 与 ``dumb``；windows-vt/posix 等实现落地后在此注册，
调用方（tui_app.main / App）不需要改。
"""
from __future__ import annotations

from typing import Mapping

from .base import TerminalCapabilities, TerminalServices
from .capabilities import detect_capabilities, resolve_backend
from .dumb import DumbTerminalAdapter
from .session import TerminalSession


def _legacy_session(term, caps, services):
    from .legacy import LegacyTerminalAdapter
    adapter = LegacyTerminalAdapter(term, capabilities=caps)
    adapter.is_interactive = bool(term is not None)
    return TerminalSession(adapter=adapter, capabilities=caps,
                           services=services)


def _adapter_for(backend: str, term, caps):
    if backend == "windows-vt":
        from .windows_vt import WindowsVtAdapter
        return WindowsVtAdapter(term, caps)
    if backend == "windows-msvcrt":
        from .windows_msvcrt import WindowsMsvcrtAdapter
        return WindowsMsvcrtAdapter(term, caps)
    if backend == "termux":
        from .termux import TermuxAdapter
        return TermuxAdapter(term, caps)
    if backend == "posix":
        from .posix import PosixAdapter
        return PosixAdapter(term, caps)
    from .legacy import LegacyTerminalAdapter
    adapter = LegacyTerminalAdapter(term, caps)
    adapter.is_interactive = bool(term is not None)
    return adapter


def build_terminal_session(*, term=None, config: Mapping | None = None,
                           env: Mapping[str, str] | None = None,
                           platform_key: str | None = None,
                           is_tty: bool = True,
                           services: TerminalServices | None = None,
                           ) -> TerminalSession:
    """构建终端会话。

    当前包只提供 legacy/dumb；显式指定未实现后端时回退 legacy，并在
    capabilities.notes 里留下记录（不静默假装支持）。
    """
    caps = detect_capabilities(env=env, platform_key=platform_key,
                               is_tty=is_tty, config=config)
    backend = resolve_backend(env=env, profile=caps.profile,
                              platform_key=platform_key, config=config)
    if backend == "dumb":
        return TerminalSession(adapter=DumbTerminalAdapter(),
                               capabilities=caps,
                               services=services or TerminalServices())
    if backend == "auto":
        backend = "legacy"
    if term is None:
        from ... import tui_loop as _L  # 延迟 import，避免循环
        term = _L.Terminal()
    return TerminalSession(adapter=_adapter_for(backend, term, caps),
                           capabilities=caps,
                           services=services or TerminalServices())

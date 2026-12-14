"""终端适配层：把 TUI 核心与具体终端/系统解耦。

对外只暴露：
  * ``TerminalCapabilities`` / ``InputEvent`` 等数据契约；
  * ``TerminalAdapter`` / ``ClipboardProvider`` 等 Protocol；
  * ``build_terminal_session()`` 工厂（当前默认走 legacy 兼容适配器）。
"""
from .base import (
    ClipboardProvider, FocusEvent, InputEvent, KeyEvent, MouseEvent,
    NotifierProvider, OpenerProvider, PasteEvent, PickerProvider,
    ResizeEvent, TerminalAdapter, TerminalCapabilities, TerminalServices,
)
from .capabilities import (
    detect_capabilities, detect_profile, resolve_backend, terminal_summary,
)
from .input import line_reader
from .prompt_input import LineReaderBackend, PromptToolkitReader, StdlibLineReader
from .registry import build_terminal_session
from .session import TerminalSession

__all__ = [
    "ClipboardProvider", "FocusEvent", "InputEvent", "KeyEvent",
    "LineReaderBackend", "MouseEvent", "NotifierProvider", "OpenerProvider",
    "PasteEvent", "PickerProvider", "PromptToolkitReader", "ResizeEvent",
    "StdlibLineReader", "TerminalAdapter", "TerminalCapabilities",
    "TerminalServices", "TerminalSession", "build_terminal_session",
    "detect_capabilities", "detect_profile", "line_reader", "resolve_backend",
    "terminal_summary",
]

"""终端适配层的数据契约与 Protocol。

设计约束：
  * 核心 TUI 只依赖这些抽象，不 import 具体平台模块；
  * 能力（Capabilities）显式声明，不支持的能力必须降级而不是假装支持；
  * 旧 ``Terminal.read_key()`` 由兼容适配器转换成 ``InputEvent``，迁移期不用
    一次性改完 App。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Protocol, runtime_checkable


@dataclass(frozen=True)
class KeyEvent:
    key: str                      # enter/esc/tab/up/ctrl+c/char ...
    char: str = ""                # key == "char" 时的字符
    mods: frozenset[str] = field(default_factory=frozenset)
    raw: bytes = b""


@dataclass(frozen=True)
class MouseEvent:
    action: str                   # click / drag / release / move / wheel_up / wheel_down
    x: int                        # 1-based 终端列
    y: int                        # 1-based 终端行
    button: int = 0
    mods: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class PasteEvent:
    text: str


@dataclass(frozen=True)
class ResizeEvent:
    cols: int
    rows: int


@dataclass(frozen=True)
class FocusEvent:
    gained: bool


InputEvent = KeyEvent | MouseEvent | PasteEvent | ResizeEvent | FocusEvent


@dataclass(frozen=True)
class TerminalCapabilities:
    """终端能力声明。所有布尔项默认 False，宁可降级也不误报。"""

    ansi: bool = False
    truecolor: bool = False
    unicode: bool = True
    mouse: bool = False
    mouse_hover: bool = False
    bracketed_paste: bool = False
    focus_events: bool = False
    resize: bool = False
    osc52: bool = False
    notifications: bool = False
    alt_screen: bool = False
    sync_output: bool = False
    hyperlinks: bool = False
    image_protocol: str = ""
    keyboard_enhanced: bool = False
    profile: str = "unknown"
    backend: str = "auto"
    notes: tuple[str, ...] = ()

    def supports(self, feature: str) -> bool:
        return bool(getattr(self, str(feature), False))


@runtime_checkable
class TerminalAdapter(Protocol):
    """终端 I/O 适配器。平台差异只允许出现在实现类里。"""

    name: str
    capabilities: TerminalCapabilities
    is_interactive: bool

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def size(self) -> tuple[int, int]: ...
    def write(self, text: str) -> None: ...
    def flush(self) -> None: ...
    def draw(self, frame, cursor=None) -> None: ...
    def read_event(self, timeout: float = 0.06) -> Optional[InputEvent]: ...
    def set_mouse(self, mode: str = "off") -> None: ...
    def set_cursor_style(self, style: str = "block",
                         blink: bool = True) -> None: ...
    def clear(self) -> None: ...
    def suspend(self) -> None: ...
    def resume(self) -> None: ...


@runtime_checkable
class ClipboardProvider(Protocol):
    def copy(self, text: str) -> bool: ...
    def paste(self) -> str: ...


@runtime_checkable
class PickerProvider(Protocol):
    def pick_folder(self, title: str = "选择目录") -> Optional[str]: ...

    def pick_file(self, title: str = "选择文件",
                  kinds: tuple[str, ...] = ()) -> Optional[str]: ...


@runtime_checkable
class NotifierProvider(Protocol):
    def notify(self, title: str, body: str = "") -> bool: ...


@runtime_checkable
class OpenerProvider(Protocol):
    def open(self, target: str) -> bool: ...


@dataclass
class TerminalServices:
    clipboard: Optional[ClipboardProvider] = None
    picker: Optional[PickerProvider] = None
    notifier: Optional[NotifierProvider] = None
    opener: Optional[OpenerProvider] = None

"""测试用 FakeTerminalAdapter：同一套契约测试跑所有适配器。"""
from __future__ import annotations

from collections import deque

from .base import InputEvent, TerminalCapabilities


class FakeTerminalAdapter:
    name = "fake"
    is_interactive = True

    def __init__(self, size=(100, 30), caps: TerminalCapabilities | None = None):
        self.capabilities = caps or TerminalCapabilities(
            ansi=True, truecolor=True, mouse=True, mouse_hover=True,
            bracketed_paste=True, resize=True, alt_screen=True,
            profile="fake", backend="fake")
        self._size = tuple(size)
        self._events = deque()
        self.out = []
        self.started = 0
        self.stopped = 0
        self.mouse = "off"
        self.cursor = ("block", True)

    def queue(self, ev: InputEvent) -> None:
        self._events.append(ev)

    def start(self) -> None:
        self.started += 1

    def stop(self) -> None:
        self.stopped += 1

    def size(self):
        return self._size

    def write(self, text: str) -> None:
        self.out.append(text)

    def flush(self) -> None:
        pass

    def read_event(self, timeout: float = 0.06):
        return self._events.popleft() if self._events else None

    def draw(self, frame, cursor=None) -> None:
        self.frames = getattr(self, "frames", [])
        self.frames.append((list(frame or []), cursor))

    def set_mouse(self, mode: str = "off") -> None:
        self.mouse = mode

    def set_cursor_style(self, style: str = "block", blink: bool = True) -> None:
        self.cursor = (style, blink)

    def clear(self) -> None:
        self.out.append("<clear>")

    def suspend(self) -> None:
        self.stop()

    def resume(self) -> None:
        self.start()

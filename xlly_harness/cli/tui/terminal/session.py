"""TerminalSession：adapter + capabilities + services 的组合。"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .base import (InputEvent, TerminalAdapter, TerminalCapabilities,
                   TerminalServices)


@dataclass
class TerminalSession:
    adapter: TerminalAdapter
    capabilities: TerminalCapabilities
    services: TerminalServices = field(default_factory=TerminalServices)

    @property
    def is_interactive(self) -> bool:
        return bool(getattr(self.adapter, "is_interactive", True))

    @property
    def name(self) -> str:
        return str(getattr(self.adapter, "name", "unknown"))

    def start(self) -> None:
        self.adapter.start()

    def stop(self) -> None:
        self.adapter.stop()

    def size(self) -> tuple[int, int]:
        return self.adapter.size()

    def write(self, text: str) -> None:
        self.adapter.write(text)

    def flush(self) -> None:
        self.adapter.flush()

    def draw(self, frame, cursor=None) -> None:
        fn = getattr(self.adapter, "draw", None)
        if fn is not None:
            fn(frame, cursor=cursor)
        else:
            for i, line in enumerate(frame or []):
                self.adapter.write("\x1b[%d;1H\x1b[2K%s" % (i + 1, line))
            self.adapter.flush()

    def read_event(self, timeout: float = 0.06) -> Optional[InputEvent]:
        return self.adapter.read_event(timeout)

    def set_mouse(self, mode: str = "off") -> None:
        self.adapter.set_mouse(mode if self.capabilities.mouse else "off")

    def set_cursor_style(self, style: str = "block",
                         blink: bool = True) -> None:
        self.adapter.set_cursor_style(style, blink)

    def invalidate(self) -> None:
        fn = getattr(self.adapter, "invalidate", None)
        if fn is not None:
            fn()

    def clear(self) -> None:
        self.adapter.clear()

    def suspend(self) -> None:
        self.adapter.suspend()

    def resume(self) -> None:
        self.adapter.resume()

    # services 的安全封装：没注入时明确失败/空结果，不抛
    def copy(self, text: str) -> bool:
        return bool(self.services.clipboard.copy(text)
                    if self.services.clipboard is not None else False)

    # ── 行编辑后端（[2026-10-25] P1 接线点）──────────────────────────
    @property
    def line_reader(self):
        """按 `available("prompt_toolkit")` 选择的行编辑后端（惰性构建）。

        对外接口不变：`read_event()` 的逐键旧路径完全保留，本属性只是给
        「按行读入」的入口（REPL / 对话框 / 后续新入口）一个统一取后端的
        地方；缺库时自动是标准库实现。
        """
        rd = getattr(self, "_line_reader", None)
        if rd is None:
            from .input import line_reader as _make
            rd = _make()
            self._line_reader = rd
        return rd

    def paste(self) -> str:
        return str(self.services.clipboard.paste()
                   if self.services.clipboard is not None else "")

    def notify(self, title: str, body: str = "") -> bool:
        return bool(self.services.notifier.notify(title, body)
                    if self.services.notifier is not None else False)

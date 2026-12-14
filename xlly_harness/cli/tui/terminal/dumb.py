"""无 ANSI / 非交互终端的安全降级适配器。

不是完整 TUI，只保证：start/stop 幂等、size 可读、write 不写控制字符、
read_event 返回 None；调用方应提示用户使用支持 ANSI 的终端。
"""
from __future__ import annotations

import os

from .base import InputEvent, TerminalCapabilities
from .capabilities import detect_capabilities


class DumbTerminalAdapter:
    name = "dumb"
    is_interactive = False

    def __init__(self, out=None):
        self.out = out
        self.capabilities = detect_capabilities(
            env={"TERM": "dumb", "XLLY_TUI_BACKEND": "dumb"},
            is_tty=False)

    def start(self) -> None:
        return None

    def stop(self) -> None:
        return None

    def size(self) -> tuple[int, int]:
        try:
            c = int(os.environ.get("COLUMNS") or 0)
            r = int(os.environ.get("LINES") or 0)
        except (TypeError, ValueError):
            c = r = 0
        return (c or 80, r or 24)

    def write(self, text: str) -> None:
        if self.out is None:
            return
        try:
            self.out.write(text)
        except Exception:  # noqa: BLE001
            pass

    def flush(self) -> None:
        try:
            if self.out is not None:
                self.out.flush()
        except Exception:  # noqa: BLE001
            pass

    def read_event(self, timeout: float = 0.06) -> InputEvent | None:
        return None

    def draw(self, frame, cursor=None) -> None:
        # 非 ANSI 环境不逐行覆盖；只保留最后一行文本，便于日志/CI。
        try:
            if frame:
                self.write(str(frame[-1]) + "\n")
        except Exception:  # noqa: BLE001
            pass

    def set_mouse(self, mode: str = "off") -> None:
        return None

    def set_cursor_style(self, style: str = "block",
                         blink: bool = True) -> None:
        return None

    def clear(self) -> None:
        return None

    def suspend(self) -> None:
        return None

    def resume(self) -> None:
        return None

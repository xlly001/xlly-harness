"""桌面通知服务：OSC 9（Terminal 支持时）；不支持由调用方降级为 bell。"""
from __future__ import annotations

from .. import ansi


class TuiTerminalNotifier:
    def __init__(self, out_provider):
        self._out_provider = out_provider

    def notify(self, title: str, body: str = "") -> bool:
        try:
            out = self._out_provider()
            if out is None:
                return False
            out.write(ansi.notify(str(title), str(body)))
            out.flush()
            return True
        except Exception:  # noqa: BLE001
            return False

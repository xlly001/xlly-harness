"""终端转义序列的统一出口（只写序列，不做能力判断）。

能力判断在 ``capabilities``；调用方按 capability 决定是否调用这些 helper。
"""
from __future__ import annotations

import base64

ALT_SCREEN_ON = "\x1b[?1049h"
ALT_SCREEN_OFF = "\x1b[?1049l"
CURSOR_HIDE = "\x1b[?25l"
CURSOR_SHOW = "\x1b[?25h"
CLEAR_SCREEN = "\x1b[2J\x1b[H"
SYNC_BEGIN = "\x1b[?2026h"
SYNC_END = "\x1b[?2026l"

_MOUSE_MODES = {
    "off": "\x1b[?1000l\x1b[?1002l\x1b[?1003l\x1b[?1006l",
    "click": "\x1b[?1000h\x1b[?1002h\x1b[?1003l\x1b[?1006h",
    "hover": "\x1b[?1000h\x1b[?1002h\x1b[?1003h\x1b[?1006h",
}


def mouse(mode: str = "off") -> str:
    return _MOUSE_MODES.get(str(mode).lower(), _MOUSE_MODES["off"])


def bracketed_paste(on: bool) -> str:
    return "\x1b[?2004h" if on else "\x1b[?2004l"


def focus_events(on: bool) -> str:
    return "\x1b[?1004h" if on else "\x1b[?1004l"


def cursor_style(style: str = "block", blink: bool = True) -> str:
    base = {"block": 1, "underline": 3, "bar": 5}.get(str(style), 1)
    return "\x1b[%d q" % (base if blink else base + 1)


def osc52(text: str) -> str:
    payload = base64.b64encode(str(text).encode("utf-8", "replace")).decode("ascii")
    return "\x1b]52;c;%s\x07" % payload


def notify(title: str, body: str = "") -> str:
    text = "%s：%s" % (title, body) if body else title
    return "\x1b]9;%s\x07" % text[:120]

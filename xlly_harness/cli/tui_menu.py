"""方向键导航的多级 TUI 设置面板。

按键:
  Up/Down 或 j/k   移动光标
  Enter            进入子菜单 / 翻转开关 / 编辑数值
  Left/Right       数值步进增减
  Esc / Backspace  返回上一级
  q / Ctrl-C       退出面板
"""
from __future__ import annotations

import os
import select

# [2026-10-02 win] termios/tty 是 POSIX 专属。Windows 上顶层裸 import
# 会让整个模块在 import 期就炸（哪怕功能根本用不到）。这里降级为 None，
# 由 _have_terminal() 判断后再决定是否走 TUI 键盘交互。
try:
    import termios
    import tty
except Exception:                      # Windows
    termios = None
    tty = None


def _have_terminal() -> bool:
    """当前平台是否具备 POSIX 终端能力。"""
    return termios is not None and tty is not None

from ..ui import C
import sys
from ..quiet import note as _qnote

_KEY_MAP = {
    b"\x1b[A": "UP", b"\x1b[B": "DOWN", b"\x1b[C": "RIGHT", b"\x1b[D": "LEFT",
    b"\x1bOA": "UP", b"\x1bOB": "DOWN", b"\x1bOC": "RIGHT", b"\x1bOD": "LEFT",
    b"\r": "ENTER", b"\n": "ENTER", b"\x7f": "BACK", b"\x08": "BACKSPACE",
    b"\t": "TAB", b"\x03": "CTRL_C", b" ": "SPACE",
}


def read_key(fd):
    try:
        ch = os.read(fd, 1)
    except OSError:
        return "EOF"
    if not ch:
        return "EOF"
    if ch == b"\x1b":
        seq = ch
        try:
            for _ in range(3):
                r, _, _ = select.select([fd], [], [], 0.03)
                if not r:
                    break
                seq += os.read(fd, 1)
                if seq in _KEY_MAP:
                    break
        except Exception:
            _qnote(sys.exc_info()[1], "cli/tui_menu:44")
            pass
        return "ESC" if seq == b"\x1b" else _KEY_MAP.get(seq, "ESC")
    if ch in _KEY_MAP:
        return _KEY_MAP[ch]
    if ch == b"j":
        return "DOWN"
    if ch == b"k":
        return "UP"
    if ch == b"h":
        return "LEFT"
    if ch == b"l":
        return "RIGHT"
    return ch.decode("utf-8", "ignore")


def _vis_len(s):
    """显示宽度。"[2026-10-02] 宽度计算收敛：委托 cli.widths 单一事实源。"委托 cli.widths，单一事实源。"""
    from . import widths as _widths
    return _widths.dw(s)

def _pad(s, w):
    return s + " " * max(0, w - _vis_len(s))

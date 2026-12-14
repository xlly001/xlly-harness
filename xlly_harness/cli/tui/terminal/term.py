# -*- coding: utf-8 -*-
"""`Terminal`：真实终端对象（备用屏幕 + 差分帧 + 读键入口）。

[2026-10-25 · TUI 拆模块] 从 `tui_loop.py` 迁出（先搬后改：行为零变更）。
`tui_loop.py` 只许变小的行数棘轮已到 5594，本类 78 行整段搬走后水位可继续下调。

依赖约定：真正的实现都在 `cli/tui/terminal/` 下的 `host`（绘制/尺寸）与
`readers`（读键状态机）；本模块只保留对象身份与**延迟导入**，避免
`tui_loop` → `terminal.*` → `tui_loop` 的环。
"""
from __future__ import annotations

import os
import sys

WIN = os.name == "nt"


class Terminal:
    """真实终端：备用屏幕 + 差分帧。所有写操作走 self.out。"""

    def __init__(self, out=None):
        self.out = out or sys.stdout
        self._prev = []
        self._saved = None
        self._buf = b""
        self._vt_in = False
        self._win_mode_old = 0
        self._mouse_on = False
        #: 能力层是否允许鼠标（enter 前由适配器写入；False 时连点击也不开）
        self._mouse_allowed = True
        #: 当前是否只开了点击上报（Windows 无 VT 输入时的降级态）
        self._mouse_clicks_only = False
        self._esc_t = 0.0
        #: 上一段序列被拆包丢掉 ESC 后，是否还要吞掉后续残段（见 _strip_torn_seq）
        self._drop_seq = False
        #: 正在吞的残段是不是「[<」这种 CSI 前缀（后续可能以纯 body
        #: 「29M」/「113;29M」到达；见 _strip_torn_seq）
        self._torn = False
        #: 已经把 ESC 当键返回、但同一时刻读到的后续字节还没消费（见
        #: _read_key_win 的 ESC/鼠标序列拆包判定）
        self._pending = b""
        self._in_enc = "utf-8"
        self._win_cp_old = 0
        # 终端是否支持/启用 bracketed paste；App 会按 TerminalCapabilities 设置
        self._bracketed_paste = True
        self._paste_on = False

    # ── 生命周期 ──
    def enter(self):
        from .host import enter as _host_enter
        return _host_enter(self)

    def leave(self):
        from .host import leave as _host_leave
        return _host_leave(self)

    def set_mouse(self, on):
        from .host import set_mouse as _host_set_mouse
        return _host_set_mouse(self, on)

    def set_cursor_style(self, style, blink=True):
        from .host import set_cursor_style as _host_set_cursor_style
        return _host_set_cursor_style(self, style, blink)

    # ── 尺寸 / 绘制 ──
    def size(self):
        from .host import size as _host_size
        return _host_size(self)

    def draw(self, frame, cursor=None):
        from .host import draw as _host_draw
        return _host_draw(self, frame, cursor)

    # ── 读键 ──
    def read_key(self, timeout=0.06):
        if WIN:
            return self._read_key_win(timeout)
        return self._read_key_posix(timeout)

    # ── 有状态读循环在 readers.py ──
    def _vt_read_loop(self):
        from .readers import vt_read_loop
        return vt_read_loop(self)

    def _read_key_win(self, timeout):
        from .readers import read_key_win
        return read_key_win(self, timeout)

    def _read_key_posix(self, timeout):
        from .readers import read_key_posix
        return read_key_posix(self, timeout)

    def _escape_timed_out(self):
        from .readers import escape_timed_out
        return escape_timed_out(self)

    def _strip_torn_seq(self, data):
        from .readers import strip_torn_seq
        return strip_torn_seq(self, data)

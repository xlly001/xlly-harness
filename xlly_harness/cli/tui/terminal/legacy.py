"""旧 ``Terminal`` 对象的兼容适配器。

迁移期用途：
  * 不要求一次性改完 App；
  * 现有 FakeTerm/真实 Terminal 都可以套进 ``TerminalSession``；
  * ``read_key()`` 的返回值转换成统一 ``InputEvent``，新组件可逐步消费事件。
"""
from __future__ import annotations

from typing import Optional

from .base import (FocusEvent, InputEvent, KeyEvent, MouseEvent,
                   PasteEvent, ResizeEvent, TerminalCapabilities)


def _real_fileno(out):
    try:
        return int(out.fileno())
    except Exception:  # noqa: BLE001
        return -1


class LegacyTerminalAdapter:
    name = "legacy"
    is_interactive = True

    def __init__(self, term, capabilities: TerminalCapabilities | None = None):
        self.term = term
        self.capabilities = capabilities or TerminalCapabilities()
        self._last_size = None
        from .readers import InputState
        self.reader = InputState()
        self.reader.out = getattr(term, "out", None)

    def start(self) -> None:
        # 能力归属于适配器：由 bracketed_paste capability 决定是否开 DEC 2004
        try:
            self.term._bracketed_paste = bool(self.capabilities.bracketed_paste)
            # 鼠标能力也必须在 enter() 前落到终端，否则 [tui] mouse=off
            # 只影响 App 状态、终端仍在上报鼠标。
            self.term._mouse_on = bool(self.capabilities.mouse)
            # enter() 里 Windows 无 VT 输入会降级为「仅点击上报」，需要知道
            # 能力层是否显式禁用了鼠标（mouse=off 时连点击也不开）。
            self.term._mouse_allowed = bool(self.capabilities.mouse)
            # [2026-11-07] 焦点上报：失焦时用来清掉鼠标拖拽态（窗口外松手
            # 不会有 release 事件）。不支持该能力的终端由按键/移动事件兜底。
            self.term._focus_events = bool(self.capabilities.focus_events)
        except Exception:  # noqa: BLE001
            pass
        if hasattr(self.term, "enter"):
            self.term.enter()
        # Windows VT 线程把字节写进 term._vt_q；reader 共享同一队列/状态。
        self.reader.out = getattr(self.term, "out", None)
        self.reader._in_enc = getattr(self.term, "_in_enc", "utf-8")
        self.reader._vt_in = bool(getattr(self.term, "_vt_in", False))
        self.reader._vt_q = getattr(self.term, "_vt_q", None)

    def invalidate(self) -> None:
        """尺寸变化后作废差分帧缓存。"""
        try:
            self.term._prev = []
        except Exception:  # noqa: BLE001
            pass

    def stop(self) -> None:
        if hasattr(self.term, "leave"):
            self.term.leave()

    def size(self) -> tuple[int, int]:
        try:
            c, r = self.term.size()
            return int(c), int(r)
        except Exception:  # noqa: BLE001
            return 80, 24

    def write(self, text: str) -> None:
        out = getattr(self.term, "out", None)
        if out is not None:
            out.write(text)

    def flush(self) -> None:
        out = getattr(self.term, "out", None)
        if out is not None:
            out.flush()

    def draw(self, frame, cursor=None) -> None:
        fn = getattr(self.term, "draw", None)
        if fn is not None:
            try:
                fn(frame, cursor=cursor)
                return
            except Exception:  # noqa: BLE001
                pass
        # 兜底：没有差分绘制能力的终端逐行写
        for i, line in enumerate(frame or []):
            self.write("\x1b[%d;1H\x1b[2K%s" % (i + 1, line))
        self.flush()

    def read_event(self, timeout: float = 0.06) -> Optional[InputEvent]:
        # 先报告尺寸变化（不依赖 SIGWINCH，跨平台一致）；下一轮再读按键。
        try:
            size = tuple(int(x) for x in self.term.size())
            if self._last_size is not None and size != self._last_size:
                self._last_size = size
                return ResizeEvent(cols=size[0], rows=size[1])
            self._last_size = size
        except Exception:  # noqa: BLE001
            pass
        try:
            if self.reader._vt_in and self.reader._vt_q is not None:
                k = self.reader.read_key_win(timeout)
            elif (self.capabilities.backend in ("posix", "termux")
                  and _real_fileno(self.reader.out) >= 0):
                k = self.reader.read_key_posix(timeout)
            else:
                k = self.term.read_key(timeout)
        except Exception:  # noqa: BLE001
            return None
        return self._convert(k)

    @staticmethod
    def _convert(k) -> Optional[InputEvent]:
        if k is None:
            return None
        if isinstance(k, str):
            return KeyEvent(key=str(k))
        if isinstance(k, tuple) and k:
            tag = str(k[0])
            if tag == "char" and len(k) > 1:
                return KeyEvent(key="char", char=str(k[1]))
            # [2026-11-10 修·TUI 输入框什么都粘贴不了] 读层（take_paste /
            # win_console_keys）早就把整段粘贴交成 ("paste", 文本)，但这里
            # 漏了分支：它掉进末尾的 KeyEvent(key=tag)，文本被剥掉，再经
            # tui_render._legacy_key_from_event 还原成裸字符串 "paste"，
            # 而 handle_key 不认这个词 —— 用户侧表现就是「按了没反应」。
            # 证据（不是推断）：本文件顶部一直 import 着 PasteEvent 却全文件
            # 从未构造过一次（死导入），而下游桥 _legacy_key_from_event 早已
            # 备好 PasteEvent → ("paste", text)。即分支是漏写的，不是设计如此，
            # 不要把它当「paste 本来就不该转」再删回去。
            if tag == "paste" and len(k) > 1:
                return PasteEvent(text=str(k[1]))
            if tag in ("mouse_click", "mouse_drag", "mouse_release",
                       "mouse_move") and len(k) >= 3:
                action = {"mouse_click": "click", "mouse_drag": "drag",
                          "mouse_release": "release",
                          "mouse_move": "move"}[tag]
                return MouseEvent(action=action, x=int(k[1]), y=int(k[2]))
            if tag in ("wheel_up", "wheel_down") and len(k) >= 3:
                return MouseEvent(action=tag, x=int(k[1]), y=int(k[2]))
            return KeyEvent(key=tag)
        return KeyEvent(key=str(k))

    def set_mouse(self, mode: str = "off") -> None:
        fn = getattr(self.term, "set_mouse", None)
        if fn:
            try:
                fn(str(mode) != "off")
            except Exception:  # noqa: BLE001
                pass

    def set_cursor_style(self, style: str = "block",
                         blink: bool = True) -> None:
        fn = getattr(self.term, "set_cursor_style", None)
        if fn:
            try:
                fn(style, blink)
            except Exception:  # noqa: BLE001
                pass

    def clear(self) -> None:
        fn = getattr(self.term, "clear", None)
        if fn:
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass

    def suspend(self) -> None:
        self.stop()

    def resume(self) -> None:
        self.start()

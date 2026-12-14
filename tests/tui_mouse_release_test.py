# -*- coding: utf-8 -*-
"""L08 · 鼠标选中残留与「松手未清」：SGR 字节流 → 状态机终态。

数据驱动：全部用例都是「一段 SGR 字节流 → 一组断言」，不依赖真实终端。

覆盖的现场问题（用户原话）：
  「鼠标已经离开终端了，最边上的还是选中状态」
  「鼠标松手没修复」

本文件锁死的三条契约：
  ① 释放事件（SGR `m` 结尾）**必须**终止拖选并把选区定型 —— 不是清空内容，
     而是结束「正在拖选」；正常松手后高亮保留、文本已进剪贴板。
  ② 鼠标离开窗口 / 终端失焦 / 弹窗抢占，都必须走同一条收尾路径，
     不允许停在「正在拖」的中间态。
  ③ 不变量：任何事件序列处理完，只要没有按键处于按下状态，
     拖选阶段就**不得**是 pressed / dragging（只允许 idle 或 final）。

运行：python tests/tui_mouse_release_test.py
"""
import os
import sys
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

os.environ["XLLY_FORCE_COLOR"] = "1"
os.environ.setdefault("COLORTERM", "truecolor")

from _testpath import ROOT as _R  # noqa: E402,F401
from xlly_harness.cli import tui_loop as L   # noqa: E402
from xlly_harness.cli import tui_app as V    # noqa: E402
from xlly_harness.cli import ui_spec as U    # noqa: E402
from xlly_harness.cli import tui_mouse as M  # noqa: E402
from xlly_harness.cli.tui.terminal import readers as R           # noqa: E402
from xlly_harness.cli.tui.terminal.input import vt_key  # noqa: E402
from tui_app_test import _app                # noqa: E402

FAILS = []
TEXT = "hello world selection text"
COLS, ROWS = 100, 30


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


# ══════════════════════════════════════════════════════
# 解码层：一段字节流 → 依次取出的事件（模拟 read_key_posix 的逐条消费）
# ══════════════════════════════════════════════════════
def drain(fake, chunks=None):
    """用真 `read_key_posix` 消费整段字节，返回它逐个吐出的事件。

    ``_buf`` 里剩余的事件必须在**下一次调用就**吐出，不能被搁置到新的
    输入到达 —— 这也是本用例要锁死的一条（见 L08 修复说明）。
    返回 None 只表示「这次没凑齐一条完整事件」；只有当缓冲空且没有后续
    字节（真 EOF）时才终止。
    """
    out = []
    for _ in range(16):
        k = R.read_key_posix(fake, 0.01)
        if k is None:
            if not fake._buf or not chunks:
                break
            continue
        out.append(k)
    return out


class _FakeOut:
    def fileno(self):
        return 0


class _FakeTerm:
    def __init__(self):
        self.out = _FakeOut()
        self._buf = b""
        self._esc_t = 0.0
        self._drop_seq = False
        self._torn = False
        self._in_enc = "utf-8"

    def _escape_timed_out(self):
        self._buf = b""
        return None


def _patch_reader(feed):
    """把 `os.read` / 可读等待换成「从 feed 里按块取」。返回 restore 函数。"""
    chunks = list(feed)
    old_os = R.os
    old_wait = R._posix_wait_readable

    def _read(fd, n):
        return chunks.pop(0) if chunks else b""

    R.os = types.SimpleNamespace(read=_read)
    R._posix_wait_readable = lambda fd, t: True

    def _restore():
        R.os = old_os
        R._posix_wait_readable = old_wait
    return _restore, chunks


# ══════════════════════════════════════════════════════
# 状态机：真 App（FakeTerm 100×30）
# ══════════════════════════════════════════════════════
def _app_at_text():
    app, _c, term = _app(size=(COLS, ROWS))
    app.st.msgs = [V.Msg("assistant", TEXT)]
    frame = V.render_frame(app.st, COLS, ROWS)
    plain = [U.plain(x) for x in frame]
    row = next(i + 1 for i, ln in enumerate(plain) if "hello world" in ln)
    col = U.dw(plain[row - 1][:plain[row - 1].index("hello")]) + 1
    return app, term, col, row


def _press_and_drag():
    app, term, col, row = _app_at_text()
    app.handle_key(("mouse_click", col, row))
    app.handle_key(("mouse_drag", col + 6, row))
    return app, term, col, row


def _invariant(tag, app):
    """③ 没有按键按下 ⇒ 不得处于正在拖选。"""
    if app.drag_is_open():
        return True
    ph = app.drag_phase()
    ok = ph in (M.PHASE_IDLE, M.PHASE_FINAL)
    check(tag + "：无按键按下时不得「正在拖选」", ok, ph)
    return ok


def _settled(tag, app):
    check(tag + "：拖选已收尾（无按键按下）", not app.drag_is_open(),
          app.drag_phase())
    _invariant(tag, app)


def main():
    copied = []
    old_clip = L.write_clipboard
    L.write_clipboard = lambda text: copied.append(text)
    try:
        # ══════════════════════════════════════════════
        print("\n[D1] 单条 SGR 序列（按下 / 移动 / 拖拽 / 释放）")
        cases1 = [
            (b"\x1b[<0;10;5M", ("mouse_click", 10, 5)),
            (b"\x1b[<32;11;6M", ("mouse_drag", 11, 6)),
            (b"\x1b[<35;12;6M", ("mouse_move", 12, 6)),
            (b"\x1b[<0;13;7m", ("mouse_release", 13, 7)),
            (b"\x1b[<64;10;5M", ("wheel_up", 10, 5)),
            (b"\x1b[<65;10;5M", ("wheel_down", 10, 5)),
        ]
        for raw, want in cases1:
            _restore, _chunks = _patch_reader([raw])
            try:
                got = drain(_FakeTerm(), _chunks)
            finally:
                _restore()
            check("单条 %-22r → %s" % (raw[3:], want[0]),
                  got == [want], got)

        # ══════════════════════════════════════════════
        print("\n[D2] 同批到达（旧实现只解第一条，其余整段丢弃）")
        cases2 = [
            ("按下+拖拽+松手", b"\x1b[<0;10;5M\x1b[<32;14;5M\x1b[<0;14;5m",
             [("mouse_click", 10, 5), ("mouse_drag", 14, 5),
              ("mouse_release", 14, 5)]),
            ("拖拽+松手", b"\x1b[<32;11;6M\x1b[<0;12;7m",
             [("mouse_drag", 11, 6), ("mouse_release", 12, 7)]),
            ("移动+松手", b"\x1b[<35;10;5M\x1b[<0;10;5m",
             [("mouse_move", 10, 5), ("mouse_release", 10, 5)]),
            # [2026-11-10 · L08 体检] 下面五条是「非鼠标事件排在松手前面」的
            # 粘连：旧实现把整段 read 交给 posix_key（鼠标正则从头匹配、不做
            # 尾部校验），于是整段被当成一条序列 —— 方向键/shift+tab 变成
            # unknown 与 release **一起**消失，ctrl+→ 只解出前半段，普通字符
            # 则把 release 吞进 ("char", "a\x1b[<...")。修法是把「取一条完整
            # 事件」统一到 vt_key（Windows VT 路径一直在用的同一份实现）。
            ("方向键+松手", b"\x1b[A\x1b[<0;12;7m",
             ["up", ("mouse_release", 12, 7)]),
            ("shift+tab+松手", b"\x1b[Z\x1b[<0;12;7m",
             ["shift+tab", ("mouse_release", 12, 7)]),
            ("ctrl+→+松手", b"\x1b[1;5C\x1b[<0;12;7m",
             ["ctrl+right", ("mouse_release", 12, 7)]),
            ("普通字符+松手", b"a\x1b[<0;12;7m",
             [("char", "a"), ("mouse_release", 12, 7)]),
            ("中文+松手", "中".encode("utf-8") + b"\x1b[<0;12;7m",
             [("char", "中"), ("mouse_release", 12, 7)]),
            ("失焦+松手", b"\x1b[O\x1b[<0;10;5m",
             ["focus_out", ("mouse_release", 10, 5)]),
            ("松手+失焦", b"\x1b[<0;10;5m\x1b[O",
             [("mouse_release", 10, 5), "focus_out"]),
            ("获得焦点", b"\x1b[I", ["focus_in"]),
        ]
        for name, raw, want in cases2:
            _restore, _chunks = _patch_reader([raw])
            try:
                got = drain(_FakeTerm(), _chunks)
            finally:
                _restore()
            check("同批 %s" % name, got == want, got)
        check("纯文本不被鼠标切分逻辑截走",
              vt_key(b"abc") == (("char", "a"), 1), vt_key(b"abc"))
        check("残留半截序列不误判", vt_key(b"\x1b[<0;1") == (None, 0),
              vt_key(b"\x1b[<0;1"))

        # ══════════════════════════════════════════════
        print("\n[D3] 跨 read 边界切开的序列仍能补齐（防修过头）")
        _restore, _chunks = _patch_reader(
            [b"\x1b[<32;11;6", b"M\x1b[<0;12;7m"])
        try:
            got = drain(_FakeTerm(), _chunks)
        finally:
            _restore()
        check("半截 drag 补齐 + 后续 release",
              got == [("mouse_drag", 11, 6), ("mouse_release", 12, 7)], got)

        # ══════════════════════════════════════════════
        print("\n[S1] 按下 → 拖拽 → 松手：终止拖选并定型选区")
        copied.clear()
        app, _t, col, row = _press_and_drag()
        check("拖拽中阶段 = dragging", app.drag_phase() == M.PHASE_DRAGGING,
              app.drag_phase())
        app.handle_key(("mouse_release", col + 6, row))
        check("[S1] 松手后不再有按键按下", not app.drag_is_open())
        check("[S1] 选区定型（高亮保留）", app.st.selection is not None,
              app.st.selection)
        check("[S1] 阶段 = final", app.drag_phase() == M.PHASE_FINAL,
              app.drag_phase())
        check("[S1] 松手触发复制", bool(copied) and copied[-1].startswith("hello"),
              copied[-1:] if copied else [])
        _invariant("[S1]", app)

        print("\n[S2] 边界坐标：x==cols,y==rows 在网格内；+1 即窗口外")
        app, _t, col, row = _press_and_drag()
        app.handle_key(("mouse_drag", COLS, ROWS))
        check("[S2] 右下角 (cols,rows) 仍是有效拖拽",
              app.drag_is_open() and app.st.selection is not None)
        app.handle_key(("mouse_drag", COLS + 1, ROWS))
        _settled("[S2]", app)
        check("[S2] 越界拖拽不复制", not copied or copied[-1] != "hello world",
              copied[-1:])

        print("\n[S3] 反序移动（从锚点往左上拖）仍能定型文本")
        copied.clear()
        app, _t, col, row = _app_at_text()
        row2 = row
        app.handle_key(("mouse_click", col + 11, row2))
        app.handle_key(("mouse_drag", col, row2))
        app.handle_key(("mouse_release", col, row2))
        check("[S3] 反序拖选后收尾", not app.drag_is_open())
        check("[S3] 反序拖选也能复制到文本",
              bool(copied) and "hello" in copied[-1],
              copied[-1:] if copied else [])
        _invariant("[S3]", app)

        print("\n[S4] 鼠标离开窗口（按下期间 motion 出界）立即收尾")
        app, _t, _col, _row = _press_and_drag()
        app.handle_key(("mouse_move", COLS + 5, ROWS + 5))
        _settled("[S4]", app)
        check("[S4] 不留悬空选区", app.st.selection is None, app.st.selection)

        print("\n[S5] 终端失焦（focus_out）期间正在拖拽")
        app, _t, _col, _row = _press_and_drag()
        app.handle_key("focus_out")
        _settled("[S5]", app)
        check("[S5] 失焦后不留悬空选区", app.st.selection is None,
              app.st.selection)

        print("\n[S6] 只按不放然后输入流结束（最容易漏的路径）")
        app, _t, col, row = _app_at_text()
        app.handle_key(("mouse_click", col, row))
        check("[S6] 按下后阶段 = pressed",
              app.drag_phase() == M.PHASE_PRESSED, app.drag_phase())
        check("[S6] 2 秒静默不误杀（用户可能按住想一会儿）",
              app._drag_watchdog(now=time.time() + 2.0) is False,
              app.drag_phase())
        app._drag_watchdog(now=time.time() + M._PRESS_IDLE_ABORT_S + 1.0)
        _settled("[S6]", app)
        check("[S6] 只按不放不留选区", app.st.selection is None,
              app.st.selection)
        check("[S6] 收尾后阶段 = idle", app.drag_phase() == M.PHASE_IDLE,
              app.drag_phase())

        print("\n[S7] 弹窗抢占时松手：不能再被弹窗吞掉")
        app, _t, col, row = _press_and_drag()
        app.st.popup = {"kind": "_l08_", "items": [], "sel": 0}
        app.handle_key(("mouse_release", col + 6, row))
        _settled("[S7]", app)
        app.st.popup = None

        print("\n[S8] 拖拽中 resize：旧锚点作废")
        app, term, _col, _row = _press_and_drag()
        term._size = (80, 24)
        app.handle_key(("mouse_drag", 60, 10))
        _settled("[S8]", app)

        print("\n[S9] 正常松手保留的选区，随后任意键不得被误清")
        app, _t, col, row = _press_and_drag()
        app.handle_key(("mouse_release", col + 6, row))
        check("[S9] 松手后选区定型", app.drag_phase() == M.PHASE_FINAL)
        app.handle_key("esc")
        check("[S9] Esc 显式清除定型选区", app.st.selection is None,
              app.st.selection)
        _invariant("[S9]", app)

        print("\n[S10] 不变量横扫：每个终态都必须满足「无按键⇒非拖选」")
        table = [
            ("按下后悬空", [("mouse_click",), ("eof",)]),
            ("拖后松手", [("mouse_click",), ("mouse_drag",), ("mouse_release",)]),
            ("拖后失焦", [("mouse_click",), ("mouse_drag",), ("focus_out",)]),
            ("拖后出界", [("mouse_click",), ("mouse_drag",), ("mouse_move-out",)]),
            ("拖后resize", [("mouse_click",), ("mouse_drag",), ("resize",)]),
        ]
        for name, steps in table:
            a, tm, c0, r0 = _app_at_text()
            for st_ in steps:
                kind = st_[0]
                if kind == "mouse_click":
                    a.handle_key(("mouse_click", c0, r0))
                elif kind == "mouse_drag":
                    a.handle_key(("mouse_drag", c0 + 6, r0))
                elif kind == "mouse_release":
                    a.handle_key(("mouse_release", c0 + 6, r0))
                elif kind == "focus_out":
                    a.handle_key("focus_out")
                elif kind == "mouse_move-out":
                    a.handle_key(("mouse_move", COLS + 2, ROWS + 2))
                elif kind == "resize":
                    tm._size = (80, 24)
                    a.handle_key(("mouse_drag", 60, 10))
                elif kind == "eof":
                    a._drag_watchdog(now=time.time() + M._PRESS_IDLE_ABORT_S + 1)
            _invariant("不变量/" + name, a)

        print("\n[S11] 空清不得领取「吞下一次 release」的令牌")
        # [2026-11-10 · L08 体检] `clear_drag_state` 以前无条件置
        # `_swallow_release = True`：弹窗分支对每条 mouse_drag/release 都调
        # 一次，即使当时**根本没按着**，也会留下令牌，把用户下一次真实
        # release 当残留吞掉（表现是「点了一下没反应」）。没有按下就没有
        # 需要抹掉的迟到 release。
        app = _app(size=(COLS, ROWS))[0]
        app._press = None
        app.st.selection = None
        app._swallow_release = False
        check("[S11] 空清返回 False", app.clear_drag_state("noop") is False,
              app.drag_phase())
        check("[S11] 空清不置 _swallow_release",
              app._swallow_release is False, app._swallow_release)
        # 反相：真的按着时仍要置位（否则迟到 release 会被当成一次新点击）
        app._press = {"x": 10, "y": 10, "t": time.time()}
        app.clear_drag_state("had-press")
        check("[S11] 有按下时仍领取令牌", app._swallow_release is True,
              app._swallow_release)
    finally:
        L.write_clipboard = old_clip

    print("\n" + ("全部通过" if not FAILS else
                  "失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS))))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())

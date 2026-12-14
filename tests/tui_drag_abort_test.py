# -*- coding: utf-8 -*-
"""鼠标拖选异常收敛回归（指针移出窗口后不留悬空高亮）。

[2026-11-07 用户第二次反馈]
  拖选时把鼠标移出终端窗口，松手不会上报 release；回到终端后屏幕最边上
  仍有一块停在选中态。本用例锁死四条异常收敛路径，并证明正常拖选不被误杀。

运行：python tests/tui_drag_abort_test.py
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

os.environ["XLLY_FORCE_COLOR"] = "1"
os.environ.setdefault("COLORTERM", "truecolor")

from _testpath import ROOT as _R  # noqa: E402,F401
from xlly_harness.cli import tui_loop as L   # noqa: E402
from xlly_harness.cli import tui_app as V    # noqa: E402
from xlly_harness.cli import tui_mouse as M  # noqa: E402
from xlly_harness.cli import ui_spec as U    # noqa: E402
from tui_app_test import _app               # noqa: E402

FAILS = []
TEXT = "hello world selection text"


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _start_drag(copied):
    """建一个 App，按下并拖出一个非空选区；返回 (app, col, row)。"""
    app, _c, _t = _app()
    app.st.msgs = [V.Msg("assistant", TEXT)]
    frame = V.render_frame(app.st, 100, 30)
    plain = [U.plain(x) for x in frame]
    row = next(i + 1 for i, ln in enumerate(plain) if "hello world" in ln)
    col = U.dw(plain[row - 1][:plain[row - 1].index("hello")]) + 1
    app.handle_key(("mouse_click", col, row))
    app.handle_key(("mouse_drag", col + 6, row))
    return app, col, row


def _assert_converged(tag, app):
    check(tag + "：不再是 dragging", getattr(app, "_press", None) is None)
    check(tag + "：不留悬空高亮", app.st.selection is None, app.st.selection)


def main():
    copied = []
    old_clip = L.write_clipboard
    L.write_clipboard = lambda text: copied.append(text)
    try:
        print("\n[T1] 正常拖选 + 正常 release：不误杀，复制并保留高亮")
        app, col, row = _start_drag(copied)
        check("拖动形成选区", bool(app.st.selection), app.st.selection)
        app.handle_key(("mouse_release", col + 6, row))
        check("正常松手仍复制", bool(copied) and copied[-1].startswith("hello"),
              copied[-1:] if copied else [])
        check("正常松手保留选区高亮", app.st.selection is not None)

        print("\n[T2] press → drag → 越界 motion → 不发 release")
        app2, _c2, _r2 = _start_drag(copied)
        app2.handle_key(("mouse_drag", 101, 31))     # 终端网格 (100,30) 之外
        _assert_converged("越界 motion", app2)

        print("\n[T3] press → drag → focus_out → 不发 release")
        app3, _c3, _r3 = _start_drag(copied)
        app3.handle_key("focus_out")
        _assert_converged("focus_out", app3)

        print("\n[T4] press → drag → watchdog 静默超时")
        app4, _c4, _r4 = _start_drag(copied)
        app4._last_mouse_t = time.time() - 3.5
        app4._drag_watchdog()
        _assert_converged("watchdog", app4)

        print("\n[T5] press 未移动：阈值两侧各一条（`>=` 是分歧点，必须踩到）")
        # 旧断言把 _last_mouse_t 设成 now-10.0（**恰好等于**阈值）却要求保留
        # 按下态，编码的是 L08 之前的契约。实现判据是 `t - last < 10.0`：
        # 恰好等于阈值就该收敛（10 秒无鼠标事件 = 事件流已断）。绕开分歧点写
        # 的测试，绿得没有信息量，所以这里拆成「略小 → 保留」「恰好 → 收敛」。
        app5, _c5, _r5 = _app()
        app5.st.msgs = [V.Msg("assistant", TEXT)]
        frame5 = V.render_frame(app5.st, 100, 30)
        plain5 = [U.plain(x) for x in frame5]
        row5 = next(i + 1 for i, ln in enumerate(plain5) if "hello world" in ln)
        col5 = U.dw(plain5[row5 - 1][:plain5[row5 - 1].index("hello")]) + 1
        app5.handle_key(("mouse_click", col5, row5))
        _just_below5 = M._PRESS_IDLE_ABORT_S - 0.1
        app5._last_mouse_t = time.time() - _just_below5
        app5._drag_watchdog()
        check("略小于阈值（%.1fs）仍保持按下态" % _just_below5,
              getattr(app5, "_press", None) is not None)
        check("按住未拖动画面上没有选区", app5.st.selection is None)

        app5b, _c5b, _r5b = _app()
        app5b.st.msgs = [V.Msg("assistant", TEXT)]
        frame5b = V.render_frame(app5b.st, 100, 30)
        plain5b = [U.plain(x) for x in frame5b]
        row5b = next(i + 1 for i, ln in enumerate(plain5b) if "hello world" in ln)
        col5b = U.dw(plain5b[row5b - 1][:plain5b[row5b - 1].index("hello")]) + 1
        app5b.handle_key(("mouse_click", col5b, row5b))
        app5b._last_mouse_t = time.time() - M._PRESS_IDLE_ABORT_S
        app5b._drag_watchdog()
        _assert_converged("恰好等于阈值（%.1fs）" % M._PRESS_IDLE_ABORT_S,
                          app5b)

        print("\n[T6] press → drag → 一条无键位 move：只是路过，不是松手")
        # [2026-11-08 ②] SGR 1006 的 motion 在部分终端会丢按键位，被解析成
        # mouse_move。旧实现把「任意一条未按键 motion」当松手，拖选瞬间被
        # 清空、松手复制不到任何东西。判据改为：拖拽期间直接忽略它，
        # 收敛只认真实 release / focus_out / 越界 / watchdog。
        app6, c6, r6 = _start_drag(copied)
        app6.handle_key(("mouse_move", 5, 5))
        check("路过 motion 不清选区", bool(app6.st.selection), app6.st.selection)
        check("路过 motion 仍在拖拽",
              getattr(app6, "_press", None) is not None)
        app6.handle_key(("mouse_release", c6 + 6, r6))
        check("路过 motion 之后正常松手仍能复制",
              bool(copied) and copied[-1].startswith("hello"),
              copied[-1:] if copied else [])

        print("\n[T6b] 路过 motion 之后真的静默 3 秒 → watchdog 收敛"
              "（锁住「移出终端不残留」）")
        app6b, _c6b, _r6b = _start_drag(copied)
        app6b.handle_key(("mouse_move", 5, 5))
        app6b._last_mouse_t = time.time() - 3.5
        app6b._drag_watchdog()
        _assert_converged("motion 后静默", app6b)

        print("\n[T7] 任意按键（Escape）也可收敛，但不是唯一手段")
        app7, _c7, _r7 = _start_drag(copied)
        app7.handle_key("esc")
        _assert_converged("key press", app7)
    finally:
        L.write_clipboard = old_clip

    print("\n" + ("全部通过" if not FAILS else "失败 %d 项：%s"
                                % (len(FAILS), ", ".join(FAILS))))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())

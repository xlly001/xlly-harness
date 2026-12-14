# -*- coding: utf-8 -*-
"""鼠标拖选：release 丢失（指针移出终端）后的残留选中态回归。

[2026-11-10 用户第三次反馈]
  "还有鼠标事件松手没修复，我鼠标已经离开终端了，但是最边上的还是选中状态"
  "我发现有的快选中后，鼠标移出终端还是选中状态，这是bug，检查"

设计约束（本文件锁死，勿删）：
  终端在指针离开窗口后**不上报 release**（DEC 1006 的 release 由终端自己
  产生，指针不在窗口内就不会有对应事件）。因此任何"只等 release"的实现都
  注定漏。收敛必须由与 release 无关的三条兜底负责：
    ① 收不到 release 时的状态复位路径
       （新按下 / 连续"无按键位"motion / 真的静默超时）
    ② 越界坐标判为无命中（半开区间 ``[1, cols+1) × [1, rows+1)``）
    ③ 外部显式入口 ``clear_drag_state()``（resize / 失焦 / 新帧无事件可调）

运行：python tests/tui_drag_release_lost_test.py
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
from xlly_harness.cli import ui_spec as U    # noqa: E402
from tui_app_test import _app               # noqa: E402

FAILS = []
TEXT = "hello world selection text"


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _start_drag(copied=None):
    """建 App → 按下并拖出一个非空选区；返回 (app, col, row, term)。"""
    app, _c, term = _app()
    app.st.msgs = [V.Msg("assistant", TEXT)]
    frame = V.render_frame(app.st, 100, 30)
    plain = [U.plain(x) for x in frame]
    row = next(i + 1 for i, ln in enumerate(plain) if "hello world" in ln)
    col = U.dw(plain[row - 1][:plain[row - 1].index("hello")]) + 1
    app.handle_key(("mouse_click", col, row))
    app.handle_key(("mouse_drag", col + 6, row))
    check("前置：已形成拖拽态", getattr(app, "_press", None) is not None
          and bool(app.st.selection), (getattr(app, "_press", None),
                                       app.st.selection))
    return app, col, row, term


def _converged(tag, app):
    check(tag + "：拖拽态已复位", getattr(app, "_press", None) is None)
    check(tag + "：不留悬空选中", app.st.selection is None, app.st.selection)


def main():
    copied = []
    old_clip = L.write_clipboard
    L.write_clipboard = lambda text: copied.append(text)
    try:
        print("\n[R1] release 丢失后，指针回到窗口继续 hover（1003 motion）")
        # 真实场景：拖到边缘松手在窗口外 → 终端不上报 release；用户把指针
        # 移回窗口，1003 持续上报无按键 motion。旧实现只刷新时间戳，
        # 拖拽态与边缘高亮永久残留。
        app1, _c1, _r1, _t1 = _start_drag()
        app1.handle_key(("mouse_move", 6, 6))
        app1.handle_key(("mouse_move", 6, 7))
        _converged("连续无键位 motion", app1)

        print("\n[R2] release 丢失后，用户点了对话区外面的按钮")
        # 旧实现 `_mouse_down` 用 abort=False 收尾旧拖拽：只清 _press，
        # 把半截选区钉在画面上，之后再怎么点都不消失。
        app2, _c2, _r2, _t2 = _start_drag()
        app2.handle_key(("mouse_click", 1, 30))   # footer 行：对话区之外
        check("新按下后不再有拖拽态",
              getattr(app2, "_press", None) is None)
        check("新按下后不留旧选区", app2.st.selection is None,
              app2.st.selection)

        print("\n[R3] release 落在终端网格外：判为无命中，不复制不选中")
        # 旧实现把越界松手钳进对话区（闭区间），于是 x==cols+1 也算命中，
        # 反而完成了一次用户没做的复制。
        copied.clear()
        app3, _c3, _r3, _t3 = _start_drag()
        app3.handle_key(("mouse_release", 101, 31))
        check("越界松手不复制", not copied, copied)
        _converged("越界松手", app3)

        print("\n[R4] 拖拽中终端 resize：拖拽态必须作废")
        app4, _c4, _r4, term4 = _start_drag()
        term4._size = (80, 24)
        app4.handle_key(("mouse_drag", 60, 10))
        _converged("resize", app4)

        print("\n[R5] 外部显式入口 clear_drag_state()")
        app5, _c5, _r5, _t5 = _start_drag()
        fn = getattr(app5, "clear_drag_state", None)
        check("存在公开入口 clear_drag_state", callable(fn))
        if callable(fn):
            fn("test")
        _converged("显式清空", app5)

        print("\n[R6] 正常拖选 + 正常 release 不被误杀")
        copied.clear()
        app6, c6, r6, _t6 = _start_drag()
        app6.handle_key(("mouse_release", c6 + 6, r6))
        check("正常松手仍复制", bool(copied) and copied[-1].startswith("hello"),
              copied[-1:] if copied else [])
        check("正常松手保留高亮", app6.st.selection is not None)

        print("\n[R7] 真·静默超时（没有任何鼠标事件）仍然收敛")
        app7, _c7, _r7, _t7 = _start_drag()
        app7._last_mouse_t = time.time() - 10.0
        app7._drag_watchdog()
        _converged("静默超时", app7)
    finally:
        L.write_clipboard = old_clip

    print("\n" + ("全部通过" if not FAILS else
                  "失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS))))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())

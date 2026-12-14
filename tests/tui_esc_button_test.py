# -*- coding: utf-8 -*-
"""弹层标题栏「Esc」按钮：渲染成按钮，点它等价按 Esc 关掉当前弹层。

[2026-10-22 用户反馈] 以前弹窗右上角只是一段不可点的 "esc" 文字，
鼠标点上去没反应，只能按键盘。现在它是实底按钮：点一下关弹窗。

覆盖三类弹层：整屏对话框 / 浮层确认框 / 按钮上方小弹窗。
运行：python tests/tui_esc_button_test.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from xlly_harness.cli import tui_app as V          # noqa: E402
from xlly_harness.cli.tui_app import Msg            # noqa: E402
from tui_app_test import _app                       # noqa: E402

FAILS = []

#: 整屏对话框（走 `_dialog_lines`，标题栏是面板第一行）
FULL_KINDS = ("sessions", "models", "files", "histsearch", "slash", "help",
              "workspaces", "modes", "images", "mcp", "doctor", "permissions",
              "rewind", "themes", "tree", "activity", "todos", "copy_message")

#: 浮层确认框（走 `dialog_box_lines` + `overlay_dialog`）
BOX_KINDS = ("confirm_cmd", "confirm_delete", "confirm_undo",
             "confirm_compact", "message")

ITEMS = [{"label": "选项一", "_v": "1"},
         {"label": "选项二", "_v": "2"}]


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def chip_xy(frame):
    """Esc 按钮的屏幕位置 (y, x)，1-based；按**显示列**算（CJK 占 2 列）。

    找不到返回 (None, None)。
    """
    want = V.ESC_CHIP_TEXT.strip()
    for i, raw in enumerate(frame, 1):
        plain = V.U.plain(raw)
        j = plain.find(want)
        if j >= 0:
            return i, V.U.dw(plain[:j]) + 1
    return None, None


def _dialog_frame(app, kind, hint="Esc 关闭", msgs=None):
    app.st.msgs = list(msgs or [])
    app.st.dialog = {"kind": kind, "title": "契约测试", "sel": 0,
                     "filter": "", "items": list(ITEMS),
                     "all": list(ITEMS), "hint": hint}
    return V.render_frame(app.st, 100, 30)


def _esc_state(kind, msgs=None):
    """按下键盘 Esc 之后的弹层状态（kind 或 None）—— 点击按钮要与之完全一致。

    注意 `confirm_delete` 的 Esc 是「取消删除并回到会话列表」，不是清空，
    所以这里比较的是"结果状态"，而不是"一定变成 None"。
    """
    app, _c, _t = _app()
    app.st.connected = True
    _dialog_frame(app, kind, msgs=msgs)
    app.handle_key("esc")
    return None if app.st.dialog is None else str(app.st.dialog.get("kind"))


def _hint_xy(frame, marker):
    """在含 marker（提示行特有词）的那一行里找 Esc 词的 (y, x)，按显示列算。"""
    for i, raw in enumerate(frame, 1):
        plain = V.U.plain(raw)
        if marker not in plain:
            continue
        j = plain.find("Esc")
        if j >= 0:
            return i, V.U.dw(plain[:j]) + 1
    return None, None


def main():
    print("== 整屏对话框：标题栏 Esc 按钮 ==")
    for kind in FULL_KINDS:
        app, _c, _t = _app()
        app.st.connected = True
        try:
            frame = _dialog_frame(app, kind)
            y, x = chip_xy(frame)
            check("%s 渲染出 Esc 按钮" % kind, y is not None,
                  "" if y is not None else "未找到 %r" % V.ESC_CHIP_TEXT.strip())
            if y is None:
                continue
            rect = V.dialog_esc_rect(app.st.dialog, app.st, 100, 30)
            check("%s 热区对齐" % kind,
                  rect is not None and rect[0] <= x <= rect[2]
                  and rect[1] <= y <= rect[3], (rect, (x, y)))
            app.handle_key(("mouse_click", x, y))
            got = (None if app.st.dialog is None
                   else str(app.st.dialog.get("kind")))
            want = _esc_state(kind)
            check("%s 点 Esc 按钮关闭弹窗" % kind, got == want,
                  (got, want))
        except Exception as e:                       # noqa: BLE001
            check("%s 点击流程" % kind, False, repr(e))

    print("== 浮层确认框：有对话 / 首页两种版式 ==")
    for kind in BOX_KINDS:
        for label, msgs in (("有对话", [Msg("user", "hi")]), ("首页", [])):
            app, _c, _t = _app()
            app.st.connected = True
            try:
                frame = _dialog_frame(app, kind, msgs=msgs)
                y, x = chip_xy(frame)
                check("%s/%s 渲染出 Esc 按钮" % (kind, label), y is not None)
                if y is None:
                    continue
                rect = V.dialog_esc_rect(app.st.dialog, app.st, 100, 30)
                check("%s/%s 热区对齐" % (kind, label),
                      rect is not None and rect[0] <= x <= rect[2]
                      and rect[1] <= y <= rect[3], (rect, (x, y)))
                app.handle_key(("mouse_click", x, y))
                got = (None if app.st.dialog is None
                       else str(app.st.dialog.get("kind")))
                want = _esc_state(kind, msgs)
                check("%s/%s 点 Esc 按钮关闭弹窗" % (kind, label),
                      got == want, (got, want))
            except Exception as e:                   # noqa: BLE001
                check("%s/%s 点击流程" % (kind, label), False, repr(e))

    print("== 小弹窗（预设/思考/权限）：标题栏 Esc 按钮 ==")
    for kind in ("preset", "effort", "permission"):
        app, _c, _t = _app()
        app.st.connected = True
        try:
            app._open_popup(kind, "标题", list(ITEMS), anchor=10)
            frame = V.render_frame(app.st, 100, 30)
            y, x = chip_xy(frame)
            check("%s 渲染出 Esc 按钮" % kind, y is not None)
            if y is None:
                continue
            rect = V.popup_esc_rect(app.st, 100, 30)
            check("%s 热区对齐" % kind,
                  rect is not None and rect[0] <= x <= rect[2]
                  and rect[1] <= y <= rect[3], (rect, (x, y)))
            app.handle_key(("mouse_click", x, y))
            check("%s 点 Esc 按钮关闭弹窗" % kind, app.st.popup is None,
                  app.st.popup)
        except Exception as e:                       # noqa: BLE001
            check("%s 点击流程" % kind, False, repr(e))

    print("== 底部提示行的 Esc 也可点 ==")
    for kind, hint, marker in (
            ("help", "↑↓ 选择 · Enter 确认 · Esc 取消", "取消"),
            ("models", "Enter 切换 · Esc 关闭", "关闭"),
            ("confirm_delete", "Enter 确认 · Esc 取消", "取消")):
        for label, msgs in (("有对话", [Msg("user", "hi")]), ("首页", [])):
            app, _c, _t = _app()
            app.st.connected = True
            try:
                frame = _dialog_frame(app, kind, hint=hint, msgs=msgs)
                y, x = _hint_xy(frame, marker)
                check("%s/%s 提示行渲染 Esc" % (kind, label), y is not None,
                      "" if y is not None else "未找到提示行的 Esc")
                if y is None:
                    continue
                rect = V.dialog_hint_rect(app.st.dialog, app.st, 100, 30)
                check("%s/%s 提示行热区对齐" % (kind, label),
                      rect is not None and rect[0] <= x <= rect[2]
                      and rect[1] <= y <= rect[3], (rect, (x, y)))
                app.handle_key(("mouse_click", x, y))
                got = (None if app.st.dialog is None
                       else str(app.st.dialog.get("kind")))
                want = _esc_state(kind, msgs)
                check("%s/%s 点提示行 Esc 关闭弹窗" % (kind, label),
                      got == want, (got, want))
            except Exception as e:                   # noqa: BLE001
                check("%s/%s 提示行点击流程" % (kind, label), False, repr(e))

    print("== 点提示行非 Esc 文字不关弹窗 ==")
    app, _c, _t = _app()
    app.st.connected = True
    _dialog_frame(app, "help", hint="↑↓ 选择 · Enter 确认 · Esc 取消")
    y, x = _hint_xy(V.render_frame(app.st, 100, 30), "取消")
    if y is not None:
        app.handle_key(("mouse_click", max(1, x - 2), y))
        check("点提示行空白处不误关", app.st.dialog is not None)
    else:
        check("点提示行空白处不误关", False, "没找到提示行")

    print("== 点按钮不会误选条目 ==")
    app, _c, _t = _app()
    app.st.connected = True
    _dialog_frame(app, "models")
    y, x = chip_xy(V.render_frame(app.st, 100, 30))
    app.handle_key(("mouse_click", x, y))
    check("点 Esc 不触发条目选择", app.st.dialog is None
          and not app.client.req_payloads, app.client.req_payloads)

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("Esc 按钮测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

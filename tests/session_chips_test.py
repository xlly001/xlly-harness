#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""会话管理 chip 与热键测试（2026-10-25 补写）。

背景：
  · tui_app.py 的 dialog_chip_rects 注释里早就承诺过本测试
    （"直接拿渲染出来的那一行反查每个 chip 的真实列位置做交叉验证"），
    但文件一直没写——这次补上，避免"画了按钮、命中几何却对不上"。
  · 用户报"会话不能创建和管理：没有按钮、快捷键也不管用"。
    根因有两个：
      (1) Ctrl+N 在 _dialog_key 里被无条件拦截成"列表下移"，
          到不了 _sessions_hotkey 的新建分支（2026-10-25 已修）；
      (2) 标题行 chip 只有渲染没有测试兜底，T153 断言停留在 chip 之前。

本文件覆盖：
  1. 渲染：sessions 面板标题行画出 新建/改名/删除/分叉 四个 chip；
  2. 几何交叉：dialog_chip_rects 的列区间与渲染行逐列对齐（含中文宽列）；
  3. 命中图：每个 chip 矩形可点、中心 hit 到 sess_chip；
  4. 鼠标点击四个 chip 真的触发对应动作（与热键同一套，不走第二份逻辑）；
  5. 热键：Ctrl+N 新建 / Ctrl+R 重命名 / Ctrl+F 分叉 / Del 删除确认；
  6. 回归：sessions 之外的对话框 Ctrl+N 仍然是"下移一行"。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

import tui_app_test as T                                # noqa: E402
check = T.check
from tui_app_test import FakeClient, FakeTerm          # noqa: E402
from xlly_harness.cli import tui_app as V              # noqa: E402
from xlly_harness.cli import tui_loop as L             # noqa: E402
from xlly_harness.cli import ui_spec as U              # noqa: E402


def _sessions_dlg():
    """构造 sessions 对话框（与真实 _open_sessions 渲染形态一致的最小集）。"""
    items = [
        {"label": "main", "note": "当前", "_name": "main"},
        {"label": "work", "note": "3 条", "_name": "work"},
    ]
    return {"kind": "sessions", "title": "Sessions", "sel": 0,
            "filter": "", "items": items, "all": list(items)}


def _app():
    client = FakeClient()
    term = FakeTerm(None, (100, 30))
    app = L.App(client=client, term=term)
    return app, client


def _title_plain(dlg, cols=100, rows=30):
    """渲染对话框标题行并返回纯文本。

    与 render_frame 同源：对话框渲染高度是 rows - 1（底部状态栏占 1 行），
    标题行前面有 top 个整屏空行。
    """
    h = rows - 1
    lines = V._dialog_lines(dlg, cols, h)
    nrows = min(len(dlg.get("items") or []) + 6, h)
    top = max(0, (h - nrows) // 2)
    return U.plain(lines[top]), top


def _notice_text(app):
    notes = [m.text for m in app.st.msgs if getattr(m, "kind", "") == "notice"]
    return notes[-1] if notes else ""


def _col_slice(text, x0, x1):
    """按显示列取 1-based 闭区间 [x0, x1] 的纯文本（中文占 2 列）。"""
    out = []
    col = 0
    for ch in text:
        w = U.dw(ch)
        if col + w > x1:
            break
        if col >= x0 - 1:
            out.append(ch)
        col += w
    return "".join(out)


def t1_renders_four_chips():
    print("\n[T1] sessions 标题行渲染四个 chip")
    dlg = _sessions_dlg()
    title, _top = _title_plain(dlg)
    for label, _act, _danger in V.SESSION_CHIPS:
        check("标题行含 chip：%s" % label, label in title, title)
    check("标题行右侧还有 Esc", "Esc" in title, title)


def t2_no_chips_other_dialogs():
    print("\n[T2] 非 sessions 面板不画会话 chip")
    dlg = {"kind": "slash", "title": "设置", "sel": 0, "filter": "",
           "items": [{"label": "a"}], "all": [{"label": "a"}]}
    rects = V.dialog_chip_rects(dlg, None, 100, 30)
    check("slash 面板 chip 矩形为空", rects == [], rects)


def t3_rect_geometry_matches_render():
    print("\n[T3] chip 矩形几何与渲染行逐列交叉验证")
    cols, rows = 100, 30
    dlg = _sessions_dlg()
    title, top = _title_plain(dlg, cols, rows)
    rects = V.dialog_chip_rects(dlg, None, cols, rows)
    check("恰好 4 个矩形", len(rects) == 4, len(rects))
    by_act = {act: (x0, y0, x1, y1) for x0, y0, x1, y1, act in rects}
    check("动作集合与 SESSION_CHIPS 一致",
          set(by_act) == {a for _, a, _ in V.SESSION_CHIPS},
          sorted(by_act))
    title_y = top + 1                      # 标题行 1-based 屏幕行
    for label, act, _danger in V.SESSION_CHIPS:
        x0, y0, x1, y1 = by_act[act]
        check("%s 在标题行（不是筛选行）" % label, y0 == title_y,
              (y0, title_y))
        check("%s 矩形宽度覆盖文字（含两侧空格）" % label,
              x1 - x0 + 1 == V.chip_width(label), (x0, x1, V.chip_width(label)))
        seg = _col_slice(title, x0, x1)
        check("%s 矩形列区间正是该按钮文字" % label, label in seg,
              (seg, x0, x1))
    # 矩形互不重叠，且不压筛选行（标题行下一行为筛选行）
    xs = sorted((x0, x1) for x0, _y0, x1, _y1, _a in rects)
    for i in range(1, len(xs)):
        check("矩形 #%d 不与前一个重叠" % i, xs[i][0] > xs[i - 1][1], xs)
    check("所有 chip 都在标题行、没有压到筛选行",
          all(y0 == title_y and y1 == title_y for _x0, y0, _x1, y1, _a in rects),
          rects)


def t4_hit_map_regions():
    print("\n[T4] 命中图四个 chip 都可点")
    app, _c = _app()
    app.st.dialog = _sessions_dlg()
    dlg = app.st.dialog
    hm = V.dialog_hit_map(dlg, app.st, 100, 30)
    kinds = [r.kind for r in hm.regions]
    check("4 个 sess_chip 区域", kinds.count("sess_chip") == 4, kinds)
    rects = V.dialog_chip_rects(dlg, app.st, 100, 30)
    for x0, y0, x1, y1, act in rects:
        h = hm.at((x0 + x1) // 2, y0)
        check("中心命中 %s" % act,
              h is not None and h.kind == "sess_chip" and h.action == act,
              (h, act))


def t5_mouse_click_runs_action():
    print("\n[T5] 鼠标点击 chip 触发真实动作")
    app, client = _app()
    created = []
    client.new_session = lambda name: created.append(name) or {"session": name}
    app.st.dialog = _sessions_dlg()

    def _click(act):
        rects = {a: (x0, y0, x1, y1) for x0, y0, x1, y1, a in
                 V.dialog_chip_rects(app.st.dialog, app.st, 100, 30)}
        x0, y0, x1, y1 = rects[act]
        app.handle_key(("mouse_click", (x0 + x1) // 2, y0))

    # 点「新建」
    _click("sess_new")
    check("点击新建 -> client.new_session 被调用", len(created) == 1, created)
    check("点击新建 -> 对话框关闭", app.st.dialog is None, "dialog 仍开")

    # 点「改名」
    app.st.dialog = _sessions_dlg()
    _click("sess_rename")
    check("点击改名 -> 进入重命名输入", getattr(app, "_rename_input", False)
          and getattr(app, "_rename_old") == "main",
          (app._rename_input, getattr(app, "_rename_old", None)))

    # 点「分叉」
    app.st.dialog = _sessions_dlg()
    _click("sess_fork")
    check("点击分叉 -> 进入分叉输入", getattr(app, "_fork_input", False)
          and getattr(app, "_fork_old") == "main",
          (app._fork_input, getattr(app, "_fork_old", None)))

    # 点「删除」（main 是当前会话，应拒绝并提示而不是删）
    app.st.session = "main"
    app.st.dialog = _sessions_dlg()
    _click("sess_del")
    check("删除当前会话被拦截", client.deleted == []
          and "当前会话" in _notice_text(app),
          (client.deleted, _notice_text(app)))

    # 选中 work（非当前）再删 -> 弹确认框
    app.st.dialog = _sessions_dlg()
    app.st.dialog["sel"] = 1
    _click("sess_del")
    dlg = app.st.dialog
    check("删除非当前会话 -> confirm_delete 弹窗",
          dlg is not None and dlg.get("kind") == "confirm_delete"
          and dlg["items"][0].get("_del") == "work", dlg)


def t6_hotkey_new():
    print("\n[T6] Ctrl+N 新建会话（核心修复：此前被拦截为下移）")
    app, client = _app()
    created = []
    client.new_session = lambda name: created.append(name) or {"session": name}
    app.st.dialog = _sessions_dlg()
    sel_before = app.st.dialog["sel"]
    app.handle_key("ctrl+n")
    check("Ctrl+N 不移动选择", app.st.dialog is None or
          app.st.dialog.get("sel") == sel_before,
          app.st.dialog)
    check("Ctrl+N 调了 new_session", len(created) == 1, created)
    check("Ctrl+N 后当前会话切到新会话",
          app.st.session == created[0], (app.st.session, created))


def t7_hotkeys_rename_fork_delete():
    print("\n[T7] Ctrl+R / Ctrl+F / Del 热键")
    app, client = _app()
    app.st.session = "main"
    app.st.dialog = _sessions_dlg()
    app.handle_key("ctrl+r")
    check("Ctrl+R 重命名", getattr(app, "_rename_input", False)
          and getattr(app, "_rename_old") == "main",
          (app._rename_input, getattr(app, "_rename_old", None)))

    app.st.dialog = _sessions_dlg()
    app.handle_key("ctrl+f")
    check("Ctrl+F 分叉", getattr(app, "_fork_input", False)
          and getattr(app, "_fork_old") == "main",
          (app._fork_input, getattr(app, "_fork_old", None)))

    app.st.dialog = _sessions_dlg()
    app.st.dialog["sel"] = 1
    app.handle_key("del")
    dlg = app.st.dialog
    check("Del 弹删除确认",
          dlg is not None and dlg.get("kind") == "confirm_delete"
          and dlg["items"][0].get("_del") == "work", dlg)


def t8_ctrl_n_still_moves_in_other_dialogs():
    print("\n[T8] 回归：sessions 之外 Ctrl+N 仍是下移")
    app, _c = _app()
    app.handle_key("ctrl+p")           # 打开设置（slash）面板
    dlg = app.st.dialog
    check("设置面板打开", dlg is not None and dlg.get("kind") == "slash",
          dlg and dlg.get("kind"))
    sel0 = dlg["sel"]
    app.handle_key("ctrl+n")
    check("Ctrl+N 下移选择", dlg["sel"] != sel0, (sel0, dlg["sel"]))


def main():
    before = len(T.FAILS)
    for fn in [t1_renders_four_chips, t2_no_chips_other_dialogs,
               t3_rect_geometry_matches_render, t4_hit_map_regions,
               t5_mouse_click_runs_action, t6_hotkey_new,
               t7_hotkeys_rename_fork_delete,
               t8_ctrl_n_still_moves_in_other_dialogs]:
        try:
            fn()
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            check("%s 不抛异常" % fn.__name__, False, repr(e))
    failed = len(T.FAILS) - before
    print("\n结果: %d 项失败" % failed)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()

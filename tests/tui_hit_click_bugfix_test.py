#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TUI 命中几何修复回归测试（interaction 审计 B-01 / B-03 + B-02 / B-04 回归断言）。

[2026-11-08 interaction 审计]
  B-01 对话框正文空白行点击 → 执行列表最后一项（点空白 = 切会话 / 切主题）。
  B-03 `dialog_click_index` 自算面板宽（漏 0.94 一档）→ 点面板左右 canvas 边距也命中。
  B-02 点小弹窗条目 = 一次点击两个动作（按下选条目，抬起再点底层对话）。
  B-04 ask 面板选项里出现「跳过」→ 按钮重复 + 该选项被 sentinel 吞成空回答。

本测试用**外生比对**：拿 `render_frame` 的真实帧，按显示列（CJK 双宽）找按钮/条目
画在哪，再把那个坐标喂回命中函数 —— 不用命中函数自己的公式自证。

覆盖：
  1. B-01：各对话框（列表 / 网格）帧里所有**空白正文行** → `dialog_click_index` 必须 None；
     主题对话框点空白后主题不变、面板不关；会话对话框点空白 `client.switched == []`。
  2. B-03：100/120/150/200 列下，面板左缘外 1..3 列与右缘外对称列 → None；
     面板内条目仍命中正确下标；网格对话框逐格核对（渲染侧公式算格子）。
  3. B-02：effort 弹窗 按下只关弹窗、抬起不再 `_click` 底层（一次点击一个动作）。
  4. B-04：options 含「跳过」时渲染帧里「[ 跳过 ]」恰 1 个、「跳过此问」恰 1 个、
     `_ask_labels()` 无重名；鼠标点服务端「跳过」提交原文、点「跳过此问」提交空答案。
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

os.environ.setdefault("XLLY_TUI_OFFLINE", "1")
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_hit_click_")

from xlly_harness.cli import tui_app as V                     # noqa: E402
from xlly_harness.cli.widths import dw as _dw                 # noqa: E402
from tui_app_test import _app                                 # noqa: E402


def plain_frame(app, cols, rows):
    return [V.U.plain(x) for x in V.render_frame(app.st, cols, rows)]


def _colmap(line):
    out, col = [], 1
    for ch in line:
        out.append(col)
        col += _dw(ch)
    return out


def find_label(lines, label, start_row=1, exact_row=None):
    """label 在纯文本帧里的位置 [(row1, col1)]（按显示列）。"""
    out = []
    for ri, ln in enumerate(lines):
        y = ri + 1
        if y < start_row or (exact_row is not None and y != exact_row):
            continue
        pos = ln.find(label)
        if pos >= 0:
            out.append((y, _colmap(ln)[pos]))
    return out


def new_app(cols, rows):
    app, client, term = _app(size=(cols, rows))
    app.st.connected = True
    app.st.msgs = [V.Msg("assistant", "hello world")]
    app.st.session = "main"
    return app, client


def blank_body_rows(app, lines, cols, rows):
    """帧里渲染成空白、但落在对话框正文区的行（行号 1-based）。"""
    dlg = app.st.dialog
    if not dlg:
        return []
    bw = V.dialog_panel_width(cols)
    left = max(0, (cols - bw) // 2)
    cx = left + bw // 2
    out = []
    for ri, ln in enumerate(lines):
        y = ri + 1
        if y >= rows:                     # 最后一行是 footer，不算正文
            continue
        if ln.strip():
            continue
        out.append(y)
    return out


def main():
    ok = fail = 0

    def check(name, cond, detail=""):
        nonlocal ok, fail
        if cond:
            ok += 1
        else:
            fail += 1
            print("  [FAIL] %s  %r" % (name, detail))

    # ── 1. B-01：空白正文行不命中条目 ────────────────────────────────
    print("[1] B-01 空白行不命中条目")
    cases = [
        ("themes", 100, 30), ("themes", 60, 20),
        ("sessions", 80, 24), ("sessions", 100, 30), ("sessions", 120, 40),
        ("models", 80, 24), ("models", 100, 30),
        ("help", 150, 40), ("help", 200, 50),
        ("todos", 100, 30), ("config", 80, 24),
    ]
    for name, cols, rows in cases:
        app, client = new_app(cols, rows)
        opener = getattr(app, "_open_" + name, None)
        if opener is None:
            print("  [..] 跳过（无 _open_%s）" % name)
            continue
        try:
            opener()
        except Exception as e:                          # noqa: BLE001
            print("  [..] 跳过（_open_%s 失败 %r）" % (name, e))
            continue
        if not app.st.dialog:
            print("  [..] 跳过（_open_%s 没开面板）" % name)
            continue
        lines = plain_frame(app, cols, rows)
        bw = V.dialog_panel_width(cols)
        left = max(0, (cols - bw) // 2)
        cx = left + bw // 2
        bad = []
        for y in blank_body_rows(app, lines, cols, rows):
            idx = V.dialog_click_index(app.st.dialog, app.st, cols, rows, cx, y)
            if idx is not None:
                bad.append((y, idx))
        check("B-01 %s@%dx%d 空白行不命中" % (name, cols, rows),
              bad == [], bad)

    # B-01 端到端：点空白不产生动作、不关面板
    app, client = new_app(100, 30)
    app._open_themes()
    lines = plain_frame(app, 100, 30)
    theme_before = getattr(app.st, "theme", None)
    blanks = blank_body_rows(app, lines, 100, 30)
    check("B-01 themes 有可测空白行", bool(blanks), blanks)
    if blanks:
        bw = V.dialog_panel_width(100)
        left = (100 - bw) // 2
        app.handle_key(("mouse_click", left + bw // 2, blanks[0]))
        check("B-01 点空白后主题不变", getattr(app.st, "theme", None) == theme_before,
              (theme_before, getattr(app.st, "theme", None)))
        check("B-01 点空白后面板不关",
              bool(app.st.dialog) and app.st.dialog.get("kind") == "themes",
              app.st.dialog)

    app, client = new_app(80, 24)
    app._open_sessions()
    lines = plain_frame(app, 80, 24)
    blanks = blank_body_rows(app, lines, 80, 24)
    if blanks:
        bw = V.dialog_panel_width(80)
        left = (80 - bw) // 2
        app.handle_key(("mouse_click", left + bw // 2, blanks[0]))
        check("B-01 点会话面板空白不切会话", client.switched == [], client.switched)

    # ── 2. B-03：命中框与渲染框横向同源 ──────────────────────────────
    print("[2] B-03 面板外 canvas 不命中 / 面板内命中正确")
    for cols in (88, 100, 120, 150, 200):
        rows = 40 if cols >= 120 else 30
        app, client = new_app(cols, rows)
        app._open_themes()
        lines = plain_frame(app, cols, rows)
        bw = V.dialog_panel_width(cols)
        left = max(0, (cols - bw) // 2)
        occ = find_label(lines, "Dark")
        check("B-03 themes@%d 渲染出条目" % cols, len(occ) == 1, occ)
        if len(occ) != 1:
            continue
        y = occ[0][0]
        # 面板渲染范围：left+1 .. left+bw-2（帧里 " "*left + " " + body + " "）
        outside = [x for x in (left, left - 1, left + bw - 1, left + bw, 1)
                   if 1 <= x <= cols]
        bad = [(x, V.dialog_click_index(app.st.dialog, app.st, cols, rows, x, y))
               for x in outside]
        bad = [b for b in bad if b[1] is not None]
        check("B-03 themes@%d 面板外 canvas 不命中" % cols, bad == [], bad)
        inside_ok = all(
            V.dialog_click_index(app.st.dialog, app.st, cols, rows, x, y) == 0
            for x in (left + 1, left + bw - 2))
        check("B-03 themes@%d 面板内命中条目 0" % cols, inside_ok)

        app, client = new_app(cols, rows)
        app._open_sessions()
        lines = plain_frame(app, cols, rows)
        # 页脚自 R2 起也显示当前会话名（"… · main"），"main" 在整帧出现两次。
        # 这里只取对话框正文区（行号 < rows，最后一行是页脚）的命中位置，
        # 避免 len(occ)==1 守卫被页脚撞名触发而静默跳过本项覆盖。
        occ = [o for o in find_label(lines, "main") if o[0] < rows]
        if len(occ) == 1:
            y = occ[0][0]
            bad = [(x, V.dialog_click_index(app.st.dialog, app.st, cols, rows, x, y))
                   for x in (left, left + bw - 1) if 1 <= x <= cols]
            bad = [b for b in bad if b[1] is not None]
            check("B-03 sessions@%d 面板外 canvas 不命中" % cols, bad == [], bad)

    # 网格：渲染侧格子公式 → 命中下标必须等于画在该格的条目
    print("[2b] B-03 网格逐格核对")
    for name, cols, rows in (("help", 150, 40), ("help", 200, 50),
                             ("todos", 100, 30), ("sessions", 120, 40)):
        app, client = new_app(cols, rows)
        opener = getattr(app, "_open_" + name, None)
        if opener is None:
            continue
        try:
            opener()
        except Exception:                              # noqa: BLE001
            continue
        dlg = app.st.dialog
        if not dlg:
            continue
        kind = str(dlg.get("kind") or "")
        if not V.dialog_is_grid(kind, cols):
            print("  [..] 跳过（%s@%d 非网格）" % (name, cols))
            continue
        items = list(dlg.get("items") or [])
        plain_frame(app, cols, rows)                  # 让渲染写回 _grid_r0
        bw = V.dialog_panel_width(cols)
        left = max(0, (cols - bw) // 2)
        body_col0 = left + 2
        body_w = bw - 4
        h = rows - 1
        nrows = min(len(items) + 6, h)
        top = max(0, (h - nrows) // 2)
        filtered = kind in V.FILTER_KINDS
        visible = max(1, nrows - 5)
        ncols = 3 if int(cols) >= 150 else 2
        cell_w = max(18, body_w // ncols)
        rows_per_col = max(1, (len(items) + ncols - 1) // ncols)
        r0 = int(dlg.get("_grid_r0") or 0)
        shown = min(rows_per_col, visible)
        bad = []
        checked = 0
        for i in range(shown):
            y = top + 2 + (2 if filtered else 0) + i
            if not (1 <= y <= rows - 1):
                continue
            for c in range(ncols):
                idx = c * rows_per_col + (r0 + i)
                if idx >= len(items):
                    continue
                x = body_col0 + c * cell_w + 2
                got = V.dialog_click_index(dlg, app.st, cols, rows, x, y)
                checked += 1
                if got != idx:
                    bad.append((i, c, idx, y, x, got))
        check("B-03 网格 %s@%dx%d 逐格命中（%d 格）" % (name, cols, rows, checked),
              checked > 0 and bad == [], bad[:4])

    # ── 3. B-02：点弹窗条目只产生一个动作 ─────────────────────────────
    print("[3] B-02 弹窗点击不二次分发")
    app, client = new_app(100, 30)
    clicked = []
    real_click = app._click

    def spy(x, y):
        clicked.append((int(x), int(y)))
        return real_click(x, y)

    app._click = spy
    app._open_effort_popup()
    geo = V.popup_geometry(app.st, 100, 30)
    pt = None
    if geo:
        lines = plain_frame(app, 100, 30)
        for ri, ln in enumerate(lines):
            if (geo.get("top") or 0) + 2 <= ri + 1 <= (geo.get("top") or 0) + 8:
                pos = ln.find("默认", geo.get("left") or 0)
                if pos >= 0:
                    pt = (_colmap(ln)[pos], ri + 1)
                    break
    check("B-02 effort 弹窗条目可定位", pt is not None, (geo, pt))
    if pt is not None:
        app.handle_key(("mouse_click", pt[0], pt[1]))
        check("B-02 按下只关弹窗", not app.st.popup, app.st.popup)
        check("B-02 按下不产生底层 _click", clicked == [], clicked)
        app.handle_key(("mouse_release", pt[0], pt[1]))
        check("B-02 抬起不再分发 _click", clicked == [], clicked)
        check("B-02 抬起不开底层 dialog", app.st.dialog is None, app.st.dialog)

    # ── 4. B-04：提问面板「跳过」撞名 + 鼠标取值 ─────────────────────
    print("[4] B-04 ask 面板撞名与取值")
    for cols in (60, 80, 100):
        rows = 24 if cols < 100 else 30
        app, client = new_app(cols, rows)
        app._open_ask({"question": "要跳过这一步吗？", "turn_id": "t1",
                       "options": [{"label": "继续"}, {"label": "跳过"}]})
        lines = plain_frame(app, cols, rows)
        text = "\n".join(lines)
        check("B-04 ask@%d 服务端「跳过」按钮恰 1 个" % cols,
              text.count("[ 跳过 ]") == 1, text.count("[ 跳过 ]"))
        check("B-04 ask@%d 内置「跳过此问」恰 1 个" % cols,
              text.count("跳过此问") == 1, text.count("跳过此问"))
        labels = app._ask_labels()
        check("B-04 ask@%d 标签无重名" % cols,
              len(labels) == len(set(labels)), labels)

    # 鼠标点服务端「跳过」→ 提交原文；点「跳过此问」→ 空答案
    def _click_ask(button_text, cols=100, rows=30):
        """按**按钮整段文字**（含方括号）定位并点击，避免和题干里的同名文字混淆。"""
        app, client = new_app(cols, rows)
        app._open_ask({"question": "要跳过这一步吗？", "turn_id": "t1",
                       "options": [{"label": "继续"}, {"label": "跳过"}]})
        if not app.st.ask:
            return None, None
        lines = plain_frame(app, cols, rows)
        occ = find_label(lines, button_text)
        if len(occ) != 1:
            return None, None
        y, col = occ[0]
        app.handle_key(("mouse_click", col, y))
        return app, (client.answers[-1][1] if client.answers else None)

    app, ans = _click_ask("[ 跳过 ]")
    check("B-04 鼠标点服务端「跳过」提交原文", ans == "跳过", (ans,))
    app, ans = _click_ask("[ 跳过此问 ]")
    check("B-04 鼠标点内置「跳过此问」提交空答案", ans == "", (ans,))

    print("\n通过 %d / 失败 %d" % (ok, fail))
    if fail:
        print("TUI 命中几何修复回归测试失败")
        return 1
    print("TUI 命中几何修复回归测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

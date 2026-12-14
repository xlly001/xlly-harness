# -*- coding: utf-8 -*-
"""[2026-10-27 第二十六刀] TUI 渲染层：按钮上方的小弹窗（预设 / 思考 / 权限档位）。

从 `tui_app.py` 整段下沉。几何（`popup_geometry`）与鼠标命中（`popup_hit_map`）
必须同源：弹窗底边固定在 composer 上沿之上，条目行从 `top+3` 开始 ——
这个 +3 由贴屏偏移与标题行共同决定，改任一侧都要同步命中。
"""
from __future__ import annotations

from . import ui_spec as U
from .tui_text import (
    ESC_CHIP_W, _dw, _fill_bg, _fit, _p, _reapply_bg, esc_chip,
)
from .tui_composer_view import (
    _margin, composer_block_h, composer_layout, content_width,
    dialog_panel_width,
)
from .tui_layout import body_cols
from .tui_roles import focus as _focus


# ── 按钮上方的小弹窗（preset / effort / permission 档位选择） ──────────
# [2026-10-21 用户反馈] 底部「预设 / 思考」要点向上弹窗、按按钮宽度；
# 「权限」这类内容少的档位也不用全屏对话框——就是按钮上方一个小面板。


def popup_geometry(st, cols, rows):
    """按钮上方小弹窗的几何；渲染（popup_lines）与鼠标命中同源。

    [2026-10-21 用户反馈] 预设/思考/权限要点「向上弹窗、按按钮宽度」，
    且不能盖住输入框：底边固定在 composer 上沿之上（footer 与 composer
    的高度都扣掉），上方空间不够时自动减少可见条目，永不整屏。
    """
    dlg = getattr(st, "popup", None)
    if not dlg:
        return None
    items = list(dlg.get("items") or [])
    if not items:
        return None
    cols, rows = int(cols), int(rows)
    bc = body_cols(st, cols)
    anchor = int(dlg.get("anchor") or 0)     # 按钮左缘（rail 后内容区下标）
    min_w = int(dlg.get("min_w") or 10)
    sel = int(dlg.get("sel") or 0)
    try:
        block_h = composer_block_h(st, composer_layout(st, bc))
    except Exception:                                # noqa: BLE001
        block_h = 4

    def _lw(it):
        s = it.get("label", it) if isinstance(it, dict) else it
        return _dw(str(s))

    # 宽度：至少盖住按钮（按钮宽度 + 边框/内边距），再按最长条目撑开；
    # 上限 66 列（手机窄屏不整屏）。
    # 宽度盖住按钮 + 标题/esc 留白；右侧多留 2 列，避免内容贴边被看成缺口
    box_w = max(min_w + 6, max(_lw(it) for it in items) + 9)
    box_w = max(16, min(66, cols - 4, box_w))
    # [2026-10-24 用户反馈「不要太宽」] 设置项选择用中等宽度，别再整行铺满：
    # 宽度跟着选项文字走（最多 44 列），左缘贴内容区，右边保持设置内容可见。
    _band = False
    if dlg.get("_anchor_content"):
        # [2026-10-24 用户要求] 二级弹窗：和设置菜单框一样宽（不再两侧留空白带）
        # 设置面板实际可见宽度是 dialog_panel_width-2（两侧各留 1 空格），
        # 弹窗必须用同一个宽度和左缘，否则会越出面板露出黑色块。
        _pw = int(dialog_panel_width(cols))
        _panel_left = max(0, (int(cols) - _pw) // 2)
        if dlg.get("_cover_rows"):
            box_w = max(18, min(_pw - 2, int(cols) - 2))
        else:
            try:
                _want = int(dlg.get("_w") or 0)
            except (TypeError, ValueError):
                _want = 0
            if _want <= 0:
                _max_lw = max(_lw(it) for it in items) if items else 12
                _want = max(_max_lw + 8,
                            _dw(str(dlg.get("title") or "")) + 6, 18)
            box_w = max(18, min(_want, _pw - 2, int(cols) - 4))
    # [2026-10-21] composer 的实际占行 = comp_h 输入行 + 1 状态行
    # （[2026-10-31] 窄屏还会在状态行上方多折出按钮行，统一读 composer_block_h）；
    # 第一行屏幕行 = rows - block_h，弹窗底边要再往上一条，
    # 否则会盖住输入框第一行（实测底部边框压在输入框上）。
    bottom = max(1, rows - block_h - 1)
    # 描边上下各 1 行 + 标题 1 行 + 空行 1 行 (+ 提示行 1 行)，再留 1 行余量
    _hint_extra = 1 if dlg.get("hint") else 0
    max_visible = max(1, bottom - 5 - _hint_extra)
    visible = min(len(items), 10, max_visible)
    start = 0
    if len(items) > visible:
        if "scroll" in dlg:
            try:
                start = int(dlg.get("scroll") or 0)
            except (TypeError, ValueError):
                start = 0
            start = max(0, min(len(items) - visible, start))
        else:
            start = max(0, min(len(items) - visible, sel - visible + 1))
    dlg["_view_start"] = start
    _has_hint = bool(dlg.get("hint"))
    # 描边上下各 1 行 + 标题 + 条目 + 空行 (+ 提示行)
    h_box = visible + 4 + (1 if _has_hint else 0)
    top = max(1, bottom - h_box + 1)
    # [2026-10-24 用户要求「在按钮处打开弹窗」] 设置项选择：贴着该行弹出
    try:
        _ay = int(dlg.get("_anchor_y"))
    except (TypeError, ValueError):
        _ay = None
    if _ay is not None and _ay > 0:
        # 贴在设置项「上方」，项本身仍可见（覆盖项行会和选中橙条重叠）
        top = max(1, min(rows - block_h - h_box, _ay - h_box))
    # [2026-10-21 用户反馈「弹窗不在按钮上面」] 以前用 bc+anchor 定位，
    # bc 是正文列宽（接近整屏宽），弹窗被顶到最右边。按钮在 composer
    # 内容区，屏幕列 = 左边距 m + rail(2) + anchor。
    _m = _margin(bc, content_width(bc))
    # 水平居中对齐按钮，而不是与按钮左缘对齐；再夹在屏幕内。
    btn_center = _m + 2 + anchor + max(1, int(min_w)) // 2
    left = btn_center - box_w // 2
    left = max(1, min(left, max(1, cols - box_w - 1)))
    # [2026-10-24] 设置项里的选择弹窗：与设置内容左缘对齐（贴在项上）
    if dlg.get("_anchor_content"):
        left = max(1, min(_m + 2, max(1, cols - box_w - 1)))
    if _band:
        left = 1
    # 水平居中（屏幕中心/面板中心）
    if dlg.get("_anchor_content"):
        left = max(1, (int(cols) - box_w) // 2)
    if dlg.get("_anchor_content") and dlg.get("_cover_rows"):
        left = max(0, _panel_left)          # 对齐设置面板左缘
    return {"left": left, "top": top, "w": box_w, "h": h_box,
            "visible": visible, "start": start}


def _popup_box_chars():
    """弹窗描边字符：一律取 ``ui_glyph.GLYPHS["tbl_*"]``（ASCII 终端自动降级）。

    [2026-11-10 审计 §3.7] 原实现自己写死 ``┌┐└┘─│``，另维护一套 ``+-|``
    降级分支，绕过了 ``ui_glyph`` 这个唯一字形源；同一语义（方框）因此有了
    两套画法。现在只保留字形表一份，降级交给 ``U.glyph`` 的 ENC/ASCII 判定。
    """
    return (U.glyph("tbl_tl"), U.glyph("tbl_tr"),
            U.glyph("tbl_bl"), U.glyph("tbl_br"),
            U.glyph("tbl_h"), U.glyph("tbl_v"))


def _boxify_popup(rows, width, bg, role="text.dim"):
    """给弹窗行套一圈描边：上/下边框 + 左右竖线（宽度不变）。"""
    tl, tr, bl, br, hz, vt = _popup_box_chars()
    width = max(6, int(width))
    out = [_p(tl + hz * (width - 2) + tr, role, bg=bg)]
    for r in rows:
        _l, rest = U.split_at(r, 1)
        mid, _tail = U.split_at(rest, width - 2)
        out.append(_p(vt, role, bg=bg) + _reapply_bg(mid, bg)
                   + _p(vt, role, bg=bg))
    out.append(_p(bl + hz * (width - 2) + br, role, bg=bg))
    return out


def popup_lines(frame, st, cols, rows):
    """按钮上方的小弹窗：平面暗底 + 1 格方框描边（``ui_glyph.tbl_*``，非圆角）。

    注：正文不加外框，只有 ``_boxify_popup`` 兜的一圈方角边框；圆角框只用于
    整屏浮层（见 ``tui_text`` 的边框规则）。原 docstring 写的「无圆角框/边框」
    与实现相反，2026-11-10 按实现更正。
    """
    geo = popup_geometry(st, cols, rows)
    if not geo:
        return frame
    dlg = st.popup or {}
    items = list(dlg.get("items") or [])
    sel = int(dlg.get("sel") or 0)
    title = str(dlg.get("title") or "")
    left, top, bw = geo["left"], geo["top"], geo["w"]
    start, visible = geo["start"], geo["visible"]
    body_w = max(6, bw - 2)

    def _line(text, role, bg="elevated", bold=False):
        return _p(" " + _fit(text, body_w) + " ", role, bg=bg, bold=bold)

    rows_out = []
    t = title
    chip = esc_chip()
    gap = body_w - _dw(t) - ESC_CHIP_W
    if gap < 1:
        # 太窄：宁可砍标题也不让 Esc 按钮被挤出面板
        chip = ""
        t = U.trunc(title, body_w)
        gap = max(0, body_w - _dw(t))
    head_w = body_w - (ESC_CHIP_W if chip else 0)
    rows_out.append(_p(" " + _fit(t + " " * gap, head_w),
                       "accent", bg="elevated", bold=True)
                    + chip + _p(" ", "accent", bg="elevated"))
    for i in range(visible):
        idx = start + i
        if idx >= len(items):
            label = ""
        else:
            it = items[idx]
            label = str(it.get("label", it)) if isinstance(it, dict) else str(it)
        if idx == sel:
            # [2026-11-08 R136.30] 选中只改背景：前景沿用未选中行的 "text"，
            # 不再套 "sel.text"（否则字色被换掉，用户第四次投诉）。
            rows_out.append(_focus(_line(U.trunc(label, body_w), "text",
                                        bg=None)))
        else:
            rows_out.append(_line(U.trunc(label, body_w), "text"))
    _hint = str(dlg.get("hint") or "")
    if _hint:
        rows_out.append(_line(_hint, "text.faint"))
    rows_out.append(_line("", "text"))

    _box_bg = str(dlg.get("_box_bg") or "elevated")
    rows_out = [_fill_bg(_x, _box_bg, bw) for _x in rows_out]
    # [2026-10-24 用户要求] 所有弹窗都要有描边 + 更深底色，突出层次
    rows_out = _boxify_popup(rows_out, bw, _box_bg)
    # [2026-10-24 用户反馈「位置错误 / 背景变黑」] 盖在对话框上时，整行先铺
    # 面板底色（旧文字不再和新弹窗混排），左右不留黑边；弹窗本身用 surface
    # 底色形成一块「浮起的卡片」。
    _base_bg = "elevated" if getattr(st, "dialog", None) else ""
    # [2026-10-24] 二级弹窗盖在设置页上时：该行面板区域整块铺面板底色
    # （不出现被切断的半个字、也没有黑缝），弹窗卡片再居中画上去；
    # 弹窗上下方仍能看到设置页，满足「背景还是设置」。
    _cover = bool(dlg.get("_cover_rows")) and bool(_base_bg)
    # 覆盖块严格等于弹窗矩形（宽度=面板可见宽，左缘=面板左缘）
    _pw = int(bw) if _cover else 0
    _pl = max(0, int(left)) if _cover else 0
    for i, panel_row in enumerate(rows_out):
        fi = top + i
        if not (0 <= fi < len(frame)):
            break
        if _cover:
            # [2026-10-24 用户反馈「灰色突出块」] 只有弹窗矩形是面板底色，
            # 左右边距保持画布色，否则会把整行铺成灰色、越出面板形成突出块。
            frame[fi] = (_fill_bg("", "canvas", _pl)
                         + panel_row
                         + _fill_bg("", "canvas",
                                    max(0, int(cols) - _pl - _pw)))
            continue
        base = frame[fi]
        left_part, rest = U.split_at(base, left)
        left_part += " " * max(0, left - _dw(left_part))
        _covered, right_part = U.split_at(rest, bw)
        line = left_part + panel_row + right_part
        frame[fi] = _reapply_bg(line, _base_bg) if _base_bg else line
    return frame

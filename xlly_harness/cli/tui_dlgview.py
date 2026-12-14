# -*- coding: utf-8 -*-
"""[2026-10-27 第二十六刀] TUI 渲染层：对话框版式（整屏面板 / 浮层小框 / 内联命令面板）。

从 `tui_app.py` 整段下沉。三种版式共用同一套文本原语，但几何各有一份**唯一出口**：
  · `_dialog_lines` —— 列表/网格/设置：整屏平面面板（无边框，靠底色分层）；
  · `_overlay_geometry` + `dialog_box_lines` + `overlay_dialog` —— 确认/消息菜单：
    覆盖在对话中部的浮层（保留上下文可见）；
  · `palette_lines` —— `/` 候选：贴在输入框正上方的内联列表。

鼠标命中在 `tui_hit` 里按同一套公式反查，改任一处必须同步另一处。
"""
from __future__ import annotations

from . import ui_spec as U
from . import tui_widgets as K
from .tui_roles import focus as _focus
from .tui_text import (
    CHIP_PAD, ESC_CHIP_W, FILTER_KINDS, _dw, _fit, _g, _p, _scroll_start,
    _reapply_bg, _fill_bg, dialog_chips, dialog_is_grid, esc_chip,
    hint_esc_parts,
)
from .tui_composer_view import (
    DIALOG_W_CAP, dialog_panel_width, dialog_width,
)


def _dialog_lines(dlg, w, h):
    """整屏菜单：与底部输入框同款「平面面板」——无圆角框、无边框。

    [2026-10-21 用户反馈] TUI 里出现过两种风格：输入框是平面暗底，弹窗却是
    圆角框，而且圆角框叠加时会出现黑色底/边框错位。现在统一成 composer 风格：
    整块暗底、标题行 + 筛选行 + 条目 + 提示，选中行橙色。
    """
    title = str(dlg.get("title") or "")
    items = list(dlg.get("items") or [])
    sel = int(dlg.get("sel") or 0)
    filt = str(dlg.get("filter") or "")
    hint = str(dlg.get("hint") or "")
    kind = str(dlg.get("kind") or "")
    grid = dialog_is_grid(kind, w)
    bw = dialog_panel_width(w)
    rows = min(len(items) + 6, h)
    left = max(0, (w - bw) // 2)
    top = max(0, (h - rows) // 2)
    panel_w = bw - 2                     # 面板内容宽（两侧各留 1 空格）
    body_w = panel_w - 2

    def _keep_bg(text, bg="elevated"):
        # 行内 label/note 的 _p() 会在段末发 SGR reset，把外层的行背景一并
        # 清成默认黑底，渲染出来就是一个个「黑框」。每遇到 reset 就补回
        # 当前行背景，保证整行视觉连续。
        seq = U._sgr(None, bg=bg)
        if not seq:
            return text
        return str(text).replace("\x1b[0m", "\x1b[0m" + seq)

    # 平面分层：面板本体 elevated，左右边距与面板外留白是 canvas ——
    # 不画边框也能看出「浮起的一块」，而不是整屏一个色。
    _side = max(0, w - left - panel_w)

    def _frame_row(content):
        return (_p(" " * left, None, bg="canvas")
                + _p(" " + _keep_bg(_fit(content, body_w)) + " ",
                     "text", bg="elevated")
                + _p(" " * _side, None, bg="canvas"))

    def _row(content):
        return _frame_row(content)

    def _row_plain(content, role="text"):
        return (_p(" " * left, None, bg="canvas")
                + _p(" " + _keep_bg(_fit(content, body_w)) + " ",
                     role, bg="elevated")
                + _p(" " * _side, None, bg="canvas"))

    out = [_p(" " * w, None, bg="canvas")] * top
    # 标题行（不再有边框/横线）；右侧 Esc 是可点按钮
    out.append(_dlg_title_row(dlg, left, panel_w, _side, title))
    # 筛选行 + 分隔空行（与旧版行数一致，鼠标命中公式不变）
    # [2026-10-21 用户反馈「搜索框无法选中」] workspaces 之前漏在筛选面板
    # 之外：提示写着「输入筛选」，界面上却没有搜索框。统一用 FILTER_KINDS。
    for _ln in _dlg_filter_lines(dlg, kind, items, sel, filt, rows, body_w, _row):
        out.append(_ln)
    visible = max(1, rows - 5)
    start = _scroll_start(dlg, visible, len(items))
    dlg["_view_start"] = start

    def _cell(idx, cw):
        it = items[idx]
        label = str(it.get("label", it)) if isinstance(it, dict) else str(it)
        note = str(it.get("note", "")) if isinstance(it, dict) else ""
        if isinstance(it, dict) and it.get("_header"):
            folded = set(dlg.get("_folded") or ())
            mark = "▸ " if label in folded else "▾ "
            return _fit(_p(" " + mark + label, "text.faint", bold=True), cw)
        if idx == sel:
            # [2026-11-08 R136.30] 选中只改背景：前景与未选中行同为 "text" /
            # "text.faint"，不再整行换成 "sel.text"（用户第四次投诉字色变了）。
            body = " " + _p(label, "text")
            if note:
                body += " " * max(1, cw - 1 - _dw(" " + label)
                                  - _dw(note)) + _p(note, "text.faint")
            body = U.trunc(body, max(1, cw - 1))
            body += " " * max(0, cw - _dw(body))
            return _focus(body)
        row = "  " + _p(label, "text")
        if note:
            room = cw - _dw(row) - 1
            if room <= 2:
                row = U.trunc("  " + label, max(1, cw))
            else:
                if _dw(note) > room:
                    note = U.trunc(note, room)
                gap = max(1, cw - _dw(row) - _dw(note))
                row += " " * gap + _p(note, "text.faint")
        return _fit(row, cw)

    if dlg.get("_split"):
        # [2026-10-28] 设置中心分栏根视图：左栏分类 + 右栏条目（开关
        # ui.settings_split 且根视图时由 _open_slash 置 _split）。复用整屏框的
        # 标题/筛选/提示与 _row，仅条目区换成左右两栏。
        _geo = split_geometry(dlg, w, h)
        out.extend(_dlg_split_lines(dlg, w, h, _geo[0], _geo[1], _geo[2],
                                    _geo[3], _geo[4], _geo[5],
                                    _row, _row_plain))
    elif grid:
        out.extend(_dlg_grid_lines(dlg, items, sel, visible, body_w, w, _cell, _row))
    else:
        out.extend(_dlg_plain_lines(dlg, items, sel, start, visible, body_w, left,
                                    panel_w, _row, _row_plain))
    # 面板底部空行（替代原来的底边框；行数与旧版一致）
    out.append(_row(""))
    if hint:
        _ht = U.trunc(hint, max(8, w - left - 1))
        _styled = []
        for _seg, _hot in hint_esc_parts(_ht):
            _styled.append(_p(_seg, "accent", bold=True) if _hot
                           else _p(_seg, "text.faint"))
        out.append(_fill_bg(" " * left + " " + "".join(_styled), "canvas", w))
    out.append(_p(" " * w, None, bg="canvas"))
    while len(out) < h:
        out.append(_p(" " * w, None, bg="canvas"))
    return out[:h]


def _dlg_title_row(dlg, left, panel_w, side, title):
    """标题行：标题 + 可点操作 chip + Esc chip（平面面板，无边框）。"""
    t = " " + title
    if _dw(t) + ESC_CHIP_W > panel_w:
        t = " " + U.trunc(title, max(0, panel_w - ESC_CHIP_W - 2))
    # [2026-10-22 用户反馈「不能按钮管理会话」] 标题行右侧放可点的操作 chip。
    # 先后算清 chip 占多宽，再决定标题留多少、gap 多大，最后才拼接。
    _chip_room = max(0, panel_w - _dw(t) - ESC_CHIP_W - 1)
    _chips = dialog_chips(dlg, _chip_room)
    _chips_w = sum(c[3] for c in _chips)
    gap = max(1, panel_w - _dw(t) - ESC_CHIP_W - _chips_w)
    _chips_txt = ""
    for _label, _act, _danger, _wid in _chips:
        _role, _bg = (("error", "elevated") if _danger else ("text", "surface"))
        _chips_txt += _p(" " * CHIP_PAD + _label + " " * CHIP_PAD,
                         _role, bg=_bg, bold=True)
    return (_p(" " * left, None, bg="canvas")
            + _p(t + " " * gap, "accent", bg="elevated", bold=True)
            + _chips_txt
            + esc_chip()
            + _p(" " * side, None, bg="canvas"))


def _dlg_filter_lines(dlg, kind, items, sel, filt, rows, body_w, row) -> list:
    """筛选行 + 分隔空行；非筛选面板返回空列表（保持旧版行数）。"""
    if kind not in FILTER_KINDS:
        return []
    if bool(dlg.get("_editing")):
        # [2026-10-24] 面板内输入编辑：筛选行变成输入行（输入缓冲=filter）
        # [2026-10-26 审计] 优先显示动作自带的提示语，别让用户猜格式。
        _ed = dlg.get("_editing") if isinstance(
            dlg.get("_editing"), dict) else {}
        _ph = str(_ed.get("label") or "").strip() \
            or "输入新值，Enter 确认 · Esc 取消"
        q = _p("❯ ", "accent") + (_p(filt, "text") if filt
                                  else _p(_ph, "text.faint"))
    else:
        q = _p("❯ ", "accent") + (_p(filt, "text") if filt
                                  else _p("输入筛选…", "text.faint"))
        if len(items) > max(1, rows - 5):
            pos = "%d/%d" % (min(sel + 1, len(items)), len(items))
            q += " " * max(1, body_w - _dw(q) - _dw(pos)) + _p(pos, "text.faint")
    return [row(q), row("")]


def _dlg_grid_lines(dlg, items, sel, visible, body_w, w, cell, row) -> list:
    """多列网格：按列优先排布，选中行定位到所在行；写回 _view_start/_grid_r0。"""
    ncols = 3 if int(w) >= 150 else 2
    cell_w = max(18, body_w // ncols)
    rows_per_col = max(1, (len(items) + ncols - 1) // ncols)
    shown_rows = min(rows_per_col, visible)
    r_sel = sel % rows_per_col if rows_per_col else 0
    r0 = 0
    if rows_per_col > visible:
        if "scroll_row" in dlg:
            try:
                r0 = int(dlg.get("scroll_row") or 0)
            except (TypeError, ValueError):
                r0 = 0
            r0 = max(0, min(rows_per_col - visible, r0))
        else:
            r0 = max(0, min(rows_per_col - visible,
                            r_sel - visible // 2))
    dlg["_view_start"] = r0
    out = []
    for r in range(r0, r0 + shown_rows):
        line = ""
        for c in range(ncols):
            idx = c * rows_per_col + r
            if idx >= len(items):
                line += " " * cell_w
            else:
                line += cell(idx, cell_w)
        out.append(row(line))
    dlg["_grid_r0"] = r0
    return out


#: 分栏左栏「当前分类」行**自带**的标记。这一行文本形如 ``" ▸ 标签 "``；
#: 无色档聚焦时用 ``tui_roles.focus(.., own=_SPLIT_OWN_MARK)`` **替换**它，
#: 而不是再插一个（叠加会渲染成 ``▸▸``，读起来像渲染错位，见 spec R136.32）。
#: 有颜色档忽略 own，字节维持改动前。
_SPLIT_OWN_MARK = "▸"

#: 分栏左栏占面板内容宽的比例（渲染与命中共用同一份公式，见 split_geometry）。
#: 左栏只放分类短名（≤10 字），右栏放当前分类条目，故左栏取较小的一份。
SPLIT_LEFT_RATIO = 0.30


def split_geometry(dlg, w, h):
    """设置中心分栏根视图的几何 → (left, top, body_w, left_w, right_w, rows)。

    渲染（_dlg_split_lines）与鼠标命中（dialog_click_index）必须共用本函数，
    改任一处必须同步另一处（与整屏面板同源约定）。
    """
    bw = dialog_panel_width(w)
    rows = min(max(len(dlg.get("items") or []),
                   len(dlg.get("_split_groups") or [])) + 6, h)
    left = max(0, (w - bw) // 2)
    top = max(0, (h - rows) // 2)
    panel_w = bw - 2                     # 面板内容宽（两侧各留 1 空格）
    body_w = panel_w - 2
    left_w = max(10, int(body_w * SPLIT_LEFT_RATIO))
    left_w = min(left_w, max(14, body_w // 2))   # 左栏最多占一半
    right_w = max(10, body_w - left_w - 1)       # 1 格分栏竖线
    return left, top, body_w, left_w, right_w, rows


def _dlg_split_lines(dlg, w, h, left, top, body_w, left_w, right_w, rows,
                     _row, _row_plain):
    """分栏根视图：左栏 = 分类短名（_split_groups），右栏 = 当前分类条目。

    `_split_sel` = 左栏选中分类下标；`_split_focus` = "left"/"right" 决定
    选中行高亮落在哪一侧（左栏高亮当前分类，右栏高亮当前条目）。
    """
    groups = list(dlg.get("_split_groups") or [])
    g_sel = int(dlg.get("_split_sel") or 0)
    focus = str(dlg.get("_split_focus") or "left")
    items = list(dlg.get("items") or [])
    sel = int(dlg.get("sel") or 0)
    visible = max(1, rows - 5)
    start = _scroll_start(dlg, visible, len(items))
    dlg["_view_start"] = start
    out = []
    # 左栏：分类短名；高亮 = 左栏有焦点时当前分类整行反白，否则只加标记
    for i in range(visible):
        g = groups[i] if i < len(groups) else None
        right_it = items[start + i] if start + i < len(items) else None
        # 左栏单元
        if g is None:
            left_txt = _p(" " * left_w, "text.faint")
        elif i == g_sel:
            if focus == "left":
                # [2026-11-08 R136.30] 焦点只换底色；前景与右栏未聚焦时
                # 完全一致（"text" + bold），不再套 "sel.text"。
                left_txt = _focus(_p(" " + U.trunc(
                    _SPLIT_OWN_MARK + " " + str(g.get("label") or ""),
                    max(1, left_w - 2)) + " ", "text", bold=True),
                    own=_SPLIT_OWN_MARK)
            else:
                left_txt = _p(" " + U.trunc(
                    _SPLIT_OWN_MARK + " " + str(g.get("label") or ""),
                    max(1, left_w - 2)) + " ",
                              "text", bold=True)
        else:
            left_txt = _p(" " + U.trunc("  " + str(g.get("label") or ""),
                                        max(1, left_w - 2)) + " ",
                          "text.faint")
        # 分栏竖线
        sep = _p("│", "text.faint")
        # 右栏单元（与 _dlg_plain_lines 同款：note 右对齐、_header 缩进）
        if right_it is None:
            right_txt = _p(" " * right_w, "text")
        elif right_it.get("_header"):
            mark = "▸ " if str(right_it.get("label") or "") in (
                set(dlg.get("_folded") or ())) else "▾ "
            right_txt = _p(" " + mark + str(right_it.get("label") or ""),
                           "text.faint")
        elif start + i == sel:
            # [2026-11-08 R136.30] 同上：前景沿用未选中行，只叠背景。
            body = " " + _p(str(right_it.get("label") or ""), "text")
            note = str(right_it.get("note") or "")
            if note:
                body += " " * max(1, right_w - _dw(body) - _dw(note)) \
                    + _p(note, "text.faint")
            if _dw(body) > right_w:
                body = U.trunc(body, right_w)
            body += " " * max(0, right_w - _dw(body))
            right_txt = _focus(body)
        else:
            row_txt = "  " + _p(str(right_it.get("label") or ""), "text")
            note = str(right_it.get("note") or "")
            if note:
                gap = max(1, right_w - _dw(row_txt) - _dw(note))
                row_txt += " " * gap + _p(note, "text.faint")
            right_txt = _fit(row_txt, right_w)
        content = U.trunc(left_txt + sep + right_txt, body_w)
        out.append(_row(content))
    # 补足行数（左栏可能比右栏短，仍要保持面板高度）
    while len(out) < visible:
        out.append(_row(""))
    return out


def _dlg_plain_lines(dlg, items, sel, start, visible, body_w, left, panel_w,
                     row, row_plain) -> list:
    """单列列表：分组标题、选中行整行反白、note 右对齐。"""
    out = []
    for i, it in enumerate(items[start:start + visible]):
        idx = start + i
        label = it.get("label", str(it)) if isinstance(it, dict) else str(it)
        note = it.get("note", "") if isinstance(it, dict) else ""
        if isinstance(it, dict) and it.get("_header"):
            folded = set(dlg.get("_folded") or ())
            mark = "▸ " if label in folded else "▾ "
            out.append(row_plain(" " + mark + label, "text.faint"))
            continue
        if idx == sel:
            # [2026-11-08 R136.30] 前景与未选中行一致（"text" / "text.faint"），
            # 仅背景变化；不再套 "sel.text"。
            body = " " + _p(label, "text")
            if note:
                body += " " * max(1, body_w - _dw(body) - _dw(note)) \
                    + _p(note, "text.faint")
            if _dw(body) > body_w:
                body = U.trunc(body, body_w)
            body += " " * max(0, body_w - _dw(body))
            out.append(" " * left
                       + _focus(body)
                       + " " * (panel_w - _dw(body)))
            continue
        row_txt = "  " + _p(label, "text")
        if note:
            gap = max(1, body_w - _dw(row_txt) - _dw(note))
            row_txt += " " * gap + _p(note, "text.faint")
        out.append(row(row_txt))
    return out


def palette_lines(dlg, w, h):
    """内联命令面板：紧贴输入框上方；选中行整行橙底（opencode 同款）。

    [2026-10-21 用户反馈「看看 opencode 的显示」] opencode 是**两列固定列**：
    命令从第 1 列起，说明从固定列起左对齐；以前这里把说明右对齐到面板右缘，
    每行长短不齐、不像命令目录。现在按可见条目里最长命令算命令列宽。
    """
    items = list(dlg.get("items") or [])
    sel = int(dlg.get("sel") or 0)
    # [2026-11-08 修·0 号悬停行不亮] `int(x or -1)` 会把合法下标 0 折成 -1，
    # 第一行鼠标悬停永远不高亮（与按钮焦点 0 被吞是同一个坑）。
    try:
        hover = int(dlg.get("_hover", -1))
    except (TypeError, ValueError):
        hover = -1
    visible = max(1, h)
    start = 0
    if len(items) > visible:
        # [2026-10-24] 滚轮翻面板：优先用 dlg["scroll"]/_view_start
        if "scroll" in dlg or "scroll_row" in dlg:
            try:
                start = int(dlg.get("scroll_row") or dlg.get("scroll") or 0)
            except (TypeError, ValueError):
                start = 0
            start = max(0, min(len(items) - visible, start))
        else:
            start = max(0, min(len(items) - visible, sel - visible + 1))
    shown = items[start:start + visible]

    # 命令列宽：可见条目里最长命令 + 2 空格，最多占面板一半
    _lbls = [str(it.get("label", it)) if isinstance(it, dict) else str(it)
             for it in shown if not (isinstance(it, dict) and it.get("_header"))]
    cmd_w = max([_dw(x) for x in _lbls] or [8]) + 2
    cmd_w = max(8, min(cmd_w, max(8, w // 2)))

    def _fmt(label, note):
        cmd = " " + label
        cmd += " " * max(1, cmd_w - _dw(cmd))
        room = max(1, w - _dw(cmd))
        if note:
            note = U.trunc(str(note), room)
        return cmd, str(note)

    rows = []
    for i, it in enumerate(shown):
        idx = start + i
        label = str(it.get("label", it)) if isinstance(it, dict) else str(it)
        note = str(it.get("note", "")) if isinstance(it, dict) else ""
        if isinstance(it, dict) and it.get("_header"):
            _folded = set(dlg.get("_folded") or ())
            _mark = "▸ " if label in _folded else "▾ "
            rows.append(_fit(_p(" " + _mark + label, "text.faint", bold=True), w))
            continue
        cmd, note = _fmt(label, note)
        if idx in (sel, hover):
            # [2026-11-08 R136.30] 选中/悬停只叠底色，前景命令 "text"、说明
            # "text.faint" 与未选中行一模一样（不再整行套 "sel.text"）。
            body = _p(cmd, "text") + (_p(note, "text.faint") if note else "")
            body += " " * max(0, w - _dw(body))
            rows.append(_focus(body))
        else:
            row = _p(cmd, "text") + (_p(note, "text.faint") if note else "")
            rows.append(_fit(row, w))
    if len(rows) < h:
        rows = [""] * (h - len(rows)) + rows
    return rows[-h:]


def _box_fill(content, inner, ch=None):
    content = U.trunc(str(content), max(1, inner))
    return content + (ch or _g("horiz")) * max(0, inner - _dw(content))


def _overlay_geometry(dlg, w, n):
    """浮层框几何 → (left, top, W, H)。渲染与鼠标命中必须用同一套公式。

    `w` 是正文列宽，`n` 是可覆盖区的行数（对话区高度或首页区高度）。
    """
    w = max(24, int(w))
    n = max(1, int(n))
    # [2026-11-10 R136.100] 与整屏对话框共用 `dialog_width()`：92% + 上限 160
    # + floor。浮层的 base 是正文列宽（不是终端列数），这一层嵌套边距保留。
    W = dialog_width(w)
    # [2026-10-24 用户要求] 二级弹窗：宽度=内容宽（调用方用 _w 指定）
    try:
        _w_ov = int(dlg.get("_w") or 0)
    except (TypeError, ValueError):
        _w_ov = 0
    if _w_ov > 0:
        # [2026-11-10 收尾拍板] `_w` 是「宽度=内容宽」的提示值，不是口径后门：
        # 不夹 160 的话，任何调用方传 188 就绕开了统一上限。三处真实调用点
        # （人格 / 名册 / 预设）都是内容派生值，内置文案实测最大 41 列，夹取
        # 对内置内容零行为影响。
        W = max(18, min(_w_ov, w, DIALOG_W_CAP))
    items = len(dlg.get("items") or [])
    # 顶框 + 条目 + 提示行 + 底框；上限 16 行，再多就靠 palette_lines 滚动。
    # 最多吃掉 n-1 行：再怎么样也给上下文留一行，别整屏盖满。
    H = min(max(5, min(items + 4, 16)), max(4, n - 1))
    top = max(0, (n - H) // 2)
    # [2026-10-24 用户要求「在按钮处打开弹窗」] 设置项回报点击行，
    # 冒菜单贴在该行上方弹出（空间不够就往下），而不是永远居中。
    try:
        ar = int(dlg.get("_anchor_row"))
    except (TypeError, ValueError):
        ar = None
    if ar is not None:
        top = max(0, min(n - H, ar - H - 1))
    return max(0, (w - W) // 2), top, W, H


def dialog_box_lines(dlg, width, height):
    _bx = str(dlg.get("_box_bg") or "elevated")
    """浮层小面板（确认框 / 消息菜单）：composer 同款平面暗底，无边框。

    行结构固定：标题 / 空行 / 条目 / 提示 / 空行（与点击命中公式一致）。
    """
    width = max(24, int(width))
    height = max(4, int(height))
    body_w = max(8, width - 2)
    raw = str(dlg.get("title") or "设置")
    title = " " + U.trunc(raw, max(1, body_w - ESC_CHIP_W - 2))
    gap = max(1, body_w - _dw(title) - ESC_CHIP_W)
    rows = [_p(title + " " * gap, "accent", bg=_bx, bold=True)
            + esc_chip()]
    rows.append(_p(" " * body_w, "text", bg=_bx))

    items = list(dlg.get("items") or [])
    sel = int(dlg.get("sel") or 0)
    visible = max(1, height - 4)
    start = 0
    if len(items) > visible:
        start = max(0, min(len(items) - visible, sel - visible + 1))
    for i in range(visible):
        idx = start + i
        if idx >= len(items):
            label = ""
        else:
            it = items[idx]
            label = str(it.get("label", it)) if isinstance(it, dict) else str(it)
        label = U.trunc(label, body_w - 2)
        if idx == sel:
            # [2026-11-08 R136.30] 前景保持未选中行的 "text"，只换底色。
            rows.append(_focus(_p(" " + U.pad(label, body_w - 2) + " ",
                                  "text")))
        else:
            rows.append(_p(" " + U.pad(label, body_w - 2) + " ",
                           "text", bg=_bx))
    hint = U.trunc(str(dlg.get("hint") or ""), max(1, body_w - 2))
    _hseg = []
    for _seg, _hot in hint_esc_parts(hint):
        _hseg.append(_p(_seg, "accent", bg=_bx, bold=True) if _hot
                     else _p(_seg, "text.faint", bg=_bx))
    _hpad = " " * max(0, body_w - 2 - _dw(hint))
    rows.append(_p(" ", "text.faint", bg=_bx) + "".join(_hseg)
                + _p(_hpad, "text.faint", bg=_bx)
                + _p(" ", "text.faint", bg=_bx))
    rows.append(_p(" " * body_w, "text", bg=_bx))
    while len(rows) < height:
        rows.insert(1, _p(" " * body_w, "text", bg=_bx))
    return [_fill_bg(_x, "elevated", body_w) for _x in rows[:height]]


class _OverlayDialog(K.Dialog):
    """浮层版式接入统一组件契约（measure / paint / hit 三件套）的适配层。

    [2026-11-10 R136.100] 为什么不直接 ``K.Dialog(...)``：``K.Dialog`` 是
    「圆角边框 + 正文折行 + 按钮行」的视觉语言，浮层是 composer 同款平面暗底
    （标题 / 空行 / 条目 / 提示 / 空行）。直接换会产生边框、标题、按钮行、
    底色、高度分配等结构差异，无法满足「切换前后逐字节等价」的验收线；
    差异清单见 ``docs/design/ui/TUI-DIALOG-WIDTH.md``。

    本类只覆写 ``_size`` / ``_rows`` / ``_hit`` 三个钩子，复用的正是
    ``Widget`` 那一层的尺寸钳制、行宽兜底与半开命中区间，因此视觉与旧实现
    逐字节一致，同时把浮层纳入同一套组件契约。
    """

    def __init__(self, dlg, width, rows):
        super().__init__(str(dlg.get("title") or ""))
        self.dlg = dlg
        self._w0 = max(24, int(width))
        self._n0 = max(1, int(rows))

    def _geom(self):
        _left, _top, w, h = _overlay_geometry(self.dlg, self._w0, self._n0)
        return w, h

    def _size(self, max_w, max_h):
        return self._geom()

    def _rows(self, max_w, max_h):
        w, h = self._geom()
        # 与旧实现一致：先把每行补到整框宽 W，交回基类兜底时不会再触发裁剪。
        return [_fit(row, w) for row in dialog_box_lines(self.dlg, w, h)]

    def _hit(self, x, y, w, h):
        """局部坐标命中：0 行右侧 Esc、2..2+visible-1 为条目，其余为空白。

        行结构与 ``dialog_box_lines`` 逐行对齐（标题 / 空行 / 条目 / 提示 /
        空行）；条目窗口的起始下标与 ``tui_hit.dialog_click_index`` 同源，
        都用 ``_scroll_start``，避免「看得见」与「点得中」各算一套。
        """
        body_w = max(8, w - 2)
        if y == 0 and body_w - ESC_CHIP_W <= x < body_w:
            return "esc"
        items = list(self.dlg.get("items") or [])
        visible = max(1, h - 4)
        r = y - 2
        if not (0 <= r < visible):
            return None
        idx = _scroll_start(self.dlg, visible, len(items)) + r
        if idx >= len(items):
            return None
        return "item:%d" % idx


def overlay_dialog(view, dlg, w):
    """在 view（宽 w 的行列表）正中覆盖一个平面浮层框；上下留出上下文。"""
    n = len(view)
    if n < 4:
        return view
    left, top, W, H = _overlay_geometry(dlg, w, n)
    widget = _OverlayDialog(dlg, w, n)
    widget.measure(W, H)
    box = widget.paint()
    for i, row in enumerate(box[:H]):
        view[top + i] = (" " * left + row
                         + " " * max(0, w - left - W))
    return view

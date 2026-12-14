# -*- coding: utf-8 -*-
"""[2026-10-27 第二十六刀] TUI 渲染层：命中几何（鼠标 / 键盘焦点 / 外接矩形）。

从 `tui_app.py` 整段下沉。这里是**点击坐标系**的唯一出口：渲染画在哪，
命中区就按同一套公式算在哪 —— 历史上出现过「按钮画在 127 列、旧命中区
却点不中」的三份互相矛盾实现（命中 `m+3`、点击 `m+2`、真值 `m+1+框内`），
现在全部读本模块的函数。
"""
from __future__ import annotations

from dataclasses import dataclass

from . import ui_spec as U
from .tui_text import (
    ESC_CHIP_W, FILTER_KINDS, _dw, _esc_span, _hint_esc_offset, _is_box_kind,
    _scroll_start, dialog_chips, dialog_is_grid,
)
from .tui_composer_view import (
    _margin, composer_block_h, composer_layout, composer_status_layout,
    content_width, dialog_panel_width, quick_button_layout,
)
from .tui_layout import SIDEBAR_GAP, _sidebar_width, _use_side, body_cols
from .tui_footer_view import footer_workspace_span
from .tui_sidebar_view import sidebar_meta
from .tui_panelview import _panel_rows, ask_panel, ask_value, plan_panel
from .tui_msgview import _conv_bottom, conversation_bounds, conversation_view_map
from .tui_dlgview import _overlay_geometry, palette_lines
from .tui_home import _home_geometry
from .tui_popup_view import popup_geometry


@dataclass(frozen=True)
class HitRegion:
    x0: int
    y0: int
    x1: int
    y1: int
    kind: str
    action: str

    def contains(self, x, y):
        return self.x0 <= int(x) <= self.x1 and self.y0 <= int(y) <= self.y1


class HitMap:
    """命中区域集合：渲染几何与点击/悬停共用同一份坐标。"""

    def __init__(self):
        self.regions: list[HitRegion] = []

    def add(self, x0, y0, x1, y1, kind, action):
        if x1 < x0:
            x0, x1 = x1, x0
        self.regions.append(HitRegion(int(x0), int(y0), int(x1), int(y1),
                                      str(kind), str(action)))
        return self

    def at(self, x, y):
        for r in self.regions:
            if r.contains(x, y):
                return r
        return None


#: 分隔带里 `›` 手柄之前的空格数。
#: 渲染见 `tui_frame._rf_assemble`：分隔带是 ``"   " + 手柄 + "   "``，
#: 合计 SIDEBAR_GAP 列；这里只把「手柄在分隔带内的偏移」抽成常量，
#: 分隔带总宽仍读 `tui_layout.SIDEBAR_GAP`，不另写死数字。
SIDEBAR_RAIL_GLYPH_OFFSET = 3


def conversation_content_span(st, cols):
    """对话正文**真正有内容的列范围**（1-based，含端点）。

    渲染链路 `tui_frame._rf_assemble` 每行写成 ``" "*m + _fit(ln, w)``，
    所以正文只覆盖 ``m+1 .. m+w``；左右留白不属于任何消息。
    命中图（`conversation_hit_map`）与点击判定都读这里，
    避免再出现「点右侧空白也弹消息菜单」。
    """
    bc = body_cols(st, cols)
    w = content_width(bc)
    m = _margin(bc, w)
    return m + 1, m + w


def sidebar_rail_geometry(st, cols, rows):
    """分隔带 / 侧栏的**唯一几何出口**（渲染见 `tui_frame._rf_assemble`）。

    返回 dict：

    - ``handle_x``    `›` 手柄所在的屏幕列（1-based）
    - ``handle_rows`` 手柄中段 3 行的屏幕行号（1-based，set）
    - ``item_x0``     侧栏正文首列（1-based）；它左边的列都是分隔带空白
    - ``item_x1``     侧栏正文末列（1-based）

    渲染布局：左侧占 ``body_cols`` 列 → 分隔带从 ``bc+1`` 开始、共
    ``SIDEBAR_GAP`` 列 → 侧栏正文从 ``bc+SIDEBAR_GAP+1`` 开始。
    手柄画在分隔带内偏移 3 的位置，只在 ``_mid`` 中段 3 行出现。
    """
    bc = body_cols(st, cols)
    rows = max(1, int(rows))
    mid = max(0, (rows - 2) // 2)
    handle_rows = frozenset(r for r in (mid, mid + 1, mid + 2)
                            if 1 <= r <= rows - 1)
    return {"handle_x": bc + 1 + SIDEBAR_RAIL_GLYPH_OFFSET,
            "handle_rows": handle_rows,
            "item_x0": bc + SIDEBAR_GAP + 1,
            "item_x1": max(1, int(cols))}


#: composer 内容区第 0 列对应的屏幕列偏移。
#: rail 占 2 列（RAIL_W）+ 屏幕列 1-based = 3。
#: [2026-10-22 用户反馈「鼠标选中按钮错位」] 原来写 +2，漏了 1-based
#: 转换，实测所有按钮的命中区都比绘制位置左一格，点右边字选到左边。
COMPOSER_COL0 = 3

#: [2026-10-26 专家团] composer 状态行文字相对「内容区左缘」的 1-based 列。
#:
#: 绘制链路：render_frame 每行前置 `" "*m` → composer_lines 用**框内相对排版**
#: （竖轨 1 + 框内 1 空格 + 文字）。`quick_button_spans`/`composer_meta_spans`
#: 给的 x0 **已经是框内下标（含竖轨那 1 格）**，所以屏幕 1-based 列 = m + x0 + 1。
#: 之前渲染/命中/点击三处各写一套（命中 `m+3`、点击 `m+2`、真值 `m+1+框内`），
#: 150 列实测「设置」画在 127 列、旧命中区却点不中。现在三处统一读本函数。
COMPOSER_TEXT_COL0 = 1


def composer_geom(st, cols, rows):
    """composer 状态行几何的**唯一出口**：渲染/命中/点击只能读这里。

    返回 {"bc", "comp", "m", "y", "col0", "quick", "meta"}：
    - ``m``     内容区左边距（render_frame 每行前置的空格数）
    - ``y``     状态行所在的 1-based 屏幕行
    - ``quick``/``meta`` 形如 ``[(action, x0, x1, y)]`` 的**屏幕 1-based**
      列区间 + 各自的行号

    [2026-10-26] 之前是三份互相矛盾的实现（命中 `m+3`、`tui_mouse._click`
    兜底 `m+2`、首页分支 `pad+2`），统一到本函数后三处同源。

    [2026-10-31 多排] 一行装不下时按钮行和 meta 行都会折到状态行上方，
    因此两类命中项都带**自己的屏幕行号**，否则折行后的按钮/meta 会全叠在
    状态行上。
    """
    bc = body_cols(st, cols)
    if not getattr(st, "msgs", None):
        geo = _home_geometry(st, cols, rows)
        comp = geo["comp"]
        block_h = composer_block_h(st, comp)
        y = int(geo["top"] + geo["comp_idx"] + block_h)
        # [2026-10-22] 首页正文超过 MAX_CONTENT 后整块居中，命中区要补这段偏移
        _off = max(0, (int(bc) - int(content_width(bc))) // 2)
        base = _off + int(geo["pad"])
    else:
        comp = composer_layout(st, bc)
        # render_frame 已经把边距单独前置（" "*m），框内偏移已在 spans 的 x0 里
        base = int(comp["m"])
        y = int(rows) - 1
    _dlg = getattr(st, "dialog", None)
    _dk = str(_dlg.get("kind") or "") if isinstance(_dlg, dict) else ""
    _hidden = _dk in ("palette", "commands")
    # 底部块的行布局与渲染同源：按钮行在上，meta 行在下（最后一行是状态行）。
    try:
        status = (None if _hidden
                  else composer_status_layout(st, comp["w"]))
    except Exception:                                    # noqa: BLE001
        status = None
    brows = list(status["buttons"]) if status else []
    mrows = list(status["meta"]) if status else []
    total_rows = int(status["rows"]) if status else 1
    quick = []
    for ri, (_text, _spans, _start) in enumerate(brows):
        row_y = y - (total_rows - 1 - ri)
        for _label, action, x0, x1 in _spans:
            quick.append((action, base + x0 + 1, base + x1 + 1, row_y))
    meta = []
    n_meta_rows = len(mrows)
    for mi, (_fitted, _spans, _used) in enumerate(mrows):
        row_y = y - (n_meta_rows - 1 - mi)
        for action, x0, x1 in _spans:
            meta.append((action, base + x0 + 1, base + x1 + 1, row_y))
    # [2026-10-26] 两类状态下 composer 根本不渲染，给出命中区等于让用户
    # 点到空白处也触发按钮：① 斜杠/命令面板（走 text_override，
    # with_buttons=False）；② 整屏对话框（_render_frame_inner 提前 return）。
    if _hidden or (_dk and not _is_box_kind(_dlg)):
        quick, meta = [], []
    return {"bc": bc, "comp": comp, "m": int(comp["m"]), "y": y,
            "col0": base + COMPOSER_TEXT_COL0, "quick": quick, "meta": meta}


def _conv_h(st, comp, rows, *panels):
    """对话区可视行数 = 总行 - 底部输入块 - 面板卡片 - footer。

    [2026-10-31 多排按钮] composer 可能在状态行上方多折出按钮行，
    行预算必须按 ``composer_block_h`` 扣；否则折行后对话区溢出，
    输入框会被行预算裁掉。
    """
    return max(1, int(rows) - composer_block_h(st, comp)
               - sum(int(x or 0) for x in panels) - 1)


def composer_hit_map(st, cols, rows):
    """composer 状态行（左侧 meta + 右侧文字按钮）+ footer 工作区按钮。

    [2026-10-31 用户「为什么工作区点不了了」] footer 里只有**工作区按钮**
    （文件夹路径）可点；上下文条 / 会话名 / 提示仍是只读信息，不进命中图。
    """
    hm = HitMap()
    try:
        geo = composer_geom(st, cols, rows)
        for action, x0, x1, yy in geo["quick"]:
            hm.add(x0, yy, x1, yy, "quick", action)
        for action, x0, x1, yy in geo["meta"]:
            hm.add(x0, yy, x1, yy, "meta", action)
        x0, x1 = footer_workspace_span(st, cols)
        hm.add(x0, int(rows), x1, int(rows), "workspace", "workspaces")
        # 右侧竖状态栏是只读信息（单字符宽），不注册热区 —— 不做成假按钮。
    except Exception:                                    # noqa: BLE001
        pass
    return hm


def sidebar_hit_map(st, cols, rows):
    """右侧栏正文条目的命中图；标题/分隔/Context 等无 meta 行不命中。"""
    hm = HitMap()
    try:
        if not _use_side(st, cols):
            return hm
        width = _sidebar_width(cols)
        meta = sidebar_meta(st, width)
        top = max(0, int(getattr(st, "sidebar_top", 0) or 0))
        # [A-04] 命中区必须从侧栏正文首列开始：此前写 body_cols+1，
        # 把 7 列分隔带也算进条目热区，点分隔带空白会打开侧栏条目。
        _rail = sidebar_rail_geometry(st, cols, rows)
        x0 = _rail["item_x0"]
        x1 = _rail["item_x1"]
        # 侧栏屏幕：第 1 行标题、第 2 行空行，正文从第 3 行开始
        for y in range(3, int(rows)):
            idx = top + (y - 3)
            if 0 <= idx < len(meta) and meta[idx] is not None:
                hm.add(x0, y, x1, y, "sidebar_item", str(idx))
    except Exception:                                    # noqa: BLE001
        pass
    return hm


def conversation_hit_map(st, cols, rows):
    """对话区行 → 消息下标；与 _click 的 conv_h/top 计算同源。"""
    hm = HitMap()
    try:
        bc = body_cols(st, cols)
        width = content_width(bc)
        comp = composer_layout(st, bc)
        ask_h, plan_h, exec_h = _panel_rows(st, width)
        conv_h = _conv_h(st, comp, rows, ask_h, plan_h, exec_h)
        if getattr(st, "follow", True):
            # 跟随态：与渲染同一条快速底部路径（只排版可见几条）
            _lines, owner, _unc = _conv_bottom(st, width, conv_h)
        else:
            _start, _end, _total = conversation_bounds(st, width)
            total = _end - _start
            max_top = max(0, total - conv_h)
            top = max(0, min(int(getattr(st, "view_top", 0) or 0), max_top))
            _lines, owner = conversation_view_map(st, width, top, conv_h)
        # [A-06] 命中区只覆盖正文真正有内容的列（m+1 .. m+w）。
        # 之前横向铺满 1..cols，点正文右侧留白也会弹出消息菜单。
        x0, x1 = conversation_content_span(st, cols)
        for i, o in enumerate(owner):
            if o is not None:
                hm.add(x0, i + 1, x1, i + 1, "conversation", str(o))
    except Exception:                                    # noqa: BLE001
        pass
    return hm


def modal_stack(st):
    """当前活动弹层，按优先级从高到低（Esc 只关最上面一个）。"""
    out = []
    if getattr(st, "popup", None):
        out.append("popup")
    if getattr(st, "dialog", None):
        out.append("dialog")
    if getattr(st, "plan_pending", None):
        out.append("plan")
    if getattr(st, "ask", None):
        out.append("ask")
    return out


class _EscBridge:
    """弹层 → 键处理器适配器：只有栈顶真正执行关闭动作。

    非栈顶层不应被 Esc 问到（`KeyRouter` 的 Esc 只问栈顶），这里兜底
    返回 False，避免任何情况下连关两层。
    """

    __slots__ = ("name", "_close", "_top")

    def __init__(self, name, close_top, is_top):
        self.name = str(name)
        self._close = close_top
        self._top = bool(is_top)

    def handle_key(self, key):
        if not self._top:
            return False
        return bool(self._close())


def esc_router(st, close_top):
    """把 `modal_stack()` 的状态接成 `tui_focus.KeyRouter`（唯一接缝）。

    分工（**不是两套并行优先级**）：
      · `modal_stack()` 仍是「有哪些层、谁在最上面」的唯一**状态来源**；
      · `KeyRouter` 是「谁消费、栈空是否上冒」的唯一**决策者**。
    栈空时返回空栈路由器：`route("esc")` 必然 `consumed=False`（0→0 上冒），
    绝不在这里伪造「已消费」。
    """
    from . import tui_focus as _focus
    layers = modal_stack(st)
    stack = _focus.ModalStack(limit=max(8, len(layers)))
    top = layers[0] if layers else None
    for name in reversed(layers):
        stack.push(_EscBridge(name, close_top, name == top), name)
    return _focus.KeyRouter(stack=stack)


def dialog_chip_rects(dlg, st, cols, rows):
    """会话对话框标题行 chip 的屏幕矩形：[(x0, y0, x1, y1, action), ...]。

    几何与 `_dialog_lines` 的标题行逐列对齐（见 tests/session_chips_test.py：
    直接拿渲染出来的那一行反查每个 chip 的真实列位置做交叉验证）。
    """
    chips = dialog_chips(dlg, 10 ** 6)
    if not chips:
        return []
    try:
        cols = max(40, int(cols))
        rows = max(12, int(rows))
        bw = dialog_panel_width(cols)
        panel_w = bw - 2
        title = " " + str(dlg.get("title") or "")
        if _dw(title) + ESC_CHIP_W > panel_w:
            title = " " + U.trunc(str(dlg.get("title") or ""),
                                  max(0, panel_w - ESC_CHIP_W - 2))
        room = max(0, panel_w - _dw(title) - ESC_CHIP_W - 1)
        chips = dialog_chips(dlg, room)
        if not chips:
            return []
        # [2026-10-25 修] 几何必须与渲染同源：render_frame 用
        # _dialog_lines(dlg, cols, rows - 1)（底部状态栏占 1 行），
        # dialog_filter_row 也用 h = rows - 1。此前这里直接拿 rows 算 top，
        # 导致 chip 命中矩形整体下移 1 行、正好压在筛选行上——
        # 按钮看得见点不中（点中了搜索框）。
        h = rows - 1
        nrows = min(len(dlg.get("items") or []) + 6, h)
        left = max(0, (cols - bw) // 2)
        top = max(0, (h - nrows) // 2)
        chips_w = sum(c[3] for c in chips)
        gap = max(1, panel_w - _dw(title) - ESC_CHIP_W - chips_w)
        x = left + _dw(title) + gap          # 0-based
        out = []
        for label, act, _danger, w in chips:
            out.append((x + 1, top + 1, x + w, top + 1, act))
            x += w
        return out
    except Exception:                                    # noqa: BLE001
        return []


def dialog_hit_map(dlg, st, cols, rows):
    """对话框非条目区域（筛选行 / 标题栏 Esc 按钮）的命中图。"""
    hm = HitMap()
    try:
        fr = dialog_filter_row(dlg, st, cols, rows)
        if fr:
            hm.add(fr[0], fr[1], fr[2], fr[3], "dialog_filter", "focus")
    except Exception:                                    # noqa: BLE001
        pass
    try:
        rc = dialog_esc_rect(dlg, st, cols, rows)
        if rc:
            hm.add(rc[0], rc[1], rc[2], rc[3], "dialog_esc", "close")
    except Exception:                                    # noqa: BLE001
        pass
    # [2026-10-22 用户反馈「不能按钮管理会话」] 标题行四个操作 chip 也要能点。
    try:
        for _cx0, _cy0, _cx1, _cy1, _act in dialog_chip_rects(dlg, st, cols, rows):
            hm.add(_cx0, _cy0, _cx1, _cy1, "sess_chip", _act)
    except Exception:                                    # noqa: BLE001
        pass
    try:
        hr = dialog_hint_rect(dlg, st, cols, rows)
        if hr:
            hm.add(hr[0], hr[1], hr[2], hr[3], "dialog_esc", "close")
    except Exception:                                    # noqa: BLE001
        pass
    return hm


def dialog_esc_rect(dlg, st, cols, rows):
    """对话框标题栏 Esc 按钮的屏幕矩形 (x0, y0, x1, y1)，1-based。

    没有按钮（无对话框）返回 None。几何与渲染同源：整屏版走 `_dialog_lines`
    （面板宽 = bw-2），浮层版走 `_overlay_geometry` + `dialog_box_lines`
    （正文宽 = W-2，外面再套左右边距 m）。
    """
    try:
        if not dlg:
            return None
        cols = max(40, int(cols))
        rows = max(12, int(rows))
        if _is_box_kind(dlg):
            bc = body_cols(st, cols)
            w = content_width(bc)
            m = _margin(bc, w)
            comp = composer_layout(st, bc)
            ask_h, plan_h, exec_h = _panel_rows(st, w)
            conv_h = _conv_h(st, comp, rows, ask_h, plan_h, exec_h)
            home = not (getattr(st, "msgs", None) or ask_h or plan_h
                        or exec_h)
            left, top, W, _h = _overlay_geometry(
                dlg, w, (rows - 1) if home else conv_h)
            x0, x1 = _esc_span(max(8, W - 2), left, m)
            return x0, top + 1, x1, top + 1
        h = rows - 1
        bw = dialog_panel_width(cols)
        nrows = min(len(dlg.get("items") or []) + 6, h)
        left = max(0, (cols - bw) // 2)
        top = max(0, (h - nrows) // 2)
        x0, x1 = _esc_span(bw - 2, left)
        return x0, top + 1, x1, top + 1
    except Exception:                                    # noqa: BLE001
        return None


def dialog_hint_rect(dlg, st, cols, rows):
    """底部提示行里「Esc」词的屏幕矩形 (x0, y0, x1, y1)，1-based。

    提示行没有 Esc / 对话框不存在 → None。几何与 `_dialog_lines`（整屏）和
    `dialog_box_lines`（浮层）逐行对齐，两处渲染都用 `hint_esc_parts` 切词。
    """
    try:
        if not dlg:
            return None
        hint = str(dlg.get("hint") or "")
        if not hint:
            return None
        cols = max(40, int(cols))
        rows = max(12, int(rows))
        if _is_box_kind(dlg):
            bc = body_cols(st, cols)
            w = content_width(bc)
            m = _margin(bc, w)
            comp = composer_layout(st, bc)
            ask_h, plan_h, exec_h = _panel_rows(st, w)
            conv_h = _conv_h(st, comp, rows, ask_h, plan_h, exec_h)
            home = not (getattr(st, "msgs", None) or ask_h or plan_h
                        or exec_h)
            left, top, W, H = _overlay_geometry(
                dlg, w, (rows - 1) if home else conv_h)
            body_w = max(8, W - 2)
            off = _hint_esc_offset(hint, body_w - 2)
            if off is None:
                return None
            # dialog_box_lines：标题/空行/条目…/提示/空行 → 提示在 H-2 行
            y = top + H - 1
            x0 = m + left + 2 + off
            return x0, y, x0 + 2, y
        h = rows - 1
        bw = dialog_panel_width(cols)
        nrows = min(len(dlg.get("items") or []) + 6, h)
        left = max(0, (cols - bw) // 2)
        top = max(0, (h - nrows) // 2)
        off = _hint_esc_offset(hint, max(8, cols - left - 1))
        if off is None:
            return None
        kind = str(dlg.get("kind") or "")
        items = list(dlg.get("items") or [])
        visible = max(1, nrows - 5)
        if dialog_is_grid(kind, cols):
            # [2026-10-22] 原写死 150 列阈值，跟面板实际宽度无关。
            # 改成按对话框宽度每 40 列一列，夹在 2~4 之间。
            ncols = max(2, min(4, max(1, bw) // 40))
            rows_per_col = max(1, (len(items) + ncols - 1) // ncols)
            n_item = min(rows_per_col, visible)
        else:
            start = _scroll_start(dlg, visible, len(items))
            n_item = len(items[start:start + visible])
        # 行序号：标题 + (筛选行+空行) + 条目 + 空行 → 提示行
        y = top + 1 + (2 if kind in FILTER_KINDS else 0) + n_item + 1 + 1
        x0 = left + 2 + off
        return x0, y, x0 + 2, y
    except Exception:                                    # noqa: BLE001
        return None


def popup_esc_rect(st, cols, rows):
    """按钮上方小弹窗标题栏 Esc 按钮的矩形；渲染层砍掉按钮时返回 None。"""
    try:
        geo = popup_geometry(st, cols, rows)
        if not geo:
            return None
        body_w = max(6, int(geo["w"]) - 2)
        title = str((getattr(st, "popup", None) or {}).get("title") or "")
        if body_w - _dw(title) - ESC_CHIP_W < 1:
            return None
        # [2026-10-24] 弹窗加描边后：标题行右边是边框，Esc 按钮在边框内侧；
        # 顶边框占一行，所以标题的屏幕行是 top+2（1-based）。
        x0 = int(geo["left"]) + body_w - ESC_CHIP_W + 3
        x1 = x0 + ESC_CHIP_W - 1
        y = int(geo["top"]) + 2
        return x0, y, x1, y
    except Exception:                                    # noqa: BLE001
        return None


def popup_hit_map(st, cols, rows):
    """按钮上方小弹窗的命中图：标题行不命中，条目行从 top+1 开始。"""
    hm = HitMap()
    try:
        geo = popup_geometry(st, cols, rows)
        if not geo:
            return hm
        items = list((getattr(st, "popup", None) or {}).get("items") or [])
        for i in range(int(geo.get("visible") or 0)):
            idx = int(geo.get("start") or 0) + i
            if 0 <= idx < len(items):
                # [2026-10-22 用户反馈「鼠标在低的按钮上，选中的却在高的那个」]
                # 实测对照（120x34）：geo.top=24，标题画在屏幕第 26 行，
                # 条目0「模型A」在第 27 行 —— 即条目 i 实际落在 top+3+i。
                # 原来写 top+1+i，整整高 2 行，于是点低处的条目命中的是上方那个。
                # 这个 +3 由 popup_lines 的贴屏偏移（frame 0-based、top 1-based）
                # 与标题行共同决定，改任一侧都要同步这里。
                y = int(geo["top"]) + 3 + i
                hm.add(int(geo["left"]), y,
                       int(geo["left"]) + int(geo["w"]) - 1, y,
                       "popup_item", str(idx))
    except Exception:                                    # noqa: BLE001
        pass
    return hm


def focusable_buttons(st, w):
    """composer 状态行上可键盘聚焦的按钮，按 ←→ 顺序返回。

    [2026-10-21 用户反馈「只有右边三个能选中」] 以前焦点循环只有右侧 4 个
    文字按钮（QUICK_BUTTONS），左侧的 模式/预设/思考/模型/权限 明明可点却
    进不了键盘焦点。现在 meta 段（宽度裁剪后实际可见的）+ quick 按钮统一
    成一个循环；渲染高亮与 Enter 分发都用这份列表。
    """
    try:
        status = composer_status_layout(st, w)
        meta = [("meta", str(a))
                for _fitted, spans, _used in status["meta"]
                for a, _x0, _x1 in spans if a]
        quick = [("quick", a) for _t, spans, _s in status["buttons"]
                 for _l, a, _x0, _x1 in spans]
    except Exception:                                    # noqa: BLE001
        meta = []
        quick = [("quick", a) for _t, spans, _s in quick_button_layout(w)
                 for _l, a, _x0, _x1 in spans]
    return meta + quick


def plan_click_hit(st, cols, rows, x, y):
    """点击计划面板按钮 → "approve"/"reject"；没点中 None。"""
    try:
        bc = body_cols(st, cols)
        w = content_width(bc)
        m = _margin(bc, w)
        comp = composer_layout(st, bc)
        panel, spans, btn_idx = plan_panel(st, w)
        ask_h, _plan_h, exec_h = _panel_rows(st, w)
        conv_h = _conv_h(st, comp, rows, len(panel), ask_h, exec_h)
        btn_y = conv_h + exec_h + btn_idx + 1
        if int(y) != btn_y:
            return None
        rel = int(x) - m - 1
        for act, _i, x0, x1 in spans:
            if x0 <= rel <= x1:
                return act
    except Exception:                                    # noqa: BLE001
        return None
    return None


def ask_click_hit(st, cols, rows, x, y):
    """点击底部提问按钮 → 返回该按钮**要提交的答案**；没点中返回 None。

    取值走 `tui_panelview.ask_value`：内置「跳过此问」（末位按钮）→ 空答案，
    服务端选项原样返回（含服务端自己的「跳过」）。
    """
    try:
        bc = body_cols(st, cols)
        w = content_width(bc)
        m = _margin(bc, w)
        comp = composer_layout(st, bc)
        panel, spans, btn_idx = ask_panel(st, w)
        ask_h, plan_h, exec_h = _panel_rows(st, w)
        conv_h = _conv_h(st, comp, rows, ask_h, plan_h, exec_h)
        btn_y = conv_h + exec_h + plan_h + btn_idx + 1
        if int(y) != btn_y:
            return None
        rel = int(x) - m - 1
        for label, _i, x0, x1 in spans:
            if x0 <= rel <= x1:
                # [2026-11-08 B-04/R3] 鼠标路径也走唯一取值口径：内置「跳过此问」
                # （`ask_labels` 末位）→ 空答案，服务端选项（含它自己的「跳过」）
                # 原样回传。不要再按固定文案比字符串。
                return ask_value(getattr(st, "ask", None) or {}, label)
    except Exception:                                    # noqa: BLE001
        return None
    return None


def composer_cursor(st, cols, rows):
    """输入框光标（1-based）：对话态在底部 composer；空态在居中首页的输入框里。"""
    if not st.msgs:
        geo = _home_geometry(st, cols, rows)
        comp = geo["comp"]
        row = max(1, geo["top"] + geo["comp_idx"] + comp["pad_top"]
                  + comp["line"] + 1)
        col = max(1, geo["pad"] + comp["m"] + 2 + comp["col"] + 1)
        return (row, col)
    comp = composer_layout(st, body_cols(st, cols))
    row = max(1, int(rows) - composer_block_h(st, comp) + comp["pad_top"]
              + comp["line"])
    col = max(1, comp["m"] + 2 + comp["col"] + 1)
    return (row, col)


def dialog_filter_row(dlg, st, cols, rows):
    """筛选行（`❯ 输入筛选…`）的屏幕矩形 (x0, y0, x1, y1)，1-based。

    鼠标点这里应该是「聚焦搜索框」，不能当成选中条目。
    """
    try:
        kind = str((dlg or {}).get("kind") or "")
        if kind not in FILTER_KINDS:
            return None
        # palette/commands 是贴输入框的内联列表，没有独立筛选行（输入框本身就是）
        if kind in ("palette", "commands"):
            return None
        cols = max(40, int(cols))
        rows = max(12, int(rows))
        bw = dialog_panel_width(cols)
        h = rows - 1
        nrows = min(len(dlg.get("items") or []) + 6, h)
        left = max(0, (cols - bw) // 2)
        top = max(0, (h - nrows) // 2)
        # 平铺面板：标题（top）→ 筛选行（top+1，0-based）= 屏幕行 top+2
        y0 = top + 2
        return left + 1, y0, left + bw, y0
    except Exception:                                    # noqa: BLE001
        return None


def dialog_click_index(dlg, st, cols, rows, x, y):
    """鼠标点击对话框 → 命中的条目下标（None = 没点中/点在外面）。

    渲染与命中使用同一套几何公式（`_dialog_lines` / `overlay_dialog` / `palette_lines`），
    不再只是键盘可用、鼠标点了没反应。
    """
    try:
        items = list(dlg.get("items") or [])
        if not items:
            return None
        cols = max(40, int(cols))
        rows = max(12, int(rows))
        x, y = int(x), int(y)
        kind = str(dlg.get("kind") or "")
        sel = int(dlg.get("sel") or 0)
        title = str(dlg.get("title") or "")

        def _start(visible):
            return _scroll_start(dlg, visible, len(items))

        if kind == "palette":
            comp = composer_layout(st, cols)
            conv_h = _conv_h(st, comp, rows)
            n = max(2, min(len(items), max(2, conv_h - 4)))
            i = y - 1 - (conv_h - n)
            if 0 <= i < n:
                return _start(n) + i
            return None

        if _is_box_kind(dlg):
            # 浮层框：几何与 overlay_dialog 同源，横向还要让出正文左外边距 m
            bc = body_cols(st, cols)
            w = content_width(bc)
            m = _margin(bc, w)
            comp = composer_layout(st, bc)
            ask_h, plan_h, exec_h = _panel_rows(st, w)
            conv_h = _conv_h(st, comp, rows, ask_h, plan_h, exec_h)
            home = not (getattr(st, "msgs", None) or ask_h or plan_h
                        or exec_h)
            left, top, W, H = _overlay_geometry(dlg, w,
                                                (rows - 1) if home
                                                else conv_h)
            if not (left <= x - m <= left + W - 1):
                return None
            # y 是 1-based 屏幕行；top 是 0-based 框顶偏移。
            # 浮层版式：顶边框 → 空行/分隔 → 条目 → 提示 → 底边框，
            # 所以第一条目在 top+2（0-based），即 1-based y=top+3；
            # r=1 对应第一条目 → r = y - top - 2。
            r = int(y) - top - 2
            # H = 顶框 + 空行 + 条目 + 提示行 + 底框；条目数 = H - 4
            visible = max(1, H - 4)
            if not (1 <= r <= visible):
                return None
            # [2026-11-08 B-01] 窗口内行号超出条目数 = 该行渲染成空白（
            # `dialog_box_lines` 对 idx>=len 的行填空串）：不许向最后一条 clamp，
            # 否则点空白 = 执行最后一项。
            idx = _start(visible) + (r - 1)
            if idx >= len(items):
                return None
            return idx

        h = rows - 1
        grid = dialog_is_grid(kind, cols)
        # [2026-11-08 B-03] 面板宽必须读唯一出口 `dialog_panel_width()`：
        # 这里原先自算一套（漏了 0.94 一档），命中框比渲染框宽 2~8 列，点面板
        # 左右 canvas 边距也会命中条目。
        bw = dialog_panel_width(cols)
        nrows = min(len(items) + 6, h)
        left = max(0, (cols - bw) // 2)
        top = max(0, (h - nrows) // 2)
        # [2026-11-08 B-03] 横向范围也按渲染框算：`_frame_row` 是
        # `" "*left + " " + body(bw-4) + " "`，即面板实际占 left+1 .. left+bw-2；
        # 原先右界写到 left+bw-1（多 1 列 canvas）。
        if not (left + 1 <= x <= left + bw - 2):
            return None
        r = y - 1 - top
        filtered = kind in FILTER_KINDS
        body_start = 3 if filtered else 1
        visible = max(1, nrows - 5)
        if not (body_start <= r < body_start + visible):
            return None
        i = r - body_start
        if grid:
            body_w = max(10, bw - 4)
            ncols = 3 if int(cols) >= 150 else 2
            cell_w = max(18, body_w // ncols)
            rows_per_col = max(1, (len(items) + ncols - 1) // ncols)
            col = max(0, min(ncols - 1, (x - (left + 1)) // cell_w))
            # 与 _dialog_lines 同一行窗口（按行滚，不沿条目索引推）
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
            idx = col * rows_per_col + (r0 + i)
            # [2026-11-08 B-01] `_dlg_grid_lines` 只画
            # `shown_rows = min(rows_per_col, visible)` 行；窗口里多出来的空白行
            # 不许换算成条目（旧实现会映射到下一列/下一项）。
            shown_rows = min(rows_per_col, visible)
            if i >= shown_rows:
                return None
            if idx >= len(items):
                return None
            return idx
        # [2026-11-08 B-01] 同上：`_dlg_plain_lines` 只画 items[start:start+visible]，
        # 窗口内剩余行是空白行；超出条目数必须返回 None，不能 clamp 到最后一页。
        idx = _start(visible) + i
        if idx >= len(items):
            return None
        return idx
    except Exception:                                        # noqa: BLE001
        return None


def dialog_outer_rect(dlg, st, cols, rows):
    """非全屏弹窗的外接矩形 (x0,y0,x1,y1)；全屏对话框返回 None。

    渲染与命中同源：浮层用 `_overlay_geometry`，内联命令面板贴在
    对话区最后 n 行。点击落在矩形外 = 关闭弹窗（用户要求的交互）。
    """
    try:
        kind = str((dlg or {}).get("kind") or "")
        bc = body_cols(st, cols)
        w = content_width(bc)
        m = _margin(bc, w)
        comp = composer_layout(st, bc)
        ask_h, plan_h, exec_h = _panel_rows(st, w)
        conv_h = _conv_h(st, comp, rows, ask_h, plan_h, exec_h)
        if kind in ("palette", "commands"):
            # 首页（无对话）时面板由首页版式摆位，几何不同 —— 这里不猜，
            # 返回 None 表示"不做点外部关闭"，避免把面板内点击误判成外部。
            if not getattr(st, "msgs", None):
                return None
            n = max(2, min(len(dlg.get("items") or []), max(2, conv_h - 4)))
            if kind == "commands":
                n = min(n, 10)
            return (m + 1, conv_h - n + 1, m + w, conv_h)
        if _is_box_kind(dlg):
            left, top, W, H = _overlay_geometry(dlg, w, conv_h)
            return (m + left + 1, top + 1, m + left + W, top + H)
    except Exception:                                    # noqa: BLE001
        return None
    return None


def popup_outer_rect(st, cols, rows):
    """按钮上方小弹窗的外接矩形；没有弹窗返回 None。"""
    try:
        geo = popup_geometry(st, cols, rows)
        if not geo:
            return None
        dlg = st.popup or {}
        items = len(dlg.get("items") or [])
        visible = max(1, min(items, 10, max(1, int(rows) - 6)))
        x0 = int(geo.get("left") or 0)
        y0 = int(geo.get("top") or 0)
        w = int(geo.get("w") or 0)
        return (x0, y0, x0 + max(0, w - 1), y0 + visible + 1)
    except Exception:                                    # noqa: BLE001
        return None


def dialog_item_point(dlg, st, cols, rows, index):
    """对话框第 ``index`` 条目的一个可点击坐标 ``(x, y)``；不命中返回 None。

    存在的理由：测试要「点在某条目上」时，**不许自己抄一份几何公式**去算
    落点（抄一份就会和生产一起漂，两边还各自绿）。这里不重算几何，而是以
    ``dialog_click_index`` 为唯一口径，在外接矩形内扫一遍，返回第一个反查
    等于 ``index`` 的点——落点由命中函数自己认定，构造性保证「点进去就是
    这一条」。
    """
    try:
        index = int(index)
        rect = dialog_outer_rect(dlg, st, cols, rows)
        if rect is None:
            # 全屏对话框（含设置中心）：外接矩形就是整屏。
            rect = (1, 1, int(cols), int(rows))
        x0, y0, x1, y1 = rect
        for y in range(max(1, y0), min(int(rows), y1) + 1):
            for x in range(max(1, x0), min(int(cols), x1) + 1):
                if dialog_click_index(dlg, st, cols, rows, x, y) == index:
                    return (x, y)
        return None
    except Exception:                                    # noqa: BLE001
        return None


def split_click(dlg, st, cols, rows, x, y):
    """设置中心分栏根视图的点击命中 → ("left"|"right", 下标) 或 None。

    左栏（分类短名）命中返回左栏下标（切分类）；右栏（条目）命中返回条目
    下标。几何与渲染 `_dlg_split_lines` 同源，共用 `split_geometry`；
    None = 点在面板外 / 落在空行 / 非分栏面板。
    """
    try:
        if not (dlg and dlg.get("_split")
                and str(dlg.get("kind") or "") == "slash"):
            return None
        cols = max(40, int(cols))
        rows = max(12, int(rows))
        x, y = int(x), int(y)
        items = list(dlg.get("items") or [])
        from .tui_dlgview import split_geometry
        _l, _t, _bw, _lw, _rw, _rows = split_geometry(dlg, cols, rows - 1)
        if not (_l + 1 <= x <= _l + _bw):
            return None
        r = y - 1 - _t
        body_start = 3 if str(dlg.get("kind") or "") in FILTER_KINDS else 1
        visible = max(1, _rows - 5)
        if not (body_start <= r < body_start + visible):
            return None
        i = r - body_start
        rel = x - _l - 1
        if rel < _lw:
            groups = list(dlg.get("_split_groups") or [])
            if groups and 0 <= i < len(groups):
                return ("left", i)
            return None
        # 右栏：条目（与 _dlg_plain_lines 同一滚动窗口）
        if not items:
            return None
        start = _scroll_start(dlg, visible, len(items))
        # [2026-11-08 B-01] 同 `dialog_click_index`：空白行（超出条目数的行）不命中，
        # 不许 clamp 到最后一页。
        idx = start + i
        if idx >= len(items):
            return None
        return ("right", idx)
    except Exception:                                    # noqa: BLE001
        return None


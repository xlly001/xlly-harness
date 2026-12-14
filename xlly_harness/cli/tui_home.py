# -*- coding: utf-8 -*-
"""[2026-10-27 第二十六刀] TUI 渲染层：空态首页（字标 / 居中输入框 / 快捷键 / Tip）。

从 `tui_app.py` 整段下沉。首页几何（`_home_geometry`）同时被渲染、光标定位与
鼠标命中读取：输入框在正文区居中，下方与对话态一样锚定 composer + footer。
"""
from __future__ import annotations

from . import ui_spec as U
from .tui_text import _center, _dw, _p
from .tui_layout import body_cols
from .tui_composer_view import (
    content_width, composer_block_h, composer_layout, composer_lines,
)
from .tui_dlgview import palette_lines
from .tui_i18n import t as _t


def _wordmark_lines(w):
    lines = []
    try:
        from . import logo as _logo
        pref = _logo.get_preferred()
        try:
            rows = _logo.art_lines(pref)[:6]
        except Exception:                                # noqa: BLE001
            rows = []
        if rows:
            # 保留 ASCII 字标内部的相对缩进：只去掉整块公共左边距，再整体居中。
            # （以前逐行 _center，把字标每行单独居中，logo 就歪了。）
            bw = max(_dw(ln) for ln in rows)
            if bw > max(8, int(w) - 2):
                lines.append(_center(_p("XLLY", "block.assistant",
                                        bold=True), w))
            else:
                left = max(0, (int(w) - bw) // 2)
                plain = [" " * left + ln for ln in rows]
                try:
                    painted = _logo._paint("\n".join(plain),
                                           _logo._LOGO_STOPS).splitlines()
                except Exception:                        # noqa: BLE001
                    painted = plain
                lines.extend(painted)
        else:
            lines.append(_center(_p("XLLY", "block.assistant", bold=True), w))
    except Exception:                                        # noqa: BLE001
        lines.append(_center(_p("XLLY", "block.assistant", bold=True), w))
    return lines


def _home_block(w, comp_rows, box_right=None):
    """首页：字标 → 输入框（居中）→ 快捷键行 → Tip。返回 (行, 输入框首行下标)。"""
    lines = _wordmark_lines(w)
    lines.append("")
    idx = len(lines)
    lines.extend(comp_rows)
    hints = _t("home.hint_keys")
    right = box_right if box_right else w - 2
    lines.append(" " * max(0, right - _dw(hints)) + _p(hints, "text.faint"))
    lines.append("")
    tip = _p("◈ ", "warn") + _p(_t("home.tip"), "text.dim")
    lines.append(_center(tip, w))
    return lines, idx


def _home_geometry(st, cols, rows):
    """空态首页几何：字标 + 居中窄输入框 + 快捷键 + Tip，垂直居中。"""
    bc = body_cols(st, cols)
    w = content_width(bc)
    box_w = min(w, max(32, int(w * 0.72)))
    comp = composer_layout(st, box_w)          # 局部坐标系：m=0
    block_h = composer_block_h(st, comp)       # 输入行 + 折行按钮行 + 状态行
    dlg = st.dialog
    if dlg and dlg.get("kind") in ("palette", "slash", "commands"):
        comp_rows = composer_lines(st, box_w, comp,
                                   text_override="/" + str(dlg.get("filter") or ""),
                                   with_buttons=True)
    else:
        comp_rows = composer_lines(st, box_w, comp, with_buttons=True)
    pad = max(0, (w - box_w) // 2)
    comp_rows = [" " * pad + r + " " * max(0, w - pad - _dw(r))
                 for r in comp_rows]
    lines, idx = _home_block(w, comp_rows, box_right=pad + box_w)
    # [2026-10-19] 首页（还没发过消息）也要能看到菜单：插在输入框上方。
    # [2026-10-21] 只剩「palette」这一类（现在只有 mock 用它）；真正的 `/`
    # 命令面板与 Ctrl+P 设置中心都走整屏 `_dialog_lines`（前者 163 条、
    # 后者 34 条，内联列表塞不下，也没地方放计数和提示行）。
    if dlg and dlg.get("kind") in ("palette", "slash", "commands"):
        n = max(2, min(len(dlg.get("items") or []), 8))
        if dlg.get("kind") == "commands":
            n = min(n, 8)
        pal = palette_lines(dlg, w, n)
        lines = lines[:idx] + pal + lines[idx:]
        idx += n
        limit = max(1, rows - block_h - 1) + block_h
        if len(lines) > limit:
            drop = len(lines) - limit
            lines = lines[drop:]
            idx = max(0, idx - drop)
    conv_h = max(1, rows - block_h - 1)
    area = conv_h + block_h
    top = max(0, (area - len(lines)) // 2)
    return {"top": top, "lines": lines, "comp_idx": idx, "comp": comp,
            "pad": pad}

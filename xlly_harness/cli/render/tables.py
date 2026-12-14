# -*- coding: utf-8 -*-
"""管道表格：解析、栅格排版、窄终端降级。

从 ``cli.body_render`` 原样下沉（2026-11-09 按职责拆分，行为逐字节不变）。
"""
from __future__ import annotations

from .. import ui_spec as U
from ..tui_i18n import t
from .blocks import _is_sep_row, _split_cells
from .inline import _plain_spans, inline_spans, render_spans
from .wrap import wrap_spans


def _table_confirmed(lines):
    """GFM 表格必须以「表头行 + 分隔行」开头。"""
    return len(lines) >= 2 and _is_sep_row(_split_cells(lines[1]))


def _parse_table(lines):
    """把 markdown 管道表行解析成等长单元格行（跳过 |---| 分隔行）。

    [2026-11-07 修·「表格渲染失败」] 顺带把分隔行里的对齐标记解析出来：
    ``:--`` 左 / ``:-:`` 中 / ``--:`` 右。旧实现把整行分隔行丢掉，对齐信息
    一并丢失，所有列只能左对齐。返回 ``(rows, aligns)``。
    """
    rows, aligns = [], None
    for ln in lines:
        cells = _split_cells(ln)
        if _is_sep_row(cells):
            if aligns is None:
                aligns = [_cell_align(c) for c in cells]
            continue
        rows.append(cells)
    if not rows:
        return [], []
    ncol = max(len(r) for r in rows)
    rows = [r + [""] * (ncol - len(r)) for r in rows]
    aligns = list(aligns or []) + ["left"] * ncol
    return rows, aligns[:ncol]


def _cell_align(cell):
    """`:--` 左 / `:-:` 中 / `--:` 右；没有冒号的一律左对齐。"""
    c = (cell or "").strip()
    if c.startswith(":") and c.endswith(":"):
        return "center"
    if c.endswith(":"):
        return "right"
    return "left"


#: 表格单列的最小宽度：3 列刚好放下 1 个汉字（2 列）+ 1 个半角字符；再窄
#: 就无法保证「一格至少一个字」，只能整体降级成按行展开的卡片。
_TABLE_MIN_COL = 3


def _cell_rows(cell, width, role, bold):
    """表格单元格 -> 若干折行串（每行显示宽度 ≤ width，不丢字）。

    含 ANSI 的单元格走 `U.split_visible`：它按 token 切，不会把
    ``\\x1b[38;2;…m`` 从中间劈开，续行还会继承仍在生效的 SGR。
    无 ANSI 的走 `wrap_spans`，享受标点/词边界软断行。

    [2026-11-08 修·单元格内换行] 表体数据可能自带 ``\\n``（`data_table`
    的单元格就是模型给的原始字符串，Markdown 管道表则天然按行拆开）。
    旧实现把 ``\\n`` 当普通字符塞进同一行：终端上物理换行把表格劈成两半、
    后续列全部错位。这里把显式换行当作**单元格内的物理换行**处理
    （逐段各自折行，再纵向堆叠）。
    """
    raw = str(cell).replace("\r\n", "\n").replace("\r", "\n")
    out_rows = []
    for seg in raw.split("\n"):
        spans = inline_spans(seg)
        if "\x1b" in seg:
            parts = U.split_visible(
                render_spans(spans, base=role, base_bold=bold), width)
        else:
            parts = [render_spans(sp, base=role, base_bold=bold)
                     for sp in wrap_spans(spans, width)]
        for part in parts or [""]:
            out_rows.extend(U.split_visible(part, width))
    return out_rows or [""]


def render_table(rows, cols, aligns=None):
    """把已解析的表格行渲染成内行（含 2 列缩进、不含正文轨道）。

    [v1.1] 从 BodyStream 方法抽出来：富文本块（styled_output 的 table）
    也走同一套排版/降级，避免两套表格实现。

    [2026-11-07 修·「表格渲染失败」] 旧实现只有两条路：够宽就画栅格；
    列宽收到 8 列还超宽就整体 `_kv_table` 用 ` · ` 拼成一行。中文表格必然
    超宽，于是用户只看到一串扁平行（观感就是「表格没渲染」）。现在分三段：

        ① 自然宽度放得下       -> 正常栅格
        ② 收列宽（先收到 8 列，再收到最小 3 列）后放得下 -> 栅格 + 单元格内
           按显示宽度折行，多物理行，列对齐不变
        ③ 每列都压到 3 列仍超宽 -> 才降级卡片，且**先打一行显式说明**

    宽度口径：所有列宽、折行、补齐一律走 ``U.dw``（中文双宽、ANSI 零宽、
    组合字符零宽），保证每一条输出行的显示宽度严格相等。
    """
    if not rows:
        return []
    ncol = max(len(r) for r in rows)
    rows = [r + [""] * (ncol - len(r)) for r in rows]
    aligns = list(aligns or []) + ["left"] * ncol
    aligns = aligns[:ncol]
    widths = [max(_TABLE_MIN_COL,
                  max(U.dw(_plain_spans(inline_spans(c)))
                      for c in (r[i] for r in rows)))
              for i in range(ncol)]
    ind = " " * U.INDENT
    avail = max(8, int(cols) - U.RAIL_W - U.INDENT)

    def natural(ws):
        return U.dw(ind) + sum(w + 2 for w in ws) + (ncol - 1) + 2

    base_widths = list(widths)

    def _floor(i, cap):
        return max(_TABLE_MIN_COL, min(base_widths[i], cap))

    # 两段收缩：先收到观感合适的 8 列；仍放不下再收到最小 3 列（留给折行）。
    budget = sum(base_widths) + ncol + 8
    for cap in (8, _TABLE_MIN_COL):
        guard = 0
        while natural(widths) > avail and guard < budget:
            cand = [i for i in range(ncol) if widths[i] > _floor(i, cap)]
            if not cand:
                break
            i = max(cand, key=lambda k: widths[k])
            widths[i] -= 1
            guard += 1
        if natural(widths) <= avail:
            break

    if natural(widths) > avail:
        # 最后手段：显式标注后再按行展开（静默拍平 = 用户看到的「没渲染」）。
        return _kv_table(rows, cols, notice=t("table.overflow_fallback"))

    def border(left, mid, right):
        body = mid.join(U.paint(U.glyph("tbl_h") * (w + 2), "table.border")
                        for w in widths)
        return (ind + U.paint(left, "table.border") + body
                + U.paint(right, "table.border"))

    def _pad_cell(text, width, align):
        gap = max(0, width - U.dw(text))
        if align == "right":
            return " " * gap + text
        if align == "center":
            left = gap // 2
            return " " * left + text + " " * (gap - left)
        return text + " " * gap

    def row_block(cells, head=False):
        role = "table.header" if head else "text"
        per_cell = [_cell_rows(cells[i], widths[i], role, head)
                    for i in range(ncol)]
        height = max(len(x) for x in per_cell)
        sep = U.paint(U.glyph("tbl_v"), "table.border")
        lines = []
        for k in range(height):
            bits = []
            for i in range(ncol):
                seg = per_cell[i][k] if k < len(per_cell[i]) else ""
                bits.append(" " + _pad_cell(seg, widths[i], aligns[i]) + " ")
            lines.append(ind + sep + sep.join(bits) + sep)
        return lines

    out = [border(U.glyph("tbl_tl"), U.glyph("tbl_t"), U.glyph("tbl_tr"))]
    out.extend(row_block(rows[0], head=True))
    out.append(border(U.glyph("tbl_l"), U.glyph("tbl_x"), U.glyph("tbl_r")))
    for r in rows[1:]:
        out.extend(row_block(r))
    out.append(border(U.glyph("tbl_bl"), U.glyph("tbl_b"),
                      U.glyph("tbl_br")))
    return out


def _kv_table(rows, cols, notice=None):
    """窄终端降级：表格 -> 键值对（不挤压变形，信息不丢）。

    [2026-11-07] 这是**最后手段**，只有「每列压到 3 列仍放不下」才会走到。
    走这里必须先打一行 ``notice`` 显式说明——静默拍平正是上一版被用户
    认成「表格渲染失败」的原因。
    """
    head = rows[0]
    out = []
    ind = " " * U.INDENT
    inner_avail = max(8, int(cols) - U.RAIL_W - U.INDENT)
    sep = U.glyph("kv")
    if notice:
        for seg in wrap_spans([(str(notice), "text.dim", None)],
                              max(4, inner_avail - 2)):
            out.append(ind + U.paint(sep, "table.border") + " "
                       + render_spans(seg))
    for r in rows[1:]:
        key = r[0]
        for i in range(1, len(head)):
            name = head[i] or t("table.column_n", n=i + 1)
            value = r[i] if i < len(r) else ""
            line = "%s %s %s %s %s" % (key, sep, name, sep, value)
            for seg in wrap_spans([(line, "text", None)],
                                 max(4, inner_avail - 2)):
                out.append(ind + U.paint(sep, "table.border") + " "
                           + render_spans(seg))
    return out

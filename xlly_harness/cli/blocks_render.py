# -*- coding: utf-8 -*-
"""富文本块渲染（CLI 输出规范 v1.1 §5.7 / §6.3）。

背景
----
`styled_output` / `render` / `data_table` 三个工具产出的是一组结构化块
（banner / table / callout / kv …）。此前 CLI 直接把 `rich.render_rich()`
的旧输出原样打印：白字、`████` 大帽、无正文轨道——用户看到的就是
「旧的长条」。本模块把这些块接到 v1.1 规范上：

  · 每行带正文轨道 `▌`，与正文/思考/工具卡同一条视觉轨道；
  · banner 不再画 `████` 大帽，改成「▍标题 + 副标题 + 分隔线」；
  · table 复用 `body_render.render_table`（同一套列宽/降级）；
  · callout / box / card 用圆角框 + 语义色，不再整片白；
  · 未专门实现的块走 `rich.render_block` 兜底：重映射旧 ANSI 到规范角色、
    加轨道、按可见宽度折行（不至于退化成白字长条）。
"""
from __future__ import annotations

import re

from . import body_render as BR
from . import code_block as CB
from . import ui_spec as U

INDENT = "  "


# ── 基础行工具 ──────────────────────────────────────────────
def _rail():
    return U.paint(U.glyph("rail"), "rail")


def _row(content=""):
    return _rail() + (" " + content if content else "")


def _blank():
    return _rail()


def _fit(line, cols):
    return line if U.dw(line) <= cols else U.trunc(line, cols)


def _wrap_styled(text, width, base="text", bold=False, merge_limit=None):
    width = max(4, width)
    merge_limit = max(width, int(merge_limit or width))
    spans = BR.inline_spans(str(text))
    rows = [BR.render_spans(r, base=base, base_bold=bold)
            for r in BR.wrap_spans(spans, width)]
    # 软折行偶尔会把一个孤零零的标点甩到下一行（避头尾副作用）：
    # 若这一行只剩标点、且并回上一行仍不超宽，就并回去，避免"单独一个逗号"。
    merged = []
    punct_only = "，。；：、！？,.;:!?）】」』"
    for seg in rows:
        plain = U.plain(seg).strip()
        if (merged and plain and all(ch in punct_only for ch in plain)
                and U.dw(merged[-1]) + U.dw(seg) <= merge_limit):
            merged[-1] = merged[-1] + seg
        else:
            merged.append(seg)
    return merged


def _para(text, width, base="text", indent=INDENT, bold=False):
    out = []
    # width = 正文轨道之后的可用宽度（含 indent）；merge_limit 用整行预算，
    # 允许把孤立的标点并回上一行（不会越过终端宽度）。
    for seg in _wrap_styled(text, max(4, width - U.dw(indent)), base, bold,
                            merge_limit=max(4, width)):
        out.append(_row(indent + seg))
    return out


def _role(name, default="info"):
    m = {
        "info": "info", "cyan": "info", "blue": "info",
        "ok": "ok", "green": "ok", "success": "ok",
        "warn": "warn", "yellow": "warn", "orange": "warn",
        "error": "error", "red": "error", "danger": "error",
        "accent": "accent", "purple": "accent", "magenta": "accent",
        "muted": "text.dim", "gray": "text.dim", "grey": "text.dim",
        "gold": "warn", "white": "text", "text": "text",
    }
    return m.get(str(name or "").strip().lower(), default)


def _items(b):
    items = b.get("items") or b.get("rows") or []
    return items if isinstance(items, (list, tuple)) else [items]


def _text_of(b):
    return str(b.get("text") or b.get("content") or "")


# ── 逐块渲染 ────────────────────────────────────────────────
def _banner(b, cols):
    inner = cols - U.RAIL_W
    title = _text_of(b) or "报告"
    out = [_row(U.paint(U.glyph("heading"), "heading1") + " "
                + U.style(title, "heading1", bold=True))]
    sub = str(b.get("subtitle") or "").strip()
    if sub:
        out.extend(_para(sub, inner, "text.dim"))
    out.append(_row(U.paint(U.glyph("horiz") * min(max(8, inner - 2), 64),
                            "hud.line")))
    return out


def _title(b, cols, level=1):
    role = "heading1" if level == 1 else ("heading2" if level == 2 else "heading3")
    text = str(b.get("title") or b.get("text") or b.get("content") or "").strip()
    if not text:
        return []
    return [_row(U.paint(U.glyph("heading"), role) + " "
                + U.style(text, role, bold=True))]


def _section(b, cols):
    out = _title(b, cols, 2)
    sub = str(b.get("subtitle") or "").strip()
    if sub:
        out.extend(_para(sub, cols - U.RAIL_W, "text.dim"))
    return out


def _text_block(b, cols, base="text"):
    inner = cols - U.RAIL_W
    text = _text_of(b)
    if not text.strip():
        return []
    out = []
    for part in text.split("\n"):
        if not part.strip():
            out.append(_blank())
        else:
            out.extend(_para(part, inner, base))
    return out


def _note(b, cols):
    inner = cols - U.RAIL_W
    return [_row(INDENT + U.paint(U.glyph("kv"), "text.faint") + " " + seg)
            for seg in _wrap_styled(_text_of(b), inner - 2, "text.dim")]


def _quote(b, cols):
    inner = cols - U.RAIL_W
    return [_row(U.paint(U.glyph("quote"), "quote") + " " + seg)
            for seg in _wrap_styled(_text_of(b), inner - 2, "text.dim")]


def _state(b, cols, role, glyph_name):
    inner = cols - U.RAIL_W
    head = U.paint(U.glyph(glyph_name), role) + " " + U.style(
        _text_of(b), role)
    out = [_row(head)]
    extra = str(b.get("detail") or "").strip()
    if extra:
        out.extend(_para(extra, inner, "text.dim", INDENT))
    return out


def _colored(b, cols):
    role = _role(b.get("color"), "text")
    return _text_block(b, cols, role)


def _list(b, cols, numbered=False):
    inner = cols - U.RAIL_W
    out = []
    for i, it in enumerate(_items(b), 1):
        text = it.get("text", "") if isinstance(it, dict) else str(it)
        if numbered:
            head = U.paint("%d." % i, "bullet", bold=True)
        else:
            head = U.paint(U.glyph("bullet"), "bullet")
        hw = U.dw(head) + 1
        segs = _wrap_styled(text, inner - U.dw(INDENT) - hw, "text")
        if not segs:
            continue
        out.append(_row(INDENT + head + " " + segs[0]))
        for seg in segs[1:]:
            out.append(_row(INDENT + " " * hw + seg))
    return out


def _kv_items(b):
    data = b.get("items") or b.get("pairs") or b.get("data") or []
    if isinstance(data, dict):
        return [(str(k), str(v)) for k, v in data.items()]
    out = []
    if isinstance(data, (list, tuple)):
        for it in data:
            if isinstance(it, dict):
                k = it.get("key", it.get("label", it.get("name", "")))
                v = it.get("value", it.get("text", ""))
                unit = it.get("unit")
                out.append((str(k), str(v) + (str(unit) if unit else "")))
            elif isinstance(it, (list, tuple)) and len(it) >= 2:
                out.append((str(it[0]), str(it[1])))
    return out


def _kv(b, cols):
    inner = cols - U.RAIL_W - U.INDENT
    items = _kv_items(b)
    if not items:
        return _text_block(b, cols)
    kw = max(U.dw(k) for k, _ in items)
    kw = min(kw, max(8, inner // 3))
    out = []
    for k, v in items:
        # [fix] ljust 按字符数补，CJK 键会少补 2 列；按显示宽度补
        pad = " " * max(0, kw - U.dw(k))
        head = U.paint(k, "hud.key") + pad + "  "
        segs = _wrap_styled(v, max(4, inner - kw - 2), "text")
        out.append(_row(INDENT + head + (segs[0] if segs else "")))
        for seg in segs[1:]:
            out.append(_row(INDENT + " " * (kw + 2) + seg))
    return out


def _table(b, cols):
    headers = b.get("headers") or b.get("columns") or []
    rows = b.get("rows") or []
    if not rows and isinstance(b.get("items"), list):
        rows = b.get("items")
    out_rows = []
    if rows and isinstance(rows[0], dict):
        keys = [str(c.get("key") if isinstance(c, dict) else c) for c in headers] \
            if headers else list(rows[0].keys())
        labels = [str(c.get("label") if isinstance(c, dict) else c) for c in headers] \
            if headers else keys
        out_rows.append(labels)
        for r in rows:
            out_rows.append([str(r.get(k, "")) for k in keys])
    else:
        if headers:
            out_rows.append([str(c.get("label") if isinstance(c, dict) else c)
                             for c in headers])
        for r in rows:
            if isinstance(r, (list, tuple)):
                out_rows.append([str(x) for x in r])
            else:
                out_rows.append([str(r)])
    if not out_rows:
        return []
    # [2026-11-08 三界面一致] 对齐信息（`data_table` 的 align / 数字列自动右对齐）
    # 由 `tools.dataviz.present` 给出；不传就仍是全左对齐，旧块行为不变。
    aligns = b.get("aligns") or None
    return [_row(x) for x in BR.render_table(out_rows, cols, aligns)]


def _stat_group(b, cols):
    inner = cols - U.RAIL_W - U.INDENT
    items = _items(b)
    bits = []
    for it in items:
        if isinstance(it, dict):
            label = str(it.get("label") or it.get("name") or "")
            value = str(it.get("value") or "")
            unit = str(it.get("unit") or "")
            if unit and not unit.startswith((" ", "%", "℃")):
                unit = " " + unit
            bits.append(U.paint(label, "text.dim") + " "
                        + U.style(value + unit, "text.strong", bold=True))
        else:
            bits.append(U.style(str(it), "text"))
    sep = U.paint("   ", "text.faint")
    # 按可见宽度贪心装行（每项前用 · 分隔）
    out, cur = [], ""
    for bit in bits:
        piece = (U.paint(U.glyph("kv"), "text.faint") + " " + bit) if not cur else bit
        cand = (cur + sep + piece) if cur else (INDENT + piece)
        if U.dw(cand) > U.RAIL_W + inner:
            out.append(_row(cur))
            cur = INDENT + U.paint(U.glyph("kv"), "text.faint") + " " + bit
        else:
            cur = cand
    if cur:
        out.append(_row(cur))
    return out


def _metric(b, cols):
    label = str(b.get("label") or b.get("title") or "")
    value = str(b.get("value") or "")
    unit = str(b.get("unit") or "")
    if unit and not unit.startswith((" ", "%", "℃")):
        unit = " " + unit
    line = (U.paint(label, "text.dim") + "  "
            + U.style(value + unit, "text.strong", bold=True))
    return [_row(INDENT + line)]


def _progress(b, cols):
    inner = cols - U.RAIL_W - U.INDENT
    label = str(b.get("label") or b.get("title") or "")
    try:
        val = float(b.get("value") or 0)
        tot = float(b.get("max") or b.get("total") or 100) or 100
        ratio = max(0.0, min(1.0, val / tot))
    except (TypeError, ValueError):
        ratio = 0.0
    bw = max(8, min(24, inner - U.dw(label) - 8))
    filled = int(round(ratio * bw))
    bar = (U.paint("\u2588" * filled, "ok")
           + U.paint("\u2591" * (bw - filled), "text.faint"))
    pct = U.style("%.0f%%" % (ratio * 100), "text.strong", bold=True)
    return [_row(INDENT + (U.paint(label, "text.dim") + " " if label else "")
                 + bar + " " + pct)]


def _steps(b, cols):
    inner = cols - U.RAIL_W - U.INDENT
    out = []
    for i, it in enumerate(_items(b), 1):
        if isinstance(it, dict):
            text = str(it.get("text") or it.get("title") or "")
            done = bool(it.get("done"))
            cur = bool(it.get("current") or it.get("active"))
        else:
            text, done, cur = str(it), False, False
        if done:
            mark = U.paint(U.glyph("ok"), "ok")
        elif cur:
            mark = U.paint(U.glyph("arrow"), "info")
        else:
            mark = U.paint("o", "text.faint")
        segs = _wrap_styled(text, inner - 2, "text")
        out.append(_row(INDENT + mark + " " + segs[0]))
        for seg in segs[1:]:
            out.append(_row(INDENT + "  " + seg))
    return out


def _badges(b, cols):
    inner = cols - U.RAIL_W - U.INDENT
    out, cur = [], ""
    for it in _items(b):
        if isinstance(it, dict):
            label = str(it.get("text") or it.get("label") or "")
            role = _role(it.get("color"), "info")
        else:
            label, role = str(it), "info"
        chip = U.paint("[", "text.faint") + U.paint(label, role) + U.paint("]", "text.faint")
        cand = (cur + " " + chip) if cur else (INDENT + chip)
        if U.dw(cand) > U.RAIL_W + inner:
            out.append(_row(cur))
            cur = INDENT + chip
        else:
            cur = cand
    if cur:
        out.append(_row(cur))
    return out


def _callout(b, cols):
    kind = str(b.get("kind") or b.get("type2") or b.get("style") or "").lower()
    role = _role(b.get("color"), "warn")
    if kind in ("info", "note"):
        role = "info"
    elif kind in ("success", "ok"):
        role = "ok"
    elif kind in ("error", "danger"):
        role = "error"
    glyph = {"info": U.glyph("arrow"), "ok": U.glyph("ok"),
             "error": U.glyph("cross"), "warn": U.glyph("warn")}.get(role, U.glyph("warn"))
    inner = cols - U.RAIL_W - U.INDENT
    title = str(b.get("title") or "").strip()
    out = [_row(INDENT + U.paint(glyph, role) + " "
                + U.style(title or _text_of(b), role, bold=bool(title)))]
    if title:
        for part in _text_of(b).split("\n"):
            if part.strip():
                out.extend(_para(part, inner - 2, "text", INDENT + "  "))
    for it in _items(b):
        text = it.get("text", "") if isinstance(it, dict) else str(it)
        if text:
            for seg in _wrap_styled(text, inner - 4, "text"):
                out.append(_row(INDENT + "  " + U.paint(U.glyph("kv"), "text.faint")
                                + " " + seg))
    return out


def _framed(b, cols):
    """box / card / quote_box：圆角框 + 语义色（不再用 ██ 画框）。"""
    title = str(b.get("title") or b.get("header") or "").strip()
    role = _role(b.get("color"), "text.dim")
    content_w = max(12, cols - U.RAIL_W)      # 轨道之后可用的整行宽
    mid_w = max(6, content_w - 4)             # 两角之间的横向宽
    label = (" " + title + " ") if title else ""
    if U.dw(label) > mid_w - 2:
        label = " " + U.trunc(title, max(2, mid_w - 4)) + " "
    fill = max(0, mid_w - U.dw(label))
    out = [_row(INDENT + U.paint(U.glyph("top"), role)
                + (U.paint(label, role, bold=bool(title))
                   + U.paint(U.glyph("horiz") * fill, role) if label
                   else U.paint(U.glyph("horiz") * mid_w, role))
                + U.paint(U.glyph("topright"), role))]
    lines = []
    body = _text_of(b)
    if body.strip():
        for part in body.split("\n"):
            lines.extend(_wrap_styled(part, content_w - 6, "text")
                         if part.strip() else [""])
    for it in _items(b):
        text = it.get("text", "") if isinstance(it, dict) else str(it)
        if str(text).strip():
            lines.extend(_wrap_styled(str(text), content_w - 6, "text"))
    for seg in lines:
        pad = " " * max(0, content_w - 6 - U.dw(seg))
        out.append(_row(INDENT + U.paint(U.glyph("vert"), role) + " "
                        + seg + pad + " " + U.paint(U.glyph("vert"), role)))
    out.append(_row(INDENT + U.paint(U.glyph("bottom"), role)
                    + U.paint(U.glyph("horiz") * mid_w, role)
                    + U.paint(U.glyph("bottomright"), role)))
    return out


def _code(b, cols):
    text = str(b.get("text") or b.get("code") or "")
    lang = str(b.get("lang") or b.get("language") or "")
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    rows = CB.CodeBlock(lang=lang, cols=cols).render(lines)
    return [_row(x) for x in rows if x]


def _diff(b, cols):
    inner = cols - U.RAIL_W
    out = []
    for ln in _text_of(b).split("\n"):
        if ln.startswith("+") and not ln.startswith("+++"):
            role = "ok"
        elif ln.startswith("-") and not ln.startswith("---"):
            role = "error"
        elif ln.startswith("@@"):
            role = "info"
        else:
            role = "text.dim"
        for seg in U.split_visible(U.paint(ln, role), max(8, inner)) if U.dw(ln) > inner else [U.paint(ln, role)]:
            out.append(_row(seg))
    return out


def _timeline(b, cols):
    inner = cols - U.RAIL_W - U.INDENT
    out = []
    for it in _items(b):
        if isinstance(it, dict):
            when = str(it.get("time") or it.get("ts") or "")
            text = str(it.get("text") or it.get("event") or "")
        else:
            when, text = "", str(it)
        head = (U.paint(when, "text.faint") + " ") if when else ""
        segs = _wrap_styled(text, max(4, inner - U.dw(head) - 2), "text")
        out.append(_row(INDENT + head + U.paint(U.glyph("kv"), "text.faint")
                        + " " + (segs[0] if segs else "")))
        for seg in segs[1:]:
            out.append(_row(INDENT + "  " + seg))
    return out


def _hr(b, cols):
    # [2026-10-31 用户反馈「横线看着像虚线」] 原来再截到 48 列，宽屏下只占正文
    # 的 1/3；现在铺满正文可用宽度（右侧留 2 列呼吸），与 body_render 同口径。
    return [_row(U.paint(U.glyph("horiz") * max(8, cols - U.RAIL_W - 2),
                        "hud.line"))]


# ── 兜底：旧 rich 输出重映射 + 加轨道 + 折行 ────────────────
_PALETTE_MAP = [
    ("\x1b[38;5;231m", "text.strong"), ("\x1b[38;5;255m", "text.strong"),
    ("\x1b[97m", "text"),
    ("\x1b[38;5;46m", "ok"), ("\x1b[38;5;114m", "ok"),
    ("\x1b[38;5;120m", "ok"),
    ("\x1b[38;5;196m", "error"), ("\x1b[38;5;203m", "error"),
    ("\x1b[38;5;160m", "error"),
    ("\x1b[38;5;226m", "warn"), ("\x1b[38;5;215m", "warn"),
    ("\x1b[38;5;220m", "warn"),
    ("\x1b[38;5;87m", "info"), ("\x1b[38;5;117m", "info"),
    ("\x1b[38;5;81m", "info"), ("\x1b[38;5;51m", "info"),
    ("\x1b[38;5;33m", "info"),
    ("\x1b[38;5;141m", "accent"), ("\x1b[38;5;135m", "accent"),
    ("\x1b[38;5;99m", "accent"),
    ("\x1b[38;5;244m", "text.dim"), ("\x1b[38;5;240m", "text.dim"),
    ("\x1b[38;5;250m", "text.dim"), ("\x1b[38;5;252m", "text"),
]


def _recolor(line):
    if not U.enabled():
        return U.plain(line)
    for old, role in _PALETTE_MAP:
        seq = U.fg(role)
        if seq and old in line:
            line = line.replace(old, seq)
    return line


def _fallback(b, cols):
    try:
        from . import rich
        txt = rich.render_block(b) if isinstance(b, dict) else ""
    except Exception:
        txt = ""
    if not txt:
        return _text_block({"text": str(b)}, cols, "text.dim")
    inner = cols - U.RAIL_W - 2
    out = []
    for raw in str(txt).split("\n"):
        ln = _recolor(raw)
        if not ln.strip():
            out.append(_blank())
            continue
        segs = U.split_visible(ln, inner) if U.dw(ln) > inner else [ln]
        for seg in segs:
            out.append(_fit(_row(INDENT + seg), cols))
    return out


_RENDERERS = {
    "banner": _banner,
    "title": lambda b, c: _title(b, c, 1),
    "subtitle": lambda b, c: _title(b, c, 3),
    "section": _section,
    "text": _text_block,
    "paragraph": _text_block,
    "note": _note,
    "quote": _quote,
    "success": lambda b, c: _state(b, c, "ok", "ok"),
    "ok": lambda b, c: _state(b, c, "ok", "ok"),
    "warn": lambda b, c: _state(b, c, "warn", "warn"),
    "warning": lambda b, c: _state(b, c, "warn", "warn"),
    "error": lambda b, c: _state(b, c, "error", "cross"),
    "colored": _colored,
    "list": lambda b, c: _list(b, c, False),
    "checklist": lambda b, c: _list(b, c, False),
    "numbered": lambda b, c: _list(b, c, True),
    "kv": _kv,
    "kv_grid": _kv,
    "table": _table,
    "data_table": _table,
    "stat_group": _stat_group,
    "metrics": _stat_group,
    "metric": _metric,
    "progress": _progress,
    "steps": _steps,
    "badges": _badges,
    "callout": _callout,
    "box": _framed,
    "card": _framed,
    "quote_box": _framed,
    "code": _code,
    "diff": _diff,
    "timeline": _timeline,
    "log": lambda b, c: _diff({"text": _text_of(b)}, c),
    "hr": _hr,
    "divider": _hr,
}


def render_block(block, cols=96):
    """渲染单个块（返回已带轨道的整行列表）。"""
    if not isinstance(block, dict):
        return [_row(U.paint("（无效块：%r）" % (block,), "error"))]
    typ = str(block.get("type") or "text").strip().lower()
    fn = _RENDERERS.get(typ)
    try:
        out = fn(block, cols) if fn else _fallback(block, cols)
    except Exception as e:
        out = [_row(U.paint("（块渲染失败：%s）" % type(e).__name__, "error"))]
    return [_fit(x, cols) for x in out if x is not None]


def data_table_blocks(args):
    """`data_table` 入参 → 富文本块（**CLI 与 TUI 共用的结构转换**）。

    转换本身在工具侧 `tools.dataviz.present`（排序 / 数值格式化 / `limit` /
    `summary` 与工具执行同一套），这里只把结果摆成块顺序：
    标题 → 表格 → 截断说明 → 表下说明。

    [2026-11-08 修·三界面一致] 曾由 `turn_render._tool_call_special` 手写一份
    简化转换，导致同一 args 在 CLI（丢 format/limit）与 TUI（摊 JSON）显示成
    不同内容。取不到可展示数据时返回 `None`，调用方退回通用工具卡。
    """
    try:
        from ..tools.dataviz import present
        pres = present(args)
    except Exception:                                    # noqa: BLE001
        return None
    if not pres:
        return None
    blks = []
    if pres["title"]:
        blks.append({"type": "title", "text": pres["title"]})
    blks.append({"type": "table", "headers": pres["headers"],
                 "rows": pres["rows"], "aligns": pres["aligns"]})
    if pres["note"]:
        blks.append({"type": "text", "text": pres["note"]})
    if pres["footer"]:
        blks.append({"type": "text", "text": pres["footer"]})
    return blks


def render_blocks(blocks, cols=96):
    """渲染一组块（块之间空一行；首尾不留空行）。"""
    out = []
    for b in (blocks or []):
        lines = render_block(b, cols)
        if not lines:
            continue
        if out:
            out.append(_blank())
        out.extend(lines)
    while out and out[-1] == _blank():
        out.pop()
    return out
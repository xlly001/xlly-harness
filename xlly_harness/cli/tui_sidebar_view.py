# -*- coding: utf-8 -*-
"""[2026-10-27 第二十六刀] TUI 渲染层：右侧栏正文与右端把手。

从 `tui_app.py` 整段下沉。侧栏结构固定为「标题（固定 2 行）+ 可滚动正文 +
底部状态/版本行（固定）」，正文的**点击命中信息**与渲染行逐行平行
（`_sidebar_rows` 是单一来源，`sidebar_meta` 只是把它拆出命中列）。
"""
from __future__ import annotations

from . import ui_spec as U
from .tui_state import VERSION
from .tui_text import (_box_h, _box_v, _ctx_meter, _dw, _fit, _fill_bg, _p,
                       _wrap_plain)
from .tui_footer_view import footer_line


def _sidebar_rows(st, width):
    """右侧栏的「可滚动正文」：Context + 计划 / 任务 / 队列 / 活动 + 分隔线。

    标题行与版本号不参与滚动（前者固定在顶部，后者钉在底部），所以这里只放
    中间这些区块。返回 [(行文本, 命中信息), ...]：命中信息为 None（标题/分隔线/
    Context），或 (区块名, 完整文本)——行内文本可能被截断，命中信息里放全文，
    供鼠标点击展开详情（见 sidebar_meta / tui_loop._sidebar_click）。
    队列/任务/计划这里放的是**完整对象**，点开能看到状态/ID/时间等字段。
    """
    d = st.sidebar_data or {}
    out = []

    def _sep():
        out.append((_p(_box_h(max(6, width - 2)), "hud.line"), None))

    t = st.tokens or {}
    total = int(t.get("prompt") or 0) + int(t.get("completion") or 0)
    out.append((_p("Context", "text.dim"), None))
    if getattr(st, "ctx_chars", 0) or getattr(st, "ctx_budget", 0):
        # [2026-10-31] 与 footer 同口径：历史字符 + 固定开销 / 预算 + 进度条
        _hist = int(getattr(st, "ctx_chars", 0) or 0)
        _fixed = (int(getattr(st, "ctx_system", 0) or 0)
                  + int(getattr(st, "ctx_tools", 0) or 0))
        _used = _hist + _fixed
        _budget = int(getattr(st, "ctx_budget", 0) or 0)
        _ratio = float(getattr(st, "ctx_ratio", 0.0) or 0.0)
        if _budget > 0:
            out.append(("  " + _p("%.0fK / %.0fK 字符 · %.0f%%"
                                  % (_used / 1000.0, _budget / 1000.0, _ratio),
                                  "text"), None))
        else:
            out.append(("  " + _p("%.1fK 字符 · %.0f%% 上下文"
                                  % (_hist / 1000.0, _ratio), "text"), None))
        out.append(("  " + _ctx_meter(_ratio, 12), None))
    elif total:
        out.append(("  " + _p("%.1fk tokens" % (total / 1000.0), "text"), None))
    else:
        out.append(("  " + _p("—", "text.faint"), None))
    if t.get("cache_pct") is not None:
        out.append(("  " + _p("%.0f%% cache" % t["cache_pct"], "text.faint"),
                    None))
    if t.get("cost"):
        out.append(("  " + _p("$%.4f spent" % float(t["cost"]), "text.faint"),
                    None))
    else:
        out.append(("  " + _p("$— spent", "text.faint"), None))
    _sep()

    plan = d.get("plan") or {}
    out.append((_p("计划", "text.dim"), None))
    goal = str(plan.get("goal") or plan.get("plan") or "").strip()
    if goal:
        for ln in _wrap_plain(goal, max(8, width - 2))[:2]:
            out.append(("  " + _p(ln, "text"), ("plan", plan)))
        steps = plan.get("steps") or 0
        if steps:
            out.append(("  " + _p("步骤 %s" % steps, "text.faint"), None))
    else:
        out.append(("  " + _p("（无）", "text.faint"), None))

    _sep()
    out.append((_p("任务", "text.dim"), None))
    tasks = d.get("tasks") or []
    if tasks:
        for tk in tasks[:5]:
            if isinstance(tk, dict):
                txt = str(tk.get("text") or tk.get("title")
                          or tk.get("task") or tk)
                # [2026-10-24] 真实接口 /v1/tasks 返回的是 status="done"，
                # 没有 done/completed 字段；只看旧字段会让已完成任务永远显示 ○。
                done = bool(tk.get("done") or tk.get("completed")
                            or str(tk.get("status") or "").lower()
                            in ("done", "completed"))
            else:
                txt, done = str(tk), False
            out.append(("  " + _p("✓" if done else "○",
                                  "ok" if done else "text.faint")
                        + " " + _p(U.trunc(txt, max(6, width - 4)), "text"),
                        ("task", tk if isinstance(tk, dict) else txt)))
    else:
        out.append(("  " + _p("（无）", "text.faint"), None))

    _sep()
    out.append((_p("队列", "text.dim"), None))
    queue = d.get("queue") or []
    if queue:
        for q in queue[:5]:
            txt = (str(q.get("task") or q.get("text") or q)
                   if isinstance(q, dict) else str(q))
            out.append(("  " + _p("•", "text.faint") + " "
                        + _p(U.trunc(txt, max(6, width - 4)), "text"),
                        ("queue", q if isinstance(q, dict) else txt)))
    else:
        out.append(("  " + _p("（无）", "text.faint"), None))

    _sep()
    out.append((_p("活动", "text.dim"), None))
    acts = d.get("activity") or []
    if acts:
        for a in acts[-4:]:
            out.append(("  " + _p(U.trunc(str(a), max(8, width - 4)),
                                  "text.faint"), ("activity", str(a))))
    else:
        out.append(("  " + _p("（无）", "text.faint"), None))

    _dsh_section(out, d, width)

    return out


def _sep_line(width):
    return (_p(_box_h(max(6, width - 2)), "hud.line"), None)


def _dsh_section(out, d, width):
    """「DSH 官方」+「最近预览」两段（抽出来避免 _sidebar_rows 超行数预算）。"""
    dsh = d.get("dsh") or []
    if dsh:
        out.append(_sep_line(width))
        out.append((_p("DSH 官方", "text.dim"), None))
        for row in dsh[:4]:
            try:
                _sid, _title, _turns = row[0], row[1], row[2]
            except Exception:                                # noqa: BLE001
                continue
            _label = U.trunc(_title or "未命名", max(6, width - 8))
            out.append(("  " + _p(_label, "text.faint")
                        + _p("  %s轮" % _turns, "text.dim"),
                        ("dsh", {"id": _sid, "title": _title, "turns": _turns})))
        _rest = len(dsh) - 4
        if _rest > 0:
            out.append(("  " + _p("…… 还有 %s 条（/dsh sessions 看全部）" % _rest,
                                  "text.faint"), None))

    recent = d.get("dsh_recent") or []
    if recent:
        out.append(_sep_line(width))
        out.append((_p("最近预览", "text.dim"), None))
        for i, it in enumerate(recent[:3], 1):
            try:
                _t = str(it.get("title") or "未命名")
                _sid = str(it.get("id") or "")
            except Exception:                                # noqa: BLE001
                continue
            out.append(("  " + _p("h%d" % i, "text.faint") + " "
                        + _p(U.trunc(_t, max(6, width - 8)), "text"),
                        ("dsh", {"id": _sid, "title": _t, "turns": 0})))


def _sidebar_body(st, width):
    """右侧栏正文的纯行视图（渲染用）；点击命中信息见 sidebar_meta。"""
    return [ln for ln, _m in _sidebar_rows(st, width)]


def sidebar_meta(st, width):
    """与 _sidebar_body 逐行平行的点击命中信息；None = 该行不可点。"""
    return [m for _ln, m in _sidebar_rows(st, width)]


def sidebar_max_top(st, width, height):
    """右侧栏最多可上滚多少行（0 = 内容没溢出，不需要滚动）。"""
    # 顶部固定 2 行（标题 + 空行），底部固定 1 行状态/版本，其余给滚动正文
    return max(0, len(_sidebar_body(st, width)) - max(1, height - 3))


def _focus_mark(st, line, idx):
    """键盘焦点行加 ▸ 标记：只替换行首一个空格，显示宽度不变。"""
    try:
        focused = int(getattr(st, "sidebar_focus", -1)) == int(idx)
    except (TypeError, ValueError):
        focused = False
    if not focused or not line.startswith(" "):
        return line
    return _p("▸", "accent") + line[1:]


def sidebar_lines(st, width, height, top=0):
    """右侧侧栏：标题（固定）+ 可滚动正文 + 底部状态/版本行（固定）。

    top 为正文首行偏移；内容不足时强制 top=0（不滚动）；内容溢出时底部显示
    「▾ 更多 N」提示，滚到底才把版本号钉在底部状态行（内容行始终完整保留）。
    """
    title = str(getattr(st, "session", "") or "会话")
    header = [_p(U.trunc(title, max(4, width - 10)), "accent", bold=True)
              + _p("  ctrl+x b", "text.faint"), ""]
    body = _sidebar_body(st, width)
    body = [_focus_mark(st, ln, i) for i, ln in enumerate(body)]
    version = _p("XLLY v%s" % VERSION, "text.faint")

    rows_avail = max(1, height - len(header) - 1)   # 预留底部状态行
    max_top = max(0, len(body) - rows_avail)
    top = max(0, min(int(top or 0), max_top))
    if len(body) <= rows_avail:
        # 内容没溢出：直接铺，版本号钉在底部状态行
        rows = header + body + [""] * max(0, rows_avail - len(body)) + [version]
        return [_fit(ln, width) for ln in rows[:height]]

    # 内容溢出：标题固定，正文按 top 切片，底部放状态/版本
    slice_ = body[top:top + rows_avail]
    slice_ = slice_ + [""] * max(0, rows_avail - len(slice_))
    rows = header + slice_
    if top >= max_top:
        rows.append(version)                  # 已到底，钉版本号
    else:
        rows.append(_p("▾ 更多 %d" % (max_top - top), "text.faint"))
    return [_fit(ln, width) for ln in rows[:height]]


def _rail_footer_line(st, cols, is_open):
    """footer 行：整行只读信息（工作目录按钮 + 上下文占用）。

    [2026-10-31 用户「算了还是不显示了」] 右侧竖状态栏已撤掉，
    footer 重新占满整行。
    """
    cols = max(1, int(cols))
    return _fill_bg(footer_line(st, cols), "sunken", cols)


def _rail_glyph(i, n, is_open):
    """第 i 行的把手字符。中段 3 行画箭头（亮色），其余画竖线（暗色）。"""
    mid = max(0, (int(n) - 1) // 2)
    if abs(int(i) - mid) <= 1:
        return ("\u2039" if not is_open else "\u203a"), "text"
    return "\u2502", "text.faint"


def _rail_button_line(line, width, i, n, is_open):
    """把一行的最后一列换成侧栏把手，保证总显示宽度仍等于 width。

    行里可能带 ANSI（底色/前景），所以用 U.trunc 按显示宽度截断，
    再补空格到 width-1，最后拼 1 列把手并统一 reset。
    """
    body = U.trunc(line, max(0, int(width) - 1)) if width > 1 else ""
    body = body + " " * max(0, (int(width) - 1) - _dw(body))
    glyph, role = _rail_glyph(i, n, is_open)
    return body + U.style(glyph, role) + "\x1b[0m"

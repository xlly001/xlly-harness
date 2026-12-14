# -*- coding: utf-8 -*-
"""工具调用与结果渲染（CLI 输出规范 v1.1 §6.3）。

设计目标
--------
1. **调用一眼看出在干什么**：``● name(关键参数)`` 一行，类别色由
   ``ui_spec.tool_role`` 决定；参数键/值分色，过长截断。
2. **结果是一张“卡片”而不是一坨缩进文本**：``⎿`` 头行给出成败、耗时、
   规模；正文每行带 ``│`` 轨道；错误用 error 色，成功用次要色。
3. **宽度硬约束**：所有行（含超长工具输出）都按可见宽度折行，续行保留
   轨道，绝不超过终端列数。
4. **无色档零转义**：颜色全部走 ``ui_spec``，NO_COLOR / 重定向下只留字形。
"""
from __future__ import annotations

from . import ui_spec as U
from . import toolstyle as TS

IND = "  "                    # 卡片整体缩进
RAIL = U.glyph("vert")        # 结果正文轨道（│ / |）
SEQ_MIN_GAP = 2


# ── 基础小工具 ──────────────────────────────────────────────
def _dw(s):
    return U.dw(s)


def _left_right(left, right, cols):
    """把 right（如 [i/N]）右对齐到 cols；放不下就紧跟在 left 后面。"""
    if not right:
        return left
    lw, rw = _dw(left), _dw(right)
    if lw + SEQ_MIN_GAP + rw <= cols:
        return left + " " * (cols - lw - rw) + right
    if lw + 1 + rw <= cols:
        return left + " " + right
    return left


def _fit(line, cols):
    """最终兜底：任何返回行都不得超宽。"""
    return line if _dw(line) <= cols else U.trunc(line, cols)


def _seq(idx, total, role="text.dim"):
    if not (idx and total and total > 1):
        return ""
    return U.paint("[%d/%d]" % (idx, total), role)


def _fmt_elapsed(dt):
    try:
        dt = float(dt)
    except (TypeError, ValueError):
        dt = 0.0
    if dt < 0.05:
        return "0.0s"
    return "%.1fs" % dt


def _fmt_size(chars):
    try:
        n = int(chars or 0)
    except (TypeError, ValueError):
        return str(chars)
    if n >= 1000000:
        return "%.1fM 字符" % (n / 1000000.0)
    if n >= 1000:
        return "%.1fk 字符" % (n / 1000.0)
    return "%d 字符" % n


def _with_base(styled, role):
    """把一段（可能已带语法色的）文本整体压到某个角色色上。

    做法：在每个段末复位后面补一次角色色 —— highlight 的语法色保留，
    而没有覆盖到的空隙（普通 stdout 文本）也落在 text.dim/error 上，
    不会退回终端默认白。无色档直接原样返回。
    """
    base = U.fg(role)
    if not base or not styled:
        return styled
    return (base + styled.replace("\x1b[0m", "\x1b[0m" + base)
            + "\x1b[0m")


def _preview_meta(preview):
    text = str(preview or "")
    return text.count("\n") + 1, len(text)


# ── 参数格式化 ──────────────────────────────────────────────
def _arg_value(v, role, limit=40):
    """参数值 -> (带色文本, 可见宽度提示)。"""
    extra = ""
    if isinstance(v, str):
        if "\n" in v:
            nl = v.count("\n") + 1
            v = v.split("\n", 1)[0].strip()
            extra = "(%d 行)" % nl
        val = U.trunc(v, limit)
    elif isinstance(v, (dict, list)):
        import json
        try:
            val = json.dumps(v, ensure_ascii=False)
        except Exception:
            val = str(v)
        val = U.trunc(val, limit)
    elif v is None:
        val = "null"
    else:
        val = U.trunc(str(v), limit)
    shown = U.style(val, "text") + (U.paint(extra, "text.faint") if extra else "")
    return shown


def _inline_args(args, cols):
    """``k=v, k=v``（最多 3 个关键参数，按优先级排序）。"""
    if not isinstance(args, dict) or not args:
        return ""
    prio = TS._PRIO
    items = sorted(args.items(),
                   key=lambda kv: prio.index(kv[0]) if kv[0] in prio else len(prio))
    bits = []
    for k, v in items[:3]:
        key = U.paint(str(k), "hud.key")
        val = _arg_value(v, "text")
        bits.append("%s%s%s" % (key, U.paint("=", "code.sep"), val))
    out = U.paint(", ", "code.sep").join(bits)
    return U.trunc(out, max(8, cols))


def _classic_args(args, cols):
    """经典风格：每个参数一行（键对齐）。"""
    if not isinstance(args, dict) or not args:
        return []
    prio = TS._PRIO
    items = sorted(args.items(),
                   key=lambda kv: prio.index(kv[0]) if kv[0] in prio else len(prio))
    width = max(len(str(k)) for k, _ in items)
    out = []
    for k, v in items:
        key = U.paint(str(k).ljust(width), "hud.key")
        val = _arg_value(v, "text", limit=max(16, cols - width - 8))
        line = "%s  %s  %s" % (IND, key, val)
        out.append(_fit(line, cols))
    return out


# ── 对外：调用行 ────────────────────────────────────────────
def call_lines(name, args=None, idx=0, total=0, cols=96, classic=False,
               label=""):
    """渲染一次工具调用（返回若干整行）。

    claude 风格：``  ● name(k=v, ...)``（一行）
    classic 风格：``  ● name  [i/N]  中文标签`` + 参数逐行
    """
    name = str(name or "?")
    role = U.tool_role(name)
    dot = U.paint(U.glyph("tool_dot"), role)
    nm = U.style(name, role, bold=True)
    seq = _seq(idx, total)
    if not label:
        try:
            label = TS.tool_style(name)[2]
        except Exception:
            label = ""
    if classic:
        head = IND + dot + " " + nm
        if label:
            head += "  " + U.paint(label, "text.dim")
        if total > 1:
            head = _left_right(head, seq, cols)
        lines = [_fit(head, cols)]
        lines.extend(_classic_args(args, cols))
        return lines
    inner = _inline_args(args, max(8, cols - 2 - 4 - _dw(name) - 8))
    body = nm + (U.paint("(", "code.sep") + inner + U.paint(")", "code.sep")
                 if inner else "")
    line = IND + dot + " " + body
    if total > 1:
        line = _left_right(line, seq, cols)
    return [_fit(line, cols)]


# ── 对外：结果 ──────────────────────────────────────────────
def _highlight_preview(text, ok=True):
    """工具输出按内容上色：JSON / traceback / 普通 shell 输出。

    无色档下 highlight 会自行降级为纯文本（它已跟随 ui_spec 档位）。
    """
    s = str(text or "")
    if not s:
        return s
    try:
        from . import highlight as hi
        if s.startswith("{") or s.startswith("["):
            return hi.render(s, "json")
        if "Traceback (most recent call last)" in s:
            return hi.render(s, "python")
        return hi.paint(s)
    except Exception:
        return s


def result_lines(name, preview, ok=True, elapsed=0.0, done=0, total=0,
                 cols=96, full=True, files=None, table_text=""):
    """渲染一次工具结果（返回若干整行）。

    头行::

          ⎿ read_file · 成功 · 0.3s · 12 行 · 1.2k 字符        [1/2]

    正文每行带 ``│`` 轨道；超宽折行且续行保留轨道；错误首行用 error 色。
    """
    name = str(name or "?")
    role = U.tool_role(name)
    state_role = "ok" if ok else "error"
    # 结果正文的 │ 轨道用「类别色 + dim」：hud.line 太暗，深色主题下几乎看不见；
    # 类别色能让「这是哪个工具的输出」在长任务里一眼对上，dim 保住不抢正文。
    rail_role = "error" if not ok else role
    rail = U.style(RAIL, rail_role, dim=True)
    state_txt = "成功" if ok else "失败"
    mark = U.paint(U.glyph("result"), state_role)
    nm = U.paint(name, role)
    state = U.style(state_txt, state_role, bold=True)
    bits = [_fmt_elapsed(elapsed)]
    nlines, nchars = _preview_meta(preview)
    if nchars:
        bits.append("%d 行" % nlines)
        if nchars > 500:
            bits.append(_fmt_size(nchars))
    meta = U.paint(" · " + " · ".join(bits), "text.dim")
    head = IND + mark + " " + nm + U.paint(" · ", "text.dim") + state + meta
    head = _left_right(head, _seq(done, total), cols)
    out = [_fit(head, cols)]

    if files:
        if isinstance(files, str):
            files = [files]
        shown = "、".join(str(x) for x in list(files)[:6])
        more = " 等 %d 个" % len(files) if len(files) > 6 else ""
        arrow = U.paint(U.glyph("arrow"), "info")
        out.append(_fit(IND + arrow + " " + U.paint("命中文件：", "text.dim")
                        + U.paint(shown, "text") + U.paint(more, "text.faint"),
                        cols))

    if table_text:
        for ln in str(table_text).split("\n"):
            if ln:
                out.append(_fit(ln, cols))
        return out

    text = str(preview or "")
    if not text.strip():
        out.append(IND + rail + " "
                   + U.paint("（无输出）", "text.faint"))
        return out

    highlighted = _highlight_preview(text, ok)
    src_lines = highlighted.split("\n")
    if not full:
        shown_lines = src_lines[:6]
    else:
        shown_lines = src_lines
    avail = max(8, cols - len(IND) - 2)
    for i, ln in enumerate(shown_lines):
        role_line = "error" if (not ok and i == 0) else "text.dim"
        ln = _with_base(ln, role_line)
        segs = U.split_visible(ln, avail) if _dw(ln) > avail else [ln]
        for seg in segs:
            out.append(_fit(IND + rail + " " + seg, cols))
    if not full and len(src_lines) > len(shown_lines):
        out.append(IND + rail + " "
                   + U.paint("…（还有 %d 行）" % (len(src_lines) - len(shown_lines)),
                             "text.faint"))
    return out


# ── 对外：过程提示 ──────────────────────────────────────────
def planned_line(count, cols=96):
    """一次要调多个工具时的预告行。"""
    if not count or count <= 1:
        return ""
    return _fit(IND + U.paint(U.glyph("kv"), "info") + " "
                + U.paint("将调用 %d 个工具" % count, "text.dim"), cols)


def intent_line(what, cols=96):
    """agent 的意图旁白（“我准备做什么”）。"""
    return _fit(IND + U.paint(U.glyph("arrow"), "magic") + " "
                + U.paint(str(what or ""), "magic"), cols)
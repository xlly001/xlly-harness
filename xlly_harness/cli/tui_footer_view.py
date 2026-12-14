# -*- coding: utf-8 -*-
"""[2026-10-27 第二十六刀] TUI 渲染层：底部 footer（工作区 / cwd / 分支 / 统计 / 提示）。

从 `tui_app.py` 整段下沉。footer 是**唯一**同时承载工作区按钮、上下文占用条、
自定义 `/statusline` 模板与滑动状态条的横条，行宽必须恰好等于终端列数。
"""
from __future__ import annotations

import time

from . import ui_spec as U
from .tui_box import Box, layout, row
from .tui_roles import focus as _focus
from .tui_text import _dw, _fill_bg, _fit, _lr, _p, _ctx_meter
from .tui_composer_view import MODE_ROLES


def _ctx_num(text):
    """把 "1M"/"128k"/"32000" 解析成 token 数；解析不了返回 0。"""
    t = str(text or "").strip().lower().replace(",", "")
    if not t:
        return 0
    mult = 1
    if t.endswith("k"):
        mult, t = 1000, t[:-1]
    elif t.endswith("m"):
        mult, t = 1000 * 1000, t[:-1]
    try:
        return int(float(t) * mult)
    except ValueError:
        return 0


def the_footer_tokens(total, ctx):
    if total >= 1000:
        shown = "%.1fK" % (total / 1000.0)
    else:
        shown = str(total)
    ctx_n = _ctx_num(ctx)
    if ctx_n > 0 and total <= ctx_n:
        return "%s (%.0f%%)" % (shown, 100.0 * total / ctx_n)
    return shown + " tok"


def _runtime_badge(st):
    """[2026-11-03 UI/项目对齐] /v1/status.runtime 的紧凑徽标。

    看门狗卡步优先（要看得到），其次是 LLM 重试/降级，最后是服务端并发排队
    人数；都没事就返回空串，footer 不会为常态多占一列。
    """
    rt = getattr(st, "runtime", None) or {}
    try:
        wd = str(((rt.get("watchdog") or {}).get("state")) or "")
        if wd == "stalled":
            return "卡步"
        # [2026-11-03 可靠性可解释] LLM 正在重试/降级（degraded = 最近错误
        # 晚于最近成功）——用户不该只看到「卡住」，要知道是在自动恢复。
        if bool((rt.get("llm") or {}).get("degraded")):
            return "降级"
        wait = int(((rt.get("turns") or {}).get("waiting") or 0))
        if wait > 0:
            return "等 %d" % wait
    except Exception:                                        # noqa: BLE001
        return ""
    return ""


def _statusline_vars(st):
    """自定义 footer 的占位符（Claude Code /statusline 的轻量版）。"""
    t = st.tokens or {}
    total = int(t.get("prompt") or 0) + int(t.get("completion") or 0)
    rt = getattr(st, "runtime", None) or {}
    _turns = rt.get("turns") or {}
    _wd = rt.get("watchdog") or {}
    _cache = rt.get("tool_cache") or {}
    _pro = rt.get("proactive") or {}
    return {
        "cwd": str(getattr(st, "cwd", "") or ""),
        "branch": str(getattr(st, "branch", "") or ""),
        "model": str(getattr(st, "model", "") or ""),
        "session": str(getattr(st, "session", "") or ""),
        "ctx": "%.1fK" % (getattr(st, "ctx_chars", 0) / 1000.0),
        "ctx_chars": str(int(getattr(st, "ctx_chars", 0) or 0)),
        "ctx_pct": "%.0f" % float(getattr(st, "ctx_ratio", 0.0) or 0.0),
        # [2026-10-31] 上下文窗口明细（自定义 /statusline 也能用）
        "ctx_used": _fmt_chars(ctx_used_chars(st)),
        "ctx_budget": _fmt_chars(getattr(st, "ctx_budget", 0)),
        "ctx_window": _fmt_chars(getattr(st, "ctx_window", 0)),
        "ctx_bar": U.plain(_ctx_meter(ctx_ratio(st), 10)),
        "tokens": the_footer_tokens(total, None) if total else "0 tok",
        "cache": ("%.0f%%" % float(t["cache_pct"]))
                 if t.get("cache_pct") is not None else "?",
        "cost": ("$%.4f" % float(t["cost"])) if t.get("cost") else "$—",
        "perm": str(getattr(st, "permission", "") or ""),
        "arch": str(getattr(st, "arch", "") or ""),
        "mode": str(getattr(st, "mode", "normal") or "normal"),
        "vim": ("N" if getattr(st, "vim_normal", False) else "I")
               if getattr(st, "vim_mode", False) else "",
        "queue": str(int(getattr(st, "queued", 0) or 0)),
        # [2026-11-03 UI/项目对齐] 服务端运行时（/v1/status.runtime）
        "queue_wait": str(int(_turns.get("waiting") or 0)),
        "turns_max": str(int(_turns.get("max") or 0)),
        "runtime": _runtime_badge(st),
        "watchdog": str(_wd.get("state") or ""),
        "tool_cache": str(int(_cache.get("entries") or 0)),
        "proactive_left": str(int(_pro.get("remaining") or 0)),
        "hint": str(getattr(st, "hint", "") or ""),
        "time": time.strftime("%H:%M"),
    }


def statusline_text(st):
    tpl = str(getattr(st, "statusline", "") or "")
    if not tpl.strip():
        return ""
    class _Safe(dict):
        def __missing__(self, key):
            return "{" + key + "}"
    try:
        return tpl.format_map(_Safe(_statusline_vars(st)))
    except Exception:                                    # noqa: BLE001
        return tpl


def footer_body_cols(cols):
    """footer 的排版宽度 = 终端列数。

    [2026-10-31] 侧栏开关搬进 composer 按钮行后，footer 右端不再预留 8 列，
    整行都用来放只读信息（保留这个函数是为了布局/几何只读同一份口径）。
    """
    return max(1, int(cols))


def _footer_left_budget_legacy(cols, right_w):
    """footer 左侧可用宽旧实现（对照用）：右段 + 2 列间距之后剩下的。

    原式 ``max(8, cols - right_w - 2)``：8 列是左段硬下限，2 列是左右
    之间固定留白；右段再长也不让左段低于 8 列。
    """
    return max(8, int(cols) - int(right_w) - 2)


def _footer_left_budget(cols, right_w):
    """footer 左侧可用宽：交给 tui_box 的 row + flex/min 分配。

    [2026-11-10 TUI 几何收口] 与 :func:`_footer_left_budget_legacy` 在
    60/80/100/120/160/200 × 自定义 statusline 开/关 上逐档等价（差异 0），
    由 ``tests/tui_box_test.py`` 的对照 B 守护。语义映射：

    - 主轴 = 宽（row），容器宽 = ``cols``；
    - 右段 ``fixed:right_w``，``gap=2`` 对应旧式的 ``- 2``；
    - 左段 ``flex:1`` + ``min_width=8``，min 是硬下限，等价于
      ``max(8, cols - right_w - 2)``（空间不足时 flex 只拿到 0，再由
      min 抬到 8）。
    """
    tree = layout(
        row(Box(width="flex:1", min_width=8, name="footer-left"),
            Box(width=max(0, int(right_w)), name="footer-right"), gap=2),
        int(cols), 1)
    return tree.find("footer-left").w


def _workspace_text(st):
    """工作区按钮文本：工作目录路径（没有 cwd 时退回工作区名）。"""
    path = str(getattr(st, "cwd", "") or "").strip()
    name = str(getattr(st, "workspace", "") or "default").strip() or "default"
    text = path or name
    return text.rstrip("\\/") or text


def footer_workspace_label(st, cols, maxw=None):
    """footer 左侧**工作区按钮**：直接显示工作目录路径（点它切工作区）。

    [2026-10-31 用户「工作区按钮直接用文件夹路径」]
    按钮文字就是 cwd（过长保留尾部 `…\\xlly-harness`，文件夹名最有用）。
    [同日「为什么工作区点不了了」] 这条路径必须**能点**：它是工作区的唯一
    入口（`/workspaces` 之外）；footer 其余内容保持只读。
    """
    text = _workspace_text(st)
    if maxw is None:
        maxw = max(10, min(46, int(cols) // 2))
    maxw = max(8, int(maxw))
    if _dw(text) > maxw:
        tail, acc = "", 0
        for ch in reversed(text):
            cw = _dw(ch) or 1
            if acc + cw > maxw - 1:
                break
            tail = ch + tail
            acc += cw
        text = "…" + tail
    return " " + text + " "


def footer_workspace_span(st, cols):
    """工作区按钮的列范围（1-based，含端点）；与渲染同一份布局。"""
    return footer_geometry(st, max(1, int(cols)))["workspace"]


def footer_ctx_span(st, cols):
    """上下文进度条的列范围（1-based，含端点）；与渲染同一份布局。

    [2026-10-31 用户「点击上下文条看具体占比」] 之前 footer 里只有工作区路径
    可点，上下文条是只读信息（虽然弹窗 hint 写着"点 footer 进度条也能打开"，
    实际热区没接）。这里把 ctx_seg 在整行中的列范围算出来，供鼠标命中用。

    [A-07] 不再读渲染时缓存的宽度，而是每次调用 `footer_geometry` 重算；
    自定义 statusline 顶替 ctx 时返回 ``(0, 0)``，点自定义文字不会弹明细。
    """
    return footer_geometry(st, max(1, int(cols)))["ctx"]


# ══════════════════════════════════════════════════════
# 上下文指示（DSH 同款：进度条 + 百分比 + 已用/预算）
# ══════════════════════════════════════════════════════
#: 上下文明细里「固定开销」两项：系统提示词 + 工具 schema
def _fmt_chars(n):
    """字符数 -> 235K / 1.2M / 980 这种人读量级。"""
    n = int(n or 0)
    if n >= 1000000:
        return "%.1fM" % (n / 1000000.0)
    if n >= 10000:
        return "%.0fK" % (n / 1000.0)
    if n >= 1000:
        return "%.1fK" % (n / 1000.0)
    return str(n)


def ctx_used_chars(st):
    """上下文已用字符数 = 历史字符 + 固定开销（系统提示词 + 工具 schema）。

    [2026-10-31 用户「上下文窗口没显示，要和 dsh 一样」] 明细来自
    `/v1/status.ctx`（口径在 `agent/context.py`，TUI 只展示）。旧服务端没有
    明细时退回「占用率 × 预算」反推，免得显示 0。
    """
    hist = int(getattr(st, "ctx_chars", 0) or 0)
    fixed = (int(getattr(st, "ctx_system", 0) or 0)
             + int(getattr(st, "ctx_tools", 0) or 0))
    if fixed:
        return hist + fixed
    budget = int(getattr(st, "ctx_budget", 0) or 0)
    ratio = float(getattr(st, "ctx_ratio", 0.0) or 0.0)
    if budget > 0 and ratio > 0:
        return int(round(budget * ratio / 100.0))
    return hist


def ctx_ratio(st):
    """占用率（%）：优先用服务端发布值，没有时按「已用/预算」现算。"""
    try:
        r = float(getattr(st, "ctx_ratio", 0.0) or 0.0)
    except (TypeError, ValueError):
        r = 0.0
    budget = int(getattr(st, "ctx_budget", 0) or 0)
    if r <= 0 and budget > 0:
        r = 100.0 * ctx_used_chars(st) / budget
    return max(0.0, min(999.0, r))


def ctx_level(r):
    """占用率配色档：<60 绿 / <85 黄 / 其余红。"""
    return "ok" if r < 60 else ("warn" if r < 85 else "error")


def footer_ctx_segment(st, cols):
    """footer 右下角上下文指示（单段，含进度条）：没有数据时返回 ""。

    [2026-10-31 用户「优化右下角显示」] 原来的问题是：
      · `▏▕` 两个端点在不同字体下像引号，和进度条不连；
      · 百分比宽度随数值抖动（48% / 100% / 8%），每 5 秒刷新时整段左右跳；
      · 标签、进度条、数字、百分比之间间距不统一。
    现在统一成「标签 · 进度条 · 已用/预算 · 百分比」，百分比**定宽右对齐**、
    放在最右端（一眼能扫到），窄屏逐级让位：先丢数字，再收窄条。

    宽屏：`上下文  █████─────  235K / 492K    22%`
    中屏：`上下文  ████────  235K / 492K   22%`
    窄屏：`上下文  ██──   22%`
    """
    cols = max(1, int(cols))
    used = ctx_used_chars(st)
    budget = int(getattr(st, "ctx_budget", 0) or 0)
    ratio = ctx_ratio(st)
    if not (used or budget or ratio):
        return ""
    role = ctx_level(ratio)
    pct = _p("%4s" % ("%.0f%%" % ratio), role, bold=True)
    label = _p("上下文", "text.faint")
    if budget:
        nums = _p("%s / %s" % (_fmt_chars(used), _fmt_chars(budget)),
                  "text.faint")
        # [2026-10-31 「进度条尽量要细分」] 条更长 = 档位更多：
        # 16 格 ×8 = 128 档；12 格 96 档；8 格 64 档。
        if cols >= 120:
            seg = (label + "  " + _ctx_meter(ratio, 16) + "  " + nums
                   + "  " + pct)
        elif cols >= 90:
            seg = (label + "  " + _ctx_meter(ratio, 12) + "  " + nums
                   + "  " + pct)
        elif cols >= 70:
            seg = (label + "  " + _ctx_meter(ratio, 8) + "  " + nums
                   + "  " + pct)
        else:
            seg = label + "  " + _ctx_meter(ratio, 5) + " " + pct
    else:
        # 旧服务端没预算/明细：保留「X 字符 · 上下文 Y%」，前面照样给进度条
        # （只有占用率，没有分母，所以不硬造 used/budget）
        seg = (_ctx_meter(ratio, 8 if cols >= 80 else 4) + "  "
               + "%.1fK 字符 · 上下文 %s" % (used / 1000.0, pct))
    # [2026-10-31] hover 在上下文条上时给整段加底色，提示"这里可点"
    if str(getattr(st, "hover", "") or "") == "ctx":
        seg = _p(seg, "text", bg="sel")
    return seg


def footer_geometry(st, cols):
    """footer 的布局与命中几何**唯一出口**（渲染与点击都读这里）。

    返回 dict：

    - ``left`` / ``right`` / ``btn_w``：渲染用的三段
    - ``workspace``：工作区按钮列范围（1-based，含端点）
    - ``ctx``：上下文进度条列范围；被自定义 statusline 覆盖时为 ``(0, 0)``
    - ``custom``：自定义 statusline 文字列范围；未启用时为 ``(0, 0)``

    [A-07] 以前渲染时把 right/ctx 的宽度缓存进 ``st._footer_*``，自定义
    statusline 覆盖 ctx 之后缓存仍是旧进度条宽度，点自定义文字会弹上下文
    明细。现在命中区每次从同一份布局结果推出，不再保留第二份宽度来源。
    """
    cols = max(1, int(cols))
    ctx_seg = footer_ctx_segment(st, cols)

    # ── 右侧（先算出来，左侧按剩余宽度裁剪）──────────────────────────
    # 右侧只留：上下文进度条 + 瞬态提示 / 排队数。累计 tokens、缓存命中率、
    # 「/ 命令 · ctrl+p 设置」一律不进 footer —— composer 那行已有按钮，
    # 详细数字在 /cost 与「上下文」面板里，footer 只留一眼要看的。
    parts = []
    if getattr(st, "hint", "") and time.time() < getattr(st, "hint_until", 0):
        parts.append(st.hint)
    if getattr(st, "queued", 0):
        parts.append("%d 排队" % int(st.queued))
    _badge = _runtime_badge(st)
    if _badge:
        parts.append(_badge)
    right = _p("  ".join(parts), "text.faint") if parts else ""
    if ctx_seg:
        right = ctx_seg + (("  " + right) if right else "")
    custom = statusline_text(st)
    if custom.strip():
        right = _p(U.trunc(custom, max(10, cols - 12)), "text.faint")

    # ── 左侧：工作区按钮（文件夹路径，可点）─────────────────────────
    # [2026-10-31 用户「为什么工作区点不了了」] footer 里只有这一个按钮：
    # 路径即工作区入口；其余（会话名/上下文条/提示）都是只读信息。
    _label_maxw = max(8, min(46, int(cols) - _dw(right) - 4))
    _label = footer_workspace_label(st, cols, maxw=_label_maxw)
    _hover = getattr(st, "hover", "") == "workspace"
    left = (_focus(_label, role="block.user", bold=True) if _hover
            else _p(_label, "block.user", bg="surface", bold=True))
    btn_w = _dw(_label)
    # [2026-11-10 TUI 几何收口] 左段预算改由 tui_box 分配（row + gap2 +
    # flex/min），与旧式 max(8, cols - right_w - 2) 逐档等价；右段锚点仍
    # 是 1-based 行内定位，不属于宽度分配，保持原式不动。
    budget = _footer_left_budget(cols, _dw(right))

    # [2026-10-31] 会话名：footer 只剩「在哪（路径）· 用多少（上下文）」两件
    # 信息，切会话后看不出切到哪儿了才是真的缺；宽屏补一格「· 会话名」，
    # 窄屏让位给上下文条（不硬塞）。
    # [2026-11-08 R2] 原来这里还有一条 `int(cols) >= 96` 的硬门槛：95 列时
    # footer 只有 13 列内容、剩 82 列全空，会话名照样不显示（96 列才出现）。
    # 判据只保留同函数下面已经算好的剩余空间 `_room > 6` —— 放得下就显示，
    # 放不下自然让位，宽度全部跟窗口走，不再写死列数。
    _sess = str(getattr(st, "session", "") or "").strip()
    if _sess:
        _room = budget - _dw(left) - 2
        if _room > 6:
            left += _p("  ·  " + U.trunc(_sess, max(3, _room - 5)),
                       "text.faint")

    # 工作时的滑动状态条（打开状态才占位；宽度不够就不放）
    # [2026-10-31 用户「还有左边 agent 工作时的进度条」「进度条尽量要细分」]
    # 12 格方格（比原来的 8 格更细），3 格亮窗按 10 帧/秒滚动，
    # 亮格跟模式色（Build 绿 / Plan 紫 / Goal 蓝），暗格 faint。
    if bool(getattr(st, "streaming", False)):
        _amode = str(getattr(st, "agent_mode", "build") or "build")
        _role = MODE_ROLES.get(_amode, "mode.build")
        _phase = int(time.time() * 10) % 12
        _lit = {(_phase + k) % 12 for k in range(3)}
        _on, _off = ("■", "□") if U.unicode_ok() else ("#", "-")
        _bar = "".join(
            _p(_on if i in _lit else _off,
               _role if i in _lit else "text.faint")
            for i in range(12))
        _flabel = _p("  Esc 中断", "text.faint")
        _need = _dw(_bar) + (8 if int(cols) >= 60 else 0)
        if _dw(left) + _need <= budget:
            left += _p("  ", "text.faint") + _bar
            if int(cols) >= 60:
                left += _flabel
    # [A-07] 命中区从这份布局结果直接推出，不再往 st 上缓存第二份宽度。
    _rw = _dw(right)
    _right_x0 = max(1, int(cols) - _rw + 1) if _rw > 0 else 0
    _custom = bool(custom.strip())
    # 自定义 statusline 会整段顶替 right（ctx_seg 已不在画面里），
    # 因此不能再把 ctx 热区算到自定义文字上。
    _ctx_w = 0 if _custom else (_dw(ctx_seg) if ctx_seg else 0)
    return {
        "left": left,
        "right": right,
        "btn_w": btn_w,
        "workspace": (1, max(1, int(btn_w))),
        "ctx": ((_right_x0, _right_x0 + _ctx_w - 1)
                if _right_x0 and _ctx_w > 0 else (0, 0)),
        "custom": ((_right_x0, _right_x0 + _rw - 1)
                   if _custom and _right_x0 else (0, 0)),
    }


def _footer_layout(st, cols):
    """排一次 footer：返回 (left, right, btn_w)（渲染用的薄包装）。"""
    geo = footer_geometry(st, cols)
    return geo["left"], geo["right"], geo["btn_w"]


def footer_line(st, cols):
    """底部 footer：左**工作区按钮**（文件夹路径，点它切工作区）+ 只读信息。

    [2026-10-21 用户反馈「看看 opencode 的显示」] 参照 opencode：左下显示当前
    目录，右侧统计优先保留。
    [2026-10-31 用户「上下文窗口没显示 / 没进度条，要和 dsh 一样」]
    右侧是上下文进度条 + 百分比 + 已用/预算。
    [同日「为什么工作区点不了了」] 路径仍是**按钮**（footer 唯一可点区域）：
    点它打开工作区菜单；会话名、上下文条等其余内容只读。
    """
    cols = max(1, int(cols))
    left, right, _btn_w = _footer_layout(st, cols)
    return _fit(_lr(left, right, cols), cols)

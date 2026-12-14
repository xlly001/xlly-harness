# -*- coding: utf-8 -*-
"""[2026-10-27 第二十六刀] TUI 渲染层：底部卡片（计划待批 / 计划进度 / 目标进度 / 提问）。

从 `tui_app.py` 整段下沉。这些面板都贴在 composer 上方，行数直接参与
`_render_frame_inner` 的行预算与鼠标命中公式（`_panel_rows` 是唯一口径）。
"""
from __future__ import annotations

import time

from . import tui_render_bind as _bind
from . import ui_spec as U
from .tui_roles import focus as _focus
from .tui_text import _dw, _p, _wrap_plain, _progress_bar
from .tui_sanitize import _drop_escapes


def plan_panel(st, w):
    """计划待批准面板：标题 + 计划摘要 + [批准执行][放弃] 按钮。"""
    p = getattr(st, "plan_pending", None) or {}
    goal = str(p.get("goal") or "").strip()
    plan = str(p.get("plan") or "").strip()
    steps = p.get("steps")
    try:
        sel = int(p.get("sel") or 0) % 2
    except (TypeError, ValueError):
        sel = 0
    head = _p("⌁ ", "warn", bold=True) + _p("计划待批准", "warn", bold=True)
    if goal:
        head += _p(" · " + U.trunc(goal, max(8, int(w) - 20)), "text")
    rows = [head]
    body = plan or (("共 %s 步" % steps) if steps else "")
    if body:
        for ln in _wrap_plain(body, max(12, int(w) - 3))[:3]:
            rows.append("  " + _p(ln, "text.dim"))
    labels = [("批准执行", "approve"), ("放弃", "reject")]
    parts = []
    spans = []
    x = 2
    for i, (label, act) in enumerate(labels):
        text = "[ " + label + " ]"
        chosen = (i == sel)
        # [2026-11-08 R136.42] 当前项只改背景，前景与未选中态（accent）一致；
        # 旧写法套 "sel.text" 会把字色换掉（用户第四次投诉）。
        parts.append(_focus(text, role="accent") if chosen
                     else _p(text, "accent"))
        spans.append((act, i, x, x + _dw(text) - 1))
        x += _dw(text) + 2
    rows.append("  " + "  ".join(parts))
    return rows, spans, len(rows) - 1


def plan_progress_panel(st, w):
    """计划执行中的瘦进度面板：phase + 目标 + 步数 + 最近 2 条模式历史。"""
    pm = getattr(st, "plan_mode", None) or {}
    phase = str(pm.get("phase") or "")
    title = {"planning": "计划中…", "executing": "计划执行中",
             "paused": "计划已暂停"}.get(phase, "计划模式")
    head = _p("⌁ ", "info", bold=True) + _p(title, "info", bold=True)
    goal = str(pm.get("goal") or "").strip()
    if goal:
        head += _p(" · " + U.trunc(goal, max(8, int(w) - 20)), "text")
    rows = [head]
    steps = pm.get("steps") or 0
    done = int(pm.get("done") or 0)
    total = int(pm.get("total") or 0)
    if total > 0:
        pct = int(round(100.0 * done / total))
        rows.append("  " + _progress_bar(done, total)
                    + _p(" 完成 %d/%d（%d%%）" % (done, total, pct), "text.dim"))
    elif steps:
        rows.append("  " + _p("共 %s 步" % steps, "text.dim"))
    for h in (pm.get("history") or [])[-2:]:
        txt = str(h.get("text") if isinstance(h, dict) else h)
        if txt:
            rows.append("  " + _p(U.trunc(txt, max(8, int(w) - 4)),
                                 "text.faint"))
    return rows


def _fmt_elapsed(seconds):
    """把秒数格式化成 12s / 3:05 / 1:02:03（运行时长用）。"""
    try:
        s = max(0, int(float(seconds)))
    except (TypeError, ValueError):
        return "0s"
    if s < 60:
        return "%ds" % s
    if s < 3600:
        return "%d:%02d" % (s // 60, s % 60)
    return "%d:%02d:%02d" % (s // 3600, (s % 3600) // 60, s % 60)


def goal_progress_panel(st, w):
    """服务端目标引擎的瘦进度面板（/goal 启动后）。"""
    g = getattr(st, "goal_active", None) or {}
    state = str(g.get("state") or "running")
    # [2026-10-22 用户反馈「目标模式卡在运行中，什么动静都没有」]
    # 面板原来不看状态，一律写「xxx执行中」：引擎早已 GOAL_PAUSED（预算闸停的），
    # 界面还在显示"执行中"，用户只能干等。现在按状态说话，并把暂停原因带出来。
    _S = {
        "RUNNING": ("执行中", "accent"),
        "GOAL_RUNNING": ("执行中", "accent"),
        "GOAL_IN_PROGRESS": ("执行中", "accent"),
        "GOAL_VERIFYING": ("核验中", "accent"),
        "GOAL_PAUSED": ("已暂停", "warn"),
        "GOAL_COMPLETED": ("已达成", "info"),
        "GOAL_DONE": ("已达成", "info"),
        "GOAL_FAILED": ("失败", "warn"),
    }
    _verb, _role = _S.get(state.upper(), (state or "执行中", "accent"))
    # [2026-10-20] 标题按模式标签走（"计划执行中"/"团队执行中"）：原来写死
    # "目标执行中"，切到 plan/team 模式后看不出在跑哪种引擎。
    lab = str(g.get("label") or "目标")
    head = _p("⌁ ", _role, bold=True) + _p(lab + _verb, _role, bold=True)
    head += _p(" · " + state, "text.dim")
    rows = [head]
    bits = []
    done = int(g.get("done") or 0)
    total = int(g.get("total") or 0)
    if total > 0:
        # [2026-10-26 补·TUI 计划逐步进度] 有目标计划时画百分比进度条；
        # 没有（老链/纯自续 total=0）退化为只显示"已执行 N 步"。
        pct = int(round(100.0 * done / total))
        rows.append("  " + _progress_bar(done, total)
                    + _p(" 完成 %d/%d（%d%%）" % (done, total, pct), "text.dim"))
    elif g.get("steps"):
        bits.append("已执行 %s 步" % g.get("steps"))
    if g.get("round"):
        bits.append("第 %s/%s 轮" % (g.get("round"),
                                    g.get("max_rounds") or "?"))
    if g.get("tokens"):
        bits.append("%s tok" % g.get("tokens"))
    if bits:
        rows.append("  " + _p(" · ".join(bits), "text.faint")
                    + _p("  · Esc 停止", "text.dim"))
    # [2026-10-22 用户反馈「目标模式什么动静都没有」] 引擎在服务端跑回合时，
    # TUI 只能靠 /v1/mode/status 轮询：必须给出「它还活着」的证据 ——
    # 已运行时长 + 最近一条进度事件的时间。否则界面看起来就是卡死。
    if _verb in ("执行中", "核验中"):
        _now = time.time()
        _alive = []
        try:
            _st = float(g.get("started") or 0)
            if _st > 0:
                _alive.append("已运行 %s" % _fmt_elapsed(_now - _st))
        except (TypeError, ValueError):
            pass
        try:
            _le = float(g.get("last_event_at") or 0)
            if _le > 0:
                _alive.append("最近进度 %s前"
                              % _fmt_elapsed(max(0.0, _now - _le)))
        except (TypeError, ValueError):
            pass
        if _alive:
            rows.append("  " + _p(" · ".join(_alive), "text.dim"))
        # 最近一条引擎事件（步骤开始/工具动作）：只留一行，避免面板占地抖动
        _prog = [str(x).strip() for x in (g.get("progress") or [])
                 if str(x).strip()]
        if _prog:
            rows.append("  " + _p(U.trunc(_prog[-1], max(8, int(w) - 6)),
                                  "text.faint"))
    _reason = str(g.get("reason") or "").strip()
    if _reason and _verb in ("已暂停", "失败"):
        rows.append("  " + _p(U.trunc(_reason, max(8, int(w) - 4)), "warn"))
    if _verb == "已暂停":
        rows.append("  " + _p("/goal resume 续跑 · /goal stop 收起",
                              "text.dim"))
    return rows


def _panel_rows(st, w):
    """底部面板占用的行数：(ask, plan, exec)。渲染与点击必须共用。"""
    ask = len(ask_panel(st, w)[0]) if getattr(st, "ask", None) else 0
    plan = len(plan_panel(st, w)[0]) if getattr(st, "plan_pending", None) else 0
    ex = 0
    if (getattr(st, "plan_mode", None)
            and not getattr(st, "plan_pending", None)):
        ex += len(plan_progress_panel(st, w))
    if getattr(st, "goal_active", None):
        ex += len(goal_progress_panel(st, w))
    return ask, plan, ex


#: 底部提问面板最多显示几行问题正文。
#: [2026-10-25 审计] 以前无上限：40×12 下约 127 个 CJK 字就撑爆底部，
#: 把 input/composer 顶出屏幕（用户报的「输入框消失」）。与 plan_panel 对齐设限。
ASK_PANEL_MAX_ROWS = 6

#: 内置「丢弃整题」按钮的 i18n key（zh「跳过此问」/ en「Skip question」）。
#: [2026-11-08 R3] 为什么单独取词：它和服务端选项是**两种动作** —— 服务端的
#: 「跳过」是一条回答，这个按钮是「不回答、收起这道题」（提交空答案）。
#: 旧版内置按钮也叫「跳过」，服务端选项里一旦也有「跳过」，面板就出现两个
#: 同名按钮（实测 60/80 列：`[ 跳过 ] … [ 跳过 ]`），点错就是把整题丢掉。
ASK_DISMISS_KEY = "ask.dismiss"

#: i18n 取不到时的兜底（与 zh 文案一致；绝不留空标签）。
_ASK_DISMISS_FALLBACK = "跳过此问"


def ask_dismiss_label():
    """内置「丢弃整题」按钮的显示标签（i18n `ask.dismiss`，跟随当前语言）。"""
    try:
        from ..i18n import t
        return str(t(ASK_DISMISS_KEY))
    except Exception:                                    # noqa: BLE001
        return _ASK_DISMISS_FALLBACK


def ask_labels(a):
    """提问面板的按钮标签：服务端选项原样 + 内置「丢弃整题」按钮（**唯一来源**）。

    渲染（`ask_panel`）、键盘提交（`tui_composer._ask_labels` /
    `tui_keys`）与鼠标提交（`tui_hit.ask_click_hit`）都必须读这一份 ——
    各写一份 append 就会「按钮下标」和「答案」错位（旧版就是两处各写一份）。
    服务端选项**逐字保留**（含它自己的「跳过」），语义稳定。

    撞名兜底：服务端选项里已经有同名标签时，内置按钮加序号
    （`跳过此问 2`、`跳过此问 3`…），保证面板里不出现两个同名按钮。
    """
    opts = (a or {}).get("options") or []
    labels = [str(o.get("label") if isinstance(o, dict) else o) for o in opts]
    labels = [x for x in labels if x]
    base = ask_dismiss_label()
    label, n = base, 2
    while label in labels:
        label = "%s %d" % (base, n)
        n += 1
    labels.append(label)
    return labels


def ask_value(a, label):
    """按钮标签 → 要提交的答案：内置「丢弃整题」按钮给空答案，其余原样。

    判据是「这是不是 `ask_labels` 的**末位**那一个」，而不是跟某个固定
    文案比字符串：服务端选项完全可能正好也叫「跳过此问」，字符串比对会把
    它误判成「丢弃整题」，等于把用户的一条真实回答吞成空。
    """
    labels = ask_labels(a)
    if labels and str(label) == labels[-1]:
        return ""
    return str(label)


def ask_panel(st, w):
    """底部提问面板：问题正文 + 一排选项按钮（不弹中央对话框）。

    返回 (面板行, 按钮 spans, 按钮行在面板里的下标)；spans 的 x 是面板内容区
    （也是 composer 内容区）的相对列，x1 含端点。
    """
    a = getattr(st, "ask", None) or {}
    # [2026-10-25 安全审计] 提问正文来自服务端事件，原样进帧就等于把不可信
    # 文本交给终端（`\x1b[2J` 清屏后差分绘制不会回填 footer/composer）。
    q = _drop_escapes(str(a.get("question") or "需要你回答"))
    # [2026-11-08 R3] 选项标签只能从 `ask_labels` 取（服务端选项 + 内置
    # 「跳过此问」），不要再在这里 append —— 渲染与提交必须同一份列表。
    labels = ask_labels(a)
    try:
        sel = int(a.get("sel") or 0) % len(labels)
    except (TypeError, ValueError):
        sel = 0
    # [A-03] 提交失败不关面板：错误行常驻在这里（不依赖会消失的 toast），
    # 下方按钮与 Enter/Esc 都仍是可重试入口。
    # [2026-11-10 渲染接线] 卡片边框/正文/按钮改由 tui_widgets.Dialog 绘制，
    # 选中态仍是「只改背景」，与旧面板的前景字节保持一致；接线关闭时
    # 适配层自动回退旧实现（字节可复现）。
    rows, spans, btn_idx = _bind.ask_card(
        q, labels, sel, max(20, int(w)),
        error=a.get("error"), max_lines=ASK_PANEL_MAX_ROWS)
    if btn_idx is None:
        btn_idx = len(rows) - 1
    return rows, spans, btn_idx

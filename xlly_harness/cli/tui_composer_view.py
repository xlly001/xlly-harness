# -*- coding: utf-8 -*-
"""[2026-10-27 第二十六刀] TUI 渲染层：composer（输入框）与正文宽度几何。

从 `tui_app.py` 整段下沉：正文列宽、边距、对话框面板宽度、输入框折行/光标、
状态行分段与可点击区间、快捷按钮、输入行渲染。

这一簇是**几何契约**：渲染、鼠标命中、键盘焦点都读同一份函数
（`composer_geom` 在 `tui_hit` 里再组合），不允许各写一套。
"""
from __future__ import annotations

import time

from . import ui_spec as U
from .tui_roles import focus as _focus
from .tui_state import MAX_CONTENT, MIN_CONTENT, COMPOSER_MAX, COMPOSER_MIN
from .tui_text import _dw, _fit, _g, _p, _wrap_plain
from .tui_sanitize import clean_external
from .tui_composer_multiline import (
    cursor_pos as _ml_cursor_pos, wrap_cells as _ml_wrap_cells,
)


# ══════════════════════════════════════════════════════
# 帧合成（opencode 式：无 header；composer 左竖轨 + 框内状态行；底部 footer）
# ══════════════════════════════════════════════════════
def content_width(cols):
    """正文列宽：窄屏用满，宽屏按 ~92% 铺开。

    [2026-10-25 用户「大屏时右边大空白，要更好利用显示空间」]
    原来硬钉 160 列：200+ 列的窗口两侧各空 40 列，看着像内容只占了左边一块。
    现在 160 只是**下限**，宽屏按终端宽度的 92% 铺（仍留一点呼吸边距）。
    行太长不好读的老问题由 markdown/正文自己的换行挡住，不值得为此浪费半屏。
    """
    c = max(MIN_CONTENT, int(cols))
    # [2026-10-29 用户「最大化利用终端窗口」] 92% -> 96%：260 列窗口原来两侧
    # 各留 10 列，看着仍像"只用了一半"。96% 时两侧各约 5 列，仍是呼吸边距但不浪费。
    return max(MIN_CONTENT, min(c, max(MAX_CONTENT, int(c * 0.96))))


def _margin(cols, w):
    return max(0, (cols - w) // 2)


#: 对话框/浮层宽度的统一口径（单一事实源）。
#:   · 取整 floor：宁可多留 1 列边距，也不让面板越过上限（裁字优先于留白）；
#:   · 比例 92%：沿用浮层已验证的视觉档位，整屏不再单独用 94%；
#:   · 硬上限 160：200+ 列终端上不该出现 180+ 列的确认框（与浮层一致）。
DIALOG_W_RATIO = 0.92
DIALOG_W_CAP = 160
DIALOG_W_MIN = 24


def dialog_width(base, ratio=DIALOG_W_RATIO, cap=DIALOG_W_CAP,
                 min_w=DIALOG_W_MIN):
    """对话框/浮层宽度唯一公式：``floor(base*ratio)`` 后再夹上下限。

    [2026-11-10 R136.100] 统一整屏（原 94%、无上限）与浮层（92%、上限 160）
    两套口径。``base`` 是各自的可用宽度：整屏传终端列数，浮层传正文列宽
    （浮层必须落在对话列内，这一层嵌套边距是口径的一部分，见
    ``docs/design/ui/TUI-DIALOG-WIDTH.md``）。渲染与鼠标命中必须共用本函数。
    """
    b = max(1, int(base))
    want = int(b * ratio)          # 正数下 int() 即 floor
    inner = max(min_w, min(cap, b - 2, want))
    return max(1, min(b, inner))


def dialog_panel_width(cols):
    """整屏对话框面板宽度：刻意不铺满，左右留出 canvas 边距。

    [2026-10-22 层次感] 原来是 ``max(44, cols-4)`` —— 110 列时面板 106 宽、
    几乎贴边，「浮起的一块」就看不出来。现在统一走 ``dialog_width()``，
    与浮层同一套比例/上限/取整；整屏仍比浮层多一层终端边距。
    渲染与鼠标命中必须共用这一份公式。
    """
    return dialog_width(max(24, int(cols)))


def composer_layout(st, cols):
    """输入框排布：折行后的可见行、光标行列、输入框高度（1..COMPOSER_MAX）。"""
    w = content_width(cols)
    m = _margin(cols, w)
    avail = max(4, w - 2)
    text = str(st.composer or "")
    if "\x1b" in text:
        # [2026-10-25 安全审计] 输入框正文（历史回填/粘贴/程序化写入）里的裸
        # ESC 序列会原样进帧、直接控制终端（清屏/藏光标/写剪贴板）。
        # 渲染入口统一删掉并回写，光标按新长度钳制，避免插入点越界。
        text = clean_external(text)
        st.composer = text
        st.cur = max(0, min(int(st.cur or 0), len(text)))
    # [2026-11-09 R136.81] 折行与光标列号改用字素簇宽度：`U.cw` 逐码点
    # 计算时，ZWJ 序列（👩‍👩‍👧‍👦）里的 ZWJ 会被算成 1 列、组合附标也会
    # 被漏算，光标越往右越偏。纯 ASCII/CJK 文本两种算法逐字节一致。
    wrapped = _ml_wrap_cells(text, avail) if text else [""]
    target = max(0, min(int(st.cur or 0), len(text)))
    line, col = _ml_cursor_pos(text, target, avail)
    line = min(line, len(wrapped) - 1)
    comp_h = max(COMPOSER_MIN, min(COMPOSER_MAX, len(wrapped)))
    start = max(0, min(len(wrapped) - comp_h, line - comp_h + 1))
    # [2026-10-20] 输入文字在框内**垂直居中**，不再贴底或贴顶；
    # 光标行同步使用 pad_top，保证点击/输入位置和绘制一致。
    pad_top = max(0, (comp_h - min(comp_h, len(wrapped) - start)) // 2)
    return {"w": w, "m": m, "avail": avail,
            "lines": wrapped[start:start + comp_h],
            "line": line - start, "col": col,
            "comp_h": comp_h, "start": start, "pad_top": pad_top}


SHELL_PLACEHOLDERS = (
    "ls -la",
    "git status",
    "pytest -q",
)

PLACEHOLDERS = (
    "修一下失败的测试",
    "解释这个仓库的构建流程",
    "给 README 补一节用法",
    "这个报错是什么原因",
)

#: composer 右侧的文字按钮（鼠标可点；不依赖图标字体）。
#: [2026-10-31 用户「面板按钮移到帮助那一栏右边，改名侧栏」
#:  「输入框只放有用的按钮，输入框外面下面只放非点击信息」]
#: 侧栏开关从 footer 右端挪进这一行（帮助之后），footer 只留只读信息。
#: [2026-10-31 用户「左边已经有模型按钮了」] 去掉按钮行里的「模型」：
#: 它和状态行左侧那个模型名（`META_ACTIONS["model"]`）调的是同一个
#: `_open_models`，同屏两个入口只把按钮行挤长，不增加任何能力。
#: 模型入口保留两处：状态行左侧的模型名（可点）、面板里的 `models` 项。
QUICK_BUTTONS = (
    ("设置", "settings"),
    ("命令", "commands"),
    ("会话", "sessions"),
    ("帮助", "help"),
    ("侧栏", "sidebar"),
)

AGENT_MODES = (
    ("build", "Build"),
    ("plan", "Plan"),
    ("goal", "Goal"),
    ("chat", "Chat"),
)
MODE_LABELS = dict(AGENT_MODES)
MODE_ORDER = [m for m, _label in AGENT_MODES]
MODE_ROLES = {m: "mode." + m for m in MODE_ORDER}


def mode_label(mode):
    """模式 key -> 显示标签（唯一入口，避免各处写死 Build）。"""
    key = str(mode or "build").strip().lower()
    return MODE_LABELS.get(key, key.title() or "Build")


#: 状态行左右**同时**放东西时，左侧 meta 至少预留的列数（**仅**用于
#: `quick_button_layout()` 这条「只看宽度」的旧口径）。
#: [2026-10-31 用户「窗口过小时按钮显示不全，按钮自适应改多排」
#:  「模型呢，多几行没有问题」] 真实排布读 `composer_status_layout()`：
#: 一行放不下「全部按钮 + 全部 meta」就折行，按钮和 meta 都一个不丢。
QUICK_META_MIN = 30


def _quick_row(labels, w):
    """一行按钮的右对齐排布：返回 (文字, [(label, action, x0, x1)...], start)。

    ``start`` 是按钮行左侧的留白格数（渲染/预算用）；``spans`` 的 x0 按
    「rail 之后内容区下标」给，**含按钮左边那一格底色空格**。
    [2026-10-31 修] 之前 spans 少算 1 格：屏幕列 = base + x0 + 1，左边留白
    占 start 格后按钮实际从 start+1 开始，于是命中区整体偏左一列 ——
    「看得见点不中」老毛病又露头。现在 spans 直接写真实下标。
    """
    text = "".join(" " + label + " " for label, _a in labels)
    start = max(1, (int(w) - 1) - _dw(text) - 1)
    spans = []
    x = start + 1
    for label, action in labels:
        spans.append((label, action, x, x + _dw(label) + 1))
        x += _dw(label) + 2
    return text, spans, start


def _pack_button_rows(w):
    """把全部快捷按钮按行宽贪心折行（只排按钮，不含 meta）。"""
    inner = max(4, int(w) - 2)
    rows, cur, used = [], [], 0
    for label, action in QUICK_BUTTONS:
        lw = _dw(label) + 2
        if cur and used + lw > inner:
            rows.append(cur)
            cur, used = [], 0
        cur.append((label, action))
        used += lw
    if cur:
        rows.append(cur)
    return [_quick_row(row, w) for row in rows]


def _pack_meta_rows(segs, w):
    """把 meta 段按整行宽度贪心折行；**一段都不裁**。

    返回 ([(fitted, spans, used), ...], budget)，自上而下，最后一行是状态行。
    """
    budget = max(1, int(w) - 1)
    rows, cur, spans, used = [], [], [], 0
    for text, role, action in segs:
        wseg = _dw(text)
        if cur and used + wseg > budget:
            rows.append((cur, spans, used))
            cur, spans, used = [], [], 0
        if action:
            spans.append((action, used, used + wseg - 1))
        cur.append((text, role, action))
        used += wseg
    rows.append((cur, spans, used))
    return rows, budget


def quick_button_layout(w):
    """**只看宽度**的按钮折行口径（兼容旧调用 / 单测）。

    返回 [(文字, spans, start), ...]，最后一行是状态行占位。
    真实渲染/命中请用 `composer_status_layout()`：那才是把 meta 也算进去的
    完整排布（meta 也会折行，不再裁剪）。
    """
    w = max(8, int(w))
    inner = max(4, w - 2)
    total = sum(_dw(label) + 2 for label, _a in QUICK_BUTTONS)
    if total <= inner - QUICK_META_MIN:
        return [_quick_row(list(QUICK_BUTTONS), w)]
    out = _pack_button_rows(w)
    out.append(("", [], max(1, w - 1)))
    return out


def composer_status_layout(st, w):
    """composer 底部「按钮 + meta」的完整排布（渲染 / 命中 / 焦点唯一来源）。

    返回 dict：
      folded   True = 一行放不下全部按钮 + 全部 meta，改成多排
      buttons  [(文字, spans, start), ...]（folded 时在 meta 行**上方**）
      meta     [(fitted, spans, used), ...]（自上而下，最后一行是状态行）
      budget   状态行左侧 meta 的预算列数
      rows     这个底部块共占几行（按钮行 + meta 行）

    [2026-10-31 用户「模型呢，多几行没有问题」] 只有「一行装得下全部东西」
    才用单行版式；否则按钮整行上移、meta 按整行宽度折开 —— 模型名、权限
    档位都保留，宁可多占一两行也不裁掉。
    """
    w = max(8, int(w))
    inner = max(4, w - 2)
    segs = composer_meta_segments(st)
    btn_total = sum(_dw(label) + 2 for label, _a in QUICK_BUTTONS)
    meta_total = sum(_dw(text) for text, _r, _a in segs)
    if meta_total <= inner - btn_total:
        row = _quick_row(list(QUICK_BUTTONS), w)
        budget = max(1, int(row[2]))
        fitted, used, spans = _fit_meta_segments(segs, budget)
        return {"folded": False, "buttons": [row],
                "meta": [(fitted, spans, used)], "budget": budget, "rows": 1}
    mrows, budget = _pack_meta_rows(segs, w)
    brows = _pack_button_rows(w)
    return {"folded": True, "buttons": brows, "meta": mrows,
            "budget": budget, "rows": len(brows) + len(mrows)}


def quick_button_spans(w):
    """返回**状态行**的 (按钮文字, [(label, action, x0, x1)...], start)。

    坐标是 composer **rail 之后内容区**的下标（0 起）；x1 含端点。
    窄屏折行时状态行没有按钮（按钮在上方各行），返回空 spans。
    """
    return quick_button_layout(w)[-1]


def _buttons_hidden(st):
    """当前状态下 composer 是否根本不画按钮（内联命令面板占用了状态行）。"""
    dlg = getattr(st, "dialog", None)
    kind = str(dlg.get("kind") or "") if isinstance(dlg, dict) else ""
    return kind in ("palette", "commands")


def composer_extra_rows(st, w):
    """composer 状态行**上方**多出来的行数（按钮行 + 折出来的 meta 行）。

    整屏 / 内联命令面板不画按钮行，这里返回 0；渲染、命中、对话区行预算
    必须都读这一个函数，否则会出现「输入框被裁掉半行」。
    """
    if _buttons_hidden(st):
        return 0
    try:
        return max(0, int(composer_status_layout(st, w)["rows"]) - 1)
    except Exception:                                    # noqa: BLE001
        return max(0, len(quick_button_layout(w)) - 1)


def composer_block_h(st, comp):
    """底部输入块在屏上占的总行数 = 输入行 + 折行按钮行 + meta 行。

    footer 那 1 行不算在内（各处原有的 ``- 2`` 里已经含 ``- 1 footer``）。
    """
    return (int(comp["comp_h"]) + 1
            + composer_extra_rows(st, int(comp["w"])))


def composer_placeholder(st):
    if getattr(st, "ask", None):
        a = st.ask or {}
        if a.get("allow_input", True):
            return "输入回答…（Enter 提交；空着 Enter 用选中的按钮）"
        return "只能选择上面的按钮（←→ 切换 · Enter 提交 · Esc 跳过）"
    if getattr(st, "mode", "normal") == "shell":
        ex = SHELL_PLACEHOLDERS[int(getattr(st, "ph_idx", 0))
                                % len(SHELL_PLACEHOLDERS)]
        return "运行命令… “%s”" % ex
    ex = PLACEHOLDERS[int(getattr(st, "ph_idx", 0)) % len(PLACEHOLDERS)]
    return "输入消息… “%s”" % ex


def composer_meta_segments(st):
    """composer 状态行分段：每段是 (text, role, action)；只有 action 可点击。

    模式/预设/思考档位/模型/权限都是按钮（带底色），工作区按钮在 footer。
    """
    segs = []
    smode = str(getattr(st, "mode", "normal") or "normal")
    if smode == "shell":
        segs = [(" Shell ", "block.tool", "mode")]
    elif getattr(st, "connecting", False):
        segs = [(" 正在连接后端… ", "block.assistant", None)]
    elif not getattr(st, "connected", True):
        segs = [(" 未连接后端 ", "block.error", None),
                (" ctrl+x r 重连 ", "text.faint", "reconnect")]
    else:
        am = str(getattr(st, "agent_mode", "build") or "build")
        segs.append((" " + MODE_LABELS.get(am, am.title()) + " ",
                     MODE_ROLES.get(am, "mode.build"), "mode"))
        # [2026-10-20] 预设和思考档位必须能从输入框内部直接点，不再只藏在 `/` 菜单。
        _pre = str(getattr(st, "preset", "") or "").strip().lower()
        # [2026-11-05] local 档也要有中文短名，否则状态行显示原始 id
        # 「预设:local」，看着像"模型是本地模式"，实际只是选了本地/简易预设。
        _pre_label = {"low": "低", "mid": "中", "high": "高",
                      "xhigh": "极高", "ultra": "超高", "max": "最高",
                      "local": "本地"}.get(
                          _pre, _pre or "默认")
        segs.append((" 预设:" + _pre_label + " ", "accent", "preset"))
        _eff = str(getattr(st, "effort", "") or "").strip().lower()
        _eff_label = {"low": "低", "medium": "中", "mid": "中",
                      "high": "高", "max": "最高"}.get(_eff, _eff or "默认")
        segs.append((" 思考:" + _eff_label + " ", "block.thinking", "effort"))
        segs.append((" " + str(getattr(st, "model", "") or "模型") + " ",
                     "accent", "model"))
        _perm = {"manual": "手动", "auto": "自动", "full": "全权"}.get(
            str(getattr(st, "permission", "") or ""), "")
        if _perm:
            prole = {"manual": "block.warn", "auto": "ok",
                     "full": "block.error"}.get(
                         str(getattr(st, "permission", "")), "text.faint")
            segs.append((" 权限:" + _perm + " ", prole, "permission"))
        if getattr(st, "streaming", False):
            # Esc 中断提示改由底部滑动状态条统一显示，这里不再重复
            segs.append((" 生成中… ", "block.assistant", None))
        if getattr(st, "queued", 0):
            segs.append((" %d 排队 " % st.queued, "text.faint", None))
        if not getattr(st, "follow", True):
            segs.append((" ↑ 回看中 ", "text.faint", None))
    _pm = getattr(st, "plan_mode", None) or {}
    _modes = list(_pm.get("modes") or [])
    if _modes:
        _names = {"plan": "计划", "team": "团队", "goal": "目标"}
        _label = "/".join(_names.get(m, m) for m in _modes)
        _phase = str(_pm.get("phase") or "")
        if _phase == "awaiting_approval":
            _label += "(待批)"
        elif _phase in ("planning", "executing"):
            _label += "(执行中)"
        segs.append((" " + _label + " ", "block.thinking", None))
    if getattr(st, "vim_mode", False):
        segs.append((" VIM:%s " % (
            "N" if getattr(st, "vim_normal", False) else "I"),
            "text.faint", None))
    if getattr(st, "attach_count", 0):
        segs.append((" 图片×%d " % int(st.attach_count), "text.faint", None))
    if (getattr(st, "status_chip", "")
            and time.time() < float(getattr(st, "status_chip_until", 0) or 0)):
        segs.append((" " + str(st.status_chip) + " ", "block.warn", None))
    return segs


def _fit_meta_segments(segs, budget):
    """按可用宽度裁剪 meta 段；返回 (保留段, 已用宽度, spans)。"""
    out, spans, x = [], [], 0
    for text, role, action in segs:
        wseg = _dw(text)
        if x + wseg > max(1, int(budget)):
            break
        if action:
            spans.append((action, x, x + wseg - 1))
        out.append((text, role, action))
        x += wseg
    return out, x, spans


def composer_meta_spans(st, w):
    """composer 底部块里**全部** meta 可点击区域的 spans（相对 rail 后内容区）。

    单行版式 = 状态行那几段；折行版式 = 各 meta 行按屏幕自上而下展平。
    垂直位置见 `tui_hit.composer_geom()` 的 ``meta``（带行号）。
    """
    try:
        return [sp for _fitted, spans, _used
                in composer_status_layout(st, w)["meta"] for sp in spans]
    except Exception:                                    # noqa: BLE001
        return []


def _meta_styled(text, bg="surface"):
    """兼容旧调用：给纯文本状态行按段上色。"""
    parts = str(text or "").split(" · ")
    segs = []
    for i, p in enumerate(parts):
        role = "text.faint"
        if i == 1:
            role = "accent"
        elif p.startswith("权限"):
            role = "warn"
        segs.append(_p(p, role, bg=bg))
    return _p(" · ", "text.faint", bg=bg).join(segs)


def _button_focus(st):
    """键盘焦点下标；``None`` = 无焦点（焦点在输入框）。

    [2026-11-08 补修·焦点 0 被折成 -1] 旧写法是
    ``int(getattr(st, "button_focus", -1) or -1)``：空输入按 ↓ 时
    ``button_focus == 0``（首个可聚焦项 = mode 段），而 ``0`` 为假，被折成
    ``-1``，于是 **mode 段永远高亮不到**。这里用 ``None`` 明确表达「无焦点」，
    与合法下标 ``0`` 彻底分开；缺失 / 负数 / 非整数一律视为无焦点。

    只做「读 + 归一」，不改变 ``st.button_focus`` 本身——键盘循环
    （``tui_keys``）与 ``-1 = 输入框`` 的既有约定保持不变。
    """
    raw = getattr(st, "button_focus", None)
    if raw is None:
        return None
    try:
        idx = int(raw)
    except (TypeError, ValueError):
        return None
    return idx if idx >= 0 else None


def _composer_bottom_rows(st, w, rail, with_buttons, segs):
    """composer 底部块：meta 段 + 焦点/悬停按钮行。

    [2026-11-10 拆分] 原 `composer_lines` 物理 134 行、超 120 行预算；底部块
    自成一段（折叠与否、按钮/meta 行序、选中裁决都在这里），与上方输入行
    渲染没有共享的可变状态，抽成独立函数不改变行为。
    """
    out = []
    if with_buttons and not _buttons_hidden(st):
        status = composer_status_layout(st, w)
        brows, mrows = status["buttons"], status["meta"]
        folded = bool(status["folded"])
        budget = max(1, int(status["budget"]))
        focus = _button_focus(st)
        hover = str(getattr(st, "hover", "") or "")
        # 最近交互源（"keys" / "pointer"）：事件处写入，渲染只读。
        # [2026-11-10 P0-1b] 作用域＝composer 按钮条（`composer_sel_src`）：
        # 弹窗按钮的选中是 `dlg["sel"]`，不读也不写这一位；旧对象缺字段时按
        # keys 处理，保持「焦点优先」的历史行为，不引入新的隐式状态。
        sel_src = str(getattr(st, "composer_sel_src", "") or "keys")
        # [2026-10-21] 焦点循环扩展到 meta 段：focus 落在可见 meta 按钮上时
        # 高亮对应段，否则落在 quick 按钮上（focusable_buttons 同序）。
        # [2026-11-08] focus 现为 ``None``（无焦点）或 ``>=0`` 的下标；
        # 0 是合法焦点（mode 段），不再被 ``or -1`` 吞掉。
        # [2026-10-31] 多排：gidx 按**屏幕自上而下**展平，meta 行之间用
        # 全局 _mi 计数，与 `focusable_buttons` 顺序严格一致。
        n_meta = sum(len(spans) for _f, spans, _u in mrows)

        def _chosen(act, idx):
            """选中信号的**唯一裁决点**：最近交互源优先。

            [2026-11-10 审计 P0-1 / P0-1b] 原实现是
            ``act == hover or focus == idx``：鼠标停在「设置」、键盘焦点走到
            「帮助」时两者同时为真，各叠一层 ``sel`` 底 —— 用户看到的就是
            「两个按钮都被选中」。

            规则（五行写死，不是拿「谁非空」猜谁更近）：
              · pointer 源 + 有悬停目标              → 悬停赢（鼠标刚动过）；
              · pointer 源 + **无悬停目标**          → 视作无指针交互，回落焦点；
              · keys 源    + 有焦点                  → 焦点赢；
              · keys 源    + 无焦点 + 有悬停         → 悬停（键盘退回输入框，
                                                        指针仍停在按钮上）；
              · 两个目标都为空                       → 一个都不选（不猜、不兜底）。
            来源标记由 ``tui_mouse`` / ``tui_keys`` / ``tui_popups`` 在事件处写入，
            作用域只到 composer 按钮条（``State.composer_sel_src``），渲染只读；
            弹窗打开/关闭不写这一位，不存在「弹窗把下层悬停压掉」的跨视图覆盖。
            """
            if not act:                      # 非按钮段（如「生成中…」）永不选中
                return False
            if sel_src == "pointer" and hover:
                return act == hover
            if focus is not None:
                return idx == focus
            return act == hover

        def _quick_pieces(bspans, gidx):
            pieces = []
            for _label, _act, _x0, _x1 in bspans:
                chosen = _chosen(_act, n_meta + gidx)
                gidx += 1
                pieces.append(
                    _focus(" " + _label + " ", role="accent") if chosen
                    else _p(" " + _label + " ", "accent", bg="surface"))
            return pieces, gidx

        def _meta_left(fitted, spans, midx):
            out = []
            for _mi, (text, role, action) in enumerate(fitted, start=midx):
                chosen = _chosen(action, _mi)
                out.append(
                    _focus(text, role=role, bold=(action == "mode")) if chosen
                    else _p(text, role, bg="surface",
                            bold=(action == "mode")))
            return "".join(out), midx + len(fitted)

        gidx = 0
        midx = 0
        if folded:
            # 按钮行（自上而下）→ meta 行（自上而下，最后一行是状态行）
            for _btext, bspans, bstart in brows:
                pieces, gidx = _quick_pieces(bspans, gidx)
                plain_w = sum(_dw(" " + label + " ")
                              for label, _a, _x0, _x1 in bspans)
                tail = " " * max(0, (w - 1) - bstart - plain_w)
                out.append(rail + _p(" " * max(0, bstart), "text.faint",
                                     bg="surface")
                           + "".join(pieces)
                           + _p(tail, "text.faint", bg="surface"))
            for fitted, spans, used in mrows:
                left, midx = _meta_left(fitted, spans, midx)
                left += _p(" " * max(0, budget - used), "text.faint",
                           bg="surface")
                tail = " " * max(0, (w - 1) - budget)
                out.append(rail + left + _p(tail, "text.faint", bg="surface"))
        else:
            fitted, spans, used = mrows[0]
            left, midx = _meta_left(fitted, spans, midx)
            left += _p(" " * max(0, budget - used), "text.faint",
                       bg="surface")
            pieces, gidx = _quick_pieces(brows[0][1], gidx)
            plain_w = sum(_dw(" " + label + " ")
                          for label, _a, _x0, _x1 in brows[0][1])
            tail = " " * max(0, (w - 1) - budget - plain_w)
            out.append(rail + left + "".join(pieces)
                       + _p(tail, "text.faint", bg="surface"))
    else:
        out.append(rail + "".join(
            _p(text, role, bg="surface") for text, role, _action in segs))
    return out


def composer_lines(st, cols, comp=None, text_override=None,
                   with_buttons=False):
    """composer：左竖轨 + 输入行（多行时竖轨贯穿）+ 框内状态行（Build · 模型 + 右侧文字按钮）。"""
    comp = comp or composer_layout(st, cols)
    w, m = comp["w"], comp["m"]
    mode = getattr(st, "mode", "normal")
    # [2026-10-21 用户反馈「左边用户竖线要和模式颜色一样」] 以前固定用
    # user 蓝色；现在跟随 agent 模式（Build 绿 / Plan 紫 / Goal 蓝 / Chat 灰），
    # shell 模式仍用命令色。
    _amode = str(getattr(st, "agent_mode", "build") or "build")
    rail_role = ("tool.cmd" if mode == "shell"
                 else MODE_ROLES.get(_amode, "mode.build"))
    rail = _p(_g("rail"), rail_role)
    out = []
    def _bg(text, role, dim=False):
        pad = " " * max(0, w - 2 - _dw(text))
        return _p(" " + text + pad, role, bg="surface", dim=dim)

    if text_override is not None:
        rows = [rail + _bg(text_override, "text")]
    elif not st.composer:
        rows = [rail + _bg(U.trunc(composer_placeholder(st), w - 3),
                           "text.faint", dim=True)]
    else:
        rows = [rail + _bg(("*" * len(ln)) if getattr(st, "mask_input", False) else ln, "text") for ln in comp["lines"]]
    # [2026-10-20] 输入框内文字垂直居中：上下留白均分，状态行仍贴框底。
    pad_top = max(0, int(comp.get("pad_top") or 0))
    pad_bottom = max(0, comp["comp_h"] - len(rows) - pad_top)
    out = ([rail + _bg("", "text") for _ in range(pad_top)] + rows
           + [rail + _bg("", "text") for _ in range(pad_bottom)])
    # 底部块：模式/预设/思考/模型/权限（meta）+「设置/命令/会话/帮助/侧栏」按钮。
    # [2026-10-31] 一行装不下就整体折行：按钮行在上、meta 行在下（最后一行
    # 是状态行），模型名和权限档位不再被裁掉。
    # [2026-11-10 拆分] 具体渲染移入 `_composer_bottom_rows`，本函数只负责
    # 输入行与底部块的拼接。
    segs = composer_meta_segments(st)
    out.extend(_composer_bottom_rows(st, w, rail, with_buttons, segs))
    return out

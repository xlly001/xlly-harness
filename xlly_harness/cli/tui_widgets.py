# -*- coding: utf-8 -*-
"""TUI 统一组件层（R136.89 / T639–T643 / AC136.89.1–.8）。

为什么要有这一层
----------------
在此之前按钮、输入框、列表、弹窗各自实现了一遍「测量 / 绘制 / 命中」：
同一个边框在四处各写一份，留白差 1 列、命中区差 1 行这类缺陷只能靠肉眼发现。
本模块把三件事收敛成一套契约：

    measure(max_w, max_h) -> (w, h)   在给定空间里想要多大（不越界）
    paint() -> list[str]              输出 h 行，每行显示宽度严格等于 w
    hit(x, y) -> str | None           坐标落在哪个可交互元素上

坐标约定（AC136.89.3）
----------------------
  · 原点 ``(0, 0)`` 是组件左上角，x 向右、y 向下；
  · 交互区域是**半开区间** ``[x0, x1) × [y0, y1)``：右边界列与下边界行不属于
    组件。闭区间会让两个相邻组件同时认领同一条边界，点击落到谁取决于遍历顺序；
  · 装饰性边框不属于任何可交互元素，点边框返回 ``None``；
  · ``Button`` 是唯一例外：它只有一行，方括号属于按钮形状，整行可点。

宽度单一事实源（AC136.89.1）
----------------------------
测量、裁剪、补齐全部走 :mod:`xlly_harness.cli.widths`（CJK 双宽、组合字符、
ANSI 零宽），本模块不另写一套宽度算法。``paint()`` 末尾统一经 ``_fit_rows``
兜底：即使某个组件画宽了也会被裁剪/补齐，契约不会被单个组件的笔误破坏。

主题注入（不是颜色常量）
------------------------
本轮并行的令牌模块尚不存在，因此构造函数接收 ``tokens`` 字典：

  · 普通键（``fg`` / ``border`` / ``bg.sel`` …）= ``cli/ui_spec.py`` 的角色名；
  · ``glyph.*`` 键 = 直接给字形字符，覆盖 ``ui_spec.GLYPHS``。

``DEFAULT_TOKENS`` 只是一张**角色名映射表**，没有任何 RGB 常量。令牌模块落地后
把它的产物直接传进来即可，组件代码不用改。
"""
from __future__ import annotations

from . import ui_spec as S
from . import widths as W
from .tui_roles import focus as _focus

__all__ = [
    "DEFAULT_TOKENS",
    "DEFAULT_BOUNDS",
    "Widget",
    "Button",
    "Input",
    "List",
    "Dialog",
    "fit_button_segs",
    "seg_is_full",
    "Toast",
    "Divider",
]

#: 未显式 ``measure`` 时的默认可用空间（paint / hit 也用它，避免半初始化状态）。
DEFAULT_BOUNDS = (80, 24)

#: 语义 key -> ``cli/ui_spec.py`` 角色名。这里只放「名字」，不放色值。
DEFAULT_TOKENS = {
    "fg": "text",
    "fg.strong": "text.strong",
    "fg.dim": "text.dim",
    "fg.faint": "text.faint",
    "fg.on_sel": "sel.text",
    "accent": "accent",
    "ok": "ok",
    "warn": "warn",
    "error": "error",
    "border": "table.border",
    "border.focus": "accent",
    "bg.sel": "sel",
    "bg.panel": "surface",
}

#: 字形表里没有、又必须保证宽度的两个符号（unicode, ascii 兜底）。
_LOCAL_GLYPHS = {
    "caret": ("▏", "|"),
}


# ═══════════════════════════════════════════════════════
# 一、模块级工具：宽度唯一的出口在这里
# ═══════════════════════════════════════════════════════
def _ellipsis(text, width):
    """按显示宽度裁剪并补省略号；宽度算法在 widths/ui_spec，本模块不重算。"""
    width = int(width)
    if width <= 0:
        return ""
    return S.trunc(str(text), width)


def _clip(text, width):
    """硬裁剪到 width 列（ANSI 零宽、不补省略号）。只用于 ``_fit_rows`` 兜底。

    [2026-11-10] 按**字素簇**推进（``widths.cluster_end`` + ``dw``）：逐 token
    前进时 ``🇨🇳`` 的两个区域指示符各算 1 列，剩 1 列就会只留前半个，终端把
    落单的那个按 2 列画，兜底行因此比同帧其它行宽。
    """
    width = int(width)
    if width <= 0:
        return ""
    s = str(text)
    toks = list(W.tokens(s))
    vis = [(k, tok) for k, (is_esc, tok) in enumerate(toks) if not is_esc]
    chars = "".join(tok for _k, tok in vis)
    out, acc = [], 0
    i = 0
    while i < len(chars):
        j = W.cluster_end(chars, i)
        start = vis[i - 1][0] + 1 if i else 0
        c = W.dw(chars[i:j])
        if acc + c > width:
            break
        out.extend(tok for _e, tok in toks[start:vis[j - 1][0] + 1])
        acc += c
        i = j
    if i == len(chars):
        out.extend(tok for _e, tok in toks[vis[-1][0] + 1 if vis else 0:])
    clipped = "".join(out)
    if "\x1b" in s:
        clipped += S.reset()
    return clipped


def _fit_line(line, width):
    """把任意一行整理成「恰好 width 列」：超宽裁剪、不足补齐。"""
    text = "" if line is None else str(line)
    if W.dw(text) > width:
        text = _clip(text, width)
    return W.pad(text, width)


def _fit_rows(rows, width, height):
    """契约兜底：返回恰好 height 行、每行恰好 width 列。"""
    out = []
    rows = list(rows or [])
    for i in range(int(height)):
        out.append(_fit_line(rows[i] if i < len(rows) else "", width))
    return out


def _wrap_text(text, width):
    """按显示宽度折行；显式换行保留为空行。用 ui_spec.split_visible（ANSI 安全）。"""
    width = max(1, int(width))
    out = []
    for para in str(text).split("\n"):
        if not para:
            out.append("")
        else:
            out.extend(S.split_visible(para, width))
    return out or [""]


def _ui_text(key):
    """取 i18n 文案；key 尚未注册时返回 key 本身（显式可见，不静默空串）。

    本轮 i18n 公共文件按纪律冻结，翻译由 ``outputs/I18N-KEYS.md`` 交给
    合并方注册；注册后本函数自动返回对应语种文案，无需改组件代码。
    """
    try:
        from ..i18n import _MESSAGES, t
        if key in _MESSAGES:
            return t(key)
    except Exception:                                     # noqa: BLE001
        pass
    return str(key)


class Widget:
    """组件基类：统一三件套 + 尺寸钳制 + 行宽兜底。

    子类只需要实现 ``_size`` / ``_rows`` / ``_hit`` 三个私有钩子；
    公共的 ``measure`` / ``paint`` / ``hit`` 保证同一份几何被三处共享。
    """

    def __init__(self, tokens=None):
        self.tokens = dict(DEFAULT_TOKENS)
        if tokens:
            self.tokens.update({str(k): v for k, v in dict(tokens).items()})
        self._bounds = DEFAULT_BOUNDS

    # ── 子类钩子 ────────────────────────────────────────
    def _size(self, max_w, max_h):
        raise NotImplementedError

    def _rows(self, max_w, max_h):
        raise NotImplementedError

    def _hit(self, x, y, w, h):
        return None

    # ── 公共契约 ────────────────────────────────────────
    def _clamped(self, max_w, max_h):
        """计算并钳制尺寸；measure/paint/hit 三处共用，保证同一份几何。"""
        max_w = max(1, int(max_w))
        max_h = max(1, int(max_h))
        w, h = self._size(max_w, max_h)
        return (max(1, min(int(w), max_w)), max(1, min(int(h), max_h)))

    def measure(self, max_w, max_h):
        """在 ``max_w × max_h`` 的可用空间里返回期望的 ``(w, h)``，不越界。"""
        self._bounds = (max(1, int(max_w)), max(1, int(max_h)))
        return self._clamped(*self._bounds)

    def paint(self):
        """返回 ``h`` 行文本，每行显示宽度严格等于 ``measure`` 报的 ``w``。"""
        max_w, max_h = self._bounds
        w, h = self._clamped(max_w, max_h)
        return _fit_rows(self._rows(max_w, max_h), w, h)

    def hit(self, x, y):
        """坐标 -> 可交互元素标识；落在组件外（含右/下边界）返回 ``None``。"""
        w, h = self._clamped(*self._bounds)
        x, y = int(x), int(y)
        if x < 0 or y < 0 or x >= w or y >= h:
            return None
        return self._hit(x, y, w, h)

    # ── 取色 / 取字形（唯一出口）────────────────────────
    def _paint(self, text, token="fg", **attrs):
        role = self.tokens.get(token)
        if not role:
            return str(text)
        return S.style(str(text), role=str(role), **attrs)

    def _glyph(self, name):
        override = self.tokens.get("glyph." + name)
        if override:
            return str(override)
        if name in S.GLYPHS:
            return S.glyph(name)
        pair = _LOCAL_GLYPHS.get(name)
        if not pair:
            return name
        return pair[0] if S.unicode_ok() else pair[1]


# ═══════════════════════════════════════════════════════
# 二、六个组件
# ═══════════════════════════════════════════════════════
class Button(Widget):
    """单行按钮：``[ label ]``。

    三态优先级：``disabled`` > ``pressed`` > ``focused`` > 普通。
    超长标签用省略号裁剪而不是换行——按钮一旦变两行，
    「整行可点」的命中几何就不再成立。
    """

    def __init__(self, label, action="button", disabled=False,
                 focused=False, pressed=False, tokens=None):
        super().__init__(tokens)
        self.label = str(label)
        self.action = str(action)
        self.disabled = bool(disabled)
        self.focused = bool(focused)
        self.pressed = bool(pressed)

    def _width(self, max_w):
        return min(int(max_w), max(5, W.dw(self.label) + 4))

    def _size(self, max_w, max_h):
        return (self._width(max_w), 1)

    def _render(self, w):
        label = _ellipsis(self.label, max(0, w - 4))
        core = "[ " + label + " ]"
        if self.disabled:
            return self._paint(W.pad(core, w), "fg.faint", dim=True)
        if self.pressed:
            # [2026-11-10 R136.99] 按下态只叠背景，前景与常态逐字符一致。
            return _focus(self._paint(W.pad(core, w), "fg"))
        if self.focused:
            left = self._paint("[", "border.focus", bold=True)
            mid = " " + self._paint(label, "fg.strong", bold=True) + " "
            right = self._paint("]", "border.focus", bold=True)
            return W.pad(left + mid + right, w)
        return self._paint(W.pad(core, w), "fg")

    def _rows(self, max_w, max_h):
        return [self._render(self._width(max_w))]

    def _hit(self, x, y, w, h):
        return None if self.disabled else self.action


class Input(Widget):
    """单行输入框：边框 ``[ ]`` + 内容区 + 光标。

    超长内容横向滚动（不是折行、不是尾部裁剪）：输入场景下光标必须一直可见，
    折行会让「一行输入框」变成多行，破坏与按钮/列表的行高对齐。
    """

    def __init__(self, text="", placeholder="", cursor=None,
                 focused=True, action="input", tokens=None):
        super().__init__(tokens)
        self.text = str(text)
        self.placeholder = str(placeholder)
        self.focused = bool(focused)
        self.action = str(action)
        self.cursor = len(self.text) if cursor is None else int(cursor)
        self._clamp_cursor()

    def _clamp_cursor(self):
        if self.cursor is None:
            self.cursor = len(self.text)
        self.cursor = max(0, min(int(self.cursor), len(self.text)))

    def _size(self, max_w, max_h):
        return (int(max_w), 1)

    # -- 内容区 -------------------------------------------------
    def _caret(self):
        return self._paint(self._glyph("caret"), "accent", bold=True)

    def _empty_body(self, inner):
        if not self.focused:
            return self._paint(_ellipsis(self.placeholder, inner), "fg.faint")
        rest = max(0, inner - 1)
        return self._caret() + self._paint(_ellipsis(self.placeholder, rest), "fg.faint")

    def _window_body(self, inner):
        self._clamp_cursor()
        prefix = W.dw(self.text[:self.cursor])
        offset = max(0, prefix + 1 - inner)
        items = []
        for i, ch in enumerate(self.text):
            if i == self.cursor:
                items.append(None)
            items.append(ch)
        if self.cursor >= len(self.text):
            items.append(None)
        chosen, col, used = [], 0, 0
        for item in items:
            cw = 1 if item is None else W.cw(item)
            if col >= offset and used + cw <= inner:
                chosen.append(item)
                used += cw
            col += cw
        parts, buf = [], []

        def flush():
            if buf:
                parts.append(self._paint("".join(buf), "fg"))
                buf.clear()

        for item in chosen:
            if item is None:
                flush()
                parts.append(self._caret())
            else:
                buf.append(item)
        flush()
        return "".join(parts)

    def _body(self, inner):
        if not self.text:
            return self._empty_body(inner)
        if not self.focused:
            return self._paint(_ellipsis(self.text, inner), "fg")
        return self._window_body(inner)

    def _rows(self, max_w, max_h):
        w = int(max_w)
        inner = max(0, w - 4)
        body = self._body(inner)
        body = W.pad(body, inner)
        line = self._paint("[", "border") + " " + body + " " + self._paint("]", "border")
        return [line]

    def _hit(self, x, y, w, h):
        return self.action


class List(Widget):
    """纵向列表：``▸ `` 标记选中行，支持滚动偏移。

    超长条目按行裁剪并补省略号：列表的行高必须固定，否则
    ``hit(y) -> item`` 的「一行一个元素」约定会被折行撑破。
    """

    def __init__(self, items, selected=0, offset=0, action="item",
                 empty_text="", tokens=None):
        super().__init__(tokens)
        self.items = [str(i) for i in (items or [])]
        self.selected = int(selected)
        self.offset = int(offset)
        self.action = str(action)
        self.empty_text = str(empty_text)

    def _window(self, max_h):
        n = len(self.items)
        h = min(int(max_h), max(1, n))
        if n == 0:
            return 0, h
        off = max(0, min(int(self.offset), max(0, n - h)))
        sel = max(0, min(int(self.selected), n - 1))
        if sel < off:
            off = sel
        elif sel >= off + h:
            off = sel - h + 1
        return off, h

    def _size(self, max_w, max_h):
        return (int(max_w), self._window(max_h)[1])

    def _rows(self, max_w, max_h):
        w = int(max_w)
        if not self.items:
            return [self._paint(_ellipsis(self.empty_text, w), "fg.faint")]
        off, h = self._window(max_h)
        sel = max(0, min(int(self.selected), len(self.items) - 1))
        marker = self._glyph("code_badge")
        rows = []
        for idx in range(off, min(off + h, len(self.items))):
            text = _ellipsis(self.items[idx], max(0, w - 2))
            if idx == sel:
                # [2026-11-10 R136.99] 选中行只叠背景，前景与未选中行一致。
                rows.append(_focus(self._paint(W.pad(marker + " " + text, w), "fg")))
            else:
                rows.append(self._paint("  " + text, "fg"))
        return rows

    def _hit(self, x, y, w, h):
        if not self.items:
            return None
        off, _h = self._window(h)
        idx = off + y
        if idx >= len(self.items):
            return None
        return "%s:%d" % (self.action, idx)


def fit_button_segs(labels, avail, gap=1):
    """把一组按钮文案压进 ``avail`` 列，返回每枚按钮的完整文本段。

    [2026-11-11 修·提问卡片空按钮/尾部按钮静默消失] 旧 ``_button_cells`` 只有
    「放得下就画、放不下就 break」两档，于是出现两种用户痛点：
    ``room == 4`` 时文案被裁成空串，屏幕上是一个 ``[  ]`` 空按钮——看不出点的是
    什么，键盘照样能选中并提交整条标签；再窄一点尾部按钮整枚消失，但
    ``sel % len(labels)`` 仍能选到它们（**看不见却能提交**）。

    本函数按三档降级，只要画出来就一定读得出是什么：
      1. ``"[ 文案 ]"`` 全部放得下 → 原样（默认版面逐字节不变）；
      2. ``" [文案]"``（去内空格）全部放得下 → 紧凑；
      3. 等比压缩每枚文案（每枚至少 1 列），总宽不超过 ``avail``；
         被截断的段补序号（``[1允…]``），``[查…]``×2 这类同名前缀因此可区分。
    序号只在**截断发生时**出现：第 1、2 档与第 3 档里仍完整的按钮都保持原样。
    序号取 ``i + 1``，与键盘 ←→ 遍历 ``buttons`` 的 id 顺序同源，不另算一套。
    第 2、3 档的段首**必须保留一个空格**：无色档的聚焦标记
    （``tui_roles._mono_focus_text``）靠「把首个空格换成 ``▸``」做到宽度不变，
    段里没有空格就会变成前置标记并多占 1 列，把整行和命中区挤歪。
    连每枚 4 列（``" […]"``）都放不下时返回 ``None``，由调用方按旧策略只画
    放得下的前几枚（此时任何画法都读不完整）。
    """
    labels = [str(lab) for lab in (labels or ())]
    n = len(labels)
    if not n:
        return []
    avail = max(0, int(avail))
    gap = max(0, int(gap))
    gaps = gap * (n - 1)

    def _total(pad):
        return sum(W.dw(lab) + pad for lab in labels) + gaps

    if _total(4) <= avail:                      # 标准 "[ 文案 ]"
        return ["[ " + lab + " ]" for lab in labels]
    if _total(3) <= avail:                      # 紧凑 " [文案]"
        return [" [" + lab + "]" for lab in labels]
    budget = avail - gaps - 3 * n               # 留给文案本身的列
    if budget < n:                              # 连每枚 1 列都排不下
        return None
    wide = [W.dw(lab) for lab in labels]
    base = budget // n
    allow = [min(w, base) for w in wide]
    cur = sum(allow)
    while cur < budget:                         # 余量优先补还被截得最多的
        idx, need = -1, 0
        for i in range(n):
            if allow[i] < wide[i] and wide[i] - allow[i] > need:
                idx, need = i, wide[i] - allow[i]
        if idx < 0:
            break
        allow[idx] += 1
        cur += 1

    def _shrink(lab, cols):
        if W.dw(lab) <= cols:
            return lab
        if cols >= 3:
            return _ellipsis(lab, cols)
        # 1–2 列：``trunc`` 在这里放不下宽字符，只剩一个 "…"；短前缀（CJK 首字
        # 占满 2 列）比所有按钮都长成 "[…]" 更能让用户区分选项。
        out = ""
        for ch in lab:
            if W.dw(out + ch) > cols:
                break
            out += ch
        return out or "…"

    segs = []
    for i, lab in enumerate(labels):
        if allow[i] >= wide[i]:                 # 仍完整：不加序号，观感不变
            segs.append(" [" + lab + "]")
            continue
        # [2026-11-12 修·同名前缀无法区分] 截断态补序号 ``[1允…]``：只从该枚
        # 自己的文案预算里借列，行宽与未编号时逐列相同；完整标签不进这里。
        num = str(i + 1)
        room = allow[i] - W.dw(num)
        # ``room < 3`` 时加序号会把文案压成「无省略号的首字」（``[1批]``），
        # 等于让截断看起来像完整标签——那违反「明确省略」这条底线。宁可
        # 这一枚不带序号，也不能丢掉省略号标记。
        if room < 3:
            segs.append(" [" + _shrink(lab, allow[i]) + "]")
            continue
        segs.append(" [" + num + _shrink(lab, room) + "]")
    return segs


def seg_is_full(seg, label):
    """按钮段是否**完整**承载了 label（标准 ``[ 文案 ]`` 与紧凑 `` [文案]`` 都算）。

    [2026-11-12 修·按钮宽度契约] 放不下时可以画省略号，但**只有完整标签才可点**：
    被截断的按钮点下去提交的是用户看不全的那条命令，等于让一次盲目点击执行
    一个看不见的选项。本函数是「可点」的唯一判据，``Dialog._hit``、
    ``ask_card`` 的 spans、``_legacy_ask`` 的 spans 都读它，避免三处各判一套。
    """
    label = str(label)
    return seg in ("[ " + label + " ]", " [" + label + "]")


class Dialog(Widget):
    """对话框：圆角边框 + 标题 + 正文 + 按钮行。

    正文选择**折行**：对话框的正文就是信息本身，裁剪会直接吃掉用户需要读的内容；
    它的高度本来就可以随内容增长（受 ``max_h`` 约束）。按钮行只占一行。

    按钮宽度契约（2026-11-12）：**可点的按钮必须能读全**。
      · 文案完整（标准 ``[ 文案 ]`` 或紧凑 `` [文案]``）→ 可点；
      · 文案被截断（带省略号）→ 照画但不可点，点它不会提交一条看不全的命令；
      · 只剩省略号的空壳 ``[…]`` → 不画、也不可点。
    提问卡片传 ``fit_buttons=True``：按钮文案按 :func:`fit_button_segs` 压缩，
    保证全部画得下（后几枚在窄屏可能被截断，那就只作展示、不参与鼠标命中）。
    """

    def __init__(self, title, body="", buttons=None, focused_button=0, tokens=None,
                 width=None, button_fg=None, fit_buttons=False):
        super().__init__(tokens)
        self.title = str(title)
        if isinstance(body, (list, tuple)):
            self.body = "\n".join(str(b) for b in body)
        else:
            self.body = str(body)
        self.buttons = [(str(i), str(l)) for i, l in (buttons or _default_buttons())]
        self.focused = int(focused_button)
        # [2026-11-10 渲染接线] 允许外部强制卡片宽度；按钮前景可单独指派
        # 令牌（选中态只加背景、前景不动，见 _button_cells）。
        self.force_width = None if width is None else int(width)
        self.button_fg = str(button_fg) if button_fg else "fg"
        self.fit_buttons = bool(fit_buttons)

    # -- 几何 ---------------------------------------------------
    def _width(self, max_w):
        if self.force_width:
            return min(int(max_w), max(20, int(self.force_width)))
        content = W.dw(self.title)
        for line in self.body.split("\n"):
            content = max(content, W.dw(line))
        buttons = 0
        for _bid, label in self.buttons:
            buttons += W.dw(label) + 4 + 1
        content = max(content, max(0, buttons - 1))
        return min(int(max_w), max(20, content + 4))

    def _geometry(self, max_w, max_h):
        w = self._width(max_w)
        inner = max(0, w - 4)
        wrapped = _wrap_text(self.body, inner) if inner > 0 else [""]
        want = 2 + max(1, len(wrapped)) + (1 if self.buttons else 0)
        h = max(1, min(int(max_h), want))
        btn_row = (h - 2) if (self.buttons and h >= 3) else None
        body_budget = max(0, (btn_row if btn_row is not None else h - 1) - 1)
        return w, h, inner, wrapped, btn_row, body_budget

    # -- 部件 ---------------------------------------------------
    def _border_top(self, w):
        tl = self._glyph("top")
        tr = self._glyph("topright")
        hz = self._glyph("horiz")
        title = _ellipsis(self.title, max(0, w - 6))
        fill = max(0, w - 5 - W.dw(title))
        return (self._paint(tl + hz + " ", "border")
                + self._paint(title, "fg.strong", bold=True)
                + self._paint(" " + hz * fill + tr, "border"))

    def _border_bottom(self, w):
        bl = self._glyph("bottom")
        br = self._glyph("bottomright")
        hz = self._glyph("horiz")
        return self._paint(bl + hz * max(0, w - 2) + br, "border")

    def _side(self, content, inner):
        vert = self._paint(self._glyph("vert"), "border")
        return vert + " " + W.pad(content, inner) + " " + vert

    def _button_cells(self, w):
        inner = max(0, w - 4)
        cells, cur = [], 0
        segs = None
        if self.fit_buttons and self.buttons:
            segs = fit_button_segs([label for _bid, label in self.buttons], inner)
        if segs is not None:
            for idx, (bid, label) in enumerate(self.buttons):
                seg = segs[idx]
                seg_w = W.dw(seg)
                role = self.tokens.get(self.button_fg) or "fg"
                if idx == self.focused:
                    styled = _focus(seg, role=role)
                else:
                    styled = self._paint(seg, self.button_fg)
                cells.append({"id": bid, "start": cur, "end": cur + seg_w,
                              "seg": styled, "full": seg_is_full(seg, label)})
                cur += seg_w + 1
            return cells
        for idx, (bid, label) in enumerate(self.buttons):
            room = inner - cur
            # [2026-11-11 修·空按钮] 旧阈值 4 会画出 "[  ]"：文案被裁成空串，
            # 屏幕上看不出点的是什么，键盘却仍能选中并提交整条标签。5 列是
            # "[ " + 至少 1 列 + " ]" 的最小可读宽度。
            if room < 5:
                break
            text = _ellipsis(label, max(0, room - 4))
            # [2026-11-12 修·空壳] 5 列只剩一个省略号（``[…]``）：没有任何
            # 语义，画出来只会被当成可点的按钮。直接不画。
            if not text or text == S.glyph("ellipsis"):
                break
            seg = "[ " + text + " ]"
            seg_w = W.dw(seg)
            role = self.tokens.get(self.button_fg) or "fg"
            if idx == self.focused:
                # [2026-11-10 修·选中高亮吞掉相邻按钮] 必须把**纯文本**交给
                # ``_focus``：它给已上色文本染色时会在每个 ``\x1b[0m`` 后补回
                # 背景序列，尾部那次补回会越过本按钮，把分隔空格、下一个按钮
                # 甚至整行留白都刷成选中底色（``[ 批准 ] [ 拒绝 ]`` 同底看起来
                # 就是两个按钮叠在一起）。旧提问面板一直是 ``_focus(纯文本)``：
                # 前景参数 + 背景参数合在同一条 SGR 里，reset 正好落在
                # ``]`` 之后，高亮与按钮等宽。这里按旧样式恢复，不再两条风格并存。
                styled = _focus(seg, role=role)
            else:
                styled = self._paint(seg, self.button_fg)
            cells.append({"id": bid, "start": cur, "end": cur + seg_w,
                          "seg": styled, "full": text == label})
            cur += seg_w + 1
        return cells

    def _button_line(self, w):
        cells = self._button_cells(w)
        inner = max(0, w - 4)
        parts, cur = [], 0
        for cell in cells:
            parts.append(" " * (cell["start"] - cur))
            parts.append(cell["seg"])
            cur = cell["end"]
        parts.append(" " * max(0, inner - cur))
        return "".join(parts)

    def _body_rows(self, wrapped, budget, inner):
        if budget <= 0:
            return []
        rows = list(wrapped[:budget])
        if len(wrapped) > budget and rows:
            mark = self._glyph("ellipsis")
            rows[-1] = _ellipsis(rows[-1] + " " + mark, inner)
        return rows

    # -- 契约 ---------------------------------------------------
    def _size(self, max_w, max_h):
        w, h, _inner, _wrapped, _row, _budget = self._geometry(max_w, max_h)
        return (w, h)

    def _rows(self, max_w, max_h):
        w, h, inner, wrapped, btn_row, budget = self._geometry(max_w, max_h)
        out = [None] * h
        out[0] = self._border_top(w)
        if h >= 2:
            out[h - 1] = self._border_bottom(w)
        for k, line in enumerate(self._body_rows(wrapped, budget, inner)):
            y = 1 + k
            if y >= h - 1 and h >= 2:
                break
            out[y] = self._side(self._paint(line, "fg"), inner)
        if btn_row is not None:
            out[btn_row] = self._side(self._button_line(w), inner)
        for i in range(h):
            if out[i] is None:
                out[i] = self._side("", inner)
        return out

    def _hit(self, x, y, w, h):
        _w, _h, _inner, _wrapped, btn_row, _budget = self._geometry(w, h)
        if btn_row is None or y != btn_row:
            return None
        if x < 2:
            return None
        for cell in self._button_cells(w):
            if not cell.get("full", True):
                continue                      # 截断按钮只作展示，不参与命中
            if 2 + cell["start"] <= x < 2 + cell["end"]:
                return "btn:" + cell["id"]
        return None


class Toast(Widget):
    """单行提示：图标 + 文案 + 可选关闭符。

    超长文案裁剪并保留关闭符：Toast 是「一眼扫过」的短提示，
    换行会让它挤占正文；关闭符比后半句话更重要。
    """

    _LEVELS = {
        "info": ("bullet", "fg"),
        "ok": ("ok", "ok"),
        "warn": ("warn", "warn"),
        "error": ("cross", "error"),
    }

    def __init__(self, text, level="info", closable=True, tokens=None):
        super().__init__(tokens)
        self.text = str(text)
        self.level = str(level) if str(level) in self._LEVELS else "info"
        self.closable = bool(closable)

    def _reserve(self):
        return 6 if self.closable else 4

    def _text_budget(self, w):
        return max(0, int(w) - self._reserve())

    def _width(self, max_w):
        return min(int(max_w), max(8, W.dw(self.text) + self._reserve()))

    def _size(self, max_w, max_h):
        return (self._width(max_w), 1)

    def _rows(self, max_w, max_h):
        w = int(max_w)
        name, tone = self._LEVELS[self.level]
        icon = self._paint(self._glyph(name), tone, bold=True)
        text = _ellipsis(self.text, self._text_budget(w))
        line = " " + icon + " " + self._paint(text, "fg")
        if self.closable:
            line += " " + self._paint(self._glyph("cross"), "fg.dim")
        return [line]

    def _hit(self, x, y, w, h):
        if not self.closable:
            return None
        text_w = W.dw(_ellipsis(self.text, self._text_budget(w)))
        close_x = 4 + text_w
        return "close" if x == close_x else None


class Divider(Widget):
    """横向分隔线；可带居中标签。没有任何可交互元素。"""

    def __init__(self, label="", char=None, tokens=None):
        super().__init__(tokens)
        self.label = str(label)
        self._char = str(char) if char else ""

    def _rule(self):
        return self._char or self.tokens.get("glyph.divider") or self._glyph("horiz")

    def _size(self, max_w, max_h):
        return (int(max_w), 1)

    def _rows(self, max_w, max_h):
        w = int(max_w)
        rule = self._rule()
        if not self.label:
            return [self._paint(rule * w, "border")]
        label = " " + _ellipsis(self.label, max(0, w - 4)) + " "
        used = W.dw(label)
        left = max(0, (w - used) // 2)
        right = max(0, w - used - left)
        return [self._paint(rule * left, "border")
                + self._paint(label, "fg.dim")
                + self._paint(rule * right, "border")]

    def _hit(self, x, y, w, h):
        return None


def _default_buttons():
    """默认按钮文案：走 i18n key（翻译登记见 outputs/I18N-KEYS.md）。"""
    return [("ok", _ui_text("widget.dialog.ok")),
            ("cancel", _ui_text("widget.dialog.cancel"))]

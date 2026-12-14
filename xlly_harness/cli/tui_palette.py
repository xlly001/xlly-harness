# -*- coding: utf-8 -*-
"""TUI 语义配色引擎 v2（R136.91）：角色 → 主题 → SGR，附带可机器核验的可读性结论。

为什么再建一层
--------------
``cli/color.py`` 管「色值怎么变成转义序列」，``cli/ui_spec.py`` 管「60 多个用途色
分别是什么 RGB」，两者都缺少语义层：调用方只能按用途名挑色，换主题要逐个改色值，
也没法回答「这个前景压在默认底上够不够 4.5:1」。本模块只做三件事：

1. 只暴露 15 个语义角色（ok/warn/error/... + dfg/dbg），渲染层问「这是什么信息」；
2. 三套主题（dark / light / high-contrast）对同一角色给不同 RGB，角色集合完全一致；
3. 把 WCAG 对比度、降级量化误差、红绿色盲模拟都做成可断言的纯函数。

读只不改
--------
``cli/color.py``、``cli/ui_spec.py``、``cli/tui_roles.py`` 本轮只读：本模块复用
``ui_spec.rel_lum/contrast/_xterm/_xterm_rgb/GLYPHS``，不修改它们，也不接管它们的
主题切换。``ui_spec`` 仍是现有渲染路径，本模块是并行可验证的语义层。

降级链
------
truecolor(24bit) → 256(xterm 索引) → 16(ANSI 命名色) → none(纯文本 + 符号)。
256/16 的显示色由 :func:`rgb_at_level` 反算，报告里给出量化后的实际 RGB 与对比度
损失；none 档不输出任何 SGR，关键角色仍保留 ✓/▲/✗ 等符号，信息不靠颜色单独承载。

零第三方依赖；用户可见文案不写死在本模块，角色标签只暴露 i18n key
（``ROLE_LABEL_KEYS``），由调用方注入翻译器。
"""
from __future__ import annotations

from itertools import combinations

from . import ui_spec as U

# ═══════════════════════════════════════════════════════
# 一、语义角色
# ═══════════════════════════════════════════════════════
#: 全部语义角色。三套主题必须逐一对齐这 15 个名字，不许少也不许多。
ROLES = (
    "ok", "warn", "error", "info", "muted", "link",
    "selected", "focus", "border", "surface", "surface_alt",
    "text", "text_dim", "dfg", "dbg",
)

#: 属于「背景」的角色；其余按前景处理。
BG_ROLES = ("dbg", "surface", "surface_alt", "selected")

#: 需要符号冗余的角色（颜色不可用时仍能区分）。
SYMBOL_ROLES = ("ok", "warn", "error", "info", "link", "selected", "focus")

#: 角色 → (口径, 阈值)。
#:   body    = 正文级文字，WCAG AA 4.5:1
#:   decor   = 大字/装饰性元素，WCAG AA 3.0:1
#:   surface = 背景层次，用「对比度 ≥1.15 或 RGB 通道差 ≥40」判可分
#:   base    = 默认背景自身，恒为 1.0
ROLE_RULE = {
    "ok": ("body", 4.5), "warn": ("body", 4.5), "error": ("body", 4.5),
    "info": ("body", 4.5), "muted": ("body", 4.5), "link": ("body", 4.5),
    "text": ("body", 4.5), "text_dim": ("body", 4.5), "dfg": ("body", 4.5),
    "focus": ("decor", 3.0), "border": ("decor", 3.0),
    "selected": ("surface", 1.15), "surface": ("surface", 1.15),
    "surface_alt": ("surface", 1.15), "dbg": ("base", 1.0),
}

#: 背景层次的可分下限（与 ui_spec._distinguishable 同口径）。
SURFACE_MIN_CONTRAST = 1.15
SURFACE_DELTA = 40

#: 角色 → i18n key。本轮不改 ``i18n.py`` / ``i18n_data/*``，key 作为合并清单
#: 落在 ``outputs/I18N-KEYS.md``；调用方注入翻译器后才显示本地化标签。
ROLE_LABEL_KEYS = {"%s" % r: "palette.role.%s" % r for r in ROLES}

#: 角色 → (Unicode 字形, 纯 ASCII 备选)。复用 ui_spec.GLYPHS，避免第二份字形表。
GLYPHS = {
    "ok": U.GLYPHS["ok"],
    "warn": U.GLYPHS["warn"],
    "error": U.GLYPHS["cross"],
    "info": ("ℹ", "i"),
    "link": U.GLYPHS["arrow"],
    "selected": U.GLYPHS["code_badge"],
    "focus": U.GLYPHS["tool_dot"],
    "border": U.GLYPHS["vert"],
    "muted": ("·", "."),
    "surface": ("▤", "="),
    "surface_alt": ("▥", "="),
}

# ═══════════════════════════════════════════════════════
# 二、三套主题
# ═══════════════════════════════════════════════════════
# 设计顺序：先定 dbg/dfg，再定正文角色（必须 ≥4.5），最后定装饰与背景层。
# 状态三色额外约束：红绿色盲模拟后仍要有「对比度 ≥1.2 或亮度差 ≥0.03」的冗余。
THEMES = {
    "dark": {
        "dbg": (0x0B, 0x0F, 0x15),
        "surface": (0x1B, 0x22, 0x2C),
        "surface_alt": (0x28, 0x33, 0x41),
        "dfg": (0xD8, 0xE8, 0xF2),
        "text": (0xE3, 0xED, 0xF6),
        "text_dim": (0x9A, 0xA9, 0xBC),
        "muted": (0x8F, 0xA0, 0xB4),
        "ok": (0x34, 0xD3, 0x99),
        "warn": (0xFF, 0xD8, 0x4D),
        "error": (0xFF, 0x5C, 0x6C),
        "info": (0x7C, 0xC4, 0xFF),
        "link": (0x79, 0xC0, 0xFF),
        "selected": (0x8F, 0x4A, 0x0C),
        "focus": (0xFF, 0xD1, 0x66),
        "border": (0x5A, 0x6D, 0x85),
    },
    "light": {
        "dbg": (0xE6, 0xEB, 0xF2),
        "surface": (0xFA, 0xFB, 0xFD),
        "surface_alt": (0xFF, 0xFF, 0xFF),
        "dfg": (0x1F, 0x2A, 0x36),
        "text": (0x1B, 0x24, 0x30),
        "text_dim": (0x45, 0x56, 0x6B),
        "muted": (0x56, 0x68, 0x7E),
        "ok": (0x00, 0x57, 0x4B),
        "warn": (0x96, 0x5A, 0x00),
        "error": (0xA0, 0x10, 0x30),
        "info": (0x14, 0x59, 0x9E),
        "link": (0x14, 0x59, 0x9E),
        "selected": (0xF0, 0xB2, 0x7A),
        "focus": (0x7B, 0x3F, 0xA0),
        "border": (0x6B, 0x7A, 0x8E),
    },
    "high-contrast": {
        "dbg": (0x00, 0x00, 0x00),
        "surface": (0x16, 0x16, 0x16),
        "surface_alt": (0x24, 0x24, 0x24),
        "dfg": (0xFF, 0xFF, 0xFF),
        "text": (0xFF, 0xFF, 0xFF),
        "text_dim": (0xD6, 0xD6, 0xD6),
        "muted": (0xC0, 0xC0, 0xC0),
        "ok": (0x00, 0xE6, 0x76),
        "warn": (0xFF, 0xEA, 0x00),
        "error": (0xFF, 0x17, 0x44),
        "info": (0x66, 0xB2, 0xFF),
        "link": (0x66, 0xB2, 0xFF),
        "selected": (0x7A, 0x3E, 0x00),
        "focus": (0xFF, 0xFF, 0x00),
        "border": (0xA0, 0xA0, 0xA0),
    },
}

#: 颜色档位，由高到低。
LEVELS = ("truecolor", "256", "16", "none")

#: 复合场景：前景角色压在指定背景角色上时的最低对比度。
COMPOSITES = (
    ("text", "surface", 4.5),
    ("text", "surface_alt", 4.5),
    ("text", "selected", 4.5),
    ("dfg", "selected", 4.5),
    ("text_dim", "surface", 4.5),
    ("border", "surface", 3.0),
)

#: 16 色 ANSI 命名色 → 标准 xterm RGB。
ANSI16 = (
    ("30", (0, 0, 0)), ("31", (128, 0, 0)), ("32", (0, 128, 0)),
    ("33", (128, 128, 0)), ("34", (0, 0, 128)), ("35", (128, 0, 128)),
    ("36", (0, 128, 128)), ("37", (192, 192, 192)),
    ("90", (128, 128, 128)), ("91", (255, 0, 0)), ("92", (0, 255, 0)),
    ("93", (255, 255, 0)), ("94", (0, 0, 255)), ("95", (255, 0, 255)),
    ("96", (0, 255, 255)), ("97", (255, 255, 255)),
)

#: 红绿色盲模拟矩阵（Viénot/Brettel 近似，作用于线性 RGB）。
CVD_MATRICES = {
    "protanopia": (
        (0.152286, 1.052583, -0.204868),
        (0.114503, 0.786281, 0.099216),
        (-0.003882, -0.048116, 1.051998),
    ),
    "deuteranopia": (
        (0.367322, 0.860646, -0.227968),
        (0.280085, 0.672501, 0.047413),
        (-0.011820, 0.042940, 0.968881),
    ),
}

#: 色盲模拟后的冗余下限：对比度 ≥1.2 或相对亮度差 ≥0.03。
CVD_MIN_CONTRAST = 1.2
CVD_MIN_LUMA = 0.03

# ═══════════════════════════════════════════════════════
# 三、现有配色覆盖映射（证明语义层能表达全部既有用途色）
# ═══════════════════════════════════════════════════════
#: ``ui_spec.ROLES`` → 语义前景角色。
LEGACY_FG_MAP = {
    "text": "text", "text.strong": "dfg", "text.dim": "text_dim",
    "text.faint": "muted", "sel.text": "dfg", "rail": "ok", "user": "info",
    # 实底胶囊的字：同为「压在选中类底上的正文」，语义归 dfg（默认前景族），
    # 与 sel.text 同族；它与 sel.solid 成对使用，不代表它能在 canvas 上阅读。
    "sel.solid.text": "dfg",
    "think.text": "text_dim", "think.edge": "info", "accent": "focus",
    "info": "info", "ok": "ok", "warn": "warn", "error": "error",
    "magic": "focus", "heading1": "info", "heading2": "info",
    "heading3": "focus", "heading4": "text", "inline.code": "ok",
    "link": "link", "bullet": "info", "quote": "muted",
    "table.header": "info", "table.border": "border", "hud.line": "border",
    "code.num": "muted", "code.num.key": "text_dim", "code.sep": "border",
    "code.python": "info", "code.shell": "ok", "code.js": "warn",
    "code.data": "focus", "code.web": "warn", "code.default": "info",
    "tool.cmd": "info", "tool.read": "ok", "tool.write": "warn",
    "tool.net": "info", "tool.env": "ok", "tool.phone": "focus",
    "tool.memory": "focus", "tool.config": "focus", "tool.agent": "warn",
    "tool.render": "warn", "block.user": "info", "block.assistant": "ok",
    "block.thinking": "focus", "block.tool": "info", "block.result": "info",
    "block.notice": "info", "block.warn": "warn", "block.error": "error",
    "block.meta": "muted", "block.plan": "ok", "block.approval": "warn",
    "diff.add": "ok", "diff.del": "error", "mode.build": "ok",
    "mode.plan": "focus", "mode.goal": "info", "mode.chat": "muted",
    "hud.key": "muted", "hud.val": "text",
}

#: ``ui_spec.BG_ROLES`` → 语义背景角色。
LEGACY_BG_MAP = {
    "canvas": "dbg", "sunken": "surface", "surface": "surface",
    "elevated": "surface_alt", "sel": "selected",
    # 实底胶囊的底：与 sel 同属「选中类实底」家族，语义归 selected。
    # 注意这里**故意**与 "sel" 映到同一个名字：16 色档下二者都退化成 ANSI 43
    # 黄底（`sel.solid` 与 `sel` 同底），胶囊只靠前景区分（深字 30 vs 原前景）。
    # 看见两个角色映到同一个名字时不要以为是写错了去「修」——这是 16 色档的
    # 真实形态，改了就破坏胶囊在低色深下的隔离。
    "sel.solid": "selected",
    "block.user": "dbg",
    "block.hover": "surface_alt", "block.flash": "selected",
    "block.thinking": "dbg", "block.tool": "dbg", "block.result": "dbg",
    "block.notice": "dbg", "block.warn": "dbg", "block.error": "dbg",
    "popup": "surface",
}

# ═══════════════════════════════════════════════════════
# 四、基础查询
# ═══════════════════════════════════════════════════════


def theme_names():
    """可用主题名（顺序固定，供 UI 枚举）。"""
    return tuple(THEMES)


def role_names():
    """全部语义角色（顺序固定）。"""
    return ROLES


def palette(theme="dark"):
    """取某主题的 ``{角色: RGB}``；未知主题显式报错，不静默回退。"""
    try:
        return THEMES[str(theme)]
    except KeyError:
        raise KeyError("unknown theme: %r (available: %s)"
                       % (theme, ", ".join(THEMES))) from None


def role_rgb(theme, role):
    """某主题下某角色的 RGB；未知角色显式报错。"""
    pal = palette(theme)
    try:
        return pal[str(role)]
    except KeyError:
        raise KeyError("unknown role: %r (available: %s)"
                       % (role, ", ".join(ROLES))) from None


def to_hex(rgb):
    """``(r, g, b)`` → ``#RRGGBB``。"""
    return "#%02X%02X%02X" % tuple(int(c) for c in rgb)


def luminance(rgb):
    """WCAG 相对亮度（复用 ui_spec 唯一实现）。"""
    return U.rel_lum(rgb)


def contrast(a, b):
    """WCAG 对比度（复用 ui_spec 唯一实现）。"""
    return U.contrast(a, b)


# ═══════════════════════════════════════════════════════
# 五、结构校验
# ═══════════════════════════════════════════════════════


def validate_palette(themes=None):
    """校验三套主题的角色集合一致、色值合法、同一角色跨主题取值不同。

    ``themes`` 仅供测试注入坏样本；默认校验 :data:`THEMES`。
    返回错误字符串列表；空列表 = 通过。不抛异常，便于报告一次性列全。
    """
    themes = THEMES if themes is None else themes
    errors = []
    for name, pal in themes.items():
        missing = [r for r in ROLES if r not in pal]
        extra = [r for r in pal if r not in ROLES]
        if missing:
            errors.append("%s: missing roles %s" % (name, missing))
        if extra:
            errors.append("%s: extra roles %s" % (name, extra))
        for role, rgb in pal.items():
            if (not isinstance(rgb, tuple) or len(rgb) != 3
                    or any(not isinstance(c, int) or not 0 <= c <= 255 for c in rgb)):
                errors.append("%s.%s: invalid rgb %r" % (name, role, rgb))
    for role in ROLES:
        seen = {}
        for name, pal in themes.items():
            rgb = pal.get(role)
            if rgb is not None:
                seen.setdefault(rgb, []).append(name)
        if len(seen) != len(themes):
            dup = [names for names in seen.values() if len(names) > 1]
            errors.append("role %s: same value across themes %s" % (role, dup))
    return errors


def legacy_coverage():
    """现有 ``ui_spec`` 用途色是否全部有语义落点。"""
    fg_missing = sorted(set(U.ROLES) - set(LEGACY_FG_MAP))
    bg_missing = sorted(set(U.BG_ROLES) - set(LEGACY_BG_MAP))
    invalid = sorted({v for v in list(LEGACY_FG_MAP.values())
                      + list(LEGACY_BG_MAP.values()) if v not in ROLES})
    return {
        "fg_total": len(U.ROLES),
        "bg_total": len(U.BG_ROLES),
        "fg_missing": fg_missing,
        "bg_missing": bg_missing,
        "invalid_targets": invalid,
        "complete": not (fg_missing or bg_missing or invalid),
    }


def legacy_color(theme, name, bg=False):
    """现有用途色在语义层里的落点：``(语义角色, 该角色的 RGB)``。"""
    table = LEGACY_BG_MAP if bg else LEGACY_FG_MAP
    role = table[str(name)]
    return role, role_rgb(theme, role)


# ═══════════════════════════════════════════════════════
# 六、对比度矩阵
# ═══════════════════════════════════════════════════════


def contrast_matrix(theme="dark"):
    """全角色 × 默认背景的对比度矩阵（逐项给数值与判定）。"""
    pal = palette(theme)
    base = pal["dbg"]
    rows = []
    for role in ROLES:
        rgb = pal[role]
        kind, threshold = ROLE_RULE[role]
        ratio = U.contrast(rgb, base)
        delta = max(abs(a - b) for a, b in zip(rgb, base))
        ok = ratio >= threshold
        if kind == "surface":
            ok = ok or delta >= SURFACE_DELTA
        rows.append({
            "theme": theme, "role": role, "kind": kind,
            "rgb": rgb, "hex": to_hex(rgb), "luminance": U.rel_lum(rgb),
            "ratio": ratio, "threshold": threshold, "delta": delta, "ok": ok,
        })
    return rows


def composite_matrix(theme="dark"):
    """前景压在面板/选中底上的复合对比度。"""
    pal = palette(theme)
    rows = []
    for fg, bg, threshold in COMPOSITES:
        ratio = U.contrast(pal[fg], pal[bg])
        rows.append({
            "theme": theme, "fg": fg, "bg": bg, "ratio": ratio,
            "threshold": threshold, "ok": ratio >= threshold,
        })
    return rows


def contrast_failures(theme="dark"):
    """不达标项明细（基线与复合场景合并）；空列表 = 全绿。"""
    bad = [r for r in contrast_matrix(theme) if not r["ok"]]
    bad += [r for r in composite_matrix(theme) if not r["ok"]]
    return bad


# ═══════════════════════════════════════════════════════
# 七、降级链
# ═══════════════════════════════════════════════════════


def nearest_16(rgb, bg=False):
    """RGB → 最近的 ANSI 16 色代码（RGB 欧氏距离，同距取靠前）。"""
    target = tuple(int(c) for c in rgb)
    code, _ = min(ANSI16, key=lambda item: sum(
        (a - b) ** 2 for a, b in zip(item[1], target)))
    return str(int(code) + 10) if bg else code


def rgb_at_level(rgb, level):
    """该档位实际显示出来的 RGB；``none`` 返回 ``None``。"""
    if level == "truecolor":
        return tuple(int(c) for c in rgb)
    if level == "256":
        return U._xterm_rgb(U._xterm(tuple(int(c) for c in rgb)))
    if level == "16":
        code = nearest_16(rgb)
        return next(r for c, r in ANSI16 if c == code)
    return None


def degrade(rgb, level="truecolor", bg=False):
    """RGB → 该档位下的 SGR 参数列表（不含 ``\\x1b[`` 与 ``m``）。"""
    if level not in LEVELS:
        raise ValueError("unknown level: %r (available: %s)"
                         % (level, ", ".join(LEVELS)))
    if level == "none":
        return []
    prefix = "48" if bg else "38"
    if level == "truecolor":
        r, g, b = (int(c) for c in rgb)
        return [prefix, "2", str(r), str(g), str(b)]
    if level == "256":
        return [prefix, "5", str(U._xterm(tuple(int(c) for c in rgb)))]
    return [nearest_16(rgb, bg=bg)]


def sgr(rgb, level="truecolor", bg=False):
    """RGB → 完整转义序列；``none`` 档返回空串。"""
    params = degrade(rgb, level, bg=bg)
    return ("\x1b[" + ";".join(params) + "m") if params else ""


def symbol(role, ascii_only=False):
    """角色符号；没有符号的角色返回空串。"""
    pair = GLYPHS.get(str(role))
    if not pair:
        return ""
    return pair[1] if ascii_only else pair[0]


# ═══════════════════════════════════════════════════════
# 八、渲染
# ═══════════════════════════════════════════════════════


def paint(text, role, theme="dark", level="truecolor", bg_role=None,
          ascii_only=False, with_symbol=True):
    """按语义角色上色；关键角色自动前置符号。

    ``none`` 档只返回「符号 + 文本」，不泄漏任何裸转义序列。
    背景角色由 ``bg_role`` 指定，前景仍是 ``role``。
    """
    rgb = role_rgb(theme, role)
    params = degrade(rgb, level)
    if bg_role:
        params = params + degrade(role_rgb(theme, bg_role), level, bg=True)
    mark = symbol(role, ascii_only) if with_symbol else ""
    body = (mark + " " + str(text)) if mark else str(text)
    if level == "none" or not params:
        return body
    return "\x1b[" + ";".join(params) + "m" + body + "\x1b[0m"


#: 样张行内容。全部是「数据令牌」而非 UI 文案，因此不需要 i18n key。
SAMPLE_ROWS = {
    "ok": "job=build", "warn": "disk=92%", "error": "conn=refused",
    "info": "rel=0.44.5", "link": "doc=README.md", "selected": "item=3",
    "focus": "pane=chat", "border": "frame=1", "surface": "layer=panel",
    "surface_alt": "layer=raised", "text": "lorem=alpha",
    "text_dim": "lorem=beta", "muted": "note=gamma",
    "dfg": "fg=default", "dbg": "bg=default",
}


def render_sample(theme="dark", level="truecolor", ascii_only=False):
    """渲染同一份样张（15 行，覆盖全部角色）；返回行列表。"""
    rows = []
    for role in ROLES:
        token = SAMPLE_ROWS[role]
        if role in BG_ROLES:
            rows.append(paint(token, "text", theme, level, bg_role=role,
                              ascii_only=ascii_only, with_symbol=False))
        else:
            rows.append(paint(token, role, theme, level,
                              ascii_only=ascii_only,
                              with_symbol=role in SYMBOL_ROLES))
    return rows


def render_sample_text(theme="dark", level="truecolor", ascii_only=False):
    """样张的单字符串形式（行尾不带换行）。"""
    return "\n".join(render_sample(theme, level, ascii_only=ascii_only))


# ═══════════════════════════════════════════════════════
# 九、红绿色盲模拟
# ═══════════════════════════════════════════════════════


def _to_linear(v):
    v = float(v) / 255.0
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def _to_srgb(v):
    v = max(0.0, min(1.0, v))
    return v * 12.92 if v <= 0.0031308 else 1.055 * v ** (1.0 / 2.4) - 0.055


def simulate_cvd(rgb, kind="deuteranopia"):
    """模拟红绿色盲后的 RGB（线性空间乘矩阵，再夹到 sRGB 0..255）。"""
    try:
        matrix = CVD_MATRICES[str(kind)]
    except KeyError:
        raise KeyError("unknown cvd kind: %r (available: %s)"
                       % (kind, ", ".join(CVD_MATRICES))) from None
    linear = [_to_linear(c) for c in rgb]
    out = [sum(matrix[i][j] * linear[j] for j in range(3)) for i in range(3)]
    return tuple(int(round(_to_srgb(x) * 255)) for x in out)


def cvd_report(theme="dark"):
    """ok/warn/error 在两种红绿色盲下的区分度结论。"""
    pal = palette(theme)
    pairs = []
    for a, b in combinations(("ok", "warn", "error"), 2):
        row = {
            "pair": "%s / %s" % (a, b),
            "symbols": (symbol(a), symbol(b)),
            "symbols_distinct": symbol(a) != symbol(b),
            "kinds": {},
        }
        for kind in CVD_MATRICES:
            sa = simulate_cvd(pal[a], kind)
            sb = simulate_cvd(pal[b], kind)
            ratio = U.contrast(sa, sb)
            luma = abs(U.rel_lum(sa) - U.rel_lum(sb))
            row["kinds"][kind] = {
                "a": sa, "b": sb, "ratio": ratio, "luma_delta": luma,
                "color_ok": ratio >= CVD_MIN_CONTRAST or luma >= CVD_MIN_LUMA,
            }
        row["color_ok"] = all(k["color_ok"] for k in row["kinds"].values())
        row["ok"] = row["symbols_distinct"] or row["color_ok"]
        pairs.append(row)
    return {
        "theme": theme,
        "pairs": pairs,
        "all_ok": all(p["ok"] for p in pairs),
        "symbol_only": [p["pair"] for p in pairs
                        if not p["color_ok"] and p["symbols_distinct"]],
    }


# ═══════════════════════════════════════════════════════
# 十、i18n 入口
# ═══════════════════════════════════════════════════════


def label(role, translator=None):
    """角色标签的 i18n 取词入口。

    ``translator`` 形如 ``t(key) -> str``；不注入时返回 key 本身（与
    ``xlly_harness.i18n.t`` 缺 key 时的显式行为一致），绝不返回空串。
    """
    key = ROLE_LABEL_KEYS.get(str(role), "palette.role.%s" % role)
    return translator(key) if translator else key


def i18n_keys():
    """本模块需要的全部 i18n key（供合并清单/覆盖测试使用）。"""
    return tuple(ROLE_LABEL_KEYS[r] for r in ROLES)


def describe(theme="dark"):
    """主题诊断摘要（给 /status、报告脚本、自检用；不含自然语言）。

    这里同时调用校验、色盲、覆盖、i18n、样张与现有色落点，既是一次完整自检，
    也让这些公开助手在包内有真实调用者（避免变成「只有测试引用」的未接线候选）。
    """
    pal = palette(theme)
    return {
        "theme": theme,
        "roles": list(ROLES),
        "levels": list(LEVELS),
        "colors": {r: to_hex(pal[r]) for r in ROLES},
        "failures": len(contrast_failures(theme)),
        "validation": validate_palette(),
        "cvd": cvd_report(theme),
        "legacy": legacy_coverage(),
        "legacy_example": legacy_color(theme, "table.border"),
        "i18n_keys": list(i18n_keys()),
        "sample_none": render_sample_text(theme, "none"),
    }

# -*- coding: utf-8 -*-
"""TUI 设计令牌唯一事实源（R136.87 / T629–T633）。

本模块把散落在 ``ui_spec`` / ``color`` / ``tui_icons`` 里的颜色、间距、
边框、图标、字重收敛成一份**机器可校验**的 token 表。它不渲染任何东西，
只回答三件事：

1. 语义角色当前值是什么（``ROLE_TOKENS``）；
2. 新代码允许用的离散刻度有哪些（``SPACING_SCALE`` / ``BORDER_STYLES``）；
3. 这份 token 表与旧常量是否逐项对得上（``from_legacy()``）。

设计边界
--------
* **只建源、不接线**：``ui_spec`` / ``color`` / ``tui_icons`` / ``tui_roles``
  以及 ``cli/tui_*.py`` 本轮一个字节都不改，收敛由后续批次做；
* **不一致必须显形**：旧模块之间本来就冲突（例如错误图标 ``✗`` 与 ``×``），
  ``from_legacy()`` 把差异作为数据返回，禁止静默对齐；
* **零依赖**：纯标准库，且不在模块顶层 import 旧模块（避免将来接线成环）。

用法::

    from . import theme_tokens as T
    T.validate()            # -> [] 表示令牌表自身合法
    T.from_legacy()         # -> {"rows": [...], "counts": {...}}
    T.role_value("error")   # -> "#FF7A85"
    T.border_chars("unicode")["tl"]  # -> "╭"
"""
from __future__ import annotations

import ast
import os
import re

__all__ = [
    "TOKEN_VERSION", "ROLE_TOKENS", "ROLE_NAMES", "SPACING_SCALE",
    "SPACING_TOKENS", "BORDER_EDGES", "BORDER_STYLES", "ICON_TOKENS",
    "REQUIRED_ICON_ROLES", "default_theme", "role_value", "space_value",
    "border_chars", "icon_pair", "validate", "from_legacy",
]

TOKEN_VERSION = "1.0"

# ═══════════════════════════════════════════════════════
# 一、语义角色令牌（13 个）
# ═══════════════════════════════════════════════════════
# 值统一用 ``#RRGGBB``；颜色来源是 ``ui_spec`` 默认暗色主题。浅色主题
# 的运行期覆盖不复制进来 —— 那是渲染层的事，token 只定义**语义槽位**。
ROLE_TOKENS = (
    {"name": "text", "value": "#D8E8F2", "usage": "正文常规前景"},
    {"name": "text_dim", "value": "#93A1B5", "usage": "次要信息前景（三级文字的第二级）"},
    {"name": "muted", "value": "#6F8198", "usage": "提示/占位最弱一档（三级文字的第三级）"},
    {"name": "ok", "value": "#6EE7A0", "usage": "成功态（颜色 + ✓ 双编码）"},
    {"name": "warn", "value": "#FFC46B", "usage": "警告态（颜色 + ▲ 双编码）"},
    {"name": "error", "value": "#FF7A85", "usage": "错误态（颜色 + ✗ 双编码）"},
    {"name": "info", "value": "#7CC4FF", "usage": "信息态（中性提示，不与成功/警告抢色）"},
    {"name": "link", "value": "#79C0FF", "usage": "链接、可点击路径"},
    {"name": "selected", "value": "#8F4A0C", "usage": "选中行背景（只换底，前景一字节不动）"},
    {"name": "focus", "value": "#4D4D4D", "usage": "聚焦/悬停底候选（运行期按前景亮度挑选）"},
    {"name": "border", "value": "#566980", "usage": "边框、表格框线、分隔线前景"},
    {"name": "surface", "value": "#1B222C", "usage": "面板层背景（输入框/侧栏/卡片）"},
    {"name": "surface_alt", "value": "#283341", "usage": "浮起层背景（对话框/弹窗/浮层面板）"},
)

ROLE_NAMES = tuple(t["name"] for t in ROLE_TOKENS)

# ═══════════════════════════════════════════════════════
# 二、间距刻度（离散，禁止任意值）
# ═══════════════════════════════════════════════════════
#: 唯一合法刻度；padding/margin 只能取这里的值。
SPACING_SCALE = (0, 1, 2, 3, 4, 6, 8)

SPACING_TOKENS = (
    {"name": "0", "value": 0, "usage": "紧贴，无间距"},
    {"name": "1", "value": 1, "usage": "最小缝（图标与文字之间）"},
    {"name": "2", "value": 2, "usage": "行内标准间距（正文轨道、代码缩进）"},
    {"name": "3", "value": 3, "usage": "小节内间距"},
    {"name": "4", "value": 4, "usage": "区块间距"},
    {"name": "6", "value": 6, "usage": "面板内边距"},
    {"name": "8", "value": 8, "usage": "大区块间距、折行最小段宽"},
)

# ═══════════════════════════════════════════════════════
# 三、边框样式（每套恰好 8 个字符：4 角 + 4 边）
# ═══════════════════════════════════════════════════════
#: 八个槽位的固定顺序；序列化 / 校验都按它走，避免字典序漂移。
BORDER_EDGES = ("tl", "tr", "bl", "br", "top", "bottom", "left", "right")

# [2026-11-10 审计 §3.7 / §6.5-B 第二步] **未接线的第二套边框词表（标注「死」，暂不删）**：
# 渲染路径（`tui_text._box_*` / `tui_widgets.Dialog._border_*` /
# `tui_popup_view._popup_box_chars`）一律取 `ui_glyph.GLYPHS`，没有任何一帧从
# 这张表取字符；本表当前只被 `border_chars()`（无调用点）、`default_theme()`
# 的导出结构与 `tests/ui_tokens_doc_test.py` 的文档一致性检查读取。
# 它是「主题导出格式」还是「该删的死表」，等未接线模块的处置口径统一后再定；
# 本轮只标注、不删除、不改内容。
BORDER_STYLES = {
    "ascii": {
        "tl": "+", "tr": "+", "bl": "+", "br": "+",
        "top": "-", "bottom": "-", "left": "|", "right": "|",
    },
    "unicode": {
        "tl": "╭", "tr": "╮", "bl": "╰", "br": "╯",
        "top": "─", "bottom": "─", "left": "│", "right": "│",
    },
}

# ═══════════════════════════════════════════════════════
# 四、图标令牌（每个角色必须有 ascii 与 unicode 两版）
# ═══════════════════════════════════════════════════════
ICON_TOKENS = (
    {"name": "ok", "unicode": "✓", "ascii": "+", "usage": "成功"},
    {"name": "warn", "unicode": "▲", "ascii": "!", "usage": "警告"},
    {"name": "error", "unicode": "✗", "ascii": "x", "usage": "失败/错误"},
    {"name": "info", "unicode": "·", "ascii": ".", "usage": "提示/信息"},
    {"name": "bullet", "unicode": "•", "ascii": "-", "usage": "无序列表"},
    {"name": "arrow", "unicode": "→", "ascii": "->", "usage": "指向/意图旁白"},
    {"name": "quote", "unicode": "▎", "ascii": "|", "usage": "引用条"},
    {"name": "rail", "unicode": "▌", "ascii": "|", "usage": "正文左轨道"},
    {"name": "tool", "unicode": "●", "ascii": "*", "usage": "工具调用"},
    {"name": "result", "unicode": "⎿", "ascii": "->", "usage": "工具结果"},
    {"name": "ellipsis", "unicode": "…", "ascii": "...", "usage": "截断省略"},
    {"name": "focus", "unicode": "▸", "ascii": ">", "usage": "聚焦/当前项"},
    {"name": "user", "unicode": "△", "ascii": "^", "usage": "用户消息块"},
    {"name": "assistant", "unicode": "■", "ascii": "#", "usage": "助手正文块"},
    {"name": "thinking", "unicode": "◇", "ascii": "o", "usage": "思考块"},
    {"name": "plan", "unicode": "◆", "ascii": "*", "usage": "计划块"},
    {"name": "approval", "unicode": "?", "ascii": "?", "usage": "审批请求块"},
    {"name": "diff_add", "unicode": "+", "ascii": "+", "usage": "diff 新增"},
    {"name": "diff_del", "unicode": "-", "ascii": "-", "usage": "diff 删除"},
)

REQUIRED_ICON_ROLES = tuple(t["name"] for t in ICON_TOKENS)

# ═══════════════════════════════════════════════════════
# 五、旧常量绑定（文件:符号 必须能在磁盘上复核）
# ═══════════════════════════════════════════════════════
#: 锚 = ``(file, symbols)``：符号名必须在声明文件里**真实定义**（AST 顶层
#: 赋值，``from ... import`` 的重导出别名不算），``legacy`` 记录绑定时的旧值
#: 快照。行号只用于人类阅读，由符号定义位置在运行期算出，不再写死——
#: 符号下沉到别的文件时只需改 ``file``，不会整表漂移。
_UI_SPEC = "xlly_harness/cli/ui_spec.py"
_UI_GLYPH = "xlly_harness/cli/ui_glyph.py"
_TUI_ICONS = "xlly_harness/cli/tui_icons.py"

LEGACY_BINDINGS = {
    "role.text": {
        "kind": "role", "ref": "text", "file": _UI_SPEC,
        "symbols": ('ROLES["text"]',), "legacy": ("#D8E8F2",),
    },
    "role.text_dim": {
        "kind": "role", "ref": "text.dim", "file": _UI_SPEC,
        "symbols": ('ROLES["text.dim"]',), "legacy": ("#93A1B5",),
    },
    "role.muted": {
        "kind": "role", "ref": "text.faint", "file": _UI_SPEC,
        "symbols": ('ROLES["text.faint"]',), "legacy": ("#6F8198",),
        "note": "旧别名 ALIASES['muted'] 指向 text.dim，与本 token 取值不同层级",
    },
    "role.ok": {
        "kind": "role", "ref": "ok", "file": _UI_SPEC,
        "symbols": ('ROLES["ok"]',), "legacy": ("#6EE7A0",),
    },
    "role.warn": {
        "kind": "role", "ref": "warn", "file": _UI_SPEC,
        "symbols": ('ROLES["warn"]',), "legacy": ("#FFC46B",),
    },
    "role.error": {
        "kind": "role", "ref": "error", "file": _UI_SPEC,
        "symbols": ('ROLES["error"]',), "legacy": ("#FF7A85",),
    },
    "role.info": {
        "kind": "role", "ref": "info", "file": _UI_SPEC,
        "symbols": ('ROLES["info"]',), "legacy": ("#7CC4FF",),
    },
    "role.link": {
        "kind": "role", "ref": "link", "file": _UI_SPEC,
        "symbols": ('ROLES["link"]',), "legacy": ("#79C0FF",),
    },
    "role.selected": {
        "kind": "role", "ref": "sel", "bg": True, "file": _UI_SPEC,
        "symbols": ('BG_ROLES["sel"]',), "legacy": ("#8F4A0C",),
    },
    "role.surface": {
        "kind": "role", "ref": "surface", "bg": True, "file": _UI_SPEC,
        "symbols": ('BG_ROLES["surface"]',), "legacy": ("#1B222C",),
    },
    "role.surface_alt": {
        "kind": "role", "ref": "elevated", "bg": True, "file": _UI_SPEC,
        "symbols": ('BG_ROLES["elevated"]',), "legacy": ("#283341",),
        "note": "旧名 elevated；另有 popup/sunken 两个相邻层，本轮不并表",
    },
    "role.border": {
        "kind": "role", "ref": "table.border", "file": _UI_SPEC,
        "symbols": ('ROLES["table.border"]',), "legacy": ("#566980",),
    },
    "space.2": {
        "kind": "spacing", "refs": ("RAIL_W", "INDENT"), "file": _UI_SPEC,
        "symbols": ("RAIL_W", "INDENT"), "legacy": (2, 2),
    },
    "space.8": {
        "kind": "spacing", "refs": ("WRAP_MIN",), "file": _UI_SPEC,
        "symbols": ("WRAP_MIN",), "legacy": (8,),
    },
    "border.ascii": {
        "kind": "border", "idx": 1, "file": _UI_GLYPH,
        "symbols": ('GLYPHS["top"]', 'GLYPHS["topright"]', 'GLYPHS["bottom"]',
                    'GLYPHS["bottomright"]', 'GLYPHS["horiz"]', 'GLYPHS["vert"]'),
        "legacy": ("++++--||",),
    },
    "border.unicode": {
        "kind": "border", "idx": 0, "file": _UI_GLYPH,
        "symbols": ('GLYPHS["top"]', 'GLYPHS["topright"]', 'GLYPHS["bottom"]',
                    'GLYPHS["bottomright"]', 'GLYPHS["horiz"]', 'GLYPHS["vert"]'),
        "legacy": ("╭╮╰╯──││",),
    },
    "icon.ok": {
        "kind": "glyph", "ref": "ok", "file": _UI_GLYPH,
        "symbols": ('GLYPHS["ok"]',), "legacy": ("✓",),
    },
    "icon.warn": {
        "kind": "glyph", "ref": "warn", "file": _UI_GLYPH,
        "symbols": ('GLYPHS["warn"]',), "legacy": ("▲",),
    },
    "icon.error": {
        "kind": "block", "ref": "error", "file": _TUI_ICONS,
        "symbols": ('BLOCK_ICONS["error"]',), "legacy": ("×",),
        "note": "ui_glyph.GLYPHS['cross'] 用 ✗，tui_icons.BLOCK_ICONS['error'] 用 ×（GBK 可编码）；本轮取 ✗，差异见报告",
    },
    "icon.info": {
        "kind": "block", "ref": "notice", "file": _TUI_ICONS,
        "symbols": ('BLOCK_ICONS["notice"]',), "legacy": ("·",),
        "note": "旧键名 notice，语义并入 info",
    },
    "icon.bullet": {
        "kind": "glyph", "ref": "bullet", "file": _UI_GLYPH,
        "symbols": ('GLYPHS["bullet"]',), "legacy": ("•",),
    },
    "icon.arrow": {
        "kind": "glyph", "ref": "arrow", "file": _UI_GLYPH,
        "symbols": ('GLYPHS["arrow"]',), "legacy": ("→",),
    },
    "icon.quote": {
        "kind": "glyph", "ref": "quote", "file": _UI_GLYPH,
        "symbols": ('GLYPHS["quote"]',), "legacy": ("▎",),
    },
    "icon.rail": {
        "kind": "glyph", "ref": "rail", "file": _UI_GLYPH,
        "symbols": ('GLYPHS["rail"]',), "legacy": ("▌",),
    },
    "icon.tool": {
        "kind": "block", "ref": "tool", "file": _TUI_ICONS,
        "symbols": ('BLOCK_ICONS["tool"]',), "legacy": ("●",),
    },
    "icon.result": {
        "kind": "block", "ref": "result", "file": _TUI_ICONS,
        "symbols": ('BLOCK_ICONS["result"]',), "legacy": ("├",),
        "note": "ui_glyph.GLYPHS['result'] 用 ⎿，tui_icons.BLOCK_ICONS['result'] 用 ├；本轮取 ⎿，差异见报告",
    },
    "icon.ellipsis": {
        "kind": "glyph", "ref": "ellipsis", "file": _UI_GLYPH,
        "symbols": ('GLYPHS["ellipsis"]',), "legacy": ("…",),
    },
    "icon.user": {
        "kind": "block", "ref": "user", "file": _TUI_ICONS,
        "symbols": ('BLOCK_ICONS["user"]',), "legacy": ("△",),
    },
    "icon.assistant": {
        "kind": "block", "ref": "assistant", "file": _TUI_ICONS,
        "symbols": ('BLOCK_ICONS["assistant"]',), "legacy": ("■",),
    },
    "icon.thinking": {
        "kind": "block", "ref": "thinking", "file": _TUI_ICONS,
        "symbols": ('BLOCK_ICONS["thinking"]',), "legacy": ("◇",),
    },
    "icon.plan": {
        "kind": "block", "ref": "plan", "file": _TUI_ICONS,
        "symbols": ('BLOCK_ICONS["plan"]',), "legacy": ("◆",),
    },
    "icon.approval": {
        "kind": "block", "ref": "approval", "file": _TUI_ICONS,
        "symbols": ('BLOCK_ICONS["approval"]',), "legacy": ("?",),
    },
    "icon.diff_add": {
        "kind": "block", "ref": "diff.add", "file": _TUI_ICONS,
        "symbols": ('BLOCK_ICONS["diff.add"]',), "legacy": ("+",),
    },
    "icon.diff_del": {
        "kind": "block", "ref": "diff.del", "file": _TUI_ICONS,
        "symbols": ('BLOCK_ICONS["diff.del"]',), "legacy": ("-",),
    },
}

#: 没有可比较旧常量的 token，也要写清"为什么没有"。
NEW_TOKEN_SOURCES = {
    "role.focus": _UI_SPEC + ":_FOCUS_DARK_RGB（候选池首项，运行期按前景亮度动态挑选）",
    "space.0": "无旧常量（旧代码直接写字面量 0）",
    "space.1": "无旧常量（旧代码直接写字面量 1）",
    "space.3": "无旧常量（旧代码直接写字面量 3）",
    "space.4": "无旧常量（旧代码直接写字面量 4）",
    "space.6": "无旧常量（旧代码直接写字面量 6）",
    "icon.focus": _UI_GLYPH + ":ENC_FALLBACK（只定义降级备选 ▸→>，无正向图标常量）",
}

_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


# ═══════════════════════════════════════════════════════
# 六、只读访问器
# ═══════════════════════════════════════════════════════
def _find(rows, name):
    for row in rows:
        if row["name"] == name:
            return row
    return None


def role_value(name):
    """角色 token 的 ``#RRGGBB``；未知角色抛 KeyError（不静默回退）。"""
    row = _find(ROLE_TOKENS, name)
    if row is None:
        raise KeyError("unknown role token: %s" % name)
    return row["value"]


def space_value(step):
    """间距刻度的步数（int）；未登记的步数抛 KeyError。"""
    row = _find(SPACING_TOKENS, str(step))
    if row is None:
        raise KeyError("spacing step not on scale: %s" % step)
    return int(row["value"])


def border_chars(style):
    """边框样式 → 8 槽位字典的副本；未知样式抛 KeyError。"""
    try:
        return dict(BORDER_STYLES[style])
    except KeyError:
        raise KeyError("unknown border style: %s" % style)


def icon_pair(name):
    """图标角色 → ``(unicode, ascii)``；未知角色抛 KeyError。"""
    row = _find(ICON_TOKENS, name)
    if row is None:
        raise KeyError("unknown icon role: %s" % name)
    return row["unicode"], row["ascii"]


def default_theme():
    """完整令牌表的深拷贝（测试注入用它，避免污染模块常量）。"""
    return {
        "roles": tuple(dict(r) for r in ROLE_TOKENS),
        "spacing": tuple(dict(s) for s in SPACING_TOKENS),
        "borders": {k: dict(v) for k, v in BORDER_STYLES.items()},
        "icons": tuple(dict(i) for i in ICON_TOKENS),
    }


# ═══════════════════════════════════════════════════════
# 七、校验
# ═══════════════════════════════════════════════════════
def _issue(code, name, detail):
    return {"code": code, "name": name, "detail": detail}


def _claim(seen, name, group, issues):
    """登记 token 名；重复时点名冲突双方，不只报一个笼统错误。"""
    if not name:
        issues.append(_issue("token.unnamed", group, "%s 组存在空名 token" % group))
        return
    if name in seen:
        issues.append(_issue("token.duplicate", name,
                             "重复定义：%s 与 %s" % (seen[name], group)))
        return
    seen[name] = group


def _check_border(style, chars, issues):
    name = "border." + str(style)
    if len(chars) != 8:
        issues.append(_issue("border.char_count", name,
                             "应为 8 个槽位（4 角 + 4 边），实际 %d" % len(chars)))
    missing = [e for e in BORDER_EDGES if e not in chars]
    if missing:
        issues.append(_issue("border.char_count", name,
                             "缺少槽位：%s" % ",".join(missing)))
    for edge, ch in chars.items():
        if len(str(ch)) != 1:
            issues.append(_issue("border.char_width", name,
                                 "槽位 %s 必须是单个字符，实际 %r" % (edge, ch)))


def _check_icon(icon, provided, issues):
    name = "icon." + str(icon.get("name") or "")
    provided.add(str(icon.get("name") or ""))
    uni = str(icon.get("unicode") or "")
    asc = str(icon.get("ascii") or "")
    if not uni or not asc:
        issues.append(_issue("icon.missing_variant", name,
                             "unicode=%r ascii=%r，两版都必须存在" % (uni, asc)))
    if asc and any(ord(ch) > 127 for ch in asc):
        issues.append(_issue("icon.ascii", name,
                             "ascii 版必须是纯 ASCII，实际 %r" % asc))
    if not str(icon.get("usage") or "").strip():
        issues.append(_issue("icon.usage", name, "缺少用途说明"))


def validate(theme=None):
    """校验令牌表，返回问题列表；``[]`` 表示合法。

    问题项是 ``{"code", "name", "detail"}``，``name`` 必须能定位到具体
    token（注入错误时"点名"而不是笼统失败）。检查四类：

    * token 名唯一（跨角色/间距/边框/图标统一命名空间）；
    * 间距值必须落在 ``SPACING_SCALE``；
    * 边框恰好 8 个单字符槽位；
    * 图标角色齐全、两版齐全、ascii 版纯 ASCII。
    """
    data = theme or default_theme()
    issues = []
    seen = {}
    seen_icons = set()

    for role in list(data.get("roles") or ()):
        name = str(role.get("name") or "")
        _claim(seen, name, "role", issues)
        if not _HEX_RE.match(str(role.get("value") or "")):
            issues.append(_issue("role.color", name,
                                 "颜色必须是 #RRGGBB，实际 %r" % role.get("value")))
        if not str(role.get("usage") or "").strip():
            issues.append(_issue("role.usage", name, "缺少用途说明"))

    for step in list(data.get("spacing") or ()):
        name = "space." + str(step.get("name") or "")
        _claim(seen, name, "spacing", issues)
        try:
            value = int(step.get("value"))
        except (TypeError, ValueError):
            issues.append(_issue("spacing.off_scale", name,
                                 "值不是整数：%r" % step.get("value")))
            continue
        if value not in SPACING_SCALE:
            issues.append(_issue("spacing.off_scale", name,
                                 "%d 不在刻度 %s 上" % (value, list(SPACING_SCALE))))
        try:
            if int(str(step.get("name") or "")) != value:
                issues.append(_issue("spacing.name_mismatch", name,
                                     "名与值不一致：%r != %d" % (step.get("name"), value)))
        except ValueError:
            issues.append(_issue("spacing.name_mismatch", name,
                                 "名必须是十进制整数，实际 %r" % step.get("name")))

    for style, chars in dict(data.get("borders") or {}).items():
        _claim(seen, "border." + str(style), "border", issues)
        _check_border(style, dict(chars), issues)

    for icon in list(data.get("icons") or ()):
        _claim(seen, "icon." + str(icon.get("name") or ""), "icon", issues)
        _check_icon(icon, seen_icons, issues)

    for required in REQUIRED_ICON_ROLES:
        if required not in seen_icons:
            issues.append(_issue("icon.missing_role", "icon." + required,
                                 "必需图标角色缺失"))

    return issues


# ═══════════════════════════════════════════════════════
# 八、旧值反推（逐项对照）
# ═══════════════════════════════════════════════════════
def _hex(rgb):
    return "#%02X%02X%02X" % (int(rgb[0]), int(rgb[1]), int(rgb[2]))


def _all_keys():
    keys = ["role." + n for n in ROLE_NAMES]
    keys += ["space." + str(s) for s in SPACING_SCALE]
    keys += ["border." + s for s in BORDER_STYLES]
    keys += ["icon." + n for n in REQUIRED_ICON_ROLES]
    return keys


def _canonical_value(key):
    group, name = key.split(".", 1)
    if group == "role":
        return role_value(name)
    if group == "space":
        return space_value(name)
    if group == "border":
        chars = border_chars(name)
        return "".join(chars[e] for e in BORDER_EDGES)
    uni, _asc = icon_pair(name)
    return uni


def _legacy_values(binding, ui, icons, glyphs):
    """按绑定类型从旧模块取实际值（可能多个，如 RAIL_W 与 INDENT）。"""
    kind = binding["kind"]
    if kind == "role":
        table = ui.BG_ROLES if binding.get("bg") else ui.ROLES
        return [_hex(table[binding["ref"]]["rgb"])]
    if kind == "spacing":
        return [int(getattr(ui, ref)) for ref in binding["refs"]]
    if kind == "glyph":
        return [glyphs.GLYPHS[binding["ref"]][0]]
    if kind == "block":
        return [icons.BLOCK_ICONS[binding["ref"]]]
    if kind == "border":
        pairs = (("top", binding["idx"]), ("topright", binding["idx"]),
                 ("bottom", binding["idx"]), ("bottomright", binding["idx"]),
                 ("horiz", binding["idx"]), ("horiz", binding["idx"]),
                 ("vert", binding["idx"]), ("vert", binding["idx"]))
        return ["".join(glyphs.GLYPHS[g][i] for g, i in pairs)]
    return []


# ── 符号锚复核（行号只做展示，不做锚）───────────────────
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_SOURCE_CACHE = {}
_DEFS_CACHE = {}
_SYMBOL_RE = re.compile(r"^([A-Za-z_]\w*)(?:\[\s*(['\"])(.+?)\2\s*\])?$")


def _source(path):
    """按仓库相对路径读源文件（带缓存，纯诊断用途）。"""
    if path not in _SOURCE_CACHE:
        full = os.path.join(_ROOT, *path.split("/"))
        with open(full, "r", encoding="utf-8") as f:
            _SOURCE_CACHE[path] = f.read()
    return _SOURCE_CACHE[path]


def _module_defs(path):
    """文件顶层赋值表：名称 -> [(值节点, 赋值节点), ...]。

    只认 ``ast.Assign`` / ``ast.AnnAssign``；``from x import Y`` 是重导出，
    不是定义，因此不会出现在这里。
    """
    if path not in _DEFS_CACHE:
        defs = {}
        tree = ast.parse(_source(path), filename=path)
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        defs.setdefault(target.id, []).append((node.value, node))
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                defs.setdefault(node.target.id, []).append((node.value, node))
        _DEFS_CACHE[path] = defs
    return _DEFS_CACHE[path]


def _split_symbol(symbol):
    m = _SYMBOL_RE.match(symbol)
    if m is None:
        return None, None
    return m.group(1), m.group(3)


def _dict_key_node(value, key):
    if not isinstance(value, ast.Dict):
        return None
    for k in value.keys:
        if isinstance(k, ast.Constant) and k.value == key:
            return k
    return None


def _symbol_defined(path, symbol):
    name, key = _split_symbol(symbol)
    if name is None:
        return False
    entries = _module_defs(path).get(name)
    if not entries:
        return False
    if key is None:
        return True
    return any(_dict_key_node(value, key) is not None for value, _node in entries)


def _symbol_line(path, symbol):
    name, key = _split_symbol(symbol)
    if name is None:
        return 0
    try:
        entries = _module_defs(path).get(name) or []
    except (OSError, SyntaxError):
        return 0
    if key is None:
        return min((getattr(v, "lineno", 0) for v, _n in entries), default=0)
    for value, _node in entries:
        key_node = _dict_key_node(value, key)
        if key_node is not None:
            return getattr(key_node, "lineno", 0)
    return 0


def _anchor_problems():
    """符号锚自检：定义存在 + 旧值未漂移；返回问题清单（空表示有效）。

    不退化为"文件存在即通过"：符号必须在**声明文件**的顶层赋值里，
    重导出别名不算；同时当前取值必须与绑定表 ``legacy`` 快照一致。
    """
    from . import tui_icons as icons
    from . import ui_glyph as glyphs
    from . import ui_spec as ui

    problems = []
    for key, binding in LEGACY_BINDINGS.items():
        path = binding["file"]
        try:
            _module_defs(path)
        except (OSError, SyntaxError) as exc:
            problems.append(_issue("anchor.file", key,
                                   "读不到定义文件 %s：%s" % (path, exc)))
            continue
        for symbol in binding["symbols"]:
            if not _symbol_defined(path, symbol):
                problems.append(_issue(
                    "anchor.symbol", key,
                    "%s 未在定义文件 %s 的顶层赋值中找到（重导出别名不算定义）"
                    % (symbol, path)))
        actual = tuple(_legacy_values(binding, ui, icons, glyphs))
        expected = tuple(binding["legacy"])
        if actual != expected:
            problems.append(_issue(
                "anchor.value", key,
                "绑定表记旧值 %r，当前实际 %r" % (expected, actual)))
    return problems


def _alias_findings(ui):
    """旧别名表与本 token 表的语义冲突（有则逐条列出，不静默）。"""
    rows = []
    for token in ROLE_TOKENS:
        alias_target = ui.ALIASES.get(token["name"])
        if not alias_target or alias_target not in ui.ROLES:
            continue
        legacy = _hex(ui.ROLES[alias_target]["rgb"])
        rows.append({
            "token": token["name"],
            "legacy_alias": alias_target,
            "legacy_value": legacy,
            "token_value": token["value"],
            "consistent": legacy == token["value"],
        })
    return rows


def from_legacy():
    """用旧常量反推 token 值，返回对照表与统计。

    返回::

        {"rows": [{"key", "value", "legacy", "source", "status", "note"}],
         "counts": {"same": int, "differs": int, "new": int, "total": int},
         "alias_findings": [...],
         "divergences": [只含 status == "differs" 的行]}
    """
    from . import tui_icons as icons
    from . import ui_glyph as glyphs
    from . import ui_spec as ui

    rows, divergences = [], []
    counts = {"same": 0, "differs": 0, "new": 0, "total": 0}
    for key in _all_keys():
        value = _canonical_value(key)
        binding = LEGACY_BINDINGS.get(key)
        counts["total"] += 1
        if binding is None:
            counts["new"] += 1
            rows.append({
                "key": key, "value": value, "legacy": None,
                "source": NEW_TOKEN_SOURCES.get(key, ""),
                "status": "new", "note": "无旧常量，本轮新增语义",
            })
            continue
        raw = _legacy_values(binding, ui, icons, glyphs)
        legacy = raw[0] if raw else None
        same = bool(raw) and all(v == value for v in raw)
        status = "same" if same else "differs"
        counts[status] += 1
        source = "%s:%s" % (
            binding["file"],
            ",".join(str(_symbol_line(binding["file"], sym))
                     for sym in binding["symbols"]))
        note = binding.get("note", "")
        if not same:
            note = (note + "；" if note else "") + "旧值 %r，新值 %r" % (legacy, value)
        row = {"key": key, "value": value, "legacy": legacy,
               "source": source, "status": status, "note": note}
        rows.append(row)
        if not same:
            divergences.append(row)

    return {
        "rows": rows,
        "counts": counts,
        "alias_findings": _alias_findings(ui),
        "divergences": divergences,
    }

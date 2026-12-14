# -*- coding: utf-8 -*-
"""CLI 输出规范 v1 —— 颜色 / 字形 / 栅格的**单一事实源**。

本模块是 `docs/CLI-OUTPUT-SPEC.md` 的代码侧实现：规范文档里的调色板与
字形表必须和这里的 ``ROLES`` / ``GLYPHS`` 逐项一致（由
``tests/cli_ui_spec_test.py`` 解析文档并比对，防止文档漂移）。

设计要点
--------
1. **语义色（role）而不是散落颜色**：调用方只说「这是正文/标题/行号」，
   具体 RGB、256 色、16 色降级、无色终端由本模块决定。
2. **双编码**：每条信息同时用「颜色 + 字形」表达（rail / ▸ / • / ┆ …
   色盲或无色终端也读得懂）。
3. **内容保真**：上色只加转义序列，不改字符；宽高计算一律走 cli.widths。
4. **零依赖**：纯标准库。

能力档位（``level()``）
-----------------------
::

    truecolor  24 位色（Windows Terminal / 现代终端）
    256        xterm-256
    16         基础 ANSI 16 色（老终端/lxterminal）
    none       无色（NO_COLOR / 重定向 / TERM=dumb）

优先级：``XLLY_CLI_COLOR`` 显式指定 > ``XLLY_FORCE_COLOR`` / ``NO_COLOR`` /
``XLLY_NO_COLOR`` > ``TERM=dumb`` > 非 TTY > ``COLORTERM`` > 平台默认。

用法::

    from . import ui_spec as U
    U.paint("正文", "text")
    U.style("标题", "heading1", bold=True)
    U.glyph("rail")
    U.link("http://127.0.0.1:52221", "打开")
    U.split_visible(colored_code_line, width)   # 按可见宽度硬折行
"""
from __future__ import annotations

import os
import re
import sys

SPEC_VERSION = "1.1"


# ═══════════════════════════════════════════════════════
# 一、调色板（role -> RGB + 16 色降级 + 语义说明）
# ═══════════════════════════════════════════════════════
# 256 色由 RGB 按 xterm 色立方实时换算（cli.color._rgb2xterm），不手写第二份。
# ``ansi16`` 是基础 ANSI 前景色代码（30..37 / 90..97），只在最低档使用。
ROLES = {
    # ── 正文与轨道 ──────────────────────────────────────
    "text":         {"rgb": (0xD8, 0xE8, 0xF2), "ansi16": "37", "desc": "正文常规"},
    "text.strong":  {"rgb": (0xF4, 0xF9, 0xFF), "ansi16": "97", "desc": "正文强调（加粗）"},
    "text.dim":     {"rgb": (0x93, 0xA1, 0xB5), "ansi16": "90", "desc": "次要信息"},
    # [2026-11-10 基表短fall] #5F6E82 压 dark 底只有 3.69:1，而调色板把
    # ``muted`` 钉成正文级 4.5:1（``ROLE_RULE["muted"]``）。**层级不能靠
    # 压暗买**——那是拿可读性换层级感；次要正文与占位符仍要读得清。
    # 提到 #6F8198：dark 4.82、HC 5.27，两档都过 4.5 且留余量。
    # （3.69 曾被 ``LEGACY_FG_MAP`` 投到调色板 muted 7.5 遮住，见 §27.5.1。）
    "text.faint":   {"rgb": (0x6F, 0x81, 0x98), "ansi16": "90", "desc": "提示/占位"},
    # [2026-11-07 选中态规范] 选中行文字只用于「实底胶囊/菜单选中行」这类
    # 自带 sel 背景的部件：深色主题下 sel 是中性深灰，文字必须近白；浅色
    # 主题下 sel 是中性浅灰，文字回到深色。正文选中**不改这个角色**——
    # 正文选中的前景由 `tui_frame._sel_at_cols` 原样保留。
    "sel.text":     {"rgb": (0xF2, 0xF5, 0xF9), "ansi16": "97", "desc": "实底胶囊字（无未选中对照；聚焦/悬停按 R136.42 不换前景）"},
    # [2026-11-10 用户批准·胶囊拆角色] 实底胶囊（标题栏 Esc、复制按钮）回退
    # 0.44 的亮橙 + 深字。它必须是**独立角色**：`sel` 承担「选中行只换背景、
    # 前景保持调用方原值」的既有契约，那些前景是 text/text.dim 这类浅色，
    # 压亮橙只有 1.89:1 / 1.11:1（算式见
    # 2026-11-10/tui-style-rollback/outputs/0.44样式回退清单-2026-11-10.md §4.1）；
    # 胶囊没有「未选中」对照，可以亮橙底 + 深字（6.77:1）。`sel` / `sel.text`
    # 在本角色化里一个字节都不动，负向对照见 tests/tui_solid_capsule_test.py。
    "sel.solid.text": {"rgb": (0x1B, 0x22, 0x2C), "ansi16": "30", "desc": "实底胶囊字（0.44 亮橙底专用，与 sel.text 分离）"},
    "rail":         {"rgb": (0x56, 0xE2, 0x8C), "ansi16": "92", "desc": "正文左轨道（assistant）"},
    "user":         {"rgb": (0x5A, 0xC8, 0xFA), "ansi16": "96", "desc": "用户输入"},
    "think.text":   {"rgb": (0xC4, 0xD0, 0xDE), "ansi16": "37", "desc": "思考正文"},
    "think.edge":   {"rgb": (0x50, 0xC8, 0xE6), "ansi16": "96", "desc": "思考框边（渐变兜底）"},
    "accent":       {"rgb": (0xC7, 0x92, 0xEA), "ansi16": "95", "desc": "强调/装饰"},
    "info":         {"rgb": (0x7C, 0xC4, 0xFF), "ansi16": "94", "desc": "信息"},
    "ok":           {"rgb": (0x6E, 0xE7, 0xA0), "ansi16": "92", "desc": "成功"},
    "warn":         {"rgb": (0xFF, 0xC4, 0x6B), "ansi16": "93", "desc": "警告"},
    "error":        {"rgb": (0xFF, 0x7A, 0x85), "ansi16": "91", "desc": "错误"},
    "magic":        {"rgb": (0xFF, 0x8A, 0xCD), "ansi16": "95", "desc": "意图旁白"},
    # ── 标题层级 ────────────────────────────────────────
    "heading1":     {"rgb": (0x7E, 0xE0, 0xFF), "ansi16": "96", "desc": "一级标题"},
    "heading2":     {"rgb": (0x9C, 0xC8, 0xFF), "ansi16": "94", "desc": "二级标题"},
    "heading3":     {"rgb": (0xC9, 0xB8, 0xFF), "ansi16": "95", "desc": "三级标题"},
    "heading4":     {"rgb": (0xDD, 0xE4, 0xF0), "ansi16": "97", "desc": "四~六级标题"},
    # ── 行内元素 ────────────────────────────────────────
    "inline.code":  {"rgb": (0x8F, 0xE3, 0xD0), "ansi16": "96", "desc": "行内代码"},
    "link":         {"rgb": (0x79, 0xC0, 0xFF), "ansi16": "94", "desc": "链接"},
    "bullet":       {"rgb": (0x5F, 0xC6, 0xE8), "ansi16": "96", "desc": "列表符号"},
    "quote":        {"rgb": (0x7F, 0xA8, 0xC8), "ansi16": "36", "desc": "引用"},
    "table.header": {"rgb": (0x8F, 0xD5, 0xF2), "ansi16": "96", "desc": "表头"},
    # [2026-11-10 基表短fall] #46566B 压 dark 底只有 2.56:1，**低于 3.0 硬地板**。
    # 框线是装饰级，层级由线宽/字符承担，不靠再压暗；这里只提到刚过地板
    # 的 #566980（dark 3.41、HC 3.73），不追 4.5——它是线，不是字。
    "table.border": {"rgb": (0x56, 0x69, 0x80), "ansi16": "90", "desc": "表格框线"},
    "hud.line":     {"rgb": (0x3A, 0x4A, 0x5E), "ansi16": "90", "desc": "分割线"},
    # ── 代码块 ──────────────────────────────────────────
    "code.num":     {"rgb": (0x5F, 0x71, 0x89), "ansi16": "90", "desc": "代码行号"},
    "code.num.key": {"rgb": (0x9D, 0xB2, 0xCC), "ansi16": "90", "desc": "代码行号（逢 5 高亮）"},
    "code.sep":     {"rgb": (0x3F, 0x66, 0x80), "ansi16": "90", "desc": "行号与代码的分隔"},
    "code.python":  {"rgb": (0x4F, 0xA8, 0xE0), "ansi16": "94", "desc": "代码语言：Python"},
    "code.shell":   {"rgb": (0x7E, 0xD9, 0x57), "ansi16": "92", "desc": "代码语言：Shell"},
    "code.js":      {"rgb": (0xF0, 0xD2, 0x64), "ansi16": "93", "desc": "代码语言：JS/TS"},
    "code.data":    {"rgb": (0xC7, 0x92, 0xEA), "ansi16": "95", "desc": "代码语言：JSON/YAML/TOML"},
    "code.web":     {"rgb": (0xFF, 0x9E, 0x64), "ansi16": "33", "desc": "代码语言：HTML/CSS"},
    "code.default": {"rgb": (0x59, 0xC2, 0xFF), "ansi16": "94", "desc": "代码语言：其它"},
    # ── 工具（按操作类别上色，和 cli.toolstyle 对齐）──────
    "tool.cmd":     {"rgb": (0x5C, 0xD7, 0xEE), "ansi16": "96", "desc": "工具：执行命令"},
    "tool.read":    {"rgb": (0x6E, 0xE7, 0xA0), "ansi16": "92", "desc": "工具：读取"},
    "tool.write":   {"rgb": (0xFF, 0xA9, 0x4D), "ansi16": "93", "desc": "工具：写入"},
    "tool.net":     {"rgb": (0x76, 0xBE, 0xFF), "ansi16": "94", "desc": "工具：联网"},
    "tool.env":     {"rgb": (0x39, 0xD9, 0xC0), "ansi16": "96", "desc": "工具：查看环境"},
    "tool.phone":   {"rgb": (0xFF, 0x8A, 0xCD), "ansi16": "95", "desc": "工具：手机操作"},
    # [2026-11-10 修·基表撞色] 原 B296FF 与 block.thinking **完全相同**——基表缺陷，
    # 与 LEGACY_FG_MAP 塌陷 / COLOR 开关无关（关闭态下也撞，思考块与记忆工具卡同屏
    # 并列时互相冒充）。换 82A6FF：与 block.thinking 的 R 通道拉开 48、G 反向 16；
    # 最近邻居是 block.notice，切比雪夫 23，仍有区分。
    # 相对亮度 170.34→165.38（Δ-4.96），focus 底对比度 1.674→1.646（仍 <4.5），
    # 欠账 fixture 状态不变。ansi16 保持 "95"（改它等于顺手改 16 档观感，不在本笔）。
    # 登记：docs/design/ui/TUI-RENDER-BIND.md §27.5.1
    "tool.memory":  {"rgb": (0x82, 0xA6, 0xFF), "ansi16": "95", "desc": "工具：记忆技能"},
    "tool.config":  {"rgb": (0xE6, 0x78, 0xF0), "ansi16": "95", "desc": "工具：配置调度"},
    "tool.agent":   {"rgb": (0xFF, 0xD1, 0x66), "ansi16": "93", "desc": "工具：子 Agent"},
    "tool.render":  {"rgb": (0xD9, 0xB3, 0x6C), "ansi16": "33", "desc": "工具：渲染输出"},
    # ── TUI 输出块颜色族（一类块一个色系；字形区分细节）────
    "block.user":      {"rgb": (0x5A, 0xC8, 0xFA), "ansi16": "96", "desc": "块：用户（蓝）"},
    "block.assistant": {"rgb": (0x56, 0xE2, 0x8C), "ansi16": "92", "desc": "块：助手正文（绿）"},
    "block.thinking":  {"rgb": (0xB2, 0x96, 0xFF), "ansi16": "95", "desc": "块：思考（紫）"},
    # [2026-11-07 修·撞色] 工具块原为 5CD7EE，与用户块 5AC8FA 只差 19（同屏
    # 并列时分不清谁是谁）；压深一档、偏向青，与用户的天空蓝拉开。
    "block.tool":      {"rgb": (0x3F, 0xC9, 0xDB), "ansi16": "96", "desc": "块：工具调用（青）"},
    # 工具结果原为 93A1B5（灰蓝，接近「灰」的观感），换成明确的钢蓝。
    "block.result":    {"rgb": (0x7F, 0xA2, 0xC8), "ansi16": "94", "desc": "块：工具结果（钢蓝）"},
    # [2026-11-07 修·撞色] 系统提示原先与工具结果同为 93A1B5，同屏无法区分；
    # 改为偏靛的长春花色，与结果钢蓝拉开色相。
    "block.notice":    {"rgb": (0x8F, 0x9B, 0xE8), "ansi16": "94", "desc": "块：系统提示（靛）"},
    "block.warn":      {"rgb": (0xFF, 0xC4, 0x6B), "ansi16": "93", "desc": "块：警告（琥珀）"},
    "block.error":     {"rgb": (0xFF, 0x7A, 0x85), "ansi16": "91", "desc": "块：错误（红）"},
    "block.meta":      {"rgb": (0x6F, 0x81, 0x99), "ansi16": "90", "desc": "块：元信息（暗灰蓝）"},
    # [2026-11-07 补·语义色表] 计划 / 审批 / diff 增删原先借用 ok/error/warn，
    # 与真正的成功/错误/警告同色，同屏无法区分；各自独立成角色。
    "block.plan":      {"rgb": (0xA8, 0xE0, 0x6A), "ansi16": "92", "desc": "块：计划（黄绿）"},
    "block.approval":  {"rgb": (0xFF, 0x8F, 0x5C), "ansi16": "33", "desc": "块：审批请求（珊瑚橙）"},
    "diff.add":        {"rgb": (0x5F, 0xE0, 0xB0), "ansi16": "92", "desc": "diff：新增（薄荷绿）"},
    # [2026-11-07 修·撞色] 原 FF6F91 与错误红 FF7A85 只差 16；改成偏紫的玫红。
    "diff.del":        {"rgb": (0xE8, 0x5D, 0x9E), "ansi16": "95", "desc": "diff：删除（玫红）"},
    # ── Agent 模式色（build/plan/goal/chat）──────────────
    # [2026-11-07 修·撞色] 模式色原与对应块色**完全相同**（mode.build ==
    # block.assistant 等），同屏既出现模式标签又出现消息块时视觉无法区分
    # 「这是状态」还是「这是内容」。各压深一档，保持同色系但不同值。
    "mode.build":  {"rgb": (0x3F, 0xCB, 0x7A), "ansi16": "32", "desc": "模式：Build（绿）"},
    "mode.plan":   {"rgb": (0x9E, 0x7D, 0xF0), "ansi16": "35", "desc": "模式：Plan（紫）"},
    "mode.goal":   {"rgb": (0x45, 0xAE, 0xE8), "ansi16": "34", "desc": "模式：Goal（蓝）"},
    "mode.chat":   {"rgb": (0x8A, 0x7F, 0xA8), "ansi16": "35", "desc": "模式：Chat（灰）"},
    # ── 状态行 / 键值 ───────────────────────────────────
    "hud.key":      {"rgb": (0x6F, 0x86, 0xA8), "ansi16": "34", "desc": "状态键名"},
    "hud.val":      {"rgb": (0xE6, 0xED, 0xF5), "ansi16": "37", "desc": "状态值"},
}

#: 背景语义色：只给「块」用（用户消息底、选中行底），与 ROLES 同一套色阶。
#: [2026-10-22 用户要求「平面风格，但要有层次感」] 平面不等于所有东西一个底：
#: 用**同色系、不同明度**的底来分层，不画边框/阴影。明度单调递增：
#:     canvas（页面底） < sunken（凹槽/状态条） < surface（面板/输入框）
#:     < elevated（对话框/弹窗浮起层）
#: 暗色与亮色主题都遵守这个方向（亮色：越浮起越白），渲染层只认语义名。
BG_ROLES = {
    "canvas": {
        "rgb": (0x0B, 0x0F, 0x15), "ansi16": "40",
        "desc": "页面底（最下层；对话区与空白）",
    },
    "sunken": {
        "rgb": (0x12, 0x18, 0x20), "ansi16": "40",
        "desc": "凹槽层（footer 状态条、区块间分隔带）",
    },
    # [2026-11-08 修·M20] 256 档立方量化的 `q(v)=0 if v<48` 会把 canvas
    # (11,15,21)、sunken、surface、elevated 全部压成 16（纯黑），四层分不出
    # 面板与页面底。surface 单独钉死 235（#262626）：与 canvas 的 16 在 RGB
    # 上相差 38/38/38、对比度 1.39:1，且 235 未被任何语义前景/背景占用。
    # 只对默认（深色）调色板生效；浅色主题按自己的 RGB 重新换算。
    "surface": {
        "rgb": (0x1B, 0x22, 0x2C), "ansi16": "40", "x256": 235,
        "desc": "面板层（输入框/侧栏/浮起卡片）",
    },
    "elevated": {
        "rgb": (0x28, 0x33, 0x41), "ansi16": "100",
        "desc": "浮起层（对话框/弹窗/浮层面板）",
    },
    # [2026-11-08 用户反馈·选中色回橙] 「灰色有点不明显，改成橙色」。
    # 取**深橙** #8F4A0C 而不是旧亮橙 #E8955A，原因：footer/对话框/弹窗/
    # 面板这几处选中态是「只换背景、前景一字节不动」（用户四次投诉字色被
    # 换掉，见 tui_dlgview 各处注释），它们的前景是 text #C4D0DE 这类浅色。
    # 浅色字压亮橙不足 1.6:1 会糊；压深橙 #8F4A0C 有 5.3:1，配 sel.text
    # 近白字有 6.1:1，两种场景都读得清。16 色档没有深橙，最接近的是 43。
    "sel": {
        "rgb": (0x8F, 0x4A, 0x0C), "ansi16": "43",
        "desc": "选中行背景（深橙；16 色档=43 黄）",
    },
    # [2026-11-10 用户批准·胶囊拆角色] 实底胶囊专用亮橙 #E8955A（0.44 原值）。
    # 只有 `tui_text.esc_chip` 与 `tui_msgview._paint_copy_pill` 读它；`sel`
    # 仍是选中行深橙，两者互不影响。16 色档同为 43——基础 16 色没有亮/深橙
    # 之分，胶囊靠 30 深字与选中行（前景不变）区分；mono 档不写 SGR，
    # 与 0.44 逐字节一致（有意不做反显，理由见清单 §4.2 条件 3）。
    "sel.solid": {
        "rgb": (0xE8, 0x95, 0x5A), "ansi16": "43",
        "desc": "实底胶囊背景（0.44 亮橙；选中行请用 sel）",
    },
    # [2026-10-24 用户反馈「要有颜色」] 块级彩色底：同一层（canvas 之上、
    # surface 之下）用极低饱和的色相区分「谁在说话」，不画边框。
    # [2026-10-26 用户反馈「终端颜色修改后背景不一样」] 块底**统一成 canvas**：
    # 整页只有一种正文底色，说话人靠左侧模式色轨、`■` 与 `Thought` 标记区分。
    # 语义名 `block.*` 保留（_MSG_BG / _fill_bg 仍在用），只是不再改变背景色；
    # 想恢复分色只要把下面这些 rgb 改回各自的色相即可。
    "block.user":     {"rgb": (0x0B, 0x0F, 0x15), "ansi16": "40", "desc": "正文统一底（用户，同 canvas；说话人靠色轨/■区分）"},
    "block.hover":    {"rgb": (0x24, 0x31, 0x42), "ansi16": "100", "desc": "悬停高亮底（可点击项）"},
    "block.flash":    {"rgb": (0x33, 0x52, 0x78), "ansi16": "104", "desc": "点击反馈底（短暂）"},
    "block.thinking": {"rgb": (0x0B, 0x0F, 0x15), "ansi16": "40", "desc": "正文统一底（思考，同 canvas）"},
    "block.tool":     {"rgb": (0x0B, 0x0F, 0x15), "ansi16": "40", "desc": "正文统一底（工具，同 canvas）"},
    "block.result":   {"rgb": (0x0B, 0x0F, 0x15), "ansi16": "40", "desc": "正文统一底（结果，同 canvas）"},
    "block.notice":   {"rgb": (0x0B, 0x0F, 0x15), "ansi16": "40", "desc": "正文统一底（提示，同 canvas）"},
    "block.warn":     {"rgb": (0x0B, 0x0F, 0x15), "ansi16": "40", "desc": "正文统一底（警告，同 canvas）"},
    "block.error":    {"rgb": (0x0B, 0x0F, 0x15), "ansi16": "40", "desc": "正文统一底（错误，同 canvas）"},
    "popup":          {"rgb": (0x12, 0x17, 0x1E), "ansi16": "40", "desc": "弹窗底（比面板更深，配描边浮起）"},
}

#: 语义别名（调用方用更口语的名字也能拿到同一角色）
ALIASES = {
    "body": "text", "strong": "text.strong", "muted": "text.dim",
    "hint": "text.faint", "success": "ok", "warning": "warn",
    "danger": "error", "primary": "info", "code": "inline.code",
    "table": "text", "gutter": "code.sep", "num": "code.num",
}

# ═══════════════════════════════════════════════════════
# 主题（[2026-10-20] /themes 的最小实现）：不修改 ROLES 本体，
# 只在取色时叠加覆盖。这样 docs/CLI-OUTPUT-SPEC.md 的契约校验（读 ROLES）
# 永远看到默认暗色表，主题只影响渲染。
# ═══════════════════════════════════════════════════════
THEMES = ("dark", "light")
_THEME_NAME = "dark"
_THEME_FG = {}
_THEME_BG = {}

_LIGHT_FG = {
    "text": ((0x1F, 0x2A, 0x36), "30"),
    "text.strong": ((0x0B, 0x14, 0x1D), "30"),
    "text.dim": ((0x4A, 0x5B, 0x70), "90"),
    # [2026-11-10 同角色同步] 原 #6B7C91 压浅底只有 3.57，低于 muted 的 4.5；
    # 与 dark 基表同因（层级不靠压暗）。#4F6176 压浅底 5.31，且不撞 text.dim。
    "text.faint": ((0x4F, 0x61, 0x76), "90"),
    # [2026-11-07 修·全彩] 浅色主题的选中胶囊文字必须深色：原先写死纯白，
    # 压在琥珀 #FFC46B 上对比度不足 2:1，属于「看不清」。
    "sel.text": ((0x1B, 0x22, 0x2C), "30"),
    # [2026-11-10 胶囊拆角色] 浅色主题沿用 0.44 的浅橙 #FFC46B；0.44 当时的
    # 白字压它只有 1.57:1，故胶囊字仍取深色 #1B222C（10.18:1）。
    "sel.solid.text": ((0x1B, 0x22, 0x2C), "30"),
    "think.text": ((0x3A, 0x4A, 0x5E), "30"),
    "think.edge": ((0x1A, 0x83, 0x9E), "36"),
    "rail": ((0x1A, 0x9E, 0x5A), "32"),
    "user": ((0x1F, 0x6F, 0xC0), "34"),
    "accent": ((0x8A, 0x4F, 0xC0), "35"),
    "info": ((0x1F, 0x5F, 0xBF), "34"),
    "ok": ((0x1A, 0x8F, 0x4F), "32"),
    "warn": ((0xB5, 0x6A, 0x00), "33"),
    "error": ((0xC0, 0x2F, 0x3F), "31"),
    "magic": ((0xB0, 0x3F, 0x8F), "35"),
    "heading1": ((0x0F, 0x6F, 0x9F), "36"),
    "heading2": ((0x2F, 0x5F, 0xAF), "34"),
    "heading3": ((0x6F, 0x4F, 0xAF), "35"),
    "heading4": ((0x2A, 0x36, 0x44), "30"),
    "inline.code": ((0x0F, 0x7F, 0x6F), "36"),
    "link": ((0x1F, 0x5F, 0xBF), "34"),
    "bullet": ((0x1F, 0x7F, 0x9F), "36"),
    "quote": ((0x4F, 0x6F, 0x8F), "36"),
    "table.header": ((0x0F, 0x6F, 0x8F), "36"),
    "table.border": ((0x49, 0x59, 0x6F), "90"),
    "hud.line": ((0x46, 0x59, 0x72), "90"),
    "code.num": ((0x4B, 0x59, 0x6C), "90"),
    "code.num.key": ((0x3F, 0x59, 0x79), "90"),
    "code.sep": ((0x3D, 0x62, 0x7B), "90"),
    "code.python": ((0x1B, 0x6A, 0x9C), "36"),
    "code.shell": ((0x45, 0x96, 0x22), "32"),
    "code.js": ((0x9E, 0x82, 0x1A), "33"),
    "code.data": ((0x69, 0x1E, 0x9A), "35"),
    "code.web": ((0x9E, 0x4B, 0x1A), "33"),
    "code.default": ((0x2A, 0x36, 0x44), "30"),
    "tool.cmd": ((0x1A, 0x89, 0x9E), "36"),
    "tool.read": ((0x1A, 0x9E, 0x50), "32"),
    "tool.write": ((0x9E, 0x5E, 0x1A), "33"),
    "tool.net": ((0x1A, 0x5F, 0x9E), "34"),
    "tool.env": ((0x1E, 0x9A, 0x87), "36"),
    "tool.phone": ((0x9E, 0x1A, 0x65), "35"),
    "tool.memory": ((0x3D, 0x1A, 0x9E), "35"),
    "tool.config": ((0x93, 0x1A, 0x9E), "35"),
    "tool.agent": ((0x9E, 0x76, 0x1A), "33"),
    "tool.render": ((0x92, 0x6C, 0x26), "33"),
    "block.user": ((0x1F, 0x6F, 0xC0), "34"),
    "block.assistant": ((0x1A, 0x9E, 0x5A), "32"),
    "block.thinking": ((0x6F, 0x4F, 0xAF), "35"),
    "block.tool": ((0x0C, 0x6F, 0x80), "36"),
    "block.result": ((0x40, 0x62, 0x8C), "34"),
    "block.notice": ((0x3F, 0x4F, 0x9A), "34"),
    "block.warn": ((0xB5, 0x6A, 0x00), "33"),
    "block.error": ((0xC0, 0x2F, 0x3F), "31"),
    "block.meta": ((0x6B, 0x7C, 0x91), "90"),
    "block.plan": ((0x5F, 0x98, 0x20), "32"),
    "block.approval": ((0x9E, 0x43, 0x1A), "33"),
    "diff.add": ((0x0E, 0x8F, 0x80), "36"),
    "diff.del": ((0x9E, 0x1A, 0x5F), "35"),
    "mode.build": ((0x17, 0x8A, 0x4E), "32"),
    "mode.plan": ((0x5F, 0x3F, 0x9F), "35"),
    "mode.goal": ((0x1A, 0x5F, 0xA8), "34"),
    "mode.chat": ((0x4F, 0x44, 0x68), "35"),
    "hud.key": ((0x3F, 0x56, 0x75), "34"),
    "hud.val": ((0x34, 0x59, 0x83), "30"),
}
_LIGHT_BG = {
    # 亮色主题同样保持 canvas < sunken < surface < elevated 的明度方向：
    # 页面是浅灰，浮起层是纯白，层次靠"越浮越白"表达。
    "canvas": ((0xE6, 0xEB, 0xF2), "47"),
    "sunken": ((0xED, 0xF1, 0xF7), "47"),
    "surface": ((0xF5, 0xF8, 0xFC), "47"),
    "elevated": ((0xFF, 0xFF, 0xFF), "47"),
    # [2026-11-08 选中配色·回橙] 浅色主题用**浅橙** #F0B27A：深色字
    # #1B222C 压在上面有 8.7:1，与 canvas #E6EBF2 也分得开；16 色档落 43。
    "sel": ((0xF0, 0xB2, 0x7A), "43"),
    # [2026-11-10 胶囊拆角色] 0.44 浅色胶囊底原值，与选中行浅橙分开登记。
    "sel.solid": ((0xFF, 0xC4, 0x6B), "43"),
    # [2026-10-26 与暗色一致] 亮色主题的块底也统一成 canvas，正文只保留一种底色。
    # [2026-11-03 修·回归] block.user 曾被改回浅蓝（0xD2E2F7），与本注释和
    # tui_depth_test 的「块底 == canvas」契约冲突；正文底色统一回 canvas。
    "block.user": ((0xE6, 0xEB, 0xF2), "47"),
    "block.hover": ((0xBF, 0xD6, 0xF2), "110"),
    "block.flash": ((0x9C, 0xC3, 0xEE), "111"),
    "block.thinking": ((0xE6, 0xEB, 0xF2), "47"),
    "block.tool": ((0xE6, 0xEB, 0xF2), "47"),
    "block.result": ((0xE6, 0xEB, 0xF2), "47"),
    "block.notice": ((0xE6, 0xEB, 0xF2), "47"),
    "block.warn": ((0xE6, 0xEB, 0xF2), "47"),
    "block.error": ((0xE6, 0xEB, 0xF2), "47"),
    "popup": ((0xEE, 0xF2, 0xF8), "47"),
}


def set_theme(name):
    """切换主题（dark/light）；未知名字**显式失败**，不回退 dark。

    [2026-11-10 签字版] 静默回退 dark 等于「用错误配置正常运行」。本模块
    只持有 dark/light 两套角色表；`high-contrast` 的完整色表由
    ``tui_render_bind.bind_theme("high-contrast")`` 在渲染入口按调色板生成，
    这里没有第二份权威表，因此不能假装自己能设置它。
    """
    global _THEME_NAME, _THEME_FG, _THEME_BG
    n = str(name or "dark").strip().lower()
    if n not in THEMES:
        raise ValueError(
            "未知主题 %r；ui_spec 只登记 %s。high-contrast 请走 "
            "tui_render_bind.bind_theme()" % (n, "/".join(THEMES)))
    _THEME_NAME = n
    if n == "light":
        _THEME_FG = {k: {"rgb": rgb, "ansi16": ansi}
                     for k, (rgb, ansi) in _LIGHT_FG.items()}
        _THEME_BG = {k: {"rgb": rgb, "ansi16": ansi}
                     for k, (rgb, ansi) in _LIGHT_BG.items()}
    else:
        _THEME_FG, _THEME_BG = {}, {}


def theme_name():
    return _THEME_NAME


def theme_names():
    return list(THEMES)

#: 代码语言族 -> 角色（决定代码块徽标/轨道颜色）
_LANG_ROLES = {
    "python": "code.python", "py": "code.python",
    "shell": "code.shell", "bash": "code.shell", "sh": "code.shell",
    "zsh": "code.shell", "console": "code.shell", "powershell": "code.shell",
    "ps1": "code.shell", "bat": "code.shell", "cmd": "code.shell",
    "javascript": "code.js", "js": "code.js", "typescript": "code.js",
    "ts": "code.js", "jsx": "code.js", "tsx": "code.js",
    "json": "code.data", "yaml": "code.data", "yml": "code.data",
    "toml": "code.data", "ini": "code.data", "sql": "code.data",
    "html": "code.web", "css": "code.web", "xml": "code.web",
    "vue": "code.web", "scss": "code.web",
}

# 二、字形表（GLYPHS / glyph）已下沉至 cli/ui_glyph.py，本模块重导出。

# ═══════════════════════════════════════════════════════
# 三、版面栅格
# ═══════════════════════════════════════════════════════
RAIL_W = 2            # 「▌ + 空格」占的列数
INDENT = 2            # 代码块/表格相对正文的缩进
MIN_COLS = 24         # 低于此宽度只保证可读，不再追求对齐
NUM_W_MAX = 4         # 行号栏最大宽度（9999 行）
NUM_W_MIN = 2
WRAP_MIN = 8          # 折行后每段至少这么宽

# ═══════════════════════════════════════════════════════
# 四、能力检测
# ═══════════════════════════════════════════════════════
_LEVELS = ("truecolor", "256", "16", "none")


def _isatty():
    try:
        return bool(sys.stdout.isatty())
    except Exception:
        return False


def _colorterm():
    return (os.environ.get("COLORTERM") or "").strip().lower()




def _windows_truecolor():
    """Windows 终端/控制台默认按 24 位处理。

    Windows 10 1703+ 的控制台与 Windows Terminal 都支持 24 位色，
    而 COLORTERM 在 Windows 上经常是空的。`_win_compat` 已经打开 VT。
    老式 16 色环境可用 XLLY_CLI_COLOR=16 显式降级。
    """
    return os.name == "nt"


def level():
    """当前终端应使用的颜色档位：truecolor / 256 / 16 / none。

    [2026-10-25 终端适配] 优先级：`XLLY_CLI_COLOR` 环境 > `[ui] color_mode` 配置 >
    自动探测。**自动档尽量落到 256**：16 色用的是 ANSI 名称（31/91…），各终端会把
    同一名字映射成自己的调色板色，同一份界面在不同终端就"变色"；256 是索引色，
    只要终端支持 256color 就一致。只有明确认识的老式 16 色终端（TERM=linux/ansi）
    才降到 16。
    """
    want = (os.environ.get("XLLY_CLI_COLOR") or "").strip().lower()
    if not want:
        try:
            from .. import config as _cfg
            want = str(getattr(_cfg, "TUI_COLOR_MODE", "") or "").strip().lower()
        except Exception:                                    # noqa: BLE001
            want = ""
    if want in ("none", "never", "off", "no", "0", "plain", "mono"):
        return "none"
    if want in ("truecolor", "24bit", "24-bit"):
        return "truecolor"
    if want in ("256", "256color", "8bit"):
        return "256"
    if want in ("16", "16color", "basic"):
        return "16"
    if want in ("always", "force", "on", "1", "yes"):
        return "truecolor" if (_colorterm() in ("truecolor", "24bit")
                               or _windows_truecolor()) else "256"
    # auto（或未设置）继续自动探测
    if _truthy("XLLY_FORCE_COLOR"):
        return "truecolor" if _colorterm() in ("truecolor", "24bit") else "256"
    if os.environ.get("NO_COLOR") or _truthy("XLLY_NO_COLOR"):
        return "none"
    if (os.environ.get("TERM") or "").strip().lower() == "dumb":
        return "none"
    if not _isatty():
        return "none"
    if _colorterm() in ("truecolor", "24bit"):
        return "truecolor"
    if _windows_truecolor():
        return "truecolor"
    term = (os.environ.get("TERM") or "").strip().lower()
    # 明确的老式 16 色终端才降档；其余（xterm/vt100/screen/tmux/未知但 TTY）
    # 一律 256 —— 宁可多给终端一点色，也不要让同一界面在各终端"变色"。
    if term in ("linux", "ansi", "cons25", "cygwin", "interix"):
        return "16"
    return "256"


def enabled():
    return level() != "none"


def reset():
    """段末复位序列；无色档返回空串（不许把 \\033[0m 漏进日志）。"""
    return _RST if enabled() else ""


def truecolor():
    return level() == "truecolor"


def level_name():
    """给 /status 之类显示的人话。"""
    return {"truecolor": "真彩 24bit", "256": "256 色",
            "16": "16 色", "none": "无色"}.get(level(), level())


# ═══════════════════════════════════════════════════════
# 五、颜色序列
# ═══════════════════════════════════════════════════════
#: [2026-11-07 修·全彩] 未登记角色不再静默落回「无颜色 → 终端默认灰」。
#: 运行期把它们记进这个集合，渲染时退回正文色（不是灰），自检断言集合为空。
UNKNOWN_ROLES = set()


def _role(name):
    if name in ROLES:
        return name, ROLES[name]
    alias = ALIASES.get(str(name))
    if alias and alias in ROLES:
        return alias, ROLES[alias]
    # 未登记角色：记录并退回正文色。禁止返回 (None, None)——那会让
    # color_params 下发空 SGR，最终显示成终端默认灰，正是本次要消灭的
    # 「悄悄变灰」兜底。
    UNKNOWN_ROLES.add(str(name))
    return "text", ROLES["text"]


def _xterm(rgb):
    """RGB -> xterm-256 索引（唯一实现复用 cli.color）。"""
    from .color import _rgb2xterm
    return _rgb2xterm(*rgb)


def color_params(role, lv=None, bg=False):
    """角色前景色的 SGR 参数列表（如 ["38","2","216","232","242"]）。"""
    lv = lv or level()
    if lv == "none":
        return []
    if bg:
        spec = BG_ROLES.get(role)
        ov = _THEME_BG.get(role)
    else:
        _name, spec = _role(role)
        ov = _THEME_FG.get(_name or role)
    if spec is None:
        return []
    if ov:
        spec = dict(spec, rgb=ov["rgb"], ansi16=ov["ansi16"])
        # `x256` 是对默认调色板的档位修正；浅色主题必须按自己的 RGB 重新
        # 换算，否则会继承深色的深灰色号（浅色面板变黑）。
        spec.pop("x256", None)
    prefix = "48" if bg else "38"
    if lv == "truecolor":
        r, g, b = spec["rgb"]
        return [prefix, "2", str(r), str(g), str(b)]
    if lv == "256":
        n = spec.get("x256")
        return [prefix, "5", str(n if n is not None else _xterm(spec["rgb"]))]
    return [spec["ansi16"]]


def role_spec(role, lv=None, bg=False):
    """角色在当前主题下的 ``(rgb, ansi16)``；未知角色返回 ``None``。

    [2026-11-08 R136.30] 聚焦态的前景必须与未聚焦态**逐字节相同**，所以
    聚焦出口需要知道原来的颜色（而不是另挑一个「看得清」的前景）。这里把
    深/浅主题覆盖叠加后的规格暴露出来，调用方只据此挑背景。
    """
    if bg:
        spec = BG_ROLES.get(role)
        ov = _THEME_BG.get(role)
    else:
        _name, spec = _role(role)
        ov = _THEME_FG.get(_name or role)
    if spec is None:
        return None
    if ov:
        spec = dict(spec, rgb=ov["rgb"], ansi16=ov["ansi16"])
    return tuple(int(c) for c in spec["rgb"]), str(spec["ansi16"])


# ═══════════════════════════════════════════════════════
# 五之一、聚焦 / 悬停底色（R136.30：只许改背景，前景一字节不动）
# ═══════════════════════════════════════════════════════
#: 聚焦底与「原前景」的对比度下限（WCAG AA 大字号 / UI 组件阈值）。
FOCUS_MIN_CONTRAST = 3.0

#: 高对比度主题的聚焦底目标（正文级）。``FOCUS_MIN_CONTRAST`` 管的是「焦点块
#: 与它上面任何前景」的可辨识下限；HC 的焦点块是**正文承载面**（选中行、面板
#: 里画的就是正文），3.0 会让「高对比」只在未聚焦时成立。取 4.5 的实测理由见
#: ``tui_render_bind._HC_BASE_FIX`` 与 §29：深池第一候选 ``#4D4D4D`` 对
#: Y=0.34 的前景只有 3.6 左右，退到 ``#2A2A2A`` 才过 4.5。
_FOCUS_TARGET_HC = 4.5


def _focus_target():
    """当前主题的聚焦底目标：HC 按正文 4.5，其余沿用 ``FOCUS_MIN_CONTRAST``。"""
    if theme_name() == "high-contrast":
        return _FOCUS_TARGET_HC
    return FOCUS_MIN_CONTRAST


#: 深底候选（亮前景配它）；顺序 = 优先级，第一个达标的就用它。
_FOCUS_DARK_RGB = ((0x4D, 0x4D, 0x4D), (0x2A, 0x2A, 0x2A), (0x00, 0x00, 0x00))
#: 浅底候选（暗前景配它）。
_FOCUS_LIGHT_RGB = ((0xC2, 0xC2, 0xC2), (0xE8, 0xE8, 0xE8), (0xFF, 0xFF, 0xFF))
#: 16 档背景码 → 标准 xterm RGB；深/浅两池分开，避免 90/100 同 RGB 陷阱。
_ANSI16_BG_RGB = {
    "40": (0, 0, 0), "44": (0, 0, 128), "42": (0, 128, 0),
    "46": (0, 128, 128), "100": (128, 128, 128),
    "47": (192, 192, 192), "107": (255, 255, 255),
}
_FOCUS_16_DARK = ("44", "100", "42", "46")
_FOCUS_16_LIGHT = ("107", "47")


def _xterm_rgb(n):
    """xterm-256 索引 → RGB（``_xterm`` 的反函数，供对比度计算）。"""
    n = int(n)
    if n < 16:
        return ((0, 0, 0), (128, 0, 0), (0, 128, 0), (128, 128, 0),
                (0, 0, 128), (128, 0, 128), (0, 128, 128), (192, 192, 192),
                (128, 128, 128), (255, 0, 0), (0, 255, 0), (255, 255, 0),
                (0, 0, 255), (255, 0, 255), (0, 255, 255),
                (255, 255, 255))[n]
    if n < 232:
        n -= 16
        cube = (0, 95, 135, 175, 215, 255)
        return cube[n // 36], cube[(n // 6) % 6], cube[n % 6]
    v = 8 + 10 * (n - 232)
    return v, v, v


def rel_lum(rgb):
    """WCAG 相对亮度（sRGB 线性化）。"""
    def _c(v):
        v = float(v) / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * _c(r) + 0.7152 * _c(g) + 0.0722 * _c(b)


def contrast(a, b):
    """WCAG 对比度。"""
    la, lb = rel_lum(a), rel_lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _focus_pool(lv, dark):
    """聚焦底候选：``[(SGR 值, 实际 RGB)]``。"""
    if lv == "16":
        codes = _FOCUS_16_DARK if dark else _FOCUS_16_LIGHT
        return [(c, _ANSI16_BG_RGB[c]) for c in codes]
    rgbs = _FOCUS_DARK_RGB if dark else _FOCUS_LIGHT_RGB
    if lv == "256":
        return [(_xterm(c), _xterm_rgb(_xterm(c))) for c in rgbs]
    return [(c, c) for c in rgbs]


def _focus_safe(cand, specs, lv):
    """候选底是否会「吃掉」某个前景：同 RGB、或 16 档同色号。"""
    value, rgb = cand
    for frgb, ansi in specs:
        if max(abs(a - b) for a, b in zip(rgb, frgb)) <= 24:
            return False
        if lv == "16" and ansi == str(value):
            return False
    return True


def _focus_params(value, rgb, lv):
    if lv == "truecolor":
        return ["48", "2", str(rgb[0]), str(rgb[1]), str(rgb[2])]
    if lv == "256":
        return ["48", "5", str(value)]
    return [str(value)]


def _distinguishable(bg_rgb, base_rgb):
    """底块与页面底是否分得出来：亮度差够，或色相（RGB 差值）够。"""
    if base_rgb is None:
        return True
    if contrast(bg_rgb, base_rgb) >= 1.15:
        return True
    return max(abs(a - b) for a, b in zip(bg_rgb, base_rgb)) >= 40


def _focus_pool_order():
    """按主题决定深/浅池的尝试顺序；深池只作次选，不再无条件先试。

    [2026-11-10 签字版] light 的前景是暗的，先试深池会让 ``#000000`` 抢跑；
    HC 是黑底，仍先深池。未登记主题显式失败，与 ``set_theme`` 同一条纪律。
    """
    name = theme_name()
    if name == "light":
        return (False, True)
    if name in ("dark", "high-contrast"):
        return (True, False)
    raise ValueError("未知主题 %r；无法决定 focus 候选池顺序" % name)


def focus_bg_params(fg_specs, lv=None):
    """挑聚焦底色：只回**背景**参数，前景一个字节都不动。

    ``fg_specs`` = 未聚焦态实际使用的前景 ``[(rgb, ansi16)]``。

    1. 深底 / 浅底两池按主题顺序试（light 先浅池，dark/HC 先深池），取第一个
       对所有前景都达到 ``_focus_target()`` 的候选（等价于「亮前景→深底、
       暗前景→浅底」，但不会被中间调的粉紫骗到把浅底配给亮前景）；目标是
       主题相关的：HC 按正文 4.5，其余按 ``FOCUS_MIN_CONTRAST`` 3.0；
    2. 候选先过两关：与任一前景同 RGB / 16 档同色号的不选（90/100 陷阱），
       与 canvas 差异太小（<1.25）的不选 —— 否则「聚焦」根本看不见；
    3. 都不达标时退回池内「最差不低于」的那个，至少不会掉到看不见。
    """
    lv = lv or level()
    specs = [(tuple(int(c) for c in rgb), str(ansi or ""))
             for rgb, ansi in (fg_specs or []) if rgb]
    if lv == "none" or not specs:
        return []
    canvas = role_spec("canvas", bg=True)
    base = canvas[0] if canvas else None
    target = _focus_target()
    best = None
    for dark in _focus_pool_order():
        pool = _focus_pool(lv, dark)
        safe = [c for c in pool if _focus_safe(c, specs, lv)] or pool
        if base is not None:
            visible = [c for c in safe if _distinguishable(c[1], base)]
            safe = visible or safe
        for value, rgb in safe:
            worst = min(contrast(rgb, f[0]) for f in specs)
            if best is None or worst > best[0]:
                best = (worst, value, rgb)
            if worst >= target:
                return _focus_params(value, rgb, lv)
    return _focus_params(best[1], best[2], lv)


def fg(role, lv=None):
    """角色前景色转义序列；无色档返回空串。"""
    params = color_params(role, lv)
    if not params:
        return ""
    return "\033[" + ";".join(params) + "m"


def _sgr(role=None, bold=False, dim=False, italic=False,
         underline=False, strike=False, lv=None, bg=None):
    lv = lv or level()
    if lv == "none":
        return ""
    params = color_params(role, lv) if role else []
    if bg:
        params += color_params(bg, lv, bg=True)
    if bold:
        params.append("1")
    if dim:
        params.append("2")
    if italic:
        params.append("3")
    if underline:
        params.append("4")
    if strike:
        params.append("9")
    if not params:
        return ""
    return "\033[" + ";".join(params) + "m"


def style(text, role=None, bold=False, dim=False, italic=False,
          underline=False, strike=False, lv=None, bg=None):
    """给一段文本上色（单开单闭，段末复位）；bg 可选背景语义色。"""
    seq = _sgr(role, bold, dim, italic, underline, strike, lv, bg)
    if not seq:
        return str(text)
    return seq + str(text) + _RST


def paint(text, role=None, **attrs):
    """``style`` 的别名，读起来更短。"""
    return style(text, role, **attrs)


# ═══════════════════════════════════════════════════════
# 六、超链接（OSC 8）
# ═══════════════════════════════════════════════════════
def osc8_ok():
    """当前终端是否可以使用 OSC 8 超链接（不支持的终端绝不发原始序列）。

    只问 `enabled()`：NO_COLOR 的优先级已经由 `level()` 统一裁决过
    （显式 ``XLLY_CLI_COLOR`` 可以覆盖 NO_COLOR），这里再否决一次就会
    让「显式要求颜色」的调用方拿不到超链接。
    """
    return (enabled() and _isatty()
            and not _truthy("XLLY_CLI_NO_HYPERLINK"))


def hyperlink(url, text=None):
    """把链接渲染成可点击文本。

    支持 OSC 8 的终端（Windows Terminal / iTerm2 / WezTerm / VTE）里可点击；
    否则降级成「文本 (url)」——绝不把原始 OSC 序列写进不支持它的终端。
    """
    text = url if text is None else text
    url = str(url or "")
    if not url:
        return style(text, "link")
    if osc8_ok():
        return ("\x1b]8;;" + url + "\x1b\\"
                + style(text, "link", underline=True)
                + "\x1b]8;;\x1b\\")
    if text == url:
        return str(url)
    return "%s (%s)" % (text, url)


# ═══════════════════════════════════════════════════════
# 七、字符 / 宽度工具
# ═══════════════════════════════════════════════════════
# [2026-11-09 R136.67] 「零宽」唯一判定源已下沉到 ``cli/widths.py`` 的序列
# 边界状态机（``seq_end`` / ``match_seq`` / ``plain`` / ``tokens``）。宽度、
# 折行、裁剪、命中矩形、复制文本五处统一经同一套函数，不许各写一条正则。
# 这里重导出，保持 ``U.plain`` / ``U.match_seq`` 等既有调用点不变；图形哨兵
# 是 TUI 帧概念，留在本模块。
from .widths import match_seq, plain, seq_end, tokens   # noqa: F401

# ── R136.96 下沉模块重导出：外部调用点（U.glyph / U.trunc / U.tool_role …）
#    一律零改动。以下名字是本模块的公开契约，不要删除。
from .ui_glyph import (  # noqa: F401
    ENC_FALLBACK, GLYPHS, _RST, _ascii_mode, _encodable, _truthy,
    enc_fix, glyph, unicode_ok,
)
from .ui_text import (  # noqa: F401
    cw, dw, has_gfx_marker, is_gfx_marker, pad, split_at, split_visible,
    trunc, visible,
)
from .ui_toolmap import _tool_role_table, tool_role  # noqa: F401


# 七、图形哨兵判定（is_gfx_marker / has_gfx_marker）已下沉至 cli/ui_text.py。


# 字形与编码降级（_ascii_mode/_encodable/unicode_ok/ENC_FALLBACK/enc_fix/glyph）
# 已下沉至 cli/ui_glyph.py，本模块重导出。


# 显示宽度与折行（dw/cw/pad/trunc/split_visible/split_at/visible）
# 已下沉至 cli/ui_text.py，本模块重导出。


# ═══════════════════════════════════════════════════════
# 八、语言 / 工具 / 角色映射
# ═══════════════════════════════════════════════════════
def lang_role(lang):
    """代码语言 -> 角色名（决定徽标与轨道颜色）。"""
    key = (lang or "").strip().lower()
    if not key:
        return "code.default"
    return _LANG_ROLES.get(key, "code.default")


# 工具分类（tool_role / _tool_role_table）已下沉至 cli/ui_toolmap.py，本模块重导出。
# ═══════════════════════════════════════════════════════
# 九、版面计算
# ═══════════════════════════════════════════════════════
def body_avail(cols):
    """正文可用列宽（去掉左轨道）。"""
    return max(12, int(cols) - RAIL_W)


def core_avail(cols):
    """正文里嵌套内容（代码/表格）的可用列宽（再去掉缩进）。"""
    return max(8, body_avail(cols) - INDENT)


def num_width(total):
    """代码行号栏宽度：按总行数定，至少 NUM_W_MIN。"""
    return max(NUM_W_MIN, min(NUM_W_MAX, len(str(max(1, int(total))))))


def describe():
    """规范摘要（供测试与 /status 展示）。"""
    return {
        "spec_version": SPEC_VERSION,
        "level": level(),
        "roles": {k: {"rgb": list(v["rgb"]), "ansi16": v["ansi16"],
                      "desc": v["desc"]}
                  for k, v in ROLES.items()},
        "glyphs": {k: list(v) for k, v in GLYPHS.items()},
    }
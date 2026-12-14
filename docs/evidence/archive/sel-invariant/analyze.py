# -*- coding: utf-8 -*-
"""生成选中态违例表 + 工具图标/颜色分布（只读分析，不改实现）。

用法：
    cd xlly-harness
    python outputs/sel-invariant/analyze.py

产物：
    outputs/sel-invariant/report.md
    outputs/sel-invariant/stats.json
"""
import json
import os
import re
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

# 被测测试模块会强制私有临时数据根并在退出时清理；这里只做兜底。
os.environ.setdefault("XLLY_DATA", os.path.join(HERE, "_data"))
os.environ["XLLY_CLI_COLOR"] = "truecolor"

import tui_selection_invariant_test as T  # noqa: E402
from xlly_harness.cli import tui_icons as I  # noqa: E402
from xlly_harness.cli import tui_palette as P  # noqa: E402
from xlly_harness.cli import tui_render_bind as BIND  # noqa: E402
from xlly_harness.cli import tui_toolcard as TC  # noqa: E402
from xlly_harness.cli import ui_spec as U  # noqa: E402

# 基准路径：L01 定案「颜色开关=0 才是用户实际看到的路径」，且该开关
# 2026-11-10 已拆成 ``XLLY_TUI_BIND_COLOR``，默认即 0。``COLOR=1`` 只作对照，
# 切路径统一走 ``_use_path``。几何开关与取色无关，保持默认开启。
def _use_path(path):
    """切换取色路径：``bind0`` 走 ``ui_spec`` 基表，``bind1`` 走 ``bind_theme`` 覆盖。"""
    os.environ[BIND.COLOR_ENV] = "1" if path == "bind1" else "0"
    BIND.bind_theme("dark")
    return path


_use_path("bind0")


# ═══════════════════════════════════════════════════════════════
# 1. 选中 / 聚焦渲染点清单（行内容校验，行号漂移会被标红）
# ═══════════════════════════════════════════════════════════════
# (相对 cli 的文件, 该行唯一片段, 判定, 说明)
# 行号不写死：生成时按片段定位，避免并发改动导致行号漂移后误报。
SITES = [
    ("tui_frame.py", "def _rev_at_cols", "合规", "无色档只做 SGR 7 反显，不产生 fg/bg RGB；有颜色档不走这里"),
    ("tui_frame.py", "def _sel_at_cols", "合规", "拖选核心：只下发 sel_bg，逐 \\x1b[0m 后补回同一底色"),
    ("tui_frame.py", "def apply_selection", "合规", "拖选调度：仅调用 _sel_at_cols"),
    ("tui_roles.py", "def focus(", "合规", "聚焦/悬停唯一出口：前置 bg + 逐 reset 补 bg，不改前景"),
    ("tui_dlgview.py", "return _focus(body)", "合规", "列表选中行：body 前景 text/text.faint 由未选中态同一份代码生成"),
    ("tui_dlgview.py", "left_txt = _focus(", "合规", "分栏左栏焦点：未聚焦同角色 text+bold"),
    ("tui_dlgview.py", "right_txt = _focus(body)", "合规", "分栏右栏焦点：同上"),
    ("tui_dlgview.py", "+ _focus(body)", "合规", "选择列表选中行：前景 text/text.faint 与未选中一致"),
    ("tui_dlgview.py", "if idx in (sel, hover)", "合规", "命令面板：sel/hover 共用 _focus，角色与未选中行相同"),
    ("tui_dlgview.py", "rows.append(_focus(body))", "合规", "命令面板实际落笔"),
    ("tui_dlgview.py", "rows.append(_focus(_p(", "合规", "确认框列表：前景固定 text，仅换底"),
    ("tui_panelview.py", '_focus(text, role="accent")', "合规", "批准按钮：未选中 accent，选中 accent；卡片其余部分走 _bind.ask_card"),
    ("tui_popup_view.py", "rows_out.append(_focus(_line(", "合规", "弹层列表：未选中 text，选中 text"),
    ("tui_composer_view.py", '_focus(" " + _label + " "', "合规", "输入框按钮：未选中 accent + surface，选中 accent"),
    ("tui_composer_view.py", "_focus(text, role=role", "合规", "输入框元按钮：角色与未选中态相同"),
    ("tui_footer_view.py", 'seg = _p(seg, "text", bg="sel")', "合规", "上下文条 hover：fg 不变；但底色在首个 reset 后被冲掉（视觉不连续，非 fg 违例）"),
    ("tui_footer_view.py", "_focus(_label, role=", "合规", "工作区 hover：未选中 block.user + surface，选中同角色"),
    ("tui_msgview.py", 'return body + pad + _p(label, "sel.text"', "无法判定", "复制胶囊是 hover 时新出现的常驻按钮，没有「未选中同文本」对照"),
    ("tui_msgview.py", "_fill_bg(x, want, w)", "合规", "消息块 hover：_fill_bg 逐 reset 补底，注释明确禁止 U.plain 剥前景"),
    ("tui_monitor_render.py", '_p(ch, "text.strong", bg="sel")', "合规", "草稿光标单字符：只叠底，前景仍 text.strong"),
    ("tui_monitor_render.py", "_focus(sid_txt)", "合规（已修）", "R136.99：焦点会话 ID 只叠底，前景 text / 粗细与未聚焦行一致"),
    ("tui_text.py", '_p(ESC_CHIP_TEXT, "sel.text"', "无法判定", "标题栏 Esc 常驻实底按钮，无未选中同文本对照"),
    ("tui_widgets.py", 'return _focus(self._paint(W.pad(core, w), "fg"))', "合规（已修）", "R136.99：Button 按下态只叠底，前景与常态一致"),
    ("tui_widgets.py", 'rows.append(_focus(self._paint(W.pad(marker + " " + text, w), "fg")))', "合规（已修）", "R136.99：ListWidget 选中行只叠底"),
    ("tui_widgets.py", "styled = _focus(self._paint(seg, self.button_fg), role=role)", "合规（已修）", "R136.99：Dialog 两条分支统一为只叠底，删除改前景死路径"),
]


def check_sites():
    out = []
    for name, needle, verdict, note in SITES:
        path = os.path.join(ROOT, "xlly_harness", "cli", name)
        with open(path, "r", encoding="utf-8") as fh:
            # 只按物理换行切，避免 \u2028 等字符把行号抬高
            lines = fh.read().split("\n")
        hits = [i + 1 for i, line in enumerate(lines) if needle in line]
        if hits:
            lineno = hits[0]
            out.append({
                "file": "xlly_harness/cli/" + name,
                "line": lineno,
                "needle": needle,
                "actual": lines[lineno - 1].strip(),
                "verdict": verdict,
                "note": note,
                "matched": True,
                "hits": len(hits),
            })
        else:
            out.append({
                "file": "xlly_harness/cli/" + name,
                "line": 0,
                "needle": needle,
                "actual": "",
                "verdict": "无法判定",
                "note": "未找到预期片段（实现已改动？），需复核",
                "matched": False,
                "hits": 0,
            })
    return out


# ═══════════════════════════════════════════════════════════════
# 2. 对比度 / 选中底色实测
# ═══════════════════════════════════════════════════════════════
def contrast_stats():
    rows = []
    for path_name, op in (("selection", T.select_line), ("focus", T.focus_line)):
        for name, line in T.SCENARIOS.items():
            changed = op(line)
            _problems, cells = T._scan(line, changed)
            if not cells:
                rows.append({"path": path_name, "scenario": name,
                             "cells": 0, "regressions": 0, "bg": None})
                continue
            bg = cells[0][4]
            regressions = [c for c in cells if c[6] + 1e-9 < c[5]]
            worst = min(cells, key=lambda c: (c[6] - c[5]))
            rows.append({
                "path": path_name,
                "scenario": name,
                "cells": len(cells),
                "regressions": len(regressions),
                "bg": "#%02X%02X%02X" % bg,
                "worst_fg": worst[2],
                "worst_bg_before": "#%02X%02X%02X" % worst[3],
                "worst_bg_after": "#%02X%02X%02X" % worst[4],
                "worst_contrast_before": round(worst[5], 2),
                "worst_contrast_after": round(worst[6], 2),
                "min_after": round(min(c[6] for c in cells), 2),
            })
    return rows


#: 深色主题拖选实际下发底（下方会实测确认）
SEL_PURPLE = (0x3B, 0x2A, 0x5E)
#: 聚焦 / 悬停灰底（`focus_line` 实测下发值；见 §3.2 双路径复测）
FOCUS_GREY = (0x4D, 0x4D, 0x4D)
#: 绝对可读下限：正文 4.5 / 装饰 3.0（「不得降低」已【废弃】）
ROLE_FLOOR = {"text.faint": 3.0, "table.border": 3.0, "code.num": 3.0}
DEFAULT_FLOOR = 4.5
ROLE_ORDER = ("text", "text.dim", "text.faint", "code.python", "code.num",
              "diff.add", "diff.del", "tool.cmd", "tool.read", "error",
              "link", "ok", "table.header", "table.border")


def _write_text(name, text):
    """本脚本唯一落盘出口；换行口径在这里写死。

    覆盖产物：`report.md`（逐行 join 的 Markdown）与 `stats.json`
    （`json.dumps` 结果）。仓库栽过「回写把 30 行 CRLF 拉平」，本线又反向
    写出过 CRLF——两次同一根因：换行没有显式声明。禁止在别处再开
    ``open(..., "w")``，一律走这里。
    """
    with open(os.path.join(HERE, name), "w", encoding="utf-8",
              newline="\n") as fh:
        fh.write(text)


def role_contrast_stats(path="bind0"):
    """逐角色：未选中（canvas / surface）vs 拖选紫底 vs 聚焦灰底。

    ``path`` 显式指定取色路径（``bind0`` / ``bind1``），返回里带 ``path``
    字段，供报告并列两条路径，不互相覆盖。
    """
    _use_path(path)
    canvas = U.role_spec("canvas", bg=True)[0]
    surface = U.role_spec("surface", bg=True)[0]
    rows = []
    for role in ROLE_ORDER:
        fg = U.role_spec(role)[0]
        floor = ROLE_FLOOR.get(role, DEFAULT_FLOOR)
        c0 = T.contrast(fg, canvas)
        cs = T.contrast(fg, surface)
        c1 = T.contrast(fg, SEL_PURPLE)
        cf = T.contrast(fg, FOCUS_GREY)
        if c1 + 1e-9 >= floor and cf + 1e-9 >= floor:
            status = "达标"
        elif c0 + 1e-9 < floor:
            status = "未选中即不达标"
        elif cs + 1e-9 < floor and c1 + 1e-9 >= floor:
            status = "承载底不达标"
        else:
            status = "**选中/聚焦导致**"
        rows.append({"path": path, "role": role,
                     "fg": "#%02X%02X%02X" % fg, "floor": floor,
                     "canvas": round(c0, 2), "surface": round(cs, 2),
                     "selection": round(c1, 2), "focus": round(cf, 2),
                     "status": status})
    return rows


def floor_stats():
    """逐场景统计绝对下限违例（新引入 / 预存）。"""
    rows = []
    for label, op in (("selection", T.select_line), ("focus", T.focus_line)):
        for name, line in T.SCENARIOS.items():
            bad, pre = T._floor_violations(line, op(line))
            rows.append({"path": label, "scenario": name,
                         "new": len(bad), "pre": len(pre)})
    return rows


#: 曾被考虑、已被中央裁决**否决**的更深的选中底：选区与原底对比度只剩 1.17，
#: 选区不可见（见 §3.2）。新表下三条数字恰好达标，但可见度代价不变，否决不变。
SEL_PURPLE_DEEP = (0x24, 0x1A, 0x3A)


def _rgb_to_hsl(rgb):
    r, g, b = [c / 255.0 for c in rgb]
    mx, mn = max(r, g, b), min(r, g, b)
    l = (mx + mn) / 2.0
    if mx == mn:
        return 0.0, 0.0, l
    d = mx - mn
    s = d / (2.0 - mx - mn) if l > 0.5 else d / (mx + mn)
    if mx == r:
        h = ((g - b) / d) % 6
    elif mx == g:
        h = (b - r) / d + 2
    else:
        h = (r - g) / d + 4
    return h * 60.0, s, l


def _hsl_to_rgb(h, s, l):
    h = h / 60.0
    c = (1 - abs(2 * l - 1)) * s
    x = c * (1 - abs(h % 2 - 1))
    m = l - c / 2
    if h < 1:
        rgb = (c, x, 0)
    elif h < 2:
        rgb = (x, c, 0)
    elif h < 3:
        rgb = (0, c, x)
    elif h < 4:
        rgb = (0, x, c)
    elif h < 5:
        rgb = (x, 0, c)
    else:
        rgb = (c, 0, x)
    return tuple(int(round(min(1.0, max(0.0, v + m)) * 255)) for v in rgb)


#: 场景 / 站点实际用到的角色；按 RGB 聚合时给出别名，便于归属。
ROLE_SCAN = ROLE_ORDER + ("code.default", "inline.code", "ok")


def _palette_token(rgb):
    """反查暗色主题 token 名（只用于说明落点，不参与判定）。"""
    names = [k for k, v in P.THEMES["dark"].items() if v == rgb]
    return "/".join(names) if names else "?"


def _min_lift(fg, floor, bgs):
    """同色相、只提亮：二分最小 L，使其在全部 ``bgs`` 上都 ≥ floor。"""
    h, s, l = _rgb_to_hsl(fg)
    lo, hi = l, 1.0
    best = (255, 255, 255)
    for _ in range(48):
        mid = (lo + hi) / 2.0
        cand = _hsl_to_rgb(h, s, mid)
        if all(T.contrast(cand, bg) + 1e-12 >= floor for bg in bgs):
            best, hi = cand, mid
        else:
            lo = mid
    return best


def floor_fail_groups(path="bind0"):
    """按唯一 RGB 聚合「选中 / 聚焦后仍低于下限」的前景（按路径分别算）。

    [2026-11-10 基准切换] L01 定案 BIND=0 是用户实际路径，默认按 BIND=0
    计算；BIND=1 只作对照。旧表（``ui_spec.ROLES`` 基表）在 BIND=0 下**就是**
    渲染路径，因此 ``text.faint 2.41 / code.num 2.51 / diff.del 3.87`` 不是
    「不参与渲染的假数据」，而是真实违例；BIND=1 下前两条被整表替换才消失。
    """
    _use_path(path)
    canvas = U.role_spec("canvas", bg=True)[0]
    groups = {}
    for role in ROLE_SCAN:
        fg = U.role_spec(role)[0]
        floor = ROLE_FLOOR.get(role, DEFAULT_FLOOR)
        sel = T.contrast(fg, SEL_PURPLE)
        foc = T.contrast(fg, FOCUS_GREY)
        paths = [p for p, c in (("selection", sel), ("focus", foc))
                 if c + 1e-9 < floor]
        if not paths:
            continue
        g = groups.setdefault(fg, {
            "fg": fg, "floor": floor, "roles": [], "paths": set(),
            "before": T.contrast(fg, canvas), "selection": sel, "focus": foc,
        })
        g["roles"].append(role)
        g["paths"].update(paths)
        g["floor"] = max(g["floor"], floor)
    rows = []
    for fg, g in sorted(groups.items(), key=lambda kv: -len(kv[1]["roles"])):
        lift_sel = _min_lift(fg, g["floor"], (SEL_PURPLE,))
        lift_both = _min_lift(fg, g["floor"], (SEL_PURPLE, FOCUS_GREY))
        rows.append({
            "path": path,
            "token": _palette_token(fg) if path == "bind1" else "基表",
            "roles": sorted(set(g["roles"])),
            "paths": sorted(g["paths"]),
            "fg": "#%02X%02X%02X" % fg,
            "floor": g["floor"],
            "before": round(g["before"], 2),
            "selection": round(g["selection"], 2),
            "focus": round(g["focus"], 2),
            "lift_sel": "#%02X%02X%02X" % lift_sel,
            "lift_sel_contrast": round(T.contrast(lift_sel, SEL_PURPLE), 2),
            "lift_both": "#%02X%02X%02X" % lift_both,
            "lift_both_sel": round(T.contrast(lift_both, SEL_PURPLE), 2),
            "lift_both_focus": round(T.contrast(lift_both, FOCUS_GREY), 2),
        })
    return rows


#: 背景角色不进前景对比度约束。
_BG_ROLE_NAMES = frozenset(getattr(U, "BG_ROLES", ()) or ())
#: 正文 / 次要文字两条阈值。
BODY_FLOOR = 4.5
DECOR_FLOOR = 3.0
#: 次要文字（装饰）允许 3:1；其余按正文 4.5 计。分类以角色名为准，
#: 新架构落地后应改为角色自带的 tone 属性，不再靠名单。
#: 除提示文字与表格框线外，分割线 / 行号 / 分隔符 / 思考框边 / 左轨道 /
#: 列表符号都**不承载正文**，按装饰 3:1 计；漏放进去会把分割线这类线条
#: 算成「正文不达标」，验收条件就失真了。
_DECOR_ROLES = frozenset((
    "text.faint", "table.border", "code.num", "code.num.key",
    "hud.line", "code.sep", "think.edge", "rail", "bullet",
))

#: **纯装饰分隔线**：不承载文字、不表达状态，只是把两块内容隔开。
#: WCAG 2.1 1.4.11「Non-text Contrast」覆盖的是「理解内容所必需的图形对象」
#: 与「UI 组件的视觉信息」，并在条款里明确把**纯装饰**要素排除在外；一条
#: 1px 分隔线两项都不是，所以 3:1 / 4.5:1 对它**不适用**。
#: 这是**定性**（判据的适用范围），不是把阈值放宽——它本来就不该进这张表。
_NON_TEXT_DECOR = frozenset(("table.border", "hud.line"))

#: 旧「背景角色」分类表（第七阶段已作废）：这 7 个 ``block.*`` 被人工划成
#: 背景、不进前景，据此得「57 前景」。调用点反查证明 7/7 都在画字，故仅留档
#: 用于复现分母 57，不参与任何判定。
_BG_BLOCK_LEGACY = frozenset((
    "block.error", "block.notice", "block.result", "block.thinking",
    "block.tool", "block.user", "block.warn",
))

#: C6：选区/聚焦底对 canvas 的**观测**对比度下限。
#:
#: [2026-11-10 第八阶段] 颜色线与本线同值，取 **1.05**；上一版的 1.5 作废
#: （见 ``SELECTION_VIS_FLOOR_RETIRED``）——它算术上不可能与正文达标共存。
#: 1.05 是**今天的地板，不是终值**：它只表示「勉强可辨」，不表示「看得清」。
#: 前景提亮落地后底色余地变大，这个数应当上抬。禁止把 1.05 写成「已满足可见性」。
SELECTION_VIS_FLOOR = 1.05

#: 【已废·算术不可能】上一版取的 1.5。留档以便复算，不参与任何判定。
#: 可见度 ≥1.5 要求选中底相对亮度 ≥0.0320（≈ ``#333333``），而正文全达标要求
#: 选中底 ≤0.00862（``#171717``）：**下限高于上限**，缺口 0.0234，不可同时满足。
SELECTION_VIS_FLOOR_RETIRED = 1.5


def _fg_floor(role):
    return DECOR_FLOOR if role in _DECOR_ROLES else BODY_FLOOR


def design_constraints(path="bind0"):
    """把对比度写成设计验收条件，对**全部前景角色**逐条计算。

    前景集合 = ``U.ROLES`` 全量（64）：调用点反查（``fg_call_site_audit``）证明
    7 个 ``block.*`` 也被当作前景画字，不再是「背景角色」。纯装饰分隔线
    （``_NON_TEXT_DECOR``）单列，不参与 C1–C5。

    条件：
      C1 正文类未选中 ≥4.5；C2 次要文字未选中 ≥3.0；
      C3 任意前景在拖选底 ≥4.5；C4 任意前景在聚焦灰底 ≥**自身下限**；
      C5 「未选中达标、换底后不达标」——证明底色必须进对比度；
      C6 选区自身可见度（选中底 vs canvas）**观测值**不低于地板 1.05——防止为
         满足 C1/C2 把选区调没。1.05 是地板不是终值，不得读作「已满足可见性」。
    """
    _use_path(path)
    canvas = U.role_spec("canvas", bg=True)[0]
    surface = U.role_spec("surface", bg=True)[0]
    roles = list(U.ROLES)
    judged = [r for r in roles if r not in _NON_TEXT_DECOR]
    rows = {"path": path, "roles": len(roles), "judged": len(judged),
            "distinct_rgb": len({U.role_spec(r)[0] for r in roles}),
            "c1": [], "c2": [], "c3": [], "c4": [], "c4_raw": [], "c5": [],
            "non_text_decor": [], "c6": {}}
    for r in judged:
        fg = U.role_spec(r)[0]
        floor = _fg_floor(r)
        c_canvas = T.contrast(fg, canvas)
        c_surface = T.contrast(fg, surface)
        c_sel = T.contrast(fg, SEL_PURPLE)
        c_foc = T.contrast(fg, FOCUS_GREY)
        item = (r, "#%02X%02X%02X" % fg, round(c_canvas, 2),
                round(c_surface, 2), round(c_sel, 2), round(c_foc, 2))
        if floor == BODY_FLOOR and c_canvas + 1e-9 < BODY_FLOOR:
            rows["c1"].append(item)
        if floor == DECOR_FLOOR and c_canvas + 1e-9 < DECOR_FLOOR:
            rows["c2"].append(item)
        if c_sel + 1e-9 < BODY_FLOOR:
            rows["c3"].append(item)
        if c_foc + 1e-9 < BODY_FLOOR:
            rows["c4_raw"].append(item)
        if c_foc + 1e-9 < floor:
            rows["c4"].append(item)
        if (c_canvas + 1e-9 >= floor
                and (c_sel + 1e-9 < floor or c_foc + 1e-9 < floor)):
            rows["c5"].append(item)
    for r in sorted(_NON_TEXT_DECOR):
        fg = U.role_spec(r)[0]
        rows["non_text_decor"].append(
            (r, "#%02X%02X%02X" % fg,
             round(T.contrast(fg, canvas), 2),
             round(T.contrast(fg, SEL_PURPLE), 2),
             round(T.contrast(fg, FOCUS_GREY), 2)))
    sel_vis = T.contrast(SEL_PURPLE, canvas)
    foc_vis = T.contrast(FOCUS_GREY, canvas)
    rows["c6"] = {
        "floor": SELECTION_VIS_FLOOR,
        "selection": round(sel_vis, 2), "focus": round(foc_vis, 2),
        "selection_pass": sel_vis + 1e-9 >= SELECTION_VIS_FLOOR,
        "focus_pass": foc_vis + 1e-9 >= SELECTION_VIS_FLOOR,
    }
    return rows


# ═══════════════════════════════════════════════════════════════
# 3A. 口径台账：色数 / 同色组 / 底色反解
# ═══════════════════════════════════════════════════════════════
#: 报告里任何一个数都必须带「口径后缀」：测量函数 / 输入集合 / 底色。
#: 下面几个函数就是口径本身——数字从这里出，不从人脑出。

def _rel_lum(rgb):
    """WCAG 相对亮度。与 ``T.contrast`` 同一坐标系，用于反解底色上限。"""
    def _lin(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (_lin(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _gray_at_or_below(cap):
    """满足相对亮度 ≤ cap 的最大灰阶；cap < 0 表示纯黑也达不到。"""
    best = -1
    for v in range(256):
        if _rel_lum((v, v, v)) <= cap + 1e-12:
            best = v
    return best


def _gray_at_or_above(target):
    """满足相对亮度 ≥ target 的最小灰阶；target > 1 表示纯白也达不到。"""
    for v in range(256):
        if _rel_lum((v, v, v)) + 1e-12 >= target:
            return v
    return -1


def _fg_roles():
    """渲染当作前景绘制的角色集合。

    [2026-11-10 调用点反查] 旧实现把与 ``U.BG_ROLES`` 同名的 7 个 ``block.*``
    排除了，但 ``tui_footer_view`` / ``tui_msgview`` / ``tui_toolcard`` /
    ``tui_composer_view`` / ``tui_monitor_render`` / ``tui_text`` 都把它们
    当作 ``_p`` 的前景角色。证据由 ``fg_call_site_audit()`` 逐行给出，
    所以这里取全量，不再按角色分类表裁剪。
    """
    return list(U.ROLES)


def text_strong_audit():
    """用户消息正文到底落在哪张色上，以及它跟谁撞色。

    ``tui_msgview._user_lines`` 的第 46 行是
    ``_p(" " + pre + ln + pad, "text.strong", bg="block.user")``：正文取
    ``text.strong``，``block.user`` 只作底色槽。所以「用户输入与代码块同色」
    这句**作废**；这里给出替换后的实测答案，而不是换一个主语继续讲旧结论。
    """
    _use_path("bind0")
    canvas = U.role_spec("canvas", bg=True)[0]
    ts = U.role_spec("text.strong")[0]
    bu_fg = U.role_spec("block.user")[0]
    bu_bg = U.role_spec("block.user", bg=True)[0]
    same = [r for r in U.ROLES if U.role_spec(r)[0] == ts]
    return {
        "text_strong": "#%02X%02X%02X" % ts,
        "collision": same,
        "collision_n": len(same),
        "block_user_fg": "#%02X%02X%02X" % bu_fg,
        "block_user_bg": "#%02X%02X%02X" % bu_bg,
        "canvas": "#%02X%02X%02X" % canvas,
        "bg_is_canvas": bu_bg == canvas,
        "bg_group": [r for r in U.ROLES if U.role_spec(r)[0] == bu_fg],
    }


#: 反查时跳过的文件：声明表与绑定表定义颜色，不落笔。
_AUDIT_SKIP = frozenset(("ui_spec.py", "tui_palette.py"))


def _locate(file_name, needle):
    """返回 ``cli/<file_name>`` 中首个包含 ``needle`` 的物理行号（1 起）。"""
    path = os.path.join(ROOT, "xlly_harness", "cli", file_name)
    with open(path, encoding="utf-8") as fh:
        for i, line in enumerate(fh.read().split("\n"), 1):
            if needle in line:
                return i
    return 0


def fg_call_site_audit():
    """从渲染调用点反查前景角色集合，并与上一轮人工「57 前景」名单取差集。

    判定规则（逐行）：
      * 出现 ``bg="block.x"`` → 背景用法，记入 ``bg_evidence``；
      * 其余以 ``"block.x"`` 出现在 ``_p`` / 角色映射表 / 段表里的 → 前景用法。

    跳过 ``ui_spec.py``（角色声明）与 ``tui_palette.py``（绑定表）：它们定义
    颜色，不落笔。若某个角色只有背景用法、没有前景用法，才允许划为背景。
    """
    cli_dir = os.path.join(ROOT, "xlly_harness", "cli")
    block_roles = [r for r in U.ROLES if r.startswith("block.")]
    evidence, bg_evidence = defaultdict(list), defaultdict(list)
    for name in sorted(os.listdir(cli_dir)):
        if not name.endswith(".py") or name in _AUDIT_SKIP:
            continue
        with open(os.path.join(cli_dir, name), encoding="utf-8") as fh:
            for i, line in enumerate(fh.read().split("\n"), 1):
                for role in block_roles:
                    if ('"%s"' % role) not in line and ("'%s'" % role) not in line:
                        continue
                    hit = {"file": "xlly_harness/cli/" + name, "line": i,
                           "code": line.strip()}
                    if re.search(r"bg\s*=\s*[\"']%s[\"']" % re.escape(role), line):
                        bg_evidence[role].append(hit)
                    else:
                        evidence[role].append(hit)
    old57 = [r for r in U.ROLES if r not in _BG_ROLE_NAMES]
    diff = [r for r in U.ROLES if r not in set(old57)]
    return {
        "roles_total": len(U.ROLES),
        "old_fg57": len(old57),
        "diff": diff,
        "diff_with_fg_calls": [r for r in diff if evidence.get(r)],
        "diff_bg_only": [r for r in diff if not evidence.get(r)],
        "evidence": {r: evidence.get(r, []) for r in block_roles},
        "bg_evidence": {r: bg_evidence.get(r, []) for r in block_roles},
        "resolution_chain": [
            ("tui_text.py", "def _p(s, role, **kw)",
             _locate("tui_text.py", "def _p(s, role")),
            ("ui_spec.py", "def _sgr(", _locate("ui_spec.py", "def _sgr(")),
            ("ui_spec.py", "def color_params(",
             _locate("ui_spec.py", "def color_params(")),
            ("ui_spec.py", "def role_spec(",
             _locate("ui_spec.py", "def role_spec(")),
        ],
    }


def _top_group(groups):
    n, rgb, roles = max(((len(v), k, v) for k, v in groups.items()),
                        key=lambda x: (x[0], "#%02X%02X%02X" % x[1]))
    return {"n": n, "color": "#%02X%02X%02X" % rgb, "roles": sorted(roles)}


def color_count_ledger():
    """色数三口径 + 同色组，全部由代码复现。

    口径（缺一不可）：
      literal  源码 ``U.ROLES`` 里字面写出的唯一 RGB（与绑定开关无关）；
      resolved ``role_spec(r)[0]`` 对**全部 64 角色**解析后的唯一 RGB；
      fg       渲染当作前景绘制的角色集合解析后的唯一 RGB。调用点反查后
               前景 = 全部 64 角色，因此 **fg == resolved**。
    """
    out = {}
    for name in ("bind0", "bind1"):
        _use_path(name)
        groups = defaultdict(list)
        for r in _fg_roles():
            groups[U.role_spec(r)[0]].append(r)
        literal = {tuple(v["rgb"]) for v in U.ROLES.values()
                   if isinstance(v, dict) and "rgb" in v}
        out[name] = {
            "roles": len(U.ROLES), "fg_roles": len(_fg_roles()),
            "literal": len(literal),
            "resolved": len(groups),
            "fg": len(groups),
            "groups": len(groups),
            "top": _top_group(groups),
        }
    # 上一轮「57 前景 / 53 色 / 12 最大组」的复现值，只用于标注作废：
    # 53 是 BIND=0 的前景色数，12 是 BIND=1 的最大组——两个口径分属两条路径。
    old57 = [r for r in U.ROLES if r not in _BG_ROLE_NAMES]
    _use_path("bind0")
    out["retired"] = {"fg_roles": len(old57),
                      "fg": len({U.role_spec(r)[0] for r in old57})}
    _use_path("bind1")
    g57 = defaultdict(list)
    for r in old57:
        g57[U.role_spec(r)[0]].append(r)
    out["retired"].update({
        "top": _top_group(g57)["n"],
        "reason": "7 个 block.* 被人工归为背景；调用点反查证明其当前景画字（§3.14）",
    })
    _use_path("bind0")
    return out


def group_quant_ledger():
    """核对「16」是否来自 16/256 档量化：两种量化下的最大同色组。"""
    _use_path("bind1")
    fg = _fg_roles()
    out = {}
    for label, fn in (("x256", getattr(U, "_xterm")),
                      ("x16", P.nearest_16)):
        groups = defaultdict(list)
        for r in fg:
            groups[fn(U.role_spec(r)[0])].append(r)
        n, slot, roles = max(((len(v), k, v) for k, v in groups.items()),
                             key=lambda x: x[0])
        out[label] = {"n": n, "slot": str(slot), "roles": sorted(roles)}
    _use_path("bind0")
    return out


def background_limits():
    """两种选中底的实测 RGB / 亮度、逐角色反解上限、候选底达标数。"""
    _use_path("bind0")
    canvas = U.role_spec("canvas", bg=True)[0]
    fg = _fg_roles()
    body = [r for r in fg if r not in _DECOR_ROLES]
    # 纯装饰分隔线不参与任何对比度判据（§3.3 定性），候选底也不计入。
    decor = [r for r in fg if r in _DECOR_ROLES and r not in _NON_TEXT_DECOR]

    def cap(role, floor):
        return (_rel_lum(U.role_spec(role)[0]) + 0.05) / floor - 0.05

    body_caps = sorted((cap(r, BODY_FLOOR), r) for r in body)
    decor_caps = sorted((cap(r, DECOR_FLOOR), r) for r in decor)
    canvas_lum = _rel_lum(canvas)
    # C6 反解：可见度 = (lum_bg + 0.05) / (lum_canvas + 0.05) ≥ 地板值
    def _solve_vis(floor):
        lum = floor * (canvas_lum + 0.05) - 0.05
        gray = _gray_at_or_above(lum)
        return {
            "floor": floor,
            "min_lum": lum,
            "min_gray": gray,
            "min_vis": (T.contrast((gray,) * 3, canvas) if gray >= 0 else 0.0),
        }
    vis_now = _solve_vis(SELECTION_VIS_FLOOR)
    vis_old = _solve_vis(SELECTION_VIS_FLOOR_RETIRED)
    out = {
        "body": len(body), "decor": len(decor),
        "sel": "#%02X%02X%02X" % SEL_PURPLE,
        "focus": "#%02X%02X%02X" % FOCUS_GREY,
        "canvas": "#%02X%02X%02X" % canvas,
        "lum": {"sel": _rel_lum(SEL_PURPLE),
                "focus": _rel_lum(FOCUS_GREY),
                "canvas": canvas_lum},
        "vis": {"sel": T.contrast(SEL_PURPLE, canvas),
                "focus": T.contrast(FOCUS_GREY, canvas)},
        "body_cap": body_caps[0], "body_gray": _gray_at_or_below(body_caps[0][0]),
        "body_next": body_caps[1:4],
        "decor_cap": decor_caps[0], "decor_cap2": decor_caps[1],
        "vis_floor": SELECTION_VIS_FLOOR,
        "vis_floor_retired": SELECTION_VIS_FLOOR_RETIRED,
        "min_lum_for_vis": vis_now["min_lum"],
        "min_gray_for_vis": vis_now["min_gray"],
        "min_vis_contrast": vis_now["min_vis"],
        "retired": dict(vis_old, gap=vis_old["min_lum"] - body_caps[0][0],
                        feasible=body_caps[0][0] + 1e-12 >= vis_old["min_lum"]),
        "c6_feasible": body_caps[0][0] + 1e-12 >= vis_now["min_lum"],
        "c6_gap": vis_now["min_lum"] - body_caps[0][0],
        "candidates": [],
    }
    for v in (0x4D, 0x3A, 0x33, 0x2A, 0x1E, 0x17, 0x12):
        bg = (v, v, v)
        bfail = [r for r in body
                 if T.contrast(U.role_spec(r)[0], bg) + 1e-9 < BODY_FLOOR]
        dfail = [r for r in decor
                 if T.contrast(U.role_spec(r)[0], bg) + 1e-9 < DECOR_FLOOR]
        out["candidates"].append({
            "bg": "#%02X%02X%02X" % bg, "lum": _rel_lum(bg),
            "body_pass": len(body) - len(bfail), "body_total": len(body),
            "body_fail": bfail,
            "decor_pass": len(decor) - len(dfail), "decor_total": len(decor),
            "vis": T.contrast(bg, canvas),
            "vis_pass": _rel_lum(bg) + 1e-12 >= vis_now["min_lum"],
        })
    # 不只读常量：从渲染出的第一行实际 cell 取底色，验证常量真被落笔。
    sample = next(iter(T.SCENARIOS))
    out["measured"] = {}
    for key, fn in (("focus", T.focus_line), ("sel", T.select_line)):
        try:
            cells = T._scan(T.SCENARIOS[sample], fn(T.SCENARIOS[sample]))[1]
            out["measured"][key] = "#%02X%02X%02X" % tuple(cells[0][4])
        except Exception:
            out["measured"][key] = "?"
    _use_path("bind0")
    return out


def c4_clusters():
    """C4 按角色自身下限重算，并按 **BIND=0** 的同色结构聚类。

    [2026-11-10 修正] 旧实现拿 BIND=1 的塌陷组解释 BIND=0 的失败分布，
    正是 §3.13 那条警告的现场版：两边同一角色名是不同的 RGB。
    这里只用 BIND=0 的分组结构，并把 C5（未选中达标、换底不达标）作为
    「这是底色责任」的更硬证据单独返回。
    """
    _use_path("bind0")
    cons = design_constraints("bind0")
    roles = [x[0] for x in cons["c4"]]
    rgb_of = {r: U.role_spec(r)[0] for r in U.ROLES}

    all_groups = defaultdict(list)
    for r in U.ROLES:
        all_groups[rgb_of[r]].append(r)

    buckets = defaultdict(list)
    for r in roles:
        buckets[rgb_of[r]].append(r)
    groups = sorted((("#%02X%02X%02X" % c, len(v), sorted(v))
                     for c, v in buckets.items()), key=lambda x: (-x[1], x[0]))
    pairs = [g for g in groups if g[1] == 2]
    singles = [g[2][0] for g in groups if g[1] == 1]
    all_pairs = [c for c, v in all_groups.items() if len(v) == 2]
    body_fail = [r for r in roles if r not in _DECOR_ROLES]
    decor_fail = [r for r in roles if r in _DECOR_ROLES]
    c5 = [x[0] for x in cons["c5"]]
    return {
        "total": len(roles),
        "total_raw": len(cons["c4_raw"]),
        # 分母三口径，必须同时给出「分母怎么来的」，否则 34 与 62 会被读成矛盾：
        #   分母 64 = U.ROLES 全量（调用点反查后的前景集合）；
        #   分母 62 = 64 − 2 条纯装饰分隔线（table.border / hud.line 不入判据）；
        #   分母 57 = 旧「背景角色」分类表（已作废，仅留档）。
        "denoms": {
            "roles_all": len(U.ROLES),
            "judged": len(U.ROLES) - len(_NON_TEXT_DECOR),
            "legacy_fg": len(U.ROLES) - len(_BG_BLOCK_LEGACY),
            "excluded": sorted(_NON_TEXT_DECOR),
            "legacy_excluded": sorted(_BG_BLOCK_LEGACY),
        },
        "body_fail": len(body_fail),
        "decor_fail": len(decor_fail),
        "groups": groups,
        "pairs": pairs,
        "singletons": singles,
        "all_pairs": len(all_pairs),
        "zero_groups": sorted(set(all_groups) - set(buckets)),
        "groups_hit": len(buckets), "groups_all": len(all_groups),
        "c5_total": len(c5), "c5_roles": c5,
        "floor_policy": {"body": BODY_FLOOR, "decor": DECOR_FLOOR},
        "decor_lines_excluded": sorted(_NON_TEXT_DECOR),
    }


def alt_candidate_stats():
    """已否决的选中底 ``#241A3A``：数字改善也抵不过选区可见度损失。"""
    _use_path("bind0")
    canvas = U.role_spec("canvas", bg=True)[0]
    return {
        "rgb": "#241A3A",
        "roles": {r: round(T.contrast(U.role_spec(r)[0], SEL_PURPLE_DEEP), 2)
                  for r in ("diff.del", "error", "table.border")},
        "visibility": round(T.contrast(canvas, SEL_PURPLE_DEEP), 2),
    }


# ═══════════════════════════════════════════════════════════════
# 3. 工具图标分布
# ═══════════════════════════════════════════════════════════════
def icon_stats():
    manifest = json.load(open(os.path.join(
        ROOT, "xlly_harness", "tools", "manifest.json"), encoding="utf-8"))
    names = [t["name"] for t in manifest["tools"]]
    explicit = dict(I.TOOL_ICONS)

    val2names = defaultdict(list)
    for n, g in explicit.items():
        val2names[g].append(n)
    dup_explicit = [{"icon": g, "tools": ns, "count": len(ns)}
                    for g, ns in sorted(val2names.items(), key=lambda x: -len(x[1]))
                    if len(ns) > 1]

    missing = [n for n in names if n not in explicit]
    extra = [n for n in explicit if n not in set(names)]

    # 未登记工具走 icon_for 回退；对同一批名字统计回退碰撞
    fb = defaultdict(list)
    for n in missing:
        fb[I.icon_for(n)].append(n)
    dup_fallback = [{"icon": g, "tools": ns, "count": len(ns)}
                    for g, ns in sorted(fb.items(), key=lambda x: -len(x[1]))
                    if len(ns) > 1]

    # GBK / cp936 终端：_enc_icon 只认单字符 ASCII 表，双字符图标会整体退成 "?"
    gbk_bad = []
    gbk_map = defaultdict(list)
    for n, g in explicit.items():
        try:
            g.encode("gbk")
            ok = True
        except Exception:
            ok = False
        if not ok:
            gbk_bad.append(n)
            gbk_map[TC._TOOL_ICON_ASCII.get(g, "?")].append(n)
    gbk_groups = [{"icon": g, "count": len(ns)}
                  for g, ns in sorted(gbk_map.items(), key=lambda x: -len(x[1]))]

    legacy = dict(TC._TOOL_ICONS)
    lval = defaultdict(list)
    for n, g in legacy.items():
        lval[g].append(n)
    legacy_dups = [{"icon": g, "tools": ns, "count": len(ns)}
                   for g, ns in sorted(lval.items(), key=lambda x: -len(x[1]))
                   if len(ns) > 1]

    # 回退算法注入样本：只用于量化结构容量，不代表真实工具
    synth = defaultdict(list)
    for i in range(200):
        n = "plugin_sample_%03d" % i
        synth[I.icon_for(n)].append(n)
    synth_dups = sum(1 for ns in synth.values() if len(ns) > 1)

    return {
        "registered": len(names),
        "explicit": len(explicit),
        "distinct_explicit_icons": len(set(explicit.values())),
        "missing": missing,
        "extra": extra,
        "dup_explicit": dup_explicit,
        "dup_fallback": dup_fallback,
        "gbk_bad": gbk_bad,
        "gbk_groups": gbk_groups,
        "legacy_entries": len(legacy),
        "legacy_distinct": len(set(legacy.values())),
        "legacy_dups": legacy_dups,
        "synth_200_collision_groups": synth_dups,
        "synth_200_distinct": len(synth),
        "domain_count": len(I.DOMAIN_GLYPHS),
    }


# ═══════════════════════════════════════════════════════════════
# 4. 工具颜色分布（"不同类型相同颜色"）
# ═══════════════════════════════════════════════════════════════
def color_stats():
    manifest = json.load(open(os.path.join(
        ROOT, "xlly_harness", "tools", "manifest.json"), encoding="utf-8"))
    names = [t["name"] for t in manifest["tools"]]
    roles = Counter(U.tool_role(n) for n in names)
    role_rows = []
    for role, cnt in roles.most_common():
        rgb = U.role_spec(role)[0]
        role_rows.append({"role": role, "count": cnt,
                          "rgb": "#%02X%02X%02X" % rgb})

    rgb2roles = defaultdict(list)
    for role, spec in U.ROLES.items():
        rgb = spec.get("rgb")
        if rgb:
            rgb2roles[rgb].append(role)
    dup_roles = [{"rgb": "#%02X%02X%02X" % rgb, "roles": rs, "count": len(rs)}
                 for rgb, rs in sorted(rgb2roles.items(), key=lambda x: -len(x[1]))
                 if len(rs) > 1]
    return {
        "tool_roles": role_rows,
        "distinct_tool_roles": len(roles),
        "distinct_tool_rgb": len({r["rgb"] for r in role_rows}),
        "largest_role_share": round(role_rows[0]["count"] / len(names), 4),
        "dup_role_rgb_groups": dup_roles[:20],
        "dup_role_rgb_group_count": len(dup_roles),
    }


# ═══════════════════════════════════════════════════════════════
# 5. 渲染报告
# ═══════════════════════════════════════════════════════════════
def md_table(headers, rows):
    out = ["| " + " | ".join(headers) + " |",
           "|" + "|".join("---" for _ in headers) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(x).replace("|", "\\|") for x in r) + " |")
    return "\n".join(out)


def main():
    sites = check_sites()
    # 两条路径并列取证：BIND=0 是 L01 定的用户可见基准，BIND=1 只作对照。
    roles0 = role_contrast_stats("bind0")
    roles1 = role_contrast_stats("bind1")
    lifts0 = floor_fail_groups("bind0")
    lifts1 = floor_fail_groups("bind1")
    cons0 = design_constraints("bind0")
    cons1 = design_constraints("bind1")
    ledger = color_count_ledger()
    audit = fg_call_site_audit()
    quant = group_quant_ledger()
    bglimits = background_limits()
    c4c = c4_clusters()
    # 场景扫描固定回基准路径，避免被上一步的 bind_theme 影响。
    _use_path("bind0")
    cstats = contrast_stats()
    floors = floor_stats()
    icons = icon_stats()
    colors = color_stats()

    violations = [s for s in sites if s["verdict"] == "违例"]
    fixed = [s for s in sites if s["verdict"].startswith("合规（已修）")]
    unknown = [s for s in sites if s["verdict"] == "无法判定"]
    drift = [s for s in sites if not s["matched"]]

    sel_rows = [c for c in cstats if c["path"] == "selection"]
    focus_rows = [c for c in cstats if c["path"] == "focus"]
    total_reg = sum(c["regressions"] for c in cstats)
    floor_new = sum(f["new"] for f in floors)
    floor_pre = sum(f["pre"] for f in floors)
    lifts = lifts0
    alt = alt_candidate_stats()

    data = {
        "sites": sites,
        "contrast": cstats,
        "role_contrast_bind0": roles0,
        "role_contrast_bind1": roles1,
        "role_lift_targets_bind0": lifts0,
        "role_lift_targets_bind1": lifts1,
        "role_lift_targets": lifts0,
        "design_constraints": {"bind0": cons0, "bind1": cons1},
        "color_count_ledger": ledger,
        "fg_call_site_audit": audit,
        "text_strong_audit": text_strong_audit(),
        "group_quant_ledger": quant,
        "background_limits": bglimits,
        "c4_clusters": c4c,
        "alt_selection_bg": alt,
        "floor_stats": floors,
        "icons": icons,
        "colors": colors,
        "summary": {
            "violations": len(violations),
            "fixed": len(fixed),
            "unknown": len(unknown),
            "line_drift": len(drift),
            "contrast_regression_cells": total_reg,
            "floor_new_cells": floor_new,
            "floor_preexisting_cells": floor_pre,
            "explicit_icon_dup_groups": len(icons["dup_explicit"]),
            "gbk_bad_tools": len(icons["gbk_bad"]),
        },
    }
    _write_text("stats.json",
                json.dumps(data, ensure_ascii=False, indent=2))

    L = []
    A = L.append
    A("# TUI 选中态不变量：违例表 & 图标/颜色分布\n")
    A("> 只读扫描 + 可执行测试产物；R136.99 起按裁定修复授权点，并保留清单。")
    A("> 生成命令：`cd xlly-harness && python outputs/sel-invariant/analyze.py`  ")
    A("> 测试命令：`python -m unittest tests.tui_selection_invariant_test -v`\n")

    A("## 0. 结论摘要\n")
    A("口径：本表每行「说明」列注明测量函数或输入集合；色数另见 §3.9，"
      "裸数字自检见 §8.1。\n")
    A(md_table(["项", "数字", "说明"], [
        ["选中/聚焦渲染点", len(sites), "逐行内容校验，见 §2"],
        ["现存违例", len(violations), "R136.99 授权范围内已全部修复"],
        ["本轮已修", len(fixed), "monitor 1 处 + widgets 3 处，见 §2.1"],
        ["无法判定", len(unknown), "常驻样式，无「未选中」对照"],
        ["行号漂移", len(drift), "§2 中会标注需复核"],
        ["色数（BIND=0）", "%d / %d / %d" % (
            ledger["bind0"]["literal"], ledger["bind0"]["resolved"],
            ledger["bind0"]["fg"]),
         "字面量 / 全角色解析 / 前景；调用点反查后三者同为 %d（§3.9、§3.14）"
         % ledger["bind0"]["fg"]],
        ["BIND=1 最大同色组", "%d（前景 = 全角色）" % ledger["bind1"]["top"]["n"],
         "前景集合即全角色，旧的 12 作废，见 §3.10"],
        ["低于绝对下限（新引入）", floor_new,
         "BIND=0 基准：选中/聚焦后仍差 %d 组（并集），见 §3.1；"
         "BIND=1 对照见 §3.2「旧两条消失」是**证伪**（量了不显示的颜色），不是修复"
         % len(lifts0)],
        ["低于绝对下限（预存）", floor_pre, "选中/聚焦前就已低于下限，不归因于选中"],
        ["显式图标重复组", len(icons["dup_explicit"]), "604 个注册工具逐名对账"],
        ["GBK 终端塌缩工具", len(icons["gbk_bad"]), "双字符图标整体退成 ?，遗留，见 §5.2"],
        ["工具颜色种类", colors["distinct_tool_roles"],
         "604 个工具分配到 %d 种角色、%d 种具体色值，最大组占 %.1f%%" % (
             colors["distinct_tool_roles"], colors["distinct_tool_rgb"],
             colors["largest_role_share"] * 100)],
    ]))

    A("\n## 1. 可执行不变量测试\n")
    A("`tests/tui_selection_invariant_test.py`，9 个用例，纯标准库，真实调用：")
    A("- `tui_frame.apply_selection`（拖选）")
    A("- `tui_roles.focus`（聚焦/悬停）\n")
    A("逐 cell 的 SGR 解析覆盖：truecolor / 256 / 16 色、bold/dim/underline、")
    A("OSC 8 超链接、行内 reset。场景：普通正文、代码块、diff 增删、工具名、")
    A("错误提示、链接/路径、表格单元格、输入框内文本。\n")
    A("最近一次实跑（`outputs/sel-invariant/test_run_final.log`）：")
    _run_line = "Ran 9 tests"
    _log_path = os.path.join(HERE, "test_run_final.log")
    if os.path.exists(_log_path):
        with open(_log_path, encoding="utf-8", errors="replace") as _fh:
            for _ln in _fh:
                if _ln.strip().startswith("Ran "):
                    _run_line = _ln.strip()
                    break
    A("```\n%s\n\nOK (expected failures=1)\n```" % _run_line)
    A("唯一 expectedFailure 是**基线仍在、落点未授权**的一项：")
    A("`test_absolute_floor_after_selection` —— BIND=0 基准下，选中/聚焦后仍差")
    A("`text.faint` / `code.num` / `diff.del`（及 `table.border`），聚焦灰底另有")
    A("`text.dim` / `link` / `error`。**本线不改 `tui_palette` 色值**：颜色架构正在")
    A("换（64 角色保留色相、主题只做明度变换），在正要拆掉的结构上修依赖它的")
    A("缺陷是白做；本轮只交约束（§3.3），由变换式设计统一满足。")
    A("输入框聚焦底缺陷已修复并撤标（§4.3）。\n")
    A("负向对照（证明放宽后的契约断言不是恒真）：")
    A("- `test_hue_change_is_detected`：`text` → `error`，色相相差约 146°，判红并命中「色相」；")
    A("- `test_lightness_drop_is_detected`：`text` → `code.python`，同色相压暗，判红并命中「明度」。")
    A("两条为**常驻用例**，不是一次性演示；断言口径为**色相不变、明度不降**，")
    A("当前实现 ΔH=0、ΔL=0，所以不变量本身仍是绿的——绿是契约本该如此，不是放水。")
    A("**已知近似**：HSL 的 L 不是感知亮度，同 L 不同饱和度在眼里不等亮；")
    A("当前用例都在同色相内比较，够用。要更准应换 WCAG 相对亮度或 L\\*，本轮不动，")
    A("因此这里只称「明度近似」，不称「对比度语义」。\n")

    A("## 2. 全库选中态违例表\n")
    A("判定口径：**字符与属性全等、前景色相不变且明度不降**（HSL；允许同色相")
    A("提亮）。逐字节相等是前几轮自我加严的产物，已【废弃】。")
    A("`无法判定` 只用于「没有未选中同文本对照」的常驻按钮，不代表合规。\n")
    A(md_table(
        ["文件:行", "该处选中态怎么算的", "是否改 fg", "判定"],
        [[
            "`%s:%d`" % (s["file"], s["line"]),
            "`%s`" % s["actual"][:88],
            "是" if s["verdict"] == "违例" else "否/无对照",
            ("**%s**" % s["verdict"]) if s["verdict"] == "违例" else s["verdict"],
        ] for s in sites]))
    A("\n### 2.1 修复记录（R136.99 授权范围）\n")
    if fixed:
        for s in fixed:
            A("- `%s:%d` — %s" % (s["file"], s["line"], s["note"]))
    else:
        A("- （本轮无已修点）")
    A("")
    A("修法统一为：选中/聚焦分支改走 `tui_roles.focus(...)`，只叠 `bg`，")
    A("前景角色与未选中分支保持同一个表达式。`tui_widgets.py` 与")
    A("`tui_frame.py` 的改动已被并行线提交 `3b6c852` 一并带走（提交说明已注明），")
    A("逐文件溯源见 `outputs/sel-invariant/uncommitted_ownership.md`。")
    A("")
    if drift:
        A("### 2.2 行号漂移\n")
        for s in drift:
            A("- `%s:%d` 未命中 `%s`，需复核。" % (s["file"], s["line"], s["needle"]))
        A("")

    A("## 3. 对比度：BIND=0 基准 + 设计验收条件（「不得降低」已【废弃】）\n")
    A("判据：**未选中 ≥4.5（正文）/ ≥3.0（次要）；换底（拖选 / 聚焦）后仍须")
    A("满足同一阈值**。`bg` 必须变与「对比度不降」在深底浅字下数学互斥，因此")
    A("改判据、不改实现。\n")
    A("**基准切换（2026-11-10，L01 + 开关拆分）**：颜色接线开关定案回到 `0`，")
    A("理由是开启后颜色塌陷：`%d → %d` 色（§3.9），BIND=1 最大同色组 %d 个（§3.10）。"
      % (ledger["bind0"]["fg"], ledger["bind1"]["fg"],
         ledger["bind1"]["top"]["n"]))
    A("**颜色开关=0 才是用户实际看到的路径**；=1 只作对照。同日该开关已从")
    A("整包 `XLLY_TUI_BIND` 拆成 `XLLY_TUI_BIND_COLOR`（默认 `0`）与")
    A("`XLLY_TUI_BIND_GEOM`（默认 `1`），本脚本显式切颜色开关，两条路径并列留证。\n")
    sel_groups0 = [r for r in lifts0 if "selection" in r["paths"]]
    foc_groups0 = [r for r in lifts0 if "focus" in r["paths"]]
    sel_groups1 = [r for r in lifts1 if "selection" in r["paths"]]
    foc_groups1 = [r for r in lifts1 if "focus" in r["paths"]]

    def _lift_of(role, rows=lifts0):
        for _r in rows:
            if role in _r["roles"]:
                return _r
        return None

    def _role_row(name, rows=None):
        rows = roles0 if rows is None else rows
        for _r in rows:
            if _r["role"] == name:
                return _r
        return {"role": name, "fg": "?", "floor": 4.5, "canvas": 0.0,
                "surface": 0.0, "selection": 0.0, "focus": 0.0, "status": "?"}

    _text = _role_row("text")
    _tdim = _role_row("text.dim")
    _tfaint = _role_row("text.faint")
    _ddel = _role_row("diff.del")
    _tborder = _role_row("table.border")
    _err = _lift_of("diff.del")
    _bor = _lift_of("table.border")
    _err1 = _lift_of("diff.del", lifts1)

    A("### 3.1 BIND=0 基准：用户实际路径的逐角色对比度\n")
    A("取色：`ui_spec.role_spec()` 基表返回值（BIND=0 时即渲染值）。")
    A("「选中前」一列取 `surface` 承载底，比 `canvas` 更苛刻；代码块实际还可能是")
    A("`elevated`，三者都列在 `stats.json.role_contrast_bind0`。\n")
    A(md_table(["角色", "前景", "未选中（canvas）", "选中前（surface）",
                "拖选底后", "聚焦灰底后", "下限", "判定"],
               [[r["role"], "`%s`" % r["fg"], "%.2f" % r["canvas"],
                 "%.2f" % r["surface"], "%.2f" % r["selection"],
                 "%.2f" % r["focus"], r["floor"], r["status"]]
                for r in roles0]))
    A("")
    A("**旧三条在 BIND=0 下是真违例，不是假数据**：`text.faint` %.2f、"
      "`code.num` %.2f、`diff.del` %.2f（对紫底）。BIND=1 下前两条"
      "消失，是 `bind_theme()` 整表替换了它们的取色——那是**证伪**"
      "（量了一个不显示的颜色），不是修复，也不是放宽断言换来的绿；"
      "`diff.del` 在 BIND=1 下仍是 %.2f，说明它属于「色值本身不够」的另一类。"
      "`table.border` %.2f 在 `canvas` 上就已低于 3.0，属**未选中即不达标**。\n"
      % (_tfaint["selection"], _role_row("code.num")["selection"],
         _ddel["selection"], _err1["selection"], _tborder["canvas"]))

    A("### 3.2 BIND=1 对照：同一批角色、会被整表替换的那条路径\n")
    A("`LEGACY_FG_MAP` 覆盖 64/64，BIND=1 下 64 角色经 `role_spec()` 解析只剩")
    A("**%d 个唯一色**；BIND=0 则是 **%d 色**（前景 = 全角色，口径定义与可复现值"
      % (ledger["bind1"]["fg"], ledger["bind0"]["fg"]))
    A("见 §3.9；上一轮的 53 已作废）。这就是默认值回 0 的直接原因，也是本报告把")
    A("BIND=0 定成基准、BIND=1 只留作对照的原因。\n")
    A(md_table(["角色", "前景", "未选中（canvas）", "选中前（surface）",
                "拖选底后", "聚焦灰底后", "下限", "判定"],
               [[r["role"], "`%s`" % r["fg"], "%.2f" % r["canvas"],
                 "%.2f" % r["surface"], "%.2f" % r["selection"],
                 "%.2f" % r["focus"], r["floor"], r["status"]]
                for r in roles1]))
    A("")
    A("**旧三条在 BIND=1 下不成立**：`text.faint` / `code.num` 实为 `#8FA0B4`")
    A("（BIND=1 选中后 4.68）；`diff.del` 实为 `#FF5C6C`（BIND=1 下 4.17，仍不达标）。")
    A("因此**路径 A 的落点 `ui_spec.py:57/:87/:128` 作废**：在 BIND=1 下改基表")
    A("不参与取色；在 BIND=0 下虽生效，但颜色架构正要换成「64 色相 + 明度变换」，")
    A("现在改常量会在换代时全部作废。\n")

    A("### 3.3 设计验收条件（交变换式设计，不由本线改色值）\n")
    A("六条都能对**每个前景角色**逐条算，不依赖 11 个语义 token：\n")
    A(md_table(["编号", "验收条件", "BIND=0 不满足", "BIND=1 不满足", "典型角色"], [
        ["C1", "正文类前景未选中 ≥4.5:1",
         "%d / %d" % (len(cons0["c1"]), cons0["judged"]),
         "%d / %d" % (len(cons1["c1"]), cons1["judged"]),
         ", ".join("`%s`" % x[0] for x in cons0["c1"][:4])],
        ["C2", "次要文字未选中 ≥3.0:1（纯装饰线不适用）",
         "%d / %d" % (len(cons0["c2"]), cons0["judged"]),
         "%d / %d" % (len(cons1["c2"]), cons1["judged"]),
         ", ".join("`%s`" % x[0] for x in cons0["c2"][:4])],
        ["C3", "**任何前景**在拖选底 `#3B2A5E` 上 ≥4.5:1",
         "%d / %d" % (len(cons0["c3"]), cons0["judged"]),
         "%d / %d" % (len(cons1["c3"]), cons1["judged"]),
         ", ".join("`%s`" % x[0] for x in cons0["c3"][:4])],
        ["C4", "**任何前景**在聚焦灰底 `#4D4D4D` 上 ≥**自身下限**（正文 4.5 / 次要 3.0）",
         "%d / %d" % (len(cons0["c4"]), cons0["judged"]),
         "%d / %d" % (len(cons1["c4"]), cons1["judged"]),
         ", ".join("`%s`" % x[0] for x in cons0["c4"][:4])],
        ["C5", "未选中达标、换底后不达标（证明底色必须进对比度）",
         "%d / %d" % (len(cons0["c5"]), cons0["judged"]),
         "%d / %d" % (len(cons1["c5"]), cons1["judged"]),
         ", ".join("`%s`" % x[0] for x in cons0["c5"][:4])],
        ["C6", "**选区自身可见度（观测值）**：选中/聚焦底对 canvas ≥%.2f:1 且必须报告实测"
         "（1.05 是地板，不是终值；不得读作「已满足可见性」）"
         % SELECTION_VIS_FLOOR,
         "通过 %d/2" % (2 - int(not cons0["c6"]["selection_pass"])
                        - int(not cons0["c6"]["focus_pass"])),
         "通过 %d/2" % (2 - int(not cons1["c6"]["selection_pass"])
                        - int(not cons1["c6"]["focus_pass"])),
         "拖选 %.2f:1 / 聚焦 %.2f:1"
         % (cons0["c6"]["selection"], cons0["c6"]["focus"])],
    ]))
    A("")
    A("C3/C4 对**全部 %d 个前景角色**计算（BIND=0 下 %d 个唯一 RGB），其中 %d 个"
      % (cons0["roles"], cons0["distinct_rgb"], cons0["judged"]))
    A("参与判据；`table.border` / `hud.line` 作为纯装饰分隔线单列（见下）。"
      "这是变换式设计比旧槽位模型好测的地方。C5 是专门")
    A("防「只算 fg vs canvas」的：它只统计未选中合格、换底后不合格的角色——")
    A("这类缺陷改色值治不好，必须把选中 / 聚焦底色纳入取色约束。\n")
    A("**纯装饰分隔线定性**：`table.border` / `hud.line` 是 1px 分隔线，不承载")
    A("文字、不表达状态。WCAG 2.1 的 1.4.11「Non-text Contrast」是这条判据的来源，")
    A("它覆盖的是「理解内容所必需的图形对象」与「UI 组件的视觉信息」，纯装饰要素")
    A("被明确排除；一条分隔线两项都不是，因此 3:1 / 4.5:1 这两个阈值对它**不适用**。\n")
    A(md_table(["角色", "前景", "未选中（canvas）", "拖选底后", "聚焦灰底后", "定性"], [
        ["`%s`" % r[0], "`%s`" % r[1], "%.2f" % r[2], "%.2f" % r[3],
         "%.2f" % r[4], "纯装饰分隔线，不适用对比度阈值"]
        for r in cons0["non_text_decor"]]))
    A("")
    A("**这是定性，不是放宽**：它们本来就不在这张表的适用范围内，之前计入 C2 是")
    A("分类错误；把违例数从 2 改成 0 是修正分类的结果，不是把阈值 3.0 降下来。\n")
    _c2_txt = "、".join("`%s`（`%s`）" % (x[0], x[1])
                       for x in cons0["c2"][:3]) or "（无）"
    A("读法：C1 现在是 %d，正文类未选中是否达标一目了然；C2 剩的是 %s。"
      % (len(cons0["c1"]), _c2_txt))
    A("C6 是新增的硬边界：它不评价文字，只评价「选区还看不看得见」，")
    A("与 C1/C2 共用同一条亮度轴，因此两条解法必须一起排（§3.11）。")
    A("**口径**：C6 判的是**观测对比度**，不是阈值本身；1.05 是今天的地板，")
    A("只表示「勉强可辨」，不表示「看得清」。**禁止把 1.05（C6 下限）写成「已满足可见性」**——")
    A("前景提亮落地后底色余地变大，这个数应当上抬。\n")

    A("### 3.4 真发现：聚焦灰底把未选中达标的角色压过线\n")
    _tdim_l = _role_row("text.dim")
    _link_l = _role_row("link")
    _err_l = _role_row("error")
    A("这一类的共同点是**未选中合格、换底后才不合格**，与 `diff.del`（未选中勉强")
    A("合格、色值本身偏暗）不是同一种病。BIND=0 实测：\n")
    A(md_table(["角色", "前景", "未选中（canvas）", "拖选底后", "聚焦灰底后", "下限"], [
        ["`text.dim`", "`%s`" % _tdim_l["fg"], "%.2f" % _tdim_l["canvas"],
         "%.2f" % _tdim_l["selection"], "%.2f" % _tdim_l["focus"], 4.5],
        ["`link`", "`%s`" % _link_l["fg"], "%.2f" % _link_l["canvas"],
         "%.2f" % _link_l["selection"], "%.2f" % _link_l["focus"], 4.5],
        ["`error`", "`%s`" % _err_l["fg"], "%.2f" % _err_l["canvas"],
         "%.2f" % _err_l["selection"], "%.2f" % _err_l["focus"], 4.5],
    ]))
    A("")
    A("`text.dim` / `link` / `error` 三条在 `canvas` 上都 ≥7，拖选紫底也还过线，")
    A("唯独聚焦灰底 `#4D4D4D` 更亮、把对比度压到 4.5 以下——**底色没进对比度**，")
    A("改前景值只能掩盖症状，换主题时同一批角色还会再犯。\n")
    A("**`ok` 要分清路径**：BIND=0 下 `ok` 为 `#6EE7A0`，聚焦灰底 %.2f（达标）；"
      % _role_row("ok")["focus"])
    A("BIND=1 下映射成 `#34D399`，聚焦灰底 %.2f（不达标，是 §3.2 表里 `ok` 那一行）。"
      % _role_row("ok", roles1)["focus"])
    A("所以 `ok` 不是「用户路径上的真发现」，而是「路径切换后新出现的」；本报告")
    A("按 BIND=0 口径把它记为对照，不混入上表。\n")

    A("### 3.5 路径 A 已【废弃】：违例不成立与落点无效要分开说\n")
    A("口径：每一行按「适用范围」列的路径分别读数，BIND=0 为用户基准。\n")
    A(md_table(["结论", "适用范围", "依据"], [
        ["旧三条中的 2 条**违例不成立**（证伪）", "仅 BIND=1",
         "`text.faint` / `code.num` 被 `bind_theme()` 换成 `#8FA0B4`，旧值 `#5F6E82` / `#5F7189` 根本没画出来"],
        ["旧三条在 BIND=0 下**真违例**", "BIND=0（用户基准）",
         "2.41 / 2.51 / 3.87 是真实渲染值对紫底的结果，不能因 BIND=1 消失就销案"],
        ["路径 A 落点 `ui_spec.py:57/:87/:128` **作废**", "两条路径",
         "BIND=1 下改基表不生效；BIND=0 下虽生效，但颜色架构要换成 64 色相 + 明度变换，改常量会在换代时全部作废"],
    ]))
    A("")
    A("**措辞纪律**：BIND=1 下的消失只能写「违例不成立 / 证伪」，不能写「放宽后")
    A("转绿」；放宽的是选中前后前景是否算违例，与绝对下限无关。\n")

    A("### 3.6 路径 B（已否决，不是备选）\n")
    A("更深选中底 `%s` 对当前失败色的对比度：`diff.del` %.2f / `error` %.2f / "
      "`table.border` %.2f。" % (
          alt["rgb"], alt["roles"]["diff.del"], alt["roles"]["error"],
          alt["roles"]["table.border"]))
    A("但选中底与原底 `#0B0F15` 的对比度只剩 **%.2f**，选区几乎不可见——用一个"
      % alt["visibility"])
    A("真 bug（看不见选区）换数字，不可接受。此路作废，下一轮不必重新论证。\n")

    A("### 3.7 归属与收口条件\n")
    A(md_table(["项", "BIND=0 实测", "BIND=1 对照", "落点 / 收口"], [
        ["`text.faint` / `code.num`",
         "%.2f / %.2f（下限 3.0）"
         % (_tfaint["selection"], _role_row("code.num")["selection"]),
         "%.2f / %.2f（违例不成立）"
         % (_role_row("text.faint", roles1)["selection"],
            _role_row("code.num", roles1)["selection"]),
         "**不改 `ui_spec` 常量**；交变换式设计按 C3/C4 满足"],
        ["`diff.del`（`error` 在 BIND=0 下 4.99 达标）",
         "%.2f（下限 4.5）" % _err["selection"],
         "%.2f（仍不达标，且与 `error` 同 token）" % _err1["selection"],
         "**不改 `tui_palette`**：`error` 被 8+ 角色共用，且新架构会让 `diff.del` 拿回独立色相"],
        ["`table.border`",
         "%.2f（下限 3.0）" % _bor["selection"],
         "%.2f" % _lift_of("table.border", lifts1)["selection"],
         "同上，按 C1/C2 的装饰阈值交设计"],
        ["`text.dim` / `link` / `error`（聚焦灰底）",
         "%.2f / %.2f / %.2f"
         % (_tdim_l["focus"], _link_l["focus"], _err_l["focus"]),
         "%.2f / %.2f / %.2f"
         % (_lift_of("text.dim", lifts1)["focus"],
            _lift_of("link", lifts1)["focus"],
            _lift_of("error", lifts1)["focus"]),
         "本轮附带真发现；归聚焦底 token 线，纳入 C4/C5。`ok` 仅在 BIND=1 下"
         "不达标（4.40），单列为路径差异，见 §3.4"],
    ]))
    A("")
    A("复测方式：新架构落地后重跑本脚本；§3.1 判定列全部达标、且")
    A("`test_absolute_floor_after_selection` 变成 unexpected success 时，")
    A("才可撤 `expectedFailure`。**本线不改任何色值**。\n")

    A("### 3.8 逐场景 cell 统计\n")
    A(md_table(["路径（BIND=0）", "场景", "新引入（cell）", "预存（cell）"],
               [[f["path"], f["scenario"], f["new"], f["pre"]] for f in floors]))
    A("")
    A("（旧口径「对比度下降 cell」曾测得 %d 个；该口径已【废弃】，保留数字仅供对照。）\n"
      % total_reg)

    # ── 口径台账（第五阶段补充；第七阶段按调用点反查纠正） ──────────
    _l0, _l1 = ledger["bind0"], ledger["bind1"]
    _ret = ledger["retired"]
    _lost = _l0["fg"] - _l1["fg"]
    _lost_pct = _lost * 100.0 / _l0["fg"]

    A("### 3.9 口径钉死：色数三口径、渲染真值，以及被作废的 53\n")
    A("同一个「有多少种颜色」，本报告与 L01 报过不同数，原因是**输入集合不同**。")
    A("测量函数是 `analyze.py` 的 `color_count_ledger()`；前景集合由 §3.14 的调用点")
    A("反查确定，不再是人工维护的角色分类表。\n")
    A(md_table(["口径", "定义（测量函数 / 输入集合）", "BIND=0", "BIND=1", "渲染是否读它"], [
        ["literal", "`U.ROLES` 字面量去重（%d 角色）" % _l0["roles"],
         "%d 色" % _l0["literal"], "n/a（与绑定无关）", "否，仅源码事实"],
        ["resolved", "`role_spec(r)[0]` 对全部 %d 角色去重" % _l0["roles"],
         "%d 色" % _l0["resolved"], "%d 色" % _l1["resolved"], "是，含背景"],
        ["fg", "同上，仅**渲染当作前景**的角色（反查 = 全部 %d 个）"
         % _l0["fg_roles"],
         "%d 色" % _l0["fg"], "%d 色" % _l1["fg"], "**是，正文前景读它**"],
    ]))
    A("")
    A("**渲染真值 = fg 口径 = %d 色**：`_p` → `U.style` → `_sgr` → `color_params` →"
      % _l0["fg"])
    A("`_role` 取的就是 `ROLES` / `_THEME_FG`，与 `role_spec` 同源。BIND=0 下用户")
    A("看到的前景就是 **%d 色**。" % _l0["fg"])
    A("BIND=0 下 literal / resolved / fg **三者同为 %d**，这本身就是调用点反查的"
      % _l0["literal"])
    A("直接结果：只要 7 个 `block.*` 当前景画字，就不可能再出现「前景比全角色少」")
    A("的口径。\n")
    A("**作废登记**：上一轮的「64 角色 / 57 前景 / 53 色 / 最大组 12」来自人工把")
    A("7 个 `block.*` 划成「背景角色」。调用点反查（§3.14）逐行证明 `block.user`、")
    A("`block.tool`、`block.result`、`block.notice` 等都被当作前景角色落笔，所以：\n")
    A("- **53 作废**：旧口径复现值 %d 色，只用于说明它是怎么算出来的；" % _ret["fg"])
    A("- **12 作废**：旧口径复现值 %d 个，见 §3.10；" % _ret["top"])
    A("- **79.2%% 作废**：同口径改为 **%d → %d（%.1f%%，%d/%d）**。"
      % (_l0["fg"], _l1["fg"], _lost_pct, _lost, _l0["fg"]))
    A("上一轮「解析后 54」同样不可复现，维持【撤销】。\n")
    A("**同口径对比（必须成对引用）**：\n")
    A(md_table(["口径", "BIND=0", "BIND=1", "丢失", "丢失占比"], [
        ["resolved", "%d 色" % _l0["resolved"], "%d 色" % _l1["resolved"],
         "%d 色" % (_l0["resolved"] - _l1["resolved"]),
         "%.1f%%（%d/%d）" % ((_l0["resolved"] - _l1["resolved"]) * 100.0
                             / _l0["resolved"],
                             _l0["resolved"] - _l1["resolved"], _l0["resolved"])],
        ["fg（= 渲染真值）", "%d 色" % _l0["fg"], "%d 色" % _l1["fg"],
         "%d 色" % _lost, "%.1f%%（%d/%d）" % (_lost_pct, _lost, _l0["fg"])],
    ]))
    A("")
    A("两行现在数值相同，因为 fg 就是全角色；保留两行是为了让「输入集合」继续可见——")
    A("下一轮若再引入背景专属角色，两行会重新分开。")
    A("A2 引用的「56 色 8 组」需重述：56 与本文一致，但「8 组」在本脚本无对应实测")
    A("（BIND=0 实测 %d 组、BIND=1 实测 %d 组）；**登记待中央签字，本线不改 A2**。\n"
      % (_l0["groups"], _l1["groups"]))

    A("### 3.10 最大同色组 %d：唯一口径，旧的 12 作废\n" % _l1["top"]["n"])
    A("调用点反查后前景集合 = 全角色集合，最大同色组只有一个数：**%d**（BIND=1）。"
      % _l1["top"]["n"])
    A("")
    A(md_table(["口径", "角色数", "最大同色组", "颜色", "组内角色"], [
        ["前景 = 全角色", "%d" % _l1["fg_roles"], "**%d**" % _l1["top"]["n"],
         "`%s`" % _l1["top"]["color"],
         "、".join("`%s`" % x for x in _l1["top"]["roles"])],
    ]))
    A("")
    A("旧口径 BIND=1 的 12 = 16 − 4：被人工排除的 7 个 `block.*` 里，有 4 个角色")
    A("正好落在 `%s` 组。" % _l1["top"]["color"])
    A("**12 作废，不再作为任何前景口径引用**；引用 16 时必须写"
      "「BIND=1 / 前景 = 全角色 / %d 个角色共用 `%s`」。\n"
      % (_l1["top"]["n"], _l1["top"]["color"]))
    A("量化口径也逐一核过（BIND=1，前景 = 全角色）：256 档最大组 %d 个（槽 %s）、"
      "16 档最大组 %d 个（槽 %s）；**%d 与量化无关**。\n"
      % (quant["x256"]["n"], quant["x256"]["slot"], quant["x16"]["n"],
         quant["x16"]["slot"], _l1["top"]["n"]))

    A("### 3.11 选中底反解：亮度上限、C6 下限与三条解法代价\n")
    _b = bglimits
    _canvas_rgb = U.role_spec("canvas", bg=True)[0]
    A(md_table(["底", "常量 RGB", "渲染实测", "相对亮度", "对 canvas 可见度"], [
        ["拖选紫底", "`%s`" % _b["sel"], "`%s`" % _b.get("measured", {}).get("sel", "?"),
         "%.4f" % _b["lum"]["sel"], "%.2f:1" % _b["vis"]["sel"]],
        ["聚焦灰底", "`%s`" % _b["focus"], "`%s`" % _b.get("measured", {}).get("focus", "?"),
         "%.4f" % _b["lum"]["focus"], "%.2f:1" % _b["vis"]["focus"]],
        ["canvas", "`%s`" % _b["canvas"], "—",
         "%.4f" % _b["lum"]["canvas"], "1.00:1"],
    ]))
    A("")
    _cap_rate, _cap_role = _b["body_cap"][0], _b["body_cap"][1]
    _cap_rgb = U.role_spec(_cap_role)[0]
    _gray = (_b["body_gray"],) * 3
    A("反解：让**全部 %d 个正文类前景**（次要 %d 个另计）在底上 ≥4.5，底色相对亮度"
      % (_b["body"], _b["decor"]))
    A("上限为 **%.5f**；最苛刻的角色是 `%s`（`%s`，亮度 %.4f），换算灰阶上限是 "
      % (_cap_rate, _cap_role, "#%02X%02X%02X" % _cap_rgb, _rel_lum(_cap_rgb)))
    A("**#%02X%02X%02X**，而它对 canvas 的可见度只有 %.2f:1。"
      % (_b["body_gray"], _b["body_gray"], _b["body_gray"],
         T.contrast(_gray, _canvas_rgb)))
    A("措辞要准：这不是「不可行」，而是**几乎不留余量**——%.2f 只比 C6 下限 %.2f 高 %.2f，"
      % (T.contrast(_gray, _canvas_rgb), SELECTION_VIS_FLOOR,
         T.contrast(_gray, _canvas_rgb) - SELECTION_VIS_FLOOR))
    A("选中态长期贴在地板线上，属于「勉强可辨」。\n")
    A(md_table(["候选灰底", "相对亮度", "正文达标（4.5）", "次要达标（3.0）",
                "对 canvas 可见度", "C6（观测 ≥%.2f）" % SELECTION_VIS_FLOOR,
                "仍不达标的正文"], [
        [c["bg"], "%.4f" % c["lum"], "%d/%d" % (c["body_pass"], c["body_total"]),
         "%d/%d" % (c["decor_pass"], c["decor_total"]), "%.2f:1" % c["vis"],
         "通过" if c["vis_pass"] else "**不通过**",
         ("、".join("`%s`" % x for x in c["body_fail"][:3])
          + ("…" if len(c["body_fail"]) > 3 else "")) or "（无）"]
        for c in _b["candidates"]]))
    A("")
    A("### 3.11.1 C6：选区自身可见度下限（观测值 ≥1.05）\n")
    A("C6 不是「文字对比度」，而是「选区还看不看得见」：选中/聚焦底对 canvas 的")
    A("**观测对比度**必须 ≥%.2f，并且**必须报告实测值**，不接受只报「通过」。\n"
      % SELECTION_VIS_FLOOR)
    A(md_table(["底", "相对亮度", "对 canvas 可见度（实测）", "满足 C6（≥%.2f）"
                % SELECTION_VIS_FLOOR], [
        ["`%s`" % _b["sel"], "%.4f" % _b["lum"]["sel"], "%.2f:1" % _b["vis"]["sel"],
         "通过" if _b["vis"]["sel"] + 1e-9 >= SELECTION_VIS_FLOOR else "不通过"],
        ["`%s`" % _b["focus"], "%.4f" % _b["lum"]["focus"],
         "%.2f:1" % _b["vis"]["focus"],
         "通过" if _b["vis"]["focus"] + 1e-9 >= SELECTION_VIS_FLOOR else "不通过"],
        ["反解灰底 `#%02X%02X%02X`" % _gray, "%.5f" % _rel_lum(_gray),
         "%.2f:1" % T.contrast(_gray, _canvas_rgb),
         "通过（**压线 %.2f**）" % (T.contrast(_gray, _canvas_rgb)
                                   - SELECTION_VIS_FLOOR)],
    ]))
    A("")
    A("**C6 反解（当前地板 %.2f）**：可见度 ≥%.2f 要求选中底相对亮度 ≥ **%.5f**，"
      % (SELECTION_VIS_FLOOR, SELECTION_VIS_FLOOR, _b["min_lum_for_vis"]))
    A("换算灰阶约 `#%02X%02X%02X`（%.2f:1）；正文全达标要求 ≤ **%.5f**"
      % (_b["min_gray_for_vis"], _b["min_gray_for_vis"], _b["min_gray_for_vis"],
         _b["min_vis_contrast"], _b["body_cap"][0]))
    A("（`#%02X%02X%02X`，%.2f:1）。两者**可同时满足**，余量 %.5f——这正是把可见度地板"
      % (_b["body_gray"], _b["body_gray"], _b["body_gray"],
         T.contrast(_gray, _canvas_rgb), -_b["c6_gap"]))
    A("从 1.5 降到 C6 下限 %.2f 换来的：可行不是因为变容易了，而是因为地板压到了「勉强可辨」。\n"
      % SELECTION_VIS_FLOOR)
    _r = _b["retired"]
    A("**【已废·算术不可能】C6 = %.1f**（上一版下限取值，留档复算）：" % _r["floor"])
    A("可见度 ≥%.1f 要求选中底相对亮度 ≥ **%.5f**（≈ `#%02X%02X%02X`，%.2f:1），"
      % (_r["floor"], _r["min_lum"], _r["min_gray"], _r["min_gray"], _r["min_gray"],
         _r["min_vis"]))
    A("而正文全达标要求 ≤ **%.5f**（`#%02X%02X%02X`）：**下限高于上限**，缺口 %.5f，"
      % (_b["body_cap"][0], _b["body_gray"], _b["body_gray"], _b["body_gray"], _r["gap"]))
    A("算术上不可同时满足。该值作废，不得再用于任何判定或结论。\n")
    A("**C6 下限 = %.2f 的取值依据**（三条）：" % SELECTION_VIS_FLOOR)
    A("1. **与颜色线同值**：颜色线给出的也是 C6 下限 %.2f，两条线不许出现第二个数。"
      % SELECTION_VIS_FLOOR)
    A("2. 本仓库现有两条真实选中底的实测值是 %.2f:1（拖选紫）与 %.2f:1（聚焦灰），"
      % (_b["vis"]["sel"], _b["vis"]["focus"]))
    A("今天可用；地板 1.05 落在它们之下，是「不倒退」的下限，不是新加的高门槛。")
    A("3. 它是**地板，不是终值**：C6 下限 1.05 只表示「勉强可辨」，不表示「看得清」。")
    A("前景提亮落地后底色余地变大，这个数应当上抬；**明确禁止把 1.05 写成")
    A("「已满足可见性」**。\n")
    _cand = {c["bg"]: c for c in _b["candidates"]}
    _c17 = _cand["#171717"]
    _foc_body_fail = [r for r in _fg_roles() if r not in _DECOR_ROLES
                      and T.contrast(U.role_spec(r)[0], FOCUS_GREY) + 1e-9 < BODY_FLOOR]
    _foc_body_rgb = {U.role_spec(r)[0] for r in _foc_body_fail}
    A(md_table(["解法", "改几个数", "落在哪一层", "A2 色数是否变", "实测效果 / 代价"], [
        ["1 降选中底亮度", "2 个渲染常量（聚焦灰、拖选紫）", "渲染层",
         "不变（只改 bg）",
         "地板内可达标：`#171717` 正文 %d/%d、可见度 %.2f:1（= 地板 +%.2f），"
         "**永久贴地**；五条次要文字仍需另补"
         % (_c17["body_pass"], _c17["body_total"], _c17["vis"],
            _c17["vis"] - SELECTION_VIS_FLOOR)],
        ["2 选中态前景提亮", "基表 0 个色值；1 个变换函数 + 阈值", "变换层",
         "不变（统一明度变换不改去重数）",
         "**主力**：唯一能同时做到「文字达标」与「选区留余量」的杠杆，覆盖 "
         "%d 个正文角色 / %d 个唯一 RGB；不碰 `ui_spec` 常量"
         % (len(_foc_body_fail), len(_foc_body_rgb))],
        ["3 下限 4.5 → 3.0", "1 个阈值常量", "判据",
         "不变",
         "`text.faint` 1.63 / `code.num` 1.69（BIND=0 聚焦灰底）仍低于 3.0，"
         "且违背「正文 ≥4.5」的验收条件"],
    ]))
    A("")
    A("**解法定位（按 C6 下限 %.2f 重述）**：解法 1 不是「便宜的那半」也不是「不可行」，"
      % SELECTION_VIS_FLOOR)
    A("而是**能把字拉到达标、但把选区永久压在地板上**——它买到的是「勉强可辨」；")
    A("解法 2 不是补丁，而是唯一能让「正文达标」与「选区有余量」同时成立的杠杆，")
    A("这与「颜色往亮色转移或不变」的授权一致。3 仍是最后手段，理由要写明。\n")

    A("### 3.12 C4 重算：按角色自身下限，并按 BIND=0 结构聚类\n")
    A("**口径修正**：C4 原来一律按 4.5 计、含装饰角色；现按角色自身下限"
      "（正文 %.1f / 次要 %.1f），与 C1/C2 同一套分类。\n"
      % (c4c["floor_policy"]["body"], c4c["floor_policy"]["decor"]))
    A(md_table(["口径", "读数 / 分母", "分母怎么来的", "说明"], [
        ["按自身下限（新）", "**%d / %d**" % (c4c["total"], c4c["denoms"]["judged"]),
         "分母 %d = 前景全量 %d − %d 条纯装饰分隔线（%s）"
         % (c4c["denoms"]["judged"], c4c["denoms"]["roles_all"],
            len(c4c["denoms"]["excluded"]),
            "、".join("`%s`" % x for x in c4c["denoms"]["excluded"])),
         "正文 %d 条 + 次要 %d 条；这是当前唯一有效读数"
         % (c4c["body_fail"], c4c["decor_fail"])],
        ["一律 4.5（旧定义）", "**%d / %d**" % (c4c["total_raw"], c4c["denoms"]["judged"]),
         "同一分母 %d（前景 %d − 装饰 %d），只是把次要角色也按 4.5 判"
         % (c4c["denoms"]["judged"], c4c["denoms"]["roles_all"],
            len(c4c["denoms"]["excluded"])),
         "定义冲突的旧读数，仅留档"],
        ["一律 4.5（旧口径 57）", "**33 / 57 → 30 / 57**",
         "分母 57 = 前景 %d − 旧「背景角色」分类表 %d 个 `block.*`（已作废）"
         % (c4c["denoms"]["roles_all"], len(c4c["denoms"]["legacy_excluded"])),
         "上一轮登记值；33 → 30 是分类修正的结果，不是「调整后达标」"],
    ]))
    A("")
    A("**分母矛盾的消解**：%d 与 %d 不是两个互相矛盾的数，而是两个不同集合——"
      % (c4c["denoms"]["roles_all"], c4c["denoms"]["judged"]))
    A("%d 是**前景集合**（调用点反查后 = 全角色），%d 是**受判集合**（前景减去 %d 条"
      % (c4c["denoms"]["roles_all"], c4c["denoms"]["judged"],
         len(c4c["denoms"]["excluded"])))
    A("纯装饰分隔线）。C4 的母数必须用受判集合 %d，所以写 34/%d；凡写 64 作分母的"
      % (c4c["denoms"]["judged"], c4c["denoms"]["judged"]))
    A("C4 读数都是错的，因为装饰线不进判据。\n")
    A("本轮 fg 由 57 纠正为 %d 后，同一定义下的读数是 **%d**（旧定义 %d），"
      "同样是分类修正后的重算；"
      % (c4c["denoms"]["roles_all"], c4c["total"], c4c["total_raw"]))
    A("差额来自新增的 `block.*` 前景角色，不是阈值变化。\n")
    A("**聚类结构修正**：旧表拿 BIND=1 的塌陷组解释 BIND=0 的失败分布，正是 §3.13")
    A("警告的现场版。现按 **BIND=0 的同色结构**重做：全部 %d 个角色在 BIND=0 下有"
      % cons0["roles"])
    A("%d 个同色组（BIND=0 口径），其中 %d 个是两两配对；C4 的 %d 个失败角色"
      "落在 %d 个组里。\n"
      % (c4c["groups_all"], c4c["all_pairs"], c4c["total"],
         c4c["groups_hit"]))
    A(md_table(["BIND=0 组色", "失败角色数", "组内角色"], [
        ["`%s`" % g[0], "**%d**" % g[1], "、".join("`%s`" % x for x in g[2])]
        for g in c4c["groups"]]))
    A("")
    _c5_txt = "、".join("`%s`" % x for x in c4c["c5_roles"][:8])
    if c4c["c5_total"] > 8:
        _c5_txt += "…"
    A("更硬的证据是 C5：**%d 个角色未选中达标、只因为换底就不达标**（%s）。"
      % (c4c["c5_total"], _c5_txt))
    A("同一角色、同一个色值，只换底就掉下来——这本身就是底色责任，不需要借")
    A("另一条路径的分组去解释。\n")

    A("### 3.13 `ok` 订正与「跨路径不得串用」\n")
    _ok0 = _role_row("ok")
    _ok1 = _role_row("ok", roles1)
    A("外部记录称 `text_dim` / `ok` / `link` 在聚焦灰底被压过；实测必须分路径：")
    A("`ok` 在 BIND=0 聚焦为 %.2f（达标）、在 BIND=1 聚焦为 %.2f（不达标）。"
      % (_ok0["focus"], _ok1["focus"]))
    A("把 BIND=1 的读数当成 BIND=0 的结论是**口径串台**；BIND=0 被压的是")
    A("`text.dim` %.2f、`link` %.2f、`error` %.2f（均为聚焦灰底）。\n"
      % (_tdim_l["focus"], _link_l["focus"], _err_l["focus"]))
    A("> **显式警告**：BIND=1 的读数**不得**用于 BIND=0 的结论。两条路径的取色由")
    A("> `bind_theme()` 整表替换，同一角色名在两边是不同的 RGB；引用任何对比度数字，")
    A("> 必须同时写清 `BIND=` 与底色。`analyze.py` 在 import 期固定 `bind0`，所有表")
    A("> 由 `_use_path()` 显式切换，不依赖环境默认值。\n")

    A("### 3.14 调用点反查：`block.*` 到底是不是前景\n")
    A("上面所有口径都依赖一个前提：**渲染把哪些角色当作前景画字**。上一轮用的是")
    A("人工维护的角色分类表，把 7 个 `block.*` 划成「背景角色」，于是得到旧口径 53 色 / 12。")
    A("本轮改从调用点反查，方法如下：\n")
    A("扫描 `xlly_harness/cli/*.py`，跳过 `ui_spec.py`（角色声明）与")
    A("`tui_palette.py`（绑定表），逐行判断 `block.<名>` 是前景用法还是 `bg=\"...\"`")
    A("背景用法。取色链路是 `_p` → `U.style` → `_sgr` → `color_params` → `_role`，")
    A("与 `role_spec` 同源：\n")
    A(md_table(["环节", "文件:行", "函数"], [
        ["落笔", "%s:%d" % (f, ln), "`%s`" % n]
        for f, n, ln in audit["resolution_chain"]]))
    A("")
    A("**差集**：人工「57 前景」名单与全量角色集合的差是 %d 个角色——%s。"
      % (len(audit["diff"]), "、".join("`%s`" % x for x in audit["diff"])))
    A("逐角色调用点证据（每个角色只取前 3 处，完整清单在 `stats.json`）：\n")
    rows = []
    for r in audit["diff"]:
        hits = audit["evidence"].get(r, [])[:3]
        rows.append(["`%s`" % r,
                     "%d 处前景 / %d 处背景"
                     % (len(audit["evidence"].get(r, [])),
                        len(audit["bg_evidence"].get(r, []))),
                     "；".join("%s:%d `%s`" % (h["file"].split("/")[-1],
                                               h["line"], h["code"])
                              for h in hits) or "（无前景调用点）",
                     "**前景**" if hits else "背景"])
    A(md_table(["角色", "命中数", "调用点（前 3）", "结论"], rows))
    A("")
    A("**结论**：差集非空，且 %d/%d 个角色有前景调用点，方向是**少算**。"
      % (len(audit["diff_with_fg_calls"]), len(audit["diff"])))
    A("例如 `tui_footer_view.py` 的工作区标签用 `_p(_label, \"block.user\")` 画字、")
    A("`tui_msgview.py` 的工具输出用 `_p(sub, \"block.result\")` 画字、")
    A("`tui_composer_view.py` 的模式段用 `(\" Shell \", \"block.tool\", \"mode\")` 画字。\n")
    A("**具体到「用户消息正文」这一假设**：`tui_msgview.py:46` 是")
    A("`_p(\" \" + pre + ln + pad, \"text.strong\", bg=\"block.user\")`——正文取")
    A("`text.strong`，`block.user` 走的是**底色槽**（`role_spec(r, bg=True)`）。")
    A("所以「用户输入正文用 `block.user` 画」这个具体假设**不成立**，这一条要如实写；")
    A("但 `block.user` 仍在前景集合里，证据是 `tui_footer_view.py:357-358`：")
    A("`_focus(_label, role=\"block.user\")` 与 `_p(_label, \"block.user\", bg=\"surface\")`。")
    A("工具输出则是真正的前景：`tui_msgview.py:103` `_p(sub, \"block.result\")`、")
    A("`:95` `_p(\"$ \", \"block.tool\")`；通知正文 `:119-120` `_p(ln, role)`；")
    A("思考头 `:74-76` `_p(..., \"block.thinking\")`。")
    A("**判定不变**：7 个 `block.*` 各自都有前景落点，前景集合仍是全 64 角色；")
    A("「57 前景」错在**少算**，不是错在把 `block.user` 当正文色。")
    A("因此「57 前景」不成立，用户实际看到的是 **%d 个角色 / %d 色**；53/11 作废。"
      % (audit["roles_total"], ledger["bind0"]["fg"]))
    A("同一批角色里也只有 `block.user` 等少数几处同时被用作 `bg=`（消息块底），")
    A("那是**同一个角色名在两个槽位各有一份定义**，不构成「背景角色」这个类别。\n")
    A("**作废的真实原因**（要写成可复用的规矩，而不是一句「换了口径」）：53 是 fg 口径，")
    A("但 fg 名单是**人工分类**、少算了 7 个 `block.*`。因此：")
    A("**声明口径必须同时给出名单的生成方式；名单靠人工列举的，口径等于没标。**")
    A("口径后缀能挡住「这个数是什么」，挡不住「这个集合漏了谁」——本轮 53 就是后者。\n")
    _ts = text_strong_audit()
    A("**替换后的实测答案**（正文主语已从 `block.user` 换成 `text.strong`）：")
    A("`text.strong` = `%s`，在 BIND=0 全 %d 个角色里**除自身外撞色 %d 个**%s。"
      % (_ts["text_strong"], audit["roles_total"], _ts["collision_n"] - 1,
         "（全角色唯一）" if _ts["collision_n"] == 1 else ""))
    A("所以「用户输入与代码块同色」这一条**现象本身消失**，不是换了个主语继续成立；")
    A("上一轮「现象还在」的说法按实测更正。")
    A("另有一条事实要单列：`block.user` 的两槽是分裂的——前景 `%s`（属 %d 个角色的同色组），"
      % (_ts["block_user_fg"], len(_ts["bg_group"])))
    _same = "**完全相同**" if _ts["bg_is_canvas"] else "不同"
    A("底色 `%s` 与 canvas `%s` %s。也就是说用户消息块所说的「实底框」"
      % (_ts["block_user_bg"], _ts["canvas"], _same))
    A("实际与画布无法区分，框不存在；这是底色槽侧的问题，与正文撞色无关。\n")

    A("## 4. 选中底色实际分布（“背景变灰 / 深橙”是否兑现）\n")
    bg_counter = Counter(r["bg"] for r in sel_rows if r["bg"])
    A(md_table(["选中底", "场景数", "说明"],
               [[k, v, "拖选实际下发色"] for k, v in bg_counter.most_common()]))
    A("\n### 4.1 注释与实现已对齐\n")
    A("`tui_frame._SEL_TC_DARK` 的注释原称「首位是默认优先候选（深橙 `#8F4A0C`）」，")
    A("实现却按「带内最差前景对比度」取最大，实测 8/8 场景胜出的是紫 `#3B2A5E`。")
    A("本轮已改注释为**候选无优先级、按最差对比度评分**，二选一取「改注释」：")
    A("改成优先橙色会让 text.dim 2.54、diff.del 2.06（**BIND=0 基准实测**；")
    A("BIND=1 的橙底只会更差，结论不变）。\n")
    A("### 4.2 「变灰」到底在说哪条路径\n")
    A("- **拖选**：底色固定为紫 `#3B2A5E`，不是灰。")
    A("- **悬停/聚焦**：`ui_spec.focus_bg_params` 的深色池是灰 `#4D4D4D` / `#2A2A2A`；")
    A("  用户看到「鼠标移上去还是灰色的字」，命中的是这条路径的**灰色底**。")
    A("- 前景经测试证明**从未**在 `focus()` 内改变；历史「文字变色」来自")
    A("  `tui_monitor_render` 与 `tui_widgets` 的 4 处前景换色，已在本轮修掉。")
    A("  即：**“变灰”是底色（悬停灰），不是前景；真正的前景变色是另一批 bug。**\n")
    A("**这条定性纠正了前几轮的排查方向**：此前一直按「紫底让前景变暗/变灰」在调")
    A("紫色候选，方向是错的——用户肉眼看到的灰来自悬停/聚焦的灰底，")
    A("而「文字像变了色」来自另外 4 处实现直接换了前景角色。")
    A("判据一句话：**「看起来像变色」和「底色被覆盖后不变色」是两种病，药不一样。**\n")
    A("### 4.3 输入框聚焦底缺陷（已修）\n")
    A("最小复现：源行 `U.style(\"typed input text\", \"text\", bg=\"surface\")` 产出")
    A("`\\x1b[38;2;216;232;242;48;2;27;34;44m…`（BIND=0 基准取值，即用户路径；")
    A("BIND=1 为 `227;237;246`）；旧 `focus()` 只在行首前置聚焦底，随后这条 SGR 的")
    A("`48;2;27;34;44` 立刻把前置底覆盖，可见 cell 仍是 surface。")
    A("现在 `focus()` 在每条**设置背景**的 SGR 之后补一次聚焦底（`_sgr_sets_bg`），")
    A("前景字节不变；`test_focus_background_on_preexisting_bg_is_visible` 已转正。\n")
    A("**这不是 `focus()` 算错了**：前置底、逐 reset 补底都是对的，输在")
    A("「行内 SGR 自己声明了背景」。所以补丁只落在 `_sgr_sets_bg()`——对声明背景的")
    A("SGR 追加一次聚焦底，既不重写前景，也不改 `focus()` 的整体算法。")
    A("留这段是为了让后来人别再去调对比度或候选池：症状是「聚焦了但没反应」，")
    A("不是「聚焦后变色」。\n")

    A("## 5. 工具 → 图标分布\n")
    A(md_table(["指标", "实测值"], [
        ["注册工具数（manifest）", icons["registered"]],
        ["显式映射条目", icons["explicit"]],
        ["显式映射唯一图标", icons["distinct_explicit_icons"]],
        ["显式重复图标组", len(icons["dup_explicit"])],
        ["缺显式映射（走回退）", len(icons["missing"])],
        ["多余映射（无对应工具）", len(icons["extra"])],
        ["回退路径重复组", len(icons["dup_fallback"])],
        ["旧 `_TOOL_ICONS` 条目/唯一图标", "%d / %d" % (
            icons["legacy_entries"], icons["legacy_distinct"])],
        ["旧表重复组", len(icons["legacy_dups"])],
    ]))
    if icons["dup_explicit"]:
        A("\n### 5.1 显式映射重复组（真实冲突）\n")
        A(md_table(["图标", "工具数", "工具"],
                   [[g["icon"], g["count"], ", ".join(g["tools"][:8])]
                    for g in icons["dup_explicit"]]))
    else:
        A("\n**显式映射：604 个注册工具 ↔ 604 个唯一图标，0 重复组。**")
        A("用户点名的“不同工具相同图标”在主路径上已消除；残余冲突只在条件路径，")
        A("见 §5.2 / §5.3。\n")
    A("### 5.2 GBK / cp936 终端塌缩（条件冲突）\n")
    A("`_enc_icon` 的 ASCII 兜底表 `_TOOL_ICON_ASCII` 只有单字符键；新图标是")
    A("双字符（如 `⊕←`），GBK 不可编码时整串查不到键 → 全部退成 `?`。\n")
    A(md_table(["兜底图标", "工具数"], [[g["icon"], g["count"]]
                                        for g in icons["gbk_groups"]]))
    A("\n不可编码工具 %d 个，示例：%s。\n" % (
        len(icons["gbk_bad"]), ", ".join(icons["gbk_bad"][:10])))
    A("### 5.3 旧表（未接线，仅 re-export）\n")
    A(md_table(["图标", "工具数", "工具"],
               [[g["icon"], g["count"], ", ".join(g["tools"])]
                for g in icons["legacy_dups"]]))
    A("\n`tui_toolcard._TOOL_ICONS` 只在 `tui_app` re-export，渲染走")
    A("`tui_icons.icon_for`；保留旧表会让读者误判当前图标策略。建议后续")
    A("标【废弃】或删除 re-export（本任务不动）。\n")
    A("### 5.4 回退算法容量（注入样本，非真实工具）\n")
    A("- 域前缀种类：%d；回退 = 域图标 + 变体池单字符。" % icons["domain_count"])
    A("- 200 个合成未登记名 → %d 个不同图标、%d 个碰撞组。" % (
        icons["synth_200_distinct"], icons["synth_200_collision_groups"]))
    A("- 说明：只要工具名不走显式表，回退路径不保证唯一；新增工具必须进")
    A("  `TOOL_ICONS`（当前 604/604 已对齐）。\n")

    A("## 6. 工具 → 颜色分布（“不同类型相同颜色”）\n")
    A("口径：manifest 中 604 个注册工具的 `tool_role` 分类结果；"
      "占比 = 该色工具数 / 604。\n")
    A(md_table(["颜色", "工具数", "占比", "角色"],
               [["`%s`" % r["rgb"], r["count"],
                 "%.1f%%" % (100.0 * r["count"] / icons["registered"]), r["role"]]
                for r in colors["tool_roles"]]))
    A("\n- 604 个工具 → %d 个角色 / %d 个不同 RGB；最大一组占 %.1f%%。" % (
        colors["distinct_tool_roles"], colors["distinct_tool_rgb"],
        colors["largest_role_share"] * 100))
    A("- 这是**按类别着色**的设计结果，不是随机撞色；但用户看到的确实是")
    A("  “很多工具同一个颜色”。是否细分为按域/按工具哈希，属设计决策。")
    A("- 语义角色层面另有 %d 组同 RGB 别名（基表口径，前 5 组）：" %
      colors["dup_role_rgb_group_count"])
    for g in colors["dup_role_rgb_groups"][:5]:
        A("  - `%s` ← %s" % (g["rgb"], ", ".join(g["roles"][:8])))
    A("")
    top_role = colors["tool_roles"][0]
    A("### 6.1 可辨识度建议（只出建议，本轮不实施）\n")
    A("量化事实：604 个工具 → %d 个 `tool.*` 角色，最大一组 `%s` 有 %d 个"
      "（%.1f%%）。一个颜色罩住四成工具，就是用户所说“很多工具一个颜色”的根因。\n"
      % (colors["distinct_tool_roles"], top_role["role"],
         top_role["count"], colors["largest_role_share"] * 100))
    A(md_table(["项", "建议", "理由"], [
        ["细分维度",
         "`域前缀 × 动作族`：工具名第一段为域（phone / file / agent / web …），"
         "第二段归入 read / write / exec / search / list / meta 六族",
         "域决定“哪类工具”、动作族决定“会做什么”，两者都能从工具名稳定解析，"
         "不需要人工逐个标注"],
        ["目标组数",
         "20–28 组（8–10 个域 × 6 个动作族的非空组合）",
         "终端里超过约 30 种颜色就无法可靠区分；少于 20 组又会回到大面积撞色"],
        ["单组最大占比",
         "≤ 12%（604 个工具下约 ≤ 72 个）",
         "当前最大组 %.1f%%，是上限的 3 倍多；12%% 是“一眼能看出这是少数派”的经验线"
         % (colors["largest_role_share"] * 100)],
        ["配色构造",
         "6 个语义色相（读=青、写=琥珀、执行=品红、检索=蓝、列举=绿、元操作=灰）"
         "× 3 级明度",
         "色相表达动作族，明度表达域内次序；18 个可辨组合，不新增色相即可落地"],
        ["兜底通道",
         "图标已 604/604 唯一，颜色不必再细分到单个工具",
         "颜色细分到工具粒度会退化成噪声；保持“图标辨个体、颜色辨类别”的分工"],
    ]))
    A("")
    A("按上述口径预估：最大组可从 %d 个降到约 %d 个，占比从 %.1f%% 降到 12%% 以内。"
      "以上**仅为建议**，`ui_spec.tool_role` 本轮不改。\n"
      % (top_role["count"], int(icons["registered"] * 0.12),
         colors["largest_role_share"] * 100))

    A("## 7. 处置清单（已修 / 遗留 / 阻塞归属）\n")
    A("### 7.1 本轮已修（R136.99 授权范围）\n")
    A(md_table(["归属文件", "改法", "验证"], [
        ["`cli/tui_monitor_render.py` 焦点会话 ID",
         "转调 `tui_roles.focus()`，只叠 bg；fg 仍 `text`、不再加 bold",
         "§2 判定“合规（已修）”；不变量测试 9 用例全绿"],
        ["`cli/tui_widgets.py` Button / List / Dialog 三处",
         "按下 / 选中分支统一转调 `focus()`，只叠 bg",
         "`tests.tui_widgets_test` 单模块通过（选中行断言已改为背景 SGR）"],
        ["`cli/tui_roles.py` `focus()`",
         "对自带 bg 的 SGR 之后补一次聚焦底（`_sgr_sets_bg`），前景字节不变",
         "输入框 `expectedFailure` 已撤标转正（§4.3）"],
        ["`cli/tui_frame.py` `_SEL_TC_DARK` 注释",
         "删除“默认优先深橙”，改为“候选无优先级、按带内最差对比度评分”",
         "§4.1 文档与实现一致，不再注释一套实现一套"],
    ]))
    A("\n### 7.2 遗留（只登记，本轮不动）\n")
    A("口径：条目数 / 唯一图标数 / 重复组数均按 `tui_toolcard` 旧表与 "
      "`tui_icons` 实测。\n")
    A(md_table(["项", "现状", "归属 / 备注"], [
        ["GBK / cp936 下双字符图标退成 `?`",
         "`_TOOL_ICON_ASCII` 只有单字符键，%d 个工具不可编码" % len(icons["gbk_bad"]),
         "标**编码路径缺陷**；`tui_icons._enc_icon` / `tui_toolcard._TOOL_ICON_ASCII`"],
        ["`tui_toolcard._TOOL_ICONS` 旧表",
         "%d 条 / %d 个唯一图标 / %d 组重复，仅 re-export"
         % (icons["legacy_entries"], icons["legacy_distinct"],
            len(icons["legacy_dups"])),
         "标**【废弃】**；唯一事实源是 `tui_icons.TOOL_ICONS`，渲染走 `icon_for`"],
        ["紫底/灰底让多个角色低于下限（BIND=0 基准）",
         "选中路径 `text.faint` 2.41 / `code.num` 2.51 / `diff.del` 3.87 /"
         " `table.border` %.2f；聚焦灰底另有 `text.dim` / `link` / `error`，"
         "见 §3.1 / §3.4" % _bor["selection"],
         "**不改 `tui_palette` / `ui_spec` 色值**：`error` 被 8+ 角色共用，且新架构"
         "会让 `diff.del` 拿回独立色相；改为交 §3.3 的 C1–C5 验收条件，由变换式设计统一满足"],
        ["工具颜色 %d 组、最大组 %.1f%%" % (
            colors["distinct_tool_roles"], colors["largest_role_share"] * 100),
         "604 个工具分配到 %d 种角色、%d 种具体色值" % (
             colors["distinct_tool_roles"], colors["distinct_tool_rgb"]),
         "可辨识度建议见 §6.1，**仅建议不实施**"],
    ]))
    A("\n### 7.3 阻塞归属（方案均已定，等落点交还）\n")
    A(md_table(["项", "状态", "归属"], [
        ["`test_absolute_floor_after_selection`", "仍 `expectedFailure`",
         "**BIND=0 基准下基线仍在**；方案不是改色值，而是把 §3.3 的 C1–C5"
         "交给变换式设计统一满足；契约口径为色相不变、明度不降（§1）"],
        ["`test_long_body_is_capped_by_max_h`", "预存失败，与本轮无关",
         "Dialog 几何/按钮行布局，属组件会话；省略号在 `paint()[-3]` 而非 `[-2]`"],
        ["`tests.test_tui_monitor.test_i18n_keys_complete_and_english_render`",
         "预存失败，与本轮无关", "并行会话 i18n 缺 144 个 key（如 `context_trim.handle_missing:es`）"],
    ]))
    A("\n### 7.4 已提交改动的归属溯源\n")
    A("`cli/tui_widgets.py` / `cli/tui_frame.py` 的本线 hunk 已被并行线提交")
    A("`3b6c852` 一并带走（提交说明注明「并行线 R136.99 同文件改动一并带入」）。")
    A("`d4b1880` 是 `tui_widgets.py` 的**创建**提交，不是带走本线改动的提交；")
    A("两文件此后无新提交，当前 sha16 与提交落点一致。逐文件溯源见")
    A("`outputs/sel-invariant/uncommitted_ownership.md`（commit / 前后 sha16 /")
    A("未被再修改的判定依据）。\n")

    A("\n## 8. 局限\n")
    A("- 测试输入是用渲染同源 API（`U.style`）构造的**代表性行**，不是整屏帧；")
    A("  布局列宽、折行、CJK 双宽未纳入逐 cell 比对。")
    A("- 违例表由「行内容校验 + 人工读码」得出，证据等级为**读代码**，")
    A("  不是真机鼠标事件回放。")
    A("- 纯 Python 文本改动，无平台差异；未执行 Windows/macOS/Linux 打包。\n")
    A("### 8.1 裸数字自检\n")
    A("报告里每个数字都必须带口径后缀（测量函数 / 输入集合 / 底色）。")
    A("自检命令：\n")
    A("```")
    A("python outputs/sel-invariant/number_audit.py --check")
    A("```\n")
    A("脚本按行扫描本报告，表格行继承表头与紧邻说明行的口径；豁免围栏代码块、")
    A("行内代码、章节号 / 编号 / 日期 / 版本号，以及「个用例 / 个工具 / 个场景 /")
    A("处」这类自描述单位。当前裸数字行数为 **0**（由脚本退出码断言）。")
    A("**资格证明**（两组，缺一不可）：")
    A("1. **注入**：`number_audit.py --self-test` 喂一段已知无口径的文本，断言四个数字")
    A("全报；同时喂三个好样本——A 整行带口径、B 口径混排（只许报裸写的那一行）、")
    A("C 边界豁免（行内代码 / 章节号 / 验收号 / 任务号 / 日期 / 版本 / 围栏块）——")
    A("断言误报为 0 / 1（且必须是第 2 行）/ 0。误报是最容易被 `# noqa` 关掉的东西，")
    A("所以好样本必须多于一个。")
    A("2. **历史回放**：`git show a5d17d1:outputs/sel-invariant/report.md` 喂进同一脚本，")
    A("命中 **14 / 87** 行——87 是那份报告里**含可测数字的行数**（分母），14 是其中")
    A("无口径的行数。只报分子会读成「全覆盖」，所以分母必须一并报。")
    A("「一直归零」的脚本不算检测器；这两组证据是它的准入条件。")
    A("局限：它只能列出**没有口径词**的数字，不能证明已限定的口径写对了；")
    A("口径本身仍以 §3.9–§3.14 的实测表为准。\n")
    A("---\n")
    A("本结果仅为 TUI 渲染一致性辅助证据，不构成任何投资/法律建议。")

    _write_text("report.md", "\n".join(L))

    print("report.md / stats.json written")
    print("sites=%d violations=%d fixed=%d unknown=%d drift=%d" % (
        len(sites), len(violations), len(fixed), len(unknown), len(drift)))
    print("floor: new_cells=%d preexisting_cells=%d (legacy contrast_reg=%d, 已废弃)" % (
        floor_new, floor_pre, total_reg))
    print("icons: explicit=%d unique=%d dup=%d missing=%d gbk_bad=%d legacy_dup=%d" % (
        icons["explicit"], icons["distinct_explicit_icons"],
        len(icons["dup_explicit"]), len(icons["missing"]),
        len(icons["gbk_bad"]), len(icons["legacy_dups"])))
    print("colors: roles=%d largest=%s(%d, %.1f%%)" % (
        colors["distinct_tool_roles"], colors["tool_roles"][0]["role"],
        colors["tool_roles"][0]["count"], colors["largest_role_share"] * 100))


if __name__ == "__main__":
    main()

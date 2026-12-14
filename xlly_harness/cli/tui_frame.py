# -*- coding: utf-8 -*-
"""[2026-10-27 第二十六刀] TUI 渲染层：一帧合成（正文 + 卡片 + composer + 侧栏 + footer）。

从 `tui_app.py` 整段下沉的最后一块。`render_frame` 是对外入口：
内部按 40×12 下限排版（小终端会算出负宽/除零），再按真实尺寸做
「控制字符清洗 → 转义白名单 → 无脑裁列 → 补满真实列宽 → 保尾裁行」。

[2026-10-25 审计] 保尾裁行很关键：以前从头部裁 `frame[:rows]`，
rows=11 会把 footer 切掉、rows≤10 连 composer 状态行一起丢（用户报「输入框消失」）。
"""
from __future__ import annotations

import time

from ..i18n import t
from . import tui_render_bind as _bind
from . import tui_roles as R
from . import ui_spec as U
from .tui_text import (
    _box_v, _col_bounds, _crop_cols, _dw, _fill_bg, _fill_seq,
    _fit, _is_box_kind, _p,
)
from .tui_sanitize import _clean_frame_line, _strip_foreign_esc, balance_osc8
from .tui_composer_view import (
    _margin, composer_block_h, composer_layout, composer_lines, content_width,
)
from .tui_layout import _sidebar_width, _use_side, body_cols
from .tui_sidebar_view import (
    _rail_footer_line, sidebar_lines, sidebar_max_top,
)
from .tui_home import _home_geometry
from .tui_dlgview import _dialog_lines, overlay_dialog, palette_lines
from .tui_panelview import (
    ask_panel, goal_progress_panel, plan_panel, plan_progress_panel,
)
from .tui_msgview import conversation_window
from .tui_footer_view import footer_line
from .tui_popup_view import popup_lines


def apply_toast(frame, st):
    """右上角临时消息：composer 同款平面暗底，一行，无圆角框。"""
    text = str(getattr(st, "toast", "") or "")
    try:
        alive = text and time.time() < float(getattr(st, "toast_until", 0) or 0)
    except (TypeError, ValueError):
        alive = False
    if not alive or not frame:
        return frame
    cols = max(_dw(x) for x in frame)
    if cols < 20 or len(frame) < 2:
        return frame
    bw = max(18, min(60, _dw(text) + 4, cols - 4))
    if bw < 12:
        return frame
    x = max(0, cols - bw)
    msg = U.trunc(text, bw - 2)
    box = _p(" " + msg + " " * max(0, bw - 1 - _dw(msg)), "accent",
             bg="surface", bold=True)
    base = frame[0]
    left = U.split_visible(base, x)[0]
    left += " " * max(0, x - _dw(left))
    frame[0] = left + box
    return frame


def _rev_at_cols(line, c0, c1):
    """无色档专用：只把显示列 [c0, c1] 区间套上反显。

    [2026-11-08 无色档例外] 有颜色档的选中**只改背景、前景逐字节不动、
    禁止反显**；``NO_COLOR`` / ``TERM=dumb`` / 非 TTY 下没有任何背景序列
    可用，反显是唯一还能标记选区的纯终端手段 —— 此时不存在语义色可破坏，
    所以这一条是写明的例外，不是偷偷兜底。

    区间内若遇到全重置，补回反显保持高亮连续；其余 SGR 原样保留。
    """
    out, col, i, n = [], 1, 0, len(line)
    started = closed = False
    while i < n:
        seq = U.match_seq(line, i)
        if seq:
            out.append(seq)
            if started and not closed and seq in ("\x1b[0m", "\x1b[m"):
                out.append("\x1b[7m")
            i += len(seq)
            continue
        ch = line[i]
        w = _dw(ch) or 1
        end = col + w - 1
        if not started and end >= c0:
            out.append("\x1b[7m")
            started = True
        out.append(ch)
        if started and not closed and end >= c1:
            out.append("\x1b[27m")
            closed = True
        col = end + 1
        i += 1
    if started and not closed:
        out.append("\x1b[27m")
    return "".join(out)


def _bg_from_sgr(params):
    """从 SGR 参数串里取出背景指令。

    返回 None 表示这条序列没动背景；返回 "" 表示背景被恢复为终端默认；
    其余返回 ``48;5;n`` / ``48;2;r;g;b`` / ``4x`` / ``10x`` 片段。

    [2026-11-08 修·前景载荷被读成背景] ``38;…`` 是前景扩展色，它的
    ``r;g;b`` / ``n`` 数值里可能恰好出现 40–47 / 100–107（例如
    ``38;2;63;102;128`` 的 102），旧实现逐段扫描时会把它当成背景指令，
    于是选中带内插进 ``\\x1b[102m``。现在 ``38`` 与 ``48`` 的载荷都整体
    跳过，只认真正的背景码。
    """
    parts = params.split(";") if params else ["0"]
    out, i = None, 0
    while i < len(parts):
        p = parts[i].strip()
        if p in ("", "0", "49"):
            out = ""
            i += 1
        elif p in ("38", "48"):
            nxt = parts[i + 1] if i + 1 < len(parts) else ""
            if nxt == "5" and i + 2 < len(parts):
                if p == "48":
                    out = "48;5;" + parts[i + 2]
                i += 3
            elif nxt == "2" and i + 4 < len(parts):
                if p == "48":
                    out = "48;2;" + ";".join(parts[i + 2:i + 5])
                i += 5
            else:
                i += 1
        elif p.isdigit() and (40 <= int(p) <= 47 or 100 <= int(p) <= 107):
            out = p
            i += 1
        else:
            i += 1
    return out


def _fg_from_sgr(params):
    """从 SGR 参数串里取出前景指令（背景载荷整体跳过）。

    返回 None 表示没动前景；返回 "" 表示前景被恢复为终端默认；
    其余返回 ``38;5;n`` / ``38;2;r;g;b`` / ``3x`` / ``9x`` 片段。
    """
    parts = params.split(";") if params else ["0"]
    out, i = None, 0
    while i < len(parts):
        p = parts[i].strip()
        if p in ("", "0", "39"):
            out = ""
            i += 1
        elif p in ("38", "48"):
            nxt = parts[i + 1] if i + 1 < len(parts) else ""
            if nxt == "5" and i + 2 < len(parts):
                if p == "38":
                    out = "38;5;" + parts[i + 2]
                i += 3
            elif nxt == "2" and i + 4 < len(parts):
                if p == "38":
                    out = "38;2;" + ";".join(parts[i + 2:i + 5])
                i += 5
            else:
                i += 1
        elif p.isdigit() and (30 <= int(p) <= 37 or 90 <= int(p) <= 97):
            out = p
            i += 1
        else:
            i += 1
    return out


def _restore_bg(code):
    return ("\x1b[" + code + "m") if code else "\x1b[49m"


# ═══════════════════════════════════════════════════════
# 选中底自适应（2026-11-08）
# ═══════════════════════════════════════════════════════
# 用户定死「文字颜色选中和不选中要一样，只有背景变」。前景一个字节都不许改，
# 那么唯一能动的就是选中底。16 色档原先固定用 100（RGB 128,128,128），
# 与 `text.faint` / `code.num` 的 90（同为 128,128,128）撞成 1.00 对比度——
# 选中后字直接消失，属于信息丢失，不是「观感偏淡」。
#
# 规则（按档位）：
#   1. 候选集合写死在下面，不在渲染时临时算；
#   2. 淘汰与带内任一前景「同 RGB」的候选（同码必然同 RGB，所以比 RGB 就够）；
#   3. 淘汰与带内原背景 / 页面底同 RGB 的候选（否则选中看不出来）；
#   4. 剩余候选里选「带内最差前景对比度最高」的那个；
#   5. 结果按（档位, 主题, 前景集合 + 原背景集合）缓存，渲染热路径不搜索。
#
# 物理限制：16 色只有 16 个背景格，某些前景组合仍可能找不到 ≥3:1 的底；
# 此时照实取最优并记录，**不回头调前景凑数字**。

#: xterm 标准 ANSI16 调色板（与主流终端默认值一致）。
_ANSI16_RGB = (
    (0, 0, 0), (128, 0, 0), (0, 128, 0), (128, 128, 0),
    (0, 0, 128), (128, 0, 128), (0, 128, 128), (192, 192, 192),
    (128, 128, 128), (255, 0, 0), (0, 255, 0), (255, 255, 0),
    (0, 0, 255), (255, 0, 255), (0, 255, 255), (255, 255, 255),
)


def _xterm_rgb(n):
    """xterm-256 索引 → RGB（标准 16 + 6×6×6 立方 + 24 级灰阶）。"""
    try:
        n = int(n)
    except (TypeError, ValueError):
        return None
    if 0 <= n < 16:
        return _ANSI16_RGB[n]
    if 16 <= n <= 231:
        n -= 16
        q = (n // 36, (n % 36) // 6, n % 6)
        return tuple(0 if v == 0 else 55 + v * 40 for v in q)
    if 232 <= n <= 255:
        v = 8 + (n - 232) * 10
        return (v, v, v)
    return None


def _code_rgb(code):
    """SGR 片段（``38;5;n`` / ``48;2;r;g;b`` / ``4x`` / ``10x`` …）→ RGB。"""
    if not code:
        return None
    parts = str(code).split(";")
    try:
        if len(parts) == 3 and parts[1] == "5":
            return _xterm_rgb(parts[2])
        if len(parts) == 5 and parts[1] == "2":
            return tuple(int(x) for x in parts[2:5])
        n = int(parts[0])
    except (TypeError, ValueError):
        return None
    if 30 <= n <= 37:
        return _ANSI16_RGB[n - 30]
    if 90 <= n <= 97:
        return _ANSI16_RGB[n - 90 + 8]
    if 40 <= n <= 47:
        return _ANSI16_RGB[n - 40]
    if 100 <= n <= 107:
        return _ANSI16_RGB[n - 100 + 8]
    return None


def _role_rgb(role, bg=False, lv="truecolor"):
    """语义角色 → 该档位下实际渲染的 RGB（16/256 档按终端调色板折算）。"""
    try:
        params = U.color_params(role, lv, bg=bg)
        return _code_rgb(";".join(params))
    except (TypeError, ValueError, IndexError):
        return None


def _lum(rgb):
    """WCAG 相对亮度（sRGB 线性化）。"""
    def _ch(v):
        v = v / 255.0
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (_ch(x) for x in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    la, lb = _lum(a), _lum(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _tc(rgb):
    return rgb, "\x1b[48;2;%d;%d;%dm" % rgb


def _x256(n):
    return _xterm_rgb(n), "\x1b[48;5;%dm" % n


def _c16(n):
    if 40 <= n <= 47:
        rgb = _ANSI16_RGB[n - 40]
    else:
        rgb = _ANSI16_RGB[n - 100 + 8]
    return rgb, "\x1b[%dm" % n


#: 深色主题 truecolor：深橙 / 深蓝 / 深紫 / 深青各一档（写死，不临时算）。
#: [2026-11-10 R136.99] 候选**不预设优先级**：``_pick_sel_bg`` 取「带内最差
#: 前景对比度」最大者，同分才轮到靠前的候选。2026-11-08 的深橙要求已被这条
#: 评分规则取代 —— 实测 8 类场景胜出的都是深紫 ``#3B2A5E``。
_SEL_TC_DARK = [
    _tc((0x8F, 0x4A, 0x0C)),   # 深橙（2026-11-08 曾要求优先，现仅作候选）
    _tc((0x1E, 0x3A, 0x6E)),   # 深蓝
    _tc((0x3B, 0x2A, 0x5E)),   # 深紫
    _tc((0x10, 0x3F, 0x46)),   # 深青
]
#: 浅色主题 truecolor：正文是深色，选中底必须是浅色系。
_SEL_TC_LIGHT = [
    _tc((0xF0, 0xB2, 0x7A)),   # 浅橙（2026-11-08 用户要求）
    _tc((0xC9, 0xDC, 0xF5)),   # 浅蓝
    _tc((0xDC, 0xD2, 0xF2)),   # 浅紫
    _tc((0xCB, 0xE8, 0xE4)),   # 浅青
]
#: 256 档：围绕旧默认 238（68,68,68）的邻近深色格 + 三个深色立方格。
_SEL_256_DARK = [_x256(n) for n in (88, 235, 236, 237, 239, 240, 17, 54, 23)]
#: 浅色主题 256：邻近浅灰 249 的亮格 + 三个浅色立方格。
_SEL_256_LIGHT = [_x256(n) for n in (180, 250, 251, 252, 253, 254, 255, 153, 189, 195)]
#: 16 档：40–47 与 100–107 全收；100 放最前，仅在同分时优先生效。
_SEL_16 = [_c16(n) for n in (43, 107, 47, 44, 46, 45, 100, 42, 41, 40,
                             101, 102, 103, 104, 105, 106)]

_SEL_CANDIDATES = {
    ("dark", "truecolor"): _SEL_TC_DARK,
    ("light", "truecolor"): _SEL_TC_LIGHT,
    ("dark", "256"): _SEL_256_DARK,
    ("light", "256"): _SEL_256_LIGHT,
    ("dark", "16"): _SEL_16,
    ("light", "16"): _SEL_16,
    # [2026-11-10 渲染接线] 高对比度是黑底，选中候选复用 dark 一套。
    ("high-contrast", "truecolor"): _SEL_TC_DARK,
    ("high-contrast", "256"): _SEL_256_DARK,
    ("high-contrast", "16"): _SEL_16,
}

#: (level, theme, 前景 RGB 集合, 原背景片段集合) -> (sgr, 最差对比度, 降级)
_SEL_BG_CACHE = {}

#: [2026-11-10 签字版 C6] 选中底的名义下限：带内最差前景对比度低于它即
#: ``degraded=True``。**不是**「达不到就换色」的门槛 —— 底色仍取最高分者，
#: 但必须把「都不够」报出来（light 四候选最高仅 2.66，屏幕上要能看见降级）。
SEL_MIN_CONTRAST = 3.0

#: 已提示过的 (主题, 档位, 分数)，避免拖选时每帧刷同一条降级提示。
_SEL_DEGRADED_SEEN = set()


def _sel_candidates(lv):
    name = U.theme_name()
    key = (name, lv)
    cands = _SEL_CANDIDATES.get(key)
    if cands is None:
        # [2026-11-10 底色主题化] 未登记主题不再按明暗猜池：猜出来的池会
        # 以「正常运行」的姿态跑错配色。主题池必须显式登记（dark / light /
        # high-contrast 三套已在 _SEL_CANDIDATES 中）。
        raise KeyError("未登记选中底候选池：theme=%r level=%r" % (name, lv))
    return cands


def _scan_band(line, c0, c1):
    """扫描一行 [c0, c1] 显示列：返回 (前景 RGB 集合, 首个/末个原背景片段)。"""
    fgs, fg_code, bg_code = set(), "", ""
    start_bg = end_bg = None
    seen, col, i, n = 0, 1, 0, len(line)
    default_fg = _role_rgb("text", lv=R.level())
    while i < n:
        seq = U.match_seq(line, i)
        if seq:
            sq = seq
            if sq.startswith("\x1b[") and sq.endswith("m"):
                params = sq[2:-1]
                fc = _fg_from_sgr(params)
                if fc is not None:
                    fg_code = fc
                bc = _bg_from_sgr(params)
                if bc is not None:
                    bg_code = bc
            i += len(seq)
            continue
        ch = line[i]
        w = _dw(ch) or 1
        end = col + w - 1
        if end >= c0 and col <= c1:
            if seen == 0:
                start_bg = bg_code
            end_bg = bg_code
            seen += 1
            rgb = _code_rgb(fg_code) or default_fg
            if rgb:
                fgs.add(rgb)
        col = end + 1
        i += 1
    return fgs, start_bg, end_bg


def _pick_sel_bg(fgs, bgs, lv):
    """在候选里挑「带内最差前景对比度最高」的底；结果缓存。

    返回 ``(sel_bg_sgr, min_score, degraded)``：

    * ``min_score`` 是**实际算出来的**带内最低对比度，不是阈值；
    * ``min_score < SEL_MIN_CONTRAST`` 时 ``degraded=True``，调用方负责输出
      ``tui.sel.degraded``。不许把「都不够」静默当成成功：light 四个候选
      最高只有 2.66，屏幕上必须能看出这是降级态。
    """
    key = (lv, U.theme_name(), frozenset(fgs), frozenset(bgs))
    hit = _SEL_BG_CACHE.get(key)
    if hit is not None:
        return hit
    banned = set(fgs)
    for code in bgs:
        rgb = _code_rgb(code)
        if rgb:
            banned.add(rgb)
    canvas = _role_rgb("canvas", bg=True, lv=lv)
    if canvas:
        banned.add(canvas)
    fallback = R.bg_seq("selection")
    best_sgr = fallback
    best_score = -1.0
    default_fg = _role_rgb("text", lv=lv) or (255, 255, 255)

    def _score(rgb):
        return (min(_contrast(rgb, f) for f in fgs) if fgs
                else _contrast(rgb, default_fg))

    for rgb, sgr in _sel_candidates(lv):
        if rgb in banned:
            continue
        score = _score(rgb)
        if score > best_score + 1e-9:
            best_sgr, best_score = sgr, score
    if best_score < 0:
        # 全部候选被禁：兜底底也必须报**真实**分数，不用 -1 冒充测量值。
        frgb = _code_rgb(_bg_from_sgr(fallback[2:-1])) if fallback else None
        best_score = _score(frgb) if frgb else 0.0
    if len(_SEL_BG_CACHE) > 256:          # 极端聊天记录下防止无界增长
        _SEL_BG_CACHE.clear()
    hit = (best_sgr, best_score, best_score + 1e-9 < SEL_MIN_CONTRAST)
    _SEL_BG_CACHE[key] = hit
    return hit


def _sel_bg_decision(segments):
    """整条选区的挑底决定：``(sgr, min_score, degraded)``（空选区返回空串）。"""
    lv = R.level()
    if lv == "none":
        return "", 0.0, False
    fgs, bgs = set(), set()
    for line, c0, c1 in segments:
        f, b0, b1 = _scan_band(line, c0, c1)
        fgs |= f
        if b0 is not None:
            bgs.add(b0)
        if b1 is not None:
            bgs.add(b1)
    return _pick_sel_bg(fgs, bgs, lv)


def _note_sel_degraded(st, score, degraded):
    """把「选中底不达标」变成可见状态：写一条 toast，不覆盖应用层提示。"""
    if not degraded or st is None:
        return
    try:
        key = (U.theme_name(), R.level(), round(float(score), 2))
        if key in _SEL_DEGRADED_SEEN:
            return
        if time.time() < float(getattr(st, "toast_until", 0) or 0):
            return
        if len(_SEL_DEGRADED_SEEN) > 32:
            _SEL_DEGRADED_SEEN.clear()
        _SEL_DEGRADED_SEEN.add(key)
        st.toast = t("tui.sel.degraded", score="%.2f" % score,
                     floor="%.1f" % SEL_MIN_CONTRAST)
        st.toast_until = time.time() + 6.0
    except (AttributeError, TypeError, ValueError):
        pass


def _sel_bg_for_segments(segments):
    """整条选区共用同一个底：把所有选中行（列区间）的带内前景合并后再挑。"""
    return _sel_bg_decision(segments)[0]


def _sel_at_cols(line, c0, c1, sel_bg=None):
    """保留原 ANSI，只给显示列 [c0, c1] 压选中背景。

    [2026-11-08 方向回退·用户定死「文字颜色选中和不选中要一样，只有背景变」]
    有颜色档下选中带内**只下发背景**：前景一个字节都不改，也不使用反显
    （``\\x1b[7m`` 会把前景/背景互换，等于改了文字颜色）。

    [2026-11-08 选中底自适应] 底色不再固定取 ``selection`` 角色：由
    ``_sel_bg_for_segments`` 按档位候选 + 带内前景对比度挑选。16 色档原先
    固定 100，与 90 前景同 RGB 时选中后字消失，就是这次要修的成因。

    区间内遇到 reset 或别的背景指令时补回选中底色，区间结束再把该行原本
    生效的背景还回去（跨代码块、部分选中都不丢底色）。

    [2026-11-08 无色档（写明的例外）] ``NO_COLOR`` / ``TERM=dumb`` / 非
    TTY 下没有任何背景可用。此时语义色也已全部关闭，不存在「改坏文字颜色」
    的问题，反显是唯一还能标记选区的纯终端手段，因此退回 ``_rev_at_cols``。
    有颜色档绝不走这条分支。
    """
    if sel_bg is None:
        sel_bg = _sel_bg_for_segments([(line, c0, c1)])
    if not sel_bg:
        return _rev_at_cols(line, c0, c1)
    out, col, i, n = [], 1, 0, len(line)
    started = closed = False
    bg_code = None
    while i < n:
        seq = U.match_seq(line, i)
        if seq:
            sq = seq
            out.append(sq)
            if sq.startswith("\x1b[") and sq.endswith("m"):
                code = _bg_from_sgr(sq[2:-1])
                if code is not None:
                    bg_code = code
                    if started and not closed:
                        out.append(sel_bg)
            i += len(seq)
            continue
        ch = line[i]
        w = _dw(ch) or 1
        end = col + w - 1
        if not started and end >= c0:
            out.append(sel_bg)
            started = True
        out.append(ch)
        if started and not closed and end >= c1:
            out.append(_restore_bg(bg_code))
            closed = True
        col = end + 1
        i += 1
    if started and not closed:
        out.append(_restore_bg(bg_code))
    return "".join(out)


def apply_selection(frame, st, x_max=None):
    """把鼠标拖选高亮叠加到帧上（只压背景，不改文字宽度/前景）。

    [2026-10-21 用户反馈「长按选字还是一整个画面」] 以前中间行/末行的高亮
    右边界是 10**6——只要侧栏与正文同屏行，整行（含分隔线与侧栏）一起反显。
    现在 x_max 给出主画面内容区右缘（显示列），高亮一律不越过它：
    主画面 / 侧栏 / 底部输入框三个区域互不干扰（对齐 opencode 的 pane-aware）。
    """
    sel = getattr(st, "selection", None)
    if not sel:
        return frame
    try:
        y0, y1 = int(sel.get("y0") or 0), int(sel.get("y1") or 0)
        x0, x1 = int(sel.get("x0") or 0), int(sel.get("x1") or 0)
    except (TypeError, ValueError):
        return frame
    if y1 < y0 or (y1 == y0 and x1 < x0):
        y0, y1, x0, x1 = y1, y0, x1, x0
    if y0 <= 0 or y1 <= 0:
        return frame
    if x_max is not None:
        x1 = min(x1, int(x_max))
        if x0 > x1:
            x0, x1 = x1, x0
    # [2026-11-08 选中底自适应] 一次选区共用同一个底：先收集所有要压底的
    # 行与列区间，用合并后的带内前景集合挑一次底色，再逐行下发。
    # 不这样做的话，跨行选区每行都按自己的前景挑色，一条选区会出现好几种底色。
    segments = []
    for y in range(y0, y1 + 1):
        i = y - 1
        if not (0 <= i < len(frame)):
            continue
        a, b = (x0, x1) if y0 == y1 or y == y0 or y == y1 else (1, 10 ** 6)
        if y == y0:
            a = x0
        else:
            a = 1
        if y == y1:
            b = x1
        else:
            b = x1 if y1 == y0 else (x_max if x_max is not None else 10 ** 6)
        si, ei = _col_bounds(U.plain(frame[i]), a, b)
        if si < ei:
            segments.append((i, frame[i], a, b))
    if not segments:
        return frame
    sel_bg, sel_score, sel_degraded = _sel_bg_decision(
        [(ln, a, b) for _i, ln, a, b in segments])
    _note_sel_degraded(st, sel_score, sel_degraded)
    for i, ln, a, b in segments:
        # [2026-11-07 修] 选中只改背景，逐字保留前景；无色档走单色反显。
        frame[i] = _sel_at_cols(ln, a, b, sel_bg=sel_bg)
    return frame


def _expand_graphics(line):
    """帧出口最后一步：零宽哨兵 → 真协议序列。

    [2026-11-09 R136.67] 布局阶段（裁剪/补齐/OSC8 配平）只看哨兵，此时
    全部完成，展开图形不再影响列宽、换行、命中矩形与复制文本。延迟导入
    避免核心渲染模块在启动时就拉起整包 graphics。
    """
    if not line or "\x1b[91;" not in line:
        return line
    try:
        from ..render.graphics.frame import expand
    except Exception:                       # noqa: BLE001 - 缺模块时保留哨兵(合法SGR)
        return line
    return expand(line)


def render_frame(st, cols=100, rows=30):
    """对外入口：内部按 40×12 下限排版，输出按真实尺寸裁剪。

    [2026-10-20 探索发现] 小于 40×12 的终端里直接按真实尺寸排版会让布局函数
    算出负宽甚至除零，所以内部一律按下限排版，最后再裁到真实尺寸。
    """
    real_cols, real_rows = int(cols), int(rows)
    # [2026-11-09 修·窄终端表格] 内部按下限排版、对外裁剪；把真实列数交给
    # 正文渲染层（tui_msgview），助手正文里的表格才能按真实宽度降级，
    # 而不是按 40 列排完再被从右边拦腰裁掉（用户报的「表格没渲染/乱码」）。
    st.frame_cols = real_cols
    frame = _render_frame_inner(st, max(40, real_cols), max(12, real_rows))
    # [2026-10-21] 帧级兜底：残留控制字符（\r / \t / C0）会破坏终端光标位置
    frame = [_clean_frame_line(ln) for ln in frame]
    # [2026-10-25 安全审计] 出口白名单：外来 CSI/OSC（清屏/藏光标/写剪贴板）
    # 不得进终端；自身配色走 SGR，不受影响。
    frame = [_strip_foreign_esc(ln) for ln in frame]
    # [2026-10-16 修] 原来只在 real_cols < 40 时裁剪。真实终端比 size()
    # 报的窄时（异常回退 100x30 / resize 后快照过期），超宽行会被终端
    # 软换行，侧栏整块折到下一行行首，视觉上塌成单字。改无条件裁剪：
    # _crop_cols 对不超宽行是恒等变换（_dw(ln) <= width 直接早退）。
    frame = [_crop_cols(ln, real_cols) for ln in frame]
    # [2026-10-26 修·用户反馈「终端颜色修改后背景不一样」] 每行必须铺满**真实列宽**：
    # Terminal.draw 每行先 \x1b[2K 擦到终端默认底色再写内容；行只要短一列，
    # 那一列露出的就是终端自己的背景色。用户换了终端配色后，这些缝和画布色
    # 对不上，看起来就是「有的地方背景不一样」。这里统一按 canvas 底补满。
    _pad = _fill_seq("canvas")
    _padded = []
    for ln in frame:
        _need = real_cols - _dw(ln)
        if _need > 0:
            ln = (ln + _pad + " " * _need + "\x1b[0m") if _pad \
                else (ln + " " * _need)
        _padded.append(ln)
    frame = _padded
    # [2026-10-31 用户反馈「整屏横虚线」] 裁剪可能把 OSC 8 的闭合序列切掉：
    # 落单的「开」会让终端之后写的每个字符都带链接态，Windows Terminal 会给
    # 链接画下划线 —— 表现就是整屏每行底下多一条横线。帧末再配一次，
    # 只放行「开+闭都在本行」的链接，落单的整段删掉。
    frame = [balance_osc8(ln) for ln in frame]
    # [2026-10-25 审计·用户反馈「回看时底部/输入框消失」] 内部按 ≥12 行排版，
    # 真实终端更矮时以前的 `frame[:real_rows]` 从**头部**裁，把底部锚定的
    # composer + footer 整段切掉（rows=11 丢 footer，rows≤10 连状态行一起丢）。
    # 改为保尾裁剪：牺牲顶部对话行，保证输入框与 footer 永远在屏内。
    if len(frame) > real_rows:
        frame = frame[-max(1, real_rows):]
    # [2026-11-09 R136.67] 图形哨兵展开放在最后：行数/裁剪/补齐都已定型，
    # 展开出来的 APC/OSC1337/DCS 不再参与任何布局计算。
    frame = [_expand_graphics(ln) for ln in frame]
    return frame


def _rf_setup(st, cols=100, rows=30):
    """布局预计算：一帧所需的所有尺寸、开关与对话框标志。

    [2026-10-20] 内部一律按 40×12 的下限排版：小于这个尺寸时布局函数会算出
    负宽/除零。真正按真实尺寸裁剪在对外入口 `render_frame` 里做。
    """
    cols = max(40, int(cols))
    rows = max(12, int(rows))
    use_side = _use_side(st, cols)
    side_w = _sidebar_width(cols) if use_side else 0
    bc = body_cols(st, cols)
    w = content_width(bc)
    m = _margin(bc, w)
    dlg = st.dialog
    comp = composer_layout(st, bc)
    ask_rows, _ask_spans, _ask_btn = (
        ask_panel(st, w) if getattr(st, "ask", None) else ([], [], 0))
    plan_rows, _plan_spans, _plan_btn = (
        plan_panel(st, w) if getattr(st, "plan_pending", None) else ([], [], 0))
    exec_rows = []
    if (getattr(st, "plan_mode", None)
            and not getattr(st, "plan_pending", None)):
        exec_rows += plan_progress_panel(st, w)
    if getattr(st, "goal_active", None):
        exec_rows += goal_progress_panel(st, w)
    # [2026-10-21] 设置中心（slash）不再走"贴输入框上方"的内联列表：
    # 实测 34 条只露 17 条、没有边框/计数/提示，看着像半成品。改成和
    # 命令/会话/帮助同一套整屏框（筛选行 + n/N + 提示行）。
    # [2026-10-21 用户反馈「输入/ 用输入框上方弹出候选」] commands 不再走
    # 全屏框，和 palette 一样内联贴在 composer 上方（opencode 同款）。
    is_palette = bool(dlg and dlg.get("kind") in ("palette", "commands"))
    is_box = _is_box_kind(dlg)
    return (cols, rows, use_side, side_w, bc, w, m, dlg, comp,
            ask_rows, plan_rows, exec_rows, is_palette, is_box)


def _rf_compute_view(st, cols, rows, dlg, w, conv_h,
                     is_palette, is_box, ask_rows, plan_rows, exec_rows):
    """根据当前 state 计算正文视窗 `view`（首页/对话窗/对话框浮层各行）。"""
    if not st.msgs and not ask_rows and not plan_rows and not exec_rows:
        geo = _home_geometry(st, cols, rows)
        view = [""] * geo["top"] + geo["lines"]
        total = rows - 1
        view = view[:total] + [""] * max(0, total - len(view))
        if is_box:
            # 首页无对话时浮层盖在字标/输入框上方，几何一致
            view = overlay_dialog(view, dlg, w)
    elif not st.msgs:
        # 等待回答时不用首页版式：底部提问面板 + 输入框
        view = [""] * conv_h
        if is_box:
            view = overlay_dialog(view, dlg, w)
    elif is_palette and not is_box:
        # 命令面板/斜杠菜单：对话照常显示，菜单贴在输入框正上方（opencode 同款）
        view, _top = conversation_window(st, w, conv_h)
        n = max(2, min(len(dlg.get("items") or []),
                       max(2, conv_h - 4)))   # 留 4 行上下文，别让菜单盖满整屏
        if dlg.get("kind") == "commands":
            n = min(n, 10)                    # opencode 命令面板固定露 10 条
        view[-n:] = [_fill_bg(_x, "elevated", w)
                     for _x in palette_lines(dlg, w, n)]
    elif is_box:
        # 设置中心：居中面板（覆盖对话中部，上下文仍可见）
        view, _top = conversation_window(st, w, conv_h)
        view = overlay_dialog(view, dlg, w)
    else:
        view, _top = conversation_window(st, w, conv_h)
    return view


def _rf_compute_left_rows(st, bc, comp, dlg, w, view,
                          ask_rows, plan_rows, exec_rows):
    """把正文视窗、执行/计划/提问卡片、输入框合成为左侧行列表。"""
    if not st.msgs and not ask_rows and not plan_rows and not exec_rows:
        left_rows = list(view)
    else:
        if dlg and dlg.get("kind") == "palette":
            comp_rows = composer_lines(
                st, bc, comp,
                text_override="/" + str(dlg.get("filter") or ""))
        else:
            comp_rows = composer_lines(st, bc, comp, with_buttons=True)
        # [2026-10-22 层次感] 执行/计划/提问面板是"浮在正文上的卡片"：
        # 统一铺 surface 底（比正文 canvas 亮一层），与下方输入框同层。
        _cards = ([_fill_bg(_x, "surface", w) for _x in exec_rows]
                  + [_fill_bg(_x, "surface", w) for _x in plan_rows]
                  + [_fill_bg(_x, "surface", w) for _x in ask_rows])
        left_rows = list(view) + _cards + list(comp_rows)
    return left_rows


def _rf_prepare_side(st, rows, use_side, side_w):
    """准备右侧栏行（含 sidebar_top 滚动钳制）；无侧栏时返回等长的空行。"""
    if use_side:
        # [2026-10-21] 右侧栏内容溢出时按 sidebar_top 滚动；先钳制到合法区间
        # （内容变短时自动归零，避免残留越界偏移）。
        _max_top = sidebar_max_top(st, side_w, rows - 1)
        st.sidebar_top = max(0, min(int(st.sidebar_top or 0), _max_top))
        side = sidebar_lines(st, side_w, rows - 1, st.sidebar_top)
    else:
        side = [""] * (rows - 1)
    return use_side, side_w, side


def _rf_assemble(st, left_rows, rows, m, w, bc, use_side, side_w, side):
    """把左侧行与侧栏按分隔带合成整帧（不含 footer/选择/弹窗叠加）。"""
    frame = []
    for i, ln in enumerate(left_rows[:rows - 1]):
        left = " " * m + _fit(ln, w)
        left += " " * max(0, bc - _dw(left))
        # [2026-10-22] 平面分层：正文区铺 canvas 底，侧栏抬一层 surface，
        # 中间 7 列分隔带留在 canvas 上 —— 不画边框也能看出"两块"。
        left = _fill_bg(left, "canvas", bc)
        if use_side:
            # [2026-10-21 用户反馈] 侧栏和正文原来只隔「空格+一条暗线」，
            # 实测看成一整片（"左右没有分开"），而且整行复制时侧栏跟着抄进
            # 剪贴板。改成两侧各 3 格空地 + 提亮的分隔线（text.dim 而不是
            # text.faint），边界一眼看得见；配合 body_cols 里让出的 7 列。
            # [2026-10-22 层次感] 正文(canvas) 与侧栏(surface) 之间再压一条
            # sunken 凹槽带 + 细竖线：三块底色形成"底-槽-面"的纵深。
            # [2026-10-22] 展开态在分隔带中段放一个 ›，点它收起侧栏。
            _gap = "   " + _box_v() + "   "
            _mid = max(0, (rows - 2) // 2)
            if abs(int(i) - _mid) <= 1:
                _gap = "   " + U.style("\u203a", "text") + "   "
            frame.append(left + _p(_gap, "text.dim", bg="sunken")
                         + _fill_bg(side[i], "surface", side_w))
        else:
            frame.append(left)
    return frame


def _render_frame_inner(st, cols=100, rows=30):
    """一帧 = 对话/欢迎/面板列表 + composer（含状态行）+ footer（无 header）。

    布局预计算见 `_rf_setup`；正文视窗/左侧行合成/侧栏准备/整帧合成分别
    下沉到 `_rf_compute_view` / `_rf_compute_left_rows` / `_rf_prepare_side`
    / `_rf_assemble`。
    """
    # [2026-11-10 渲染接线] 先把调色板令牌绑定到 ui_spec 的真实取色表，
    # 再进入排版；关闭接线时这里回落旧主题（字节可复现旧输出）。
    _bind.bind_theme(getattr(st, "theme", None) or "dark")
    (cols, rows, use_side, side_w, bc, w, m, dlg, comp,
     ask_rows, plan_rows, exec_rows, is_palette, is_box) = _rf_setup(st, cols, rows)
    if dlg and not is_palette and not is_box:
        # 列表/网格/设置：整屏对话框（浮层放不下那么多条目）
        area_h = rows - 1
        frame = _dialog_lines(dlg, cols, area_h)
        frame.append(_fill_bg(footer_line(st, cols), "sunken", cols))
        # [2026-10-24] 整屏对话框上也要能盖一层顶层小弹窗（设置项的选择浮层）
        frame = popup_lines(frame, st, cols, rows)
        return frame[:rows]
    conv_h = max(1, rows - composer_block_h(st, comp) - len(ask_rows)
                 - len(plan_rows) - len(exec_rows) - 1)
    view = _rf_compute_view(st, cols, rows, dlg, w, conv_h,
                            is_palette, is_box, ask_rows, plan_rows, exec_rows)
    left_rows = _rf_compute_left_rows(st, bc, comp, dlg, w, view,
                                      ask_rows, plan_rows, exec_rows)
    # [2026-10-25 审计·用户反馈「输入框消失」] 行预算硬约束：底部优先。
    # conv_h 被 `max(1, …)` 顶住时（rows 小 + ask/plan/goal 同时在场）会溢出，
    # 而下面的 `left_rows[:rows-1]` 是**从尾部**静默裁 —— 被裁掉的正好是
    # composer 状态行，footer 因为在循环之后 append 反而幸存。
    # 这里改成从头部让位：先牺牲对话正文，再牺牲卡片顶部，保证输入框完整。
    _budget = max(1, rows - 1)
    if len(left_rows) > _budget:
        left_rows = left_rows[len(left_rows) - _budget:]
    use_side, side_w, side = _rf_prepare_side(st, rows, use_side, side_w)
    frame = _rf_assemble(st, left_rows, rows, m, w, bc, use_side, side_w, side)
    # [2026-10-22 用户要求] footer 右端常驻侧栏开关：全屏窗口到不了
    # SIDEBAR_AUTO_MIN_COLS(160) 时侧栏不会自动出现，以前只能靠快捷键。
    frame.append(_rail_footer_line(st, cols, bool(getattr(st, "sidebar", False))))
    frame = apply_selection(frame, st, x_max=bc)
    frame = popup_lines(frame, st, cols, rows)
    frame = apply_toast(frame, st)
    return frame[:rows]

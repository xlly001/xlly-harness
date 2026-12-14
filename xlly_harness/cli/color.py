"""真彩色渐变配色系统：把 TUI 从黑白电视变彩电。

提供：
  - 真彩色 (24bit) 与 256 色自动降级
  - 前景/背景色
  - 颜色插值 (lerp) 与多段渐变
  - 文字逐字渐变、条形渐变
  - 预设色标 colormap (heat/cool/viridis/rainbow/sunset/ocean/forest)
  - 多色主题

用法：
  from .color import col, gradient_text, gradient_bar, cmap
"""

import os
import sys


def truecolor():
    """是否真彩。

    [CLI 输出规范 v1] 能力判定收敛到 cli/ui_spec 单一事实源：本模块此前
    自己实现一套（COLORTERM/NO_COLOR/TERM/isatty），与 ui_spec 的
    XLLY_CLI_COLOR 档位互不感知 —— 用户设 `XLLY_CLI_COLOR=never` 时
    思考框渐变仍会发光。现在一律问 ui_spec。
    """
    try:
        from .ui_spec import truecolor as _tc
        return _tc()
    except Exception:
        return os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit")


def enabled():
    """是否允许颜色：委托 ui_spec.level()（带完整优先级与色深降级）。"""
    try:
        from .ui_spec import enabled as _en
        return _en()
    except Exception:
        if os.environ.get("XLLY_FORCE_COLOR"):
            return True
        if os.environ.get("NO_COLOR") or os.environ.get("XLLY_NO_COLOR"):
            return False
        if os.environ.get("TERM", "") == "dumb":
            return False
        try:
            return bool(sys.stdout.isatty())
        except Exception:
            return True


_RST = "\033[0m"


def _rgb2xterm(r, g, b):
    """24bit RGB -> 256 色 xterm 索引（含灰阶）。"""
    # 灰阶检测
    if abs(r - g) < 8 and abs(g - b) < 8 and abs(r - b) < 8:
        if r < 8:
            return 16
        if r > 248:
            return 231
        return 232 + int((r - 8) / 247 * 23)
    # 6x6x6 色立方
    def q(v):
        return 0 if v < 48 else (5 if v > 248 else int((v - 35) / 40))
    return 16 + 36 * q(r) + 6 * q(g) + q(b)


def fg(rgb):
    """RGB 元组 -> 前景色 ANSI。不启用时返回空串。"""
    if not enabled():
        return ""
    r, g, b = rgb
    if truecolor():
        return f"\033[38;2;{r};{g};{b}m"
    return f"\033[38;5;{_rgb2xterm(r, g, b)}m"


def bg(rgb):
    """RGB 元组 -> 背景色 ANSI。"""
    if not enabled():
        return ""
    r, g, b = rgb
    if truecolor():
        return f"\033[48;2;{r};{g};{b}m"
    return f"\033[48;5;{_rgb2xterm(r, g, b)}m"


def reset():
    return _RST if enabled() else ""


def col(*args):
    """col(r,g,b) 或 col((r,g,b)) 或 col('#ff8800') -> 前景 ANSI。"""
    return fg(hex2rgb(args[0]) if len(args) == 1 and isinstance(args[0], str)
              else (args[0] if len(args) == 1 else args))


def bgcol(*args):
    return bg(hex2rgb(args[0]) if len(args) == 1 and isinstance(args[0], str)
              else (args[0] if len(args) == 1 else args))


def hex2rgb(h):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def lerp(a, b, t):
    """两个 RGB 之间线性插值。"""
    t = max(0.0, min(1.0, t))
    return (int(a[0] + (b[0] - a[0]) * t),
            int(a[1] + (b[1] - a[1]) * t),
            int(a[2] + (b[2] - a[2]) * t))


def multi_lerp(stops, t):
    """多段色标插值：stops 是 [(pos, rgb), ...]，t∈[0,1]。"""
    if not stops:
        return (255, 255, 255)
    if t <= stops[0][0]:
        return stops[0][1]
    if t >= stops[-1][0]:
        return stops[-1][1]
    for i in range(len(stops) - 1):
        p0, c0 = stops[i]
        p1, c1 = stops[i + 1]
        if p0 <= t <= p1:
            local = (t - p0) / (p1 - p0) if p1 > p0 else 0
            return lerp(c0, c1, local)
    return stops[-1][1]


# ── 预设色标 ───────────────────────────────
CMAPS = {
    "heat":    [(0, (30, 60, 160)), (0.35, (40, 170, 180)),
                (0.65, (240, 200, 60)), (1, (220, 50, 40))],
    "cool":    [(0, (20, 40, 120)), (0.5, (60, 190, 220)), (1, (150, 230, 255))],
    "viridis": [(0, (68, 1, 84)), (0.25, (59, 82, 139)),
                (0.5, (33, 145, 140)), (0.75, (94, 201, 98)),
                (1, (253, 231, 37))],
    "rainbow": [(0, (255, 0, 0)), (0.17, (255, 165, 0)), (0.33, (255, 255, 0)),
                (0.5, (0, 200, 0)), (0.67, (0, 170, 255)), (0.83, (75, 0, 200)),
                (1, (200, 0, 230))],
    "sunset":  [(0, (40, 20, 90)), (0.4, (200, 60, 120)),
                (0.7, (250, 140, 60)), (1, (255, 225, 130))],
    "ocean":   [(0, (10, 25, 70)), (0.5, (30, 120, 180)), (1, (130, 225, 235))],
    "forest":  [(0, (20, 50, 30)), (0.5, (60, 150, 80)), (1, (180, 230, 120))],
    "fire":    [(0, (60, 0, 0)), (0.5, (230, 80, 0)), (1, (255, 240, 120))],
    "ice":     [(0, (30, 40, 90)), (0.5, (90, 180, 230)), (1, (230, 250, 255))],
    "candy":   [(0, (255, 90, 160)), (0.5, (160, 120, 255)), (1, (90, 220, 255))],
}


def cmap(name, t):
    """按色标取色，返回 RGB。"""
    stops = CMAPS.get(name, CMAPS["heat"])
    return multi_lerp(stops, t)


def cmap_one(name, t):
    """按色标取色，返回前景 ANSI。"""
    return fg(cmap(name, t))


# ── 渐变文字 / 条 ──────────────────────────
# [2026-10-16 修] 渐变**按段量化**（原来每个字符各发一次前景色、整条只在末尾 reset 一次）。
#
# 为什么改：实测 `section` 的渐变条 `开色=103 / 闭色=3` —— 视觉上等价（行尾有硬重置、
# 不漏色），但把转义序列按字符逐个发：窄终端滚屏有肉眼可见的顿，而且「开 != 闭」
# 让颜色闭合的单测（tests/color_block_test.py）一直是红的；那套件当时没进回归，
# 所以红了好久没人看见（见 HANDOFF §64.6 / §71）。
#
# 现在：一个色段内的字符共用一条色码，**段末补 reset** -> 开色数 = 闭色数 = 段数，
# 颜色仍是同一色标的采样（6 段与逐字符，人眼分不出）。
# 代价提示：段末的 reset 会清掉**外层**的粗体等属性 —— 要样式叠加就把 bold 传进来
# （并进同一条序列，见 _bold_color_seq）。
GRAD_SEGMENTS = 6


def _seg_spans(total, t0=0.0, t1=1.0, segs=GRAD_SEGMENTS):
    """把 total 个字符切成 ≤segs 段，返回 [(采样 t, 起始下标, 字符数)]。

    余数分给靠前的段，保证各段字符数之和**精确等于** total（可见宽度绝不能变）。
    t 在各段**中点**采样，色标区间按 t0..t1 线性铺开（与逐字符版一一对应）。
    """
    total = int(total)
    if total <= 0:
        return []
    n = max(1, min(int(segs), total))
    out = []
    pos = 0
    for s in range(n):
        c = total // n + (1 if s < total % n else 0)
        if c <= 0:
            continue
        mid = (s + 0.5) / n
        out.append((t0 + (t1 - t0) * mid, pos, c))
        pos += c
    return out


def _bold_color_seq(rgb_seq):
    """把前景色序列并成「粗体 + 该色」的**单条**序列；空串返回空串。

    为什么必须并成一条：每段末尾都要补 reset（否则开 != 闭），而 reset 会把
    **外层**的 BOLD 一起清掉 —— 若每段分别发一条 BOLD、一条色码，就成了 2 开 1 闭。
    ANSI 允许把属性与颜色写进同一条序列（\033[1;38;2;r;g;bm），于是每段恰好 1 开 1 闭，
    且**每一段都是粗体**（实测：只在开头发一次 BOLD，会出现「只有第一段是粗体」）。
    颜色不可用时返回空串 —— 与 fg() 一致，不往无颜色终端里塞转义。
    """
    if not rgb_seq:
        return ""
    if rgb_seq.startswith("\033[") and rgb_seq.endswith("m"):
        return "\033[1;" + rgb_seq[2:]
    return rgb_seq


def _paint(text, get_rgb, t0=0.0, t1=1.0, segs=GRAD_SEGMENTS, bold=False):
    """按段上色：每段 [粗体+]色码 + 段内字符 + reset（开 = 闭）。"""
    out = []
    for t, st, c in _seg_spans(len(text), t0, t1, segs):
        seq = fg(get_rgb(t))
        if bold:
            seq = _bold_color_seq(seq)
        if seq:
            out.append(seq + text[st:st + c] + _RST)
        else:
            out.append(text[st:st + c])
    return "".join(out)


def gradient_text(text, c1, c2, t0=0.0, t1=1.0, segs=GRAD_SEGMENTS, bold=False):
    """从 c1 渐变到 c2 的文字。c 可为 RGB 元组或 '#hex'（按段上色，开 = 闭）。"""
    if isinstance(c1, str):
        c1 = hex2rgb(c1)
    if isinstance(c2, str):
        c2 = hex2rgb(c2)
    if not enabled() or not text:
        return text
    return _paint(text, lambda t: lerp(c1, c2, t), t0, t1, segs, bold)


def gradient_text_stops(text, stops, t0=0.0, t1=1.0, segs=GRAD_SEGMENTS, bold=False):
    """多段色标渐变文字。stops 为 [(pos,rgb)] 或 cmap 名字符串。"""
    if isinstance(stops, str):
        smap = stops

        def get(t):
            return cmap(smap, t)
    else:
        def get(t):
            return multi_lerp(stops, t)
    if not enabled() or not text:
        return text
    return _paint(text, get, t0, t1, segs, bold)


def gradient_bar(width, c1, c2, char="█", t0=0.0, t1=1.0, segs=GRAD_SEGMENTS):
    """渐变实心条（t0/t1 指定色标上的区间，默认整条 0..1）。"""
    if isinstance(c1, str):
        c1 = hex2rgb(c1)
    if isinstance(c2, str):
        c2 = hex2rgb(c2)
    if not enabled() or width <= 0:
        return char * max(0, width)
    out = []
    for t, _st, c in _seg_spans(width, t0, t1, segs):
        out.append(fg(lerp(c1, c2, t)) + char * c + _RST)
    return "".join(out)


def gradient_bar_cmap(width, name, char="█", t0=0.0, t1=1.0, segs=GRAD_SEGMENTS):
    """按色标渐变条（t0/t1 指定色标上的区间，默认整条 0..1）。"""
    if not enabled() or width <= 0:
        return char * max(0, width)
    out = []
    for t, _st, c in _seg_spans(width, t0, t1, segs):
        out.append(fg(cmap(name, t)) + char * c + _RST)
    return "".join(out)


# ── 多色主题 ───────────────────────────────
THEMES = {
    "default": {"primary": "#5fc6ff", "success": "#6ede8a", "warn": "#f0b429",
                "error": "#ff5c5c", "accent": "#c792ea", "muted": "#8a9099"},
    "neon":    {"primary": "#00e5ff", "success": "#39ff14", "warn": "#ffea00",
                "error": "#ff1744", "accent": "#ff00e5", "muted": "#7a7a7a"},
    "sunset":  {"primary": "#ff9a56", "success": "#8fd94a", "warn": "#ffb347",
                "error": "#e63946", "accent": "#c44dff", "muted": "#9a8c98"},
    "ocean":   {"primary": "#4fc3f7", "success": "#4dd0a8", "warn": "#ffca6e",
                "error": "#ff6b74", "accent": "#82b1ff", "muted": "#78909c"},
    "mono":    {"primary": "#ffffff", "success": "#d0d0d0", "warn": "#a0a0a0",
                "error": "#ffffff", "accent": "#c0c0c0", "muted": "#707070"},
}

_current_theme = os.environ.get("XLLY_THEME", "default")


def set_theme(name):
    global _current_theme
    if name in THEMES:
        _current_theme = name
        return True
    return False


def theme(name=None):
    t = THEMES.get(name or _current_theme, THEMES["default"])
    return {k: hex2rgb(v) for k, v in t.items()}


def theme_fg(role, name=None):
    """取主题某角色的前景 ANSI。"""
    return fg(theme(name)[role])

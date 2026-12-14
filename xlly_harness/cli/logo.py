
import os
import shutil
import unicodedata
from ..ui import C
from .. import config

LOGOS = {
    "xlly": {
        "art": r"""██╗  ██╗██╗     ██╗     ██╗   ██╗
╚██╗██╔╝██║     ██║     ╚██╗ ██╔╝
 ╚███╔╝ ██║     ██║      ╚████╔╝
 ██╔██╗ ██║     ██║       ╚██╔╝
██╔╝ ██╗███████╗███████╗   ██║
╚═╝  ╚═╝╚══════╝╚══════╝   ╚═╝""",
        "tagline": "by xlly · Termux 命令行助手",
    },
    "whale": {
        "art": r"""       .-~~~-.
     .'  o o  '.
    /     ^     \
   |    \_____/   |
    \   ~~~~~~~  /
     '.        .'
       '--...--'""",
        "tagline": "by xlly · Termux 命令行助手",
    },
    "text": {
        "art": r"""X L L Y
-------""",
        "tagline": "by xlly · Termux 命令行助手",
    },
}

DEFAULT = "xlly"
PREF_FILE = os.path.join(config.ROOT_DIR, "logo.pref")


def _dw(text):
    """显示宽度。"[2026-10-02] 宽度计算收敛：委托 cli.widths 单一事实源。"委托 cli.widths，单一事实源。"""
    from . import widths as _widths
    return _widths.dw(text)

def _tw():
    # [2026-10-02 合并] 底层取宽度改用 cli/widths 单一事实源。
    # min(w, 60) 刻意保留：启动画面限宽 60 列，避免 logo 在超宽终端里被拉扁。
    try:
        from . import widths as _w8
        w = _w8.term_width(60)
    except Exception:
        try:
            from ..utils.os_compat import get_terminal_width
            w = get_terminal_width(60)
        except Exception:
            return 60
    return min(w, 60)


def _center_block(text, width):
    lines = text.split('\n')
    max_w = max(_dw(l) for l in lines)
    left = max(0, (width - max_w) // 2)
    prefix = " " * left
    return "\n".join(prefix + l for l in lines)


def get_preferred():
    try:
        with open(PREF_FILE, "r", encoding="utf-8") as f:
            n = f.read().strip()
            if n in LOGOS:
                return n
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "cli/logo:69")
    return DEFAULT


def set_preferred(name):
    if name not in LOGOS:
        return False
    try:
        with open(PREF_FILE, "w", encoding="utf-8") as f:
            f.write(name)
        return True
    except Exception:
        return False


# ── LOGO 逐行渐变（[2026-09-29 三次升级]）────────────────────
# 原来整块只有一种青色；改为沿色标逐行取色，青 -> 蓝 -> 紫。
# 真彩优先，不支持时降级 256 色；颜色总开关关闭则原样输出。
_LOGO_STOPS = [
    (0.0, (80, 215, 235)),
    (0.5, (140, 160, 255)),
    (1.0, (205, 130, 250)),
]


def _paint(text, stops):
    """给多行文本按行套渐变前景色。返回带转义的文本。"""
    try:
        from ..ui import color_enabled
        if not color_enabled():
            return text
    except Exception:
        return text
    try:
        from .color import multi_lerp, truecolor, _rgb2xterm
    except Exception:
        return text
    lines = text.split("\n")
    n = max(1, len(lines) - 1)
    tc = True
    try:
        tc = bool(truecolor())
    except Exception:
        tc = True
    out = []
    for i, ln in enumerate(lines):
        if not ln.strip():
            out.append(ln)
            continue
        try:
            rgb = multi_lerp(stops, i / float(n))
        except Exception:
            out.append(ln)
            continue
        try:
            col = ("\033[38;2;%d;%d;%dm" % rgb) if tc \
                else ("\033[38;5;%dm" % _rgb2xterm(*rgb))
        except Exception:
            out.append(ln)
            continue
        out.append(col + ln)
    return "\n".join(out) + "\033[0m"


def art_lines(name=None):
    """字标 ASCII 行：去掉整块公共左边距，保留行与行之间的相对缩进。"""
    name = name or get_preferred()
    spec = LOGOS.get(name) or LOGOS[DEFAULT]
    rows = [ln.rstrip() for ln in str(spec.get("art") or "").splitlines()
            if ln.strip()]
    if not rows:
        return [""]
    lead = min(len(ln) - len(ln.lstrip(" ")) for ln in rows)
    return [ln[lead:] for ln in rows]


def render(name=None, version=None):
    if version is None:                       # 版本单一源：默认跟随包版本
        from .. import __version__ as version
    name = name or get_preferred()
    spec = LOGOS.get(name) or LOGOS[DEFAULT]
    art = "\n".join(art_lines(name))
    tagline = spec["tagline"]
    width = _tw()
    centered = _center_block(art, width)
    painted = _paint(centered, _LOGO_STOPS)   # [三次升级] 逐行渐变
    if painted == centered:                   # 渐变不可用则退回单色
        painted = f"{C.CYAN}{centered}{C.RESET}"
    title = f"XLLY v{version}"
    title_left = max(0, (width - _dw(title)) // 2)
    tag_left = max(0, (width - _dw(tagline)) // 2)
    return "\n".join([
        painted,
        "",
        " " * title_left + f"{C.BOLD}{C.MAGENTA}XLLY{C.RESET} {C.DIM}v{version}{C.RESET}",
        " " * tag_left + f"{C.DIM}{tagline}{C.RESET}",
    ])


def list_logos():
    return list(LOGOS.keys())


def preview_all(version=None):
    for n in LOGOS.keys():
        mark = f"{C.GREEN}*{C.RESET}" if n == get_preferred() else " "
        print(f"\n  {mark} {C.BOLD}[{n}]{C.RESET}")
        print(render(n, version))
        print()


def divider(char="-", width=None):
    """分隔线。

    [2026-10-22] 原来 width 写死 44：终端 160 列时只画出 1/4 行，
    看着像断掉。改成 None 时跟随终端宽度（留 2 列边距）。
    """
    if width is None:
        try:
            import shutil
            width = max(20, shutil.get_terminal_size((80, 24)).columns - 2)
        except Exception:                               # noqa: BLE001
            width = 44
    return f"{C.DIM}{char * width}{C.RESET}"

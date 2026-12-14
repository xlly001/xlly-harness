"""动画能力探测与统一配置（PC 端 TUI 适配层）。

[2026-10-02 新增] 为什么要这层：

  1) 字形差异。Braille 帧（⠋⠙⠹）和框线（╭─╮）在 Windows 老 conhost、
     部分 SSH 客户端、非 UTF-8 代码页下会显示成方块或问号。直接照搬
     就是花屏。这里探测一次，不安全就整体回退 ASCII。

  2) 帧率差异。PC 终端（Windows Terminal / iTerm / 原生 Linux）刷新快，
     12.5fps 看着发顿；提到 20fps 更顺。手机 Termux 和 SSH 反而要保守，
     拉高只会耗电、还容易撕裂。

  3) 可关闭。非 TTY（管道/重定向/CI）、XLLY_ANIM=off、NO_COLOR 时一律
     关掉，绝不把控制字符漏进日志。

对外只暴露四个函数：enabled / fps / frames / unicode_ok。
探测结果缓存，进程内只算一次。
"""
from __future__ import annotations

import os
import sys
from ..quiet import note as _qnote

_CACHE = {}

BRAILLE = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"          # 最顺，但需要 UTF-8 字体
BLOCK = "▖▘▝▗"                          # 次选，方块系
ASCII = "|/-\\"                        # 兜底，任何终端都有

# [2026-10-02] 多套动画风格，让 PC 端的观感不再只有「一个转圈」。
# 都用字符串表示，零依赖；按终端字形能力自动筛掉不可用的。
STYLES = {
    "braille": BRAILLE,                  # 经典盲文点阵
    "dots": "⣾⣽⣻⢿⡿⣟⣯⣷",              # 粗点，转起来更明显
    "line": "-\\|/",                     # 极简，最保守
    "wave": "▁▂▃▄▅▆▇█▇▆▅▄▃▂",           # 波形起伏
    "pulse": "·∙•●•∙",                    # 呼吸脉冲
    "arrow": "←↖↑↗→↘↓↙",                # 指针环转
    "bounce": "⠁⠂⠄⠂",                   # 轻弹
}

# 非 UTF-8 终端只能用的安全子集
_ASCII_SAFE = {"line": "-\\|/"}


def _env_flag(name, default=None):
    v = os.environ.get(name)
    if v is None:
        return default
    return v.strip().lower() not in ("0", "off", "false", "no", "")


def unicode_ok() -> bool:
    """能否安全使用 Braille 帧与框线字符。"""
    if "u" in _CACHE:
        return _CACHE["u"]
    ok = True
    try:
        if os.name == "nt":
            # conhost 默认代码页非 UTF-8 时，这些字形会变成方块。
            # 有 UTF-8 代码页或 Windows Terminal 才放行。
            cp = ""
            try:
                cp = (os.environ.get("PYTHONIOENCODING") or "")
            except Exception as _e:
                _qnote(_e, "cli/anim.py:65")
            wt = bool(os.environ.get("WT_SESSION"))          # Windows Terminal
            cp65001 = (os.environ.get("CHCP") == "65001")
            enc = (getattr(sys.stdout, "encoding", "") or "").lower()
            ok = bool(wt or "utf" in enc or cp65001 or "utf" in cp.lower())
        else:
            enc = (getattr(sys.stdout, "encoding", "") or "").lower()
            ok = ("utf" in enc) or (not enc)
    except Exception:
        ok = False
    _CACHE["u"] = ok
    return ok


def frames() -> str:
    """当前可用的动画帧集。"""
    if "f" in _CACHE:
        return _CACHE["f"]
    forced = (os.environ.get("XLLY_ANIM_FRAMES") or "").strip().lower()
    style = (os.environ.get("XLLY_ANIM_STYLE") or "").strip().lower()
    if forced == "ascii":
        f = ASCII
    elif forced == "block":
        f = BLOCK
    elif style:
        f = style_frames(style)
    elif forced:
        f = style_frames(forced)
    else:
        f = style_frames()
    _CACHE["f"] = f
    return f


def style_frames(name: str = None) -> str:
    """取指定风格的帧集；字形不够时自动退回 ASCII。"""
    key = (name or os.environ.get("XLLY_ANIM_STYLE") or "braille").strip().lower()
    if not unicode_ok():
        return _ASCII_SAFE.get(key, ASCII)
    return STYLES.get(key) or STYLES["braille"]


def style_names():
    """可用风格名列表（供配置/文档展示）。"""
    return list(STYLES.keys())


def fps() -> float:
    """动画帧率。PC 求顺滑，手机/SSH 求省电。"""
    if "p" in _CACHE:
        return _CACHE["p"]
    v = None
    env = os.environ.get("XLLY_ANIM_FPS")
    if env:
        try:
            v = float(env)
        except Exception:
            v = None
    if v is None:
        if os.name == "nt":
            v = 20.0
        elif _is_termux():
            v = 12.5
        elif os.environ.get("SSH_CONNECTION"):
            v = 10.0
        else:
            v = 20.0
    v = max(4.0, min(30.0, v))
    _CACHE["p"] = v
    return v


def _is_termux() -> bool:
    try:
        return "com.termux" in (os.environ.get("PREFIX") or "")
    except Exception:
        return False


def enabled(stream=None) -> bool:
    """动画总开关：非 TTY / 显式关闭时返回 False。"""
    if os.environ.get("XLLY_ANIM") is not None:
        if not _env_flag("XLLY_ANIM", True):
            return False
    if os.environ.get("NO_COLOR"):
        return False
    st = stream if stream is not None else sys.stderr
    try:
        return bool(st.isatty())
    except Exception:
        return False


def border_style() -> str:
    """思考框边框风格：unicode 可用就给圆角，否则给 ASCII。"""
    return "unicode" if unicode_ok() else "ascii"

"""三态开关：``XLLY_TERM_GRAPHICS=off|auto|braille``（默认 ``off``）。

契约（硬）：

- ``off``     —— 不进入任何图形分支，现有 TUI 渲染逐字节不变；
- ``auto``    —— 只有环境探测到 Kitty / iTerm2 / Sixel 图形协议时才画；
- ``braille`` —— 忽略探测结果，强制 A 路线（盲文点阵）；
- 空值 / 未知值 —— 一律按 ``off`` 处理（失败安全，绝不因拼错开关而改变输出）。

本模块只读环境变量：不写 stdout、不主动探测终端（DA1 探测不在这里，
也不在主渲染链里调用）。
"""

from __future__ import annotations

import os
from typing import Mapping, Optional

from .caps import Caps, detect

#: 开关的环境变量名（与 INTEGRATION.md G3/G4 一致）。
ENV_KEY = "XLLY_TERM_GRAPHICS"

MODE_OFF = "off"
MODE_AUTO = "auto"
MODE_BRAILLE = "braille"
MODES = (MODE_OFF, MODE_AUTO, MODE_BRAILLE)

#: 默认必须是 off：等用户看完 A/B 样例拍板后再谈改默认。
DEFAULT_MODE = MODE_OFF

#: 降级链尾部的 A 路线后端。
BACKEND_BRAILLE = "braille"

#: B 路线真协议后端（2026-11-09 实做；选择与降级细节在 ``chain.py``）。
BACKEND_KITTY = "kitty"
BACKEND_ITERM2 = "iterm2"
BACKEND_SIXEL = "sixel"


def normalize(value: object) -> str:
    """把任意取值规整成三态之一；未知值回落 ``off``。"""
    text = str(value or "").strip().lower()
    return text if text in MODES else DEFAULT_MODE


def current_mode(env: Optional[Mapping[str, str]] = None) -> str:
    """读当前模式；``env`` 可注入，便于测试与确定性回放。"""
    source = os.environ if env is None else env
    return normalize(source.get(ENV_KEY, DEFAULT_MODE))


def caps(env: Optional[Mapping[str, str]] = None) -> Caps:
    """环境能力探测（纯函数，不触碰终端）。"""
    return detect(env)


def is_enabled(
    mode: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
) -> bool:
    """当前是否应该走图形分支。

    ``auto`` 的判据是「探测到图形协议」——本机没有，因此 auto 与 off
    输出必须逐字节一致；这正是硬判据之一。
    """
    resolved = normalize(mode) if mode is not None else current_mode(env)
    if resolved == MODE_BRAILLE:
        return True
    if resolved == MODE_AUTO:
        return detect(env).has_graphics_protocol
    return False


def backend(mode: Optional[str] = None, env: Optional[Mapping[str, str]] = None) -> str:
    """环境层面可用的最高后端名；未启用返回空串。

    注意：这是**能力**判断，不含 tmux 穿透等运行时取舍；需要「最终实际用哪个」
    请用 ``chain.decide()``（它会跳过 tmux 内不安全的协议并给出原因）。
    """
    resolved = normalize(mode) if mode is not None else current_mode(env)
    if resolved == MODE_BRAILLE:
        return BACKEND_BRAILLE
    if resolved != MODE_AUTO:
        return ""
    info = detect(env)
    if info.kitty:
        return BACKEND_KITTY
    if info.iterm2:
        return BACKEND_ITERM2
    if info.sixel:
        return BACKEND_SIXEL
    return ""

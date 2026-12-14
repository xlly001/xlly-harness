"""终端图形能力探测（路线 B：只探测、不依赖）。

设计原则：

- **默认永远走 A（字符栅格化）**；本模块只回答“能不能增强”，
  不改变 ``render_svg`` 的默认行为；
- 环境变量探测是纯函数（可单测、不写终端、无副作用）；
- ``probe_da1`` 是显式 opt-in 的主动查询，需要调用方注入读写流，
  便于测试与在 TUI 里避开主输入循环；
- 任何探测失败都按“不支持”处理，绝不阻塞渲染。

支持识别的协议：Kitty graphics / iTerm2 inline image / Sixel。
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Mapping, Optional, TextIO

DA1_QUERY = "\x1b[c"


@dataclass(frozen=True)
class Caps:
    term: str = ""
    term_program: str = ""
    colorterm: str = ""
    kitty: bool = False
    iterm2: bool = False
    sixel: bool = False
    wezterm: bool = False
    tmux: bool = False
    truecolor: bool = False
    ansi256: bool = False

    @property
    def has_graphics_protocol(self) -> bool:
        return self.kitty or self.iterm2 or self.sixel

    @property
    def graphics_name(self) -> str:
        names = []
        if self.kitty:
            names.append("Kitty")
        if self.iterm2:
            names.append("iTerm2")
        if self.sixel:
            names.append("Sixel")
        return "/".join(names) if names else "none"

    @property
    def color_depth_name(self) -> str:
        if self.truecolor:
            return "truecolor"
        if self.ansi256:
            return "256"
        return "16"

    def describe(self, lang: str = "zh") -> str:
        """给 TUI 状态栏或调试日志的一行摘要。"""
        if lang == "en":
            return (
                f"graphics={self.graphics_name}; color={self.color_depth_name}; "
                f"backend=braille (A); enhanced={self.has_graphics_protocol}"
            )
        return (
            f"图形协议={self.graphics_name}；色深={self.color_depth_name}；"
            f"后端=盲文点阵（A 路线）；增强={'可用' if self.has_graphics_protocol else '不可用'}"
        )

    def recommended(self, lang: str = "zh") -> str:
        """返回建议主绘制器；即使探测到图形协议也仍以 A 为默认。"""
        if lang == "en":
            return "braille (A); optional image protocol available" if self.has_graphics_protocol else "braille (A)"
        return "盲文点阵（A 路线）" + ("；可选图像协议增强" if self.has_graphics_protocol else "")


def detect(env: Optional[Mapping[str, str]] = None) -> Caps:
    """从环境变量推断能力；纯函数，不触碰终端。"""
    source = os.environ if env is None else env
    term = source.get("TERM", "").lower()
    term_program = source.get("TERM_PROGRAM", "")
    colorterm = source.get("COLORTERM", "").lower()
    lc_terminal = source.get("LC_TERMINAL", "")

    kitty = bool(source.get("KITTY_WINDOW_ID")) or "kitty" in term or term_program == "ghostty"
    iterm2 = term_program == "iTerm.app" or lc_terminal == "iTerm2"
    wezterm = bool(source.get("WEZTERM_PANE")) or term_program == "WezTerm"
    sixel = "sixel" in term or "mlterm" in term
    tmux = bool(source.get("TMUX"))
    truecolor = (
        colorterm in ("truecolor", "24bit")
        or term_program in ("iTerm.app", "WezTerm", "vscode")
        or "kitty" in term
        or bool(source.get("WT_SESSION"))
    )
    ansi256 = truecolor or "256color" in term

    return Caps(
        term=term,
        term_program=term_program,
        colorterm=colorterm,
        kitty=kitty,
        iterm2=iterm2,
        sixel=sixel,
        wezterm=wezterm,
        tmux=tmux,
        truecolor=truecolor,
        ansi256=ansi256,
    )


def parse_da1(payload: str) -> dict[str, object]:
    """解析 DA1 响应，如 ``\\x1b[?1;2;4c`` → ``{'params': [1,2,4], 'sixel': True}``。"""
    text = payload.strip()
    if text.startswith("\x1b[?"):
        text = text[3:]
    elif text.startswith("\x1b["):
        text = text[2:]
    if text.endswith("c"):
        text = text[:-1]
    params: list[int] = []
    for chunk in text.split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        try:
            params.append(int(chunk))
        except ValueError:
            continue
    return {"params": params, "sixel": 4 in params}


def _read_one(reader: TextIO, deadline: float) -> Optional[str]:
    """读一个字符；只依赖 ``select``，不做平台分支。

    原型在 Windows 上走 ``msvcrt`` 轮询，但主仓要求平台差异集中在
    ``platforms/``，且 ``platform_concentration_test`` 对新增特判零容忍，
    因此这里删掉分支：真实终端的主动探测由调用方注入可读 reader（或
    在平台层实现）；``probe_da1`` 只服务诊断，不进入 TUI 渲染链。
    """
    fileno = getattr(reader, "fileno", None)
    if fileno is not None:
        try:
            import select

            remaining = max(0.0, deadline - time.monotonic())
            ready, _, _ = select.select([reader], [], [], remaining)  # type: ignore[arg-type]
            if not ready:
                return None
        except (OSError, ValueError, TypeError):
            pass
    try:
        data = reader.read(1)
    except (OSError, ValueError):
        return None
    if not data:
        return None
    if isinstance(data, bytes):  # type: ignore[unreachable]
        data = data.decode("ascii", "ignore")
    return data


def probe_da1(
    reader: TextIO,
    writer: TextIO,
    timeout: float = 0.3,
) -> Optional[str]:
    """主动发送 DA1 查询并读取响应；返回原始串或 None。

    注意：这会向终端写转义序列，只应在显式 opt-in（如 ``--probe``）时调用；
    Windows 传统控制台对 ``select`` 支持有限，失败时按不支持处理。
    """
    try:
        writer.write(DA1_QUERY)
        writer.flush()
    except (OSError, ValueError):
        return None

    deadline = time.monotonic() + max(0.0, timeout)
    buffer: list[str] = []
    while time.monotonic() < deadline:
        char = _read_one(reader, deadline)
        if char is None:
            break
        buffer.append(char)
        if char == "c":
            break
    payload = "".join(buffer)
    return payload or None


def _caps_from_probe(payload: Optional[str], base: Optional[Caps] = None) -> Caps:
    """把主动探测结果合并进环境探测结果。"""
    current = base or detect()
    if not payload:
        return current
    info = parse_da1(payload)
    sixel = current.sixel or bool(info["sixel"])
    return Caps(
        term=current.term,
        term_program=current.term_program,
        colorterm=current.colorterm,
        kitty=current.kitty,
        iterm2=current.iterm2,
        sixel=sixel,
        wezterm=current.wezterm,
        tmux=current.tmux,
        truecolor=current.truecolor,
        ansi256=current.ansi256,
    )

"""终端图形化的降级链与可打印诊断（路线 B）。

链的顺序是固定的（能力从高到低）::

    Kitty graphics → iTerm2 inline image → Sixel → 盲文点阵 → 纯文本/表格

判据全部来自环境探测（``caps.detect``，纯函数），不做主动查询，不读终端：

- ``off``     → ``text``（**不产出任何图形字节**，这是 off 的硬判据）；
- ``braille`` → 强制 ``braille``；
- ``auto``    → 按 kitty → iterm2 → sixel 取第一个可用者；都不可用降 ``braille``。

两处已知的「探测到但用不了」会显式跳过并给出原因，而不是悄悄换后端：

1. **tmux**：Kitty 与 iTerm2 的序列在 tmux 里需要额外穿透配置（且各版本行为不同），
   因此 tmux 内跳过这两者；Sixel 在 tmux ≥ 3.3 有原生支持，保留；
2. **编码失败**：协议编码抛错时记录原因并继续向下尝试，最终返回 ``None``
   让调用方走盲文。

诊断信息全部走 ``messages.text``（十语种齐全），调用方可以原样打印给用户，
回答「为什么没出图」。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Mapping, Optional, Tuple

from . import frame, iterm, kitty, sixel
from .caps import detect
from .messages import text
from .raster import Bitmap
from .settings import MODE_BRAILLE, MODE_OFF, current_mode, normalize

#: 真协议后端（顺序即优先级）。
IMAGE_BACKENDS: Tuple[str, ...] = ("kitty", "iterm2", "sixel")

#: 完整后端名（含降级项）。
BACKENDS: Tuple[str, ...] = IMAGE_BACKENDS + ("braille", "text")


@dataclass(frozen=True)
class Skip:
    """被跳过的后端及原因（原因本身是 i18n key）。"""

    backend: str
    reason_key: str
    args: Dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Decision:
    """一次后端选择的结果。"""

    backend: str
    reason_key: str
    args: Dict[str, str] = field(default_factory=dict)
    skipped: Tuple[Skip, ...] = ()
    candidates: Tuple[str, ...] = ()

    @property
    def is_image(self) -> bool:
        return self.backend in IMAGE_BACKENDS

    def explain(self) -> list[str]:
        lines = [text(self.reason_key, **self.args)]
        for item in self.skipped:
            reason = text(item.reason_key, **item.args)
            lines.append(text("gfx.chain.skip_line", backend=item.backend, reason=reason))
        return lines


@dataclass(frozen=True)
class ImageOut:
    """真协议编码成功的结果；``rows`` 是显示占用的终端行数。"""

    backend: str
    payload: str
    cols: int
    rows: int
    failures: Tuple[str, ...]
    decision: Decision


def decide(mode: Optional[str] = None, env: Optional[Mapping[str, str]] = None) -> Decision:
    """纯函数：给出后端决定、原因与被跳过的后端。"""
    resolved = normalize(mode) if mode is not None else current_mode(env)
    if resolved == MODE_OFF:
        return Decision("text", "gfx.chain.off")
    if resolved == MODE_BRAILLE:
        return Decision("braille", "gfx.chain.forced_braille")

    caps = detect(env)
    available = {"kitty": caps.kitty, "iterm2": caps.iterm2, "sixel": caps.sixel}
    candidates: list[str] = []
    skipped: list[Skip] = []
    for name in IMAGE_BACKENDS:
        if not available[name]:
            continue
        if caps.tmux and name in ("kitty", "iterm2"):
            skipped.append(Skip(name, "gfx.chain.skip_tmux", {"proto": name}))
            continue
        candidates.append(name)
    if not candidates:
        return Decision("braille", "gfx.chain.auto_none", {}, tuple(skipped), ())
    return Decision(
        candidates[0],
        "gfx.chain.selected",
        {"backend": candidates[0]},
        tuple(skipped),
        tuple(candidates),
    )


def encode(bitmap: Bitmap, backend: str, *, cell_w: int = 8, cell_h: int = 16) -> str:
    """按后端名调用对应编码器；未知后端直接报错（不静默降级）。"""
    if backend == "kitty":
        return kitty.encode(bitmap, cell_w=cell_w, cell_h=cell_h)
    if backend == "iterm2":
        return iterm.encode(bitmap, cell_w=cell_w, cell_h=cell_h)
    if backend == "sixel":
        return sixel.encode(bitmap)
    raise ValueError(f"不是真协议后端：{backend}")


def _cells(bitmap: Bitmap, backend: str, cell_w: int, cell_h: int) -> Tuple[int, int]:
    if backend == "iterm2":
        return iterm.cell_size(bitmap, cell_w, cell_h)
    if backend == "kitty":
        return kitty.cell_size(bitmap, cell_w, cell_h)
    cols = frame.cell_cols(bitmap.width, cell_w)
    rows = frame.frame_height(bitmap.height, cell_h)
    return cols, rows


def render_image(
    bitmap: Optional[Bitmap],
    mode: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    *,
    cell_w: int = 8,
    cell_h: int = 16,
) -> Optional[ImageOut]:
    """尝试按降级链输出真协议；全部失败返回 ``None``（调用方走盲文）。

    编码异常不会冒泡，失败原因写进后续的 ``Decision.explain()`` 可读文本里。
    """
    if bitmap is None:
        return None
    decision = decide(mode, env)
    if not decision.is_image:
        return None
    failures: list[str] = []
    for name in decision.candidates:
        try:
            payload = encode(bitmap, name, cell_w=cell_w, cell_h=cell_h)
        except Exception as exc:  # noqa: BLE001 - 第三方/终端编码异常统一降级
            failures.append(text("gfx.chain.encode_failed", proto=name, error=str(exc)))
            continue
        cols, rows = _cells(bitmap, name, cell_w, cell_h)
        return ImageOut(name, payload, cols, rows, tuple(failures), decision)
    return None


def explain(
    mode: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
) -> list[str]:
    """可打印的诊断：为什么出图 / 为什么没出图。"""
    decision = decide(mode, env)
    caps = detect(env)
    lines = [
        text(
            "gfx.chain.detected",
            kitty="yes" if caps.kitty else "no",
            iterm2="yes" if caps.iterm2 else "no",
            sixel="yes" if caps.sixel else "no",
            tmux="yes" if caps.tmux else "no",
        )
    ]
    lines.extend(decision.explain())
    if decision.is_image:
        # [2026-11-09 R136.67] Kitty 的协议块现在能经零宽哨兵进 TUI 帧，
        # 「未嵌入」的旧诊断只对帧内不可表达的后端（iTerm2 / Sixel）保留。
        from .frame import unsafe_reason

        if unsafe_reason(decision.backend) is not None:
            lines.append(text("gfx.chain.image_not_embedded"))
        lines.append(text("gfx.note.text_not_rasterized"))
    return lines

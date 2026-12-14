"""工具卡表格的图形化分支（三态开关在 TUI 里的唯一触点）。

只有 ``XLLY_TERM_GRAPHICS`` 明确开启（``braille``，或 ``auto`` 且探测到
图形协议）时才尝试画图；其余情况返回空列表，调用方原样走文字表格。
``off`` 模式下本模块只做一次环境变量读取就返回，不会进入任何栅格化代码。

B 路线（真协议）的边界
----------------------
``table_graphics_lines`` **只产出盲文文本行**，即使 ``auto`` 选中了 Kitty/iTerm2/
Sixel 也仍走盲文。原因不在本模块：帧行会经过 ``ui_spec`` 的宽度计算，而该处
只把 CSI 与 OSC8 当零宽序列，APC（Kitty）、OSC 1337（iTerm2）、DCS（Sixel）
会被当成可见字符裁断，硬塞进去会把画面和终端状态一起弄坏。

真协议输出走 :func:`table_image`：返回原始序列与占用行列，交给能原样保留
转义序列的写出端（当前是 ``scripts/term_graphics_b.py``）。等 ``ui_spec``
把这三类序列登记为零宽后，只需在帧渲染处调用同一函数即可接线。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Optional

from ..i18n import t
from ..render.graphics import bridge, chain, frame as gfx_frame, raster, settings
from ..render.graphics.canvas import BRAILLE, ColorMode
from ..render.graphics.charts import bar_chart

#: 窄屏降级提示：复用既有 key，不新造文案（i18n 里已有 zh/en 两条）。
FALLBACK_KEY = "table.overflow_fallback"


def table_graphics_lines(
    block: Mapping[str, Any],
    cols: object,
    *,
    mode: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
) -> list[str]:
    """表格块 → 图形帧行；不适用时返回 ``[]``（调用方零分支拼接）。

    [2026-11-09 R136.67] 返回的行**可以安全进入 TUI 帧**：``auto`` + Kitty 时
    给出「零宽哨兵 + 占位空行」，哨兵在帧出口前才展开成 APC（见
    ``render/graphics/frame.py``）；``braille`` 给盲文点阵；``off`` 给空列表。
    iTerm2 / Sixel 在整屏重绘模型下无法稳定表达，自动降级为盲文，不留残码。
    """
    if not settings.is_enabled(mode, env):
        return []
    try:
        real = int(cols)
    except (TypeError, ValueError):
        return []
    if real < bridge.MIN_COLS:
        return [bridge.INDENT + t(FALLBACK_KEY)]
    # [2026-11-09 R136.67] auto + Kitty：协议序列经零宽哨兵进帧，布局阶段
    # 不占列，帧出口前再展开（见 render/graphics/frame.py）。iTerm2 / Sixel
    # 在整屏重绘模型下无法稳定表达，继续走下面的盲文，不留残码。
    resolved = settings.normalize(mode) if mode is not None else settings.current_mode(env)
    if resolved == settings.MODE_AUTO:
        image = table_image(block, real, mode=mode, env=env)
        if image is not None and image.backend in gfx_frame.FRAME_SAFE_BACKENDS:
            return gfx_frame.image_lines(
                image.payload, image.cols, image.rows, indent=bridge.INDENT)
    use_color, color_mode = _color_options()
    try:
        lines = bridge.table_chart_lines(
            block, real, mode=mode, env=env,
            color_mode=color_mode, use_color=use_color)
    except Exception:                       # noqa: BLE001
        return []
    return lines or []


@dataclass(frozen=True)
class TableImage:
    """一次真协议编码的结果：原始序列 + 显示占用的列/行。"""

    backend: str
    payload: str
    cols: int
    rows: int


def table_bitmap(
    block: Mapping[str, Any],
    cols: object,
    *,
    cell_w: int = raster.CELL_W,
    cell_h: int = raster.CELL_H,
) -> Optional[raster.Bitmap]:
    """表格块 → 位图；不可画时返回 ``None``。

    这是 A/B 两条路线的共同上游：盲文路径把同一张图表画成字符画布，
    位图路径把字符画布还原成像素。宽度/高度规则与 ``bridge`` 完全一致，
    避免两条路线画出形状不同的图。
    """
    try:
        real = int(cols)
    except (TypeError, ValueError):
        return None
    if real < bridge.MIN_COLS:
        return None
    series = bridge.pick_series(block)
    if series is None:
        return None
    labels, values = series
    _use_color, color_mode = _color_options()       # 位图自带颜色，档位只影响文字 SGR
    try:
        chart = bar_chart(
            labels,
            values,
            width=max(16, min(bridge.MAX_COLS, real) - len(bridge.INDENT)),
            height=max(bridge.MIN_HEIGHT, min(bridge.MAX_HEIGHT, len(values) + 3)),
            backend=BRAILLE,
            mode=ColorMode.coerce(color_mode),
            title="",
            x_label="",
            y_label="",
            empty_text="",
        )
        return raster.canvas_to_bitmap(chart.canvas, cell_w=cell_w, cell_h=cell_h)
    except (ValueError, TypeError, ZeroDivisionError, KeyError):
        return None


#: 真协议编码结果缓存：同一张表在同一宽度/后端下每帧都会重渲染，PNG+base64
#: 是整帧最贵的一步（实测 auto 比 off 多 4~6 ms/帧）。键含数据、宽度、单元
#: 尺寸、模式与后端；上限 32 条，超出整表清空（表数量远小于此）。
_IMAGE_CACHE: "dict[tuple, TableImage]" = {}
_IMAGE_CACHE_LIMIT = 32


def table_image(
    block: Mapping[str, Any],
    cols: object,
    *,
    mode: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    cell_w: int = raster.CELL_W,
    cell_h: int = raster.CELL_H,
) -> Optional[TableImage]:
    """表格块 → 真协议原始序列；未选到真协议或不可画时返回 ``None``。

    与 :func:`table_graphics_lines` 共用同一套「数值列识别 + 图表尺寸」规则，
    区别只在输出形态：这里给的是能直接写终端的转义序列，**不能**按行裁剪或
    做宽度补齐。``off`` / ``braille`` 两种模式永远返回 ``None``。
    """
    resolved = settings.normalize(mode) if mode is not None else settings.current_mode(env)
    if resolved != settings.MODE_AUTO:
        return None
    try:
        backend = chain.decide(mode, env).backend
    except Exception:                       # noqa: BLE001 - 选路失败按不可用处理
        backend = ""
    key = (repr(block), str(cols), int(cell_w), int(cell_h), resolved, backend)
    cached = _IMAGE_CACHE.get(key)
    if cached is not None:
        return cached
    bitmap = table_bitmap(block, cols, cell_w=cell_w, cell_h=cell_h)
    if bitmap is None:
        return None
    result = chain.render_image(bitmap, mode, env, cell_w=cell_w, cell_h=cell_h)
    if result is None:
        return None
    out = TableImage(result.backend, result.payload, result.cols, result.rows)
    if len(_IMAGE_CACHE) >= _IMAGE_CACHE_LIMIT:
        _IMAGE_CACHE.clear()
    _IMAGE_CACHE[key] = out
    return out


def _color_options() -> tuple[bool, str]:
    """跟随 CLI 既有色彩档位；取不到就按真彩+彩色处理。"""
    try:
        from . import color as _color
        return bool(_color.enabled()), ("truecolor" if _color.truecolor() else "256")
    except Exception:                       # noqa: BLE001
        return True, "truecolor"

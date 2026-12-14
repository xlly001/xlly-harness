"""四类终端图表绘制器：折线、柱状、散点、热力图。

所有绘制器直接消费数据（不经位图），内部把数据映射到点阵坐标，
再由 ``braille_canvas`` 的盲文或半块后端聚合成字符。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Iterable, Optional, Sequence

from .canvas import (
    BRAILLE,
    HALF,
    Backend,
    Canvas,
    Color,
    ColorMode,
    DotCanvas,
    draw_line,
    fill_dots,
    plot_marker,
    text_width,
    char_width,
    dot_canvas,
)


# 默认配色（终端深色背景）
AXIS = Color(110, 120, 135)
LABEL = Color(165, 175, 190)
TITLE = Color(226, 232, 240)
GRID = Color(52, 60, 72)
LINE = Color(88, 166, 255)
BAR_POS = Color(63, 185, 127)
BAR_NEG = Color(248, 81, 73)
SCATTER = Color(188, 140, 255)


# ---------------------------------------------------------------------------
# 数值与刻度
# ---------------------------------------------------------------------------


def _nice_num(value: float, round_result: bool) -> float:
    """把任意正数收敛到 1/2/5 × 10^k。"""
    if value <= 0:
        return 1.0
    exponent = math.floor(math.log10(value))
    fraction = value / (10 ** exponent)
    if round_result:
        if fraction < 1.5:
            nice = 1.0
        elif fraction < 3:
            nice = 2.0
        elif fraction < 7:
            nice = 5.0
        else:
            nice = 10.0
    else:
        if fraction <= 1:
            nice = 1.0
        elif fraction <= 2:
            nice = 2.0
        elif fraction <= 5:
            nice = 5.0
        else:
            nice = 10.0
    return nice * (10 ** exponent)


def nice_range(
    vmin: float,
    vmax: float,
    target: int = 5,
) -> tuple[float, float, float]:
    """返回 (下界, 上界, 步长)。

    下界/上界会扩展到“好看”的刻度上；退化区间（单点或全等）会先撑开。
    """
    if not (math.isfinite(vmin) and math.isfinite(vmax)):
        return 0.0, 1.0, 0.2
    if vmin > vmax:
        vmin, vmax = vmax, vmin
    if vmin == vmax:
        pad = 1.0 if vmin == 0 else max(abs(vmin) * 0.1, 0.5)
        vmin -= pad
        vmax += pad

    span = vmax - vmin
    step = _nice_num(span / max(1, target - 1), round_result=True)
    low = math.floor(vmin / step) * step
    high = math.ceil(vmax / step) * step
    # 浮点误差可能导致 high < vmax
    if high < vmax:
        high += step
    return low, high, step


def tick_values(low: float, high: float, step: float) -> list[float]:
    if step <= 0:
        return [low]
    count = int(round((high - low) / step))
    values = [low + index * step for index in range(max(0, count) + 1)]
    return [0.0 if abs(value) < step * 1e-9 else value for value in values]


def inner_ticks(vmin: float, vmax: float, target: int = 6) -> list[float]:
    """在 [vmin, vmax] 内部生成好看刻度（不扩展端点）。"""
    if vmax <= vmin:
        return [vmin]
    step = _nice_num((vmax - vmin) / max(1, target - 1), round_result=True)
    first = math.ceil(vmin / step - 1e-9) * step
    values: list[float] = []
    value = first
    while value <= vmax + 1e-9:
        values.append(round(value, 10))
        value += step
    return values or [vmin]


def _step_decimals(step: float) -> int:
    if step <= 0:
        return 0
    text = f"{step:.10f}".rstrip("0")
    if "." not in text:
        return 0
    return min(6, len(text.split(".")[1]))


def _fmt_with_step(value: float, step: float) -> str:
    decimals = _step_decimals(step)
    if abs(value) < abs(step) * 1e-9:
        value = 0.0
    text = f"{value:.{decimals}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _smart_fmt(value: float) -> str:
    """自动格式：整数不带小数点，小数最多两位。"""
    value = 0.0 if abs(value) < 1e-9 else value
    if abs(value - round(value)) < 1e-9:
        return str(int(round(value)))
    if abs(value) < 1:
        text = f"{value:.2f}"
    else:
        text = f"{value:.1f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


# ---------------------------------------------------------------------------
# 结果对象与布局
# ---------------------------------------------------------------------------


@dataclass
class ChartResult:
    """图表输出结果，保留逐格/逐点信息便于测试断言。"""

    canvas: Canvas
    dots: DotCanvas
    plot_box: tuple[int, int, int, int]  # x, y, w, h（单位：字符格）
    x_range: tuple[float, float]
    y_range: tuple[float, float]
    backend: Backend

    def plot_rows(self) -> list[str]:
        x, y, width, height = self.plot_box
        return [
            self.canvas.row_text(row)[x : x + width]
            for row in range(y, y + height)
        ]


@dataclass
class _Layout:
    plot_x: int
    plot_y: int
    plot_w: int
    plot_h: int
    axis_x: int
    axis_row: int
    tick_row: int
    xlabel_row: int


def _make_layout(
    width: int,
    height: int,
    y_labels: Sequence[str],
    x_label: str,
    title: str,
) -> _Layout:
    label_w = max((text_width(label) for label in y_labels), default=0)
    axis_x = label_w + 1
    plot_x = axis_x + 1
    plot_w = width - plot_x - 1

    title_h = 1 if title else 0
    xlabel_h = 1 if x_label else 0
    plot_y = title_h
    plot_h = height - title_h - 2 - xlabel_h

    if plot_w < 4:
        raise ValueError(f"宽度不足：{width}，留给绘图区的只有 {plot_w} 列")
    if plot_h < 2:
        raise ValueError(f"高度不足：{height}，留给绘图区的只有 {plot_h} 行")

    return _Layout(
        plot_x=plot_x,
        plot_y=plot_y,
        plot_w=plot_w,
        plot_h=plot_h,
        axis_x=axis_x,
        axis_row=plot_y + plot_h,
        tick_row=plot_y + plot_h + 1,
        xlabel_row=plot_y + plot_h + 2,
    )


def _clip_text(text: str, max_width: int) -> str:
    if max_width <= 0:
        return ""
    if text_width(text) <= max_width:
        return text
    out: list[str] = []
    used = 0
    for ch in text:
        width = char_width(ch)
        if used + width > max_width:
            break
        out.append(ch)
        used += width
    return "".join(out)


def _put_aligned(
    canvas: Canvas,
    x: int,
    y: int,
    text: str,
    fg: Optional[Color],
    align: str = "left",
) -> tuple[int, int]:
    """按显示宽度对齐写入，返回 (起始列, 宽度)。"""
    text = _clip_text(text, canvas.width)
    width = text_width(text)
    if align == "center":
        start = x - width // 2
    elif align == "right":
        start = x - width
    else:
        start = x
    start = max(0, min(start, canvas.width - width))
    canvas.put_text(start, y, text, fg=fg)
    return start, width


def _overlaps(spans: list[tuple[int, int]], start: int, width: int) -> bool:
    end = start + width
    return any(start < span_end and span_start < end for span_start, span_end in spans)


def _x_to_dot(value: float, low: float, high: float, dot_width: int) -> int:
    if high <= low:
        return dot_width // 2
    ratio = (value - low) / (high - low)
    return int(round(ratio * (dot_width - 1)))


def _y_to_dot(value: float, low: float, high: float, dot_height: int) -> int:
    if high <= low:
        return dot_height // 2
    ratio = (high - value) / (high - low)
    return int(round(ratio * (dot_height - 1)))


def _expand_range(low: float, high: float, pad: float = 0.5) -> tuple[float, float]:
    if high > low:
        return low, high
    return low - pad, high + pad


# ---------------------------------------------------------------------------
# 坐标轴与标题
# ---------------------------------------------------------------------------


def _draw_frame(
    canvas: Canvas,
    layout: _Layout,
    width: int,
    *,
    title: str,
    x_label: str,
    y_label: str,
    y_ticks: Sequence[float],
    y_range: tuple[float, float],
    y_step: float,
    x_ticks: Sequence[float],
    x_labels: Sequence[str],
    x_range: tuple[float, float],
    sub_x: int,
    sub_y: int,
) -> None:
    axis_x = layout.axis_x
    plot_x = layout.plot_x
    plot_y = layout.plot_y
    plot_w = layout.plot_w
    plot_h = layout.plot_h
    axis_row = layout.axis_row
    dot_height = plot_h * sub_y
    dot_width = plot_w * sub_x
    y_low, y_high = y_range

    # 纵轴与横轴
    for row in range(plot_y, plot_y + plot_h):
        canvas.set(axis_x, row, "│", fg=AXIS)
    for col in range(axis_x, plot_x + plot_w):
        canvas.set(col, axis_row, "─", fg=AXIS)
    canvas.set(axis_x, axis_row, "└", fg=AXIS)

    # 纵轴刻度与标签
    used_rows: set[int] = set()
    for value in y_ticks:
        dot_y = _y_to_dot(value, y_low, y_high, dot_height)
        row = plot_y + dot_y // sub_y
        if not (plot_y <= row < plot_y + plot_h):
            continue
        canvas.set(axis_x, row, "┤", fg=AXIS)
        if row in used_rows:
            continue
        used_rows.add(row)
        _put_aligned(
            canvas,
            axis_x - 1,
            row,
            _fmt_with_step(value, y_step),
            LABEL,
            align="right",
        )

    # 横轴刻度与标签
    label_spans: list[tuple[int, int]] = []
    for value, label in zip(x_ticks, x_labels):
        dot_x = _x_to_dot(value, x_range[0], x_range[1], dot_width)
        col = plot_x + dot_x // sub_x
        if not (plot_x <= col < plot_x + plot_w):
            continue
        canvas.set(col, axis_row, "┬", fg=AXIS)
        text = _clip_text(label, max(1, width - 1))
        text_w = text_width(text)
        start = max(0, min(col - text_w // 2, canvas.width - text_w))
        if _overlaps(label_spans, start, text_w):
            continue
        label_spans.append((start, start + text_w))
        canvas.put_text(start, layout.tick_row, text, fg=LABEL)

    # 标题与轴名
    if title:
        _put_aligned(canvas, width // 2, 0, title, TITLE, align="center")
    if y_label:
        start, span = _put_aligned(
            canvas, axis_x - 1, 0, y_label, LABEL, align="right"
        )
        if title:
            title_text = _clip_text(title, max(1, width - 2))
            title_w = text_width(title_text)
            title_start = max(0, (width - title_w) // 2)
            if _overlaps([(title_start, title_start + title_w)], start, span):
                # 标题与纵轴名冲突时，清掉纵轴名占用的格子
                for col in range(start, start + span):
                    canvas.set(col, 0, " ")
    if x_label:
        _put_aligned(
            canvas, plot_x + plot_w // 2, layout.xlabel_row, x_label, LABEL, align="center"
        )


# ---------------------------------------------------------------------------
# 空状态
# ---------------------------------------------------------------------------


def _empty_chart(
    *,
    width: int,
    height: int,
    backend: Backend,
    mode: ColorMode,
    title: str,
    x_label: str,
    y_label: str,
    empty_text: str,
) -> ChartResult:
    layout = _make_layout(width, height, ["0"], x_label, title)
    canvas = Canvas(width, height, mode)
    dots = dot_canvas(backend, layout.plot_w, layout.plot_h)
    canvas.blit(dots.to_canvas(backend, mode), layout.plot_x, layout.plot_y)

    if title:
        _put_aligned(canvas, width // 2, 0, title, TITLE, align="center")
    if y_label:
        _put_aligned(canvas, layout.axis_x - 1, 0, y_label, LABEL, align="right")
    if x_label:
        _put_aligned(
            canvas,
            layout.plot_x + layout.plot_w // 2,
            layout.xlabel_row,
            x_label,
            LABEL,
            align="center",
        )

    for row in range(layout.plot_y, layout.plot_y + layout.plot_h):
        canvas.set(layout.axis_x, row, "│", fg=AXIS)
    for col in range(layout.axis_x, layout.plot_x + layout.plot_w):
        canvas.set(col, layout.axis_row, "─", fg=AXIS)
    canvas.set(layout.axis_x, layout.axis_row, "└", fg=AXIS)

    _put_aligned(
        canvas,
        layout.plot_x + layout.plot_w // 2,
        layout.plot_y + layout.plot_h // 2,
        empty_text,
        LABEL,
        align="center",
    )
    return ChartResult(
        canvas=canvas,
        dots=dots,
        plot_box=(layout.plot_x, layout.plot_y, layout.plot_w, layout.plot_h),
        x_range=(0.0, 1.0),
        y_range=(0.0, 1.0),
        backend=backend,
    )


# ---------------------------------------------------------------------------
# 折线图
# ---------------------------------------------------------------------------


Point = tuple[float, Optional[float]]


def line_segments(points: Sequence[Point]) -> list[list[Point]]:
    """按缺值切分连续线段；单个点也会作为一段返回。"""
    segments: list[list[Point]] = []
    current: list[Point] = []
    for x, y in points:
        if y is None or not math.isfinite(y):
            if current:
                segments.append(current)
                current = []
            continue
        current.append((x, y))
    if current:
        segments.append(current)
    return segments


def line_chart(
    points: Sequence[Point],
    *,
    width: int = 76,
    height: int = 18,
    backend: Backend = BRAILLE,
    mode: ColorMode | str = ColorMode.TRUECOLOR,
    title: str = "",
    x_label: str = "",
    y_label: str = "",
    color: Color = LINE,
    x_range: Optional[tuple[float, float]] = None,
    y_range: Optional[tuple[float, float]] = None,
    empty_text: str = "no data",
) -> ChartResult:
    """折线图：支持缺值断线、单点、坐标轴刻度。"""
    mode = ColorMode.coerce(mode)
    parsed: list[Point] = [
        (float(x), None if y is None else float(y)) for x, y in points
    ]
    finite = [
        (x, y)
        for x, y in parsed
        if y is not None and math.isfinite(y) and math.isfinite(x)
    ]

    if not finite:
        return _empty_chart(
            width=width,
            height=height,
            backend=backend,
            mode=mode,
            title=title,
            x_label=x_label,
            y_label=y_label,
            empty_text=empty_text,
        )

    if x_range is not None:
        x_low, x_high = float(x_range[0]), float(x_range[1])
    else:
        xs = [x for x, _ in finite]
        x_low, x_high = min(xs), max(xs)
    x_low, x_high = _expand_range(x_low, x_high, 0.5)

    if y_range is not None:
        y_low, y_high = float(y_range[0]), float(y_range[1])
        y_step = _nice_num((y_high - y_low) / 4, round_result=True) if y_high > y_low else 1.0
        y_ticks = inner_ticks(y_low, y_high, 5)
    else:
        ys = [y for _, y in finite]
        y_low, y_high, y_step = nice_range(min(ys), max(ys))
        y_ticks = tick_values(y_low, y_high, y_step)

    y_labels = [_fmt_with_step(value, y_step) for value in y_ticks]
    layout = _make_layout(width, height, y_labels, x_label, title)

    x_ticks = inner_ticks(x_low, x_high, 6)
    x_labels = [_smart_fmt(value) for value in x_ticks]

    dots = dot_canvas(backend, layout.plot_w, layout.plot_h)
    dot_width = dots.width
    dot_height = dots.height
    thickness = 2 if backend.sub_x >= 2 else 1

    for segment in line_segments(parsed):
        mapped = [
            (
                _x_to_dot(x, x_low, x_high, dot_width),
                _y_to_dot(y, y_low, y_high, dot_height),
            )
            for x, y in segment
        ]
        if len(mapped) == 1:
            draw_line(dots, mapped[0][0], mapped[0][1], mapped[0][0], mapped[0][1], color, thickness)
        else:
            for (ax, ay), (bx, by) in zip(mapped, mapped[1:]):
                draw_line(dots, ax, ay, bx, by, color, thickness)

    canvas = Canvas(width, height, mode)
    canvas.blit(dots.to_canvas(backend, mode), layout.plot_x, layout.plot_y)
    _draw_frame(
        canvas,
        layout,
        width,
        title=title,
        x_label=x_label,
        y_label=y_label,
        y_ticks=y_ticks,
        y_range=(y_low, y_high),
        y_step=y_step,
        x_ticks=x_ticks,
        x_labels=x_labels,
        x_range=(x_low, x_high),
        sub_x=backend.sub_x,
        sub_y=backend.sub_y,
    )

    return ChartResult(
        canvas=canvas,
        dots=dots,
        plot_box=(layout.plot_x, layout.plot_y, layout.plot_w, layout.plot_h),
        x_range=(x_low, x_high),
        y_range=(y_low, y_high),
        backend=backend,
    )


# ---------------------------------------------------------------------------
# 柱状图
# ---------------------------------------------------------------------------


def bar_chart(
    categories: Sequence[str],
    values: Sequence[Optional[float]],
    *,
    width: int = 76,
    height: int = 18,
    backend: Backend = BRAILLE,
    mode: ColorMode | str = ColorMode.TRUECOLOR,
    title: str = "",
    x_label: str = "",
    y_label: str = "",
    positive_color: Color = BAR_POS,
    negative_color: Color = BAR_NEG,
    y_range: Optional[tuple[float, float]] = None,
    empty_text: str = "no data",
) -> ChartResult:
    """柱状图：始终包含零基线，支持负值。"""
    if len(categories) != len(values):
        raise ValueError(
            f"categories 与 values 长度不一致：{len(categories)} != {len(values)}"
        )
    mode = ColorMode.coerce(mode)

    numeric: list[Optional[float]] = [
        None if value is None else float(value) for value in values
    ]
    finite = [value for value in numeric if value is not None and math.isfinite(value)]

    if not categories or not finite:
        return _empty_chart(
            width=width,
            height=height,
            backend=backend,
            mode=mode,
            title=title,
            x_label=x_label,
            y_label=y_label,
            empty_text=empty_text,
        )

    if y_range is not None:
        y_low, y_high = float(y_range[0]), float(y_range[1])
        y_step = _nice_num((y_high - y_low) / 4, round_result=True) if y_high > y_low else 1.0
        y_ticks = inner_ticks(y_low, y_high, 5)
    else:
        y_low, y_high, y_step = nice_range(min(0.0, min(finite)), max(0.0, max(finite)))
        y_ticks = tick_values(y_low, y_high, y_step)

    y_labels = [_fmt_with_step(value, y_step) for value in y_ticks]
    layout = _make_layout(width, height, y_labels, x_label, title)

    dots = dot_canvas(backend, layout.plot_w, layout.plot_h)
    dot_width = dots.width
    dot_height = dots.height
    zero_dot = _y_to_dot(0.0, y_low, y_high, dot_height)

    # 零基线
    for x in range(dot_width):
        dots.set_dot(x, zero_dot, GRID)

    count = len(categories)
    slot = dot_width / count
    bar_width = max(1, int(round(slot * 0.62)))
    for index, value in enumerate(numeric):
        if value is None or not math.isfinite(value):
            continue
        center = (index + 0.5) * slot
        left = int(round(center - bar_width / 2))
        right = left + bar_width - 1
        value_dot = _y_to_dot(value, y_low, y_high, dot_height)
        top, bottom = sorted((zero_dot, value_dot))
        color = positive_color if value >= 0 else negative_color
        fill_dots(dots, left, top, right, bottom, color)

    canvas = Canvas(width, height, mode)
    canvas.blit(dots.to_canvas(backend, mode), layout.plot_x, layout.plot_y)
    _draw_frame(
        canvas,
        layout,
        width,
        title=title,
        x_label=x_label,
        y_label=y_label,
        y_ticks=y_ticks,
        y_range=(y_low, y_high),
        y_step=y_step,
        x_ticks=list(range(count)),
        x_labels=list(categories),
        x_range=(-0.5, count - 0.5),
        sub_x=backend.sub_x,
        sub_y=backend.sub_y,
    )

    return ChartResult(
        canvas=canvas,
        dots=dots,
        plot_box=(layout.plot_x, layout.plot_y, layout.plot_w, layout.plot_h),
        x_range=(-0.5, count - 0.5),
        y_range=(y_low, y_high),
        backend=backend,
    )


# ---------------------------------------------------------------------------
# 散点图
# ---------------------------------------------------------------------------


def scatter_chart(
    points: Sequence[tuple[float, float]],
    *,
    width: int = 76,
    height: int = 18,
    backend: Backend = BRAILLE,
    mode: ColorMode | str = ColorMode.TRUECOLOR,
    title: str = "",
    x_label: str = "",
    y_label: str = "",
    color: Color = SCATTER,
    x_range: Optional[tuple[float, float]] = None,
    y_range: Optional[tuple[float, float]] = None,
    empty_text: str = "no data",
) -> ChartResult:
    """散点图：标记重叠时自动提亮，避免同点被完全遮盖。"""
    mode = ColorMode.coerce(mode)
    finite = [
        (float(x), float(y))
        for x, y in points
        if math.isfinite(float(x)) and math.isfinite(float(y))
    ]
    if not finite:
        return _empty_chart(
            width=width,
            height=height,
            backend=backend,
            mode=mode,
            title=title,
            x_label=x_label,
            y_label=y_label,
            empty_text=empty_text,
        )

    if x_range is not None:
        x_low, x_high = float(x_range[0]), float(x_range[1])
    else:
        xs = [x for x, _ in finite]
        x_low, x_high, _ = nice_range(min(xs), max(xs))
    x_low, x_high = _expand_range(x_low, x_high, 0.5)

    if y_range is not None:
        y_low, y_high = float(y_range[0]), float(y_range[1])
        y_step = _nice_num((y_high - y_low) / 4, round_result=True) if y_high > y_low else 1.0
        y_ticks = inner_ticks(y_low, y_high, 5)
    else:
        ys = [y for _, y in finite]
        y_low, y_high, y_step = nice_range(min(ys), max(ys))
        y_ticks = tick_values(y_low, y_high, y_step)

    y_labels = [_fmt_with_step(value, y_step) for value in y_ticks]
    layout = _make_layout(width, height, y_labels, x_label, title)

    x_ticks = inner_ticks(x_low, x_high, 6)
    x_labels = [_smart_fmt(value) for value in x_ticks]

    dots = dot_canvas(backend, layout.plot_w, layout.plot_h)
    radius_x = 1 if backend.sub_x >= 2 else 0
    radius_y = 1 if backend.sub_y >= 4 else 0

    for x, y in finite:
        dot_x = _x_to_dot(x, x_low, x_high, dots.width)
        dot_y = _y_to_dot(y, y_low, y_high, dots.height)
        plot_marker(dots, dot_x, dot_y, color, color, radius_x, radius_y)

    canvas = Canvas(width, height, mode)
    canvas.blit(dots.to_canvas(backend, mode), layout.plot_x, layout.plot_y)
    _draw_frame(
        canvas,
        layout,
        width,
        title=title,
        x_label=x_label,
        y_label=y_label,
        y_ticks=y_ticks,
        y_range=(y_low, y_high),
        y_step=y_step,
        x_ticks=x_ticks,
        x_labels=x_labels,
        x_range=(x_low, x_high),
        sub_x=backend.sub_x,
        sub_y=backend.sub_y,
    )

    return ChartResult(
        canvas=canvas,
        dots=dots,
        plot_box=(layout.plot_x, layout.plot_y, layout.plot_w, layout.plot_h),
        x_range=(x_low, x_high),
        y_range=(y_low, y_high),
        backend=backend,
    )


# ---------------------------------------------------------------------------
# 热力图
# ---------------------------------------------------------------------------


_CMAP_STOPS: tuple[tuple[float, Color], ...] = (
    (0.00, Color(30, 62, 138)),
    (0.25, Color(28, 140, 165)),
    (0.50, Color(76, 190, 120)),
    (0.75, Color(240, 200, 80)),
    (1.00, Color(228, 74, 58)),
)


def colormap(t: float) -> Color:
    """蓝 → 青 → 绿 → 黄 → 红的连续色阶。"""
    t = max(0.0, min(1.0, t))
    for (left_t, left_color), (right_t, right_color) in zip(_CMAP_STOPS, _CMAP_STOPS[1:]):
        if left_t <= t <= right_t:
            local = (t - left_t) / (right_t - left_t) if right_t > left_t else 0.0
            return left_color.mix(right_color, local)
    return _CMAP_STOPS[-1][1]


def _draw_legend(
    canvas: Canvas,
    row: int,
    x: int,
    width: int,
    low: float,
    high: float,
    cmap: Callable[[float], Color],
) -> None:
    left_text = _smart_fmt(low)
    right_text = _smart_fmt(high)
    left_w = text_width(left_text)
    right_w = text_width(right_text)
    bar_width = width - left_w - right_w - 3
    if bar_width < 4:
        canvas.put_text(x, row, f"{left_text}~{right_text}", fg=LABEL)
        return
    canvas.put_text(x, row, left_text, fg=LABEL)
    bar_x = x + left_w + 1
    for index in range(bar_width):
        t = index / (bar_width - 1) if bar_width > 1 else 0.5
        canvas.set(bar_x + index, row, " ", bg=cmap(t))
    canvas.put_text(bar_x + bar_width + 1, row, right_text, fg=LABEL)


def heatmap_chart(
    matrix: Sequence[Sequence[Optional[float]]],
    *,
    row_labels: Optional[Sequence[str]] = None,
    col_labels: Optional[Sequence[str]] = None,
    width: int = 76,
    height: int = 18,
    backend: Backend = BRAILLE,
    mode: ColorMode | str = ColorMode.TRUECOLOR,
    title: str = "",
    vmin: Optional[float] = None,
    vmax: Optional[float] = None,
    cmap: Callable[[float], Color] = colormap,
    empty_text: str = "no data",
) -> ChartResult:
    """热力图：色阶 + 数值图例，支持行列标签。"""
    mode = ColorMode.coerce(mode)
    rows = [list(row) for row in matrix]
    values = [
        float(value)
        for row in rows
        for value in row
        if value is not None and math.isfinite(float(value))
    ]
    if not rows or not values:
        return _empty_chart(
            width=width,
            height=height,
            backend=backend,
            mode=mode,
            title=title,
            x_label="",
            y_label="",
            empty_text=empty_text,
        )

    nrows = len(rows)
    ncols = max(len(row) for row in rows)

    low = float(vmin) if vmin is not None else min(values)
    high = float(vmax) if vmax is not None else max(values)
    if high <= low:
        high = low + 1.0

    left = 0
    if row_labels:
        left = max((text_width(label) for label in row_labels), default=0) + 1

    title_h = 1 if title else 0
    col_label_h = 1 if col_labels else 0
    legend_h = 1
    plot_w = width - left - 1
    plot_h = height - title_h - col_label_h - legend_h
    if plot_w < 2 or plot_h < 2:
        raise ValueError(
            f"热力图尺寸不足：绘图区只剩 {plot_w}x{plot_h}，请增大 width/height"
        )

    if nrows > plot_h or ncols > plot_w:
        raise ValueError(
            f"热力图数据网格 {ncols}×{nrows} 超过绘图区 {plot_w}×{plot_h}，请增大 width/height"
        )

    # 等比放大：每个数据格占 scale_x × scale_y 个字符格，并整体居中。
    # 字符本身高约为宽的两倍，所以宽 4–5、高 2 的块在视觉上接近正方形。
    scale_x = max(1, min(5, plot_w // ncols))
    scale_y = max(1, min(2, plot_h // nrows))
    grid_w = ncols * scale_x
    grid_h = nrows * scale_y
    grid_x = left + (plot_w - grid_w) // 2
    grid_y = title_h + (plot_h - grid_h) // 2

    dots = dot_canvas(backend, plot_w, plot_h)
    for row_index, row in enumerate(rows):
        y0 = grid_y + row_index * scale_y
        y1 = y0 + scale_y - 1
        for col_index, value in enumerate(row):
            if value is None or not math.isfinite(float(value)):
                continue
            x0 = grid_x + col_index * scale_x
            x1 = x0 + scale_x - 1
            t = (float(value) - low) / (high - low)
            color = cmap(t)
            fill_dots(
                dots,
                (x0 - left) * backend.sub_x,
                (y0 - title_h) * backend.sub_y,
                (x1 + 1 - left) * backend.sub_x - 1,
                (y1 + 1 - title_h) * backend.sub_y - 1,
                color,
            )

    canvas = Canvas(width, height, mode)
    canvas.blit(dots.to_canvas(backend, mode), left, title_h)
    _paint_heatmap_labels(
        canvas, width, height, rows, row_labels, col_labels,
        grid_x, grid_y, grid_w, grid_h, scale_x, scale_y,
        title, low, high, cmap)

    return ChartResult(
        canvas=canvas,
        dots=dots,
        plot_box=(grid_x, grid_y, grid_w, grid_h),
        x_range=(0.0, float(ncols)),
        y_range=(low, high),
        backend=backend,
    )


def _paint_heatmap_labels(
    canvas: Canvas,
    width: int,
    height: int,
    rows: Sequence[Sequence[Optional[float]]],
    row_labels: Optional[Sequence[str]],
    col_labels: Optional[Sequence[str]],
    grid_x: int,
    grid_y: int,
    grid_w: int,
    grid_h: int,
    scale_x: int,
    scale_y: int,
    title: str,
    low: float,
    high: float,
    cmap: Callable[[float], Color],
) -> None:
    """热力图的标题 / 行列标签 / 色阶图例（从 ``heatmap_chart`` 拆出，控 120 行）。"""
    del grid_w, grid_h                      # 仅用于调用方布局，绘制不需要
    nrows = len(rows)
    ncols = max(len(row) for row in rows)
    left = 0
    if row_labels:
        left = max((text_width(label) for label in row_labels), default=0) + 1
    title_h = 1 if title else 0
    plot_h = height - title_h - (1 if col_labels else 0) - 1

    if title:
        _put_aligned(canvas, width // 2, 0, title, TITLE, align="center")

    if row_labels:
        for row_index, label in enumerate(row_labels[:nrows]):
            y0 = grid_y + row_index * scale_y
            center = y0 + (scale_y - 1) // 2
            _put_aligned(canvas, left - 2, center, label, LABEL, align="right")

    if col_labels:
        label_row = title_h + plot_h
        spans: list[tuple[int, int]] = []
        for col_index, label in enumerate(col_labels[:ncols]):
            x0 = grid_x + col_index * scale_x
            center = x0 + scale_x // 2
            text = _clip_text(label, max(1, width - 1))
            text_w = text_width(text)
            start = max(0, min(center - text_w // 2, canvas.width - text_w))
            if _overlaps(spans, start, text_w):
                continue
            spans.append((start, start + text_w))
            canvas.put_text(start, label_row, text, fg=LABEL)

    _draw_legend(canvas, height - 1, 0, width, low, high, cmap)

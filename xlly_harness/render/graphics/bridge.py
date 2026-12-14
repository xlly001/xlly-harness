"""``data_table`` → 盲文柱状图帧（TUI 主渲染链的唯一图形接入点）。

纯函数：输入工具卡的表格块（``headers`` / ``rows``）+ 当前真实列数，
输出可直接拼进帧的文本行；不写 stdout、不落盘、不改全局状态。

失败策略：任何一步不成立（开关关闭 / 屏幕太窄 / 没有可画的数值列 /
绘图抛错）都返回 ``None``，调用方原样回退既有文字表格 —— 图形化只做
「有则更好」，绝不允许它影响现有输出。
"""

from __future__ import annotations

import math
import re
from typing import Any, Mapping, Optional, Sequence

from .canvas import BRAILLE, ColorMode
from .charts import bar_chart
from .settings import is_enabled

#: 窄屏阈值：真实列数低于它就不画图（宁可文字表格，也不画一张糊掉的图）。
MIN_COLS = 40
#: 图形宽度上限（与 INTEGRATION.md G3 §5.1 一致）；真实列数更窄时取更窄。
MAX_COLS = 80
#: 与工具卡正文同一条缩进。
INDENT = "   "
MIN_HEIGHT = 6
MAX_HEIGHT = 12
#: 缓存条目上限：同一帧里同表多宽渲染时避免重复栅格化。
CACHE_LIMIT = 32

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_CACHE: "dict[tuple, list[str]]" = {}


def _clean(text: object) -> str:
    """清掉控制字符（数据里混进 ESC 会把终端状态搞乱）。"""
    return _CONTROL_RE.sub("", str(text if text is not None else ""))


def _to_number(cell: object) -> Optional[float]:
    """把 ``present`` 已格式化的单元格还原成数值；不是数字返回 None。"""
    if isinstance(cell, bool):
        return None
    if isinstance(cell, (int, float)):
        value = float(cell)
        return value if math.isfinite(value) else None
    text = _clean(cell).strip()
    if not text:
        return None
    if text.endswith("%"):
        text = text[:-1]
    text = text.replace(",", "")
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _column_values(rows: Sequence[Sequence[object]], col: int) -> list[Optional[float]]:
    return [_to_number(row[col]) if col < len(row) else None for row in rows]


def pick_series(
    block: Mapping[str, Any],
) -> Optional[tuple[list[str], list[Optional[float]]]]:
    """挑第一个「数值占比 ≥ 60% 且至少 2 个有效值」的列。

    返回 ``(labels, values)``；标签优先取该行第一个非数值列，取不到就用
    行号。整张表没有可用数值列时返回 ``None``（比如全文本的结果）。
    """
    rows = [list(r) for r in (block.get("rows") or []) if isinstance(r, (list, tuple))]
    if len(rows) < 2:
        return None
    ncols = max(len(r) for r in rows)
    for col in range(ncols):
        values = _column_values(rows, col)
        nums = [v for v in values if v is not None]
        if len(nums) < 2 or len(nums) / len(values) < 0.6:
            continue
        label_col = None
        for other in range(ncols):
            if other == col:
                continue
            cells = [_clean(r[other]).strip() for r in rows if other < len(r)]
            if cells and all(_to_number(c) is None for c in cells):
                label_col = other
                break
        labels = []
        for idx, row in enumerate(rows):
            if label_col is not None and label_col < len(row):
                labels.append(_clean(row[label_col]).strip()[:10] or str(idx + 1))
            else:
                labels.append(str(idx + 1))
        return labels, values
    return None


def _render(
    labels: list[str],
    values: list[Optional[float]],
    width: int,
    height: int,
    color_mode: ColorMode,
    use_color: bool,
) -> list[str]:
    result = bar_chart(
        labels,
        values,
        width=width,
        height=height,
        backend=BRAILLE,
        mode=color_mode,
        title="",
        x_label="",
        y_label="",
        empty_text="",
    )
    text = result.canvas.to_ansi() if use_color else result.canvas.to_plain()
    lines = [INDENT + ln.rstrip() for ln in text.split("\n")]
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def table_chart_lines(
    block: Mapping[str, Any],
    cols: int,
    *,
    mode: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    color_mode: object = ColorMode.TRUECOLOR,
    use_color: bool = True,
) -> Optional[list[str]]:
    """把表格块画成盲文柱状图；不适用时返回 ``None``。

    ``cols`` 是终端**真实列数**（不是消息逻辑宽度）；宽度直接跟着它走，
    上限 80，低于 :data:`MIN_COLS` 不画。
    """
    if not is_enabled(mode, env):
        return None
    try:
        real = int(cols)
    except (TypeError, ValueError):
        return None
    if real < MIN_COLS:
        return None
    series = pick_series(block)
    if series is None:
        return None
    labels, values = series
    width = max(16, min(MAX_COLS, real) - len(INDENT))
    height = max(MIN_HEIGHT, min(MAX_HEIGHT, len(values) + 3))
    try:
        cmode = ColorMode.coerce(color_mode)
    except (ValueError, TypeError):
        return None
    key = (
        "braille",
        tuple(labels),
        tuple(values),
        width,
        height,
        cmode.value,
        bool(use_color),
    )
    cached = _CACHE.get(key)
    if cached is not None:
        return list(cached)
    try:
        lines = _render(labels, values, width, height, cmode, bool(use_color))
    except (ValueError, TypeError, ZeroDivisionError):
        return None
    if len(_CACHE) >= CACHE_LIMIT:
        _CACHE.clear()
    _CACHE[key] = list(lines)
    return lines

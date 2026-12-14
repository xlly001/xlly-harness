"""SVG 子集解析与终端栅格化（纯标准库，路线 A 的矢量入口）。

覆盖范围（其余一律显式报“不支持”，不静默画错）：

- 元素：``svg`` / ``g`` / ``path`` / ``line`` / ``polyline`` / ``polygon`` /
  ``rect``（含 ``rx``/``ry`` 圆角） / ``circle`` / ``ellipse``；
- 路径命令：``M L H V C S Q T A Z`` 及其小写相对形式；
- 变换：``translate`` / ``scale`` / ``rotate`` / ``matrix``，``<g>`` 上可累加；
- 样式：``fill`` / ``stroke`` / ``stroke-width``，支持 ``#rgb`` / ``#rrggbb`` /
  ``rgb()`` / 常见颜色名 / ``none``，也支持内联 ``style="fill:...;stroke:..."``；
- 非视觉元素 ``title`` / ``desc`` / ``metadata`` / ``defs`` 直接跳过。

栅格化策略：所有几何先展平成折线，再按“固定空间步长”采样曲线
（贝塞尔按控制多边形长度、圆弧按 5° 角步），最后映射到点阵画布。
填充用奇偶规则扫描线，描边用 Bresenham 直线并带方头粗细。

已知近似（会在 ``SvgDocument.notes`` 里记录）：
- 忽略 ``opacity`` / ``fill-opacity`` / ``stroke-opacity``；
- 忽略 ``preserveAspectRatio``，一律按 ``viewBox`` 等比居中（contain）；
- 不支持渐变、图案、裁剪、遮罩、``<use>``、文本与滤镜。
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Optional, Sequence

from .canvas import (
    BRAILLE,
    Backend,
    Canvas,
    Color,
    ColorMode,
    DotCanvas,
    dot_canvas,
    draw_line,
    render_dots,
)


class SvgError(ValueError):
    """SVG 语法或数值错误。"""


class SvgUnsupportedError(SvgError):
    """遇到本子集不支持的 SVG 特性；必须显式暴露给调用方。"""


# ---------------------------------------------------------------------------
# 仿射矩阵
# ---------------------------------------------------------------------------

Matrix = tuple[float, float, float, float, float, float]
IDENTITY: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def matrix_mul(outer: Matrix, inner: Matrix) -> Matrix:
    """返回 ``outer ∘ inner``：先应用 inner，再应用 outer。"""
    a1, b1, c1, d1, e1, f1 = outer
    a2, b2, c2, d2, e2, f2 = inner
    return (
        a1 * a2 + c1 * b2,
        b1 * a2 + d1 * b2,
        a1 * c2 + c1 * d2,
        b1 * c2 + d1 * d2,
        a1 * e2 + c1 * f2 + e1,
        b1 * e2 + d1 * f2 + f1,
    )


def apply_matrix(m: Matrix, x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = m
    return a * x + c * y + e, b * x + d * y + f


def matrix_scale(m: Matrix) -> float:
    """矩阵的平均线性缩放（用行列式开方，旋转不影响估计）。"""
    a, b, c, d, _, _ = m
    det = abs(a * d - b * c)
    return math.sqrt(det) if det > 0 else 1.0


_TRANSFORM_RE = re.compile(r"([A-Za-z]+)\s*\(([^)]*)\)")


def parse_transform(text: Optional[str]) -> Matrix:
    """解析 ``translate/scale/rotate/matrix`` 串，按书写顺序累乘。"""
    if not text or not text.strip():
        return IDENTITY
    result = IDENTITY
    for name, raw in _TRANSFORM_RE.findall(text):
        numbers = _numbers(raw)
        key = name.strip().lower()
        if key == "translate":
            if not numbers:
                raise SvgError("translate 缺少参数")
            tx = numbers[0]
            ty = numbers[1] if len(numbers) > 1 else 0.0
            local: Matrix = (1.0, 0.0, 0.0, 1.0, tx, ty)
        elif key == "scale":
            if not numbers:
                raise SvgError("scale 缺少参数")
            sx = numbers[0]
            sy = numbers[1] if len(numbers) > 1 else sx
            local = (sx, 0.0, 0.0, sy, 0.0, 0.0)
        elif key == "rotate":
            if not numbers:
                raise SvgError("rotate 缺少角度")
            angle = math.radians(numbers[0])
            cos_a, sin_a = math.cos(angle), math.sin(angle)
            local = (cos_a, sin_a, -sin_a, cos_a, 0.0, 0.0)
            if len(numbers) >= 3:
                cx, cy = numbers[1], numbers[2]
                to_origin: Matrix = (1.0, 0.0, 0.0, 1.0, -cx, -cy)
                back: Matrix = (1.0, 0.0, 0.0, 1.0, cx, cy)
                local = matrix_mul(back, matrix_mul(local, to_origin))
        elif key == "matrix":
            if len(numbers) != 6:
                raise SvgError("matrix 需要 6 个参数")
            local = tuple(numbers)  # type: ignore[assignment]
        else:
            raise SvgUnsupportedError(f"不支持的 transform：{name}")
        result = matrix_mul(result, local)
    leftover = _TRANSFORM_RE.sub("", text).strip().strip(",")
    if leftover:
        raise SvgError(f"无法解析的 transform 片段：{leftover!r}")
    return result


# ---------------------------------------------------------------------------
# 数值 / 颜色 / 长度
# ---------------------------------------------------------------------------

_NUMBER_RE = re.compile(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")


def _numbers(text: str) -> list[float]:
    return [float(item) for item in _NUMBER_RE.findall(text or "")]


_LENGTH_RE = re.compile(r"^\s*([-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?)\s*([a-zA-Z%]*)\s*$")

_LENGTH_UNITS = {
    "": 1.0,
    "px": 1.0,
    "pt": 96.0 / 72.0,
    "pc": 16.0,
    "mm": 96.0 / 25.4,
    "cm": 96.0 / 2.54,
    "in": 96.0,
}


def parse_length(value: Optional[str], default: Optional[float] = None) -> Optional[float]:
    """把 SVG 长度转成用户单位；百分比返回 None（由调用方决定回退）。"""
    if value is None:
        return default
    match = _LENGTH_RE.match(value)
    if not match:
        raise SvgError(f"无法解析的长度：{value!r}")
    number, unit = match.group(1), match.group(2).lower()
    if unit == "%":
        return None
    if unit not in _LENGTH_UNITS:
        raise SvgUnsupportedError(f"不支持的长度单位：{unit!r}")
    return float(number) * _LENGTH_UNITS[unit]


_NAMED_COLORS: dict[str, tuple[int, int, int]] = {
    "black": (0, 0, 0),
    "white": (255, 255, 255),
    "red": (255, 0, 0),
    "green": (0, 128, 0),
    "lime": (0, 255, 0),
    "blue": (0, 0, 255),
    "yellow": (255, 255, 0),
    "cyan": (0, 255, 255),
    "aqua": (0, 255, 255),
    "magenta": (255, 0, 255),
    "fuchsia": (255, 0, 255),
    "orange": (255, 165, 0),
    "purple": (128, 0, 128),
    "gray": (128, 128, 128),
    "grey": (128, 128, 128),
    "silver": (192, 192, 192),
    "maroon": (128, 0, 0),
    "olive": (128, 128, 0),
    "navy": (0, 0, 128),
    "teal": (0, 128, 128),
    "pink": (255, 192, 203),
    "gold": (255, 215, 0),
}

_RGB_RE = re.compile(r"^rgba?\(([^)]*)\)$", re.IGNORECASE)


def parse_color(value: Optional[str], default: Optional[Color] = None) -> Optional[Color]:
    """解析颜色；``none`` 返回 None。未知写法一律报不支持。"""
    if value is None:
        return default
    text = value.strip()
    if not text:
        return default
    lower = text.lower()
    if lower in ("none", "transparent"):
        return None
    if lower.startswith("url("):
        raise SvgUnsupportedError(f"不支持渐变/图案引用：{text}")
    match = _RGB_RE.match(lower)
    if match:
        parts = [part for part in re.split(r"[,\s/]+", match.group(1).strip()) if part]
        if len(parts) < 3:
            raise SvgError(f"rgb() 参数不足：{text}")
        channels = []
        for part in parts[:3]:
            if part.endswith("%"):
                channels.append(round(float(part[:-1]) * 255 / 100))
            else:
                channels.append(round(float(part)))
        return Color(*channels)
    if text.startswith("#"):
        digits = text[1:]
        if len(digits) in (3, 4):
            digits = "".join(ch * 2 for ch in digits)
        if len(digits) not in (6, 8):
            raise SvgError(f"非法十六进制颜色：{text}")
        return Color(int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16))
    if lower in _NAMED_COLORS:
        return Color(*_NAMED_COLORS[lower])
    if lower == "currentcolor":
        return Color(0, 0, 0)
    raise SvgUnsupportedError(f"不支持的颜色写法：{text}")


# ---------------------------------------------------------------------------
# 样式
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Style:
    fill: Optional[Color] = Color(0, 0, 0)
    stroke: Optional[Color] = None
    stroke_width: float = 1.0


_DEFAULT_STYLE = Style()


def _parse_inline_style(text: Optional[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    if not text:
        return result
    for chunk in text.split(";"):
        if ":" not in chunk:
            continue
        key, value = chunk.split(":", 1)
        result[key.strip().lower()] = value.strip()
    return result


def _style_from_element(elem: ET.Element, parent: Style, notes: list[str]) -> Style:
    attrs = dict(elem.attrib)
    attrs.update(_parse_inline_style(attrs.get("style")))
    fill = parse_color(attrs["fill"]) if "fill" in attrs else parent.fill
    stroke = parse_color(attrs["stroke"]) if "stroke" in attrs else parent.stroke
    width = parent.stroke_width
    if "stroke-width" in attrs:
        parsed = parse_length(attrs["stroke-width"], 1.0)
        width = parsed if parsed is not None else 1.0
    for key in ("opacity", "fill-opacity", "stroke-opacity"):
        if key in attrs:
            notes.append(f"忽略 {key}={attrs[key]}")
    return Style(fill=fill, stroke=stroke, stroke_width=width)


# ---------------------------------------------------------------------------
# 路径命令与展平
# ---------------------------------------------------------------------------


@dataclass
class Shape:
    """一条已展平前的几何：路径命令 + 变换 + 样式。"""

    commands: list[tuple[str, tuple[float, ...]]]
    matrix: Matrix = IDENTITY
    style: Style = _DEFAULT_STYLE
    order: int = 0

    @property
    def scale(self) -> float:
        return matrix_scale(self.matrix)

    def flatten(self, step: float) -> list[tuple[list[tuple[float, float]], bool]]:
        """把命令展平成子路径折线列表；``step`` 是用户坐标下的采样步长。"""
        step = max(step, 1e-6)
        subpaths: list[tuple[list[tuple[float, float]], bool]] = []
        points: list[tuple[float, float]] = []
        start = (0.0, 0.0)
        current = (0.0, 0.0)
        last_cubic: Optional[tuple[float, float]] = None
        last_quad: Optional[tuple[float, float]] = None

        def flush(closed: bool) -> None:
            if len(points) >= 2:
                subpaths.append((list(points), closed))
            points.clear()

        for cmd, params in self.commands:
            if cmd == "M":
                flush(False)
                current = (params[0], params[1])
                start = current
                points.extend([current])
                last_cubic = last_quad = None
            elif cmd == "L":
                current = (params[0], params[1])
                points.append(current)
                last_cubic = last_quad = None
            elif cmd == "H":
                current = (params[0], current[1])
                points.append(current)
                last_cubic = last_quad = None
            elif cmd == "V":
                current = (current[0], params[0])
                points.append(current)
                last_cubic = last_quad = None
            elif cmd == "C":
                p1 = (params[0], params[1])
                p2 = (params[2], params[3])
                end = (params[4], params[5])
                length = _dist(current, p1) + _dist(p1, p2) + _dist(p2, end)
                for point in _sample_cubic(current, p1, p2, end, _steps(length, step)):
                    points.append(point)
                last_cubic, last_quad = p2, None
                current = end
            elif cmd == "S":
                p1 = (
                    (2 * current[0] - last_cubic[0], 2 * current[1] - last_cubic[1])
                    if last_cubic
                    else current
                )
                p2 = (params[0], params[1])
                end = (params[2], params[3])
                length = _dist(current, p1) + _dist(p1, p2) + _dist(p2, end)
                for point in _sample_cubic(current, p1, p2, end, _steps(length, step)):
                    points.append(point)
                last_cubic, last_quad = p2, None
                current = end
            elif cmd == "Q":
                control = (params[0], params[1])
                end = (params[2], params[3])
                length = _dist(current, control) + _dist(control, end)
                for point in _sample_quad(current, control, end, _steps(length, step)):
                    points.append(point)
                last_quad, last_cubic = control, None
                current = end
            elif cmd == "T":
                control = (
                    (2 * current[0] - last_quad[0], 2 * current[1] - last_quad[1])
                    if last_quad
                    else current
                )
                end = (params[0], params[1])
                length = _dist(current, control) + _dist(control, end)
                for point in _sample_quad(current, control, end, _steps(length, step)):
                    points.append(point)
                last_quad, last_cubic = control, None
                current = end
            elif cmd == "A":
                end = (params[5], params[6])
                for point in _sample_arc(
                    current,
                    params[0],
                    params[1],
                    params[2],
                    bool(int(params[3])),
                    bool(int(params[4])),
                    end,
                ):
                    points.append(point)
                last_cubic = last_quad = None
                current = end
            elif cmd == "Z":
                if points and _dist(points[-1], start) > 1e-9:
                    points.append(start)
                flush(True)
                current = start
                last_cubic = last_quad = None
            else:  # pragma: no cover - 解析阶段已拦截
                raise SvgUnsupportedError(f"不支持的路径命令：{cmd}")

        flush(False)
        return subpaths


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _steps(length: float, step: float) -> int:
    return max(4, min(200, int(math.ceil(length / step))))


def _sample_cubic(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    steps: int,
) -> list[tuple[float, float]]:
    result = []
    for index in range(1, steps + 1):
        t = index / steps
        mt = 1 - t
        x = mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0]
        y = mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1]
        result.append((x, y))
    return result


def _sample_quad(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    steps: int,
) -> list[tuple[float, float]]:
    result = []
    for index in range(1, steps + 1):
        t = index / steps
        mt = 1 - t
        x = mt**2 * p0[0] + 2 * mt * t * p1[0] + t**2 * p2[0]
        y = mt**2 * p0[1] + 2 * mt * t * p1[1] + t**2 * p2[1]
        result.append((x, y))
    return result


def _sample_arc(
    p0: tuple[float, float],
    rx: float,
    ry: float,
    rotation_deg: float,
    large_arc: bool,
    sweep: bool,
    p1: tuple[float, float],
) -> list[tuple[float, float]]:
    """端点参数 → 圆心参数，再按 5° 固定角步采样。"""
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0 or (p0[0] == p1[0] and p0[1] == p1[1]):
        return [p1]

    phi = math.radians(rotation_deg % 360)
    cos_phi, sin_phi = math.cos(phi), math.sin(phi)
    dx2 = (p0[0] - p1[0]) / 2
    dy2 = (p0[1] - p1[1]) / 2
    x1p = cos_phi * dx2 + sin_phi * dy2
    y1p = -sin_phi * dx2 + cos_phi * dy2

    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1:
        factor = math.sqrt(lam)
        rx *= factor
        ry *= factor

    numerator = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    denominator = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    if denominator == 0:
        return [p1]
    coefficient = math.sqrt(max(0.0, numerator / denominator))
    if large_arc == sweep:
        coefficient = -coefficient
    cxp = coefficient * rx * y1p / ry
    cyp = -coefficient * ry * x1p / rx
    cx = cos_phi * cxp - sin_phi * cyp + (p0[0] + p1[0]) / 2
    cy = sin_phi * cxp + cos_phi * cyp + (p0[1] + p1[1]) / 2

    theta1 = math.atan2((y1p - cyp) / ry, (x1p - cxp) / rx)
    theta2 = math.atan2((-y1p - cyp) / ry, (-x1p - cxp) / rx)
    delta = theta2 - theta1
    if sweep and delta < 0:
        delta += 2 * math.pi
    elif not sweep and delta > 0:
        delta -= 2 * math.pi

    step = math.radians(5)
    count = max(2, int(math.ceil(abs(delta) / step)))
    result = []
    for index in range(1, count + 1):
        theta = theta1 + delta * index / count
        x = cx + rx * math.cos(theta) * cos_phi - ry * math.sin(theta) * sin_phi
        y = cy + rx * math.cos(theta) * sin_phi + ry * math.sin(theta) * cos_phi
        result.append((x, y))
    return result


# ---------------------------------------------------------------------------
# 元素 → 路径命令
# ---------------------------------------------------------------------------

_VISUAL_TAGS = {"path", "line", "polyline", "polygon", "rect", "circle", "ellipse"}
_IGNORED_TAGS = {"title", "desc", "metadata", "defs", "namedview"}
_UNSUPPORTED_TAGS = {
    "text",
    "tspan",
    "textpath",
    "image",
    "use",
    "style",
    "script",
    "foreignobject",
    "animate",
    "animatetransform",
    "animatemotion",
    "set",
    "marker",
    "pattern",
    "lineargradient",
    "radialgradient",
    "filter",
    "clippath",
    "mask",
    "symbol",
    "switch",
}


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if "}" in tag else tag.lower()


def _attr(elem: ET.Element, name: str) -> Optional[str]:
    if name in elem.attrib:
        return elem.attrib[name]
    for key, value in elem.attrib.items():
        if _local_name(key) == name:
            return value
    return None


def _points_list(text: Optional[str]) -> list[tuple[float, float]]:
    numbers = _numbers(text or "")
    if len(numbers) % 2:
        raise SvgError(f"点列坐标个数必须为偶数：{text!r}")
    return [(numbers[i], numbers[i + 1]) for i in range(0, len(numbers), 2)]


def _rect_commands(x: float, y: float, w: float, h: float, rx: float, ry: float) -> list[tuple[str, tuple[float, ...]]]:
    if w <= 0 or h <= 0:
        raise SvgError(f"rect 宽高必须为正：{w}x{h}")
    rx = min(rx, w / 2)
    ry = min(ry, h / 2)
    if rx <= 0 or ry <= 0:
        return [("M", (x, y)), ("L", (x + w, y)), ("L", (x + w, y + h)), ("L", (x, y + h)), ("Z", ())]
    return [
        ("M", (x + rx, y)),
        ("L", (x + w - rx, y)),
        ("A", (rx, ry, 0.0, 0.0, 1.0, x + w, y + ry)),
        ("L", (x + w, y + h - ry)),
        ("A", (rx, ry, 0.0, 0.0, 1.0, x + w - rx, y + h)),
        ("L", (x + rx, y + h)),
        ("A", (rx, ry, 0.0, 0.0, 1.0, x, y + h - ry)),
        ("L", (x, y + ry)),
        ("A", (rx, ry, 0.0, 0.0, 1.0, x + rx, y)),
        ("Z", ()),
    ]


def _ellipse_commands(cx: float, cy: float, rx: float, ry: float) -> list[tuple[str, tuple[float, ...]]]:
    if rx <= 0 or ry <= 0:
        raise SvgError(f"ellipse 半径必须为正：{rx}x{ry}")
    k = 0.5522847498307936
    ox, oy = rx * k, ry * k
    return [
        ("M", (cx + rx, cy)),
        ("C", (cx + rx, cy + oy, cx + ox, cy + ry, cx, cy + ry)),
        ("C", (cx - ox, cy + ry, cx - rx, cy + oy, cx - rx, cy)),
        ("C", (cx - rx, cy - oy, cx - ox, cy - ry, cx, cy - ry)),
        ("C", (cx + ox, cy - ry, cx + rx, cy - oy, cx + rx, cy)),
        ("Z", ()),
    ]


_PATH_TOKEN_RE = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")

_PATH_PARAM_COUNT = {
    "M": 2,
    "L": 2,
    "H": 1,
    "V": 1,
    "C": 6,
    "S": 4,
    "Q": 4,
    "T": 2,
    "A": 7,
}


def parse_path_data(text: str) -> list[tuple[str, tuple[float, ...]]]:
    """把 ``d`` 属性解析成绝对坐标命令序列。"""
    tokens = list(_PATH_TOKEN_RE.finditer(text or ""))
    # 校验 token 之间只允许空白或逗号
    cursor = 0
    for match in tokens:
        gap = text[cursor:match.start()]
        if gap.strip(" \t\r\n,"):
            raise SvgError(f"路径中出现无法识别的片段：{gap!r}")
        cursor = match.end()
    if text[cursor:].strip(" \t\r\n,"):
        raise SvgError(f"路径尾部出现无法识别的片段：{text[cursor:]!r}")

    commands: list[tuple[str, tuple[float, ...]]] = []
    index = 0
    current = (0.0, 0.0)
    start = (0.0, 0.0)
    command: Optional[str] = None

    while index < len(tokens):
        token = tokens[index].group(0)
        if token.isalpha():
            command = token
            index += 1
            if command in "Zz":
                commands.append(("Z", ()))
                current = start
                command = None
                continue
        if command is None:
            raise SvgError("路径数值前缺少命令字母")
        upper = command.upper()
        count = _PATH_PARAM_COUNT[upper]
        if index + count > len(tokens):
            raise SvgError(f"命令 {command} 参数不足")
        values: list[float] = []
        for offset in range(count):
            raw = tokens[index + offset].group(0)
            if raw.isalpha():
                raise SvgError(f"命令 {command} 参数不足")
            values.append(float(raw))
        index += count

        relative = command.islower()
        if upper == "M":
            point = (
                current[0] + values[0] if relative else values[0],
                current[1] + values[1] if relative else values[1],
            )
            commands.append(("M", point))
            current = point
            start = point
            # 后续坐标对按隐式 lineto 处理
            command = "l" if relative else "L"
        elif upper == "L":
            point = (
                current[0] + values[0] if relative else values[0],
                current[1] + values[1] if relative else values[1],
            )
            commands.append(("L", point))
            current = point
        elif upper == "H":
            x = current[0] + values[0] if relative else values[0]
            commands.append(("H", (x,)))
            current = (x, current[1])
        elif upper == "V":
            y = current[1] + values[0] if relative else values[0]
            commands.append(("V", (y,)))
            current = (current[0], y)
        elif upper == "C":
            points = [
                (current[0] + values[i] if relative else values[i], current[1] + values[i + 1] if relative else values[i + 1])
                for i in (0, 2, 4)
            ]
            commands.append(("C", (points[0][0], points[0][1], points[1][0], points[1][1], points[2][0], points[2][1])))
            current = points[2]
        elif upper == "S":
            points = [
                (current[0] + values[0] if relative else values[0], current[1] + values[1] if relative else values[1]),
                (current[0] + values[2] if relative else values[2], current[1] + values[3] if relative else values[3]),
            ]
            commands.append(("S", (points[0][0], points[0][1], points[1][0], points[1][1])))
            current = points[1]
        elif upper == "Q":
            points = [
                (current[0] + values[0] if relative else values[0], current[1] + values[1] if relative else values[1]),
                (current[0] + values[2] if relative else values[2], current[1] + values[3] if relative else values[3]),
            ]
            commands.append(("Q", (points[0][0], points[0][1], points[1][0], points[1][1])))
            current = points[1]
        elif upper == "T":
            point = (
                current[0] + values[0] if relative else values[0],
                current[1] + values[1] if relative else values[1],
            )
            commands.append(("T", point))
            current = point
        elif upper == "A":
            end = (
                current[0] + values[5] if relative else values[5],
                current[1] + values[6] if relative else values[6],
            )
            commands.append(("A", (values[0], values[1], values[2], values[3], values[4], end[0], end[1])))
            current = end
        else:  # pragma: no cover
            raise SvgUnsupportedError(f"不支持的路径命令：{command}")
    return commands


# ---------------------------------------------------------------------------
# 文档模型
# ---------------------------------------------------------------------------


@dataclass
class SvgDocument:
    viewbox: tuple[float, float, float, float]
    shapes: list[Shape] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    width: Optional[float] = None
    height: Optional[float] = None


def parse_svg(text: str) -> SvgDocument:
    """解析 SVG 文本；遇到不支持的元素/属性抛 ``SvgUnsupportedError``。"""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise SvgError(f"SVG 不是合法 XML：{exc}") from exc
    if _local_name(root.tag) != "svg":
        raise SvgError(f"根元素不是 <svg>：{root.tag}")

    notes: list[str] = []
    viewbox_attr = _attr(root, "viewBox")
    width = parse_length(_attr(root, "width"))
    height = parse_length(_attr(root, "height"))
    if viewbox_attr:
        numbers = _numbers(viewbox_attr)
        if len(numbers) != 4:
            raise SvgError(f"viewBox 需要 4 个数值：{viewbox_attr!r}")
        viewbox = numbers[0], numbers[1], numbers[2], numbers[3]
        if viewbox[2] <= 0 or viewbox[3] <= 0:
            raise SvgError(f"viewBox 宽高必须为正：{viewbox_attr!r}")
    elif width and height:
        viewbox = 0.0, 0.0, width, height
    else:
        notes.append("缺少 viewBox 与 width/height，按 300×150 处理")
        viewbox = 0.0, 0.0, 300.0, 150.0

    document = SvgDocument(viewbox=viewbox, notes=notes, width=width, height=height)
    root_style = _style_from_element(root, _DEFAULT_STYLE, notes)
    order = [0]

    def walk(elem: ET.Element, matrix: Matrix, parent_style: Style) -> None:
        tag = _local_name(elem.tag)
        if tag in _IGNORED_TAGS:
            return
        if tag in _UNSUPPORTED_TAGS:
            raise SvgUnsupportedError(f"不支持的 SVG 元素：<{tag}>")
        if tag == "svg":
            local_style = _style_from_element(elem, parent_style, notes)
            local_matrix = matrix_mul(matrix, parse_transform(_attr(elem, "transform")))
            for child in list(elem):
                walk(child, local_matrix, local_style)
            return
        if tag == "g":
            local_style = _style_from_element(elem, parent_style, notes)
            local_matrix = matrix_mul(matrix, parse_transform(_attr(elem, "transform")))
            for child in list(elem):
                walk(child, local_matrix, local_style)
            return
        if tag not in _VISUAL_TAGS:
            raise SvgUnsupportedError(f"不支持的 SVG 元素：<{tag}>")

        style = _style_from_element(elem, parent_style, notes)
        local_matrix = matrix_mul(matrix, parse_transform(_attr(elem, "transform")))
        commands: list[tuple[str, tuple[float, ...]]] = []

        if tag == "path":
            commands = parse_path_data(_attr(elem, "d") or "")
        elif tag == "line":
            x1 = parse_length(_attr(elem, "x1"), 0.0) or 0.0
            y1 = parse_length(_attr(elem, "y1"), 0.0) or 0.0
            x2 = parse_length(_attr(elem, "x2"), 0.0) or 0.0
            y2 = parse_length(_attr(elem, "y2"), 0.0) or 0.0
            commands = [("M", (x1, y1)), ("L", (x2, y2))]
        elif tag in ("polyline", "polygon"):
            points = _points_list(_attr(elem, "points"))
            if not points:
                return
            commands = [("M", points[0])] + [("L", point) for point in points[1:]]
            if tag == "polygon":
                commands.append(("Z", ()))
        elif tag == "rect":
            x = parse_length(_attr(elem, "x"), 0.0) or 0.0
            y = parse_length(_attr(elem, "y"), 0.0) or 0.0
            w = parse_length(_attr(elem, "width"), 0.0) or 0.0
            h = parse_length(_attr(elem, "height"), 0.0) or 0.0
            rx = parse_length(_attr(elem, "rx"))
            ry = parse_length(_attr(elem, "ry"))
            rx = rx if rx is not None else (ry if ry is not None else 0.0)
            ry = ry if ry is not None else rx
            commands = _rect_commands(x, y, w, h, rx, ry)
        elif tag == "circle":
            cx = parse_length(_attr(elem, "cx"), 0.0) or 0.0
            cy = parse_length(_attr(elem, "cy"), 0.0) or 0.0
            r = parse_length(_attr(elem, "r"), 0.0) or 0.0
            commands = _ellipse_commands(cx, cy, r, r)
        else:  # ellipse
            cx = parse_length(_attr(elem, "cx"), 0.0) or 0.0
            cy = parse_length(_attr(elem, "cy"), 0.0) or 0.0
            rx = parse_length(_attr(elem, "rx"), 0.0) or 0.0
            ry = parse_length(_attr(elem, "ry"), 0.0) or 0.0
            commands = _ellipse_commands(cx, cy, rx, ry)

        if commands:
            document.shapes.append(Shape(commands=commands, matrix=local_matrix, style=style, order=order[0]))
            order[0] += 1

    walk(root, IDENTITY, root_style)
    return document


# ---------------------------------------------------------------------------
# 光栅化
# ---------------------------------------------------------------------------


def _fill_polygons(
    dots: DotCanvas,
    polygons: Sequence[tuple[list[tuple[float, float]], bool]],
    color: Color,
) -> None:
    """奇偶规则扫描线填充；支持一条路径里的多个子路径（挖洞）。"""
    edges: list[tuple[float, float, float, float]] = []
    for points, closed in polygons:
        count = len(points)
        if count < 2:
            continue
        # SVG 填充会把未闭合子路径隐式闭合，这里始终补上收尾边。
        for index in range(count):
            x1, y1 = points[index]
            x2, y2 = points[(index + 1) % count]
            if y1 == y2:
                continue
            edges.append((x1, y1, x2, y2))
    if not edges:
        return
    top = max(0, int(math.floor(min(min(e[1], e[3]) for e in edges))))
    bottom = min(dots.height - 1, int(math.ceil(max(max(e[1], e[3]) for e in edges))))
    for py in range(top, bottom + 1):
        center = py + 0.5
        crossings: list[float] = []
        for x1, y1, x2, y2 in edges:
            if (y1 <= center < y2) or (y2 <= center < y1):
                crossings.append(x1 + (center - y1) * (x2 - x1) / (y2 - y1))
        if len(crossings) < 2:
            continue
        crossings.sort()
        for index in range(0, len(crossings) - 1, 2):
            start = max(0, int(math.ceil(crossings[index])))
            end = min(dots.width - 1, int(math.ceil(crossings[index + 1])) - 1)
            for px in range(start, end + 1):
                dots.set_dot(px, py, color)


def _stroke_polyline(
    dots: DotCanvas,
    points: Sequence[tuple[float, float]],
    closed: bool,
    color: Color,
    thickness: int,
) -> None:
    if len(points) < 2:
        return
    pairs = len(points) if closed else len(points) - 1
    for index in range(pairs):
        x1, y1 = points[index]
        x2, y2 = points[(index + 1) % len(points)]
        draw_line(
            dots,
            int(round(x1)),
            int(round(y1)),
            int(round(x2)),
            int(round(y2)),
            color,
            thickness,
        )


def _covers_viewport(
    subpaths: Sequence[tuple[list[tuple[float, float]], bool]],
    viewport: tuple[float, float, float, float],
) -> bool:
    """判断是否是“整幅背景矩形”：单条闭合子路径且包围盒覆盖整个 viewBox 区域。"""
    if len(subpaths) != 1:
        return False
    points, closed = subpaths[0]
    if not closed or len(points) < 4:
        return False
    left, top, width, height = viewport
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    return (
        min(xs) <= left + 1.0
        and min(ys) <= top + 1.0
        and max(xs) >= left + width - 1.0
        and max(ys) >= top + height - 1.0
    )


def render_svg(
    svg_text: str,
    width_cells: int,
    height_cells: int,
    backend: Backend = BRAILLE,
    mode: ColorMode | str = ColorMode.TRUECOLOR,
    background: Optional[Color] = None,
) -> Canvas:
    """把 SVG 文本栅格化成终端字符画布。

    若 SVG 自带整幅底色矩形，会识别为画布背景色（用 ``bg`` 通道输出），
    而不是把整屏点阵涂满——这样纯文本预览下仍能看清图形轮廓。
    """
    document = parse_svg(svg_text)
    dots = dot_canvas(backend, width_cells, height_cells)
    background_color = background

    vx, vy, vw, vh = document.viewbox
    scale = min(dots.width / vw, dots.height / vh)
    offset_x = (dots.width - vw * scale) / 2 - vx * scale
    offset_y = (dots.height - vh * scale) / 2 - vy * scale
    viewport = (offset_x + vx * scale, offset_y + vy * scale, vw * scale, vh * scale)

    for shape in document.shapes:
        combined = matrix_mul((scale, 0.0, 0.0, scale, offset_x, offset_y), shape.matrix)
        effective_scale = max(1e-9, matrix_scale(combined))
        step = 1.5 / effective_scale
        subpaths = shape.flatten(step)
        if not subpaths:
            continue
        mapped: list[tuple[list[tuple[float, float]], bool]] = []
        for points, closed in subpaths:
            mapped.append(([apply_matrix(combined, x, y) for x, y in points], closed))
        if (
            background_color is None
            and shape.style.stroke is None
            and shape.style.fill is not None
            and _covers_viewport(mapped, viewport)
        ):
            background_color = shape.style.fill
            continue
        if shape.style.fill is not None:
            _fill_polygons(dots, mapped, shape.style.fill)
        if shape.style.stroke is not None:
            thickness = max(1, int(round(shape.style.stroke_width * effective_scale)))
            for points, closed in mapped:
                _stroke_polyline(dots, points, closed, shape.style.stroke, thickness)

    canvas = render_dots(dots, backend, mode)
    if background_color is not None:
        left = max(0, int(math.floor(viewport[0] / dots.sub_x)))
        top = max(0, int(math.floor(viewport[1] / dots.sub_y)))
        right = min(canvas.width, int(math.ceil((viewport[0] + viewport[2]) / dots.sub_x)))
        bottom = min(canvas.height, int(math.ceil((viewport[1] + viewport[3]) / dots.sub_y)))
        canvas.paint_background(background_color, left, top, right, bottom)
    return canvas


def svg_to_canvas(svg_text: str, width_cells: int, height_cells: int, **kwargs) -> Canvas:
    """``render_svg`` 的别名，语义更直白。"""
    return render_svg(svg_text, width_cells, height_cells, **kwargs)

# -*- coding: utf-8 -*-
"""SVG 子集光栅化（标准库 ``xml.etree``，零第三方 XML 库）。

支持的子集（其余一律进「未渲染元素清单」，绝不静默丢弃）
--------------------------------------------------------
  · 元素：``svg`` / ``g``（容器透传）/ ``rect`` / ``circle`` / ``line`` /
    ``polyline`` / ``polygon`` / ``path``；
  · 路径命令：``M`` / ``L`` / ``C`` / ``Z``（大写绝对、小写相对）；
  · 呈现属性：``fill`` / ``stroke`` / ``stroke-width``；
  · 坐标：``viewBox``（含 minx/miny 平移）与根 ``width`` / ``height``。

已知边界（如实登记，不假装完整）
--------------------------------
  · ``transform`` 不支持：元素（或整组）**跳过并进清单**，不按原坐标硬画；
  · 渐变 / 图案（``fill="url(#...)"``）不支持：该颜色通道跳过并进清单；
  · ``style`` 属性不解析（只认呈现属性），进 warnings；
  · 透明度（opacity / fill-opacity / stroke-opacity）按不透明绘制，进 warnings；
  · 复合路径按子路径**并集**填充，不区分奇偶/非零环绕；
  · 文本（``text`` / ``tspan``）与位图（``image``）不渲染，进清单。

像素断言口径
------------
光栅化按「像素中心是否落在图形内」采样；描边半宽取
``max(stroke_width/2, 半个像素的用户单位边长)``，保证细线至少占一格——
这是终端可读性的下限，不是几何误差。
"""
from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from . import blocks
from .blocks import Bitmap, Color

Point = Tuple[float, float]
Box = Tuple[float, float, float, float]
Segment = Tuple[float, float, float, float]


class SvgError(ValueError):
    """SVG 无法解析，或根元素不是 ``<svg>``。"""


#: 本渲染器真正绘制的元素。
SUPPORTED = ("rect", "circle", "line", "polyline", "polygon", "path")

#: 不参与绘制的定义类元素：跳过且不算「未渲染」（它们本来就不该出现在画布上）。
_NON_RENDERING = frozenset((
    "defs", "title", "desc", "metadata", "style", "lineargradient",
    "radialgradient", "pattern", "filter", "clippath", "mask", "symbol",
    "marker", "script", "animate", "animatetransform", "animatemotion",
))

_NAMED_COLORS = {
    "black": (0, 0, 0), "white": (255, 255, 255),
    "red": (255, 0, 0), "green": (0, 128, 0), "blue": (0, 0, 255),
    "gray": (128, 128, 128), "grey": (128, 128, 128),
    "yellow": (255, 255, 0), "orange": (255, 165, 0),
    "purple": (128, 0, 128), "pink": (255, 192, 203),
    "silver": (192, 192, 192), "navy": (0, 0, 128),
    "teal": (0, 128, 128), "maroon": (128, 0, 0),
    "olive": (128, 128, 0), "lime": (0, 255, 0),
    "aqua": (0, 255, 255), "cyan": (0, 255, 255),
    "fuchsia": (255, 0, 255), "magenta": (255, 0, 255),
}

_HEX_RE = re.compile(r"^#[0-9a-fA-F]{3,8}$")
_RGB_RE = re.compile(r"^rgba?\(\s*([0-9.]+)\s*,\s*([0-9.]+)\s*,\s*([0-9.]+)")
_PATH_TOKEN_RE = re.compile(
    r"[MmLlCcZzHhVvAaQqSsTt]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")

#: 支持的路径命令（其余命令 -> 整个 path 元素跳过并进清单）。
_PATH_OK = frozenset("MmLlCcZz")


@dataclass
class _SubPath:
    points: Tuple[Point, ...]
    closed: bool


@dataclass
class _Element:
    tag: str
    fill: Optional[Color]
    stroke: Optional[Color]
    stroke_width: float
    contains: Optional[Callable[[float, float], bool]]
    segments: Tuple[Segment, ...]
    bbox: Box


@dataclass(frozen=True)
class RasterResult:
    bitmap: Bitmap
    viewbox: Box
    unsupported: Tuple[str, ...]
    warnings: Tuple[str, ...]


@dataclass(frozen=True)
class SvgRender:
    lines: Tuple[str, ...]
    widths: Tuple[int, ...]
    unsupported: Tuple[str, ...]
    warnings: Tuple[str, ...]
    bitmap: Bitmap
    char_rows: int

    def text(self) -> str:
        return "\n".join(self.lines)


# ═══════════════════════════════════════════════════════
# 属性 / 坐标 / 颜色
# ═══════════════════════════════════════════════════════

def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _attr(attrs: Dict[str, str], name: str, default=None):
    """大小写不敏感取属性（HTML 来源会把 viewBox 变成 viewbox）。"""
    if name in attrs:
        return attrs[name]
    low = name.lower()
    for k, v in attrs.items():
        if k.lower() == low:
            return v
    return default


_LEN_RE = re.compile(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)")


def _num(value, default: Optional[float] = None) -> Optional[float]:
    """解析数值，允许 ``px`` / ``pt`` 单位；百分比与非法值返回 default。

    百分比依赖父容器尺寸，本渲染器没有布局引擎，**不能当用户单位硬读**
    （否则 ``width="50%"`` 会被误画成 50 像素）。
    """
    if value is None:
        return default
    s = str(value).strip()
    if s.endswith("%"):
        return default
    m = _LEN_RE.match(s)
    if not m:
        return default
    return float(m.group(1))


def _viewbox(root) -> Tuple[Box, List[str]]:
    warnings: List[str] = []
    raw = _attr(root.attrib, "viewBox")
    if raw:
        parts = [p for p in re.split(r"[,\s]+", raw.strip()) if p]
        if len(parts) == 4:
            try:
                vb = tuple(float(p) for p in parts)
            except ValueError:
                vb = None
            if vb and vb[2] > 0 and vb[3] > 0:
                return vb, warnings
        warnings.append("viewBox 无法解析：%r（改用 width/height）" % raw)
    w = _num(_attr(root.attrib, "width"))
    h = _num(_attr(root.attrib, "height"))
    if w and h and w > 0 and h > 0:
        return (0.0, 0.0, float(w), float(h)), warnings
    warnings.append("缺 viewBox 与可用 width/height，按 64×32 用户单位处理")
    return (0.0, 0.0, 64.0, 32.0), warnings


def _raster_size(vb: Box, width, height) -> Tuple[int, int]:
    vbw, vbh = vb[2], vb[3]
    if width is None and height is None:
        out_w = max(8, min(160, int(round(vbw))))
    elif width is None:
        out_w = max(1, int(round(float(height) * vbw / vbh)))
    else:
        out_w = max(1, int(width))
    if height is None:
        out_h = max(1, int(round(out_w * vbh / vbw)))
    else:
        out_h = max(1, int(height))
    return out_w, out_h


def _parse_color(value: str) -> Optional[Color]:
    """颜色解析：``none`` / 命名色 / #rgb / #rrggbb / #rrggbbaa / rgb()。"""
    v = (value or "").strip()
    low = v.lower()
    if not low or low in ("none", "transparent"):
        return None
    if low in _NAMED_COLORS:
        return _NAMED_COLORS[low]
    if _HEX_RE.match(v):
        h = v[1:]
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        elif len(h) == 4:              # #rgba -> 丢弃 alpha
            h = "".join(c * 2 for c in h[:3])
        elif len(h) == 8:              # #rrggbbaa -> 丢弃 alpha
            h = h[:6]
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    m = _RGB_RE.match(low)
    if m:
        vals = []
        for part in m.groups():
            n = float(part)
            vals.append(max(0, min(255, int(round(n)))))
        return (vals[0], vals[1], vals[2])
    raise ValueError(v)


def _paint(value, tag: str, name: str,
           unsupported: List[str], warnings: List[str]) -> Optional[Color]:
    v = "" if value is None else str(value).strip()
    if v.lower().startswith("url("):
        unsupported.append("<%s>：%s=%s（渐变/图案未支持，该通道跳过）"
                           % (tag, name, v))
        return None
    try:
        return _parse_color(v)
    except ValueError:
        warnings.append("<%s>：未知颜色 %r，按黑色绘制" % (tag, v))
        return (0, 0, 0)


def _stroke_width(value, tag: str, warnings: List[str]) -> float:
    n = _num(value, None)
    if n is None:
        if value not in (None, ""):
            warnings.append("<%s>：stroke-width=%r 无法解析，按 1" % (tag, value))
        return 1.0
    if n < 0:
        warnings.append("<%s>：stroke-width 为负，按 1" % tag)
        return 1.0
    return float(n)


# ═══════════════════════════════════════════════════════
# 几何
# ═══════════════════════════════════════════════════════

def _points(raw) -> List[Point]:
    if not raw:
        return []
    nums = [float(x) for x in re.findall(
        r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", str(raw))]
    out = []
    for i in range(0, len(nums) - 1, 2):
        out.append((nums[i], nums[i + 1]))
    return out


def _point_in_polygon(x: float, y: float, pts: Sequence[Point]) -> bool:
    """射线法（奇偶规则）。"""
    inside = False
    n = len(pts)
    j = n - 1
    for i in range(n):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if (yi > y) != (yj > y):
            xcross = (xj - xi) * (y - yi) / (yj - yi) + xi
            if x < xcross:
                inside = not inside
        j = i
    return inside


def _segments(pts: Sequence[Point], closed: bool) -> Tuple[Segment, ...]:
    out = []
    for i in range(len(pts) - 1):
        out.append((pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]))
    if closed and len(pts) >= 2:
        out.append((pts[-1][0], pts[-1][1], pts[0][0], pts[0][1]))
    return tuple(out)


def _bbox(pts: Sequence[Point], pad: float = 0.0) -> Box:
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)


def _near(segments: Sequence[Segment], x: float, y: float, half: float) -> bool:
    h2 = half * half
    for x1, y1, x2, y2 in segments:
        dx, dy = x2 - x1, y2 - y1
        if dx == 0.0 and dy == 0.0:
            if (x - x1) ** 2 + (y - y1) ** 2 <= h2:
                return True
            continue
        t = ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)
        t = 0.0 if t < 0 else (1.0 if t > 1 else t)
        cx, cy = x1 + t * dx, y1 + t * dy
        if (x - cx) ** 2 + (y - cy) ** 2 <= h2:
            return True
    return False


def _flatten_cubic(p0: Point, p1: Point, p2: Point, p3: Point,
                   steps: int = 16) -> List[Point]:
    out = []
    for k in range(1, steps + 1):
        t = k / steps
        mt = 1.0 - t
        a, b, c, d = mt ** 3, 3 * mt * mt * t, 3 * mt * t * t, t ** 3
        out.append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0],
                    a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
    return out


# ═══════════════════════════════════════════════════════
# path（M/L/C/Z）
# ═══════════════════════════════════════════════════════

def _parse_path(d: str) -> Tuple[List[_SubPath], List[str]]:
    """返回 ``(子路径列表, 未支持命令列表)``；遇到未支持命令整条路径不画。"""
    tokens = _PATH_TOKEN_RE.findall(d or "")
    bad = sorted({t for t in tokens if t.isalpha() and t not in _PATH_OK})
    if bad:
        return [], bad
    subs: List[_SubPath] = []
    pts: List[Point] = []
    cur = (0.0, 0.0)
    start = (0.0, 0.0)
    cmd = None
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if tok.isalpha():
            cmd = tok
            i += 1
            if cmd in "Zz":
                if pts:
                    subs.append(_SubPath(tuple(pts), True))
                    pts = []
                cur = start
                cmd = None
            continue
        if cmd is None:
            break
        c = cmd.upper()
        rel = cmd.islower()
        need = {"M": 2, "L": 2, "C": 6}[c]
        if i + need > n:
            raise ValueError("path 参数不足（%s 需要 %d 个）" % (cmd, need))
        try:
            vals = [float(x) for x in tokens[i:i + need]]
        except ValueError:
            raise ValueError("path 参数不是数字：%r" % (tokens[i:i + need],))
        i += need
        if c == "M":
            if pts:
                subs.append(_SubPath(tuple(pts), False))
            start = (cur[0] + vals[0], cur[1] + vals[1]) if rel \
                else (vals[0], vals[1])
            cur = start
            pts = [start]
            cmd = "L" if cmd == "M" else "l"      # M 后续隐式 L
            continue
        if c == "L":
            cur = (cur[0] + vals[0], cur[1] + vals[1]) if rel \
                else (vals[0], vals[1])
            pts.append(cur)
            continue
        p1 = (cur[0] + vals[0], cur[1] + vals[1]) if rel else (vals[0], vals[1])
        p2 = (cur[0] + vals[2], cur[1] + vals[3]) if rel else (vals[2], vals[3])
        p3 = (cur[0] + vals[4], cur[1] + vals[5]) if rel else (vals[4], vals[5])
        pts.extend(_flatten_cubic(cur, p1, p2, p3))
        cur = p3
    if pts:
        subs.append(_SubPath(tuple(pts), False))
    return subs, []


# ═══════════════════════════════════════════════════════
# 元素构造 / 收集
# ═══════════════════════════════════════════════════════

def _inherit(node, inherited: Dict[str, str], tag: str,
             warnings: List[str]) -> Dict[str, str]:
    out = dict(inherited)
    for key in ("fill", "stroke", "stroke-width"):
        v = _attr(node.attrib, key)
        if v is not None:
            out[key] = v
    _note_soft_attrs(node, tag, warnings)
    return out


def _note_soft_attrs(node, tag: str, warnings: List[str]) -> None:
    """不改变绘制结果但会被忽略的属性：如实登记，不让用户以为生效了。"""
    for key in ("opacity", "fill-opacity", "stroke-opacity"):
        v = _attr(node.attrib, key)
        if v is not None and str(v).strip() not in ("", "1", "1.0"):
            warnings.append("<%s>：%s=%s 未支持，按不透明绘制" % (tag, key, v))
    if _attr(node.attrib, "style") is not None:
        warnings.append("<%s>：style 属性未解析（仅认呈现属性）" % tag)


def _make_rect(node, tag, fill, stroke, sw, pad, warnings):
    x = _num(_attr(node.attrib, "x"), 0.0)
    y = _num(_attr(node.attrib, "y"), 0.0)
    w = _num(_attr(node.attrib, "width"), 0.0)
    h = _num(_attr(node.attrib, "height"), 0.0)
    if not w or not h or w <= 0 or h <= 0:
        warnings.append("<rect>：宽高非正，跳过")
        return None
    pts = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    return _Element(tag, fill, stroke, sw,
                    lambda px, py, x=x, y=y, w=w, h=h:
                    x <= px <= x + w and y <= py <= y + h,
                    _segments(pts, True), _bbox(pts, pad))


def _make_circle(node, tag, fill, stroke, sw, pad, warnings):
    cx = _num(_attr(node.attrib, "cx"), 0.0)
    cy = _num(_attr(node.attrib, "cy"), 0.0)
    r = _num(_attr(node.attrib, "r"), 0.0)
    if not r or r <= 0:
        warnings.append("<circle>：r 非正，跳过")
        return None
    box = (cx - r - pad, cy - r - pad, cx + r + pad, cy + r + pad)
    seg = []                              # 64 段折线同时用于描边与包围盒
    for k in range(64):
        a1, a2 = 2 * math.pi * k / 64, 2 * math.pi * (k + 1) / 64
        seg.append((cx + r * math.cos(a1), cy + r * math.sin(a1),
                    cx + r * math.cos(a2), cy + r * math.sin(a2)))
    return _Element(tag, fill, stroke, sw,
                    lambda px, py, cx=cx, cy=cy, r=r:
                    (px - cx) ** 2 + (py - cy) ** 2 <= r * r,
                    tuple(seg), box)


def _make_line(node, tag, fill, stroke, sw, pad, warnings):
    x1 = _num(_attr(node.attrib, "x1"), 0.0)
    y1 = _num(_attr(node.attrib, "y1"), 0.0)
    x2 = _num(_attr(node.attrib, "x2"), 0.0)
    y2 = _num(_attr(node.attrib, "y2"), 0.0)
    pts = [(x1, y1), (x2, y2)]
    return _Element(tag, None, stroke, sw, None,
                    _segments(pts, False), _bbox(pts, pad))


def _make_poly(node, tag, fill, stroke, sw, pad, warnings):
    pts = _points(_attr(node.attrib, "points"))
    if len(pts) < 2:
        warnings.append("<%s>：points 少于 2 个点，跳过" % tag)
        return None
    closed = tag == "polygon"
    contains = None
    if len(pts) >= 3:
        contains = lambda px, py, pts=tuple(pts): _point_in_polygon(px, py, pts)
    return _Element(tag, fill, stroke, sw, contains,
                    _segments(pts, closed), _bbox(pts, pad))


def _make_path(node, tag, fill, stroke, sw, pad, unsupported, warnings):
    subs, bad = _parse_path(_attr(node.attrib, "d", ""))
    if bad:
        unsupported.append("<path>：未支持的命令 %s（整条路径跳过）"
                           % "/".join(bad))
        return None
    if not subs:
        warnings.append("<path>：没有可绘制子路径")
        return None
    all_pts = [p for sp in subs for p in sp.points]
    segs = tuple(s for sp in subs for s in _segments(sp.points, sp.closed))
    polygons = [sp.points for sp in subs if len(sp.points) >= 3]

    def _contains(px, py, polys=polygons):
        return any(_point_in_polygon(px, py, poly) for poly in polys)

    return _Element(tag, fill, stroke, sw, _contains if polygons else None,
                    segs, _bbox(all_pts, pad))


_MAKERS = {
    "rect": _make_rect, "circle": _make_circle, "line": _make_line,
    "polyline": _make_poly, "polygon": _make_poly, "path": _make_path,
}


def _make_element(node, tag: str, inherited: Dict[str, str],
                  unsupported: List[str], warnings: List[str]) -> Optional[_Element]:
    fill = _paint(_attr(node.attrib, "fill", inherited.get("fill", "black")),
                  tag, "fill", unsupported, warnings)
    stroke = _paint(_attr(node.attrib, "stroke", inherited.get("stroke", "none")),
                    tag, "stroke", unsupported, warnings)
    sw = _stroke_width(_attr(node.attrib, "stroke-width",
                             inherited.get("stroke-width", "1")),
                       tag, warnings)
    pad = sw / 2.0
    maker = _MAKERS[tag]
    if tag == "path":
        return maker(node, tag, fill, stroke, sw, pad, unsupported, warnings)
    return maker(node, tag, fill, stroke, sw, pad, warnings)


def _collect(node, inherited: Dict[str, str], out: List[_Element],
             unsupported: List[str], warnings: List[str]) -> None:
    for child in list(node):
        tag = _strip_ns(child.tag)
        has_transform = _attr(child.attrib, "transform") is not None
        if tag in ("g", "svg"):
            if has_transform:
                unsupported.append("<%s>：transform 未支持（整组跳过）" % tag)
                continue
            if tag == "svg" and _attr(child.attrib, "viewBox") is not None:
                warnings.append("<svg>：嵌套 viewBox 未支持（沿用父坐标系）")
            _collect(child, _inherit(child, inherited, tag, warnings),
                     out, unsupported, warnings)
            continue
        if tag in _NON_RENDERING:
            continue
        if tag not in SUPPORTED:
            unsupported.append("<%s>：未支持的元素（已跳过）" % tag)
            continue
        if has_transform:
            unsupported.append("<%s>：transform 未支持（已跳过该元素）" % tag)
            continue
        try:
            el = _make_element(child, tag, inherited, unsupported, warnings)
        except ValueError as e:
            unsupported.append("<%s>：参数非法（%s）" % (tag, e))
            el = None
        if el is not None:
            out.append(el)


# ═══════════════════════════════════════════════════════
# 光栅化
# ═══════════════════════════════════════════════════════

def _paint_canvas(out_w: int, out_h: int, vb: Box,
                  elements: Sequence[_Element], background) -> List[List]:
    minx, miny, vbw, vbh = vb
    sx, sy = out_w / vbw, out_h / vbh
    min_half = 0.5 * max(1.0 / sx, 1.0 / sy)
    canvas = [[background for _ in range(out_w)] for _ in range(out_h)]
    for ey in range(out_h):
        uy = miny + (ey + 0.5) / sy
        for ex in range(out_w):
            ux = minx + (ex + 0.5) / sx
            for el in elements:
                bx0, by0, bx1, by1 = el.bbox
                if not (bx0 <= ux <= bx1 and by0 <= uy <= by1):
                    continue
                if el.fill is not None and el.contains is not None \
                        and el.contains(ux, uy):
                    canvas[ey][ex] = el.fill
                if el.stroke is not None and el.segments:
                    half = max(el.stroke_width / 2.0, min_half)
                    if _near(el.segments, ux, uy, half):
                        canvas[ey][ex] = el.stroke
    return canvas


def rasterize(svg_text, *, width: Optional[int] = None,
              height: Optional[int] = None,
              background=None) -> RasterResult:
    """把 SVG 子集光栅化为 ``Bitmap``。

    ``width`` / ``height`` 是**像素**尺寸；只给 ``width`` 时按 viewBox 纵横比
    自动算高（保持方形像素，交给半块渲染时再折半成字符行）。
    解析失败抛 ``SvgError``；不支持的元素进 ``unsupported``，不抛异常。
    """
    text = str(svg_text or "").strip()
    if not text:
        raise SvgError("SVG 内容为空")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise SvgError("XML 解析失败：%s" % e)
    if _strip_ns(root.tag) != "svg":
        raise SvgError("根元素不是 <svg>：<%s>" % _strip_ns(root.tag))

    vb, warnings = _viewbox(root)
    out_w, out_h = _raster_size(vb, width, height)
    unsupported: List[str] = []
    inherited = _inherit(root, {}, "svg", warnings)
    elements: List[_Element] = []
    _collect(root, inherited, elements, unsupported, warnings)
    if background is not None:
        background = blocks.normalize_color(background)
    canvas = _paint_canvas(out_w, out_h, vb, elements, background)
    return RasterResult(
        bitmap=Bitmap.from_rows(canvas),
        viewbox=tuple(vb),
        unsupported=tuple(unsupported),
        warnings=tuple(warnings),
    )


def render_svg(svg_text, *, columns: int = 40, color: bool = True,
               text_fallback: bool = False,
               max_rows: Optional[int] = None) -> SvgRender:
    """光栅化 + 半块渲染一步到位。

    ``text_fallback=True`` 时不出半块字符，改输出结构化文本摘要——这是
    终端不支持 Unicode 半块（或调用方明确要摘要）时的最后一级降级。
    """
    res = rasterize(svg_text, width=max(1, int(columns)))
    bitmap = res.bitmap
    if max_rows and bitmap.height > int(max_rows) * 2:
        bitmap = blocks.fit(bitmap, columns, rows=int(max_rows))
    if text_fallback:
        lines = blocks.describe(bitmap)
        widths = blocks.row_widths(lines)
        rows = 0
    else:
        frame = blocks.render_blocks(bitmap, color=color)
        lines, widths, rows = frame.lines, frame.widths, len(frame.lines)
    return SvgRender(
        lines=tuple(lines),
        widths=tuple(widths),
        unsupported=res.unsupported,
        warnings=res.warnings,
        bitmap=bitmap,
        char_rows=rows,
    )

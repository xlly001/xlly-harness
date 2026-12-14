# -*- coding: utf-8 -*-
"""TUI 统一 box 布局引擎（R136.88 / T634–T638 / AC136.88.1–.8）。

背景
----
TUI 的面板、底部栏、对话框、输入框此前各自手算列宽/行高：同一个容器在
不同模块可能算出不同尺寸（实测整屏对话框按 94% 取宽，浮层小面板却按
92% 取宽）。本模块提供唯一的盒模型：输入容器尺寸与子节点约束，输出每个
节点的绝对矩形 ``(x, y, w, h)`` 与内容区 ``(cx, cy, cw, ch)``。

模型
----
- 容器轴：``row``（主轴 = 宽） / ``column``（主轴 = 高）。
- 尺寸规格：``auto`` / ``fixed:12`` / ``percent:0.28`` / ``flex:2``；
  裸数字等价 ``fixed``，``28%`` 等价 ``percent:0.28``。
- ``percent`` 相对**父容器内容尺寸**解析（不扣 gap），与 CSS 百分比
  的直觉一致；``flex`` 只分配扣掉 fixed/percent 与 gap 之后的剩余空间。
- 盒子：``padding``（内边距）/ ``margin``（外边距，占用父容器空间）/
  ``border``（布尔，四边各 1 格）/ ``gap``（子节点间距）。
- 溢出：``clip`` 保留子节点尺寸并标记可绘制区；``scroll`` 额外给出可
  滚动范围（``scroll_w`` / ``scroll_h``）；``shrink`` 把子节点压到
  ``min_*``（min 是硬下限，压不动就如实保留溢出）。任何路径都不产生
  负宽高。

取整
----
``percent`` 的取整方向在现有代码里并不统一：侧栏 ``_sidebar_width`` 用
``round``，对话框 ``dialog_panel_width`` 用 ``int()``（向下取整）。引擎把
它收敛成一个显式参数 ``rounding``（``round`` / ``floor`` / ``ceil``），
默认 ``round``；对照既有调用点时按对方的原取整方向传参即可逐项复现，
不再让「同一个百分比」在不同模块得到不同列数。

不渲染、不产文案
----------------
本模块只做几何计算，不输出任何用户可见文本，因此没有新增 i18n key
（见 ``2026-11-10/tui-layout-box/outputs/I18N-KEYS.md``）。

用法::

    from .tui_box import Box, layout

    root = Box("row", gap=7, children=[
        Box("column", name="sidebar", width="percent:0.28",
            min_width=8, max_width="percent:0.34"),
        Box("column", name="body", width="flex:1", min_width=20),
    ])
    tree = layout(root, 160, 40)
    side = tree.find("sidebar")
    body = tree.find("body")
    print(side.x, side.w, body.x, body.w)   # 0 45 52 108
"""
from __future__ import annotations

import dataclasses
import math
import re
from typing import Any, Iterator, List, Optional

__all__ = [
    "AXIS_ROW", "AXIS_COLUMN",
    "OVERFLOW_CLIP", "OVERFLOW_SCROLL", "OVERFLOW_SHRINK",
    "ROUND_ROUND", "ROUND_FLOOR", "ROUND_CEIL",
    "KIND_AUTO", "KIND_FIXED", "KIND_PERCENT", "KIND_FLEX",
    "BoxSpecError", "Size", "Rect", "Box", "LayoutNode",
    "parse_size", "layout", "row", "column",
]

AXIS_ROW = "row"
AXIS_COLUMN = "column"
_AXES = (AXIS_ROW, AXIS_COLUMN)

OVERFLOW_CLIP = "clip"
OVERFLOW_SCROLL = "scroll"
OVERFLOW_SHRINK = "shrink"
_OVERFLOWS = (OVERFLOW_CLIP, OVERFLOW_SCROLL, OVERFLOW_SHRINK)

ROUND_ROUND = "round"
ROUND_FLOOR = "floor"
ROUND_CEIL = "ceil"
_ROUNDINGS = (ROUND_ROUND, ROUND_FLOOR, ROUND_CEIL)

KIND_AUTO = "auto"
KIND_FIXED = "fixed"
KIND_PERCENT = "percent"
KIND_FLEX = "flex"
_KINDS = (KIND_AUTO, KIND_FIXED, KIND_PERCENT, KIND_FLEX)


class BoxSpecError(ValueError):
    """布局规格不合法（开发期错误，不面向终端用户，因此不走 i18n）。"""


# ═══════════════════════════════════════════════════════
# 一、尺寸规格
# ═══════════════════════════════════════════════════════
@dataclasses.dataclass(frozen=True)
class Size:
    """解析后的尺寸规格：``kind`` 决定语义，``value`` 是数值/权重/比例。"""
    kind: str
    value: float = 0.0

    @property
    def is_percent(self) -> bool:
        return self.kind == KIND_PERCENT

    @property
    def is_weight(self) -> bool:
        return self.kind == KIND_FLEX


_NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)"
_PLAIN_NUMBER = re.compile(r"^" + _NUMBER + r"$")
_NAMED = re.compile(r"^(?P<kind>[a-z]+)\s*:\s*(?P<arg>.+)$")


def _number(text: Any) -> float:
    try:
        value = float(str(text).strip())
    except (TypeError, ValueError):
        raise BoxSpecError("bad numeric size: %r" % (text,))
    if not math.isfinite(value):
        raise BoxSpecError("size must be finite: %r" % (text,))
    return value


def parse_size(spec: Any) -> Size:
    """把外部规格解析成 :class:`Size`。

    接受 ``None``/``"auto"``/数字/``"fixed:12"``/``"percent:0.28"``/
    ``"28%"``/``"flex"``/``"flex:2"``。未知写法抛 :class:`BoxSpecError`，
    不静默落回 auto（静默兜底正是「同容器不同尺寸」的来源之一）。
    """
    if isinstance(spec, Size):
        return spec
    if spec is None:
        return Size(KIND_AUTO, 0.0)
    if isinstance(spec, bool):
        raise BoxSpecError("boolean is not a size: %r" % (spec,))
    if isinstance(spec, (int, float)):
        return Size(KIND_FIXED, float(spec))
    if not isinstance(spec, str):
        raise BoxSpecError("unsupported size type: %r" % (type(spec),))
    text = spec.strip().lower()
    if not text:
        raise BoxSpecError("empty size spec")
    if text == "auto":
        return Size(KIND_AUTO, 0.0)
    if text == "flex":
        return Size(KIND_FLEX, 1.0)
    if text.endswith("%"):
        return Size(KIND_PERCENT, _number(text[:-1]) / 100.0)
    if _PLAIN_NUMBER.match(text):
        return Size(KIND_FIXED, float(text))
    found = _NAMED.match(text)
    if not found:
        raise BoxSpecError("unsupported size spec: %r" % (spec,))
    kind = found.group("kind")
    arg = found.group("arg").strip()
    if kind not in _KINDS or kind == KIND_AUTO:
        raise BoxSpecError("unsupported size spec: %r" % (spec,))
    if arg.endswith("%"):
        if kind != KIND_PERCENT:
            raise BoxSpecError("percent sign only valid for percent: %r" % (spec,))
        return Size(KIND_PERCENT, _number(arg[:-1]) / 100.0)
    value = _number(arg)
    if kind == KIND_FLEX:
        value = max(0.0, value)
    return Size(kind, value)


def _spacing(value: Any) -> tuple:
    """统一成 ``(上, 右, 下, 左)``；2 元组按 ``(纵向, 横向)`` 展开。"""
    if value is None:
        return (0, 0, 0, 0)
    if isinstance(value, bool):
        raise BoxSpecError("boolean is not a spacing: %r" % (value,))
    if isinstance(value, (int, float)):
        n = max(0, int(value))
        return (n, n, n, n)
    try:
        seq = list(value)
    except TypeError:
        raise BoxSpecError("unsupported spacing: %r" % (value,))
    nums = []
    for item in seq:
        try:
            nums.append(max(0, int(item)))
        except (TypeError, ValueError):
            raise BoxSpecError("unsupported spacing: %r" % (value,))
    if len(nums) == 1:
        return (nums[0],) * 4
    if len(nums) == 2:
        return (nums[0], nums[1], nums[0], nums[1])
    if len(nums) == 4:
        return tuple(nums)
    raise BoxSpecError("spacing needs 1/2/4 values: %r" % (value,))


# ═══════════════════════════════════════════════════════
# 二、盒子节点
# ═══════════════════════════════════════════════════════
@dataclasses.dataclass
class Box:
    """布局节点：自身约束 + 子节点。

    字段顺序保证 ``Box("row", width="flex:1")`` 这种最常用写法可读。
    ``width``/``height`` 缺省为 ``auto``：主轴 auto 只在没有 flex 子节点
    时参与均分剩余空间，交叉轴 auto 表示拉伸填满父内容区。
    """
    axis: str = AXIS_ROW
    width: Any = "auto"
    height: Any = "auto"
    min_width: Any = 0
    max_width: Any = None
    min_height: Any = 0
    max_height: Any = None
    padding: Any = 0
    margin: Any = 0
    border: bool = False
    gap: int = 0
    overflow: str = OVERFLOW_CLIP
    name: str = ""
    children: List["Box"] = dataclasses.field(default_factory=list)

    def __post_init__(self) -> None:
        self.axis = str(self.axis or AXIS_ROW).strip().lower()
        if self.axis not in _AXES:
            raise BoxSpecError("unknown axis: %r" % (self.axis,))
        self.overflow = str(self.overflow or OVERFLOW_CLIP).strip().lower()
        if self.overflow not in _OVERFLOWS:
            raise BoxSpecError("unknown overflow: %r" % (self.overflow,))
        self.name = str(self.name or "")
        self.border = bool(self.border)
        try:
            self.gap = max(0, int(self.gap))
        except (TypeError, ValueError):
            raise BoxSpecError("bad gap: %r" % (self.gap,))
        self.padding = _spacing(self.padding)
        self.margin = _spacing(self.margin)
        # 尽早报错：尺寸写法错误在布局阶段才炸，会离调用点很远。
        for spec in (self.width, self.height, self.min_width, self.max_width,
                     self.min_height, self.max_height):
            parse_size(spec)
        kids = []
        for child in list(self.children or []):
            if not isinstance(child, Box):
                raise BoxSpecError("child must be Box: %r" % (child,))
            kids.append(child)
        self.children = kids


def row(*children: Box, **kwargs: Any) -> Box:
    """横向容器快捷构造。"""
    kwargs.pop("axis", None)
    return Box(AXIS_ROW, children=list(children), **kwargs)


def column(*children: Box, **kwargs: Any) -> Box:
    """纵向容器快捷构造。"""
    kwargs.pop("axis", None)
    return Box(AXIS_COLUMN, children=list(children), **kwargs)


# ═══════════════════════════════════════════════════════
# 三、矩形与布局结果
# ═══════════════════════════════════════════════════════
@dataclasses.dataclass(frozen=True)
class Rect:
    """绝对矩形：``x``/``y`` 为左上角（0-based），宽高非负。"""
    x: int = 0
    y: int = 0
    w: int = 0
    h: int = 0

    @property
    def right(self) -> int:
        return self.x + self.w

    @property
    def bottom(self) -> int:
        return self.y + self.h

    def inset(self, top: int, right: int, bottom: int, left: int) -> "Rect":
        return Rect(self.x + left, self.y + top,
                    max(0, self.w - left - right),
                    max(0, self.h - top - bottom))

    def intersect(self, other: "Rect") -> "Rect":
        x0, y0 = max(self.x, other.x), max(self.y, other.y)
        x1 = min(self.right, other.right)
        y1 = min(self.bottom, other.bottom)
        if x1 <= x0 or y1 <= y0:
            return Rect(x0, y0, 0, 0)
        return Rect(x0, y0, x1 - x0, y1 - y0)


@dataclasses.dataclass
class LayoutNode:
    """一次布局后的节点：绝对矩形 + 内容区 + 溢出/裁剪信息。"""
    box: Box
    rect: Rect
    content: Rect
    clip: Rect
    axis: str
    children: List["LayoutNode"] = dataclasses.field(default_factory=list)
    overflow_main: int = 0
    free_main: int = 0
    scroll_w: int = 0
    scroll_h: int = 0

    # ── 坐标/尺寸快捷读法 ────────────────────────────────
    @property
    def x(self) -> int:
        return self.rect.x

    @property
    def y(self) -> int:
        return self.rect.y

    @property
    def w(self) -> int:
        return self.rect.w

    @property
    def h(self) -> int:
        return self.rect.h

    @property
    def cx(self) -> int:
        return self.content.x

    @property
    def cy(self) -> int:
        return self.content.y

    @property
    def cw(self) -> int:
        return self.content.w

    @property
    def ch(self) -> int:
        return self.content.h

    @property
    def visible(self) -> Rect:
        """真正可绘制的矩形（自身矩形 ∩ 祖先内容区）。"""
        return self.rect.intersect(self.clip)

    @property
    def clipped(self) -> bool:
        return self.visible != self.rect

    def walk(self) -> Iterator["LayoutNode"]:
        yield self
        for child in self.children:
            yield from child.walk()

    def find(self, name: str) -> Optional["LayoutNode"]:
        for node in self.walk():
            if node.box.name == name:
                return node
        return None

    def as_dict(self) -> dict:
        """结构化快照（供测试/对照表逐项比对，不含任何用户文案）。"""
        return {
            "name": self.box.name,
            "axis": self.axis,
            "rect": [self.rect.x, self.rect.y, self.rect.w, self.rect.h],
            "content": [self.content.x, self.content.y,
                        self.content.w, self.content.h],
            "overflow": self.overflow_main,
            "free": self.free_main,
            "scroll": [self.scroll_w, self.scroll_h],
            "children": [child.as_dict() for child in self.children],
        }


# ═══════════════════════════════════════════════════════
# 四、数值工具
# ═══════════════════════════════════════════════════════
def _pct(base: int, ratio: float, rounding: str) -> int:
    base = max(0, int(base))
    if base <= 0:
        return 0
    raw = base * max(0.0, float(ratio))
    if rounding == ROUND_FLOOR:
        value = int(math.floor(raw))
    elif rounding == ROUND_CEIL:
        value = int(math.ceil(raw))
    else:
        value = int(math.floor(raw + 0.5))
    return max(0, value)


def _limit(spec: Any, base: int, rounding: str, default: Any) -> Any:
    """把 min/max 规格解析成整数；auto/None 返回 ``default``。"""
    if spec is None:
        return default
    size = parse_size(spec)
    if size.kind == KIND_FIXED:
        return max(0, int(size.value))
    if size.kind == KIND_PERCENT:
        return _pct(base, size.value, rounding)
    return default


def _metrics(box: Box, axis: str, main: bool, base: int, rounding: str) -> tuple:
    """返回 (主轴或交叉轴尺寸规格, 下限, 上限)。下限优先于上限。

    主轴究竟取宽还是高由**父容器轴**决定：row 的主轴是宽，column 的主轴
    是高；交叉轴反之。早先固定按 width 取主轴，column 容器会把两轴读反
    （实测叶子被算成 6×8 而不是 18×6）。
    """
    use_width = (main == (axis == AXIS_ROW))
    if use_width:
        size_spec, lo_spec, hi_spec = box.width, box.min_width, box.max_width
    else:
        size_spec, lo_spec, hi_spec = box.height, box.min_height, box.max_height
    lo = max(0, _limit(lo_spec, base, rounding, 0))
    hi = _limit(hi_spec, base, rounding, None)
    if hi is not None:
        hi = max(lo, int(hi))
    return parse_size(size_spec), lo, hi


def _clamp(size: Any, lo: int, hi: Optional[int]) -> int:
    value = max(0, int(size))
    if hi is not None and value > hi:
        value = hi
    if value < lo:
        value = lo
    return value


def _split(total: int, weights: List[float]) -> List[int]:
    """按权重整数分配；余数按顺序补给权重为正的子节点（确定性）。"""
    if not weights:
        return []
    total = max(0, int(total))
    weight_sum = sum(max(0.0, w) for w in weights)
    if weight_sum <= 0:
        return [0] * len(weights)
    out = [int(total * max(0.0, w) // weight_sum) for w in weights]
    left = total - sum(out)
    index = 0
    while left > 0 and index < len(weights) * 2:
        i = index % len(weights)
        if weights[i] > 0:
            out[i] += 1
            left -= 1
        index += 1
    return out


def _split_equal(total: int, count: int) -> List[int]:
    if count <= 0:
        return []
    share, extra = divmod(max(0, int(total)), count)
    return [share + (1 if i < extra else 0) for i in range(count)]


def _trim(sizes: List[int], mins: List[int], excess: int,
          flexible: set) -> List[int]:
    """按比例把超出的列数压回；先压 flex/auto，再压其余，min 是硬下限。"""
    out = list(sizes)

    def _phase(indices: List[int], need: int) -> int:
        rooms = {i: max(0, out[i] - mins[i]) for i in indices}
        total_room = sum(rooms.values())
        if need <= 0 or total_room <= 0:
            return need
        take = min(need, total_room)
        cuts = {i: take * rooms[i] // total_room for i in indices}
        left = take - sum(cuts.values())
        guard = 0
        while left > 0 and guard <= total_room + len(indices) + 1:
            for i in indices:
                if left <= 0:
                    break
                if cuts[i] < rooms[i]:
                    cuts[i] += 1
                    left -= 1
            guard += 1
        for i in indices:
            out[i] -= cuts[i]
        return need - take

    need = max(0, int(excess))
    if flexible:
        need = _phase(sorted(flexible), need)
    if need > 0:
        need = _phase(list(range(len(out))), need)
    return out


# ═══════════════════════════════════════════════════════
# 五、主轴分配
# ═══════════════════════════════════════════════════════
def _allocate(children: List[Box], axis: str, main_total: int, gap: int,
              overflow: str, rounding: str) -> tuple:
    """分配主轴尺寸，返回 ``(sizes, overflow, free)``。

    规则（全部确定性）：
    1. fixed / percent 先落位；percent 对**父内容尺寸**取比例；
    2. 剩余空间给 flex（按权重）；没有 flex 才按均分给 auto；
    3. 存在 flex 声明时，即使权重全为 0，auto 也不抢剩余空间；
    4. 不足时按 overflow 处理：clip/scroll 保留尺寸，shrink 压到 min；
    5. 总和不足时剩余空间保留为空（不做二次放大）。
    """
    count = len(children)
    main_total = max(0, int(main_total))
    if count == 0:
        return [], 0, main_total
    gap_all = max(0, int(gap)) * (count - 1)
    specs = [_metrics(child, axis, True, main_total, rounding) for child in children]
    sizes = [0] * count
    flex_idx: List[int] = []
    auto_idx: List[int] = []
    for i, (spec, _lo, _hi) in enumerate(specs):
        if spec.kind == KIND_FIXED:
            sizes[i] = int(spec.value)
        elif spec.kind == KIND_PERCENT:
            sizes[i] = _pct(main_total, spec.value, rounding)
        elif spec.kind == KIND_FLEX:
            flex_idx.append(i)
        else:
            auto_idx.append(i)
    for i, (_spec, lo, hi) in enumerate(specs):
        sizes[i] = _clamp(sizes[i], lo, hi)
    remaining = max(0, main_total - gap_all - sum(sizes))
    if flex_idx:
        weights = [max(0.0, specs[i][0].value) for i in flex_idx]
        for i, add in zip(flex_idx, _split(remaining, weights)):
            sizes[i] = _clamp(sizes[i] + add, specs[i][1], specs[i][2])
    elif auto_idx:
        shares = _split_equal(remaining, len(auto_idx))
        for i, add in zip(auto_idx, shares):
            sizes[i] = _clamp(sizes[i] + add, specs[i][1], specs[i][2])
    total = sum(sizes) + gap_all
    over = max(0, total - main_total)
    if over and overflow == OVERFLOW_SHRINK:
        sizes = _trim(sizes, [spec[1] for spec in specs], over,
                      set(flex_idx) | set(auto_idx))
        total = sum(sizes) + gap_all
        over = max(0, total - main_total)
    return sizes, over, max(0, main_total - total)


# ═══════════════════════════════════════════════════════
# 六、交叉轴与落位
# ═══════════════════════════════════════════════════════
def _cross_size(child: Box, axis: str, cross_total: int, rounding: str) -> int:
    """交叉轴尺寸：auto/flex 拉伸填满，fixed/percent 按规格，再夹 min/max。"""
    spec, lo, hi = _metrics(child, axis, False, cross_total, rounding)
    if spec.kind == KIND_FIXED:
        value = int(spec.value)
    elif spec.kind == KIND_PERCENT:
        value = _pct(cross_total, spec.value, rounding)
    else:
        value = cross_total
    return _clamp(value, lo, hi)


def _child_rect(child: Box, alloc: int, axis: str, content: Rect,
                cursor: int, cross_total: int, rounding: str) -> Rect:
    top, right, bottom, left = child.margin
    cross = _cross_size(child, axis, cross_total, rounding)
    if axis == AXIS_ROW:
        return Rect(cursor + left, content.y + top,
                    max(0, alloc - left - right),
                    max(0, cross - top - bottom))
    return Rect(content.x + left, cursor + top,
                max(0, cross - left - right),
                max(0, alloc - top - bottom))


def _layout_node(box: Box, rect: Rect, clip: Rect, rounding: str) -> LayoutNode:
    """递归解析：自身内边距/边框 → 主轴分配 → 子节点落位。"""
    border = 1 if box.border else 0
    top, right, bottom, left = box.padding
    content = rect.inset(border + top, border + right,
                         border + bottom, border + left)
    node = LayoutNode(box=box, rect=rect, content=content,
                      clip=clip.intersect(rect), axis=box.axis)
    if not box.children:
        return node
    main_total = content.w if box.axis == AXIS_ROW else content.h
    cross_total = content.h if box.axis == AXIS_ROW else content.w
    sizes, over, free = _allocate(box.children, box.axis, main_total, box.gap,
                                  box.overflow, rounding)
    node.overflow_main = over
    node.free_main = free
    if box.overflow == OVERFLOW_SCROLL:
        if box.axis == AXIS_ROW:
            node.scroll_w = over
        else:
            node.scroll_h = over
    child_clip = content.intersect(node.clip)
    cursor = content.x if box.axis == AXIS_ROW else content.y
    step = max(0, int(box.gap))
    for child, size in zip(box.children, sizes):
        child_rect = _child_rect(child, size, box.axis, content,
                                 cursor, cross_total, rounding)
        node.children.append(_layout_node(child, child_rect, child_clip, rounding))
        cursor += size + step
    return node


# ═══════════════════════════════════════════════════════
# 七、唯一入口
# ═══════════════════════════════════════════════════════
def layout(root: Box, width: int, height: int,
           offset: tuple = (0, 0), rounding: str = ROUND_ROUND) -> LayoutNode:
    """把盒子树解析成绝对矩形树。

    :param root: 根盒子（其自身 ``width``/``height`` 不参与，由参数决定）
    :param width: 容器宽（<0 按 0 处理，保证绝不产生负宽）
    :param height: 容器高
    :param offset: 根矩形左上角偏移，默认 ``(0, 0)``
    :param rounding: ``percent`` 取整方向：``round``/``floor``/``ceil``
    """
    if not isinstance(root, Box):
        raise BoxSpecError("root must be Box: %r" % (root,))
    mode = str(rounding or ROUND_ROUND).strip().lower()
    if mode not in _ROUNDINGS:
        raise BoxSpecError("unknown rounding: %r" % (rounding,))
    try:
        x0, y0 = int(offset[0]), int(offset[1])
    except (TypeError, ValueError, IndexError):
        raise BoxSpecError("bad offset: %r" % (offset,))
    rect = Rect(x0, y0, max(0, int(width)), max(0, int(height)))
    return _layout_node(root, rect, rect, mode)

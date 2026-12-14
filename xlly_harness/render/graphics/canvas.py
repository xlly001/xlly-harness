"""终端字符画布与点阵后端（纯标准库）。

三层结构：
1. ``Color`` / ``ColorMode``：颜色表示，以及 truecolor → 256 色 → 16 色三档降级；
2. ``Canvas``：单元格画布，每格记录字符、前景色、背景色，支持逐格取值，最后一次性拼成 ANSI；
3. ``DotCanvas``：子格点阵画布，把“点”聚合成盲文（2×4）或半块字符（1×2）。

坐标约定：x 向右，y 向下，原点在左上角。点阵坐标以“点”为单位，
一个字符格包含 ``sub_x * sub_y`` 个点。
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Iterator, Optional


# ---------------------------------------------------------------------------
# 颜色
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Color:
    """RGB 颜色，分量自动裁剪到 0..255。"""

    r: int
    g: int
    b: int

    def __post_init__(self) -> None:
        for name in ("r", "g", "b"):
            value = getattr(self, name)
            if not isinstance(value, int):
                raise TypeError(f"颜色分量必须是整数：{name}={value!r}")
            object.__setattr__(self, name, max(0, min(255, value)))

    def mix(self, other: "Color", t: float) -> "Color":
        """线性混色，t=0 返回自身，t=1 返回 other。"""
        t = max(0.0, min(1.0, t))
        return Color(
            round(self.r + (other.r - self.r) * t),
            round(self.g + (other.g - self.g) * t),
            round(self.b + (other.b - self.b) * t),
        )

    def to_hex(self) -> str:
        return f"#{self.r:02x}{self.g:02x}{self.b:02x}"


class ColorMode(Enum):
    """终端颜色档位。"""

    TRUECOLOR = "truecolor"
    ANSI256 = "256"
    ANSI16 = "16"

    @classmethod
    def coerce(cls, value: object) -> "ColorMode":
        if isinstance(value, cls):
            return value
        aliases = {
            "truecolor": cls.TRUECOLOR,
            "true": cls.TRUECOLOR,
            "24bit": cls.TRUECOLOR,
            "24-bit": cls.TRUECOLOR,
            "256": cls.ANSI256,
            "ansi256": cls.ANSI256,
            "8bit": cls.ANSI256,
            "16": cls.ANSI16,
            "ansi16": cls.ANSI16,
            "4bit": cls.ANSI16,
        }
        key = str(value).strip().lower()
        if key not in aliases:
            raise ValueError(f"未知颜色档位：{value!r}（可选 truecolor / 256 / 16）")
        return aliases[key]


# xterm 16 色标准调色板（0..15）
ANSI16_PALETTE: tuple[Color, ...] = (
    Color(0, 0, 0),
    Color(128, 0, 0),
    Color(0, 128, 0),
    Color(128, 128, 0),
    Color(0, 0, 128),
    Color(128, 0, 128),
    Color(0, 128, 128),
    Color(192, 192, 192),
    Color(128, 128, 128),
    Color(255, 0, 0),
    Color(0, 255, 0),
    Color(255, 255, 0),
    Color(0, 0, 255),
    Color(255, 0, 255),
    Color(0, 255, 255),
    Color(255, 255, 255),
)

_CUBE_LEVELS: tuple[int, ...] = (0, 95, 135, 175, 215, 255)

_RESET_FG = "\x1b[39m"
_RESET_BG = "\x1b[49m"
_RESET_ALL = "\x1b[0m"


def _distance(a: Color, b: Color) -> int:
    """加权欧氏距离，人眼对绿色最敏感、蓝色最不敏感。"""
    dr = a.r - b.r
    dg = a.g - b.g
    db = a.b - b.b
    return 2 * dr * dr + 4 * dg * dg + 3 * db * db


def to_ansi256(color: Color) -> int:
    """把 RGB 映射到 xterm-256 调色板索引（16..255）。"""
    best_index = 16
    best_distance = None
    for ri, rv in enumerate(_CUBE_LEVELS):
        for gi, gv in enumerate(_CUBE_LEVELS):
            for bi, bv in enumerate(_CUBE_LEVELS):
                candidate = Color(rv, gv, bv)
                distance = _distance(color, candidate)
                if best_distance is None or distance < best_distance:
                    best_distance = distance
                    best_index = 16 + 36 * ri + 6 * gi + bi

    average = (color.r + color.g + color.b) // 3
    gray_index = max(0, min(23, round((average - 8) / 10)))
    gray = 8 + 10 * gray_index
    gray_distance = _distance(color, Color(gray, gray, gray))
    if best_distance is None or gray_distance < best_distance:
        return 232 + gray_index
    return best_index


def to_ansi16(color: Color) -> int:
    """把 RGB 映射到 16 色索引（0..15）。"""
    return min(
        range(16),
        key=lambda index: _distance(color, ANSI16_PALETTE[index]),
    )


def sgr_fg(color: Optional[Color], mode: ColorMode | str = ColorMode.TRUECOLOR) -> str:
    """生成前景色 SGR；color=None 表示恢复终端默认前景色。"""
    if color is None:
        return _RESET_FG
    resolved = ColorMode.coerce(mode)
    if resolved is ColorMode.TRUECOLOR:
        return f"\x1b[38;2;{color.r};{color.g};{color.b}m"
    if resolved is ColorMode.ANSI256:
        return f"\x1b[38;5;{to_ansi256(color)}m"
    index = to_ansi16(color)
    code = 30 + index if index < 8 else 90 + index - 8
    return f"\x1b[{code}m"


def sgr_bg(color: Optional[Color], mode: ColorMode | str = ColorMode.TRUECOLOR) -> str:
    """生成背景色 SGR；color=None 表示恢复终端默认背景色。"""
    if color is None:
        return _RESET_BG
    resolved = ColorMode.coerce(mode)
    if resolved is ColorMode.TRUECOLOR:
        return f"\x1b[48;2;{color.r};{color.g};{color.b}m"
    if resolved is ColorMode.ANSI256:
        return f"\x1b[48;5;{to_ansi256(color)}m"
    index = to_ansi16(color)
    code = 40 + index if index < 8 else 100 + index - 8
    return f"\x1b[{code}m"


# ---------------------------------------------------------------------------
# 宽度计算
# ---------------------------------------------------------------------------


def char_width(ch: str) -> int:
    """返回单个字符在等宽终端中的显示宽度。

    只处理最常见的两种情况：东亚宽字符（W/F）计 2 列，组合字符计 0 列。
    东亚“歧义宽度”（A，例如 °、±、部分符号）按 1 列处理，
    这也是 Windows Terminal + 英文区域设置下的常见行为。
    """
    if not ch:
        return 0
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def text_width(text: str) -> int:
    return sum(char_width(ch) for ch in text)


# ---------------------------------------------------------------------------
# 单元格画布
# ---------------------------------------------------------------------------


@dataclass
class Cell:
    """一个字符格。``wide_tail`` 表示它是宽字符占用的第二列，渲染时跳过。"""

    ch: str = " "
    fg: Optional[Color] = None
    bg: Optional[Color] = None
    wide_tail: bool = False


class Canvas:
    """单元格画布：字符 + 前景色 + 背景色，可逐格读取，最终输出 ANSI 字符串。"""

    def __init__(
        self,
        width: int,
        height: int,
        mode: ColorMode | str = ColorMode.TRUECOLOR,
        fill: str = " ",
    ) -> None:
        if width <= 0 or height <= 0:
            raise ValueError(f"画布尺寸必须为正：{width}x{height}")
        self.width = int(width)
        self.height = int(height)
        self.mode = ColorMode.coerce(mode)
        self._cells: list[list[Cell]] = [
            [Cell(fill) for _ in range(self.width)] for _ in range(self.height)
        ]

    # -- 基本访问 ---------------------------------------------------------

    def inside(self, x: int, y: int) -> bool:
        return 0 <= x < self.width and 0 <= y < self.height

    def get(self, x: int, y: int) -> Cell:
        """逐格取值，越界抛 IndexError（便于测试断言）。"""
        if not self.inside(x, y):
            raise IndexError(f"单元格越界：({x}, {y})，画布 {self.width}x{self.height}")
        return self._cells[y][x]

    def set(
        self,
        x: int,
        y: int,
        ch: str = " ",
        fg: Optional[Color] = None,
        bg: Optional[Color] = None,
    ) -> None:
        """整格写入；越界静默忽略。"""
        if not self.inside(x, y):
            return
        self._cells[y][x] = Cell(ch, fg, bg, False)

    def at(self, x: int, y: int) -> tuple[str, Optional[Color], Optional[Color]]:
        """便捷取值：返回 (字符, 前景, 背景)。"""
        cell = self.get(x, y)
        return cell.ch, cell.fg, cell.bg

    def paint_background(
        self,
        color: Color,
        x0: int = 0,
        y0: int = 0,
        x1: Optional[int] = None,
        y1: Optional[int] = None,
    ) -> None:
        """给指定矩形范围刷背景色（默认整张画布），不占字符墨点。"""
        left = max(0, x0)
        top = max(0, y0)
        right = self.width if x1 is None else min(self.width, x1)
        bottom = self.height if y1 is None else min(self.height, y1)
        for y in range(top, bottom):
            for x in range(left, right):
                self._cells[y][x].bg = color

    # -- 文本 -------------------------------------------------------------

    def put_text(
        self,
        x: int,
        y: int,
        text: str,
        fg: Optional[Color] = None,
        bg: Optional[Color] = None,
    ) -> int:
        """从 (x, y) 起写入文本，返回实际占用的列数。越界部分被裁剪。"""
        if not (0 <= y < self.height):
            return 0
        cursor = x
        for ch in text:
            width = char_width(ch)
            if width == 0:
                continue
            if cursor >= self.width:
                break
            if width == 2:
                if cursor >= 0 and cursor + 1 < self.width:
                    self._cells[y][cursor] = Cell(ch, fg, bg, False)
                    self._cells[y][cursor + 1] = Cell("", fg, bg, True)
                elif cursor >= 0:
                    self._cells[y][cursor] = Cell(" ", fg, bg, False)
                cursor += 2
            else:
                if cursor >= 0:
                    self._cells[y][cursor] = Cell(ch, fg, bg, False)
                cursor += 1
        return max(0, cursor - x)

    def fill_rect(
        self,
        x: int,
        y: int,
        width: int,
        height: int,
        ch: str = " ",
        fg: Optional[Color] = None,
        bg: Optional[Color] = None,
    ) -> None:
        for yy in range(y, y + height):
            for xx in range(x, x + width):
                self.set(xx, yy, ch, fg, bg)

    def blit(self, source: "Canvas", x: int, y: int) -> None:
        """把另一块画布贴到 (x, y)，保留宽字符的尾格标记。"""
        for sy in range(source.height):
            for sx in range(source.width):
                dx, dy = x + sx, y + sy
                if not self.inside(dx, dy):
                    continue
                src = source._cells[sy][sx]
                self._cells[dy][dx] = Cell(src.ch, src.fg, src.bg, src.wide_tail)

    # -- 输出 -------------------------------------------------------------

    def row_text(self, y: int) -> str:
        """单行纯文本（不含颜色，宽字符占位尾格被跳过）。"""
        if not (0 <= y < self.height):
            raise IndexError(f"行越界：{y}")
        return "".join(
            cell.ch for cell in self._cells[y] if not cell.wide_tail
        )

    def to_plain(self) -> str:
        return "\n".join(self.row_text(y) for y in range(self.height))

    def to_ansi(self) -> str:
        """一次性拼接为 ANSI 字符串。

        同一行内只在样式变化时输出 SGR，行尾若有样式则补 ``\\x1b[0m``，
        避免颜色泄漏到后续终端输出。
        """
        lines: list[str] = []
        for row in self._cells:
            parts: list[str] = []
            current_fg: Optional[Color] = None
            current_bg: Optional[Color] = None
            styled = False

            for cell in row:
                if cell.wide_tail:
                    continue
                if cell.fg != current_fg:
                    parts.append(sgr_fg(cell.fg, self.mode))
                    current_fg = cell.fg
                    styled = True
                if cell.bg != current_bg:
                    parts.append(sgr_bg(cell.bg, self.mode))
                    current_bg = cell.bg
                    styled = True
                parts.append(cell.ch or " ")

            if styled:
                parts.append(_RESET_ALL)
            lines.append("".join(parts))
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# 点阵画布
# ---------------------------------------------------------------------------


# 盲文点位的位掩码：BRAILLE_BITS[row][column]
#   1 4
#   2 5
#   3 6
#   7 8
BRAILLE_BITS: tuple[tuple[int, int], ...] = (
    (0x01, 0x08),
    (0x02, 0x10),
    (0x04, 0x20),
    (0x40, 0x80),
)


class DotCanvas:
    """子格点阵画布。

    每个字符格包含 ``sub_x * sub_y`` 个点。点只带前景色，
    聚合字符时取该格中“扫描顺序第一个非空点”的颜色。
    """

    def __init__(self, width_cells: int, height_cells: int, sub_x: int = 2, sub_y: int = 4) -> None:
        if width_cells <= 0 or height_cells <= 0:
            raise ValueError(f"点阵尺寸必须为正：{width_cells}x{height_cells}")
        if sub_x <= 0 or sub_y <= 0:
            raise ValueError(f"子格尺寸必须为正：{sub_x}x{sub_y}")
        self.width_cells = int(width_cells)
        self.height_cells = int(height_cells)
        self.sub_x = int(sub_x)
        self.sub_y = int(sub_y)
        self.width = self.width_cells * self.sub_x
        self.height = self.height_cells * self.sub_y
        self._colors: list[list[Optional[Color]]] = [
            [None] * self.width for _ in range(self.height)
        ]
        self._hits: list[list[int]] = [
            [0] * self.width for _ in range(self.height)
        ]

    def inside(self, x: int, y: int) -> bool:
        return 0 <= x < self.width and 0 <= y < self.height

    def set_dot(self, x: int, y: int, color: Color) -> None:
        """点亮一个点；重复点亮会累加命中次数（用于散点重叠可见性）。"""
        if not self.inside(x, y):
            return
        self._colors[y][x] = color
        self._hits[y][x] += 1

    def get_dot(self, x: int, y: int) -> tuple[Optional[Color], int]:
        if not self.inside(x, y):
            raise IndexError(f"点越界：({x}, {y})，点阵 {self.width}x{self.height}")
        return self._colors[y][x], self._hits[y][x]

    def get_hits(self, x: int, y: int) -> int:
        return self.get_dot(x, y)[1]

    def is_empty(self) -> bool:
        return all(color is None for row in self._colors for color in row)

    def count_dots(self) -> int:
        return sum(1 for row in self._colors for color in row if color is not None)

    def iter_set_dots(self) -> Iterator[tuple[int, int, Color, int]]:
        for y, row in enumerate(self._colors):
            for x, color in enumerate(row):
                if color is not None:
                    yield x, y, color, self._hits[y][x]

    def to_canvas(self, backend: "Backend", mode: ColorMode | str = ColorMode.TRUECOLOR) -> Canvas:
        return render_dots(self, backend, mode)


@dataclass(frozen=True)
class Backend:
    """点阵后端描述。"""

    key: str
    label_zh: str
    label_en: str
    sub_x: int
    sub_y: int
    encoder: str


BRAILLE = Backend("braille", "盲文点阵", "braille", 2, 4, "braille")
HALF = Backend("half", "半块字符", "half-block", 1, 2, "half")
BACKENDS: dict[str, Backend] = {BRAILLE.key: BRAILLE, HALF.key: HALF}


def dot_canvas(backend: Backend, width_cells: int, height_cells: int) -> DotCanvas:
    return DotCanvas(width_cells, height_cells, backend.sub_x, backend.sub_y)


def _encode_braille(dots: DotCanvas, mode: ColorMode) -> Canvas:
    canvas = Canvas(dots.width_cells, dots.height_cells, mode)
    for cy in range(dots.height_cells):
        for cx in range(dots.width_cells):
            bits = 0
            color: Optional[Color] = None
            for ry in range(4):
                for rx in range(2):
                    dot_color = dots._colors[cy * 4 + ry][cx * 2 + rx]
                    if dot_color is not None:
                        bits |= BRAILLE_BITS[ry][rx]
                        if color is None:
                            color = dot_color
            # 整格无点时用普通空格，而不是 U+2800 空白盲文，
            # 后者在部分字体/终端里会被当作占位符渲染成异常宽度。
            canvas.set(cx, cy, chr(0x2800 + bits) if bits else " ", fg=color)
    return canvas


def _encode_half(dots: DotCanvas, mode: ColorMode) -> Canvas:
    canvas = Canvas(dots.width_cells, dots.height_cells, mode)
    for cy in range(dots.height_cells):
        for cx in range(dots.width_cells):
            top = dots._colors[cy * 2][cx]
            bottom = dots._colors[cy * 2 + 1][cx]
            if top is None and bottom is None:
                canvas.set(cx, cy, " ")
            elif bottom is None:
                canvas.set(cx, cy, "▀", fg=top)
            elif top is None:
                canvas.set(cx, cy, "▄", fg=bottom)
            elif top == bottom:
                canvas.set(cx, cy, "█", fg=top)
            else:
                canvas.set(cx, cy, "▀", fg=top, bg=bottom)
    return canvas


def render_dots(
    dots: DotCanvas,
    backend: Backend,
    mode: ColorMode | str = ColorMode.TRUECOLOR,
) -> Canvas:
    """把点阵聚合为字符画布。"""
    resolved = ColorMode.coerce(mode)
    if backend.encoder == "braille":
        return _encode_braille(dots, resolved)
    if backend.encoder == "half":
        return _encode_half(dots, resolved)
    raise ValueError(f"未知点阵编码器：{backend.encoder}")


# ---------------------------------------------------------------------------
# 点阵绘制原语
# ---------------------------------------------------------------------------


def _brush(dots: DotCanvas, x: int, y: int, color: Color, thickness: int) -> None:
    if thickness <= 1:
        dots.set_dot(x, y, color)
        return
    low = -(thickness // 2)
    for oy in range(low, low + thickness):
        for ox in range(low, low + thickness):
            dots.set_dot(x + ox, y + oy, color)


def draw_line(
    dots: DotCanvas,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    color: Color,
    thickness: int = 1,
) -> None:
    """Bresenham 直线，可带方头粗细。"""
    dx = abs(x1 - x0)
    sx = 1 if x0 < x1 else -1
    dy = -abs(y1 - y0)
    sy = 1 if y0 < y1 else -1
    err = dx + dy

    while True:
        _brush(dots, x0, y0, color, thickness)
        if x0 == x1 and y0 == y1:
            break
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy


def fill_dots(
    dots: DotCanvas,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    color: Color,
) -> None:
    """填充点阵矩形，坐标包含端点。"""
    left, right = sorted((x0, x1))
    top, bottom = sorted((y0, y1))
    for y in range(top, bottom + 1):
        for x in range(left, right + 1):
            dots.set_dot(x, y, color)


def plot_marker(
    dots: DotCanvas,
    x: int,
    y: int,
    color: Color,
    base_color: Color,
    radius_x: int = 1,
    radius_y: int = 1,
) -> None:
    """画散点标记；同一位置重复命中时向白色提亮，体现重叠。"""
    for oy in range(-radius_y, radius_y + 1):
        for ox in range(-radius_x, radius_x + 1):
            hits = dots.get_hits(x + ox, y + oy) if dots.inside(x + ox, y + oy) else 0
            if hits == 0:
                dots.set_dot(x + ox, y + oy, color)
            else:
                dots.set_dot(
                    x + ox,
                    y + oy,
                    base_color.mix(Color(255, 255, 255), min(0.65, 0.25 * hits)),
                )

# -*- coding: utf-8 -*-
"""ANSI 终端输出 -> PNG（按真实终端栅格绘制，CJK 严格 2 列）。

为什么不用浏览器截图：HTML 里中文字符宽度不等于 2 个 ASCII 宽度，
右边框/表格会看起来错位——那是预览的错，不是终端输出的错。
这里按 widths.py 的规则（W/F=2、组合=0、其它=1）逐字符缩放到
固定单元格，所见即终端所见。

用法:
    python ansi2png.py <in.txt> <out.png> [--cols 96] [--title 标题] [--scale 2]
"""
import argparse
import os
import re
import sys
import unicodedata

from PIL import Image, ImageDraw, ImageFont

SGR = re.compile(r"\x1b\[([0-9;]*)m")
OSC = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
OTHER_ESC = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

CELL_W = 9
CELL_H = 22
MARGIN_X = 18
TITLE_H = 36
TOP_PAD = 12
FOOT_H = 30
BG = (13, 17, 23)
BAR = (21, 27, 38)
DEFAULT_FG = (255, 255, 255)


def _find_font(cands):
    for p in cands:
        if os.path.isfile(p):
            return p
    return ""


#: 等宽 CJK 字体（ASCII 半宽 = CJK 一半）：这些 ttc 在 Windows 上是 SimSun/MS Gothic。
#: 本脚本只是**文档工具**（生成 docs/shots 的视觉基线），不参与运行；没字体就报错退出。
FONT_TEXT = _find_font([
    r"C:\Windows\Fonts\simsun.ttc",
    r"C:\Windows\Fonts\msgothic.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/arphic/uming.ttc",
])
FONT_UI = _find_font([r"C:\Windows\Fonts\msyh.ttc",
                      "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"]) or FONT_TEXT
FONT_MONO = _find_font([r"C:\Windows\Fonts\consola.ttf",
                        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"]) or FONT_TEXT


def xterm_rgb(n):
    base16 = [(0, 0, 0), (128, 0, 0), (0, 128, 0), (128, 128, 0),
              (0, 0, 128), (128, 0, 128), (0, 128, 128), (192, 192, 192),
              (128, 128, 128), (255, 0, 0), (0, 255, 0), (255, 255, 0),
              (0, 0, 255), (255, 0, 255), (0, 255, 255), (255, 255, 255)]
    if n < 16:
        return base16[n]
    if n < 232:
        n -= 16
        steps = (0, 95, 135, 175, 215, 255)
        return (steps[n // 36], steps[(n % 36) // 6], steps[n % 6])
    v = 8 + (n - 232) * 10
    return (v, v, v)


class St:
    def __init__(self):
        self.fg = DEFAULT_FG
        self.bg = None
        self.bold = self.dim = self.italic = self.underline = self.strike = False

    def feed(self, params):
        if params in ("", "0"):
            self.fg = DEFAULT_FG
            self.bg = None
            self.bold = self.dim = self.italic = self.underline = self.strike = False
            return
        parts = params.split(";")
        i = 0
        while i < len(parts):
            p = parts[i]
            if p == "":
                i += 1
                continue
            n = int(p) if p.isdigit() else 0
            if n == 0:
                self.feed("")
            elif n == 1:
                self.bold = True
            elif n == 2:
                self.dim = True
            elif n == 3:
                self.italic = True
            elif n == 4:
                self.underline = True
            elif n == 9:
                self.strike = True
            elif n == 22:
                self.bold = self.dim = False
            elif n == 23:
                self.italic = False
            elif n == 24:
                self.underline = False
            elif n == 29:
                self.strike = False
            elif n == 39:
                self.fg = DEFAULT_FG
            elif n == 49:
                self.bg = None
            elif n == 48 and i + 1 < len(parts):
                if parts[i + 1] == "2" and i + 4 < len(parts):
                    self.bg = (int(parts[i + 2]), int(parts[i + 3]),
                               int(parts[i + 4]))
                    i += 4
                elif parts[i + 1] == "5" and i + 2 < len(parts):
                    self.bg = xterm_rgb(int(parts[i + 2]))
                    i += 2
            elif 30 <= n <= 37:
                self.fg = xterm_rgb(n - 30)
            elif 90 <= n <= 97:
                self.fg = xterm_rgb(n - 90 + 8)
            elif 40 <= n <= 47:
                self.bg = xterm_rgb(n - 40)
            elif n == 38 and i + 1 < len(parts):
                if parts[i + 1] == "2" and i + 4 < len(parts):
                    self.fg = (int(parts[i + 2]), int(parts[i + 3]), int(parts[i + 4]))
                    i += 4
                elif parts[i + 1] == "5" and i + 2 < len(parts):
                    self.fg = xterm_rgb(int(parts[i + 2]))
                    i += 2
            i += 1

    def color(self):
        r, g, b = self.fg
        if self.dim:
            r = int(r * 0.55 + BG[0] * 0.45)
            g = int(g * 0.55 + BG[1] * 0.45)
            b = int(b * 0.55 + BG[2] * 0.45)
        return (r, g, b)


def char_cells(ch):
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


_font_cache = {}


def get_font(bold):
    key = bool(bold)
    if key not in _font_cache:
        _font_cache[key] = ImageFont.truetype(FONT_TEXT, CELL_H - 3)
    return _font_cache[key]


#: 制表符/块元素：按单元格坐标手绘（字体里的同名字形宽度不一，缩放后会糊）
_BOX = {
    "─": "h", "━": "h", "│": "v", "┃": "v", "╭": "tl", "╮": "tr",
    "╰": "bl", "╯": "br", "┌": "tl", "┐": "tr", "└": "bl", "┘": "br",
    "├": "lt", "┤": "rt", "┬": "td", "┴": "tu", "┼": "x",
    "┆": "vdash", "▌": "half",
    # [2026-10-31] 进度条改用八分之一块：预览也必须按比例手绘，否则字体
    # 缩放后末格只剩一条细线，预览和真实终端对不上（会误导视觉验收）。
    "▏": "eighth", "▎": "quarter", "▍": "three8", "▋": "five8",
    "▊": "six8", "▉": "seven8", "█": "full", "●": "dot",
}


def draw_box(canvas, x, y, ch, cells, color):
    w = cells * CELL_W
    h = CELL_H
    mx = x + w // 2
    my = y + h // 2
    d = ImageDraw.Draw(canvas)
    kind = _BOX[ch]
    lw = 1
    if kind in ("h", "x", "lt", "rt", "td", "tu"):
        d.line([x, my, x + w - 1, my], fill=color + (255,), width=lw)
    if kind in ("v", "x", "lt", "rt", "td", "tu"):
        d.line([mx, y, mx, y + h - 1], fill=color + (255,), width=lw)
    if kind in ("tl", "tr", "bl", "br"):
        # 圆角/直角统一按两段短线画，避免不同字体的圆角半径差异
        vertical_down = kind in ("tl", "tr")
        horizontal_right = kind in ("tl", "bl")
        vy0, vy1 = (y, my) if vertical_down else (my, y + h - 1)
        hx0, hx1 = (mx, x + w - 1) if horizontal_right else (x, mx)
        d.line([mx, vy0, mx, vy1], fill=color + (255,), width=lw)
        d.line([hx0, my, hx1, my], fill=color + (255,), width=lw)
    elif kind == "vdash":
        step = max(2, h // 5)
        for yy in range(y, y + h, step * 2):
            d.line([mx, yy, mx, min(y + h - 1, yy + step - 1)],
                   fill=color + (255,), width=lw)
    elif kind in ("eighth", "quarter", "three8", "half", "five8",
                  "six8", "seven8", "full"):
        ratio = {"eighth": 0.125, "quarter": 0.25, "three8": 0.375,
                 "half": 0.5, "five8": 0.625, "six8": 0.75,
                 "seven8": 0.875, "full": 1.0}[kind]
        d.rectangle([x, y, x + int(w * ratio), y + h - 1], fill=color + (255,))
    elif kind == "dot":
        r = int(min(w, h) * 0.34)
        d.ellipse([mx - r, my - r, mx + r, my + r], fill=color + (255,))
    canvas.alpha_composite(Image.new("RGBA", (1, 1)))  # 保持 draw 句柄有效


def draw_char(canvas, x, y, ch, cells, color, bold):
    """把单字符缩放到 cells*CELL_W 宽后绘制，保证栏位严格对齐。"""
    if ch in _BOX:
        draw_box(canvas, x, y, ch, cells, color)
        return max(1, cells * CELL_W)
    target_w = max(1, cells * CELL_W)
    font = get_font(bold)
    try:
        gw = max(1, int(round(font.getlength(ch))))
    except Exception:
        gw = CELL_W
    gh = CELL_H + 6
    tmp = Image.new("RGBA", (gw + 4, gh), (0, 0, 0, 0))
    d = ImageDraw.Draw(tmp)
    stroke = 1 if bold else 0
    d.text((2, 0), ch, font=font, fill=color + (255,),
           stroke_width=stroke, stroke_fill=color + (255,))
    tmp = tmp.resize((target_w, int(gh * target_w / float(gw + 4))), Image.LANCZOS)
    if tmp.height > CELL_H:
        tmp = tmp.crop((0, 0, tmp.width, CELL_H))
    canvas.alpha_composite(tmp, (x, y))
    return target_w


def render(text, cols=96, title="XLLY CLI", scale=1):
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    w = cols * CELL_W + MARGIN_X * 2
    h = TITLE_H + TOP_PAD + len(lines) * CELL_H + FOOT_H
    img = Image.new("RGBA", (w, h), BG + (255,))
    d = ImageDraw.Draw(img)
    # 标题栏
    d.rectangle([0, 0, w, TITLE_H], fill=BAR + (255,))
    d.line([0, TITLE_H, w, TITLE_H], fill=(31, 41, 55, 255), width=1)
    for i, c in enumerate(((255, 95, 87), (254, 188, 46), (40, 200, 64))):
        d.ellipse([14 + i * 18, 13, 25 + i * 18, 24], fill=c + (255,))
    ui = ImageFont.truetype(FONT_UI, 14)
    d.text((76, 10), title, font=ui, fill=(150, 160, 180, 255))
    # 正文
    for li, line in enumerate(lines):
        line = OSC.sub("", line)
        st = St()
        x = MARGIN_X
        col = 0
        y = TITLE_H + TOP_PAD + li * CELL_H
        i = 0
        while i < len(line):
            m = SGR.match(line, i)
            if m:
                st.feed(m.group(1))
                i = m.end()
                continue
            if line[i] == "\x1b":
                m2 = OTHER_ESC.match(line, i)
                i = m2.end() if m2 else i + 1
                continue
            ch = line[i]
            i += 1
            cells = char_cells(ch)
            if cells == 0:
                continue
            if col + cells > cols:
                break
            if st.bg:
                d.rectangle([x, y, x + cells * CELL_W - 1, y + CELL_H - 1],
                            fill=st.bg + (255,))
            draw_char(img, x, y, ch, cells, st.color(), st.bold)
            if st.underline:
                d.line([x, y + CELL_H - 3, x + cells * CELL_W, y + CELL_H - 3],
                       fill=st.color() + (255,), width=1)
            if st.strike:
                d.line([x, y + CELL_H // 2, x + cells * CELL_W, y + CELL_H // 2],
                       fill=st.color() + (255,), width=1)
            x += cells * CELL_W
            col += cells
    # 页脚
    mono = ImageFont.truetype(FONT_MONO, 12)
    d.text((MARGIN_X, h - FOOT_H + 8),
           "terminal grid preview - %d cols, CJK = 2 cells" % cols,
           font=mono, fill=(100, 116, 139, 255))
    if scale != 1:
        img = img.resize((int(w * scale), int(h * scale)), Image.LANCZOS)
    return img.convert("RGB")


def main():
    if not FONT_TEXT:
        raise SystemExit("找不到等宽 CJK 字体（SimSun / MS Gothic / Noto CJK），"
                         "本脚本只用于生成文档视觉基线")
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--cols", type=int, default=96)
    ap.add_argument("--title", default="XLLY CLI")
    ap.add_argument("--scale", type=int, default=1)
    a = ap.parse_args()
    text = open(a.src, encoding="utf-8").read()
    img = render(text, a.cols, a.title, a.scale)
    img.save(a.dst)
    print("wrote", a.dst, img.size)


if __name__ == "__main__":
    main()
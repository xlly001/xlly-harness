# -*- coding: utf-8 -*-
"""XLLY 猫娘立绘 v5：闭合曲线路径 + 统一描边 + 分层虹膜 + 体积阴影。"""
import os, sys, math

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
except ImportError:
    print("NO_PIL")
    sys.exit(2)

W, S = 2048, 2
D = W * S
OUT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets"))

BG0 = (7, 10, 17, 255)
BG1 = (30, 20, 52, 255)
HL = (243, 241, 253, 255)
HD = (186, 176, 222, 255)
HS = (118, 104, 170, 255)
SKIN = (253, 232, 221, 255)
SKD = (235, 196, 184, 255)
SKH = (255, 246, 240, 255)
LINE = (58, 40, 80, 255)
EY1 = (140, 252, 230, 255)
EY2 = (14, 116, 128, 255)
PINK = (247, 160, 180, 255)
CL = (22, 27, 42, 255)
CL2 = (40, 50, 74, 255)
GOLD = (250, 204, 90, 255)
CYAN = (110, 240, 220, 255)


def B(b):
    return tuple(int(round(v * S)) for v in b)


def P(p):
    return [(int(round(x * S)), int(round(y * S))) for x, y in p]


def mir(b):
    return (W - b[2], b[1], W - b[0], b[3])


def vgrad(size, c1, c2):
    w, h = size
    col = Image.new("RGBA", (1, max(1, h)))
    px = col.load()
    for y in range(max(1, h)):
        t = y / float(max(1, h - 1))
        px[0, y] = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(4))
    return col.resize(size, Image.BILINEAR)


def gell(img, box, c1, c2, outline=None, width=0):
    x0, y0, x1, y1 = B(box)
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0:
        return
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).ellipse((0, 0, w - 1, h - 1), fill=255)
    img.paste(vgrad((w, h), c1, c2), (x0, y0), m)
    if outline:
        ImageDraw.Draw(img).ellipse(B(box), outline=outline, width=int(width * S))


def glow(img, box, color, r, a):
    aw = 640
    k = aw / float(W)
    sm = Image.new("RGBA", (aw, aw), (0, 0, 0, 0))
    ImageDraw.Draw(sm).ellipse([v * k for v in box], fill=color[:3] + (a,))
    sm = sm.filter(ImageFilter.GaussianBlur(max(1, r * k)))
    return Image.alpha_composite(img, sm.resize((D, D), Image.BILINEAR))


def curve(pts, n=22, closed=False):
    seq = list(pts)
    if closed:
        seq = [pts[-1]] + list(pts) + [pts[0], pts[1]]
    else:
        seq = [pts[0]] + list(pts) + [pts[-1]]
    out = []
    for i in range(len(seq) - 3):
        p0, p1, p2, p3 = seq[i], seq[i + 1], seq[i + 2], seq[i + 3]
        for j in range(n):
            t = j / float(n)
            t2, t3 = t * t, t * t * t
            out.append((0.5 * (2 * p1[0] + (-p0[0] + p2[0]) * t + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3),
                        0.5 * (2 * p1[1] + (-p0[1] + p2[1]) * t + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)))
    return out


def shape(img, pts, c1, c2, closed=False, outline=None, width=0):
    pp = curve(pts, closed=closed) if closed else curve(pts)
    pix = P(pp)
    xs = [p[0] for p in pix]
    ys = [p[1] for p in pix]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    w, h = x1 - x0 + 1, y1 - y0 + 1
    if w <= 0 or h <= 0:
        return pp
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).polygon([(x - x0, y - y0) for x, y in pix], fill=255)
    img.paste(vgrad((w, h), c1, c2), (x0, y0), m)
    if outline:
        dr = ImageDraw.Draw(img)
        dr.line(pix + [pix[0]], fill=outline, width=int(width * S), joint="curve")
    return pp

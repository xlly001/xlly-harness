# -*- coding: utf-8 -*-
"""XLLY 猫娘半身立绘，纯代码合成。2x 超采样 + 高分辨率输出。"""
import os, sys, math

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
except ImportError:
    print("NO_PIL")
    sys.exit(2)

W = 2048
S = 2
D = W * S
OUT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets"))

BG0 = (8, 11, 18, 255)
BG1 = (26, 18, 46, 255)
HL = (240, 238, 252, 255)
HD = (182, 174, 220, 255)
HS = (120, 108, 172, 255)
SKIN = (252, 230, 218, 255)
SKD = (236, 198, 184, 255)
LINE = (62, 44, 84, 255)
EY1 = (120, 250, 226, 255)
EY2 = (16, 128, 136, 255)
PINK = (246, 158, 178, 255)
CL = (20, 26, 40, 255)
CL2 = (36, 46, 70, 255)
GOLD = (250, 202, 84, 255)
CYAN = (110, 240, 220, 255)


def B(b):
    return tuple(int(round(v * S)) for v in b)


def P(p):
    return [(int(round(x * S)), int(round(y * S))) for x, y in p]


def mir(b):
    return (W - b[2], b[1], W - b[0], b[3])


def vgrad(size, c1, c2):
    w, h = size
    col = Image.new("RGBA", (1, h))
    px = col.load()
    for y in range(h):
        t = y / max(1, h - 1)
        px[0, y] = tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(4))
    return col.resize(size, Image.BILINEAR)


def gell(img, box, c1, c2):
    x0, y0, x1, y1 = B(box)
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0:
        return
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).ellipse((0, 0, w - 1, h - 1), fill=255)
    img.paste(vgrad((w, h), c1, c2), (x0, y0), m)


def glow(img, box, color, r, a):
    aw = 512
    k = aw / float(W)
    sm = Image.new("RGBA", (aw, aw), (0, 0, 0, 0))
    ImageDraw.Draw(sm).ellipse([v * k for v in box], fill=color[:3] + (a,))
    sm = sm.filter(ImageFilter.GaussianBlur(max(1, r * k)))
    return Image.alpha_composite(img, sm.resize((D, D), Image.BILINEAR))


def catmull(pts, n=26):
    ext = [pts[0]] + list(pts) + [pts[-1]]
    out = []
    for i in range(len(ext) - 3):
        p0, p1, p2, p3 = ext[i], ext[i + 1], ext[i + 2], ext[i + 3]
        for j in range(n):
            t = j / float(n)
            t2, t3 = t * t, t * t * t
            x = 0.5 * (2 * p1[0] + (-p0[0] + p2[0]) * t + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
            y = 0.5 * (2 * p1[1] + (-p0[1] + p2[1]) * t + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
            out.append((x, y))
    out.append((pts[-1][0], pts[-1][1]))
    return out


def ribbon(d, pts, w0, w1, fill, outline=None, inset=0.0):
    c = catmull(pts)
    n = len(c)
    L, R = [], []
    for i, (x, y) in enumerate(c):
        t = i / float(n - 1)
        hw = (w0 + (w1 - w0) * t) / 2.0
        if i == 0:
            dx, dy = c[1][0] - x, c[1][1] - y
        elif i == n - 1:
            dx, dy = x - c[i - 1][0], y - c[i - 1][1]
        else:
            dx, dy = c[i + 1][0] - c[i - 1][0], c[i + 1][1] - c[i - 1][1]
        ln = max(1e-6, math.hypot(dx, dy))
        nx, ny = -dy / ln, dx / ln
        L.append((x + nx * hw, y + ny * hw))
        R.append((x - nx * hw, y - ny * hw))
    if outline is not None:
        d.polygon(P(L + R[::-1]), fill=outline)
        k = max(1.0, inset)
        Li = [(L[i][0] + (R[i][0] - L[i][0]) * k, L[i][1] + (R[i][1] - L[i][1]) * k) for i in range(n)]
        Ri = [(R[i][0] + (L[i][0] - R[i][0]) * k, R[i][1] + (L[i][1] - R[i][1]) * k) for i in range(n)]
        d.polygon(P(Li + Ri[::-1]), fill=fill)
    else:
        d.polygon(P(L + R[::-1]), fill=fill)
    return c


def spike(d, c, ang, length, halfw, col):
    ex, ey = c[-1]
    bx, by = c[max(0, len(c) - 10)]
    ln = max(1e-6, math.hypot(ex - bx, ey - by))
    tx, ty = (ex - bx) / ln, (ey - by) / ln
    a = math.radians(ang)
    rx, ry = tx * math.cos(a) - ty * math.sin(a), tx * math.sin(a) + ty * math.cos(a)
    px, py = -ry, rx
    d.polygon(P([(ex - px * halfw, ey - py * halfw), (ex + rx * length, ey + ry * length),
                 (ex + px * halfw, ey + py * halfw)]), fill=col)


def build():
    img = Image.new("RGBA", (D, D), BG0)
    img.paste(vgrad((D, D), BG1, BG0), (0, 0))
    img = glow(img, (180, 40, 1870, 1520), (62, 34, 112), 300, 120)
    img = glow(img, (400, 360, 1650, 1420), (12, 74, 88), 280, 95)
    d = ImageDraw.Draw(img, "RGBA")
    sw = lambda v: int(round(v * S))

    # 尾巴：宽度渐变的锥形 + 毛梢
    tc = ribbon(d, [(1110, 1936), (1332, 1840), (1584, 1712), (1790, 1512), (1892, 1276), (1904, 1086)],
                82, 24, HL, outline=HD, inset=0.10)
    spike(d, tc, -20, 104, 15, HL)
    spike(d, tc, 0, 122, 17, HL)
    spike(d, tc, 22, 96, 13, HD)
    d.ellipse(B((1080, 1856, 1284, 2000)), fill=HD)

    # 身体
    gell(img, (596, 1348, 1452, 2290), CL2, CL)
    d.polygon(P([(600, 2260), (856, 1388), (1192, 1388), (1448, 2260)]), fill=CL)
    d.polygon(P([(938, 1380), (1024, 1676), (1110, 1380)]), fill=(242, 246, 255, 232))
    d.polygon(P([(960, 1452), (1024, 1700), (1088, 1452)]), fill=CYAN)

    # 脖子（顶端藏进脸里，两侧加深做圆柱感）
    d.rounded_rectangle(B((946, 1058, 1102, 1352)), radius=sw(62), fill=(216, 174, 162, 255))
    d.rounded_rectangle(B((968, 1046, 1080, 1338)), radius=sw(54), fill=SKIN)

    # 后发
    gell(img, (490, 350, 1558, 1500), HL, HD)
    d.polygon(P([(506, 940), (368, 1520), (548, 1988), (716, 1900), (664, 1220)]), fill=HD)
    d.polygon(P([(1542, 940), (1680, 1520), (1500, 1988), (1332, 1900), (1384, 1220)]), fill=HD)

    # 猫耳
    for s in (0, 1):
        b = (620, 452, 906, 1160)
        if s:
            b = mir(b)
        d.polygon(P([(b[0] + 30, b[3]), (b[0] + 88, b[1]), (b[2], b[3] - 70)]), fill=HL)
        d.polygon(P([(b[0] + 92, b[3] - 40), (b[0] + 112, b[1] + 132), (b[2] - 52, b[3] - 132)]), fill=PINK)

    # 脸 + 饱满下颌
    gell(img, (830, 660, 1218, 1182), SKIN, SKD)
    gell(img, (878, 980, 1170, 1246), SKIN, SKD)
    d.arc(B((948, 1116, 1100, 1236)), 18, 162, fill=(210, 164, 154, 150), width=sw(12))

    # 眼睛
    for s in (0, 1):
        eb = (872, 884, 986, 1002)
        if s:
            eb = mir(eb)
        d.ellipse(B(eb), fill=(255, 253, 255, 255))
        ix0, iy0, ix1, iy1 = B((eb[0] + 7, eb[1] + 7, eb[2] - 7, eb[3] - 7))
        cx, cy = (ix0 + ix1) / 2.0, (iy0 + iy1) / 2.0
        r = (ix1 - ix0) / 2.0
        gell(img, ((cx - r) / S, (cy - r) / S, (cx + r) / S, (cy + r) / S), EY1, EY2)
        pr = r * 0.44
        d.ellipse((cx - pr, cy - pr * 1.1, cx + pr, cy + pr * 1.1), fill=(16, 30, 44, 255))
        d.ellipse((cx - r * 0.60, cy - r * 0.74, cx - r * 0.12, cy - r * 0.22), fill=(255, 255, 255, 238))
        d.ellipse((cx + r * 0.14, cy + r * 0.24, cx + r * 0.44, cy + r * 0.54), fill=(255, 255, 255, 165))
        d.ellipse(B(eb), outline=LINE, width=sw(13))
        d.line(P([(eb[0] - 8, eb[1] + 6), (eb[0] + 8, eb[1] - 22), (eb[2] - 30, eb[1] - 24)]),
               fill=LINE, width=sw(15), joint="curve")
        d.arc(B((eb[0] - 4, eb[1] - 46, eb[2] + 4, eb[1] + 24)), 198, 342, fill=LINE, width=sw(9))

    # 鼻嘴腮红
    d.polygon(P([(1012, 1058), (1036, 1058), (1024, 1076)]), fill=(230, 146, 156, 255))
    d.arc(B((988, 1068, 1024, 1094)), 0, 150, fill=(198, 106, 116, 255), width=sw(7))
    d.arc(B((1024, 1068, 1060, 1094)), 30, 180, fill=(198, 106, 116, 255), width=sw(7))
    for s in (0, 1):
        rb = (856, 1032, 982, 1098)
        if s:
            rb = mir(rb)
        d.ellipse(B(rb), fill=(246, 150, 160, 95))

    # 呆毛（弧形发束）+ 头顶发丝
    ribbon(d, [(1082, 520), (1096, 404), (1050, 300), (1004, 212)], 64, 16, HL, outline=HD, inset=0.12)
    d.arc(B((560, 520, 760, 900)), 250, 340, fill=HS, width=sw(7))
    d.arc(B((1290, 520, 1490, 900)), 200, 290, fill=HS, width=sw(7))

    # 刘海（底边最低 790，眼睛顶 884，不遮挡）
    gell(img, (812, 470, 1236, 900), HL, HD)
    d.polygon(P([(812, 792), (866, 682), (928, 800), (1000, 668), (1072, 806), (1140, 676),
                 (1236, 780), (1226, 470), (826, 470)]), fill=HL)
    d.polygon(P([(1000, 668), (1072, 806), (1136, 700), (1058, 640)]), fill=HD)
    d.polygon(P([(866, 682), (928, 800), (968, 690), (906, 636)]), fill=HD)
    # 侧发（x 不超过 812，远离眼睛外缘 872）
    d.polygon(P([(700, 830), (812, 880), (786, 1180), (716, 1442), (664, 1240), (668, 960)]), fill=HL)
    d.polygon(P([(1348, 830), (1236, 880), (1262, 1180), (1332, 1442), (1384, 1240), (1380, 960)]), fill=HL)
    # 高光挑染（放在脸颊外侧，不压眼睛）
    d.polygon(P([(1200, 1090), (1240, 1250), (1268, 1120), (1242, 1020)]), fill=HS)

    # 项圈 + 铃铛
    d.arc(B((930, 1296, 1118, 1454)), 20, 160, fill=(26, 32, 48, 255), width=sw(32))
    img = glow(img, (952, 1320, 1096, 1464), (60, 200, 190), 46, 85)
    d = ImageDraw.Draw(img, "RGBA")
    d.ellipse(B((998, 1384, 1052, 1442)), fill=GOLD)
    d.ellipse(B((1008, 1394, 1026, 1412)), fill=(255, 242, 196, 255))
    d.line(P([(1024, 1442), (1024, 1466)]), fill=GOLD, width=sw(8))

    img = glow(img, (862, 874, 996, 1012), CYAN, 76, 115)
    img = glow(img, (1052, 874, 1186, 1012), CYAN, 76, 115)

    dd = ImageDraw.Draw(img, "RGBA")
    try:
        f = ImageFont.truetype("consola.ttf", sw(42))
    except Exception:
        try:
            f = ImageFont.truetype("arial.ttf", sw(42))
        except Exception:
            f = ImageFont.load_default()
    dd.text((sw(1414), sw(1922)), "XLLY", font=f, fill=(146, 232, 222, 215))
    dd.text((sw(140), sw(1922)), "[ ok ] ready", font=f, fill=(122, 152, 172, 195))
    dd.rectangle(B((56, 56, 1992, 1992)), outline=(84, 204, 204, 72), width=sw(3))
    return img.resize((W, W), Image.LANCZOS)


def main():
    if not os.path.isdir(OUT):
        os.makedirs(OUT)
    img = build().convert("RGB")
    full = os.path.join(OUT, "xlly_avatar.png")
    img.save(full, "PNG")
    img.resize((512, 512), Image.LANCZOS).save(os.path.join(OUT, "xlly_avatar_512.png"), "PNG")
    print("SAVED", full)
    print("SIZE", os.path.getsize(full))


main()

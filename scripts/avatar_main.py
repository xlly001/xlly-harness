# -*- coding: utf-8 -*-
"""XLLY 猫娘立绘 v5 主程序。"""
import os, sys, math
from PIL import Image, ImageDraw, ImageFilter, ImageFont
import avatar_lib as L

W, S, D = L.W, L.S, L.D
OUT = L.OUT
HL, HD, HS = L.HL, L.HD, L.HS
SKIN, SKD, SKH = L.SKIN, L.SKD, L.SKH
LINE, EY1, EY2, PINK = L.LINE, L.EY1, L.EY2, L.PINK
CL, CL2, GOLD, CYAN = L.CL, L.CL2, L.GOLD, L.CYAN
sw = lambda v: int(round(v * S))


def ribbon(img, pts, w0, w1, c1, c2, outline=None, ow=0, n=22):
    c = L.curve(pts, n=n)
    N = len(c)
    A, Bp = [], []
    for i, (x, y) in enumerate(c):
        t = i / float(N - 1)
        hw = (w0 + (w1 - w0) * t) / 2.0
        if i == 0:
            dx, dy = c[1][0] - x, c[1][1] - y
        elif i == N - 1:
            dx, dy = x - c[i - 1][0], y - c[i - 1][1]
        else:
            dx, dy = c[i + 1][0] - c[i - 1][0], c[i + 1][1] - c[i - 1][1]
        ln = max(1e-6, math.hypot(dx, dy))
        nx, ny = -dy / ln, dx / ln
        A.append((x + nx * hw, y + ny * hw))
        Bp.append((x - nx * hw, y - ny * hw))
    poly = A + Bp[::-1]
    pix = L.P(poly)
    xs = [p[0] for p in pix]
    ys = [p[1] for p in pix]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    w, h = x1 - x0 + 1, y1 - y0 + 1
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).polygon([(x - x0, y - y0) for x, y in pix], fill=255)
    img.paste(L.vgrad((w, h), c1, c2), (x0, y0), m)
    if outline:
        ImageDraw.Draw(img).line(pix + [pix[0]], fill=outline, width=sw(ow), joint="curve")
    return c


def bbox_of(pts):
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def main():
    if not os.path.isdir(OUT):
        os.makedirs(OUT)
    img = Image.new("RGBA", (D, D), L.BG0)
    img.paste(L.vgrad((D, D), L.BG1, L.BG0), (0, 0))
    img = L.glow(img, (120, -80, 1930, 1620), (78, 42, 132), 320, 130)
    img = L.glow(img, (330, 300, 1720, 1520), (14, 82, 96), 300, 100)
    img = L.glow(img, (620, 160, 1430, 900), (160, 150, 220), 220, 60)
    d = ImageDraw.Draw(img, "RGBA")

    # 尾巴
    tc = ribbon(img, [(1080, 1970), (1330, 1856), (1592, 1716), (1800, 1506), (1902, 1262), (1914, 1062)],
                88, 26, HL, HD, outline=LINE, ow=3)
    ex, ey = tc[-1]
    bx, by = tc[-12]
    ln = max(1e-6, math.hypot(ex - bx, ey - by))
    tx, ty = (ex - bx) / ln, (ey - by) / ln
    for ang, lg, hw, col in ((-26, 108, 16, HL), (-4, 132, 18, HL), (20, 104, 14, HD), (40, 84, 12, HS)):
        a = math.radians(ang)
        rx, ry = tx * math.cos(a) - ty * math.sin(a), tx * math.sin(a) + ty * math.cos(a)
        px, py = -ry, rx
        d.polygon(L.P([(ex - px * hw, ey - py * hw), (ex + rx * lg, ey + ry * lg), (ex + px * hw, ey + py * hw)]),
                  fill=col)
    d.ellipse(L.B((1050, 1880, 1270, 2030)), fill=HD)

    # 身体
    L.shape(img, [(560, 2280), (618, 1622), (716, 1414), (892, 1330), (1156, 1330), (1332, 1414),
                  (1430, 1622), (1488, 2280)], CL2, CL, closed=True, outline=LINE, width=4)
    L.shape(img, [(886, 1336), (1024, 1740), (1162, 1336), (1090, 1316), (958, 1316)],
            (246, 248, 255, 240), (214, 220, 240, 240), closed=True, outline=LINE, width=3)
    L.shape(img, [(966, 1420), (1024, 1686), (1082, 1420)], CYAN, (46, 168, 176, 255), closed=True)
    d.arc(L.B((700, 1560, 1350, 1980)), 200, 340, fill=(255, 255, 255, 26), width=sw(9))

    # 后发
    L.shape(img, [(830, 560), (676, 760), (628, 1060), (656, 1444), (724, 1806), (806, 1960),
                  (884, 1720), (866, 1180), (912, 800), (1024, 470), (1136, 800), (1182, 1180),
                  (1164, 1720), (1242, 1960), (1324, 1806), (1392, 1444), (1420, 1060),
                  (1372, 760), (1218, 560), (1024, 402)], HL, HD, closed=True, outline=LINE, width=4)
    L.shape(img, [(660, 1180), (712, 1560), (786, 1900), (856, 1700), (836, 1220), (760, 900)],
            HD, HS, closed=True)
    L.shape(img, [(1388, 1180), (1336, 1560), (1262, 1900), (1192, 1700), (1212, 1220), (1288, 900)],
            HD, HS, closed=True)

    # 脖子
    d.rounded_rectangle(L.B((940, 1046, 1108, 1352)), radius=sw(66), fill=(214, 170, 158, 255))
    d.rounded_rectangle(L.B((962, 1034, 1086, 1330)), radius=sw(58), fill=SKD)
    d.rounded_rectangle(L.B((976, 1024, 1072, 1310)), radius=sw(52), fill=SKIN)

    # 脸
    face = [(1024, 668), (1132, 688), (1218, 800), (1232, 952), (1196, 1100), (1112, 1204),
            (1024, 1268), (936, 1204), (852, 1100), (816, 952), (830, 800), (916, 688)]
    L.shape(img, face, SKIN, SKD, closed=True, outline=(222, 178, 168, 200), width=3)
    d.arc(L.B((906, 1136, 1142, 1272)), 20, 160, fill=(206, 158, 150, 130), width=sw(14))
    img = L.glow(img, (880, 980, 1170, 1240), (255, 200, 180), 120, 40)
    d = ImageDraw.Draw(img, "RGBA")
    # ---- 眼睛 ----
    LE = [(852, 996), (880, 924), (932, 904), (986, 926), (998, 1000), (966, 1048),
          (906, 1054), (864, 1032)]

    def eye(flip):
        f = (lambda x: W - x) if flip else (lambda x: x)
        pts = [(f(x), y) for x, y in LE]
        L.shape(img, pts, (255, 255, 255, 255), (226, 230, 244, 255), closed=True, outline=LINE, width=9)
        cx, cy = f(926), 982
        L.gell(img, (cx - 56, cy - 60, cx + 56, cy + 60), EY1, EY2)
        dd = ImageDraw.Draw(img, "RGBA")
        dd.ellipse(L.B((cx - 56, cy - 60, cx + 56, cy + 60)), outline=(16, 58, 70, 255), width=sw(3))
        for i in range(30):
            a = math.pi * 2 * i / 30.0
            r0, r1 = 30, 52
            dd.line(L.P([(cx + math.cos(a) * r0, cy + math.sin(a) * r0 * 1.07),
                         (cx + math.cos(a) * r1, cy + math.sin(a) * r1 * 1.07)]),
                    fill=(190, 255, 240, 55), width=sw(1.6))
        dd.ellipse(L.B((cx - 17, cy - 22, cx + 17, cy + 22)), fill=(11, 24, 38, 255))
        dd.ellipse(L.B((cx - 8, cy - 10, cx + 8, cy + 12)), fill=(4, 10, 18, 255))
        dd.ellipse(L.B((cx - 46, cy - 50, cx - 8, cy - 12)), fill=(255, 255, 255, 246))
        dd.ellipse(L.B((cx + 14, cy + 16, cx + 42, cy + 44)), fill=(255, 255, 255, 170))
        dd.ellipse(L.B((cx + 24, cy - 40, cx + 40, cy - 24)), fill=(255, 255, 255, 120))
        # 睫毛
        top = [(f(858), 1002), (f(878), 938), (f(930), 910), (f(986), 924)]
        dd.line(L.P(L.curve(top)), fill=(30, 20, 44, 255), width=sw(13), joint="curve")
        for k, (ox, oy, ang) in enumerate(((0, 0, -34), (26, -6, -18), (52, -12, 2))):
            bx = f(858 + ox) if not flip else f(858 + ox)
            dd.line(L.P([(bx, 990 + oy), (bx + (13 if not flip else -13) * 1.5, 990 + oy - 44)]),
                    fill=(30, 20, 44, 255), width=sw(7))
        dd.line(L.P(L.curve([(f(866), 1036), (f(910), 1056), (f(966), 1048)])),
                fill=(60, 44, 84, 190), width=sw(5), joint="curve")

    eye(False)
    eye(True)

    # ---- 鼻嘴 ----
    d = ImageDraw.Draw(img, "RGBA")
    d.polygon(L.P([(1008, 1086), (1040, 1086), (1024, 1112)]), fill=(226, 142, 152, 255))
    d.line(L.P([(1008, 1087), (1022, 1072)]), fill=(240, 200, 190, 200), width=sw(3))
    d.arc(L.B((988, 1106, 1024, 1136)), 0, 150, fill=(190, 96, 110, 255), width=sw(7))
    d.arc(L.B((1024, 1106, 1060, 1136)), 30, 180, fill=(190, 96, 110, 255), width=sw(7))
    for s in (0, 1):
        rb = (852, 1026, 984, 1098)
        if s:
            rb = L.mir(rb)
        d.ellipse(L.B(rb), fill=(246, 148, 158, 80))
        rb2 = (874, 1040, 962, 1086)
        if s:
            rb2 = L.mir(rb2)
        d.ellipse(L.B(rb2), fill=(246, 148, 158, 70))

    # ---- 前发（锥形发缕，错落分层）----
    for pts, w0, w1 in (
        ([(888, 476), (852, 614), (838, 748), (848, 836)], 88, 15),
        ([(944, 450), (912, 600), (900, 762), (908, 828)], 100, 17),
        ([(1000, 438), (970, 592), (960, 758), (966, 814)], 106, 18),
        ([(1058, 442), (1078, 600), (1082, 770), (1072, 820)], 102, 18),
        ([(1116, 466), (1146, 618), (1158, 776), (1146, 824)], 96, 16),
        ([(1170, 508), (1208, 652), (1224, 782), (1210, 826)], 86, 14),
    ):
        ribbon(img, pts, w0, w1, HL, HD, outline=(178, 168, 216, 130), ow=2)
    ribbon(img, [(796, 820), (742, 1000), (708, 1250), (722, 1470), (764, 1584)], 108, 22, HL, HD, outline=LINE, ow=3)
    ribbon(img, [(1252, 820), (1306, 1000), (1340, 1250), (1326, 1470), (1284, 1584)], 108, 22, HL, HD, outline=LINE, ow=3)
    d = ImageDraw.Draw(img, "RGBA")
    for pts in ([(886, 530), (860, 690), (852, 820)], [(946, 512), (920, 676), (914, 806)],
                [(1004, 500), (982, 672), (974, 800)], [(1060, 508), (1084, 674), (1082, 802)],
                [(1118, 534), (1146, 692), (1152, 806)], [(1172, 574), (1204, 716), (1214, 806)],
                [(816, 990), (806, 1230), (800, 1440)], [(1234, 990), (1244, 1230), (1250, 1440)]):
        d.line(L.P(L.curve(pts)), fill=(255, 255, 255, 110), width=sw(3.4), joint="curve")
    for pts in ([(900, 640), (884, 780)], [(1030, 640), (1020, 790)], [(1130, 660), (1146, 790)]):
        d.line(L.P(L.curve(pts)), fill=(150, 138, 200, 130), width=sw(3), joint="curve")

    # ---- 猫耳（带耳廓层次）----
    for s in (0, 1):
        ear = [(646, 706), (658, 468), (742, 262), (832, 350), (874, 556), (818, 664)]
        inner = [(700, 646), (712, 470), (762, 336), (808, 402), (836, 542), (794, 618)]
        canal = [(736, 596), (748, 490), (780, 414), (806, 470), (816, 552), (784, 596)]
        if s:
            ear = [(W - x, y) for x, y in ear]
            inner = [(W - x, y) for x, y in inner]
            canal = [(W - x, y) for x, y in canal]
        L.shape(img, ear, HL, HD, closed=True, outline=LINE, width=4)
        L.shape(img, inner, PINK, (222, 126, 154, 255), closed=True)
        L.shape(img, canal, (206, 108, 138, 255), (168, 78, 108, 255), closed=True)
    d = ImageDraw.Draw(img, "RGBA")
    for s in (0, 1):
        hx = (700, 750, 812, 860)
        arc = (670, 340, 856, 668)
        if s:
            arc = L.mir(arc)
        d.arc(L.B(arc), 200, 300, fill=(255, 255, 255, 110), width=sw(7))
        hb = (690, 470, 750, 700)
        if s:
            hb = L.mir(hb)
        d.arc(L.B(hb), 250, 350, fill=(255, 255, 255, 70), width=sw(5))

    # ---- 头顶高光 ----
    ribbon(img, [(872, 486), (984, 396), (1116, 452)], 30, 20, (255, 255, 255, 165), (255, 255, 255, 40))
    ribbon(img, [(700, 800), (660, 1080), (668, 1400)], 22, 12, (255, 255, 255, 90), (255, 255, 255, 20))

    # ---- 项圈铃铛 ----
    d = ImageDraw.Draw(img, "RGBA")
    d.arc(L.B((924, 1300, 1124, 1462)), 20, 160, fill=(24, 30, 46, 255), width=sw(34))
    d.arc(L.B((924, 1300, 1124, 1462)), 20, 160, fill=(74, 88, 120, 255), width=sw(6))
    img = L.glow(img, (950, 1322, 1100, 1472), (60, 200, 190), 44, 80)
    d = ImageDraw.Draw(img, "RGBA")
    d.ellipse(L.B((996, 1424, 1052, 1480)), fill=(196, 152, 54, 255))
    d.ellipse(L.B((998, 1412, 1050, 1464)), fill=GOLD)
    d.ellipse(L.B((1008, 1422, 1028, 1440)), fill=(255, 246, 210, 255))
    d.line(L.P([(1014, 1420), (1036, 1420)]), fill=(150, 112, 36, 255), width=sw(6))

    img = L.glow(img, (856, 890, 1000, 1034), CYAN, 80, 120)
    img = L.glow(img, (1048, 890, 1192, 1034), CYAN, 80, 120)

    # ---- 边框文字 ----
    dd = ImageDraw.Draw(img, "RGBA")
    try:
        f = ImageFont.truetype("consola.ttf", sw(40))
    except Exception:
        try:
            f = ImageFont.truetype("arial.ttf", sw(40))
        except Exception:
            f = ImageFont.load_default()
    dd.text((sw(1418), sw(1926)), "XLLY", font=f, fill=(148, 234, 224, 220))
    dd.text((sw(142), sw(1926)), "[ ok ] ready", font=f, fill=(124, 156, 176, 200))
    dd.rectangle(L.B((56, 56, 1992, 1992)), outline=(84, 206, 206, 80), width=sw(3))
    for cx, cy in ((56, 56), (1992, 56), (56, 1992), (1992, 1992)):
        dd.ellipse(L.B((cx - 10, cy - 10, cx + 10, cy + 10)), fill=(84, 206, 206, 120))

    out = img.resize((W, W), Image.LANCZOS).convert("RGB")
    full = os.path.join(OUT, "xlly_avatar.png")
    out.save(full, "PNG")
    head = img.crop(L.B((448, 190, 1592, 1334))).resize((1024, 1024), Image.LANCZOS).convert("RGB")
    head.save(os.path.join(OUT, "xlly_avatar_head.png"), "PNG")
    out.resize((512, 512), Image.LANCZOS).save(os.path.join(OUT, "xlly_avatar_512.png"), "PNG")
    print("SAVED", full)
    print("SIZE", os.path.getsize(full))
    return None


if __name__ == "__main__":
    main()

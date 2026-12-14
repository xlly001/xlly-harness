"""高级图形化渲染层：图文结合、数形结合。

在 rich.py 的块渲染基础上扩展，新增一批可画图的块类型：
  donut / ring      环形进度图（点阵，含中心百分比）
  gauge             仪表盘（刻度尺 + 指针 + 阈值配色）
  line_chart        折线图（网格坐标 + 面积填充）
  heatmap           热力图（强度梯度字符 + 配色）
  gantt             甘特图（任务条 + 时间轴）
  stacked_bar       堆叠比例条（分段 + 图例）
  panel_grid        多面板并排（卡片布局）
  icon_list         带状态图标的列表
  banner            反白大字横幅
  box               通用带标题盒子

安装：由 rich.py 末尾调用 install()，把本模块的图形化渲染器登记进
`rich.BLOCK_RENDERERS`（WP5 起不再包一层 `render_block`）。
"""
import math

from ..ui import C
from ..quiet import note as _qnote


def _human_num(v):
    """大数字人类可读化：52.2M / 267.2k（与 rich.py 同款）。"""
    try:
        x = float(v)
    except Exception:
        return str(v)
    a = abs(x)
    if a >= 1e9:
        return f"{x/1e9:.2f}B"
    if a >= 1e6:
        return f"{x/1e6:.2f}M"
    if a >= 1e3:
        return f"{x/1e3:.1f}k"
    return f"{x:g}"

class _ResetSeq:
    """延迟求值的重置序列。

    [2026-10-02 修] 这里原来是硬编码 "\033[0m"：即使设了 NO_COLOR=1、
    或者终端根本不支持 ANSI，也照样往输出里塞转义序列——实测折线图
    在无色环境下显示成「●[0m●[0m」，用户看到的是乱码。

    改成对象之后，所有 `x + _RST` 与 f"{x}{_RST}" 都会在拼串那一刻
    问一次颜色开关，等于用一处改动修掉了本模块 50+ 个使用点。
    刻意不做 __len__ / 切片：那些用法一旦出现就该改成显式字符串，
    隐式代劳只会埋坑。
    """

    def __str__(self):
        try:
            return "\033[0m" if _K().enabled() else ""
        except Exception:
            return "\033[0m"

    __repr__ = __str__

    def __add__(self, other):
        return str(self) + other

    def __radd__(self, other):
        return other + str(self)

    def __format__(self, spec):
        return format(str(self), spec)


_RST = _ResetSeq()

# 256 色配色盘
_PAL = [
    "\033[38;5;80m",    # 青
    "\033[38;5;114m",   # 绿
    "\033[38;5;215m",   # 橙
    "\033[38;5;213m",   # 粉
    "\033[38;5;117m",   # 天蓝
    "\033[38;5;141m",   # 紫
    "\033[38;5;203m",   # 红
    "\033[38;5;79m",    # 青绿
]

# 强度梯度字符（浅->深）
GRAD = " ░▒▓█"


def _pal(i):
    return _PAL[i % len(_PAL)]


def _dw(s):
    from . import rich
    return rich._dw(s)


def _pad(s, w, align="left"):
    from . import rich
    return rich._pad(s, w, align)


def _tw():
    # [2026-10-02 合并] 直接委托 cli/widths 的单一事实源，
    # 不再绕 rich._term_width 中转。
    from . import widths as _widths
    return _widths.term_width(60)


def _sc(kind):
    """状态色映射。

    [2026-10-09 修] 这里原来硬编码 ANSI 码，不看颜色开关：无色环境下
    _RST（_ResetSeq）已经返回空串，_sc 却照样发开色码，于是「有开
    无闭」，颜色会漏到后续内容上。color_block_test 实测 box / icon_list
    开 6 闭 0，就是这条路径。
    """
    if not _K().enabled():
        return ""
    return {
        "ok": "\033[38;5;114m", "green": "\033[38;5;114m",
        "warn": "\033[38;5;215m", "yellow": "\033[38;5;215m",
        "error": "\033[38;5;203m", "red": "\033[38;5;203m",
        "info": "\033[38;5;117m", "cyan": C.CYAN,
        "purple": "\033[38;5;141m", "pink": "\033[38;5;213m",
    }.get(kind, C.CYAN)


# ── 真彩配色 ───────────────────────────────
def _K():
    from . import color as K
    return K


# 状态角色 -> (RGB, cmap名)
_ROLE = {
    "ok": ((110, 222, 138), "forest"),
    "green": ((110, 222, 138), "forest"),
    "warn": ((240, 180, 41), "fire"),
    "yellow": ((240, 180, 41), "fire"),
    "error": ((255, 92, 92), "fire"),
    "red": ((255, 92, 92), "fire"),
    "info": ((95, 198, 255), "ocean"),
    "cyan": ((95, 198, 255), "ocean"),
    "purple": ((199, 146, 234), "candy"),
    "pink": ((255, 120, 200), "candy"),
}


def _role_cmap(kind):
    return _ROLE.get(kind, ((95, 198, 255), "ocean"))[1]


def _role_rgb(kind):
    return _ROLE.get(kind, ((95, 198, 255), "ocean"))[0]


# ═══════════════════════════════════════════
# 环形图 donut / ring
# ═══════════════════════════════════════════
def _render_donut(b):
    """{type:'donut', value:67, max:100, label:'完成度', color:'ok'}"""
    K = _K()
    value = float(b.get("value", 0))
    vmax = float(b.get("max", 100)) or 1
    pct = max(0.0, min(1.0, value / vmax))
    label = b.get("label", "")
    cmap_name = b.get("cmap") or _role_cmap(b.get("color", "ok"))
    r = 3
    grid = []
    for ry in range(-r, r + 1):
        line = []
        for rx in range(-r * 2, r * 2 + 1):
            x = rx / 2.0
            d = math.hypot(x, ry)
            if abs(d - r) <= 0.5:
                ang = (math.degrees(math.atan2(ry, x)) + 90) % 360
                if ang <= pct * 360:
                    t = ang / (pct * 360) if pct > 0 else 0
                    line.append(("●", K.fg(K.cmap(cmap_name, t))))
                else:
                    line.append(("○", C.DIM))
            else:
                line.append((" ", ""))
        grid.append(line)
    txt = f"{pct * 100:.0f}%"
    mid = r
    cols = len(grid[mid])
    start = max(0, (cols - _dw(txt)) // 2)
    center_col = K.fg(K.cmap(cmap_name, 0.5)) + C.BOLD
    out = []
    for idx, row in enumerate(grid):
        if idx == mid:
            seg = ""
            for ch, clr in row[:start]:
                seg += (clr + ch + _RST) if ch != " " else " "
            seg += center_col + txt + _RST
            for ch, clr in row[start + _dw(txt):]:
                seg += (clr + ch + _RST) if ch != " " else " "
            out.append("  " + seg)
        else:
            s = ""
            for ch, clr in row:
                s += (clr + ch + _RST) if ch != " " else " "
            out.append("  " + s)
    if label:
        out.append("  " + C.DIM + label + _RST)
    return "\n".join(out)


# ═══════════════════════════════════════════
# 仪表盘 gauge
# ═══════════════════════════════════════════
def _render_gauge(b):
    """{type:'gauge', value:72, max:100, label:'CPU', unit:'%', zones:[60,85]}"""
    value = float(b.get("value", 0))
    vmax = float(b.get("max", 100)) or 1
    label = b.get("label", "")
    unit = b.get("unit", "")
    zones = b.get("zones") or [60, 85]
    pct = max(0.0, min(1.0, value / vmax))
    # [2026-10-02 宽度] 原来硬上限 40 列，终端再宽仪表盘也只画 40 列，右边全空。
    # 现在按终端宽度铺满，仍保留 16 列下限（太窄刻度量不出来）。
    width = max(16, _tw() - 12)
    pos = int(round(pct * (width - 1)))
    if pct * 100 >= zones[-1]:
        cc = "\033[38;5;203m"
    elif pct * 100 >= zones[0]:
        cc = "\033[38;5;215m"
    else:
        cc = "\033[38;5;114m"
    ticks = ["─"] * width
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        ticks[int(round(frac * (width - 1)))] = "┼"
    ruler = "".join(ticks)
    K = _K()
    cmap_name = b.get("cmap") or ("fire" if pct * 100 >= zones[0] else "forest")
    left_bar = K.gradient_bar_cmap(max(0, pos), cmap_name, "━") if pos > 0 else ""
    tip = K.fg(K.cmap(cmap_name, 1.0)) + "◆" + _RST
    tail = " " * max(0, width - pos - 1)
    barl = left_bar + tip + tail
    nums = [" "] * width
    for frac, lab in ((0.0, "0"), (0.5, _human_num(vmax/2)), (1.0, _human_num(vmax))):
        if frac == 1.0:
            idx = max(0, width - len(lab))
        elif frac == 0.0:
            idx = 0
        else:
            idx = int(round(frac * (width - 1))) - len(lab) // 2
        for k, ch in enumerate(lab):
            if 0 <= idx + k < width:
                nums[idx + k] = ch
    head = f"  {C.DIM}{label}{_RST}" if label else "  "
    val_txt = f"{cc}{C.BOLD}{_human_num(value)}{unit}{_RST}"
    return "\n".join([
        f"{head}  {val_txt}",
        f"  {C.DIM}{ruler}{_RST}",
        f"  {cc}{barl}{_RST}",
        f"  {C.DIM}{''.join(nums)}{_RST}",
    ])


# ═══════════════════════════════════════════
# 折线图 line_chart
# ═══════════════════════════════════════════
def _render_line_chart(b):
    """{type:'line_chart', data:[...], label, height, color, fill:bool, xlabels:[...]}"""
    data = [float(x) for x in (b.get("data") or [])]
    if len(data) < 2:
        return "  " + C.DIM + "(折线图至少需要 2 个数据点)" + _RST
    label = b.get("label", "")
    H = max(3, min(int(b.get("height", 6)), 12))
    fill = b.get("fill", True)
    lo, hi = min(data), max(data)
    if hi == lo:
        hi = lo + 1
    n = len(data)
    # [2026-10-02 宽度] 原来 W = min(n, _tw()-12)：数据点少的时候图就特别窄
    # （8 个点只有 8 列宽）。改成按终端铺满，sample() 自带插值，
    # 点少时会横向拉伸成阶梯状——比一小撮挤在左边好读。
    W = max(10, _tw() - 12)
    grid = [[" "] * W for _ in range(H)]

    def sample(i):
        return data[int(round(i * (n - 1) / (W - 1)))]

    prev_y = None
    for x in range(W):
        v = sample(x)
        y = int(round((1 - (v - lo) / (hi - lo)) * (H - 1)))
        if fill:
            for yy in range(y, H):
                grid[yy][x] = "▒"
        elif prev_y is not None:
            a, bb = sorted((prev_y, y))
            for yy in range(a, bb + 1):
                grid[yy][x] = "│"
        grid[y][x] = "●"
        prev_y = y
    out = []
    K = _K()
    cmap_name = b.get("cmap") or _role_cmap(b.get("color", "info"))
    if label:
        out.append(f"  {C.BOLD}{K.fg(K.cmap(cmap_name, 0.6))}{label}{_RST}")
    for r_i in range(H):
        v = hi - (hi - lo) * r_i / (H - 1)
        # 面积按行做垂直渐变（顶部亮、底部深）
        rowt = 1 - r_i / max(1, H - 1)
        rowc = K.fg(K.lerp((20, 60, 120), K.cmap(cmap_name, rowt), 0.75))
        cells = ""
        for ch in grid[r_i]:
            if ch == "▒":
                cells += rowc + ch + _RST
            elif ch == "●":
                cells += C.BOLD + K.fg(K.cmap(cmap_name, 0.9)) + ch + _RST
            elif ch in "│─":
                cells += K.fg(K.cmap(cmap_name, rowt)) + ch + _RST
            else:
                cells += " "
        if r_i % 2 == 0:
            out.append(f"  {C.DIM}{_human_num(v):>7}{_RST} {C.DIM}│{_RST}{cells}")
        else:
            out.append(f"  {' ' * 7} {C.DIM}│{_RST}{cells}")
    out.append(f"  {' ' * 8}{C.DIM}└{'─' * W}{_RST}")
    xl = b.get("xlabels") or []
    if xl:
        seg = max(2, W // max(1, len(xl)))
        lab_row = "".join(_pad(str(xl[i])[:seg], seg) for i in range(min(len(xl), W)))
        out.append(f"  {' ' * 8}{C.DIM}{lab_row}{_RST}")
    out.append(f"  {C.DIM}最低 {_human_num(lo)}   最高 {_human_num(hi)}{_RST}")
    return "\n".join(out)


# ═══════════════════════════════════════════
# 热力图 heatmap
# ═══════════════════════════════════════════
def _wrapd(text, width):
    """按显示宽度折行（借 rich 的实现；拿不到就退化为硬截断）。"""
    try:
        from .rich import _wrap_display
        return _wrap_display(text, width) or [""]
    except Exception:
        return [str(text)[:max(1, int(width))]]


def _render_heatmap(b):
    """{type:'heatmap', rows:[[...]], rowlabels:[...], collabels:[...], label, max}"""
    rows = b.get("rows") or []
    if not rows:
        return "  " + C.DIM + "(空热力图)" + _RST
    rlabels = b.get("rowlabels") or []
    clabels = b.get("collabels") or []
    label = b.get("label", "")
    flat = [float(x) for r in rows for x in r]
    vmax = b.get("max")
    vmax = float(vmax) if vmax is not None else (max(flat) if flat else 1)
    vmax = vmax or 1
    ncol = max((len(r) for r in rows), default=0)
    # [2026-09-30 fix] 行标签宽度原来不设上限，一个长标签就把整行顶出终端
    # （实测终端宽 40 时渲染出 152）。这里按「终端宽 - 缩进 - 格子占位」夹住，
    # 超出的标签折行显示。
    # [2026-10-02 宽度] 格子宽度随终端宽伸缩。原来固定 2 列宽，
    # 140 列终端下整张热力图只占左边 18 列。上限 6，再宽就看不出格子边界。
    cell_w = int(max(2, min(40, (_tw() - 26) // max(1, ncol))))
    cells_w = ncol * cell_w + max(0, ncol - 1)
    # 行标签最多占终端宽的三分之一，剩下的留给格子——否则标签一长，
    # 热力格子就被挤到看不见了。
    rw = min(max((_dw(str(l)) for l in rlabels), default=0),
             max(6, min(_tw() // 3, _tw() - 3 - cells_w)))
    K = _K()
    cmap_name = b.get("cmap") or "heat"
    out = []
    if label:
        out.append(f"  {C.BOLD}{K.fg(K.cmap(cmap_name, 0.5))}{label}{_RST}")
    if clabels:
        head = "  " + " " * (rw + 1) + " ".join(
            _pad(str(c)[:1], 2) for c in clabels)
        out.append(C.DIM + head + _RST)
    for i, row in enumerate(rows):
        rl = str(rlabels[i]) if i < len(rlabels) else ""
        cells = []
        for v in row:
            fr = max(0.0, min(1.0, float(v) / vmax))
            g = GRAD[int(round(fr * (len(GRAD) - 1)))]
            cc = K.fg(K.cmap(cmap_name, fr)) if fr > 0 else C.DIM
            cells.append(cc + g * cell_w + _RST)
        cells_str = " ".join(cells)
        for k, part in enumerate(_wrapd(rl, rw) or [""]):
            body = cells_str if k == 0 else " " * cells_w
            out.append(f"  {C.DIM}{_pad(part, rw)}{_RST} " + body)
    legend = "".join(K.fg(K.cmap(cmap_name, i / (len(GRAD) - 1))) + GRAD[i] * cell_w + _RST
                     for i in range(len(GRAD)))
    # [2026-09-30 fix] 图例原来跟着 rw 一起缩进，标签一长就被挤出屏幕。
    # 图例属于脚注，单独起一行、用小缩进。
    out.append(f"  {C.DIM}低 {legend} 高{_RST}")
    return "\n".join(out)


# ═══════════════════════════════════════════
# 甘特图 gantt
# ═══════════════════════════════════════════
def _render_gantt(b):
    """{type:'gantt', tasks:[{name,start,end,color}], total, unit, label}"""
    tasks = b.get("tasks") or []
    if not tasks:
        return "  " + C.DIM + "(空甘特图)" + _RST
    total = b.get("total")
    total = float(total) if total is not None else max(
        (float(t.get("end", 0)) for t in tasks), default=1)
    total = total or 1
    unit = b.get("unit", "")
    label = b.get("label", "")
    # [2026-09-30 fix] 任务名宽度原来不设上限：名字一长，W 被算成负值、又被
    # 夹到 12，整行照样超宽（实测终端宽 40 时渲染出 87）。先给名字留上限，
    # 超长的名字折行显示。
    tw = _tw()
    max_namew = max(8, (tw - 20) // 2)
    namew = min(max((_dw(str(t.get("name", ""))) for t in tasks), default=4),
                max_namew)
    # [2026-10-02 宽度] 原来硬上限 46 列，140 列终端下时间轴只画到一半。
    # 去掉上限，按「终端宽 - 名称宽 - 边距」铺满。
    W = max(10, tw - namew - 12)
    out = []
    if label:
        out.append(f"  {C.BOLD}{label}{_RST}")
    for i, t in enumerate(tasks):
        name = str(t.get("name", ""))
        s = float(t.get("start", 0))
        e = float(t.get("end", 0))
        cc = _sc(t["color"]) if t.get("color") else _pal(i)
        a = max(0, min(W - 1, int(round(s / total * W))))
        bb = max(a + 1, min(W, int(round(e / total * W))))
        bar = " " * a + "█" * (bb - a) + " " * (W - bb)
        tag = f"{_human_num(s)}→{_human_num(e)}{unit}"
        for k, npart in enumerate(_wrapd(name, namew) or [""]):
            head = f"  {C.DIM}{_pad(npart, namew)}{_RST}"
            if k == 0:
                out.append(f"{head} {cc}{bar}{_RST} {C.DIM}{tag}{_RST}")
            else:
                out.append(head)
    step = max(1, W // 5)
    ruler = "".join("┬" if i % step == 0 else "─" for i in range(W))
    out.append(f"  {' ' * namew} {C.DIM}{ruler}{_RST}")
    end_lab = f"{_human_num(total)}{unit}"
    out.append(f"  {' ' * namew} {C.DIM}0{' ' * max(0, W - len(end_lab))}{end_lab}{_RST}")
    return "\n".join(out)


# ═══════════════════════════════════════════
# 堆叠比例条 stacked_bar
# ═══════════════════════════════════════════
def _render_stacked_bar(b):
    """{type:'stacked_bar', items:[{name,value,color}], label, total, width, show_legend}"""
    items = b.get("items") or []
    if not items:
        return "  " + C.DIM + "(空比例条)" + _RST
    label = b.get("label", "")
    # [2026-10-02 宽度] 原来上限 50 列，宽终端下比例条只占三分之一
    W = max(10, int(b.get("width", _tw() - 6)))
    total = b.get("total")
    total = float(total) if total is not None else sum(
        float(it.get("value", 0)) for it in items)
    total = total or 1
    out = []
    K = _K()
    if label:
        out.append(f"  {C.BOLD}{K.fg(K.cmap(b.get('cmap') or 'ocean', 0.5))}{label}{_RST}")
    segs = []
    used = 0
    cmap_name = b.get("cmap")
    for i, it in enumerate(items):
        if it.get("color"):
            cc = K.fg(_role_rgb(it["color"]))
        elif cmap_name:
            cc = K.fg(K.cmap(cmap_name, i / max(1, len(items) - 1)))
        else:
            cc = K.fg(K.cmap("rainbow", i / max(1, len(items) - 1)))
        frac = float(it.get("value", 0)) / total
        w = int(round(frac * W))
        segs.append([it, cc, frac, w])
        used += w
    if segs:
        segs[-1][3] = max(0, segs[-1][3] + (W - used))
    out.append("  " + "".join(cc + "█" * w + _RST for _, cc, _, w in segs))
    if b.get("show_legend", True):
        parts = [f"{cc}█{_RST}{C.DIM} {it.get('name','')} {it.get('value','')}"
                 f" ({frac*100:.0f}%){_RST}" for it, cc, frac, _ in segs]
        line = ""
        cnt = 0
        for p in parts:
            line += p + "  "
            cnt += 1
            if cnt % 2 == 0:
                out.append("  " + line.rstrip())
                line = ""
        if line.strip():
            out.append("  " + line.rstrip())
    return "\n".join(out)


# ═══════════════════════════════════════════
# 多面板并排 panel_grid
# ═══════════════════════════════════════════
def _render_panel_grid(b):
    """{type:'panel_grid', panels:[{title,lines:[...],color}], cols:2, label}"""
    panels = b.get("panels") or []
    if not panels:
        return "  " + C.DIM + "(空面板)" + _RST
    cols = max(1, int(b.get("cols", 2)))
    total_w = _tw() - 4
    gap = 2
    pw = max(14, (total_w - gap * (cols - 1)) // cols)
    inner = pw - 2
    label = b.get("label", "")
    out = []
    if label:
        out.append(f"  {C.BOLD}{label}{_RST}")
    for i in range(0, len(panels), cols):
        group = panels[i:i + cols]
        # [2026-09-30 fix] 面板内容统一折行。原来只 _pad 不折行，一句长文案
        # 会把整行顶出终端（实测终端宽 80 渲染出 94）。
        try:
            from .rich import _wrap_display as _wrapd
        except Exception:
            def _wrapd(t, w):
                return [str(t)[:max(1, int(w))]]
        body = []
        for p in group:
            rows = []
            for ln in (p.get("lines") or []):
                rows.extend(_wrapd(str(ln), inner - 1) or [""])
            body.append(rows or [""])
        maxh = max(len(x) for x in body)
        tops = []
        for p in group:
            cc = _sc(p.get("color", "info"))
            t = str(p.get("title", ""))
            tl = f" {t} " if t else ""
            fill = max(0, inner - _dw(tl) - 1)
            tops.append(f"{cc}╭─{tl}" + "─" * fill + f"╮{_RST}")
        out.append("  " + (" " * gap).join(tops))
        for r_i in range(maxh):
            cells = []
            for x in body:
                txt = x[r_i] if r_i < len(x) else ""
                cells.append(f"{C.DIM}│{_RST} " + _pad(txt, inner - 1) + f"{C.DIM}│{_RST}")
            out.append("  " + (" " * gap).join(cells))
        bots = [f"{C.DIM}╰" + "─" * inner + f"╯{_RST}" for _ in group]
        out.append("  " + (" " * gap).join(bots))
    return "\n".join(out)


# ═══════════════════════════════════════════
# 图标列表 icon_list
# ═══════════════════════════════════════════
def _render_icon_list(b):
    """{type:'icon_list', items:[{icon,text,status,hint}], label}"""
    items = b.get("items") or []
    if not items:
        return "  " + C.DIM + "(空列表)" + _RST
    label = b.get("label", "")
    icons = {"ok": "[ok]", "warn": "[!]", "error": "[!!]", "info": "[i]",
             "run": "-", "pending": "[ ]", "star": "*", "done": "[ok]"}
    out = []
    if label:
        out.append(f"  {C.BOLD}{label}{_RST}")
    cells = []
    for it in items:
        st = it.get("status", "info")
        icon = it.get("icon") or icons.get(st, "•")
        cc = _sc(it.get("color") or st)
        text = it.get("text", "")
        hint = it.get("hint", "")
        line = f"  {cc}{icon}{_RST} {text}"
        plain = f"{icon} {text}"
        if hint:
            line += f"  {C.DIM}{hint}{_RST}"
            plain += f"  {hint}"
        cells.append((line, _dw(plain)))
    # [2026-10-02 宽度] 条目短时自动分栏 + 列宽拉伸到均分。
    # 原来一条一行，宽终端下右边三分之二全空。
    n = len(cells)
    longest = max((w for _, w in cells), default=0)
    if n >= 3 and longest + 4 <= (_tw() - 2) // 2:
        cw = longest + 4
        cols = int(max(1, min(4, (_tw() - 2) // cw)))
        cw = max(cw, (_tw() - 2) // cols)
        for i in range(0, n, cols):
            r = cells[i:i + cols]
            buf = ""
            for j, (txt, w) in enumerate(r):
                buf += txt
                if j < len(r) - 1:
                    buf += " " * max(2, cw - w)
            out.append(buf.rstrip())
    else:
        out.extend(c[0] for c in cells)
    return "\n".join(out)


# ═══════════════════════════════════════════
# 反白大字横幅 banner
# ═══════════════════════════════════════════
def _render_banner(b):
    """{type:'banner', text, subtitle, color}

    [2026-10-16 改·用户口径] 原来**只把文字渲染成一行**、塞进一整块背景里 ——
    用户看到的就是"框里一行小字"，要求"改成艺术字，和 xlly 标题一样"。
    现在：能用 5 行大字母画出来（见 cli/bigtext.py，与启动横幅的 XLLY 同路数）
    就画大字、铺满背景；**画不下**（超宽）或字符太怪，老实退回原来那一行 ——
    不硬撑、也不丢内容。中文等映射不到的字符由 bigtext 在中间行如实显示。
    """
    K = _K()
    text = str(b.get("text", ""))
    subtitle = b.get("subtitle", "")
    rgb = _role_rgb(b.get("color", "info"))
    tw = _dw(text)
    pad = 3

    _art = None
    _aw = 0
    if b.get("big", True) is not False:
        try:
            from . import bigtext as _bt
            if _bt.fits(text, max(10, _tw() - 8)):
                _art = _bt.render_art(text)
                _aw = _bt.art_width(text)
                # [2026-10-16 修·对齐] render_art 会把每行 rstrip，行宽就不再等于网格宽 ——
                # 若照首行宽度算内边距，右边框会有一行跑偏（实测截图就是一行的右边框飞出去）。
                # 统一按**网格宽**居中，并裁掉上下整行都空的行（字高更紧凑，但不丢字形）。
                if _art:
                    _keep = [i for i, r in enumerate(_art) if r.strip()]
                    if _keep:
                        _art = [_art[i] for i in range(min(_keep), max(_keep) + 1)]
        except Exception as _e:                                 # noqa: BLE001
            _qnote(_e, "rich_advanced:_render_banner:bigtext")

    art_w = _aw
    # [2026-10-02 宽度] 横幅本来就该占满一眼看到的宽度。
    # 原来 box_w 完全由文字长度决定，宽终端下只是左边一小块。
    # 现在铺满终端（文字居中），窄终端仍按内容宽度兜底。
    box_w = max(max(tw, art_w) + pad * 2 + 2, _tw() - 4)
    top = "█" * box_w
    blank = "█" + " " * (box_w - 2) + "█"
    cc = K.fg(rgb)
    # 渐变背景大字：用真彩背景 + 白色前景，保留左右边框块
    bgc = K.bg(rgb)
    fg_white = K.fg((255, 255, 255)) if K.enabled() else ""
    _inner = box_w - 2

    def _row(inner_text, inner_w=None):
        _txt = inner_text
        if inner_w is not None:
            _txt = inner_text + " " * max(0, inner_w - _dw(inner_text))
        _w = _dw(_txt) if inner_w is None else inner_w
        _lp = max(pad, (_inner - _w) // 2)
        _rp = max(pad, _inner - _w - _lp)
        return (cc + "█" + K.reset() + fg_white + bgc
                + " " * _lp + _txt + " " * _rp + K.reset()
                + cc + "█" + K.reset() + K.reset())

    if _art:
        out = [f"  {cc}{top}{K.reset()}", f"  {cc}{blank}{K.reset()}"]
        for _line in _art:
            out.append("  " + _row(_line, art_w))
        out += [f"  {cc}{blank}{K.reset()}", f"  {cc}{top}{K.reset()}"]
    else:
        mid = _row(text, tw)
        out = [
            f"  {cc}{top}{K.reset()}",
            f"  {cc}{blank}{K.reset()}",
            f"  {mid}",
            f"  {cc}{blank}{K.reset()}",
            f"  {cc}{top}{K.reset()}",
        ]
    if subtitle:
        out.append(f"  {C.DIM}{subtitle}{C.RESET}")
    return "\n".join(out)


# ═══════════════════════════════════════════
# 通用盒子 box
# ═══════════════════════════════════════════
def _render_box(b):
    """{type:'box', title, lines:[...], color, style:'round|double|single'}"""
    lines = b.get("lines") or []
    if not lines and b.get("text"):
        lines = str(b["text"]).split("\n")
    title = b.get("title", "")
    cc = _sc(b.get("color", "info"))
    style = b.get("style", "round")
    glyph = {
        "round": ("╭", "╮", "╰", "╯", "─", "│"),
        "double": ("╔", "╗", "╚", "╝", "═", "║"),
        "single": ("┌", "┐", "└", "┘", "─", "│"),
    }.get(style, ("╭", "╮", "╰", "╯", "─", "│"))
    tl, tr, bl, br, hz, vt = glyph
    body_w = max([_dw(str(l)) for l in lines] + [_dw(title) + 2, 10])
    max_w = _tw() - 6
    # [2026-10-02 再调] 用户反馈「右边大片空白」：盒子也铺满整行，不再只占一半。
    body_w = max_w
    inner = body_w + 2
    out = []
    if title:
        tl_txt = f" {title} "
        out.append(f"  {cc}{tl}{hz}{tl_txt}" + hz * max(0, inner - 1 - _dw(tl_txt)) + f"{tr}{_RST}")
    else:
        out.append(f"  {cc}{tl}{hz * inner}{tr}{_RST}")
    for l in lines:
        s = str(l)
        # 超宽截断
        if _dw(s) > body_w:
            acc, w = "", 0
            for ch in s:
                cw = 2 if _dw(ch) == 2 else 1
                if w + cw > body_w:
                    break
                acc += ch
                w += cw
            s = acc
        out.append(f"  {cc}{vt}{_RST} " + _pad(s, body_w) + f" {cc}{vt}{_RST}")
    out.append(f"  {cc}{bl}{hz * inner}{br}{_RST}")
    return "\n".join(out)


# ═══════════════════════════════════════════
# dispatch + install
# ═══════════════════════════════════════════
_RENDERERS = {
    "donut": _render_donut,
    "ring": _render_donut,
    "gauge": _render_gauge,
    "line_chart": _render_line_chart,
    "heatmap": _render_heatmap,
    "gantt": _render_gantt,
    "stacked_bar": _render_stacked_bar,
    "panel_grid": _render_panel_grid,
    "icon_list": _render_icon_list,
    "banner": _render_banner,
    "box": _render_box,
}


def dispatch(block):
    fn = _RENDERERS.get(block.get("type", ""))
    if fn is None:
        return None
    try:
        return fn(block)
    except Exception as e:
        return f"  {C.RED}[渲染错误 {block.get('type')}: {e}]{_RST}"


def install():
    """把高级渲染器登记进 rich 的分发表。

    [2026-11-06 WP5] 原来这里重定义并替换 `rich.render_block`（最外层猴补丁）。
    现在只往同一张 `BLOCK_RENDERERS` 里登记；`rich.render_block` 用
    `_EXTERNAL_TYPES` 标记这些条目，保留「先于 KNOWN_TYPES 判断 / 不做空渲染
    告警 / 固定异常文案」的旧语义。分发函数 `dispatch` 本体未改。
    """
    from . import rich
    for block_type in _RENDERERS:
        rich.register_external_renderer(block_type, dispatch)
    return dispatch

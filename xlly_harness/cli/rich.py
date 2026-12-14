"""富文本渲染：把结构化块渲染成带颜色和边框的终端输出。"""
from ..ui import C, color_enabled, strip_ansi
import re
import sys
from ..quiet import note as _qnote
from . import code_hl as _code_hl

_COLOR_OK = color_enabled()

W = '\033[97m' if _COLOR_OK else ''   # 亮白
R = '\033[0m' if _COLOR_OK else ''    # 复位

# [2026-10-11 修·3.10 兼容] 这里原来写的是 f"...{tail}{"\033[0m"}" —— f-string 里嵌同种引号
# 是 Python **3.12+**（PEP 701）才合法的写法，在 Ubuntu 22.04 自带的 python3.10 上会直接
# SyntaxError（实测：整包 compileall 就卡在 cli/rich.py）。抽成常量既不牺牲"强制复位"的
# 原意（NO_COLOR 时 C.RESET 为空，这里仍要发一个真复位），也回到 3.10 就能跑的写法。
_HARD_RST = "\033[0m"

RICH_MARK = "@@XLLY_RICH@@"


def _human_num(v):
    """大数字人类可读化：52.2M / 267.2k（图表数值显示用，避免 :g 科学计数法）。"""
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


def _multi_col(items, width, bullet="-", max_cols=4, min_col_w=16):
    """把短条目按终端宽度排成多列。

    [2026-10-02 宽度] 原来 list / numbered 一律一条一行，140 列终端下
    右边 90% 是空的。现在：条目数 >= 3 且每条不太长时自动分栏，
    否则退回单列（长文案分栏会变成锯齿状的窄条，更难看）。

    列宽按「最长条目的纯文本宽度」统一，用 ANSI 剥离后的宽度算 padding，
    避免带颜色的字符串把列撑歪。
    """
    items = [str(x) for x in (items or [])]
    if not items:
        return ""
    plain_w = [_dw(x) for x in items]
    longest = max(plain_w) if plain_w else 0
    if len(items) < 3 or longest + len(bullet) + 3 > width // 2:
        # [2026-10-02 自适应补] 单列不等于「不折行」。长条目必须按可用宽度折，
        # 否则它会直接顶出去（用户反馈「有条没有自适应」就是这条）。
        # 折行后保持与首行同样的缩进，视觉上仍是一条。
        _avail = max(8, width - 4 - _dw(bullet))
        out = []
        for s in items:
            try:
                segs = _wrap_display(str(s), _avail) or [""]
            except Exception:
                segs = [str(s)]
            for k, seg in enumerate(segs):
                if k == 0:
                    out.append("  %s %s" % (bullet, _md_inline(seg)))
                else:
                    # 续行不再重复 bullet，改用等宽空格对齐到正文起点——
                    # 否则折行后每一行都顶着一个「-」，看起来像好几条。
                    out.append("  %s %s" % (" " * _dw(bullet), _md_inline(seg)))
        return "\n".join(out)
    cell = longest + len(bullet) + 5          # 含前缀、两空格缩进、列间空隙
    cols = int(max(1, min(max_cols, width // max(min_col_w, cell))))
    if cols <= 1:
        return "\n".join("  %s %s" % (bullet, _md_inline(s)) for s in items)
    # [2026-10-02 宽度] 列宽拉伸到均分：短条目分栏后仍要铺满终端，
    # 否则 4 列只占中间几十列，右边还是空的。
    cell = max(cell, width // cols)
    rows = [items[i:i + cols] for i in range(0, len(items), cols)]
    out = []
    for r in rows:
        buf = ""
        for j, s in enumerate(r):
            buf += "  %s %s" % (bullet, _md_inline(s))
            if j < len(r) - 1:
                buf += " " * max(2, cell - len(bullet) - 3 - _dw(s))
        out.append(buf.rstrip())
    return "\n".join(out)


def _render_base(block):
    """基础块兜底链。

    [2026-11-06 WP5] 原 `render_block` 的前 6 层猴补丁已收敛为文件末尾的
    `BLOCK_RENDERERS`；本函数只保留「表里没登记的类型」的基础分支，
    以及扩展渲染器返回 None 时的兜底（旧链的 `_orig_render_block` 行为）。
    """
    t = block.get("type", "text")
    text = block.get("text", "")

    if t == "title":
        return _render_title(block, text)

    elif t == "subtitle":
        return f"{C.BOLD}{C.CYAN}❯ {text}{C.RESET}"

    elif t == "text":
        # [2026-09-29] 软断行：text 块内的长段落按终端宽度在标点处
        # 断开（此前直接输出，手机窄屏上折成一坨无标点文字墙）
        return _soft_text(text)

    elif t == "success":
        return f"{C.GREEN}[ok]{C.RESET} {text}"

    elif t == "warn":
        return f"{C.YELLOW}▲ {text}{C.RESET}"

    elif t == "error":
        return f"{C.RED}[!!]{C.RESET} {text}"

    elif t == "note":
        return f"{C.DIM}◦ {_md_inline(text)}{C.RESET}"

    # [2026-11-06 WP5] 这里原有的 code 分支已删除：code 历史上由第 5 层
    # 猴补丁拦截（`_render_code_v2`），该分支从未可达；现在登记在
    # `BLOCK_RENDERERS["code"]`，输出口径不变（golden 基线覆盖 code 样本）。

    elif t == "quote":
        lines = text.split("\n")
        return "\n".join(f"{C.DIM}| {C.RESET}{_md_inline(l)}" for l in lines)

    elif t == "list":
        items = block.get("items", [])
        # [2026-10-02 宽度] 宽终端下自动分栏，别再一条一行
        return _multi_col(items, _term_width(), bullet=f"{C.CYAN}-{C.RESET}")

    elif t == "numbered":
        return _render_numbered(block)

    elif t == "kv":
        return _render_kv(block)

    elif t == "hr":
        return f"{C.DIM}{'─' * max(1, _term_width() - 4)}{C.RESET}"

    elif t == "spacer":
        return ""

    else:
        return f"{W}{text}{R}"


# ── block 分支（render_block 只做分发）─────────────────────
def _render_title(block, text):
    """标题：渐变色块 + 按段量化的渐变标题 + 右侧渐变横线。"""
    from . import color as K
    cmap_name = block.get("cmap") or "rainbow"
    bar = K.gradient_text("▐▌", K.cmap(cmap_name, 0.1), K.cmap(cmap_name, 0.4))
    # [2026-10-16 修] 逐字符上色 -> 按段量化（段末补 reset，开 = 闭），
    # 与 _render_section 同口径；原来是「每字符一个色码 + 整行末尾一个 reset」
    # （实测开色 100+ / 闭色 3），见 HANDOFF §64.6 / §71。
    # 粗体不再是外层一条 BOLD，而是**并进每段的色码**：段末的 reset 会清掉
    # 外层 BOLD，只在开头发一次的话只有第一段是粗体（实测可见）。
    title_txt = K.gradient_text_stops(text, cmap_name, bold=True)
    line_w = max(0, _term_width() - _dw(text) - 8)
    tail = K.gradient_bar_cmap(line_w, cmap_name, "─", 0.5, 1.0)
    return f"\n{bar} {title_txt} {tail}{_HARD_RST}"


def _soft_text(text):
    """正文：按终端宽度软断行（已排版的表格行不折，避免右边框错位）。"""
    try:
        from . import md_fix as _MF
        _w = max(24, _term_width() - 4)
        _lines = []
        for _ln in str(text).split("\n"):
            # [2026-10-02] 已排好版的表格行不做软断行。框线字符是布局
            # 的一部分，再折一次会把右边框挤到下一行（实测 ┐ 单独成行，
            # 整张表看起来就是散的）。
            if any(_ch in _ln for _ch in "│┌├└┐┘┬┼┴─"):
                _lines.append(_ln)
                continue
            _lines.extend(_MF._soft_wrap(_ln, _w))
        text = "\n".join(_lines)
        text = _md_inline(text)
    except Exception:
        _qnote(sys.exc_info()[1], "cli/rich:56")
        pass
    return f"{W}{text}{R}"


def _render_numbered(block):
    """有序列表：编号对齐后分栏；单列同样折行（长条目不许顶出去）。"""
    items = block.get("items", [])
    # 编号宽度对齐后再分栏，避免 1. 和 10. 把列顶歪
    n = len(items)
    numw = len(str(max(1, n)))
    pad_items = [("%*d." % (numw, i + 1)) for i in range(n)]
    if n >= 3 and max((_dw(str(x)) for x in items), default=0) + numw + 4 <= _term_width() // 2:
        cols = int(max(1, min(4, _term_width() //
                              max(16, max((_dw(str(x)) for x in items), default=0) + numw + 6))))
        _cell = max(16, max((_dw(str(x)) for x in items), default=0) + numw + 6)
        _cell = max(_cell, _term_width() // cols)
        rows = [list(range(i, min(i + cols, n))) for i in range(0, n, cols)]
        out = []
        for r in rows:
            buf = ""
            for j, idx in enumerate(r):
                buf += "  %s%s%s %s%s%s" % (C.MAGENTA, pad_items[idx], C.RESET,
                                            W, _md_inline(items[idx]), R)
                if j < len(r) - 1:
                    buf += " " * max(2, _cell - numw - 2 - _dw(str(items[idx])))
            out.append(buf.rstrip())
        return "\n".join(out)
    # [2026-10-02 自适应补] 单列时同样要折行，否则长条目顶出去
    _avail = max(8, _term_width() - 6 - numw)
    _out = []
    for i, x in enumerate(items):
        try:
            segs = _wrap_display(str(x), _avail) or [""]
        except Exception:
            segs = [str(x)]
        for k, seg in enumerate(segs):
            if k == 0:
                _out.append("  %s%s%s %s%s%s"
                            % (C.MAGENTA, pad_items[i], C.RESET, W, _md_inline(seg), R))
            else:
                _out.append("  %s %s%s%s%s" % (" " * numw, W, _md_inline(seg), R, ""))
    return "\n".join(_out)


def _render_kv(block):
    """键值对：键宽对齐后两列排布。"""
    pairs = block.get("pairs", {})
    lines = []
    kw = max((_dw(str(k)) for k in pairs), default=0)
    for k, v in pairs.items():
        gap = max(1, kw - _dw(str(k)) + 2)
        lines.append(f"  {C.DIM}{k}{C.RESET}{' ' * gap}{W}{v}{R}")
    return "\n".join(lines)


def _norm_table(headers, rows) -> tuple:
    """归一化列/行：headers 支持 [{key,label}]，rows 支持 [{k:v}]，都不让 .get 崩。"""
    hkeys = []
    nheaders = []
    for h in headers:
        if isinstance(h, dict):
            hkeys.append(h.get("key", h.get("label", "")))
            nheaders.append(h.get("label") or h.get("key") or "")
        elif isinstance(h, (list, tuple)):
            hkeys.append(h[0] if h else "")
            nheaders.append(h[0] if h else "")
        else:
            hkeys.append(h)
            nheaders.append(h)
    nrows = []
    for r in rows:
        if isinstance(r, dict):
            if hkeys:
                nrows.append([r.get(k, "") for k in hkeys])
            else:
                nrows.append([str(v) for v in r.values()])
        elif isinstance(r, (list, tuple)):
            nrows.append(list(r))
        else:
            nrows.append([r])
    return nheaders, nrows


def _table_widths(headers, rows, ncol):
    """列宽：自然宽度 -> 余量摊派 -> 弹性压缩；实在放不下返回 None（降级键值对）。"""
    widths = [0] * ncol
    for i in range(ncol):
        if i < len(headers):
            widths[i] = max(widths[i], _dw(headers[i]))
        for row in rows:
            if i < len(row):
                widths[i] = max(widths[i], _dw(row[i]))
    # 限制总宽
    max_total = max(20, _term_width() - 6)
    # [2026-10-09 修] 恢复「自然宽度放不下就降级」的 P1 行为。
    # 2026-10-02 的弹性压缩把这条路径整个吃掉了：超宽表格被压成折行面条，
    # 而不是降级为键值对，与用户明确要求相悖（见 tests/table_align_test.py T6 注释）。
    # 下面的压缩逻辑保留，作为列数少、降级反而更难读时的兜底。
    if sum(widths) + 3 * (ncol - 1) + 4 > max_total:
        return None
    # [2026-10-02 宽度] 内容撑不满终端时，把余量按列宽比例摊给各列。
    # 原来表格宽度完全由内容决定，140 列终端下也只占 45 列、右边全空。
    _avail = max_total - 3 * (ncol - 1) - 4
    _cur = sum(widths)
    if 0 < _cur < _avail:
        _extra = _avail - _cur
        _tot = float(_cur) or 1.0
        _add = [int(_extra * w / _tot) for w in widths]
        for _i in range(ncol):
            widths[_i] += _add[_i]
        _rest = _extra - sum(_add)
        if _rest > 0:
            widths[widths.index(max(widths))] += _rest
    # [2026-10-02 W5-UI] 表格列宽自适应 v2：
    # ① 弹性压缩：超出终端的部分由「可折行的宽列」按余量比例分摊，
    #    短列（状态/数字等枚举列）保底 MIN_COL 不压——旧算法从最宽列
    #    逐列扣 1，会把长文本列压成面条、表格观感崩坏；
    # ② 弹性余量压满仍放不下 -> 键值对降级（保留 P1 行为，触发更晚更少）。
    def _sep_w():
        return sum(widths) + 3 * (ncol - 1) + 4
    MIN_COL = 8
    if _sep_w() > max_total:
        overflow = _sep_w() - max_total
        room = {i: widths[i] - MIN_COL for i in range(ncol)
                if widths[i] > MIN_COL}
        total_room = sum(room.values())
        if total_room >= overflow:
            for i, r in room.items():
                cut = min(r, max(1, round(overflow * r / total_room)))
                widths[i] -= cut
            while _sep_w() > max_total and max(widths) > MIN_COL:
                mi = widths.index(max(widths))
                widths[mi] -= 1
        if _sep_w() > max_total:
            return None
    return widths


def render_rich(blocks):
    if not isinstance(blocks, list):
        return str(blocks)
    out = []
    for b in blocks:
        if isinstance(b, dict):
            out.append(render_block(b))
        else:
            out.append(str(b))
    # [2026-10-01 fix] 块之间此前只用单个 \n 连接，所有块挤成一坨，
    # 屏幕上完全看不出分段。改成块间空一行。
    text = "\n\n".join(out)
    return text if _COLOR_OK else strip_ansi(text)


# ═══════════════════════════════════════════
# 新增块类型
# ═══════════════════════════════════════════
def _md_inline(s):
    """把行内 Markdown 转成 ANSI（加粗/代码/斜体）。

    [2026-10-01 fix] styled_output 的 text / note / quote / list /
    numbered 块此前直接输出原文，`**加粗**`、`` `code` `` 会连标记一起
    露在屏幕上（用户截图实证：HANDOFF 内容里的 **不要重启** 原样显示）。
    只做行内转换、不碰块级结构，所以列表项和引用行也安全。
    """
    try:
        from . import md_fix as _MF
        return _MF._inline(str(s))
    except Exception:
        return str(s)


def _term_width():
    # [2026-10-02 合并] 三套终端宽度入口收口到 cli/widths.term_width()，
    # 本函数只做转发，方便旧代码继续调用而不必全库改名。
    try:
        from . import widths as _widths
        return _widths.term_width(60)
    except Exception:
        import shutil
        try:
            return shutil.get_terminal_size(fallback=(60, 24)).columns
        except Exception:
            return 60


# [2026-10-05 已删] 这里原有 `_ANSI_RE = None` + `_strip_ansi(s)`。
# 删除理由见文件中部（_plain 上方）的长注释：函数零调用（死代码），
# 且它的广义正则会与下面 _plain 用的窄正则互相覆盖。
# 需要剥 ANSI 请用 `_plain()`，它已委托 cli/widths.sw。


def _dw(s):
    """显示宽度。"[2026-10-02] 宽度计算收敛：委托 cli.widths 单一事实源。"委托 cli.widths，单一事实源。"""
    from . import widths as _widths
    return _widths.dw(s)

def _pad(s, width, align="left"):
    s = str(s)
    pad = max(0, width - _dw(s))
    if align == "right":
        return " " * pad + s
    if align == "center":
        left = pad // 2
        return " " * left + s + " " * (pad - left)
    return s + " " * pad


# ── 通用宽度兜底（2026-09-30）───────────────────────────────
# 背景：渲染层的 bug 不会报错，只会「难看」——长文本把整行顶出终端，
# 或者并排块把某一栏挤成一条竖线。实测拿 49 种块 x 7 档宽度跑审计，
# 172 组溢出。逐个渲染器补折行容易漏、也容易回归，所以在这里加一道
# 统一兜底：任何块渲染完都过一遍宽度检查，超宽的行就地折掉。
#
# 三条规则：
#   1. 纯横线/连接线行（hr、表格分隔）-> 直接裁到宽度；
#   2. 左右都是竖框的行（box/card/panel/callout）-> 保住边框，
#      只折中间内容，续行补上同样的边框，保证右边框对齐；
#   3. 其他行 -> 按显示宽度折行，续行沿用原缩进。
# 折行全程保留 ANSI 颜色（断行处收尾、续行重开）。
# ══════════════════════════════════════════════════════
# [2026-10-05 清理 · P0-2 第三步] 原这里有一个会"自我覆盖"的 ANSI 正则对：
#
#   L258  _ANSI_RE = None
#   L261  def _strip_ansi(s):        <- 唯一读取者是它自己（函数内 lazy 初始化）
#   L274      _ANSI_RE = compile("\\x1b\\[[0-9;?]*[A-Za-z]")   # 广义
#   L306  _ANSI_RE = compile(r"\\x1b\\[[0-9;]*m")              # 窄义，覆盖上面那个
#   L312  def _plain(s):  return _ANSI_RE.sub(...)            # 实际读到的是窄义
#
# 两个问题：
#   1) `_strip_ansi` 在本文件内 **零调用**，跨文件也没人 import（其他模块只
#      取 `_wrap_display` / `normalize_tree`）——纯死代码，而它那个广义正则
#      因为行序，永远轮不到 `_plain` 用。
#   2) `_plain` 因此用的是"SGR-only"窄正则，**剥不掉**非 SGR 序列：
#        \x1b[?25l（光标显隐）、abc\x1b[2K（清行）、x\x1b[3Ay（光标移动）
#      实测确认（对比 widths.sw）：
#        _plain('\x1b[?25l')   -> '\x1b[?25l'  （应为 ''）
#        _plain('abc\x1b[2K')  -> 'abc\x1b[2K' （应为 'abc'）
#        _plain('x\x1b[3Ay')   -> 'x\x1b[3Ay'  （应为 'xy'）
#      `_plain` 的 5 个调用点全是宽度计算，量宽时会把转义字符算进去。
#
# 现在：删掉死代码，`_plain` 直接委托 cli/widths.py 的 `sw`
# （同样的广义正则，且是本项目宽度/ANSI 的单一事实源）。
#
# 影响评估：用 28 种块类型 × 7 种含转义样例实测渲染输出，
# **没有任何组合受影响**——正常渲染路径不会把光标码写进块内容，
# 所以这是**潜伏 bug**，不是活跃 bug。修它是为了消除"第 N 套实现"。
# ══════════════════════════════════════════════════════
_BOXV = "│║"
_BOXH = "─═━┄┈"
_BOXJ = "┼├┤┬┴┌┐└┘╭╮╰╯╔╗╚╝"


def _plain(s):
    """去掉 ANSI 转义，只留可见文本（委托 widths.sw，单一事实源）。"""
    from .widths import sw as _sw
    return _sw(str(s))


def _cut_ansi(s, width):
    """按显示宽度截断，保留 ANSI（末尾补 reset，避免颜色泄漏）。"""
    out, w, i, n = [], 0, 0, len(s)
    while i < n:
        if s[i] == "\x1b":
            j = i
            while j < n and s[j] not in "mK":
                j += 1
            out.append(s[i:j + 1])
            i = j + 1
            continue
        cw = 2 if _dw(s[i]) == 2 else 1
        if w + cw > width:
            break
        out.append(s[i])
        w += cw
        i += 1
    out.append("\x1b[0m")
    return "".join(out)


def _wrap_ansi(s, width, indent=""):
    """按显示宽度折行，保留 ANSI 颜色。返回行列表。"""
    width = max(1, width)
    # [2026-09-30 fix] 缩进比可用宽度还宽时，换行判断会立刻再次成立，
    # 逐字符换行、退化成「一字一行」。先把缩进夹到一半宽以内。
    if _dw(indent) > width // 2:
        indent = " " * max(0, width // 2)
    res, cur, w = [], [], 0
    last_sgr = ""
    i, n = 0, len(s)
    while i < n:
        ch = s[i]
        if ch == "\x1b":
            j = i
            while j < n and s[j] not in "mK":
                j += 1
            seq = s[i:j + 1]
            if seq.endswith("m"):
                last_sgr = "" if seq in ("\x1b[0m", "\x1b[m") else seq
            cur.append(seq)
            i = j + 1
            continue
        cw = 2 if _dw(ch) == 2 else 1
        if w + cw > width:
            cur.append("\x1b[0m")
            res.append("".join(cur))
            cur = ([last_sgr] if last_sgr else []) + [indent]
            w = _dw(indent)
        cur.append(ch)
        w += cw
        i += 1
    res.append("".join(cur))
    return res


def _safety_wrap(text, width):
    """兜底：把整段渲染结果里超宽的行折到 width 以内。"""
    if not text or width < 8:
        return text
    out = []
    for ln in str(text).split("\n"):
        plain = _plain(ln)
        if _dw(plain) <= width:
            out.append(ln)
            continue
        s = plain.strip()
        lead = plain[:len(plain) - len(plain.lstrip())]
        # 1) 纯横线/连接线：裁断即可
        if s and all(c in (_BOXH + _BOXJ) for c in s):
            out.append(_cut_ansi(ln, width))
            continue
        # 2) 左右都是竖框：保住边框，只折中间
        if len(s) >= 2 and s[0] in _BOXV and s[-1] in _BOXV:
            iw = max(4, width - _dw(lead) - 2)
            inner = _plain(s[1:-1]).rstrip()
            body = [x for x in _wrap_ansi(inner, iw) if x.strip()] or [""]
            v = s[0]
            for k, part in enumerate(body):
                padn = max(0, iw - _dw(_plain(part)))
                tail = v if k == len(body) - 1 else v
                out.append(f"{lead}{v}{part}{' ' * padn}{tail}")
            continue
        # 3) 普通行：按显示宽度折，续行沿用缩进
        for part in _wrap_ansi(ln.lstrip() if lead else ln,
                               max(4, width - _dw(lead)), indent=lead):
            out.append(part)
    return "\n".join(out)


def _table_kv(headers, rows):
    """[2026-10-02 P1] 超宽降级：把表格转成「键 : 值」列表。

    终端放不下整张表时，硬压列宽只会得到一列省略号；改成键值对
    反而能读全每个值。首列当条目标题，其余列以「列名 : 值」列出。
    """
    tw = _term_width()
    body_w = max(10, tw - 8)          # 标题行用的保守值
    lines = []
    for r in rows:
        title = str(r[0]) if r else ""
        if title:
            for seg in (_wrap_display(title, body_w) or [""]):
                lines.append(f"{C.BOLD}▐ {seg}{C.RESET}")
        for i in range(1, max(len(headers), len(r))):
            name = headers[i] if i < len(headers) else ("列%d" % i)
            val = str(r[i]) if i < len(r) else ""
            # [2026-10-09 修] 按实际前缀扣宽：每行是「  + 列名 +  : 」
            # 共 dw(列名)+5 宽。原来统一减 8，中文列名一长就撑爆一行。
            body_w = max(10, tw - _dw(str(name)) - 5)
            for k, seg in enumerate(_wrap_display(val, body_w) or [""]):
                key = str(name) if k == 0 else ""
                lines.append(f"  {C.DIM}{key}{C.RESET} : {W}{seg}{R}")
    return "\n".join(lines) if lines else "(空表格)"


def _render_table(b):
    """{type:table, headers:[...], rows:[[...]], aligns:["l","r",...]}"""
    headers = b.get("headers") or []
    rows = b.get("rows") or []
    aligns = b.get("aligns") or []
    if not headers and not rows:
        return "(空表格)"

    # 归一化：headers 支持 [{key,label}]，rows 支持 [{k:v}]，都别让 .get 崩
    headers, rows = _norm_table(headers, rows)

    # 计算列数
    ncol = len(headers) or (len(rows[0]) if rows else 0)
    if ncol == 0:
        return "(空表格)"

    # 补全对齐
    aligns = list(aligns) + ["left"] * (ncol - len(aligns))

    widths = _table_widths(headers, rows, ncol)
    if widths is None:
        return _table_kv(headers, rows)

    sep_top = "╭" + "┬".join("─" * (w + 2) for w in widths) + "╮"
    sep_mid = "├" + "┼".join("─" * (w + 2) for w in widths) + "┤"
    sep_bot = "╰" + "┴".join("─" * (w + 2) for w in widths) + "╯"

    def _row_lines(cells, bold=False):
        """单元格超出列宽时折行（不截断、不丢字），返回多行。"""
        wrapped = []
        for i, w in enumerate(widths):
            cell = str(cells[i]) if i < len(cells) else ""
            wrapped.append(_wrap_display(cell, w) or [""])
        h = max((len(x) for x in wrapped), default=1)
        lines = []
        for k in range(h):
            parts = []
            for i, w in enumerate(widths):
                seg = wrapped[i][k] if k < len(wrapped[i]) else ""
                padded = _pad(seg, w, aligns[i])
                if bold:
                    padded = C.BOLD + padded + C.RESET
                parts.append(" " + (padded if bold else f"{W}{padded}{R}") + " ")
            lines.append("│" + "│".join(parts) + "│")
        return lines

    def _vertical_lines():
        """竖排：每行先印首列作标题，其余列以「列名: 值」列出。多列长值时更省行。"""
        body_w = max(10, _term_width() - 6)
        keyw = 0
        for i in range(ncol):
            if i < len(headers):
                keyw = max(keyw, _dw(headers[i]))
        keyw = min(max(keyw, 2), max(2, body_w // 3))
        lines = []
        for row in rows:
            title = str(row[0]) if row else ""
            for seg in (_wrap_display(title, body_w) or [""]):
                lines.append(f"{C.BOLD}▐ {seg}{C.RESET}")
            for i in range(1, ncol):
                val = str(row[i]) if i < len(row) else ""
                segs = _wrap_display(val, max(4, body_w - keyw - 3)) or [""]
                kname = headers[i] if i < len(headers) else ""
                for k, seg in enumerate(segs):
                    key = _pad(str(kname), keyw) if k == 0 else " " * keyw
                    lines.append(f"{C.DIM}{key}{C.RESET} : {W}{seg}{R}")
        return lines

    out = [f"{C.DIM}{sep_top}{C.RESET}"]
    if headers:
        # [2026-10-11 修·3.10 兼容] 原来是**单引号 f-string 跨物理行**包住多行表达式：
        # 那是 3.12+（PEP 701）才允许的写法，python3.10 会报 "unterminated string literal"。
        # 拆成一个小函数，行为不变、3.10 就能跑。
        def _hcell(i):  # noqa: ANN001
            h = str(headers[i]) if i < len(headers) else ""
            return f" {C.BOLD}{_pad(h, widths[i], aligns[i])}{C.RESET} "
        out.append(f"{C.DIM}│{C.RESET}" + "│".join(
            _hcell(i) for i in range(ncol)) + f"{C.DIM}│{C.RESET}")
        out.append(f"{C.DIM}{sep_mid}{C.RESET}")
    body = []
    for row in rows:
        body.extend(_row_lines(row))

    # 竖排更省行时改走竖排（多列长值场景），否则保持横排
    if ncol >= 3:
        vbody = _vertical_lines()
        h_total = len(body) + (2 if headers else 0)
        if len(vbody) < h_total:
            return "\n".join(vbody)

    out.extend(body)
    out.append(f"{C.DIM}{sep_bot}{C.RESET}")
    return "\n".join(out)


def normalize_tree(obj):
    """统一 tree 解析：把各种写法的树结构规范成 (root, children)。

    兼容以下输入：
      1) {root:'标题', children:[{name,children}, ...]}    标准树块
      2) {根:{子:{孙:{}}}}                                  嵌套字典
      3) {name:'x', children:[...]}                          单节点
      4) ['字符串' | {name,children} | {名:{子}}, ...]       列表
    children 元素统一为 {'name': str, 'children': [...]}。
    """
    def _conv(node):
        out = []
        if node is None:
            return out
        if isinstance(node, str):
            # 空串视为"无子节点"，非空串当叶子节点
            return [{"name": node, "children": []}] if node else []
        if isinstance(node, (list, tuple)):
            for x in node:
                out.extend(_conv(x))
            return out
        if isinstance(node, dict):
            if "name" in node:            # 单节点 {name, children}
                return [{"name": str(node.get("name", "")),
                         "children": _conv(node.get("children"))}]
            for k, v in node.items():     # 嵌套字典 {名: 子}
                if k == "type":           # 整块误传进来时跳过
                    continue
                out.append({"name": str(k), "children": _conv(v)})
            return out
        return [{"name": str(node), "children": []}]

    if isinstance(obj, dict) and "name" not in obj and ("root" in obj or "children" in obj):
        return str(obj.get("root") or ""), _conv(obj.get("children"))
    return "", _conv(obj)


def _render_tree(b):
    """统一 tree 渲染。三种写法共用同一套解析：
    {root,children:[{name,children}]} / 嵌套字典 {名:{子}} / 单节点 {name,children}"""
    if not isinstance(b, dict):
        return "(空树)"
    root, children = normalize_tree(b)
    lines = []

    def _walk(node, prefix, is_last):
        connector = "└── " if is_last else "├── "
        lines.append(f"{prefix}{connector}{node.get('name', '')}")
        kids = node.get("children") or []
        nxt = prefix + ("    " if is_last else "│   ")
        for i, ch in enumerate(kids):
            _walk(ch, nxt, i == len(kids) - 1)

    if root:
        lines.append(root)
    for i, ch in enumerate(children):
        _walk(ch, "", i == len(children) - 1)
    return "\n".join(lines) if lines else "(空树)"


def _render_progress(b):
    """{type:progress, label:'下载', value:67, max:100, width:30}"""
    from . import color as K
    label = b.get("label", "")
    value = float(b.get("value", 0))
    vmax = float(b.get("max", 100)) or 1
    # [2026-10-02 宽度] 原来固定 26 列，宽终端下只占一小截，右边全空
    width = int(b.get("width", max(20, _term_width() - 44)))
    pct = max(0.0, min(1.0, value / vmax))
    filled = int(round(width * pct))
    if pct >= 0.99:
        color, mark, cname = C.GREEN, "[ok]", "forest"
    elif pct >= 0.75:
        color, mark, cname = C.CYAN, "-", "ocean"
    elif pct >= 0.5:
        color, mark, cname = C.YELLOW, "-", "sunset"
    else:
        color, mark, cname = C.CYAN, "-", "ocean"
    cname = b.get("cmap") or cname
    fill = K.gradient_bar_cmap(filled, cname) if filled else ""
    empty = C.DIM + "░" * (width - filled) + C.RESET
    left = f"{C.DIM}{label}{C.RESET} " if label else ""
    return (f"{left}{fill}{empty}"
            f" {C.BOLD}{pct*100:5.1f}%{C.RESET} {color}{mark}{C.RESET}")


def _render_metric(b):
    """{type:metric, items:[{label, value, unit, delta, color}]}"""
    items = b.get("items") or []
    if not items:
        return "(无指标)"
    out = []
    for it in items:
        label = it.get("label", "")
        value = str(it.get("value", ""))
        unit = it.get("unit", "")
        delta = it.get("delta")
        color = it.get("color", "cyan")
        color_map = {"ok": C.GREEN, "warn": C.YELLOW, "error": C.RED,
                     "info": C.CYAN, "cyan": C.CYAN, "green": C.GREEN,
                     "yellow": C.YELLOW, "red": C.RED}
        cc = color_map.get(color, C.CYAN)
        delta_str = ""
        if delta is not None:
            try:
                d = float(delta)
                arrow = "↑" if d > 0 else ("↓" if d < 0 else "→")
                dc = C.GREEN if d > 0 else (C.RED if d < 0 else C.DIM)
                delta_str = f" {dc}{arrow} {abs(d)}{C.RESET}"
            except Exception:
                delta_str = f" {delta}"
        _plain = _dw(f"{label}  {value}{unit}") + (6 if delta is not None else 0)
        out.append((f"  {C.DIM}{label}{C.RESET}  "
                    f"{cc}{C.BOLD}{value}{C.RESET}{C.DIM}{unit}{C.RESET}{delta_str}",
                    _plain))
    # [2026-10-02 宽度] 横向排布 + 格子宽度均分拉伸。
    # 原来一条占一行，140 列终端下四个指标竖着排、右边全空。
    n = len(out)
    cw = max(c[1] for c in out) + 4
    cols = int(max(1, min(n, max(1, (_term_width() - 2) // cw))))
    if cols <= 1:
        return "\n".join(c[0] for c in out)
    cw = max(cw, (_term_width() - 2) // cols)
    rows = [out[i:i + cols] for i in range(0, n, cols)]
    lines = []
    for r in rows:
        buf = ""
        for j, (txt, w) in enumerate(r):
            buf += txt
            if j < len(r) - 1:
                buf += " " * max(2, cw - w)
        lines.append(buf.rstrip())
    return "\n".join(lines)


def _render_timeline(b):
    """{type:timeline, items:[{time, title, desc}]}"""
    items = b.get("items") or []
    if not items:
        return "(空时间线)"
    out = []
    for i, it in enumerate(items):
        last = (i == len(items) - 1)
        dot = "*" if not last else "o"
        t = it.get("time", "")
        title = it.get("title", "")
        desc = it.get("desc", "")
        out.append(f"  {C.CYAN}{dot}{C.RESET} {C.BOLD}{title}{C.RESET} "
                   f"{C.DIM}{t}{C.RESET}")
        if desc:
            out.append(f"  {C.DIM}│{C.RESET} {desc}" if not last
                       else f"    {desc}")
    return "\n".join(out)


def _render_steps(b):
    """{type:steps, items:[{title, status:'done|running|pending', desc}]}"""
    items = b.get("items") or []
    if not items:
        return "(无步骤)"
    out = []
    for i, it in enumerate(items, 1):
        status = it.get("status", "pending")
        icon = {"done": f"{C.GREEN}[ok]{C.RESET}",
                "running": f"{C.YELLOW}[..]{C.RESET}",
                "pending": f"{C.DIM}[ ]{C.RESET}",
                "error": f"{C.RED}[!!]{C.RESET}"}.get(status,
                                                    f"{C.DIM}[ ]{C.RESET}")
        title = it.get("title", "")
        desc = it.get("desc", "")
        out.append((f"  {icon} {i}. {title}", _dw(f"{i}. {title}") + 6, bool(desc)))
        if desc:
            out.append((f"       {C.DIM}{desc}{C.RESET}", 0, True))
    # [2026-10-02 宽度] 都没有描述时横向排（像一条进度带）；
    # 只要有一条带描述就保持纵向——流程顺序 + 说明文字竖着读更清楚。
    if any(has for _, _, has in out):
        return "\n".join(t for t, _, _ in out)
    n = len(out)
    cw = max((w for _, w, _ in out), default=12) + 4
    cols = int(max(1, min(n, (_term_width() - 2) // max(12, cw))))
    cw = max(cw, (_term_width() - 2) // cols)
    lines = []
    for i in range(0, n, cols):
        r = out[i:i + cols]
        buf = ""
        for j, (t, w, _) in enumerate(r):
            buf += t
            if j < len(r) - 1:
                buf += " " * max(2, cw - w)
        lines.append(buf.rstrip())
    return "\n".join(lines)


def render_color_block(kind, content, width=0, pad_l=1, pad_r=1):
    """色块统一入口：一处处理颜色、padding、闭合。

    [2026-10-01 新增] 色块此前散在 _render_badges / _render_callout /
    _render_section 等多处，各写一份颜色拼接。任何一处「开色多于关色」
    或者 padding 算成负数（' ' * -3 变成 0）就会表现成「色块溢出、
    把下一行吞掉」。统一到这里之后：
      1. 开色码与 \\033[0m 严格成对，结尾恒定补一个 RST；
      2. padding 一律 max(0, ...)，负数不会静默吃掉宽度；
      3. width > 0 时把可见宽度补齐到目标列宽，box 边框才不会塌。
    """
    cc = _ROLE_COLOR.get(kind, C.CYAN)
    text = str(content)
    body = " " * max(0, pad_l) + text + " " * max(0, pad_r)
    vis = _dw(body)
    if width and width > vis:
        body = body + " " * (width - vis)
    if not cc:
        return body
    return f"{cc}{body}{C.RESET}"


_ROLE_COLOR = {}


def _role_color_init():
    """延迟填充角色色表，避免依赖 color 模块的导入顺序。"""
    if _ROLE_COLOR:
        return
    _ROLE_COLOR.update({
        "ok": C.GREEN, "success": C.GREEN, "green": C.GREEN,
        "warn": C.YELLOW, "yellow": C.YELLOW,
        "error": C.RED, "err": C.RED, "red": C.RED,
        "info": C.CYAN, "cyan": C.CYAN,
        "dim": C.DIM, "badge": C.CYAN,
    })


def _render_badges(b):
    """{type:badges, items:[{text, color}]}"""
    _role_color_init()
    items = b.get("items") or []
    out = []
    for it in items:
        text = it.get("text", "")
        color = it.get("color", "cyan")
        out.append(render_color_block(color, "[ %s ]" % text))
    return " ".join(out)


def _split_widths(nlw, nrw, avail, min_col=10):
    """把可用总宽 avail 分给并排的两栏，宁可均衡也不让一栏独吞。

    [2026-09-30 fix] 旧逻辑把左栏的「内容自然宽」直接当成列宽（无上限），
    只去压缩右栏；于是左栏一句长文案就把右栏挤成一条竖线——实测终端宽 80 时
    左栏占 58、右栏只剩 8，中文被拆成「sh -c / 那条自己 / 的 / cmdline」。
    现在改成：两边先各占一半起步，谁用不完就把余量让给对方。
    """
    if nlw + nrw <= avail:
        return nlw, nrw                     # 都放得下，不用压
    half = max(min_col, (avail - 3) // 2)
    lw = min(nlw, half)
    rw = min(nrw, half)
    extra = avail - lw - rw
    if extra > 0:
        l_want, r_want = nlw > lw, nrw > rw
        if l_want and r_want:
            give_l = extra // 2
            lw += give_l
            rw += extra - give_l
        elif l_want:
            lw += extra
        elif r_want:
            rw += extra
    # 兜底：谁被压到低于 min_col，就从对面匀一点过来（匀不动就算了）
    if lw < min_col and rw - (min_col - lw) >= min_col:
        d = min_col - lw
        lw, rw = lw + d, rw - d
    elif rw < min_col and lw - (min_col - rw) >= min_col:
        d = min_col - rw
        rw, lw = rw + d, lw - d
    return lw, rw


def _render_compare(b):
    """{type:compare, left:{title, items}, right:{title, items}}"""
    # [2026-10-18 修·形状容错] 文档写 {left:{title,items}, right:{...}}，模型可能
    # 直接给字符串/列表；原来 .get() 就抛 AttributeError。统一归一化成 dict。
    def _side(x, default_title):
        if isinstance(x, dict):
            return x
        if isinstance(x, (list, tuple)):
            return {"title": default_title, "items": list(x)}
        if x in (None, ""):
            return {}
        return {"title": default_title, "items": [str(x)]}

    left = _side(b.get("left"), "左")
    right = _side(b.get("right"), "右")
    lt = str(left.get("title", "左"))
    rt = str(right.get("title", "右"))
    li = left.get("items") or []
    ri = right.get("items") or []
    n = max(len(li), len(ri))
    # 两栏各自「想要」的宽度（内容自然宽，带 10 的下限）
    nlw = max([_dw(lt)] + [_dw(str(x)) for x in li] + [10])
    nrw = max([_dw(rt)] + [_dw(str(x)) for x in ri] + [10])
    # 可用总宽 = 终端宽 - 2(缩进) - 3(" │ ")
    avail = max(24, _term_width() - 5)
    lw, rw = _split_widths(nlw, nrw, avail)
    # [2026-10-02 宽度] 原来按内容分配，宽终端下两栏都挤在左边、右边一大片空。
    # 现在两栏各占至少一半，合计铺满可用宽度；内容确实很宽时才让宽的一栏多拿。
    _total = max(24, avail - 3)
    _half = _total // 2
    lw = max(lw, _half)
    rw = _total - lw
    if rw < _half:
        rw = _half
        lw = _total - rw
    out = [f"  {C.BOLD}{C.CYAN}{_pad(lt, lw)}{C.RESET} "
           f"{C.DIM}│{C.RESET} {C.BOLD}{C.MAGENTA}{_pad(rt, rw)}{C.RESET}",
           f"  {C.DIM}{'─' * (lw + 1)}┼{'─' * (rw + 1)}{C.RESET}"]
    for i in range(n):
        # [2026-09-30 fix] 两栏都改成折行，不再 _truncate 切半句
        lls = (_wrap_display(str(li[i]), lw) or [""]) if i < len(li) else [""]
        rls = (_wrap_display(str(ri[i]), rw) or [""]) if i < len(ri) else [""]
        for k in range(max(len(lls), len(rls))):
            a = lls[k] if k < len(lls) else ""
            c = rls[k] if k < len(rls) else ""
            out.append(f"  {_pad(a, lw)} {C.DIM}│{C.RESET} {_pad(c, rw)}")
    return "\n".join(out)


def _render_diff(b):
    """{type:diff, add:[...], del:[...]}"""
    adds = b.get("add") or []
    dels = b.get("del") or []
    out = []
    for x in dels:
        out.append(f"  {C.RED}- {x}{C.RESET}")
    for x in adds:
        out.append(f"  {C.GREEN}+ {x}{C.RESET}")
    if not out:
        return "(无差异)"
    return "\n".join(out)


def _mask_ansi(text):
    """(可见文本, 可见索引 -> 原串索引 映射)。无 ANSI 时映射为 None。"""
    s = str(text)
    if "\x1b" not in s:
        return s, None
    vis, idx = [], []
    i, n = 0, len(s)
    while i < n:
        if s[i] == "\x1b" and i + 1 < n and s[i + 1] == "[":
            j = i + 2
            while j < n and not ("@" <= s[j] <= "~"):
                j += 1
            i = j + 1
            continue
        vis.append(s[i])
        idx.append(i)
        i += 1
    idx.append(n)
    return "".join(vis), idx


def _wrap_visible(vis, width):
    """纯可见文本的折行，返回若干可见片段（不含 ANSI）。"""
    width = max(1, width)
    lines = []
    buf = []
    curw = 0
    for ch in vis:
        cw = 2 if _dw(ch) == 2 else 1
        if curw + cw > width:
            # 在该行内找最近断点
            seg = "".join(buf)
            cut = -1
            for k in range(len(seg) - 1, -1, -1):
                if seg[k] in " ，。、；：,.;:/-":
                    cut = k
                    break
            # [2026-10-02 按用户要求提高横向利用] 断点回退窗口从 8 收到 3。
            # 原来只要「末尾 8 个字符内有标点」就退到那儿断——40 列终端下
            # 等于每行最多空 8 列（20%），实测中英混排利用率只有 63%。
            # 现在窗口 3：宁可偶尔把一个长标识符拆开，也要把行填满。
            if cut > 0 and cut >= len(seg) - 3:
                lines.append(seg[:cut + 1].rstrip())
                rest = seg[cut + 1:]
            else:
                lines.append(seg.rstrip())
                rest = ""
            buf = list(rest)
            curw = sum(2 if _dw(c) == 2 else 1 for c in buf)
        buf.append(ch)
        curw += cw
    if buf:
        lines.append("".join(buf).rstrip())
    return lines


def _wrap_display(text, width):
    """按显示宽度换行（CJK 感知，优先在空格/标点断行）。

    ANSI 着色不参与宽度：先在可见文本上定断点，再映射回原串切片，
    颜色码跟着所属字符走，不会被切成两半。
    """
    out = []
    for para in str(text).split("\n"):
        if _dw(para) <= width:
            out.append(para)
            continue
        vis, idx_map = _mask_ansi(para)
        if idx_map is None:
            idx_map = list(range(len(para))) + [len(para)]
        vp = 0
        for seg in _wrap_visible(vis, width):
            out.append(para[idx_map[vp]:idx_map[vp + len(seg)]])
            vp += len(seg)
    return out


def _render_callout(b):
    """{type:callout, kind:'info|ok|warn|error', title, text}"""
    from . import color as K
    kind = b.get("kind", "info")
    title = b.get("title", "")
    text = b.get("text", "")
    icons = {"ok": "[ok]", "info": "[i]", "warn": "[!]", "error": "[!!]"}
    icon = icons.get(kind, "i")
    cc = K.fg(_ROLE_RGB.get(kind, (95, 198, 255)))
    R = C.RESET if C.RESET else ""
    tw = min(_term_width() - 4, 62)
    head_txt = f" {icon} {title} " if title else f" {icon} "
    pad = max(0, tw - _dw(head_txt) - 3)
    out = []
    out.append(f"  {cc}╭─{head_txt}{'─' * pad}╮{R}")
    content_w = tw - 3
    body = _wrap_display(text, content_w) if text else []
    for line in body:
        fill = max(0, tw - _dw(line) - 3)
        out.append(f"  {cc}│{R} {line}{' ' * fill}{cc}│{R}")
    out.append(f"  {cc}╰{'─' * (tw - 2)}╯{R}")
    return "\n".join(out)


# [2026-11-06 WP5] 原 `_render_block_v2` + 猴补丁已删除：table/data_table/
# tree/progress/metric/timeline/steps/badges/compare/diff/callout 统一登记到
# 文件末尾的 `BLOCK_RENDERERS`。渲染器函数本体未改动。


# ═══════════════════════════════════════════
# 第二批：8 种新块
# ═══════════════════════════════════════════
def _render_columns(b):
    """{type:columns, cols:[['a1','a2'],['b1','b2']]}"""
    # [2026-10-18 修·形状容错] 文档写的是 {cols:[[...], [...]]}，但模型可能给
    # int / 字符串 / 一维列表；原来直接 len() 就抛 TypeError，把整段渲染打断。
    # 现在统一归一化成"列的列表"（每个元素是单元格字符串列表）。
    cols = b.get("cols")
    if cols is None:
        cols = b.get("columns")
    if isinstance(cols, (int, float, bool)) or cols in (None, ""):
        return "(空)"
    if isinstance(cols, str):
        cols = [[cols]]
    if isinstance(cols, dict):
        cols = [[str(v)] for v in cols.values()]
    if not isinstance(cols, (list, tuple)):
        return "(空)"
    cols = [([str(c)] if isinstance(c, (int, float, bool, str)) else
             list(c) if isinstance(c, (list, tuple, dict)) else [str(c)])
            for c in cols]
    if not cols:
        return "(空)"
    ncol = len(cols)
    tw = _term_width() - 6
    colw = max(10, (tw - (ncol - 1) * 3) // ncol)
    nrow = max((len(c) for c in cols), default=0)
    lines = []
    # [2026-09-30 fix] 单元格统一折行。原来只 _pad 不折行，一句长文案就把
    # 整行顶出终端（实测终端宽 80 渲染出 85）。折行时按「行」而不是按
    # 「列」对齐，保证同一行的多个单元格高度一致、不错位。
    for i in range(nrow):
        cells = []
        for c in cols:
            raw = str(c[i]) if i < len(c) else ""
            cells.append(_wrap_display(raw, colw) or [""])
        h = max(len(x) for x in cells)
        for k in range(h):
            parts = [_pad((x[k] if k < len(x) else ""), colw) for x in cells]
            lines.append("  " + f" {C.DIM}│{C.RESET} ".join(parts))
    sep = "  " + f"{C.DIM}─┼─{C.RESET}".join("─" * colw for _ in range(ncol))
    return "\n".join([sep] + lines + [sep])


def _render_sparkline(b):
    """{type:sparkline, label:'CPU', data:[1,2,3,...]}"""
    data = b.get("data") or []
    label = b.get("label", "")
    if not data:
        return "(无数据)"
    try:
        vals = [float(x) for x in data]
    except Exception:
        vals = []
    if not vals:
        return "(无效数据)"
    from . import color as K
    lo, hi = min(vals), max(vals)
    blocks = "▁▂▃▄▅▆▇█"
    rng = hi - lo or 1
    cmap_name = b.get("cmap") or "rainbow"
    chars = []
    n = len(vals)
    # [2026-10-02 宽度] 原来一个数据点只占 1 列，6 个点就只有 6 列宽。
    # 现在按终端宽度重采样铺满，点少时横向拉伸。
    target = max(10, _term_width() - ((_dw(label) + 8) if label else 6))
    if n < target:
        vv = [vals[min(n - 1, int(round(i * (n - 1) / float(target - 1))))]
              for i in range(target)]
        vals = vv
        n = target
    for i, v in enumerate(vals):
        idx = int((v - lo) / rng * (len(blocks) - 1))
        # 按横轴位置渐变色
        c = K.fg(K.cmap(cmap_name, i / max(1, n - 1)))
        chars.append(c + blocks[idx])
    line = "".join(chars) + ("\033[0m" if K.enabled() else "")
    lc = f"{C.DIM}{label}{C.RESET} " if label else ""
    tail = f" {_human_num(hi)}"
    return f"  {lc}{line}{C.DIM}{tail}{C.RESET}"


def _render_stat_group(b):
    """{type:stat_group, items:[{label,value,unit,color}]}"""
    items = b.get("items") or []
    if not items:
        return "(无)"
    from . import color as K
    cmap = {"ok": C.GREEN, "warn": C.YELLOW, "error": C.RED,
            "info": C.CYAN, "cyan": C.CYAN}
    kw = max((_dw(str(it.get("label", ""))) for it in items), default=0)
    n = len(items)
    # [2026-10-02 宽度] 横向铺开：每个指标占一格，宽终端下并排显示。
    # 原来一条一行，140 列终端下 8 个指标竖着排 8 行、右边全空。
    cells = []
    for i, it in enumerate(items):
        v = str(it.get("value", ""))
        u = it.get("unit", "")
        lbl = str(it.get("label", ""))
        role = it.get("color", "")
        if role in _ROLE_RGB:
            dot = K.fg(_ROLE_RGB[role])
        else:
            dot = K.fg(K.cmap("rainbow", i / max(1, n - 1)))
        cc = cmap.get(it.get("color", "info"), C.CYAN)
        txt = (f"{dot}*{C.RESET} {C.DIM}{lbl}{C.RESET} "
               f"{cc}{C.BOLD}{v}{C.RESET}{C.DIM}{u}{C.RESET}")
        cells.append((txt, _dw(f"* {lbl} {v}{u}")))
    cw = max(c[1] for c in cells) + 4
    cols = int(max(1, min(n, max(1, (_term_width() - 2) // cw))))
    if cols <= 1:
        return "\n".join("  " + c[0] for c in cells)
    # [2026-10-02 宽度] 格子宽度拉伸到均分，否则 2 个指标只占左边 28 列
    cw = max(cw, (_term_width() - 2) // cols)
    rows = [cells[i:i + cols] for i in range(0, len(cells), cols)]
    out = []
    for r in rows:
        buf = ""
        for j, (txt, w) in enumerate(r):
            buf += "  " + txt
            if j < len(r) - 1:
                buf += " " * max(2, cw - w)
        out.append(buf.rstrip())
    return "\n".join(out)


def _render_bar_chart(b):
    """{type:bar_chart, label, items:[{name,value,color}], width}"""
    items = b.get("items") or []
    label = b.get("label", "")
    if not items:
        return "(空)"
    try:
        vals = [float(i.get("value", 0)) for i in items]
    except Exception:
        return "(无效数据)"
    mx = max(vals) or 1
    namew = min(max(_dw(str(i.get("name", ""))) for i in items), 20)
    # [2026-10-02 宽度] 原来固定 30 列。改成按终端宽减去「名称 + 数值 + 缩进 + 余量」
    # 铺满，柱子能一眼看出量级差。
    maxw = int(b.get("width", max(20, _term_width() - namew - 20)))
    lines = []
    if label:
        lines.append(f"  {C.BOLD}{label}{C.RESET}")
    for i, it in enumerate(items):
        name = str(it.get("name", ""))
        val = vals[i]
        barw = max(1, int(round(val / mx * maxw))) if val > 0 else 0
        from . import color as K
        # 有色标用色标；有状态色用纯色；否则按值走 viridis
        if b.get("cmap"):
            bar = K.gradient_bar_cmap(barw, b["cmap"]) if barw else ""
        elif it.get("color"):
            bar = (K.fg(_ROLE_RGB.get(it["color"], (95, 198, 255)))
                   + "█" * barw + K.reset()) if barw else ""
        else:
            start = K.cmap("viridis", 0.15)
            end = K.cmap("viridis", max(0.15, val / mx if mx else 0))
            bar = K.gradient_bar(barw, start, end) if barw else ""
        lines.append(f"  {_pad(name, namew)} {bar} {_human_num(val)}")
    return "\n".join(lines)


_ROLE_RGB = {
    "ok": (110, 222, 138), "green": (110, 222, 138),
    "warn": (240, 180, 41), "yellow": (240, 180, 41),
    "error": (255, 92, 92), "red": (255, 92, 92),
    "info": (95, 198, 255), "cyan": (95, 198, 255),
    "purple": (199, 146, 234), "pink": (255, 120, 200),
}


def _render_card(b):
    """{type:card, title, body, footer}"""
    from . import color as K
    title = b.get("title", "")
    body = b.get("body", "")
    footer = b.get("footer", "")
    cc = K.fg(_ROLE_RGB.get(b.get("color", "info"), (95, 198, 255)))
    R = C.RESET or ""
    max_w = _term_width() - 4
    # 内容可能出现的最宽显示宽度
    content = []
    if title:
        content.append(title)
    content += str(body).split("\n")
    if footer:
        content.append(footer)
    body_w = max([_dw(str(x)) for x in content] + [10])
    # [2026-10-02 再调] 用户反馈「右边大片空白」——卡片之前只占一半宽，
    # 现在直接铺满整行，跟用户输入框一样宽。
    body_w = max_w - 4
    body_w = max(body_w, 12)
    inner = body_w + 2

    def _cell_rows(text, bold=False, dim=False):
        """按框宽折行，绝不截断。
        [2026-09-30 fix] 原来用 _truncate 会把长句切掉半截再加省略号，
        用户看到的总结块永远是残句。现在超出就折行。"""
        rows = []
        for para in str(text).split("\n"):
            for seg in (_wrap_display(para, body_w) or [""]):
                cell = _pad(seg, body_w)
                if bold:
                    cell = C.BOLD + cell + C.RESET
                elif dim:
                    cell = C.DIM + cell + C.RESET
                rows.append(f"  {cc}│{R} " + cell + f" {cc}│{R}")
        return rows

    out = [f"  {cc}╭{'─' * inner}╮{R}"]
    if title:
        out += _cell_rows(title, bold=True)
        out.append(f"  {cc}│{R} " + " " * body_w + f" {cc}│{R}")
    out += _cell_rows(body)
    if footer:
        out.append(f"  {cc}│{R} " + " " * body_w + f" {cc}│{R}")
        out += _cell_rows(footer, dim=True)
    out.append(f"  {cc}╰{'─' * inner}╯{R}")
    return "\n".join(out)


def _truncate(s, width):
    """按显示宽度截断，超出加省略号。"""
    if _dw(s) <= width:
        return s
    acc, w = "", 0
    for ch in s:
        cw = 2 if _dw(ch) == 2 else 1
        if w + cw > max(0, width - 1):
            break
        acc += ch
        w += cw
    return acc + "…"


def _render_quote_box(b):
    """{type:quote_box, text, source}"""
    text = b.get("text", "")
    source = b.get("source", "")
    lines = []
    for line in str(text).split("\n"):
        lines.append(f"  {C.CYAN}▌{C.RESET} {line}")
    if source:
        lines.append(f"  {C.CYAN}▌{C.RESET} {C.DIM}— {source}{C.RESET}")
    return "\n".join(lines)


def _render_section(b):
    """{type:section, title, subtitle}"""
    from . import color as K
    title = b.get("title", "")
    subtitle = b.get("subtitle", "")
    cmap_name = b.get("cmap") or "ocean"
    tw = _term_width() - 4
    inner = f" {title} "
    pad = max(0, tw - _dw(inner) - 2)
    left = pad // 2
    right = pad - left
    # [2026-10-16 修] 渐变条按段量化：原来每个「─」各发一次颜色且从不 reset
    # （实测 section 开色 103 / 闭色 3）。t 的区间与原式一一对应：
    # 左条 0.0..0.3、右条 0.7..1.0。
    lbar = K.gradient_bar_cmap(left, cmap_name, "─", 0.0, 0.3)
    rbar = K.gradient_bar_cmap(right, cmap_name, "─", 0.7, 1.0)
    title_c = K.fg(K.cmap(cmap_name, 0.5))
    line = (f"  {lbar}{C.BOLD}{title_c}{inner}{C.RESET}{rbar}{_HARD_RST}")
    if subtitle:
        return line + f"\n  {C.DIM}{subtitle}{C.RESET}"
    return line


def _render_log(b):
    """{type:log, lines:[{level,time,text}]}"""
    items = b.get("lines") or []
    if not items:
        return "(无日志)"
    cmap = {"DEBUG": C.DIM, "INFO": C.GREEN,
            "WARN": C.YELLOW, "ERROR": C.RED}
    out = []
    for l in items:
        lv = (l.get("level") or "INFO").upper()
        cc = cmap.get(lv, "")
        t = l.get("time", "")
        text = l.get("text", "")
        ts = f"{C.DIM}{t}{C.RESET} " if t else ""
        out.append(f"  {ts}{cc}[{lv}]{C.RESET} {text}")
    return "\n".join(out)


def _render_kv_grid(b):
    """{type:kv_grid, items:[{key,value}], cols:2}
    也兼容 pairs:{k:v} 和 items:["k=v","k"] 这种简写，避免 str.get 崩"""
    items = b.get("items") or []
    pairs = b.get("pairs")
    if pairs and not items:
        if isinstance(pairs, dict):
            items = [{"key": k, "value": v} for k, v in pairs.items()]
        elif isinstance(pairs, (list, tuple)):
            items = list(pairs)
    cols = int(b.get("cols", 2)) or 2
    if not items:
        return "(无)"
    norm = []
    for it in items:
        if isinstance(it, dict):
            norm.append((it.get("key", it.get("label", "")), it.get("value", it.get("text", ""))))
        elif isinstance(it, (list, tuple)):
            norm.append((it[0] if len(it) > 0 else "", it[1] if len(it) > 1 else ""))
        else:
            s = str(it)
            if "=" in s:
                k, _, v = s.partition("=")
                norm.append((k.strip(), v.strip()))
            else:
                norm.append(("", s))
    tw = _term_width() - 4
    colw = tw // cols
    rows = [norm[i:i + cols] for i in range(0, len(norm), cols)]
    out = []
    for r in rows:
        parts = []
        for k, v in r:
            parts.append(_pad(f"{C.DIM}{k}{C.RESET} {v}", colw))
        out.append("  " + " ".join(parts))
    return "\n".join(out)


# [2026-11-06 WP5] 原 `_render_block_v3` + 猴补丁已删除：columns/sparkline/
# stat_group/bar_chart/card/quote_box/section/log/kv_grid 统一登记到
# `BLOCK_RENDERERS`。渲染器函数本体未改动。


# ═══════════════════════════════════════════
# 正文着色：模型自己选颜色
# ═══════════════════════════════════════════
COLOR_MAP = {
    # 基础 8 色
    "default":  "",
    "white":    "\033[97m",
    "gray":     "\033[38;5;244m",
    "black":    "\033[30m",
    "red":      "\033[38;5;203m",
    "green":    "\033[38;5;114m",
    "yellow":   "\033[38;5;215m",
    "blue":     "\033[38;5;117m",
    "purple":   "\033[38;5;141m",
    "magenta":  "\033[38;5;213m",
    "pink":     "\033[38;5;213m",
    "cyan":     "\033[38;5;80m",
    "teal":     "\033[38;5;79m",
    "lime":     "\033[38;5;155m",
    "sky":      "\033[38;5;117m",
    "orange":   "\033[38;5;215m",
    "brown":    "\033[38;5;180m",
    "olive":    "\033[38;5;107m",
    "navy":     "\033[38;5;67m",
    "coral":    "\033[38;5;209m",
    "rose":     "\033[38;5;211m",
    "violet":   "\033[38;5;177m",
    "indigo":   "\033[38;5;105m",
    "gold":     "\033[38;5;220m",
    "silver":   "\033[38;5;250m",
    "dim":      "\033[2m",
    "bold":     "\033[1m",
    "italic":   "\033[3m",
    "underline":"\033[4m",
    "reverse":  "\033[7m",
}


def _color(text, name):
    """给文字上色。name 可以是上面 COLOR_MAP 里的任一，或 'bold+red' 组合。"""
    if not name:
        return str(text)
    parts = str(name).split("+")
    codes = []
    for p in parts:
        c = COLOR_MAP.get(p.strip().lower(), "")
        if c:
            codes.append(c)
    if not codes:
        return str(text)
    return "".join(codes) + str(text) + "\033[0m"




def _auto_color(text):
    """自动给 URL/路径/反引号内容上色。"""
    import re as _re
    # URL
    text = _re.sub(
        r"(https?://[^\s，。；、）)]+)",
        lambda m: "\033[38;5;117m" + m.group(1) + "\033[0m",
        text)
    # 反引号内容（代码/命令）
    text = _re.sub(
        r"`([^`\n]+)`",
        lambda m: "\033[38;5;215m" + m.group(1) + "\033[0m",
        text)
    # 文件路径
    text = _re.sub(
        r"(~/[\w/.\-]+|\b[\w/\-]+\.(py|js|md|json|toml|sh|txt|yaml|yml|html|css|db|log)\b)",
        lambda m: "\033[38;5;80m" + m.group(1) + "\033[0m",
        text)
    return text


def _render_colored(b):
    """{type:colored, text, color} —— 让模型自己选正文颜色。"""
    text = b.get("text", "")
    color = b.get("color", "default")
    if color == "default" or not color:
        text = _auto_color(text)
    return _color(text, color)


# [2026-11-06 WP5] 原 `_render_block_v4` + 猴补丁已删除：colored 登记到
# `BLOCK_RENDERERS`。渲染器函数本体未改动。


# ═══════════════════════════════════════════
# 代码块：行号 + 文件名 + 简单高亮
# ═══════════════════════════════════════════
def _simple_hl(line, lang):
    """极简高亮：整行注释灰。"""
    import re
    lang = (lang or "").lower()
    if lang in ("py", "python", "sh", "bash", "yaml", "yml", "toml"):
        m = re.match(r"^(\s*)(#.*)$", line)
        if m:
            return m.group(1) + "\033[38;5;244m" + m.group(2) + "\033[0m"
    if lang in ("js", "javascript", "ts", "typescript", "c", "cpp", "java"):
        m = re.match(r"^(\s*)(//.*)$", line)
        if m:
            return m.group(1) + "\033[38;5;244m" + m.group(2) + "\033[0m"
    return line


def _render_code_v2(b):
    text = b.get("text", "")
    lang = (b.get("lang") or "").lower()
    filename = b.get("filename", "")
    start_line = int(b.get("start_line", 1))

    lines = text.split("\n")
    n = len(lines)
    max_line = start_line + n - 1
    num_w = max(2, len(str(max_line)))

    try:
        cols = _term_width()
    except Exception:
        cols = 80

    header = filename or lang or ""
    box_w = min(cols - 4, 70)
    inner = box_w - 2

    if header:
        # ┌─ filename ─────────
        hlabel = f" {header} "
        # [2026-10-01 fix] 原来用 len(hlabel)，中文标签（如「示例」）
        # 实际占 4 列却只算 2 列，顶部横线会比上下框短一截。
        # [2026-10-01 fix] 两处修正：
        #   1) len(hlabel) -> _dw(hlabel)，中文标签宽度不再算少一半；
        #   2) -2 -> -1：顶线是 ┌─(2) + 标签 + ─*fill + ┐(1)，要等于
        #      inner + 2，fill 应为 inner - 标签宽 - 1。原来少减一格，
        #      顶线永远比底线短 1 列。
        fill = max(2, inner - _dw(hlabel) - 1)
        top = (f"\033[2m┌─\033[0m\033[2m{hlabel}\033[0m"
               f"\033[2m{'─' * fill}┐\033[0m")
    else:
        top = f"\033[2m┌{'─' * inner}┐\033[0m"

    bot = f"\033[2m└{'─' * inner}┘\033[0m"

    out = [top]
    # [2026-10-01] 真语法高亮：关键字/字符串/注释/数字/函数名分别着色。
    # 跨行状态（三引号、块注释）在整个代码块内共享，否则多行字符串会断色。
    _hl_state = {}
    _avail = max(8, inner - num_w - 3)
    for i, line in enumerate(lines, start_line):
        num = str(i).rjust(num_w)
        col_line = _code_hl.highlight_line(line, lang, "bright", _hl_state)
        # 超宽截断：必须走保留 ANSI 的 _cut_ansi。
        # 旧实现是先剥掉颜色再按列截，结果超宽行的高亮被整行削掉（一按
        # 宽度截就变回白字）——这是本次一并修掉的既有问题。
        if _dw(_plain(col_line)) > _avail:
            col_line = _cut_ansi(col_line, _avail)
        # [2026-10-01 fix] 原来这里只拼左侧的 │，行尾什么都不接，
        # 于是每一行内容都缺右边框，长内容还会顶出框外。现在右侧补足
        # 空格再接 │，整框宽度 = inner + 2，与上下横线严格对齐。
        _padw = max(0, _avail - _dw(_plain(col_line)))
        out.append(
            f"\033[2m│\033[0m "
            f"\033[2m{num}\033[0m  "
            f"{col_line}{' ' * _padw}"
            f"\033[2m│\033[0m"
        )
    out.append(bot)
    return "\n".join(out)


# [2026-11-06 WP5] 原「code 猴补丁」已删除：code 直接登记为
# `BLOCK_RENDERERS["code"] = _render_code_v2`，不再包一层 render_block。


# ═══════════════════════════════════════════
# 内容质量块
# ═══════════════════════════════════════════
def _render_next_steps(b):
    """{type:next_steps, items:['看温度','看存储']}"""
    items = b.get("items") or []
    title = b.get("title", "可以继续")
    if not items:
        return ""
    out = [f"  {C.DIM}{title}：{C.RESET}"]
    for it in items:
        if isinstance(it, dict):
            text = it.get("text", "")
            hint = it.get("hint", "")
        else:
            text = str(it)
            hint = ""
        line = f"    {C.CYAN}·{C.RESET} {text}"
        if hint:
            line += f" {C.DIM}({hint}){C.RESET}"
        out.append(line)
    return "\n".join(out)


def _render_refs(b):
    """{type:refs, items:[{n:1, text:'...', url:'...'} 或 {n:2, text:'...', path:'...'}]}"""
    items = b.get("items") or []
    if not items:
        return ""
    out = [f"  {C.DIM}来源：{C.RESET}"]
    for it in items:
        # [2026-09-29 fix3] 出处编号缺失时原来显示 ?，统一给个占位
        n = it.get("n") or "-"
        text = it.get("text", "")
        url = it.get("url", "")
        path = it.get("path", "")
        line = f"    {C.DIM}[{n}]{C.RESET} {text}"
        if url:
            line += f"  {C.BLUE2}{url}{C.RESET}"
        elif path:
            line += f"  {C.CYAN}{path}{C.RESET}"
        out.append(line)
    return "\n".join(out)


def _render_uncertain(b):
    """{type:uncertain, text, reason}"""
    text = b.get("text", "")
    reason = b.get("reason", "")
    out = [f"  {C.ORANGE}? {text}{C.RESET}"]
    if reason:
        out.append(f"    {C.DIM}不确定原因：{reason}{C.RESET}")
    return "\n".join(out)


# [2026-11-06 WP5] 原 `_render_block_v5` + 猴补丁已删除：next_steps/refs/
# uncertain 统一登记到 `BLOCK_RENDERERS`；入口守卫（非 dict/未知类型/
# 异常隔离/空渲染/宽度兜底）集中到文件末尾唯一的 `render_block`。


_EMPTY_OK = {"spacer", "text", "quote", "colored", "note", "hr"}

# [2026-11-06 WP5] `_render_base` 负责的基础类型（原 v1 分支原样保留）。
# 扩展/图形化类型走 `BLOCK_RENDERERS`；两边合起来必须覆盖 KNOWN_TYPES，
# 由 tests/render_golden_test.py 的完整性断言钉住，防止新增类型漏登记。
BASE_TYPES = {
    "title", "subtitle", "text", "success", "warn", "error", "note",
    "quote", "list", "numbered", "kv", "hr", "spacer",
}

# 全部合法块类型（白名单）。不在此列的块一律判为未知，
# 避免被中间层用 text 字段静默降级渲染。
KNOWN_TYPES = {
    # 基础
    "title", "subtitle", "text", "note", "quote", "hr", "spacer",
    "success", "warn", "error", "colored", "code",
    # 列表与键值
    "list", "numbered", "kv", "kv_grid", "table", "data_table",
    "tree", "section", "card", "callout", "columns", "quote_box",
    # 进度与数值
    "progress", "steps", "metric", "stat_group", "sparkline", "bar_chart",
    # 对比与状态
    "compare", "diff", "badges", "timeline", "log",
    # 图形化
    "donut", "ring", "gauge", "line_chart", "heatmap", "gantt",
    "stacked_bar", "panel_grid", "icon_list", "banner", "box",
    # 特殊
    "next_steps", "refs", "uncertain",
}


# ═══════════════════════════════════════════
# 单一分发表（WP5）
# ═══════════════════════════════════════════
# [2026-11-06 WP5] 此前是 6 层猴补丁：v2 → v3 → v4 → code → v5 → rich_advanced，
# 每层重定义一次 `render_block`，靠「渲染器返回 None 就回退上一层」串联。层数越多，
# 「某个类型由谁渲染、异常在哪层被吞」越难静态回答；新增一块还要在文件末尾再包一层。
# 现在收敛为一张表：类型 -> 渲染器，分发只发生一次。
#
# 行为约定（必须与重构前逐字节一致，由 scripts/gen_render_golden.py 的 499 组
# 基线钉住）：
#   · 表中渲染器返回 None：回退 `_render_base` 的兜底链（旧链行为）；
#   · 未知类型先判 `KNOWN_TYPES`（旧 v5 的位置）；
#   · 渲染异常只降级当前块，不打断整段（旧 v5 的 try）；
#   · 空渲染告警按 `_EMPTY_OK` 豁免（旧 v5）；
#   · 所有结果最后过 `_safety_wrap`（旧 v5 / rich_advanced 各有一道）。
BLOCK_RENDERERS = {
    # 原 v2 层
    "table": _render_table,
    "data_table": _render_table,   # [2026-09-30] 与 table 同结构，共用渲染器
    "tree": _render_tree,
    "progress": _render_progress,
    "metric": _render_metric,
    "timeline": _render_timeline,
    "steps": _render_steps,
    "badges": _render_badges,
    "compare": _render_compare,
    "diff": _render_diff,
    "callout": _render_callout,
    # 原 v3 层
    "columns": _render_columns,
    "sparkline": _render_sparkline,
    "stat_group": _render_stat_group,
    "bar_chart": _render_bar_chart,
    "card": _render_card,
    "quote_box": _render_quote_box,
    "section": _render_section,
    "log": _render_log,
    "kv_grid": _render_kv_grid,
    # 原 v4 层
    "colored": _render_colored,
    # 原「code 猴补丁」
    "code": _render_code_v2,
    # 原 v5 层
    "next_steps": _render_next_steps,
    "refs": _render_refs,
    "uncertain": _render_uncertain,
}

# 高级图形层（rich_advanced）由 install() 注册到同一张表。它历史上是最外层
# 猴补丁：异常文案与「空渲染」语义和核心层不同，且先于 KNOWN_TYPES 判断；
# 为不改输出字节，这里用 `_EXTERNAL_TYPES` 标记这些条目，分发时走对应分支。
_EXTERNAL_TYPES = set()


def register_external_renderer(block_type, fn):
    """把 rich_advanced 的图形化块渲染器登记进同一张分发表。"""
    BLOCK_RENDERERS[block_type] = fn
    _EXTERNAL_TYPES.add(block_type)


def render_block(block):
    if not isinstance(block, dict):
        return f"{C.YELLOW}[!!] 无效块（不是字典）：{block!r}{C.RESET}"
    t = block.get("type", "text")
    fn = BLOCK_RENDERERS.get(t)

    # 高级图形层：注册函数内部已捕获异常并给出固定文案（旧
    # rich_advanced.dispatch）；历史语义是「先于 KNOWN_TYPES、不做空渲染告警」。
    if t in _EXTERNAL_TYPES and fn is not None:
        r = fn(block)
        if r is not None:
            try:
                r = _safety_wrap(r, _term_width())
            except Exception as _e:
                _qnote(_e, "cli/rich.py:render_block:ext")
            return r
        # 与旧链一致：高级层返回 None 时交回核心兜底，不二次调用它
        fn = None

    if t not in KNOWN_TYPES:
        return (f"{C.YELLOW}[!!] 未知块类型: {t}{C.RESET}\n"
                f"{C.DIM}   可用类型见 styled_output 文档；"
                f"请改用合法块，勿用占位符。{C.RESET}")
    # [2026-10-18 修·单块崩拖垮整段] 各块渲染器对"字段形状不对"并不都健壮
    # （实测：columns 收到 int、compare 收到 str 就抛 TypeError/AttributeError），
    # 而这里是唯一分发点 —— 不隔离的话**一个坏块会把整段富文本输出打断**，
    # 模型/用户看到的是整轮失败。现在单块失败只降级成一行可见错误，其余块照常。
    try:
        r = fn(block) if fn is not None else None
        if r is None:
            r = _render_base(block)
    except Exception as _e_be:                                    # noqa: BLE001
        _qnote(_e_be, "cli/rich.py:render_block:%s" % t)
        return (f"{C.YELLOW}[!!] 块渲染失败（{t}）：{type(_e_be).__name__}: "
                f"{str(_e_be)[:120]}{C.RESET}\n"
                f"{C.DIM}   该块已跳过，其余内容不受影响；"
                f"字段形状见 styled_output 文档。{C.RESET}")
    if r is None:
        r = ""
    if not str(r).strip() and t not in _EMPTY_OK:
        return (f"{C.YELLOW}[!!] 块类型 {t} 渲染为空"
                f"（可能字段缺失）{C.RESET}")
    # [2026-09-30] 统一宽度兜底：任何块都不许把整行顶出终端。
    # 各块自己该折的已经折了，这里只是最后一道保险，防止漏网。
    try:
        r = _safety_wrap(r, _term_width())
    except Exception as _e:
        # 兜底失败就原样输出：宁可偶尔超宽，也不能把渲染搞崩
        _qnote(_e, "cli/rich.py:render_block")
    return r


# ═══════════════════════════════════════════
# 高级图形化渲染层（donut/gauge/line_chart/heatmap/gantt/stacked_bar/panel_grid/icon_list/banner/box）
# ═══════════════════════════════════════════
try:
    from . import rich_advanced as _rich_advanced
    _rich_advanced.install()
except Exception as _e:
    import os as _os
    if _os.environ.get("XLLY_DEBUG"):
        print(f"[rich] 高级渲染层加载失败: {_e}")

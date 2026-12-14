"""显示宽度、截断与硬折行（原 ``cli/ui_spec.py`` 第七节，R136.96 下沉）。

**本模块的唯一分工规则（改任何函数前先读这一句）**：
``split_visible`` / ``trunc`` 是**面板切片**，契约是宽度——每段 ``dw <= w``，
单簇放不下就给宽度 1 的 ``?``，宁可丢字形也不让某一行比邻行宽。
``split_at`` 与 ``tui_text._wrap_plain`` 是**内容交付**，契约是守恒——
前缀 + 剩余、各段拼起来必须等于原文可见字符，放不下的整簇留在剩余里/独占
一行，允许宽 1 簇。两者不可互相借用参数：占位符规则一旦漏进 ``split_at``，
覆盖层按列切行就会静默吃掉用户屏幕上的字（2026-11-10 的真实回归）。

零宽判定继续复用 ``cli/widths.py`` 的序列边界状态机；本模块不反向
import ``ui_spec``。``cli/ui_spec.py`` 原样重导出下列符号。
"""
from __future__ import annotations

from .widths import cluster_end, plain, tokens  # noqa: F401
from .ui_glyph import _RST, glyph  # noqa: F401

#: 单簇宽过整行时的占位符：宽度 1、纯 ASCII（GBK 老终端也画得出）。
#: 不用 ``…``（那是「被截断」的语义）也不用 ``▯``（GBK 下是方框乱码）。
_WIDE_PLACEHOLDER = "?"


def _units(text):
    """``tokens`` 流 -> ``([(簇文本, 该簇的原始 token 切片)], 尾随转义 token)``。

    簇边界**只**来自 ``widths.cluster_end``，本模块不内联第二份簇规则。
    ANSI 不是可见字符，切片保持原顺序：调用方整段输出即可保证「除换行外
    一个字节不丢」，颜色码也不会被挪到它不该在的位置。
    """
    toks = list(tokens(text))
    vis = [(k, tok) for k, (is_esc, tok) in enumerate(toks) if not is_esc]
    chars = "".join(tok for _k, tok in vis)
    units = []
    i = 0
    while i < len(chars):
        j = cluster_end(chars, i)
        start = vis[i - 1][0] + 1 if i else 0
        units.append((chars[i:j], toks[start:vis[j - 1][0] + 1]))
        i = j
    tail = toks[vis[-1][0] + 1:] if vis else toks
    return units, tail

def is_gfx_marker(tok):
    """是否是帧内图形哨兵（SGR 私有参数，布局阶段零宽、出口前展开）。

    哨兵本身是合法 SGR（``ESC [ 91 ; <crc> m``），因此能穿过帧出口白名单；
    这里单独识别，避免 ``split_visible`` 把它当成「颜色状态」复制到续行。
    """
    return tok.startswith("\x1b[91;") and tok.endswith("m")


def has_gfx_marker(text):
    """整行里是否含图形哨兵（用于「纯空白行不得丢弃」的判定）。"""
    return "\x1b[91;" in str(text)

def dw(text):
    """显示宽度（ANSI 不计列，CJK 算 2 列）。"""
    from . import widths as _widths
    return _widths.dw(plain(text))


def cw(ch):
    from . import widths as _widths
    return _widths.cw(ch)


def pad(text, width, align="left"):
    gap = max(0, int(width) - dw(text))
    if align == "right":
        return " " * gap + str(text)
    if align == "center":
        left = gap // 2
        return " " * left + str(text) + " " * (gap - left)
    return str(text) + " " * gap


def trunc(text, width, ellipsis=None):
    """按显示宽度截断（保留 ANSI），超宽时补省略号。

    [2026-11-10 修·按码点切劈簇] 原来逐 ``tokens`` 累加，而非转义 token 是
    **单个字符**（``widths.tokens`` 的旧契约），于是 ``🇨🇳`` 被切成 ``🇨``+``🇳``、
    ``❤️``（基字 + VS16）被剥掉 VS16：``trunc('❤️❤️', 3)`` 曾返回宽度 5 的串。
    现在按 ``widths.cluster_end`` 的簇边界前进、按 ``widths.dw`` 量宽，
    恒等式 ``dw(trunc(s, w)) <= w`` 由结构保证；`widths.tokens` 契约未改。

    判据 ``use_ell = width >= ell_w``：省略号恰好占满整宽时内容预算为 0，
    只留省略号——既表示「有内容被截断」，又不超宽。
    """
    width = int(width)
    if width <= 0:
        return ""
    text = str(text)
    if dw(text) <= width:
        return text
    ell = glyph("ellipsis") if ellipsis is None else ellipsis
    # 宽度连省略号都放不下（width < dw(ell)）时不补省略号，否则会溢出。
    ell_w = dw(ell)
    use_ell = width >= ell_w
    target = width - ell_w if use_ell else width
    units, _tail = _units(text)
    out, acc, had_esc = [], 0, False
    for cluster, toks in units:
        c = dw(cluster)
        if acc + c > target:
            # 一个可见簇都放不下（典型：width 恰好等于省略号宽、内容是 CJK）：
            # 仍带上首簇的前导 SGR，让省略号保持原文颜色，而不是掉成默认色。
            if use_ell and not out:
                for is_esc, tok in toks:
                    if is_esc:
                        had_esc = True
                        out.append(tok)
            break
        for is_esc, tok in toks:
            if is_esc:
                had_esc = True
            out.append(tok)
        acc += c
    return ("".join(out) + ell if use_ell else "".join(out)) + (_RST if had_esc else "")


def _split_segments(text, width, placeholder=True):
    """``split_visible`` 的实现体；``placeholder=False`` 供 ``split_at`` 用。

    两种模式只在「单簇宽于 width」时有差别：
      · ``placeholder=True``（面板切片）：换成宽度 1 的 ``?``，守 ``dw<=width``；
      · ``placeholder=False``（覆盖层切行）：整簇保留、独占一段——调用方要的是
        **内容守恒**（前缀 + 剩余 = 原文），换成占位符会静默吃掉用户屏幕上的字。
    """
    width = max(1, int(width))
    text = str(text)
    if dw(text) <= width:
        return [text]
    units, tail = _units(text)
    # [2026-11-08 修·续行丢背景] `active` 按「自上次 reset 起的所有片段」累计：
    # 聚焦/悬停把背景单独发一段（先 `48;5;n` 再原来的前景段），续行只补回
    # 前景、背景被吞，选中底色在折行/覆盖层里消失。
    segs, cur, curw, active, seg_esc = [], [], 0, [], False
    for cluster, toks in units:
        if cluster == "\n":
            if seg_esc:
                cur.append(_RST)
            segs.append("".join(cur))
            cur, curw, seg_esc = (list(active), 0, bool(active))
            continue
        c = dw(cluster)
        wide_solo = c > width and not placeholder
        if c > width and placeholder:
            cluster, toks = _WIDE_PLACEHOLDER, [(False, _WIDE_PLACEHOLDER)]
            c = dw(cluster)
        if curw + c > width and curw > 0:
            if seg_esc:
                cur.append(_RST)
            segs.append("".join(cur))
            cur, curw, seg_esc = (list(active), 0, bool(active))
        for is_esc, tok in toks:
            if is_esc:
                # [2026-11-09 R136.67] 图形哨兵虽是 SGR 形态，但不是颜色状态：
                # 折行时不能复制到续行（复制了会在下一行重复展开整幅图）。
                if tok.endswith("m") and not is_gfx_marker(tok):
                    if tok in (_RST, "\x1b[m"):
                        active = []
                    else:
                        active.append(tok)
                cur.append(tok)
                seg_esc = True
        cur.append(cluster)
        curw += c
        if wide_solo:
            if seg_esc:
                cur.append(_RST)
            segs.append("".join(cur))
            cur, curw, seg_esc = (list(active), 0, bool(active))
    for is_esc, tok in tail:
        if is_esc and tok.endswith("m") and not is_gfx_marker(tok):
            if tok in (_RST, "\x1b[m"):
                active = []
            else:
                active.append(tok)
        cur.append(tok)
        seg_esc = True
    if cur:
        if seg_esc:
            cur.append(_RST)
        segs.append("".join(cur))
    return segs or [""]



def split_visible(text, width):
    """按**可见宽度**硬折行（ANSI 安全，不丢字符）。

    [2026-11-10 修·按码点切劈簇] 切点钉在字素簇边界（``widths.cluster_end``），
    不再逐 token 前进。``🇨🇳`` 是 1 簇 2 列，按单字符累加会在 1 列的行宽下
    把它劈成两个落单的区域指示符——终端把落单的那个按 2 列画，该行比同表
    其它行多 1 列，表格右框线随之错开一格（用户可见的「框线错位」）。
    单簇本身宽于 ``width``（1 列槽位里的国旗/宽字）时给**宽度 1 的 ASCII
    占位符** ``?``：整簇画不出来的位置，宁可显示一个「装不下」的记号，也
    不能溢出——溢出的那一行比同表其它行宽，右框线就右移一格。这条与
    ``trunc`` 对齐：两个函数的每一段/返回值都守 ``dw <= width``。

    与 md_fix 的「软断行」不同：这里不做标点/词边界判断，用于代码块这种
    一个字符都不能重排的场景。续行会继承上一段末尾仍在生效的 SGR 颜色。
    """
    return _split_segments(text, width, placeholder=True)


def split_at(text, width):
    """按可见宽度分成 (前缀, 剩余)。

    两个分支的行为不同，调用方需要按分支理解：
      * 放得下（不需要分割）：**原样返回** (text, "")，含换行符与 ANSI，
        是恒等性质；
      * 需要分割：走 split_visible 的硬断点语义，换行符与行宽共同作为段
        边界——换行符本身会被消费掉，剩余部分带上续行颜色前缀（可见字符
        不丢，但不是字节原样）。

    [2026-11-10] 与 ``split_visible`` 的唯一差别：单簇宽于 ``width`` 时
    **整簇留在剩余里**，不换成 ``?``。本函数的前缀 + 剩余必须拼回原文的
    可见字符（覆盖层要按列切行，不能在切点静默吃掉用户屏幕上的字）；
    ``split_visible`` 守的是每段宽度。这一条写进 docstring，因为它正是
    「前缀明明只有 1 列、剩余却少了 4 个字」那类回归的来源。

    **推进保证（循环消费方依赖这一条）**：``width >= 1`` 且 ``text`` 非空时，
    返回满足「前缀非空」或「剩余是原文的严格后缀」。空前缀只可能来自段首
    换行被消费（剩余必变短），其余情况至少吐出一个整簇；因此
    ``while rest: head, rest = split_at(rest, w)`` 必然终止，步数 <= 可见
    字符簇数。单簇比 ``width`` 宽时**允许前缀溢出至多 1 簇**——这里的优先级
    是「推进/不丢字」高于「列宽精确」，与 ``split_visible`` 相反。

    ``width <= 0``：按 **1 列**处理（与 ``split_visible`` 的下限一致），
    **不返回「空前缀 + 全文」**——那等于让循环消费方原地打转。若调用方确实
    需要「一列都不取」，应自己判断 ``width <= 0`` 后直接不调用本函数。
    """
    text = str(text)
    w = max(1, int(width))
    parts = _split_segments(text, w, placeholder=False)
    if not parts:
        return "", ""
    return parts[0], "".join(parts[1:])


def visible(text):
    """可见字符数（不是显示宽度）。"""
    return len(plain(text))

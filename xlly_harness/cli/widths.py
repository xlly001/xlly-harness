"""显示宽度计算 · 单一事实源。

[2026-10-02 新增] 此前项目里有 9 套各自实现的宽度计算（rich / render /
md_fix / wui.renderer / logo / statusbar / tui_input / banner / tui_menu），
差异还在细节里：有的跳 ANSI 有的不跳，tui_menu 用的还是
`ord(c) > 0x2E80` 那套土办法。后果是同一个 bug 要改九处——本会话修
「宽度算错导致边框参差」时，就只改到了其中三套。

本模块提供唯一实现，其余模块一律委托过来。

宽度规则（与主流终端一致）：
  · 组合字符（音标、变音符）       -> 0 列
  · east_asian_width 为 W / F      -> 2 列（CJK 汉字、全角标点）
  · 其余（含 A 类歧义字符）        -> 1 列
  · ANSI 转义序列                  -> 0 列（不参与显示宽度）
  · emoji 字素簇（ZWJ 连写、肤色修饰符、VS15/VS16、键帽、区域指示符对、
    标签字符）按**整簇**计量，不再逐码点相加（[2026-11-10] 见 ``dw``）

已知差异登记（[2026-11-10] 委托化后显形 · 勿当 bug 修）
--------------------------------------------------------
各模块自算簇宽时，以下两类输入被本地特判掩盖；``cluster_width`` 全面委托
``dw()`` 之后才会显形。这里登记的是**有意口径差**，不是待修缺陷：

  · 孤立 ZWSP（U+200B）：``dw`` 为 1。旧 composer 把 U+200B–U+200F 一律当
    零宽 → 0。``dw`` 只把**组合附标**归零，格式符按「非 W/F ⇒ 1」。
  · 分解谚文（NFD = U+1112 + U+1161 + U+11AB）：``dw`` 逐码点累加 2+1+1 = 4；
    同一字的预组合形式（NFC = U+D55C）为 2。旧 composer 取簇内 ``max()`` → 2。

改这两条等于再开一个事实源。若确需改变，先改本登记、再改实现，
禁止只在调用方打补丁。

**调用方核查（[2026-11-10] 实查，不是推断）**：

  · 拿 ``dw()`` 结果跟硬编码 ``2`` 比较的调用方：**没有针对谚文 NFD 的**。
    `tests/render_width_test.py:125` 的 ``== 2`` 判的是 ZWJ 家庭簇（emoji），
    `tests/cli_ui_spec_test.py:177` 的 ``== 2`` 判的是汉字，两者都不经过
    NFD 路径；`tests/width_single_source_test.py::t_corpus` 的语料项
    「分解谚文（NFD）」与「孤立 ZWSP」期望值已是 **4 / 1**，与委托后的
    ``dw`` 一致。
  · 列宽缓存/快照里存旧值 ``2`` 的：**没有**。全仓搜 ``U+1100–U+11FF`` 只命中
    本文件与上述语料；`tui_render_snapshot.py` 存的是整帧字节，不含韩文分解形
    场景。故委托不会让既有快照变红。
  · 语料里出现的「旧 composer max() = 2」是**注释文本**，不是断言值——
    它记录的是旧实现读数，不参与比较。
"""
from __future__ import annotations

import re
import unicodedata
from ..quiet import note as _qnote

# ═══════════════════════════════════════════════════════
# 序列边界解析器（[2026-11-09 R136.67] 零宽事实源）
# ═══════════════════════════════════════════════════════
# 旧实现只在 ``sw()`` 里用一条 ``ESC [ ...`` 正则：APC（Kitty `ESC _ G`）、
# OSC 1337（iTerm2 inline image）、DCS（Sixel `ESC P`）被当成**可见字符**。
# 图形块进帧后，换行/裁剪会把序列拦腰切断，终端把后半截当文字打印。
# 这里改成逐字符状态机（不用正则猜边界），宽度、折行、裁剪、命中矩形、
# 复制文本五处统一经 ``plain`` / ``tokens`` / ``match_seq`` 走同一套判定。
#
# 终止规则（ECMA-48）：CSI 认 0x40-0x7E 终结符；OSC 认 BEL 或 ST；
# APC/DCS/PM/SOS 只认 ST。未终止的串式序列整段吃到行尾——宁可整段丢弃，
# 也不把半截序列当文字漏进帧里。

#: 8 位 C1 引子（部分终端/日志回放里会见到）。
_C1_CSI = 0x9B
_C1_OSC = 0x9D
_C1_ST = 0x9C
_C1_STRING = (0x90, 0x98, 0x9E, 0x9F)   # DCS / SOS / PM / APC


def _csi_end(s, k):
    """从参数首字节 ``k`` 起找到 CSI 终止字节；未终止返回 ``len(s)``。"""
    n = len(s)
    while k < n:
        o = ord(s[k])
        if 0x40 <= o <= 0x7E:          # 终止字节
            return k + 1
        if 0x20 <= o <= 0x3F:          # 参数字节 / 中间字节
            k += 1
            continue
        return k or 1                  # 非法字节：序列到此为止（保证前进）
    return n


def _string_end(s, k, bel_ok):
    """从数据首字节 ``k`` 起找到 ST（OSC 额外认 BEL）；未终止返回 ``len(s)``。"""
    n = len(s)
    while k < n:
        ch = s[k]
        if bel_ok and ch == "\x07":
            return k + 1
        if ch == "\x1b" and k + 1 < n and s[k + 1] == "\\":
            return k + 2
        if ord(ch) == _C1_ST:
            return k + 1
        k += 1
    return n


def seq_end(text, i):
    """若 ``text[i:]`` 以零宽转义序列开头，返回序列结束下标；否则 ``None``。

    这是全仓库唯一的「序列边界」判定；任何需要跳过 ANSI 的地方都必须用它
    （或 ``match_seq``），禁止再各写一条正则。
    """
    n = len(text)
    if i < 0 or i >= n:
        return None
    ch = text[i]
    if ch == "\x1b":
        j = i + 1
        if j >= n:                     # 行尾孤立 ESC：整段吃掉（零宽、不留残码）
            return n
        nxt = text[j]
        if nxt == "[":
            return _csi_end(text, j + 1)
        if nxt == "]":
            return _string_end(text, j + 1, True)
        if nxt in "_^PX":              # APC / PM / DCS / SOS
            return _string_end(text, j + 1, False)
        # 两字节 / 带中间字节的 ESC 序列（ESC ( B、ESC # 8 等）
        k = j
        while k < n and 0x20 <= ord(text[k]) <= 0x2F:
            k += 1
        return k + 1 if k < n else n
    o = ord(ch)
    if o == _C1_CSI:
        return _csi_end(text, i + 1)
    if o == _C1_OSC:
        return _string_end(text, i + 1, True)
    if o in _C1_STRING:
        return _string_end(text, i + 1, False)
    if o == _C1_ST:
        return i + 1
    return None


def match_seq(text, i):
    """返回 ``text[i:]`` 开头的完整零宽序列（不匹配返回 ``None``）。"""
    end = seq_end(text, i)
    return None if end is None else text[i:end]


def _has_c1(s):
    """是否含可能引入序列的 C1 字节（快速路径用）。"""
    for ch in s:
        o = ord(ch)
        if o in (0x90, 0x98, 0x9B, 0x9C, 0x9D, 0x9E, 0x9F):
            return True
    return False


def plain(text):
    """去掉所有零宽转义序列（CSI/OSC/APC/DCS/PM/SOS），用于量宽度 / 复制 / 比对。"""
    if not text:
        return ""
    s = str(text)
    if "\x1b" not in s and not _has_c1(s):
        return s
    out = []
    i, n = 0, len(s)
    while i < n:
        end = seq_end(s, i)
        if end is not None:
            i = end
            continue
        out.append(s[i])
        i += 1
    return "".join(out)


def tokens(text):
    """把字符串切成 ``(是否转义, token)``，供 ANSI 感知的折行使用。

    非转义 token 仍是**单个字符**（保持旧契约）；转义 token 是完整序列
    （可能是多字节的 APC/DCS 载荷），宽度一律按 0 计。
    """
    s = str(text)
    out = []
    i, n = 0, len(s)
    while i < n:
        end = seq_end(s, i)
        if end is not None and end > i:
            out.append((True, s[i:end]))
            i = end
            continue
        out.append((False, s[i]))
        i += 1
    return out


# east_asian_width 返回 W(宽) / F(全角) 时按 2 列计
_WIDE = ("W", "F")


def sw(s) -> str:
    """去掉零宽转义序列（CSI / OSC / APC / DCS / PM / SOS）。量宽度前必须先过这一步。"""
    return plain(s)


# ═══════════════════════════════════════════════════════
# 字素簇边界（[2026-11-10] dw 从「逐码点」升级为「逐簇」）
# ═══════════════════════════════════════════════════════
# 老实现按码点累加：ZWJ 家庭 emoji 得 11 列（终端实际 2 列）、
# 肤色 emoji 得 4 列（实际 2 列）。这里只补「簇边界」，不引入第二套宽度表：
# 簇内宽度仍由**首个基字符**的 east_asian_width 决定。
_ZWJ = 0x200D                  # 零宽连写符（连接 emoji 序列）
_VS15 = 0xFE0E                 # 文本型变体选择符
_VS16 = 0xFE0F                 # emoji 型变体选择符
_KEYCAP = 0x20E3               # 组合用键帽（其 ccc 为 0，不经 combining 分支）


def _is_ri(o: int) -> bool:
    """区域指示符：连续两个组成一面国旗（一个簇）。"""
    return 0x1F1E6 <= o <= 0x1F1FF


def _is_skin(o: int) -> bool:
    """emoji 肤色修饰符（Fitzpatrick type-1-2 ~ type-6）。"""
    return 0x1F3FB <= o <= 0x1F3FF


def _is_tag(o: int) -> bool:
    """标签字符（子区域旗帜等 tag 序列的尾部，零宽）。"""
    return 0xE0020 <= o <= 0xE007F


def _base_width(c: str) -> int:
    """单个基字符宽度：W/F 计 2，其余计 1（tab / 控制字符仍按 1 列，沿用旧约定）。"""
    return 2 if unicodedata.east_asian_width(c) in _WIDE else 1


#: 会改变「簇边界」的码点集合。整串里一个都不含时，走旧的逐码点快路径——
#: 这条快路径与修复前逐字一致，保证 ASCII/中文正文的宽度开销不因 emoji 修复而变慢。
_CLUSTER_RE = re.compile(
    "[\u200d\ufe0e\ufe0f\u20e3\U0001F1E6-\U0001F1FF"
    "\U0001F3FB-\U0001F3FF\U000E0020-\U000E007F]"
)


def _dw_plain(text: str) -> int:
    """无簇边界码点时的快路径：逐码点累加（与修复前实现逐字一致）。"""
    w = 0
    for c in text:
        if unicodedata.combining(c):
            continue
        w += 2 if unicodedata.east_asian_width(c) in _WIDE else 1
    return w


def dw(s) -> int:
    """字符串的终端显示宽度（按**字素簇**计量，不再逐码点相加）。

    簇规则（其余码点仍走基字符规则：W/F 计 2，否则 1）：
      · 簇内附加符：组合字符 / VS15 / VS16 / 键帽 / 标签字符 -> 0 列；
      · ZWJ 之后的基字符并入前一簇 -> 0 列（👩‍👩‍👧‍👦 整簇 2 列）；
      · VS16 把所在簇升到 2 列（❤️ = 2；不带 VS16 的 ❤ 仍为 1 列，文本型）；
      · 键帽把所在簇升到 2 列（1⃣ 与 1️⃣ 都是 2 列）；
      · 肤色修饰符仅在其前一个基字符已是 2 列时并入，否则按独立字符计；
      · 区域指示符每 2 个计 2 列，落单的 1 个计 1 列（🇨🇳 = 2，🇨 = 1）。
    """
    text = sw(s)
    if _CLUSTER_RE.search(text) is None:
        return _dw_plain(text)          # 无 emoji 簇边界：走旧快路径
    w = 0
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        o = ord(c)
        if o == _ZWJ:
            i += 1                      # 孤立 ZWJ：零宽
            continue
        if o in (_VS15, _VS16) or o == _KEYCAP or _is_tag(o) \
                or unicodedata.combining(c):
            i += 1                      # 孤立附加符：零宽
            continue
        if _is_ri(o):
            run = 0
            while i < n and _is_ri(ord(text[i])):
                run += 1
                i += 1
            w += 2 * (run // 2) + run % 2
            continue
        cur = _base_width(c)
        i += 1
        joined = False                  # 上一个附加符是 ZWJ -> 下一个基字符并入
        while i < n:
            d = text[i]
            od = ord(d)
            if od == _ZWJ:
                joined = True
                i += 1
                continue
            if od == _VS16 or od == _KEYCAP:
                if cur < 2:
                    cur = 2
                i += 1
                continue
            if od == _VS15 or unicodedata.combining(d) or _is_tag(od):
                i += 1
                continue
            if _is_skin(od) and cur >= 2:
                i += 1                  # 肤色修饰符并入前一个宽基字符
                continue
            if joined:
                joined = False          # ZWJ 后的基字符并入本簇
                i += 1
                continue
            break
        w += cur
    return w


def cw(ch) -> int:
    """单字符显示宽度。"""
    return dw(ch)


def cluster_end(text, i: int) -> int:
    """``text[i]`` 所在字素簇的结束下标（独占）。

    这是**切点**的唯一事实源：``dw`` 负责量宽，这里只负责「哪里可以下刀」。
    逐码点切分会在 ``❤️``（基字符 + VS16）、``🇨🇳``（一对区域指示符）这类
    「前缀比整簇窄」的序列中间停下，终端把两截各画一次，两行都少列——
    表格里表现为右框线错开。

    簇规则与 ``dw`` 一致：组合符 / VS15 / VS16 / 键帽 / 标签字符 / 肤色
    修饰符并入前一簇；ZWJ 之后的基字符并入前一簇；区域指示符成对成簇。
    """
    s = str(text)
    n = len(s)
    if i < 0:
        i = 0
    if i >= n:
        return n
    if _is_ri(ord(s[i])):
        run = 0
        k = i
        while k < n and _is_ri(ord(s[k])):
            run += 1
            k += 1
        return i + 2 if run >= 2 else i + 1
    j = i + 1
    joined = ord(s[i]) == _ZWJ
    while j < n:
        d = s[j]
        od = ord(d)
        if joined or od in (_ZWJ, _VS15, _VS16, _KEYCAP) \
                or unicodedata.combining(d) or _is_tag(od) or _is_skin(od):
            joined = od == _ZWJ
            j += 1
            continue
        break
    return j


def trunc(s, width, ellipsis="…") -> str:
    """按显示宽度截断，超宽时末尾留一个省略标记。

    切点钉在 ``cluster_end`` 的簇边界上，不会把一簇劈成两截；省略标记本身
    放不进 ``width`` 时不硬塞（宁可返回空串，也不输出超宽的一行）。
    """
    if width <= 0:
        return ""
    s = str(s)
    if dw(s) <= width:
        return s
    ell = dw(ellipsis)
    if ell >= width:
        return ellipsis if ell == width else ""
    acc, cur = [], 0
    i, n = 0, len(s)
    while i < n:
        j = cluster_end(s, i)
        c = dw(s[i:j])
        if cur + c > width - ell:
            break
        acc.append(s[i:j])
        cur += c
        i = j
    return "".join(acc) + ellipsis


def pad(s, width, align="left") -> str:
    """按显示宽度补齐到 width（超宽不截断，由调用方决定）。

    ``s`` 先转成字符串再量宽：``0`` / ``False`` / ``None`` 必须按各自的
    字面长度（1 / 5 / 4 列）参与补齐，不能一律按「空」算成 0 列。
    """
    s = str(s)
    gap = max(0, width - dw(s))
    if align == "right":
        return " " * gap + s
    if align == "center":
        left = gap // 2
        return " " * left + s + " " * (gap - left)
    return s + " " * gap


def term_width(fallback: int = 60) -> int:
    """终端实时宽度。显示宽度之外的第二个事实源，同样只在这里实现一次。

    [2026-10-02 合并] 此前终端宽度有三套入口：
        rich._term_width()        —— 走 utils.os_compat
        statusbar._tw()           —— 同样走 os_compat，但自己又兜了一层 shutil
        rich_advanced._tw()       —— 转发给 rich
    本会话改渲染宽度时就因为搞混它们崩过一次（用了 _tw 但那个文件里叫
    _term_width）。现在统一委托到这里，改一处全局生效。

    读取顺序（为什么是这个顺序）：
        1) tty 的实况 winsize —— 终端 resize 后立刻反映
        2) COLUMNS 环境变量 / shutil —— 只是启动时快照，resize 后不更新，
           还可能继承父 shell 的过期值（实测读到过 81，而真实终端只有 45 列）
    """
    try:
        from ..utils.os_compat import get_terminal_width
        w = int(get_terminal_width(fallback))
        if w > 0:
            return w
    except Exception as _e:
        _qnote(_e, "cli/widths.py:100")
    try:
        import shutil
        return int(shutil.get_terminal_size(fallback=(fallback, 24)).columns)
    except Exception:
        return int(fallback)

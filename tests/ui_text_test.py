# -*- coding: utf-8 -*-
"""``cli/ui_text.py`` 独立单测（R136.96 下沉模块，此前只靠 ui_spec 旧测试兜底）。

背景：ui_spec.py 拆成 ui_spec(809) + ui_glyph(171) + ui_text(134) + ui_toolmap(140)
之后，ui_text 只有 134 行且没有自己的测试入口。本文件钉住它对外承诺的
「宽度 / 截断 / 补齐 / 硬折行 / 哨兵判定」行为，避免日后改动无人发现。

覆盖的边界（任务书要求逐条对应）：
  T1 trunc   空串 / 单字符 / 恰好等于宽度 / 超一列 / 宽字符 / 零宽(组合字符) /
             ANSI / 自定义省略号 / 非正宽度；含 dw(结果) <= width 的全矩阵不变量
  T1b 对照表  D1 修复前后：width 0/1/2/3 × {ASCII, CJK, 宽字符, 组合字符}
  T2 pad     左中右 / 超宽不变 / 空串 / 宽字符 / ANSI / 非 str / 未知对齐
  T3 split_visible  恰好 / 超宽 / 宽字符 / ANSI 续行(含多段 SGR 累积与 reset 清空) /
             显式换行 / 宽度 0 / 字符不丢不重
  T4 split_at       两个分支分别钉住：放得下=恒等（保留换行）/ 需分割=硬断点（消费换行）
  T5 哨兵     is_gfx_marker / has_gfx_marker 正反例（含与合法 SGR 撞形，D3 只登记）
  T6 宽度     dw / cw / visible 的委托口径
  T7 契约     ui_spec 重导出的必须是同一批对象（符号下沉不漂移）

缺陷处置（2026-11-10 用户裁决）：
  D1 已修（`use_ell` 改 `>=`，预算可为 0，只留省略号）——T1/T1b 里是硬断言；
  D2 只改 docstring、不改行为——T4 钉住两个分支；
  D3 协议层问题、单独立项——T5 只打印 ``[记录]``，不固化成断言。

运行：cd xlly-harness && python tests/ui_text_test.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness.cli import ui_text as T            # noqa: E402
from xlly_harness.cli import ui_spec as U            # noqa: E402

FAILS = []
RST = "\033[0m"
RED = "\033[31m"
BG = "\033[48;5;236m"


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


def note(msg):
    print("    [记录] " + msg)


# ── T1 截断 ────────────────────────────────────────────────────────────
def t1_trunc():
    print("T1 trunc：空串 / 恰好 / 超一列 / 宽字符 / 零宽 / ANSI")
    check("空串原样", T.trunc("", 5) == "")
    check("非正宽度返回空串", T.trunc("abc", 0) == "" and T.trunc("abc", -3) == "")
    check("宽度按 int 取整", T.trunc("abc", 3.9) == "abc")

    check("单字符恰好放下不截断", T.trunc("a", 1) == "a")
    check("字符串恰好等于宽度不截断", T.trunc("abcd", 4) == "abcd")
    check("宽字符恰好等于宽度不截断", T.trunc("汉字", 4) == "汉字")
    check("超宽才补省略号", T.trunc("abcd", 3, ellipsis="…") == "ab…")
    check("省略号恰好占满整宽时只给省略号（D1 修复）",
          T.trunc("ab", 1, ellipsis="…") == "…")
    check("2 列放得下省略号 + 1 字",
          T.trunc("abc", 2, ellipsis="…") == "a…")

    # D1（2026-11-10 修）：1 列槽位里的宽字符原先是空串（空白），现在是省略号。
    check("1 列 + 宽字符 = 省略号而非空白（D1）",
          T.trunc("汉", 1) == T.glyph("ellipsis"), repr(T.trunc("汉", 1)))
    check("1 列槽位可见宽度恰为 1", T.dw(T.trunc("汉", 1)) == 1,
          repr(T.trunc("汉", 1)))
    check("宽字符 + 省略号不超宽", T.dw(T.trunc("汉字", 3)) <= 3,
          repr(T.trunc("汉字", 3)))

    check("组合字符按 0 宽计（不切断）",
          T.trunc("a\u0301bc", 2, ellipsis="…") == "a\u0301…",
          repr(T.trunc("a\u0301bc", 2, ellipsis="…")))

    # ANSI：保留序列、末尾补复位、按可见宽度截断
    colored = RED + "abcdef" + RST
    got = T.trunc(colored, 4, ellipsis="…")
    check("ANSI 截断按可见宽度算", T.dw(got) == 4, repr(got))
    check("ANSI 截断保留颜色前缀", got.startswith(RED), repr(got))
    check("ANSI 截断以复位收尾", got.endswith(RST), repr(got))
    check("ANSI 截断可见文本正确", T.plain(got) == "abc…", repr(T.plain(got)))
    check("ANSI 内容预算为 0 时仍带颜色与复位",
          T.trunc(RED + "汉" + RST, 1, ellipsis="…") == RED + "…" + RST,
          repr(T.trunc(RED + "汉" + RST, 1, ellipsis="…")))
    # [2026-11-10] 放得下时不得再多塞一遍复位（首簇前导 SGR 只在「全被截掉」时补）。
    _fits = T.trunc(RED + "汉" + RST, 4)
    check("ANSI 放得下：颜色保留且只复位一次",
          _fits == RED + "汉" + RST and _fits.count(RST) == 1, repr(_fits))

    check("放得下时 ANSI 原样返回", T.trunc(colored, 10) == colored)
    check("自定义省略号：比槽位宽时不补（硬切）",
          T.trunc("abcdef", 2, ellipsis="...") == "ab")
    check("自定义省略号：恰好占满时只给省略号",
          T.trunc("abcdef", 3, ellipsis="...") == "...")
    check("自定义省略号：放得下才补",
          T.trunc("abcdef", 4, ellipsis="...") == "a...")
    _ell = T.glyph("ellipsis")
    _ew = T.dw(_ell)
    _want = ("ab" + _ell) if _ew < 3 else (_ell if _ew == 3 else "abc")
    check("默认省略号来自字形表（含 ASCII 降级口径）",
          T.trunc("abcd", 3) == _want, repr((_want, T.trunc("abcd", 3))))

    # 不变量矩阵：任意宽度、任意省略号、任意字符类型都不能超宽。
    ok, detail = True, ""
    for s in ("abcdefghij", "中文混排 abc", "路径/xlly_harness/cli/ui_text.py",
              "a\u0301\u0302bcdef", RED + "中文混排" + RST, "汉", "汉字"):
        for w in range(0, 16):
            for ell in (None, "...", "…", ""):
                got = T.trunc(s, w, ellipsis=ell)
                if T.dw(got) > max(0, w):
                    ok = False
                    detail = "w=%d ell=%r s=%r -> %r(dw=%d)" % (
                        w, ell, s, got, T.dw(got))
    check("矩阵不变量 dw(trunc(s,w)) <= w 恒成立", ok, detail)

    # 结果形态：要么是原文（放得下），要么是「原文前缀 + 省略号」。
    ok, detail = True, ""
    for s in ("abcdefghij", "中文混排abc", "a\u0301bcdef"):
        for w in range(1, 12):
            for ell in ("…", "...", ""):
                got = T.plain(T.trunc(s, w, ellipsis=ell))
                if got == s:
                    continue
                if ell and got == ell:
                    continue
                if ell and got.endswith(ell) and s.startswith(got[:-len(ell)]):
                    continue
                # 省略号放不下（或省略号为空）时走纯硬切：结果仍是原文前缀。
                if s.startswith(got):
                    continue
                ok, detail = False, "w=%d ell=%r s=%r -> %r" % (w, ell, s, got)
    check("矩阵形态：原文 / 前缀+省略号", ok, detail)


# ── T1b D1 修复对照表 ──────────────────────────────────────────────────
def t1b_trunc_table():
    print("T1b trunc 对照表（D1 修复前后：width 0/1/2/3 × 字符类型）")
    samples = (
        ("ASCII 单列", "abc"),
        ("CJK 双列", "汉字"),
        ("宽字符单项", "汉"),
        ("组合字符", "a\u0301bc"),
    )
    print("    %-10s %-6s %-12s %-6s %s"
          % ("类型", "width", "repr", "可见宽", "可见文本"))
    bad = []
    for label, s in samples:
        for w in (0, 1, 2, 3):
            got = T.trunc(s, w)
            print("    %-10s %-6d %-12r %-6d %r"
                  % (label, w, got, T.dw(got), T.plain(got)))
            if T.dw(got) > w:
                bad.append((label, w, got))
    check("对照表内所有格子 dw <= width", not bad, bad)
    # D1 的四个具体格子：修复前都是空串（空白），修复后是省略号。
    check("D1 修复：CJK 双列 / width=1 -> 省略号",
          T.trunc("汉字", 1) == T.glyph("ellipsis"), repr(T.trunc("汉字", 1)))
    check("D1 修复：宽字符单项 / width=1 -> 省略号",
          T.trunc("汉", 1) == T.glyph("ellipsis"), repr(T.trunc("汉", 1)))
    check("组合字符 / width=1 -> 省略号（1 列预算被省略号占满）",
          T.trunc("a\u0301bc", 1) == T.glyph("ellipsis"),
          repr(T.trunc("a\u0301bc", 1)))
    check("width=0 仍为空（不塞省略号）", T.trunc("汉", 0) == "")


# ── T2 补齐 ────────────────────────────────────────────────────────────
def t2_pad():
    print("T2 pad：左 / 右 / 中 / 超宽 / 宽字符 / ANSI / 非 str")
    check("左对齐补右侧", T.pad("ab", 5) == "ab   ")
    check("右对齐补左侧", T.pad("ab", 5, "right") == "   ab")
    check("居中对齐", T.pad("ab", 5, "center") == " ab  ")
    check("居中且空隙为偶数", T.pad("ab", 6, "center") == "  ab  ")
    check("未知对齐按左对齐", T.pad("ab", 5, "middle") == "ab   ")
    check("已超宽不截断", T.pad("abc", 2) == "abc")
    check("宽度为 0 原样", T.pad("ab", 0) == "ab")
    check("空串补满", T.pad("", 3) == "   ")
    check("宽字符按 2 列算（左）", T.pad("汉", 3) == "汉 ")
    check("宽字符按 2 列算（右）", T.pad("汉", 3, "right") == " 汉")
    check("非 str 先转字符串", T.pad(12, 5, "right") == "   12")

    colored = RED + "汉" + RST
    out = T.pad(colored, 4)
    check("ANSI 补齐按可见宽度", T.dw(out) == 4, repr(out))
    check("ANSI 补齐不动原序列", out.startswith(colored), repr(out))


# ── T3 硬折行 ──────────────────────────────────────────────────────────
def t3_split_visible():
    print("T3 split_visible：恰好 / 超宽 / 宽字符 / ANSI 续行 / 换行")
    check("空串给一个空段", T.split_visible("", 3) == [""])
    check("放得下只有一段", T.split_visible("abc", 3) == ["abc"])
    check("恰好等于宽度不折", T.split_visible("abcd", 4) == ["abcd"])
    check("超宽硬折", T.split_visible("abcd", 3) == ["abc", "d"])
    check("宽度 0 被抬到 1", T.split_visible("abcd", 0) == ["a", "b", "c", "d"])

    segs = T.split_visible("汉字abc", 2)
    check("宽字符不被切开", segs == ["汉", "字", "ab", "c"], repr(segs))
    # [2026-11-10 审批] 单簇宽于槽位 -> 宽度 1 的 ASCII 占位符（不再溢出）。
    # 旧行为是「整簇独占一段、超宽 1 列」，那正是表格右框线错开一格的原因。
    segs = T.split_visible("汉字", 1)
    check("单宽字放不进 1 列时给宽度 1 的占位符",
          segs == ["?", "?"] and all(T.dw(x) <= 1 for x in segs), repr(segs))

    colored = RED + "abcd" + RST
    segs = T.split_visible(colored, 2)
    check("ANSI：段数按可见宽度", len(segs) == 2, repr(segs))
    check("ANSI：每段不超宽", all(T.dw(s) <= 2 for s in segs), repr(segs))
    check("ANSI：每段都复位", all(s.endswith(RST) for s in segs), repr(segs))
    check("ANSI：续行继承颜色", segs[1].startswith(RED), repr(segs[1]))
    check("ANSI：去序列后拼回原文",
          "".join(T.plain(s) for s in segs) == "abcd",
          repr([T.plain(s) for s in segs]))

    segs = T.split_visible(BG + RED + "abcd" + RST, 2)
    check("多段 SGR 累积到续行（2026-11-08 修·续行丢背景）",
          segs[1].startswith(BG + RED), repr(segs[1]))

    segs = T.split_visible(RED + "ab" + RST + "cd", 2)
    # [2026-11-10] 簇级切分把边界后的 RST 归到续行开头：续行先发 RED 又立即
    # RST，终端上 'cd' 无色（与旧行为视觉一致）。判据改为「可见字符之前已复位」，
    # 而不是「续行不以 RED 开头」——后者是在断言实现细节，不是用户可见结果。
    _pre_c = segs[1][:segs[1].index("c")] if "c" in segs[1] else ""
    check("遇到 reset 后不再继承颜色（可见字符前已复位）",
          T.plain(segs[1]) == "cd" and RST in _pre_c, repr(segs))

    marker = "\x1b[91;77m"
    segs = T.split_visible("ab" + marker + "cd", 2)
    check("图形哨兵只出现一次",
          sum(s.count("\x1b[91;") for s in segs) == 1, repr(segs))
    check("图形哨兵不影响字符还原",
          "".join(T.plain(s) for s in segs) == "abcd",
          repr([T.plain(s) for s in segs]))

    check("显式换行：放得下时原样保留", T.split_visible("a\nb", 5) == ["a\nb"])
    check("显式换行：折行时作为段边界", T.split_visible("a\nb", 1) == ["a", "b"])
    check("行尾换行不产生空段", T.split_visible("a\n", 1) == ["a"])

    ok = True
    for s in ("abcdefghij", "中文混排 abc", RED + "中文混排" + RST, "汉字abcd汉"):
        for w in (1, 2, 3, 5, 7):
            segs = T.split_visible(s, w)
            # 宽度：每一段都不许超过请求——「整簇溢出」这条老口子已由
            # 宽度 1 的占位符堵上（2026-11-10 审批）。
            if any(T.dw(x) > w for x in segs):
                ok = False
                print("      超宽 w=%d %r -> %r" % (w, s, segs))
            # 内容：w>=2 时这些样本的簇都放得下，必须逐字守恒；
            # w=1 时宽字符按审批换成 '?'，守恒不适用（占位符不是丢字）。
            if w >= 2 and "".join(T.plain(x) for x in segs) != T.plain(s):
                ok = False
                print("      丢字 w=%d %r -> %r" % (w, s, segs))
    check("样本矩阵：每段不超宽；w>=2 时不丢字（w=1 宽字换占位符）", ok)


# ── T4 前缀/剩余 ───────────────────────────────────────────────────────
def t4_split_at():
    print("T4 split_at：放得下 / 超宽 / ANSI / 换行")
    check("放得下全部算前缀", T.split_at("abc", 3) == ("abc", ""))
    check("空串", T.split_at("", 3) == ("", ""))
    check("超宽切成前缀 + 剩余", T.split_at("abcdef", 3) == ("abc", "def"))
    check("前缀不超宽", T.dw(T.split_at("abcdef", 3)[0]) == 3)
    check("剩余字符完整",
          T.plain(T.split_at("abcdef", 3)[1]) == "def")

    colored = RED + "abcdef" + RST
    head, tail = T.split_at(colored, 2)
    check("ANSI：前缀按可见宽度", T.dw(head) == 2, repr(head))
    check("ANSI：前缀复位", head.endswith(RST), repr(head))
    check("ANSI：剩余不丢可见字符", T.plain(tail) == "cdef", repr(T.plain(tail)))

    # D2（2026-11-10 裁：改文档不改行为）：两个分支分别钉住。
    # 分支一恒等：放得下 -> 原样返回，换行符保留。
    check("分支一（恒等）：放得下时换行符保留",
          T.split_at("a\nb", 9) == ("a\nb", ""))
    # 分支二硬断点：需要分割 -> 换行符作为段边界被消费。
    check("分支二（硬断点）：分割时换行符被消费",
          T.split_at("a\nb", 1) == ("a", "b"))
    check("分支二：多换行按段边界逐个消费",
          T.split_at("ab\ncd\nef", 2) == ("ab", "cd" + "ef"),
          repr(T.split_at("ab\ncd\nef", 2)))

    # [2026-11-10 推进性] 单簇宽过槽位时整簇留在剩余里，循环消费方必须有限步
    # 耗尽。每一步判据写死：剩余严格变短（前缀非空是充分条件，不是必要条件——
    # 段首换行会消费一个换行而前缀为空）。
    for _name, _s in (("纯 CJK", "汉字表格混排"),
                      ("纯 emoji", "🇨🇳🇺🇸👍🏽❤️"),
                      ("CJK+换行", "汉\n字")):
        for _w in (1, 2, 3):
            _rest, _steps, _ok = _s, 0, True
            _limit = len(_s) + 1
            while _rest and _steps < _limit:
                _head, _rest2 = T.split_at(_rest, _w)
                if len(_rest2) >= len(_rest):
                    _ok = False
                    break
                _rest, _steps = _rest2, _steps + 1
            check("推进性：%s w=%d 有限步耗尽" % (_name, _w),
                  _ok and _rest == "" and _steps <= _limit, (_steps, _rest))

    check("width<=0 按 1 列处理，不返回「空前缀 + 全文」",
          T.split_at("abc", 0) == ("a", "bc")
          and T.split_at("abc", -5) == ("a", "bc"),
          (T.split_at("abc", 0), T.split_at("abc", -5)))
    _h, _t = T.split_at("🇨🇳abc", 1)
    check("单簇宽过槽位：前缀整簇（允许溢出 1 簇）、剩余不丢字",
          _h == "🇨🇳" and _t == "abc", (_h, _t))


# ── T5 图形哨兵 ────────────────────────────────────────────────────────
def t5_marker():
    print("T5 图形哨兵：正例 / 反例 / 与合法 SGR 的边界")
    check("哨兵形态识别", T.is_gfx_marker("\x1b[91;12345m"))
    check("普通前景色不是哨兵", not T.is_gfx_marker("\x1b[31m"))
    check("复位序列不是哨兵", not T.is_gfx_marker(RST))
    check("无分号的 91 不是哨兵", not T.is_gfx_marker("\x1b[91m"))
    check("哨兵零宽", T.dw("\x1b[91;12345m") == 0)

    check("整行哨兵命中", T.has_gfx_marker("x\x1b[91;12345my"))
    check("纯文本不命中", not T.has_gfx_marker("plain text"))
    check("空串不命中", not T.has_gfx_marker(""))
    check("None 不崩", T.has_gfx_marker(None) is False)

    # 【观察 D3】合法 SGR「亮红 + 粗体」写作 ESC[91;1m，与哨兵同形。
    if T.is_gfx_marker("\x1b[91;1m"):
        note("D3 ESC[91;1m（亮红+粗体，合法 SGR）被当成图形哨兵；"
             "外部内容自带该序列时不会作为颜色状态复制到续行。详见报告 D3。")


# ── T6 宽度 / 可见字符 ─────────────────────────────────────────────────
def t6_width():
    print("T6 dw / cw / visible：委托口径")
    check("空串宽度 0", T.dw("") == 0)
    check("None 宽度 0", T.dw(None) == 0)
    check("CJK 算 2 列", T.dw("汉") == 2)
    check("ASCII 算 1 列", T.dw("a") == 1)
    check("组合字符 0 列", T.dw("a\u0301") == 1)
    check("ANSI 0 列", T.dw(RED + "汉" + RST) == 2)
    check("cw 单字符同样口径", T.cw("汉") == 2 and T.cw("a") == 1)

    check("visible 数可见字符而非列", T.visible("汉a") == 2)
    check("visible 跳过 ANSI", T.visible(RED + "ab" + RST) == 2)
    check("visible 非 str 先转字符串", T.visible(123) == 3)


# ── T7 分包契约 ────────────────────────────────────────────────────────
def t7_reexport():
    print("T7 ui_spec 重导出契约：同对象而非复制实现")
    names = ("dw", "cw", "pad", "trunc", "split_visible", "split_at",
             "visible", "is_gfx_marker", "has_gfx_marker", "plain", "tokens")
    bad = [n for n in names if getattr(U, n, None) is not getattr(T, n, None)]
    check("重导出符号与 ui_text 是同一对象", not bad, bad)


def main():
    for fn in (t1_trunc, t1b_trunc_table, t2_pad, t3_split_visible, t4_split_at,
               t5_marker, t6_width, t7_reexport):
        fn()
        print()
    print("=" * 52)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        return 1
    print("ui_text 单测全部通过（截断/补齐/折行/哨兵/宽度/重导出）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

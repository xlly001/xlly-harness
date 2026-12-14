"""折行规则单测：段内不换行，段间才换行。

运行：cd ~/xlly-harness && python tests/wrap_test.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import md_fix as M

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def strip_ansi(s):
    return ANSI.sub("", s)


def lines_of(s):
    return strip_ansi(s).split("\n")


FAILS = []


def check(name, cond, detail=""):
    if cond:
        print("  [ok] %s" % name)
    else:
        FAILS.append(name)
        print("  [!!] %s  %s" % (name, detail))


def t1():
    print("T1 短段不折行（宽=80，段宽=24）")
    src = "锁好了喵。切档位再也碰不到上下文窗口。"
    out = M.fix(src, 80)
    ls = lines_of(out)
    print("  in : %r" % src)
    print("  out: %r" % out)
    check("输出 1 行", len(ls) == 1, "实际 %d 行: %r" % (len(ls), ls))
    check("内容不变", strip_ansi(out) == src, repr(strip_ansi(out)))


def t2():
    print("T2 多句号仍不折行（宽=80）")
    src = "第一句话。第二句话。第三句话。"
    out = M.fix(src, 80)
    ls = lines_of(out)
    print("  in : %r" % src)
    print("  out: %r" % out)
    check("输出 1 行", len(ls) == 1, "实际 %d 行: %r" % (len(ls), ls))
    check("内容不变", strip_ansi(out) == src, repr(strip_ansi(out)))


def t3():
    print("T3 段间 \\n 照常换行（宽=80）")
    src = "第一段。\n第二段。"
    out = M.fix(src, 80)
    ls = lines_of(out)
    print("  in : %r" % src)
    print("  out: %r" % out)
    check("输出 2 行", len(ls) == 2, "实际 %d 行: %r" % (len(ls), ls))
    check("内容不变", strip_ansi(out) == src, repr(strip_ansi(out)))


def t4():
    print("T4 超宽段折行：每行 <= 80 列，行首无标点")
    src = ("人家把路由算法的置信度校准做完了喵。" * 12)[:200]
    out = M.fix(src, 80)
    ls = lines_of(out)
    print("  段宽=%d  终端=80  实际行数=%d" % (M._dw(src), len(ls)))
    for i, ln in enumerate(ls):
        print("    L%-2d w=%-3d %s" % (i + 1, M._dw(ln), ln[:24]))
    worst = max(M._dw(l) for l in ls)
    check("每行宽度 <= 80", worst <= 80, "最宽 %d" % worst)
    check("行宽用满（每行 >= 70，不是遇标点就断）",
          min(M._dw(l) for l in ls[:-1]) >= 70,
          "最窄 %d" % min(M._dw(l) for l in ls[:-1]))
    bad = [l[0] for l in ls if l and l[0] in M._NO_LINE_START]
    check("行首无标点", not bad, "违规行首: %r" % bad)
    joined = strip_ansi(out).replace("\n", "")
    check("内容不变（除插入的换行）", joined == src,
          "长度 %d vs %d" % (len(joined), len(src)))


def t5():
    print("T5 strip_ansi(结果) == 原文（纯文本输入）")
    for src in ["锁好了喵。切档位再也碰不到上下文窗口。",
                "第一句话。第二句话。第三句话。",
                "第一段。\n第二段。",
                "带 ASCII word 的段 test_finish_word 不要被劈开。",
                "数字 12345 和符号 a_b_c 混排。"]:
        out = M.fix(src, 80)
        ok = strip_ansi(out) == src
        print("  %s  %r" % ("[ok]" if ok else "[!!]", src))
        if not ok:
            print("       得到 %r" % strip_ansi(out))
        check("还原一致", ok, repr(src))


def t5b():
    print("T5b Markdown 标记会改写文本，但不得凭空插换行")
    for src in ["**加粗** 和 `code` 混排。",
                "  - 列表项一。\n  - 列表项二。"]:
        out = M.fix(src, 80)
        n_in = src.count("\n")
        n_out = strip_ansi(out).count("\n")
        print("  %s  %r  行数 %d -> %d" % ("[ok]" if n_in == n_out else "[!!]",
                                          src, n_in + 1, n_out + 1))
        check("行数不变", n_in == n_out, "%d -> %d" % (n_in, n_out))


def t6():
    print("T6 着色文本不算宽度（ANSI 回归）")
    from xlly_harness.ui import C
    plain = "锁好了喵。切档位再也碰不到上下文窗口。"
    colored = C.BOLD + plain[:8] + C.RESET + plain[8:]
    out = M.fix(colored, 80)
    ls = lines_of(out)
    print("  可见宽=%d  实际行数=%d" % (M._dw(plain), len(ls)))
    check("着色后仍是 1 行", len(ls) == 1, "实际 %d 行" % len(ls))
    check("可见内容一致", strip_ansi(out) == plain, repr(strip_ansi(out)))


if __name__ == "__main__":
    M._CONVERT = True
    for fn in (t1, t2, t3, t4, t5, t5b, t6):
        fn()
        print()
    print("=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("全部通过")

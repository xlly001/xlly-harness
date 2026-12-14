"""渲染引擎重构单测：中英混排宽度 / 长路径不断 / 窄屏表格降级。

[2026-10-01] 断言口径双保险：
  1) 显示宽度（CJK 算 2、box 字符算 1）——判断是否对齐
  2) 行尾字符 / 是否含省略号——判断有没有被截断
不用单一 len()，因为 CJK 行 len 与显示宽度不等。

运行：cd ~/xlly-harness && python tests/render_refactor_test.py
"""
import os
import re
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import md_fix as M

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
FAILS = []


def plain(s):
    return ANSI.sub("", s)


def dw(s):
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in plain(s))


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + detail if detail else ""))
    if not cond:
        FAILS.append(name)


def lines(s, w):
    return [plain(l) for l in M.fix(s, w).split("\n")]


def t1():
    print("T1 中英混排表格：三列严格对齐")
    t = ("| 文件 | 状态 | 行数 |\n|---|---|---|\n"
         "| repl.py | 已改 | 3200 |\n"
         "| md_fix.py | 已改 | 210 |\n"
         "| loop.py | 未动 | 480 |")
    ls = lines(t, 80)
    ws = [dw(l) for l in ls]
    for l in ls:
        print("    w=%-3d |%s|" % (dw(l), l))
    check("各行显示宽度一致", len(set(ws)) == 1, "宽 %r" % ws)
    check("是表格不是纯竖线", any("┌" in l for l in ls))
    check("含中文列且未被截断", not any("…" in l for l in ls))


def t2():
    print("T2 长路径不被切断")
    s = "见 xlly_harness/cli/output_util.py 和 C:/Users/dev/project/src/main.py 两处。"
    ls = lines(s, 46)
    for l in ls:
        print("    w=%-3d |%s|" % (dw(l), l))
    joined = "".join(l.rstrip() for l in ls)
    check("完整路径仍存在", "xlly_harness/cli/output_util.py" in joined.replace(" ", "") or
          "xlly_harness/cli/output_util.py" in " ".join(ls), repr(joined))
    check("没有出现被劈成两行的 util.p / y", not any(
        l.rstrip().endswith("util.p") or l.lstrip().startswith("y ") for l in ls))
    check("每行不超宽", all(dw(l) <= 46 for l in ls), "最宽 %d" % max(dw(l) for l in ls))


def t3():
    print("T3 窄终端表格降级为键值对")
    t = ("| 改动项 | 旧值 | 新值 | 位置 |\n|---|---|---|---|\n"
         "| 上下文窗口 | 200000 | 1000000 | config.py 兜底 |")
    ls = lines(t, 34)
    for l in ls:
        print("    w=%-3d |%s|" % (dw(l), l))
    check("没有渲染成表格", not any("┌" in l for l in ls))
    check("转成键值对形式", any("·" in l and ":" in l for l in ls))
    check("没有超宽", all(dw(l) <= 34 for l in ls), "最宽 %d" % max(dw(l) for l in ls))
    check("关键值没被吞", any("200000" in l for l in ls) and any("1000000" in l for l in ls))


def t4():
    print("T4 宽终端仍然渲染成表格（没误降级）")
    t = "| A | B |\n|---|---|\n| 1 | 2 |"
    ls = lines(t, 80)
    for l in ls:
        print("    w=%-3d |%s|" % (dw(l), l))
    check("渲染成表格", any("┌" in l for l in ls))
    check("各行等宽", len(set(dw(l) for l in ls)) == 1)


def t5():
    print("T5 段落：段内不换行，段间留空行")
    s = "第一句。第二句。第三句。\n\n第二段。\n\n第三段。"
    ls = lines(s, 80)
    for i, l in enumerate(ls):
        print("    %d |%s|" % (i, l))
    check("段内没有多余换行", "第一句。第二句。第三句。" in ls)
    check("段间有空行", "" in ls)
    check("三行正文都在", sum(1 for l in ls if l.strip()) == 3)


def t6():
    print("T6 中英混排段落软换行不超宽、不撕词")
    s = ("人家把 xlly_harness/cli/md_fix.py 里的 _avoid_word_break 改成"
         "路径感知的版本，这样 a_very_long_identifier_name 就不会被劈开了。")
    ls = lines(s, 40)
    for l in ls:
        print("    w=%-3d |%s|" % (dw(l), l))
    check("每行不超宽", all(dw(l) <= 40 for l in ls), "最宽 %d" % max(dw(l) for l in ls))
    check("没有行首是标点", not any(l[:1] in M._NO_LINE_START for l in ls if l))
    check("长标识符完整", any("a_very_long_identifier_name" in l for l in ls)
          or "a_very_long_identifier_name" in "".join(ls).replace(" ", ""))


if __name__ == "__main__":
    for fn in (t1, t2, t3, t4, t5, t6):
        fn()
        print()
    print("=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("全部通过")

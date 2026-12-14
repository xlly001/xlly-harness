"""四个渲染 bug 的回归测试：只断言字符数，不依赖任何字体宽度假设。

[2026-10-01] 上一轮的教训：单测和被测代码共用同一套 east_asian_width
规则，错误互相印证，永远全绿。这次一律用 len(去ANSI后) 断言，
因为框宽固定时，每行的字符数必须严格相等。

运行：cd ~/xlly-harness && python tests/render_bug_test.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import md_fix as M
from xlly_harness.cli import rich as R

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
FAILS = []


def strip(s):
    return ANSI.sub("", s)


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + detail if detail else ""))
    if not cond:
        FAILS.append(name)


def t1():
    print("T1 代码框：每行字符数必须相等（含右边框）")
    txt = "x = 1\n中文一行比较长的内容也在这里\n\ny = 2"
    raw = R._render_code_v2({"type": "code", "text": txt, "lang": "plain"})
    out = strip(raw)
    lines = out.split("\n")
    counts = [R._dw(l) for l in lines]
    for i, l in enumerate(lines):
        print("    len=%-3d %s" % (counts[i], l))
    print("    原始行尾 repr：")
    for i, l in enumerate(raw.split("\n")):
        print("      %d tail=%r" % (i, l[-24:]))
    check("所有行显示宽度一致", len(set(counts)) == 1, "各行宽 %r" % counts)
    check("内容行都有右边框", all(l.endswith("│") for l in lines[1:-1]),
          "缺右边框的行")
    check("首行以 ┌ 开头且以 ┐ 结尾", lines[0].startswith("┌") and lines[0].endswith("┐"))


def t2():
    print("T2 代码框：中文标签不把顶线缩短")
    out = strip(R._render_code_v2({"type": "code", "text": "a=1", "lang": "示例"}))
    lines = out.split("\n")
    print("    %s" % lines[0])
    check("顶线与其他行等宽", R._dw(lines[0]) == R._dw(lines[-1]),
          "%d vs %d" % (R._dw(lines[0]), R._dw(lines[-1])))


def t3():
    print("T3 超长内容不顶出框外")
    out = strip(R._render_code_v2({"type": "code", "text": "中文超长内容" * 20, "lang": "plain"}))
    lines = out.split("\n")
    counts = set(R._dw(l) for l in lines)
    print("    最宽行 %d，框宽 %d" % (max(counts), len(lines[-1])))
    check("所有行等宽", len(counts) == 1, "各行宽 %r" % sorted(counts))


def t4():
    print("T4 块之间有空格行")
    blocks = [{"type": "title", "text": "标题A"},
              {"type": "text", "text": "正文B"},
              {"type": "title", "text": "标题C"}]
    out = strip(R.render_rich(blocks))
    print("    渲染结果 %r" % out)
    lines = out.split("\n")
    check("块间出现空行", any(l == "" for l in lines), "没有空行: %r" % lines)
    check("标题和正文都还在", "标题A" in out and "正文B" in out and "标题C" in out)


def t5():
    print("T5 markdown 管道表整块渲染且严格等长")
    src = ("| 行号 | 代码 | 问题 |\n"
           "|---|---|---|\n"
           "| 1268 | fill = inner - len(hlabel) - 2 | len 当 _dw 用 |\n"
           "| 1280 | _avail = inner - num_w - 3 | 少算 1 列 |")
    rows = M._convert_table(src.split("\n"), 80)
    for l in rows:
        print("    %s" % strip(l))
    counts = set(M._dw(strip(l)) for l in rows)
    check("表格各行等宽", len(counts) == 1, "各行宽 %r" % sorted(counts))


def t6():
    print("T6 表格流式路径：缓冲后整块输出")
    from xlly_harness.cli import turn_render as T
    import io

    class _Fake:
        def _convert_table(self, lines, w):
            return ["  [表 %d 行]" % len(lines)]

        def _convert_line(self, line, w):
            return line

    buf = io.StringIO()
    old = sys.stdout
    try:
        sys.stdout = buf
        T._MD_TABLE.extend(["| a | b |", "|---|---|", "| 1 | 2 |"])
        T._flush_md_table(_Fake())
        sys.stdout = old
    finally:
        sys.stdout = old
    got = buf.getvalue()
    print("    输出 %r" % got)
    check("三行合成一次整块渲染", "[表 3 行]" in got, got)
    check("缓冲区已清空", T._MD_TABLE == [], repr(T._MD_TABLE))


if __name__ == "__main__":
    for fn in (t1, t2, t3, t4, t5, t6):
        fn()
        print()
    print("=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("全部通过")

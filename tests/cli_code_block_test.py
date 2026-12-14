# -*- coding: utf-8 -*-
"""代码块（行号栏 / 语言徽标 / 折行 / 无色降级）单测。

对应 docs/contracts/CLI-OUTPUT-SPEC.md §5.4。核心不变量：
  · 去掉 ANSI 与行号栏后，代码逐字等于原文（内容保真）；
  · 任何显示行的可见宽度 <= 终端列数（不顶破版面）；
  · 无色 / 纯 ASCII 终端仍能靠字形看懂结构；
  · 行号连续、每 5 行提亮、续行不重复行号。

运行：cd xlly-harness && python tests/cli_code_block_test.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ["XLLY_FORCE_COLOR"] = "1"
os.environ.setdefault("COLORTERM", "truecolor")

from xlly_harness.cli import code_block as CB  # noqa: E402
from xlly_harness.cli import ui_spec as U  # noqa: E402

FAILS = []
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

CODE = [
    "def render_gutter(lines, first_no=1):",
    "    \"\"\"给代码块加行号栏。\"\"\"",
    "    for i, line in enumerate(lines, first_no):",
    "        no = f\"{i:>4}\"",
    "        yield paint(no, \"code.num\") + \" | \" + line",
]


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + detail if detail else ""))
    if not cond:
        FAILS.append(name)


def rows_of(block, lines):
    return block.render(list(lines))


def plain_row(r):
    return U.plain(r)


def code_of(r):
    return CB.gutterless(r)


def t1():
    print("T1 整块渲染：徽标 / 行号连续 / 收尾行数 / 宽度不溢出")
    b = CB.CodeBlock(lang="python", cols=80)
    rows = rows_of(b, CODE)
    head = plain_row(rows[0])
    check("首行是语言徽标", "python" in head and U.GLYPHS["code_badge"][0] in head,
          repr(head))
    nums = [int(m.group(1)) for r in rows[1:-1]
            for m in [re.match(r"^\s*(\d+)\s", plain_row(r))] if m]
    check("行号从 1 连续到 N", nums == [1, 2, 3, 4, 5], repr(nums))
    tail = plain_row(rows[-1])
    check("收尾行报告实际行数", "5 行" in tail, repr(tail))
    widths = [U.dw(r) for r in rows]
    check("每行不超宽（80 列）", max(widths) <= 80, repr(widths))
    check("行号栏与代码之间有分隔符", U.GLYPHS["gutter_sep"][0] in plain_row(rows[1]))
    body = rows[1:-1]
    want = U.INDENT + b.num_w + 1
    check("行号右对齐到固定宽度",
          all(plain_row(r).find(U.GLYPHS["gutter_sep"][0]) == want for r in body),
          repr([plain_row(r).find(U.GLYPHS["gutter_sep"][0]) for r in body]))
def t2():
    print("T2 内容保真：去 ANSI + 去行号栏 == 原文")
    b = CB.CodeBlock(lang="python", cols=80)
    rows = rows_of(b, CODE)
    got = [code_of(r) for r in rows if U.GLYPHS["gutter_sep"][0] in plain_row(r)]
    check("代码逐字一致", got == CODE, repr(got))
    # 含特殊字符/中文/缩进/空行
    tricky = ["", "    缩进四个空格", "x = '中文与 emoji'", "\ty = 2", "z = 1  "]
    rows2 = rows_of(CB.CodeBlock(lang="text", cols=80), tricky)
    got2 = [code_of(r) for r in rows2 if U.GLYPHS["gutter_sep"][0] in plain_row(r)]
    check("空行 / 缩进 / Tab / 中文都原样", got2 == tricky, repr(got2))


def t3():
    print("T3 超宽折行：续行用 ↳、不重复行号、拼回原文")
    long_line = "result = some_function(alpha, beta, gamma) + " + "x" * 90
    b = CB.CodeBlock(lang="python", cols=48)
    rows = rows_of(b, [long_line])
    body = [r for r in rows if U.GLYPHS["gutter_sep"][0] in plain_row(r)]
    check("确实发生了折行", len(body) >= 2, "rows=%d" % len(body))
    cont = U.GLYPHS["cont"][0]
    check("续行有 ↳ 标记", any(cont in plain_row(r) for r in body[1:]))
    check("首行有行号、续行没有", re.match(r"^\s*1\s", plain_row(body[0]))
          and not re.match(r"^\s*\d", plain_row(body[1])))
    joined = "".join(code_of(r) for r in body)
    check("折行拼回原文", joined == long_line, repr(joined))
    check("每行不超宽（48 列）", all(U.dw(r) <= 48 for r in rows),
          repr([U.dw(r) for r in rows]))


def t4():
    print("T4 每 5 行提亮 + 跨行三引号不断色")
    lines = ["x%d = %d" % (i, i) for i in range(1, 8)]
    lines += ["s = \"\"\"", "多行字符串", "\"\"\""]
    b = CB.CodeBlock(lang="python", cols=80)
    out = "\n".join(rows_of(b, lines))
    check("第 5 行用高亮行号色",
          "\033[38;2;157;178;204m" in out, "code.num.key")
    check("普通行号用暗色",
          "\033[38;2;95;113;137m" in out, "code.num")
    check("跨行字符串两行都是字符串色",
          out.count("\033[38;5;120m") >= 2, str(out.count("\033[38;5;120m")))


def t5():
    print("T5 无色 / 纯 ASCII 降级：无转义、结构仍可读")
    old = os.environ.get("XLLY_CLI_COLOR")
    old_asc = os.environ.get("XLLY_CLI_ASCII")
    try:
        os.environ["XLLY_CLI_COLOR"] = "never"
        os.environ["XLLY_CLI_ASCII"] = "1"
        b = CB.CodeBlock(lang="python", cols=60)
        rows = rows_of(b, CODE[:2])
        joined = "\n".join(rows)
        check("无色档不含任何 ANSI", "\x1b" not in joined, repr(joined[:60]))
        check("ASCII 用 | 分隔行号", " | " in rows[1], repr(rows[1]))
        check("ASCII 徽标用 >", rows[0].strip().startswith(">"), repr(rows[0]))
        got = [code_of(r) for r in rows[1:-1]]
        check("无色时仍能剥出原文", got == CODE[:2], repr(got))
    finally:
        for k, v in (("XLLY_CLI_COLOR", old), ("XLLY_CLI_ASCII", old_asc)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def t6():
    print("T6 可选行号栏 / 起始行号 / 纯文本语言")
    b = CB.CodeBlock(lang="text", cols=70, show_numbers=False)
    rows = rows_of(b, ["plain text", "第二行"])
    body = [plain_row(r) for r in rows[1:-1]]
    check("关掉行号栏后没有分隔符（也没有行号色）",
          all(U.GLYPHS["gutter_sep"][0] not in x for x in body) and
          all("\x1b[38;2;95;113;137m" not in r for r in rows), repr(body))
    rows2 = rows_of(CB.CodeBlock(lang="python", cols=70, start=100),
                    ["a = 1", "b = 2"])
    nums = [re.match(r"^\s*(\d+)\s", plain_row(r)).group(1)
            for r in rows2[1:-1]]
    check("起始行号生效", nums == ["100", "101"], repr(nums))
    check("空语言给 code 徽标", "code" in plain_row(rows_of(
        CB.CodeBlock(cols=70), ["x"])[0]))


if __name__ == "__main__":
    for fn in (t1, t2, t3, t4, t5, t6):
        fn()
        print()
    print("=" * 52)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("全部通过：行号栏 / 内容保真 / 折行 / 降级 都符合规范")
# -*- coding: utf-8 -*-
"""工具调用/结果渲染（cli.tool_render）单测。

对应 docs/contracts/CLI-OUTPUT-SPEC.md §5.2 / §6.3。钉住：
  · 调用行一眼看出工具与关键参数，类别色 + [i/N] 右对齐；
  · 结果卡：⎿ 头行（成败/耗时/规模）+ │ 轨道正文 + 错误首行红色；
  · 任意超长工具输出都按可见宽度折行，每行 ≤ 终端列数；
  · 无色档零转义；表格/命中文件/无输出都有明确形态。

运行：cd xlly-harness && python tests/cli_tool_render_test.py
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

from xlly_harness.cli import tool_render as TR  # noqa: E402
from xlly_harness.cli import ui_spec as U  # noqa: E402

FAILS = []
ESC = "\x1b"


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + detail if detail else ""))
    if not cond:
        FAILS.append(name)


def plain(rows):
    return [U.plain(r) for r in rows]


def has_role(rows, role):
    seq = U.fg(role)
    return any(seq and seq in r for r in rows)


def fits(rows, cols):
    return all(U.dw(r) <= cols for r in rows)


def t1():
    print("T1 调用行（claude 风格）：类别色 / 参数 / 序号 / 宽度")
    rows = TR.call_lines("read_file",
                         {"path": "xlly_harness/cli/tool_render.py",
                          "limit": 10, "query": "x"}, idx=1, total=2, cols=80)
    print("    %r" % plain(rows))
    check("只有一行", len(rows) == 1)
    p = plain(rows)[0]
    check("有工具点 ●", U.GLYPHS["tool_dot"][0] in p)
    check("有工具名", "read_file" in p)
    check("有关键参数", "path=" in p and "limit=" in p)
    check("序号右对齐可见", "[1/2]" in p)
    check("有类别色", has_role(rows, U.tool_role("read_file")))
    check("参数键用 hud.key", has_role(rows, "hud.key"))
    check("不超宽", fits(rows, 80), repr([U.dw(r) for r in rows]))
    row0 = TR.call_lines("todo", {}, idx=1, total=1, cols=60)
    check("无参数时不画空括号", "todo" in plain(row0)[0]
          and "(" not in plain(row0)[0], repr(plain(row0)))
    check("单工具不显示序号", "[1/1]" not in plain(row0)[0])


def t2():
    print("T2 调用行（classic 风格）：多行参数 + 中文标签")
    _old_style = os.environ.get("XLLY_STYLE")
    try:
        os.environ.pop("XLLY_STYLE", None)
        from xlly_harness.cli import toolstyle as _TS
        check("默认是 Claude 紧凑风格", _TS.claude_style() is True)
        os.environ["XLLY_STYLE"] = "classic"
        check("XLLY_STYLE=classic 可切回多行", _TS.claude_style() is False)
    finally:
        if _old_style is None:
            os.environ.pop("XLLY_STYLE", None)
        else:
            os.environ["XLLY_STYLE"] = _old_style

    rows = TR.call_lines("run_shell", {"command": "git status", "workdir": "/tmp"},
                         idx=1, total=2, cols=80, classic=True)
    p = "\n".join(plain(rows))
    print(p)
    check("多行（头 + 每个参数）", len(rows) >= 3, str(len(rows)))
    check("有中文标签", "执行命令" in p)
    check("参数分两行显示", "command" in p and "workdir" in p)
    check("不超宽", fits(rows, 80), repr([U.dw(r) for r in rows]))


def t3():
    print("T3 成功结果卡：⎿ 头行 / │ 轨道 / 命中文件 / 规模")
    preview = "第一行内容\n第二行内容\n第三行内容"
    rows = TR.result_lines("read_file", preview, ok=True, elapsed=0.42,
                           done=1, total=2, cols=80,
                           files=["a.py", "b.py"])
    for r in rows:
        print("    %r" % U.plain(r))
    p = plain(rows)
    head = p[0]
    check("头行有 ⎿", U.GLYPHS["result"][0] in head)
    check("头行标明成功", "成功" in head)
    check("头行有耗时", "0.4s" in head)
    check("头行有行数", "3 行" in head)
    check("头行有序号", "[1/2]" in head)
    check("有命中文件行", any("命中文件" in x and "a.py" in x for x in p))
    body = [x for x in p if x.startswith("  " + U.GLYPHS["vert"][0])]
    check("正文每行带 │ 轨道", len(body) == 3, repr(body))
    check("成功用 ok 色", has_role(rows, "ok"))
    body_rows = [r for r in rows if U.plain(r).startswith("  " + U.GLYPHS["vert"][0])]
    check("正文用次要色（每行）",
          all(U.fg("text.dim") in r for r in body_rows), repr(body_rows[:2]))
    check("不超宽", fits(rows, 80), repr([U.dw(r) for r in rows]))


def t4():
    print("T4 失败结果卡：失败标签 + 首行 error 色")
    rows = TR.result_lines("write_file", "[错误] 权限不足\n细节：/a.py 不可写",
                           ok=False, elapsed=0.1, done=1, total=1, cols=80)
    p = plain(rows)
    print("    %r" % p)
    check("头行标明失败", "失败" in p[0])
    check("有 error 色", has_role(rows, "error"))
    body = [x for x in p if x.startswith("  " + U.GLYPHS["vert"][0])]
    idx = p.index(body[0])
    first_body = [r for r in rows
                  if U.plain(r).startswith("  " + U.GLYPHS["vert"][0])][0]
    check("首行正文是 error 色", U.fg("error") in first_body, repr(first_body))
    check("不超宽", fits(rows, 80))


def t5():
    print("T5 空输出：明确写（无输出），不留空白")
    rows = TR.result_lines("run_shell", "", ok=True, elapsed=0.2, cols=80)
    p = "\n".join(plain(rows))
    check("有（无输出）", "（无输出）" in p, repr(p))


def t6():
    print("T6 超长输出：按可见宽度折行，续行保留轨道")
    long_text = "前缀 " + "x" * 120 + " 中段 " + "y" * 80 + " 结尾"
    rows = TR.result_lines("run_shell", long_text, ok=True, elapsed=1.0, cols=60)
    print("\n".join("    %r" % U.plain(r) for r in rows))
    check("确实折成多行", len(rows) >= 3, str(len(rows)))
    check("每行不超宽", fits(rows, 60), repr([U.dw(r) for r in rows]))
    body = [U.plain(r) for r in rows[1:]]
    check("续行也有 │ 轨道",
          all(x.startswith("  " + U.GLYPHS["vert"][0]) for x in body))
    joined = "".join(x.split(U.GLYPHS["vert"][0], 1)[-1].strip() for x in body)
    check("内容没有被吞（x/y 都在）", "xxxx" in joined and "yyyy" in joined)


def t7():
    print("T7 FULL_TOOL_OUTPUT=off：只显示 6 行 + 余量提示")
    preview = "\n".join("第 %d 行" % i for i in range(1, 11))
    rows = TR.result_lines("run_shell", preview, ok=True, elapsed=0.3,
                           cols=80, full=False)
    p = "\n".join(plain(rows))
    check("只显示 6 行正文", p.count("第 ") == 6, p)
    check("提示还有 4 行", "还有 4 行" in p, repr(p[-120:]))


def t8():
    print("T8 无色档：调用/结果都零转义")
    old = os.environ.get("XLLY_CLI_COLOR")
    os.environ["XLLY_CLI_COLOR"] = "never"
    try:
        rows = TR.call_lines("run_shell", {"command": "ls"}, idx=1, total=2, cols=80)
        rows += TR.result_lines("run_shell", "第一行\n第二行", ok=True,
                                elapsed=0.4, done=1, total=2, cols=80)
        check("零 ANSI", not any(ESC in r for r in rows),
              repr([r for r in rows if ESC in r][:1]))
        check("结构字形仍在",
              U.GLYPHS["tool_dot"][0] in rows[0]
              and U.GLYPHS["result"][0] in rows[1])
        check("不超宽", fits(rows, 80))
    finally:
        if old is None:
            os.environ.pop("XLLY_CLI_COLOR", None)
        else:
            os.environ["XLLY_CLI_COLOR"] = old


def t9():
    print("T9 表格型结果：沿用 rich 表格排版且不超宽")
    table = "  ┌───┬───┐\n  │ a │ b │\n  └───┴───┘"
    rows = TR.result_lines("data_table", "原始", ok=True, elapsed=0.1,
                           cols=60, table_text=table)
    p = "\n".join(plain(rows))
    check("保留表格内容", "│ a │ b │" in p, p)
    check("不超宽", fits(rows, 60))


def t10():
    print("T10 预告 / 意图旁白")
    check("多个工具才预告", "2 个工具" in TR.planned_line(2, cols=80))
    check("单工具不预告", TR.planned_line(1, cols=80) == "")
    line = TR.intent_line("先看看当前分支状态", cols=80)
    check("意图用 → 且文案完整",
          U.GLYPHS["arrow"][0] in U.plain(line) and "当前分支" in U.plain(line))
    check("意图用 magic 色", U.fg("magic") in line)


if __name__ == "__main__":
    for fn in (t1, t2, t3, t4, t5, t6, t7, t8, t9, t10):
        fn()
        print()
    print("=" * 52)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("全部通过：调用行 / 结果卡 / 折行 / 无色降级 都符合规范")
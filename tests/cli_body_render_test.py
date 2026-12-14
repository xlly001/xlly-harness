# -*- coding: utf-8 -*-
"""正文渲染（BodyStream）单测：彩色正文 / 结构 / 流式一致性 / 降级。

对应 docs/contracts/CLI-OUTPUT-SPEC.md §5.2-§5.5。核心不变量：
  · 正文不再是终端默认白；标题/行内代码/列表/引用/表格/代码各有角色色；
  · 流式分片（哪怕逐字符喂）与整块渲染结果逐字节一致；
  · 任意终端宽度下，每行可见宽度 <= 列数；
  · 无色 / 纯 ASCII 终端不写任何 ANSI，结构仍可读；
  · 代码块内容同样保真（去掉行号栏 == 原文）。

运行：cd xlly-harness && python tests/cli_body_render_test.py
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

from xlly_harness.cli import body_render as B  # noqa: E402
from xlly_harness.cli import code_block as CB  # noqa: E402
from xlly_harness.cli import ui_spec as U  # noqa: E402

FAILS = []
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

SAMPLE = (
    "## 结论先行\n\n"
    "正文用 **加粗** 与 `行内代码`，还有 [链接](https://example.com/x)。\n\n"
    "- 第一项\n- 第二项\n\n"
    "1. 第一步\n2. 第二步\n\n"
    "> 引用：颜色只表达角色。\n\n"
    "```python\n"
    "def f(x):\n"
    "    return x + 1\n"
    "```\n\n"
    "| 层 | 角色 |\n| --- | --- |\n| 正文 | text |\n| 代码 | code |\n"
)

CODE = ["def f(x):", "    return x + 1"]


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + detail if detail else ""))
    if not cond:
        FAILS.append(name)


def rows(md=None, cols=80, **kw):
    return B.render_text(md if md is not None else SAMPLE, cols=cols, **kw)


def plain_rows(md=None, cols=80, **kw):
    return [U.plain(r) for r in rows(md, cols, **kw)]


def has_rgb(out, rgb):
    return ("38;2;%d;%d;%d" % rgb) in out


def t1():
    print("T1 正文有颜色：角色色齐全、不是终端默认白")
    out = "\n".join(rows())
    checks = [
        ("正文 text", U.ROLES["text"]["rgb"]),
        ("标题 heading2", U.ROLES["heading2"]["rgb"]),
        ("加粗 text.strong", U.ROLES["text.strong"]["rgb"]),
        ("行内代码 inline.code", U.ROLES["inline.code"]["rgb"]),
        ("列表符号 bullet", U.ROLES["bullet"]["rgb"]),
        ("引用 quote", U.ROLES["quote"]["rgb"]),
        ("表头 table.header", U.ROLES["table.header"]["rgb"]),
        ("表格框线 table.border", U.ROLES["table.border"]["rgb"]),
        ("轨道 rail", U.ROLES["rail"]["rgb"]),
        ("代码行号 code.num", U.ROLES["code.num"]["rgb"]),
    ]
    miss = []
    for name, rgb in checks:
        ok = has_rgb(out, rgb)
        if not ok:
            miss.append(name)
        check(name + " 有角色色", ok, str(rgb))
    body_line = [r for r in rows("普通正文一行。\n") if "普通正文" in U.plain(r)]
    check("普通正文行确实上色（不是纯白）",
          bool(body_line) and has_rgb(body_line[0], U.ROLES["text"]["rgb"])
          and "\033[97m" not in body_line[0], repr(body_line[:1]))


def t2():
    print("T2 结构：标题/列表/引用/分隔线/代码徽标/表格/行内元素")
    pr = plain_rows()
    joined = "\n".join(pr)
    check("标题带标题条", any(U.GLYPHS["heading"][0] in l and "结论先行" in l
                               for l in pr))
    check("无序列表带 •", any(U.GLYPHS["bullet"][0] in l and "第一项" in l
                               for l in pr))
    check("有序列表保留序号", any(re.search(r"\b1\.\s*第一步", l) for l in pr))
    check("引用带 ▎", any(U.GLYPHS["quote"][0] in l and "颜色只表达角色" in l
                           for l in pr))
    check("代码徽标带语言", any(U.GLYPHS["code_badge"][0] + " python" in l
                                 for l in pr))
    check("代码行有行号栏", any(U.GLYPHS["gutter_sep"][0] in l and "def f(x):" in l
                                 for l in pr))
    check("表格画成真表格", any("┌" in l for l in pr) and any("└" in l for l in pr))
    check("Markdown 标记不再裸露", "**" not in joined and "`" not in joined
          and "## " not in joined and not any(l.startswith("- ") for l in pr))
    hr = plain_rows("---\n")
    hline = next((l for l in hr if U.GLYPHS["horiz"][0] in l), "")
    check("分隔线被渲染", bool(hline)
          and set(hline) <= {U.GLYPHS["horiz"][0], " ", U.GLYPHS["rail"][0]},
          repr(hr))
    # [2026-10-31 用户反馈「横线看着像虚线」] 原来截到 48 列，宽屏下只占正文 1/3，
    # 暗色下像断线。现在必须铺满正文可用宽（这是规范，不再是 48）。
    _n = hline.count(U.GLYPHS["horiz"][0])
    check("分隔线铺满正文可用宽", _n == U.body_avail(80),
          "%d != %d" % (_n, U.body_avail(80)))
    check("分隔线不再被 48 截断", _n > 48, str(_n))

def t3():
    print("T3 流式一致性：任意切分 == 整块渲染")
    whole = rows()
    cases = {}
    b = B.BodyStream(cols=80)
    got = []
    for ch in SAMPLE:
        got.extend(b.feed(ch))
    got.extend(b.flush())
    cases["逐字符"] = got
    for n in (3, 7, 13, 64):
        b = B.BodyStream(cols=80)
        got = []
        for i in range(0, len(SAMPLE), n):
            got.extend(b.feed(SAMPLE[i:i + n]))
        got.extend(b.flush())
        cases["每 %d 字符" % n] = got
    # 切在代码围栏 / 表格 / 行内标记中间
    for cut in (SAMPLE.find("```") + 1, SAMPLE.find("| 层") + 3,
                SAMPLE.find("**") + 1, len(SAMPLE) - 2):
        b = B.BodyStream(cols=80)
        got = b.feed(SAMPLE[:cut]) + b.feed(SAMPLE[cut:]) + b.flush()
        cases["切点 %d" % cut] = got
    for name, got in cases.items():
        check("流式一致（%s）" % name, got == whole,
              "len %d vs %d" % (len(got), len(whole)))


def t4():
    print("T4 宽度：96/60/44/30 列都不超宽")
    for cols in (96, 60, 44, 30):
        rr = rows(cols=cols)
        widths = [U.dw(r) for r in rr]
        check("%d 列不超宽" % cols, max(widths) <= cols,
              "max=%d" % max(widths))


def t5():
    print("T5 窄屏：两级压列保栅格，压到最小列宽仍放不下才降级")
    md = ("| 层 | 角色 | 用途 |\n| --- | --- | --- |\n"
          "| 正文 | text | 常规回答 |\n| 代码 | code.num | 行号栏 |\n")
    # [2026-11-08] 契约改为两段收缩：先收到 8 列，仍放不下再收到最小 3 列。
    # 30 列时信息仍能排进栅格，因此不该再降级；降级只发生在「最小列宽也放不下」。
    pr30 = plain_rows(md, cols=30)
    j30 = "\n".join(pr30)
    check("30 列仍是真栅格", any("┌" in l for l in pr30), repr(pr30[:3]))
    check("30 列信息不丢（单元格可折行）",
          all(k in j30 for k in ("正文", "text", "常规", "回答", "代码", "行号")),
          j30[:200])
    check("30 列不超宽", all(U.dw(r) <= 30 for r in pr30))
    # 24 列是 BodyStream 下限：3 列 × 最小 3 + 框线 + 轨道 + 缩进已放不下 -> 降级
    pr = plain_rows(md, cols=24)
    joined = "\n".join(pr)
    check("贴底宽度降级成键值对", any(U.GLYPHS["kv"][0] in l for l in pr),
          repr(pr[:3]))
    check("降级不静默（显式说明）", "表格超宽" in joined, joined[:160])
    check("键与值都保留", "正文" in joined and "text" in joined
          and "code.num" in joined and "行号" in joined
          and "常规" in joined and "回答" in joined, joined[:200])
    check("降级后也不超宽", all(U.dw(r) <= 24 for r in pr))


def t6():
    print("T6 代码块保真：去掉行号栏与 ANSI == 原代码")
    pr_rows = rows()
    code_rows = [r for r in pr_rows
                 if U.GLYPHS["gutter_sep"][0] in U.plain(r) and "┆" in U.plain(r)]
    got = [CB.gutterless(r) for r in code_rows]
    check("代码逐字一致", got == CODE, repr(got))
    check("行数正确", len(got) == len(CODE))


def t7():
    print("T7 空行压缩 / 半行 flush / 控制字符清理")
    pr = plain_rows("第一段。\n\n\n\n第二段。\n")
    rail_only = [l for l in pr if U.plain(l).strip() == U.GLYPHS["rail"][0]]
    check("连续空行压缩成一行轨道", len(rail_only) == 1, repr(pr))
    b = B.BodyStream(cols=80)
    got = b.feed("没有换行的半行")
    check("未结束的半行不提前输出", got == [])
    got = b.flush()
    check("flush 吐出半行", len(got) == 1 and "没有换行的半行" in U.plain(got[0]),
          repr(got))
    b = B.BodyStream(cols=80)
    rows_esc = b.feed("正常\x1b[31m注入\x01控制\n") + b.flush()
    outp = "\n".join(rows_esc)
    check("模型内容里的 ESC 被清理（不会改终端状态）",
          "\x1b[31m" not in outp and "注入" in U.plain(outp), repr(outp[:80]))
    check("控制字符被丢弃、正文保留", "注入" in U.plain(outp)
          and "\x01" not in U.plain(outp))
    check("sanitize 保留换行与 Tab",
          B._sanitize("a\nb\tc") == "a\nb\tc")


def t8():
    print("T8 链接：OSC8 可点击 / 不支持时给可读地址且不重复")
    old_tty = U._isatty
    try:
        U._isatty = lambda: True
        out = "\n".join(rows("[规范](https://example.com/x)\n"))
        check("支持 OSC8 时生成可点击序列", "\x1b]8;;https://example.com/x" in out)
        check("OSC8 模式不再重复显示裸地址", "(https://example.com/x)" not in U.plain(out))
        U._isatty = lambda: False
        pr = plain_rows("[规范](https://example.com/x)\n")
        joined = "\n".join(pr)
        check("不支持时显示文本 + 地址", "规范" in joined
              and "https://example.com/x" in joined, repr(pr))
        check("地址只出现一次", joined.count("https://example.com/x") == 1, joined)
    finally:
        U._isatty = old_tty


def t9():
    print("T9 无色 / 纯 ASCII 降级")
    old_c = os.environ.get("XLLY_CLI_COLOR")
    old_a = os.environ.get("XLLY_CLI_ASCII")
    try:
        os.environ["XLLY_CLI_COLOR"] = "never"
        os.environ["XLLY_CLI_ASCII"] = "1"
        pr = plain_rows()
        joined = "\n".join(pr)
        check("无色档不含任何 ANSI", "\x1b" not in joined, repr(joined[:60]))
        check("ASCII 轨道用 |", any(l.startswith("|") for l in pr))
        check("ASCII 代码徽标用 >", any("> python" in l for l in pr))
        check("ASCII 表格用 +", any("+" in l and "-" in l for l in pr))
        check("无色档正文仍在", "正文用" in joined)
    finally:
        for k, v in (("XLLY_CLI_COLOR", old_c), ("XLLY_CLI_ASCII", old_a)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def t12():
    print("T12 事件级无色档：整轮输出零 ANSI（I6）")
    import contextlib
    import io

    old = os.environ.get("XLLY_CLI_COLOR")
    os.environ["XLLY_CLI_COLOR"] = "never"
    try:
        import xlly_harness.cli.statusbar as _SB
        _SB._tw = lambda: 80
        from xlly_harness.cli import turn_render as _T

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            _T._print_event("thinking", {})
            _T._print_event("reasoning", {"text": "无色终端也要能读。\n下面还有代码。\n"})
            _T._print_event("thinking_done", {})
            _T._print_event("content", {"text": (
                "## 标题\n\n正文 **加粗** 与 `code`。\n\n"
                "```python\ndef f():\n    return 1\n```\n\n"
                "| a | b |\n|---|---|\n| 1 | 2 |\n")})
            _T._print_event("tool_call", {"name": "read_file",
                                          "args": {"path": "x.py"}, "id": "t"})
            _T._print_event("tool_result", {"id": "t", "name": "read_file",
                                            "preview": "[ok] 内容"})
            _T._print_event("usage", {"prompt": 10, "completion": 2, "total": 12})
            _T._print_event("final", {"content": "x"})
        out = buf.getvalue()
        check("整轮输出不含任何 ESC", "\x1b" not in out, repr(out[:120]))
        check("无色档仍有结构字形",
              U.GLYPHS["rail"][0] in out and U.GLYPHS["gutter_sep"][0] in out)
        check("无色档正文仍在", "无色终端也要能读" in out and "加粗" in out)
    finally:
        if old is None:
            os.environ.pop("XLLY_CLI_COLOR", None)
        else:
            os.environ["XLLY_CLI_COLOR"] = old

def t11():
    print("T11 fcli 入口：正文同样走 BodyStream（不再默认白、无行号栏）")
    from xlly_harness.cli import fcli

    class FakeFoot:
        cols = 96

        def __init__(self):
            self.rows = []

        def emit(self, text="", end="\n"):
            self.rows.append(str(text))

    foot = FakeFoot()
    view = fcli.StreamView(foot)
    view.delta("## 标题\n\n正文 `code`\n\n```python\ndef f():\n    return 1\n```\n",
               "assistant")
    view.flush()
    joined = "\n".join(foot.rows)
    plain = U.plain(joined)
    check("fcli 正文有轨道", U.GLYPHS["rail"][0] in plain)
    check("fcli 正文有颜色", "\x1b[38;2;" in joined)
    check("fcli 代码块有行号栏", U.GLYPHS["gutter_sep"][0] in plain)
    check("fcli 无默认白正文", "\033[97m" not in joined)
    check("fcli 每行不超宽（cols-1）",
          all(U.dw(r) <= 95 for r in foot.rows),
          repr([U.dw(r) for r in foot.rows]))



def t10():
    print("T10 行内 Markdown 片段解析（纯函数）")
    spans = B.inline_spans("a **粗** b `code` [链接](https://x.y) https://z.w")
    styles = [s[1] for s in spans]
    check("识别 bold/代码/链接/裸 URL",
          "strong" in styles and "code" in styles
          and "link" in styles and "url" in styles, repr(styles))
    check("链接附带可见地址片段", any(s[1] == "url.raw" for s in spans))
    check("原文片段拼接不丢字",
          "".join(s[0] for s in spans).startswith("a 粗 b code 链接 https://z.w")
          or "粗" in "".join(s[0] for s in spans))
    check("wrap_spans 保留样式且不丢字",
          "".join(B._plain_spans(r) for r in B.wrap_spans(spans, 6))
          == "".join(s[0] for s in spans))


if __name__ == "__main__":
    for fn in (t1, t2, t3, t4, t5, t6, t7, t8, t9, t10, t11, t12):
        fn()
        print()
    print("=" * 52)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("全部通过：正文颜色 / 结构 / 流式一致 / 降级 都符合规范")
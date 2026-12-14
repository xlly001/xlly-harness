#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CLI 输出设计总演示（CLI 输出规范 v1 · 见 docs/CLI-OUTPUT-SPEC.md）。

把规范里的每一层都真跑一遍，方便肉眼看效果、也方便截图存档：

    [1] 调色板   —— 全部角色色 + 十六进制 + 语义
    [2] 字形表   —— Unicode / ASCII 双套
    [3] 一整轮   —— 用户输入 -> 思考 -> 工具 -> 正文（标题/列表/引用/
                    代码行号栏/表格）-> 回合总结，走真实事件渲染链路
    [4] 窄屏     —— 同一段正文在 56 列下的降级（表格改键值对）

用法::

    python demos/cli_output_design.py                # 全部
    python demos/cli_output_design.py palette        # 只看调色板
    python demos/cli_output_design.py turn narrow    # 只看这两节
    python demos/cli_output_design.py --cols 120     # 指定宽度
    python demos/cli_output_design.py --plain        # 无色降级演示
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HARNESS = os.path.join(ROOT, "xlly-harness")
for _p in (HARNESS, os.path.join(ROOT, "runtime", "py-libs")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

ARGV = [a for a in sys.argv[1:] if not a.startswith("--")]
COLS = 96
for _i, _a in enumerate(sys.argv):
    if _a == "--cols" and _i + 1 < len(sys.argv):
        try:
            COLS = max(40, int(sys.argv[_i + 1]))
        except ValueError:
            pass
PLAIN = "--plain" in sys.argv

if PLAIN:
    os.environ["XLLY_CLI_COLOR"] = "never"
else:
    os.environ.setdefault("XLLY_FORCE_COLOR", "1")
    os.environ.setdefault("COLORTERM", "truecolor")
    os.environ.setdefault("TERM", "xterm-256color")
os.environ.setdefault("XLLY_DATA", os.path.join(ROOT, "data"))
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

from xlly_harness.cli import widths as _W  # noqa: E402

_W.term_width = lambda fallback=60: COLS          # 演示固定宽度，方便截图对比

from xlly_harness.cli import ui_spec as U  # noqa: E402

SEP = U.paint(U.glyph("horiz") * min(COLS, 76), "hud.line")


def sec(title):
    print()
    print(SEP)
    print("  " + U.style(title, "accent", bold=True))
    print(SEP)


def palette():
    sec("[1] 调色板：角色 -> 颜色（颜色 + 语义双编码）")
    groups = [
        ("正文 / 角色", ["text", "text.strong", "text.dim", "text.faint",
                       "rail", "user", "think.text", "think.edge"]),
        ("状态", ["ok", "warn", "error", "info", "accent", "magic"]),
        ("标题", ["heading1", "heading2", "heading3", "heading4"]),
        ("行内 / 表格", ["inline.code", "link", "bullet", "quote",
                        "table.header", "table.border"]),
        ("代码", ["code.num", "code.num.key", "code.sep", "code.python",
                 "code.shell", "code.js", "code.data", "code.web",
                 "code.default"]),
        ("工具类别", ["tool.cmd", "tool.read", "tool.write", "tool.net",
                     "tool.env", "tool.phone", "tool.memory",
                     "tool.config", "tool.agent", "tool.render"]),
    ]
    for gname, roles in groups:
        print()
        print("  " + U.style(gname, "text.dim"))
        for r in roles:
            spec = U.ROLES[r]
            hexv = "#%02X%02X%02X" % tuple(spec["rgb"])
            print("   " + U.style(U.glyph("rail"), r) + " "
                  + U.paint(r.ljust(14), "text")
                  + U.paint(hexv, "text.faint") + "  "
                  + U.style(spec["desc"], r)
                  + U.paint("   " + "示例 0.31s · 12 行 · ok", "text.dim"))
    print()
    print("  " + U.style("当前色深档位：%s（XLLY_CLI_COLOR 可强制 "
                         "truecolor/256/16/never）" % U.level_name(), "text.dim"))


def glyphs():
    sec("[2] 字形表：颜色之外的第二重编码")
    names = ["rail", "bullet", "quote", "heading", "code_badge",
             "gutter_sep", "cont", "tool_dot", "result", "arrow",
             "ok", "cross", "warn", "top", "vert", "horiz"]
    for i in range(0, len(names), 4):
        row = []
        for nm in names[i:i + 4]:
            uni, asc = U.GLYPHS[nm]
            row.append("%-10s %s   ascii %-4s" % (nm, uni, asc))
        print("  " + U.paint("   ".join(row), "text.dim"))


def turn():
    sec("[3] 一整轮：用户输入 -> 思考 -> 工具 -> 正文 -> 回合总结")
    from xlly_harness.cli import statusbar as _SB
    _SB._tw = lambda: COLS
    from xlly_harness.cli.inputbox import _user_box
    from xlly_harness.cli import turn_render as T

    content = (
        "## 结论先行\n\n"
        "CLI 输出拆成 **角色（role）** 与 **版面（layout）** 两层：正文用暖白、"
        "次要信息用灰蓝，状态色只用绿/黄/红三种。详见 "
        "[输出规范](docs/CLI-OUTPUT-SPEC.md)。\n\n"
        "- 正文：`text` 暖白，比纯白柔和，久看不累\n"
        "- 行内代码：青色，和正文一眼区分\n"
        "- 代码块：左侧行号栏 + 语言徽标 + 语法色\n\n"
        "```python\n"
        "def render_gutter(lines, first_no=1, width=96):\n"
        "    \"\"\"给代码块加行号栏（每 5 行高亮一次）。\"\"\"\n"
        "    for i, line in enumerate(lines, first_no):\n"
        "        no = f\"{i:>4}\"\n"
        "        yield paint(no, \"code.num\") + \" | \" + line\n"
        "```\n\n"
        "| 层 | 颜色角色 | 用途 |\n"
        "| --- | --- | --- |\n"
        "| 正文 | text | 常规回答 |\n"
        "| 代码 | code.num / code.sep | 行号栏 |\n"
        "| 警告 | warn | 需要用户注意 |\n\n"
        "> 颜色只表达角色，不表达装饰；颜色 + 字形双编码，无色终端也能读。\n"
    )

    print(_user_box("帮我把 CLI 的输出做成彩色的：正文要有颜色，代码左侧要标行号。",
                    tag="你"))
    T._print_event("thinking", {"text": ""})
    T._print_event("reasoning", {"text": (
        "用户要的是「可读性」，不是花哨。\n"
        "先看现状：正文只染了左侧色带，文字还是终端默认白；代码块没有行号，和正文糊在一起。\n"
        "写。\n继续。\n"
        "方案：定一套角色色 + 版面栅格，正文加前景色，代码块加行号栏；"
        "最后保证无色终端可读。\n"
        "```python\n"
        "def think(line):\n"
        "    return line.strip()\n"
        "```\n")})
    T._print_event("thinking_done", {})
    T._print_event("step", {"n": 2})
    T._print_event("content", {"text": content})
    T._print_event("tool_call", {"name": "write_file", "args": {
        "path": "xlly_harness/cli/ui_spec.py", "content": "..."}, "id": "t1"})
    T._print_event("tool_result", {
        "id": "t1", "name": "write_file",
        "preview": "已写入 xlly_harness/cli/ui_spec.py（4821 字符）\n"
                   "检查：语法 OK · 行数 593 · 编码 UTF-8",
        "files": ["xlly_harness/cli/ui_spec.py"]})
    T._print_event("content", {"text": "代码块与表格都按规范渲染；**行号栏**每 5 行提亮一次。\n"})
    T._print_event("usage", {"prompt": 48210, "completion": 1420,
                             "total": 49630, "cache_hit": 39120})
    T._print_event("final", {"content": "done"})


def narrow():
    sec("[4] 窄屏降级：同一段正文 @ %d 列" % min(56, COLS))
    from xlly_harness.cli import body_render
    md = (
        "## 窄屏也一样读\n\n"
        "正文按显示宽度折行（中文算 2 列），**不会超宽**，表格放不下时降级成键值对。\n\n"
        "| 层 | 颜色角色 | 用途 |\n| --- | --- | --- |\n"
        "| 正文 | text | 常规回答 |\n| 代码 | code.num | 行号栏 |\n\n"
        "```python\ndef hello(name):\n    return f\"hi {name}\"\n```\n"
    )
    for row in body_render.render_text(md, cols=min(56, COLS)):
        print(row)


def rich_blocks():
    sec("[5] 富文本块（styled_output / render 输出）")
    from xlly_harness.cli import blocks_render as BR
    blocks = [
        {"type": "banner", "text": "整机体检报告",
         "subtitle": "MECHREVO WUJIE Series-X5SP4NAG · 2026-10-19 16:09",
         "color": "info"},
        {"type": "stat_group", "items": [
            {"label": "CPU 负载", "value": "8", "unit": "%"},
            {"label": "内存占用", "value": "41.5", "unit": "%"},
            {"label": "进程数", "value": "291", "unit": " 个"}]},
        {"type": "section", "title": "存储空间"},
        {"type": "table", "headers": ["盘", "总容量", "剩余", "已用"],
         "rows": [["C:", "195.3 GB", "30.7 GB", "84%"],
                  ["D:", "753.6 GB", "138 GB", "82%"],
                  ["E: (U盘)", "116.5 GB", "101.8 GB", "12.6%"]]},
        {"type": "callout", "kind": "warn", "title": "U 盘是 FAT32，硬伤",
         "text": "没有 Unix 权限位、单文件不能超 4GB、不支持符号链接。"
                 "长期跑便携版建议换 exFAT 或 NTFS。"},
    ]
    for line in BR.render_blocks(blocks, cols=COLS):
        print(line)


PARTS = {"palette": palette, "glyphs": glyphs, "turn": turn,
         "blocks": rich_blocks, "narrow": narrow}


def main():
    want = [a for a in ARGV if a in PARTS]
    if not want:
        want = ["palette", "glyphs", "turn", "blocks", "narrow"]
    print(U.style("XLLY CLI 输出设计 v%s" % U.SPEC_VERSION, "heading1", bold=True)
          + U.paint("   %s 列 · %s" % (COLS, U.level_name()), "text.dim"))
    for k in want:
        PARTS[k]()
    print()
    print(SEP)


if __name__ == "__main__":
    main()
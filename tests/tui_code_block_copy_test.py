# -*- coding: utf-8 -*-
"""代码块级复制：多块同屏不串、只复制块内正文、折叠时仍复制全文。

[2026-11-07 用户需求]
  正文里的每个 Markdown 代码块都要有自己的复制按钮，命中的是「这一块」，
  不是整条消息。按钮复用消息级复制胶囊的绘制与命中几何。

运行：python tests/tui_code_block_copy_test.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

os.environ["XLLY_FORCE_COLOR"] = "1"
os.environ.setdefault("COLORTERM", "truecolor")

from xlly_harness.cli import tui_app as V        # noqa: E402
from xlly_harness.cli import tui_loop as L       # noqa: E402
from xlly_harness.cli import ui_spec as U        # noqa: E402
from xlly_harness.cli.tui_i18n import _MESSAGES  # noqa: E402
from xlly_harness.cli.tui_msgview import (       # noqa: E402
    _conv_bottom, code_blocks_of, copy_pill_geometry,
)
from tui_app_test import _app                   # noqa: E402

FAILS = []
FENCE = "`" * 3

TEXT = (
    "前言\n\n"
    + FENCE + "python\nprint(1)\nprint(2)\n" + FENCE + "\n\n"
    + "中间\n\n"
    + FENCE + "diff\n-a\n+b\n" + FENCE + "\n"
)


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _render(text, hover=True):
    app, _c, _t = _app()
    app.st.msgs = [V.Msg("assistant", text)]
    if hover:
        app.st._conv_hover = (0, "assistant")
    V.render_frame(app.st, 100, 34)
    g = app._conversation_geom()
    # 触发一次与点击完全同源的几何构建，把 `_code_pills` 的行号填好。
    copy_pill_geometry(app.st, g["w"], 0, g["top"], g["conv_h"])
    pills = [p for p in app.st._code_pills if p.get("row") and p.get("code")]
    return app, g, pills


def main():
    print("== 多块同屏：命中不串 ==")
    app, g, pills = _render(TEXT)
    check("识别到 2 个代码块胶囊", len(pills) == 2, len(pills))
    if len(pills) != 2:
        return 1
    codes = [p["code"] for p in pills]
    check("第 1 块只含自己的正文", codes[0] == "print(1)\nprint(2)", codes[0])
    check("第 2 块只含自己的正文", codes[1] == "-a\n+b", codes[1])
    check("两块行号不同（不会画在同一行）",
          pills[0]["row"] != pills[1]["row"],
          (pills[0]["row"], pills[1]["row"]))

    x1 = g["m"] + g["w"]
    for i, p in enumerate(pills):
        hit = app._copy_pill_at(app.st, x1, p["row"])
        check("第 %d 块胶囊命中自己" % (i + 1),
              hit is not None and hit[0] == "block" and hit[2] == p["code"],
              hit)
    # 块 1 的行号上绝不能命中块 2
    hit1 = app._copy_pill_at(app.st, x1, pills[0]["row"])
    check("块 1 行不会串到块 2", hit1 is not None and hit1[2] == codes[0], hit1)
    # 两块之间的普通行不是胶囊
    gap_row = (pills[0]["row"] + pills[1]["row"]) // 2
    if gap_row not in (pills[0]["row"], pills[1]["row"]):
        check("块间普通行不触发复制", app._copy_pill_at(
            app.st, x1, gap_row) is None, gap_row)

    # 消息级胶囊仍在最后一行，类型是 msg
    label, pw, msg_row = copy_pill_geometry(
        app.st, g["w"], 0, g["top"], g["conv_h"])
    hitm = app._copy_pill_at(app.st, x1, msg_row)
    check("消息级胶囊仍可用", hitm is not None and hitm[0] == "msg", hitm)

    print("== 点击复制：写入的是该块正文 ==")
    copied = []
    old = L.write_clipboard
    L.write_clipboard = lambda t: copied.append(t)
    try:
        cols, rows = app._size()
        app._click_conversation(app.st, cols, rows, x1, pills[1]["row"])
        check("点第 2 块只复制第 2 块", copied == ["-a\n+b"], copied)
        app._click_conversation(app.st, cols, rows, x1, pills[0]["row"])
        check("点第 1 块只复制第 1 块",
              copied == ["-a\n+b", "print(1)\nprint(2)"], copied)
    finally:
        L.write_clipboard = old

    print("== 折叠/截断：复制完整原文 ==")
    long_code = "\n".join("line_%02d" % i for i in range(20))
    long_text = "长块\n\n" + FENCE + "python\n" + long_code + "\n" + FENCE + "\n"
    _a2, _g2, p2 = _render(long_text)
    check("长块生成 1 个胶囊", len(p2) == 1, len(p2))
    if p2:
        got = p2[0]["code"].splitlines()
        check("折叠显示也复制全部 20 行", len(got) == 20, len(got))
        check("首尾行正确", got[0] == "line_00" and got[-1] == "line_19",
              (got[0], got[-1]))

    print("== diff 块：保留 +/- 标记 ==")
    _a3, _g3, p3 = _render("对比\n\n" + FENCE + "diff\n-old\n+new\n" + FENCE + "\n")
    check("diff 块复制保留增删标记",
          len(p3) == 1 and p3[0]["code"] == "-old\n+new",
          p3[0]["code"] if p3 else None)

    print("== 多语言 ==")
    for key in ("code.copy", "code.copied", "code.copy_empty", "code.copy_failed"):
        check("%s 有 zh/en 翻译" % key,
              key in _MESSAGES and {"zh", "en"} <= set(_MESSAGES[key]),
              _MESSAGES.get(key))

    print("== 非助手消息不画块胶囊 ==")
    app4, _c4, _t4 = _app()
    app4.st.msgs = [V.Msg("user", "```\nx\n```")]
    app4.st._conv_hover = (0, "user")
    V.render_frame(app4.st, 100, 30)
    g4 = app4._conversation_geom()
    _conv_bottom(app4.st, g4["w"], g4["conv_h"])
    check("用户消息不产生代码块胶囊",
          not [p for p in getattr(app4.st, "_code_pills", [])
               if p.get("code")])

    print()
    if FAILS:
        print("FAILED: %d" % len(FAILS))
        for n in FAILS:
            print("  - " + n)
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())

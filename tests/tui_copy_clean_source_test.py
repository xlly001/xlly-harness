# -*- coding: utf-8 -*-
"""复制源必须取「内容行」，不许把 UI 覆盖物带进剪贴板。

[2026-11-08 用户四条修复 ① / ④]
  ① 渲染层 `_hover_overlay` 是**装饰**层：悬停底色 + 「复制」/「复制代码」
     胶囊都会改显示字符串（胶囊还会截断正文、在行尾追加标签）。拖选复制
     原来读的是渲染行，于是剪贴板里混进「复制」两个字。
     修法不是"复制后删字符串"，而是给渲染层暴露 `decorate=False` 的内容
     出口（`_msg_lines` 的产物）；字符串清理下次加个图标照样会漏。
  ④ 「复制」胶囊只在悬停时画得出来，但点击判定也依赖 `_conv_hover`：
     没先悬停直接点（冷点）什么也不发生，点击还会被助手分支静默吞掉。
     现在改为从对话命中图直接判定行归属。

运行：python tests/tui_copy_clean_source_test.py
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
from xlly_harness.cli.tui_msgview import copy_pill_geometry  # noqa: E402
from tui_app_test import _app                   # noqa: E402

FAILS = []
FENCE = "`" * 3
BODY = "第二段文字，这里应该完整取出来才对。"
CODE_TEXT = ("前言\n\n" + FENCE + "python\nprint(1)\nprint(2)\n"
             + FENCE + "\n")


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _row_of(app, needle):
    cols, rows = app._size()
    frame = V.render_frame(app.st, cols, rows)
    plain = [U.plain(x) for x in frame]
    return next(i + 1 for i, ln in enumerate(plain) if needle in ln)


def _drag_rows(app, y0, y1):
    """从 y0 行首拖到 y1 行尾（整行选区），然后松手。"""
    g = app._conversation_geom()
    x0 = g["m"] + 1
    x1 = g["m"] + g["w"]
    app.handle_key(("mouse_click", x0, y0))
    app.handle_key(("mouse_drag", x1, y1))
    app.handle_key(("mouse_release", x1, y1))


def _patch_clip(copied):
    old = L.write_clipboard
    L.write_clipboard = lambda text: (copied.append(text), True)[1]
    return old


def main():
    copied = []
    old_clip = _patch_clip(copied)
    try:
        print("== ① 普通消息：拖选复制不带「复制」胶囊 ==")
        app, _c, _t = _app()
        app.st.msgs = [V.Msg("assistant", BODY)]
        app.st._conv_hover = (0, "assistant")   # 胶囊真的画在屏幕上
        row = _row_of(app, "第二段")
        _drag_rows(app, row, row)
        got = copied[-1] if copied else ""
        print("     实际复制文本: %r" % got)
        check("不含胶囊文字「复制」", "复制" not in got, got)
        check("正文完整", "第二段文字" in got and got.rstrip().endswith("才对。"),
              got)
        check("与正文逐字一致（没有被挤出的空白/标签）", got == BODY, got)

        print("== ① 代码块：拖选复制不带「复制」/「复制代码」 ==")
        app2, _c2, _t2 = _app()
        app2.st.msgs = [V.Msg("assistant", CODE_TEXT)]
        app2.st._conv_hover = (0, "assistant")
        r_badge = _row_of(app2, "python")
        r_last = _row_of(app2, "print(2)")
        _drag_rows(app2, r_badge, r_last)
        got2 = copied[-1] if copied else ""
        print("     实际复制文本: %r" % got2)
        check("不含「复制」胶囊文字", "复制" not in got2, got2)
        check("不含「复制代码」", "复制代码" not in got2, got2)
        check("代码正文完整", "print(1)" in got2 and "print(2)" in got2, got2)
        check("代码块徽标行被整行丢弃", "▸" not in got2, got2)

        print("== ④ 冷点：没悬停过也能点消息级胶囊 ==")
        app3, _c3, _t3 = _app()
        app3.st.msgs = [V.Msg("assistant", BODY)]
        app3.st._conv_hover = (0, "assistant")
        _row_of(app3, "第二段")
        g3 = app3._conversation_geom()
        _label, _pw, mrow = copy_pill_geometry(
            app3.st, g3["w"], 0, g3["top"], g3["conv_h"])
        app3.st._conv_hover = None              # 冷点：没有任何悬停状态
        _cols3, _rows3 = app3._size()
        V.render_frame(app3.st, _cols3, _rows3)
        g3 = app3._conversation_geom()
        cols3, rows3 = app3._size()
        before = len(copied)
        app3._click_conversation(app3.st, cols3, rows3,
                                 g3["m"] + g3["w"], mrow)
        check("冷点点击产生了一次复制", len(copied) > before, len(copied))
        got3 = copied[-1] if copied else ""
        print("     实际复制文本: %r" % got3)
        check("复制到的是正文", "第二段文字" in got3, got3)
        check("正文里不含胶囊", "复制" not in got3, got3)

        print("== ④ 冷点：没悬停过也能点代码块胶囊 ==")
        app4, _c4, _t4 = _app()
        app4.st.msgs = [V.Msg("assistant", CODE_TEXT)]
        app4.st._conv_hover = (0, "assistant")
        _row_of(app4, "python")
        g4 = app4._conversation_geom()
        copy_pill_geometry(app4.st, g4["w"], 0, g4["top"], g4["conv_h"])
        brows = [p["row"] for p in app4.st._code_pills
                 if p.get("row") and p.get("code")]
        check("悬停时登记到 1 个代码块胶囊", len(brows) == 1, brows)
        app4.st._conv_hover = None              # 冷点
        _cols4, _rows4 = app4._size()
        V.render_frame(app4.st, _cols4, _rows4)
        cols4, rows4 = app4._size()
        before = len(copied)
        if brows:
            app4._click_conversation(app4.st, cols4, rows4,
                                     g4["m"] + g4["w"], brows[0])
        check("冷点点击代码块胶囊能复制", len(copied) > before, len(copied))
        got4 = copied[-1] if copied else ""
        print("     实际复制文本: %r" % got4)
        check("复制的是该块正文", got4 == "print(1)\nprint(2)", got4)
    finally:
        L.write_clipboard = old_clip

    print("\n" + ("全部通过" if not FAILS else "失败 %d 项：%s"
                                % (len(FAILS), ", ".join(FAILS))))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""实底胶囊拆角色：`sel.solid` 与 `sel` 互不越界（2026-11-10 用户批准）。

背景：把胶囊（标题栏 Esc、代码块/消息复制按钮）回退 0.44 的亮橙 + 深字，
但「选中行只换背景、前景一字节不动」的契约必须原样保留。做法是拆出独立
角色 `sel.solid` / `sel.solid.text`，`sel` / `sel.text` 一个字节都不动。

本文件钉住用户四条条件里的第 1 条——**双向负向对照**：

  A. 改 `sel.solid` 的配色 → 选中行（`bg="sel"` 的行、`tui_roles.focus()`
     的行）快照逐字节不变，胶囊快照必须变；
  B. 改 `sel` 的配色       → 胶囊快照逐字节不变，选中行快照必须变。

另钉住：0.44 原值（暗 `#E8955A` / 浅 `#FFC46B`）、16 色映射（`30` + `43`）、
mono 档不写 SGR（有意与 0.44 一致，不做反显）、胶囊/反例的对比度算式。

运行：cd xlly-harness && python tests/tui_solid_capsule_test.py
"""
import contextlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ["XLLY_FORCE_COLOR"] = "1"

from xlly_harness.cli import tui_msgview as MV  # noqa: E402
from xlly_harness.cli import tui_roles as R  # noqa: E402
from xlly_harness.cli import tui_text as T  # noqa: E402
from xlly_harness.cli import ui_spec as U  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + detail if detail else ""))
    if not cond:
        FAILS.append(name)


@contextlib.contextmanager
def level(name):
    old = os.environ.get("XLLY_CLI_COLOR")
    os.environ["XLLY_CLI_COLOR"] = name
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("XLLY_CLI_COLOR", None)
        else:
            os.environ["XLLY_CLI_COLOR"] = old


@contextlib.contextmanager
def theme(name):
    old = U.theme_name()
    U.set_theme(name)
    try:
        yield
    finally:
        U.set_theme(old)


@contextlib.contextmanager
def patched(table, role, rgb):
    """临时改某个颜色角色（只改 rgb，保留其余键），退出时还原。"""
    old = dict(table[role])
    table[role]["rgb"] = rgb
    try:
        yield
    finally:
        table[role].clear()
        table[role].update(old)


# ── 待测入口：两个实底胶囊 ─────────────────────────────────────────────
def capsule():
    return (T.esc_chip() + "|"
            + MV._paint_copy_pill("body", " copy ", 6, 20))


# ── 选中行：两条既有路径，都**不许**被胶囊角色影响 ─────────────────────
def selected_row_fixed():
    """footer/弹窗那类显式 `bg="sel"` 的选中行（前景由调用方给）。"""
    return U.style("设置", "text", bg="sel")


def selected_row_focus():
    """菜单/按钮那类 `tui_roles.focus()` 的选中行（底色按前景亮度挑）。"""
    return R.focus("设置", "text")


# ── WCAG 对比度（与清单 §4.1 同一条公式）──────────────────────────────
def _lin(c):
    c = c / 255.0
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def _lum(rgb):
    r, g, b = (_lin(x) for x in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(fg, bg):
    hi, lo = sorted((_lum(fg), _lum(bg)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def t1():
    print("T1 0.44 原值与既有角色：sel 一个字节都不动")
    dark_bg = U.BG_ROLES["sel"]["rgb"]
    dark_fg = U.ROLES["sel.text"]["rgb"]
    check("暗色 sel 仍为 #8F4A0C", dark_bg == (0x8F, 0x4A, 0x0C),
          "%02X%02X%02X" % dark_bg)
    check("暗色 sel.text 仍为 #F2F5F9", dark_fg == (0xF2, 0xF5, 0xF9),
          "%02X%02X%02X" % dark_fg)
    check("暗色 sel.solid == 0.44 亮橙 #E8955A",
          U.BG_ROLES["sel.solid"]["rgb"] == (0xE8, 0x95, 0x5A))
    check("暗色 sel.solid.text == 0.44 深字 #1B222C",
          U.ROLES["sel.solid.text"]["rgb"] == (0x1B, 0x22, 0x2C))
    with theme("light"):
        # 浅色主题不修改 BG_ROLES 本体，而是经 _THEME_* 覆盖层生效，
        # 故这里读 role_spec（带覆盖），不能直接读表。
        check("浅色 sel 仍为 #F0B27A",
              U.role_spec("sel", bg=True)[0] == (0xF0, 0xB2, 0x7A))
        check("浅色 sel.text 仍为 #1B222C",
              U.role_spec("sel.text")[0] == (0x1B, 0x22, 0x2C))
        check("浅色 sel.solid == 0.44 浅橙 #FFC46B",
              U.role_spec("sel.solid", bg=True)[0] == (0xFF, 0xC4, 0x6B))
        check("浅色 sel.solid.text == #1B222C",
              U.role_spec("sel.solid.text")[0] == (0x1B, 0x22, 0x2C))


def t2():
    print("T2 渲染出口：胶囊确实读 sel.solid / sel.solid.text")
    with theme("dark"), level("truecolor"):
        got = capsule()
        want = "\x1b[38;2;27;34;44;48;2;232;149;90;1m"
        check("暗色胶囊 SGR = 深字 + 亮橙 + 加粗",
              got.count(want) == 2, repr(got[:60]))
        check("胶囊不含旧角色组合（97 + 深橙 88/8F4A0C）",
              "38;2;242;245;249" not in got and "48;2;143;74;12" not in got)
    with theme("light"), level("truecolor"):
        got = capsule()
        want = "\x1b[38;2;27;34;44;48;2;255;196;107;1m"
        check("浅色胶囊 SGR = 深字 + 0.44 浅橙",
              got.count(want) == 2, repr(got[:60]))
    with theme("dark"), level("16"):
        got = capsule()
        check("16 色档胶囊 = 30（深字）+ 43（黄底）+ 1",
              got.count("\x1b[30;43;1m") == 2, repr(got[:40]))
    with theme("dark"), level("none"):
        got = capsule()
        check("mono 档胶囊退化为纯文本（不写 SGR，不做反显）",
              "\x1b" not in got and " Esc " in got, repr(got))


def t3():
    print("T3 负向对照 A：改 sel.solid → 选中行逐字节不变、胶囊必须变")
    with theme("dark"), level("truecolor"):
        cap0, row0, foc0 = capsule(), selected_row_fixed(), selected_row_focus()
        with patched(U.BG_ROLES, "sel.solid", (0x12, 0x34, 0x56)):
            cap1 = capsule()
            check("胶囊跟着 sel.solid 变", cap1 != cap0)
            check("选中行（bg=sel）逐字节不变",
                  selected_row_fixed() == row0)
            check("选中行（focus）逐字节不变",
                  selected_row_focus() == foc0)
        with patched(U.ROLES, "sel.solid.text", (0xEE, 0xDD, 0xCC)):
            check("胶囊字色跟着 sel.solid.text 变", capsule() != cap0)
            check("选中行（bg=sel）前景不跟着变",
                  selected_row_fixed() == row0)


def t4():
    print("T4 负向对照 B：改 sel → 胶囊逐字节不变、选中行必须变")
    with theme("dark"), level("truecolor"):
        cap0, row0 = capsule(), selected_row_fixed()
        with patched(U.BG_ROLES, "sel", (0x00, 0x77, 0x33)):
            check("胶囊不跟着 sel 变", capsule() == cap0)
            check("选中行（bg=sel）跟着 sel 变",
                  selected_row_fixed() != row0)
        with patched(U.ROLES, "sel.text", (0x00, 0x11, 0x22)):
            check("胶囊不跟着 sel.text 变", capsule() == cap0)
    with theme("light"), level("truecolor"):
        cap0 = capsule()
        with patched(U.BG_ROLES, "sel", (0x00, 0x77, 0x33)):
            check("浅色：胶囊不跟着 sel 变", capsule() == cap0)


def t5():
    print("T5 对比度算式：胶囊可读，反例留在文档里")
    dark_fg = U.ROLES["sel.solid.text"]["rgb"]
    dark_bg = U.BG_ROLES["sel.solid"]["rgb"]
    light_fg = U._LIGHT_FG["sel.solid.text"][0]
    light_bg = U._LIGHT_BG["sel.solid"][0]
    c_dark = contrast(dark_fg, dark_bg)
    check("暗色胶囊 #1B222C on #E8955A = 6.77:1", abs(c_dark - 6.77) < 0.02,
          "%.2f:1" % c_dark)
    c_light = contrast(light_fg, light_bg)
    check("浅色胶囊 #1B222C on #FFC46B = 10.18:1", abs(c_light - 10.18) < 0.02,
          "%.2f:1" % c_light)
    check("反例 1：text #D8E8F2 on 亮橙 = 1.89:1",
          abs(contrast(U.ROLES["text"]["rgb"], dark_bg) - 1.89) < 0.02)
    check("反例 2：text.dim #93A1B5 on 亮橙 = 1.11:1",
          abs(contrast(U.ROLES["text.dim"]["rgb"], dark_bg) - 1.11) < 0.02)
    with theme("light"):
        white = (0xFF, 0xFF, 0xFF)
        check("反例 3：0.44 浅色白字压浅橙 = 1.57:1",
              abs(contrast(white, U._LIGHT_BG["sel.solid"][0]) - 1.57) < 0.02)
    check("胶囊对比度 ≥ 4.5（WCAG AA 正文）", min(c_dark, c_light) >= 4.5,
          "%.2f / %.2f" % (c_dark, c_light))


if __name__ == "__main__":
    for fn in (t1, t2, t3, t4, t5):
        fn()
        print()
    print("=" * 52)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("胶囊与选中行角色已隔离：双向负向对照全部通过")

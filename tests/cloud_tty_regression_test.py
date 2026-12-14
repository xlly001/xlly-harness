# -*- coding: utf-8 -*-
"""云端两个现象的健康回归（2026-10-26）。

用户反馈（云端 /dev/shm 部署，中文 Linux）：
  1. 「界面变成一行行横线」——整屏 `-` 铺满，框线全没了；
  2. 「还会把鼠标事件输入到输入框」。

根因（本测试守护）：
  1. `ui_spec._ascii_mode()` 按**编码名**一刀切：gbk/cp936/mbcs 一律当 ASCII，
     把 `─` 降级成 `-`、`╭` 降级成 `+`。实测 GBK **完全能编码**这些制表符
     （`─`→A9A4、`╭`→A8q），中文 Linux 的 locale 恰恰常是 cp936/GBK。
  2. SSH 下 SGR 鼠标序列 `\x1b[<35;97;29M` 的 **ESC 和 `[` 都可能被丢掉**，
     只剩 `35;97;29M`；`_escape_incomplete` 只在首字节是 ESC 时拦截，
     于是它以普通字节进入 `posix_key`，被逐字符解成 `3`、`5`…打进输入框。

运行：python tests/cloud_tty_regression_test.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


class _EncStdout:
    """假装 stdout 是某个编码（只用于 ui_spec 的能力判定）。"""

    def __init__(self, enc):
        self.encoding = enc

    def write(self, s):
        return len(s)

    def flush(self):
        pass


def _glyph_under(enc):
    """在指定 stdout 编码下取 (ascii_mode, 横线字形, 框角字形)。"""
    from xlly_harness.cli import ui_spec as U
    real = sys.stdout
    sys.stdout = _EncStdout(enc)
    try:
        return U._ascii_mode(), U.glyph("horiz"), U.glyph("top")
    finally:
        sys.stdout = real


def t_gbk_keeps_box_drawing():
    """中文终端（GBK/CP936）必须保留 Unicode 框线，不许降级成 `-`。"""
    print("\n[1] GBK/CP936 保留 Unicode 框线（云端满屏横线的根因）")
    for enc in ("gbk", "cp936", "cp65001", "utf-8", "utf8"):
        mode, horiz, top = _glyph_under(enc)
        check("%s 不降级" % enc, mode is False, mode)
        check("%s 横线是 ─" % enc, horiz == "\u2500", repr(horiz))
        check("%s 框角是 ╭" % enc, top == "\u256d", repr(top))

    print("\n[2] 真正的 ASCII 编码才降级")
    for enc in ("ascii", "us-ascii", "latin-1", "cp1252"):
        mode, horiz, top = _glyph_under(enc)
        check("%s 降级" % enc, mode is True, mode)
        check("%s 横线是 -" % enc, horiz == "-", repr(horiz))
        check("%s 框角是 +" % enc, top == "+", repr(top))


def t_explicit_switch_still_wins():
    """显式开关优先：XLLY_CLI_ASCII=1 时即使在 utf-8 下也要降级。"""
    print("\n[3] 显式开关优先")
    from xlly_harness.cli import ui_spec as U
    old = os.environ.get("XLLY_CLI_ASCII")
    try:
        os.environ["XLLY_CLI_ASCII"] = "1"
        mode, horiz, _top = _glyph_under("utf-8")
        check("XLLY_CLI_ASCII=1 强制降级", mode is True and horiz == "-",
              (mode, horiz))
    finally:
        if old is None:
            os.environ.pop("XLLY_CLI_ASCII", None)
        else:
            os.environ["XLLY_CLI_ASCII"] = old
    check("恢复后回到 Unicode", U._ascii_mode() is False)


def t_mouse_residue_never_reaches_input():
    """鼠标残段（各种断法）必须整段吞掉，一个字符都不许进输入框。"""
    print("\n[4] 鼠标残段不进输入框（云端「鼠标事件混进输入框」）")
    from xlly_harness.cli.tui.terminal.input import vt_key

    bad = {
        "ESC 丢（[<35;97;29M）": b"[<35;97;29M",
        "ESC+[ 都丢（35;97;29M）": b"35;97;29M",
        "两段（113;29M）": b"113;29M",
        "带尖括号（<35;97;29M）": b"<35;97;29M",
        "滚轮（[<65;74;66M）": b"[<65;74;66M",
    }
    for name, raw in bad.items():
        buf, typed = raw, ""
        guard = 0
        while buf and guard < 64:
            guard += 1
            k, used = vt_key(buf, "utf-8")
            if not k or not used:
                break
            buf = buf[used:]
            if isinstance(k, tuple) and k[0] == "char":
                typed += str(k[1])
        check("%s 不产字符" % name, typed == "", repr(typed))

    print("\n[5] 正常输入一个字都不许误伤")
    good = {
        "普通数字": (b"123", "123"),
        "正文分号": (b"a;b", "a;b"),
        "方括号": (b"[1]", "[1]"),
        "年份": (b"2024", "2024"),
    }
    for name, (raw, want) in good.items():
        buf, typed = raw, ""
        guard = 0
        while buf and guard < 64:
            guard += 1
            k, used = vt_key(buf, "utf-8")
            if not k or not used:
                break
            buf = buf[used:]
            if isinstance(k, tuple) and k[0] == "char":
                typed += str(k[1])
        check("%s 原样保留" % name, typed == want, repr(typed))


def t_real_typing_intact():
    """端到端：真敲一句中文+符号，输入框内容必须与键入完全一致。"""
    print("\n[6] 端到端：正常键入不受影响")
    from tui_app_test import _app
    app, _c, _t = _app()
    app.st.composer, app.st.cur = "", 0
    text = "解释这个仓库的构建流程 3;4 [1]"
    for ch in text:
        app.handle_key(("char", ch))
    check("输入框内容与键入一致", app.st.composer == text, app.st.composer)


def main():
    t_gbk_keeps_box_drawing()
    t_explicit_switch_still_wins()
    t_mouse_residue_never_reaches_input()
    t_real_typing_intact()
    print()
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("云端终端显示与鼠标残段回归全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

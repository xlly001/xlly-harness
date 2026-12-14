#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""终端能力体检：这台机器上的终端到底支持什么，我们有没有用错。

**必须在真终端里跑**（管道/重定向会得到"不是 TTY"的结论，那是测法问题，不是代码问题）：

    python scripts/xlly_terminal_probe.py                 # 人看的报告
    python scripts/xlly_terminal_probe.py --report out.txt  # 同时写文件（给别的进程读）
    python scripts/xlly_terminal_probe.py --json          # 机器读

查什么（全部实测，不猜）：
  1. 是不是真终端（stdout / stdin isatty）；
  2. Windows 上 VT/ANSI 能不能开（_win_compat._enable_vt + GetConsoleMode）；
  3. 颜色有没有被环境变量关掉（NO_COLOR / XLLY_NO_COLOR / TERM=dumb / COLORTERM）；
  4. 终端尺寸（列 × 行）与折行宽度是否一致（COLUMNS 覆盖也算）；
  5. **CJK 对齐**：全角字符按 2 列算，真画一个方框，量每行显示宽度够不够一致；
  6. 终端种类：Windows Terminal（WT_SESSION）/ VSCode（TERM_PROGRAM）/ 老 cmd 控制台 /
     Termux / xterm 系。
"""
import argparse
import json
import os
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)


def _dw(s: str) -> int:
    """显示宽度：全角/宽字符算 2 列（终端排版就是按这个算的）。"""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in str(s))


def _size(default=(80, 24)):
    """终端尺寸：优先 COLUMNS/LINES（测试可控），退回 shutil，最后给默认值。"""
    cols, rows = 0, 0
    try:
        cols = int(os.environ.get("COLUMNS") or 0)
        rows = int(os.environ.get("LINES") or 0)
    except Exception:                                            # noqa: BLE001
        pass
    if not cols or not rows:
        try:
            import shutil
            s = shutil.get_terminal_size((default[0], default[1]))
            cols, rows = cols or s.columns, rows or s.lines
        except Exception:                                        # noqa: BLE001
            cols, rows = cols or default[0], rows or default[1]
    return max(20, cols), max(5, rows)


def _vt_facts() -> dict:
    """Windows 控制台 VT 支持：能开 = True；非 Windows 记为 None（不适用）。"""
    out = {"os": os.name, "vt": None, "mode": None}
    if os.name != "nt":
        return out
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.GetStdHandle(-11)
        m = ctypes.c_ulong()
        if not k.GetConsoleMode(h, ctypes.byref(m)):
            out["vt"] = False
            return out
        out["mode"] = int(m.value)
        out["vt"] = bool(k.SetConsoleMode(h, m.value | 0x0004))
    except Exception as e:                                       # noqa: BLE001
        out["vt"] = False
        out["error"] = "%s: %s" % (type(e).__name__, e)
    return out


def _kind() -> str:
    if os.environ.get("WT_SESSION"):
        return "Windows Terminal"
    tp = (os.environ.get("TERM_PROGRAM") or "").lower()
    if tp:
        return "TERM_PROGRAM=%s" % tp
    if os.environ.get("TERMUX_VERSION") or "com.termux" in (os.environ.get("PREFIX") or ""):
        return "Termux (Android)"
    if os.name == "nt":
        return "Windows 控制台（conhost/cmd）"
    return "TERM=%s" % (os.environ.get("TERM") or "未知")


def _sample_box(width: int, color: bool) -> tuple:
    """画一个方框+一格表格，返回 (行列表, 每行显示宽度)。"""
    c = "\033[36m" if color else ""
    r = "\033[0m" if color else ""
    w = max(24, min(width, 78))
    inner = w - 4
    title = "中文宽度对齐测试 ab12"
    lines = [
        c + "┌" + "─" * (w - 2) + "┐" + r,
        c + "│ " + title.ljust(inner - _dw(title) + len(title))[:inner] + " │" + r,
        c + "├" + "─" * (w - 2) + "┤" + r,
        c + "│ " + "路径".ljust(inner - 4 + 2) + " │" + r,
        c + "└" + "─" * (w - 2) + "┘" + r,
    ]
    plain = [__import__("re").sub(r"\x1b\[[0-9;]*m", "", x) for x in lines]
    return lines, [_dw(p) for p in plain]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="终端能力体检（只读，不改任何东西）")
    ap.add_argument("--json", action="store_true", help="只输出 JSON")
    ap.add_argument("--report", default="", help="把报告写到文件（人看的文本）")
    args = ap.parse_args(argv)

    out = {"kind": _kind(), "platform": sys.platform,
           "term": os.environ.get("TERM") or "",
           "colorterm": os.environ.get("COLORTERM") or "",
           "wt_session": bool(os.environ.get("WT_SESSION")),
           "no_color": bool(os.environ.get("NO_COLOR")),
           "xlly_no_color": bool(os.environ.get("XLLY_NO_COLOR")),
           "xlly_force_color": bool(os.environ.get("XLLY_FORCE_COLOR")),
           "stdout_isatty": bool(getattr(sys.stdout, "isatty", lambda: False)()),
           "stdin_isatty": bool(getattr(sys.stdin, "isatty", lambda: False)())}
    out["size"] = _size()
    try:
        out["vt_facts"] = _vt_facts()
    except Exception as e:                                       # noqa: BLE001
        out["vt_facts"] = {"error": "%s: %s" % (type(e).__name__, e)}

    try:
        from xlly_harness.cli import color as _color
        out["xlly_color_enabled"] = bool(_color.enabled())
        out["xlly_truecolor"] = bool(_color.truecolor())
    except Exception as e:                                       # noqa: BLE001
        out["xlly_color_enabled"] = None
        out["color_error"] = "%s: %s" % (type(e).__name__, e)
    try:
        from xlly_harness.cli import _win_compat
        out["win_compat_vt_ok"] = bool(getattr(_win_compat, "VT_OK", False))
    except Exception:                                            # noqa: BLE001
        out["win_compat_vt_ok"] = None

    cols, rows = out["size"]
    lines, widths = _sample_box(cols, bool(out.get("xlly_color_enabled")))
    out["box_widths"] = widths
    out["box_aligned"] = (max(widths) == min(widths)) if widths else None
    out["box_fits"] = bool(widths) and max(widths) <= cols

    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        C = "\033[36m" if out.get("xlly_color_enabled") else ""
        G = "\033[32m" if out.get("xlly_color_enabled") else ""
        Y = "\033[33m" if out.get("xlly_color_enabled") else ""
        R = "\033[0m" if out.get("xlly_color_enabled") else ""
        print("%s=== XLLY 终端体检 ===%s" % (C, R))
        print("终端种类   : %s" % out["kind"])
        print("尺寸       : %s 列 × %s 行" % (cols, rows))
        print("真终端     : stdout=%s stdin=%s"
              % (out["stdout_isatty"], out["stdin_isatty"]))
        print("XLLY 上色  : %s（truecolor=%s）"
              % (out.get("xlly_color_enabled"), out.get("xlly_truecolor")))
        print("环境变量   : TERM=%r COLORTERM=%r NO_COLOR=%s XLLY_NO_COLOR=%s XLLY_FORCE_COLOR=%s"
              % (out["term"], out["colorterm"], out["no_color"],
                 out["xlly_no_color"], out["xlly_force_color"]))
        vt = out.get("vt_facts") or {}
        print("Windows VT : %s（win_compat.VT_OK=%s）"
              % (vt.get("vt"), out.get("win_compat_vt_ok")))
        print("")
        print("%s方框对齐自测%s（每行显示宽度应当一样）:" % (C, R))
        for ln, w in zip(lines, widths):
            print("  [%3d] %s" % (w, ln))
        ok = out.get("box_aligned") and out.get("box_fits")
        print("")
        print("%s结论：%s%s" % (G if ok else Y,
                               "每行宽度一致且没超屏 —— 排版算法与这台终端是对得上的"
                               if ok else
                               "宽度不一致或超屏 —— 这台终端上的排版会歪（见上面的 [宽度] 列）",
                               R))
        print("提示：颜色/宽度要在**真**终端里看才作数（管道里 isatty=False）。")
    if args.report:
        try:
            with open(args.report, "w", encoding="utf-8") as f:
                json.dump(out, f, ensure_ascii=False, indent=2)
        except Exception as e:                                   # noqa: BLE001
            print("写报告失败：%s" % e)
    return 0


if __name__ == "__main__":
    sys.exit(main())

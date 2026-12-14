# -*- coding: utf-8 -*-
"""配色档位测试：不同终端不该把同一份界面渲成不同颜色。

由来（用户 2026-10-25）：「我发现在不同终端 tui 会变色」。
根因：自动探测在**非 256color 的 TERM** 上会落到 16 色档，而 16 色用的是 ANSI 名字
（31/91…），每个终端把同一个名字映射成自己调色板的颜色 → 同一界面换终端就变样。
修法：除明确的老式 16 色终端（TERM=linux/ansi/...）外，auto 一律给 **256 索引色**
（索引色跨终端一致）；并允许 `[ui] color_mode` / `XLLY_CLI_COLOR` 显式钉死。

运行：python tests/tui_color_mode_test.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness import config as C  # noqa: E402
from xlly_harness.cli import ui_spec as U  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


def _level(term, colorterm="", env_color="", cfg_mode="", tty=True):
    """在受控环境下取 level()，结束后恢复现场。"""
    snap = {k: os.environ.get(k) for k in
            ("TERM", "COLORTERM", "XLLY_CLI_COLOR", "NO_COLOR", "XLLY_NO_COLOR")}
    old_mode, old_tty = C.TUI_COLOR_MODE, U._isatty
    old_win = U._windows_truecolor
    try:
        for k, v in (("TERM", term), ("COLORTERM", colorterm),
                     ("XLLY_CLI_COLOR", env_color)):
            if v:
                os.environ[k] = v
            else:
                os.environ.pop(k, None)
        os.environ.pop("NO_COLOR", None)
        os.environ.pop("XLLY_NO_COLOR", None)
        C.TUI_COLOR_MODE = cfg_mode
        U._isatty = lambda: tty
        # Windows 上 _windows_truecolor 恒真，会盖住 TERM 探测：测试里关掉它，
        # 才能验证「auto 落到 256」这条规则本身。
        U._windows_truecolor = lambda: False
        return U.level()
    finally:
        C.TUI_COLOR_MODE = old_mode
        U._isatty = old_tty
        U._windows_truecolor = old_win
        for k, v in snap.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def main():
    print("[T1] auto：不是 256color 的普通 TERM 也落到 256（跨终端一致）")
    check("TERM=xterm -> 256", _level("xterm") == "256", _level("xterm"))
    check("TERM=screen -> 256", _level("screen") == "256", _level("screen"))
    check("TERM=tmux-256color -> 256", _level("tmux-256color") == "256")
    check("TERM 未知但 TTY -> 256", _level("weird-term") == "256")

    print("\n[T2] 只有明确的老式 16 色终端才降 16")
    for t in ("linux", "ansi", "cons25", "cygwin"):
        check("TERM=%s -> 16" % t, _level(t) == "16", _level(t))

    print("\n[T3] truecolor 探测照旧")
    check("COLORTERM=truecolor -> truecolor",
          _level("xterm", colorterm="truecolor") == "truecolor")

    print("\n[T4] 显式配置/环境可钉死档位（配置 < 环境变量）")
    check("config=16 -> 16", _level("xterm", cfg_mode="16") == "16")
    check("config=256 -> 256", _level("linux", cfg_mode="256") == "256")
    check("config=none -> none", _level("xterm", cfg_mode="none") == "none")
    check("env 覆盖 config：env=16 + config=256 -> 16",
          _level("xterm", env_color="16", cfg_mode="256") == "16")
    check("env=truecolor -> truecolor",
          _level("xterm", env_color="truecolor") == "truecolor")

    print("\n[T5] 无色档与真彩判定")
    _old_tty, _old_win, _old_mode = U._isatty, U._windows_truecolor, C.TUI_COLOR_MODE
    U._isatty = lambda: True
    U._windows_truecolor = lambda: False
    C.TUI_COLOR_MODE = ""
    os.environ["NO_COLOR"] = "1"
    try:
        check("NO_COLOR -> none", U.level() == "none", U.level())
    finally:
        os.environ.pop("NO_COLOR", None)
        U._isatty, U._windows_truecolor, C.TUI_COLOR_MODE = (
            _old_tty, _old_win, _old_mode)
    check("非 TTY -> none", _level("xterm", tty=False) == "none")
    check("TERM=dumb -> none", _level("dumb") == "none")

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

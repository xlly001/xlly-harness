# -*- coding: utf-8 -*-
"""TUI 分层静态守卫：交互层不得重新长出平台专用调用。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FORBIDDEN = ["import msvcrt", "import termios", "import ctypes",
             "os.startfile", "/dev/tty", "xdg-open", "clip.exe", "pbpaste"]
TARGETS = [
    "xlly_harness/cli/tui_loop.py",
    "xlly_harness/cli/tui_app.py",
    # [2026-10-27 第二十六刀] 渲染层拆成叶子 view 模块后，守卫必须跟着铺开 ——
    # 否则新代码只要写进未登记的文件，平台专用调用就完全不设防。
    "xlly_harness/cli/tui_state.py",
    "xlly_harness/cli/tui_text.py",
    "xlly_harness/cli/tui_sanitize.py",
    "xlly_harness/cli/tui_toolcard.py",
    "xlly_harness/cli/tui_composer_view.py",
    "xlly_harness/cli/tui_msgview.py",
    "xlly_harness/cli/tui_dlgview.py",
    "xlly_harness/cli/tui_panelview.py",
    "xlly_harness/cli/tui_layout.py",
    "xlly_harness/cli/tui_footer_view.py",
    "xlly_harness/cli/tui_sidebar_view.py",
    "xlly_harness/cli/tui_home.py",
    "xlly_harness/cli/tui_popup_view.py",
    "xlly_harness/cli/tui_hit.py",
    "xlly_harness/cli/tui_frame.py",
    "xlly_harness/cli/tui_mock.py",
]
FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def main():
    for rel in TARGETS:
        text = (ROOT / rel).read_text(encoding="utf-8")
        for needle in FORBIDDEN:
            hits = [i + 1 for i, ln in enumerate(text.splitlines())
                    if needle in ln and not ln.lstrip().startswith("#")]
            check("%s 不含 %r" % (rel, needle), not hits, hits)
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("TUI 分层静态守卫通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

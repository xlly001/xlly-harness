# -*- coding: utf-8 -*-
"""[2026-10-27 第二十六刀/A4] TUI 启动入口：真实交互（`run_app`）与 mock 帧。

为什么单独一个模块：`tui_app.main()` 原来在函数体内 `from .tui_loop import run_app`，
而 `tui_loop` 顶层 `from . import tui_app as V` —— 那是 `tui_app ↔ tui_loop`
的强连通分量（`tests/no_new_cycles_test.py` 会把延迟 import 也算进去）。
把入口搬到本模块后依赖方向变成单向：

    tui_entry → tui_loop → tui_app → 各 view 模块（叶子）

`cli/entry.py` 与 `boot/bootstrap.py` 的 `xlly tui` 子命令都从这里取 `main`。
`python -m xlly_harness.cli.tui_entry --mock chat` 仍可离线出帧。
"""
from __future__ import annotations

import argparse
import io
import os
import sys

# mock 输出是管道（非 TTY）→ 强制真彩，保证 PNG 预览看到的是真实配色。
if not sys.stdout.isatty():
    os.environ.setdefault("XLLY_CLI_COLOR", "truecolor")

from .tui_mock import build_mock          # noqa: E402
from .tui_frame import render_frame       # noqa: E402
from .tui_loop import run_app             # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(prog="xlly tui (v2 renderer)")
    ap.add_argument("--mock", default="",
                    choices=("", "welcome", "chat", "streaming", "palette",
                             "sessions", "models", "files", "sidebar",
                             "shell", "help"))
    ap.add_argument("--cols", type=int, default=100)
    ap.add_argument("--rows", type=int, default=30)
    ap.add_argument("--out", default="",
                    help="把帧写成 UTF-8 文件（无 BOM）；缺省打到 stdout")
    ns = ap.parse_args(argv)
    # 旧整包开关已移除：存在就提示一次（在进入全屏/原始模式之前，避免打花帧）。
    from .tui_render_bind import warn_legacy_env
    warn_legacy_env()
    if not ns.mock:
        # 真实全屏交互（终端/后端都在 tui_loop 里，mock 路径不加载）
        return run_app()
    st = build_mock(ns.mock)
    frame = render_frame(st, ns.cols, ns.rows)
    text = "\n".join(frame) + "\n"
    if ns.out:
        io.open(ns.out, "w", encoding="utf-8", newline="\n").write(text)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""TUI 渲染性能闸：100×30 / 40×12 下逐帧渲染不得明显超预算。

只测纯渲染（不含终端写入）；阈值刻意放宽，防止 CI 慢机器误报，
但能抓住“每帧几十毫秒”的明显退化。
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from xlly_harness.cli import tui_app as V  # noqa: E402
from tui_app_test import _app  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def bench(st, cols, rows, n=40):
    V.render_frame(st, cols, rows)          # warmup
    t0 = time.perf_counter()
    for _ in range(n):
        V.render_frame(st, cols, rows)
    return (time.perf_counter() - t0) / n


def main():
    app, _c, _t = _app()
    app.st.msgs = [V.Msg("assistant", "line %d\n" % i * 8) for i in range(30)]
    app.st.msgs.append(V.Msg("tool", name="read_file", args={"path": "a"},
                             preview="x\n" * 20, ok=True, elapsed=1.2))
    app.st.connected = True
    for cols, rows, limit in ((100, 30, 0.15), (40, 12, 0.10)):
        avg = bench(app.st, cols, rows)
        check("%dx%d 单帧预算" % (cols, rows), avg < limit,
              "%.1fms < %.0fms" % (avg * 1000, limit * 1000))
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("TUI 渲染性能闸通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

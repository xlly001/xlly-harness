#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TUI 每帧渲染耗时基线（离线、不需要 TTY）。

为什么要有这个脚本
------------------
`docs/contracts/TUI-USER-TEST.md:114-128` 记着「480 条消息每帧 65ms/120ms → 优化后
1.7–2.1ms/1.25ms」，但那份数字**没有可复跑的脚本**：改了渲染层之后无法复现，
也没法证明"这次改动更快了"。

用法
----
    python scripts/tui_frame_bench.py                 # 默认 480 条 × 3 种场景
    python scripts/tui_frame_bench.py --n 200 --repeat 50
    python scripts/tui_frame_bench.py --json          # 给 CI / 对比用

输出 P50/P95（单帧毫秒）。**只跑中位数不够**：同一台机器不同时段能差 3 倍，
所以同时给 P95，抖动大时以「机制级证据」（帧数、缓存命中）为准，别硬比墙上时间。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import tui_app as V  # noqa: E402


def build_state(n_msgs: int, kind: str):
    """造一个接近真实的长会话。

    kind:
      mixed     正文/思考/工具/通知混合（最接近日常）
      text      纯正文长消息（测折行）
      streaming 末条正文持续增长（测流式重排，最差场景）
    """
    st = V.State()
    st.msgs = []
    body = "这是一段用于压测折行的中文正文，含 code span 与 **粗体**，长度随下标变化。" * 3
    for i in range(n_msgs):
        if kind == "text":
            st.msgs.append(V.Msg("assistant", body + str(i), ts=1000.0 + i))
            continue
        m = i % 4
        if m == 0:
            st.msgs.append(V.Msg("user", "第 %d 轮：帮我看看这个文件" % i, ts=1000.0 + i))
        elif m == 1:
            st.msgs.append(V.Msg("assistant", body[: 40 + (i % 7) * 30] + str(i),
                                 ts=1000.0 + i))
        elif m == 2:
            st.msgs.append(V.Msg("thinking", "先确认路径，再决定读哪个文件…" * 2,
                                 ts=1000.0 + i))
        else:
            st.msgs.append(V.Msg("tool", name="read_file",
                                 args={"path": "src/a%d.py" % i},
                                 preview="def f():\n    return %d" % i,
                                 ok=(i % 11 != 3), elapsed=0.2, ts=1000.0 + i))
    if kind == "streaming":
        st.msgs.append(V.Msg("assistant", "流式开头", ts=2000.0))
    st.follow = True
    return st


def pct(vals, p):
    if not vals:
        return 0.0
    s = sorted(vals)
    k = max(0, min(len(s) - 1, int(round((p / 100.0) * (len(s) - 1)))))
    return s[k]


def bench(n_msgs, repeat, widths=(100, 60)):
    out = []
    for kind in ("mixed", "text", "streaming"):
        for cols in widths:
            st = build_state(n_msgs, kind)
            rows = 40
            # 预热（首次会填行缓存，跟真实启动一样）
            V.render_frame(st, cols, rows)
            times = []
            chars = 0
            for i in range(repeat):
                if kind == "streaming":
                    # 模拟流式末块增长：每帧追加一段
                    st.msgs[-1].text += "再补一句 %d。" % i
                t0 = time.perf_counter()
                lines = V.render_frame(st, cols, rows)
                dt = (time.perf_counter() - t0) * 1000.0
                times.append(dt)
                chars = sum(len(x) for x in lines)
            out.append({
                "kind": kind,
                "cols": cols,
                "msgs": len(st.msgs),
                "p50_ms": round(pct(times, 50), 2),
                "p95_ms": round(pct(times, 95), 2),
                "max_ms": round(max(times), 2),
                "frame_chars": chars,
            })
    return out


def bench_draw(n_msgs, repeat, cols=100):
    """测量「一帧真实成本」= render_frame + Terminal.draw（差分写入）。

    draw 走 io.StringIO 作为输出端：只统计差分算法与字节量，不碰真终端
    （这样脚本可以在无 TTY 的 CI 里跑，也不会把转义码打到屏幕上）。
    """
    import io as _io
    from xlly_harness.cli import tui_loop as L

    st = build_state(n_msgs, "streaming")
    sink = _io.StringIO()
    term = L.Terminal(out=sink)
    rows = 40
    term.draw(V.render_frame(st, cols, rows))      # 预热：先建立 _prev 基线
    sink.seek(0)
    sink.truncate(0)
    times, nbytes = [], 0
    for i in range(repeat):
        st.msgs[-1].text += "再补一句 %d。" % i
        t0 = time.perf_counter()
        frame = V.render_frame(st, cols, rows)
        term.draw(frame)
        times.append((time.perf_counter() - t0) * 1000.0)
    nbytes = len(sink.getvalue().encode("utf-8"))
    return {"cols": cols, "msg": st.msgs[-1].text[-12:],
            "p50_ms": round(pct(times, 50), 2),
            "p95_ms": round(pct(times, 95), 2),
            "bytes_per_frame": int(nbytes / max(1, repeat))}


def main(argv=None):
    ap = argparse.ArgumentParser(description="TUI 每帧渲染耗时基线（只读，不写盘）")
    ap.add_argument("--n", type=int, default=480, help="消息条数（默认 480）")
    ap.add_argument("--repeat", type=int, default=30, help="每种场景重复帧数")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(argv)

    rows = bench(args.n, args.repeat)
    draw = bench_draw(args.n, args.repeat)
    if args.json:
        print(json.dumps({"n": args.n, "repeat": args.repeat,
                          "rows": rows, "draw": draw},
                         ensure_ascii=False, indent=2))
        return 0

    print("TUI 渲染基线：%d 条消息 × %d 帧（单帧毫秒）" % (args.n, args.repeat))
    print("%-10s %5s %8s %8s %8s %10s" %
          ("场景", "列宽", "P50", "P95", "最慢", "帧字符"))
    for r in rows:
        print("%-10s %5d %8.2f %8.2f %8.2f %10d" %
              (r["kind"], r["cols"], r["p50_ms"], r["p95_ms"],
               r["max_ms"], r["frame_chars"]))
    print("\n全帧成本（render + 差分写入，流式末块持续增长）：")
    print("  P50 %.2fms ｜ P95 %.2fms ｜ 每帧写入约 %d 字节"
          % (draw["p50_ms"], draw["p95_ms"], draw["bytes_per_frame"]))
    print("\n口径：只测 render_frame（不含终端写入）。流式场景每帧都在增长末条正文，")
    print("      是真实最差路径；mixed/text 的首帧含行缓存填充，已单独预热不计入。")
    return 0


if __name__ == "__main__":
    sys.exit(main())

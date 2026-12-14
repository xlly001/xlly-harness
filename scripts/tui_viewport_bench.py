#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""视口惰性排版的基准（R136.103 / T713–T714）。

做什么
------
1. **复算现状**：用 `cli.tui_perf` 的 msgs-100/1000/10000 冷帧，确认「全量排版」
   与总行数同阶（而不是引用别处的历史数字）；
2. **对拍**：把同一份 10000 行正文切成逻辑行交给 `LazyViewport`，逐帧与全量排版
   切片比 SHA-256（含滚动 0 / 中部 / 末行 / 总长 / 越界 × 视口 10 / 30 / 60）；
3. **测速**：冷帧首次可见、跳到中部、跳到末尾、连续滚动 100 次，给 p50/p95；
4. **测内存**：首屏排版增量 vs 全量行表常驻。

口径
----
· 「全量排版」= `full_layout(items, measure, width)`，与视口用的是**同一个**
  `measure`，否则比字节没有意义；
· measure 用真实 `body_render.render_text` + `_fit_plain` 宽度归一，逐行排版与
  整段排版的字节一致性在运行时校验（`blockwise_exact`）；
· 中部跳转是新视口上的**冷**路径，必须如实计入 O(top)（先测完前面的条目才知道
  偏移量），不拿「第二次调用」冒充首帧；
· 计时含 Python 解释器开销，只在本机内做前后对照，不跨机器比绝对值。

用法
----
    python scripts/tui_viewport_bench.py
    python scripts/tui_viewport_bench.py --samples 12 --out docs/eval/tui_viewport_20261110
    python scripts/tui_viewport_bench.py --json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import tracemalloc

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import body_render as BR  # noqa: E402
from xlly_harness.cli import tui_perf as P  # noqa: E402
from xlly_harness.cli import tui_text as T  # noqa: E402
from xlly_harness.cli.tui_viewport import (  # noqa: E402
    LazyViewport, frame_sha256, full_layout,
)

HEIGHTS = (10, 30, 60)


def _ms(t0):
    return (time.perf_counter() - t0) * 1000.0


def _measure_lines(item, width):
    """一条逻辑行 → 显示行；与 `_msg_lines` 的后处理同口径（宽度归一）。

    刻意**不**在脚本层加缓存：measure 就是真实排版成本，加了缓存等于把
    「惰性省下了多少」这个被测量对象提前做掉，测出来必然好看且失真。
    逐行结果与整段排版的一致性在 ``main`` 里用 ``blockwise_exact`` 校验。
    """
    rows = []
    for x in BR.render_text(item, cols=int(width)):
        rows.append(T._fit_plain(x, T.U.plain(x), int(width)))
    return rows


def corpus():
    """10000 行正文 → 10000 条逻辑行（与 msgs-10000 场景同一份文本）。"""
    return P.scenario_text("msgs-10000").splitlines()


def width_of():
    st = P.scenario_state("msgs-10000")
    st.frame_cols = 100
    return P.content_width(P.body_cols(st, 100))


def bench_baseline(samples):
    """现状：全量排版的冷帧成本（复算，不引用历史数字）。"""
    out = {}
    for name in ("msgs-100", "msgs-1000", "msgs-10000"):
        r = P.measure_scenario(name, samples=samples, cols=100, rows=30,
                               body=False, peak=False)
        out[name] = {"cold_ms": r["ms"], "warm_ms": r["warm_ms"],
                     "frame_lines": r["lines"], "frame_bytes": r["bytes"]}
    return out


def bench_identity(items, full, width, viewport):
    """逐帧对拍：视口输出 vs 全量排版切片，逐字节 + SHA-256。"""
    total = len(full)
    rows = []
    tops = (("top", 0), ("middle", total // 2), ("last", total - 1),
            ("total", total), ("beyond", total + 5000))
    for h in HEIGHTS:
        for name, top in tops:
            vp = LazyViewport(items, viewport, width=width)
            fr = vp.visible(top, h)
            exp = full[top:top + h]
            rows.append({
                "height": h, "pos": name, "top": top,
                "got_lines": len(fr.lines), "exp_lines": len(exp),
                "sha16": frame_sha256(fr.lines)[:16],
                "exp_sha16": frame_sha256(exp)[:16],
                "equal": fr.lines == exp,
            })
        vp = LazyViewport(items, viewport, width=width)
        fr = vp.visible_bottom(h)
        exp = full[max(0, total - h):]
        rows.append({
            "height": h, "pos": "bottom", "top": fr.top,
            "got_lines": len(fr.lines), "exp_lines": len(exp),
            "sha16": frame_sha256(fr.lines)[:16],
            "exp_sha16": frame_sha256(exp)[:16],
            "equal": fr.lines == exp,
        })
    bad = [r for r in rows if not r["equal"]]
    return {"cases": len(rows), "mismatches": len(bad), "rows": rows}


def _time_fresh(items, measure, width, fn, samples):
    """每次都用新视口（冷路径）取样本。"""
    vals, last = [], None
    for _ in range(samples):
        vp = LazyViewport(items, measure, width=width)
        t0 = time.perf_counter()
        last = fn(vp)
        vals.append(_ms(t0))
    return vals, last


def bench_speed(items, measure, width, full, rows, samples):
    total = len(full)
    out = {}

    vals, fr = _time_fresh(items, measure, width,
                           lambda vp: vp.visible(0, rows), samples)
    out["cold_first"] = P.summarize(vals)
    out["cold_first"]["frame_lines"] = len(fr.lines)
    out["cold_first"]["measured_items"] = fr.measured_items

    vals, fr = _time_fresh(items, measure, width,
                           lambda vp: vp.visible(total // 2, rows), samples)
    out["jump_middle"] = P.summarize(vals)
    out["jump_middle"]["measured_items"] = fr.measured_items

    vals, fr = _time_fresh(items, measure, width,
                           lambda vp: vp.visible_bottom(rows), samples)
    out["jump_end"] = P.summarize(vals)
    out["jump_end"]["measured_items"] = fr.measured_items

    # 连续滚动：一个视口，先铺一屏，再滚 100 次（每次 3 行 < 视口高度，窗口重叠）
    vp = LazyViewport(items, measure, width=width)
    vp.visible(0, rows)
    vals, misses, equal = [], 0, True
    for _ in range(100):
        t0 = time.perf_counter()
        fr = vp.scroll(3, rows)
        vals.append(_ms(t0))
        misses += fr.measured_items
        if fr.lines != full[fr.top:fr.top + rows]:
            equal = False
    out["scroll100"] = P.summarize(vals)
    out["scroll100"]["measured_items"] = misses
    out["scroll100"]["bytes_equal"] = equal

    # 热态重复同一帧（纯缓存命中，衡量「稳态帧」下限）
    vp2 = LazyViewport(items, measure, width=width)
    vp2.visible(0, rows)
    vals = []
    for _ in range(100):
        t0 = time.perf_counter()
        vp2.visible(0, rows)
        vals.append(_ms(t0))
    out["repeat_hit"] = P.summarize(vals)
    return out


def bench_memory(items, measure, width, rows):
    """内存增量：首屏、全量测量后、以及同口径下的全量行表（都用 tracemalloc）。"""
    tracemalloc.start()
    try:
        base = tracemalloc.get_traced_memory()[0]
        vp = LazyViewport(items, measure, width=width)
        fr = vp.visible(0, rows)
        cur, peak = tracemalloc.get_traced_memory()
        first = {"current_kb": round((cur - base) / 1024.0, 2),
                 "peak_kb": round((peak - base) / 1024.0, 2),
                 "lines": len(fr.lines), "measured_items": fr.measured_items}
        vp.total_lines()
        cur2, peak2 = tracemalloc.get_traced_memory()
        full_kb = {"current_kb": round((cur2 - base) / 1024.0, 2),
                   "peak_kb": round((peak2 - base) / 1024.0, 2),
                   "measured_lines": vp.stats()["measured_lines"]}
    finally:
        tracemalloc.stop()
    # 对照组：同一台机器、同一口径下把全量行表也建一遍
    tracemalloc.start()
    try:
        base = tracemalloc.get_traced_memory()[0]
        tmp = full_layout(items, measure, width)
        cur, peak = tracemalloc.get_traced_memory()
        full_list = {"current_kb": round((cur - base) / 1024.0, 2),
                     "peak_kb": round((peak - base) / 1024.0, 2),
                     "lines": len(tmp)}
    finally:
        tracemalloc.stop()
    return {"first_screen": first, "after_full_measure": full_kb,
            "full_layout_list": full_list}


def format_table(base, speed, mem, ident, meta):
    L = []
    L.append("现状（全量排版，render_frame 冷帧）：")
    L.append("%-12s %8s %8s %8s" % ("场景", "p50", "p95", "帧行数"))
    for name, r in base.items():
        L.append("%-12s %8.2f %8.2f %8d"
                 % (name, r["cold_ms"]["p50"], r["cold_ms"]["p95"],
                    r["frame_lines"]))
    L.append("")
    L.append("视口惰性排版（10000 行，宽度 %d，高度 %d）：" % (meta["width"], meta["rows"]))
    L.append("%-14s %8s %8s %8s %10s" % ("场景", "p50", "p95", "max", "测量条目"))
    for key, label in (("cold_first", "冷帧首次可见"), ("jump_middle", "跳到中部"),
                       ("jump_end", "跳到末尾"), ("scroll100", "连续滚动100次"),
                       ("repeat_hit", "同帧重复(热)")):
        r = speed[key]
        L.append("%-14s %8.2f %8.2f %8.2f %10d"
                 % (label, r["p50"], r["p95"], r["max"],
                    r.get("measured_items", 0)))
    L.append("")
    L.append("对拍：%d 帧，不一致 %d 帧（逐字节 + SHA-256）"
             % (ident["cases"], ident["mismatches"]))
    L.append("逐行排版 == 整段排版：%s（sha16 %s）"
             % (meta["blockwise_exact"], meta["sha16"]))
    L.append("")
    L.append("内存（tracemalloc 增量）：首屏 %.2f KiB（峰值 %.2f）；全量测量后 %.2f KiB；"
             "全量行表 %.2f KiB"
             % (mem["first_screen"]["current_kb"], mem["first_screen"]["peak_kb"],
                mem["after_full_measure"]["current_kb"],
                mem["full_layout_list"]["current_kb"]))
    return L


def main(argv=None):
    ap = argparse.ArgumentParser(description="视口惰性排版基准（只读源码，产物写 --out）")
    ap.add_argument("--samples", type=int, default=9, help="每个冷路径场景的样本数")
    ap.add_argument("--rows", type=int, default=30, help="视口高度")
    ap.add_argument("--json", action="store_true", help="只输出 JSON")
    ap.add_argument("--out", default="", help="产物目录（写 bench.json / TABLE.md）")
    args = ap.parse_args(argv)

    samples = max(1, int(args.samples))
    rows = max(1, int(args.rows))
    t_all = time.perf_counter()

    items = corpus()
    width = width_of()
    measure = _measure_lines

    # 先跑现状（render_frame）。注意顺序：`tui_perf` 的帧会切换主题，
    # 必须先让它跑完，再用**当前**主题建立全量参照，否则参照行与视口测到的
    # 行不是同一套颜色码，对拍会假红（本轮就先红了一次，记录在报告里）。
    base = bench_baseline(samples)

    t0 = time.perf_counter()
    full = full_layout(items, measure, width)
    full_ms = _ms(t0)

    # 「逐行排版 == 整段排版」：先证明口径一致，再谈提速
    whole = [T._fit_plain(x, T.U.plain(x), width)
             for x in BR.render_text("\n".join(items), cols=width)]
    sha_full = frame_sha256(full)
    sha_whole = frame_sha256(whole)

    ident = bench_identity(items, full, width, measure)
    speed = bench_speed(items, measure, width, full, rows, samples)
    mem = bench_memory(items, measure, width, rows)

    meta = {
        "source_lines": len(items),
        "display_lines": len(full),
        "width": width,
        "rows": rows,
        "samples": samples,
        "theme": str(getattr(T.U, "_THEME_NAME", "")),
        "full_layout_ms": round(full_ms, 2),
        "full_layout_kb": mem["full_layout_list"]["current_kb"],
        "blockwise_exact": sha_full == sha_whole,
        "sha16": sha_full[:16],
        "whole_sha16": sha_whole[:16],
        "elapsed_s": round(_ms(t_all) / 1000.0, 2),
        "invariant": "帧字节只由视口内容 + 宽度决定，与总行数无关",
    }
    report = {"meta": meta, "baseline": base, "identity": ident,
              "speed": speed, "memory": mem}

    lines = format_table(base, speed, mem, ident, meta)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for ln in lines:
            print(ln)

    if args.out:
        os.makedirs(args.out, exist_ok=True)
        with open(os.path.join(args.out, "bench.json"), "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
            f.write("\n")
        with open(os.path.join(args.out, "TABLE.md"), "w", encoding="utf-8") as f:
            f.write("# 视口惰性排版基准（自动生成，勿手改）\n\n")
            f.write("```\n%s\n```\n" % "\n".join(lines))
        if not args.json:
            print("\n产物：%s" % os.path.abspath(args.out))
    return 0 if ident["mismatches"] == 0 else 2


if __name__ == "__main__":
    sys.exit(main())

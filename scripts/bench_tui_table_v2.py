# -*- coding: utf-8 -*-
"""``cli/tui_table_v2`` 冷帧 / 稳态基准（宽表冷帧爆炸回归）。

用法::

    python scripts/bench_tui_table_v2.py --samples 5
    python scripts/bench_tui_table_v2.py --samples 5 --json runtime/tmp/table_v2.json

两个固定场景（数据全部由下标生成，无随机数、无时间戳）：

  · ``w2000x30``：2000 行 × 30 列，``width=100``。30 列的最小宽之和已超过
    宽度预算（``3*30+1 = 91 > 100-30`` 的反面：预算仅 9 列），是历史冷帧
    爆炸点；
  · ``w200x8``  ：200 行 × 8 列，``width=100``。同机对照档。

口径（为什么冷帧 / 稳态分开报）
--------------------------------
``cold``  每次样本重建一份 rows 列表对象再调用 ``render_table`` —— 模拟
          「首次收到这张表」的构造成本，排除数据生成时间（数据在计时外建好）；
``steady``同一 rows 对象连续重复调用。``tui_table_v2`` 是**纯函数、无模块级
          缓存**，所以稳态≈冷帧；真实稳态收益来自调用方（``tui_msgview``）
          的行缓存，不在本模块。这里如实报两个数，避免把调用方缓存算成本
          模块的功劳。

指标：
  · ``cold_p50`` / ``steady_p50``：毫秒，p50（最近秩百分位）；
  · ``lines``  ：``TableRender.lines`` 的物理行数（正文行）；
  · ``peak_kb``：``tracemalloc`` 单次调用峰值增量（KiB）；
  · ``shown``  ：本帧实际渲染的数据行数（``TableRender.shown_rows``）；
  · ``folded`` ：因单帧行数上限被折叠的数据行数；
  · ``table_w``：整表逻辑宽（横向滚动总宽）。
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
import tracemalloc

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import tui_table_v2 as T            # noqa: E402

SCHEMA = "xlly.tui_table_v2_bench/1"


def make_table(nrows, ncols):
    """下标生成表：与 ``cli/tui_perf.py`` 的 table-2000x30 同形状。"""
    head = ["c%02d" % c for c in range(1, ncols + 1)]
    rows = [["r%dc%d" % (r, c) for c in range(1, ncols + 1)]
            for r in range(1, nrows + 1)]
    return head, rows


def percentile(values, q):
    """最近秩百分位（与 ``tui_perf.percentile`` 同口径）。"""
    vals = sorted(float(v) for v in values)
    if not vals:
        return 0.0
    rank = int(round((float(q) / 100.0) * len(vals) + 0.4999))
    return vals[min(len(vals) - 1, max(0, rank - 1))]


def measure(name, nrows, ncols, width, samples):
    head, rows = make_table(nrows, ncols)
    cold, steady = [], []
    last = None
    for _ in range(max(1, samples)):
        fresh = [list(r) for r in rows]           # 冷对象（计时外准备）
        t0 = time.perf_counter()
        last = T.render_table(head, fresh, width=width)
        cold.append((time.perf_counter() - t0) * 1000.0)
    for _ in range(max(1, samples)):
        t0 = time.perf_counter()
        last = T.render_table(head, rows, width=width)
        steady.append((time.perf_counter() - t0) * 1000.0)

    tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        base = tracemalloc.get_traced_memory()[0]
        T.render_table(head, rows, width=width)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()

    # 兼容改前版本（无 shown_rows / folded_rows 字段）
    shown = getattr(last, "shown_rows", None)
    if shown is None:
        shown = last.page.last_row - last.page.first_row
    return {
        "scenario": name,
        "rows": nrows,
        "cols": ncols,
        "width": width,
        "samples": max(1, samples),
        "cold_p50": round(percentile(cold, 50), 2),
        "cold_max": round(max(cold), 2),
        "steady_p50": round(percentile(steady, 50), 2),
        "lines": len(last.lines),
        "peak_kb": round(max(0.0, (peak - base) / 1024.0), 1),
        "shown": shown,
        "folded": getattr(last, "folded_rows", 0),
        "table_w": last.table_width,
        "col_w_min": min(last.widths) if last.widths else 0,
        "col_w_max": max(last.widths) if last.widths else 0,
    }


def run(samples=5, width=100):
    return {
        "schema": SCHEMA,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "python": sys.version.split()[0],
        "samples": samples,
        "width": width,
        "scenarios": [
            measure("w2000x30", 2000, 30, width, samples),
            measure("w200x8", 200, 8, width, samples),
        ],
    }


def format_report(report):
    head = ("scenario", "rows", "cols", "cold_p50", "cold_max", "steady_p50",
            "lines", "peak_kb", "shown", "folded", "table_w", "col_w")
    rows = [head]
    for sc in report["scenarios"]:
        rows.append((
            sc["scenario"], "%d" % sc["rows"], "%d" % sc["cols"],
            "%.2f" % sc["cold_p50"], "%.2f" % sc["cold_max"],
            "%.2f" % sc["steady_p50"], "%d" % sc["lines"],
            "%.1f" % sc["peak_kb"], "%d" % sc["shown"], "%d" % sc["folded"],
            "%d" % sc["table_w"],
            "%d-%d" % (sc["col_w_min"], sc["col_w_max"]),
        ))
    widths = [max(len(r[i]) for r in rows) for i in range(len(head))]
    out = ["  ".join(c.ljust(widths[i]) for i, c in enumerate(r)).rstrip()
           for r in rows]
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description="tui_table_v2 cold/steady benchmark")
    ap.add_argument("--samples", type=int, default=5)
    ap.add_argument("--width", type=int, default=100)
    ap.add_argument("--json", default="")
    args = ap.parse_args(argv)
    report = run(args.samples, args.width)
    print(format_report(report))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        print("json -> %s" % args.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())

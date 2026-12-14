#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TUI 度量探针（离线、无 TTY、只读）。

产出两件判据脚本给不了的东西：
  1. **几何/利用率统计**：对一组 (cols, rows) 生成帧，逐行算显示宽度、
     内容列承载率、右侧空白列数，给出与目标阈值的偏差——这是"宽屏浪费 N 列"
     这类问题的**确定性**度量（0 方差，不是抽样）。
  2. **渲染耗时分布**：重复帧画时间分布，但**同时**跑一个 A/A 对照
     （同一实现重复两轮），用来量化同机噪声底：时段噪声 > 改动效果时，
     墙钟数字不能作为验收依据。

用法：
    python scripts/tui_metrics_probe.py            # 几何表 + 耗时（含 A/A）
    python scripts/tui_metrics_probe.py --json
    python scripts/tui_metrics_probe.py --geometry-only
    python scripts/tui_metrics_probe.py --no-sidebar   # 显式关侧栏对比
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import tui_app as V     # noqa: E402
from xlly_harness.cli import ui_spec as U     # noqa: E402

SIZES = ((150, 40), (120, 40), (100, 40), (80, 24), (60, 20), (40, 12))


def _chat_state(sidebar=None, pending=False):
    """样例会话；pending=True 时带一次待审批工具调用（最接近真实使用）。"""
    st = V._sample_chat()
    if sidebar is not None:
        st.sidebar = bool(sidebar)
    if pending:
        st.sidebar_data = {"plan": ["读 README", "改错别字"], "tasks": [], "queue": []}
        st.tokens = {"ctx": "1M", "prompt": 12400, "completion": 380,
                     "cache_pct": 82.0, "cost": 0.02}
    return st


def _right_blank(lines):
    """每行右侧纯空白列数（右侧空白浪费的直接度量）。"""
    out = []
    for ln in lines:
        plain = U.plain(ln)
        out.append(len(plain) - len(plain.rstrip()))
    return out


def geometry(sizes=SIZES, sidebar=None):
    rows_out = []
    for cols, nrows in sizes:
        st = _chat_state(sidebar)
        lines = V.render_frame(st, cols, nrows)
        widths = [U.dw(ln) for ln in lines]
        content_cols = max((len(U.plain(ln).rstrip()) for ln in lines), default=0)
        bc = V.body_cols(st, cols)
        w = V.content_width(bc)
        rows_out.append({
            "cols": cols,
            "rows": nrows,
            "frame_rows": len(lines),
            "min_row_width": min(widths) if widths else 0,
            "max_row_width": max(widths) if widths else 0,
            "body_cols": bc,
            "content_width": w,
            "longest_content_col": content_cols,
            # 三个不同的"利用率"必须分开算，混用会得出互相矛盾的结论
            "content_width_ratio": round(w / cols, 4) if cols else 0.0,
            "ink_ratio": round(content_cols / cols, 4) if cols else 0.0,
            "right_blank_cols": cols - content_cols,
            "sidebar": bool(st.sidebar),
        })
    return rows_out


def _pct(samples, q):
    s = sorted(samples)
    i = min(len(s) - 1, max(0, int(round(q / 100.0 * (len(s) - 1)))))
    return s[i]


def latency(cols=150, nrows=40, n=120, sidebar=None):
    st = _chat_state(sidebar, pending=True)
    V.render_frame(st, cols, nrows)          # warmup
    samples = []
    for _ in range(n):
        t0 = time.perf_counter()
        V.render_frame(st, cols, nrows)
        samples.append((time.perf_counter() - t0) * 1000.0)
    return {"n": n, "p50": round(_pct(samples, 50), 3),
            "p95": round(_pct(samples, 95), 3),
            "max": round(max(samples), 3),
            "mean": round(statistics.fmean(samples), 3)}


def aa_control(cols=150, nrows=40, n=60, rounds=2, sidebar=None):
    """A/A 对照：同一实现跑两轮，两轮 P50 的差即同机噪声底。"""
    runs = [latency(cols, nrows, n, sidebar) for _ in range(rounds)]
    p50s = [r["p50"] for r in runs]
    spread = max(p50s) - min(p50s)
    rel = spread / max(1e-9, min(p50s))
    return {"runs": runs, "p50_spread_ms": round(spread, 3),
            "p50_relative_spread": round(rel, 4),
            "min_detectable": "改动需超过 ~%.0f%% 才能与同机噪声区分" % (rel * 100)}


def geomean(vals):
    vals = [v for v in vals if v and v > 0]
    if not vals:
        return 0.0
    return float(statistics.geometric_mean(vals))


def subprocess_aa(n=8):
    """跨进程 A/A：量化"同一份代码，两次独立运行"的离散度。"""
    here = os.path.abspath(__file__)
    p50s = []
    for _ in range(n):
        r = subprocess.run([sys.executable, here, "--json", "--latency-only"],
                           capture_output=True, text=True, timeout=300)
        try:
            p50s.append(json.loads(r.stdout)["latency"]["p50"])
        except Exception:                                     # noqa: BLE001
            pass
    if not p50s:
        return {"runs": 0}
    return {"runs": len(p50s),
            "p50_min": round(min(p50s), 3), "p50_max": round(max(p50s), 3),
            "p50_geomean": round(geomean(p50s), 3),
            "p50_cv": round(statistics.pstdev(p50s) / max(1e-9, statistics.fmean(p50s)), 4)}


def main(argv=None):
    ap = argparse.ArgumentParser(description="TUI 度量探针（只读）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--geometry-only", action="store_true")
    ap.add_argument("--latency-only", action="store_true")
    ap.add_argument("--cross-process", action="store_true",
                    help="跨进程 A/A（慢，8 次子进程）")
    ap.add_argument("--no-sidebar", action="store_true")
    args = ap.parse_args(argv)
    side = False if args.no_sidebar else None

    out = {}
    if not args.latency_only:
        out["geometry"] = geometry(sidebar=side)
    if not args.geometry_only:
        out["latency"] = latency(sidebar=side)
        out["aa_control"] = aa_control(sidebar=side)
        if args.cross_process:
            out["cross_process_aa"] = subprocess_aa()
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if "geometry" in out:
        print("几何（确定性，0 方差）")
        print("%5s %5s %9s %11s %9s %10s %9s %9s" %
              ("cols", "rows", "行宽min", "content_w", "正文占比", "最长内容列",
               "墨迹占比", "右侧空白"))
        for r in out["geometry"]:
            print("%5d %5d %9d %11d %8.1f%% %10d %8.1f%% %9d" % (
                r["cols"], r["rows"], r["min_row_width"], r["content_width"],
                r["content_width_ratio"] * 100, r["longest_content_col"],
                r["ink_ratio"] * 100, r["right_blank_cols"]))
        print("说明：行宽=整行铺满（背景补齐，恒等于 cols）；正文占比=content_width/cols；")
        print("      墨迹占比=最长非空文本列/cols。三者语义不同，不要互相替代。")
    if "latency" in out:
        print("\n耗时（抽样，受同机时段噪声影响）")
        print(json.dumps(out["latency"], ensure_ascii=False))
        print("进程内 A/A：P50 轮间极差 %.3fms（%.1f%%）" % (
            out["aa_control"]["p50_spread_ms"],
            out["aa_control"]["p50_relative_spread"] * 100))
        if "cross_process_aa" in out:
            c = out["cross_process_aa"]
            print("跨进程 A/A：%d 次  P50 min %.3f / geo %.3f / max %.3f  CV %.1f%%"
                  % (c.get("runs", 0), c.get("p50_min", 0),
                     c.get("p50_geomean", 0), c.get("p50_max", 0),
                     c.get("p50_cv", 0) * 100))
    return 0


if __name__ == "__main__":
    sys.exit(main())

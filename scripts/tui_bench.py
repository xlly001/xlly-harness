#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TUI 帧渲染性能基准命令行入口（R136.93 / T659–T663）。

用法
----
    python scripts/tui_bench.py                          # 六场景 × 默认 15 样本
    python scripts/tui_bench.py --samples 50             # 尾部延迟研究
    python scripts/tui_bench.py --scenarios msgs-100,code-5000
    python scripts/tui_bench.py --json out.json --write-baseline base.json
    python scripts/tui_bench.py --baseline base.json     # 逐项绝对差 + 百分比

口径
----
* ``p50ms/p95ms/p99ms/maxms``：冷缓存单帧耗时（每个样本新建 State）；
* ``warm50``：同一 State 稳态重绘（命中行缓存）；
* ``bytes/sgr/lines``：帧输出确定性量；
* ``peakKB``：tracemalloc 单帧峰值增量；
* ``bodyLines/bodyKB``：正文完整排版后的规模（解释帧字节为何恒定）。

只测量，不改渲染。零第三方依赖。
"""
from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from xlly_harness.cli import tui_perf as P  # noqa: E402


def _parse_scenarios(text):
    """``a,b,c`` → 场景列表；未知名字交给 run_bench 报错。"""
    if not text:
        return None
    names = [x.strip() for x in text.split(",") if x.strip()]
    return names or None


def _print_header(report, elapsed):
    env = report["env"]
    print("TUI frame benchmark  schema=%s" % report["schema"])
    print("  env: python=%s color=%s theme=%s cols=%d rows=%d"
          % (env["python"], env["color_level"], env["theme"],
             env["cols"], env["rows"]))
    print("  samples=%d  cold=no-warmup(fresh State)  warm=steady(same State)"
          % report["samples"])
    print("  elapsed=%.1fs" % elapsed)
    print("")


def _print_shortcuts():
    print("scenarios:")
    for name in P.SCENARIOS:
        spec = P.SCENARIO_SPECS[name]
        print("  %-14s %s" % (name, spec["what"]))


def _warn_env_mismatch(current, baseline):
    """基线跨环境比较会误导：配色等级/主题不同，字节数本就不同。"""
    cur = current.get("env") or {}
    base = baseline.get("env") or {}
    diffs = [k for k in ("color_level", "theme", "python")
             if cur.get(k) != base.get(k)]
    if diffs:
        parts = ["%s: %r -> %r" % (k, base.get(k), cur.get(k)) for k in diffs]
        print("WARN baseline env differs: " + "; ".join(parts))
        print("     (bytes/sgr are only comparable within the same env)")


def _report_baseline(current, path):
    baseline = P.load_json(path)
    diffs = P.compare_reports(current, baseline)
    _warn_env_mismatch(current, baseline)
    changed = sum(1 for d in diffs if d["status"] == "changed")
    missing = sum(1 for d in diffs if d["status"].startswith("missing"))
    print("")
    print("baseline: %s" % path)
    print(P.format_diffs(diffs))
    print("")
    print("summary: changed=%d missing=%d total=%d"
          % (changed, missing, len(diffs)))


def _emit_json(report, args):
    if args.json:
        P.save_json(report, args.json)
        print("")
        print("json: %s" % os.path.abspath(args.json))
    if args.write_baseline:
        P.save_json(report, args.write_baseline)
        print("baseline written: %s" % os.path.abspath(args.write_baseline))


def _build_parser():
    ap = argparse.ArgumentParser(
        prog="tui_bench", description="TUI frame render benchmark (R136.93)")
    ap.add_argument("--samples", type=int, default=15,
                    help="samples per scenario (default 15; p99 needs >=100)")
    ap.add_argument("--cols", type=int, default=100, help="frame width (default 100)")
    ap.add_argument("--rows", type=int, default=30, help="frame height (default 30)")
    ap.add_argument("--scenarios", default="",
                    help="comma list, e.g. msgs-100,code-5000 (default: all six)")
    ap.add_argument("--det-runs", type=int, default=3,
                    help="cold runs for the byte-determinism check (0 disables)")
    ap.add_argument("--no-body", action="store_true",
                    help="skip the full-body layout profiling pass")
    ap.add_argument("--no-peak", action="store_true",
                    help="skip the tracemalloc peak pass")
    ap.add_argument("--json", default="", help="write the full report as JSON")
    ap.add_argument("--write-baseline", default="",
                    help="write this run as a baseline JSON")
    ap.add_argument("--baseline", default="",
                    help="compare against a stored baseline JSON")
    ap.add_argument("--list", action="store_true", help="list scenario ids and exit")
    return ap


def main(argv=None):
    args = _build_parser().parse_args(argv)
    if args.list:
        _print_shortcuts()
        return 0
    t0 = time.perf_counter()
    try:
        report = P.run_bench(
            scenarios=_parse_scenarios(args.scenarios),
            samples=args.samples, cols=args.cols, rows=args.rows,
            determinism_runs=args.det_runs,
            body=not args.no_body, peak=not args.no_peak)
    except KeyError as exc:
        print("ERROR: %s" % exc)
        return 2
    elapsed = time.perf_counter() - t0
    _print_header(report, elapsed)
    print(P.format_metrics_table(report))
    det = P.format_determinism(report)
    if det:
        print("")
        print("determinism (cold runs):")
        print(det)
    scale = P.format_scale(report)
    if scale:
        print("")
        print("scale:")
        print(scale)
    _emit_json(report, args)
    if args.baseline:
        try:
            _report_baseline(report, args.baseline)
        except (OSError, ValueError) as exc:
            print("ERROR: cannot read baseline %s: %s" % (args.baseline, exc))
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

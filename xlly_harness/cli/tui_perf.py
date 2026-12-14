# -*- coding: utf-8 -*-
"""TUI 帧渲染性能基准与剖析（R136.93 / T659–T663）。

本模块**只测量，不改渲染**：对 `cli.tui_frame.render_frame` 做黑盒计时，
并把「单帧构造成本」与「稳态重绘成本」分开报告 —— 前者每个样本都新建
一个 `State`（行缓存为空，冷启动），后者在同一个 `State` 上连续重绘
（命中 `tui_msgview._msg_lines` 的行缓存）。混在一起报会得出互相矛盾的
结论：长消息冷帧 1.2s、稳态帧 15ms，两个数都是真的，但回答的问题不同。

六个固定场景（数据全部由下标生成，无随机数、无时间戳）：
  · ``msgs-100`` / ``msgs-1000`` / ``msgs-10000``：一条助手正文，N 行；
  · ``table-2000x30``：2000 行 × 30 列的 Markdown 管道表格；
  · ``code-5000``：一个 5000 行的围栏 Python 代码块；
  · ``mixed``：用户/思考/工具/正文/代码/表格/通知混合的日常长会话。

指标口径：
  · ``ms``：冷缓存单帧耗时（p50/p95/p99/max/mean/stdev），单位毫秒；
  · ``warm_ms``：同一 State 稳态重绘耗时，口径同上；
  · ``bytes``：整帧 UTF-8 字节数（确定性量，不受计时抖动影响）；
  · ``sgr``：SGR 序列（``ESC [ ... m``）条数；
  · ``lines``：帧行数；
  · ``peak_kb``：`tracemalloc` 在单帧构造期间的峰值增量（KiB）；
  · ``body``：把消息正文**完整排版**后的总行数/字节（视口之外的正文也计入），
    用来回答「帧字节为什么不随消息变大」——视口裁剪后帧只含可见行。

统计口径必须同时报告**样本数**与**是否预热**（见 ``summarize`` 的
``n`` / ``warmup``）。``p95`` / ``p99`` 在样本数 < 20 时分辨率很粗，
会退化为 ``max``；需要研究尾部延迟时用 ``--samples 100`` 以上。
"""
from __future__ import annotations

import json
import math
import platform
import statistics
import time
import tracemalloc

from . import ui_spec as U
from .tui_composer_view import content_width
from .tui_frame import render_frame
from .tui_layout import body_cols
from .tui_msgview import _msg_lines
from .tui_state import Msg, State

SCHEMA = "xlly.tui_perf/1"

#: 场景 → 说明与「源行数」（用于规模效应曲线的横轴）。
SCENARIO_SPECS = {
    "msgs-100": {"lines": 100, "what": "single assistant message, 100 lines"},
    "msgs-1000": {"lines": 1000, "what": "single assistant message, 1000 lines"},
    "msgs-10000": {"lines": 10000, "what": "single assistant message, 10000 lines"},
    "table-2000x30": {"lines": 2000, "what": "markdown table 2000 rows x 30 cols"},
    "code-5000": {"lines": 5000, "what": "fenced python code block, 5000 lines"},
    "mixed": {"lines": 0, "what": "user/thinking/tool/assistant/table/notice mix"},
}

SCENARIOS = tuple(SCENARIO_SPECS)

_TEXT_CACHE = {}


# ══════════════════════════════════════════════════════
# 场景数据（纯函数、无随机数、无时间戳）
# ══════════════════════════════════════════════════════
def _prose(n):
    """N 行中英混排正文：既触发 CJK 双宽折行，也触发行内 Markdown 解析。"""
    return "\n".join(
        "第 %d 行：TUI frame benchmark line %d，包含中文与 English words，"
        "用于触发折行、着色与缓存。" % (i, i) for i in range(1, int(n) + 1))


def _table(nrows, ncols):
    """N 行 × M 列 Markdown 管道表格（行列均由下标生成）。"""
    head = "| " + " | ".join("c%02d" % c for c in range(1, ncols + 1)) + " |"
    sep = "| " + " | ".join("---" for _ in range(ncols)) + " |"
    rows = ["| " + " | ".join("r%dc%d" % (r, c) for c in range(1, ncols + 1))
            + " |" for r in range(1, nrows + 1)]
    return "\n".join([head, sep] + rows)


def _code(n):
    """一个 N 行的 Python 围栏代码块（含行号栏与语法着色）。"""
    body = "\n".join("    value_%d = compute(%d)  # step %d" % (i, i, i)
                     for i in range(1, int(n) + 1))
    return "```python\n" + body + "\n```"


def _mixed():
    """日常长会话：各消息类型都出现，总量约 900 行。"""
    parts = [
        ("user", "帮我把这个模块的性能基准补上，并给出可重复跑的基线。"),
        ("thinking", "先确认渲染入口，再决定冷帧/稳态帧分开测；"
                     "表格与代码块单独成场景。" * 3),
        ("tool", "read_file"),
        ("assistant", _prose(200)),
        ("assistant", "下面是核心实现：\n\n" + _code(200)),
        ("assistant", "数据形状如下：\n\n" + _table(50, 8)),
        ("tool", "run_shell"),
        ("notice", "基准只做测量，本轮不改任何渲染实现。"),
    ]
    st = State()
    for kind, text in parts:
        if kind == "tool":
            st.msgs.append(Msg("tool", name=text, args={"path": "cli/tui_frame.py"},
                               preview="\n".join("preview %d" % i for i in range(1, 13)),
                               ok=True, elapsed=0.4))
        else:
            st.msgs.append(Msg(kind, text))
    return st


def scenario_text(name):
    """场景正文；同一进程内只生成一次（表格文本约 1.4 MB）。"""
    if name in _TEXT_CACHE:
        return _TEXT_CACHE[name]
    if name in ("msgs-100", "msgs-1000", "msgs-10000"):
        text = _prose(SCENARIO_SPECS[name]["lines"])
    elif name == "table-2000x30":
        text = _table(2000, 30)
    elif name == "code-5000":
        text = _code(5000)
    elif name == "mixed":
        text = ""
    else:
        raise KeyError("unknown scenario: %r (known: %s)"
                       % (name, ", ".join(SCENARIOS)))
    _TEXT_CACHE[name] = text
    return text


def scenario_state(name):
    """新建一个场景 State（每次调用都是新对象、新行缓存）。

    ``_prefetching = True`` 显式关闭后台预排版线程：基准要测的是同步帧
    构造路径，后台线程会同时读写行缓存，让计时与命中数都不可复现。
    """
    if name == "mixed":
        st = _mixed()
    else:
        st = State()
        st.msgs = [Msg("assistant", scenario_text(name))]
    st._prefetching = True
    return st


# ══════════════════════════════════════════════════════
# 指标提取
# ══════════════════════════════════════════════════════
def frame_bytes(frame):
    """整帧 UTF-8 字节数（不含终端写入，只算渲染产出的字符串）。"""
    return sum(len(ln.encode("utf-8")) for ln in frame)


def count_sgr(frame):
    """统计 SGR 序列条数：``ESC [`` + 数字/分号/冒号 + ``m``。

    只认 SGR，不认 OSC 8 超链接（``ESC ] 8 ; ;``）与 APC 图形哨兵，
    否则「SGR 条数」会把非配色序列混进来。
    """
    total = 0
    for ln in frame:
        i = 0
        while True:
            i = ln.find("\x1b[", i)
            if i < 0:
                break
            j = i + 2
            while j < len(ln) and (ln[j].isdigit() or ln[j] in ";:"):
                j += 1
            if j < len(ln) and ln[j] == "m":
                total += 1
            i = j if j > i else i + 2
    return total


def frame_signature(frame):
    """确定性指纹：(行数, 字节数, SGR 条数)。"""
    return (len(frame), frame_bytes(frame), count_sgr(frame))


# ══════════════════════════════════════════════════════
# 统计
# ══════════════════════════════════════════════════════
def percentile(values, q):
    """最近秩百分位（nearest-rank），升序。

    样本数 < 20 时 p95/p99 会等于 max —— 这是口径本身的分辨率限制，
    不做插值伪造精度。空序列返回 0.0。
    """
    vals = sorted(float(v) for v in values)
    if not vals:
        return 0.0
    n = len(vals)
    rank = int(math.ceil((float(q) / 100.0) * n))
    idx = min(n - 1, max(0, rank - 1))
    return vals[idx]


def summarize(values, warmup=False):
    """一组耗时样本 → p50/p95/p99/max/mean/stdev + 样本数 + 预热标记。"""
    vals = [float(v) for v in values]
    n = len(vals)
    mean = statistics.fmean(vals) if vals else 0.0
    stdev = statistics.pstdev(vals) if n > 1 else 0.0
    return {
        "n": n,
        "warmup": bool(warmup),
        "p50": round(percentile(vals, 50), 3),
        "p95": round(percentile(vals, 95), 3),
        "p99": round(percentile(vals, 99), 3),
        "max": round(max(vals), 3) if vals else 0.0,
        "mean": round(mean, 3),
        "stdev": round(stdev, 3),
    }


def growth_exponent(small, large, size_small, size_large):
    """log-log 规模指数：1.0=线性，>1 超线性，<1 亚线性。"""
    try:
        ratio = float(large) / float(small)
        size_ratio = float(size_large) / float(size_small)
        if ratio <= 0 or size_ratio <= 1:
            return 0.0
        return math.log(ratio) / math.log(size_ratio)
    except (TypeError, ValueError, ZeroDivisionError):
        return 0.0


def classify_growth(exponent, tol=0.15):
    """按指数把增长归类为 sublinear / linear / superlinear。"""
    if exponent > 1.0 + tol:
        return "superlinear"
    if exponent < 1.0 - tol:
        return "sublinear"
    return "linear"


# ══════════════════════════════════════════════════════
# 单场景测量
# ══════════════════════════════════════════════════════
def measure_peak_kb(name, cols=100, rows=30):
    """tracemalloc 峰值增量（KiB）：只统计单帧构造期间的新增分配。"""
    st = scenario_state(name)
    tracemalloc.start()
    try:
        tracemalloc.reset_peak()
        base = tracemalloc.get_traced_memory()[0]
        frame = render_frame(st, cols, rows)
        _cur, peak = tracemalloc.get_traced_memory()
        kept = len(frame)          # 保住 frame 引用，测完再释放
    finally:
        tracemalloc.stop()
    return round(max(0.0, (peak - base) / 1024.0), 2), kept


def measure_body(name, cols=100):
    """把场景里的每条消息**完整排版**，统计视口之外的正文规模。

    这是解释「帧字节恒定、冷帧耗时却随消息变长」的关键：帧只含可见行，
    真正的 O(N) 成本发生在消息排版阶段。
    """
    st = scenario_state(name)
    st.frame_cols = int(cols)
    w = content_width(body_cols(st, max(40, int(cols))))
    lines = []
    for m in list(st.msgs):
        lines.extend(_msg_lines(m, st, w))
    return {"lines": len(lines), "bytes": frame_bytes(lines),
            "sgr": count_sgr(lines)}


def measure_scenario(name, samples=15, cols=100, rows=30,
                     body=True, peak=True):
    """测量一个场景：冷帧样本 + 稳态样本 + 确定性指纹 + 峰值内存。"""
    if name not in SCENARIO_SPECS:
        raise KeyError("unknown scenario: %r" % (name,))
    n = max(1, int(samples))
    cold, warm, sigs = [], [], set()
    frame, st = None, None
    for _ in range(n):
        st = scenario_state(name)
        t0 = time.perf_counter()
        frame = render_frame(st, cols, rows)
        cold.append((time.perf_counter() - t0) * 1000.0)
        sigs.add(frame_signature(frame))
    for _ in range(n):
        t0 = time.perf_counter()
        frame_w = render_frame(st, cols, rows)
        warm.append((time.perf_counter() - t0) * 1000.0)
    sig_w = frame_signature(frame_w)
    out = {
        "scenario": name,
        "what": SCENARIO_SPECS[name]["what"],
        "source_lines": SCENARIO_SPECS[name]["lines"],
        "source_bytes": len(scenario_text(name).encode("utf-8")),
        "samples": n,
        "cols": int(cols),
        "rows": int(rows),
        "ms": summarize(cold),
        "warm_ms": summarize(warm, warmup=True),
        "bytes": frame_bytes(frame),
        "sgr": count_sgr(frame),
        "lines": len(frame),
        "cold_signatures": len(sigs),
        "cold_stable": len(sigs) == 1 and sig_w == frame_signature(frame),
    }
    if peak:
        pk, _kept = measure_peak_kb(name, cols, rows)
        out["peak_kb"] = pk
    if body:
        out["body"] = measure_body(name, cols)
    return out


def check_determinism(name, runs=3, cols=100, rows=30):
    """同一场景跑 N 次冷帧，逐次记录字节数并判断是否完全一致。"""
    runs = max(1, int(runs))
    sigs, times = [], []
    for _ in range(runs):
        st = scenario_state(name)
        t0 = time.perf_counter()
        frame = render_frame(st, cols, rows)
        times.append(round((time.perf_counter() - t0) * 1000.0, 3))
        sigs.append(frame_signature(frame))
    return {
        "scenario": name,
        "runs": runs,
        "bytes": [s[1] for s in sigs],
        "sgr": [s[2] for s in sigs],
        "lines": [s[0] for s in sigs],
        "identical": len(set(sigs)) == 1,
        "ms": times,
    }


# ══════════════════════════════════════════════════════
# 汇总 / 基线对比
# ══════════════════════════════════════════════════════
def env_info(cols=100, rows=30):
    """记录会改变字节数/配色的环境量，避免跨环境拿基线硬比。"""
    return {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "color_level": U.level(),
        "theme": U.theme_name(),
        "cols": int(cols),
        "rows": int(rows),
    }


def run_bench(scenarios=None, samples=15, cols=100, rows=30,
              determinism_runs=3, body=True, peak=True):
    """跑完整基准，返回可直接 JSON 序列化的报告。"""
    names = list(scenarios) if scenarios else list(SCENARIOS)
    for name in names:
        if name not in SCENARIO_SPECS:
            raise KeyError("unknown scenario: %r" % (name,))
    report = {
        "schema": SCHEMA,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "env": env_info(cols, rows),
        "samples": int(samples),
        "cols": int(cols),
        "rows": int(rows),
        "scenarios": {},
        "determinism": {},
    }
    for name in names:
        report["scenarios"][name] = measure_scenario(
            name, samples=samples, cols=cols, rows=rows, body=body, peak=peak)
        if determinism_runs:
            report["determinism"][name] = check_determinism(
                name, runs=determinism_runs, cols=cols, rows=rows)
    return report


#: 基线对比覆盖的指标路径（顺序即输出顺序）。
_COMPARE_FIELDS = (
    ("ms.p50", ("ms", "p50")),
    ("ms.p95", ("ms", "p95")),
    ("ms.p99", ("ms", "p99")),
    ("ms.max", ("ms", "max")),
    ("warm_ms.p50", ("warm_ms", "p50")),
    ("bytes", ("bytes",)),
    ("sgr", ("sgr",)),
    ("lines", ("lines",)),
    ("peak_kb", ("peak_kb",)),
    ("body.lines", ("body", "lines")),
    ("body.bytes", ("body", "bytes")),
)


def _dig(obj, path):
    cur = obj
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


def compare_reports(current, baseline):
    """逐场景逐指标给出绝对差与百分比；基线缺项标 ``missing``。"""
    rows = []
    base_sc = (baseline or {}).get("scenarios") or {}
    cur_sc = (current or {}).get("scenarios") or {}
    for name in cur_sc:
        cur = cur_sc.get(name) or {}
        base = base_sc.get(name)
        for label, path in _COMPARE_FIELDS:
            cv = _dig(cur, path)
            if base is None:
                rows.append({"scenario": name, "metric": label, "baseline": None,
                             "current": cv, "diff": None, "pct": None,
                             "status": "missing_scenario"})
                continue
            bv = _dig(base, path)
            if cv is None or bv is None:
                rows.append({"scenario": name, "metric": label, "baseline": bv,
                             "current": cv, "diff": None, "pct": None,
                             "status": "missing_metric"})
                continue
            diff = float(cv) - float(bv)
            pct = (diff / float(bv) * 100.0) if float(bv) != 0.0 else None
            rows.append({
                "scenario": name, "metric": label,
                "baseline": bv, "current": cv,
                "diff": round(diff, 3),
                "pct": (round(pct, 3) if pct is not None else None),
                "status": "same" if abs(diff) < 1e-9 else "changed",
            })
    for name in base_sc:
        if name not in cur_sc:
            rows.append({"scenario": name, "metric": "*", "baseline": None,
                         "current": None, "diff": None, "pct": None,
                         "status": "missing_current"})
    return rows


# ══════════════════════════════════════════════════════
# 文本输出
# ══════════════════════════════════════════════════════
_METRIC_HEADER = ("scenario", "n", "p50ms", "p95ms", "p99ms", "maxms",
                  "stdev", "warm50", "bytes", "sgr", "lines", "peakKB",
                  "bodyLines", "bodyKB")


def _metric_cells(name, sc):
    body = sc.get("body") or {}
    peak = sc.get("peak_kb")
    return (
        name,
        "%d" % sc.get("samples", sc.get("ms", {}).get("n", 0)),
        "%.2f" % sc["ms"]["p50"],
        "%.2f" % sc["ms"]["p95"],
        "%.2f" % sc["ms"]["p99"],
        "%.2f" % sc["ms"]["max"],
        "%.2f" % sc["ms"]["stdev"],
        "%.2f" % sc["warm_ms"]["p50"],
        "%d" % sc["bytes"],
        "%d" % sc["sgr"],
        "%d" % sc["lines"],
        "-" if peak is None else "%.1f" % peak,
        "-" if "lines" not in body else "%d" % body["lines"],
        "-" if "bytes" not in body else "%.1f" % (body["bytes"] / 1024.0),
    )


def format_metrics_table(report):
    """六场景全指标 ASCII 表（列宽按内容自适应）。"""
    rows = [_METRIC_HEADER]
    for name, sc in (report.get("scenarios") or {}).items():
        rows.append(_metric_cells(name, sc))
    widths = [max(len(r[i]) for r in rows) for i in range(len(_METRIC_HEADER))]
    out = []
    for r in rows:
        out.append("  ".join(c.ljust(widths[i]) for i, c in enumerate(r)).rstrip())
    return "\n".join(out)


def format_determinism(report):
    """确定性证据：每个场景逐次字节数 + 是否完全一致。"""
    det = report.get("determinism") or {}
    if not det:
        return ""
    out = []
    for name, item in det.items():
        out.append("%-14s runs=%d bytes=%s sgr=%s lines=%s identical=%s"
                   % (name, item["runs"], item["bytes"], item["sgr"],
                      item["lines"], item["identical"]))
    return "\n".join(out)


def scale_curve(report, base="msgs-100", large="msgs-10000"):
    """规模效应：耗时/帧字节/正文字节各自相对源行数的增长倍数与指数。"""
    sc = report.get("scenarios") or {}
    if base not in sc or large not in sc:
        return None
    a, b = sc[base], sc[large]
    size_ratio = float(SCENARIO_SPECS[large]["lines"]) / float(
        SCENARIO_SPECS[base]["lines"] or 1)
    t_ratio = b["ms"]["p50"] / a["ms"]["p50"] if a["ms"]["p50"] else 0.0
    f_ratio = (b["bytes"] / a["bytes"]) if a["bytes"] else 0.0
    body_a = (a.get("body") or {}).get("bytes")
    body_b = (b.get("body") or {}).get("bytes")
    b_ratio = (body_b / body_a) if body_a else 0.0
    return {
        "base": base, "large": large, "size_ratio": size_ratio,
        "time_ratio": round(t_ratio, 3),
        "time_exponent": round(growth_exponent(a["ms"]["p50"], b["ms"]["p50"],
                                               SCENARIO_SPECS[base]["lines"],
                                               SCENARIO_SPECS[large]["lines"]), 3),
        "frame_bytes_ratio": round(f_ratio, 3),
        "body_bytes_ratio": round(b_ratio, 3),
    }


def format_scale(report):
    """规模效应一行摘要（同时给出 100→10000 与 1000→10000 两个窗口）。"""
    out = []
    for base, large in (("msgs-100", "msgs-10000"), ("msgs-1000", "msgs-10000")):
        cur = scale_curve(report, base, large)
        if not cur:
            continue
        kind = classify_growth(cur["time_exponent"])
        out.append(
            "%s -> %s: lines x%.0f, time x%.2f (exponent %.3f, %s), "
            "frame bytes x%.2f, body bytes x%.2f"
            % (base, large, cur["size_ratio"], cur["time_ratio"],
               cur["time_exponent"], kind, cur["frame_bytes_ratio"],
               cur["body_bytes_ratio"]))
    return "\n".join(out)


def format_diffs(diffs):
    """基线差异表：每项绝对差与百分比。"""
    head = ("scenario", "metric", "baseline", "current", "diff", "pct", "status")
    rows = [head]
    for d in diffs:
        rows.append((d["scenario"], d["metric"],
                     "-" if d["baseline"] is None else "%.3f" % float(d["baseline"]),
                     "-" if d["current"] is None else "%.3f" % float(d["current"]),
                     "-" if d["diff"] is None else "%+.3f" % float(d["diff"]),
                     "-" if d["pct"] is None else "%+.2f%%" % float(d["pct"]),
                     d["status"]))
    widths = [max(len(r[i]) for r in rows) for i in range(len(head))]
    return "\n".join("  ".join(c.ljust(widths[i]) for i, c in enumerate(r)).rstrip()
                     for r in rows)


# ══════════════════════════════════════════════════════
# JSON
# ══════════════════════════════════════════════════════
def save_json(obj, path):
    """写 JSON（UTF-8、缩进 2、结尾换行）。"""
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2, sort_keys=False)
        fh.write("\n")
    return path


def load_json(path):
    """读 JSON；文件不存在/损坏时抛出可读异常（不静默返回空）。

    [P0-4 2026-11-13] 读取落进 `try`：`json_read_guard_test` 要求
    `xlly_harness/` 里每一处 `json.load` 都可兜（白名单为空，不许开豁免）。
    语义不变——仍然抛异常、不静默返回空；只是把 `OSError` / `JSONDecodeError`
    包成带文件名的 `ValueError`，让上层的 `except (OSError, ValueError)`
    与日志都能一眼看出是哪个文件坏了。`scripts/tui_bench.py::_report_baseline`
    的调用点本来就是 `except (OSError, ValueError)`，不构成行为变更。
    """
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except OSError as exc:
        raise ValueError("读不了 %s：%s" % (path, exc)) from exc
    except ValueError as exc:               # JSONDecodeError 是 ValueError 子类
        raise ValueError("损坏的 JSON %s：%s" % (path, exc)) from exc

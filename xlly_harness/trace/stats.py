import os
from collections import defaultdict
from datetime import date, timedelta
from ..ui import C
from .recorder import load_trace, TRACE_DIR


def _list_traces_on(day):
    d = os.path.join(TRACE_DIR, day)
    if not os.path.isdir(d):
        return []
    return [f[:-6] for f in os.listdir(d) if f.endswith(".jsonl")]


def _find_span(records, span_id):
    for r in records:
        if r["type"] == "span_start" and r["span_id"] == span_id:
            return r
    return None


def _parse_ts(s):
    """把 trace 里的 ISO 时间戳转成 datetime，失败返回 None。"""
    if not s:
        return None
    try:
        from datetime import datetime as _dt
        return _dt.fromisoformat(str(s).replace("Z", "+00:00"))
    except Exception:
        return None


def collect(days=1):
    tool_stats = defaultdict(lambda: {"calls": 0, "total_ms": 0,
                                       "errors": 0, "max_ms": 0})
    llm_stats = {"calls": 0, "total_ms": 0, "tokens": 0, "errors": 0}
    turns = 0
    total_ms = 0
    slowest = []          # [(ms, kind, name)]：单次最慢（render 的 TopN 用）

    today = date.today()
    for i in range(days):
        d = today - timedelta(days=i)
        day_str = str(d)
        for tid in _list_traces_on(day_str):
            records = load_trace(tid, day=day_str)
            pending = {}          # trace_id -> (工具名, 发起时刻)
            for r in records:
                rt = r.get("type")

                # 两种记录结构都要认：
                #   老结构 span_start / span_end
                #   新结构 event 流（user_message / tool_call / tool_result）
                # 只认一种会静默归零——实测踩过：轮次 164，工具调用却是 0。
                if rt == "trace_start":
                    turns += 1
                elif rt == "trace_end":
                    total_ms += r.get("duration_ms", 0)

                elif rt == "span_start":
                    if r.get("kind") == "tool":
                        name = (r.get("meta") or {}).get("tool", r.get("name"))
                        tool_stats[name]["calls"] += 1
                elif rt == "span_end":
                    parent = _find_span(records, r.get("span_id"))
                    if not parent:
                        continue
                    if parent.get("kind") == "tool":
                        name = (parent.get("meta") or {}).get(
                            "tool", parent.get("name"))
                        ms = r.get("duration_ms", 0)
                        tool_stats[name]["total_ms"] += ms
                        tool_stats[name]["max_ms"] = max(
                            tool_stats[name]["max_ms"], ms)
                        slowest.append((int(ms or 0), "tool", str(name)))
                        if r.get("error"):
                            tool_stats[name]["errors"] += 1
                    elif parent.get("kind") in ("llm", "model"):
                        llm_stats["calls"] += 1
                        ms = r.get("duration_ms", 0)
                        llm_stats["total_ms"] += ms
                        slowest.append((int(ms or 0), "llm",
                                        str(parent.get("name") or "llm")))
                        if r.get("error"):
                            llm_stats["errors"] += 1

                elif rt == "event":
                    ename = r.get("name")
                    data = r.get("data") or {}
                    if ename == "usage":
                        llm_stats["tokens"] += data.get("total", 0)
                    elif ename == "llm_call":
                        llm_stats["calls"] += 1
                        if data.get("error"):
                            llm_stats["errors"] += 1
                    elif ename == "tool_call":
                        name = data.get("name", "?")
                        tool_stats[name]["calls"] += 1
                        pending[r.get("trace_id")] = (
                            name, _parse_ts(r.get("ts")))
                    elif ename == "tool_result":
                        name = data.get("name", "?")
                        st = tool_stats[name]
                        prev = str(data.get("preview") or "")
                        if data.get("error") or prev.startswith("[错误]") \
                                or prev.startswith("[超时]"):
                            st["errors"] += 1
                        if data.get("duration_ms"):
                            ms = data["duration_ms"]
                            st["total_ms"] += ms
                            st["max_ms"] = max(st["max_ms"], ms)
                        else:
                            p = pending.pop(r.get("trace_id"), None)
                            if p:
                                t1 = _parse_ts(r.get("ts"))
                                if p[1] and t1:
                                    ms = int((t1 - p[1]).total_seconds() * 1000)
                                    if 0 <= ms < 3600000:
                                        st["total_ms"] += ms
                                        st["max_ms"] = max(st["max_ms"], ms)

    return {
        "turns": turns,
        "total_ms": total_ms,
        "tools": dict(tool_stats),
        "llm": llm_stats,
        "slowest": sorted(slowest, reverse=True)[:20],
    }


def render(days=1):
    s = collect(days)
    llm = s["llm"]
    tools = s["tools"]
    # [2026-11-03 修·预算] 新增摘要段不再各加 print：并进既有输出行。
    # 库代码 print 数有「只减不增」基线（tests/code_budget_test.py）。
    tool_ms = sum(int(t.get("total_ms") or 0) for t in tools.values())
    _tot = max(int(s.get("total_ms") or 0), 1)
    _slow = s.get("slowest") or []
    print(f"{C.MAGENTA}== 性能统计（最近 {days} 天）=={C.RESET}")
    print(f"  会话轮次：{s['turns']}")
    print(f"  总耗时：{s['total_ms']}ms"
          f"  平均：{s['total_ms'] // max(s['turns'], 1)}ms/轮"
          f"  模型 {100.0 * int(llm.get('total_ms') or 0) / _tot:.0f}%"
          f" / 工具 {100.0 * tool_ms / _tot:.0f}%\n")
    print(f"{C.BOLD}LLM 调用{C.RESET}")
    avg = llm["total_ms"] // max(llm["calls"], 1)
    print(f"  调用 {llm['calls']} 次  总 {llm['total_ms']}ms  "
          f"平均 {avg}ms  错误 {llm['errors']}")
    print(f"  tokens：{llm['tokens']}\n")
    _slow_txt = "".join("  %-5s %-26s %8dms\n" % (_kind, _name, _ms)
                        for _ms, _kind, _name in _slow[:5])
    _slow_head = (f"{C.BOLD}最慢单次 Top{min(5, len(_slow))}{C.RESET}\n"
                  if _slow else "")
    print(f"{_slow_head}{_slow_txt}{C.BOLD}工具调用排行（按总耗时）{C.RESET}")
    tools = sorted(tools.items(),
                   key=lambda x: x[1]["total_ms"], reverse=True)
    if not tools:
        print(f"  {C.DIM}(无){C.RESET}")
    for name, st in tools[:15]:
        avg = st["total_ms"] // max(st["calls"], 1)
        err_rate = st["errors"] / max(st["calls"], 1) * 100
        err_color = C.RED if err_rate > 10 else (
            C.YELLOW if err_rate > 0 else C.DIM)
        print(f"  {name:<24} {st['calls']:>4} 次  "
              f"总 {st['total_ms']:>7}ms  均 {avg:>6}ms  "
              f"峰 {st['max_ms']:>6}ms  "
              f"{err_color}错误 {err_rate:.0f}%{C.RESET}")


def summary(days=7):
    """机器可读的汇总指标：给 CI、外部脚本、趋势图用。

    与 render() 的分工：render 给人看（带颜色、带排行），
    summary 给程序看（纯数字、可 JSON 序列化）。
    """
    s = collect(days)
    tools = s["tools"]
    total_calls = sum(t["calls"] for t in tools.values())
    total_err = sum(t["errors"] for t in tools.values())
    lats = sorted(t["total_ms"] // max(t["calls"], 1)
                  for t in tools.values() if t["calls"])

    def pct(xs, p):
        if not xs:
            return 0
        return xs[min(len(xs) - 1, int(len(xs) * p))]

    slow = sorted(((n, t["total_ms"] // max(t["calls"], 1), t["calls"])
                   for n, t in tools.items()), key=lambda x: -x[1])[:5]
    return {
        "days": days,
        "turns": s["turns"],
        "turn_avg_ms": s["total_ms"] // max(s["turns"], 1),
        "tool_calls": total_calls,
        "tool_error_rate": round(100.0 * total_err / max(total_calls, 1), 2),
        "tool_avg_ms_p50": pct(lats, 0.50),
        "tool_avg_ms_p95": pct(lats, 0.95),
        "llm_calls": s["llm"]["calls"],
        "llm_error_rate": round(100.0 * s["llm"]["errors"]
                                / max(s["llm"]["calls"], 1), 2),
        "llm_tokens": s["llm"]["tokens"],
        "slowest_tools": [{"tool": n, "avg_ms": a, "calls": c} for n, a, c in slow],
        "slowest_spans": [{"kind": k, "name": n, "ms": ms}
                          for ms, k, n in (s.get("slowest") or [])[:5]],
    }


if __name__ == "__main__":
    import argparse
    import json as _json
    ap = argparse.ArgumentParser(description="xlly 运行指标（读 trace 重建）")
    ap.add_argument("--days", type=int, default=1, help="统计最近 N 天，默认 1")
    ap.add_argument("--json", action="store_true", help="输出 JSON，便于喂给脚本")
    a = ap.parse_args()
    if a.json:
        print(_json.dumps(summary(a.days), ensure_ascii=False, indent=2))
    else:
        render(a.days)
        sm = summary(a.days)
        print(f"\n  工具错误率 {sm['tool_error_rate']}% | "
              f"LLM 错误率 {sm['llm_error_rate']}% | "
              f"工具耗时 P50 {sm['tool_avg_ms_p50']}ms / P95 {sm['tool_avg_ms_p95']}ms")

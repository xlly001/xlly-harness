from difflib import SequenceMatcher

from ..ui import C
from .recorder import load_trace


def _sig(records):
    steps = []
    for r in records:
        if r["type"] == "span_start" and r.get("kind") in ("llm", "tool"):
            steps.append({
                "kind": r["kind"],
                "name": r["name"],
                "span_id": r["span_id"],
            })
    dur = {}
    err = {}
    for r in records:
        if r["type"] == "span_end":
            dur[r["span_id"]] = r.get("duration_ms", 0)
            if r.get("error"):
                err[r["span_id"]] = r["error"]

    if not steps:
        # [2026-10-04 修] 回退：recorder 目前**只写 event("tool_call")，不写
        # span_start/span_end**（agent/loop.py 的 _emit 只调 _rec.event）。
        # 实测 29 条真实轨迹全是 span=0 / tool_calls=27 —— 也就是说
        # 「步骤对齐」这一段永远是空的，这个功能实际上只有摘要能用。
        # 没有 span 时改用 tool_call 事件重建步骤序列，让对齐真的有内容。
        # 代价：拿不到单步耗时（span_end 才有），所以 delta_ms 恒为 0。
        for r in records:
            if r["type"] == "event" and r.get("name") == "tool_call":
                nm = (r.get("data") or {}).get("name") or "?"
                steps.append({"kind": "tool", "name": nm, "span_id": None,
                              "duration_ms": 0, "error": None})
        return steps

    for s in steps:
        s["duration_ms"] = dur.get(s["span_id"], 0)
        s["error"] = err.get(s["span_id"])
    return steps


def _summary(records):
    start = next((r for r in records if r["type"] == "trace_start"), None)
    end = next((r for r in records if r["type"] == "trace_end"), None)
    events = [r for r in records if r["type"] == "event"]
    tool_calls = [e for e in events if e.get("name") == "tool_call"]
    usage = [e for e in events if e.get("name") == "usage"]
    total_tokens = sum(u["data"].get("total", 0) for u in usage)
    errors = sum(1 for r in records
                 if r["type"] == "span_end" and r.get("error"))
    return {
        "start": start["ts"] if start else None,
        "duration_ms": end.get("duration_ms", 0) if end else 0,
        "steps": len([r for r in records if r["type"] == "span_start"]),
        "tool_calls": len(tool_calls),
        "tokens": total_tokens,
        "errors": errors,
    }


def _row(label, a, b):
    print(f"  {label:<12} A: {C.YELLOW}{a}{C.RESET}   B: {C.YELLOW}{b}{C.RESET}")


_SUMMARY_KEYS = ("duration_ms", "steps", "tool_calls", "tokens", "errors")


def diff_data(a_id, b_id):
    """结构化的轨迹对比结果（供 API / 前端用）。轨迹不存在时返回 None。

    [2026-10-04 修] 这个模块原先只有 diff()，而它**只 print、不 return**；
    server/routes_webui.traces_diff 却写成 `return {"diff": diff(a, b)}` ——
    于是 `/v1/traces/diff` 恒返回 `{"diff": null}`（实测确认），接口等于死的，
    前端就算做了对比页也拿不到任何数据。

    现在把「算」与「画」拆开：本函数只出数据，diff() 负责终端观感。
    """
    ra, rb = load_trace(a_id), load_trace(b_id)
    if not ra or not rb:
        return None

    sa, sb = _summary(ra), _summary(rb)
    steps_a, steps_b = _sig(ra), _sig(rb)
    sm = SequenceMatcher(None,
                         [f"{s['kind']}:{s['name']}" for s in steps_a],
                         [f"{s['kind']}:{s['name']}" for s in steps_b])

    align = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i1, i2):
                s = steps_a[k]
                t = steps_b[j1 + (k - i1)]
                align.append({
                    "tag": "equal", "kind": s["kind"], "name": s["name"],
                    "duration_a": s["duration_ms"],
                    "duration_b": t["duration_ms"],
                    "delta_ms": t["duration_ms"] - s["duration_ms"],
                    "error_a": s.get("error"), "error_b": t.get("error"),
                })
        elif tag == "replace":
            # 原先只打印两行「A 独有 / B 独有」，结构化后保留 replace 语义，
            # 前端可以成对显示（同一个位置换了工具）。
            for k in range(i1, i2):
                align.append({"tag": "replace", "side": "a",
                              "kind": steps_a[k]["kind"], "name": steps_a[k]["name"],
                              "duration_a": steps_a[k]["duration_ms"]})
            for k in range(j1, j2):
                align.append({"tag": "replace", "side": "b",
                              "kind": steps_b[k]["kind"], "name": steps_b[k]["name"],
                              "duration_b": steps_b[k]["duration_ms"]})
        elif tag == "delete":
            for k in range(i1, i2):
                align.append({"tag": "delete", "kind": steps_a[k]["kind"],
                              "name": steps_a[k]["name"],
                              "duration_a": steps_a[k]["duration_ms"],
                              "error_a": steps_a[k].get("error")})
        elif tag == "insert":
            for k in range(j1, j2):
                align.append({"tag": "insert", "kind": steps_b[k]["kind"],
                              "name": steps_b[k]["name"],
                              "duration_b": steps_b[k]["duration_ms"],
                              "error_b": steps_b[k].get("error")})

    return {
        "a": dict(sa, id=a_id),
        "b": dict(sb, id=b_id),
        "delta": {k: sb[k] - sa[k] for k in _SUMMARY_KEYS},
        "steps": align,
        "changed": sum(1 for x in align if x["tag"] != "equal"),
    }


def diff(a_id, b_id):
    """终端打印版（保留原有观感）。数据一律来自 diff_data()。"""
    d = diff_data(a_id, b_id)
    if not d:
        print(f"{C.RED}轨迹不存在{C.RESET}")
        return None
    sa, sb = d["a"], d["b"]
    print(f"{C.MAGENTA}== 轨迹对比 =={C.RESET}")
    print(f"  A: {C.YELLOW}{a_id}{C.RESET}   B: {C.YELLOW}{b_id}{C.RESET}\n")
    _row("总耗时", f"{sa['duration_ms']}ms", f"{sb['duration_ms']}ms")
    _row("span 数", sa["steps"], sb["steps"])
    _row("工具调用", sa["tool_calls"], sb["tool_calls"])
    _row("总 tokens", sa["tokens"], sb["tokens"])
    _row("错误数", sa["errors"], sb["errors"])

    print(f"\n{C.BOLD}步骤对齐：{C.RESET}")
    for it in d["steps"]:
        tag = it["tag"]
        if tag == "equal":
            delta = it["delta_ms"]
            sign = "+" if delta >= 0 else ""
            color = C.YELLOW if abs(delta) > 500 else C.DIM
            print(f"  {C.DIM}.{C.RESET} {it['name']:<24} "
                  f"{it['duration_a']}ms -> {it['duration_b']}ms  "
                  f"{color}{sign}{delta}ms{C.RESET}")
        elif tag in ("delete", "replace") and it.get("side", "a") == "a":
            print(f"  {C.RED}- {it['name']}（A 独有）{C.RESET}")
        elif tag == "insert" or (tag == "replace" and it.get("side") == "b"):
            print(f"  {C.GREEN}+ {it['name']}（B 独有）{C.RESET}")
    return d

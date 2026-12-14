from ..ui import C


def render(trace_id, records):
    if not records:
        print(f"{C.DIM}(无记录){C.RESET}")
        return
    start = next((r for r in records if r["type"] == "trace_start"), None)
    end = next((r for r in records if r["type"] == "trace_end"), None)
    print(f"{C.MAGENTA}== 轨迹 {trace_id} =={C.RESET}")
    if start:
        print(f"  开始：{start['ts']}")
    if end:
        print(f"  结束：{end['ts']}  耗时 {end.get('duration_ms', 0)}ms  "
              f"状态 {end.get('status', '?')}")

    spans = {}
    roots = []
    for r in records:
        if r["type"] == "span_start":
            spans[r["span_id"]] = {"info": r, "children": [], "events": []}
    for r in records:
        if r["type"] == "span_start":
            parent = r.get("parent")
            if parent and parent in spans:
                spans[parent]["children"].append(spans[r["span_id"]])
            else:
                roots.append(spans[r["span_id"]])
        elif r["type"] == "event":
            sid = r.get("span_id")
            if sid and sid in spans:
                spans[sid]["events"].append(r)

    for root in roots:
        _draw(root, 0)

    orphan = [r for r in records if r["type"] == "event"
              and not r.get("span_id")]
    if orphan:
        print(f"{C.DIM}  裸事件：{C.RESET}")
        for e in orphan:
            print(f"    - {e['name']}  {e.get('data')}")


def _draw(node, depth):
    info = node["info"]
    kind = info.get("kind", "?")
    name = info.get("name", "?")
    meta = info.get("meta", {})
    indent = "  " * (depth + 1)
    color = {
        "llm": C.GREEN, "tool": C.CYAN, "decision": C.YELLOW,
        "compact": C.DIM, "generic": "",
    }.get(kind, "")
    meta_str = ""
    if meta:
        if "tool" in meta:
            meta_str = f" ({meta['tool']})"
        elif "model" in meta:
            meta_str = f" ({meta['model']})"
        elif "chars" in meta:
            meta_str = f" ({meta['chars']} 字)"
    print(f"{indent}{color}>{C.RESET} {name}{C.DIM}{meta_str}{C.RESET}")
    for e in node["events"]:
        print(f"{indent}  {C.DIM}- {e['name']} {e.get('data', '')}{C.RESET}")
    for child in node["children"]:
        _draw(child, depth + 1)


def load_and_render(trace_id, day=None):
    from .recorder import load_trace
    records = load_trace(trace_id, day)
    render(trace_id, records)

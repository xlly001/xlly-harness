"""数据表格组件（data_table）。

把结构化数据渲染成对齐的终端表格：支持列定义、对齐、数值格式化、
排序、截断、汇总行。Agent 遇到"多行多列数据要展示"时自动调用它，
而不要自己用空格拼字符串、也不要写 markdown 表格。
"""

from .registry import tool
from ..ui import C, color_enabled, strip_ansi


# ── 格式化 ───────────────────────────────────
def _auto_fmt(v):
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, float):
        return f"{v:,.2f}" if abs(v) >= 1000 else f"{v:.2f}"
    if isinstance(v, int):
        return f"{v:,}"
    return str(v)


def _apply_fmt(v, fmt):
    if fmt is None or fmt == "":
        return _auto_fmt(v)
    try:
        if fmt in ("str", "s", "text"):
            return str(v)
        if fmt in ("int", "i", "d"):
            return f"{int(float(v)):,}"
        if fmt.startswith("float") or fmt.startswith("f"):
            n = 2
            if ":" in fmt:
                n = int(fmt.split(":")[1])
            return f"{float(v):,.{n}f}"
        if fmt.startswith("pct") or fmt.startswith("%"):
            n = 1
            if ":" in fmt:
                n = int(fmt.split(":")[1])
            x = float(v)
            if abs(x) <= 1:
                x *= 100
            return f"{x:.{n}f}%"
        if fmt in ("bytes", "size"):
            x = float(v)
            for unit in ("B", "K", "M", "G", "T"):
                if x < 1024 or unit == "T":
                    return f"{x:.1f}{unit}" if unit != "B" else f"{int(x)}B"
                x /= 1024
        if fmt.startswith("comma"):
            return f"{float(v):,.0f}"
        if fmt.startswith("fix:"):
            return f"{float(v):{fmt[4:]}}"
    except Exception:
        return _auto_fmt(v)
    return _auto_fmt(v)


def _col_spec(col):
    """把列定义规整成 (key, label, align, fmt)。"""
    if isinstance(col, dict):
        key = col.get("key", col.get("label", ""))
        label = col.get("label", key)
        align = col.get("align", "auto")
        fmt = col.get("format", col.get("fmt"))
        return key, label, align, fmt
    return str(col), str(col), "auto", None


def _is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _infer_align(cols, rows, idx):
    """没指定对齐时：数字列右对齐。"""
    seen = 0
    for r in rows:
        if idx < len(r) and r[idx] not in ("", None):
            seen += 1
            if not _is_num(r[idx]):
                return "left"
    return "right" if seen else "left"


def normalize(arg):
    """把灵活输入规整成 rich 的 table 块。

    返回 {"type":"table","headers":[...],"rows":[[...]],"aligns":[...]}
    """
    arg = arg or {}
    columns = arg.get("columns") or arg.get("headers") or []
    raw_rows = arg.get("rows") or arg.get("data") or []

    # 无列定义时从 dict 行推断
    if not columns and raw_rows and isinstance(raw_rows[0], dict):
        columns = list(raw_rows[0].keys())

    specs = [_col_spec(c) for c in columns]
    keys = [s[0] for s in specs]
    labels = [s[1] for s in specs]

    # 规范化每行为 list
    norm_rows = []
    for r in raw_rows:
        if isinstance(r, dict):
            norm_rows.append([r.get(k, "") for k in keys])
        elif isinstance(r, (list, tuple)):
            norm_rows.append(list(r))
        else:
            norm_rows.append([r])

    # 无列定义时补列
    if not labels and norm_rows:
        ncol = max(len(r) for r in norm_rows)
        labels = [f"列{i+1}" for i in range(ncol)]

    # 排序
    sort_by = arg.get("sort_by")
    if sort_by not in (None, "", False):
        idx = None
        if isinstance(sort_by, int):
            idx = sort_by
        elif sort_by in keys:
            idx = keys.index(sort_by)
        elif sort_by in labels:
            idx = labels.index(sort_by)
        if idx is not None:
            def _k(r):
                v = r[idx] if idx < len(r) else ""
                return (0, v) if _is_num(v) else (1, str(v))
            try:
                norm_rows.sort(key=_k, reverse=bool(arg.get("desc")))
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "tools/dataviz:132")

    # 汇总行
    if arg.get("summary"):
        tot = []
        for i in range(len(labels)):
            col = [r[i] for r in norm_rows if i < len(r)]
            nums = [x for x in col if _is_num(x)]
            spec_fmt = specs[i][3] if i < len(specs) else None
            if nums:
                tot.append(_apply_fmt(sum(nums), spec_fmt))
            else:
                tot.append("合计" if i == 0 else "")
        norm_rows.append(tot)

    # 截断
    limit = arg.get("limit") or 0
    note = ""
    try:
        limit = int(limit)
    except Exception:
        limit = 0
    if limit and len(norm_rows) > limit:
        note = f"（共 {len(norm_rows)} 行，显示前 {limit} 行）"
        norm_rows = norm_rows[:limit]

    # 格式化单元格
    fmt_rows = []
    for r in norm_rows:
        out = []
        for i, v in enumerate(r):
            spec_fmt = specs[i][3] if i < len(specs) else None
            out.append(_apply_fmt(v, spec_fmt) if v not in ("", None) else "")
        fmt_rows.append(out)

    # 对齐
    aligns = []
    for i in range(len(labels)):
        a = specs[i][2] if i < len(specs) else "auto"
        if a in ("auto", None, ""):
            a = _infer_align(None, norm_rows, i)
        a = {"l": "left", "r": "right", "c": "center", "left": "left",
             "right": "right", "center": "center"}.get(a, "left")
        aligns.append(a)

    block = {"type": "table", "headers": list(labels),
             "rows": fmt_rows, "aligns": aligns}
    if note:
        block["_note"] = note
    return block


def present(arg):
    """data_table 入参 → 界面展示结构（**CLI 与 TUI 唯一的结构转换**）。

    [2026-11-08 修·三界面一致] 以前三个界面各有一套简化转换：CLI 手写列/行
    映射（format/limit/sort/summary 全丢）、TUI 直接把入参摊成 JSON。现在
    屏幕排版之外的一切（排序 / 数值格式化 / limit / summary / 字段别名）都在
    这里一次做完，界面只负责把 rows 画成栅格。

    返回 ``{"title","headers","rows","aligns","note","footer"}``；取不到
    可展示的行时返回 ``None``（调用方退回普通工具卡/原样输出，不静默吞内容）。
    """
    arg = arg or {}
    try:
        blk = normalize(arg)
    except Exception:                                    # noqa: BLE001
        return None
    raw_rows = blk.get("rows") or []
    headers = [str(h) for h in (blk.get("headers") or [])]
    if not raw_rows or not headers:
        return None
    return {
        "title": str(arg.get("title") or arg.get("caption") or "").strip(),
        "headers": headers,
        "rows": [[str(c) for c in r] for r in raw_rows],
        "aligns": list(blk.get("aligns") or []),
        "note": str(blk.get("_note") or "").strip(),
        "footer": str(arg.get("footer") or "").strip(),
    }


def render(arg):
    """渲染成完整字符串（供 CLI 直接打印）。"""
    block = normalize(arg)
    from ..cli import rich
    title = (arg or {}).get("title") or (arg or {}).get("caption")
    lines = []
    if title:
        lines.append(f"{C.BOLD}{C.MAGENTA}== {title} =={C.RESET}")
    lines.append(rich._render_table(block))
    note = block.get("_note")
    if note:
        lines.append(f"{C.DIM}{note}{C.RESET}")
    footer = (arg or {}).get("footer")
    if footer:
        lines.append(f"{C.DIM}{footer}{C.RESET}")
    text = "\n".join(lines)
    return text if color_enabled() else strip_ansi(text)


@tool("data_table",
      "【数据表格组件】把结构化数据渲染成对齐的终端表格。"
      "只要要展示 ≥2 行 × ≥1 列的数据（列表、指标对比、结果集、清单），"
      "就用它，不要用空格拼字符串、也不要用 markdown 表格。\n"
      "入参：\n"
      "  columns: 列定义。字符串或 {key,label,align,format}。"
      "align 取 left/right/center（自动：数字右对齐）。"
      "format 取 int / float:2 / pct:1 / bytes / comma / str。\n"
      "  rows: 行数据。每行是 dict（按 key 取值）或 list（按列顺序）。\n"
      "  title/caption: 表格标题；footer: 表下说明；\n"
      "  sort_by: 列 key/label/序号；desc: 是否降序；\n"
      "  limit: 最多显示行数；summary: true 时加一行数值合计。\n"
      "示例：\n"
      "  data_table(columns=[\"文件\",{\"key\":\"size\",\"label\":\"大小\","
      "\"format\":\"bytes\",\"align\":\"right\"}],"
      " rows=[[\"a.py\",12000],[\"b.py\",800]]).",
      {"columns": {"type": "array", "description": "列定义（字符串或 {key,label,align,format}）"},
       "rows": {"type": "array", "description": "行数据（dict 或 list）"},
       "title": {"type": "string", "description": "表格标题"},
       "footer": {"type": "string", "description": "表下说明"},
       "sort_by": {"type": "string", "description": "排序列（key/label/序号）"},
       "desc": {"type": "boolean", "description": "降序"},
       "limit": {"type": "integer", "description": "最多显示行数"},
       "summary": {"type": "boolean", "description": "加数值合计行"}},
      ["rows"])
def _data_table(columns=None, rows=None, title=None, footer=None,
                sort_by=None, desc=False, limit=0, summary=False,
                caption=None, data=None, headers=None):
    arg = {"columns": columns, "rows": rows or data, "title": title or caption,
           "footer": footer, "sort_by": sort_by, "desc": desc,
           "limit": limit, "summary": summary}
    if not headers is None and not columns:
        arg["columns"] = headers
    try:
        block = normalize(arg)
        nr = len(block["rows"])
        nc = len(block["headers"])
        return (f"[data_table] 已渲染表格 {nr} 行 × {nc} 列"
                + (f"：{' | '.join(map(str, block['headers']))}" if nc else ""))
    except Exception as e:
        return f"[data_table 异常] {e}"

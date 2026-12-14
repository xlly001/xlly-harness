"""输出工具：块归一、纯文本分块、终端行数估算。

从 cli/repl.py 拆出（P1 降低单文件复杂度）。均为纯函数，
不依赖 repl 的运行时状态，可独立测试。
"""

from ..utils import os_compat
import os
import re as _re_guard
import unicodedata as _ud_guard


def _phys_lines(text):

    """估算一段（含 ANSI 的）文本在终端占用的物理行数。"""

    clean = _re_guard.sub(r"\x1b\[[0-9;]*m", "", text or "")

    try:

        cols = os_compat.get_terminal_width() or 80

    except Exception:

        cols = 80

    total = 0

    for seg in clean.split("\n"):

        from .widths import dw as _wdw2      # [2026-10-04] 收敛
        w = _wdw2(seg)

        total += max(1, -(-w // cols))

    return total


def _strip_md(s):
    """去掉行内 Markdown 标记，只留纯文本（供标题等自带配色的块使用）。"""
    # [2026-10-02 fix] 先去掉行首的 # 标题标记。此前漏了这一步，
    # `### 新建文件` 会连着井号一起显示成 `▐▌ ### 新建文件 ────`。
    s = _re_guard.sub(r"^\s*#{1,6}\s+", "", s)
    s = _re_guard.sub(r"`([^`\n]+)`", r"\1", s)
    s = _re_guard.sub(r"\*\*([^*\n]+)\*\*", r"\1", s)
    s = _re_guard.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"\1", s)
    return s


def _split_fences(text):
    """按 ``` 围栏把文本切成 [{kind, lang, text}, ...]。

    [2026-10-01 新增] 代码高亮的前置：不先把围栏切出来，代码会被当成普通
    段落走行内 Markdown 转换（星号、下划线还会被改写），rich 侧也就永远
    收不到 code 块、高亮无从谈起。

    围栏未闭合时（流式输出中途）剩余部分按代码处理，不让它退化成正文。
    """
    segs = []
    buf = []
    lang = None
    for line in (text or "").split("\n"):
        m = _FENCE_RE.match(line)
        if m:
            if lang is None:
                segs.append({"kind": "text", "lang": "", "text": "\n".join(buf)})
                buf = []
                lang = (m.group(1) or "").strip() or "plain"
            else:
                segs.append({"kind": "code", "lang": lang, "text": "\n".join(buf)})
                buf = []
                lang = None
            continue
        buf.append(line)

    tail = "\n".join(buf)
    if lang is not None:
        segs.append({"kind": "code", "lang": lang, "text": tail})
    else:
        segs.append({"kind": "text", "lang": "", "text": tail})
    return [s for s in segs
            if s["kind"] == "code" or (s["text"] and s["text"].strip())]


_FENCE_RE = _re_guard.compile(r"^\s*```+\s*([A-Za-z0-9_+#.\-]*)\s*$")


def _text_to_blocks(text, max_w=0):
    """把一段纯文本按结构自动转成富文本块（代码块/标题/列表/正文）。

    [2026-09-29 fix] 行内 Markdown（加粗/代码/斜体）在此转换为 ANSI：
    rich 渲染层不做 Markdown 转换，若不在此处理，守卫重绘后星号会原样
    露出（用户截图实证）。标题自带渐变配色，用 _strip_md 去标记。

    [2026-10-01] 先按 ``` 围栏切分：围栏内的内容单独成 code 块，
    交给 rich._render_code_v2 做语法高亮（正文用亮色 bright 配色）。
    """
    if not text or not text.strip():
        return []
    try:
        from . import md_fix as _mf
        _conv = _mf._inline
    except Exception:
        _mf = None

        def _conv(x):
            return x

    blocks = []
    for seg in _split_fences(text):
        if seg["kind"] == "code":
            blocks.append({
                "type": "code",
                "text": seg["text"].rstrip("\n"),
                "lang": seg["lang"],
                "filename": "",
                "start_line": 1,
            })
            continue
        blocks.extend(_text_seg_to_blocks(seg["text"], max_w, _conv, _mf))
    return blocks


def _text_seg_to_blocks(text, max_w, _conv, _mf):
    """纯文本段 -> 块（标题/列表/正文）。代码围栏已在上层剥离。"""
    if not text or not text.strip():
        return []
    blocks = []
    paras = _re_guard.split(r"\n\s*\n", text.strip())
    for i, p in enumerate(paras):
        lines = [l for l in p.split("\n") if l.strip()]
        if not lines:
            continue
        # [2026-10-02 fix] Markdown 表格必须整块渲染。
        # 此前这里只认列表和标题，`|` 开头的行落进兜底分支当正文输出，
        # 屏幕上就是纯竖线（用户反复反馈「表格还是没对齐」）。
        # 对齐依赖「知道整表列宽」，所以必须把连续表格行一次性交给
        # md_fix._convert_table，不能逐行处理。
        if len(lines) >= 2 and all(l.strip().startswith("|") for l in lines):
            if _mf is not None:
                try:
                    _tbl = _mf._convert_table(list(lines), max_w or 0)
                    blocks.append({"type": "text", "text": "\n".join(_tbl)})
                    continue
                except Exception as _e:
                    from ..quiet import note as _qnote
                    _qnote(_e, "cli/output_util:table")
            # 渲染不可用：原样输出，别把内容吞了
            blocks.append({"type": "text", "text": "\n".join(lines)})
            continue
        if all(_re_guard.match(r"^\s*[-*]\s+", l) for l in lines):
            blocks.append({"type": "list",
                           "items": [_conv(_re_guard.sub(r"^\s*[-*]\s+", "", l))
                                     for l in lines]})
            continue
        if all(_re_guard.match(r"^\s*\d+[.)]\s+", l) for l in lines):
            blocks.append({"type": "numbered",
                           "items": [_conv(_re_guard.sub(r"^\s*\d+[.)]\s+", "", l))
                                     for l in lines]})
            continue
        # [2026-09-30 fix] 旁白常以句末标点收尾，标题通常不带。
        # 缺这层过滤会把「查清楚了喵。」这种随口一句误升级成章节标题。
        if i == 0 and len(p.strip()) <= 24 and "\n" not in p.strip() \
                and not _re_guard.search(r"[。！？!?.]$", p.strip()):
            blocks.append({"type": "title", "text": _strip_md(p.strip())})
            continue
        # 段内先按终端宽度软断行（标点处断开），再逐行转换
        _para_lines = []
        for _ln in p.strip().split("\n"):
            if _mf is not None and max_w and max_w > 0:
                _para_lines.extend(_mf._soft_wrap(_ln, max_w))
            else:
                _para_lines.append(_ln)
        blocks.append({"type": "text",
                       "text": "\n".join(_conv(l) for l in _para_lines)})
    return blocks


def _render_to_block(t, d):
    """把 render 工具的 (type, data) 归一成 rich 块字典。

    [2026-09-28 fix] render 工具的实现直接 print 到 server 进程 stdout，
    TUI 作为独立客户端收不到，导致 agent 用 render 输出的内容在终端里
    退化成纯文本。TUI 侧在此接管渲染，与 styled_output 走同一条链路。
    """
    if t in ("h1", "h2"):
        return {"type": "title", "text": str(d)}
    if t == "h3":
        return {"type": "subtitle", "text": str(d)}
    if t == "kv":
        return {"type": "kv", "pairs": d if isinstance(d, dict) else {}}
    if t == "table":
        if isinstance(d, dict):
            return {"type": "table", "headers": d.get("headers", []),
                    "rows": d.get("rows", [])}
        try:
            return {"type": "table", "headers": d[0], "rows": d[1]}
        except Exception:                                        # noqa: BLE001
            return {"type": "table", "headers": [], "rows": []}
    if t == "bullet":
        return {"type": "list",
                "items": d if isinstance(d, list) else [str(d)]}
    if t == "numbered":
        return {"type": "numbered",
                "items": d if isinstance(d, list) else [str(d)]}
    if t == "progress":
        dd = d if isinstance(d, dict) else {}
        return {"type": "progress", "label": dd.get("label", ""),
                "value": dd.get("cur", 0), "max": dd.get("total", 100)}
    if t == "bar":
        dd = d if isinstance(d, dict) else {}
        return {"type": "bar_chart",
                "items": [{"name": str(k), "value": v}
                          for k, v in dd.items()]}
    if t == "spark":
        return {"type": "sparkline", "data": d if isinstance(d, list) else []}
    if t == "tree":
        # 统一走 rich.normalize_tree：嵌套字典 / {name,children} / {root,children} 都能吃
        try:
            from .rich import normalize_tree
            root, children = normalize_tree(d)
            return {"type": "tree", "root": root, "children": children}
        except Exception:                                        # noqa: BLE001
            if isinstance(d, dict) and "root" in d:
                return {"type": "tree", **d}
            return {"type": "tree", "root": "", "children": _tree_conv(d)}
    if t == "panel":
        if isinstance(d, dict):
            body = d.get("lines", [])
            return {"type": "card", "title": d.get("title", ""),
                    "body": "\n".join(str(x) for x in body)}
        return {"type": "card", "title": "",
                "body": "\n".join(str(x) for x in (d or []))}
    if t == "big":
        return {"type": "banner", "text": str(d)}
    if t == "logo":
        return {"type": "box", "title": "",
                "lines": str(d).strip("\n").split("\n")}
    if t == "step":
        return _render_step_block(d)
    if t == "ok":
        return {"type": "success", "text": str(d)}
    if t == "warn":
        return {"type": "warn", "text": str(d)}
    if t == "err":
        return {"type": "error", "text": str(d)}
    if t == "info":
        return {"type": "note", "text": str(d)}
    return None


def _tree_conv(node):
    """把嵌套字典转成 {name, children} 列表（normalize_tree 不可用时的兜底）。"""
    out = []
    if isinstance(node, dict):
        for k, v in node.items():
            out.append({"name": str(k), "children": _tree_conv(v)})
    return out


def _render_step_block(d):
    """step 块：n/total + 可选 elapsed，转成 progress。"""
    dd = d if isinstance(d, dict) else {}
    n = int(dd.get("n", 0) or 0)
    total = int(dd.get("total", 0) or 0)
    label = f"步骤 {n}/{total}" if total else f"步骤 {n}"
    if dd.get("elapsed"):
        label += f"  {dd['elapsed']}s"
    return {"type": "progress", "label": label,
            "value": n, "max": total or (n or 1)}



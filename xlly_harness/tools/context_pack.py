# -*- coding: utf-8 -*-
"""任务上下文打包（2026-11-03 能力开发）：给子 agent/新会话准备最小相关上下文。

两种用法（可同时给）：
  · files="a.py,b.md"：按文件打包 —— 头信息 + 符号 outline + （有 query 时）
    命中 query 的符号代码块，否则取文件开头若干行；
  · query="要做什么"：在仓库里按符号名/内容挑相关文件（限数量），再按上面打包；
预算内尽量多给，超预算如实截断；只读、路径必须在该项目内、忽略 vendor。
不替代详细阅读：输出末尾会提示用 read_symbol/read_file 深入。
"""
from __future__ import annotations

import os
import re

from .registry import tool
from .code_symbols import KNOWN_EXT, PATTERNS, SKIP_DIRS, scan_file
from . import read_symbol as RS
from . import repo_map as RM

DEFAULT_BUDGET = 6000
MAX_FILES = 8
SNIPPET_LINES = 40
SYM_BLOCK_LINES = 60


def _tokens(text):
    t = str(text or "").lower()
    return [x for x in re.split(r"[^a-z0-9_\u4e00-\u9fff]+", t) if len(x) >= 2]


def _safe(base, rel):
    rel = str(rel or "").strip().replace("\\", "/")
    if not rel:
        return None
    full = rel if os.path.isabs(rel) else os.path.join(base, rel)
    full = os.path.abspath(full)
    try:
        if os.path.commonpath([base, full]) != base:
            return None
    except ValueError:
        return None
    return full if os.path.isfile(full) else None


def _candidates(base, max_files):
    exts = set(KNOWN_EXT)
    out = []
    for cur, dirs, names in os.walk(base):
        dirs[:] = sorted(d for d in dirs
                         if not d.startswith(".") and d not in SKIP_DIRS)
        for n in sorted(names):
            if os.path.splitext(n)[1].lower() in exts:
                out.append(os.path.join(cur, n))
                if len(out) >= max_files:
                    return out
    return out


def _pick_by_query(base, query, max_files):
    toks = _tokens(query)
    scored = []
    for p in _candidates(base, 400):
        try:
            with open(p, "r", encoding="utf-8", errors="replace") as f:
                text = f.read(200_000)
        except OSError:
            continue
        low = text.lower()
        score = sum(1 for t in toks if t in low)
        if score:
            scored.append((score, os.path.getmtime(p), p))
    scored.sort(key=lambda x: (-x[0], -x[1]))
    return [p for _s, _m, p in scored[:max_files]]


def _section(base, path, query):
    """一个文件的打包段落（不含整体预算判断）。"""
    rel = os.path.relpath(path, base).replace("\\", "/")
    syms = scan_file(path)
    parts = ["### %s（%d 个符号）" % (rel, len(syms))]
    if syms:
        parts.append("outline：" + "；".join(
            "%d:%s %s" % (s["line"], s["kind"], s["name"])
            for s in syms[:12]))
    toks = _tokens(query)
    picked = [s for s in syms
              if any(t in str(s["name"]).lower() for t in toks)][:3]
    if query and picked:
        for s in picked:
            blk = RS._block(path, s, SYM_BLOCK_LINES)
            if not blk:
                continue
            parts.append("```%s:%d %s %s" % (rel, s["line"], s["kind"],
                                             s["name"]))
            parts.extend(blk["code"])
            parts.append("```")
    elif not query:
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                rows = f.read().splitlines()[:SNIPPET_LINES]
            if rows:
                parts.append("```" + rel)
                parts.extend(rows)
                parts.append("```")
        except OSError:
            pass
    return "\n".join(parts)


def pack(query="", files="", path="", budget_chars=DEFAULT_BUDGET,
         max_files=MAX_FILES):
    """打包上下文；返回人读文本（预算内尽量多给，超预算如实标注）。"""
    base = os.path.abspath(str(path or os.getcwd()))
    if not os.path.isdir(base):
        return "[错误] 目录不存在：%s" % base
    try:
        budget = max(500, min(int(budget_chars or DEFAULT_BUDGET), 40000))
        max_files = max(1, min(int(max_files or MAX_FILES), 20))
    except (TypeError, ValueError):
        budget, max_files = DEFAULT_BUDGET, MAX_FILES
    q = str(query or "").strip()
    raw_files = [x for x in re.split(r"[,，\s]+", str(files or "")) if x.strip()]
    targets, skipped = [], []
    for rel in raw_files:
        full = _safe(base, rel)
        (targets if full else skipped).append(full or rel)
    if not targets and not q:
        return ("[错误] 需要 query 或 files（至少一个）：query 用来挑相关文件，"
                "files 指定要打包的文件")
    if not targets and q:
        targets = _pick_by_query(base, q, max_files)
        if not targets:
            return ("[上下文包] 没有找到与目标相关的已知语言文件；"
                    "可用 repo_map 看结构，或直接传 files")
    targets = [os.path.abspath(t) for t in targets if os.path.abspath(t)
               .startswith(base)][:max_files]
    lines = ["[上下文包] %s" % ("目标：%s" % q if q else "指定文件 %d 个"
                                % len(targets))]
    if q:
        try:
            m = RM.build_map(base, depth=1)
            top = " · ".join(m.get("top") or [])
            if top:
                lines.append("仓库顶层：" + top[:300])
        except Exception:                                    # noqa: BLE001
            pass
    used = 0
    included = 0
    for t in targets:
        sec = _section(base, t, q)
        cost = len(sec) + 1
        if used + cost > budget and included:
            lines.append("…（预算 %d 字符已用尽，剩余 %d 个文件未打包）"
                         % (budget, len(targets) - included))
            break
        if used + cost > budget:
            sec = sec[:max(200, budget - used - 20)] + "\n…（已截断）"
            cost = len(sec) + 1
        lines.append(sec)
        used += cost
        included += 1
    if skipped:
        lines.append("跳过（不存在/越界）：" + "、".join(str(x) for x in skipped[:6]))
    lines.append("—— 共 %d 文件 · %d/%d 字符；细节用 read_symbol / read_file 深入"
                 % (included, used, budget))
    return "\n".join(lines)


@tool("context_pack",
      "为子任务打包最小相关上下文（给子 agent/新会话）：files 指定文件或 query 按"
      "目标挑相关文件；每文件给符号 outline + 命中 query 的代码块（无 query 时给开头"
      "若干行）。总字符预算内尽量多给，超预算如实截断；路径必须在项目内、忽略"
      "vendor/缓存。只读快照，不替代 read_symbol/read_file。",
      {"query": {"type": "string"},
       "files": {"type": "string"},
       "path": {"type": "string"},
       "budget_chars": {"type": "integer"},
       "max_files": {"type": "integer"}},
      [])
def _context_pack_tool(query="", files="", path="", budget_chars=DEFAULT_BUDGET,
                       max_files=MAX_FILES):
    try:
        return pack(query, files=files, path=path,
                    budget_chars=budget_chars, max_files=max_files)
    except Exception as e:                                   # noqa: BLE001
        return "[错误] 上下文打包失败：%s: %s" % (type(e).__name__, e)

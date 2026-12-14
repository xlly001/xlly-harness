# -*- coding: utf-8 -*-
"""跨文件按名找符号（2026-11-03 能力开发）：定义在哪，一眼看到。

与 grep 的区别：只看**声明行**（def/class/func/struct…），噪声低得多；
与 code_symbols 的区别：按名字跨文件筛，而不是列整个 outline。

  · name 默认子串匹配（大小写不敏感）；exact=true 只认完全一致（仍忽略大小写）；
  · path 可以是目录或单个文件；ext 可限语言；
  · 忽略 .git/node_modules/虚拟环境/缓存目录；
  · 文件数/命中数/输出长度有上限，超限如实标注；
  · 找不到时用 difflib 给相近名字建议（不做语义搜索）。
"""
from __future__ import annotations

import difflib
import heapq
import os

from .registry import tool
from .code_symbols import KNOWN_EXT, PATTERNS, SKIP_DIRS, scan_file

MAX_OUTPUT = 5000


def _exts(ext_filter=""):
    e = str(ext_filter or "").strip().lower()
    if not e:
        return list(KNOWN_EXT)
    if not e.startswith("."):
        e = "." + e
    return [e] if e in PATTERNS else []


def _candidates(path, exts, max_files):
    base = os.path.abspath(str(path or os.getcwd()))
    files = []
    if os.path.isfile(base):
        return base, [base], False
    if not os.path.isdir(base):
        return base, None, False
    for cur, dirs, names in os.walk(base):
        dirs[:] = sorted(d for d in dirs
                         if not d.startswith(".") and d not in SKIP_DIRS)
        for n in sorted(names):
            if os.path.splitext(n)[1].lower() in exts:
                files.append(os.path.join(cur, n))
                if len(files) >= max_files + 1:
                    return base, files[:max_files], True
    return base, files, False


def find(name="", path="", ext="", exact=False, limit=40, max_files=300):
    """跨文件找符号声明；返回人读文本。"""
    nm = str(name or "").strip()
    if not nm:
        return "[错误] 需要 name（要查的符号名）"
    try:
        limit = max(1, min(int(limit or 40), 200))
        max_files = max(1, min(int(max_files or 300), 2000))
    except (TypeError, ValueError):
        limit, max_files = 40, 300
    exts = _exts(ext)
    if not exts:
        return "[错误] ext 不支持：%s（支持 %s）" % (ext, ", ".join(KNOWN_EXT))
    base, files, truncated = _candidates(path, exts, max_files)
    if files is None:
        return "[错误] 路径不存在：%s" % base
    want = nm.lower()
    hits, all_names = [], set()
    for p in files:
        rel = os.path.relpath(p, base if os.path.isdir(base)
                              else os.path.dirname(base)).replace("\\", "/")
        for s in scan_file(p):
            sname = str(s["name"])
            # 邻近名字建议只在「一处都没命中」时才用；已经命中过就没必要
            # 继续把全仓库符号名堆进集合。
            if not hits:
                all_names.add(sname)
            low = sname.lower()
            if exact:
                if low != want:
                    continue
                rank = 0
            elif low == want:
                rank = 0
            elif low.startswith(want):
                rank = 1
            elif want in low:
                rank = 2
            else:
                continue
            hits.append((rank, rel, s["line"], s["kind"], sname))
    total = len(hits)
    # 只需要前 limit 条：命中面很大时用 nsmallest（O(n log limit)，
    # 且与 sorted(...)[:limit] 结果、稳定性一致），避免全量排序。
    if total > limit:
        hits = heapq.nsmallest(limit, hits,
                               key=lambda x: (x[0], x[1], x[2]))
    else:
        hits.sort(key=lambda x: (x[0], x[1], x[2]))
    lines = ["[符号查找] %r（%s；扫描 %d 文件%s）"
             % (nm, "精确" if exact else "子串/前缀匹配", len(files),
                "，文件已截断" if truncated else "")]
    if not hits:
        near = difflib.get_close_matches(nm, sorted(all_names), n=8,
                                         cutoff=0.4)
        if near:
            lines.append("没有找到；相近的名字：" + "、".join(near))
        else:
            lines.append("没有找到（已扫描已知语言文件；可换 ext/path 或放宽 exact）")
        return "\n".join(lines)
    lines.append("命中 %d 处%s：" % (len(hits),
                                    "（共 %d，已截断）" % total
                                    if total > limit else ""))
    for _rank, rel, line, kind, sname in hits[:limit]:
        lines.append("  %s:%d %s %s" % (rel, line, kind, sname))
    text = "\n".join(lines)
    if len(text) > MAX_OUTPUT:
        text = text[:MAX_OUTPUT - 20] + "\n…（输出已截断）"
    return text


@tool("find_symbol",
      "跨文件按名查找符号**声明**（def/class/func/struct 等），返回 文件:行 kind 名字。"
      "默认子串并忽略大小写；exact=true 只认完全一致（仍忽略大小写）。"
      "path 限目录/文件，ext 限语言；忽略 vendor/缓存；找不到会给相近名字建议。"
      "只做行级正则，不做语义解析。",
      {"name": {"type": "string"},
       "path": {"type": "string"},
       "ext": {"type": "string"},
       "exact": {"type": "boolean"},
       "limit": {"type": "integer"}},
      ["name"])
def _find_symbol_tool(name="", path="", ext="", exact=False, limit=40):
    try:
        return find(name, path=path, ext=ext, exact=exact, limit=limit)
    except Exception as e:                                   # noqa: BLE001
        return "[错误] 符号查找失败：%s: %s" % (type(e).__name__, e)

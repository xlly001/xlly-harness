# -*- coding: utf-8 -*-
"""符号地图工具（2026-11-03 能力开发）：改代码前先定位，不必整文件读入。

只做**静态 outline**（正则行级，不做类型解析/语义分析）：文件名 -> 行号 -> 签名
（def/class/func/struct/impl 等）。支持 Python / JS / TS / Vue / Go / Rust /
Java / Kotlin；忽略 .git/node_modules/虚拟环境/缓存目录；文件数、符号数、
行数都有上限，超限如实标注。
"""
from __future__ import annotations

import os
import re

from .registry import tool

MAX_OUTPUT = 4000

SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv",
    "env", "dist", "build", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    "site-packages", "data", ".sessions", "runtime", "backups", "tmp",
    "archive", "_attic", ".idea", ".vscode", "coverage", ".tox",
}
#: 扩展名 -> [(kind, 正则)]；正则只取 group(1) 作为名字。
PATTERNS = {
    ".py": [("class", re.compile(r"^\s*class\s+(\w+)")),
            ("def", re.compile(r"^\s*(?:async\s+)?def\s+(\w+)"))],
    ".js": [("class", re.compile(r"^\s*(?:export\s+)?class\s+(\w+)")),
            ("func", re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+(\w+)")),
            ("func", re.compile(r"^\s*(?:export\s+)?const\s+(\w+)\s*=\s*(?:async\s*)?\("))],
    ".mjs": [("func", re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+(\w+)"))],
    ".ts": [("class", re.compile(r"^\s*(?:export\s+)?(?:abstract\s+)?class\s+(\w+)")),
            ("func", re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+(\w+)")),
            ("func", re.compile(r"^\s*(?:export\s+)?const\s+(\w+)\s*=\s*(?:async\s*)?\("))],
    ".tsx": [("class", re.compile(r"^\s*(?:export\s+)?class\s+(\w+)")),
             ("func", re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+(\w+)")),
             ("func", re.compile(r"^\s*(?:export\s+)?const\s+(\w+)\s*=\s*(?:async\s*)?\("))],
    ".vue": [("func", re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s+(\w+)")),
             ("func", re.compile(r"^\s*const\s+(\w+)\s*=\s*(?:async\s*)?\("))],
    ".go": [("func", re.compile(r"^func\s+(?:\([^)]*\)\s*)?(\w+)")),
            ("type", re.compile(r"^type\s+(\w+)\s+(?:struct|interface)")),
            ("type", re.compile(r"^type\s+(\w+)\s+"))],
    ".rs": [("fn", re.compile(r"^\s*(?:pub\s+)?(?:async\s+)?fn\s+(\w+)")),
            ("struct", re.compile(r"^\s*(?:pub\s+)?struct\s+(\w+)")),
            ("enum", re.compile(r"^\s*(?:pub\s+)?enum\s+(\w+)")),
            ("impl", re.compile(r"^\s*impl(?:<[^>]*>)?\s+(\w+)"))],
    ".java": [("class", re.compile(r"^\s*(?:public|private|protected)?\s*(?:static\s+)?(?:final\s+)?(?:class|interface|enum)\s+(\w+)")),
              ("method", re.compile(r"^\s*(?:public|private|protected)\s+(?:static\s+)?[\w<>\[\], ?]+\s+(\w+)\s*\("))],
    ".kt": [("class", re.compile(r"^\s*(?:data\s+|sealed\s+|abstract\s+)?class\s+(\w+)")),
            ("func", re.compile(r"^\s*(?:private|public|internal)?\s*fun\s+(\w+)"))],
}
KNOWN_EXT = sorted(PATTERNS)

#: 每个正则的「必需字面量」预筛，与 PATTERNS 逐项对齐。
#: 含义：能命中该正则的行，必然包含元组里至少一个子串（只是必要条件）。
#: 例如 `^\s*class\s+(\w+)` 必然含 "class"；Java 的
#: `(?:public|private|protected)?...(?:class|interface|enum)` 必然含
#: class/interface/enum 之一。预筛不改变匹配结果，只把绝大多数不含关键字的
#: 源码行挡在正则引擎之外。
_HINT_RULES = {
    ".py": (("class",), ("def",)),
    ".js": (("class",), ("function",), ("const",)),
    ".mjs": (("function",),),
    ".ts": (("class",), ("function",), ("const",)),
    ".tsx": (("class",), ("function",), ("const",)),
    ".vue": (("function",), ("const",)),
    ".go": (("func",), ("type",), ("type",)),
    ".rs": (("fn",), ("struct",), ("enum",), ("impl",)),
    ".java": (("class", "interface", "enum"),
              ("public", "private", "protected")),
    ".kt": (("class",), ("fun",)),
}


def _build_scan_plan():
    """把 (kind, 正则) 与预筛字面量合并成扫描计划。

    条数对不上直接抛错：预筛写错会漏符号，比慢一点严重得多，必须在导入期
    暴露，而不是等扫描结果悄悄变少。
    """
    plan = {}
    for ext, pats in PATTERNS.items():
        needs = _HINT_RULES.get(ext, ())
        if len(needs) != len(pats):
            raise RuntimeError(
                "code_symbols 预筛表与 PATTERNS 条数不一致：%s (%d != %d)"
                % (ext, len(needs), len(pats)))
        plan[ext] = tuple((kind, rx, need)
                          for (kind, rx), need in zip(pats, needs))
    return plan


_SCAN_PLAN = _build_scan_plan()
#: 每种语言所有正则所需字面量的并集：一行连一个都不含，就整行跳过。
_QUICK_HINTS = {
    ext: tuple(sorted({h for _k, _rx, need in plan for h in need}))
    for ext, plan in _SCAN_PLAN.items()
}


def _lang_exts(ext_filter=""):
    e = str(ext_filter or "").strip().lower()
    if not e:
        return KNOWN_EXT
    if not e.startswith("."):
        e = "." + e
    return [e] if e in PATTERNS else []


def scan_file(path, max_lines=20000):
    """扫一个文件，返回 [{"line","kind","name"}]（行级正则，不做语义解析）。"""
    ext = os.path.splitext(path)[1].lower()
    plan = _SCAN_PLAN.get(ext)
    if not plan:
        return []
    quick = _QUICK_HINTS.get(ext, ())
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            rows = []
            for i, ln in enumerate(f, 1):
                if i > max_lines:
                    break
                # 粗筛：一行不含本语言任何声明关键字，就不必进正则引擎。
                if quick:
                    for hint in quick:
                        if hint in ln:
                            break
                    else:
                        continue
                for kind, rx, need in plan:
                    # 细筛：该条正则自身要求的字面量都不在这行，必然不匹配。
                    if need:
                        for hint in need:
                            if hint in ln:
                                break
                        else:
                            continue
                    m = rx.match(ln)
                    if m:
                        rows.append({"line": i, "kind": kind,
                                     "name": m.group(1)})
                        break
            return rows
    except OSError:
        return []


def scan(path="", ext="", max_files=30, max_symbols=150):
    """扫描文件或目录，返回人读 outline。"""
    base = os.path.abspath(str(path or os.getcwd()))
    try:
        max_files = max(1, min(int(max_files or 30), 200))
        max_symbols = max(5, min(int(max_symbols or 150), 500))
    except (TypeError, ValueError):
        max_files, max_symbols = 30, 150
    exts = _lang_exts(ext)
    if not exts:
        return "[错误] ext 不支持：%s（支持 %s）" % (ext, ", ".join(KNOWN_EXT))
    targets = []
    if os.path.isfile(base):
        targets = [base]
        root = os.path.dirname(base)
    elif os.path.isdir(base):
        root = base
        for cur, dirs, files in os.walk(base):
            dirs[:] = sorted(d for d in dirs
                             if not d.startswith(".") and d not in SKIP_DIRS)
            for name in sorted(files):
                if os.path.splitext(name)[1].lower() in exts:
                    targets.append(os.path.join(cur, name))
                    if len(targets) >= max_files + 1:
                        break
            if len(targets) >= max_files + 1:
                break
    else:
        return "[错误] 路径不存在：%s" % base
    truncated = len(targets) > max_files
    targets = targets[:max_files]
    lines = ["[符号地图] %s（%s；静态 outline，非语义解析）"
             % (root, ", ".join(exts))]
    shown = 0
    hit_files = 0
    for p in targets:
        syms = scan_file(p)
        if not syms:
            continue
        hit_files += 1
        rel = os.path.relpath(p, root).replace("\\", "/")
        lines.append("%s：" % rel)
        for s in syms:
            if shown >= max_symbols:
                break
            lines.append("  %d %s %s" % (s["line"], s["kind"], s["name"]))
            shown += 1
        if shown >= max_symbols:
            break
    if not hit_files:
        lines.append("（没有找到符号；检查路径/ext 是否正确）")
    if truncated:
        lines.append("…（文件数已截断到 %d）" % max_files)
    if shown >= max_symbols:
        lines.append("…（符号数已截断到 %d）" % max_symbols)
    text = "\n".join(lines)
    if len(text) > MAX_OUTPUT:
        text = text[:MAX_OUTPUT - 20] + "\n…（输出已截断）"
    return text


@tool("code_symbols",
      "静态提取代码符号 outline（class/def/func/struct 等，带行号），用于改代码前"
      "精确定位而不必整文件读入。支持 py/js/ts/vue/go/rs/java/kt；ext 可只扫一种"
      "语言；文件数/符号数/输出长度有上限并如实标注。只做行级正则，不做类型解析。",
      {"path": {"type": "string"},
       "ext": {"type": "string"},
       "max_files": {"type": "integer"},
       "max_symbols": {"type": "integer"}},
      [])
def _code_symbols_tool(path="", ext="", max_files=30, max_symbols=150):
    try:
        return scan(path, ext=ext, max_files=max_files,
                    max_symbols=max_symbols)
    except Exception as e:                                   # noqa: BLE001
        return "[错误] 符号提取失败：%s: %s" % (type(e).__name__, e)

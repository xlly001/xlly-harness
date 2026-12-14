# -*- coding: utf-8 -*-
"""仓库结构地图（2026-11-03 能力开发）：进仓库先有"地图"，别盲扫。

给 agent 一次调用就能看到：顶层结构、语言分布、入口文件、最近修改、最大文件。
输出紧凑（默认 ≤2KB），并明确提示「这是快照，细节用 list_dir/glob/grep」。

边界
----
· 只读；忽略 .git / node_modules / 虚拟环境 / 缓存 / 数据目录等；
· 扫描上限（文件数、深度）防止大仓库把上下文撑爆；超限如实写「已截断」；
· 不做符号解析（不是 ctags），只做文件级结构。
"""
from __future__ import annotations

import heapq
import os
import time

from .registry import tool

SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv",
    "env", "dist", "build", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    "site-packages", "data", ".sessions", "runtime", "backups", "tmp",
    "archive", "_attic", ".idea", ".vscode", "coverage", ".tox",
}
ENTRY_NAMES = (
    "README.md", "README.rst", "pyproject.toml", "setup.py", "setup.cfg",
    "package.json", "pnpm-workspace.yaml", "Cargo.toml", "go.mod",
    "Makefile", "requirements.txt", "xlly.bat", "xlly.sh", "run_server.py",
    "Dockerfile", "docker-compose.yml", "AGENTS.md",
)
LANG = {
    ".py": "Python", ".js": "JavaScript", ".mjs": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript", ".vue": "Vue",
    ".md": "Markdown", ".json": "JSON", ".toml": "TOML", ".yaml": "YAML",
    ".yml": "YAML", ".sh": "Shell", ".bat": "Batch", ".ps1": "PowerShell",
    ".html": "HTML", ".css": "CSS", ".go": "Go", ".rs": "Rust",
    ".c": "C", ".h": "C", ".cpp": "C++", ".java": "Java", ".kt": "Kotlin",
    ".sql": "SQL", ".txt": "Text",
}
MAX_OUTPUT_CHARS = 2400


def _ago(ts):
    try:
        d = max(0.0, time.time() - float(ts or 0))
    except (TypeError, ValueError):
        return "?"
    if d < 3600:
        return "%d 分钟前" % max(1, int(d // 60))
    if d < 86400:
        return "%d 小时前" % int(d // 3600)
    return "%d 天前" % int(d // 86400)


def _keep_top(heap, item, cap=5):
    """维持容量 cap 的「最大项」堆（堆顶是当前最小项），省掉全量排序。"""
    if len(heap) < cap:
        heapq.heappush(heap, item)
    elif item > heap[0]:
        heapq.heapreplace(heap, item)


def build_map(root="", depth=2, max_files=2000, max_entries=40):
    """扫描目录，返回结构化地图（不格式化）。"""
    base = os.path.abspath(str(root or os.getcwd()))
    try:
        depth = max(1, min(int(depth or 2), 4))
        max_files = max(1, min(int(max_files or 2000), 20000))
        max_entries = max(5, min(int(max_entries or 40), 100))
    except (TypeError, ValueError):
        depth, max_files, max_entries = 2, 2000, 40
    if not os.path.isdir(base):
        return {"error": "目录不存在：%s" % base}
    top = []
    langs = {}
    recent, biggest = [], []
    scanned = {"files": 0, "dirs": 0}
    truncated = False
    root_entries = []

    def _walk(path, level, rel):
        nonlocal truncated, root_entries
        if truncated:
            return
        try:
            entries = sorted(os.scandir(path), key=lambda e: e.name.lower())
        except OSError:
            return
        if level == 0:
            # 根目录这一遍已经拿到顶层条目，后面不必再 listdir + 逐项 isdir。
            root_entries = entries
        for e in entries:
            name = e.name
            if name.startswith(".") or name in SKIP_DIRS:
                continue
            relp = (rel + "/" + name) if rel else name
            if e.is_dir():
                scanned["dirs"] += 1
                # depth=1 只看根目录这一层；depth=2 再进一层，以此类推。
                if level + 1 < depth:
                    _walk(e.path, level + 1, relp)
                continue
            if not e.is_file():
                continue
            scanned["files"] += 1
            if scanned["files"] > max_files:
                truncated = True
                return
            ext = os.path.splitext(name)[1].lower()
            lang = LANG.get(ext)
            if lang:
                langs[lang] = langs.get(lang, 0) + 1
            try:
                st = e.stat()
            except OSError:
                continue
            _keep_top(recent, (st.st_mtime, relp))
            _keep_top(biggest, (st.st_size, relp))

    _walk(base, 0, "")
    # 顶层清单与扫描口径一致：过滤隐藏项与忽略目录；排序口径与原先
    # sorted(os.listdir(base)) 一致（区分大小写）。
    names = sorted(e.name for e in root_entries
                   if not e.name.startswith(".") and e.name not in SKIP_DIRS)
    by_name = {e.name: e for e in root_entries}
    for name in names[:max_entries]:
        e = by_name[name]
        if e.is_dir():
            try:
                n = sum(1 for _ in os.scandir(e.path))
            except OSError:
                n = 0
            top.append("%s/ (%d 项)" % (name, n))
        else:
            top.append(name)
    recent.sort(reverse=True)
    biggest.sort(reverse=True)
    entries = [n for n in names if n in ENTRY_NAMES][:8]
    out = {
        "root": base, "depth": depth, "files": scanned["files"],
        "dirs": scanned["dirs"], "truncated": truncated,
        "top": top, "languages": sorted(langs.items(), key=lambda x: -x[1]),
        "entries": entries,
        "recent": [(p, _ago(t)) for t, p in recent[:5]],
        "biggest": [(p, sz) for sz, p in biggest[:5]],
        "max_entries": max_entries,
    }
    return out


def _human_size(n):
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "?"
    if n >= 1024 * 1024:
        return "%.1fMB" % (n / (1024 * 1024))
    if n >= 1024:
        return "%.0fKB" % (n / 1024)
    return "%dB" % int(n)


def format_map(m):
    if not m or m.get("error"):
        return "[错误] %s" % ((m or {}).get("error") or "仓库地图失败")
    lines = ["[仓库地图] %s" % m["root"],
             "扫描：%d 文件 / %d 目录（深度 %d%s）"
             % (m["files"], m["dirs"], m["depth"],
                "，已截断" if m.get("truncated") else "")]
    if m.get("top"):
        lines.append("顶层：" + " · ".join(m["top"][:20]))
    if m.get("languages"):
        lines.append("语言：" + " · ".join("%s %d" % (k, v)
                                           for k, v in m["languages"][:8]))
    if m.get("entries"):
        lines.append("入口：" + " · ".join(m["entries"]))
    if m.get("recent"):
        lines.append("最近修改：" + " · ".join("%s（%s）" % (p, a)
                                               for p, a in m["recent"]))
    if m.get("biggest"):
        lines.append("最大文件：" + " · ".join("%s（%s）" % (p, _human_size(s))
                                               for p, s in m["biggest"]))
    lines.append("（快照；细节用 list_dir / glob / grep；传 path 可看子目录）")
    text = "\n".join(lines)
    if len(text) > MAX_OUTPUT_CHARS:
        text = text[:MAX_OUTPUT_CHARS - 20] + "\n…（输出已截断）"
    return text


@tool("repo_map",
      "一次看清一个目录的结构：顶层条目、语言分布、入口文件、最近修改、最大文件。"
      "只读快照，用于快速理解仓库；细节仍用 list_dir/glob/grep。"
      "path 留空=当前工作目录；depth 1~4（默认 2）；大仓库会如实标注已截断。",
      {"path": {"type": "string"},
       "depth": {"type": "integer"},
       "max_files": {"type": "integer"}},
      [])
def _repo_map_tool(path="", depth=2, max_files=2000):
    try:
        return format_map(build_map(path, depth=depth, max_files=max_files))
    except Exception as e:                                   # noqa: BLE001
        return "[错误] 仓库地图失败：%s: %s" % (type(e).__name__, e)

# -*- coding: utf-8 -*-
"""git blame 行级历史（2026-11-03 能力开发）：这行是谁/哪次改的。

代码审查/排障的高频问题。只读、列表参数调 git（无 shell 拼接）；文件必须
在仓库目录内（拒绝绝对路径与 `..` 越界）；行号区间可选，输出有行数/字符上限
并如实标注；非 git/未跟踪文件/坏行号都给可读错误。
"""
from __future__ import annotations

import os

from .registry import tool
from .git_snapshot import _git

MAX_LINES = 200
MAX_CHARS = 12000


def _resolve(base, file):
    f = str(file or "").strip()
    if not f:
        return None, "需要 file（仓库内相对路径）"
    if any(c in f for c in "\r\n\t"):
        return None, "file 含控制字符"
    if f.startswith("-"):
        return None, "file 不能以 '-' 开头"
    if os.path.isabs(f) or (len(f) > 1 and f[1] == ":") \
            or f.startswith(("/", "\\")):
        return None, "file 必须是仓库内相对路径（不接受绝对路径）"
    norm = os.path.normpath(f)
    if norm == ".." or norm.startswith(".." + os.sep) or norm.startswith("../"):
        return None, "拒绝越界路径：%s" % f
    full = os.path.abspath(os.path.join(base, norm))
    try:
        if os.path.commonpath([base, full]) != base:
            return None, "拒绝越界路径：%s" % f
    except ValueError:
        return None, "拒绝越界路径：%s" % f
    if not os.path.isfile(full):
        return None, "文件不存在：%s" % f
    return norm.replace(os.sep, "/"), ""


def blame(path="", file="", start=0, end=0, max_lines=MAX_LINES):
    """返回人读 blame 文本。"""
    try:
        base = os.path.abspath(str(path or os.getcwd()))
    except Exception as e:                                   # noqa: BLE001
        return "[错误] 路径无效：%s" % e
    if not os.path.isdir(base):
        return "[错误] 目录不存在：%s" % base
    try:
        start = max(0, int(start or 0))
        end = max(0, int(end or 0))
        max_lines = max(1, min(int(max_lines or MAX_LINES), 500))
    except (TypeError, ValueError):
        return "[错误] start/end/max_lines 必须是整数"
    rel, why = _resolve(base, file)
    if rel is None:
        return "[错误] %s" % why
    if start and end and end < start:
        return "[错误] end 不能小于 start（start=%d, end=%d）" % (start, end)
    ok, _out, err = _git(["rev-parse", "--is-inside-work-tree"], base)
    if not ok:
        return ("[错误] 不是 git 仓库：%s（%s）"
                % (base, (err or "git rev-parse 失败")[:120]))
    args = ["blame", "--date=short"]
    if start or end:
        a = max(1, start or 1)
        b = end or a + max_lines - 1
        if b - a + 1 > max_lines:
            b = a + max_lines - 1
        args += ["-L", "%d,%d" % (a, b)]
    args += ["--", rel]
    ok, text, err = _git(args, base)
    if not ok:
        low = (err or "").lower()
        if "no such path" in low or "does not exist" in low:
            return "[错误] 该文件没有被 git 跟踪（或路径不对）：%s" % rel
        return "[错误] git blame 失败：%s" % ((err or "未知错误")[:200])
    lines = (text or "").splitlines()
    if not lines:
        return "[git blame] %s/%s\n（没有可显示的 blame 行）" % (base, rel)
    truncated = len(lines) > max_lines
    shown = lines[:max_lines]
    body = "\n".join(shown)
    if len(body) > MAX_CHARS:
        body = body[:MAX_CHARS]
        truncated = True
    if start or end:
        a = max(1, start or 1)
        span = "行 %d-%d" % (a, min(a + max_lines - 1, end or a + max_lines - 1))
    else:
        span = "全文件"
    out = ["[git blame] %s/%s（%s；共 %d 行%s）"
           % (base, rel, span, len(lines),
              "，已截断到 %d 行" % max_lines if truncated else "")]
    out.append(body)
    if truncated:
        out.append("…（输出已截断；缩小行范围或调大 max_lines 可看全）")
    return "\n".join(out)


@tool("git_blame",
      "查看文件某段行的最后修改来源（只读）：file 必须是仓库内相对路径；"
      "start/end 可选（不给则全文件）；列表参数调 git（无注入）；行数/字符上限"
      "并如实标注；拒绝绝对路径/`..` 越界；非 git/未跟踪文件/坏行号可读错误。",
      {"path": {"type": "string"},
       "file": {"type": "string"},
       "start": {"type": "integer"},
       "end": {"type": "integer"},
       "max_lines": {"type": "integer"}},
      ["file"])
def _git_blame_tool(path="", file="", start=0, end=0, max_lines=MAX_LINES):
    try:
        return blame(path, file=file, start=start, end=end,
                     max_lines=max_lines)
    except Exception as e:                                   # noqa: BLE001
        return "[错误] git blame 工具失败：%s: %s" % (type(e).__name__, e)

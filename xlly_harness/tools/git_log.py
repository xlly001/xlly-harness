# -*- coding: utf-8 -*-
"""git 历史查看（2026-11-03 能力开发）：最近改了什么，一眼看清。

与 `git_snapshot`（工作区状态）、`git_diff`（具体差异）配套：
`git_log` 回答"最近提交是什么 / 哪次提交动了这个文件"。

  · `limit`：最近 N 条（默认 20，1..200）；
  · `ref`：任意 revision/range（如 `HEAD~5..HEAD`），拒绝 `-` 开头的选项注入；
  · `stat`：附带每个提交的文件变更统计；
  · `file`：只看动过某个文件的提交（`-- <file>` 之后是路径，不会当选项）；
  · 列表参数调 git（无 shell 拼接、只读）；行数/字符上限并如实标注；
  · 空仓库（还没有提交）、非 git、坏 ref 都给可读提示。
"""
from __future__ import annotations

import os

from .registry import tool
from .git_snapshot import _git

MAX_LINES = 400
MAX_CHARS = 15000
_PRETTY = "--pretty=format:%h %ad %s (%an)"


def log(path="", limit=20, ref="", stat=False, file="", max_lines=MAX_LINES):
    """返回人读 git log。"""
    try:
        base = os.path.abspath(str(path or os.getcwd()))
    except Exception as e:                                   # noqa: BLE001
        return "[错误] 路径无效：%s" % e
    if not os.path.isdir(base):
        return "[错误] 目录不存在：%s" % base
    try:
        limit = max(1, min(int(limit or 20), 200))
        max_lines = max(20, min(int(max_lines or MAX_LINES), 1000))
    except (TypeError, ValueError):
        return "[错误] limit/max_lines 必须是整数"
    ref = str(ref or "").strip()
    if ref.startswith("-"):
        return "[错误] ref 不能以 '-' 开头（防止被当成 git 选项）"
    if any(c in ref for c in "\r\n\t "):
        return "[错误] ref 里不能有空白字符"
    ok, _out, err = _git(["rev-parse", "--is-inside-work-tree"], base)
    if not ok:
        return ("[错误] 不是 git 仓库：%s（%s）"
                % (base, (err or "git rev-parse 失败")[:120]))
    args = ["log", "--no-color", "--date=short", _PRETTY,
            "-n", str(limit)]
    if stat:
        args.append("--stat")
    if ref:
        args.append(ref)
    file = str(file or "").strip()
    if file:
        args += ["--", file]
    ok, text, err = _git(args, base)
    if not ok:
        low = (err or "").lower()
        if ("does not have any commits" in low
                or "unknown revision" in low and not ref):
            return "[git log] %s\n（仓库还没有提交）" % base
        return "[错误] git log 失败：%s" % ((err or "未知错误")[:200])
    lines = (text or "").splitlines()
    if not lines:
        return "[git log] %s\n（没有匹配的提交）" % base
    truncated = len(lines) > max_lines
    shown = lines[:max_lines]
    body = "\n".join(shown)
    if len(body) > MAX_CHARS:
        body = body[:MAX_CHARS]
        truncated = True
    head = "[git log] %s（%s；共 %d 行%s）" % (
        base, ("最近 %d 条" % limit) if not ref else "range %s" % ref,
        len(lines), "，已截断" if truncated else "")
    out = [head, body]
    if truncated:
        out.append("…（输出已截断；调小 limit/关掉 stat 或调大 max_lines）")
    return "\n".join(out)


@tool("git_log",
      "查看 git 提交历史（只读）：limit 最近 N 条；ref 可指定 range（如 HEAD~5..HEAD）；"
      "stat=true 附带文件变更统计；file 只看动过该文件的提交。列表参数调 git（无注入）；"
      "行数/字符上限并如实标注；空仓库/非 git/坏 ref 可读提示。",
      {"path": {"type": "string"},
       "limit": {"type": "integer"},
       "ref": {"type": "string"},
       "stat": {"type": "boolean"},
       "file": {"type": "string"},
       "max_lines": {"type": "integer"}},
      [])
def _git_log_tool(path="", limit=20, ref="", stat=False, file="",
                  max_lines=MAX_LINES):
    try:
        return log(path, limit=limit, ref=ref, stat=stat, file=file,
                   max_lines=max_lines)
    except Exception as e:                                   # noqa: BLE001
        return "[错误] git log 工具失败：%s: %s" % (type(e).__name__, e)

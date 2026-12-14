# -*- coding: utf-8 -*-
"""git show 单提交查看（2026-11-03 能力开发）：那次提交到底改了什么。

与 `git_log`（提交列表）/ `git_diff`（工作区差异）/ `git_blame`（行归属）配套。
只读、列表参数调 git（无 shell 拼接）；commit 拒绝 `-` 开头与空白（防选项注入）；
file 走 blame 同款仓库内相对路径校验；行数/字符上限并如实标注。
"""
from __future__ import annotations

import os

from .registry import tool
from .git_snapshot import _git
from .git_blame import _resolve

MAX_LINES = 300
MAX_CHARS = 15000


def show(path="", commit="HEAD", file="", stat=False, max_lines=MAX_LINES):
    """返回人读 git show 文本。"""
    try:
        base = os.path.abspath(str(path or os.getcwd()))
    except Exception as e:                                   # noqa: BLE001
        return "[错误] 路径无效：%s" % e
    if not os.path.isdir(base):
        return "[错误] 目录不存在：%s" % base
    try:
        max_lines = max(20, min(int(max_lines or MAX_LINES), 1000))
    except (TypeError, ValueError):
        return "[错误] max_lines 必须是整数"
    ref = str(commit or "HEAD").strip() or "HEAD"
    if ref.startswith("-"):
        return "[错误] commit 不能以 '-' 开头（防止被当成 git 选项）"
    if any(c in ref for c in "\r\n\t "):
        return "[错误] commit 里不能有空白字符"
    ok, _out, err = _git(["rev-parse", "--is-inside-work-tree"], base)
    if not ok:
        return ("[错误] 不是 git 仓库：%s（%s）"
                % (base, (err or "git rev-parse 失败")[:120]))
    rel = ""
    if str(file or "").strip():
        rel, why = _resolve(base, file)
        if rel is None:
            return "[错误] %s" % why
    if ref in ("HEAD",):
        okh, _ho, _he = _git(["rev-parse", "--verify", "HEAD"], base)
        if not okh:
            return "[git show] %s（仓库还没有提交）" % base
    args = ["show", "--no-color", "--date=short"]
    if stat:
        args.append("--stat")
    args.append(ref)
    if rel:
        args += ["--", rel]
    ok, text, err = _git(args, base)
    if not ok:
        low = (err or "").lower()
        if "unknown revision" in low or "bad revision" in low:
            return "[错误] 未知 commit/ref：%s（用 git_log 看可用提交）" % ref
        if "does not exist" in low or "no such path" in low:
            return "[错误] 文件/路径不在该提交里：%s" % (rel or file)
        return "[错误] git show 失败：%s" % ((err or "未知错误")[:200])
    lines = (text or "").splitlines()
    if not lines:
        return "[git show] %s（%s）\n（没有可显示内容）" % (base, ref)
    truncated = len(lines) > max_lines
    shown = lines[:max_lines]
    body = "\n".join(shown)
    if len(body) > MAX_CHARS:
        body = body[:MAX_CHARS]
        truncated = True
    out = ["[git show] %s（%s%s；共 %d 行%s）"
           % (base, ref, (" · " + rel) if rel else "", len(lines),
              "，已截断到 %d 行" % max_lines if truncated else "")]
    out.append(body)
    if truncated:
        out.append("…（输出已截断；加 file 过滤或调大 max_lines 可看全）")
    return "\n".join(out)


@tool("git_show",
      "查看单个提交（只读）：默认 HEAD；commit 可传 sha/ref/range；file 只看该文件的"
      "改动（仓库内相对路径）；stat=true 附带文件统计。列表参数调 git（无注入）；"
      "行数/字符上限并如实标注；空仓库/坏 commit/非 git 可读错误。",
      {"path": {"type": "string"},
       "commit": {"type": "string"},
       "file": {"type": "string"},
       "stat": {"type": "boolean"},
       "max_lines": {"type": "integer"}},
      [])
def _git_show_tool(path="", commit="HEAD", file="", stat=False,
                   max_lines=MAX_LINES):
    try:
        return show(path, commit=commit, file=file, stat=stat,
                    max_lines=max_lines)
    except Exception as e:                                   # noqa: BLE001
        return "[错误] git show 工具失败：%s: %s" % (type(e).__name__, e)

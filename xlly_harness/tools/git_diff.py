# -*- coding: utf-8 -*-
"""git 差异查看（2026-11-03 能力开发）：改动核对/代码审查的只读刚需。

`git_snapshot` 只给 diff --stat（多少行变了）；真要看清"改了什么"，此前只能
run_shell 手敲 git diff。本工具把常用形态收成一次调用：

  · 未暂存改动：`git diff`
  · 已暂存：`git diff --cached`
  · 与某个提交/ref 比：`git diff <ref>`（ref 可传 HEAD~1、commit sha）
  · 列表参数执行（无 shell 拼接、无注入）；只读；输出行数/字符上限并如实标注；
  · 二进制差异按 git 原文（`Binary files ... differ`）显示，不假装是文本。
"""
from __future__ import annotations

import os

from .registry import tool
from .git_snapshot import _git

MAX_LINES = 400
MAX_CHARS = 20000


def diff(path="", ref="", staged=False, max_lines=MAX_LINES):
    """返回人读 diff 文本。"""
    try:
        base = os.path.abspath(str(path or os.getcwd()))
    except Exception as e:                                   # noqa: BLE001
        return "[错误] 路径无效：%s" % e
    if not os.path.isdir(base):
        return "[错误] 目录不存在：%s" % base
    try:
        max_lines = max(20, min(int(max_lines or MAX_LINES), 2000))
    except (TypeError, ValueError):
        max_lines = MAX_LINES
    ok, _out, err = _git(["rev-parse", "--is-inside-work-tree"], base)
    if not ok:
        return ("[错误] 不是 git 仓库：%s（%s）"
                % (base, (err or "git rev-parse 失败")[:120]))
    args = ["diff", "--no-color"]
    label = "未暂存"
    if staged:
        args.append("--cached")
        label = "已暂存"
    ref = str(ref or "").strip()
    # [2026-11-07 修·选项注入] 同目录 git_log/git_show 都有这道校验，唯独
    # git_diff 没有：ref="--output=<路径>" 会被 git 当成选项，只读工具能写文件。
    if ref.startswith("-"):
        return "[错误] ref 不能以 '-' 开头（防止被当成 git 选项）"
    if any(c in ref for c in "\r\n\t "):
        return "[错误] ref 里不能有空白字符"
    if ref:
        args.append(ref)
        label += " vs %s" % ref
    ok, text, err = _git(args, base)
    if not ok:
        return ("[错误] git diff 失败：%s"
                % ((err or "未知错误")[:200]))
    lines = (text or "").splitlines()
    if not lines:
        return "[git diff] %s（%s）\n（没有差异）" % (base, label)
    truncated = len(lines) > max_lines
    shown = lines[:max_lines]
    body = "\n".join(shown)
    if len(body) > MAX_CHARS:
        body = body[:MAX_CHARS]
        truncated = True
    out = ["[git diff] %s（%s；共 %d 行%s）"
           % (base, label, len(lines),
              "，已截断到 %d 行" % max_lines if truncated else "")]
    out.append(body)
    if truncated:
        out.append("…（输出已截断；调大 max_lines 或缩小 range 可看全）")
    return "\n".join(out)


@tool("git_diff",
      "查看 git 差异（只读）：默认未暂存改动；staged=true 看已暂存；ref=HEAD~1/commit "
      "看与某个提交的差异。列表参数调 git（无注入）；输出行数/字符上限并如实标注，"
      "二进制差异按 git 原文显示；非 git 仓库会明确报错。",
      {"path": {"type": "string"},
       "ref": {"type": "string"},
       "staged": {"type": "boolean"},
       "max_lines": {"type": "integer"}},
      [])
def _git_diff_tool(path="", ref="", staged=False, max_lines=MAX_LINES):
    try:
        return diff(path, ref=ref, staged=staged, max_lines=max_lines)
    except Exception as e:                                   # noqa: BLE001
        return "[错误] git diff 工具失败：%s: %s" % (type(e).__name__, e)

# -*- coding: utf-8 -*-
"""git 快照工具（2026-11-03 能力开发）：改完能自己核对"到底改了什么"。

一次调用返回：分支 / HEAD / 工作区状态（含未跟踪）/ 未暂存与已暂存 diff stat /
最近一条提交。只读；参数用列表传（无 shell 拼接）；文件数与输出长度有上限，
超限如实标注；不在 git 仓库或未安装 git 时返回可读错误，不崩。
"""
from __future__ import annotations

import os
import shutil
import subprocess

from .registry import tool

MAX_OUTPUT = 4000
TIMEOUT = 10


def _git(args, cwd):
    """跑 git（列表参数，不拼 shell）。返回 (ok, stdout, stderr)。"""
    try:
        r = subprocess.run(["git"] + list(args), cwd=cwd,
                           capture_output=True, text=True, timeout=TIMEOUT,
                           encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return False, "", "未安装 git（PATH 里找不到 git）"
    except subprocess.TimeoutExpired:
        return False, "", "git 命令超时（>%ss）" % TIMEOUT
    except Exception as e:                                   # noqa: BLE001
        return False, "", "%s: %s" % (type(e).__name__, e)
    if r.returncode != 0:
        return False, r.stdout or "", (r.stderr or "").strip()
    return True, r.stdout or "", ""


def _status_counts(lines):
    """porcelain 行 -> (分类计数, 人读条目列表)。"""
    counts = {"M": 0, "A": 0, "D": 0, "R": 0, "??": 0, "其它": 0}
    items = []
    for ln in lines:
        if not ln.strip():
            continue
        code = ln[:2].strip() or "?"
        if code == "??":
            counts["??"] += 1
        elif code.startswith("R"):
            counts["R"] += 1
        elif code[0] == "M" or (len(code) > 1 and code[1] == "M"):
            counts["M"] += 1
        elif code[0] == "A" or (len(code) > 1 and code[1] == "A"):
            counts["A"] += 1
        elif code[0] == "D" or (len(code) > 1 and code[1] == "D"):
            counts["D"] += 1
        else:
            counts["其它"] += 1
        items.append(ln.rstrip())
    return counts, items


def snapshot(path="", max_files=50):
    """返回人读快照字符串（面向模型）。"""
    try:
        base = os.path.abspath(str(path or os.getcwd()))
    except Exception as e:                                   # noqa: BLE001
        return "[错误] 路径无效：%s" % e
    if not os.path.isdir(base):
        return "[错误] 目录不存在：%s" % base
    try:
        max_files = max(1, min(int(max_files or 50), 200))
    except (TypeError, ValueError):
        max_files = 50
    if not shutil.which("git"):
        return "[错误] 未安装 git（PATH 里找不到 git），无法生成快照"
    ok, _out, err = _git(["rev-parse", "--is-inside-work-tree"], base)
    if not ok:
        return ("[错误] 不是 git 仓库：%s（%s）"
                % (base, (err or "git rev-parse 失败")[:120]))
    lines = ["[git 快照] %s" % base]
    ok, branch, _ = _git(["branch", "--show-current"], base)
    lines.append("分支：%s" % ((branch or "").strip() or "（detached/未命名）"))
    ok, head, _ = _git(["rev-parse", "--short", "HEAD"], base)
    lines.append("HEAD：%s" % ((head or "").strip() or "（还没有提交）"))
    ok, log1, _ = _git(["log", "-1", "--oneline"], base)
    if ok and (log1 or "").strip():
        lines.append("最近提交：%s" % log1.strip().splitlines()[0][:160])

    _ok, st, _err = _git(["status", "--porcelain=v1", "-uall"], base)
    st_lines = [x for x in (st or "").splitlines() if x.strip()]
    counts, items = _status_counts(st_lines)
    if st_lines:
        summary = " · ".join("%s %d" % (k, v) for k, v in counts.items() if v)
        lines.append("工作区：%d 项变动（%s）" % (len(st_lines), summary))
        for it in items[:max_files]:
            lines.append("  " + it)
        if len(items) > max_files:
            lines.append("  …还有 %d 项（调大 max_files 可看全）"
                         % (len(items) - max_files))
    else:
        lines.append("工作区：干净（没有未提交改动）")

    for label, args in (("未暂存", ["diff", "--stat"]),
                        ("已暂存", ["diff", "--cached", "--stat"])):
        _ok2, d, _e2 = _git(args, base)
        d = (d or "").strip()
        if d:
            lines.append("%s diff：%s" % (label, d.splitlines()[-1][:200]))

    text = "\n".join(lines)
    if len(text) > MAX_OUTPUT:
        text = text[:MAX_OUTPUT - 20] + "\n…（快照已截断）"
    return text


@tool("git_snapshot",
      "只读 git 快照：分支/HEAD/工作区变动（含未跟踪）/未暂存与已暂存 diff stat/"
      "最近一条提交。改完代码想核对「到底改了什么」时用；不在 git 仓库会如实报错。"
      "path 留空=当前目录；max_files 控制列出的变动条数（默认 50）。",
      {"path": {"type": "string"},
       "max_files": {"type": "integer"}},
      [])
def _git_snapshot_tool(path="", max_files=50):
    try:
        return snapshot(path, max_files=max_files)
    except Exception as e:                                   # noqa: BLE001
        return "[错误] git 快照失败：%s: %s" % (type(e).__name__, e)

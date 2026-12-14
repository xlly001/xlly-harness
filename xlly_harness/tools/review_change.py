# -*- coding: utf-8 -*-
"""变更自审工具（2026-11-03 能力开发）：提交前先看自己改了什么"有味道"。

对照 `git diff HEAD`（已暂存 + 未暂存）做**规则级**自审，只报新增行里的常见坑：

  · 高：疑似密钥/口令（api_key=、password、sk-…）、删除测试文件；
  · 中：调试残留（print/console.log/breakpoint/pdb）、eval/exec/os.system、
        subprocess shell=True；
  · 低：TODO/FIXME/HACK、超大改动（>800 行变更提示分片）。

只读、列表参数调 git（无注入）；不是 linter，也不替代测试 —— 输出里写明
「仅规则检查，不替代 verify_change/人工审查」。无改动/非 git 仓库如实说明。
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess

from .registry import tool

MAX_OUTPUT = 5000
TIMEOUT = 15
MAX_FINDINGS = 40

SECRET_PATTERNS = [
    (re.compile(r"(?i)\b(api[_-]?key|secret|password|passwd|token)\s*[:=]\s*"
                r"['\"][^'\"]{4,}['\"]"), "硬编码密钥/口令"),
    (re.compile(r"\bsk-[A-Za-z0-9]{10,}"), "疑似 API key（sk-）"),
]
MID_PATTERNS = [
    (re.compile(r"(^|[^\w])print\s*\("), "调试用 print"),
    (re.compile(r"\bconsole\.log\s*\("), "调试用 console.log"),
    (re.compile(r"\b(breakpoint\(\)|pdb\.set_trace\(\)|debugger;?)"),
     "调试断点残留"),
    (re.compile(r"(^|[^\w.])eval\s*\(|\bexec\s*\("), "eval/exec 动态执行"),
    (re.compile(r"\bos\.system\s*\("), "os.system（建议改用列表参数）"),
    (re.compile(r"shell\s*=\s*True"), "shell=True（有注入风险）"),
]
LOW_PATTERNS = [
    (re.compile(r"\b(TODO|FIXME|XXX|HACK)\b"), "TODO/FIXME 未完成标记"),
]


def _git(args, cwd):
    try:
        r = subprocess.run(["git"] + list(args), cwd=cwd, capture_output=True,
                           text=True, timeout=TIMEOUT, encoding="utf-8",
                           errors="replace")
    except FileNotFoundError:
        return False, "", "未安装 git"
    except subprocess.TimeoutExpired:
        return False, "", "git 超时"
    except Exception as e:                                   # noqa: BLE001
        return False, "", "%s: %s" % (type(e).__name__, e)
    return r.returncode == 0, r.stdout or "", (r.stderr or "").strip()


def _parse_diff(text):
    """解析 unified diff -> [(file, [(lineno, added_text)])] + 删除文件列表。"""
    cur = None
    files, deleted = [], []
    newline = 0
    for ln in (text or "").splitlines():
        if ln.startswith("diff --git "):
            cur = ln.split(" b/")[-1] if " b/" in ln else ln[11:].strip()
            continue
        if ln.startswith("deleted file mode"):
            if cur:
                deleted.append(cur)
            continue
        if ln.startswith("@@"):
            m = re.search(r"\+(\d+)", ln)
            newline = int(m.group(1)) if m else 0
            continue
        if cur is None:
            continue
        if ln.startswith("+") and not ln.startswith("+++"):
            files.append((cur, newline, ln[1:]))
            newline += 1
        elif ln.startswith(" "):
            newline += 1
    return files, deleted


def review(path="", max_findings=MAX_FINDINGS):
    """对照 git diff HEAD 做规则自审；返回人读报告。"""
    try:
        base = os.path.abspath(str(path or os.getcwd()))
    except Exception as e:                                   # noqa: BLE001
        return "[错误] 路径无效：%s" % e
    if not os.path.isdir(base):
        return "[错误] 目录不存在：%s" % base
    if not shutil.which("git"):
        return "[错误] 未安装 git，无法自审"
    ok, _o, err = _git(["rev-parse", "--is-inside-work-tree"], base)
    if not ok:
        return "[错误] 不是 git 仓库：%s（%s）" % (base, (err or "")[:100])
    ok, diff, err = _git(["diff", "HEAD"], base)
    if not ok:
        return "[错误] 读取 git diff 失败：%s" % (err or "未知")
    files, deleted = _parse_diff(diff)
    _ok, st, _e = _git(["status", "--porcelain"], base)
    untracked = [x for x in (st or "").splitlines() if x.startswith("??")]
    # 改动规模
    _ok, stat, _e = _git(["diff", "--shortstat", "HEAD"], base)
    head = "[自审] %s · git diff HEAD（%s）" % (
        base, (stat or "").strip()[:120] or "无规模信息")
    findings = []      # (severity, file, line, msg, text)
    for fname, line, text in files:
        for rx, msg in SECRET_PATTERNS:
            if rx.search(text):
                findings.append(("高", fname, line, msg, text))
                break
        else:
            for rx, msg in MID_PATTERNS:
                if rx.search(text):
                    findings.append(("中", fname, line, msg, text))
                    break
            else:
                for rx, msg in LOW_PATTERNS:
                    if rx.search(text):
                        findings.append(("低", fname, line, msg, text))
                        break
    for f in deleted:
        if "test" in f.lower() or "/tests/" in f.lower():
            findings.append(("高", f, 0, "删除了测试文件", ""))
    try:
        n = max(1, min(int(max_findings or MAX_FINDINGS), 200))
    except (TypeError, ValueError):
        n = MAX_FINDINGS
    if not files and not deleted and not untracked:
        return head + "\n没有未提交改动（无 diff 可审）。"
    lines = [head]
    if not files:
        lines.append("新增行：0（只有删除/未跟踪文件）")
    else:
        lines.append("新增行：%d" % len(files))
    order = {"高": 0, "中": 1, "低": 2}
    findings.sort(key=lambda x: (order[x[0]], x[1], x[2]))
    if findings:
        lines.append("发现 %d 处（仅规则检查，不替代 verify_change/人工审查）："
                     % len(findings))
        for sev, fname, line, msg, text in findings[:n]:
            where = "%s:%d" % (fname, line) if line else fname
            lines.append("  [%s] %s  %s  %s" % (sev, where, msg,
                                                str(text).strip()[:120]))
        if len(findings) > n:
            lines.append("  …还有 %d 处（调大 max_findings）" % (len(findings) - n))
    else:
        lines.append("未发现常见风险模式（仅规则检查，不替代 verify_change/人工审查）。")
    if untracked:
        lines.append("提示：有 %d 个未跟踪文件不在 diff 里（用 git_snapshot 查看）"
                     % len(untracked))
    out = "\n".join(lines)
    if len(out) > MAX_OUTPUT:
        out = out[:MAX_OUTPUT - 20] + "\n…（输出已截断）"
    return out


@tool("review_change",
      "提交前自审：对照 git diff HEAD 检查新增行里的常见坑（硬编码密钥/调试 print/"
      "breakpoint/eval/os.system/shell=True/TODO/删除测试文件/超大改动提示）。"
      "只读、列表参数调 git；只做规则检查，不替代 verify_change 与人工审查。"
      "path 留空=当前目录；非 git 仓库或未安装 git 会如实报错。",
      {"path": {"type": "string"},
       "max_findings": {"type": "integer"}},
      [])
def _review_change_tool(path="", max_findings=MAX_FINDINGS):
    try:
        return review(path, max_findings=max_findings)
    except Exception as e:                                   # noqa: BLE001
        return "[错误] 自审失败：%s: %s" % (type(e).__name__, e)

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""secret_scan.py — 凭据形状守卫（纯标准库）

用途：
  python scripts/secret_scan.py --tracked     # 扫 git 跟踪文件（默认，CI / 全仓自检）
  python scripts/secret_scan.py --staged      # 扫暂存区新增行（pre-commit 门禁）

规则只匹配高置信度的真实凭据形状（DeepSeek / OpenAI `sk-`、GitHub、AWS、Google、
Slack、GitLab token、PEM 私钥头），不匹配通用赋值或高熵串，避免把测试假值和哈希
误报成泄漏。命中时只打印遮罩后的片段，不把完整凭据打到终端或日志。

退出码：0 无命中；1 有命中；2 环境 / 参数错误。
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys

RULES = [
    ("sk_key_hex", re.compile(r"\bsk-[0-9a-fA-F]{32}\b")),
    ("sk_proj_key", re.compile(r"\bsk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{40,}\b")),
    ("sk_ant_key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{30,}\b")),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("github_pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{40,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b")),
    ("gitlab_pat", re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}\b")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
]

# 已入库的自签名测试证书 / 脱敏器自测夹具：只放行 PEM 头这一类，其它规则照扫。
PEM_FIXTURE_PATHS = {
    "tests/fixtures/tls/server-key.pem",
    "tests/secret_redactor_test.py",
}

MAX_BYTES = 2 * 1024 * 1024


def _mask(tok):
    return tok[:4] + "****" + tok[-4:] if len(tok) > 8 else "****"


def _norm(path):
    return str(path).replace("\\", "/")


def scan_line(line, path):
    """扫一行；返回 [(规则名, 遮罩后片段), ...]。"""
    norm = _norm(path)
    out = []
    for name, rx in RULES:
        if name == "private_key_block" and norm in PEM_FIXTURE_PATHS:
            continue
        for m in rx.finditer(line):
            out.append((name, _mask(m.group(0))))
    return out


def scan_text(text, path):
    """扫一段文本；返回 [(行号, 规则名, 遮罩后片段), ...]。"""
    hits = []
    for no, line in enumerate(text.splitlines(), 1):
        for name, tok in scan_line(line, path):
            hits.append((no, name, tok))
    return hits


def _git(root, args):
    return subprocess.run(
        ["git", "-C", root, "-c", "core.quotepath=false"] + list(args),
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )


def scan_tracked(root):
    """扫 git 跟踪文件；返回 [(路径, 行号, 规则名, 遮罩后片段), ...]。"""
    out = _git(root, ["ls-files", "-z"])
    if out.returncode != 0:
        raise RuntimeError("git ls-files 失败：%s" % (out.stderr or "").strip())
    files = [f for f in (out.stdout or "").split("\0") if f]
    hits = []
    for rel in files:
        full = os.path.join(root, rel)
        try:
            if os.path.getsize(full) > MAX_BYTES:
                continue
            with open(full, "rb") as fh:
                data = fh.read()
        except OSError:
            continue
        text = data.decode("utf-8", errors="ignore")
        for no, name, tok in scan_text(text, rel):
            hits.append((rel, no, name, tok))
    return hits


def scan_staged(root):
    """扫暂存区新增行；返回 [(路径, 行号, 规则名, 遮罩后片段), ...]。"""
    out = _git(root, [
        "diff", "--cached", "--unified=0", "--no-color", "--no-ext-diff",
    ])
    if out.returncode != 0:
        raise RuntimeError("git diff --cached 失败：%s" % (out.stderr or "").strip())
    hits = []
    cur = None
    in_hunk = False
    line_no = 0
    for raw in (out.stdout or "").splitlines():
        if raw.startswith("diff --git "):
            cur = None
            in_hunk = False
            continue
        if raw.startswith("+++ "):
            path = raw[4:]
            if path.startswith("b/"):
                path = path[2:]
            cur = None if path == "/dev/null" else path
            continue
        if raw.startswith("@@ "):
            in_hunk = True
            m = re.search(r"\+(\d+)", raw)
            line_no = int(m.group(1)) if m else 0
            continue
        if not in_hunk or cur is None:
            continue
        if raw.startswith("+"):
            text = raw[1:]
            for name, tok in scan_line(text, cur):
                hits.append((cur, line_no, name, tok))
            line_no += 1
        elif raw.startswith("-"):
            pass
    return hits


def main(argv=None):
    ap = argparse.ArgumentParser(description="XLLY 凭据形状守卫")
    ap.add_argument("--root", default=".", help="仓库根目录（默认当前目录）")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--tracked", action="store_true", help="扫 git 跟踪文件（默认）")
    mode.add_argument("--staged", action="store_true", help="扫暂存区新增行")
    args = ap.parse_args(argv)

    root = os.path.abspath(args.root)
    try:
        hits = scan_staged(root) if args.staged else scan_tracked(root)
    except (OSError, RuntimeError) as e:
        print("[secret_scan] 扫描失败：%s" % e, file=sys.stderr)
        return 2
    if hits:
        mode_name = "暂存区新增行" if args.staged else "git 跟踪文件"
        print("[secret_scan] 在%s检测到 %d 处疑似密钥形状：" % (mode_name, len(hits)))
        for path, no, name, tok in hits:
            print("  - %s:%s <%s> %s" % (path, no or "?", name, tok))
        return 1
    print("[secret_scan] 通过（%s）。" % ("暂存区新增行" if args.staged else "git 跟踪文件"))
    return 0


if __name__ == "__main__":
    sys.exit(main())

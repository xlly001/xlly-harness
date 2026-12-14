#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""清理 git 历史里的敏感/运行态路径。

背景：0.34.0 只做了 `git rm --cached`（索引层），`data/secrets.toml` 仍在历史里，
clone 后 `git show <old>:data/secrets.toml` 就能取回原文。本脚本补历史层。

用法（默认预演，不写任何东西）：

    python scripts/history_scrub.py                # 预演：报告将被清理的路径/提交/对象
    python scripts/history_scrub.py --go           # 真跑：先 git bundle 全量备份，再重写
    python scripts/history_scrub.py --go --paths data/ runtime/
    python scripts/history_scrub.py --go --allow-dirty   # 工作区有改动也继续（不建议）

设计约束（与项目规则一致）：
- 零第三方依赖，只用标准库；
- 默认预演，`--go` 才动手；
- **先备份**：`git bundle create <备份目录>/repo-<时间戳>.bundle --all`；
- 不动工作区文件：重写只改历史对象，`git ls-files` 与 HEAD 树哈希必须与重写前一致；
- 自带验收：重写后逐条断言，任一失败就打印「如何回滚」，不吞错。

注意：重写会改所有提交的哈希。所有已克隆的副本（手机 / 云 / 别的机器）必须重新拉取，
不能 `git pull` 合并——这是本操作的固有代价，脚本无法替你消除。
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time

DEFAULT_PATHS = [
    "data/",
    "runtime/",
    "mode_jobs/",
    "bugscan/",
    ".selftest/",
    "*__pycache__*",
    "*.db",
    "*.db-wal",
    "*.db-shm",
]


def _run(args, cwd, check=True, env=None):
    p = subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out = p.stdout.decode("utf-8", "replace")
    err = p.stderr.decode("utf-8", "replace")
    if check and p.returncode != 0:
        raise RuntimeError("%s 失败(rc=%d)\n%s\n%s" % (" ".join(args), p.returncode, out, err))
    return p.returncode, out, err


def _git(repo, *args, **kw):
    return _run(["git", "-C", repo, *args], cwd=repo, **kw)


def repo_root(start):
    _, out, _ = _git(start, "rev-parse", "--show-toplevel")
    return out.strip()


def head_info(repo):
    _, sha, _ = _git(repo, "rev-parse", "HEAD")
    _, tree, _ = _git(repo, "rev-parse", "HEAD^{tree}")
    _, files, _ = _git(repo, "ls-files")
    _, commits, _ = _git(repo, "rev-list", "--all", "--count")
    _, branches, _ = _git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads")
    return {
        "sha": sha.strip(),
        "tree": tree.strip(),
        "files": len([x for x in files.splitlines() if x.strip()]),
        "commits": int(commits.strip() or 0),
        "branches": [b for b in branches.splitlines() if b.strip()],
    }


def dangerous_objects(repo, paths, max_commits=10):
    """列出每个路径命中的（提交数, 最大对象字节数）。

    只看「当前仍能通过 refs 到达的历史」；已不可达的不算风险。

    两个坑（都实测踩过）：
    1. 命中路径的**最新**那条提交往往是「删除它的那次」，那里 ls-tree 是空的，
       所以要往前翻，取真正存在过的那份体积。
    2. **不要对每个 blob 单独起进程算体积**：`runtime/` 历史上跟踪过 2804 个文件，
       逐 blob `cat-file -s` 会把一条路径拖成几分钟。改用 `ls-tree -r -l`，
       一次调用就带体积（第 4 字段），也天然把提交数上限压住。
    """
    rows = []
    for p in paths:
        rc, out, _ = _git(repo, "rev-list", "--all", "--", p, check=False)
        commits = [c for c in out.split()] if rc == 0 else []
        max_size = 0
        for c in commits[:max_commits]:
            rc2, ls, _ = _git(repo, "ls-tree", "-r", "-l", c, "--", p, check=False)
            if rc2 != 0:
                continue
            for line in ls.splitlines():
                parts = line.split(None, 4)
                if len(parts) >= 4 and parts[1] == "blob":
                    try:
                        max_size = max(max_size, int(parts[3]))
                    except ValueError:
                        pass
        rows.append((p, len(commits), max_size))
    return rows


def revlist_count(repo, *rev_args):
    rc, out, _ = _git(repo, "rev-list", *rev_args, check=False)
    return rc, out


def main(argv=None):
    ap = argparse.ArgumentParser(description="清理 git 历史里的敏感/运行态路径（默认预演）")
    ap.add_argument("--repo", default=".", help="仓库路径（默认当前目录）")
    ap.add_argument("--paths", nargs="*", default=None, help="要清理的路径（默认内置清单）")
    ap.add_argument("--go", action="store_true", help="真正执行重写（默认只预演）")
    ap.add_argument("--allow-dirty", action="store_true", help="工作区有改动也继续（不建议）")
    ap.add_argument("--backup-dir", default="", help="备份目录（默认 <仓库>/.git-scrub-backup，备份一律保留）")
    args = ap.parse_args(argv)

    repo = repo_root(os.path.abspath(args.repo))
    paths = args.paths or DEFAULT_PATHS
    print("[*] 仓库: %s" % repo)
    print("[*] 待清理路径: %s" % " ".join(paths))

    before = head_info(repo)
    print("[*] 当前: HEAD %s | 分支 %d | 提交 %d | 跟踪文件 %d"
          % (before["sha"][:9], len(before["branches"]), before["commits"], before["files"]))

    rows = dangerous_objects(repo, paths)
    print("\n[*] 命中统计（全部分支）:")
    for p, n, size in rows:
        mark = "命中" if n else "干净"
        print("    %-16s %-4s 提交 %-4d 最大对象 %d 字节" % (p, mark, n, size))
    if not any(n for _, n, _ in rows):
        print("\n[ok] 历史里没有命中对象，无需重写。")
        return 0

    # 关键风险行：把「能取回明文」这件事直接摆出来，避免误判为已修好
    rc, secret_log, _ = _git(repo, "log", "--all", "--oneline", "--", "data/secrets.toml", check=False)
    if rc == 0 and secret_log.strip():
        print("\n[!!] data/secrets.toml 仍可从历史取回（%d 条）:" % len(secret_log.strip().splitlines()))
        for line in secret_log.strip().splitlines():
            print("     " + line)
        print("     该文件曾入库 -> 按「曾入库即视为泄露」口径，必须轮换密钥，删历史不能替代轮换。")

    if not args.go:
        print("\n[*] 预演结束，未写入任何东西。执行请加 --go。")
        print("    执行时会先 git bundle 全量备份，重写后逐条验收。")
        return 0

    # ── 真跑 ──────────────────────────────────────────────
    rc, dirty, _ = _git(repo, "status", "--porcelain", check=False)
    if dirty.strip() and not args.allow_dirty:
        print("\n[!!] 工作区有未提交改动，拒绝重写（先提交或加 --allow-dirty）:")
        for line in dirty.strip().splitlines()[:10]:
            print("     " + line)
        return 2

    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup_dir = args.backup_dir or os.path.join(repo, ".git-scrub-backup")
    os.makedirs(backup_dir, exist_ok=True)
    bundle = os.path.join(backup_dir, "repo-%s.bundle" % stamp)
    print("\n[*] 备份全量历史 -> %s" % bundle)
    rc, out, err = _git(repo, "bundle", "create", bundle, "--all", check=False)
    if rc != 0:
        print("[!!] 备份失败，已中止（未做任何修改）:\n%s\n%s" % (out, err))
        return 3
    print("[ok] 备份完成: %d 字节" % os.path.getsize(bundle))

    # index-filter：只从索引里删路径，工作区文件不受影响
    rm_spec = " ".join("'%s'" % p for p in paths)
    index_filter = "git rm -r --cached --ignore-unmatch --quiet -- %s" % rm_spec
    print("[*] 重写历史（filter-branch --index-filter）… 提交数 %d，请等它跑完" % before["commits"])
    env_note = os.environ.copy()
    env_note["FILTER_BRANCH_SQUELCH_WARNING"] = "1"
    rc, out, err = _run(
        ["git", "-C", repo, "filter-branch", "-f", "--index-filter", index_filter,
         "--", "--all"],
        cwd=repo, check=False, env=env_note,
    )
    if rc != 0:
        print("[!!] filter-branch 失败(rc=%d)，历史可能处于中间状态。回滚：" % rc)
        print("     git -C \"%s\" reset --hard %s" % (repo, before["sha"]))
        print("     （或从备份恢复：git clone \"%s\" <新目录>）" % bundle)
        print(out[-3000:])
        print(err[-3000:])
        return 4

    print("[*] 清引用与回收对象")
    rc, refs, _ = _git(repo, "for-each-ref", "--format=%(refname)", "refs/original", check=False)
    for ref in [r for r in refs.splitlines() if r.strip()]:
        _git(repo, "update-ref", "-d", ref, check=False)
    _git(repo, "reflog", "expire", "--expire=now", "--all", check=False)
    _git(repo, "gc", "--prune=now", "--quiet", check=False)

    # ── 验收 ──────────────────────────────────────────────
    print("\n[*] 验收")
    after = head_info(repo)
    ok = True

    def check(name, cond, detail=""):
        nonlocal ok
        print("    %-40s %s %s" % (name, "[ok]" if cond else "[!!]", detail))
        if not cond:
            ok = False

    check("提交数不变", after["commits"] == before["commits"],
          "%d -> %d" % (before["commits"], after["commits"]))
    check("跟踪文件数不变", after["files"] == before["files"],
          "%d -> %d" % (before["files"], after["files"]))
    check("HEAD 树内容不变（工作区语义不变）", after["tree"] == before["tree"],
          after["tree"][:9])
    check("分支都还在", sorted(after["branches"]) == sorted(before["branches"]),
          "%d 个" % len(after["branches"]))
    rc, left, _ = _git(repo, "log", "--all", "--oneline", "--", "data/secrets.toml", check=False)
    check("data/secrets.toml 历史为空", rc == 0 and not left.strip(),
          "%d 条" % len(left.strip().splitlines()))

    remain = dangerous_objects(repo, paths)
    hit = [(p, n) for p, n, _ in remain if n]
    check("路径全部清空", not hit, "残留 " + str(hit) if hit else "")

    # 老对象是否真的不可达
    rc, _, _ = _git(repo, "cat-file", "-e", "%s:data/secrets.toml" % before["sha"], check=False)
    check("旧提交里的 secrets 取不到", rc != 0, "rc=%d" % rc)

    print("\n%s" % ("[ok] 历史清理完成，验收全过。" if ok else "[!!] 验收有失败项，先别推送。"))
    if ok:
        print("     备份: %s" % bundle)
        print("     下一步（顺序不能反）:")
        print("     1) 轮换曾入库的密钥（仓库外操作，三端同时失效，先发新值再删旧值）")
        print("     2) 所有副本重新克隆（不能 git pull；手机/云各有自己的 .git）")
        print("     3) git push --force-with-lease（若已推过远端）")
    else:
        print("     回滚: git -C \"%s\" reset --hard %s，或从 %s 重新 clone" % (repo, before["sha"], bundle))
    return 0 if ok else 5


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/stage_snapshot.py — 索引快照与暂存集比对（覆盖**整仓**，不只 `.trae/specs`）。

为什么需要它：`git add -p` 的选择性暂存只对「你正在看的那个文件」有效；一次
`git add <目录>` / `git add -A` / 编辑器批量 `git add` 会把别的线正在改的文件一并搬进
索引。实测 `specs_owner_guard.py` 就是这样被别人的裸提交带走的（`d57e857`）——它住在
`scripts/` 而不是 `.trae/specs`，跨线守卫根本不看它。

[2026-11-13 子仓副本] 本文件与根仓 `scripts/stage_snapshot.py` **逐行相同**，只有
两处必要修正（根仓同类缺陷已记待办，本笔不动根仓）：
  1. `_git()` 一律带 `-c core.quotepath=false`：否则中文路径被转义成
     `"\\346\\226\\207..."`，与 `--expect` 里人写的中文清单永远对不上；
  2. `_staged_paths()` 改用 `-z` + NUL 切分：`--name-only` 的按行切分会把带
     换行/制表符的路径切断，也会与 quotepath 的转义形态耦合。
子仓此前没有这份脚本，`commit.sh --expect-paths` 直接 rc=2 拒绝、只能退化成
不带范围网的提交（`assert=skipped`）。复制后子仓也能跑「本次新增 == 显式清单」。

用法：
  python scripts/stage_snapshot.py snapshot [--out FILE]     # add 前记录索引快照
  python scripts/stage_snapshot.py verify --expect a.py,b.md [--before FILE]
  python scripts/stage_snapshot.py verify --expect a.py,b.md --expect-hunks 3

判据（`verify`）：
  · `--expect` 是**显式清单**，必须由人给（或 `commit.sh --expect-paths` 传入）；
    脚本不推断「你想暂存什么」——推断出来的期望值只能证明脚本和它自己一致。
  · 有 `--before` 时：`本次新增 = 当前暂存集 − 快照`，必须**恰好等于**预期清单；
    快照里有、现在没有的（被误撤）同样判错。
  · 无 `--before` 时：当前暂存集必须**恰好等于**预期清单。
  · **反方向同样判红**：预期清单里有、暂存集里没有的路径 → rc=2（不是只查「多暂存了
    什么」）。例：预期 5 个、实际暂存 4 个 → 红，报「预期路径不在索引里」。
    （2026-11-10 订正：原为 rc=1。该判定发生在提交之前，按 `commit.sh` 头注释的
    边界原则统一为 2；1 只留给取消 / 守卫拒绝。）
  · `--expect-hunks N`：`git diff --cached -U0` 的 `@@` 头总数必须等于 N，并打印
    每文件 `+added/−deleted`，用于核对 `git apply --cached` 落进来的 hunk 数。
  · 比对覆盖整仓；`.trae/specs` 只是其中一部分。

限制（照实写）：**这道校验挡的是「顺手」，挡不住「故意」**。它比较的是「索引 vs 人给的
清单」，人要是把错的清单当预期传进来，它一样会绿；它也不能阻止 `git commit -- <pathspec>`
在钩子之前换索引。真正的防线仍是：按文件名暂存 + 裸 `git commit`。

退出码：0 一致；1 不一致；2 参数 / 快照文件不合法；3 不在 git 仓库。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

SNAPSHOT_VERSION = 1


def _git(*args: str) -> str:
    # [2026-11-13 修·中文路径] 原来裸 `['git', *args]`：`--name-only` 默认按
    # core.quotepath 把非 ASCII 转义成 `"\346\226\207"`，与 `--expect` 的中文清单
    # 永远不相等。这里统一带上关闭开关，调用点不必各自处理。
    return subprocess.check_output(
        ["git", "-c", "core.quotepath=false", *args],
        stderr=subprocess.STDOUT).decode("utf-8", errors="replace")


def _staged_paths():
    # [2026-11-13 修·路径边界] `--name-only` 按行切分：路径里带换行/制表符就会
    # 被切断成两条假路径。`-z` 以 NUL 分隔，路径本身逐字节保留。
    return sorted(p for p in _git("diff", "--cached", "--name-only", "-z")
                  .split("\0") if p)


def _index_entries():
    return [ln for ln in _git("ls-files", "-s").splitlines() if ln]


def _hunk_count():
    """全仓暂存 diff 的 `@@` 头总数 + 每文件 numstat（打印用）。"""
    diff = _git("diff", "--cached", "-U0")
    total = sum(1 for ln in diff.splitlines() if ln.startswith("@@"))
    per = {}
    cur = None
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            cur = line[6:].strip()
            per.setdefault(cur, 0)
        elif line.startswith("@@") and cur:
            per[cur] += 1
    return total, per


def _load_snapshot(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("version") != SNAPSHOT_VERSION or not isinstance(data.get("paths"), list):
        raise ValueError("快照格式不符（version=%r）" % data.get("version"))
    return [str(p) for p in data["paths"]]


def cmd_snapshot(out):
    data = {
        "version": SNAPSHOT_VERSION,
        "head": _git("rev-parse", "--short", "HEAD").strip(),
        "paths": _staged_paths(),
        "entries": _index_entries(),
    }
    text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True)
    if not out or out == "-":
        print(text)
    else:
        Path(out).write_text(text + "\n", encoding="utf-8")
        print("[ok] 索引快照已写入 %s（暂存 %d 个路径）" % (out, len(data["paths"])))
    return 0


def cmd_verify(expect, before, expect_hunks):
    expected = sorted({p.strip().replace("\\", "/") for p in (expect or "").split(",")
                       if p.strip()})
    if not expected:
        print("[x] --expect 为空：预期路径清单必须显式给，脚本不推断")
        return 2
    actual = _staged_paths()
    base = None
    if before:
        try:
            base = _load_snapshot(before)
        except (OSError, ValueError) as exc:
            print("[x] 读快照失败：%s" % exc)
            return 2
    added = actual if base is None else sorted(set(actual) - set(base))
    removed = [] if base is None else sorted(set(base) - set(actual))
    target = expected if base is None else sorted(set(base) | set(expected))

    problems = []
    if added != expected:
        problems.append("本次新增路径 %r ≠ 预期 %r" % (added, expected))
    if actual != target:
        extra = sorted(set(actual) - set(target))
        missing = sorted(set(target) - set(actual))
        if extra:
            problems.append("索引里多出未预期路径：%r" % extra)
        if missing:
            problems.append("预期路径不在索引里：%r" % missing)
    if removed:
        problems.append("快照里有、现在被撤出的路径：%r" % removed)

    total, per = _hunk_count()
    if expect_hunks is not None and total != expect_hunks:
        problems.append("暂存 hunk 总数 %d ≠ 预期 %d" % (total, expect_hunks))

    print("[stage] 暂存 %d 个路径（hunk %d 个）：" % (len(actual), total))
    for path in actual:
        print("  %-46s hunk=%d" % (path, per.get(path, 0)))
    print("[stage] 预期清单（显式给）%d 个：%s"
          % (len(expected), ", ".join(expected) if expected else "（空）"))
    if base is not None:
        print("[stage] 相对快照新增 %d 个：%s"
              % (len(added), ", ".join(added) if added else "（空）"))
    if problems:
        print("[x] 暂存集与预期不一致（退出码 2）：")
        for item in problems:
            print("    · %s" % item)
        print("    限制照实写：**这道校验挡的是「顺手」，挡不住「故意」**——")
        print("    预期清单错了它一样会绿；它也挡不住 `git commit -- <pathspec>` 换索引。")
        return 2
    print("[ok] 暂存集与预期一致%s"
          % ("（hunk %d）" % total if expect_hunks is not None else ""))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=("snapshot", "verify"))
    ap.add_argument("--out", help="snapshot：写入文件（默认 stdout）")
    ap.add_argument("--expect", help="verify：显式预期路径清单，逗号分隔")
    ap.add_argument("--before", help="verify：add 前记录的索引快照文件")
    ap.add_argument("--expect-hunks", type=int, default=None,
                    help="verify：预期暂存 hunk 总数（`git apply --cached` 后核对）")
    args = ap.parse_args(argv)
    try:
        _git("rev-parse", "--git-dir")
    except (subprocess.CalledProcessError, FileNotFoundError):
        print("[x] 不在 git 仓库内（退出码 3）")
        return 3
    if args.command == "snapshot":
        return cmd_snapshot(args.out)
    if args.before and not args.expect:
        print("[x] --before 必须配 --expect：没有显式预期就没有比对基准")
        return 2
    return cmd_verify(args.expect, args.before, args.expect_hunks)


if __name__ == "__main__":
    sys.exit(main())

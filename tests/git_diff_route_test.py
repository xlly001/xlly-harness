# -*- coding: utf-8 -*-
"""`/v1/git/diff` 只读路由 + 单文件快照恢复（G1 的 AC1.1/1.2/1.4/1.5/1.6）。

跑法：python tests/git_diff_route_test.py

说明：本套件自己 `git init` 一个临时仓库（不会碰当前工作树）。没有 git
可执行文件时打印 [skip] 并以 0 退出 —— 不是静默跳过，而是明确说明原因。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from xlly_harness.server import routes_git as G  # noqa: E402
from xlly_harness.agent import turn_snapshot as TS  # noqa: E402
from _tmpclean import rmtree_report  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _git(repo, *args):
    p = subprocess.run(["git", "-C", repo] + list(args),
                       capture_output=True, text=True)
    return p.returncode, (p.stdout or ""), (p.stderr or "")


def _make_repo(base):
    repo = os.path.join(base, "repo")
    os.makedirs(repo)
    _git(repo, "init")
    with open(os.path.join(repo, "a.txt"), "w", encoding="utf-8") as f:
        f.write("one\n")
    _git(repo, "add", "a.txt")
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t",
         "-c", "commit.gpgsign=false", "commit", "-m", "init")
    with open(os.path.join(repo, "a.txt"), "w", encoding="utf-8") as f:
        f.write("one\ntwo\n")
    with open(os.path.join(repo, "new.txt"), "w", encoding="utf-8") as f:
        f.write("hello\n")
    return repo


def test_route(base):
    print("\n[G1-R1] 改动清单（status / +N -M / 未跟踪）")
    repo = _make_repo(base)
    d = G.list_git_diff(repo)
    check("识别为 git 仓库", d.get("git") is True, d.get("note"))
    by = {f["path"]: f for f in d.get("files") or []}
    check("改过的 a.txt 在清单里", "a.txt" in by, list(by))
    check("a.txt 状态 M", (by.get("a.txt") or {}).get("status") == "M",
          by.get("a.txt"))
    check("a.txt 有 +N", (by.get("a.txt") or {}).get("adds", 0) >= 1,
          by.get("a.txt"))
    check("未跟踪 new.txt 在清单里", "new.txt" in by, list(by))
    check("new.txt 标记 untracked",
          bool((by.get("new.txt") or {}).get("untracked")), by.get("new.txt"))
    check("new.txt 有行数", (by.get("new.txt") or {}).get("adds") == 1,
          by.get("new.txt"))

    print("\n[G1-R2] 单文件 unified diff（含未跟踪伪 diff）")
    one = G.file_diff("a.txt", cwd=repo)
    check("a.txt diff 是 unified", "--- a/a.txt" in one.get("diff", "")
          or "+two" in one.get("diff", ""), one.get("diff", "")[:120])
    check("a.txt diff 含新增行", "+two" in one.get("diff", ""), one.get("diff"))
    new = G.file_diff("new.txt", cwd=repo)
    check("new.txt 伪 diff 含内容", "+hello" in new.get("diff", ""),
          new.get("diff"))

    print("\n[G1-R3] file 参数越界一律 400，不读盘")
    for bad in ("../secret.txt", "/etc/passwd", "-x", "C:/x"):
        r = G.file_diff(bad, cwd=repo)
        check("拒绝 %s" % bad, isinstance(r, tuple) and r[1] == 400, r)
    r = G.file_diff(os.path.join("sub", "..", "a.txt"), cwd=repo)
    check("拒绝 .. 段", isinstance(r, tuple) and r[1] == 400, r)

    print("\n[G1-R4] 非 git 目录：明确降级，不抛")
    plain = os.path.join(base, "plain")
    os.makedirs(plain)
    d2 = G.list_git_diff(plain)
    check("list 非 git -> git=False", d2.get("git") is False, d2)
    check("list 非 git 有原因", bool(str(d2.get("note") or "").strip()), d2)
    f2 = G.file_diff("x.txt", cwd=plain)
    check("file 非 git -> git=False", f2.get("git") is False, f2)
    check("file 非 git 有原因", bool(str(f2.get("note") or "").strip()), f2)

    print("\n[G1-R5] 只读：不能长出写口子")
    callables = [n for n in dir(G)
                 if not n.startswith("__") and callable(getattr(G, n))]
    bad = [n for n in callables
           if any(v in n.lower() for v in
                  ("write", "commit", "checkout", "apply", "stash", "reset"))]
    check("路由没有写操作函数", not bad, bad)
    src = Path(G.__file__).read_text(encoding="utf-8-sig")
    check("源码不调用 git 写子命令",
          "subprocess" in src and '"checkout"' not in src
          and '"commit"' not in src, "只允许 status/diff/rev-parse")


def test_restore_file(base):
    print("\n[G1-R6] 单文件快照恢复（只动这一个文件）")
    root = os.path.join(base, "snaps")
    os.makedirs(root)
    old_root = TS.snapshot_root
    TS.snapshot_root = lambda: root
    try:
        turn = "s1-1000"
        d = os.path.join(root, turn)
        os.makedirs(os.path.join(d, "files"))
        t1 = os.path.join(base, "t1.txt")
        t2 = os.path.join(base, "t2.txt")
        with open(t1, "w", encoding="utf-8") as f:
            f.write("new1")
        with open(t2, "w", encoding="utf-8") as f:
            f.write("new2")
        b1 = os.path.join(d, "files", "000_t1.txt")
        b2 = os.path.join(d, "files", "001_t2.txt")
        for bak, val in ((b1, "old1"), (b2, "old2")):
            with open(bak, "w", encoding="utf-8") as f:
                f.write(val)
        with open(os.path.join(d, "MANIFEST.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"turn": turn, "time": "2026-10-27 10:00:00",
                       "entries": [
                           {"orig": t1, "backup": b1, "existed": True},
                           {"orig": t2, "backup": b2, "existed": True}]}, f)
        check("找到含该文件的快照", TS.latest_with_file(t1) == turn,
              TS.latest_with_file(t1))
        dry = TS.restore_file(turn, t1, dry_run=True)
        check("dry-run 只报告不写", dry.get("restored") == 1, dry)
        with open(t1, encoding="utf-8") as f:
            check("dry-run 未改文件", f.read() == "new1")
        fr = TS.restore_file(turn, t1)
        check("恢复成功 1 个", fr.get("restored") == 1, fr)
        with open(t1, encoding="utf-8") as f:
            check("t1 回到快照前", f.read() == "old1")
        with open(t2, encoding="utf-8") as f:
            check("同一轮其它文件不动", f.read() == "new2")
        miss = TS.restore_file(turn, os.path.join(base, "nope.txt"))
        check("不在快照里的文件明确报错", bool(miss.get("errors")), miss)
    finally:
        TS.snapshot_root = old_root


def main():
    if shutil.which("git") is None:
        print("[skip] 没有 git 可执行文件，跳过 G1 路由/快照测试"
              "（不是通过；装好 git 后重跑本文件）")
        return 0
    base = tempfile.mkdtemp(prefix="xlly-gitdiff-")
    # [0.44.2 修] 本项目测试沙箱会把 `tempfile.tempdir` 指到仓库内（隔离数据根），
    # 那样 `base/plain` 仍处于外层 git 工作树里：`git rev-parse` 一路向上找到
    # 仓库根，R4「非 git 目录」的前提就不成立了。GIT_CEILING_DIRECTORIES 让
    # git 在 `base` 处停止向上查找，从而无论 base 落在哪都能造出真正的非仓库目录。
    old_ceiling = os.environ.get("GIT_CEILING_DIRECTORIES")
    os.environ["GIT_CEILING_DIRECTORIES"] = os.path.abspath(base)
    try:
        test_route(base)
        test_restore_file(base)
    finally:
        if old_ceiling is None:
            os.environ.pop("GIT_CEILING_DIRECTORIES", None)
        else:
            os.environ["GIT_CEILING_DIRECTORIES"] = old_ceiling
        rmtree_report(base)
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("G1 路由/单文件恢复测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

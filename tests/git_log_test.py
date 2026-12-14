# -*- coding: utf-8 -*-
"""git_log 历史查看（2026-11-03 能力开发）回归。

口径
----
· 默认最近 20 条；limit 1..200；ref 支持 range；stat 附带文件统计；
  file 只看动过该文件的提交；max_lines 截断并标注；
· 列表参数调 git（无 shell 拼接）；拒绝 `-` 开头 / 含空白的 ref；
· 空仓库（无提交）、非 git、坏 ref 可读提示；工具注册可调用。
"""
import atexit
import os
import shutil
import subprocess
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-glog-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness.tools import git_log as GL  # noqa: E402
from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _git_ok():
    return bool(shutil.which("git"))


def _run(args, cwd):
    subprocess.run(["git"] + args, cwd=cwd, check=True,
                   capture_output=True, text=True)


def _temp_dir(prefix):
    path = tempfile.mkdtemp(prefix=prefix)
    atexit.register(rmtree_report, path)
    return path


def _repo(n=3):
    root = _temp_dir("glog-")
    _run(["init", "-q"], root)
    _run(["config", "user.email", "t@t"], root)
    _run(["config", "user.name", "t"], root)
    for i in range(n):
        with open(os.path.join(root, "a.txt"), "w", encoding="utf-8") as f:
            f.write("v%d\n" % i)
        _run(["add", "."], root)
        _run(["commit", "-q", "-m", "commit %d" % i], root)
    return root


# ── 1. 基本列表 / limit ─────────────────────────────
def t1_basic():
    print("[1] 基本列表：倒序、limit、标题")
    if not _git_ok():
        print("  [skip-env] 未安装 git（不判失败）")
        return
    root = _repo(3)
    out = GL.log(root)
    check("有标题", out.startswith("[git log]"), out[:100])
    check("含 commit 2/1/0",
          all("commit %d" % i in out for i in range(3)), out)
    check("倒序（2 在 0 前）", out.find("commit 2") < out.find("commit 0"), out)
    check("标题写最近条数", "最近 20 条" in out, out[:100])
    two = GL.log(root, limit=2)
    check("limit=2 只有两条", "commit 2" in two and "commit 1" in two
          and "commit 0" not in two, two)


# ── 2. ref / file / stat ────────────────────────────
def t2_filters():
    print("[2] ref range、file 过滤、stat 文件统计")
    if not _git_ok():
        print("  [skip-env] 未安装 git（不判失败）")
        return
    root = _repo(5)
    rng = GL.log(root, ref="HEAD~2..HEAD")
    check("range 标题", "range HEAD~2..HEAD" in rng, rng[:120])
    check("range 只含最近两条",
          "commit 4" in rng and "commit 3" in rng and "commit 2" not in rng, rng)

    with open(os.path.join(root, "b.txt"), "w", encoding="utf-8") as f:
        f.write("b\n")
    _run(["add", "."], root)
    _run(["commit", "-q", "-m", "add b"], root)
    only_b = GL.log(root, file="b.txt")
    check("file 过滤只留 add b", "add b" in only_b and "commit 4" not in only_b,
          only_b)

    st = GL.log(root, limit=2, stat=True)
    check("stat 含文件统计", "a.txt" in st, st)


# ── 3. 截断 / 空仓库 / 坏 ref / 非 git ──────────────
def t3_guards():
    print("[3] 截断、空仓库、坏 ref/选项注入、非 git")
    if not _git_ok():
        print("  [skip-env] 未安装 git（不判失败）")
        return
    root = _repo(20)
    cut = GL.log(root, limit=20, stat=True, max_lines=30)
    check("截断标注", "已截断" in cut, cut[:200])
    check("行数受限", len(cut.splitlines()) <= 36, len(cut.splitlines()))

    empty = _temp_dir("glog-empty-")
    _run(["init", "-q"], empty)
    check("空仓库可读提示", "还没有提交" in GL.log(empty), GL.log(empty)[:120])

    bad = GL.log(root, ref="no-such-ref-xyz")
    check("坏 ref 可读报错", bad.startswith("[错误]"), bad[:160])
    inj = GL.log(root, ref="--exec=echo")
    check("拒绝选项注入", inj.startswith("[错误]") and "不能以" in inj, inj)
    plain = _temp_dir("glog-plain-")
    check("非 git 报错", GL.log(plain).startswith("[错误]"), GL.log(plain)[:120])


# ── 4. 工具注册 ──────────────────────────────────────
def t4_tool():
    print("[4] 工具注册与调用")
    load_builtin()
    check("工具已注册", callable(R.TOOL_MAP.get("git_log")))
    if not _git_ok():
        print("  [skip-env] 未安装 git（不判失败）")
        return
    out = R.execute("git_log", {"path": _repo(2), "limit": 2}, _trusted=True)
    check("工具可调用", out.startswith("[git log]"), out[:120])


def main():
    print("[*] git_log 历史查看（离线）")
    t1_basic()
    t2_filters()
    t3_guards()
    t4_tool()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("git_log 历史查看测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

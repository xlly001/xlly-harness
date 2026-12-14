# -*- coding: utf-8 -*-
"""git_blame 行级历史（2026-11-03 能力开发）回归。

口径
----
· file 必须是仓库内相对路径（拒绝绝对路径 / `..` 越界 / `-` 开头 / 控制字符）；
· start/end 可选；end<start 报错；行跨度 > max_lines 时截到 max_lines 并标注；
· 列表参数调 git、只读；非 git / 未跟踪文件 / 坏行号可读错误；
· 工具注册可调用；无 git 环境自动 skip。
"""
import atexit
import os
import shutil
import subprocess
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-gblame-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness.tools import git_blame as GB  # noqa: E402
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
    p = subprocess.run(["git"] + args, cwd=cwd, check=True,
                       capture_output=True, text=True)
    return p.stdout.strip()


def _temp_dir(prefix):
    path = tempfile.mkdtemp(prefix=prefix)
    atexit.register(rmtree_report, path)
    return path


def _repo():
    root = _temp_dir("gblame-")
    _run(["init", "-q"], root)
    _run(["config", "user.email", "t@t"], root)
    _run(["config", "user.name", "t"], root)
    with open(os.path.join(root, "a.txt"), "w", encoding="utf-8") as f:
        f.write("line one\nline two\nline three\n")
    _run(["add", "."], root)
    _run(["commit", "-q", "-m", "first"], root)
    # 第二个提交只改第 2 行
    with open(os.path.join(root, "a.txt"), "w", encoding="utf-8") as f:
        f.write("line one\nLINE TWO CHANGED\nline three\n")
    _run(["add", "."], root)
    _run(["commit", "-q", "-m", "second"], root)
    return root, _run(["rev-parse", "--short", "HEAD"], root)


# ── 1. 全文件 / 行归属 ───────────────────────────────
def t1_basic():
    print("[1] 全文件 blame：含第二次提交 sha、内容与标题")
    if not _git_ok():
        print("  [skip-env] 未安装 git（不判失败）")
        return
    root, sha2 = _repo()
    out = GB.blame(root, file="a.txt")
    check("有标题", out.startswith("[git blame]"), out[:120])
    check("全文件标签", "全文件" in out, out[:120])
    check("含第二次提交 sha", sha2 in out, out)
    check("含改动内容", "LINE TWO CHANGED" in out, out)
    check("含未改内容", "line one" in out and "line three" in out, out)


# ── 2. 行范围 / 接界 ────────────────────────────────
def t2_range():
    print("[2] 行范围、start-only、end<start 报错")
    if not _git_ok():
        print("  [skip-env] 未安装 git（不判失败）")
        return
    root, sha2 = _repo()
    out = GB.blame(root, file="a.txt", start=2, end=2)
    check("只列第 2 行", "LINE TWO CHANGED" in out and "line one" not in out, out)
    check("标题写行范围", "行 2-2" in out, out[:120])
    one = GB.blame(root, file="a.txt", start=2)
    check("start-only 可用", "LINE TWO CHANGED" in one, one)
    bad = GB.blame(root, file="a.txt", start=3, end=1)
    check("end<start 报错", bad.startswith("[错误]"), bad[:120])


# ── 3. 越界 / 未跟踪 / 截断 / 非 git ────────────────
def t3_guards():
    print("[3] 越界路径、绝对路径、未跟踪、截断、非 git、坏文件")
    if not _git_ok():
        print("  [skip-env] 未安装 git（不判失败）")
        return
    root, _sha2 = _repo()
    for f, why in (("../a.txt", "越界"), ("/etc/passwd", "绝对"),
                   ("-bad", "不能以"), ("a.txt\nx", "控制字符")):
        out = GB.blame(root, file=f)
        check("拒绝 %r" % f, out.startswith("[错误]") and why in out, out[:120])
    open(os.path.join(root, "untracked.txt"), "w", encoding="utf-8").write("x")
    un = GB.blame(root, file="untracked.txt")
    check("未跟踪文件可读报错", un.startswith("[错误]"), un[:160])
    check("文件不存在报错", GB.blame(root, file="nope.txt").startswith("[错误]"),
          GB.blame(root, file="nope.txt")[:120])

    with open(os.path.join(root, "big.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join("l%d" % i for i in range(60)) + "\n")
    _run(["add", "big.txt"], root)
    _run(["commit", "-q", "-m", "big"], root)
    cut = GB.blame(root, file="big.txt", max_lines=10)
    check("截断标注", "已截断" in cut, cut[:160])
    check("行数受限", len(cut.splitlines()) <= 13, len(cut.splitlines()))

    plain = _temp_dir("gblame-plain-")
    check("非 git 报错", GB.blame(plain, file="a.txt").startswith("[错误]"),
          GB.blame(plain, file="a.txt")[:120])


# ── 4. 工具注册 ──────────────────────────────────────
def t4_tool():
    print("[4] 工具注册与调用")
    load_builtin()
    check("工具已注册", callable(R.TOOL_MAP.get("git_blame")))
    if not _git_ok():
        print("  [skip-env] 未安装 git（不判失败）")
        return
    root, _sha = _repo()
    out = R.execute("git_blame", {"path": root, "file": "a.txt",
                                  "start": 1, "end": 1}, _trusted=True)
    check("工具可调用", out.startswith("[git blame]"), out[:120])


def main():
    print("[*] git_blame 行级历史（离线）")
    t1_basic()
    t2_range()
    t3_guards()
    t4_tool()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("git_blame 行级历史测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

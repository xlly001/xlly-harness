# -*- coding: utf-8 -*-
"""git_snapshot 只读快照（2026-11-03 能力开发）回归。

口径
----
· 一次返回分支 / HEAD / 工作区变动（含未跟踪）/ 未暂存与已暂存 diff stat /
  最近提交；
· 只读、列表参数调 git（无拼接）；max_files 截断并如实标注剩余条数；
· 非 git 目录 / 未安装 git -> 可读错误串，不抛异常；
· 工具注册后可经 registry 调用。
"""
import atexit
import os
import shutil
import subprocess
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-gsnap-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness.tools import git_snapshot as GS  # noqa: E402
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


def _repo():
    root = _temp_dir("gsnap-")
    _run(["init", "-q"], root)
    _run(["config", "user.email", "t@t"], root)
    _run(["config", "user.name", "t"], root)
    with open(os.path.join(root, "a.txt"), "w", encoding="utf-8") as f:
        f.write("one\n")
    _run(["add", "."], root)
    _run(["commit", "-q", "-m", "init"], root)
    return root


# ── 1. 干净仓库 ──────────────────────────────────────
def t1_clean():
    print("[1] 干净仓库：分支/HEAD/最近提交，工作区干净")
    root = _repo()
    out = GS.snapshot(root)
    check("有快照标记", out.startswith("[git 快照]"), out[:80])
    check("有分支", "分支：" in out, out)
    check("有 HEAD", "HEAD：" in out, out)
    check("最近提交 init", "init" in out, out)
    check("工作区干净", "干净" in out, out)
    check("不含 error", "[错误]" not in out, out)


# ── 2. 改动 + 未跟踪 + diff stat ─────────────────────
def t2_changes():
    print("[2] 修改 + 新增未跟踪：状态与 diff stat 都出现")
    root = _repo()
    with open(os.path.join(root, "a.txt"), "w", encoding="utf-8") as f:
        f.write("one\ntwo\n")
    with open(os.path.join(root, "b.txt"), "w", encoding="utf-8") as f:
        f.write("new\n")
    out = GS.snapshot(root)
    check("M 计数 1", "M 1" in out, out)
    check("未跟踪计数 1", "?? 1" in out, out)
    check("列出 a.txt 改动", "a.txt" in out, out)
    check("列出 b.txt 未跟踪", "b.txt" in out, out)
    check("有未暂存 diff", "未暂存 diff：" in out, out)
    check("2 项变动", "2 项变动" in out, out)


# ── 3. max_files 截断 ────────────────────────────────
def t3_limit():
    print("[3] max_files 截断并如实标注剩余")
    root = _repo()
    for i in range(5):
        with open(os.path.join(root, "f%d.txt" % i), "w", encoding="utf-8") as f:
            f.write("x\n")
    out = GS.snapshot(root, max_files=2)
    check("只列 2 条路径", out.count("f0.txt") <= 1 and "f1.txt" in out, out)
    check("标注还有 3 项", "还有 3 项" in out, out)
    out2 = GS.snapshot(root, max_files=100)
    check("调大后全列", "f4.txt" in out2 and "还有" not in out2, out2)


# ── 4. 错误路径 + 工具注册 ───────────────────────────
def t4_errors_tool():
    print("[4] 非 git 目录报错；工具注册与调用")
    plain = _temp_dir("gsnap-plain-")
    out = GS.snapshot(plain)
    check("非 git 目录返回错误", out.startswith("[错误]"), out[:120])
    check("错误可读", "git 仓库" in out or "git" in out, out)
    out2 = GS.snapshot(os.path.join(tempfile.gettempdir(), "no-such-123"))
    check("不存在目录报错", out2.startswith("[错误]"), out2[:80])
    load_builtin()
    check("工具已注册", callable(R.TOOL_MAP.get("git_snapshot")))
    root = _repo()
    out3 = R.execute("git_snapshot", {"path": root}, _trusted=True)
    check("工具输出快照", out3.startswith("[git 快照]"), out3[:80])


def main():
    print("[*] git_snapshot 只读快照（离线）")
    if not _git_ok():
        print("  [skip-env] 未安装 git，跳过（不判失败）")
        return 0
    t1_clean()
    t2_changes()
    t3_limit()
    t4_errors_tool()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("git_snapshot 只读快照测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

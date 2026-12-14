# -*- coding: utf-8 -*-
"""git_show 单提交查看（2026-11-03 能力开发）回归。

口径
----
· 默认 HEAD；commit 支持 sha/ref/range；stat 附带文件统计；file 只看该文件；
· 拒绝 `-` 开头/含空白 commit（防选项注入）；file 走仓库内相对路径校验；
· 行数/字符上限并标注；空仓库/坏 commit/非 git/不存在路径可读错误；
· 工具注册可调用；无 git 环境自动 skip。
"""
import atexit
import os
import shutil
import subprocess
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-gshow-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness.tools import git_show as GS  # noqa: E402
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
    root = _temp_dir("gshow-")
    _run(["init", "-q"], root)
    _run(["config", "user.email", "t@t"], root)
    _run(["config", "user.name", "t"], root)
    with open(os.path.join(root, "a.txt"), "w", encoding="utf-8") as f:
        f.write("line one\n")
    _run(["add", "."], root)
    _run(["commit", "-q", "-m", "first commit"], root)
    with open(os.path.join(root, "a.txt"), "w", encoding="utf-8") as f:
        f.write("line one\nline two added\n")
    _run(["add", "."], root)
    _run(["commit", "-q", "-m", "second commit"], root)
    return root, _run(["rev-parse", "--short", "HEAD"], root)


# ── 1. HEAD / 指定 sha ──────────────────────────────
def t1_basic():
    print("[1] HEAD 与指定 sha：提交信息 + 差异内容")
    if not _git_ok():
        print("  [skip-env] 未安装 git（不判失败）")
        return
    root, sha = _repo()
    out = GS.show(root)
    check("有标题", out.startswith("[git show]"), out[:120])
    check("含 HEAD 标签", "HEAD" in out, out[:120])
    check("含提交说明", "second commit" in out, out)
    check("含新增行", "+line two added" in out, out)
    first = GS.show(root, commit=sha)
    check("指定 sha 生效", sha in first and "second commit" in first, first[:200])
    old = GS.show(root, commit="HEAD~1")
    check("HEAD~1 显示 first", "first commit" in old
          and "line two added" not in old, old[:400])


# ── 2. stat / file 过滤 ─────────────────────────────
def t2_filters():
    print("[2] stat 文件统计、file 只看某个文件")
    if not _git_ok():
        print("  [skip-env] 未安装 git（不判失败）")
        return
    root, _sha = _repo()
    st = GS.show(root, stat=True)
    check("stat 含文件统计", "a.txt" in st and "1 file changed" in st, st[:400])
    with open(os.path.join(root, "b.txt"), "w", encoding="utf-8") as f:
        f.write("b\n")
    _run(["add", "."], root)
    _run(["commit", "-q", "-m", "add b"], root)
    only_b = GS.show(root, file="b.txt")
    check("file 过滤含 b 内容", "+b" in only_b, only_b[:400])
    check("file 过滤不含 a 改动", "+line two added" not in only_b, only_b[:400])


# ── 3. 截断 / 空仓库 / 坏 commit / 注入 / 非 git ────
def t3_guards():
    print("[3] 截断、空仓库、坏 commit、选项注入、越界 file、非 git")
    if not _git_ok():
        print("  [skip-env] 未安装 git（不判失败）")
        return
    root, _sha = _repo()
    with open(os.path.join(root, "big.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join("l%d" % i for i in range(800)) + "\n")
    _run(["add", "."], root)
    _run(["commit", "-q", "-m", "big"], root)
    cut = GS.show(root, max_lines=25)
    check("截断标注", "已截断" in cut, cut[:200])
    check("行数受限", len(cut.splitlines()) <= 30, len(cut.splitlines()))

    empty = _temp_dir("gshow-empty-")
    _run(["init", "-q"], empty)
    check("空仓库可读提示", "还没有提交" in GS.show(empty),
          GS.show(empty)[:120])

    bad = GS.show(root, commit="no-such-ref-xyz")
    check("坏 commit 可读报错", bad.startswith("[错误]"), bad[:160])
    inj = GS.show(root, commit="--exec=echo")
    check("拒绝选项注入", inj.startswith("[错误]") and "不能以" in inj, inj)
    esc = GS.show(root, file="../x.txt")
    check("越界 file 拒绝", esc.startswith("[错误]") and "越界" in esc, esc[:120])
    plain = _temp_dir("gshow-plain-")
    check("非 git 报错", GS.show(plain).startswith("[错误]"),
          GS.show(plain)[:120])


# ── 4. 工具注册 ──────────────────────────────────────
def t4_tool():
    print("[4] 工具注册与调用")
    load_builtin()
    check("工具已注册", callable(R.TOOL_MAP.get("git_show")))
    if not _git_ok():
        print("  [skip-env] 未安装 git（不判失败）")
        return
    root, _sha = _repo()
    out = R.execute("git_show", {"path": root, "stat": True}, _trusted=True)
    check("工具可调用", out.startswith("[git show]"), out[:120])


def main():
    print("[*] git_show 单提交查看（离线）")
    t1_basic()
    t2_filters()
    t3_guards()
    t4_tool()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("git_show 单提交查看测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

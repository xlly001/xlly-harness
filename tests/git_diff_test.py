# -*- coding: utf-8 -*-
"""git_diff 只读差异查看（2026-11-03 能力开发）回归。

口径
----
· 默认 `git diff`（未暂存）；staged=true -> `--cached`；ref -> 与指定提交比；
· 列表参数调 git（无 shell 拼接）；只读；
· 行数（默认 400，20..2000）/字符（20KB）上限并如实标注；
· 二进制差异按 git 原文（Binary files ... differ），不假装文本；
· 无差异 -> 明确「没有差异」；非 git/坏 ref -> 可读错误；工具注册可调用。
"""
import atexit
import os
import shutil
import subprocess
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-gdiff-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness.tools import git_diff as GD  # noqa: E402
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
    root = _temp_dir("gdiff-")
    _run(["init", "-q"], root)
    _run(["config", "user.email", "t@t"], root)
    _run(["config", "user.name", "t"], root)
    with open(os.path.join(root, "a.txt"), "w", encoding="utf-8") as f:
        f.write("one\ntwo\n")
    _run(["add", "."], root)
    _run(["commit", "-q", "-m", "init"], root)
    return root


def _modify(root):
    with open(os.path.join(root, "a.txt"), "w", encoding="utf-8") as f:
        f.write("one\nTWO-changed\nthree\n")


# ── 1. 未暂存 / 已暂存 ──────────────────────────────
def t1_basic():
    print("[1] 未暂存改动 / 已暂存差异")
    if not _git_ok():
        print("  [skip-env] 未安装 git（不判失败）")
        return
    root = _repo()
    _modify(root)
    out = GD.diff(root)
    check("有标题与标签", out.startswith("[git diff]") and "未暂存" in out,
          out[:120])
    check("含删除行", "-two" in out, out)
    check("含新增行", "+TWO-changed" in out, out)
    check("含文件路径", "a.txt" in out, out)
    check("标题写行数", "共 " in out and "行" in out, out[:120])

    _run(["add", "."], root)
    staged = GD.diff(root, staged=True)
    check("已暂存标签", "已暂存" in staged, staged[:120])
    check("已暂存含新增行", "+TWO-changed" in staged, staged)
    plain = GD.diff(root)
    check("add 后未暂存为空", "没有差异" in plain, plain[:120])


# ── 2. ref 对比 / 无差异 / 坏 ref ────────────────────
def t2_ref():
    print("[2] ref 对比、无差异、坏 ref 报错")
    if not _git_ok():
        print("  [skip-env] 未安装 git（不判失败）")
        return
    root = _repo()
    _modify(root)
    _run(["add", "."], root)
    _run(["commit", "-q", "-m", "second"], root)
    out = GD.diff(root, ref="HEAD~1")
    check("ref 标签", "vs HEAD~1" in out, out[:120])
    check("ref 含改动", "+TWO-changed" in out, out)
    clean = GD.diff(_repo())
    check("无差异明确说", "没有差异" in clean, clean[:120])
    bad = GD.diff(root, ref="no-such-ref-xyz")
    check("坏 ref 可读报错", bad.startswith("[错误]"), bad[:160])


# ── 3. 截断 / 二进制 / 非 git ────────────────────────
def t3_limits():
    print("[3] 截断、二进制差异、非 git/不存在目录")
    if not _git_ok():
        print("  [skip-env] 未安装 git（不判失败）")
        return
    root = _repo()
    with open(os.path.join(root, "big.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join("line %d" % i for i in range(800)) + "\n")
    _run(["add", "big.txt"], root)
    out = GD.diff(root, staged=True, max_lines=30)
    check("标注截断", "已截断" in out, out[:160])
    check("行数受限", len(out.splitlines()) <= 36, len(out.splitlines()))

    with open(os.path.join(root, "b.bin"), "wb") as f:
        f.write(b"\x00\x01\x02")
    _run(["add", "."], root)
    _run(["commit", "-q", "-m", "bin"], root)
    with open(os.path.join(root, "b.bin"), "ab") as f:
        f.write(b"\x03")
    b = GD.diff(root)
    check("二进制差异不崩", b.startswith("[git diff]"), b[:160])
    check("二进制按 git 原文", "Binary files" in b or "GIT binary patch" in b, b)

    plain = _temp_dir("gdiff-plain-")
    check("非 git 报错", GD.diff(plain).startswith("[错误]"), GD.diff(plain)[:120])
    check("不存在目录报错", GD.diff(os.path.join(
        tempfile.gettempdir(), "no-gdiff-1")).startswith("[错误]"))


# ── 4. 工具注册 ──────────────────────────────────────
def t4_tool():
    print("[4] 工具注册与调用")
    load_builtin()
    check("工具已注册", callable(R.TOOL_MAP.get("git_diff")))
    if not _git_ok():
        print("  [skip-env] 未安装 git（不判失败）")
        return
    root = _repo()
    _modify(root)
    out = R.execute("git_diff", {"path": root}, _trusted=True)
    check("工具可调用", out.startswith("[git diff]"), out[:120])


def main():
    print("[*] git_diff 只读差异查看（离线）")
    t1_basic()
    t2_ref()
    t3_limits()
    t4_tool()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("git_diff 只读差异查看测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

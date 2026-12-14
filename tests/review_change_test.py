# -*- coding: utf-8 -*-
"""review_change 变更自审（2026-11-03 能力开发）回归。

口径
----
· 对照 git diff HEAD 只审**新增行**：高（密钥/删测试）、中（调试残留/eval/
  os.system/shell=True）、低（TODO）；
· 只读、列表参数调 git；非 git/无 git/目录不存在 -> 可读错误；
· 无未提交改动 -> 明确说「没有未提交改动」；未跟踪文件提示走 git_snapshot；
· 规则级检查，不替代测试（输出里写明）；工具注册可经 registry 调用。
"""
import os
import shutil
import subprocess
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-rvw-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.tools import load_builtin  # noqa: E402
from xlly_harness.tools import registry as R  # noqa: E402
from xlly_harness.tools import review_change as RC  # noqa: E402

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


def _repo():
    root = tempfile.mkdtemp(prefix="rvw-")
    _run(["init", "-q"], root)
    _run(["config", "user.email", "t@t"], root)
    _run(["config", "user.name", "t"], root)
    with open(os.path.join(root, "a.py"), "w", encoding="utf-8") as f:
        f.write("value = 1\n")
    os.makedirs(os.path.join(root, "tests"), exist_ok=True)
    with open(os.path.join(root, "tests", "test_x.py"), "w",
              encoding="utf-8") as f:
        f.write("def test_a():\n    assert True\n")
    _run(["add", "."], root)
    _run(["commit", "-q", "-m", "init"], root)
    return root


def _append(root, rel, text):
    with open(os.path.join(root, rel), "a", encoding="utf-8") as f:
        f.write(text)


# ── 1. 无改动 / 非 git / 删测试 ──────────────────────
def t1_basics():
    print("[1] 无改动、非 git、删测试文件")
    if not _git_ok():
        print("  [skip-env] 未安装 git，跳过（不判失败）")
        return
    root = _repo()
    out = RC.review(root)
    check("无改动明确说", "没有未提交改动" in out, out)
    plain = tempfile.mkdtemp(prefix="rvw-plain-")
    check("非 git 报错", RC.review(plain).startswith("[错误]"), RC.review(plain))
    # 删除测试文件 -> 高
    root2 = _repo()
    os.remove(os.path.join(root2, "tests", "test_x.py"))
    out2 = RC.review(root2)
    check("删测试标高危", "[高]" in out2 and "测试文件" in out2, out2)


# ── 2. 高危/中危/低危命中 ────────────────────────────
def t2_findings():
    print("[2] 密钥/调试残留/eval/TODO 分级命中")
    if not _git_ok():
        print("  [skip-env] 未安装 git，跳过（不判失败）")
        return
    root = _repo()
    _append(root, "a.py",
            "\nAPI_KEY = 'sk-abcdef1234567890'\n"
            "print('debug')\n"
            "console.log('x')\n"
            "code = eval('1+1')\n"
            "os.system('ls')\n"
            "shell=True\n"
            "# TODO: finish\n")
    out = RC.review(root)
    check("有发现段", "发现" in out, out)
    check("密钥高危", "[高]" in out and "密钥" in out, out)
    check("print 中危", "调试用 print" in out, out)
    check("console.log 中危", "console.log" in out, out)
    check("eval 中危", "eval/exec" in out, out)
    check("os.system 中危", "os.system" in out, out)
    check("shell=True 中危", "shell=True" in out, out)
    check("TODO 低危", "[低]" in out and "TODO" in out, out)
    check("带文件:行号", "a.py:" in out, out)
    check("声明仅规则检查", "不替代" in out, out)


# ── 3. 干净改动 / 未跟踪提示 / 上限 ─────────────────
def t3_clean():
    print("[3] 干净改动无发现；未跟踪提示；上限截断")
    if not _git_ok():
        print("  [skip-env] 未安装 git，跳过（不判失败）")
        return
    root = _repo()
    _append(root, "a.py", "\nvalue2 = 2\n")
    out = RC.review(root)
    check("干净改动无发现", "未发现常见风险模式" in out, out)
    check("无高危标记", "[高]" not in out, out)
    with open(os.path.join(root, "new.txt"), "w", encoding="utf-8") as f:
        f.write("x\n")
    out2 = RC.review(root)
    check("未跟踪提示", "未跟踪文件" in out2, out2)
    # 多条发现 + max_findings 截断
    _append(root, "a.py", "".join("print(%d)\n" % i for i in range(10)))
    out3 = RC.review(root, max_findings=2)
    check("发现数上限标注", "还有" in out3, out3[-200:])


# ── 4. 工具注册 ──────────────────────────────────────
def t4_tool():
    print("[4] 工具注册与调用")
    load_builtin()
    check("工具已注册", callable(R.TOOL_MAP.get("review_change")))
    if not _git_ok():
        print("  [skip-env] 未安装 git，跳过调用组（不判失败）")
        return
    root = _repo()
    _append(root, "a.py", "\nprint('x')\n")
    out = R.execute("review_change", {"path": root}, _trusted=True)
    check("工具可调用", out.startswith("[自审]"), out[:80])


def main():
    print("[*] review_change 变更自审（离线）")
    t1_basics()
    t2_findings()
    t3_clean()
    t4_tool()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("review_change 变更自审测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""命令方言识别与自愈（[2026-10-16] §72 新增）。

为什么要单独守它
----------------
Windows 上 `run_shell` 默认走 cmd.exe。模型写 POSIX（ls/head/grep/find/...）或
PowerShell（Get-ChildItem/$env:/...）都会回「不是内部或外部命令」——本机实测
6/8 条常用命令是这样挂的（HANDOFF §72 有改动前后的对照）。现在工具层自己换
解释器，于是**判据与安全边界**成了新的风险面，必须钉住：

  1. **安全边界（最重要）**：只有「有证据表明命令根本没跑起来」+「单条简单命令」
     才允许换解释器重跑。复合命令（`&& | ; > 换行`）里完全可能前半段真跑过，
     重跑就是重复副作用 —— 那是本项目最忌讳的事。
  2. **不许误路由**：dirname/git/python 这类认不出的必须照旧走 cmd；
     引号**里面**的 cmdlet 名（`findstr "Get-ChildItem" f`）不许当方言证据。
  3. 路由 argv 的形状：PowerShell 走 .ps1 + `-File`（不碰 `-Command` 的引号地狱）、
     POSIX 走 Git Bash，两者都不经 cmd 二次转义。
  4. 关掉开关 == 回到改动前（只报错、不重跑）。
  5. 真跑一次：`ls` / `Get-ChildItem` 现在出结果（改动前必失败）。

运行：python tests/shell_dialect_test.py
"""
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir  # noqa: E402,F401

from xlly_harness import config as C                     # noqa: E402
from xlly_harness.state import STATE                     # noqa: E402
from xlly_harness.tools import shell as sh               # noqa: E402

fails = []


def check(name, cond, extra=""):
    print(("[ok] " if cond else "[!!] ") + name + (("  " + str(extra)) if extra else ""))
    if not cond:
        fails.append(name)


def dialect(cmd):
    return sh._detect_dialect(cmd, allow_shadow=True)[0]


print("=== 1) 方言真值表 ===")
for c in ["ls", "ls -la xlly-harness", "head -n 3 README.md", "grep -rn xlly_harness xlly.md",
          "find . -name '*.py'", "mkdir -p a/b", "cat xlly.md", "rm -rf build",
          "which python", "wc -l README.md"]:
    check("POSIX：%s" % c, dialect(c) == "posix", dialect(c))
for c in ["Get-ChildItem -Name", "$env:PATH", "Get-Content x | Select-Object -First 3",
          "$x = 1; Get-Date", "Where-Object { $_.Name -like 'a*' }",
          "Test-Path xlly.md"]:
    check("PowerShell：%s" % c, dialect(c) == "powershell", dialect(c))
for c in ["dir xlly-harness", "echo hi", "git status --short", 'python -c "print(1)"',
          "findstr /s x *", "where python", "tasklist", "git log --oneline -3"]:
    check("认不出（照旧走 cmd）：%s" % c, dialect(c) == "", dialect(c))

print("=== 2) 不许误路由（引号里的名字不算证据 / 显式解释器不插手）===")
for c in ['findstr "Get-ChildItem" *.txt', 'echo "ls -la"',
          'powershell -Command "Get-Date"', "bash -c ls", "cmd /c dir"]:
    check("不插手：%s" % c, dialect(c) == "", dialect(c))

print("=== 3) 单条简单命令闸门（重跑的安全闸）===")
for c in ["ls -la", "Get-ChildItem -Name", "grep -rn x y.md"]:
    check("简单命令：%s" % c, sh._is_simple_command(c) is True)
for c in ["ls && rm -rf x", "ls | head", "ls; rm x", "echo a > f", "echo a >> f",
          ("ls" + chr(10) + "rm x"), "a & b"]:
    check("复合/带重定向 -> 不许重跑：%r" % c, sh._is_simple_command(c) is False)

print("=== 4) 路由 argv 形状 ===")
argv, path, why = sh._dialect_argv("Get-ChildItem -Name")
if os.name == "nt":
    check("PowerShell：走 -File + .ps1", argv and "-File" in argv
          and str(path).endswith(".ps1"), argv)
    ok_bom = False
    try:
        with io.open(path, "rb") as f:
            ok_bom = f.read(3) == b"\xef\xbb\xbf"
    except OSError:
        ok_bom = False
    check("PowerShell：.ps1 带 BOM（5.1 才不会按 GBK 读中文）", ok_bom, path)
    check("PowerShell：不经 cmd", "cmd" not in [str(x).lower() for x in (argv or [])], argv)
else:
    check("非 Windows 不做方言路由", sh._dialect_argv("Get-ChildItem -Name")[0] is None)
_gb = sh._posix_shell()
print("     （本机 Git Bash：%s）" % (_gb or "未探到"))
check("认不出方言 -> 不路由", sh._dialect_argv("dir x")[0] is None)
if _gb:
    argv2, _p2, _w2 = sh._dialect_argv("ls -la")
    check("POSIX：走 Git Bash -lc", argv2 and argv2[0] == _gb and argv2[1] == "-lc", argv2)
    check("POSIX：命令原样作为一个参数（不经 cmd 转义）", argv2[2] == "ls -la", argv2)

print("=== 5) 「没跑起来」才自愈 + 复合命令绝不重跑（用假执行器）===")
calls = []
_real_exec = sh._exec_auto


def fake_exec(cmd):
    calls.append(cmd)
    return "(假执行)"


sh._exec_auto = fake_exec
try:
    _old = C.SHELL_DIALECT
    C.SHELL_DIALECT = True
    NF = "'Get-ChildItem' 不是内部或外部命令，也不是可运行的程序"
    calls[:] = []
    check("rc=0 时不重跑", sh._dialect_selfheal("Get-ChildItem", 0, "ok") == "" and not calls)
    calls[:] = []
    check("rc=1 但没有「没跑起来」的证据时不重跑",
          sh._dialect_selfheal("Get-ChildItem", 1, "command failed") == "" and not calls)
    if os.name == "nt":
        calls[:] = []
        got = sh._dialect_selfheal("Get-ChildItem", 1, NF)
        check("有证据 + 简单命令 -> 重跑一次", bool(got) and len(calls) == 1, (got[:60], calls))
    else:
        calls[:] = []
        check("非 Windows：方言路由不参与（恒不重跑）",
              sh._dialect_selfheal("Get-ChildItem", 1, NF) == "" and not calls)
    calls[:] = []
    got = sh._dialect_selfheal("Get-ChildItem && Remove-Item -Recurse -Force x", 1, NF)
    check("复合命令 -> **不重跑**（防重复副作用）", got == "" and not calls, got[:60])
    calls[:] = []
    got = sh._dialect_selfheal("Get-ChildItem > out.txt", 1, NF)
    check("带重定向 -> 不重跑", got == "" and not calls, got[:60])
    calls[:] = []
    C.SHELL_DIALECT = False
    got = sh._dialect_selfheal("Get-ChildItem", 1, NF)
    check("开关关掉 -> 回到改动前（只报错）", got == "" and not calls, got[:60])
    C.SHELL_DIALECT = True

    if os.name == "nt":
        print("=== 6) 没有 Git Bash 时给能照做的等价写法（并**不**执行）===")
        _keep = dict(sh._POSIX_SHELL_CACHE)
        sh._POSIX_SHELL_CACHE["path"] = ""
        try:
            calls[:] = []
            got = sh._dialect_selfheal("grep -rn foo .", 1,
                                       "'grep' 不是内部或外部命令，也不是可运行的程序")
            check("给出等价写法（findstr / Select-String）",
                  "findstr" in got and "Select-String" in got, got[:120])
            check("没有可用的壳 -> 一次都不执行", not calls)
        finally:
            sh._POSIX_SHELL_CACHE.clear()
            sh._POSIX_SHELL_CACHE.update(_keep)
finally:
    sh._exec_auto = _real_exec
    C.SHELL_DIALECT = _old

print("=== 7) 真跑（改动前必失败的那几条）===")
if os.name == "nt":
    _old_job = getattr(C, "JOB_DIR", None)
    _old_confirm = getattr(C, "CONFIRM_SHELL", False)
    _old_cwd = STATE.get("cwd")
    C.JOB_DIR = tmpdir("shell_dialect_jobs")
    C.CONFIRM_SHELL = False
    STATE["cwd"] = ROOT
    try:
        out = str(sh._run_shell("Get-ChildItem -Name"))
        check("真跑条 PowerShell：Get-ChildItem 出结果",
              "xlly_harness" in out and "不是内部或外部命令" not in out, out.strip()[:80])
        check("路由有如实交代（不假成功）", "方言路由" in out or "改走" in out, out[:60])
        if sh._posix_shell():
            out2 = str(sh._run_shell("ls"))
            check("真跑条 POSIX：ls 出结果",
                  "xlly_harness" in out2 and "不是内部或外部命令" not in out2,
                  out2.strip()[:80])
        else:
            print("  [--] 本机没有可用 Git Bash，跳过 ls 真跑")
        out3 = str(sh._run_shell("dir xlly_harness"))
        check("cmd 原生命令照旧走 cmd（行为不变）",
              "方言路由" not in out3 and "xlly_harness" in out3, out3.strip()[:60])
    finally:
        if _old_job is not None:
            C.JOB_DIR = _old_job
        C.CONFIRM_SHELL = _old_confirm
        STATE["cwd"] = _old_cwd
else:
    print("  [--] 非 Windows：方言路由不参与，跳过真跑")

if fails:
    print("\n失败 %d 项：%s" % (len(fails), ", ".join(fails)))
    sys.exit(1)
print("\n命令方言识别与自愈测试全部通过")

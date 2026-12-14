# -*- coding: utf-8 -*-
"""shell 引号传递测试（0.28 新增，回归 Windows 二次转义缺陷）。

缺陷回顾
--------
win 适配器原来返回 `[COMSPEC, "/c", cmd]` 列表，Popen 对列表会走
`subprocess.list2cmdline()` 重新加引号，把命令内部的 `"` 转义成 `\"`，
cmd.exe 不认识，于是：
    echo "hello world"      -> 原样回显 \"hello world\"
    python -c "print(1)"    -> (无输出)
    python -c "import sys"  -> SyntaxError: unterminated string literal
「执行 Python/Node 代码片段」是基线功能之一，等于 Windows 端半残。

本测试锁死修复后的行为：命令内引号必须原样送达 shell。
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, tmpdir  # noqa: E402,F401

from xlly_harness import config as C                    # noqa: E402
from xlly_harness.utils import os_compat as osc          # noqa: E402

fails = []


def check(name, got, want):
    ok = (got == want)
    print(("[ok] " if ok else "[!!] ") + f"{name}  got={got!r} want={want!r}")
    if not ok:
        fails.append(name)


def check_true(name, cond, extra=""):
    print(("[ok] " if cond else "[!!] ") + name + (f"  {extra}" if extra else ""))
    if not cond:
        fails.append(name)


def run_args(args, use_shell):
    r = subprocess.run(args, shell=use_shell, capture_output=True, text=True,
                       timeout=40)
    return r.returncode, (r.stdout or ""), (r.stderr or "")


print("=== A) shell_popen 的返回形态 ===")
argv, use_shell = osc.shell_popen('echo "hello world"')
print(f"    平台={sys.platform}  argv={argv!r}  use_shell={use_shell}")
if os.name == "nt":
    # Windows：必须是完整命令行字符串，否则会被 list2cmdline 二次转义
    check("win 侧返回字符串", isinstance(argv, str), True)
    check("win 侧不返回列表", isinstance(argv, list), False)
    check_true("字符串里含 /c", " /c " in argv, argv[:60])
else:
    check("posix 侧返回列表", isinstance(argv, list), True)

print("=== B) 命令内引号原样送达（旧实现会失败）===")
rc, out, err = run_args(*osc.shell_popen('echo "hello world"'))
check("echo 退出码", rc, 0)
# [2026-10-10 修·平台适用性] 这两条断的是 **cmd.exe 的行为**（Windows 的 echo
# 会把引号原样回显）。POSIX 的 echo 会把引号当语法吃掉、输出 `hello world`
# 不带引号 —— 那是正确行为，不是缺陷。原先无条件断言，导致这个"声称跨平台"
# 的测试在手机/Termux 上必红（实测）。核心回归点（引号不被二次转义成 \"）
# 两个平台都成立，所以按平台分开断。
if os.name == "nt":
    check_true("echo 输出含正常引号", '"hello world"' in out, repr(out))
else:
    check_true("echo 输出已去掉引号（POSIX 正常行为）",
               out.strip() == "hello world", repr(out))
check_true("echo 输出**不含**反斜杠转义引号", '\\"' not in out, repr(out))

print("=== C) 执行 Python 代码片段（基线能力，旧实现 SyntaxError）===")
py = sys.executable
cmd = f'"{py}" -c "print(1)"'
argv, use_shell = osc.shell_popen(cmd)
print(f"    args={argv!r}")
rc, out, err = run_args(argv, use_shell)
check("python -c 退出码", rc, 0)
check("python -c 输出", out.strip(), "1")
check_true("没有 SyntaxError", "SyntaxError" not in err, err.strip()[:80])

cmd2 = f'"{py}" -c "import sys; print(sys.version_info[0])"'
rc, out, err = run_args(*osc.shell_popen(cmd2))
check("带分号的 -c 也能跑", out.strip(), str(sys.version_info[0]))

print("=== D) 带空格的路径（引号必须保留）===")
d = tmpdir("shellquote")
spaced = os.path.join(d, "a b c.txt")
with open(spaced, "w", encoding="utf-8") as f:
    f.write("hi")
# 用 python 读回该路径，验证含空格路径经 shell 传参后仍可用
cmd3 = f'"{py}" -c "print(open(r\'{spaced}\', encoding=\'utf-8\').read())"'
rc, out, err = run_args(*osc.shell_popen(cmd3))
check("含空格路径退出码", rc, 0)
check("含空格路径读回内容", out.strip(), "hi")

print("=== E) 走真正的 run_shell 工具 ===")
_old_job = getattr(C, "JOB_DIR", None)
C.JOB_DIR = tmpdir("shellquote_jobs")
try:
    from xlly_harness.tools import shell as sh
    fn = getattr(sh, "_run_shell", None)
    check_true("找到 run_shell 实现", callable(fn))
    if callable(fn):
        got = str(fn(cmd))
        check_true("run_shell 返回 1", got.strip().endswith("1"),
                   repr(got[-60:]))
        check_true("run_shell 没有把引号弄坏", '\\"' not in got, repr(got[-60:]))
finally:
    if _old_job is not None:
        C.JOB_DIR = _old_job

if fails:
    print(f"\n失败 {len(fails)} 项：{fails}")
    sys.exit(1)
print("\nshell 引号传递测试全部通过")

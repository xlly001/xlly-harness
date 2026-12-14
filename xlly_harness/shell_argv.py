# -*- coding: utf-8 -*-
"""平台适配层：所有外部命令统一走 shell_argv()，业务代码不直接拼 shell。

[2026-10-11 新增] 本模块是跨平台分支的唯一出口。设计约束：

  * 业务代码永远不自己拼 "cmd /c ..." 或 "sh -c ..."，只调本模块的接口。
  * termux : ['$PREFIX/bin/sh', '-c', cmd]
  * linux  : ['/bin/sh',       '-c', cmd]
  * macos  : ['/bin/sh',       '-c', cmd]
             （macOS 用户默认 zsh，但这里不假设 zsh 语法可用，只用 POSIX sh）
  * win    : 无可用 bash —— WindowsApps\\bash.exe 只是 WSL 启动器，未安装发行版即
             失败（本机实测 rc=1）。因此 .sh 一律不可执行；改为把命令落成 .ps1
             文件，再用 powershell -File 执行，**绝不内联引号**。

为什么 win 必须落文件而不是内联 -Command：
  内联经任何外层 shell（cmd /c、shell=True）时，cmd 会成对剥掉双引号，$var 也会被
  当成普通字符，像 "C:\\Program Files\\X" 这种带空格的引号串会直接散架、命令跑歪。
  -Command 收到 argv 列表时虽然能工作，但那要求调用方保证不经过任何外层 shell ——
  不可靠。统一落 .ps1 + -File 是唯一不依赖调用方自觉的做法。
  证据见本模块 `python shell_argv.py` 的自检输出（A 内联失败 / B 适配层成功）。
"""

import collections
import os
import shutil
import subprocess
import sys
import tempfile

IS_WIN = os.name == "nt"

# 平台标识，供业务分支判断（与 capability/arch 层取值保持一致）
PLATFORM = "win" if IS_WIN else (
    "termux" if os.environ.get("PREFIX", "").startswith(("/data/data/com.termux",
                                                         "/data/user"))
    else sys.platform
)


def powershell_exe():
    """win 上 powershell 的绝对路径优先，找不到再退回名字（交给 PATH）。"""
    return shutil.which("powershell") or shutil.which("pwsh") or "powershell"


def unix_shell():
    """termux 优先 $PREFIX/bin/sh（Android 上 /bin/sh 并不存在），否则 /bin/sh。"""
    prefix = os.environ.get("PREFIX")
    if prefix:
        cand = os.path.join(prefix, "bin", "sh")
        if os.path.exists(cand):
            return cand
    return "/bin/sh"


ShellCommand = collections.namedtuple("ShellCommand", "argv temp")


def shell_argv(cmd, tmpdir=None):
    """把一条 shell 命令字符串转成可直接交给 subprocess 的 argv。

    返回 ShellCommand(argv, temp)：
      - argv : 要执行的参数列表
      - temp : win 分支落下的 .ps1 绝对路径（非 win 为 None）；执行完需删除，
              用 run() 会自动清理。
    """
    if not IS_WIN:
        return ShellCommand([unix_shell(), "-c", cmd], None)

    # ---- win 分支：绝不内联，落 .ps1 再 -File ----
    d = tmpdir or tempfile.mkdtemp(prefix="xlly_sh_")
    path = os.path.join(d, "cmd.ps1")
    with open(path, "w", encoding="utf-8-sig", newline="\r\n") as f:
        f.write(cmd)
        if not cmd.endswith("\n"):
            f.write("\n")
    return ShellCommand(
        [powershell_exe(), "-NoProfile", "-NonInteractive",
         "-ExecutionPolicy", "Bypass", "-File", path],
        path,
    )


def run(cmd, *, tmpdir=None, timeout=60, **kw):
    """执行一条 shell 命令，返回 CompletedProcess；win 下自动清理临时 .ps1。"""
    sc = shell_argv(cmd, tmpdir=tmpdir)
    try:
        return subprocess.run(sc.argv, capture_output=True, text=True,
                              encoding="utf-8", errors="replace",
                              timeout=timeout, **kw)
    finally:
        if sc.temp and os.path.exists(sc.temp):
            try:
                os.remove(sc.temp)
                os.rmdir(os.path.dirname(sc.temp))
            except OSError:
                pass


# --------------------------------------------------------------------------
# 自检：本机可见证据。win 上 A 失败 B 成功即证明「内联引号会坏、落 .ps1 才对」。
# --------------------------------------------------------------------------
def _selftest():
    print("platform       :", PLATFORM)
    print("unix_shell     :", unix_shell())
    print("powershell     :", powershell_exe() if IS_WIN else "(n/a)")

    cmd = '$name = "a b"; $dir = "C:\\Program Files\\X"; ' \
          'Write-Output "G=[$name] P=[$dir]"'
    expected = "G=[a b] P=[C:\\Program Files\\X]"
    print("probe cmd      :", cmd)
    print("expected       :", expected)

    a_ok = None
    if IS_WIN:
        naive = 'powershell -NoProfile -Command "%s"' % cmd
        ra = subprocess.run(naive, shell=True, capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=20)
        gotA = (ra.stdout or "").strip()
        a_ok = (gotA == expected)
        print("[A] 内联 shell=True  rc=%s ok=%s" % (ra.returncode, a_ok))
        print("    stdout:", gotA[:160] or "(空)")
        print("    stderr:", (ra.stderr or "").strip()[:160] or "(空)")

    rb = run(cmd)
    gotB = (rb.stdout or "").strip()
    b_ok = (gotB == expected)
    print("[B] shell_argv -> -File rc=%s ok=%s" % (rb.returncode, b_ok))
    print("    stdout:", gotB[:160] or "(空)")
    print("    stderr:", (rb.stderr or "").strip()[:160] or "(空)")

    if IS_WIN:
        verdict = "PASS" if (a_ok is False and b_ok) else "CHECK"
    else:
        verdict = "PASS" if b_ok else "CHECK"
    print("RESULT         :", verdict)
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(_selftest())

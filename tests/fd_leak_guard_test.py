# -*- coding: utf-8 -*-
"""文件句柄泄漏守卫：`x = open(...)` 必须在同一函数里 close（或按白名单移交管理）。

为什么（2026-10-18 三端审计发现）：
  有多处"给子进程重定向日志"的写法是 `f = open(log, "a"); Popen(..., stdout=f)`，
  然后**父进程从未 close** —— 子进程其实早已 dup 了句柄，父进程再持有：
    · 每 spawn 一次泄漏一个 fd（daemon 自动重启、wui 反复 ensure_backend 会累积）；
    · Windows 上还一直锁着日志文件（删除/轮转/覆盖写都会失败）。
  审计发现 5 处：cli/session.py、cli/wui/agent_link.py、tools/pc_bootstrap.py、
  boot/daemon.py（这四处 spawn 后关）、storage/jobs.py（白名单：句柄存进 JOBS，由 poll 关）。

白名单（有理由）：
  · jobs.py 的 start()：`f` 放进 `JOBS[jid]["file"]`，由 poll()/stop() 在进程结束时关；
    这是跨函数的生命周期管理，本扫描器不追。
"""
import ast
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

FAILS = []

#: (文件名后缀, 函数名) 允许不在本函数 close
ALLOW = {
    ("jobs.py", "start"),
    # [2026-10-28] `_exec_auto` 的日志句柄不是直接 `.close()`：
    #   · 正常/异常路径走 helper `_close_quiet(fh)`；
    #   · 超时路径把 fh **移交**给 `_adopt_timeout(proc, cmd, fh, ...)`，
    #     由后台任务系统接管（子进程已 dup，父进程所有权随之转移）。
    # 静态扫描只认 `X.close()`，故登记白名单；实际无泄漏。
    # 后缀只写文件名：扫描用 `rel.endswith(sfx)`，Windows 上 rel 是反斜杠路径。
    ("shell.py", "_exec_auto"),
}


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _is_open_call(node):
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    if isinstance(f, ast.Name) and f.id == "open":
        return True
    return (isinstance(f, ast.Attribute) and f.attr == "open"
            and isinstance(f.value, ast.Name) and f.value.id == "io")


def _scan():
    bad = []
    for d in ("xlly_harness", "scripts"):
        for dp, _dn, fn in os.walk(os.path.join(ROOT, d)):
            if "__pycache__" in dp:
                continue
            for f in fn:
                if not f.endswith(".py") or ".bak-" in f:
                    continue
                p = os.path.join(dp, f)
                rel = os.path.relpath(p, ROOT)
                try:
                    tree = ast.parse(io.open(p, encoding="utf-8-sig").read())
                except Exception:                            # noqa: BLE001
                    continue
                for fn_node in ast.walk(tree):
                    if not isinstance(fn_node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        continue
                    assigned = []
                    for node in ast.walk(fn_node):
                        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                                and isinstance(node.targets[0], ast.Name)
                                and _is_open_call(node.value)):
                            assigned.append(node.targets[0].id)
                    if not assigned:
                        continue
                    closed = set()
                    for n in ast.walk(fn_node):
                        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                                and n.func.attr == "close"
                                and isinstance(n.func.value, ast.Name)):
                            closed.add(n.func.value.id)
                    for v in assigned:
                        if v in closed:
                            continue
                        if any(fn == fn_node.name and f.endswith(sfx)
                               for sfx, fn in ALLOW):
                            continue
                        bad.append((rel, fn_node.lineno, v, fn_node.name))
    return bad


def main():
    print("=" * 62)
    print("文件句柄泄漏守卫（Popen 重定向后必须 close）")
    print("=" * 62)

    print()
    print("1. 赋值型 open 必须在同函数 close（白名单除外）")
    bad = _scan()
    check("没有未关闭的赋值型 open", not bad, bad[:8])

    print()
    print("2. 本次修过的 5 处仍在（防回退）")
    def has(rel, frag):
        p = os.path.join(ROOT, rel)
        try:
            return frag in io.open(p, encoding="utf-8").read()
        except OSError:
            return False
    check("session.spawn_backend 关日志句柄",
          has("xlly_harness/cli/session.py", "_logf.close()"))
    check("agent_link 关 stderr 句柄",
          has("xlly_harness/cli/wui/agent_link.py", "err_f.close()"))
    check("pc_bootstrap 关 logf",
          has("xlly_harness/tools/pc_bootstrap.py", "logf.close()"))
    check("daemon 关 server.log 句柄",
          has("xlly_harness/boot/daemon.py", "f.close()"))
    check("jobs 失败路径关句柄并清 JOBS",
          has("xlly_harness/storage/jobs.py", "JOBS.pop(jid, None)"))

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("文件句柄泄漏守卫测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

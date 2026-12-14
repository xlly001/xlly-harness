# -*- coding: utf-8 -*-
"""外部命令超时守卫：同步 subprocess 调用必须带 timeout。

为什么（2026-10-18 三端审计发现）：
  `subprocess.run([...])` 不带 timeout 时，外部命令**卡住 = 整轮 agent 卡住**。
  最现实的一类：Termux:API 的 `termux-notification / termux-tts-speak / termux-clipboard-*`
  在 API 服务没响应时会一直阻塞；调度器的工具超时只是"放弃等待"，**杀不掉那个子进程**
  （子进程会一直挂着，越积越多）。审计发现 22 处同步调用没有 timeout，已逐个补上
  （termux 工具 8s、探测类 5s、引用自检 20s）；`/agents poll` 是**有意阻塞**的交互命令
  （自己会打印"Ctrl+C 停"），进白名单。

本用例：扫描 `xlly_harness/` 的同步 subprocess 调用（run/check_output/check_call/call），
必须带 timeout 或 **kwargs；白名单里的除外。
"""
import ast
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

FAILS = []

#: (相对路径, 行号附近特征) —— 有意阻塞、由用户显式 Ctrl+C 结束的命令
ALLOW = {
    # [2026-11-10 拆分] `/agents poll` 的无 timeout 调用点随代码迁到
    # `cli/slash/agents.py::_agents_discover_cmd`。键逐个文件写死，**不用通配**：
    # 以后任何新文件出现 `str(target)` 都必须自己来登记理由。
    ("cli/slash/agents.py", "str(target)"),
    # [2026-10-25] `xlly web` 前台长驻 gateway 服务器：本来就该阻塞到 Ctrl+C，
    # 加 timeout 会杀掉用户正在用的服务（web 命令语义 = 前台跑服务器）。
    ("cli/cmd_ops.py", "cwd=gw_dir"),
}


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _scan():
    hits = []
    base = os.path.join(ROOT, "xlly_harness")
    for dp, _dn, fn in os.walk(base):
        if "__pycache__" in dp:
            continue
        for f in fn:
            if not f.endswith(".py") or ".bak-" in f:
                continue
            p = os.path.join(dp, f)
            rel = os.path.relpath(p, base).replace(os.sep, "/")
            try:
                src = io.open(p, encoding="utf-8-sig").read()
                tree = ast.parse(src)
            except Exception:                                # noqa: BLE001
                continue
            lines = src.splitlines()
            for n in ast.walk(tree):
                if not isinstance(n, ast.Call):
                    continue
                fnode = n.func
                if not (isinstance(fnode, ast.Attribute)
                        and isinstance(fnode.value, ast.Name)
                        and fnode.value.id in ("subprocess", "sp")
                        and fnode.attr in ("run", "check_output", "check_call", "call")):
                    continue
                kws = {k.arg for k in n.keywords if k.arg}
                if "timeout" in kws or any(k.arg is None for k in n.keywords):
                    continue
                seg = "\n".join(lines[n.lineno - 1: (n.end_lineno or n.lineno)])
                if any(rel == arel and frag in seg for arel, frag in ALLOW):
                    continue
                hits.append((rel, n.lineno, fnode.attr))
    return hits


def main():
    print("=" * 62)
    print("外部命令超时守卫（同步 subprocess 必须带 timeout）")
    print("=" * 62)

    print()
    print("1. 同步 subprocess 调用都要有 timeout（白名单除外）")
    hits = _scan()
    check("没有无 timeout 的同步外部命令", not hits, hits[:10])

    print()
    print("2. 本次补的几处仍在（防回退）")
    def has(rel, frag):
        p = os.path.join(ROOT, "xlly_harness", rel)
        try:
            return frag in io.open(p, encoding="utf-8").read()
        except OSError:
            return False
    check("termux 通知带 timeout",
          has("tools/termux.py", "--content", ) and "timeout=8" in io.open(
              os.path.join(ROOT, "xlly_harness/tools/termux.py"), encoding="utf-8").read())
    check("termux 震动的 timeout 在同一行",
          has("tools/termux.py", 'str(duration_ms)], check=False, timeout=8)'))
    check("剪贴板 communicate 有超时与 kill",
          has("capabilities/host/guiauto.py", "p.kill()"))
    check("通知类事件动作带 timeout",
          has("events/actions.py", 'check=False, timeout=8)'))
    check("工作流通知带 timeout",
          has("workflow/actions.py", 'check=False, timeout=8)'))

    print()
    print("3. 白名单理由仍成立（poll 是有意阻塞、自己提示 Ctrl+C）")
    check("slash agents 里 poll 仍提示 Ctrl+C",
          has("cli/slash/agents.py", "Ctrl+C 停"))
    check("cmd_ops 里 web gateway 前台阻塞仍是意图",
          has("cli/cmd_ops.py", "启动 gateway"))

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("外部命令超时守卫测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

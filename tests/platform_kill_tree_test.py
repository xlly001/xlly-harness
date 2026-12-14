# -*- coding: utf-8 -*-
"""平台 `kill_tree` 行为矩阵（WP4 基线）。

[2026-10-26 WP4] `storage/jobs.py` 的进程终止链要迁到 `platforms`。迁移前先把
「杀整棵树」的语义固定成可执行矩阵，避免只看代码就改：

  M1 无效 pid           -> 返回 False，不抛异常
  M2 活着的进程探活     -> process_alive(自身) 为 True
  M3 正常进程树         -> kill_tree 能收掉父进程与其子进程
  M4 已退出的 pid       -> kill_tree 返回 False / True 均可，但不得抛异常

运行：python tests/platform_kill_tree_test.py
说明：本套件会真的起两个短命 Python 子进程（约 1 秒），不联网、不写仓库。
      **首次通过前不要挂进 run_quick**（避免未验证的套件污染 CI）。
"""
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from xlly_harness.platforms import get_platform_adapter  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _spawn_tree(adapter):
    """起一个父进程 + 一个孙进程，返回 (popen, 孙pid)。"""
    code = (
        "import subprocess, sys, time\n"
        "c = subprocess.Popen([sys.executable, '-c', 'import time;time.sleep(60)'])\n"
        "print(c.pid, flush=True)\n"
        "time.sleep(60)\n"
    )
    kw = dict(adapter.background_kwargs())
    p = subprocess.Popen([sys.executable, "-c", code],
                         stdout=subprocess.PIPE, **kw)
    child = 0
    try:
        line = p.stdout.readline().decode("utf-8", "replace").strip()
        child = int(line or 0)
    except Exception as e:                                       # noqa: BLE001
        print("  [..] 读取孙进程 pid 失败：%r" % (e,))
    return p, child


def main():
    ad = get_platform_adapter()
    print("[M1] 无效 pid")
    check("kill_tree(0) 返回 False", ad.kill_tree(0) is False)
    check("kill_tree(-1) 返回 False", ad.kill_tree(-1) is False)
    check("kill_tree('x') 返回 False", ad.kill_tree("x") is False)

    print("\n[M2] 探活")
    check("自身进程判活", ad.process_alive(os.getpid()) is True)

    print("\n[M3] 正常进程树")
    p, child = _spawn_tree(ad)
    try:
        check("父进程活着", ad.process_alive(p.pid) is True, p.pid)
        check("孙进程活着", bool(child) and ad.process_alive(child) is True, child)
        ok = ad.kill_tree(p.pid, grace=0.2)
        check("kill_tree 返回 True", ok is True)
        deadline = time.time() + 8
        while time.time() < deadline:
            alive_p = ad.process_alive(p.pid)
            alive_c = bool(child) and ad.process_alive(child)
            if not alive_p and not alive_c:
                break
            time.sleep(0.2)
        check("父进程已退出", ad.process_alive(p.pid) is False)
        check("孙进程已退出", not child or ad.process_alive(child) is False)
    finally:
        try:
            p.stdout.close()
        except Exception:                                        # noqa: BLE001
            pass
        try:
            p.wait(timeout=5)
        except Exception:                                        # noqa: BLE001
            pass

    print("\n[M4] 已退出的 pid")
    try:
        r = ad.kill_tree(p.pid, grace=0)
        check("已退出 pid 不抛异常", r in (True, False), r)
    except Exception as e:                                       # noqa: BLE001
        check("已退出 pid 不抛异常", False, repr(e))

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("平台 kill_tree 行为矩阵全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

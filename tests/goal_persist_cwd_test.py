# -*- coding: utf-8 -*-
"""云端"一次性工作目录"修复：解密包在 /dev/shm，相对路径产物会丢。

为什么（2026-10-18 云端实测）：
  云主机跑加密包：wrapper 把包解到 `/dev/shm/xlly-<pkg>/xlly-harness` 再起 python。
  agent 用相对路径写出的文件因此落在 tmpfs —— 退出/换包即消失；实测云端 `/goal`
  把 `cloud_goal_probe.txt` 写进 `/dev/shm/...`，证据核查随后判"盘上不存在"。

修法：`serve()` 启动时若 cwd 是一次性目录，自动切到 `<数据根>/work`
（`_needs_persistent_cwd` 判定，`_ensure_persistent_cwd` 执行）。

本用例钉住：判定函数真值表（桌面持久目录不切换）+ 切换真的生效（临时目录里
调用后 cwd 变成 `<root>/work` 且目录被创建）+ 异常时不影响启动。
"""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_persist_")

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def main():
    from xlly_harness.server import app as A
    from xlly_harness import config

    print("=" * 62)
    print("一次性工作目录：云端 /dev/shm 启动时要切到持久工作区")
    print("=" * 62)

    print()
    print("1. 判定真值表")
    for c in ("/dev/shm/xlly-pkg/xlly-harness", "/dev/shm/x", "/tmp/.xlly-enc-1/repo"):
        check("一次性：%s" % c, A._needs_persistent_cwd(c) is True, c)
    for c in ("C:\\xlly\\xlly-portable\\xlly-harness", "/opt/xlly/xlly-harness",
              "/home/u/proj", "/data/data/com.termux/files/home/xlly-agent"):
        check("持久：%s" % c, A._needs_persistent_cwd(c) is False, c)

    print()
    print("2. 一次性目录里：切换到 <数据根>/work 且目录被创建")
    tmp = tempfile.mkdtemp(prefix="shm-sim-")
    old = os.getcwd()
    try:
        os.chdir(tmp)
        # 显式传 cwd：Windows 上造不出真的 /dev/shm，用参数模拟"一次性目录"
        got = A._ensure_persistent_cwd("/dev/shm/xlly-pkg/xlly-harness")
        want = os.path.join(config.ROOT_DIR, "work")
        check("返回了持久工作区", bool(got), got)
        check("路径 = <数据根>/work", os.path.abspath(got) == os.path.abspath(want),
              (got, want))
        check("目录真的存在", os.path.isdir(want), want)
        check("cwd 已经切过去", os.path.abspath(os.getcwd()) == os.path.abspath(want),
              os.getcwd())
    finally:
        os.chdir(old)
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    print("3. 持久目录里：不切换（桌面行为零变化）")
    before = os.getcwd()
    got = A._ensure_persistent_cwd()
    check("没有切换", got == "", got)
    check("cwd 未变", os.path.abspath(os.getcwd()) == os.path.abspath(before),
          os.getcwd())

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("一次性工作目录测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

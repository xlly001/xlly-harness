#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""0.28.4 同步后的校验脚本（在手机上跑）。

为什么要单独一个脚本（而不是让 agent 手敲几条命令）：
  上一轮同步的坑是「`sync_project.sh --pull` 用 --ignore-existing，只补缺失
  不覆盖已存在」—— 手机上已有的旧文件会**挡住**新代码，同步看起来成功、
  实际一行没更新。这类"静默失效"只能靠**逐文件哈希比对**发现。

本脚本做两件事：
  1. 逐文件比对 SHA256（与 U 盘上的 MANIFEST 一致才算到位）
  2. 跑 6 条导入自检 + 3 条版本/开关断言

用法（在手机上）：
  # 真身（惯例：先改这里）
  python3 scripts/verify_sync_0284.py --root ~/xlly-agent
  # 部署副本
  python3 scripts/verify_sync_0284.py --root ~/xlly-portable/xlly-harness

不带 --root 时按当前目录的上一级推断。
"""
import argparse
import hashlib
import os
import subprocess
import sys

# 文件 -> 期望 SHA256（来自 U 盘 L:\xlly-portable\xlly-harness 实测）
MANIFEST = {
    "xlly_harness/__init__.py": "2375e3e7b7b6b102f2cf9b2ad01676dad8a9f7883705c99a7596e63aa91d6186",
    "pyproject.toml": "801bec0ec91b9a3a4296c7aee87163d58d9119f74483c24424474b75740181d4",
    "run_tests.sh": "681e54bca382c4a9b27ff6c5a86b7e6e5818e7c6d88b219f3c5b2aeb07cdc73c",
    "xlly_harness/config.py": "6847098a211db4e46a399dc7771d9913a5f8db4166d6695f754aacc5239ccee4",
    "xlly_harness/config_loader.py": "90dc33f053028f5f0add11334f3a995aba4a3ad99e18e520b9a15e15c70a692d",
    "xlly_harness/cli/setup.py": "d70ebd4155f8fa68678899aafccaccf5c80993f057220faf9207d7ef2a6e83ee",
    "xlly_harness/server/app.py": "c37c18c29373a3e7966dfb6061cc494d5f09f361d9c695e69e45f163904e2a76",
    "xlly_harness/safety/permission.py": "72ff388eaab04d484e1c2d661bb4b7334913e58f140e5e44932f139f2d54bc4d",
    "xlly_harness/tools/shell.py": "d1b0d8e6832009871296d124537fffc5352e616d665171aee457c95a20d28e86",
    "xlly_harness/tools/files.py": "57ba36e57e38b1879fbdcc34e6f5d9bbb0bc46bd0a5b952c61a607da6e622378",
    "xlly_harness/tools/registry.py": "157881a6c8812698ded2daaabf74c63c2bbfa7dae11b332876dd82b1111c5c08",
    "xlly_harness/tools/discovery.py": "b4c051bcc7115f1914fa514746fe6d353718dbcb48a03a22679e8aad2094970b",
    "xlly_harness/growth/learning_loop.py": "715935aba9dfbc58f520721361de152dfa5ec22055df59f072087c3960b56c5b",
    "xlly_harness/agent/loop.py": "3aa1d04cfda4dd997ff1a4d3836bf7e5e8999f504c366a999ba722ac01384fc6",
    "xlly_harness/agent/prompt.py": "c1417af3e3bb42624f7f7f017b10eb113f6ee158b2ed73b71517b8fc41472682",
    "tests/run_quick.py": "47e665b949a25ad10d8b5f2320a966c7e380c43dbb3552cb82374c78953aa317",
    "tests/p0_regression_test.py": "5f1f132d07d9c7fca72b620036205183a8237f8b427c74a5cf3187b12a320dde",
    "tests/file_diff_guard_test.py": "450ffc8e62f3f4164bcd5808a301cc2f63e40d31be614ba535f1e518a5051fb9",
    "tests/preset_audit_test.py": "fcb8055be3710575fc88651747fba174664b398b8d116f4ea65c71e20440ed6e",
    "tests/upgrade_v0281_test.py": "d45d4d0170216bfdf70c5e0a48c6c7c8a8676d3f4d1aaf327c68e13c75603b38",
    "tests/learning_sink_test.py": "4e248af521bc475bca0342dc123f32cc155726ee132383498c28bc0e069841fd",
    "tests/failure_loop_e2e_test.py": "90255cc5c5a6ec960043ef59b52f731a6fcfe3767f8d559dc4abb242e769edeb",
    "tests/atomic_write_test.py": "7e7536a194979739c832e91fed5b905e66cf9874c27e7b7145908ca097437352",
    "docs/releases/UPGRADE-0.28.1.md": "8b392bc8ad539be34242be802cdae8bea1da6dc88509a6d3ada4b69e0821f251",
    "docs/releases/UPGRADE-0.28.2.md": "d4704e1c0891e81619912c1446fcb575ab64120d2a339f3971b50368688019b3",
    "docs/releases/UPGRADE-0.28.3.md": "b997dc9cad418975cbc62414ba628314b58118617dff97583f5145813f4727a7",
    "docs/releases/UPGRADE-0.28.4.md": "c63bcbbd384d728fcbbf5be970d77bd3624ec967a21587f8efc36785174cb688",
}

FAILS = []


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="")
    args = ap.parse_args()
    root = os.path.abspath(args.root) if args.root else os.path.dirname(
        os.path.dirname(os.path.abspath(__file__)))
    print("[*] 校验根：%s" % root)

    print("\n=== A. 逐文件哈希 ===")
    miss, diff, okay = [], [], 0
    for rel, want in sorted(MANIFEST.items()):
        p = os.path.join(root, rel)
        if not os.path.exists(p):
            miss.append(rel)
            print("  [缺] %s" % rel)
            continue
        got = sha256(p)
        if got == want:
            okay += 1
        else:
            diff.append(rel)
            print("  [不一致] %s" % rel)
            print("           期望 %s" % want)
            print("           实际 %s" % got)
    print("  一致 %d / %d（缺 %d，不一致 %d）" % (okay, len(MANIFEST), len(miss), len(diff)))
    if miss:
        FAILS.append("缺文件 %d 个" % len(miss))
    if diff:
        FAILS.append("哈希不一致 %d 个" % len(diff))

    print("\n=== B. 导入自检 ===")
    env = dict(os.environ)
    env["PYTHONPATH"] = root + os.pathsep + env.get("PYTHONPATH", "")
    checks = [
        ("xlly_harness", "import xlly_harness as m; print(m.__version__)"),
        ("tools 注册表", "from xlly_harness.tools import load_builtin,registry;"
                         "r=load_builtin(); print(len(registry.TOOL_MAP),r['failed'])"),
        ("安全闸门", "from xlly_harness.safety import permission as p;"
                     "print(p.is_dev_action('run_shell',{'command':'rm -rf xlly_harness'}))"),
        ("shell 结局标记", "from xlly_harness.tools import shell as s;"
                           "print(s._mark_exit(1,'xx 不是内部或外部命令')[:6])"),
        ("原子写", "from xlly_harness.tools import files as f; print(hasattr(f,'_atomic_write'))"),
        ("学习闭环", "from xlly_harness.growth import learning_loop as L;"
                     "print(L.SINK_ENABLED, L.FEEDBACK_ENABLED)"),
    ]
    for name, code in checks:
        try:
            out = subprocess.run([sys.executable, "-c", code], env=env,
                                 capture_output=True, text=True, timeout=120,
                                 encoding="utf-8", errors="replace")
            line = ((out.stdout or "").strip().splitlines() or [""])[-1]
            ok = out.returncode == 0
            print("  [%s] %-14s %s" % ("ok" if ok else "!!", name, line[:90]))
            if not ok:
                FAILS.append("导入自检失败：%s" % name)
                print("       stderr: %s" % (out.stderr or "")[-200:])
        except Exception as e:
            FAILS.append("导入自检异常：%s" % name)
            print("  [!!] %-14s %s" % (name, e))

    print("\n=== C. 关键行为断言 ===")
    asserts = [
        ("版本是 0.28.4",
         "import xlly_harness as m; assert m.__version__=='0.28.4', m.__version__; print('ok')"),
        ("学习沉淀与回流默认开",
         "from xlly_harness.growth import learning_loop as L;"
         "assert L.SINK_ENABLED and L.FEEDBACK_ENABLED; print('ok')"),
        ("『改自身代码』判据覆盖现役包名",
         "from xlly_harness.safety import permission as p;"
         "assert p.is_dev_action('run_shell',{'command':'rm -rf xlly_harness'}); print('ok')"),
        ("命令不存在判失败（不再是假成功）",
         "from xlly_harness.tools import registry as R, load_builtin;"
         "load_builtin();"
         "r=R.execute('run_shell',{'command':'__no_such_cmd_0284__'});"
         "assert R.result_ok(r) is False, r[:80]; print('ok')"),
        ("中文工具检索可用",
         "from xlly_harness.tools import load_builtin; load_builtin();"
         "from xlly_harness.tools.discovery import _find_tools;"
         "assert '未找到' not in _find_tools('查后台任务'); print('ok')"),
    ]
    for name, code in asserts:
        try:
            out = subprocess.run([sys.executable, "-c", code], env=env,
                                 capture_output=True, text=True, timeout=180,
                                 encoding="utf-8", errors="replace")
            ok = out.returncode == 0
            print("  [%s] %s" % ("ok" if ok else "!!", name))
            if not ok:
                FAILS.append("行为断言失败：%s" % name)
                print("       %s" % (out.stderr or "")[-200:])
        except Exception as e:
            FAILS.append("行为断言异常：%s" % name)
            print("  [!!] %s  %s" % (name, e))

    print("\n" + "=" * 50)
    if FAILS:
        print("不合格 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        print("→ 请把上面**全文**回传，不要只回一句『失败了』。")
        return 1
    print("同步校验全部通过（哈希 + 导入 + 行为）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

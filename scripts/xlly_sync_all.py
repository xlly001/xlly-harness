#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""三端同步编排：U盘/本机 <-> 手机 <-> 云。

三端 = 本机便携数据根 + Termux 手机 + 云主机（~/.ssh/config 的 cloud）。
不重复造轮子，按安全顺序调用现有脚本：
  1. 代码/根级规则：xlly_adb_sync.py --both（本机<->手机 union）
  2. 数据：xlly_data_sync.py（本机<->手机，冲突留档）
  3. 代码部署：xlly_deploy_cloud.py（本机/手机已合并后的代码 -> 云）
  4. 数据：xlly_cloud_data_sync.py --both（本机<->云，可 --with-db 行级并库）
手机先合入本机，再和云同步，所以手机独有的数据也会经本机进入云；反向同理。

用法：
  python scripts/xlly_sync_all.py                 # 预演全部阶段（默认不写）
  python scripts/xlly_sync_all.py --go            # 真执行
  python scripts/xlly_sync_all.py --go --with-db  # 数据阶段连 SQLite 一起
  python scripts/xlly_sync_all.py --list          # 只看阶段/命令
  python scripts/xlly_sync_all.py --go --no-phone # 只做本机<->云
  python scripts/xlly_sync_all.py --go --no-cloud # 只做本机<->手机
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.dirname(os.path.abspath(__file__)), ROOT):
    if _p not in sys.path:                # 直接执行 / 被 scripts.* 导入都能找到
        sys.path.insert(0, _p)
try:
    from scripts import xlly_ssh as SSH
except ImportError:                        # python scripts/xlly_sync_all.py
    import xlly_ssh as SSH

PY = sys.executable or "python"


@dataclass
class Step:
    name: str
    cmd: list
    needs: str = ""          # "adb" / "ssh" / ""
    enabled: bool = True
    note: str = ""


@dataclass
class Args:
    go: bool = False
    with_db: bool = False
    no_phone: bool = False
    no_cloud: bool = False
    verify_phone: bool = False
    only: str = ""
    list_only: bool = False


def _adb_available() -> bool:
    for c in (os.environ.get("ADB", ""), shutil.which("adb") or ""):
        if c and os.path.exists(c):
            return True
    # adb 在 PATH 名称下也可执行
    return bool(shutil.which("adb"))


def _ssh_available() -> bool:
    # [2026-11-10 改·平台分支] 原来只看 `shutil.which("ssh")`：Windows 上系统自带的
    # OpenSSH 不一定在 PATH 里，会被判成"没有 ssh"，四阶段里云端两步直接跳过。
    # 统一走 scripts/xlly_ssh.py：Windows 先认 %SystemRoot%\System32\OpenSSH\ssh.exe。
    return SSH.have_ssh()


def build_steps(a: Args) -> list:
    want_code = a.only in ("", "code")
    want_data = a.only in ("", "data")
    steps = []
    if want_code and not a.no_phone:
        cmd = [PY, os.path.join(ROOT, "scripts", "xlly_adb_sync.py"), "--both"]
        if a.go:
            cmd.append("--go")
            if a.verify_phone:
                cmd.append("--verify")
        steps.append(Step("代码：本机 <-> 手机", cmd, "adb",
                          note="union 合并，手机侧先备份，绝不删除手机文件"))
    if want_data and not a.no_phone:
        cmd = [PY, os.path.join(ROOT, "scripts", "xlly_data_sync.py")]
        # [2026-10-22 修] SQLite 不能按文件裸拷：手机侧旧库/旧 WAL 覆盖
        # 本机会把数据库写坏（episodic.db 连续两次 malformed）。
        # 数据库统一交给云端行级并库 xlly_cloud_data_sync.py --with-db 处理。
        cmd.append("--skip-db")
        if a.go:
            cmd.append("--go")
            if a.verify_phone:
                cmd.append("--verify")
        steps.append(Step("数据：本机 <-> 手机", cmd, "adb",
                          note="双向合并，冲突留 .conflict；机器专属文件不同步"))
    if want_code and not a.no_cloud:
        cmd = [PY, os.path.join(ROOT, "scripts", "xlly_deploy_cloud.py")]
        if not a.go:
            cmd.append("--dry")
        steps.append(Step("代码：本机 -> 云部署", cmd, "ssh",
                          note="云上代码是部署副本；手机独有代码已先合入本机"))
    if want_data and not a.no_cloud:
        cmd = [PY, os.path.join(ROOT, "scripts", "xlly_cloud_data_sync.py"),
               "--both"]
        if a.with_db:
            cmd.append("--with-db")
        if a.go:
            cmd.append("--go")
        steps.append(Step("数据：本机 <-> 云", cmd, "ssh",
                          note="人的数据双向；--with-db 才碰 SQLite，并停一次云服务"))
    return steps


def _run_step(step: Step, go: bool, runner, available: dict):
    if step.needs and not available.get(step.needs):
        return ("skip", "缺少 %s" % step.needs)
    print("\n=== %s ===" % step.name)
    print("  $ " + " ".join(step.cmd))
    if step.note:
        print("  " + step.note)
    try:
        p = runner(step.cmd, cwd=ROOT)
    except Exception as e:                                    # noqa: BLE001
        return ("fail", "%s: %s" % (type(e).__name__, e))
    rc = int(getattr(p, "returncode", 1) or 0)
    if rc != 0:
        return ("fail", "退出码 %d" % rc)
    return ("ok", "")


def main(argv=None, runner=None, available=None) -> int:
    ap = argparse.ArgumentParser(description="三端同步：U盘/本机 <-> 手机 <-> 云")
    ap.add_argument("--go", action="store_true", help="真执行；默认只预演")
    ap.add_argument("--with-db", action="store_true", help="云端数据阶段连 SQLite 一起")
    ap.add_argument("--no-phone", action="store_true", help="跳过手机端")
    ap.add_argument("--no-cloud", action="store_true", help="跳过云主机")
    ap.add_argument("--verify-phone", action="store_true", help="手机同步后跑关键套件")
    ap.add_argument("--only", choices=("", "code", "data"), default="",
                    help="只做代码或数据阶段")
    ap.add_argument("--list", action="store_true", dest="list_only",
                    help="只列阶段，不执行")
    a = ap.parse_args(argv)
    steps = build_steps(a)

    if a.list_only:
        print("三端同步阶段（%s）：" % ("真执行" if a.go else "预演"))
        for i, s in enumerate(steps, 1):
            print("  %d. %-22s %-4s %s" % (i, s.name, s.needs or "-",
                                          " ".join(s.cmd)))
        return 0
    if not steps:
        print("[!!] 没有可执行阶段（检查 --no-phone/--no-cloud/--only）")
        return 2

    available = available if available is not None else {
        "adb": _adb_available(), "ssh": _ssh_available()}
    runner = runner or subprocess.run
    print("三端同步 · %s" % ("真执行" if a.go else "预演（加 --go 真写）"))
    print("  adb=%s ssh=%s with_db=%s" %
          (available.get("adb"), available.get("ssh"), a.with_db))
    dirty = ""
    try:
        p = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                           capture_output=True, text=True, timeout=20)
        dirty = (p.stdout or "").strip()
    except Exception:
        pass
    if dirty:
        print("  [note] 工作区有未提交改动；本工具不会替你 commit/revert")
    if a.go:
        print("  [note] 真执行会写手机/云；脚本自身已做备份与冲突留档")

    results = []
    for s in steps:
        status, why = _run_step(s, a.go, runner, available)
        results.append((s.name, status, why))
        print("  -> %s%s" % (status, ("（%s）" % why) if why else ""))
    print("\n汇总：")
    for name, status, why in results:
        print("  %-22s %s%s" % (name, status, (" " + why) if why else ""))
    failed = [r for r in results if r[1] == "fail"]
    skipped = [r for r in results if r[1] == "skip"]
    if failed:
        return 1
    if skipped and a.go:
        # 预演里缺设备只算跳过；真执行缺一端不能假装三端完成。
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
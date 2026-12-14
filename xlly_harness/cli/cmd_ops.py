# -*- coding: utf-8 -*-
"""`xlly web / sync / update` —— 操作类子命令（D6.1/D6.3）。

- `xlly web`：启动 WebUI（xlly-saas gateway + 前端）。找得到 gateway 就转发，
  找不到如实报错并指路。
- `xlly sync [--dry-run] [--go]`：调用 scripts/xlly_sync_all.py（三端同步，
  复用既有实现；--go 才真正执行，默认 dry-run 列步骤）。
- `xlly update --check`：本地版本 vs dist 最新源码包（SHA256SUMS 校验）；
  输出是否需要升级。真实执行升级不做（数据迁移见 scripts/migrate.py）。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

from .. import config as _cfg
from .. import __version__ as _VER


def _harness_scripts_dir() -> str:
    return os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))), "scripts")


def cmd_web(argv) -> int:
    """`xlly web`：启动 WebUI。"""
    if "--help" in argv or "-h" in argv:
        print("xlly web：启动 Web 控制台（xlly-saas gateway + 前端）\n"
              "  需要 gateway 二进制与构建好的前端；缺则如实报错。")
        return 0
    gw_dir = os.path.join(_cfg.ROOT_DIR, "..", "xlly-saas", "gateway")
    gw_dir = os.path.abspath(gw_dir)
    exe = None
    for cand in ("xlly-gateway.exe", "xlly-gateway"):
        p = os.path.join(gw_dir, cand)
        if os.path.isfile(p):
            exe = p
            break
    fe = os.path.join(gw_dir, "public", "index.html")
    if not exe:
        sys.stderr.write("[web] 缺少 gateway 可执行文件（%s）\n"
                         "  先构建：xlly-saas/gateway 下 go build\n" % gw_dir)
        return 1
    if not os.path.isfile(fe):
        sys.stderr.write("[web] 缺少前端构建产物（%s）\n"
                         "  先构建：xlly-saas/web 下 npm run build\n" % fe)
        return 1
    print("[web] 启动 gateway：%s" % exe)
    sys.stdout.flush()
    try:
        rc = subprocess.call([exe], cwd=gw_dir)
        return rc if isinstance(rc, int) else (0 if rc == 0 else 1)
    except OSError as e:
        sys.stderr.write("[web] 启动失败：%s\n" % e)
        return 1


def cmd_sync(argv) -> int:
    """`xlly sync`：三端同步（复用 scripts/xlly_sync_all.py）。"""
    if "--help" in argv or "-h" in argv:
        print("xlly sync [--go] [--list] [--no-phone] [--no-cloud] [--only code|data]\n"
              "  三端同步（U盘/本机 <-> 手机 <-> 云）。脚本默认只预演不真写；\n"
              "  --go 才真执行。默认 --list 列阶段（轻量，不探测设备）。")
        return 0
    script = os.path.join(_harness_scripts_dir(), "xlly_sync_all.py")
    if not os.path.isfile(script):
        sys.stderr.write("[sync] 缺 scripts/xlly_sync_all.py\n")
        return 1
    cmd = [sys.executable, script]
    if "--go" in argv:
        cmd.append("--go")
    elif "--list" not in argv:
        cmd.append("--list")
    for a in argv:
        if a in ("--no-phone", "--no-cloud", "--verify-phone", "--with-db"):
            cmd.append(a)
        elif a.startswith("--only"):
            cmd.append(a)
    print("[sync] %s" % " ".join(cmd[2:]) or "(预演)")
    sys.stdout.flush()
    # [D6.1] 同步探测（adb/ssh/设备）可能挂起：默认 90s 超时，超时杀进程树
    # 判失败（沿 run_quick 的超时纪律，不让 CLI 把卡死当成功）。
    timeout = 90.0
    try:
        proc = subprocess.Popen(cmd, cwd=os.path.dirname(script))
    except OSError as e:
        sys.stderr.write("[sync] 启动失败：%s\n" % e)
        return 1
    try:
        rc = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=10)
        else:
            try:
                os.killpg(os.getpgid(proc.pid), 9)          # noqa: BLE001
            except Exception:
                proc.kill()
        sys.stderr.write("[sync] 超时（>%g s），已终止同步\n" % timeout)
        return 124
    return int(rc)


def _dist_dir() -> str:
    # 便携根：数据根上一级即项目根（data/ 在根下）；找不到就回退 harness 上级
    cand = os.path.abspath(os.path.join(_cfg.ROOT_DIR, "..", "dist"))
    if os.path.isdir(cand):
        return cand
    return os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))), "dist")


def cmd_update(argv) -> int:
    """`xlly update --check`：对比本地版本与 dist 最新源码包。"""
    if "--help" in argv or "-h" in argv:
        print("xlly update --check：检查是否有新版本包（对比 dist 最新源码包）\n"
              "  实际升级走 scripts/migrate.py 与数据迁移，本命令只做检查。")
        return 0
    check = "--check" in argv or not argv or argv == ["--json"]
    if not check:
        sys.stderr.write("[update] 当前只支持 --check（真实升级见 scripts/migrate.py）\n")
        return 2
    dist = _dist_dir()
    sums = os.path.join(dist, "SHA256SUMS.txt")
    latest = None
    if os.path.isfile(sums):
        for line in open(sums, encoding="utf-8"):
            m = re.search(r"xlly-src-([0-9]+\.[0-9]+\.[0-9]+)-", line)
            if m:
                latest = m.group(1)
    if not latest:
        sys.stderr.write("[update] dist 无源码包/SHA256SUMS，无法检查\n")
        return 1
    current = str(_VER)
    up_to_date = current >= latest
    result = {
        "current": current, "latest": latest, "up_to_date": up_to_date,
        "dist": dist,
    }
    if "--json" in argv:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        if up_to_date:
            print("[update] 当前 %s == 最新 %s，无需升级" % (current, latest))
        else:
            print("[update] 有新版本：%s -> %s（升级前先跑 scripts/migrate.py 备份）"
                  % (current, latest))
    return 0 if up_to_date else 2


def main(argv) -> int:
    if argv and argv[0] == "web":
        return cmd_web(argv[1:])
    if argv and argv[0] == "sync":
        return cmd_sync(argv[1:])
    if argv and argv[0] == "update":
        return cmd_update(argv[1:])
    sys.stderr.write("未知操作\n")
    return 2

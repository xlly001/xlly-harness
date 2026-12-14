#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一次产出四平台发行版（Linux / macOS / Termux / Windows），0.43 起。

产物目录：`dist/releases-<ver>/`

    xlly-<ver>-linux-install.sh        单文件安装器（POSIX）
    xlly-<ver>-macos-install.sh        同上（同一份字节，平台差异只在 python3 怎么装）
    xlly-<ver>-termux-install.sh       同上（Termux：先 pkg install python）
    xlly-<ver>-posix.tar.gz            三者的离线载荷（手工解包用）
    xlly-<ver>-win64.zip               Windows 便携版（内含嵌入式 Python 3.12 + py-libs）
    SHA256SUMS                         全部产物的校验值
    README.txt                         四平台安装步骤

为什么 POSIX 三个文件一样：
    Linux / macOS / Termux 的安装动作完全一致 —— 解包 + 生成 `xlly` 命令，
    区别只是「python3.10+ 从哪来」。所以载荷只打一次，按平台各留一个名字，
    免得用户还要猜自己该下哪个。Windows 不同：要自带解释器，走 zip 便携版。

用法：
    python scripts/build_releases.py                    # 四平台，版本取 __version__
    python scripts/build_releases.py --skip-win         # 只出 POSIX（在 Linux 机器上跑时）
    python scripts/build_releases.py --with-docs        # 连 docs/ 一起打（大很多）
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                 # xlly-harness/
PROJECT = os.path.dirname(ROOT)              # 盘根
sys.path.insert(0, HERE)

import build_installer as _bi                 # noqa: E402

POSIX_NAMES = ("linux", "macos", "termux")

README = """XLLY {ver} 发行版
============================================================

## Linux
    sh xlly-{ver}-linux-install.sh                  # 装到 ~/.xlly
    sh xlly-{ver}-linux-install.sh --prefix /opt/xlly
    # 自带 Python 运行时（无需系统 python3.10+）
    # 想一并装可选依赖（加密/行编辑/HTTP/ASGI/渲染）：
    sh xlly-{ver}-linux-install.sh --deps

## macOS
    sh xlly-{ver}-macos-install.sh                  # 装到 ~/.xlly
    # 自带 Python 运行时（无需系统 python3）

## Android Termux
    pkg install python
    sh xlly-{ver}-termux-install.sh                 # 装到 ~/.xlly
    # Termux 上 $PREFIX 只读，别用 --prefix /usr/local

## Windows（x64）
    方式一（推荐，安装版）：双击 xlly-{ver}-win64-setup.cmd
        默认装到 %LOCALAPPDATA%\\Programs\\XLLY，生成 bin\\xlly.cmd 并把 bin 加进用户 PATH。
        指定目录：set XLLY_INSTALL_DIR=D:\\apps\\xlly 然后再运行
        覆盖已装：set XLLY_FORCE=1   不改 PATH：set XLLY_NO_PATH=1
    方式二（便携版）：解压 xlly-{ver}-win64.zip，双击「启动-CLI-Windows.bat」。
        解压即用、不写系统任何位置；PATH 里加解压目录\\launchers 后可用 `xlly`。
    两者都自带嵌入式 Python 3.12 + 常用可选依赖，目标机不需要装任何东西。

## 装完验证（POSIX / Windows 通用）
    xlly --version
    xlly doctor                 # 体检：缺哪些可选依赖、各少什么能力
    xlly config set base_url "https://api.deepseek.com"
    xlly config set key "sk-..."

## 说明
- Linux / macOS 安装器**自带 Python 运行时**（解包即用，不依赖系统 python3）；
  Termux 因 ABI 不同仍用 `pkg install python` 的系统 python。
- 缺可选依赖不会崩：加密退回 v1、行编辑退回标准库 input()、HTTP 退回 urllib、
  服务端不成 ASGI 就走标准库 http.server —— `xlly doctor` 会如实列出缺了什么。
- 校验：shasum -c SHA256SUMS（Linux/macOS）｜certutil -hashfile <文件> SHA256（Windows）
"""


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="四平台发行版打包")
    ap.add_argument("--out-dir", default="", help="默认 dist/releases-<ver>/")
    ap.add_argument("--with-docs", action="store_true")
    ap.add_argument("--skip-win", action="store_true", help="不构建 Windows zip")
    ap.add_argument("--version", default="")
    a = ap.parse_args(argv)

    ver = a.version or _bi._version()
    out = a.out_dir or os.path.join(PROJECT, "dist", "releases-%s" % ver)
    os.makedirs(out, exist_ok=True)
    print("=" * 62)
    print("XLLY %s 四平台发行版 -> %s" % (ver, out))
    print("=" * 62)

    # ── 1) POSIX：Linux/macOS 各自内嵌 Python 运行时；Termux 不带（ABI 不同）──
    print("\n[1/3] POSIX（Linux / macOS 自包含 + Termux 用系统 python）")
    runtimes = {"linux": os.path.join(PROJECT, "runtime", "linux"),
                "macos": os.path.join(PROJECT, "runtime", "macos"),
                "termux": ""}
    base_linux_tar = ""
    linux_sh = ""
    for plat in POSIX_NAMES:
        rt = runtimes.get(plat) or ""
        rt_arg = ["--runtime", rt] if rt and os.path.isdir(rt) else []
        cmd = [sys.executable, os.path.join(HERE, "build_installer.py"),
               "--out-dir", out] + rt_arg
        if a.with_docs:
            cmd.append("--with-docs")
        if a.version:
            cmd += ["--version", a.version]
        p = subprocess.run(cmd, cwd=ROOT)
        if p.returncode != 0:
            print("  [!!] build_installer(%s) 失败（exit %d）" % (plat, p.returncode))
            return 1
        base_sh = os.path.join(out, "xlly-%s-install.sh" % ver)
        base_tar = os.path.join(out, "xlly-%s.tar.gz" % ver)
        if not os.path.isfile(base_sh):
            print("  [!!] 没找到 build_installer 的产物：%s" % base_sh)
            return 1
        dst = os.path.join(out, "xlly-%s-%s-install.sh" % (ver, plat))
        os.replace(base_sh, dst)
        try:
            os.chmod(dst, 0o755)
        except OSError:
            pass
        note = "自带 Python 运行时" if rt_arg else "需系统 python3.10+（Termux: pkg install python）"
        print("  [ok] %s（%.1f MiB，%s）"
              % (os.path.basename(dst), os.path.getsize(dst) / 1048576, note))
        if os.path.isfile(base_sh + ".sha256"):
            os.remove(base_sh + ".sha256")
        if plat == "linux":
            linux_sh = dst
            if os.path.isfile(base_tar):
                # 立刻改名：下一个平台（termux）会写同名 tar 覆盖它
                base_linux_tar = base_tar + ".linux"
                os.replace(base_tar, base_linux_tar)
        elif os.path.isfile(base_tar):
            os.remove(base_tar)
    tar_dst = os.path.join(out, "xlly-%s-posix.tar.gz" % ver)
    if base_linux_tar and os.path.isfile(base_linux_tar):
        os.replace(base_linux_tar, tar_dst)
        print("  [ok] %s（%.2f MiB，Linux 自包含载荷）"
              % (os.path.basename(tar_dst), os.path.getsize(tar_dst) / 1048576))
    if linux_sh and os.path.isfile(linux_sh):
        generic = os.path.join(out, "xlly-%s-posix-install.sh" % ver)
        shutil.copy2(linux_sh, generic)
        try:
            os.chmod(generic, 0o755)
        except OSError:
            pass
        print("  [ok] %s（通用名 = Linux 自包含安装器）"
              % os.path.basename(generic))

    # ── 2) Windows：自带解释器的便携 zip ───────────────────
    win_zip = None
    if a.skip_win:
        print("\n[2/3] Windows：--skip-win，跳过")
    else:
        print("\n[2/3] Windows 便携版（嵌入式 Python + py-libs）")
        p = subprocess.run([sys.executable, os.path.join(HERE, "build_win_package.py"),
                            "--no-net"], cwd=ROOT)
        if p.returncode != 0:
            print("  [!!] build_win_package 失败（exit %d）" % p.returncode)
        else:
            cands = [f for f in os.listdir(os.path.join(PROJECT, "dist"))
                     if f.startswith("xlly-win-cli-") and f.endswith(".zip")]
            if cands:
                cands.sort(key=lambda f: os.path.getmtime(
                    os.path.join(PROJECT, "dist", f)))
                src = os.path.join(PROJECT, "dist", cands[-1])
                dst = os.path.join(out, "xlly-%s-win64.zip" % ver)
                shutil.copy2(src, dst)
                win_zip = dst
                print("  [ok] %s（%.1f MiB，来自 %s）"
                      % (os.path.basename(dst), os.path.getsize(dst) / 1048576, cands[-1]))
                # 便携 zip 之外再出一个**安装版**（单文件 setup.cmd，装到固定位置 + 进 PATH）
                try:
                    import build_win_installer as _bwi
                    _bwi.build(dst, out, ver)
                except Exception as e:                      # noqa: BLE001
                    print("  [!] Windows 安装版没产出：%r" % (e,))
            else:
                print("  [!!] dist/ 下没找到 xlly-win-cli-*.zip")

    # ── 3) 校验 + README ──────────────────────────────────
    print("\n[3/3] 校验值与说明")
    files = sorted(f for f in os.listdir(out)
                   if f.endswith((".sh", ".tar.gz", ".zip", ".cmd")))
    lines = []
    for f in files:
        lines.append("%s  %s" % (_sha256(os.path.join(out, f)), f))
    with open(os.path.join(out, "SHA256SUMS"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")
    with open(os.path.join(out, "README.txt"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(README.replace("{ver}", ver))
    print("  [ok] SHA256SUMS（%d 个产物）/ README.txt" % len(files))
    for f in files:
        print("    %-38s %7.2f MiB" % (f, os.path.getsize(os.path.join(out, f)) / 1048576))
    if win_zip is None and not a.skip_win:
        print("\n[!] Windows 包没产出 —— 先确保 runtime/winpython 在盘上，"
              "或在 Linux 上跑时加 --skip-win。")
        return 1
    print("\n完成：%s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

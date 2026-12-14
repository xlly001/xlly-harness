"""把本机改动打包成可以拷去 Windows 的 zip。

背景：Windows 那台跑的是本机代码的一份**副本**，靠 U 盘手动拷。
手工挑文件极易漏（尤其新增模块，如 cli/widths.py、cli/_win_compat.py），
漏一个就是 ImportError 起不来。本脚本用 git 算出待同步清单并打包，
同时做几项"能不能跑"的校验。

用法：
  python scripts/xlly_sync.py                 # 只看清单（默认，不写文件）
  python scripts/xlly_sync.py --zip           # 打包到 Download/
  python scripts/xlly_sync.py --zip --all     # 忽略 git，整个 xlly_harness/ 打包
  python scripts/xlly_sync.py --since HEAD~5  # 只同步某次提交之后的改动
  python scripts/xlly_sync.py --zip --portable # 生成完整 U 盘布局（含 data/ 与 README）
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 无论 git 怎么说，必须进包的东西。少一个就在 Windows 上启动失败。
MUST_HAVE = [
    "xlly.bat",
    "xlly.sh",
    "pyproject.toml",
    "xlly_harness/boot/bootstrap.py",
    "xlly_harness/cli/widths.py",        # 9 个模块都委托它
    "xlly_harness/cli/_win_compat.py",   # repl 顶部 import 它
    "xlly_harness/cli/repl.py",
    "xlly_harness/cli/md_fix.py",
    "xlly_harness/cli/rich.py",
    "xlly_harness/cli/output_util.py",
    "xlly_harness/capabilities/host/probe.py",
    "xlly_harness/capabilities/host/sysinfo.py",
    "xlly_harness/capabilities/host/proc.py",
    "xlly_harness/capabilities/host/guiauto.py",
    "xlly_harness/capabilities/host/browser.py",
    "xlly_harness/capabilities/host/tools.py",
    "xlly_harness/agents/autopilot.py",
    "xlly_harness/tools/autopilot_tools.py",
]

# 永不打包
EXCLUDE_DIRS = (".git", "__pycache__", ".wrap_backup", "node_modules",
                ".selftest", "runtime")
EXCLUDE_EXT = (".pyc", ".pyo", ".log", ".zip")


def git(*args) -> str:
    try:
        p = subprocess.run(["git"] + list(args), cwd=ROOT, capture_output=True,
                           text=True, timeout=30)
        return p.stdout if p.returncode == 0 else ""
    except Exception:
        return ""


def changed_files(since: str | None) -> list[str]:
    """git 视角下改动过的文件（已跟踪改动 + 未跟踪新增）。"""
    out = set()
    if since:
        for ln in git("diff", "--name-only", since).splitlines():
            out.add(ln.strip())
    else:
        for ln in git("status", "--porcelain").splitlines():
            ln = ln[3:].strip()
            if " -> " in ln:            # 重命名：取新名
                ln = ln.split(" -> ")[-1]
            out.add(ln)
    return sorted(x for x in out if x)


def _norm(p: str) -> str:
    """统一成正斜杠。

    [2026-10-05 fix] 原实现用 os.path.relpath 产出 Windows 反斜杠路径，
    而 MUST_HAVE 与 EXCLUDE 判断都按正斜杠写：
      · `need not in paths` 永远不成立 -> 自检把"文件齐全"误报成"清单里没有"
      · `p.split("/")` 切不开反斜杠 -> EXCLUDE_DIRS 过滤**完全失效**
    """
    return p.replace("\\", "/")


def walk_all() -> list[str]:
    files = []
    for base, dirs, names in os.walk(os.path.join(ROOT, "xlly_harness")):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS and not d.startswith(".")]
        for n in names:
            if n.endswith(EXCLUDE_EXT):
                continue
            files.append(_norm(os.path.relpath(os.path.join(base, n), ROOT)))
    for extra in ("xlly.bat", "xlly.sh", "pyproject.toml", "run.py"):
        if os.path.exists(os.path.join(ROOT, extra)):
            files.append(_norm(extra))
    return sorted(files)


def filter_files(paths: list[str]) -> list[str]:
    keep = []
    for p in paths:
        p = _norm(p)
        if not p or p.startswith(".."):
            continue
        if any(seg in EXCLUDE_DIRS for seg in p.split("/")):
            continue
        if p.endswith(EXCLUDE_EXT):
            continue
        if not os.path.exists(os.path.join(ROOT, p)):
            continue
        keep.append(p)
    return sorted(set(keep))


def verify(paths: list[str]) -> list[str]:
    """打包前的自检：声明的问题都返回出来。"""
    paths = [_norm(p) for p in paths]
    problems = []
    for need in MUST_HAVE:
        if need not in paths:
            # 若调用方只同步增量，MUST_HAVE 本来就可能不在清单里，
            # 这里只提示"若对方是全新副本，必须包含"。
            problems.append("清单里没有 %s（全新副本必需；增量同步可忽略）" % need)
    for p in paths:
        full = os.path.join(ROOT, p)
        try:
            if os.path.getsize(full) == 0:
                # 空 __init__.py 是 PEP 420 命名空间包的正常形态，不是问题。
                # [2026-10-05] 原实现无差别报"是空文件"，每次打包刷十几行噪音，
                # 真正的问题反而被淹掉。
                if os.path.basename(p) == "__init__.py":
                    continue
                problems.append("%s 是空文件" % p)
        except OSError as e:
            problems.append("%s 读不到：%s" % (p, e))
    return problems


def build_portable(z, paths: list[str], baseline: str) -> int:
    """往 zip 里写完整 U 盘布局：根放 xlly.sh/xlly.bat + README，代码 + data/。"""
    written = 0
    for p in paths:
        z.write(os.path.join(ROOT, p), p)
        written += 1
    # 根目录必须同时有 sh 与 bat（MUST_HAVE 已含，双保险再查一次）
    for launcher in ("xlly.sh", "xlly.bat"):
        if launcher in paths:
            continue
        full = os.path.join(ROOT, launcher)
        if os.path.exists(full):
            z.write(full, launcher)
            written += 1
    # 空 data/ 目录（U 盘上放运行数据、日志、上传文件）
    z.writestr("data/.keep", "")
    z.writestr("data/README.txt",
               "运行数据目录：日志、上传文件、缓存放这里。\n"
               "可整个删掉，程序会自己重建。\n")
    z.writestr("README.txt", PORTABLE_README)
    z.writestr("SYNC_MANIFEST.txt",
               "baseline: %s\nfiles: %d\ntime: %s\nportable: yes\n"
               % (baseline, written, time.strftime("%Y-%m-%d %H:%M:%S")))
    return written


PORTABLE_README = """\
XLLY 便携版（U 盘可直接运行）
================================

本目录是一份完整的便携布局，拷到 U 盘插到任意机器即可运行，无需安装。

目录结构
--------
  xlly.sh            Linux / macOS / Termux 启动脚本
  xlly.bat           Windows 启动脚本
  xlly_harness/        程序主体（Python 包）
  data/              运行数据（日志、上传、缓存），可删可重建
  README.txt         本文件

运行前提
--------
  · 需要 Python 3.10 及以上（Windows 装官方版并勾选 Add to PATH）
  · 依赖：在首次使用前装一次即可

Windows
-------
  1. 双击 xlly.bat，或在该目录打开 cmd 执行：
         python -m xlly_harness
     若提示缺少依赖，先执行：
         pip install -r requirements.txt

Linux / macOS
-------------
  1. chmod +x xlly.sh         （仅首次）
  2. ./xlly.sh

数据与配置
----------
  · 全部运行数据写在 data/ 下，删掉即恢复初始状态。
  · 想换机器继续用，把整个 U 盘目录拷过去即可，配置随 data/ 一起走。
  · 不要把本目录放到只读介质上运行（需要写 data/）。

排障
----
  · 起不来先跑： python -m py_compile xlly_harness/cli/widths.py
  · 再跑：       python -c "import xlly_harness.cli.repl"
  · 报 ImportError 通常是包不完整，用打包脚本重新生成一份。
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", action="store_true", help="真的打包")
    ap.add_argument("--all", action="store_true", help="忽略 git，整个 xlly_harness/")
    ap.add_argument("--since", default=None, help="只同步该 ref 之后的改动")
    ap.add_argument("--out", default=None, help="zip 输出路径")
    ap.add_argument("--portable", action="store_true",
                    help="生成完整 U 盘布局（含 data/、xlly.sh/bat、README.txt）")
    a = ap.parse_args()

    if a.portable and not a.all:
        # 便携包必须完整，强制全量
        a.all = True

    if a.all:
        raw = walk_all()
        baseline = "全量"
    else:
        raw = changed_files(a.since)
        baseline = "自 %s" % a.since if a.since else "工作区改动"
        # 增量同步时，把必需文件也补进来（缺了会起不来）
        raw = list(raw) + [m for m in MUST_HAVE if os.path.exists(os.path.join(ROOT, m))]

    paths = filter_files(raw)
    print("=" * 60)
    print("XLLY 同步打包 · %s" % baseline)
    print("=" * 60)
    print("待同步文件：%d 个" % len(paths))
    total = 0
    for p in paths:
        sz = os.path.getsize(os.path.join(ROOT, p))
        total += sz
        print("  %8d  %s" % (sz, p))
    print("  合计 %d 字节 / %.1f KB" % (total, total / 1024.0))

    print()
    print("—— 自检 ——")
    probs = verify(paths)
    if probs:
        for x in probs:
            print("  [!!] %s" % x)
    else:
        print("  [ok] 必需文件齐全，无空文件")

    if not a.zip:
        print()
        print("（这是预览。加 --zip 才会真的打包）")
        return 0

    out = a.out or os.path.join(
        os.path.expanduser("~/storage/shared/Download"),
        "xlly-%s-%s.zip" % ("portable" if a.portable else "sync",
                            time.strftime("%Y%m%d-%H%M%S")))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        if a.portable:
            build_portable(z, paths, baseline)
        else:
            for p in paths:
                z.write(os.path.join(ROOT, p), p)
            z.writestr("SYNC_MANIFEST.txt",
                       "baseline: %s\nfiles: %d\ntime: %s\n"
                       % (baseline, len(paths), time.strftime("%Y-%m-%d %H:%M:%S")))
    print()
    tag = "便携 U 盘包" if a.portable else "同步包"
    print("[ok] 已打包（%s）：%s" % (tag, out))
    print("     大小 %.1f KB" % (os.path.getsize(out) / 1024.0))
    with zipfile.ZipFile(out) as z:
        names = set(z.namelist())
        miss = [m for m in MUST_HAVE if m not in names]
        print("     包内必需文件：%s" % ("齐全" if not miss else "缺 %s" % miss))
        if a.portable:
            ok_layout = {"xlly.sh", "xlly.bat", "README.txt", "data/.keep"} <= names
            print("     便携布局：%s" % ("齐全（xlly.sh/xlly.bat/README.txt/data/）"
                                       if ok_layout else "不完整，请检查"))
    print()
    print("Windows 端：解压覆盖后，先跑这两条再做别的——")
    print("  python -m py_compile xlly_harness/cli/widths.py")
    print("  python -c \"import xlly_harness.cli.repl\"")
    return 0


if __name__ == "__main__":
    sys.exit(main())

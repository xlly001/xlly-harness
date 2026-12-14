#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""可选依赖的**按平台锁**（去自研轮子改造的配套，0.43）。

## 为什么需要这个脚本

盘上出现过两份内容不同的 `py-libs`（顶层 33 个包 / `xlly-harness/runtime/py-libs`
56 个包），启动器只把顶层那份放进 `PYTHONPATH` —— 结果「本地装了、便携版缺包」，
排查成本极高。根因不是谁写错了，而是**没有锁文件**：谁 pip 装了什么，没人知道。

本脚本把「哪个平台该有哪些包、什么版本、什么哈希」写成可核对的文件：

    runtime/py-libs-<platform>/LOCK.json

## 用法

    # 为某个平台下载全部可选依赖（轮子 + 锁文件）
    python scripts/dep_lock.py download --platform linux-x86_64 --dest runtime/py-libs-linux-x86_64

    # 校验已装目录与锁文件是否一致（换机/装机后先跑这个）
    python scripts/dep_lock.py verify --dir runtime/py-libs

    # 看当前锁声明了什么
    python scripts/dep_lock.py show --dir runtime/py-libs

## 平台名

`pip download --platform` 用的是 wheel 的平台标签，常用：

    win_amd64 / win_arm64 / manylinux2014_x86_64 / manylinux2014_aarch64
    macosx_11_0_arm64 / macosx_11_0_x86_64

平台名同时用于目录命名（`win_amd64` -> `py-libs-win_amd64`），保持一个平台一份。

## 口径

* 只下**二进制轮子**（`--only-binary=:all:`），不编译源码 —— U 盘版没有编译器；
* `--python-version 3.12` 与便携解释器对齐（CPython 3.12），abi3 轮子两个小版本都能用；
* 锁文件里记 sha256：换机后 `verify` 能当场发现「包装歪了/少了文件」。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                 # xlly-harness/
PROJECT = os.path.dirname(ROOT)              # 盘根

#: 声明式依赖清单：包名 -> 允许的用途备注（版本由 pip 解析后写进锁）
DEPS = {
    # 去自研轮子的四件（P0/P1/P2/P3）
    "cryptography": "打包加密 AEAD / X25519 / 证书校验",
    "prompt_toolkit": "终端行编辑（补全 / 历史 / 键位）",
    "httpx": "HTTP 客户端（重试 / 超时 / 代理 / 流式）",
    "starlette": "服务端 ASGI（SSE / WebSocket）",
    "uvicorn": "服务端 ASGI 运行时",
    # 已有能力的补充
    "adbutils": "Android 设备操作（adb 协议封装）",
    "rich": "富文本排版",
    "markdown-it-py": "Markdown 解析",
    "pygments": "代码高亮",
    "textual": "全屏 TUI 框架（实验入口）",
}

#: 便携解释器版本：务必与 runtime/winpython 或 runtime/linux 对齐
PY = "3.12"
DEFAULT_PLATFORMS = {
    "win_amd64": "Windows x64（winpython 嵌入式）",
    "manylinux2014_x86_64": "Linux x64",
    "manylinux2014_aarch64": "Linux arm64 / 云 ARM",
    "macosx_11_0_arm64": "macOS Apple Silicon",
    "macosx_11_0_x86_64": "macOS Intel",
}


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _pip(args: list[str]) -> int:
    """跑 pip；失败时把 stderr 摘要报出来（不吞）。"""
    cmd = [sys.executable, "-m", "pip"] + args
    print("[..] " + " ".join(cmd[2:6]) + (" …" if len(cmd) > 6 else ""))
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        tail = (p.stderr or p.stdout or "").strip().splitlines()[-6:]
        print("[!!] pip 失败（exit %d）：" % p.returncode)
        for line in tail:
            print("     " + line)
    return p.returncode


def cmd_download(a) -> int:
    dest = os.path.abspath(a.dest or os.path.join(PROJECT, "runtime", "py-libs-" + a.platform))
    os.makedirs(dest, exist_ok=True)
    wheels_dir = tempfile.mkdtemp(prefix="xlly-wheels-")
    try:
        rc = _pip(["download", "--no-deps", "--only-binary=:all:",
                   "--platform", a.platform, "--python-version", PY,
                   "--dest", wheels_dir] + list(a.packages or DEPS))
        if rc != 0:
            return rc
        files = sorted(os.listdir(wheels_dir))
        if not files:
            print("[!!] 没有下载到任何轮子 —— 平台标签 %r 可能不被这些包支持" % a.platform)
            return 2
        for fn in files:
            shutil.copy2(os.path.join(wheels_dir, fn), os.path.join(dest, fn))
        lock = {
            "platform": a.platform,
            "python": PY,
            "generated_by": "scripts/dep_lock.py",
            "packages": [
                {"file": fn, "sha256": _sha256(os.path.join(dest, fn))}
                for fn in files
            ],
        }
        with open(os.path.join(dest, "LOCK.json"), "w", encoding="utf-8") as f:
            json.dump(lock, f, ensure_ascii=False, indent=2)
        print("[ok] %d 个轮子 -> %s" % (len(files), dest))
        print("[ok] 锁文件 -> %s" % os.path.join(dest, "LOCK.json"))
        return 0
    finally:
        shutil.rmtree(wheels_dir, ignore_errors=True)


def cmd_verify(a) -> int:
    d = os.path.abspath(a.dir or os.path.join(PROJECT, "runtime", "py-libs"))
    lock_path = os.path.join(d, "LOCK.json")
    if not os.path.isfile(lock_path):
        print("[!!] 没有锁文件：%s" % lock_path)
        print("     先跑 `python scripts/dep_lock.py download --platform <plat>` 生成。")
        return 2
    with open(lock_path, encoding="utf-8") as f:
        lock = json.load(f)
    bad = []
    for item in lock.get("packages", []):
        p = os.path.join(d, item["file"])
        if not os.path.isfile(p):
            bad.append((item["file"], "缺失"))
            continue
        got = _sha256(p)
        if got != item["sha256"]:
            bad.append((item["file"], "哈希不符（%s… != %s…）" % (got[:8], item["sha256"][:8])))
    if bad:
        print("[!!] 与锁不一致 %d 项：" % len(bad))
        for fn, why in bad:
            print("     · %s —— %s" % (fn, why))
        return 1
    print("[ok] %s：%d 个包与锁一致（platform=%s / python=%s）"
          % (d, len(lock.get("packages", [])), lock.get("platform"), lock.get("python")))
    return 0


def cmd_show(a) -> int:
    d = os.path.abspath(a.dir or os.path.join(PROJECT, "runtime", "py-libs"))
    lock_path = os.path.join(d, "LOCK.json")
    if os.path.isfile(lock_path):
        with open(lock_path, encoding="utf-8") as f:
            lock = json.load(f)
        print("锁文件：%s" % lock_path)
        print("  platform=%s python=%s  %d 个包"
              % (lock.get("platform"), lock.get("python"), len(lock.get("packages", []))))
        for item in lock.get("packages", []):
            print("    %s  %s…" % (item["file"], item["sha256"][:12]))
        return 0
    print("没有锁文件；声明清单（DEPS）如下：")
    for name, why in sorted(DEPS.items()):
        print("  %-16s %s" % (name, why))
    print("\n平台：")
    for plat, why in DEFAULT_PLATFORMS.items():
        print("  %-24s %s" % (plat, why))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="可选依赖的按平台锁")
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("download", help="为某平台下载全部轮子并写 LOCK.json")
    d.add_argument("--platform", required=True, help="wheel 平台标签，如 win_amd64")
    d.add_argument("--dest", default="", help="目标目录（默认 runtime/py-libs-<platform>）")
    d.add_argument("packages", nargs="*", help="只下这些包（默认 DEPS 全部）")
    d.set_defaults(func=cmd_download)

    v = sub.add_parser("verify", help="校验目录与 LOCK.json 一致")
    v.add_argument("--dir", default="", help="要校验的目录（默认 runtime/py-libs）")
    v.set_defaults(func=cmd_verify)

    s = sub.add_parser("show", help="看锁/声明清单")
    s.add_argument("--dir", default="")
    s.set_defaults(func=cmd_show)

    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())

"""下载便携 Python 运行时到 runtime/<平台>/，让 U 盘插到裸机也能用。

[2026-10-02 新增] 「裸机能用」的实现手段。目标机器没装 Python 时，
launcher 会自动优先用盘上这份 runtime/。

用法（在能联网的机器上执行一次，之后盘随身带走）：
  python scripts/fetch_runtime.py            # 按当前平台抓
  python scripts/fetch_runtime.py --all      # 三个平台都抓（盘上约 60MB）
  python scripts/fetch_runtime.py --win      # 只要 Windows 那份
  python scripts/fetch_runtime.py --check    # 只看现状，不下载

来源：
  Windows  python.org 的 embeddable zip（落到 runtime\\winpython\\，与启动器同口径；
           解包后会补 ._pth 的 py-libs / xlly-harness 路径）
  Linux    python-build-standalone（astral-sh 维护的可移植构建）
  macOS    同 Linux，取对应架构

不引入任何第三方依赖：只用 urllib。
"""
from __future__ import annotations

import argparse
import io
import os
import platform
import sys
import urllib.request
import zipfile

_CODE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 本盘形态：<盘根>\xlly-harness\scripts\fetch_runtime.py，运行时在 <盘根>\runtime。
# 扁平包形态：<根>\scripts\fetch_runtime.py，运行时在 <根>\runtime。
ROOT = (os.path.dirname(_CODE_ROOT)
        if os.path.basename(_CODE_ROOT) == "xlly-harness" else _CODE_ROOT)
RUNTIME = os.path.join(ROOT, "runtime")

# 版本尽量稳，不追最新——便携运行时求的是「插上就能跑」
PY_VER = "3.12.7"
PBS_TAG = "20241016"

SOURCES = {
    "win": {
        "url": ("https://www.python.org/ftp/python/%s/python-%s-embed-amd64.zip"
                % (PY_VER, PY_VER)),
        "kind": "zip",
        "exe": "python.exe",
        "note": "python.org 官方 embeddable（免安装）",
    },
    "linux-x86_64": {
        "url": ("https://github.com/astral-sh/python-build-standalone/releases/"
                "download/%s/cpython-%s+%s-x86_64-unknown-linux-gnu-install_only.tar.gz"
                % (PBS_TAG, PY_VER, PBS_TAG)),
        "kind": "tgz",
        "exe": "bin/python3",
        "note": "python-build-standalone（可移植构建，glibc 兼容）",
    },
    "linux-aarch64": {
        "url": ("https://github.com/astral-sh/python-build-standalone/releases/"
                "download/%s/cpython-%s+%s-aarch64-unknown-linux-gnu-install_only.tar.gz"
                % (PBS_TAG, PY_VER, PBS_TAG)),
        "kind": "tgz",
        "exe": "bin/python3",
        "note": "python-build-standalone（aarch64）",
    },
    # [2026-10-02 全平台] macOS：同 python-build-standalone，取 darwin 构建。
    "macos-x86_64": {
        "url": ("https://github.com/astral-sh/python-build-standalone/releases/"
                "download/%s/cpython-%s+%s-x86_64-apple-darwin-install_only.tar.gz"
                % (PBS_TAG, PY_VER, PBS_TAG)),
        "kind": "tgz",
        "exe": "bin/python3",
        "note": "python-build-standalone（macOS Intel）",
    },
    "macos-arm64": {
        "url": ("https://github.com/astral-sh/python-build-standalone/releases/"
                "download/%s/cpython-%s+%s-aarch64-apple-darwin-install_only.tar.gz"
                % (PBS_TAG, PY_VER, PBS_TAG)),
        "kind": "tgz",
        "exe": "bin/python3",
        "note": "python-build-standalone（macOS Apple Silicon）",
    },
}


def _host_keys() -> list:
    """当前机器该抓哪些。"""
    if os.name == "nt":
        return ["win"]
    m = platform.machine().lower()
    arm = m in ("aarch64", "arm64")
    if sys.platform == "darwin":
        return ["macos-arm64"] if arm else ["macos-x86_64"]
    if arm:
        return ["linux-aarch64"]
    return ["linux-x86_64"]


def _dest(key: str) -> str:
    if key == "win":
        # [2026-10-17 fix] 所有 Windows 启动器/适配器只认 runtime\winpython；
        # 原来下到 runtime\win，抓完启动器找不到，等于白下（PORTABLE.md §1.3）。
        return os.path.join(RUNTIME, "winpython")
    if key.startswith("macos"):
        return os.path.join(RUNTIME, "macos")
    # linux-x86_64 / linux-aarch64 都落到 runtime/linux（bootstrap 按 runtime/linux 找）
    return os.path.join(RUNTIME, "linux")


def _download(url: str, timeout=180) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "xlly-fetch/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _extract(data: bytes, kind: str, dest: str) -> None:
    os.makedirs(dest, exist_ok=True)
    if kind == "zip":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            z.extractall(dest)
        return
    import tarfile
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
        # install_only 包顶层是 python/，剥掉它，让 bin/python3 直接在 dest 下
        members = t.getmembers()
        strip = "python/"
        for m in members:
            m.name = m.name[len(strip):] if m.name.startswith(strip) else m.name
        t.extractall(dest, members=[m for m in members if m.name])


def _ensure_win_pth(dest: str) -> None:
    """给 Windows embed 运行时补上便携布局必需的 sys.path。

    官方 embed 包只带 `python3XX.zip` + `.`；缺了 `..\\py-libs` 与
    `..\\..\\xlly-harness` 时，解释器能启动但 import 不到本项目
    （PORTABLE.md §7.1 记录过这个坑）。这里幂等追加，不动已有内容。
    """
    try:
        names = [n for n in os.listdir(dest)
                 if n.startswith("python3") and n.endswith("._pth")]
    except OSError:
        return
    need = ("..\\py-libs", "..\\..\\xlly-harness", "import site")
    for name in names:
        path = os.path.join(dest, name)
        try:
            with open(path, "r", encoding="utf-8") as f:
                lines = [ln.strip() for ln in f if ln.strip()]
        except OSError:
            continue
        missing = [ln for ln in need if ln not in lines]
        if not missing:
            continue
        with open(path, "a", encoding="utf-8", newline="\n") as f:
            f.write("\n# [2026-10-17] 便携布局补齐（fetch_runtime --win）\n")
            for ln in missing:
                f.write(ln + "\n")
        print("  [ok] 已补 %s：%s" % (name, ", ".join(missing)))


def fetch(key: str, force: bool = False) -> bool:
    spec = SOURCES.get(key)
    if not spec:
        print("  [!!] 未知平台 %s（可选：%s）" % (key, ", ".join(SOURCES)))
        return False
    dest = _dest(key)
    exe = os.path.join(dest, spec["exe"])
    if os.path.exists(exe) and not force:
        print("  [ok] %-14s 已存在，跳过（加 --force 重下）" % key)
        return True
    print("  [..] %-14s 下载中… %s" % (key, spec["note"]))
    try:
        data = _download(spec["url"])
    except Exception as e:
        print("  [!!] %-14s 下载失败：%s: %s" % (key, type(e).__name__, e))
        print("       手动下载地址：%s" % spec["url"])
        return False
    try:
        _extract(data, spec["kind"], dest)
    except Exception as e:
        print("  [!!] %-14s 解包失败：%s: %s" % (key, type(e).__name__, e))
        return False
    if not os.path.exists(exe):
        # Windows 的 zip 直接铺平；Linux 的包可能带一层 python/
        alt = os.path.join(dest, "python", spec["exe"])
        if os.path.exists(alt):
            exe = alt
    ok = os.path.exists(exe)
    print("  %s %-14s %s" % ("[ok]" if ok else "[!!]", key,
                             exe if ok else "解包后找不到 " + spec["exe"]))
    if ok and key == "win":
        _ensure_win_pth(dest)
    if ok and key != "win":
        try:
            os.chmod(exe, 0o755)
        except Exception:
            pass
    return ok


def check() -> None:
    print("运行时现状（%s）" % RUNTIME)
    if not os.path.isdir(RUNTIME):
        print("  （runtime/ 目录还不存在）")
        return
    for name in sorted(os.listdir(RUNTIME)):
        d = os.path.join(RUNTIME, name)
        if not os.path.isdir(d):
            continue
        size = 0
        for base, _dirs, files in os.walk(d):
            for f in files:
                try:
                    size += os.path.getsize(os.path.join(base, f))
                except OSError:
                    pass
        exe = ""
        for cand in ("python.exe", "python3", "bin/python3"):
            if os.path.exists(os.path.join(d, cand)):
                exe = cand
                break
        print("  %-10s %6.1f MB  解释器: %s"
              % (name, size / 1048576.0, exe or "缺失"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="三个平台都抓")
    ap.add_argument("--win", action="store_true")
    ap.add_argument("--linux", action="store_true")
    ap.add_argument("--mac", action="store_true", help="macOS 运行时")
    ap.add_argument("--check", action="store_true", help="只看现状")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()

    if a.check:
        check()
        return 0

    if a.all:
        keys = ["win", "linux-x86_64", "linux-aarch64",
                "macos-x86_64", "macos-arm64"]
    elif a.win:
        keys = ["win"]
    elif getattr(a, "mac", False):
        keys = ["macos-arm64"] if platform.machine().lower() in (
            "aarch64", "arm64") else ["macos-x86_64"]
    elif a.linux:
        keys = ["linux-x86_64"]
    else:
        keys = _host_keys()

    print("=" * 56)
    print("下载便携 Python %s 到 runtime/" % PY_VER)
    print("=" * 56)
    ok = 0
    for k in keys:
        if fetch(k, force=a.force):
            ok += 1
    print()
    print("完成 %d/%d" % (ok, len(keys)))
    print()
    check()
    print()
    print("launcher 会自动优先用 runtime/ 里的解释器，无需配置。")
    return 0 if ok == len(keys) else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""U 盘同步清单：扫描真实目录，产出可校验的清单 + 体积核算。

[2026-10-05 新增] 为什么需要它
============================
现有的两个同步机制各有问题：

1. `scripts/xlly_sync.py`（本机 -> Windows）
   · 默认模式用 `git status` 算改动清单 —— 但**本项目不是 git 仓库**，
     `git status` 失败返回空，于是清单退化成"只有 MUST_HAVE 那几个"，
     还会把目录名当文件（129 项里混进 `CMDS/`）。在非 git 环境下不可信。
   · `--zip --portable` 生成的包**只有 2 MB、不含 runtime/** ——
     拷到 U 盘上 `xlly.bat` 找不到 `..\\runtime\\winpython\\python.exe`，
     `data/config.toml` 也不在，"便携"名不副实。

2. `scripts/sync_project.sh`（手机 <-> U 盘）
   · 依赖 Termux 的 rsync 与 `/storage/XXXX-XXXX` 挂载点，只能在 Android 上跑。

本脚本**不替代**它们，只解决一个它们都没解决的问题：
**"这次要拷哪些文件、多大、怎么验证拷对了"** —— 直接扫真实目录出清单，
并生成可回读校验的 manifest。

用法
----
    python scripts/usb_manifest.py                  # 出清单 + 体积核算（不写文件）
    python scripts/usb_manifest.py --write          # 写清单到 .dsh-tmp/usb-manifest.*
    python scripts/usb_manifest.py --verify <路径>  # 校验某个副本是否与清单一致

退出码：0 正常；1 校验不一致或必需项缺失。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _detect_layout():
    """自动判断这是哪套布局，返回 (标签, 代码目录, 运行时目录, 数据目录)。

    [2026-10-05 新增] 为什么需要
    --------------------------
    原来这里写死 `PORTABLE_ROOT = dirname(ROOT)` + `xlly-harness/runtime/data`
    三段。那只在 **U 盘（便携布局）** 上成立。手机上真身是 `~/xlly-agent`，
    不在 `xlly-portable/` 里，跑这个脚本会报"目录不存在"。

    实测的两套布局：

        U 盘（便携）          手机（Termux 真身）
        ─────────────────     ─────────────────────────────
        xlly-portable/        ~/
          xlly-harness/         xlly-agent/            <- 代码
          runtime/              ~/.xlly_harness/       <- 数据
          data/                 （无 runtime，用 Termux 自带 python）

    可用环境变量显式覆盖：XLLY_CODE_DIR / XLLY_RUNTIME_DIR / XLLY_DATA_DIR
    """
    here = os.path.dirname(ROOT)                     # ROOT 的上一级
    home = os.path.expanduser("~")

    code = os.environ.get("XLLY_CODE_DIR", "")
    rt = os.environ.get("XLLY_RUNTIME_DIR", "")
    dt = os.environ.get("XLLY_DATA_DIR", "")
    if code:
        return ("自定义", code, rt, dt)

    # 便携布局：同级有 xlly-harness/ 与 runtime/
    cand = os.path.join(here, "xlly-harness")
    if os.path.isdir(cand) and os.path.isdir(os.path.join(here, "runtime")):
        return ("便携(U盘)", cand,
                os.path.join(here, "runtime"),
                os.path.join(here, "data"))

    # 手机真身布局：~/xlly-agent + ~/.xlly_harness
    # [2026-10-05 补] 也试**当前工作目录**：脚本常被拷到 .dsh-sync/ 之类
    # 的地方再执行，那时 `here` 是家目录，下面的候选都不成立，
    # 会误判成"未知"并把整个家目录当成代码目录（实测 31317 文件 / 2.7 GB）。
    bases = [here, os.getcwd()]
    for base in bases:
        for agent in ("xlly-agent", "xlly-harness"):
            c = os.path.join(base, agent)
            if os.path.isdir(os.path.join(c, "xlly_harness")):
                return ("手机(Termux)", c, "",
                        os.path.join(home, ".xlly_harness"))
    # 当前目录本身就是仓库根
    for base in bases:
        if os.path.isdir(os.path.join(base, "xlly_harness")):
            label = "手机(Termux)" if os.path.basename(base.rstrip("/")) in (
                "xlly-agent", "xlly-harness") else "仓库根"
            return (label, base, "", os.path.join(home, ".xlly_harness"))

    # 兜底：把 ROOT 自己当代码目录
    return ("未知", ROOT, rt, dt)


LAYOUT, CODE_DIR, RUNTIME_DIR, DATA_DIR = _detect_layout()
PORTABLE_ROOT = os.path.dirname(CODE_DIR)        # 兼容旧引用

# ── 要同步的块 ──────────────────────────────────────────────
# 顺序即重要性；每个是 (显示名, 绝对路径, 是否必需)
# 注意：手机布局下没有 runtime/（用 Termux 自带 python），所以那项非必需。
PARTS = [("code", CODE_DIR, True)]
if RUNTIME_DIR:
    PARTS.append(("runtime", RUNTIME_DIR, True))
if DATA_DIR:
    PARTS.append(("data", DATA_DIR, False))

# 永不拷（缓存/日志/备份/临时）
# 注意：`.selftest` 与 `tmp-*` 是测试临时目录（tests/_testpath.tmpdir() 会
# 建在仓库内），必须排除，否则每次跑完测试清单里就多几个垃圾文件。
SKIP_DIRS = {"__pycache__", ".git", ".selftest", ".wrap_backup",
             "node_modules", ".mypy_cache", ".pytest_cache", ".dsh-tmp",
             "archive", "backups", "_bak", "tmp"}
SKIP_EXT = {".pyc", ".pyo", ".log", ".tmp", ".zip", ".bak"}
# 文件名里带这些片段的也跳过（如 xlly.bat.bak-1004-180246）
SKIP_MARKERS = (".bak-", ".bak_", "~$", ".orig", "tmp-2026")

# 必须存在的项（缺一个就起不来）。按布局生成，标签 -> 相对该块根的路径。
_CODE_REQUIRED = [
    "xlly.bat", "xlly.sh", "run.py", "pyproject.toml",
    "xlly_harness/boot/bootstrap.py",
    "xlly_harness/cli/repl.py",
    "xlly_harness/cli/fcli.py",
    # [2026-10-20 命令面第一批] 子命令分发 + run/sessions；
    # 这两个缺了，盘上的 xlly 就只剩交互界面，脚本入口全失效。
    "xlly_harness/cli/entry.py",
    "xlly_harness/cli/run_cmd.py",
    # [2026-10-19 CLI 输出规范 v1] 渲染三件套：缺一个 CLI 就会退回旧路径/崩
    "xlly_harness/cli/ui_spec.py",
    "xlly_harness/cli/body_render.py",
    "xlly_harness/cli/code_block.py",
    "xlly_harness/cli/tool_render.py",
    "xlly_harness/cli/blocks_render.py",
    "xlly_harness/cli/live_render.py",
    "xlly_harness/cli/blocks_render.py",
    "xlly_harness/cli/widths.py",
    "xlly_harness/cli/lineedit.py",
    "xlly_harness/cli/completion.py",
    "xlly_harness/cli/history.py",
    "xlly_harness/cli/_win_compat.py",
]
# 这些只在便携(U盘)布局下要求 —— 手机用 Termux 自带 python，没有 winpython
_PORTABLE_ONLY = ["runtime/py-libs", "runtime/winpython/python.exe",
                  "data/config.toml"]


def part_prefix(label: str, path: str) -> str:
    """清单里某个块的前缀。

    便携布局下显示名沿用 `xlly-harness`（对外文档都这么叫）；
    其它布局用块名，避免 "code/" 这种无信息前缀。
    **构建与必需项检查必须用同一个**，否则会出现
    "清单里是 xlly-harness/xlly.bat、必需项写成 code/xlly.bat" 的错配。
    """
    if label == "code" and os.path.basename(path) == "xlly-harness":
        return "xlly-harness"
    return label


def _make_required():
    """必需项：只在**块名 -> 块根**的映射下取"确实存在"的那些。

    [2026-10-05 修] 原来先无条件加 "code/" 前缀再去掉前缀判存在，
    等于对根目录下不存在的路径判存在 -> 全部被判"缺"。
    现在先按真实路径判存在，存在了才带前缀纳入清单。
    """
    pre = part_prefix("code", CODE_DIR)
    out = []
    for r in _CODE_REQUIRED:
        if os.path.exists(os.path.join(CODE_DIR, r.replace("/", os.sep))):
            out.append(pre + "/" + r)
    if LAYOUT.startswith("便携"):
        out += _PORTABLE_ONLY
    return out


REQUIRED = _make_required()


def _skip(name: str, is_dir: bool) -> bool:
    if name in SKIP_DIRS:
        return True
    if any(m in name for m in SKIP_MARKERS):
        return True
    if not is_dir and os.path.splitext(name)[1].lower() in SKIP_EXT:
        return True
    return False


def scan(part_root: str, prefix: str = ""):
    """扫一块，返回 [(相对路径, 字节数)]。

    相对路径 = 块根下的路径（可选 prefix 前缀，用于给清单加块名）。
    以**各块自己的根**为基准，而不是写死的 PORTABLE_ROOT ——
    手机布局下代码在 ~/xlly-agent，跟 U 盘的 xlly-portable/ 没有共同父目录。
    """
    out = []
    for base, dirs, names in os.walk(part_root):
        dirs[:] = [d for d in dirs if not _skip(d, True)]
        for n in names:
            if _skip(n, False):
                continue
            full = os.path.join(base, n)
            try:
                sz = os.path.getsize(full)
            except OSError:
                continue
            rel = os.path.relpath(full, part_root).replace("\\", "/")
            if prefix:
                rel = prefix + "/" + rel
            out.append((rel, sz))
    return out


def build():
    items = []
    parts = []
    for label, path, required in PARTS:
        if not os.path.isdir(path):
            parts.append({"name": label, "path": path, "exists": False,
                          "files": 0, "bytes": 0})
            continue
        # 便携布局下显示名沿用 xlly-harness（对外文档都这么叫）；
        # 其它布局用目录基名，避免 "code/" 这种无信息的前缀。
        prefix = part_prefix(label, path)
        got = scan(path, prefix)
        items.extend(got)
        parts.append({"name": label, "path": path, "exists": True,
                      "files": len(got),
                      "bytes": sum(s for _, s in got)})
    items.sort()
    return items, parts


def check_runtime_abi():
    """检查 py-libs 里的 .pyd ABI 标签与便携 Python 版本是否匹配。

    这是**实测踩过的坑**：`pydantic_core` 只有
    `_pydantic_core.cp314-win_amd64.pyd`（CPython 3.14），
    而 runtime/winpython 是 3.12 -> `import fastapi` 直接失败，
    **服务端起不来**；而 CLI 能起来（它不依赖 fastapi）。
    所以"U 盘能跑吗"要分两档回答，这个检查必须做。

    实测（L: 盘现状）：
        cp312 × 8  = PIL 的扩展       -> 3.12 可用
        cp314 × 2  = pydantic_core + charset_normalizer
                    · charset_normalizer 有纯 Python 回退 -> 不致命
                    · pydantic_core **没有回退** -> fastapi/pydantic 全挂
    """
    report = {"pyd_tags": {}, "packages": {}, "winpython_dll": None,
              "verdict": "", "ok": None, "blockers": [], "skipped": False}
    if not RUNTIME_DIR:
        report["skipped"] = True
        report["verdict"] = "本布局无 runtime/（如手机用 Termux 自带 python），跳过 ABI 检查"
        return report
    libs = os.path.join(RUNTIME_DIR, "py-libs")
    if os.path.isdir(libs):
        for base, dirs, names in os.walk(libs):
            for n in names:
                if not (n.endswith(".pyd") and ".cp" in n):
                    continue
                try:
                    tag = n.split(".cp")[1].split("-")[0]
                except Exception:
                    continue
                report["pyd_tags"][tag] = report["pyd_tags"].get(tag, 0) + 1
                # 记下"是哪个包装的"，比只报标签更能定位问题
                pkg = os.path.basename(os.path.dirname(os.path.join(base, n)))
                report["packages"].setdefault(pkg, set()).add(tag)

    wp = os.path.join(RUNTIME_DIR, "winpython")
    py = os.path.join(wp, "python.exe")
    if os.path.exists(py):
        report["winpython"] = wp
        for n in os.listdir(wp):
            if n.startswith("python3") and n.endswith(".dll"):
                report["winpython_dll"] = n
                break

    # 便携 Python 的 ABI 号：python312.dll -> 312
    dll = report.get("winpython_dll") or ""
    want = dll[6:9] if dll.startswith("python") and len(dll) >= 9 else ""
    tags = set(report["pyd_tags"])
    if not tags:
        report["verdict"] = "未找到带 ABI 标签的 .pyd（依赖可能都是纯 Python）"
        report["ok"] = None
        return report
    if not want:
        report["verdict"] = "找不到便携 Python 的 DLL，无法判定（ABI: %s）" % sorted(tags)
        report["ok"] = None
        return report

    mismatch = sorted(t for t in tags if t != want)
    if not mismatch:
        report["verdict"] = "匹配：py-libs(%s) 与 %s 一致" % ("cp" + want, dll)
        report["ok"] = True
        return report

    # 有标签不一致：分清"致命"与"可回退"
    # 已知有纯 Python 回退、不影响启动的包
    FALLBACK_OK = {"charset_normalizer", "chardet"}
    for pkg, pkg_tags in sorted(report["packages"].items()):
        if any(t != want for t in pkg_tags) and pkg not in FALLBACK_OK:
            report["blockers"].append(pkg)
    report["verdict"] = ("便携 Python 是 cp%s，但 py-libs 里有 cp%s 的扩展"
                         % (want, ",".join(mismatch)))
    report["ok"] = not report["blockers"]
    if report["blockers"]:
        report["verdict"] += "；**致命**：%s 无纯 Python 回退" % report["blockers"]
    else:
        report["verdict"] += "（都带纯 Python 回退，不致命）"
    return report


def check_pylibs_coverage():
    """检查两个 py-libs 的**包覆盖**是否满足启动器的 PYTHONPATH。

    [2026-10-05 实测发现的真问题]
    `xlly.bat` / `xlly.sh` 把 PYTHONPATH 设成
        <root>\\xlly-harness;<root>\\runtime\\py-libs
    也就是**只用顶层那份 py-libs**。但实际存在**两份内容不同的** py-libs：

        顶层 runtime/py-libs        33 个包：requests / urllib3 / PIL / pypdf
                                    charset_normalizer / certifi …
        xlly-harness/runtime/py-libs 56 个包：fastapi / pydantic / pydantic_core
                                    uvicorn / starlette / anyio / yaml …

    **两份不重叠的关键包正好是服务端那一套** —— 所以：
        · CLI（repl / fcli）能起（只依赖标准库 + 少量纯 Python 包）
        · 服务端起不来（fastapi / pydantic / uvicorn 不在 PYTHONPATH 上）
    这不是 ABI 问题，是**文件没在正确位置**。修法见文档。
    """
    if not RUNTIME_DIR:
        return {"launcher_path": "", "extra_path": "", "packages_launcher": [],
                "packages_extra": [], "server_missing": [], "cli_missing": [],
                "skipped": True, "launcher_has_server": True}
    A = os.path.join(RUNTIME_DIR, "py-libs")
    B = os.path.join(ROOT, "runtime", "py-libs")
    out = {"launcher_path": A, "extra_path": B,
           "packages_launcher": [], "packages_extra": [],
           "server_missing": [], "cli_missing": [], "skipped": False,
           "launcher_has_server": True}

    def pkgs(p):
        if not os.path.isdir(p):
            return set()
        return {d for d in os.listdir(p)
                if os.path.isdir(os.path.join(p, d))
                and not d.endswith((".dist-info", ".data"))}

    a, b = pkgs(A), pkgs(B)
    out["packages_launcher"] = sorted(a)
    out["packages_extra"] = sorted(b)

    # 服务端必需（实测 import 链）
    SERVER = ["fastapi", "pydantic", "pydantic_core", "starlette",
              "uvicorn", "anyio", "click", "h11", "dotenv", "yaml"]
    # CLI 路径上真正需要的（尽量少，标准库优先）
    CLI_NEED = ["requests", "urllib3", "certifi", "PIL", "pypdf"]
    out["server_missing"] = [m for m in SERVER if m not in a]
    out["cli_missing"] = [m for m in CLI_NEED if m not in a]
    out["launcher_has_server"] = not out["server_missing"]
    return out


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="写清单文件到 .dsh-tmp/")
    ap.add_argument("--verify", default=None,
                    help="校验某个副本根目录是否与清单一致")
    ap.add_argument("--deep", action="store_true",
                    help="校验时算 sha256（慢，但能抓出内容不一致）")
    a = ap.parse_args()

    items, parts = build()
    total = sum(s for _, s in items)

    print("=" * 64)
    print("XLLY 同步清单")
    print("  布局      ：%s" % LAYOUT)
    print("  代码目录  ：%s" % CODE_DIR)
    print("  运行时目录：%s" % (RUNTIME_DIR or "（无，用系统 python）"))
    print("  数据目录  ：%s" % (DATA_DIR or "（无）"))
    print("  生成时间  ：%s" % time.strftime("%Y-%m-%d %H:%M:%S"))
    print("=" * 64)
    print()
    print("—— 要同步的块 ——")
    for p in parts:
        if p["exists"]:
            print("  %-14s %6d 文件  %9.1f MB" % (p["name"], p["files"],
                                                  p["bytes"] / 1048576))
        else:
            print("  %-14s **目录不存在**  %s" % (p["name"], p["path"]))
    print("  %-14s %6d 文件  %9.1f MB" % ("合计", len(items), total / 1048576))
    print()

    print("—— 必需项 ——")
    have = {p for p, _ in items}
    have_prefixes = set()
    for pth in have:
        seg = pth.split("/")
        for i in range(1, len(seg) + 1):
            have_prefixes.add("/".join(seg[:i]))
    missing = [r for r in REQUIRED
               if r not in have and r not in have_prefixes]
    for r in REQUIRED:
        ok = r in have or r in have_prefixes
        print("  %-46s %s" % (r, "[ok]" if ok else "[!!] 缺"))
    if not REQUIRED:
        print("  （本布局没有生成必需项清单）")
    print()

    print("—— 依赖覆盖自检（决定服务端能不能起）——")
    cov = check_pylibs_coverage()
    if cov.get("skipped"):
        print("  （本布局无 runtime/，跳过）")
    else:
        print("  启动器用的 py-libs：%s" % cov["launcher_path"])
        print("    %d 个包" % len(cov["packages_launcher"]))
        print("  xlly-harness 内的 py-libs：%s" % cov["extra_path"])
        print("    %d 个包" % len(cov["packages_extra"]))
    if cov["launcher_has_server"]:
        print("  [ok] 启动器路径上服务端依赖齐全")
    else:
        print("  [!!] 启动器的 PYTHONPATH 上**缺服务端依赖**：%s"
              % ", ".join(cov["server_missing"]))
        print("       后果：CLI 能起，**服务端 / Web 控制台起不来**。")
        print("       原因：这些包只在 xlly-harness/runtime/py-libs 里，")
        print("             而启动器只把顶层 runtime/py-libs 放进 PYTHONPATH。")
        print("       修法（任选，见 U盘同步文档）：")
        print("         a) 把缺的包拷进 runtime/py-libs（保持目录合并）")
        print("         b) 改启动器 PYTHONPATH 同时包含两份 py-libs")
    print()

    print("—— 运行时 ABI 自检 ——")
    abi = check_runtime_abi()
    if abi.get("skipped"):
        print("  %s" % abi["verdict"])
    else:
        # packages 里是 set，JSON 要转 list
        abi["packages"] = {k: sorted(v)
                           for k, v in abi.get("packages", {}).items()}
        print("  py-libs 的 .pyd ABI：%s" % (abi["pyd_tags"] or "无"))
        print("  便携 Python      ：%s" % (abi.get("winpython_dll") or "未找到"))
        for pkg, tags in sorted(abi["packages"].items()):
            print("    %-22s %s" % (pkg, tags))
        print("  结论             ：%s" % abi["verdict"])
        if abi["ok"] is False:
            print("  [!!] 有 ABI 不匹配且无回退的扩展 ——")
            print("       CLI 仍能起（不依赖 fastapi），但**服务端/Web 起不来**。")
            print("       修复二选一：")
            print("         a) 把 runtime/winpython 换成与 py-libs 同版本的解释器")
            print("         b) 重装 %s 的对应版本 wheel" % (abi["blockers"] or "?"))
            print("       目标机若有系统 Python（本机实测 3.14 + 现有 py-libs 可用），")
            print("       可直接用它，便携 Python 只是兜底。")
    print()

    if a.verify:
        print("—— 校验副本：%s ——" % a.verify)
        # 每个块的前缀映射到它自己的根（手机布局下 code=runtime=… 不存在
        # 共同的 PORTABLE_ROOT，所以按块分别定位）
        root_of = {}
        for label, path, _req in PARTS:
            root_of[part_prefix(label, path)] = path
        bad = []
        for rel, sz in items:
            seg = rel.split("/", 1)
            pre, sub = (seg[0], seg[1]) if len(seg) > 1 else (seg[0], "")
            src_root = root_of.get(pre)
            if src_root is None:
                continue
            src = os.path.join(src_root, sub.replace("/", os.sep))
            dst = os.path.join(a.verify, rel.replace("/", os.sep))
            if not os.path.exists(dst):
                bad.append(("缺", rel))
                continue
            if os.path.getsize(dst) != sz:
                bad.append(("大小不符", rel))
                continue
            if a.deep and os.path.exists(src):
                if sha256(dst) != sha256(src):
                    bad.append(("内容不符", rel))
        if bad:
            print("  不一致 %d 项（最多显示 20）：" % len(bad))
            for kind, rel in bad[:20]:
                print("    [%s] %s" % (kind, rel))
        else:
            print("  [ok] %d 个文件全部一致" % len(items))
        print()

    if a.write:
        outdir = os.path.join(PORTABLE_ROOT, ".dsh-tmp")
        try:
            os.makedirs(outdir, exist_ok=True)
        except OSError:
            import tempfile
            outdir = tempfile.gettempdir()
        stamp = time.strftime("%Y%m%d-%H%M%S")
        man = {
            "generated": time.strftime("%Y-%m-%d %H:%M:%S"),
            "layout": LAYOUT,
            "code_dir": CODE_DIR,
            "runtime_dir": RUNTIME_DIR,
            "data_dir": DATA_DIR,
            "total_files": len(items),
            "total_bytes": total,
            "parts": parts,
            "runtime_abi": abi,
            "required_missing": missing,
            "files": [{"p": p, "size": s} for p, s in items],
        }
        jp = os.path.join(outdir, "usb-manifest-%s.json" % stamp)
        with open(jp, "w", encoding="utf-8") as f:
            json.dump(man, f, ensure_ascii=False, indent=1)
        tp = os.path.join(outdir, "usb-manifest-%s.txt" % stamp)
        with open(tp, "w", encoding="utf-8", newline="\n") as f:
            for p, s in items:
                f.write("%s\t%d\n" % (p, s))
        print("—— 已写清单 ——")
        print("  %s" % jp)
        print("  %s" % tp)
        print()

    print("—— 下一步（当前布局：%s）——" % LAYOUT)
    if LAYOUT.startswith("便携"):
        print("  1) 整目录拷贝（三块一起，保持 xlly-portable/ 这层嵌套）：")
        print("       xlly-portable/xlly-harness/   程序")
        print("       xlly-portable/runtime/        便携运行时（py-libs + winpython）")
        print("       xlly-portable/data/           配置 + 会话")
        print("     **启动器靠 %~dp0..\\runtime 与 ..\\data 找路径，这一层不能少。**")
        print("  2) 拷完校验：")
        print("       python scripts/usb_manifest.py --verify <U盘>/xlly-portable --deep")
        print("  3) 到目标机先自检：")
        print("       python -c \"import xlly_harness.cli.repl\"")
    else:
        print("  手机/自定义布局：本脚本只出清单与体检，不负责搬运。")
        print("  搬运方式见 docs/handoff/手机同步记录.md 第 6 节：")
        print("    · 手机挂载了 U 盘  -> bash scripts/sync_project.sh --pull")
        print("    · 手机没挂 U 盘    -> 电脑端 adb 推送（base64 + stdin 管道）")
        print("    · 只想让两份代码一致 ->")
        print("        cp -a ~/xlly-agent/xlly_harness/. \\")
        print("              ~/xlly-portable/xlly-harness/xlly_harness/")
        print("  自检：")
        print("    python3 -m compileall -q xlly_harness && echo compile-ok")
    if missing:
        print()
        print("[!!] 有必需项缺失，先补齐再拷。")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

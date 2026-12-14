#!/usr/bin/env python3
"""组装 Windows CLI 绿色版：dist_win/ + dist/xlly-win-cli-*.zip。

用法：
  python scripts/build_win_package.py            # 完整包（运行时 + 常用依赖）
  python scripts/build_win_package.py --no-net   # 运行时已在盘上时用
  python scripts/build_win_package.py --thin     # 只带源码，不带 runtime/

产物布局与 C:\\xlly\\xlly-portable 完全一致，因此启动器、._pth、
launchers\\xlly.cmd 的相对路径都不用改：

  dist_win/
    runtime/winpython/   嵌入式 Python 3.12（._pth 已指向 ..\\py-libs 与 ..\\..\\xlly-harness）
    runtime/py-libs/     常用可选依赖（Office / YAML / websockets / Pillow 等）
    runtime/tmp/         临时目录
    xlly-harness/        程序主体 + 启动脚本
    launchers/xlly.cmd   官方快速启动（默认 cli，无菜单）
    启动-CLI-Windows.bat 双击即进 CLI（发行包专用）
    启动-Windows.bat     Windows 统一入口（参数 cli 即进 CLI）
    data/                干净的数据目录（不含密钥/会话/历史）
    xlly.md              项目规则
    README-CLI.txt       启动与验收说明
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import package_rules as _pkg                    # noqa: E402  打包排除口径唯一来源

HARNESS = Path(__file__).resolve().parent.parent
PROJECT = HARNESS.parent
DIST = PROJECT / "dist_win"
ZIP_DIR = PROJECT / "dist"

SKIP_NAMES = {
    "__pycache__", ".git", ".svn", ".mypy_cache", ".pytest_cache",
    ".ruff_cache", ".selftest", ".wrap_backup", "_bak", "bugscan",
    "runtime", "node_modules", "mode_jobs", "data",
}
# [2026-11-08 修·未跟踪备份进包] 原来只有 ".bak-"/".bak_"，裸 ``.py.bak`` 漏网
# （`scripts/test_budget_pct.py.bak` 实测进过 0.45.2 的 dist_win）。补 ".bak" 与
# 根仓 scripts/build.py 的 SKIP_SUFFIX 对齐；新增非跟踪来源须在 UNTRACKED_ALLOW 登记。
SKIP_SUFFIX = (".pyc", ".pyo", ".log", ".tmp", ".swp", ".swo", ".bak")
SKIP_CONTAINS = (".bak-", ".bak_", ".orig", ".conflict-", ".egg-info")
# [2026-11-01 修·发布包卫生] 测试跑完会在 tests/ 下留临时目录（`_tmp_hit_geo/` 等，
# 里面有空的 secrets.toml 模板）。它们不属于发行物，打进 zip 既脏又有误导风险；
# 这里按前缀剔掉，并明确不放任何 secrets.toml（密钥永不进包）。
SKIP_PREFIX = ("_tmp_", "cascade-", "digest-", "rule-", "port-multi-",
               "xlly_bom", "rules-emptycwd")
SKIP_NAMES = SKIP_NAMES | {"secrets.toml"}

HARNESS_DIRS = ("xlly_harness", "boot", "entry",
                "scripts", "tests", "ops", "assets", "demos", "examples",
                "docs")
HARNESS_FILES = (
    "xlly.bat", "xlly_tui.bat", "xlly_deps.bat", "run_tests.bat",
    "run_server.py", "run.py", "pyproject.toml", "requirements.txt",
    "HANDOFF.md",
)
ROOT_FILES = ("xlly.md", "启动-Windows.bat")
ROOT_DIRS = ("launchers",)


def _say(msg: str) -> None:
    print("  " + msg)


def _ignore(_dir: str, names: list[str]) -> list[str]:
    out = []
    for name in names:
        if name in SKIP_NAMES:
            out.append(name)
        elif os.path.basename(_dir) == "docs" and name in _pkg.GENERATED_DOC_DIRS:
            # [2026-11-08 修·发行包自指] docs/evidence 记录的是构建与验收本身，
            # 属仓库内审计证据，不进发行物 —— 否则「改了包内证据文档就得重打包」，
            # 这个循环永远不会停。
            # [2026-11-08 修·评测报告进包] docs/eval 是 tests/eval_pn.py 每次 QUICK
            # 都会重写的生成物；「物理移出」不具持久性（跑一次测试又长回来），
            # 只能在打包链按目录剔除。口径与根仓 scripts/build.py、xlly_pack.stage()
            # 共用 scripts/package_rules.GENERATED_DOC_DIRS，新增同类目录只改那一处。
            out.append(name)
        elif name.endswith(SKIP_SUFFIX):
            out.append(name)
        elif any(part in name for part in SKIP_CONTAINS):
            out.append(name)
        elif name.startswith(SKIP_PREFIX):
            out.append(name)
        elif name.startswith("tmp-") and _dir.endswith("scripts"):
            out.append(name)
    return out


def _copy_tree(src: Path, dst: Path) -> int:
    if not src.is_dir():
        _say("[!!] 缺少目录：%s" % src)
        return 0
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=_ignore)
    return sum(len(files) for _b, _d, files in os.walk(dst))


def _copy_file(src: Path, dst: Path) -> bool:
    if not src.is_file():
        _say("[!!] 缺少文件：%s" % src)
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return True


#: 包内**按设计**不受 Git 跟踪的条目（其余非跟踪文件一律判失败）。
#: 这份白名单本身就是判据：新增非跟踪来源必须显式登记，否则构建直接判红。
UNTRACKED_ALLOW = (
    ("runtime/", "内嵌 Python 运行时与 py-libs（体积大，本就不入库）"),
    ("data/", "干净数据目录模板（构建期生成）"),
    ("README-CLI.txt", "构建期生成的启动说明"),
    ("启动-CLI-Windows.bat", "构建期生成的 CLI 启动器"),
)


def _untracked_allowed(rel: str) -> bool:
    for prefix, _why in UNTRACKED_ALLOW:
        if prefix.endswith("/"):
            if rel.startswith(prefix):
                return True
        elif rel == prefix:
            return True
    return False


def _audit_untracked() -> bool:
    """包内非跟踪文件硬判据：白名单外必须为 0，并把计数打进构建输出。

    为什么 Windows 包不做「只从 `git ls-files` 拷」：这个包按定义含
    `runtime/winpython`（嵌入式解释器）与 `runtime/py-libs`，它们本来就不入库；
    改成清单驱动会打不出「解压即用」的包。因此这里退一步做**事后硬判据**：
    既不放松（未跟踪文件仍可能进包，所以必须数出来），也不假装
    （每次构建都打印总数/跟踪数/白名单数/白名单外清单，判红即拒绝出包）。
    """
    inner = set(_pkg.tracked_files(str(HARNESS)))
    outer = set(_pkg.tracked_files(str(PROJECT)))
    total = tracked = allowed = 0
    bad = []
    for base, _dirs, files in os.walk(DIST):
        for name in sorted(files):
            full = Path(base) / name
            rel = full.relative_to(DIST).as_posix()
            total += 1
            if rel.startswith("xlly-harness/"):
                sub = rel[len("xlly-harness/"):]
                if sub in inner:
                    tracked += 1
                    continue
                # 发行说明由 docs/releases/ 复制到包根，目标路径与源路径不同名
                if sub.startswith("RELEASE-") and ("docs/releases/" + sub) in inner:
                    tracked += 1
                    continue
            elif rel in outer:
                tracked += 1
                continue
            if _untracked_allowed(rel):
                allowed += 1
                continue
            bad.append(rel)
    line = ("包内文件 %d；跟踪 %d；白名单非跟踪 %d；白名单外非跟踪 %d"
            % (total, tracked, allowed, len(bad)))
    print(("  [ok] " if not bad else "  [!!] ") + line)
    for rel in bad[:20]:
        print("       - 白名单外非跟踪：" + rel)
    if len(bad) > 20:
        print("       ...（共 %d 条）" % len(bad))
    return not bad


def _version() -> str:
    init = HARNESS / "xlly_harness" / "__init__.py"
    try:
        text = init.read_text(encoding="utf-8")
        m = re.search(r'__version__\s*=\s*["\']([^"\']+)', text)
        if m:
            return m.group(1)
    except OSError:
        pass
    return "unknown"


def _fetch_runtime(no_net: bool) -> bool:
    exe = PROJECT / "runtime" / "winpython" / "python.exe"
    if exe.exists():
        _say("[ok] 复用 runtime/winpython")
        return True
    if no_net:
        _say("[!!] 没有 runtime/winpython，且指定了 --no-net")
        return False
    _say("[..] 调用 fetch_runtime.py --win 下载运行时…")
    r = subprocess.run([sys.executable,
                        str(HARNESS / "scripts" / "fetch_runtime.py"),
                        "--win"], cwd=str(HARNESS))
    ok = r.returncode == 0 and exe.exists()
    _say(("[ok] " if ok else "[!!] ") + "运行时下载" + ("完成" if ok else "失败"))
    return ok


def _copy_runtime(thin: bool, no_net: bool) -> bool:
    if thin:
        _say("[ok] --thin：跳过 runtime/")
        return True
    if not _fetch_runtime(no_net):
        return False
    src = PROJECT / "runtime" / "winpython"
    dst = DIST / "runtime" / "winpython"
    n = _copy_tree(src, dst)
    _say("[ok] runtime/winpython -> %d 个文件" % n)
    libs = PROJECT / "runtime" / "py-libs"
    if libs.is_dir():
        n = _copy_tree(libs, DIST / "runtime" / "py-libs")
        _say("[ok] runtime/py-libs -> %d 个文件" % n)
    else:
        _say("[!!] 没有 runtime/py-libs（CLI 核心仍可用，Office/YAML 等可选能力缺席）")
    (DIST / "runtime" / "tmp").mkdir(parents=True, exist_ok=True)
    return True


def _copy_harness() -> None:
    for name in HARNESS_DIRS:
        n = _copy_tree(HARNESS / name, DIST / "xlly-harness" / name)
        if n:
            _say("[ok] xlly-harness/%s -> %d 个文件" % (name, n))
    for name in HARNESS_FILES:
        if _copy_file(HARNESS / name, DIST / "xlly-harness" / name):
            _say("[ok] xlly-harness/%s" % name)
    # [2026-10-18 修] 发行说明按版本号命名，别把它硬编码进 HARNESS_FILES ——
    # 0.30.0 -> 0.31.0 那次就漏了：包里躺的是 0.30.0 的说明，版本却是 0.31.0。
    for rel in sorted((HARNESS / "docs" / "releases").glob("RELEASE-*.md")):
        if _copy_file(rel, DIST / "xlly-harness" / rel.name):
            _say("[ok] xlly-harness/%s" % rel.name)


def _copy_entries() -> None:
    for name in ROOT_FILES:
        if _copy_file(PROJECT / name, DIST / name):
            _say("[ok] %s" % name)
    for name in ROOT_DIRS:
        n = _copy_tree(PROJECT / name, DIST / name)
        if n:
            _say("[ok] %s/ -> %d 个文件" % (name, n))
    web = DIST / "launchers" / "xlly-web.cmd"
    if web.exists():
        web.unlink()


def _sanitize_config(text: str) -> str:
    out = []
    for line in text.splitlines():
        if re.match(r"\s*(api_key|token)\s*=", line):
            key = line.split("=", 1)[0].rstrip()
            out.append(key + ' = ""')
        else:
            out.append(line)
    return "\n".join(out).rstrip() + "\n"


def _seed_data() -> None:
    src = PROJECT / "data" / "config.toml"
    dst_dir = DIST / "data"
    dst_dir.mkdir(parents=True, exist_ok=True)
    if src.is_file():
        raw = src.read_text(encoding="utf-8")
        (dst_dir / "config.toml").write_text(_sanitize_config(raw),
                                             encoding="utf-8")
        _say("[ok] data/config.toml（密钥与 [agents] token 已清空）")
    else:
        (dst_dir / "config.toml").write_text(
            '[openai]\nbase_url = "https://api.deepseek.com/v1"\n'
            'model = "DeepSeek-V4.1-Flash"\n', encoding="utf-8")
        _say("[!!] 源盘没有 data/config.toml，已写入最小模板")
    (dst_dir / "README-KEYS.txt").write_text(
        "这个目录是为发行包准备的干净数据目录。\n"
        "\n"
        "故意不包含：secrets.toml（API Key）、会话、历史、记忆、日志。\n"
        "第一次启动后，在 CLI 里执行 /setup 填 Key；或者把原盘\n"
        "data\\secrets.toml 手工复制到本目录（只复制这一个文件）。\n"
        "\n"
        "config.toml 里的 api_key / [agents] token 已清空，不会把\n"
        "原机器的密钥带出去。\n",
        encoding="utf-8-sig", newline="\r\n")
    (dst_dir / ".keep").write_text("", encoding="utf-8")


def _cli_launcher() -> None:
    body = (
        "@echo off\r\n"
        "title XLLY CLI\r\n"
        "cd /d \"%~dp0\"\r\n"
        "call \"%~dp0launchers\\xlly.cmd\" %*\r\n"
        "exit /b %ERRORLEVEL%\r\n"
    )
    (DIST / "启动-CLI-Windows.bat").write_bytes(body.encode("gbk"))
    _say("[ok] 启动-CLI-Windows.bat（双击即 CLI）")


def _readme(version: str) -> None:
    text = (
        "XLLY Windows CLI 绿色版 %s\n"
        "==============================\n"
        "\n"
        "启动（三选一，都只进 CLI，不打开浏览器）：\n"
        "  1) 双击 启动-CLI-Windows.bat\n"
        "  2) 双击 launchers\\xlly.cmd\n"
        "  3) 在本目录打开 cmd，执行：启动-Windows.bat cli\n"
        "\n"
        "第一次用：\n"
        "  /setup      配置 API Key（只写本目录 data\\，不碰系统家目录）\n"
        "  /doctor     体检（模型/目录/连接）\n"
        "  /audit      只读自检（16 项基线）\n"
        "  /exit       退出\n"
        "\n"
        "说明：\n"
        "  - 自带 runtime\\winpython，目标机不用装 Python。\n"
        "  - 自带 runtime\\py-libs，Office/YAML/websockets/Pillow 等常用能力可用。\n"
        "  - 这是 CLI 发行包，不含 xlly-saas 网页控制台与 Go 网关。\n"
        "  - data\\ 是干净目录：不含密钥、会话、历史、记忆；不会写 %%USERPROFILE%%\\.xlly_harness。\n"
        "  - 要带走原机器的 Key：只复制原盘 data\\secrets.toml 到本包 data\\。\n"
        "\n"
        "验收：\n"
        "  启动后应看到 XLLY v%s 横幅，然后依次执行 /audit、/exit。\n"
        "  /audit 应显示「全部在基线内」；工具数首次为 60 个核心工具，\n"
        "  按需解锁后为 117 个（/unlock all 可一次解锁）。\n"
        "  未配 Key / 没装 adb 时 /doctor 会如实报失败（模型出口、跨设备就绪、\n"
        "  备份目录、成本页）；这些是环境项，不是启动失败。\n"
        "\n"
        "版本：%s    构建：%s\n"
    ) % (version, version, version,
         _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    (DIST / "README-CLI.txt").write_text(text, encoding="utf-8-sig",
                                         newline="\r\n")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _zip(version: str) -> Path:
    ZIP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M")
    out = ZIP_DIR / ("xlly-win-cli-%s-%s.zip" % (version, stamp))
    top = "xlly-win-cli-%s" % version
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for base, dirs, files in os.walk(DIST):
            dirs.sort()
            for name in sorted(files):
                full = Path(base) / name
                rel = full.relative_to(DIST).as_posix()
                z.write(full, top + "/" + rel)
    expect = sum(len(files) for _b, _d, files in os.walk(DIST))
    with zipfile.ZipFile(out) as z:
        names = z.namelist()
    if len(names) != expect:
        raise RuntimeError("zip 文件数不对：%d != %d" % (len(names), expect))
    if not any(n.endswith("/runtime/winpython/python.exe") for n in names):
        raise RuntimeError("zip 里缺 runtime/winpython/python.exe")
    digest = _sha256(out)
    (out.with_suffix(out.suffix + ".sha256")).write_text(
        "%s  %s\n" % (digest, out.name), encoding="ascii")
    _say("[ok] %s（%d 个文件）" % (out, len(names)))
    _say("[ok] SHA256 %s" % digest)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-net", action="store_true")
    ap.add_argument("--thin", action="store_true")
    ap.add_argument("--no-zip", action="store_true")
    a = ap.parse_args()

    version = _version()
    print("=" * 60)
    print("组装 XLLY Windows CLI 绿色版 %s" % version)
    print("=" * 60)

    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True, exist_ok=True)

    if not _copy_runtime(a.thin, a.no_net):
        return 1
    _copy_harness()
    _copy_entries()
    _cli_launcher()
    _seed_data()
    _readme(version)

    if not _audit_untracked():
        print("  [!!] 包内出现白名单外的非跟踪文件，拒绝出包（见上列清单）")
        return 1

    if not a.no_zip:
        _zip(version)
    print("完成：%s" % DIST)
    return 0


if __name__ == "__main__":
    sys.exit(main())

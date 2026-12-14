#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""xlly-harness/scripts/check_version.py — 版本单一源校验（harness 本地门禁）。

pyproject.toml 是**唯一事实源**；本脚本校验 harness 内所有"版本位"与它一致：
  1. pyproject.toml                  version
  2. xlly_harness/__init__.py        __version__
  3. xlly_harness/cli/tui_app.py     VERSION（字面量或 `__version__` 派生）
  4. xlly_harness/cli/tui_state.py   VERSION（同上）
  5. xlly_harness/cli/tui_native2.py banner render(version=__version__)
     （允许两种形态：包版本派生 `__version__`，或显式字面量；派生形态
       必须真从包导入 `__version__`，否则视为硬编码伪装）
  6. xlly_harness/tools/files.py     _BAK_TAG
  7. xlly_harness/tools/manifest.json version
  8. README.md 引用的 RELEASE-<ver>.md 必须存在（docs/releases/）
  9. docs/evidence/<ver>/README.md 必须存在
退出码 0 = 全部一致；非 0 = 列出漂移点（不改文件）。

注：根仓 scripts/check_version.py 校验的是根层文档（README/CI/SECURITY/interfaces/
QUALITY），其代码位探针已与本脚本对齐（同样覆盖 tui_state / manifest）。
本脚本是 harness 内的校验入口，与 tests/version_consistency_test.py 互补，
可直接 `python scripts/check_version.py` 跑。

用法：python scripts/check_version.py [--root <harness根，默认脚本上级>]
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path


def _root_from_argv() -> Path:
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--root", default=None)
    ns, _ = ap.parse_known_args()
    if ns.root:
        return Path(ns.root).resolve()
    return Path(__file__).resolve().parent.parent


def _pyproject_version(root: Path) -> str:
    p = root / "pyproject.toml"
    text = p.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"^version\s*=\s*[\"']([^\"']+)[\"']", text, re.M)
    if not m:
        raise SystemExit(f"[!!] {p} 里找不到 version 字段")
    return m.group(1).strip()


def check(root: Path) -> list[str]:
    problems = []
    ver = _pyproject_version(root)

    def probe(rel: str, pat: str, label: str):
        p = root / rel
        if not p.is_file():
            problems.append(f"[!!] {rel} 不存在，无法校验 {label}")
            return
        text = p.read_text(encoding="utf-8", errors="replace")
        m = re.search(pat, text, flags=re.M)
        if not m:
            problems.append(f"[!!] {rel} 找不到 {label}（模式 {pat}）")
            return
        got = m.group(1).strip()
        if got != ver:
            problems.append(
                f"[!!] {rel} 的 {label} = {got} != {ver}（pyproject 唯一源）")

    # —— 6 个代码版本位（4 字面量 + tui_app/tui_state 两处派生）——
    def probe_version(rel: str, label: str):
        """VERSION 位：接受字面量或 `__version__` 派生；派生必须真导入。"""
        p = root / rel
        if not p.is_file():
            problems.append(f"[!!] {rel} 不存在，无法校验 {label}")
            return
        text = p.read_text(encoding="utf-8", errors="replace")
        m = re.search(
            r"^VERSION\s*=\s*(?:[\"']([^\"']+)[\"']|(__version__))\s*$",
            text, flags=re.M)
        if not m:
            problems.append(f"[!!] {rel} 找不到 {label}（VERSION=字面量 或 =__version__）")
            return
        if m.group(2) == "__version__":
            if not re.search(r"^from\s+\.\.\s+import\s+__version__\s*$", text, flags=re.M):
                problems.append(
                    f"[!!] {rel} 的 {label} 用 __version__，但没有 "
                    "`from .. import __version__`（假派生）")
        elif m.group(1).strip() != ver:
            problems.append(
                f"[!!] {rel} 的 {label} = {m.group(1).strip()} != {ver}（pyproject 唯一源）")

    probe("xlly_harness/__init__.py",
          r"__version__\s*=\s*[\"']([^\"']+)[\"']", "__version__")
    probe_version("xlly_harness/cli/tui_app.py", "VERSION (tui_app)")
    probe_version("xlly_harness/cli/tui_state.py", "VERSION (tui_state)")
    # banner 方案 B：优先接受 `version=__version__`（派生），并额外断言该文件
    # 确实从包导入 `__version__`——否则「派生」只是把字面量换了个名字。
    _banner = root / "xlly_harness/cli/tui_native2.py"
    if not _banner.is_file():
        problems.append("[!!] xlly_harness/cli/tui_native2.py 不存在，无法校验 banner 版本")
    else:
        _bt = _banner.read_text(encoding="utf-8", errors="replace")
        _bm = re.search(
            r"render\(version\s*=\s*(?:[\"']([^\"']+)[\"']|(__version__))\)",
            _bt, flags=re.M)
        if not _bm:
            problems.append(
                "[!!] xlly_harness/cli/tui_native2.py 找不到 banner 版本"
                "（render(version=...)，模式 version=\"x\" | version=__version__）")
        elif _bm.group(2) == "__version__":
            if not re.search(r"^from\s+\.\.\s+import\s+__version__", _bt, flags=re.M):
                problems.append(
                    "[!!] xlly_harness/cli/tui_native2.py 的 banner 用 __version__，"
                    "但没有 `from .. import __version__`（假派生）")
        elif _bm.group(1).strip() != ver:
            problems.append(
                f"[!!] xlly_harness/cli/tui_native2.py 的 banner 版本 = "
                f"{_bm.group(1).strip()} != {ver}（pyproject 唯一源）")
    probe("xlly_harness/tools/files.py",
          r"_BAK_TAG\s*=\s*[\"']([^\"']+)[\"']", "_BAK_TAG")
    probe("xlly_harness/tools/manifest.json",
          r"\"version\"\s*:\s*\"([^\"]+)\"", "manifest version")

    # —— README 引用的发布说明必须存在，且应引用当前版本 ——
    readme = root / "README.md"
    if readme.is_file():
        text = readme.read_text(encoding="utf-8", errors="replace")
        refs = re.findall(r"RELEASE-([0-9]+\.[0-9]+\.[0-9]+)\.md", text)
        for v in refs:
            rel = f"RELEASE-{v}.md"
            if not (root / "docs" / "releases" / rel).is_file():
                problems.append(f"[!!] README 引用的 {rel} 不存在（docs/releases/）")
        if ver not in refs:
            problems.append(f"[!!] README 未引用当前版本 RELEASE-{ver}.md")
    else:
        problems.append("[!!] README.md 不存在，跳过发布说明链接校验")

    # —— 证据文档必须存在 ——
    ev = root / "docs" / "evidence" / ver / "README.md"
    if not ev.is_file():
        problems.append(f"[!!] 证据文档缺失：docs/evidence/{ver}/README.md")

    return problems


def main() -> int:
    root = _root_from_argv()
    print(f"[*] 校验 harness 根：{root}（pyproject 唯一源）")
    problems = check(root)
    if not problems:
        print("[ok] 全部版本位一致（4 字面量位 + 3 派生位 + 发布说明 + 证据文档）")
        return 0
    for line in problems:
        print(line)
    print(f"[!!] 共 {len(problems)} 处漂移 —— 先对齐再发布")
    return 1


if __name__ == "__main__":
    sys.exit(main())

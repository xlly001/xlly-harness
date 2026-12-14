#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成本会话的改动清单（供手机端同步校验）。

输出：文件列表 + 大小 + sha256 前 12 位，可直接逐条核对。
用法：python scripts/session_changes.py [--since "2026-10-05 16:00"] [--write]
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORTABLE = os.path.dirname(ROOT)

# 本会话（2026-10-05 下午起）实际改动的文件 —— 明确列出，不用时间戳扫，
# 因为时间戳会把别人的改动也算进来（data/、xlly-saas/ 的构建产物等）。
CHANGED = [
    # ── 第一~二轮：P0-1 项目规则 + P0-2 连接层收敛 ──
    "xlly-harness/xlly_harness/agent/project_rules.py",
    "xlly-harness/xlly_harness/agent/prompt.py",
    "xlly-harness/xlly_harness/agent/context.py",
    "xlly-harness/xlly_harness/agent/loop.py",
    "xlly-harness/xlly_harness/cli/session.py",
    "xlly-harness/xlly_harness/cli/repl.py",
    "xlly-harness/xlly_harness/cli/rich.py",
    "xlly-harness/xlly_harness/cli/turn_render.py",
    "xlly-harness/xlly_harness/cli/wui/renderer.py",
    "docs/templates/AGENTS.md.template",
    # ── 第三轮：事件覆盖收敛 ──
    "xlly-harness/xlly_harness/cli/fcli.py",
    "xlly-harness/xlly_harness/cli/wui/entry.py",
    "xlly-harness/xlly_harness/cli/tui_native2.py",
    # ── 第四~六轮：补全 / 历史 / 行内编辑 ──
    "xlly-harness/xlly_harness/cli/completion.py",
    "xlly-harness/xlly_harness/cli/history.py",
    "xlly-harness/xlly_harness/cli/lineedit.py",
    "xlly-harness/xlly_harness/cli/footer.py",
    "xlly-harness/xlly_harness/cli/slash_commands.py",
    "xlly-harness/xlly_harness/cli/wui/input_win.py",
    # ── 第七轮：U 盘清单工具 ──
    "xlly-harness/scripts/usb_manifest.py",
    "xlly-harness/scripts/session_changes.py",
    # ── 版本 / 测试入口 ──
    "xlly-harness/xlly_harness/__init__.py",
    "xlly-harness/pyproject.toml",
    "xlly-harness/run_tests.sh",
    # ── 新增测试 ──
    "xlly-harness/tests/project_rules_test.py",
    "xlly-harness/tests/event_coverage_test.py",
    "xlly-harness/tests/completion_test.py",
    "xlly-harness/tests/lineedit_test.py",
    "xlly-harness/tests/lineedit_shared_test.py",
    "xlly-harness/tests/cli_history_test.py",
    "xlly-harness/tests/search_test.py",
    # ── 文档 ──
    "docs/handoff/HANDOFF-V0.27.1.md",
    "docs/handoff/P0-2-CLI-收敛分析.md",
    "docs/handoff/U盘同步文档.md",
    "docs/handoff/手机同步指令.md",
]

# 手机端必须验证这几件事（缺一个就是没同步全）
SMOKE = [
    ("xlly_harness.cli.completion", "命令补全引擎"),
    ("xlly_harness.cli.lineedit", "行内编辑纯函数"),
    ("xlly_harness.cli.history", "跨会话历史"),
    ("xlly_harness.cli.session", "连接层"),
    ("xlly_harness.agent.project_rules", "项目规则（AGENTS.md）"),
    ("xlly_harness.cli.fcli", "固定底栏 CLI"),
]


def sha(p: str) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()[:12]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()

    rows = []
    missing = []
    for rel in CHANGED:
        full = os.path.join(PORTABLE, rel.replace("/", os.sep))
        if not os.path.exists(full):
            missing.append(rel)
            continue
        rows.append((rel, os.path.getsize(full), sha(full)))

    print("=" * 70)
    print("XLLY 本会话改动清单")
    print("  生成时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"))
    print("=" * 70)
    print()
    print("%-58s %9s  %s" % ("文件", "字节", "sha256[:12]"))
    print("-" * 70)
    tot = 0
    for rel, sz, h in rows:
        tot += sz
        print("%-58s %9d  %s" % (rel, sz, h))
    print("-" * 70)
    print("%-58s %9d" % ("合计 %d 个文件" % len(rows), tot))
    print()
    if missing:
        print("[!!] 清单里这些文件不存在（可能是路径写错或未创建）：")
        for m in missing:
            print("     %s" % m)
        print()

    print("—— 手机端导入自检（同步后必须全过）——")
    for mod, desc in SMOKE:
        print("  python -c \"import %s\"    # %s" % (mod, desc))
    print()

    if a.write:
        outdir = os.path.join(PORTABLE, ".dsh-tmp")
        os.makedirs(outdir, exist_ok=True)
        p = os.path.join(outdir, "session-changes-%s.txt"
                         % time.strftime("%Y%m%d-%H%M%S"))
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            for rel, sz, h in rows:
                f.write("%s\t%d\t%s\n" % (rel, sz, h))
        print("已写：%s" % p)

    # 版本号也报一下，手机端好对
    try:
        vp = os.path.join(ROOT, "xlly_harness", "__init__.py")
        for ln in open(vp, encoding="utf-8"):
            if "__version__" in ln:
                print("当前版本：%s" % ln.strip())
                break
    except Exception:
        pass

    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())

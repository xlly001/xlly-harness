#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""[P4.5/T7] 单一清单自洽：`tests/run_quick.py` 的 QUICK/FULL 是唯一事实源。

背景（9.0 计划 P4.5）：此前 `run_quick.check_drift()` 在「`run_tests.sh` 已委托
`run_quick.py`」的模式下**恒返回空**，属于空转的漂移检查——两边清单合成一份后
确实没有"两份互相漂移"可言，但"这份清单自身是否自洽"从未被机器校验。

本测试钉住四件事：
  1. 清单自身合法：每项 `(脚本名, 是否透传)`、脚本名以 `.py` 结尾；
  2. 无重名、无跨组重复（同一脚本在 QUICK 与 FULL 各登记一次会跑两遍）；
  3. 入口委托：`run_tests.sh` 必须 `exec ... tests/run_quick.py`，
     否则又会出现第二份清单；
  4. 声明即存在：清单里的每个脚本都真实存在于 `tests/`。

用法：`python tests/manifest_test.py`（退出码 0 = 全过）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT))

import run_quick as RQ  # noqa: E402
import _testpath  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


def check_list(name, cond, items, fmt=str, sample=5):
    """清单型判定：总数永远进日志；判红全量输出（原来 `[:5]` 会把第 6 条藏掉）。"""
    if not _testpath.emit_list(name, cond, items, fmt, sample):
        FAILS.append(name)


def main():
    print("[*] 单一清单自洽（QUICK %d + FULL %d）"
          % (len(RQ.QUICK), len(RQ.FULL)))

    problems = RQ.manifest_problems()
    check_list("清单自洽（重名/跨组/非法项/入口委托）", not problems, problems)

    missing = RQ.check_scripts_exist()
    check_list("清单声明的脚本都存在", not missing, missing)

    # [R136.65] 存在 ≠ 有实现：文件在但判定点为 0 的空壳必须判红。
    counts = RQ.case_counts()
    empty = sorted(n for n, c in counts.items() if c <= 0)
    check_list("清单声明的脚本可解析且用例数 > 0", not empty, empty)
    total = sum(c for c in counts.values() if c > 0)
    print("[*] 判定点合计 %d（最少 %d，最多 %d）"
          % (total, min(counts.values()), max(counts.values())))

    names = [n for n, _ in list(RQ.QUICK) + list(RQ.FULL)]
    dup = sorted({n for n in names if names.count(n) > 1})
    check_list("无重名（含跨组）", not dup, dup)

    try:
        sh_text = (ROOT / "run_tests.sh").read_text(
            encoding="utf-8", errors="replace")
        delegated = "run_quick.py" in sh_text
    except OSError as e:
        delegated = False
        sh_text = str(e)
    check("run_tests.sh 委托 run_quick.py（单一清单）", delegated, sh_text[:80])

    check("每组至少有 1 个套件", bool(RQ.QUICK) and bool(RQ.FULL),
          "QUICK=%d FULL=%d" % (len(RQ.QUICK), len(RQ.FULL)))

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("单一清单自洽测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

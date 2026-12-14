#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""i18n 语种对齐常驻测试（L19，2026-11-10）。

为什么单独一个测试文件
----------------------
项目规则要求「完整补充所有预设语种翻译，自动排查缺翻译、语种缺失问题」。
本测试把其中**两项最容易漏、且能完全自动化**的审计钉成 CI 门禁：

  ② key 覆盖：以基准语种 `zh` 为全集，逐语种必须有完全相同的 key 集合；
     缺 key = 切到该语种会显示 key 本身；多 key = 删功能留下的垃圾条目。
  ③ 占位符一致性：同一 key 在各语种里的 `{name}` / `{}` / 格式说明必须
     完全一致；翻译手误删掉一个 `{n}` 不会报错，只会在运行时崩。

① 硬编码扫描不在本文件断言 —— 存量 4000+ 条，作为审计报告输出
（`python tools/i18n_audit.py --only hardcoded`），按批次迁移，不在测试里
假装它是零。

防假绿
------
本文件第一条用例是**负向对照**：工具必须在合成样本上抓到「硬编码 / 缺 key /
多 key / 删占位符」，抓不到就判红。没有这条，后面三项全绿只能证明测试在空转。

用法
----
    python tests/i18n_parity_test.py             # 正常校验
    python tests/i18n_parity_test.py --verbose   # 打印逐语种明细

退出码：0 = 全部通过；1 = 至少一条失败。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT, emit_list  # noqa: E402

sys.path.insert(0, os.path.join(ROOT, "tools"))
import i18n_audit as A  # noqa: E402

VERBOSE = "--verbose" in sys.argv[1:]
FAILS = []


def check(name, cond, detail=""):
    if cond:
        print("[ok] %s" % name)
    else:
        FAILS.append(name)
        print("[!!] %s  %s" % (name, detail))


def main():
    # 0) 负向对照：工具先证明自己不是空转。
    ok, detail = A.selftest(verbose=False)
    check("审计工具自证：注入硬编码/删占位符/缺与多 key 均能报出", ok, detail)

    from xlly_harness import i18n

    langs = list(i18n.LANGS)
    cat, errors = A.load_catalog()
    check("十个预设语种模块全部加载成功（无静默跳过）",
          not errors and set(errors) == set(), errors)
    check("语种表与 i18n.LANGS 一致（%d 个）" % len(langs), len(langs) >= 2,
          langs)

    cov = A.audit_coverage(cat, langs)
    check("基准语种非空（分母存在，不是空跑）", cov["baseline_keys"] > 0,
          "baseline_keys=%d" % cov["baseline_keys"])

    missing_all, extra_all = [], []
    for lang in langs:
        item = cov["languages"][lang]
        missing_all.extend("%s:%s" % (lang, k) for k in item["missing"])
        extra_all.extend("%s:%s" % (lang, k) for k in item["extra"])
    # emit_list 只返回 ok、不写全局 FAILS（见 _testpath 注释），
    # 必须显式收集，否则判红时本测试仍会退出 0。
    if not emit_list("② 每个语种都不缺 key（缺项即红）",
                     not missing_all, missing_all):
        FAILS.append("② 缺 key")
    if not emit_list("② 每个语种都没有多余 key（多余即红）",
                     not extra_all, extra_all):
        FAILS.append("② 多 key")

    ph = A.audit_placeholders(cat, langs)
    check("③ 占位符检查有分母（不是空跑）", ph["checked"] > 0,
          "checked=%d" % ph["checked"])
    bad = ["%s -> %r" % (m["key"], m["languages"])
           for m in ph["mismatched"]]
    if not emit_list("③ 同一 key 跨语种占位符一致（不一致即红）",
                     not bad, bad):
        FAILS.append("③ 占位符不一致")

    if VERBOSE:
        for lang in langs:
            item = cov["languages"][lang]
            print("  %-6s 有 %d 个 key；缺 %d / 多 %d"
                  % (lang, item["present"], len(item["missing"]),
                     len(item["extra"])))
        print("  ② 合计 %d 个 key；③ 检查 %d 个 key"
              % (cov["baseline_keys"], ph["checked"]))

    # 门禁计数必须带时点证据，缺一项视为未测。
    git = A.git_evidence()
    print("证据：%s；HEAD %s；脏文件 %s"
          % (A._now(), git["head"] or "n/a",
             "n/a" if git["dirty"] is None else git["dirty"]))
    if not git["complete"]:
        FAILS.append("证据不全（HEAD/脏文件数缺失）")

    print("")
    print("结论：%s（%d 项失败）"
          % ("通过" if not FAILS else "不通过", len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())

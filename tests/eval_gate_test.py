# -*- coding: utf-8 -*-
"""评测回归门禁（2026-11-03）：把两套离线指标当硬门槛挂进 QUICK。

为什么需要：`xlly eval all` 只是"能看"，看的人不一定每轮都看。这里把
**当前应达成的质量下限**写成断言，任何检索/阈值改动让指标变差，全量快组当场红：

  · 主动闸门：6 条夹具必须全过、误放行/误拦截必须为 0（改阈值改坏了立刻暴露）；
  · 记忆检索：期望条目必须全召回（recall=1.0）、hit@k=100%、precision >= 0.85
    （0.9 上下是当前基线，多带 1 个近邻属正常 top-k 行为）。

阈值刻意留一点余量（precision 0.85 vs 实测 0.9），避免排序微调就误报；
但它比"没有人看"强得多。纯离线、约 0.1s。
"""
import os
import sys
import tempfile
import time

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-egate-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.eval import all as EV  # noqa: E402

FAILS = []

#: 质量下限（改这些数字 = 明确降低验收标准，评审时一眼能看见）
GATE = {
    "proactive_pass_rate": 100.0,
    "proactive_misallow": 0,
    "proactive_misblock": 0,
    "memory_recall": 1.0,
    "memory_precision_min": 0.90,
    "memory_hit_rate": 100.0,
    "memory_hit_at_1_rate": 100.0,
    "memory_mrr": 1.0,
    "memory_queries_min": 13,
    # [2026-11-03 压缩线] 补回后事实保留率必须 100%，5/5 夹具通过
    "compact_after_retention": 100.0,
    "compact_pass_rate": 100.0,
    "compact_fixtures_min": 5,
    "seconds_max": 20.0,
}


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def main():
    print("[*] 评测回归门禁（离线）")
    tmp = tempfile.mkdtemp(prefix="xlly-egate-root-")
    old = config.ROOT_DIR
    config.ROOT_DIR = tmp
    try:
        t0 = time.time()
        rep = EV.run_all()
        used = time.time() - t0
        check("总耗时 < 门槛", used < GATE["seconds_max"], used)
        check("报告 kind=eval_all", rep.get("kind") == "eval_all", rep.get("kind"))
        s = rep.get("summary") or {}
        check("有主动/记忆两套 summary",
              "proactive" in rep and "memory" in rep, list(rep))

        ps = (rep.get("proactive") or {}).get("summary") or {}
        check("主动闸门 pass_rate=100",
              float(ps.get("pass_rate") or 0) == GATE["proactive_pass_rate"], ps)
        check("主动闸门 误放行=0",
              int(ps.get("misallow") or 0) == GATE["proactive_misallow"], ps)
        check("主动闸门 误拦截=0",
              int(ps.get("misblock") or 0) == GATE["proactive_misblock"], ps)
        check("主动闸门 夹具 >= 6", int(ps.get("total") or 0) >= 6, ps)

        ms = (rep.get("memory") or {}).get("summary") or {}
        check("记忆 recall=1.0",
              float(ms.get("macro_recall") or 0) == GATE["memory_recall"], ms)
        check("记忆 hit@k=100",
              float(ms.get("hit_rate") or 0) == GATE["memory_hit_rate"], ms)
        check("记忆 hit@1=100（正确项必须排第一）",
              float(ms.get("hit_at_1_rate") or 0) == GATE["memory_hit_at_1_rate"],
              ms)
        check("记忆 MRR=1.0（排名质量）",
              float(ms.get("mrr") or 0) == GATE["memory_mrr"], ms)
        check("记忆 precision >= 门槛",
              float(ms.get("macro_precision") or 0)
              >= GATE["memory_precision_min"], ms)
        check("记忆查询数 >= 门槛",
              int(ms.get("queries") or 0) >= GATE["memory_queries_min"], ms)
        check("实测精度高于门槛（留余量不误报）",
              float(ms.get("macro_precision") or 0) > GATE["memory_precision_min"],
              ms)
        check("无 miss", not (ms.get("misses") or []), ms.get("misses"))
        # [2026-11-03 压缩线] 补回后事实保留率必须满、5/5 夹具通过
        cs = (rep.get("compact") or {}).get("summary") or {}
        check("压缩事实补回后保留率=100",
              float(cs.get("after_retention") or 0)
              == GATE["compact_after_retention"], cs)
        check("压缩夹具全过",
              float(cs.get("pass_rate") or 0) == GATE["compact_pass_rate"], cs)
        check("压缩夹具数 >= 门槛",
              int(cs.get("fixtures") or 0) >= GATE["compact_fixtures_min"], cs)
        check("压缩补回确实发生过（残缺夹具被补）",
              int(cs.get("compensated_total") or 0) >= 1, cs)
        # 报告扁平 summary 与三套一致
        check("扁平 summary 与三套一致",
              s.get("proactive_pass_rate") == ps.get("pass_rate")
              and s.get("memory_recall") == ms.get("macro_recall")
              and s.get("compact_after_retention") == cs.get("after_retention"), s)
    finally:
        config.ROOT_DIR = old
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("评测回归门禁通过（指标未退步）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

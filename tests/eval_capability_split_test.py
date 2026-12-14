# -*- coding: utf-8 -*-
"""能力组 / 环境组拆分与反刷分回归测试（R136.86）。

跑法（在 `xlly-harness` 根目录）：
    python tests/eval_capability_split_test.py

只测纯函数与基线文件，不跑评测、不起进程、不写 XLLY_DATA。
"""
from __future__ import annotations

import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from evals import split as S  # noqa: E402

BASELINE = os.path.join(ROOT, "evals", "baseline", "capability_baseline.json")
FAIL = []
TOTAL = [0]


def check(name, cond, detail=""):
    TOTAL[0] += 1
    print("[%s] %s%s" % ("OK" if cond else "!!", name,
                        ("" if cond else " :: %s" % detail)))
    if not cond:
        FAIL.append(name)


def main():
    cases = S.load_cases()
    split = S.split_cases(cases)
    cap, env = split[S.CAPABILITY], split[S.ENVIRONMENT]

    # 1) 拆分完整性：不重不漏，总数不变
    ids = [str(c.get("id")) for c in cases]
    check("用例总数 >= 60 且 id 唯一",
          len(cases) >= 60 and len(set(ids)) == len(ids),
          "total=%d uniq=%d" % (len(cases), len(set(ids))))
    check("两组之和等于全集", len(cap) + len(env) == len(cases),
          "cap=%d env=%d all=%d" % (len(cap), len(env), len(cases)))
    check("两组无交集",
          not (set(str(c.get("id")) for c in cap)
               & set(str(c.get("id")) for c in env)))

    # 2) 分组判据：能力组不碰白名单外工具；环境组至少碰一个
    cap_bad = [(c.get("id"), t) for c in cap for t in S.case_tools(c)
               if t not in S.CORE_TOOLS]
    check("能力组只使用能力面工具", not cap_bad, str(cap_bad[:5]))
    env_nongate = [c.get("id") for c in env
                   if all(t in S.CORE_TOOLS for t in S.case_tools(c))]
    check("环境组都含白名单外/登记敏感工具", not env_nongate,
          str(env_nongate[:5]))

    # 3) search_files（R136.59 漏登样本）必须落在环境组
    sf_cases = [c for c in cases if "search_files" in S.case_tools(c)]
    check("search_files 用例全部归环境组",
          sf_cases and all(S.classify_case(c)[0] == S.ENVIRONMENT
                           for c in sf_cases),
          "n=%d" % len(sf_cases))

    # 4) 刷分空间：只改登记能翻转的用例必须全部落在环境组
    impact = S.registration_impact(cases)
    check("登记翻转全部落在环境组",
          impact["flipped_by_group"][S.CAPABILITY] == 0,
          str(impact["flipped_by_group"]))
    check("登记翻转数量等于 search_files 用例数",
          len(impact["flipped_case_ids"]) == len(sf_cases),
          "%d vs %d" % (len(impact["flipped_case_ids"]), len(sf_cases)))
    check("刷分空间按百分点可计算",
          0 < impact["score_pull_pp"] < 100,
          str(impact["score_pull_pp"]))

    # 5) 反例（纯函数版）：只改登记，能力组分数不变，环境组会变
    ok_all = {str(c.get("id")): True for c in cases}
    base_reg = set(S.CORE_TOOLS)
    full_reg = set(S.CORE_TOOLS | S.GATE_SENSITIVE_TOOLS)
    p_base = S.predicted_under(cases, ok_all, base_reg)
    p_full = S.predicted_under(cases, ok_all, full_reg)
    check("反例：只改登记时能力组分数相同",
          p_base[S.CAPABILITY]["rate"] == p_full[S.CAPABILITY]["rate"],
          "%s vs %s" % (p_base[S.CAPABILITY]["rate"],
                        p_full[S.CAPABILITY]["rate"]))
    check("反例：只改登记时环境组分数会变",
          p_base[S.ENVIRONMENT]["rate"] < p_full[S.ENVIRONMENT]["rate"],
          "%s vs %s" % (p_base[S.ENVIRONMENT]["rate"],
                        p_full[S.ENVIRONMENT]["rate"]))
    check("基础登记下面向能力组的预测满分",
          p_base[S.CAPABILITY]["rate"] == 100.0,
          str(p_base[S.CAPABILITY]))

    # 6) 基线快照与退步判定
    snap = S.snapshot_from_results(cases, [
        {"id": str(c.get("id")), "ok": True} for c in cases])
    check("快照只含能力组用例",
          set(snap["cases"]) == set(str(c.get("id")) for c in cap))
    check("全通过快照能力组 100%",
          snap["capability_rate"] == 100.0, str(snap["capability_rate"]))
    check("与自身比较不红", S.compare_snapshot(snap, snap)["red"] is False)
    one = sorted(snap["cases"])[0]
    worse = {"cases": dict(snap["cases"])}
    worse["cases"][one] = False
    v = S.compare_snapshot(snap, worse)
    check("单项通过->失败判红", v["red"] and v["regressions"] == [one], str(v))
    less = {"cases": {k: v2 for k, v2 in snap["cases"].items() if k != one}}
    v2 = S.compare_snapshot(snap, less)
    check("删基线用例判红", v2["red"] and v2["missing"] == [one], str(v2))
    more = {"cases": dict(snap["cases"])}
    more["cases"]["__new__"] = True
    check("新增用例不算退步",
          S.compare_snapshot(snap, more)["red"] is False)

    # 7) 已提交基线存在且未被删用例
    base = S.load_json(BASELINE)
    check("能力基线文件存在", bool(base), BASELINE)
    if base:
        cur_cap_ids = set(str(c.get("id")) for c in cap)
        missing = [cid for cid in (base.get("cases") or {})
                   if cid not in cur_cap_ids]
        check("基线里的能力用例一个都没删", not missing, str(missing[:5]))
        check("基线自身声称的通过数与明细一致",
              base.get("capability_passed")
              == sum(1 for v in (base.get("cases") or {}).values() if v))

    # 8) 原子写 JSON 往返
    tmpd = tempfile.mkdtemp(prefix="xlly-split-test-")
    try:
        p = os.path.join(tmpd, "x.json")
        S.atomic_write_json(p, {"a": 1, "中文": "值"})
        check("原子写/读往返", S.load_json(p) == {"a": 1, "中文": "值"})
    finally:
        try:
            import shutil
            shutil.rmtree(tmpd, ignore_errors=True)
        except Exception:
            pass

    print("\n=== %d checks, %d failed ===" % (TOTAL[0], len(FAIL)))
    if FAIL:
        print("FAILED:", ", ".join(FAIL))
        return 1
    print("ALL OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())

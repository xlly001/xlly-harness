# -*- coding: utf-8 -*-
"""评测集拆分：能力组 / 环境组（R136.86）。

为什么要拆
----------
R136.59 实测：只把 `search_files` 补进 `READONLY_TOOLS`（纯登记改动、零能力代码），
离线评测就从 83.33%（50/60）涨到 95.0%（57/60）。原因是未登记工具在
`safety.permission.decide()` 里被强制 `confirm`，无头评测等满 120s 判红——
分数涨的是「闸门认识了这个名字」，不是「agent 变强了」。

所以本模块把评测集按**用例用到的工具**拆成两组，分别报分：

  能力组（capability）  只用**能力面工具**（见 `CORE_TOOLS`）的用例。
                        这组不依赖批不批、登不登记，代表「agent 会不会做」。
  环境组（environment）至少用一个**登记敏感工具**（见 `GATE_SENSITIVE_TOOLS`，
                        以及任何不在 `CORE_TOOLS` 里的新工具）的用例。
                        这组的成败可以被「改登记 / 改审批」直接拉动。

冻结规则（关键）
----------------
分组用的是**冻结白名单**，不是「当前注册表」。因此：

* 把 `search_files` 补登记，只影响环境组用例的分数，**不可能**让能力组涨分
  （能力组里没有任何一个用例调用它）。
* 新增用例若用到白名单外的工具，默认落入环境组（保守优先），不会被误算进能力分。

基线快照
--------
`snapshot_from_results()` 只记录能力组每个用例的 through/fail；
`compare_snapshot()` 的判定是「能力组**单项**由通过变失败 -> 红；持平允许」。
删除基线里已有的能力组用例同样判红（防止靠删用例把分数做好看）。

纯标准库；不导入任何第三方包；本模块不跑评测、不起进程。
"""
from __future__ import annotations

import json
import os
import tempfile
import time

SCHEMA = 1
CAPABILITY = "capability"
ENVIRONMENT = "environment"
GROUPS = (CAPABILITY, ENVIRONMENT)
GROUP_LABELS = {CAPABILITY: "能力组", ENVIRONMENT: "环境组"}

#: 能力面工具白名单（冻结）。
#:
#: 入选判据：用例只靠这些工具就能完成，且它们在 R136.59 的刷分窗口内
#: **始终**是显式登记的（`classifier.TOOL_RISK` 或 `READONLY_TOOLS`）——
#: 也就是说，把窗口里漏登的工具补上，不会改变这些用例的裁决结果。
#:
#: 注意：这里刻意不按「前缀/名字像只读」推断，只认这份可 review 的名单；
#: 出现在用例里但不在名单中的工具一律进环境组。
CORE_TOOLS = frozenset({
    "write_file",
    "read_file",
    "edit_file",
    "list_dir",
    "run_shell",
    "classify_intent",
    "emit_plan",
})

#: 已知会在窗口内被「补登记」直接翻转的登记敏感工具（仅作文档与断言用）。
#: `search_files` 是 R136.59 的唯一实测样本：漏登记 -> critical -> 等确认 -> 超时。
GATE_SENSITIVE_TOOLS = frozenset({"search_files"})


def case_tools(case):
    """用例声明的工具名序列（保序去重交给调用方决定）。"""
    return [str((t or {}).get("name") or "")
            for t in (case.get("tool_calls") or [])]


def classify_case(case):
    """返回 (group, reasons)。分组只看用例用到的工具，不看当前注册表。"""
    tools = case_tools(case)
    sensitive = []
    for t in tools:
        if t in GATE_SENSITIVE_TOOLS or t not in CORE_TOOLS:
            if t not in sensitive:
                sensitive.append(t)
    if sensitive:
        return ENVIRONMENT, [
            "登记敏感工具：%s（不在能力面白名单，或属于已知漏登样本）"
            % "、".join(sensitive)
        ]
    return CAPABILITY, [
        "仅使用能力面工具：%s" % "、".join(sorted(set(tools)))
    ]


def split_cases(cases):
    """把用例拆成 {capability: [...], environment: [...]}，保持原顺序。"""
    out = {CAPABILITY: [], ENVIRONMENT: []}
    for c in cases:
        g, _reasons = classify_case(c)
        out[g].append(c)
    return out


def split_manifest(cases):
    """逐用例给出分组与理由（供报告/审计展开）。"""
    rows = {}
    for c in cases:
        g, reasons = classify_case(c)
        rows[str(c.get("id"))] = {
            "group": g,
            "tools": case_tools(c),
            "reasons": reasons,
        }
    return rows


def score_cases(results):
    """一组用例结果的计数：{"total","passed","rate"}。"""
    total = len(results)
    passed = sum(1 for r in results if r.get("ok"))
    rate = round(100.0 * passed / total, 2) if total else 0.0
    return {"total": total, "passed": passed, "rate": rate}


def group_scores(cases, results):
    """按冻结分组算两组分数。results 为含 id/ok 的逐例结果。"""
    ok_by_id = {str(r.get("id")): bool(r.get("ok")) for r in results}
    buckets = {CAPABILITY: [], ENVIRONMENT: []}
    for c in cases:
        g, _ = classify_case(c)
        buckets[g].append({"id": str(c.get("id")),
                           "ok": ok_by_id.get(str(c.get("id")), False)})
    return {g: score_cases(buckets[g]) for g in GROUPS}


def _gated(case, registered):
    """该用例在给定显式登记集合下，是否会被「未登记 -> confirm」闸门拦住。"""
    reg = set(registered or ())
    return any(t not in reg for t in case_tools(case))


def registration_impact(cases, baseline_registered=None,
                        current_registered=None):
    """量出「只改登记」能拉动多少分（纯函数，不跑评测）。

    baseline_registered 默认取能力面白名单（即窗口前的显式登记面，不含
    search_files）；current_registered 默认在它之上补回 GATE_SENSITIVE_TOOLS。
    返回被翻转的用例、按组分布、以及占总用例的比例（百分点）。
    """
    cur = set(current_registered if current_registered is not None
              else (CORE_TOOLS | GATE_SENSITIVE_TOOLS))
    base = set(baseline_registered if baseline_registered is not None
               else CORE_TOOLS)
    flipped = []
    by_group = {CAPABILITY: 0, ENVIRONMENT: 0}
    for c in cases:
        g, _ = classify_case(c)
        before_gated = _gated(c, base)
        after_gated = _gated(c, cur)
        if before_gated and not after_gated:
            flipped.append(str(c.get("id")))
            by_group[g] += 1
    total = len(cases)
    return {
        "total_cases": total,
        "baseline_registered": sorted(base),
        "current_registered": sorted(cur),
        "flipped_case_ids": flipped,
        "flipped_by_group": by_group,
        "score_pull_pp": round(100.0 * len(flipped) / total, 2) if total else 0.0,
    }


def predicted_under(cases, current_ok, registered):
    """按**指定**登记面预测两组分数（门禁拦住 -> 失败）。"""
    reg = set(registered or ())
    out = {}
    for g in GROUPS:
        rows = []
        for c in cases:
            cg, _ = classify_case(c)
            if cg != g:
                continue
            ok = bool(current_ok.get(str(c.get("id")), False))
            if _gated(c, reg):
                ok = False
            rows.append({"id": str(c.get("id")), "ok": ok})
        out[g] = score_cases(rows)
    return out


def snapshot_from_results(cases, results, meta=None):
    """只截取能力组的逐例通过状态，生成基线快照。"""
    ok_by_id = {str(r.get("id")): bool(r.get("ok")) for r in results}
    rows = {}
    for c in cases:
        g, _ = classify_case(c)
        if g == CAPABILITY:
            rows[str(c.get("id"))] = ok_by_id.get(str(c.get("id")), False)
    passed = sum(1 for v in rows.values() if v)
    total = len(rows)
    snap = {
        "schema": SCHEMA,
        "kind": "capability-baseline",
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "capability_total": total,
        "capability_passed": passed,
        "capability_rate": round(100.0 * passed / total, 2) if total else 0.0,
        "cases": rows,
    }
    if meta:
        snap.update(meta)
    return snap


def compare_snapshot(baseline, current):
    """能力组退步判定：单项「通过 -> 失败」或基线用例缺失 -> 红；持平允许。"""
    b = dict((baseline or {}).get("cases") or {})
    c = dict((current or {}).get("cases") or {})
    regressions = sorted([cid for cid, ok in b.items()
                          if ok and not c.get(cid, False)])
    missing = sorted([cid for cid in b if cid not in c])
    added = sorted([cid for cid in c if cid not in b])
    red = bool(regressions or missing)
    return {
        "ok": not red,
        "red": red,
        "regressions": regressions,
        "missing": missing,
        "added": added,
        "baseline_rate": float((baseline or {}).get("capability_rate") or 0.0),
        "current_rate": float((current or {}).get("capability_rate") or 0.0),
        "reason": ("capability-regressed" if red else "ok"),
    }


def load_cases(path=None):
    """读取评测用例（默认 `evals/cases/cases.json`）。"""
    p = path or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "cases", "cases.json")
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)["cases"]


def load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except Exception:
        return None


def atomic_write_json(path, payload):
    """原子写 JSON（临时文件 + fsync + os.replace），失败原样抛出。"""
    d = os.path.dirname(os.path.abspath(path))
    if d:
        os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".split-", suffix=".json", dir=d or None)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        raise
    return path

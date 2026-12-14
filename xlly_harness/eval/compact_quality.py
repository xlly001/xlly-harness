# -*- coding: utf-8 -*-
"""压缩事实保留的**固定夹具评测**（2026-11-03 评测驱动·压缩线）。

为什么：`compact_guard` 已有机制（抽事实→比对→补回），但"机制对不对"靠单测；
这里给它一组**摘要变体**，量化「补回前/后事实保留率」，防止守卫静默失效。

夹具（纯离线、确定性）：
  1. 完整摘要：所有路径/异常都在 → 补回前 100%，不触发补回；
  2. 漏路径、漏异常：补回前 <100% → 补回后必须 100%，补回数 >= 1；
  3. 空摘要：补回前 0% → 补回后 100%（全部事实补回）；
  4. 无事实：消息里没有可校验事实 → 保留率 100%，不补回。
"""
from __future__ import annotations

from ..agent import compact_guard as G

MSGS_A = [
    {"role": "user", "content": "修 xlly_harness/agent/loop.py，不要动 tests"},
    {"role": "assistant", "content": "报 ValueError，根因在 agent/context.py"},
    {"role": "tool", "content": "TimeoutError: 超时"},
]
MSGS_NO_FACTS = [
    {"role": "user", "content": "继续"},
    {"role": "assistant", "content": "好，下一步做总结"},
]

FIXTURES = [
    {"id": "complete", "msgs": MSGS_A,
     "summary": "改了 xlly_harness/agent/loop.py；ValueError 已修复；"
                "agent/context.py 预算修正；TimeoutError 忽略",
     "must_compensate": False},
    {"id": "missing_path", "msgs": MSGS_A,
     "summary": "改了一个文件；ValueError 已修复；TimeoutError 忽略",
     "must_compensate": True},
    {"id": "missing_error", "msgs": MSGS_A,
     "summary": "改了 xlly_harness/agent/loop.py 与 agent/context.py；测试通过",
     "must_compensate": True},
    {"id": "empty_summary", "msgs": MSGS_A, "summary": "",
     "must_compensate": True},
    {"id": "no_facts", "msgs": MSGS_NO_FACTS, "summary": "继续做总结",
     "must_compensate": False},
]


def _retention(kept, total):
    return round(100.0 * kept / total, 1) if total else 100.0


def run():
    """跑压缩夹具，返回 {records, summary}（确定性）。"""
    records = []
    for fx in FIXTURES:
        facts = G.extract_facts(fx["msgs"])
        total = len(facts)
        v0 = G.verify(fx["summary"], facts)
        text, n = G.compensate(fx["summary"], v0["lost"])
        v1 = G.verify(text, facts)
        before = _retention(len(v0["kept"]), total)
        after = _retention(len(v1["kept"]), total)
        ok = (after == 100.0
              and (n >= 1) == bool(fx.get("must_compensate") or
                                   (total and len(v0["lost"])))
              and (n == 0 if not v0["lost"] else n >= 1))
        records.append({
            "id": fx["id"],
            "facts": total,
            "before_retention": before,
            "after_retention": after,
            "compensated": int(n),
            "must_compensate": bool(fx.get("must_compensate")),
            "ok": bool(ok),
            "kept_before": [f["text"] for f in v0["kept"]],
            "lost_before": [f["text"] for f in v0["lost"]],
        })
    n = len(records)
    facts_total = sum(r["facts"] for r in records)
    return {
        "kind": "compact_quality",
        "fixtures": n,
        "records": records,
        "summary": {
            "fixtures": n,
            "facts": facts_total,
            "before_retention": round(
                sum(r["before_retention"] for r in records) / n, 1) if n else 0.0,
            "after_retention": round(
                sum(r["after_retention"] for r in records) / n, 1) if n else 0.0,
            "compensated_total": sum(r["compensated"] for r in records),
            "passed": sum(1 for r in records if r["ok"]),
            "pass_rate": round(
                100.0 * sum(1 for r in records if r["ok"]) / n, 1) if n else 0.0,
        },
    }

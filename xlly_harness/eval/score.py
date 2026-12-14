# -*- coding: utf-8 -*-
"""汇总、落盘、两份报告 diff。

报告是**回归对比**用的，不是排名：每个数字都要能回答「这次改动比上次
好还是差」，所以固定包含质量分、通过率、平均 token、平均步数、用时。
"""

from __future__ import annotations

import json
import os
from copy import deepcopy

SCHEMA = "xlly.eval/1"


def compose_case_record(case, result, verdict, max_output_chars=2000) -> dict:
    """把「跑出来的」和「判出来的」合成报告里的一条记录。"""
    output = str(result.get("output") or "")
    cap = max(200, int(max_output_chars or 2000))
    return {
        "id": case["id"],
        "category": case.get("category") or "",
        "task": case["task"],
        "passed": bool(verdict.get("passed")),
        "quality": float(verdict.get("quality") or 0.0),
        "status": result.get("status") or "",
        "tokens": int(result.get("tokens") or 0),
        "steps": int(result.get("steps") or 0),
        "tools": int(result.get("tools") or 0),
        "elapsed_ms": int(result.get("elapsed_ms") or 0),
        "expect_hits": verdict.get("expect_hits") or [],
        "forbidden_hits": verdict.get("forbidden_hits") or [],
        "llm": verdict.get("llm"),
        "errors": list(result.get("errors") or []),
        "output_chars": len(output),
        "output": output[:cap] + ("…[截断]" if len(output) > cap else ""),
    }


def summarize(records) -> dict:
    """总量口径：通过率 / 平均质量 / 平均 token / 平均步数 / 分类小计。"""
    records = list(records or [])
    n = len(records)
    if not n:
        return {"cases": 0, "passed": 0, "pass_rate": 0.0,
                "avg_quality": 0.0, "total_tokens": 0, "avg_tokens": 0.0,
                "avg_steps": 0.0, "avg_elapsed_ms": 0.0, "by_category": {}}
    passed = sum(1 for r in records if r.get("passed"))
    tokens = sum(int(r.get("tokens") or 0) for r in records)
    by_cat = {}
    for r in records:
        b = by_cat.setdefault(str(r.get("category") or "uncategorized"),
                              {"cases": 0, "passed": 0, "total_quality": 0.0,
                               "tokens": 0})
        b["cases"] += 1
        b["passed"] += 1 if r.get("passed") else 0
        b["total_quality"] += float(r.get("quality") or 0.0)
        b["tokens"] += int(r.get("tokens") or 0)
    for b in by_cat.values():
        b["pass_rate"] = round(100.0 * b["passed"] / max(1, b["cases"]), 2)
        b["avg_quality"] = round(b["total_quality"] / max(1, b["cases"]), 2)
        b.pop("total_quality", None)
    return {
        "cases": n,
        "passed": passed,
        "pass_rate": round(100.0 * passed / n, 2),
        "avg_quality": round(sum(float(r.get("quality") or 0.0)
                                 for r in records) / n, 2),
        "total_tokens": tokens,
        "avg_tokens": round(tokens / float(n), 1),
        "avg_steps": round(sum(int(r.get("steps") or 0)
                               for r in records) / float(n), 2),
        "avg_elapsed_ms": round(sum(int(r.get("elapsed_ms") or 0)
                                    for r in records) / float(n), 1),
        "by_category": by_cat,
    }


def build_report(records, meta=None) -> dict:
    """完整报告对象（JSON 落盘与 `xlly eval diff` 的唯一输入）。"""
    meta = dict(meta or {})
    return {
        "schema": SCHEMA,
        "version": str(meta.get("version") or ""),
        "generated": str(meta.get("generated") or ""),
        "fingerprint": str(meta.get("fingerprint") or ""),
        "model": str(meta.get("model") or ""),
        "cases_dir": str(meta.get("cases_dir") or ""),
        "summary": summarize(records),
        "cases": list(records or []),
    }


def save_report(report, path) -> str:
    """原子落盘（同目录临时文件 + os.replace），失败明确抛出。"""
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    from ..goal_mode.state import atomic_write_json
    atomic_write_json(path, report, indent=1)
    return path


def load_report(path) -> dict:
    """读报告；形状不对时抛出 ValueError（调用方负责报错文案）。

    [2026-11-03 健康检查] 裸 json.load 遇到半截/坏档会抛 JSONDecodeError
    （ValueError 子类）甚至 OSError，调用方拿到的是一句看不懂的英文栈。
    这里统一收敛成带路径的 ValueError。
    """
    try:
        with open(os.path.abspath(path), "r", encoding="utf-8") as f:
            data = json.load(f)
    except OSError as e:
        raise ValueError("读评测报告失败：%s（%s）" % (path, e))
    except ValueError as e:
        raise ValueError("评测报告不是合法 JSON：%s（%s）" % (path, e))
    if not isinstance(data, dict) or "cases" not in data:
        raise ValueError("不是评测报告：%s" % path)
    return data


def _delta(new, old):
    return round(float(new or 0) - float(old or 0), 2)


def _pct(new, old):
    old = float(old or 0)
    if old <= 0:
        return None
    return round(100.0 * (float(new or 0) - old) / old, 1)


def diff_reports(base, new) -> dict:
    """两份报告逐项对比：可直接看出「质量 Δ」与「token Δ」。"""
    bsum = deepcopy((base or {}).get("summary") or {})
    nsum = deepcopy((new or {}).get("summary") or {})
    bcases = {r.get("id"): r for r in (base or {}).get("cases") or []}
    ncases = {r.get("id"): r for r in (new or {}).get("cases") or []}
    rows, regressions, improvements = [], [], []
    for cid in sorted(set(bcases) | set(ncases)):
        b, n = bcases.get(cid), ncases.get(cid)
        if b is None or n is None:
            rows.append({"id": cid, "change": "new" if b is None else "removed",
                         "quality_delta": None, "tokens_delta": None,
                         "steps_delta": None})
            (improvements if b is None else regressions).append(cid)
            continue
        qd = _delta(n.get("quality"), b.get("quality"))
        td = _delta(n.get("tokens"), b.get("tokens"))
        sd = _delta(n.get("steps"), b.get("steps"))
        change = "same"
        if (b.get("passed") and not n.get("passed")) or qd <= -5:
            change = "regression"
            regressions.append(cid)
        elif (not b.get("passed") and n.get("passed")) or qd >= 5:
            change = "improvement"
            improvements.append(cid)
        rows.append({"id": cid, "change": change, "quality_delta": qd,
                     "tokens_delta": td, "steps_delta": sd,
                     "base_passed": bool(b.get("passed")),
                     "new_passed": bool(n.get("passed"))})
    return {
        "base": {"generated": (base or {}).get("generated"),
                 "fingerprint": (base or {}).get("fingerprint"),
                 "version": (base or {}).get("version"),
                 "summary": bsum},
        "new": {"generated": (new or {}).get("generated"),
                "fingerprint": (new or {}).get("fingerprint"),
                "version": (new or {}).get("version"),
                "summary": nsum},
        "delta": {
            "quality": _delta(nsum.get("avg_quality"), bsum.get("avg_quality")),
            "pass_rate": _delta(nsum.get("pass_rate"), bsum.get("pass_rate")),
            "avg_tokens": _delta(nsum.get("avg_tokens"), bsum.get("avg_tokens")),
            "tokens_pct": _pct(nsum.get("avg_tokens"), bsum.get("avg_tokens")),
            "avg_steps": _delta(nsum.get("avg_steps"), bsum.get("avg_steps")),
            "avg_elapsed_ms": _delta(nsum.get("avg_elapsed_ms"),
                                     bsum.get("avg_elapsed_ms")),
        },
        "fingerprint_changed": (str((base or {}).get("fingerprint") or "")
                                != str((new or {}).get("fingerprint") or "")),
        "cases": rows,
        "regressions": regressions,
        "improvements": improvements,
    }


def _signed(v, unit=""):
    if v is None:
        return "n/a"
    return "%+.2f%s" % (v, unit)


def format_diff(diff) -> list:
    """把 diff 渲染成给人看的行（CLI 负责 print，库层不碰 stdout）。"""
    d = (diff or {}).get("delta") or {}
    bs = ((diff or {}).get("base") or {}).get("summary") or {}
    ns = ((diff or {}).get("new") or {}).get("summary") or {}
    lines = [
        "质量 Δ %s（%s → %s）" % (_signed(d.get("quality")),
                                  bs.get("avg_quality"), ns.get("avg_quality")),
        "通过率 Δ %spp（%s%% → %s%%）" % (_signed(d.get("pass_rate")),
                                          bs.get("pass_rate"), ns.get("pass_rate")),
        "平均 token Δ %s（%s → %s，%s%%）"
        % (_signed(d.get("avg_tokens")), bs.get("avg_tokens"),
           ns.get("avg_tokens"),
           _signed(d.get("tokens_pct")) if d.get("tokens_pct") is not None else "n/a"),
        "平均步数 Δ %s（%s → %s）" % (_signed(d.get("avg_steps")),
                                      bs.get("avg_steps"), ns.get("avg_steps")),
        "平均用时 Δ %s ms（%s → %s ms）"
        % (_signed(d.get("avg_elapsed_ms")), bs.get("avg_elapsed_ms"),
           ns.get("avg_elapsed_ms")),
    ]
    if (diff or {}).get("fingerprint_changed"):
        lines.append("[..] 两份报告的代码指纹不同：对比仅作参考，不是同条件回归。")
    reg = (diff or {}).get("regressions") or []
    imp = (diff or {}).get("improvements") or []
    lines.append("回退 %d 条：%s" % (len(reg), "、".join(reg) or "无"))
    lines.append("改善 %d 条：%s" % (len(imp), "、".join(imp) or "无"))
    for row in (diff or {}).get("cases") or []:
        if row.get("change") in ("regression", "improvement", "new", "removed"):
            lines.append("  %-12s %-11s 质量 %s / token %s / 步数 %s"
                         % (row.get("id"), row.get("change"),
                            _signed(row.get("quality_delta")),
                            _signed(row.get("tokens_delta")),
                            _signed(row.get("steps_delta"))))
    return lines

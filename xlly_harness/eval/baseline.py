# -*- coding: utf-8 -*-
"""评测基线：把「这次跑出来的指标」存成快照，下次跑自动对比（2026-11-03）。

为什么需要：
  `xlly eval proactive` / `xlly eval memory` 已经能给出指标，但**没有历史参照**——
  只有「当前 0.857」不知道是变好了还是变差了。这里把 summary 里的数值指标存成
  `<数据根>/eval/baseline-<kind>.json`，下次评测自动算 Δ（含方向：好/坏/平）。

口径：
  · 只存指标摘要（summary 的数值项）+ 时间 + fixtures/queries 数，不存逐条记录；
  · 原子写（tmp + replace）；坏文件/缺字段一律当"没有基线"（不猜）；
  · 方向判定按指标名白名单：越大越好的（pass_rate/recall/precision/act_rate/
    hit_rate/avg_score/passed/total）vs 越小越好的（misallow/misblock）。
"""
from __future__ import annotations

import json
import os
import time

#: 越大越好
HIGHER_BETTER = ("pass_rate", "recall", "precision", "act_rate", "hit_rate",
                 "avg_score", "passed", "total", "macro_precision",
                 "macro_recall", "queries", "seeded")
#: 越小越好
LOWER_BETTER = ("misallow", "misblock")


def baseline_path(kind):
    try:
        from .. import config
        root = config.ROOT_DIR
    except Exception:                                        # noqa: BLE001
        root = os.getcwd()
    return os.path.join(root, "eval", "baseline-%s.json" % str(kind))


def _metrics(summary):
    """从 summary 里挑出数值指标（bool 不算；字符串如 misses 不算）。"""
    out = {}
    for k, v in (summary or {}).items():
        if isinstance(v, bool):
            continue
        if isinstance(v, (int, float)):
            out[k] = round(float(v), 4)
    return out


def save(kind, summary, fixtures=None):
    """把一次评测的 summary 存成基线；返回快照 dict（失败返回 None）。

    [2026-11-03 全量体检] 原实现手写 tmp+replace 缺 fsync，被
    atomic_write_guard 逮到；统一走 utils/io.save_json（原子语义单一口径）。
    """
    rec = {"kind": str(kind), "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
           "fixtures": fixtures, "metrics": _metrics(summary)}
    try:
        from ..utils.io import save_json
        ok, _why = save_json(baseline_path(kind), rec, backup=False)
        return rec if ok else None
    except Exception:                                        # noqa: BLE001
        return None


def load(kind):
    """读基线；不存在/坏文件返回 None（调用方按"没有基线"处理）。"""
    path = baseline_path(kind)
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(rec, dict) or not isinstance(rec.get("metrics"), dict):
        return None
    return rec


def _direction(name):
    if name in HIGHER_BETTER:
        return 1
    if name in LOWER_BETTER:
        return -1
    return 0


def diff(kind, summary, baseline=None):
    """当前 summary 与基线对比。

    返回 {"kind","baseline_at","rows":[{metric,before,after,delta,verdict}],
    "improved","regressed","changed"}；verdict ∈ better/worse/same。
    delta 为 after-before；"越好"的指标看 delta*direction>0。
    """
    base = baseline if baseline is not None else load(kind)
    if base is None:
        return {"kind": str(kind), "baseline_at": None, "rows": [],
                "improved": 0, "regressed": 0, "changed": 0, "has_baseline": False}
    cur = _metrics(summary)
    rows = []
    improved = regressed = changed = 0
    for name, bv in (base.get("metrics") or {}).items():
        if name not in cur:
            continue
        av = cur[name]
        delta = round(float(av) - float(bv), 4)
        d = _direction(name)
        if abs(delta) < 1e-9:
            verdict = "same"
        elif d and delta * d > 0:
            verdict = "better"
            improved += 1
        elif d:
            verdict = "worse"
            regressed += 1
        else:
            verdict = "changed"
            changed += 1
        rows.append({"metric": name, "before": bv, "after": av,
                     "delta": delta, "verdict": verdict})
    return {"kind": str(kind), "baseline_at": base.get("saved_at"),
            "rows": rows, "improved": improved, "regressed": regressed,
            "changed": changed, "has_baseline": True}


def format_diff(d):
    """把人读的 Δ 行拼出来（CLI 用）。"""
    if not d.get("has_baseline"):
        return ["（无基线：加 --update-baseline 建立，下次跑即可对比）"]
    out = ["对比基线 %s：%d 项变好 / %d 项变差 / %d 项变化（中性）"
           % (d.get("baseline_at"), d.get("improved", 0),
              d.get("regressed", 0), d.get("changed", 0))]
    mark = {"better": "↑", "worse": "↓", "same": "=", "changed": "~"}
    for r in d["rows"]:
        if r["verdict"] == "same":
            continue
        out.append("  %s %-18s %s -> %s（%+.2f）"
                   % (mark.get(r["verdict"], "?"), r["metric"],
                      r["before"], r["after"], r["delta"]))
    return out

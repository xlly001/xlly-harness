# -*- coding: utf-8 -*-
"""记忆库**卫生审计**（2026-11-03）：只读检查，不自动删。

三类问题（写错层/重复写是记忆库最大的噪声源）：
  · 重复 key：归一化后同名（或互相包含）的记忆出现在多个层/作用域 —— 检索时
    互相打架，用户看到两条不同版本；
  · 层级可疑：内容明显是某一层的事实，却写在了另一层（复用 layer_hint 的
    规则建议；只报置信度 >= 0.6 的，不做"我觉得像"式的瞎猜）；
  · 长期未更新：created_at 超过阈值（默认 90 天）的条目统计。

只读：不删除、不改写。要清理由用户显式用 forget / 工具动作完成。
"""
from __future__ import annotations

from datetime import datetime, timedelta

STALE_DAYS = 90
MISLAYER_MIN_CONFIDENCE = 0.6


def _layer_of(scope):
    s = str(scope or "")
    if s.startswith("session:"):
        return "session"
    if s.startswith("workspace:"):
        return "workspace"
    if s.startswith("project:"):
        return "project"
    if s == "global" or s.startswith("user"):
        return "user"
    return "session"


def _rows():
    """读 memories 表（只读）：[(scope, key, value, created_at)]。"""
    try:
        from .. import config
        from ..storage import sqlite_conn
        conn = sqlite_conn.get(config.MEM_DB)
        cur = conn.execute(
            "SELECT scope, key, value, created_at FROM memories")
        return cur.fetchall()
    except Exception:                                        # noqa: BLE001
        return []


def run(stale_days=STALE_DAYS, limit=10):
    """跑一次卫生审计，返回结构化结果（见模块 docstring）。"""
    from . import layer_hint as _LH
    rows = _rows()
    by_layer = {"session": 0, "workspace": 0, "project": 0, "user": 0}
    empty = 0
    groups = {}
    mislayered = []
    cutoff = datetime.now() - timedelta(days=int(stale_days or STALE_DAYS))
    stale = []
    for r in rows:
        scope = str(r[0] or "")
        key = str(r[1] or "")
        value = str(r[2] or "")
        created = str(r[3] or "") if len(r) > 3 else ""
        layer = _layer_of(scope)
        by_layer[layer] = by_layer.get(layer, 0) + 1
        if not value.strip():
            empty += 1
        nk = _LH._norm(key)
        if nk:
            groups.setdefault(nk, []).append(
                {"scope": scope, "layer": layer, "key": key, "value": value})
        try:
            sug = _LH.suggest_layer(key, value)
            if (sug["layer"] != layer
                    and sug["confidence"] >= MISLAYER_MIN_CONFIDENCE):
                mislayered.append({
                    "key": key, "scope": scope, "actual": layer,
                    "suggested": sug["layer"],
                    "confidence": sug["confidence"],
                    "reasons": sug["reasons"][:2],
                })
        except Exception:                                    # noqa: BLE001
            pass
        if created:
            try:
                ts = datetime.fromisoformat(created)
                if ts < cutoff:
                    stale.append({"key": key, "scope": scope,
                                  "created": created[:10]})
            except ValueError:
                pass
    duplicates = []
    for nk, items in groups.items():
        scopes = sorted({it["scope"] for it in items})
        if len(items) > 1 and len(scopes) > 1:
            duplicates.append({
                "key": items[0]["key"],
                "normalized": nk,
                "count": len(items),
                "scopes": scopes[:6],
                "layers": sorted({it["layer"] for it in items}),
                "sample": [{"scope": it["scope"], "value": it["value"][:60]}
                           for it in items[:3]],
            })
    duplicates.sort(key=lambda d: -d["count"])
    return {
        "ok": True,
        "total": len(rows),
        "by_layer": by_layer,
        "empty_values": empty,
        "duplicates": duplicates[:int(limit or 10)],
        "duplicate_groups": len(duplicates),
        "mislayered": mislayered[:int(limit or 10)],
        "mislayered_count": len(mislayered),
        "stale": stale[:int(limit or 10)],
        "stale_count": len(stale),
        "stale_days": int(stale_days or STALE_DAYS),
    }


def format_text(r, limit=10):
    """人读摘要（工具 / CLI 共用）。"""
    if not r or not r.get("ok"):
        return "[!] 记忆库暂时读不到（记忆表还没建？）"
    lines = ["记忆库卫生：共 %d 条（user %d / project %d / workspace %d / session %d）"
             % (r["total"], r["by_layer"].get("user", 0),
                r["by_layer"].get("project", 0),
                r["by_layer"].get("workspace", 0),
                r["by_layer"].get("session", 0))]
    if r.get("duplicate_groups"):
        lines.append("重复 key：%d 组（检索时会互相打架）"
                     % r["duplicate_groups"])
        for d in r["duplicates"][:limit]:
            lines.append("  %s ×%d（%s）"
                         % (d["key"], d["count"], "、".join(d["scopes"][:3])))
    else:
        lines.append("重复 key：0 组")
    if r.get("mislayered_count"):
        lines.append("层级可疑：%d 条（内容更像别的层）" % r["mislayered_count"])
        for m in r["mislayered"][:limit]:
            lines.append("  %s 在 %s，建议 %s（置信度 %.2f）"
                         % (m["key"], m["actual"], m["suggested"],
                            m["confidence"]))
    else:
        lines.append("层级可疑：0 条")
    if r.get("stale_count"):
        lines.append("长期未更新（>%d 天）：%d 条" % (
            r.get("stale_days", STALE_DAYS), r["stale_count"]))
    if r.get("empty_values"):
        lines.append("空值条目：%d 条（写的时候丢了内容？）"
                     % r["empty_values"])
    lines.append("（只读审计：不自动删；要清理用 forget 显式操作）")
    return "\n".join(lines)

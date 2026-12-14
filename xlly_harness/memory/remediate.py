# -*- coding: utf-8 -*-
"""记忆卫生的**显式修复**动作（2026-11-03）：迁移层级，默认 dry-run。

纪律（与审计一致）：
  · **不自动删**：`fix_plan` 只对「层级可疑」给出可执行迁移；重复 key 只列
    清单，要人工确认（两处内容可能不同，自动合并不安全）；
  · 默认 `dry_run=True`：只报告会做什么，用户显式 `apply` 才真正写；
  · 迁移 = 新层写一份（走 layers.save，含向量/长记忆镜像）+ 删旧 scope 那行；
    任一步失败就如实返回错误，不假装成功。
"""
from __future__ import annotations


def fix_plan(limit=10):
    """按审计结果生成修复计划：可自动的 moves + 需人工的 duplicates。"""
    from . import audit as _A
    r = _A.run(limit=limit)
    moves = []
    for m in r.get("mislayered") or []:
        moves.append({
            "key": m["key"],
            "scope": m["scope"],
            "from_layer": m["actual"],
            "to_layer": m["suggested"],
            "confidence": m["confidence"],
            "reasons": m.get("reasons") or [],
        })
    return {
        "readonly": True,
        "moves": moves[:int(limit or 10)],
        "duplicates": r.get("duplicates") or [],
        "move_count": len(moves),
        "duplicate_groups": r.get("duplicate_groups") or 0,
        "note": "重复项不自动处理（内容可能不同）；moves 默认也只是预览",
    }


def _row(scope, key):
    try:
        from .. import config
        from ..storage import sqlite_conn
        conn = sqlite_conn.get(config.MEM_DB)
        cur = conn.execute(
            "SELECT scope, key, value FROM memories WHERE key=? AND scope=?",
            (key, scope))
        row = cur.fetchone()
        return (str(row[0]), str(row[1]), str(row[2] or "")) if row else None
    except Exception:                                        # noqa: BLE001
        return None


def move(key, from_scope, to_layer, dry_run=True):
    """把 (key @ from_scope) 迁移到 to_layer。返回结构化结果，不抛。

    dry_run=True（默认）只校验并报告；False 才写新层 + 删旧行。
    """
    from . import layers as _LY
    key = str(key or "").strip()
    from_scope = str(from_scope or "").strip()
    to_layer = str(to_layer or "").strip().lower()
    if not key or not from_scope:
        return {"ok": False, "error": "key 与 from_scope 都不能为空"}
    if to_layer not in _LY.LAYERS:
        return {"ok": False,
                "error": "未知目标层：%s（可选 %s）"
                         % (to_layer, " / ".join(_LY.LAYERS))}
    row = _row(from_scope, key)
    if row is None:
        return {"ok": False,
                "error": "没找到记忆：%s @ %s" % (key, from_scope)}
    _sc, _k, value = row
    out = {"ok": True, "dry_run": bool(dry_run), "key": key,
           "from_scope": from_scope, "to_layer": to_layer,
           "value_preview": value[:120]}
    if dry_run:
        out["would"] = "把 %s 从 %s 迁到 %s 层并删除旧行" % (
            key, from_scope, _LY.LAYER_LABEL.get(to_layer, to_layer))
        return out
    try:
        sc = _LY.save(to_layer, key, value)
    except Exception as e:                                   # noqa: BLE001
        return {"ok": False, "error": "写入目标层失败：%s: %s"
                % (type(e).__name__, e), **out}
    if str(sc).startswith("[!!]"):
        return {"ok": False, "error": str(sc), **out}
    try:
        from ..storage import memory as _m
        deleted = int(_m.delete(key, scope=from_scope) or 0)
    except Exception as e:                                   # noqa: BLE001
        return {"ok": False,
                "error": "新层已写入但删旧行失败（现在有两份）：%s: %s"
                         % (type(e).__name__, e), "new_scope": sc, **out}
    if deleted < 1:
        return {"ok": False,
                "error": "新层已写入但旧行没删掉（现在有两份）", **out}
    out.update({"new_scope": sc, "deleted": deleted,
                "done": "已迁移：%s → %s" % (from_scope, sc)})
    return out

# -*- coding: utf-8 -*-
"""跨会话记忆的**主动召回**（2026-11-03 能力开发）：相关性门槛 + 可解释注入。

与既有机制的关系
----------------
`memory.auto_inject` 打开后此前是「longterm.prompt_block 全量前 N 条」——命中多少
发多少，没有相关度下限，噪声记忆也会占上下文。这里做一层**选择器**：

  · 先大池召回（top 放大）→ 按 `min_score` 过滤 → 去重 → 上限 `top` 条
    → 字符预算截断；
  · 输出带来源 scope 与相关度，模型能判断可信度；状态页能看到「上轮注入了啥」；
  · 任何异常/无命中返回空（fail-open），绝不阻断回合。

默认参数取 `LONGTERM_*` 配置（top 最多 3、预算 800、相关度 ≥0.55），
可用 `config.AUTORECALL_*` 覆盖（不新增配置节，避免默认行为漂移）。
"""
from __future__ import annotations

import time

DEFAULT_TOP = 3
DEFAULT_MIN_SCORE = 0.55
DEFAULT_BUDGET = 800

_LAST = {"query": "", "count": 0, "scores": [], "ts": 0.0, "items": []}


def _cfg(name, default):
    try:
        from .. import config
        v = getattr(config, name, default)
        return v if v not in (None, "") else default
    except Exception:                                        # noqa: BLE001
        return default


def _params(top=None, min_score=None, budget_chars=None):
    try:
        top = int(top if top is not None else
                  _cfg("AUTORECALL_TOP", DEFAULT_TOP))
    except (TypeError, ValueError):
        top = DEFAULT_TOP
    try:
        min_score = float(min_score if min_score is not None else
                          _cfg("AUTORECALL_MIN_SCORE", DEFAULT_MIN_SCORE))
    except (TypeError, ValueError):
        min_score = DEFAULT_MIN_SCORE
    try:
        budget = int(budget_chars if budget_chars is not None else
                     _cfg("AUTORECALL_BUDGET", DEFAULT_BUDGET))
    except (TypeError, ValueError):
        budget = DEFAULT_BUDGET
    return max(1, min(top, 10)), max(0.0, min(min_score, 1.0)), max(120, budget)


def _norm_text(t):
    return " ".join(str(t or "").lower().split())


def select(query, top=None, min_score=None, budget_chars=None):
    """按当前任务文本选相关记忆：过滤低相关、去重、限量、限预算。

    `min_score` 是**相对最佳命中**的比例（0~1，默认 0.55）——longterm 的原始
    分是 IDF×衰减，量纲不是 0~1，拿绝对阈值会全滤掉；相对门槛语义稳定：
    "至少要有最佳命中一半的相关度"才注入。另设 0.05 绝对下限防微弱命中。
    """
    top, min_score, budget = _params(top, min_score, budget_chars)
    q = str(query or "").strip()
    if not q:
        return []
    try:
        from . import longterm as _LT
        # 大池召回，再本地过滤（longterm 自己按预算截断，先放大一点）
        pool = _LT.recall(q, top=max(top * 3, 8),
                          budget_chars=max(budget * 2, 1600))
    except Exception as _e:                                  # noqa: BLE001
        try:
            from ..quiet import note as _qnote
            _qnote(_e, "memory/autorecall:recall")
        except Exception:                                    # noqa: BLE001
            pass
        return []
    scored = []
    for it in pool or []:
        try:
            score = float(it.get("score") or 0.0)
        except (TypeError, ValueError):
            score = 0.0
        if score > 0:
            scored.append((score, it))
    if not scored:
        return []
    best = max(s for s, _ in scored)
    # 相对门槛 + 绝对下限（原始分太小 = 只是碰巧命中一个常见词）
    floor = max(0.05, best * min_score)
    picked, used, seen = [], 0, set()
    for score, it in sorted(scored, key=lambda x: -x[0]):
        if score < floor:
            continue
        text = str(it.get("text") or "").strip()
        key = _norm_text(text)
        if not text or key in seen:
            continue
        cost = len(text)
        if picked and used + cost > budget:
            continue
        seen.add(key)
        used += cost
        picked.append({"scope": str(it.get("scope") or ""),
                       "kind": str(it.get("kind") or ""),
                       "text": text, "score": round(score, 3),
                       "rel": round(score / best, 3)})
        if len(picked) >= top:
            break
    _LAST.update({"query": q[:120], "count": len(picked),
                  "scores": [p["rel"] for p in picked],
                  "ts": round(time.time(), 3), "items": picked})
    return picked


def format_block(items):
    """把选中记忆拼成可解释快照块；空列表返回空串（0 token）。

    「相关度」展示**相对最佳命中的比例**（原始 IDF 分对模型没有意义）。
    """
    if not items:
        return ""
    lines = ["[相关记忆 · 自动召回 %d 条（按相关度过滤；来源层已标注）]" % len(items)]
    for it in items:
        src = it.get("scope") or "memory"
        rel = float(it.get("rel") or 0)
        lines.append("- [%s] %s（相关度 %.0f%%）"
                     % (src, it.get("text"), rel * 100))
    return "\n" + "\n".join(lines) + "\n"


def stats():
    """状态页读：上次召回了什么（只给数量/分数摘要，不回放全文）。"""
    try:
        from .. import config
        enabled = bool(getattr(config, "MEMORY_AUTO_INJECT", False))
    except Exception:                                        # noqa: BLE001
        enabled = False
    return {"enabled": enabled, "last_count": int(_LAST["count"]),
            "last_scores": list(_LAST["scores"]),
            "last_query": str(_LAST["query"]),
            "last_ts": float(_LAST["ts"])}


def reset_last():
    """测试用：清空"上次召回"记录。"""
    _LAST.update({"query": "", "count": 0, "scores": [], "ts": 0.0, "items": []})

# -*- coding: utf-8 -*-
"""检索重排：BM25 + 时间衰减 + 来源权重（零依赖，标准库手写）。

为什么需要（《Agent 能力开发计划 2026-10-31》P2）
-----------------------------------------------
`memory/rag.py` 与 `storage/vector.py` 只有余弦相似度召回：多路命中时
「谁排第一」基本靠运气 —— 一段旧日志可能比刚写的结论分更高。重排不是
再训一个模型，而是把三类便宜信号揉进去：

    BM25       查询词在候选文本里的真实词频（词/中文单字+双字）
    时间衰减   越新越值钱（半衰期可配，默认 72 小时）
    来源权重   docs/README 高于 tests/tmp/archive

接口保持纯函数：`rerank(query, candidates, ...)`，候选是 dict 列表，
返回带 `rerank_score` 的新列表。调用方（rag）只负责把元数据传进来。
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone

_WORD_RE = re.compile(r"[a-z0-9_]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")

#: 默认融合权重（总和 1.0；调用方可覆盖）
DEFAULT_WEIGHTS = {"base": 0.55, "bm25": 0.25, "recency": 0.12, "source": 0.08}

#: 来源权重：按路径前缀给一个温和的倍率，不做硬性过滤
_SOURCE_RULES = (
    ("docs/", 1.10), ("readme", 1.05), ("/docs/", 1.10),
    ("tests/", 0.90), ("/tests/", 0.90),
    ("tmp/", 0.60), ("archive", 0.50), ("_attic", 0.40),
)


def tokenize(text) -> list:
    """英文按词、中文按单字 + 双字；不引入分词依赖。"""
    low = str(text or "").lower()
    words = _WORD_RE.findall(low)
    cjk = _CJK_RE.findall(low)
    bigrams = [cjk[i] + cjk[i + 1] for i in range(len(cjk) - 1)]
    return words + cjk + bigrams


def bm25_scores(query, docs, k1=1.5, b=0.75) -> list:
    """标准 BM25；返回每个 doc 的原始分数（未归一化）。"""
    docs = [str(d or "") for d in docs]
    if not docs:
        return []
    q = tokenize(query)
    if not q:
        return [0.0] * len(docs)
    toks = [tokenize(d) for d in docs]
    n = len(docs)
    avgdl = sum(len(t) for t in toks) / float(n) or 1.0
    df = {}
    for t in toks:
        for w in set(t):
            df[w] = df.get(w, 0) + 1
    idf = {w: math.log(1.0 + (n - c + 0.5) / (c + 0.5))
           for w, c in df.items()}
    out = []
    for t in toks:
        dl = len(t) or 1
        s = 0.0
        counts = {}
        for w in t:
            counts[w] = counts.get(w, 0) + 1
        for w in set(q):
            f = counts.get(w, 0)
            if not f:
                continue
            s += idf.get(w, 0.0) * f * (k1 + 1.0) / (
                f + k1 * (1.0 - b + b * dl / avgdl))
        out.append(s)
    return out


def _norm(vals) -> list:
    """min-max 归一到 0~1；全部相同返回全 0（不制造虚假差异）。"""
    vals = [float(v or 0.0) for v in vals]
    if not vals:
        return []
    lo, hi = min(vals), max(vals)
    if hi <= lo:
        return [0.0] * len(vals)
    return [(v - lo) / (hi - lo) for v in vals]


def _ts_seconds(ts):
    if ts is None or ts == "":
        return None
    if isinstance(ts, (int, float)):
        return float(ts)
    s = str(ts).strip().replace(" ", "T")
    try:
        d = datetime.fromisoformat(s)
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.timestamp()
    except Exception:                                    # noqa: BLE001
        return None


def recency_score(ts, now=None, half_life_hours=72.0) -> float:
    """时间衰减：0.5^(age/half_life)；没有时间戳给中性 0.5。"""
    sec = _ts_seconds(ts)
    if sec is None:
        return 0.5
    now = float(now if now is not None else datetime.now(timezone.utc).timestamp())
    age_h = max(0.0, (now - sec) / 3600.0)
    try:
        return float(0.5 ** (age_h / max(0.1, float(half_life_hours))))
    except Exception:                                    # noqa: BLE001
        return 0.5


def source_weight(source) -> float:
    low = str(source or "").lower().replace("\\", "/")
    for key, w in _SOURCE_RULES:
        if key in low:
            return w
    return 1.0


def rerank(query, candidates, top_k=None, now=None, half_life_hours=72.0,
           weights=None) -> list:
    """对候选重排，返回带诊断字段的新列表（不改原对象）。

    候选 dict 约定：`text` 必填；`score`（原始相似度）、`source`（路径/来源）、
    `ts`（epoch 或 ISO 时间）可选。
    """
    items = [dict(c) for c in (candidates or []) if isinstance(c, dict)]
    if not items:
        return []
    w = dict(DEFAULT_WEIGHTS)
    if isinstance(weights, dict):
        w.update({k: float(v) for k, v in weights.items()
                  if k in w and isinstance(v, (int, float))})
    base = _norm([c.get("score", 0.0) for c in items])
    raw_bm = bm25_scores(query, [c.get("text") for c in items])
    bm = _norm(raw_bm)
    rec = [recency_score(c.get("ts"), now, half_life_hours) for c in items]
    src = _norm([source_weight(c.get("source")) for c in items])
    out = []
    for i, c in enumerate(items):
        c["base_score"] = float(c.get("score", 0.0) or 0.0)
        c["bm25"] = round(raw_bm[i], 4)
        c["recency"] = round(rec[i], 4)
        c["source_weight"] = source_weight(c.get("source"))
        c["rerank_score"] = round(
            w["base"] * base[i] + w["bm25"] * bm[i]
            + w["recency"] * rec[i] + w["source"] * src[i], 6)
        out.append(c)
    out.sort(key=lambda x: (-x["rerank_score"], -x["base_score"]))
    return out[:int(top_k)] if top_k else out

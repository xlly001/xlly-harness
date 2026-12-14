# -*- coding: utf-8 -*-
"""跨会话检索（2026-11-03 能力开发，2026-11-06 结论召回升级）：以前聊过的内容，按关键词找回来。

为什么它比"翻会话列表"有用：
  · 会话列表只有标题（自动生成，信息少）；这里直接搜**正文片段**；
  · 多工作区/多会话一起扫，返回「会话 + 角色 + 时间 + 片段」；
  · 只读、限量（会话数/文件大小/结果条数/输出长度），坏文件跳过不崩。

2026-11-06 升级（结论召回）
--------------------------
旧版两个问题：① user 提问与 assistant 结论同权，搜"崩溃"时最先看到的是
**你自己问的那句**；② 只回 90 字碎片，拿不到完整结论。现在：
  · 角色权重：assistant 结论在同等命中下排在 user 提问前；
  · 多信号重排：接 `knowledge/rerank.py`（BM25 + 时间衰减），不再用裸词数排序；
  · 上下文窗：命中消息给正文（截断到 `BODY_CHARS`）+ 前后各 1 条对话；
  · 旧字段（score/snippet/mtime/role/...）原样保留，新字段只做增量。

边界：仍是**字面关键词**召回（不调模型、不建索引、不加依赖），不是语义搜索；
长期记忆的语义召回走 memory 检索那条线。
"""
from __future__ import annotations

import json
import os
import re
import time

from .. import config
from ..knowledge.rerank import rerank as _rerank
from ..quiet import note as _qnote

MAX_FILES = 200
MAX_BYTES = 5 * 1024 * 1024
MAX_HITS = 8
SNIPPET = 90
MAX_OUTPUT = 4000
#: 命中正文展示上限 / 上下文单条上限（新增字段，不改旧 snippet 口径）
BODY_CHARS = 600
CONTEXT_CHARS = 200
#: assistant 结论的角色加成：加到原始命中分上（不是乘子）。
#: 效果：1 个关键词的结论(2.0) 排在 1 个关键词的提问(1.0) 前；
#: 提问命中更多关键词时仍可胜出，不做硬性角色过滤。
ROLE_BONUS = {"assistant": 1.0, "user": 0.0}
#: 会话召回是长周期任务：结论的"有效寿命"按年算，365 天半衰期
HALF_LIFE_HOURS = 8760.0
#: 融合口径（分档 + 档内细排）：
#:   档位 = 关键词覆盖数 + 角色加成（整数，差距 ≥1，天然压过下面两项）
#:   档内 = 0.45×时间衰减 + 0.05×(BM25/最大 BM25)
#: 为什么不用 rerank 自带的最小-最大化融合：实测 200 天与 400 天会被
#: min-max 压成同一档，导致"新会话优先"失效（见 session_search_rank_test）。
REC_WEIGHT = 0.45
BM_WEIGHT = 0.05


def _tokens(query):
    parts = re.split(r"[\s,，。;；:：!?！？、/]+", str(query or "").lower())
    return [p for p in parts if p]


def _text_of(msg):
    if not isinstance(msg, dict):
        return ""
    c = msg.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        out = []
        for b in c:
            if isinstance(b, dict) and b.get("text") is not None:
                out.append(str(b.get("text")))
        return " ".join(out)
    return ""


def _files():
    """按 mtime 倒序列出会话文件；同时带回 size，避免 search 里再 stat 一次。"""
    root = config.SESSION_DIR
    rows = []
    if not os.path.isdir(root):
        return rows
    for ws in sorted(os.listdir(root)):
        d = os.path.join(root, ws)
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith(".json") or fn.startswith("_"):
                continue
            p = os.path.join(d, fn)
            try:
                st = os.stat(p)
            except OSError as e:
                _qnote(e, "storage/session_search.py:_files/stat")
                continue
            rows.append((st.st_mtime, st.st_size, ws, fn[:-5], p))
    rows.sort(key=lambda x: -x[0])
    return rows[:MAX_FILES]


def _clip(text, n):
    s = str(text or "")
    if len(s) <= n:
        return s
    return s[:n] + "…"


def _snippet(text, lows):
    low = text.lower()
    pos = -1
    for t in lows:
        i = low.find(t)
        if i >= 0 and (pos < 0 or i < pos):
            pos = i
    if pos < 0:
        pos = 0
    a = max(0, pos - SNIPPET // 2)
    b = min(len(text), pos + SNIPPET)
    frag = " ".join(text[a:b].split())
    return ("…" if a > 0 else "") + frag + ("…" if b < len(text) else "")


def _context(hist, idx):
    """命中消息前后各取 1 条对话（跳过 system/tool），返回带方位标注的列表。"""
    out = []
    for when, step in (("before", -1), ("after", 1)):
        j = idx + step
        while 0 <= j < len(hist):
            m = hist[j]
            role = str((m or {}).get("role") or "") if isinstance(m, dict) else ""
            if role in ("user", "assistant"):
                txt = _text_of(m)
                if txt:
                    out.append({"when": when, "role": role,
                                "text": _clip(txt, CONTEXT_CHARS)})
                break
            j += step
    return out


def search_hits(query="", limit=5, days=0, now=None):
    """结构化检索（HTTP/CLI --json 用）：返回 {"hits": [...], ...}。

    新增字段（旧字段不变）：`text`（命中正文）、`context`（前后各 1 条）、
    `rerank_score`（多信号融合分）。
    """
    q = str(query or "").strip()
    if not q:
        return {"error": "需要 query（关键词）", "hits": [],
                "scanned": 0, "messages": 0}
    try:
        limit = max(1, min(int(limit or 5), 20))
        days = max(0, min(int(days or 0), 3650))
    except (TypeError, ValueError):
        return {"error": "limit/days 必须是整数", "hits": [],
                "scanned": 0, "messages": 0}
    lows = _tokens(q)
    if not lows:
        return {"error": "query 里没有可检索的词", "hits": [],
                "scanned": 0, "messages": 0}
    cutoff = (time.time() - days * 86400) if days else 0
    rows, cands, scanned, msgs = [], [], 0, 0
    for mtime, size, ws, sn, path in _files():
        if cutoff and mtime < cutoff:
            continue
        if size > MAX_BYTES:
            continue
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                hist = json.load(f)
        except Exception as e:                               # noqa: BLE001
            _qnote(e, "storage/session_search.py:search/read")
            continue
        if not isinstance(hist, list):
            continue
        scanned += 1
        for idx, msg in enumerate(hist):
            role = str((msg or {}).get("role") or "") if isinstance(msg, dict) else ""
            if role not in ("user", "assistant"):
                continue
            text = _text_of(msg)
            if not text:
                continue
            msgs += 1
            low = text.lower()
            score = sum(1 for t in lows if t in low)
            if not score:
                continue
            if q.lower() in low:                              # 整句命中加权
                score += 2
            hit = {
                # 旧字段（调用方契约，保持不变）
                "score": score, "mtime": mtime, "workspace": ws,
                "session": sn, "role": role,
                "snippet": _snippet(text, lows),
                # 新字段
                "text": _clip(text, BODY_CHARS),
                "context": _context(hist, idx),
            }
            rows.append(hit)
            cands.append({"text": hit["text"], "ts": mtime, "source": "",
                          "score": score + ROLE_BONUS.get(role, 0.0),
                          "_i": len(rows) - 1})
    hits = []
    if rows:
        ranked = _rerank(q, cands, now=now, half_life_hours=HALF_LIFE_HOURS)
        max_bm = max((it.get("bm25") or 0.0) for it in ranked) or 1.0
        for it in ranked:
            it["rerank_score"] = round(
                float(it.get("base_score") or 0.0)
                + REC_WEIGHT * float(it.get("recency") or 0.0)
                + BM_WEIGHT * (float(it.get("bm25") or 0.0) / max_bm), 6)
        ranked.sort(key=lambda x: -x["rerank_score"])
        # rerank 复制候选并排序；`_i` 回指原 hit，避免按文本匹配的歧义
        hits = [dict(rows[int(it["_i"])],
                     rerank_score=it.get("rerank_score")) for it in ranked]
    return {"query": q, "scanned": scanned, "messages": msgs,
            "total": len(rows), "hits": hits[:limit]}


def _render_body(hit):
    """优先用新字段 text；老客户端/老后端只有 snippet 时回退，保持兼容。"""
    body = hit.get("text") or hit.get("snippet") or ""
    return str(body)


def hit_lines(hit):
    """把一条命中渲染成多行（工具/CLI/TUI 共用）。

    旧数据只有 `snippet`、没有 `context` 时自动退化，调用方不用分支。
    """
    lines = []
    for ln in _render_body(hit).splitlines() or [""]:
        lines.append("    " + ln.rstrip())
    for c in (hit.get("context") or []):
        if not isinstance(c, dict):
            continue
        lines.append("    [%s] %s: %s"
                     % ("上文" if c.get("when") == "before" else "下文",
                        c.get("role"), c.get("text")))
    return lines


def search(query="", limit=5, days=0):
    """按字面关键词搜历史会话正文；返回人读文本。"""
    res = search_hits(query, limit=limit, days=days)
    if res.get("error"):
        return "[错误] " + res["error"]
    q = res["query"]
    hits = res.get("hits") or []
    total = int(res.get("total") or 0)
    lines = ["[会话检索] %r（扫描 %d 个会话 / %d 条消息）"
             % (q, int(res.get("scanned") or 0),
                int(res.get("messages") or 0))]
    if not hits:
        lines.append("没有匹配（只搜字面关键词；可换词或调大 days）")
        return "\n".join(lines)
    lines.append("命中 %d 条%s：" % (len(hits),
                                   "（共 %d，已截断）" % total
                                   if total > len(hits) else ""))
    for h in hits:
        when = time.strftime("%Y-%m-%d %H:%M",
                             time.localtime(float(h.get("mtime") or 0)))
        lines.append("  %s/%s · %s · %s"
                     % (h.get("workspace"), h.get("session"),
                        h.get("role"), when))
        for ln in hit_lines(h):
            lines.append(ln)
    text_out = "\n".join(lines)
    if len(text_out) > MAX_OUTPUT:
        text_out = text_out[:MAX_OUTPUT - 20] + "\n…（输出已截断）"
    return text_out

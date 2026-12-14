# -*- coding: utf-8 -*-
"""CKG 检索：按自然语言/代码片段在本地向量库里找回相关代码块。

为什么查询也要 set_local_only(True)
------------------------------------
被检索的文本往往就是**用户正在写的源码片段**（"帮我看看 calculate 怎么调"）。
如果查询走远端 /embeddings，等于把源码从「写」这条路又漏出去一次。
所以查询期间同样强制本地嵌入，结束后还原 —— 与 build.py 同一套保证。

零命中不是错误：新项目还没建库时必然零命中，调用方应提示「先建库」，
而不是报错吓人。
"""
from .. import config
from ..llm import embeddings
from ..storage import vector
from . import store


def _split_key(key):
    """`<relpath>:<start>-<end>` -> (relpath, "start-end")。

    rsplit 而不是 split：路径里可能带冒号（Windows 盘符、奇怪的文件名），
    从右边切才切得准。
    """
    k = key or ""
    if ":" not in k:
        return k, ""
    path, _, rng = k.rpartition(":")
    return path, rng


def query(text, name="default", top_k=None, max_chars=None, rerank=True):
    """检索代码块。

    参数
    ----
    text      : 查询文本（自然语言或代码片段）
    name      : 索引名
    top_k     : 召回条数，None 取 config.CKG_TOP_K
    max_chars : 字符预算，None/0 表示不截断（工具与 CLI 会传 config.CKG_MAX_CHARS）
    rerank    : [2026-10-31 P2] 默认在余弦召回后按 BM25 + 来源权重重排；
                传 False 保留旧的纯余弦顺序。

    返回
    ----
    {"hits":[{"key","path","range","name","kind","score","text"}],
     "chars":N, "ok":bool, "name":str[,"error":str,"empty":bool]}

    本函数**永不抛异常**。出错时 hits 为空、error 有值。
    """
    nm = store.safe_name(name)
    try:
        k = int(top_k or 0) or int(getattr(config, "CKG_TOP_K", 5) or 5)
    except (TypeError, ValueError):
        k = 5
    k = max(1, min(k, 50))          # 上限 50：一次召回太多等于把上下文倒进去
    out = {"name": nm, "hits": [], "chars": 0, "ok": False}

    prev_local = embeddings.is_local_only()
    embeddings.set_local_only(True)
    try:
        if not (text or "").strip():
            out["error"] = "查询文本为空"
            return out
        # 清单不存在 = 还没建库。这里提前返回一句人话，比让模型看到
        # 「0 命中」然后自己猜原因要好。
        # 注意：这**不算 error**（没建库是正常状态，不是故障），所以放 note；
        # 调用方按 note 提示用户去建库即可。
        if not store.status(nm).get("manifest"):
            out["empty"] = True
            out["note"] = "索引 %s 还没有建库（先跑 ckg_build 或 /ckg build）" % nm
            out["ok"] = True
            return out
        rows = vector.search(text, scope=store.scope_of(nm), top_k=k)
        hits = []
        for _scope, key, txt, score in rows:
            path, rng = _split_key(key)
            hits.append({
                "key": key,
                "path": path,
                "range": rng,
                "name": (txt or "").split("\n", 1)[0][:120],
                "kind": "",
                "score": float(score),
                "text": txt or "",
            })
        # 头部标签里带 kind（chunker 写的第一行是 "[kind] name"），
        # 解析出来给调用方做展示/过滤，省得再存一份冗余字段。
        for h in hits:
            first = (h["text"].split("\n", 1)[0] if h["text"] else "")
            if first.startswith("[") and "]" in first:
                h["kind"] = first[1:first.index("]")]
                h["name"] = first[first.index("]") + 1:].strip() or h["name"]
            else:
                h["kind"] = "block" if h["name"] else ""
        if rerank and len(hits) > 1:
            try:
                from ..knowledge.rerank import rerank as _rr
                ranked = _rr(text, [{"text": h["text"], "score": h["score"],
                                     "source": h["key"], "ts": None}
                                    for h in hits], top_k=k)
                by_key = {h["key"]: h for h in hits}
                ordered = []
                for item in ranked:
                    h = by_key.get(item.get("source"))
                    if h is None:
                        continue
                    h["cosine"] = h.get("score")
                    h["score"] = float(item.get("rerank_score") or 0.0)
                    ordered.append(h)
                if ordered:
                    hits = ordered
            except Exception as _e:                        # noqa: BLE001
                from ..quiet import note as _qnote
                _qnote(_e, "ckg/query:rerank")
        out["hits"] = _truncate(hits, max_chars)
        out["chars"] = sum(len(h["text"]) for h in out["hits"])
        out["ok"] = True
    except Exception as e:                          # noqa: BLE001
        out["error"] = "%s: %s" % (type(e).__name__, e)
        out["hits"] = []
        out["chars"] = 0
    finally:
        embeddings.set_local_only(prev_local)
    return out


def _truncate(hits, max_chars):
    """按字符预算裁剪命中文本（按分数从高到低依次装，装不下就截）。

    为什么截「文本」而不是直接丢掉整条命中：保住文件名/行号/分数，
    模型至少知道「这里有一处相关实现」，需要时能自己去读文件。
    """
    try:
        budget = int(max_chars or 0)
    except (TypeError, ValueError):
        budget = 0
    if budget <= 0:
        return hits
    kept = []
    used = 0
    for h in hits:
        if used >= budget:
            break
        room = budget - used
        t = h["text"] or ""
        if len(t) > room:
            t = t[:room] + "\n…（已截断）"
        h = dict(h)
        h["text"] = t
        kept.append(h)
        used += len(t)
    return kept


def format_hits(result, indent="  "):
    """命中列表 -> 可读文本。CLI 与工具共用，保证两处格式一致。"""
    hits = (result or {}).get("hits") or []
    if not hits:
        return ""
    lines = []
    for h in hits:
        lines.append("%s%s  %.3f  %s"
                     % (indent, h.get("key", ""), h.get("score", 0.0),
                        h.get("name", "")))
    return "\n".join(lines)

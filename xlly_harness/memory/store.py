"""统一的记忆库门面：一个入口看清「有什么 / 存了多少 / 该怎么写」。

问题背景
--------
XLLY 的记忆被拆成 6 套机制、9 个库，各自一个库、各有一套 API：

    分层记忆   memory/layers.py     memory.db    save / load / recall     键值 + 四层作用域
    长期事实   memory/longterm.py   longterm.db  remember / recall         词频相关度 + 时间衰减
    情节记忆   memory/episodic.py   episodic.db  remember / recall         重要性 + 衰减
    向量库     storage/vector.py    vectors.db   upsert / search           语义近似
    知识库     memory/rag.py        rag.db       index_file / search       文档切块 + 向量
    用户模型   memory/user_model/   user_model.db learn_user / build_context
    关系图     memory/graph.py      memory_graph.db recall / snapshot      实体 + 1-hop 关系

拆开本身没错（每种记忆的检索语义不同，混在一张表里反而两边都不好用）。
真问题在**调用方**：写入时没人告诉他「这件事该进哪一套」，于是实测出现了
longterm.db 写完实现、接进 prompt、配置开关齐全，但 entries 一直是 0 行——
功能是通的，只是从来没人往里写。

本模块只做三件事，**不替换任何现有实现**（现有调用方不受影响）：

1. ``health()``  —— 复用 memory.schema 的体检结果，给每个库一个结论；
2. ``stats()``   —— 每个库每张表的真实行数，一眼看出哪个是空的；
3. ``remember()``/``recall_all()`` —— 按「记忆类型」路由到正确的库，
   跨库召回时按来源分组返回（不硬比分数：各库分数量纲不同，混排会骗人）。

分数量纲必须诚实
----------------
- episodic：``importance + 访问加分 - 时间衰减``，约 0~2；
- longterm：词频相关度（TF/IDF 风格）乘权重，无固定上限；
- vectors / rag：余弦相似度，0~1。

所以 ``recall_all()`` **不做跨库总分排序**，只按来源分组、组内排序。
把它们放一起比大小是错的，写出来免得日后被当成 bug 改掉。
"""
from __future__ import annotations

from ..quiet import note as _qnote

# 记忆类型 -> 落到哪套机制。写在这里是为了让「该写哪」有唯一答案。
KIND_ROUTES = {
    "fact": "longterm",      # 稳定的事实/约定，之后要按相关度注入上下文
    "episode": "episodic",   # 发生过的某件事，带重要性、会随时间淡出
    "kv": "layers",          # 明确的键值偏好（要能精确取回来）
}


# ---------------------------------------------------------------------------
# 体检与统计
# ---------------------------------------------------------------------------
def health():
    """结构体检（转调 schema.check），返回精简结论。

    返回 ``{"ok": bool, "problems_total": int, "dbs": {库: {ok, problems, conflict_rows}}}``
    """
    from . import schema
    rep = schema.check()
    out = {"ok": True, "problems_total": rep.get("problems_total", 0), "dbs": {}}
    for name, info in rep.get("dbs", {}).items():
        conflict_rows = 0
        for n in (info.get("conflict_tables") or {}).values():
            if isinstance(n, int):
                conflict_rows += n
        out["dbs"][name] = {
            "ok": info.get("ok", False),
            "problems": info.get("problems", []),
            "conflict_rows": conflict_rows,
        }
        if not info.get("ok"):
            out["ok"] = False
    return out


def stats():
    """每个库每张表的真实行数（只读）。

    返回 ``{库: {"tables": {表: 行数}, "conflict": {表: 行数}, "total_rows": int}}``
    """
    from . import schema
    rep = schema.check()
    out = {}
    for name, info in rep.get("dbs", {}).items():
        tables, total = {}, 0
        for tname, tinfo in (info.get("tables") or {}).items():
            rows = tinfo.get("rows")
            tables[tname] = rows
            if isinstance(rows, int):
                total += rows
        out[name] = {
            "tables": tables,
            "conflict": info.get("conflict_tables") or {},
            "total_rows": total,
            "exists": info.get("exists", False),
        }
    return out


def empty_stores():
    """返回「已建好但一条数据都没有」的库/表清单 —— 这类通常是接线漏了。"""
    empties = []
    for db, info in stats().items():
        if not info.get("exists"):
            continue
        for tname, rows in info["tables"].items():
            if rows == 0:
                empties.append("%s.%s" % (db, tname))
    return empties


# ---------------------------------------------------------------------------
# 写入路由
# ---------------------------------------------------------------------------
def remember(text, kind="fact", scope=None, importance=0.5, tags="", layer=None,
             key=None, workspace=None, session=None):
    """按记忆类型写到正确的库。

    kind:
        ``fact``    长期事实 -> longterm.remember（之后按相关度注入）
        ``episode`` 某件事   -> episodic.remember（带重要性，会淡出）
        ``kv``      键值偏好 -> layers.save（需同时给 layer 与 key）

    [2026-10-31 用户「记忆库⊃工作区库⊃会话库」] ``workspace`` / ``session``
    把条目挂到层级上，定向检索时能精确取到（不传 = 该层全局事实）。

    返回 ``{"stored": True, "target": "longterm", ...}``；失败时 ``stored=False``
    并带 ``error``（不吞异常，也不假装写成功）。
    """
    text = (text or "").strip()
    if not text:
        return {"stored": False, "error": "内容为空"}

    target = KIND_ROUTES.get(kind)
    if target is None:
        return {"stored": False,
                "error": "未知记忆类型 %r（可选：%s）" % (kind, ", ".join(KIND_ROUTES))}

    try:
        if target == "longterm":
            from . import longterm
            longterm.remember(text, kind="fact", tags=tags, scope=scope,
                              workspace=workspace, session=session)
            return {"stored": True, "target": "longterm", "kind": "fact"}

        if target == "episodic":
            from . import episodic
            episodic.init()
            episodic.remember(text, detail="", scope=scope,
                              importance=float(importance),
                              workspace=workspace, session=session)
            return {"stored": True, "target": "episodic", "kind": "episode"}

        if target == "layers":
            if not layer or not key:
                return {"stored": False, "error": "kv 类型必须同时给 layer 与 key"}
            from . import layers
            layers.save(layer, key, text)
            return {"stored": True, "target": "layers", "layer": layer, "key": key}
    except Exception as e:  # noqa: BLE001 —— 写失败必须让调用方看见
        _qnote(e, "memory/store.py:remember")
        return {"stored": False, "target": target, "error": str(e)}

    return {"stored": False, "error": "内部路由错误"}


# ---------------------------------------------------------------------------
# 跨库召回
# ---------------------------------------------------------------------------
def _from_episodic(query, top):
    from . import episodic
    episodic.init()
    rows = episodic.recall(query, limit=top) or []
    return [{"source": "episodic", "score": float(s),
             "text": "%s —— %s" % (summ or "", det or ""),
             "scope": sc, "ref": eid}
            for (s, eid, sc, summ, det) in rows]


def _from_longterm(query, top):
    from . import longterm
    rows = longterm.recall(query, top=top) or []
    out = []
    for r in rows:
        out.append({"source": "longterm", "score": float(r.get("score", 0) or 0),
                    "text": str(r.get("text") or ""),
                    "scope": r.get("scope"), "ref": r.get("id")})
    return out


def _from_layers(query, top):
    from . import layers
    rows = layers.recall(query, limit=top) or []
    return [{"source": "layers", "score": 0.0,
             "text": "%s = %s" % (k, v), "scope": sc, "ref": k}
            for (sc, k, v) in rows]


def _from_vectors(query, top):
    from ..storage import vector
    vector.init()
    rows = vector.search(query, all_scopes=True, top_k=top) or []
    out = []
    for r in rows:
        try:
            score, scope, key, text = r[0], r[1], r[2], r[3]
        except (TypeError, IndexError):
            continue
        out.append({"source": "vectors", "score": float(score),
                    "text": str(text), "scope": scope, "ref": key})
    return out


def _from_rag(query, top):
    from . import rag
    rag.init()
    rows = rag.search(query, top_k=top) or []
    out = []
    for r in rows:
        if isinstance(r, dict):
            out.append({"source": "rag", "score": float(r.get("score", 0) or 0),
                        "text": str(r.get("text") or ""),
                        "scope": r.get("doc_path"), "ref": r.get("doc_path")})
        elif isinstance(r, (list, tuple)) and len(r) >= 2:
            out.append({"source": "rag", "score": float(r[0]),
                        "text": str(r[1]), "scope": None, "ref": None})
    return out


_SOURCES = {
    "episodic": _from_episodic,
    "longterm": _from_longterm,
    "layers": _from_layers,
    "vectors": _from_vectors,
    "rag": _from_rag,
}


def recall_all(query, top=5, sources=None):
    """跨库召回，**按来源分组**返回。

    返回 ``{"query": q, "groups": {来源: [命中...]}, "errors": {来源: 原因}}``。

    刻意不做跨库总排序：六个库的分数量纲互不可比（见模块 docstring）。
    单个来源出错只记进 ``errors``，不影响其它来源。
    """
    use = list(sources) if sources else list(_SOURCES)
    groups, errors = {}, {}
    for name in use:
        fn = _SOURCES.get(name)
        if fn is None:
            errors[name] = "未知来源"
            continue
        try:
            groups[name] = fn(query, top)
        except Exception as e:  # noqa: BLE001 —— 一个库坏了不该让整次召回失败
            _qnote(e, "memory/store.py:recall_all:%s" % name)
            errors[name] = str(e)
    return {"query": query, "groups": groups, "errors": errors}


def format_recall(result, max_chars=1200):
    """把 recall_all 的结果排成能直接塞进上下文的文本。"""
    lines = []
    for name, hits in (result.get("groups") or {}).items():
        if not hits:
            continue
        lines.append("## %s（%d 条）" % (name, len(hits)))
        for h in hits:
            txt = (h.get("text") or "").strip().replace("\n", " ")
            if len(txt) > 160:
                txt = txt[:157] + "..."
            lines.append("- %s" % txt)
    for name, err in (result.get("errors") or {}).items():
        lines.append("## %s（取不到：%s）" % (name, err))
    out = "\n".join(lines).strip()
    return out[:max_chars] if max_chars else out


# ---------------------------------------------------------------------------
# CLI：python -m xlly_harness.memory.store [--stats] [--health] [--query 文本]
# ---------------------------------------------------------------------------
def _main(argv=None):
    import argparse
    import json

    ap = argparse.ArgumentParser(prog="memory.store",
                                 description="记忆库统一门面（默认只读）")
    ap.add_argument("--stats", action="store_true", help="各库各表行数（默认动作）")
    ap.add_argument("--health", action="store_true", help="结构体检")
    ap.add_argument("--query", default="", help="跨库召回一个关键词")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(argv)

    if args.health:
        data = health()
    elif args.query:
        data = recall_all(args.query)
    else:
        data = stats()

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())

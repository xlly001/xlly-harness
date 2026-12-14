import json

from .registry import tool
from ..state import STATE
from ..quiet import note as _qnote


def _mem():
    """惰性导入记忆库（[2026-11-09] 冷启动优化）。

    storage.memory 会连带拉起 sqlite3，实测给工具注册表冷启动加 ~13ms；
    只有真正读写记忆时才需要。
    """
    from ..storage import memory
    return memory


def _vec():
    """惰性导入向量检索（同上，避免冷启动期连带 import storage.vector）。"""
    from ..storage import vector
    return vector


@tool("remember",
      "把长期信息存进记忆库。四层可选，默认对话层："
      "user=用户本人偏好（跨项目成立，如回答风格）；"
      "project=这个项目的事实（如技术栈、约定）；"
      "workspace=当前这件事的进展；"
      "session=本轮的临时信息（开新对话就没了）。"
      "选对层很重要：写在 session 的东西换个对话就找不到。"
      "layer=auto 时按内容自动建议层（会说明理由）；写入前会自动提示"
      "「已有相似记忆」，避免同一件事写多份。",
      {"key": {"type": "string"}, "value": {"type": "string"},
       "layer": {"type": "string"}},
      ["key", "value"])
def _remember(key, value, layer="session"):
    try:
        from ..memory import layers as _LY
    except Exception:
        _mem().set_(key, value)
        return "已记住（对话 %s）：%s" % (STATE["session"], key)

    lay = (layer or "session").strip().lower()
    # 旧名兼容：global->user，conversation->session
    lay = {"global": "user", "conversation": "session", "chat": "session",
           "ws": "workspace", "proj": "project"}.get(lay, lay)
    # [2026-11-03 写入分层助手] auto：按内容建议层（写入前先算相似记忆，
    # 写完再算会把自己算进去）。
    auto_note = ""
    try:
        from ..memory import layer_hint as _LH
        if lay in ("", "auto", "建议", "hint"):
            sug = _LH.suggest_layer(key, value)
            lay = sug["layer"]
            auto_note = "（按内容自动选层：%s，置信度 %.2f）" % (
                sug["layer"], sug["confidence"])
        sim = _LH.similar_memories(key, value, limit=3)
    except Exception:                                        # noqa: BLE001
        sim = []
    if lay not in _LY.LAYERS:
        return ("[!!] 未知的层：%s。可选：user / project / workspace / session"
                "（或 auto 自动建议）" % layer)
    sc = _LY.save(lay, key, value)
    if str(sc).startswith("[!!]"):
        return sc
    msg = "已记住（%s层 %s）：%s%s" % (_LY.LAYER_LABEL[lay], sc, key, auto_note)
    if sim:
        msg += "\n提示：已有相似记忆（可能是重复）：" + "；".join(
            "%s@%s（%s）" % (it["key"], it["scope"], it["reason"]) for it in sim[:2])
    return msg


@tool("memory_layer_hint",
      "记忆写入前的分层建议：按内容推荐 user/project/workspace/session 层，"
      "并列出库里已有的相似记忆（避免重复写、写错层）。只读，不写库。",
      {"key": {"type": "string"}, "value": {"type": "string"}},
      ["key"])
def _memory_layer_hint(key, value=""):
    try:
        from ..memory import layer_hint as _LH
        return _LH.hint_text(key, value)
    except Exception as e:                                   # noqa: BLE001
        return "[异常] 分层建议不可用：%s: %s" % (type(e).__name__, e)


@tool("memory_hygiene",
      "记忆库卫生审计（只读）：重复 key（多份互相打架）、层级可疑（内容更像"
      "别的层）、长期未更新、空值条目。只给建议，不自动删。",
      {"limit": {"type": "integer"}}, [])
def _memory_hygiene(limit=10):
    try:
        from ..memory import audit as _A
        return _A.format_text(_A.run(limit=limit), limit=limit)
    except Exception as e:                                   # noqa: BLE001
        return "[异常] 记忆审计不可用：%s: %s" % (type(e).__name__, e)


@tool("memory_move",
      "把一条记忆显式迁移到更合适的层（按 /memory audit 或 memory_hygiene 的"
      "建议）。默认 dry_run=true 只预览；确认要改时传 dry_run=false。"
      "需要 from_scope（审计输出里的原 scope，如 session:main）。",
      {"key": {"type": "string"}, "from_scope": {"type": "string"},
       "to_layer": {"type": "string"}, "dry_run": {"type": "boolean"}},
      ["key", "from_scope", "to_layer"])
def _memory_move(key, from_scope, to_layer, dry_run=True):
    try:
        from ..memory import remediate as _R
        res = _R.move(key, from_scope, to_layer, dry_run=dry_run)
    except Exception as e:                                   # noqa: BLE001
        return "[异常] 迁移失败：%s: %s" % (type(e).__name__, e)
    if not res.get("ok"):
        return "[!!] %s" % res.get("error", "迁移失败")
    if res.get("dry_run"):
        return "[预览] %s（确认后传 dry_run=false 执行）" % res.get("would")
    return "[ok] %s" % res.get("done")


@tool("recall",
      "按关键词搜索记忆，四层全查（对话->工作区->项目->用户，越具体越前）。"
      "例如：我之前说过什么、这个项目有什么约定。",
      {"query": {"type": "string"}, "layer": {"type": "string"}}, ["query"])
def _recall(query, layer=""):
    try:
        from ..memory import layers as _LY
        use = [layer.strip().lower()] if layer and layer.strip() else None
        rows = _LY.recall(query, layers=use)
        if rows:
            out = []
            for sc, k, v in rows:
                tag = sc.split(":")[0] if ":" in sc else (
                    "user" if sc == "global" else "session")
                out.append("[%s] %s: %s" % (_LY.LAYER_LABEL.get(tag, tag), k, v))
            return "\n".join(out)
    except Exception as _e:
        _qnote(_e, "tools/memory_tools.py:52")
    # 垫片：四层模块不可用时退回旧行为
    rows = _mem().search(query) + _mem().search(query, scope="global")
    seen, out = set(), []
    for sc, k, v in rows:
        if (sc, k) in seen:
            continue
        seen.add((sc, k))
        out.append(f"[{sc}] {k}: {v}")
    return "\n".join(out) if out else "(无匹配)"


@tool("memory_graph",
      "查看记忆关系图：给一个文件/配置/工具名，返回相关的实体（1-hop 展开）；"
      "不给 query 时返回整张图的快照；给 delete 可按名字删掉一个污染实体及其关系。",
      {"query": {"type": "string"}, "limit": {"type": "integer"},
       "delete": {"type": "string"}}, [])
def _memory_graph(query="", limit=20, delete=""):
    from ..memory import graph
    try:
        if str(delete or "").strip():
            ok = graph.delete_entity(str(delete).strip())
            return (("已删除关系图实体：%s" % delete) if ok
                    else ("关系图里没有：%s" % delete))
        lim = max(1, int(limit or 20))
        if str(query or "").strip():
            rows = graph.recall(query, session=STATE.get("session"), limit=lim)
            if not rows:
                return "(关系图里没有匹配)"
            return json.dumps(rows, ensure_ascii=False, indent=1)
        return json.dumps(graph.snapshot(lim), ensure_ascii=False, indent=1)
    except Exception as e:                                   # noqa: BLE001
        _qnote(e, "tools/memory_tools:memory_graph")
        return f"[关系图读取失败] {e}"


@tool("recall_semantic", "按语义搜索记忆，不要求关键词完全匹配。",
      {"query": {"type": "string"}, "top_k": {"type": "integer"}}, ["query"])
def _recall_sem(query, top_k=5):
    # [2026-11-03 检索质量] 原来只搜「当前会话 scope + global」，而 remember 的
    # 四层（user/project/workspace/session）各写各的 scope —— 换个会话/工作区后，
    # 用户偏好与项目约定在语义搜索里**完全搜不到**。现在按四层 scope 全搜。
    scopes = ["global"]
    try:
        from ..memory import layers as _LY
        for _ly in _LY.LAYERS:
            _sc = _LY.scope_of(_ly)
            if _sc and _sc not in scopes:
                scopes.append(_sc)
    except Exception:                                        # noqa: BLE001
        scopes.insert(0, STATE["session"])
    merged = {}
    for sc in scopes:
        try:
            results = _vec().search(query, scope=sc, top_k=top_k) or []
        except Exception:                                    # noqa: BLE001
            results = []
        for rsc, k, t, score in results:
            key = (rsc, k)
            if key not in merged or merged[key][1] < score:
                merged[key] = (t, score, rsc)
    top = sorted(merged.values(), key=lambda x: x[1], reverse=True)[:top_k]
    if not top:
        return "(无匹配)"
    return "\n".join(f"[{rsc}] {t}  (相似度 {score:.2f})"
                     for t, score, rsc in top)


@tool("forget",
      "删除记忆。默认删对话层（session）；要删别的层传 layer。"
      "早期版本写在裸会话名 / global 下的老数据会一并清理。"
      "删不到时会如实说「没找到」而不是报成功。",
      {"key": {"type": "string"},
       "layer": {"type": "string",
                 "description": "user / project / workspace / session，默认 session"}},
      ["key"])
def _forget(key, layer="session"):
    """删除一条记忆，并**按实际删掉的行数**如实汇报。

    [2026-10-05 fix] 原实现直接调 `memory.delete(key)`：默认 scope 是
    `STATE["session"]`（裸会话名），而 `remember` 写的是分层 scope
    （`session:<名字>`）—— WHERE 永不匹配，删 0 行，却无条件返回「已删除」。
    实测（隔离数据副本）：remember → recall 找得到 → forget 回「已删除」
    → recall 仍然找得到，库里那行原封不动。
    现在走 `layers.delete()`（与读同口径、覆盖历史遗留 scope），行数为 0 时
    如实说没找到并提示换层。
    """
    from ..memory import layers as _LY
    lay = (layer or "session").strip().lower()
    if lay not in _LY.LAYERS:
        return "[错误] 未知的层：%s（可选：%s）" % (layer, " / ".join(_LY.LAYERS))
    try:
        n = _LY.delete(lay, key)
    except Exception as e:
        return "[错误] 删除失败：%s: %s" % (type(e).__name__, e)
    label = _LY.LAYER_LABEL.get(lay, lay)
    if n > 0:
        return "已删除：%s（%s层，%d 条）" % (key, label, n)
    return ("没找到：%s（%s层，0 条）。它可能记在别的层 —— "
            "用 memory_layers 看看各层有什么，或传 layer=user/project/workspace 再试。"
            % (key, label))


@tool("db_query",
      "记忆库是分层数据库：记忆库 ⊃ 工作区库 ⊃ 会话库。按需**定向**查询，"
      "不要每轮全量读、也不要一次全读。"
      "query 为空时返回数据库总览/层级树（各库条数 + 工作区→会话清单）；"
      "level 限定层级：auto=当前会话/工作区优先（默认）、user=用户、"
      "project=项目、workspace=指定工作区、session=指定会话、all=查个遍。"
      "workspace/session 可指定别的库（默认当前）。"
      "as_json=true 返回结构化 JSON（带 id/scope/workspace/session，"
      "便于再按 id 精确操作）。",
      {"query": {"type": "string"},
       "level": {"type": "string"},
       "workspace": {"type": "string"},
       "session": {"type": "string"},
       "top": {"type": "integer"},
       "as_json": {"type": "boolean"}}, [])
def _db_query(query="", level="", workspace="", session="", top=5,
              as_json=False):
    """分层数据库查询：只读，不写库（写用 remember / episode_remember）。"""
    import json as _json
    from ..memory import layers as _LY
    lvl = str(level or "").strip().lower() or "auto"
    if lvl not in ("auto", "all", "user", "project", "workspace", "session"):
        return ("[错误] level 可选：auto / user / project / workspace / "
                "session / all")
    q = str(query or "").strip()
    if not q:
        return _db_overview(lvl, ws=str(workspace or ""),
                            sn=str(session or ""), as_json=bool(as_json))
    top = max(1, min(int(top or 5), 20))
    try:
        nm = _LY.names()
    except Exception:                                        # noqa: BLE001
        nm = {"session": "main", "workspace": "default", "project": "project"}
    ws = str(workspace or "") or nm.get("workspace", "default")
    sn = str(session or "") or nm.get("session", "main")
    pn = str(workspace or "") or nm.get("project", "project")
    if lvl in ("auto", "all"):
        scopes = ["session:%s" % sn, sn, "workspace:%s" % ws,
                  "project:%s" % pn, "project", "user", "global"]
    elif lvl == "user":
        scopes = ["user", "global"]
    elif lvl == "project":
        scopes = ["project:%s" % pn, "project"]
    elif lvl == "workspace":
        scopes = ["workspace:%s" % ws]
    else:
        scopes = ["session:%s" % sn, sn]
    # 层级过滤（传给底层库，而不是拿回来越滤越少）：
    # workspace 层只带 ds 本身；auto/session 带当前工作区+会话；user/project 不带。
    f_ws = ws if lvl in ("auto", "all", "workspace", "session") else None
    f_sn = sn if lvl in ("auto", "all", "session") else None

    data = {"ok": True, "query": q, "level": lvl, "workspace": ws,
            "session": sn, "kv": [], "longterm": [], "episodic": []}
    # ① 键值分层记忆（能精确按工作区/会话名定位）
    try:
        from ..storage import memory as _M
        for sc in scopes:
            rows = _M.search(q, scope=sc) or []
            for _sc2, k, v in rows[:top]:
                data["kv"].append({"scope": sc, "key": k,
                                   "value": str(v)[:400]})
    except Exception as _e:                                  # noqa: BLE001
        _qnote(_e, "tools/memory_tools:db_query:kv")
    # ② 长期事实库（挂工作区/会话；NULL = 该层全局事实）
    try:
        from ..memory import longterm as _LT
        for p in (_LT.recall(q, top=top,
                             scope=None if lvl in ("auto", "all") else lvl,
                             workspace=f_ws, session=f_sn) or []):
            data["longterm"].append({
                "id": int(p.get("id") or 0),
                "scope": str(p.get("scope") or ""),
                "workspace": str(p.get("workspace") or ""),
                "session": str(p.get("session") or ""),
                "text": str(p.get("text") or "")[:400],
                "score": float(p.get("score") or 0)})
    except Exception as _e:                                  # noqa: BLE001
        _qnote(_e, "tools/memory_tools:db_query:longterm")
    # ③ 情节记忆（挂会话；定向时带上当前工作区/会话的条目）
    if lvl in ("auto", "all", "session"):
        try:
            from ..memory import episodic as _EP
            _EP.init()
            for s, eid, sc, summ, det in (
                    _EP.recall(q, scope=sn, limit=top,
                               workspace=f_ws if lvl != "session" else None,
                               session=sn) or []):
                data["episodic"].append({
                    "id": int(eid or 0), "scope": str(sc or ""),
                    "session": sn, "summary": str(summ or "")[:300],
                    "detail": str(det or "")[:200],
                    "score": round(float(s), 3)})
        except Exception as _e:                              # noqa: BLE001
            _qnote(_e, "tools/memory_tools:db_query:episodic")
    data["counts"] = {"kv": len(data["kv"]),
                      "longterm": len(data["longterm"]),
                      "episodic": len(data["episodic"])}
    if as_json:
        return _json.dumps(data, ensure_ascii=False, indent=1)
    out = ["【db_query】level=%s · 工作区=%s · 会话=%s" % (lvl, ws, sn)]
    if data["kv"]:
        out.append("## 键值分层记忆")
        for it in data["kv"][:top * 2]:
            out.append("- [%s] %s = %s" % (it["scope"], it["key"],
                                           it["value"][:160]))
    if data["longterm"]:
        out.append("## 长期事实")
        for it in data["longterm"][:top]:
            where = ("ws=%s" % it["workspace"]) if it["workspace"] else "全局"
            if it["session"]:
                where += " sn=%s" % it["session"]
            out.append("- #%d [%s/%s] %s（%.2f）"
                       % (it["id"], it["scope"], where,
                          it["text"][:160], it["score"]))
    if data["episodic"]:
        out.append("## 情节记忆")
        for it in data["episodic"][:top]:
            out.append("- #%d [%s] %.2f %s"
                       % (it["id"], it["scope"], it["score"],
                          (it["summary"] + " " + it["detail"])[:180]))
    if not (data["kv"] or data["longterm"] or data["episodic"]):
        return "（%s 层没有命中：%s）" % (lvl, q)
    return "\n".join(out)


def _db_overview(level="auto", ws="", sn="", as_json=False):
    """数据库总览：库条数 + 工作区→会话层级树（只读）。"""
    import json as _json
    from ..memory import layers as _LY
    try:
        nm = _LY.names()
    except Exception:                                        # noqa: BLE001
        nm = {"session": "main", "workspace": "default"}
    ws = ws or nm.get("workspace", "default")
    sn = sn or nm.get("session", "main")
    data = {"ok": True, "hierarchy": "记忆库 ⊃ 工作区库 ⊃ 会话库",
            "current": {"workspace": ws, "session": sn},
            "databases": {}, "workspaces": []}
    try:
        from ..memory import store as _MS
        st = _MS.stats()
        for db, info in st.items():
            if info.get("exists"):
                data["databases"][db] = int(info.get("total_rows") or 0)
    except Exception as _e:                                  # noqa: BLE001
        _qnote(_e, "tools/memory_tools:db_overview:stats")
    try:
        from ..storage import sessions as _SS
        for w in _SS.list_workspaces():
            metas = _SS.list_sessions_meta(w) or []
            data["workspaces"].append({
                "name": w, "current": w == ws,
                "sessions": [{"name": str(m.get("name") or m),
                              "updated": float(m.get("updated") or 0),
                              "size": int(m.get("size") or 0)}
                             for m in metas]})
    except Exception as _e:                                  # noqa: BLE001
        _qnote(_e, "tools/memory_tools:db_overview:workspaces")
    if as_json:
        return _json.dumps(data, ensure_ascii=False, indent=1)
    lines = ["记忆库 ⊃ 工作区库 ⊃ 会话库（数据库，按需查询；"
             "上下文里只有当前会话）"]
    for db, n in data["databases"].items():
        lines.append("- %-16s %6d 行" % (db, n))
    lines.append("")
    lines.append("工作区库 %d 个（当前 %s / 会话 %s）："
                 % (len(data["workspaces"]), ws, sn))
    for w in data["workspaces"]:
        names = "、".join(s["name"] for s in w["sessions"][:8])
        tail = " …" if len(w["sessions"]) > 8 else ""
        lines.append("  [%s] %s：会话 %d 个%s"
                     % ("*" if w["current"] else " ", w["name"],
                        len(w["sessions"]),
                        ("（%s%s）" % (names, tail)) if names else ""))
    return "\n".join(lines)


# ── 情节记忆 ──────────────────────────────────
@tool("episode_remember",
      "把一件事记成情节记忆，带重要性权重。importance 0.0~1.0，越高越重要。",
      {"summary": {"type": "string"}, "detail": {"type": "string"},
       "importance": {"type": "number"}}, ["summary"])
def _ep_remember(summary, detail="", importance=0.5):
    from ..memory import episodic
    from ..state import STATE
    episodic.init()
    # [2026-10-31 用户「记忆库⊃工作区库⊃会话库」] 往事挂到工作区+会话上，
    # 定向查某个工作区/会话时能精确取到。
    episodic.remember(summary, detail, scope=STATE["session"],
                      importance=importance,
                      workspace=STATE.get("workspace"),
                      session=STATE["session"])
    return f"已记入情节记忆：{summary}"


@tool("episode_recall",
      "搜索情节记忆。重要的和最近用过的排前面，久不用的自动淡出。",
      {"query": {"type": "string"}, "top_k": {"type": "integer"}}, ["query"])
def _ep_recall(query, top_k=5):
    from ..memory import episodic
    from ..state import STATE
    episodic.init()
    results = episodic.recall(query, scope=STATE["session"], limit=top_k)
    if not results:
        return "(无匹配)"
    return "\n".join(f"[{s:.2f}] {summ}" for s, _, _, summ, _ in results)


@tool("episode_recent", "查看最近的情节记忆。",
      {"limit": {"type": "integer"}}, [])
def _ep_recent(limit=10):
    from ..memory import episodic
    from ..state import STATE
    episodic.init()
    rows = episodic.recent(scope=STATE["session"], limit=limit)
    if not rows:
        return "(空)"
    return "\n".join(f"[{imp}] {summ}" for summ, imp, _ in rows)


@tool("episode_prune", "清理已经衰减到极低分的记忆。", {}, [])
def _ep_prune():
    from ..memory import episodic
    episodic.init()
    n = episodic.prune()
    return f"已清理 {n} 条淡忘的记忆"


@tool("memory_layers",
      "看四层记忆各存了什么：用户 / 项目 / 工作区 / 对话。"
      "想知道某件事记在哪一层、或者新对话为什么没记住东西时用它。",
      {"limit": {"type": "integer"}}, [])
def _memory_layers(limit=12):
    try:
        from ..memory import layers as _LY
    except Exception as e:
        return "[!!] 加载失败：%s" % e
    c = _LY.counts()
    head = "条数：用户 %d / 项目 %d / 工作区 %d / 对话 %d" % (
        c["user"], c["project"], c["workspace"], c["session"])
    return head + "\n\n" + _LY.render_all(limit_each=limit)


@tool("memory_audit",
      "体检整个记忆库：8 个库各有多少条、哪些库/表是空的（空表通常是接线漏了，"
      "写好了却没人往里写）、双向同步留下的冲突表堆了多少行。"
      "问「记忆库怎么样 / 存了多少东西 / 有没有空库」时用它。",
      {"detail": {"type": "boolean"}}, [])
def _memory_audit(detail=False):
    try:
        from ..memory import store as _ST
    except Exception as e:
        return "[!!] 加载失败：%s" % e

    h = _ST.health()
    st = _ST.stats()
    empties = _ST.empty_stores()

    lines = ["记忆库体检：结构问题 %d 处" % h.get("problems_total", 0)]
    total_conflict = 0
    for db, info in st.items():
        rows = info.get("total_rows", 0)
        cf = info.get("conflict", {}) or {}
        cf_rows = sum(v for v in cf.values() if isinstance(v, int))
        total_conflict += cf_rows
        tail = ""
        if cf_rows:
            tail += "  冲突残留 %d 行" % cf_rows
        lines.append("- %-16s %6d 行%s" % (db, rows, tail))
        if detail:
            for t, n in (info.get("tables") or {}).items():
                lines.append("    %-18s %s 行" % (t, "?" if n is None else n))

    if empties:
        lines.append("")
        lines.append("空表（多半是写好了没人往里写）：" + "、".join(empties))
    if total_conflict:
        lines.append("")
        lines.append("同步冲突表合计 %d 行，清理脚本："
                     "python scripts/xlly_clean_conflicts.py（默认只预演）"
                     % total_conflict)
    for db, info in h.get("dbs", {}).items():
        for p in info.get("problems", []):
            lines.append("[!!] %s：%s" % (db, p))
    return "\n".join(lines)

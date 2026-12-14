"""会话 API：列表、切换、删除、历史。"""
from ..storage import sessions
from ..state import STATE
from ..i18n import t as _ti18n


def list_sessions():
    # 与主服务 /v1/sessions 保持同一形状（含 title/msgs/updated），
    # 不再调用不存在的 sessions.list_all()。
    from . import routes_workspaces
    return routes_workspaces.list_sessions_api({})


def create(payload):
    name = (payload.get("name") or "").strip()
    if not name:
        return {"error": _ti18n("api.err.required", field="name")}, 400
    sessions.set_current(name)
    sessions.save([], session=name)
    return {"ok": True, "session": name}


def switch(payload):
    name = (payload.get("name") or "").strip()
    if not name:
        return {"error": _ti18n("api.err.required", field="name")}, 400
    sessions.set_current(name)
    return {"ok": True, "session": name}


def lineage(name=""):
    """GET /v1/sessions/<name>/lineage：父/子关系（分叉树）。"""
    sn = str(name or "").strip()
    if not sn:
        return {"error": _ti18n("session.err.name_required")}, 400
    ws = STATE.get("workspace", "default")
    h = sessions.load(workspace=ws, session=sn)
    if h is None:
        return {"error": _ti18n("session.err.not_found", name=sn)}, 404
    out = sessions.lineage(ws, sn)
    out["exists"] = True
    return out


def lineage_tree():
    """GET /v1/sessions/lineage/tree：整个工作区的分叉树（只读）。"""
    ws = STATE.get("workspace", "default")
    out = sessions.fork_tree(ws)
    out["workspace"] = ws
    return out


def delete(payload):
    name = (payload.get("name") or "").strip()
    if not name:
        return {"error": _ti18n("api.err.required", field="name")}, 400
    if name == STATE.get("session"):
        return {"error": _ti18n("session.err.cannot_delete_current")}, 400
    ok = sessions.delete(name)
    return {"ok": ok}


def history(name=None, workspace=None):
    """GET /v1/history 与 /v1/sessions/<name>/history；workspace 可跨工作区读。"""
    name = name or STATE.get("session", "default")
    ws = workspace or STATE.get("workspace", "default")
    h = sessions.load(workspace=ws, session=name) or []
    return {
        "session": name,
        "messages": [m for m in h if m.get("role") != "system"],
    }


def clear():
    from ..agent.prompt import build_system_prompt
    history = [{"role": "system", "content": build_system_prompt()}]
    sessions.save(history)
    return {"ok": True}


def search_sessions(q="", limit=5, days=0):
    """GET /v1/sessions/search：跨会话正文检索（只读、限量）。"""
    from ..storage import session_search as _ss
    res = _ss.search_hits(q, limit=limit, days=days)
    if res.get("error"):
        return {"error": res["error"]}, 400
    return res


def compact(payload):
    """强制压缩会话历史（会调用模型做摘要；TUI 的 /compact 用这个口）。

    [2026-10-20 新增] 之前 TUI 的错误文案让人用 /compact，但全仓没有这个命令/路由。
    这里复用 agent.compact.compact_history(force=True)：它按"最近一条 user 之前"
    分旧区段，做摘要/指令/结论钉住，最后把 history 原地改成新列表。
    """
    from ..agent.compact import compact_history
    ws = payload.get("workspace") or STATE.get("workspace", "default")
    sn = str(payload.get("session") or STATE.get("session", "main"))
    h = sessions.load(workspace=ws, session=sn) or []
    before = len(h)
    if before <= 2:
        return {"ok": False, "before": before, "after": before,
                "reason": _ti18n("session.err.too_short")}
    try:
        changed = compact_history(h, force=True)
    except Exception as e:                                   # noqa: BLE001
        return {"error": _ti18n("session.err.compress_failed", err=e)}, 500
    after = len(h)
    if not changed:
        return {"ok": False, "before": before, "after": after,
                "reason": _ti18n("session.err.no_compressible")}
    ok, why = sessions.save(h, workspace=ws, session=sn)
    if not ok:
        return {"error": _ti18n("session.err.compress_saved_failed",
                                why=why)}, 500
    return {"ok": True, "before": before, "after": after}


def fork(payload):
    """把会话整份复制成新会话（兼容旧字段 from/to，新字段 source/name）。

    [2026-11-03] 走 sessions.fork_session：原子写 + 标题「（分叉）」+ 血统记录；
    可带 switch=true 复制后切过去。
    """
    ws = payload.get("workspace") or STATE.get("workspace", "default")
    src = str(payload.get("source") or payload.get("from")
              or STATE.get("session", "main")).strip()
    dst = str(payload.get("name") or payload.get("to") or "").strip()
    if not dst:
        return {"error": _ti18n("session.err.to_name_required")}, 400
    at = payload.get("at")
    ok, why = sessions.fork_session(ws, src, dst,
                                    switch=bool(payload.get("switch")),
                                    at_index=at)
    if not ok:
        code = 404 if "源会话不存在" in why else 400
        return {"error": why}, code
    return {"ok": True, "from": src, "to": dst, "session": dst,
            "workspace": ws, "at": at, "lineage": sessions.lineage(ws, dst)}


def _redo_path(ws, sn):
    try:
        return sessions._path(ws, sn) + ".redo.json"
    except Exception:
        return ""


def undo(payload):
    """撤回最近一条用户消息及其后的所有回复（只动对话，不回滚文件）。

    opencode 的 /undo 会连带 git 回滚文件；xlly 这里没有"每轮文件变更清单"，
    所以**只撤回消息**，并在返回里写清 files_reverted=False，不假装回滚了文件。
    撤掉的尾巴写到 `<会话>.redo.json` 供 /redo 恢复。
    """
    from ..utils.io import save_json
    ws = payload.get("workspace") or STATE.get("workspace", "default")
    sn = str(payload.get("session") or STATE.get("session", "main"))
    h = sessions.load(workspace=ws, session=sn) or []
    idx = None
    for i in range(len(h) - 1, -1, -1):
        if isinstance(h[i], dict) and h[i].get("role") == "user":
            idx = i
            break
    if idx is None or idx <= 0:
        return {"ok": False, "reason": _ti18n("session.err.no_user_message_to_undo")}
    tail = h[idx:]
    rp = _redo_path(ws, sn)
    if not rp:
        return {"error": _ti18n("session.err.path_not_found")}, 500
    ok, why = save_json(rp, {"session": sn, "messages": tail})
    if not ok:
        return {"error": _ti18n("session.err.redo_write_failed", why=why)}, 500
    ok, why = sessions.save(h[:idx], workspace=ws, session=sn)
    if not ok:
        return {"error": _ti18n("session.err.undo_save_failed", why=why)}, 500
    return {"ok": True, "removed": len(tail), "kept": idx,
            "files_reverted": False}


def rewind(payload):
    """Claude Code 的 /rewind：回退到第 N 条用户消息之前（只撤对话）。

    与 undo 的区别：undo 只撤最后一条；rewind 可以选任意一条历史用户消息，
    把那条及其后的整段对话撤掉，尾巴仍存 redo 留档（`/redo` 可恢复）。
    """
    from ..utils.io import save_json
    ws = payload.get("workspace") or STATE.get("workspace", "default")
    sn = str(payload.get("session") or STATE.get("session", "main"))
    try:
        n = int(payload.get("before_user") or 0)
    except (TypeError, ValueError):
        n = 0
    h = sessions.load(workspace=ws, session=sn) or []
    users = [i for i, m in enumerate(h)
             if isinstance(m, dict) and m.get("role") == "user"]
    if n < 1 or n > len(users):
        return {"error": _ti18n("session.err.no_nth_user_message", n=n)}, 404
    idx = users[n - 1]
    tail = h[idx:]
    rp = _redo_path(ws, sn)
    if not rp:
        return {"error": _ti18n("session.err.path_not_found")}, 500
    ok, why = save_json(rp, {"session": sn, "messages": tail})
    if not ok:
        return {"error": _ti18n("session.err.redo_write_failed", why=why)}, 500
    ok, why = sessions.save(h[:idx], workspace=ws, session=sn)
    if not ok:
        return {"error": _ti18n("session.err.rewind_save_failed", why=why)}, 500
    return {"ok": True, "removed": len(tail), "kept": idx,
            "before_user": n, "files_reverted": False}


def redo(payload):
    """恢复 /undo 撤掉的尾巴（只恢复消息，不回滚文件）。"""
    from ..utils.io import load_json
    ws = payload.get("workspace") or STATE.get("workspace", "default")
    sn = str(payload.get("session") or STATE.get("session", "main"))
    rp = _redo_path(ws, sn)
    data = load_json(rp, None) if rp else None
    if not isinstance(data, dict) or not data.get("messages"):
        return {"ok": False, "reason": _ti18n("session.err.no_redo_content")}
    h = sessions.load(workspace=ws, session=sn) or []
    msgs = [m for m in data.get("messages") or [] if isinstance(m, dict)]
    h = list(h) + msgs
    ok, why = sessions.save(h, workspace=ws, session=sn)
    if not ok:
        return {"error": _ti18n("session.err.redo_save_failed", why=why)}, 500
    try:
        import os
        os.remove(rp)
    except Exception:
        pass
    return {"ok": True, "restored": len(msgs), "files_reverted": False}

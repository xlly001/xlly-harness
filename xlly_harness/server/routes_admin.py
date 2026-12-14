"""管理 API：队列、记忆、RAG、事件、自我面板。"""
from ..quiet import note as _qnote
from ..i18n import t as _ti18n


def _as_int(v, default=None):
    """宽松取整数。非数字返回 default，绝不抛异常。

    [2026-10-01 fix] 前端/第三方传 "abc" 这类值时，
    原来的 int() 会抛 ValueError，被 BaseHTTPRequestHandler 吞掉后
    直接断连接（客户端只看到 Remote end closed，拿不到任何错误）。
    """
    if v is None or v == "":
        return default
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _as_str(v, default=""):
    """宽松取字符串，非字符串安全转成 str（避免 .strip() 抛 AttributeError）。"""
    if v is None:
        return default
    if isinstance(v, str):
        return v
    return str(v)


def _as_dict(v, default=None):
    """只接受 dict，其它类型返回 default（用于 params/when 这类结构化字段）。"""
    return v if isinstance(v, dict) else (default if default is not None else {})


# ── 事件 ──────────────────────────────────────
def events_recent():
    from ..events.bus import bus
    h = bus().history(limit=50)
    return {"events": [e.to_dict() for e in h]}


def events_publish(payload):
    from ..events import publish
    kind = payload.get("kind", "")
    data = payload.get("data") or {}
    if not kind:
        return {"error": _ti18n("api.err.required", field="kind")}, 400
    n = publish(kind, data, source="api")
    return {"ok": True, "delivered": n}


# ── 主动提醒出件箱（2026-11-03 主动闸门接渠道）──────────────────────
# 触发引擎过门后把提醒落到 <数据根>/proactive_outbox.jsonl（events/channels.py），
# 这里只读暴露给三界面，形成「判定 → 投递 → 可追溯」闭环。
def proactive_outbox(qs=None):
    """最近 N 条主动提醒（?limit=N，1~200，默认 20）。"""
    raw = ""
    try:
        raw = ((qs or {}).get("limit") or ["20"])[0]
    except Exception:                                        # noqa: BLE001
        raw = "20"
    try:
        limit = int(raw)
    except (TypeError, ValueError):
        limit = 20
    limit = max(1, min(200, limit))
    from ..events import channels as _ch
    items = _ch.read(limit=limit)
    return {"items": items, "count": len(items), "path": _ch.outbox_path()}


def proactive_clear(payload=None):
    """清空主动提醒出件箱（显式用户操作；返回是否真的删了）。"""
    from ..events import channels as _ch
    return {"ok": bool(_ch.clear())}


def proactive_stats(qs=None):
    """主动链路可观测性：投递量 + 判定原因分布 + 闸门配额 + webhook 状态。

    [2026-11-03] 用数据回答「闸门是不是太吵/太哑」：
      · outbox = **已过门并投递**的事实（近 7 天逐日）；
      · decisions = **每次判定**的审计（放行/拦下、分数、原因分布、各 kind 放行率）；
      · gate = 当前配额/静默期/门槛；webhook = 外送是否开启。
    原因分布做归一化（把数字折成 #），避免每种分数值各成一类。
    """
    import re as _re
    from datetime import date, timedelta
    from ..events import channels as _ch
    from ..events import decisions as _dec
    rows = _ch.read(limit=10000)
    today = date.today()
    by_day = {}
    for r in rows:
        d = str(r.get("ts") or "")[:10]
        if len(d) == 10:
            by_day[d] = by_day.get(d, 0) + 1
    days = []
    for i in range(6, -1, -1):
        day = (today - timedelta(days=i)).strftime("%Y-%m-%d")
        days.append({"day": day, "count": int(by_day.get(day, 0))})
    gate = {}
    try:
        from ..agents import proactive as _P
        gate = _P.status()
    except Exception:                                        # noqa: BLE001
        gate = {}
    try:
        from .. import config as _c
        events_enabled = bool(getattr(_c, "EVENT_PROACTIVE_ENABLED", False))
    except Exception:                                        # noqa: BLE001
        events_enabled = False
    gs = gate.get("settings") or {}
    quiet = gs.get("quiet")
    if not quiet:
        try:
            quiet = [int(gs.get("quiet_from") or 0), int(gs.get("quiet_to") or 0)]
        except (TypeError, ValueError):
            quiet = []
    # ── 判定审计聚合 ──────────────────────────────
    drows = _dec.read(limit=5000)
    today_s = today.strftime("%Y-%m-%d")
    dec_days = {}
    acts = skips = today_acts = today_skips = 0
    scores = []
    reason_counts = {}
    kind_counts = {}
    for r in drows:
        ts = str(r.get("ts") or "")
        d = ts[:10]
        if d:
            dec_days[d] = dec_days.get(d, 0) + 1
        act = bool(r.get("act"))
        if act:
            acts += 1
        else:
            skips += 1
        if d == today_s:
            if act:
                today_acts += 1
            else:
                today_skips += 1
        sc = r.get("score")
        if isinstance(sc, (int, float)):
            scores.append(float(sc))
        if not act:
            reason = str(r.get("reason") or "").strip() or "（无原因）"
            # 归一化：数字/时间折成 #，让「评分不足（0.2<0.35）」聚成一类
            key = _re.sub(r"[0-9]+(?:\.[0-9]+)?", "#", reason)[:120]
            reason_counts[key] = reason_counts.get(key, 0) + 1
        k = str(r.get("kind") or "") or "（未知）"
        kc = kind_counts.setdefault(k, {"kind": k, "acts": 0, "skips": 0})
        if act:
            kc["acts"] += 1
        else:
            kc["skips"] += 1
    dec_days_list = []
    for i in range(6, -1, -1):
        day = (today - timedelta(days=i)).strftime("%Y-%m-%d")
        dec_days_list.append({"day": day, "count": int(dec_days.get(day, 0))})
    by_reason = sorted(
        ({"reason": k, "count": v} for k, v in reason_counts.items()),
        key=lambda x: -x["count"])[:10]
    by_kind = sorted(kind_counts.values(),
                     key=lambda x: -(x["acts"] + x["skips"]))[:10]
    total_dec = len(drows)
    decisions = {
        "total": total_dec,
        "today": today_acts + today_skips,
        "acts": acts,
        "skips": skips,
        "act_rate": (round(acts / total_dec, 3) if total_dec else None),
        "avg_score": (round(sum(scores) / len(scores), 3) if scores else None),
        "by_reason": by_reason,
        "by_kind": by_kind,
        "days": dec_days_list,
    }
    return {
        "outbox": {
            "total": len(rows),
            "today": int(by_day.get(today_s, 0)),
            "days": days,
        },
        "decisions": decisions,
        "gate": {
            "events_enabled": events_enabled,
            "used_today": int(gate.get("used_today") or 0),
            "remaining": int(gate.get("remaining") or 0),
            "max_per_day": int(gs.get("max_per_day") or 0),
            "quiet": list(quiet or []),
            "min_score": gs.get("min_score"),
            "min_interval_minutes": gs.get("min_interval_minutes"),
        },
        "webhook": {"configured": bool(_ch.webhook_url())},
    }


def eval_last_report(qs=None):
    """最近一次 `xlly eval all` 的结果 + 两份基线（三界面共用）。

    [2026-11-03 评测驱动] 评测产物是文件（<数据根>/eval/eval-all.json），
    这里给 TUI/WebUI 一个只读入口；没跑过就如实说"没有"，不造假数据。
    """
    import json
    import os
    import time
    try:
        from .. import config as _c
        root = _c.ROOT_DIR
    except Exception:                                        # noqa: BLE001
        root = os.getcwd()
    path = os.path.join(root, "eval", "eval-all.json")
    out = {"ok": False, "report": None, "path": path, "baselines": {},
           "hint": _ti18n("admin.eval.run_first")}
    try:
        with open(path, "r", encoding="utf-8") as f:
            rep = json.load(f)
        if isinstance(rep, dict):
            out["ok"] = True
            out["report"] = rep
            out["mtime"] = time.strftime(
                "%Y-%m-%d %H:%M:%S", time.localtime(os.path.getmtime(path)))
            out.pop("hint", None)
    except (OSError, ValueError):
        pass
    try:
        from ..eval import baseline as _bl
        for kind in ("proactive", "memory"):
            b = _bl.load(kind)
            if isinstance(b, dict):
                out["baselines"][kind] = {"saved_at": b.get("saved_at"),
                                          "metrics": b.get("metrics") or {}}
    except Exception:                                        # noqa: BLE001
        pass
    return out


import threading as _threading

#: 单飞锁：`POST /v1/eval/run` 同一时刻只允许跑一次（离线评测约 2–4s，
#: 两套夹具都会写临时库；并发跑既浪费又可能互相踩临时目录）。
_EVAL_RUN_LOCK = _threading.Lock()


def eval_run(payload=None):
    """跑一次离线评测（proactive + memory）并落盘报告。

    payload: {"update_baseline": bool, "report": "路径"(可选)}
    返回 {ok, seconds, path, report} 或 {ok:False, busy/error}；
    忙时**立刻**返回 busy（不排队、不阻塞请求线程）。
    """
    import time
    if not _EVAL_RUN_LOCK.acquire(blocking=False):
        return {"ok": False, "busy": True,
                "hint": _ti18n("admin.eval.busy")}
    t0 = time.time()
    try:
        from ..eval import all as _all
        payload = payload or {}
        rep = _all.run_all(
            update_baseline=bool(payload.get("update_baseline")))
        path = _all.write_report(rep, payload.get("report") or None)
        return {"ok": True, "seconds": round(time.time() - t0, 2),
                "path": path, "report": rep}
    except Exception as e:                                   # noqa: BLE001
        return {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
    finally:
        _EVAL_RUN_LOCK.release()


def memory_audit(qs=None):
    """记忆库卫生审计（只读）：重复 key / 层级可疑 / 长期未更新。"""
    try:
        limit = int(((qs or {}).get("limit") or ["10"])[0])
    except (TypeError, ValueError):
        limit = 10
    from ..memory import audit as _A
    return _A.run(limit=max(1, min(50, limit)))


def memory_graph_view(qs=None):
    """记忆关系图只读视图（三界面共用）：给 q 查 1-hop，不给返回快照。

    [2026-11-03 三界面对齐] 原来这段逻辑内联在 app.py 的 GET 分支里，没法
    单测；抽到路由层后 WebUI/CLI/工具共用同一份口径（含 stats）。
    """
    from ..memory import graph
    q = ((qs or {}).get("q") or [""])[0]
    try:
        limit = max(1, min(500, int(((qs or {}).get("limit") or ["20"])[0])))
    except Exception:                                        # noqa: BLE001
        limit = 20
    try:
        if str(q or "").strip():
            data = {"query": q,
                    "results": graph.recall(
                        q, session=((qs or {}).get("session") or [""])[0],
                        limit=limit)}
        else:
            data = graph.snapshot(limit)
        data["stats"] = graph.stats()
        return data
    except Exception as e:                                   # noqa: BLE001
        return {"error": str(e)}


# ── 任务队列 ──────────────────────────────────
def queue_list(payload):
    from ..growth import queue as q
    status = payload.get("status")
    items = q.list_tasks(status)
    return {"tasks": items}


def queue_add(payload):
    from ..growth import queue as q
    task = (payload.get("task") or "").strip()
    if not task:
        return {"error": _ti18n("api.err.required", field="task")}, 400
    # [2026-10-01 fix] 直接 int() 遇非数字抛 ValueError，异常没兜住
    # -> 连接被断开，客户端只看到 Remote end closed，拿不到错误。
    _raw_pri = payload.get("priority")
    if _raw_pri is None or _raw_pri == "":
        _pri = 0
    else:
        _pri = _as_int(_raw_pri)
        if _pri is None:
            return {"error": _ti18n("api.priority.invalid")}, 400
    tid = q.add(task, _pri)
    return {"ok": True, "id": tid}


def queue_remove(payload):
    """移除后台队列任务。缺 id 返回 400，目标不存在返回 404。"""
    from ..growth import queue as q
    tid = (payload.get("id") or "").strip()
    if not tid:
        return {"error": _ti18n("api.err.needs", field="id")}, 400
    if not q.remove(tid):
        return {"ok": False, "error": _ti18n("job.err.not_found", id=tid)}, 404
    return {"ok": True}


# ── 记忆 ──────────────────────────────────────
def lessons_list():
    from ..growth import reflector
    return {"lessons": reflector.list_lessons(limit=100)}


# ── 用户画像（memory/user_model）────────────────────────────
#
# [2026-10-04 新增] user_model 一直在跑：每轮把「画像 / 偏好 / 纠正 / 语境」
# 注入提示词，等于它在悄悄影响 agent 的行为。但它**没有任何接口** ——
# Web 上既看不到它在记什么，也改不了记错的东西（比如把口味记反的那条纠正
# 会一直生效）。这里按它的真实数据形状原样暴露，不加工。
def user_model_view():
    """用户画像全景：四个维度 + 表行数统计。

    形状直接来自各函数，不做包装（免得页面和后端各说一套）：
      profile_view() -> {stack:[{name,conf,hits}], env:{k:v}, style:[{name,conf}], lang}
      pref_view()    -> [(domain, key, value, weight)]
      context_view() -> [{task, mood, tools, ts}]   （注意：没有 stack 字段）
      corr_rows()    -> [(id, wrong, right, domain, ts, hits)]
    """
    from ..memory import user_model as um
    from ..memory.user_model import store as _store
    prof = um.profile_view()
    return {
        "stats": um.stats(),
        "profile": {
            "stack": prof.get("stack", []),
            "style": prof.get("style", []),
            "env": prof.get("env", {}),
            "lang": prof.get("lang", ""),
        },
        "preferences": [
            {"domain": d, "key": k, "value": v, "weight": w}
            for d, k, v, w in um.pref_view()
        ],
        "corrections": [
            {"id": i, "wrong": w, "right": r, "domain": d, "ts": t, "hits": h}
            for i, w, r, d, t, h in _store.corr_rows(limit=50)
        ],
        "context": um.context_view(limit=5),
    }


def user_model_corr_del(payload):
    """删掉一条纠正记录。目标不存在返回 404。"""
    from ..memory.user_model import store as _store
    raw = payload.get("id")
    if raw is None or raw == "":
        return {"error": _ti18n("api.err.needs", field="id")}, 400
    if not _store.corr_del(raw):
        return {"ok": False, "error": _ti18n("api.id.not_found", id=raw)}, 404
    return {"ok": True}


def skills_list():
    from ..growth import skills
    return {"skills": skills.list_skills()}


def episodes_list():
    from ..memory import episodic
    from ..state import STATE
    episodic.init()
    rows = episodic.recent(scope=STATE.get("session", "default"), limit=30)
    return {"episodes": [{"summary": s, "importance": i, "created": c}
                         for s, i, c in rows]}


# ── RAG ───────────────────────────────────────
def rag_list():
    from ..memory import rag
    rag.init()
    return {"docs": [{"path": p, "size": s, "chunks": c, "indexed": t}
                     for p, s, c, t in rag.list_docs()]}


def rag_index(payload):
    from ..memory import rag
    rag.init()
    path = (payload.get("path") or "").strip()
    if not path:
        return {"error": _ti18n("api.err.required", field="path")}, 400
    force = bool(payload.get("force", False))
    ok, msg = rag.index_file(path, force=force)
    return {"ok": ok, "message": msg}


def rag_index_dir(payload):
    from ..memory import rag
    rag.init()
    path = (payload.get("path") or "").strip()
    pattern = payload.get("pattern") or "*.md"
    if not path:
        return {"error": _ti18n("api.err.required", field="path")}, 400
    ok, skip, msg = rag.index_dir(path, pattern)
    return {"ok": True, "indexed": ok, "skipped": skip, "message": msg}


def rag_search(payload):
    from ..memory import rag
    rag.init()
    # [2026-10-01 fix] query 若是数字等非字符串，直接 .strip() 会抛
    # AttributeError，连接被断开、客户端拿不到任何错误信息
    q = _as_str(payload.get("query")).strip()
    if not q:
        return {"error": _ti18n("api.err.required", field="query")}, 400
    results = rag.search(q, top_k=_as_int(payload.get("top_k"), 5) or 5)
    return {"results": [{"score": s, "path": p, "idx": i, "text": t}
                        for s, p, i, t in results]}


# ── 自我面板 ──────────────────────────────────
def self_panel():
    from .. import __version__, config
    from ..state import STATE
    out = {"version": __version__, "session": STATE.get("session", "default")}

    try:
        from ..growth import reflector
        lessons = reflector.list_lessons(limit=5)
        out["lessons"] = {"total": len(reflector._load()["lessons"]),
                          "recent": lessons}
    except Exception:
        out["lessons"] = None

    try:
        from ..growth import skills
        out["skills"] = skills.list_skills()
    except Exception:
        out["skills"] = None

    try:
        from ..memory import episodic
        episodic.init()
        rows = episodic.recent(scope=STATE.get("session", "default"), limit=5)
        out["episodes"] = [{"summary": s, "importance": i}
                           for s, i, _ in rows]
    except Exception:
        out["episodes"] = None

    try:
        from ..memory import rag
        rag.init()
        out["rag_docs"] = len(rag.list_docs())
    except Exception:
        out["rag_docs"] = 0

    try:
        from ..growth import queue as q
        tasks = q.list_tasks()
        out["queue"] = {
            "pending": sum(1 for t in tasks if t["status"] == "pending"),
            "running": sum(1 for t in tasks if t["status"] == "running"),
            "done": sum(1 for t in tasks if t["status"] == "done"),
        }
    except Exception:
        out["queue"] = None

    try:
        import os
        from ..cli.upgrade_cmd import BACKUP_DIR
        out["backups"] = len(os.listdir(BACKUP_DIR)) if os.path.isdir(BACKUP_DIR) else 0
    except Exception:
        out["backups"] = 0

    return out


# ── 定时任务 ──────────────────────────────────
def schedule_list():
    """列出定时任务，并算出各自的下次运行时间。"""
    from datetime import datetime
    from ..scheduler import store as _s
    from ..scheduler.expr import next_run, is_once

    now = datetime.now()
    tasks = []
    for t in _s.list_all():
        item = dict(t)
        item["once"] = is_once(t.get("expr", ""))
        try:
            nxt = next_run(t.get("expr", ""))
            item["next_run"] = nxt.isoformat(timespec="minutes") if nxt else None
        except Exception:
            item["next_run"] = None
        tasks.append(item)
    return {"tasks": tasks, "enabled": _s.global_enabled(),
            "now": now.isoformat(timespec="seconds")}


def schedule_preview(payload):
    """把口语时间描述转成表达式并算出下次运行，不落库。"""
    from ..scheduler.nlp import parse_when
    from ..scheduler.expr import next_run

    expr, note = parse_when(_as_str(payload.get("when")).strip())
    if not expr:
        return {"ok": False,
                "error": note or _ti18n("admin.err.time_unrecognized")}, 400
    nxt = None
    try:
        nxt = next_run(expr).isoformat(timespec="minutes")
    except Exception as _e:
        _qnote(_e, "server/routes_admin.py:289")
    return {"ok": True, "expr": expr, "note": note, "next_run": nxt}


def schedule_add(payload):
    """新增定时任务。when 支持口语（每天8点/一小时后）或标准表达式。"""
    from ..scheduler import store as _s
    from ..scheduler.nlp import parse_when

    when = _as_str(payload.get("when")).strip()
    prompt = _as_str(payload.get("prompt")).strip()
    if not when:
        return {"error": _ti18n("api.err.needs", field="when")}, 400
    if not prompt:
        return {"error": _ti18n("api.err.needs", field="prompt")}, 400

    expr, note = parse_when(when)
    if not expr:
        return {"error": note or _ti18n("admin.err.time_unrecognized")}, 400

    tid = _s.add(expr, prompt, _as_str(payload.get("name")))
    out = {"ok": True, "id": tid, "expr": expr, "note": note}
    out.update(schedule_list())
    return out


def schedule_remove(payload):
    """删除定时任务。目标不存在返回 404。"""
    from ..scheduler import store as _s

    tid = _as_str(payload.get("id")).strip()
    if not tid:
        return {"error": _ti18n("api.err.needs", field="id")}, 400
    if not _s.remove(tid):
        return {"ok": False, "error": _ti18n("job.err.not_found", id=tid)}, 404
    out = {"ok": True}
    out.update(schedule_list())
    return out


def schedule_toggle(payload):
    """开关单个定时任务。"""
    from ..scheduler import store as _s

    tid = _as_str(payload.get("id")).strip()
    if not tid:
        return {"error": _ti18n("api.err.needs", field="id")}, 400
    if not _s.set_enabled(tid, bool(payload.get("enabled"))):
        return {"ok": False, "error": _ti18n("job.err.not_found", id=tid)}, 404
    out = {"ok": True}
    out.update(schedule_list())
    return out


def schedule_global(payload):
    """定时任务总开关。"""
    from ..scheduler import store as _s

    _s.global_enabled(bool(payload.get("enabled")))
    out = {"ok": True}
    out.update(schedule_list())
    return out

"""Web 控制台扩展 API：事件规则/历史/统计、工作流、轨迹、性能统计。

背景：线上服务实际跑的是 server/app.py，而 /v1/events/rules、/v1/workflows、
/v1/traces 等此前只在旧的 web/server.py 里实现过，导致 events / workflows /
traces 三个页面在新服务器下全部 404。这里把这些能力补到新服务器上，
供前端统一走 /v1（旧的 /api/* 兼容表已指向这些路径）。

约定：与其它 routes_* 模块一致，返回 dict，或 (dict, code) 元组。
"""

from ..i18n import t as _ti18n

# [2026-11-11 修·大参数 500] 这两个值来自查询串，会直接进日期计算 / SQL。
# 超大整数会让下层抛 "Python int too large to convert to SQLite INTEGER"
# 或 "date value out of range"，旧代码 except 后把 str(e) 原样回 500（= 向
# 客户端泄露 Python 异常原文）。现在越界一律 400；真正意外的异常不再在
# 这里吞掉，交给 server 的顶层兜底（堆栈只进服务端日志，客户端拿通用文案）。
_HISTORY_LIMIT_MAX = 1000
_STATS_DAYS_MAX = 3650


# ── 事件 ──────────────────────────────────────
def events_rules():
    """列出全部事件规则。"""
    from ..events.store import list_all
    return {"rules": list_all()}


def events_history(kind=None, limit=50):
    """按类型查历史事件。

    limit 只接受 1..1000；越界回 400，非数字仍按旧行为回落默认 50。
    """
    from ..events.db import query
    from .routes_admin import _as_int
    # [2026-10-14 修·审计发现] `int(limit or 50)` 原在 try 之外，limit 来自查询串：
    # `?limit=abc` 抛 ValueError 无人接 -> BaseHTTPRequestHandler 吞掉后直接断连接。
    # 改走宽松转型，非法值退回默认 50；[2026-11-11] 再补上界，避免超大值 500。
    n = _as_int(limit, None)
    if n is None:
        n = 50
    elif n < 1 or n > _HISTORY_LIMIT_MAX:
        return {"error": "limit must be an integer between 1 and %d"
                         % _HISTORY_LIMIT_MAX, "param": "limit"}, 400
    return {"events": query(kind=kind, limit=n)}


def events_stats():
    """近 24 小时各类型事件计数。"""
    from ..events.db import count_by_kind
    try:
        counts = count_by_kind(since_hours=24)
    except Exception:
        counts = {}
    return {"counts": counts}


def events_add(payload):
    from ..events.store import add
    from .routes_admin import _as_dict, _as_str
    # [2026-10-01 fix] params/when/name 原样透传，传字符串也会被
    # 静默存进规则里，之后引擎按键值取会崩。这里先做类型收敛。
    on = _as_str(payload.get("on")).strip()
    action = _as_str(payload.get("action")).strip()
    if not on or not action:
        return {"error": _ti18n("webui.err.on_action_required")}, 400
    rid = add(on, action, _as_dict(payload.get("params")),
              _as_dict(payload.get("when")),
              _as_str(payload.get("name")))
    return {"ok": True, "id": rid}


def events_del(payload):
    """删除规则。目标不存在返回 404，而不是 200 + ok:false。"""
    from ..events.store import remove
    from .routes_admin import _as_str
    # [2026-10-14 修·审计发现] id 直接 `.strip()`：传 dict/number 会抛
    # AttributeError -> 断连接。先用 _as_str 收敛（非字符串安全转 str）。
    rid = _as_str(payload.get("id")).strip()
    if not rid:
        return {"error": _ti18n("api.err.needs", field="id")}, 400
    if not remove(rid):
        return {"ok": False, "error": _ti18n("webui.err.rule_not_found",
                                             id=rid)}, 404
    return {"ok": True}


def events_toggle(payload):
    """开关规则。目标不存在返回 404。"""
    from ..events.store import set_enabled
    from .routes_admin import _as_str
    rid = _as_str(payload.get("id")).strip()
    if not rid:
        return {"error": _ti18n("api.err.needs", field="id")}, 400
    if not set_enabled(rid, bool(payload.get("enabled"))):
        return {"ok": False, "error": _ti18n("webui.err.rule_not_found",
                                             id=rid)}, 404
    return {"ok": True}


def events_nlp(payload):
    """自然语言 -> 规则。save=true 时落库。"""
    from ..events.nlp import compile_nlp
    from ..events.store import add
    text = (payload.get("text") or "").strip()
    if not text:
        return {"error": _ti18n("api.err.required", field="text")}, 400
    try:
        rule = compile_nlp(text)
    except Exception as e:
        return {"error": str(e)}, 400
    rule = dict(rule)
    if payload.get("save"):
        rule["id"] = add(rule.get("on", ""), rule.get("action", ""),
                         rule.get("params") or {}, rule.get("when") or {},
                         text[:30])
    return {"ok": True, "rule": rule}


# ── 工作流 ────────────────────────────────────
def workflows_list():
    from ..workflow.store import list_all
    return {"workflows": list_all()}


def workflows_runs(payload=None):
    from ..workflow.engine import list_runs
    wid = (payload or {}).get("id")
    return {"runs": list_runs(workflow_id=wid, limit=30)}


def workflows_nlp(payload):
    from ..workflow.nlp import compile_nlp
    from ..workflow.store import add
    text = (payload.get("text") or "").strip()
    if not text:
        return {"error": _ti18n("api.err.required", field="text")}, 400
    try:
        wf = compile_nlp(text)
    except Exception as e:
        return {"error": str(e)}, 400
    wf = dict(wf)
    if payload.get("save"):
        wf["id"] = add(wf.get("name") or text[:30],
                       wf.get("trigger") or {}, wf["steps"])
    return {"ok": True, "workflow": wf}


def workflows_run(payload):
    from ..workflow.store import get
    from ..workflow.engine import run_workflow
    wf = get(payload.get("id", ""))
    if not wf:
        return {"error": _ti18n("webui.err.workflow_not_found")}, 404
    try:
        run = run_workflow(wf, payload.get("trigger") or {})
    except Exception as e:
        return {"error": _ti18n("webui.err.run_exception", err=e)}, 500
    return {"ok": True, "run": run.to_dict()}


def workflows_del(payload):
    """删除工作流。目标不存在返回 404。"""
    from ..workflow.store import remove
    from .routes_admin import _as_str
    # [2026-10-14 修·审计发现] 同 events_del：id 裸 .strip() 会断连接。
    wid = _as_str(payload.get("id")).strip()
    if not wid:
        return {"error": _ti18n("api.err.needs", field="id")}, 400
    if not remove(wid):
        return {"ok": False, "error": _ti18n("webui.err.workflow_not_found_id",
                                             id=wid)}, 404
    return {"ok": True}


def workflows_toggle(payload):
    """开关工作流。目标不存在返回 404。"""
    from ..workflow.store import set_enabled
    from .routes_admin import _as_str
    wid = _as_str(payload.get("id")).strip()
    if not wid:
        return {"error": _ti18n("api.err.needs", field="id")}, 400
    if not set_enabled(wid, bool(payload.get("enabled"))):
        return {"ok": False, "error": _ti18n("webui.err.workflow_not_found_id",
                                             id=wid)}, 404
    return {"ok": True}


# ── 轨迹 ──────────────────────────────────────
def traces_list():
    """最近 40 条轨迹的概要。"""
    from ..trace.recorder import list_traces, load_trace
    ids = list_traces()[-40:]
    out = []
    for tid in ids:
        rows = load_trace(tid) or []
        start = next((r for r in rows if r.get("type") == "trace_start"), None)
        end = next((r for r in rows if r.get("type") == "trace_end"), None)
        spans = sum(1 for r in rows if r.get("type") == "span_start")
        out.append({
            "id": tid,
            "name": (start or {}).get("name", ""),
            "ts": (start or {}).get("ts", ""),
            "duration_ms": (end or {}).get("duration_ms", 0),
            "status": (end or {}).get("status", ""),
            "spans": spans,
        })
    out.reverse()      # 新的在前
    return {"traces": out}


def traces_detail(tid):
    from ..trace.recorder import load_trace
    rows = load_trace(tid)
    if not rows:
        return {"error": _ti18n("webui.err.trace_not_found", id=tid)}, 404
    return {"records": rows}


def traces_diff(payload):
    """对比两条轨迹。

    [2026-10-04 修] 原实现 `return {"diff": diff(a, b)}`，而 diff() 只往 stdout
    打印、返回 None —— 于是本接口恒返回 {"diff": null}（实测确认），前端拿不到
    任何数据。现改用 diff_data()（只出数据），并把「轨迹不存在」报成 404
    而不是 200 + null。
    """
    from ..trace.diff import diff_data
    a = payload.get("a", "")
    b = payload.get("b", "")
    if not a or not b:
        return {"error": _ti18n("webui.err.needs_ab")}, 400
    try:
        d = diff_data(a, b)
    except Exception as e:
        return {"error": _ti18n("webui.err.diff_failed", err=e)}, 500
    if d is None:
        return {"error": _ti18n("webui.err.traces_not_found", a=a, b=b)}, 404
    return {"diff": d}


# ── 性能统计 ──────────────────────────────────
def trace_stats(days=1):
    """近 N 天性能统计。

    days 只接受 1..3650；非数字或越界回 400，不再把 int() 异常文本回给客户端。
    """
    from ..trace.stats import collect
    from .routes_admin import _as_int
    n = _as_int(days, None)
    if n is None or n < 1 or n > _STATS_DAYS_MAX:
        return {"error": "days must be an integer between 1 and %d"
                         % _STATS_DAYS_MAX, "param": "days"}, 400
    return collect(n)


# ── 专家团 / 专家名册（只读）────────────────────
def teams_view():
    """把已有的团队定义与专家名册原样暴露给 Web 控制台。

    [2026-10-05 新增] 背景：`agents/teams.py` 的 5 个专家团、`agents/expert_registry`
    的 6 个专家一直在用（`run_team` 工具、专家团模式都走它们），但此前 Web 端
    唯一能看到它们的地方是 **`list_teams` 工具输出的一行人类可读文本** ——
    成员怎么分工、leader 是谁、每个专家被允许动哪些工具，全都看不见。
    「专家团」页此前只能拿 `/v1/tools` 按名字正则筛出协作类工具，是拿工具清单
    冒充专家团，属于误导。

    这里只做暴露，不做任何业务判断：
      · 团队成员的任务模板原样带出（`{task}` 占位符保留，前端要能显示）；
      · 专家的允许工具清单带出（声明式权限），但**真正的拦截仍在 orchestrator
        执行层**（`expert_registry.is_allowed`），本接口不参与放行/拒绝。
    """
    from ..agents.teams import TEAMS
    from ..agents.expert_registry import EXPERTS, effective_hard_deny

    teams = []
    for name, t in TEAMS.items():
        teams.append({
            "name": name,
            "label": t.get("label", name),
            "desc": t.get("desc", ""),
            "leader_role": t.get("leader_role", ""),
            "member_count": len(t.get("members") or []),
            "members": [
                {"id": m.get("id", ""), "role": m.get("role", ""),
                 "task": m.get("task", "")}
                for m in (t.get("members") or [])
            ],
            "summary_task": t.get("summary_task", ""),
        })

    experts = []
    for name, e in EXPERTS.items():
        allow = list(e.get("allow") or [])
        experts.append({
            "name": name,
            "label": e.get("label", name),
            "desc": e.get("desc", ""),
            "allow": allow,
            "allow_count": len(allow),
        })

    return {
        "teams": teams,
        "experts": experts,
        # [2026-10-11 改·能力对齐] 报"当前生效"的硬禁名单：默认是空的
        # （专家团成员与主 Agent 同工具面），只有 TEAM_ROLE_TOOL_LOCK=True 才有内容。
        "hard_deny": sorted(effective_hard_deny()),
    }


def skills_stats():
    """技能库只读统计（数量/状态分布/使用排行/从未使用）；不读正文。"""
    from ..skills import store as _sk
    return _sk.stats()


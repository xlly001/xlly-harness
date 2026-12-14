# -*- coding: utf-8 -*-
"""Superagent 的最小 HTTP 接入：会话 / 状态 / 审批 / 快照恢复 + 事件流。

四条能力都只做「参数校验 + 显式错误 + 转调运行时」，业务全部在
``core/superagent_runtime.py`` 里，不在 HTTP 层复制：

    POST /v1/superagent/sessions   -> runtime.create_session / runtime.submit
    GET  /v1/superagent/status     -> runtime.summary() + runtime.stats()
    POST /v1/superagent/approve    -> runtime.approve()
    POST /v1/superagent/restore    -> runtime.restore_session()（replace 透传）
    GET  /v1/superagent/events/stream -> core.event_bus.EventBus -> SSE

审批端点的作用域
----------------
``pending_approvals`` 只存在于运行时所在进程的内存里（不跨进程、不跨重启）。
因此 ``/v1/superagent/approve`` **只对同一进程内等待中的会话有效**；找不到
就明确回 404/409 并在响应里带 ``process_scoped: true``，绝不静默成功。

关于工具参数校验
----------------
superagent 路径上 ``tools/registry.py`` 走 ``_trusted=True``，参数校验与
preflight 被跳过（另一条线处理）。审批端点不承担这个职责，它只回答
「这个人点的是同意还是拒绝」。

参数取值统一走 ``routes_admin`` 的 ``_as_int/_as_str/_as_dict``，不使用裸
``int()/.strip()`` —— 裸转会让异常被 socketserver 吞掉，客户端只看到断连接。
"""
from __future__ import annotations

import os

from .routes_admin import _as_dict, _as_int, _as_str
from .superagent_service import ServiceNotStarted
from ..i18n import t as _ti18n

__all__ = [
    "create_or_submit",
    "status",
    "approve",
    "restore",
    "open_event_stream",
    "shutdown",
]

#: 所有涉及审批的响应都会带这句，避免前端误以为它能跨进程。
def _scope_note() -> str:
    return _ti18n("superagent.note.process_scope")


def _service(service=None):
    if service is not None:
        return service
    from .superagent_service import get_service
    return get_service()


def _err(message: str, status: int, **extra):
    body = {"ok": False, "error": message}
    body.update(extra)
    return body, status


def _as_bool(value, default: bool = False) -> bool:
    """严格布尔转换：不认识的字面量抛 ValueError（由路由回 400）。"""
    if isinstance(value, bool):
        return value
    if value is None or value == "":
        return default
    if isinstance(value, (int, float)):
        return bool(value)
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off"):
        return False
    raise ValueError(_ti18n("superagent.err.bad_bool", value=value))


def _node_specs(raw):
    """把请求里的 nodes 数组转成 ``NodeSpec``；非法输入抛 ValueError。"""
    from ..core.task_graph import NodeSpec

    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError(_ti18n("superagent.err.nodes_must_be_list"))
    nodes = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError(_ti18n("superagent.err.node_must_be_object",
                                    i=index))
        node_id = _as_str(item.get("id")).strip()
        if not node_id:
            raise ValueError(_ti18n("superagent.err.node_id_required",
                                    i=index))
        deps = item.get("deps")
        if deps is not None and not isinstance(deps, (list, tuple)):
            raise ValueError(_ti18n("superagent.err.node_deps_must_be_list",
                                    i=index))
        timeout = item.get("timeout_s")
        if timeout in (None, ""):
            timeout_s = None
        else:
            timeout_s = float(timeout)
        nodes.append(NodeSpec(
            id=node_id,
            prompt=_as_str(item.get("prompt")),
            deps=tuple(_as_str(dep) for dep in (deps or [])),
            max_retries=_as_int(item.get("max_retries"), 2),
            timeout_s=timeout_s,
            meta=_as_dict(item.get("meta")),
        ))
    return nodes


def _session_view(session) -> dict:
    if session is None:
        return {}
    state = getattr(session, "state", "")
    return {
        "session_id": _as_str(getattr(session, "session_id", "")),
        "state": _as_str(getattr(state, "value", state)),
        "steps": int(getattr(session, "steps", 0) or 0),
        "tokens": int(getattr(session, "tokens", 0) or 0),
        # epoch 是跨设备 fencing token，也是「恢复即增代」的可观测结果。
        "epoch": int(getattr(session, "epoch", 0) or 0),
        "pending_approval": _as_str(
            getattr(session, "pending_approval_id", "")),
        "error": _as_str(getattr(session, "last_error", "")),
        "started_at": getattr(session, "started_at", 0.0),
        "finished_at": getattr(session, "finished_at", 0.0),
    }


def create_or_submit(payload, service=None):
    """POST /v1/superagent/sessions：建会话，或建会话并提交一个 DAG。

    请求体::

        {"session_id": "s-1", "prompt": "可选",
         "nodes": [{"id": "n1", "prompt": "", "deps": [],
                    "meta": {"kind": "tool", "tool": "read_file",
                             "args": {"path": "README.md"}}}],
         "context": {}, "labels": {}, "max_concurrency": 4,
         "create_only": false}

    只给 ``session_id``（或 ``create_only=true``）时只建会话；给 ``nodes`` 或
    ``prompt`` 时提交。``prompt`` 缺省会退化为单节点 agent 任务（由运行时处理）。
    """
    from ..core.superagent_runtime import (
        RuntimeDisabledError, SessionPlan, SuperagentError)

    payload = payload if isinstance(payload, dict) else {}
    session_id = _as_str(
        payload.get("session_id") or payload.get("session") or "").strip()
    if not session_id:
        return _err(_ti18n("api.err.required", field="session_id"), 400,
                    code="bad_request")
    prompt = _as_str(payload.get("prompt") or payload.get("text") or "").strip()
    context = _as_dict(payload.get("context"))
    labels = _as_dict(payload.get("labels"))
    max_concurrency = _as_int(payload.get("max_concurrency"), 4)
    try:
        create_only = _as_bool(payload.get("create_only"), False)
        nodes = _node_specs(payload.get("nodes"))
        if max_concurrency is None or int(max_concurrency) < 1:
            raise ValueError(_ti18n("superagent.err.max_concurrency_min"))
    except (TypeError, ValueError) as exc:
        return _err(str(exc), 400, code="bad_request")

    service = _service(service)
    try:
        runtime = service.ensure_started()
        if create_only or (not nodes and not prompt):
            session = service.call(
                runtime.create_session, session_id,
                context=context, labels=labels)
            return {
                "ok": True,
                "created": True,
                "submitted": False,
                "session": _session_view(session),
                "process_scoped": True,
                "note": _scope_note(),
            }
        plan = SessionPlan(session_id, nodes=nodes, prompt=prompt,
                           context=context, labels=labels,
                           max_concurrency=int(max_concurrency))
        session = service.call(runtime.submit, plan)
        return {
            "ok": True,
            "created": True,
            "submitted": True,
            "session": _session_view(session),
            "nodes": len(plan.nodes),
            "max_concurrency": int(max_concurrency),
            "process_scoped": True,
            "note": _scope_note(),
        }
    except ServiceNotStarted as exc:
        return _err(str(exc), 503, code="runtime_unavailable")
    except RuntimeDisabledError as exc:
        return _err(str(exc), 409, code="runtime_disabled")
    except SuperagentError as exc:
        message = str(exc)
        if "会话已存在" in message:
            return _err(message, 409, code="session_exists")
        return _err(message, 400, code="bad_request")
    except TimeoutError as exc:
        return _err(_ti18n("superagent.err.timeout", err=exc), 504,
                    code="runtime_timeout")


def status(service=None):
    """GET /v1/superagent/status：``summary()`` + ``stats()`` 直接给前端。"""
    service = _service(service)
    try:
        runtime = service.ensure_started()
        summary = service.call(runtime.summary, timeout=10.0)
        stats = service.call(runtime.stats, timeout=10.0)
        waiting = service.call(runtime.waiting_approvals, timeout=10.0)
    except ServiceNotStarted as exc:
        return _err(str(exc), 503, code="runtime_unavailable")
    except TimeoutError as exc:
        return _err(_ti18n("superagent.err.timeout", err=exc), 504,
                    code="runtime_timeout")
    except Exception as exc:                                 # noqa: BLE001
        return _err("%s: %s" % (type(exc).__name__, exc), 500,
                    code="runtime_error")
    return {
        "ok": True,
        "summary": summary,
        "stats": stats,
        "pending_approvals": waiting,
        "http_host": service.stats(),
        "process_scoped": True,
        "note": _scope_note(),
    }


def approve(payload, service=None):
    """POST /v1/superagent/approve：同意/拒绝当前等待项。

    请求体::

        {"session_id": "s-1", "approved": true, "approval_id": "可选"}

    ``approved`` 缺省为 true；给了非布尔字面量回 400。会话不在本进程等待表里
    回 404；``approval_id`` 与当前等待项不一致回 409。
    """
    payload = payload if isinstance(payload, dict) else {}
    session_id = _as_str(
        payload.get("session_id") or payload.get("session") or "").strip()
    if not session_id:
        return _err(_ti18n("api.err.required", field="session_id"), 400,
                    code="bad_request")
    try:
        approved = _as_bool(payload.get("approved"), True)
    except ValueError as exc:
        return _err(str(exc), 400, code="bad_request")
    approval_id = _as_str(payload.get("approval_id") or "").strip()

    service = _service(service)
    try:
        runtime = service.ensure_started()
        waiting = service.call(runtime.waiting_approvals, timeout=10.0)
        match = next(
            (row for row in waiting
             if _as_str(row.get("session_id")) == session_id), None)
        if match is None:
            return _err(
                _ti18n("superagent.err.no_pending_approval",
                       session=session_id), 404,
                code="no_pending_approval",
                approval_id="",
                pending_approvals=waiting,
                process_scoped=True,
                note=_scope_note())
        actual_id = _as_str(match.get("approval_id"))
        if approval_id and approval_id != actual_id:
            return _err(
                _ti18n("superagent.err.approval_id_mismatch", id=actual_id),
                409,
                code="approval_id_mismatch",
                approval_id=actual_id,
                process_scoped=True,
                note=_scope_note())
        applied = bool(service.call(
            runtime.approve, session_id, approved, actual_id, timeout=10.0))
        if not applied:
            return _err(
                _ti18n("superagent.err.approval_not_applied"), 409,
                code="approval_not_applied",
                approval_id=actual_id,
                process_scoped=True,
                note=_scope_note())
        return {
            "ok": True,
            "session_id": session_id,
            "approved": approved,
            "approval_id": actual_id,
            "process_scoped": True,
            "note": _scope_note(),
        }
    except ServiceNotStarted as exc:
        return _err(str(exc), 503, code="runtime_unavailable")
    except TimeoutError as exc:
        return _err(_ti18n("superagent.err.timeout", err=exc), 504,
                    code="runtime_timeout")


def _snapshot_target(runtime, raw: str):
    """把请求里的 path 收敛到快照目录内；越界抛 ValueError。"""
    base = os.path.abspath(
        _as_str(getattr(runtime, "snapshot_dir", "")) or os.getcwd())
    target = raw if os.path.isabs(raw) else os.path.join(base, raw)
    target = os.path.abspath(target)
    if os.path.commonpath([base, target]) != base:
        raise ValueError(_ti18n("superagent.err.snapshot_outside", base=base))
    return target


def restore(payload, service=None):
    """POST /v1/superagent/restore：从快照恢复会话。

    请求体::

        {"path": "s-1.json"}            # 相对快照目录
        {"path": "<绝对路径>"}           # 必须在快照目录内
        {"path": "s-1.json", "replace": true}   # 显式接管已存在会话

    **恢复即增代**（对齐 ``core/session_manager.restore`` 的新语义）：新会话的
    ``epoch`` 恒为 ``max(当前 epoch, 快照 epoch) + 1``，无条件单方向前进。因此
    同一份快照连续恢复会得到 2 → 3，不是幂等操作；响应里的 ``session.epoch``
    就是这次增代的结果。

    目标会话已存在时默认 409（不静默覆盖）；只有请求显式给 ``replace=true``
    才接管，接管同样遵守上面的增代公式。文件缺失 404；坏快照 422。
    """
    from ..core.session_manager import SessionExistsError, SnapshotError

    payload = payload if isinstance(payload, dict) else {}
    raw = _as_str(payload.get("path") or payload.get("snapshot") or "").strip()
    if not raw:
        return _err(_ti18n("api.err.required", field="path"), 400,
                    code="bad_request")
    try:
        replace = _as_bool(payload.get("replace"), False)
    except ValueError as exc:
        return _err(str(exc), 400, code="bad_request")

    service = _service(service)
    try:
        runtime = service.ensure_started()
        target = _snapshot_target(runtime, raw)
        if not os.path.isfile(target):
            return _err(_ti18n("superagent.err.snapshot_not_found", path=target),
                        404, code="snapshot_not_found")
        # 一律走运行时门面：``manager`` 对 server 层保持私有，鉴权、fencing 与
        # 清理都收口在 ``restore_session`` 后面；``replace`` 由运行时透传。
        session = service.call_async(
            runtime.restore_session(target, replace=replace), timeout=30.0)
        return {
            "ok": True,
            "path": target,
            "restored": True,
            "replace": replace,
            "session": _session_view(session),
            "process_scoped": True,
            "note": _ti18n("superagent.note.restore_approvals"),
        }
    except ServiceNotStarted as exc:
        return _err(str(exc), 503, code="runtime_unavailable")
    except ValueError as exc:
        return _err(str(exc), 400, code="bad_request")
    except SessionExistsError as exc:
        return _err(str(exc), 409, code="session_exists")
    except SnapshotError as exc:
        return _err(str(exc), 422, code="snapshot_error")
    except FileNotFoundError as exc:
        return _err("%s" % exc, 404, code="snapshot_not_found")
    except TimeoutError as exc:
        return _err(_ti18n("superagent.err.timeout", err=exc), 504,
                    code="runtime_timeout")


def open_event_stream(topic: str = "*", replay: int = 0, service=None):
    """为一条 SSE 连接建立总线订阅；返回 ``(queue, detach)``。

    ``queue`` 里是已经格式化好的 SSE 帧文本；``detach`` 必须在连接结束时调用，
    否则订阅会残留在总线里。
    """
    service = _service(service)
    q = service.attach_sse(topic or "*", replay=max(0, _as_int(replay, 0)))
    return q, lambda: service.detach_sse(q)


def shutdown() -> dict:
    """服务退出时停掉进程内运行时（幂等）。"""
    from .superagent_service import shutdown_service
    return shutdown_service()

# -*- coding: utf-8 -*-
"""回合事件发布桥（S2）：把主循环的关键节点投到监控大屏的总线。

为什么需要这一层
----------------
`core/event_bus.py` 与 `core/events.py` 都在库里，`cli/tui_monitor.py` 也早就
能消费事件——但**没有任何人向总线发布**，大屏只能是空帧。主循环（`agent/`）
与审批（`safety/`）若直接 import `core.event_bus`，会新增两条反向依赖
（`agent`=4 / `safety`=1 都高于 `core`=3），所以这里放在**包顶层**
（无层号），两侧都能引用而不改变分层 DAG。

四条口径（用户 2026-11-15 批复）
-------------------------------
1. **复用** `core.events` 已有的 kind，不新造事件类型：
   回合开始 → `session_state`（payload.state="running"）；
   每步     → `task_state`（payload.state / payload.step / payload.summary）；
   工具结果 → `tool_call`（payload.tool / ok / result）；
   审批等待 → `approval_request`（payload.action / detail）。
2. **默认发布 = 是**：只要绑定了总线就发，没有配置开关；未绑定时直接返回
   False（零开销、零日志）。
3. **fail-soft**：一律走 `core.event_bus_sync.publish_sync`（任意线程安全），
   任何异常只累加计数、只记 `quiet.note`，**绝不向上抛**。
4. **背压**：总线入口满了由 `publish_sync` 丢弃并返回 False，这里只累加
   `dropped`，**不阻塞主循环**；计数经 `stats()` 暴露给大屏，不许静默丢。

线程模型：`bind()` 由拥有总线的界面线程调用（TUI 的 `/monitor` 或服务端），
`emit()` 可在任意线程被主循环调用，发布本身交给 `publish_sync` 分派。
"""
from __future__ import annotations

import threading

_LOCK = threading.RLock()
#: 当前绑定的总线（进程内唯一）。None = 大屏没开，发布是空操作。
_BUS = None
#: 计数：sent=已交给总线；dropped=被背压丢弃；errors=发布过程异常。
_STATS = {"sent": 0, "dropped": 0, "errors": 0}


def bind(bus):
    """绑定总线；传 None 等价于 `unbind()`。返回绑定后的总线。"""
    global _BUS
    with _LOCK:
        _BUS = bus
    return _BUS


def unbind(bus=None):
    """解绑。给了 `bus` 时只在「绑的就是它」时解绑，避免误摘别人的总线。"""
    global _BUS
    with _LOCK:
        if bus is None or _BUS is bus:
            _BUS = None
    return _BUS


def current_bus():
    with _LOCK:
        return _BUS


def stats():
    """`{"sent": int, "dropped": int, "errors": int}` 的快照（大屏读它）。"""
    with _LOCK:
        return dict(_STATS)


def reset_stats():
    """仅供测试：清零计数（不影响绑定）。"""
    with _LOCK:
        for k in _STATS:
            _STATS[k] = 0


def _session_id():
    try:
        from .state import STATE
        return str(STATE.get("session") or "")
    except Exception:                                        # noqa: BLE001
        return ""


def emit(kind, payload=None, session_id=None, task_id=None):
    """发布一条事件；返回是否成功交给总线（True/False），永不抛。

    `kind` 必须是 `core.events` 里已有的五个之一（不做校验：未知 kind 也能发，
    消费方按未知 kind 如实显示，与 `Event.from_dict` 的容错一致）。
    """
    bus = current_bus()
    if bus is None:
        return False
    try:
        from .core.events import Event
        from .core.event_bus_sync import publish_sync

        ev = Event(
            kind=str(kind or ""),
            session_id=str(session_id if session_id is not None else _session_id()),
            task_id=(str(task_id) if task_id else None),
            payload=dict(payload or {}),
        )
        ok = bool(publish_sync(bus, ev))
    except Exception as exc:                                 # noqa: BLE001
        with _LOCK:
            _STATS["errors"] += 1
        try:
            from .quiet import note as _qnote
            _qnote(exc, "turn_events.emit")
        except Exception:                                    # noqa: BLE001
            pass
        return False
    with _LOCK:
        _STATS["sent" if ok else "dropped"] += 1
    return ok


# ── 四个语义入口（主循环 / 审批处的调用点只认这四个，不散写 payload）──

def turn_start(session_id=None):
    """回合开始。"""
    return emit("session_state", {"state": "running", "reason": "turn_start"},
                session_id=session_id)


def turn_end(session_id=None):
    """回合结束（大屏把会话状态从 running 收回 idle，避免一直显示在跑）。"""
    return emit("session_state", {"state": "idle", "reason": "turn_end"},
                session_id=session_id)


def turn_step(step, total=None, session_id=None):
    """每步。`summary` 由调用方按当前语言生成（渲染层不猜语义）。"""
    from .i18n import t
    n = int(step or 0)
    payload = {"state": "running", "step": n,
               "summary": t("monitor.line.step", n=n)}
    if total:
        payload["total"] = int(total)
    return emit("task_state", payload, session_id=session_id)


def tool_result(name, ok, result="", session_id=None):
    """工具结果（成败与摘要都带上；`ok` 让大屏能直接标红失败）。"""
    return emit("tool_call",
                {"tool": str(name or ""), "ok": bool(ok),
                 "result": str(result or "")[:200]},
                session_id=session_id)


def approval_wait(tool, detail="", level="", session_id=None):
    """审批等待（`detail` 是给人看的说明，不是原始参数）。"""
    return emit("approval_request",
                {"action": str(tool or ""), "detail": str(detail or "")[:200],
                 "level": str(level or "")},
                session_id=session_id)

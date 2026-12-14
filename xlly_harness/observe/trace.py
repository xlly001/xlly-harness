"""观测层 trace：一个目标一个 trace_id，跨步骤/跨设备传递。

设计口径（对应 `docs/handoff/next_arch_handoff.md` T1）：

  · 一个新包 `observe`，但**不复制** `trace/recorder.py` 的 turn 级 span；
    它是编排级 trace，负责把一次 self_orchestration 的 plan/execute/verify
    串成一条线。turn 级 trace 仍由 `trace/recorder.py` 记录，后续 T3 再合并。
  · `new_trace_id()` 格式固定 `xl-<16 位十六进制>`。
  · `current()` 没有 trace 时返回 `{}`，不编造空 id。
  · `span` 退出时若事件日志已启用，追加一条 `note`（只记耗时，不改业务）。
"""
from __future__ import annotations

import contextvars
import time
import uuid

_TRACE = contextvars.ContextVar("xlly_observe_trace_id", default="")
_SPAN = contextvars.ContextVar("xlly_observe_span", default="")


def new_trace_id() -> str:
    """生成一个编排级 trace id：`xl-<16 hex>`。"""
    return "xl-" + uuid.uuid4().hex[:16]


def start(trace_id: str = "") -> str:
    """开启一条编排 trace；已有 id 时可显式续用。返回实际 trace_id。"""
    tid = str(trace_id or new_trace_id()).strip()
    _TRACE.set(tid)
    _SPAN.set("")
    return tid


def current() -> dict:
    """当前上下文：`{"trace_id","span"}`；没有则 `{}`。"""
    tid = _TRACE.get()
    if not tid:
        return {}
    return {"trace_id": tid, "span": _SPAN.get()}


def end(status: str = "ok") -> str:
    """结束当前编排 trace，返回被结束的 id（没有则空串）。"""
    tid = _TRACE.get()
    if not tid:
        return ""
    _TRACE.set("")
    _SPAN.set("")
    return tid


class span:
    """`with span('dispatch'): ...`；退出时把耗时写进事件日志（若启用）。"""

    def __init__(self, name: str):
        self.name = str(name or "span")
        self._prev = ""
        self._t0 = 0.0

    def __enter__(self):
        self._prev = _SPAN.get()
        _SPAN.set(self.name)
        self._t0 = time.time()
        return self

    def __exit__(self, exc_type, exc, tb):
        _SPAN.set(self._prev)
        try:
            from ..protocol import journal as _J
            _J.append(
                "note",
                {"span": self.name,
                 "duration_ms": int((time.time() - self._t0) * 1000),
                 "error": str(exc) if exc else None},
            )
        except Exception:
            # 观测失败绝不影响业务；不在这里打日志，避免递归。
            pass
        return False

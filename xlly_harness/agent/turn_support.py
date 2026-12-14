# -*- coding: utf-8 -*-
"""回合旁路支撑：trace span / 逐步历史日志（从 `agent/loop.py` 下沉）。

为什么单独成模块（2026-11-03 预算收口）：
  `agent/loop.py` 已顶到 1200 行文件预算，`run_agent` 也接近 120 行函数预算。
  这两组逻辑都是**旁路观测**（不改变回合行为）、且只在少数位置调用，适合下沉；
  下沉后 loop.py 只留 import 与调用点，行数回到预算内。

依赖方向：本模块只依赖标准库；对 xlly 模块的引用全部延迟到函数体内，
避免与 `agent.loop` / `storage.step_journal` 形成导入环。
"""
from __future__ import annotations


def trace_span(name, kind="generic", meta=None):
    """带 trace 的 span 上下文；没有 trace/模块异常时退化为 nullcontext。"""
    try:
        from ..trace import recorder as _rec
        return _rec.span(name, kind=kind, meta=meta)
    except Exception:                                        # noqa: BLE001
        import contextlib
        return contextlib.nullcontext()


def step_journal_begin(user_input, history):
    """开始本回合的逐步历史日志；拿不到 turn_id 时返回 None（不记）。"""
    try:
        from ..storage import step_journal as _SJ
        from ..state import STATE as _S
        tid = str(_S.get("turn_id") or _S.get("turn") or "")
        if not tid:
            return None
        _SJ.begin(tid, _S.get("session") or "",
                  _S.get("workspace") or "", user_input)
        # 从「本轮 user 消息」开始记（前一条已入 history，减 1 让它也进日志）
        return {"turn": tid, "n": max(0, len(history) - 1)}
    except Exception:                                        # noqa: BLE001
        return None


def step_journal_record(sj, history, step):
    """记录一步 messages；失败静默（旁路日志不许影响回合）。"""
    if not sj:
        return
    try:
        from ..storage import step_journal as _SJ
        _SJ.record_from(sj, history, step)
    except Exception:                                        # noqa: BLE001
        pass

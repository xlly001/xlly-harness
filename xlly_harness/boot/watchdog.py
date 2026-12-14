# -*- coding: utf-8 -*-
"""回合进度看门狗（Super-agent 对齐 P3-A）：先规则判定，不做模型 watchdog。

读 `boot/journal.py` 落盘的 `running_turn.json`，判断当前回合是「在推进」还是
「卡住了」：

  · 没有 running 回合            → idle（无事可做）
  · 有回合、pid 已退出           → leftover（进程没了，交给 boot/resume 续接）
  · pid 活着但心跳超过阈值没更新 → **stalled（卡步）**
  · 心跳新鲜                     → ok

阈值：`XLLY_WATCHDOG_STALL_SECONDS` 或 `config.WATCHDOG_STALL_SECONDS`，默认 900s。
这是 Super-agent「Watchdog 判断 Worker 有没有实质进展」的规则版；模型级判定
（"方向是不是跑偏"）留到后续，不在这一版假装能做。

对外：
    stall_seconds() / snapshot() / check() / patrol() / describe()
"""
from __future__ import annotations

import os
import time

DEFAULT_STALL_SECONDS = 900.0


def stall_seconds():
    try:
        env = os.environ.get("XLLY_WATCHDOG_STALL_SECONDS")
        if env is not None and str(env).strip() != "":
            return max(30.0, float(env))
    except (TypeError, ValueError):
        pass
    try:
        from .. import config
        v = float(getattr(config, "WATCHDOG_STALL_SECONDS", 0) or 0)
        if v > 0:
            return max(30.0, v)
    except (TypeError, ValueError):
        pass
    return DEFAULT_STALL_SECONDS


def snapshot():
    """当前回合进度快照（读盘 fresh，跨进程可判）。"""
    from . import journal
    d = journal.read_fresh()
    if not isinstance(d, dict) or d.get("status") != "running":
        return {"running": False}
    now = time.time()
    try:
        hb = float(d.get("heartbeat_ts") or 0)
    except (TypeError, ValueError):
        hb = 0.0
    pid = d.get("pid") or 0
    try:
        alive = bool(journal._pid_alive(pid)) if pid else False
    except Exception:                                        # noqa: BLE001
        alive = True                    # 判不出来按活着（宁可少报卡步）
    return {"running": True,
            "turn_id": str(d.get("turn_id") or ""),
            "session": str(d.get("session") or ""),
            "workspace": str(d.get("workspace") or ""),
            "step": int(d.get("step") or 0),
            "pid": pid,
            "pid_alive": alive,
            "started": str(d.get("started") or ""),
            "heartbeat": str(d.get("heartbeat") or ""),
            "last_tool": str(d.get("last_tool") or ""),
            "age": round(max(0.0, now - hb), 1) if hb else None}


def check(threshold=None):
    """判定一次。返回 {state, reason, snapshot}；state ∈ idle/ok/leftover/stalled。"""
    snap = snapshot()
    if not snap.get("running"):
        return {"state": "idle", "reason": "没有进行中的回合", "snapshot": snap}
    age = snap.get("age")
    limit = float(threshold if threshold is not None else stall_seconds())
    if not snap.get("pid_alive"):
        return {"state": "leftover",
                "reason": "回合进程已退出（pid=%s），等待 boot/resume 续接"
                          % snap.get("pid"),
                "snapshot": snap}
    if age is None:
        return {"state": "ok", "reason": "心跳时间不可用，按正常处理", "snapshot": snap}
    if age > limit:
        return {"state": "stalled",
                "reason": "回合卡步：%d 步，%.0fs 无心跳（阈值 %.0fs）"
                          % (snap.get("step") or 0, age, limit),
                "snapshot": snap}
    return {"state": "ok",
            "reason": "回合在推进（%d 步，%.1fs 前心跳）" % (snap.get("step") or 0, age),
            "snapshot": snap}


def patrol(threshold=None):
    """看门狗一轮：返回 check() 结果，并在 stalled 时写日志（不重启、不杀进程）。"""
    res = check(threshold)
    if res["state"] == "stalled":
        try:
            from .. import logger
            logger.warn("看门狗：%s" % res["reason"], tag="daemon")
        except Exception:                                    # noqa: BLE001
            pass
    return res


def describe(res=None):
    """人读文本（CLI / 工具用）。"""
    res = res or check()
    s = res.get("snapshot") or {}
    lines = ["[%s] %s" % (res["state"], res.get("reason"))]
    if s.get("running"):
        lines.append("  回合：%s（会话 %s，第 %d 步）"
                     % (s.get("turn_id") or "?", s.get("session") or "?",
                        s.get("step") or 0))
        lines.append("  pid：%s（%s）  最近工具：%s"
                     % (s.get("pid"), "存活" if s.get("pid_alive") else "已退出",
                        s.get("last_tool") or "-"))
    return "\n".join(lines)

# -*- coding: utf-8 -*-
"""主动闸门**判定审计**（2026-11-03 主动观测）：每次「该不该开口」都留一条。

为什么单独一个文件：
  · outbox（`proactive_outbox.jsonl`）只记**已过门并投递**的提醒；
  · 想回答「闸门是不是太哑」必须知道**被拦下**的那些：拦在评分、静默期、
    每日上限、最小间隔还是去重？单独文件便于排查与容量上限独立控制。

格式（每行一个 JSON）：
  {"ts": "YYYY-MM-DD HH:MM:SS", "kind": "alert.down", "act": false,
   "reason": "评分不足（0.20 < 0.35）", "score": 0.2, "rule": "r1"}

纪律：失败只留痕（审计是旁路，不能反过来弄坏触发链路）；文件 512KB 上限
保留最近 500 条；不做重试。
"""
from __future__ import annotations

import json
import os
import threading

_LOCK = threading.RLock()
MAX_BYTES = 512 * 1024
KEEP_LINES = 500
MAX_REASON = 300


def decisions_path():
    try:
        from .. import config
        return os.path.join(config.ROOT_DIR, "proactive_decisions.jsonl")
    except Exception:                                        # noqa: BLE001
        return os.path.join(os.getcwd(), "proactive_decisions.jsonl")


def _trim(path):
    try:
        if os.path.getsize(path) <= MAX_BYTES:
            return
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.writelines(lines[-KEEP_LINES:])
    except OSError:
        pass


def record(kind, act, reason="", score=None, rule="", sig_kind="", now=None):
    """记一条判定；返回记录（失败时 outbox 才是事实源，这里返回 None）。"""
    import time
    ts = now or time.strftime("%Y-%m-%d %H:%M:%S")
    rec = {
        "ts": str(ts),
        "kind": str(kind or ""),
        "act": bool(act),
        "reason": str(reason or "")[:MAX_REASON],
        "score": (round(float(score), 4) if isinstance(score, (int, float))
                  else None),
        "rule": str(rule or ""),
        "sig_kind": str(sig_kind or ""),
    }
    try:
        path = decisions_path()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with _LOCK:
            _trim(path)
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()
                try:
                    os.fsync(f.fileno())
                except OSError:
                    pass
        return rec
    except Exception as _e:                                  # noqa: BLE001
        try:
            from ..quiet import note as _qnote
            _qnote(_e, "events/decisions:record")
        except Exception:                                    # noqa: BLE001
            pass
        return None


def read(limit=200):
    """最近的判定（旧→新）；坏行跳过，文件不存在返回 []。"""
    path = decisions_path()
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError:
        return []
    out = []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out[-max(1, int(limit or 200)):]


def clear():
    try:
        os.unlink(decisions_path())
        return True
    except OSError:
        return False

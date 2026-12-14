# -*- coding: utf-8 -*-
"""工具执行指标（2026-11-03）：哪个工具慢、哪个常失败，别再靠猜。

口径
----
· 每次**真正执行**（不含缓存命中/权限拦截/参数缺失）记一条：
  calls / ok / fail / total_ms / max_ms / last_error / last_ts；
· 进程级、锁保护；最多跟踪 200 个工具名（超出按 last_ts 淘汰最旧，
  防止热加载/一次性工具把内存撑大）；
· `stats(top=10)` 按调用次数降序返回（同次数按总耗时降序），供
  `/v1/status.runtime.tools`、TUI、WebUI 展示。
"""
from __future__ import annotations

import threading
import time

MAX_TOOLS = 200
_LOCK = threading.Lock()
_STATS = {}          # name -> {...}


def record(name, seconds, ok, error=""):
    """记一次工具执行（seconds 为浮点秒）。"""
    nm = str(name or "")
    if not nm:
        return
    try:
        ms = max(0.0, float(seconds or 0.0) * 1000.0)
    except (TypeError, ValueError):
        ms = 0.0
    with _LOCK:
        d = _STATS.get(nm)
        if d is None:
            if len(_STATS) >= MAX_TOOLS:
                # 淘汰最久没跑过的（热加载工具名很多，不能无限涨）
                oldest = min(_STATS.items(), key=lambda kv: kv[1].get("last_ts", 0))
                _STATS.pop(oldest[0], None)
            d = {"calls": 0, "ok": 0, "fail": 0, "total_ms": 0.0,
                 "max_ms": 0.0, "last_error": "", "last_ts": 0.0}
            _STATS[nm] = d
        d["calls"] += 1
        if ok:
            d["ok"] += 1
        else:
            d["fail"] += 1
            d["last_error"] = str(error or "")[:160]
        d["total_ms"] = round(float(d["total_ms"]) + ms, 2)
        d["max_ms"] = round(max(float(d["max_ms"]), ms), 2)
        d["last_ts"] = round(time.time(), 3)


def stats(top=10):
    """按调用次数降序（同次数按总耗时）返回前 top 个工具指标。"""
    try:
        n = max(0, int(top))
    except (TypeError, ValueError):
        n = 10
    with _LOCK:
        items = []
        for name, d in _STATS.items():
            c = int(d["calls"])
            items.append({
                "name": name,
                "calls": c,
                "ok": int(d["ok"]),
                "fail": int(d["fail"]),
                "avg_ms": round(float(d["total_ms"]) / c, 2) if c else 0.0,
                "max_ms": float(d["max_ms"]),
                "last_error": d["last_error"],
            })
    items.sort(key=lambda x: (-x["calls"], -x["max_ms"], x["name"]))
    out = items[:n] if n else []
    return {"tracked": len(items), "top": out}


def reset_tool_metrics():
    """测试/换会话用：清空（不影响其它状态）。"""
    with _LOCK:
        _STATS.clear()

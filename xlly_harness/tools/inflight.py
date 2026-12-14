# -*- coding: utf-8 -*-
"""在途工具互斥（2026-11-03）：超时后后台还在跑的工具，别再被重发一遍。

背景
----
`registry.execute` 超时只是**放弃等待**（Python 杀不掉线程），任务仍在后台跑。
如果模型/用户再发一次同一个长任务，就会真的干两遍（目录同步/全盘扫描这类
操作尤其危险）。这里给**声明了 timeout 的工具**加在途标记：

  · 第一次调用：登记 name -> {started, limit}，线程结束（含超时后自然结束）自动清；
  · 在途期间再次调用同名工具：直接返回 `[忙碌] …`，不排队、不重复执行；
  · 兜底清理：登记时间超过 `limit + 300s` 视为泄漏（线程异常退出等），清掉；
  · 只影响「声明了 timeout」的工具：未声明的快工具保持并发自由。

纯进程内、锁保护、无依赖；状态路由/TUI/WebUI 读 `snapshot()`。
"""
from __future__ import annotations

import threading
import time

_LOCK = threading.Lock()
_RUNNING = {}       # name -> {"started": float, "limit": float, "args": str}
_GRACE = 300.0      # 超过 limit 再多等这么久仍未清 = 泄漏，兜底清掉


def _expired(entry):
    try:
        return (time.time() - float(entry.get("started") or 0)) > (
            float(entry.get("limit") or 0) + _GRACE)
    except Exception:                                        # noqa: BLE001
        return True


def begin(name, limit, args_hint=""):
    """登记在途；若已有同名在途则返回其信息（调用方应拒绝重复执行）。"""
    nm = str(name or "")
    if not nm:
        return None
    now = time.time()
    with _LOCK:
        old = _RUNNING.get(nm)
        if old is not None:
            if not _expired(old):
                return dict(old)
            _RUNNING.pop(nm, None)      # 泄漏的旧登记清掉再放行
        _RUNNING[nm] = {"started": now, "limit": float(limit or 0),
                        "args": str(args_hint or "")[:80]}
    return None


def end(name):
    """线程真正结束（成功/异常/超时后终于跑完）时清登记。"""
    with _LOCK:
        _RUNNING.pop(str(name or ""), None)


def running(name):
    """该工具是否在途（过期登记视为不在途并清掉）。"""
    nm = str(name or "")
    with _LOCK:
        e = _RUNNING.get(nm)
        if e is None:
            return None
        if _expired(e):
            _RUNNING.pop(nm, None)
            return None
        return dict(e)


def snapshot():
    """当前在途工具列表（按开始时间正序），供状态页显示。"""
    now = time.time()
    with _LOCK:
        for nm in [k for k, v in _RUNNING.items() if _expired(v)]:
            _RUNNING.pop(nm, None)
        items = [{"name": nm,
                  "started": round(float(e["started"]), 3),
                  "limit": float(e.get("limit") or 0),
                  "running_s": round(max(0.0, now - float(e["started"])), 1)}
                 for nm, e in _RUNNING.items()]
    items.sort(key=lambda x: x["started"])
    return items


def reset_inflight():
    """测试/换会话用：清空登记（后台线程仍会跑完，只是不再拦新调用）。"""
    with _LOCK:
        _RUNNING.clear()

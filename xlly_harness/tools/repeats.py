# -*- coding: utf-8 -*-
"""重复工具调用检测（2026-11-03）：防 agent 原样重发死循环。

背景
----
agent 最常见的浪费之一是**同一工具 + 同一参数**反复执行（尤其失败后原样
重试、或没看结果又发一遍）。这里在 `registry.execute` 真正执行前记一笔签名，
同一签名在最近窗口内第 3 次起，在结果末尾追加一条 `[提示]`（**不拦截**，
保留工具语义，只把事实告诉模型）。

口径
----
· 签名 = 工具名 + 归一化参数（sorted JSON → sha1），与参数顺序无关；
· 环形窗口 200 条；同签名计数只在窗口内有效；
· `top()` 给状态页："哪个调用在重复"（名称 + 次数）；
· 线程安全（锁）；纯内存、无依赖。
"""
from __future__ import annotations

import hashlib
import json
import threading
from collections import deque

WINDOW = 200
WARN_AT = 3
_LOCK = threading.Lock()
_RECENT = deque(maxlen=WINDOW)     # list of (sig, name)


def _norm_args(args):
    try:
        return json.dumps(args, ensure_ascii=False, sort_keys=True,
                          default=str, separators=(",", ":"))
    except Exception:                                        # noqa: BLE001
        return str(args)


def signature(name, args):
    """工具名 + 归一化参数的稳定签名（参数顺序不影响）。"""
    raw = "%s|%s" % (str(name or ""), _norm_args(args))
    return hashlib.sha1(raw.encode("utf-8", "replace")).hexdigest()


def note(name, args):
    """记一次真实执行，返回 (签名, 窗口内同签名次数)。"""
    nm = str(name or "")
    sig = signature(nm, args)
    with _LOCK:
        prev = sum(1 for s, _n in _RECENT if s == sig)
        _RECENT.append((sig, nm))
    return sig, int(prev) + 1


def top(limit=5):
    """窗口内重复调用排行（count 降序，同次数按名字）。"""
    try:
        n = max(0, int(limit))
    except (TypeError, ValueError):
        n = 5
    with _LOCK:
        counts = {}
        for sig, nm in _RECENT:
            key = (sig, nm)
            counts[key] = counts.get(key, 0) + 1
    items = [{"sig": sig, "name": nm, "count": c}
             for (sig, nm), c in counts.items() if c >= 2]
    items.sort(key=lambda x: (-x["count"], x["name"]))
    out = items[:n] if n else []
    return {"window": WINDOW, "warn_at": WARN_AT, "top": out}


def reset_repeats():
    """测试/换会话用：清空最近调用窗口。"""
    with _LOCK:
        _RECENT.clear()


def hint_text(name, count):
    """重复调用提示（只加在结果末尾；不改变原有结果前缀/判定）。"""
    return ("\n\n[提示] 同一调用（%s + 相同参数）已连续执行 %d 次；"
            "结果未必会变。换条路，或先说明为什么必须重试。"
            % (name, count))

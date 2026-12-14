# -*- coding: utf-8 -*-
"""同一回合内只读工具结果复用（2026-11-03）。

背景
----
agent 经常在同一回合里重复读同一个文件/目录/网页（先读、改、再读确认），
每次都会重新执行工具并把同样内容再塞回上下文——既慢又费 token。

本模块做一层**回合内**小缓存，刻意保守：

  · 只缓存白名单里的**只读**工具（read_file / list_dir / search_files / web_fetch）；
  · 键 = 工具名 + 规范化参数；值 = 上一次结果；
  · **任何非白名单工具执行 → 整个缓存失效**（有副作用就可能改文件，宁可重读）；
  · 回合切换 → 缓存清空；`XLLY_TOOL_CACHE=0` 可关闭；
  · 命中不伪造新内容：返回上次结果 + 一行「[缓存]」说明，让模型知道这是复用；
  · 上限：64 条 / 单条 20 万字符；错误结果不缓存。

对外：is_cacheable / get / put / invalidate / stats
"""
from __future__ import annotations

import json
import os
import threading

#: 只读工具白名单（都是「读同一输入必得同一答案」的）
WHITELIST = frozenset((
    "read_file", "list_dir", "search_files", "web_fetch",
))

MAX_ENTRIES = 64
MAX_CHARS = 200_000
_ERROR_PREFIXES = ("[错误]", "[工具异常]", "[参数缺失]", "[参数类型]", "[异常]",
                   "[缓存]")

_LOCK = threading.RLock()
_STATE = {"turn": "", "seq": 0, "items": {}}


def enabled() -> bool:
    raw = os.environ.get("XLLY_TOOL_CACHE")
    if raw is not None and str(raw).strip() != "":
        return str(raw).strip().lower() not in ("0", "false", "no", "off")
    return True


def is_cacheable(name) -> bool:
    return str(name or "") in WHITELIST


def _current_turn() -> str:
    try:
        from .. import turn_context as tc
        v = tc.get("turn_id")
        if v:
            return str(v)
    except Exception:                                        # noqa: BLE001
        pass
    try:
        from ..state import STATE
        v = STATE.get("turn_id") or STATE.get("turn")
        if v:
            return str(v)
    except Exception:                                        # noqa: BLE001
        pass
    return ""


def _canon(v):
    """把参数规范化成可哈希且稳定的形态（dict 排序、非 JSON 值转 str）。"""
    if isinstance(v, dict):
        return {str(k): _canon(x) for k, x in sorted(v.items(), key=lambda kv: str(kv[0]))}
    if isinstance(v, (list, tuple)):
        return [_canon(x) for x in v]
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    return str(v)


def key_of(name, args) -> str:
    return json.dumps([str(name), _canon(args or {})], ensure_ascii=False,
                      sort_keys=True, default=str)


def _roll(tid):
    """回合切换时清空（调用方持有锁）。"""
    if _STATE["turn"] != tid:
        _STATE["turn"] = tid
        _STATE["items"].clear()


def get(name, args):
    """命中返回「上次结果 + 缓存说明」；未命中/不可用返回 None。"""
    if not enabled() or not is_cacheable(name):
        return None
    tid = _current_turn()
    if not tid:
        return None
    with _LOCK:
        _roll(tid)
        hit = _STATE["items"].get(key_of(name, args))
    if not hit:
        return None
    text, seq = hit
    return (text + "\n[缓存] 本回合内相同调用已执行过，这里复用第 %d 次的结果"
                   "（需要最新数据时请换参数或稍后重读）。" % seq)


def put(name, args, text):
    """缓存一次成功结果；错误结果/超长/关闭时不缓存。"""
    if not enabled() or not is_cacheable(name):
        return False
    if not isinstance(text, str) or len(text) > MAX_CHARS:
        return False
    if text.lstrip().startswith(_ERROR_PREFIXES):
        return False
    tid = _current_turn()
    if not tid:
        return False
    with _LOCK:
        _roll(tid)
        _STATE["seq"] += 1
        items = _STATE["items"]
        items[key_of(name, args)] = (text, _STATE["seq"])
        while len(items) > MAX_ENTRIES:
            oldest = min(items.items(), key=lambda kv: kv[1][1])[0]
            items.pop(oldest, None)
    return True


def invalidate():
    """清空当前回合的缓存（任何非白名单工具执行时调用）。"""
    with _LOCK:
        _STATE["items"].clear()


def reset():
    """测试用：彻底复位。"""
    with _LOCK:
        _STATE.update({"turn": "", "seq": 0, "items": {}})


def stats() -> dict:
    with _LOCK:
        return {"turn": _STATE["turn"], "entries": len(_STATE["items"]),
                "enabled": enabled()}

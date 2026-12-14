# -*- coding: utf-8 -*-
"""事件触发的二级过滤：语义慢路径（Super-agent Slow Path，默认关）。

一级（`triggers.py`）是程序规则：`on` 匹配 + `when` 条件 + 冷却。
二级（本模块）只在规则显式写 `"semantic": true` 时参与：把「事件 + 规则」交给
模型判一次「值不值得执行」，避免程序规则匹配到一堆噪声仍去跑昂贵动作。

设计原则（与全仓一致）
----------------------
· **默认关**：`config.EVENT_SEMANTIC_ENABLED` 或 `XLLY_EVENT_SEMANTIC=1` 才启用；
· **慢路径是额外过滤，不是闸门**：模型不可用 / 预算耗尽 / 超时 / 输出无法解析
  → 退化到一级结果（放行），并如实记下 degraded 原因；绝不因为语义层故障
  把用户的触发规则整批静默吞掉；
· **有预算**：全局每分钟最多 N 次模型调用（默认 6），单条规则每分钟 M 次（默认 2）；
  超预算直接放行并记 degraded，不排队、不拖慢事件流；
· **有缓存**：同一（规则, 事件签名）在 TTL 内复用结论（默认 300 秒），不重复烧 token。

对外：
    enabled() -> bool
    decide(rule, event, ask=None) -> {allow, why, cached, called, degraded}
    stats() / reset()   # 诊断与测试
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import deque

_LOCK = threading.RLock()
_CACHE = {}          # sig -> (allow, why, ts)
_CALLS = deque()     # 全局调用时间戳
_PER_RULE = {}       # rule id -> deque(时间戳)

DEFAULT_TTL = 300.0
DEFAULT_PER_MIN = 6
DEFAULT_PER_RULE = 2


def _cfg(name, default):
    """读 config 属性，再看环境变量（env 优先，便于临时开关/测试）。"""
    env_key = "XLLY_" + name
    import os
    raw = os.environ.get(env_key)
    if raw is not None and str(raw).strip() != "":
        return raw
    try:
        from .. import config
        return getattr(config, name, default)
    except Exception:                                        # noqa: BLE001
        return default


def enabled() -> bool:
    """二级过滤总开关（默认关）。

    `XLLY_EVENT_SEMANTIC=1` 是简写别名；也认 `XLLY_EVENT_SEMANTIC_ENABLED`
    或 `config.EVENT_SEMANTIC_ENABLED`。
    """
    import os
    alias = os.environ.get("XLLY_EVENT_SEMANTIC")
    if alias is not None and str(alias).strip() != "":
        return str(alias).strip().lower() in ("1", "true", "yes", "on")
    raw = _cfg("EVENT_SEMANTIC_ENABLED", False)
    if isinstance(raw, bool):
        return raw
    return str(raw).strip().lower() in ("1", "true", "yes", "on")


def _int_cfg(name, default):
    try:
        return int(float(_cfg(name, default)))
    except (TypeError, ValueError):
        return int(default)


def ttl():
    try:
        return float(_cfg("EVENT_SEMANTIC_TTL", DEFAULT_TTL))
    except (TypeError, ValueError):
        return DEFAULT_TTL


def signature(rule, event) -> str:
    """同一规则 + 同一事件内容 → 同一签名（缓存键）。"""
    try:
        blob = json.dumps(event.data, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"))
    except Exception:                                        # noqa: BLE001
        blob = str(getattr(event, "data", ""))
    raw = "%s|%s|%s" % (rule.get("id"), getattr(event, "kind", ""), blob[:1200])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _prune(dq, window=60.0):
    now = time.time()
    while dq and (now - dq[0]) > window:
        dq.popleft()
    return now


def _budget_ok(rule) -> bool:
    per_min = max(1, _int_cfg("EVENT_SEMANTIC_PER_MIN", DEFAULT_PER_MIN))
    per_rule = max(1, _int_cfg("EVENT_SEMANTIC_PER_RULE", DEFAULT_PER_RULE))
    with _LOCK:
        _prune(_CALLS)
        if len(_CALLS) >= per_min:
            return False
        rid = str(rule.get("id") or "")
        dq = _PER_RULE.setdefault(rid, deque())
        _prune(dq)
        if len(dq) >= per_rule:
            return False
    return True


def _mark_call(rule):
    now = time.time()
    with _LOCK:
        _CALLS.append(now)
        rid = str(rule.get("id") or "")
        _PER_RULE.setdefault(rid, deque()).append(now)


def _ask_default(rule, event) -> str:
    """默认判定器：一次短模型调用，只要一行 YES/NO。"""
    from ..llm.client import simple_chat
    payload = {
        "rule": {"id": rule.get("id"), "on": rule.get("on"),
                 "action": rule.get("action")},
        "event": {"kind": getattr(event, "kind", ""),
                  "data": getattr(event, "data", {})},
    }
    text = json.dumps(payload, ensure_ascii=False)[:1500]
    prompt = (
        "你在做事件过滤：判断这条事件是否值得触发规则动作。\n"
        "只输出一行：YES 或 NO，后面跟不超过 30 字的理由。\n"
        "事件与规则：" + text)
    return simple_chat([{"role": "user", "content": prompt}], max_tokens=60) or ""


def _parse(answer) -> tuple:
    """YES/NO 解析。解析不出来 → (True, "无法解析，放行")（退化到一级结果）。"""
    s = str(answer or "").strip()
    up = s.upper()
    if up.startswith("NO") or up.startswith("NO。"):
        return False, s[2:].strip(" :：。")[:80] or "模型判定 NO"
    if up.startswith("YES"):
        return True, s[3:].strip(" :：。")[:80] or "模型判定 YES"
    return True, "语义判定输出无法解析，放行：%s" % s[:60]


def decide(rule, event, ask=None) -> dict:
    """二级判定。返回 {allow, why, cached, called, degraded}。

    allow=True 表示「按一级结果执行」；只有模型明确 NO 才返回 False。
    """
    if not enabled():
        return {"allow": True, "why": "二级过滤未启用", "cached": False,
                "called": False, "degraded": "disabled"}
    ask = ask or _ask_default
    sig = signature(rule, event)
    now = time.time()
    with _LOCK:
        hit = _CACHE.get(sig)
        if hit and (now - hit[2]) < ttl():
            return {"allow": hit[0], "why": hit[1], "cached": True,
                    "called": False, "degraded": ""}
    if not _budget_ok(rule):
        return {"allow": True, "why": "语义预算已用完，退化到一级结果",
                "cached": False, "called": False, "degraded": "budget"}
    try:
        _mark_call(rule)
        answer = ask(rule, event)
    except Exception as e:                                   # noqa: BLE001
        return {"allow": True, "why": "语义判定异常，退化到一级结果：%s" % e,
                "cached": False, "called": True, "degraded": "error"}
    allow, why = _parse(answer)
    with _LOCK:
        _CACHE[sig] = (allow, why, time.time())
    return {"allow": allow, "why": why, "cached": False,
            "called": True, "degraded": ""}


def stats() -> dict:
    with _LOCK:
        _prune(_CALLS)
        now = time.time()
        live = sum(1 for _sig, v in _CACHE.items() if (now - v[2]) < ttl())
        return {"enabled": enabled(), "calls_last_min": len(_CALLS),
                "cache_live": live, "cache_total": len(_CACHE),
                "ttl": ttl(),
                "per_min": _int_cfg("EVENT_SEMANTIC_PER_MIN", DEFAULT_PER_MIN),
                "per_rule": _int_cfg("EVENT_SEMANTIC_PER_RULE", DEFAULT_PER_RULE)}


def reset():
    """清缓存/预算（测试用）。"""
    with _LOCK:
        _CACHE.clear()
        _CALLS.clear()
        _PER_RULE.clear()

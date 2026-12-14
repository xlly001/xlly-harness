# -*- coding: utf-8 -*-
"""主动行动闸门（proactive gate）：决定「现在该不该主动出手/开口」。

对标 DSH 的 awake/speakUp 那类克制策略：不是「有事件就行动」，而是先过
**评分 + 礼仪**两道闸：

    score(signal)  -> 0~1 的确定性评分（不调模型）
    decide(signal) -> act / reason / 限额快照

礼仪闸（缺一不可）：
  · 静默期：quiet_from ~ quiet_to 之间不主动（默认 23:00–08:00，跨午夜可配）；
  · 每日上限：默认 3 次；
  · 最小间隔：两次主动之间默认 45 分钟；
  · 去重：同一信号签名在 seen_ttl（默认 72h）内已经出现过 -> 不重复行动；
  · 评分门槛：默认 0.35。

状态落盘 `<数据根>/proactive.json`（原子写），跨进程/重启可续。
默认**关**为「不主动」？不——本模块只负责判定，是否接线由调用方决定；
`enabled` 默认 True，但没有任何代码会因为它自动行动（接线在后续刀）。

可配置：config.PROACTIVE_* 或环境变量 XLLY_PROACTIVE_<KEY>，例如
XLLY_PROACTIVE_MIN_SCORE=0.5、XLLY_PROACTIVE_MAX_PER_DAY=1。

对外：settings / score / decide / record / status / reset
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from datetime import datetime

_LOCK = threading.RLock()

DEFAULTS = {
    "enabled": True,
    "min_score": 0.35,
    "max_per_day": 3,
    "min_interval_minutes": 45,
    "quiet_from": 23,
    "quiet_to": 8,
    "seen_ttl_hours": 72,
}

#: 命中这些词的信号更值得主动（确定性规则，不调模型）
_URGENT_WORDS = ("报错", "失败", "异常", "错误", "紧急", "故障", "崩溃", "风险",
                 "到期", "deadline", "error", "fail", "urgent", "crash")
_ASK_WORDS = ("吗", "？", "?", "怎么", "如何", "帮", "求", "能不能")


def _coerce(key, raw):
    default = DEFAULTS[key]
    if isinstance(default, bool):
        if isinstance(raw, bool):
            return raw
        return str(raw).strip().lower() in ("1", "true", "yes", "on")
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return default
    if isinstance(default, int) and not isinstance(default, bool):
        return int(v)
    return v


def settings():
    """读配置：config.PROACTIVE_<KEY> 优先，环境变量 XLLY_PROACTIVE_<KEY> 覆盖。"""
    out = dict(DEFAULTS)
    try:
        from .. import config
    except Exception:                                        # noqa: BLE001
        config = None
    for key in DEFAULTS:
        env = os.environ.get("XLLY_PROACTIVE_" + key.upper())
        if env is not None and str(env).strip() != "":
            out[key] = _coerce(key, env)
            continue
        if config is not None:
            v = getattr(config, "PROACTIVE_" + key.upper(), None)
            if v is not None:
                out[key] = _coerce(key, v)
    return out


# ── 状态落盘 ──────────────────────────────────────────────

def _path():
    try:
        from .. import config
        return os.path.join(config.ROOT_DIR, "proactive.json")
    except Exception:                                        # noqa: BLE001
        return os.path.join(os.getcwd(), "proactive.json")


def _today(now=None):
    return (now or datetime.now()).strftime("%Y-%m-%d")


def _load():
    p = _path()
    try:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict):
            raise ValueError("顶层不是对象")
    except Exception:                                        # noqa: BLE001
        d = {}
    d.setdefault("day", "")
    d.setdefault("count", 0)
    d.setdefault("last_ts", 0.0)
    seen = d.get("seen")
    d["seen"] = seen if isinstance(seen, dict) else {}
    return d


def _save(d):
    p = _path()
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        os.replace(tmp, p)
        return True
    except Exception:                                        # noqa: BLE001
        return False


def _prune_seen(d, ttl_hours, now_ts):
    ttl = max(1.0, float(ttl_hours)) * 3600.0
    seen = d.get("seen") or {}
    d["seen"] = {k: v for k, v in seen.items()
                 if isinstance(v, (int, float)) and (now_ts - v) < ttl}


# ── 评分 ──────────────────────────────────────────────────

def signature(signal) -> str:
    """信号签名：kind + 关键内容，用于去重。"""
    s = signal or {}
    raw = "%s|%s" % (str(s.get("kind") or ""), str(s.get("text") or "")[:200])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def score(signal, now=None):
    """确定性评分（0~1）。返回 {score, reasons}。"""
    sig = signal or {}
    text = str(sig.get("text") or "")
    kind = str(sig.get("kind") or "")
    s = 0.2
    reasons = ["基础分 0.2"]
    hits = [w for w in _URGENT_WORDS if w in text or w in kind]
    if hits:
        s += min(0.45, 0.15 * len(hits))
        reasons.append("紧急词 %s" % "、".join(hits[:3]))
    if any(w in text for w in _ASK_WORDS):
        s += 0.1
        reasons.append("像求助/提问")
    if kind.startswith(("alert", "error", "risk")) or kind in ("task_error",):
        s += 0.2
        reasons.append("事件类型偏告警")
    st = _load()
    seen_at = (st.get("seen") or {}).get(signature(sig))
    if seen_at and (now or datetime.now()).timestamp() - float(seen_at) < 3600:
        s -= 0.4
        reasons.append("近 1 小时内出现过同类信号")
    s = max(0.0, min(1.0, round(s, 2)))
    return {"score": s, "reasons": reasons, "signature": signature(sig)}


# ── 判定 ──────────────────────────────────────────────────

def _in_quiet(hour, frm, to):
    frm, to = int(frm), int(to)
    if frm == to:
        return False
    if frm < to:
        return frm <= hour < to
    return hour >= frm or hour < to          # 跨午夜，如 23 -> 8


def decide(signal, now=None):
    """判断现在该不该主动行动。返回 {act, reason, score, limits, signature}。"""
    cfg = settings()
    now = now or datetime.now()
    now_ts = now.timestamp()
    sc = score(signal, now=now)
    out = {"act": False, "reason": "", "score": sc["score"],
           "reasons": sc["reasons"], "signature": sc["signature"],
           "limits": {"min_score": cfg["min_score"],
                      "max_per_day": int(cfg["max_per_day"]),
                      "min_interval_minutes": cfg["min_interval_minutes"],
                      "quiet": [int(cfg["quiet_from"]), int(cfg["quiet_to"])]}}
    if not cfg["enabled"]:
        out["reason"] = "主动闸门已关闭"
        return out
    if _in_quiet(now.hour, cfg["quiet_from"], cfg["quiet_to"]):
        out["reason"] = "静默期（%02d:00–%02d:00）" % (int(cfg["quiet_from"]),
                                                      int(cfg["quiet_to"]))
        return out
    st = _load()
    if st.get("day") != _today(now):
        st["day"] = _today(now)
        st["count"] = 0
    if int(st.get("count") or 0) >= int(cfg["max_per_day"]):
        out["reason"] = "已达到每日上限 %d 次" % int(cfg["max_per_day"])
        return out
    gap = int(cfg["min_interval_minutes"]) * 60
    if st.get("last_ts") and now_ts - float(st["last_ts"]) < gap:
        out["reason"] = "距上次主动不足 %d 分钟" % int(cfg["min_interval_minutes"])
        return out
    seen_at = (st.get("seen") or {}).get(sc["signature"])
    if seen_at and now_ts - float(seen_at) < float(cfg["seen_ttl_hours"]) * 3600:
        out["reason"] = "同类信号已处理过（去重窗口内）"
        return out
    if sc["score"] < float(cfg["min_score"]):
        out["reason"] = "评分 %.2f 低于门槛 %.2f" % (sc["score"], cfg["min_score"])
        return out
    out["act"] = True
    out["reason"] = "通过（评分 %.2f）" % sc["score"]
    return out


def record(signal, now=None):
    """记录一次「已主动行动」：计数+1、刷新时间、写去重签名。"""
    now = now or datetime.now()
    with _LOCK:
        st = _load()
        if st.get("day") != _today(now):
            st["day"] = _today(now)
            st["count"] = 0
        st["count"] = int(st.get("count") or 0) + 1
        st["last_ts"] = now.timestamp()
        st.setdefault("seen", {})[signature(signal)] = now.timestamp()
        _prune_seen(st, settings()["seen_ttl_hours"], now.timestamp())
        ok = _save(st)
    return {"ok": ok, "day": st["day"], "count": st["count"],
            "last_ts": st["last_ts"]}


def status(now=None):
    """当前状态 + 配置（诊断/工具用）。"""
    now = now or datetime.now()
    st = _load()
    cfg = settings()
    today = _today(now)
    used = int(st.get("count") or 0) if st.get("day") == today else 0
    return {"settings": cfg, "day": today, "used_today": used,
            "remaining": max(0, int(cfg["max_per_day"]) - used),
            "last_ts": st.get("last_ts") or 0, "seen": len(st.get("seen") or {})}


def reset():
    """测试用：清掉状态与配置缓存（配置本来每次现读，无缓存）。"""
    try:
        os.unlink(_path())
    except OSError:
        pass

# -*- coding: utf-8 -*-
r"""agent's lang v2 · 守卫层（M1）：防重放 / 限流 / 审计。

设计口径（`docs/agents_lang_v2_design.md` §5.1.1 / §5.1.5 / §4.4）：
  · 接收顺序：验签 -> 新鲜度 -> 限流 -> 已见 id -> 业务；
  · 新鲜度：|now-ts| > AGENTS_LANG_MAX_SKEW 拒收（409）；ts 缺失/0/非法 = 旧版端点，
    **只豁免时间窗、不豁免验签**；MAX_SKEW=0 关回 v1 无窗行为；
  · 已见 id：内存 LRU（512 条，TTL=最大时间窗），重复 -> 409
    （task 的重复由 service 层走 done 存档缓存回信，见 §5.1.2）；
  · 限流：内存令牌桶，per_min<=0 默认关；触发 -> 429 + Retry-After；
  · 审计：opt-in 默认关；一行一条 JSONL；正文只存 sha1 前 8 位 + 长度，
    **密钥/签名绝不落盘**；超过 4MB 轮转 `.1`（保留 1 份）。

本模块除审计写盘外全是纯逻辑；时间/路径都可注入，便于测试（§8.1）。
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time

_LOCK = threading.Lock()
_SEEN = {}              # msg_id -> 过期时间戳
_SEEN_MAX = 512
_RATE = {}              # key -> [剩余令牌(float), 上次补充时间(float)]
_ROTATE_BYTES = 4 * 1024 * 1024


def _cfg(name, default=None):
    try:
        from .. import config as _c
        return getattr(_c, name, default)
    except Exception:                                            # noqa: BLE001
        return default


def _now() -> float:
    return time.time()


def _skew() -> int:
    try:
        return max(0, int(_cfg("AGENTS_LANG_MAX_SKEW", 600) or 0))
    except (TypeError, ValueError):
        return 600


# ── 新鲜度（防重放时间窗）──────────────────────────────────────
def fresh_enough(env: dict, now: float = None, skew: int = None) -> tuple:
    """检查时间戳是否在窗口内。返回 (ok, why)。

    `ts` 缺失 / 0 / 非数字 = 旧版端点（v1 的控制签名把 ts 固定成 0）：
    豁免时间窗（混合版本窗口期的折中，残余风险写进设计稿 §10 R2）。
    """
    sk = _skew() if skew is None else max(0, int(skew or 0))
    if sk <= 0:
        return True, ""
    e = env or {}
    ts = e.get("ts")
    try:
        t = float(ts)
    except (TypeError, ValueError):
        return True, ""
    if t <= 0:
        return True, ""
    dt = (now if now is not None else _now()) - t
    if abs(dt) > sk:
        side = "太旧" if dt > 0 else "来自未来"
        return False, ("消息%s（偏差 %.0fs，超过防重放窗口 %ds）——拒收；"
                       "要回 v1 无窗行为把 [agents] max_skew 设 0" % (side, abs(dt), sk))
    return True, ""


# ── 已见 id（重放的第二道闩）──────────────────────────────────
def seen_before(msg_id: str, ttl: float = None, now: float = None) -> bool:
    """这条 id 处理过没有。**命中即 True 并刷新保留期**；第一次见 False。"""
    mid = str(msg_id or "")
    if not mid:
        return False
    t = now if now is not None else _now()
    if ttl is None:
        ttl = max(1, _skew())
    with _LOCK:
        for k in [k for k, exp in _SEEN.items() if exp < t]:
            _SEEN.pop(k, None)
        if mid in _SEEN:
            _SEEN[mid] = t + ttl
            return True
        if len(_SEEN) >= _SEEN_MAX:
            oldest = min(_SEEN, key=lambda k: _SEEN[k])
            _SEEN.pop(oldest, None)
        _SEEN[mid] = t + ttl
        return False


def _seen_reset() -> None:
    """清空已见表（仅测试用；下划线私有，不是产品 API）。"""
    with _LOCK:
        _SEEN.clear()


# ── 限流（内存令牌桶，按来源键）────────────────────────────────
def rate_ok(key: str, per_min: int = None, now: float = None) -> tuple:
    """令牌桶：桶容量=每分钟配额，按秒匀速补。返回 (ok, why, retry_after_s)。

    per_min<=0 = 不限流（默认，与 v1 一致）。
    """
    if per_min is None:
        try:
            per_min = int(_cfg("AGENTS_LANG_RATE_LIMIT_PER_MIN", 0) or 0)
        except (TypeError, ValueError):
            per_min = 0
    if per_min <= 0:
        return True, "", 0
    k = str(key or "?")
    t = now if now is not None else _now()
    cap = float(per_min)
    refill = cap / 60.0
    with _LOCK:
        st = _RATE.get(k)
        if st is None:
            st = [cap, t]
            _RATE[k] = st
        else:
            st[0] = min(cap, st[0] + max(0.0, t - st[1]) * refill)
            st[1] = t
        if st[0] >= 1.0:
            st[0] -= 1.0
            return True, "", 0
        need = (1.0 - st[0]) / refill if refill > 0 else 60.0
        return False, ("过来得太快（限 %d 条/分钟）——先缓一缓" % per_min), \
            max(1, int(round(need + 0.5)))


def _rate_reset() -> None:
    """清空限流桶（仅测试用；下划线私有，不是产品 API）。"""
    with _LOCK:
        _RATE.clear()


# ── 审计（opt-in；密钥/正文绝不原样落盘）────────────────────────
def _audit_path() -> str:
    try:
        from .. import config as _c
        return os.path.join(str(_c.ROOT_DIR), "agents_lang_audit.jsonl")
    except Exception:                                            # noqa: BLE001
        return os.path.join(os.path.expanduser("~"), ".xlly_harness",
                            "agents_lang_audit.jsonl")


def audit(rec: dict, enabled=None) -> bool:
    """写一条审计。rec 里的 `text` 会被折成指纹+长度（不原样落盘）。

    返回是否真的写了（关着 = False）。任何失败都不抛（审计绝不能拖垮通信）。
    """
    if enabled is None:
        enabled = bool(_cfg("AGENTS_LANG_AUDIT", False))
    if not enabled:
        return False
    try:
        r = dict(rec or {})
        t = r.pop("text", None)
        if t is not None:
            tb = str(t).encode("utf-8", "replace")
            r["text_sha1"] = hashlib.sha1(tb).hexdigest()[:8]
            r["text_len"] = len(tb)
        for k in ("sig", "secret", "token"):
            r.pop(k, None)
        r.setdefault("ts", time.strftime("%Y-%m-%d %H:%M:%S"))
        p = _audit_path()
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        try:
            if os.path.isfile(p) and os.path.getsize(p) > _ROTATE_BYTES:
                try:
                    os.replace(p, p + ".1")
                except OSError:
                    pass
        except OSError:
            pass
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception:                                    # noqa: BLE001
                pass
        return True
    except Exception:                                            # noqa: BLE001
        return False

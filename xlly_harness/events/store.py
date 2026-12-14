import os
import json
import threading
import time
import uuid
from datetime import datetime
from .. import config

# [2026-10-13 修·审计发现] `add/remove/set_enabled` 都是"读全量-改-写全量"，
# 而调用方包括服务端后台线程（TriggerEngine）与 HTTP 请求线程 —— 没有锁就会
# 互相覆盖，丢的是用户的触发规则。这里加进程内串行化（跨进程仍需单写者约定）。
_LOCK = threading.RLock()

# [2026-11-03 P1a] 事件引擎热路径的短缓存：每个事件都读一次 triggers.json
# 是纯浪费（实测在事件流里是每次 1 次磁盘读）。这里按「文件 mtime + TTL」缓存，
# 本进程增删改时显式失效；别的进程改了文件，mtime 变化也会让缓存立刻过期。
_CACHE = {"mtime": None, "ts": 0.0, "rules": None}


def _invalidate():
    _CACHE["ts"] = 0.0
    _CACHE["mtime"] = None
    _CACHE["rules"] = None


def _path():
    return os.path.join(config.ROOT_DIR, "triggers.json")


def _load():
    """读规则库。解析失败**改名留档**再回空库（别静默丢掉用户规则）。

    [2026-10-13 修·审计发现] 原来解析失败就 `return {"rules": []}` ——
    "读不到"和"库是空的"不可区分，紧跟着的一次 add 会把旧规则整份覆盖掉。
    现在坏文件先留档（triggers.json.corrupt-<时间戳>），数据仍在盘上可恢复。
    """
    p = _path()
    if not os.path.exists(p):
        return {"rules": []}
    try:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict):
            raise ValueError("规则库顶层不是对象")
        return d
    except Exception as _e:
        try:
            from ..quiet import note as _qnote
            bad = "%s.corrupt-%s" % (p, datetime.now().strftime("%Y%m%d-%H%M%S"))
            os.replace(p, bad)
            _qnote(RuntimeError("规则库解析失败，已留档到 %s：%s" % (bad, _e)),
                   "events/store:load-corrupt")
        except Exception:
            pass
        return {"rules": []}


def _save(d):
    """原子写规则库，返回 (ok, why)。

    [2026-10-13 修·审计发现] 原来是 `open(_path(),"w")` 直接截断重写：
    写一半中断 -> 半截 JSON -> 下次 `_load()` 静默回空库 ->
    随后任意一次 `add()` 就把用户的**全部定时/触发规则**覆盖掉。
    改走 utils.io.save_json（tmp + fsync + replace，失败带原因）。
    """
    try:
        from ..utils import io as _uio
        ok, why = _uio.save_json(_path(), d, backup=False)
        if not ok:
            from ..quiet import note as _qnote
            _qnote(RuntimeError("规则库写入失败：%s" % why), "events/store:save")
        return ok, why
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, e)


def add(on, action, params=None, when=None, name=""):
    with _LOCK:
        d = _load()
        rid = uuid.uuid4().hex[:8]
        d.setdefault("rules", []).append({
            "id": rid, "on": on, "action": action,
            "params": params or {}, "when": when or {},
            "name": name or f"{on} -> {action}",
            "enabled": True,
            "created": datetime.now().isoformat(),
        })
        _save(d)
        _invalidate()
        return rid


def remove(rid):
    with _LOCK:
        d = _load()
        before = len(d.get("rules") or [])
        d["rules"] = [r for r in (d.get("rules") or []) if r["id"] != rid]
        _save(d)
        _invalidate()
        return len(d["rules"]) < before


def list_all():
    with _LOCK:
        return _load().get("rules") or []


def cached_list(ttl=1.0):
    """规则列表的短 TTL 缓存（给 TriggerEngine 热路径用）。

    失效条件（任一）：本进程 add/remove/set_enabled；文件 mtime 变化；TTL 到期。
    规则增删改仍是「写完立刻可见」——本进程失效是显式的，别的进程靠 mtime。
    """
    p = _path()
    try:
        mt = os.path.getmtime(p)
    except OSError:
        mt = None
    now = time.time()
    with _LOCK:
        if (_CACHE["rules"] is not None and _CACHE["mtime"] == mt
                and (now - _CACHE["ts"]) < float(ttl)):
            return list(_CACHE["rules"])
        rules = _load().get("rules") or []
        _CACHE.update({"mtime": mt, "ts": now, "rules": rules})
        return list(rules)


def set_enabled(rid, on):
    with _LOCK:
        d = _load()
        for r in (d.get("rules") or []):
            if r["id"] == rid:
                r["enabled"] = on
                _save(d)
                _invalidate()
                return True
        return False

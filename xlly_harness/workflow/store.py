import os
import json
import threading
import uuid
from datetime import datetime
from .model import Workflow, Step
from .. import config

# [2026-10-13 修·审计发现] 与 events/store.py 同款问题：读-改-写无锁 + 直写，
# 写失败即丢全部工作流。这里加锁并收口到原子写。
_LOCK = threading.RLock()


def _path():
    return os.path.join(config.ROOT_DIR, "workflows.json")


def _load():
    """读工作流库；解析失败改名留档再回空库（别静默丢用户的工作流）。"""
    p = _path()
    if not os.path.exists(p):
        return {"workflows": []}
    try:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict):
            raise ValueError("工作流库顶层不是对象")
        return d
    except Exception as _e:
        try:
            from ..quiet import note as _qnote
            bad = "%s.corrupt-%s" % (p, datetime.now().strftime("%Y%m%d-%H%M%S"))
            os.replace(p, bad)
            _qnote(RuntimeError("工作流库解析失败，已留档到 %s：%s" % (bad, _e)),
                   "workflow/store:load-corrupt")
        except Exception:
            pass
        return {"workflows": []}


def _save(d):
    """原子写工作流库，返回 (ok, why)（原来直写、失败即丢全部）。"""
    try:
        from ..utils import io as _uio
        ok, why = _uio.save_json(_path(), d, backup=False)
        if not ok:
            from ..quiet import note as _qnote
            _qnote(RuntimeError("工作流库写入失败：%s" % why),
                   "workflow/store:save")
        return ok, why
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, e)


def add(name, trigger, steps, enabled=True):
    with _LOCK:
        d = _load()
        wid = uuid.uuid4().hex[:8]
        wf = {
            "id": wid, "name": name,
            "trigger": trigger or {},
            "steps": [s if isinstance(s, dict) else s.to_dict() for s in steps],
            "enabled": enabled,
            "created": datetime.now().isoformat(),
        }
        d.setdefault("workflows", []).append(wf)
        _save(d)
        return wid


def remove(wid):
    with _LOCK:
        d = _load()
        before = len(d.get("workflows") or [])
        d["workflows"] = [w for w in (d.get("workflows") or []) if w["id"] != wid]
        _save(d)
        return len(d["workflows"]) < before


def list_all():
    with _LOCK:
        return _load().get("workflows") or []


def get(wid):
    for w in list_all():
        if w["id"] == wid:
            return Workflow.from_dict(w)
    return None


def set_enabled(wid, on):
    with _LOCK:
        d = _load()
        for w in (d.get("workflows") or []):
            if w["id"] == wid:
                w["enabled"] = on
                _save(d)
                return True
        return False


def update(wf):
    with _LOCK:
        d = _load()
        for i, w in enumerate(d.get("workflows") or []):
            if w["id"] == wf.id:
                d["workflows"][i] = wf.to_dict()
                _save(d)
                return True
        return False

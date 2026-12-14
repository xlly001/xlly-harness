"""通知去重：同一通知只处理一次。"""

import os
import json
import hashlib
from datetime import datetime
from .. import config

_FILE = os.path.join(config.ROOT_DIR, "seen_notifications.json")
_MAX = 500


def _load():
    if not os.path.exists(_FILE):
        return {"seen": [], "last_purge": None}
    try:
        with open(_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"seen": [], "last_purge": None}


def _save(d):
    try:
        from ..utils.io import save_json
        save_json(_FILE, d, backup=False)
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "perception/store:26")


def _hash(n):
    """用关键字段拼 hash，作为去重 key。"""
    pkg = n.get("packageName", "")
    title = n.get("title", "")
    content = n.get("content", "") or n.get("text", "")
    post = n.get("postTime", 0)
    key = f"{pkg}|{title}|{content}|{post}"
    return hashlib.md5(key.encode("utf-8")).hexdigest()[:16]


def is_new(n):
    """True 表示第一次见（要处理），False 表示重复。"""
    d = _load()
    h = _hash(n)
    if h in d["seen"]:
        return False
    d["seen"].append(h)
    # 修剪
    if len(d["seen"]) > _MAX:
        d["seen"] = d["seen"][-int(_MAX * 0.7):]
    d["last_purge"] = datetime.now().isoformat()
    _save(d)
    return True


def reset():
    _save({"seen": [], "last_purge": None})

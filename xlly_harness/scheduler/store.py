"""定时任务存储。

[2026-10-01 审计修复] 原来用裸 json.dump 直接覆盖写，且「读-改-写」全程无锁：

  1. runner 后台线程会调 update_last()，web / CLI 同时在 add/remove/set_enabled，
     并发时既可能写坏文件，也会丢更新（后写者覆盖先写者）。
  2. _load() 出错时静默返回空任务表 —— 一旦文件被写坏，所有定时任务会
     「无声消失」，而且下一次 _save() 会把损坏内容彻底覆盖，无法找回。

现在对齐 storage/token_stats.py 的成熟做法：
  - 进程内 threading.Lock + 跨进程 fcntl.flock（无 fcntl 自动降级）；
  - 写盘改「临时文件 + os.replace」原子替换，读者永远看到完整文件；
  - _load() 遇到损坏先另存 .corrupt-<时间戳> 再降级，坏数据可人工找回。
"""
import os
import json
import shutil
import threading
from datetime import datetime
from .. import config
from ..quiet import note as _qnote

try:
    import fcntl as _fcntl
except Exception:
    _fcntl = None

_lock = threading.Lock()


def _path():
    return os.path.join(config.ROOT_DIR, "schedules.json")


def _empty():
    return {"enabled": True, "tasks": []}


def _load():
    if not os.path.exists(_path()):
        return _empty()
    try:
        with open(_path(), "r", encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict):
            raise ValueError("schedules.json 顶层不是对象")
        d.setdefault("enabled", True)
        d.setdefault("tasks", [])
        return d
    except Exception as e:
        # 不静默吞掉：坏文件留档，之后人工可恢复，也便于定位是谁写坏的。
        try:
            bad = _path() + ".corrupt-" + datetime.now().strftime("%Y%m%d-%H%M%S")
            shutil.copy2(_path(), bad)
            _qnote(e, "scheduler/store:_load 已备份 %s" % os.path.basename(bad))
        except Exception as _e:
            _qnote(_e, "scheduler/store.py:56")
        return _empty()


def _save(d):
    """原子写：先写临时文件再 os.replace，读者不会看到半截文件。

    [2026-10-13 修·审计发现] 补 flush + **fsync**：原来只有 tmp + replace，
    掉电时 rename 可能先于数据落盘 —— 用户排的定时任务会**整份消失**（文件在那儿、
    内容是空）。全仓原子写助手统一口径。
    """
    tmp = _path() + ".tmp.%d" % os.getpid()
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception as _e_fsync:                        # noqa: BLE001
                _qnote(_e_fsync, "scheduler/store:_save:fsync")
        os.replace(tmp, _path())
    except Exception as e:
        _qnote(e, "scheduler/store:_save")
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception as _e:
            _qnote(_e, "scheduler/store.py:73")
        raise


class _FileLock:
    """跨进程文件锁（fcntl 不可用时退化为仅进程内锁）。"""

    def __init__(self):
        self._fh = None

    def __enter__(self):
        if _fcntl is None:
            return self
        try:
            self._fh = open(_path() + ".lock", "a+")
            _fcntl.flock(self._fh, _fcntl.LOCK_EX)
        except Exception:
            self._fh = None
        return self

    def __exit__(self, *exc):
        if self._fh is not None:
            try:
                _fcntl.flock(self._fh, _fcntl.LOCK_UN)
                self._fh.close()
            except Exception as _e:
                _qnote(_e, "scheduler/store.py:99")
            self._fh = None
        return False


def add(expr, prompt, name=""):
    import uuid
    with _lock, _FileLock():
        d = _load()
        tid = uuid.uuid4().hex[:8]
        d["tasks"].append({
            "id": tid, "expr": expr, "prompt": prompt,
            "name": name or prompt[:30],
            "enabled": True,
            "last_run": None,
            "created": datetime.now().isoformat(),
        })
        _save(d)
        return tid


def remove(tid):
    with _lock, _FileLock():
        d = _load()
        before = len(d["tasks"])
        d["tasks"] = [t for t in d["tasks"] if t["id"] != tid]
        if len(d["tasks"]) == before:
            return False
        _save(d)
        return True


def list_all():
    with _lock, _FileLock():
        return _load()["tasks"]


def set_enabled(tid, on):
    with _lock, _FileLock():
        d = _load()
        for t in d["tasks"]:
            if t["id"] == tid:
                t["enabled"] = on
                _save(d)
                return True
        return False


def global_enabled(on=None):
    with _lock, _FileLock():
        d = _load()
        if on is None:
            return d.get("enabled", True)
        d["enabled"] = on
        _save(d)
        return True


def update_last(tid, iso):
    with _lock, _FileLock():
        d = _load()
        for t in d["tasks"]:
            if t["id"] == tid:
                t["last_run"] = iso
                _save(d)
                return True
        return False

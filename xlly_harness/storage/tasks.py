"""任务清单存储：跨轮次、跨重启持久化 agent 自己的待办与进度。

设计要点：
- 每个会话（session）一份独立清单，互不干扰；
- 单文件 JSON，写入用「临时文件 + os.replace」保证原子性，
  避免进程被系统杀掉时写坏文件；
- 读时容错：文件缺失/损坏都回退到空结构，绝不让上层崩；
- 任务状态机：pending -> in_progress -> done / blocked。

数据结构：
{
  "sessions": {
     "<session>": [
        {"id": "t1", "title": "...", "note": "...",
         "status": "pending", "priority": 0,
         "parent": "", "created": "...", "updated": "...",
         "done_at": ""},
        ...
     ]
  }
}
"""
import json
import os
import tempfile
import threading
from datetime import datetime

from .. import config

STATUSES = ("pending", "in_progress", "done", "blocked")

# 进程内串行化"读全量 - 改 - 写全量"。
#
# [2026-10-15 修·实跑发现] 本模块此前**连进程内锁都没有**，而工具调用是并行的
# （`agent/parallel_tools` 用 ThreadPoolExecutor）：同一回合里两次 `task_add`
# 各自 `_load()` 出同一份清单、各自 append 自己的那条、再各自 `_save()` ——
# 后写的把先写的整条覆盖，而两边都回报"已加入任务"。
# 跨进程仍靠"同 ROOT_DIR 单写者"这个约定（与 reflector/token_stats 同口径）。
_LOCK = threading.RLock()


def _locked(fn):
    def _w(*a, **kw):
        with _LOCK:
            return fn(*a, **kw)
    _w.__name__ = getattr(fn, "__name__", "_w")
    _w.__doc__ = getattr(fn, "__doc__", None)
    return _w


def _path():
    return os.path.join(config.ROOT_DIR, "tasks.json")


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _load():
    p = _path()
    if not os.path.exists(p):
        return {"sessions": {}}
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {"sessions": {}}
        data.setdefault("sessions", {})
        return data
    except Exception as _e:
        # [2026-10-13 修·审计发现] 原来是**静默回空库**：文件损坏（写到一半、被同步
        # 工具截断、手工改坏）时，用户此前的任务清单**无痕消失**，接下来任何一次
        # `_save` 还会用空库把最后那点残骸覆盖掉 —— 数据彻底没了。
        # 现在与 workflow/store、events/store 同一处置：**改名留档**（.corrupt-<时刻>）
        # 再回空库，用户至少还能把文件捞回来。
        try:
            from ..quiet import note as _qnote
            bad = "%s.corrupt-%s" % (p, datetime.now().strftime("%Y%m%d-%H%M%S"))
            os.replace(p, bad)
            _qnote(RuntimeError("任务库解析失败，已留档到 %s：%s" % (bad, _e)),
                   "storage/tasks:load-corrupt")
        except Exception:                                        # noqa: BLE001
            pass
        return {"sessions": {}}


def _save(data):
    """原子写：同目录临时文件 -> flush -> fsync -> os.replace。

    [2026-10-13 修·审计发现] 这里原来只有"tmp + os.replace"、**缺 fsync** ——
    与 goal_mode/state.py、agents/autopilot.save 当初那两处 P0 是同一个问题：
    本机是 U 盘，掉电时 rename 可能**先于**数据落盘，结果是"文件在那儿、内容为空"，
    任务清单整份丢。现在与全仓其余原子写助手统一（12 个助手同一口径）。
    """
    p = _path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(p), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception as _e_fsync:                        # noqa: BLE001
                from ..quiet import note as _qnote
                _qnote(_e_fsync, "storage/tasks:_save:fsync")
        os.replace(tmp, p)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _list_of(data, session):
    return data["sessions"].setdefault(session, [])


def _next_id(items):
    used = set()
    for it in items:
        tid = str(it.get("id", ""))
        if tid.startswith("t") and tid[1:].isdigit():
            used.add(int(tid[1:]))
    n = 1
    while n in used:
        n += 1
    return f"t{n}"


@_locked
def add(session, title, note="", priority=0, parent=""):
    data = _load()
    items = _list_of(data, session)
    tid = _next_id(items)
    now = _now()
    task = {
        "id": tid,
        "title": (title or "").strip(),
        "note": note or "",
        "status": "pending",
        "priority": int(priority or 0),
        "parent": parent or "",
        "created": now,
        "updated": now,
        "done_at": "",
    }
    items.append(task)
    _save(data)
    return task


def find(session, tid):
    for it in _load()["sessions"].get(session, []):
        if str(it.get("id")) == str(tid):
            return it
    return None


@_locked
def update(session, tid, status=None, note=None, priority=None, title=None):
    data = _load()
    items = _list_of(data, session)
    for it in items:
        if str(it.get("id")) != str(tid):
            continue
        if title is not None and str(title).strip():
            it["title"] = str(title).strip()
        if note is not None:
            it["note"] = note
        if priority is not None:
            it["priority"] = int(priority)
        if status is not None:
            if status not in STATUSES:
                return None, f"未知状态 {status}，可用：{', '.join(STATUSES)}"
            it["status"] = status
            it["done_at"] = _now() if status == "done" else ""
        it["updated"] = _now()
        _save(data)
        return it, None
    return None, f"任务不存在：{tid}"


@_locked
def remove(session, tid):
    data = _load()
    items = _list_of(data, session)
    before = len(items)
    data["sessions"][session] = [
        it for it in items if str(it.get("id")) != str(tid)]
    _save(data)
    return before - len(data["sessions"][session])


@_locked
def clear(session, done_only=True):
    data = _load()
    items = _list_of(data, session)
    if done_only:
        kept = [it for it in items if it.get("status") != "done"]
        n = len(items) - len(kept)
        data["sessions"][session] = kept
    else:
        n = len(items)
        data["sessions"][session] = []
    _save(data)
    return n


def listing(session, status=None):
    items = list(_load()["sessions"].get(session, []))
    if status:
        items = [it for it in items if it.get("status") == status]
    # 排序：未完成优先，其次优先级降序，再按创建顺序
    order = {"in_progress": 0, "pending": 1, "blocked": 2, "done": 3}
    items.sort(key=lambda x: (order.get(x.get("status"), 9),
                              -int(x.get("priority") or 0),
                              x.get("created", "")))
    return items


def summary(session):
    items = _load()["sessions"].get(session, [])
    stat = {s: 0 for s in STATUSES}
    for it in items:
        stat[it.get("status", "pending")] = \
            stat.get(it.get("status", "pending"), 0) + 1
    stat["total"] = len(items)
    return stat


def sessions_with_tasks():
    data = _load()
    return {k: len(v) for k, v in data["sessions"].items() if v}

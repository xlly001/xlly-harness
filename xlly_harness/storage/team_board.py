"""团队任务板：给 Lead / 子 Agent 共享的「谁干什么、到哪一步、凭什么算完成」。

与 `storage/tasks.py` 的分工（不要混用）
--------------------------------------
- `tasks.py`：**会话级个人待办**，按 session 分桶，只给当前 agent 自己看。
- `team_board.py`：**全团队共享任务板**，一个数据根一份 `team_board.json`，
  带 owner / 依赖 / 写作用域 / 证据闸门，Lead 与所有子 Agent 共读共写。

契约见 `docs/ai/TEAM.md` §2。API 全部返回 dict，出错返回 `{"error": ...}`，
**从不向调用方抛异常** —— 编排链路里一次抛异常就会把整轮 task 流带崩。

数据结构
--------
{
  "version": 1,
  "tasks": {"task-1": {...}},
  "_next_id": 2
}

`id` 自增**不复用**：`_next_id` 持久化，只增不减（删过/改过 id 也不会回退），
否则「task-1 被重建成另一件事」会让已经发出的引用指错对象。

并发与落盘（与 `storage/tasks.py` 同口径）
------------------------------------------
- 进程内：`threading.RLock` 串行化「读全量 - 改 - 写全量」。没有它，
  并行的 `team_task_create` 会各自读到同一份、各自写回，后写的整条覆盖先写的。
- 跨进程：同数据根单写者约定（与 tasks/jobs/token_stats 一致）。
- 原子写：同目录 mkstemp -> flush -> fsync -> os.replace（U 盘掉电安全）。
- 损坏留档：解析失败改名 `*.corrupt-<时刻>` 再回空板，**不静默清空**。

CAS（乐观并发）
---------------
`claim` / `complete` / `release` / `update` 必须带 `expected_revision`；
不匹配返回 `{"error": ..., "task": <当前值>}`，调用方拿当前 revision 重试即可。
"""
import json
import os
import tempfile
import threading
from datetime import datetime

from .. import config

VERSION = 1
STATUSES = ("pending", "in_progress", "completed")

# 进程内串行化"读全量 - 改 - 写全量"（理由同 storage/tasks.py 顶部注释）。
_LOCK = threading.RLock()


def _locked(fn):
    def _w(*a, **kw):
        with _LOCK:
            try:
                return fn(*a, **kw)
            except Exception as e:                               # noqa: BLE001
                return {"error": "%s 失败：%s" % (fn.__name__, e)}
    _w.__name__ = getattr(fn, "__name__", "_w")
    _w.__doc__ = getattr(fn, "__doc__", None)
    return _w


def _path():
    return os.path.join(config.ROOT_DIR, "team_board.json")


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _empty():
    return {"version": VERSION, "tasks": {}, "_next_id": 1}


def _norm(data):
    """把任意读到的东西收敛成合法结构（字段缺失/类型不对都就地修复）。"""
    if not isinstance(data, dict):
        data = {}
    tasks = data.get("tasks")
    if not isinstance(tasks, dict):
        tasks = {}
    clean = {}
    max_n = 0
    for tid, t in tasks.items():
        if not isinstance(t, dict):
            continue
        tid = str(t.get("id") or tid)
        if not tid:
            continue
        status = t.get("status")
        if status not in STATUSES:
            status = "pending"
        try:
            rev = max(0, int(t.get("revision") or 0))
        except (TypeError, ValueError):
            rev = 0
        # 自增水位：既看 id 序号，也看存量 revision，避免文件被手工回滚后重号。
        if tid.startswith("task-") and tid[5:].isdigit():
            max_n = max(max_n, int(tid[5:]))
        clean[tid] = {
            "id": tid,
            "subject": str(t.get("subject") or ""),
            "description": str(t.get("description") or ""),
            "status": status,
            "owner": str(t.get("owner") or ""),
            "created_by": str(t.get("created_by") or ""),
            "revision": rev,
            "blocked_by": _str_list(t.get("blocked_by")),
            "write_scopes": _str_list(t.get("write_scopes")),
            "evidence": str(t.get("evidence") or ""),
            "result": str(t.get("result") or ""),
            "created_ts": str(t.get("created_ts") or ""),
            "updated_ts": str(t.get("updated_ts") or ""),
        }
    try:
        nxt = int(data.get("_next_id") or 1)
    except (TypeError, ValueError):
        nxt = 1
    out = {"version": VERSION, "tasks": clean,
           "_next_id": max(nxt, max_n + 1)}
    return out


def _str_list(v):
    if v is None:
        return []
    if isinstance(v, str):
        v = [v]
    try:
        items = list(v)
    except TypeError:
        return []  # 有意：非可遍历输入 = 没有成员，归一化为空清单
    seen = []
    for x in items:
        s = str(x or "").strip()
        if s and s not in seen:
            seen.append(s)
    return seen


def _load():
    p = _path()
    if not os.path.exists(p):
        return _empty()
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        return _norm(data)
    except Exception as e:                                       # noqa: BLE001
        # 不留档就回空库 = 用户的任务板无痕消失，且下一次 _save 会把残骸覆盖掉。
        try:
            from ..quiet import note as _qnote
            bad = "%s.corrupt-%s" % (p, datetime.now().strftime("%Y%m%d-%H%M%S"))
            os.replace(p, bad)
            _qnote(RuntimeError("团队任务板解析失败，已留档到 %s：%s" % (bad, e)),
                   "storage/team_board:load-corrupt")
        except Exception:                                        # noqa: BLE001
            pass  # 有意 best-effort：留档动作失败不阻断；解析失败已有 _qnote 留痕
        return _empty()


def _save(data):
    """原子写：同目录临时文件 -> flush -> fsync -> os.replace。"""
    p = _path()
    d = os.path.dirname(p)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception as e:                               # noqa: BLE001
                from ..quiet import note as _qnote
                _qnote(e, "storage/team_board:_save:fsync")
        os.replace(tmp, p)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass  # 有意 best-effort：临时文件清理尽力而为；主异常照常 raise
        raise


def _all_completed(tasks, tid, _seen=None):
    """依赖链（含传递依赖）是否全部 completed。悬空 id 视为未满足。"""
    seen = _seen if _seen is not None else set()
    if tid in seen:
        return False
    seen.add(tid)
    t = tasks.get(tid)
    if not t or t.get("status") != "completed":
        return False
    for dep in t.get("blocked_by") or []:
        if not _all_completed(tasks, dep, seen):
            return False
    return True


def _is_ready(tasks, task):
    for dep in task.get("blocked_by") or []:
        if not _all_completed(tasks, dep):
            return False
    return True


def _public(task, tasks):
    out = dict(task)
    out["ready"] = _is_ready(tasks, task)
    return out


def _unmet(key, want, got):
    return "%s 不匹配：期望 %r，当前 %r" % (key, want, got)


def _cas(task, expected_revision):
    """CAS 前置检查：返回错误串或 None。expected_revision 缺失=明确拒绝。"""
    if expected_revision is None or expected_revision == "":
        return "缺少 expected_revision（先 team_task_get 取当前 revision）"
    try:
        exp = int(expected_revision)
    except (TypeError, ValueError):
        return "expected_revision 必须是整数：%r" % (expected_revision,)
    cur = int(task.get("revision") or 0)
    if exp != cur:
        return _unmet("revision", exp, cur)
    return None


def _cas_err(tasks, task, msg):
    return {"error": msg, "task": _public(task, tasks)}


def _sorted(tasks):
    def key(t):
        n = int(t["id"][5:]) if t["id"].startswith("task-") and t["id"][5:].isdigit() else 0
        return (n, t["id"])
    return [tasks[k] for k in sorted(tasks, key=lambda k: key(tasks[k]))]


# ───────────────────────────── 公开 API ─────────────────────────────

@_locked
def create(subject, description="", created_by="", blocked_by=None,
           write_scopes=None):
    """建任务。subject 非空；blocked_by 里的 id 可以不存在（视为未满足）。"""
    subj = str(subject or "").strip()
    if not subj:
        return {"error": "subject 不能为空"}
    data = _load()
    tasks = data["tasks"]
    n = int(data.get("_next_id") or 1)
    tid = "task-%d" % n
    while tid in tasks:                                          # 自增不复用
        n += 1
        tid = "task-%d" % n
    data["_next_id"] = n + 1
    now = _now()
    task = {
        "id": tid,
        "subject": subj,
        "description": str(description or ""),
        "status": "pending",
        "owner": "",
        "created_by": str(created_by or ""),
        "revision": 1,
        "blocked_by": _str_list(blocked_by),
        "write_scopes": _str_list(write_scopes),
        "evidence": "",
        "result": "",
        "created_ts": now,
        "updated_ts": now,
    }
    tasks[tid] = task
    _save(data)
    return {"task": _public(task, tasks)}


@_locked
def get(task_id):
    data = _load()
    task = data["tasks"].get(str(task_id or ""))
    if not task:
        return {"error": "任务不存在：%s" % (task_id,)}
    return {"task": _public(task, data["tasks"])}


@_locked
def list_tasks(status=None, owner=None, ready=None):
    """列表。ready 按 blocked_by（含传递依赖）现算；owner=空串取未认领。"""
    data = _load()
    tasks = data["tasks"]
    out = []
    for t in _sorted(tasks):
        if status and t.get("status") != status:
            continue
        if owner is not None and str(t.get("owner") or "") != str(owner):
            continue
        pub = _public(t, tasks)
        if ready is not None and bool(pub["ready"]) != bool(ready):
            continue
        out.append(pub)
    return {"tasks": out, "count": len(out)}


@_locked
def claim(task_id, owner, expected_revision):
    """pending -> in_progress。已认领/已完成一律拒绝（状态机单向）。"""
    data = _load()
    tasks = data["tasks"]
    task = tasks.get(str(task_id or ""))
    if not task:
        return {"error": "任务不存在：%s" % (task_id,)}
    who = str(owner or "").strip()
    if not who:
        return {"error": "owner 不能为空（认领必须落到具体成员）"}
    err = _cas(task, expected_revision)
    if err:
        return _cas_err(tasks, task, err)
    if task["status"] != "pending":
        return _cas_err(tasks, task,
                        "只能认领 pending 任务，当前是 %s" % task["status"])
    task["status"] = "in_progress"
    task["owner"] = who
    task["revision"] = int(task["revision"]) + 1
    task["updated_ts"] = _now()
    _save(data)
    return {"task": _public(task, tasks)}


@_locked
def complete(task_id, owner, expected_revision, evidence="", result=""):
    """in_progress -> completed。**证据必填**：没有命令+输出的完成不算完成。"""
    data = _load()
    tasks = data["tasks"]
    task = tasks.get(str(task_id or ""))
    if not task:
        return {"error": "任务不存在：%s" % (task_id,)}
    who = str(owner or "").strip()
    if not who:
        return {"error": "owner 不能为空（完成必须标明是谁完成的）"}
    err = _cas(task, expected_revision)
    if err:
        return _cas_err(tasks, task, err)
    ev = str(evidence or "").strip()
    if not ev:
        return _cas_err(tasks, task, "缺少证据：complete 必须带 evidence（命令 + 输出摘要）")
    if task["status"] == "completed":
        return _cas_err(tasks, task, "任务已完成，无需重复完成")
    if task["status"] != "in_progress":
        return _cas_err(tasks, task,
                        "只能完成 in_progress 任务，当前是 %s" % task["status"])
    if task.get("owner") and task["owner"] != who:
        return _cas_err(tasks, task, _unmet("owner", who, task["owner"]))
    task["status"] = "completed"
    task["owner"] = who
    task["evidence"] = ev
    if result is not None:
        task["result"] = str(result or "")
    task["revision"] = int(task["revision"]) + 1
    task["updated_ts"] = _now()
    _save(data)
    return {"task": _public(task, tasks)}


@_locked
def release(task_id, owner, expected_revision):
    """回到 pending 并清 owner。仅 in_progress 可释放。"""
    data = _load()
    tasks = data["tasks"]
    task = tasks.get(str(task_id or ""))
    if not task:
        return {"error": "任务不存在：%s" % (task_id,)}
    who = str(owner or "").strip()
    err = _cas(task, expected_revision)
    if err:
        return _cas_err(tasks, task, err)
    if task["status"] != "in_progress":
        return _cas_err(tasks, task,
                        "只能释放 in_progress 任务，当前是 %s" % task["status"])
    if task.get("owner") and who and task["owner"] != who:
        return _cas_err(tasks, task, _unmet("owner", who, task["owner"]))
    task["status"] = "pending"
    task["owner"] = ""
    task["revision"] = int(task["revision"]) + 1
    task["updated_ts"] = _now()
    _save(data)
    return {"task": _public(task, tasks)}


_EDITABLE = ("subject", "description", "blocked_by", "write_scopes")


@_locked
def update(task_id, expected_revision, **fields):
    """改 subject/description/blocked_by/write_scopes。其余字段不可改。"""
    data = _load()
    tasks = data["tasks"]
    task = tasks.get(str(task_id or ""))
    if not task:
        return {"error": "任务不存在：%s" % (task_id,)}
    err = _cas(task, expected_revision)
    if err:
        return _cas_err(tasks, task, err)
    unknown = [k for k in fields if k not in _EDITABLE]
    if unknown:
        return _cas_err(tasks, task,
                        "不可修改字段：%s（可用：%s）"
                        % (", ".join(unknown), ", ".join(_EDITABLE)))
    changed = False
    if "subject" in fields and fields["subject"] is not None:
        subj = str(fields["subject"]).strip()
        if not subj:
            return _cas_err(tasks, task, "subject 不能为空")
        if subj != task["subject"]:
            task["subject"] = subj
            changed = True
    if "description" in fields and fields["description"] is not None:
        d = str(fields["description"])
        if d != task["description"]:
            task["description"] = d
            changed = True
    for key in ("blocked_by", "write_scopes"):
        if key in fields and fields[key] is not None:
            v = _str_list(fields[key])
            if v != task[key]:
                task[key] = v
                changed = True
    if not changed:
        return _cas_err(tasks, task, "没有实际改动（未提供可修改字段）")
    task["revision"] = int(task["revision"]) + 1
    task["updated_ts"] = _now()
    _save(data)
    return {"task": _public(task, tasks)}


# ───────────────────── 便捷读取（界面只读接入用） ─────────────────────

def summary():
    """一眼看板：各状态计数 + 总数。供 /team 模式与 TUI 侧栏只读展示。"""
    try:
        tasks = _load()["tasks"]
        stat = {s: 0 for s in STATUSES}
        for t in tasks.values():
            stat[t.get("status", "pending")] = \
                stat.get(t.get("status", "pending"), 0) + 1
        stat["total"] = len(tasks)
        stat["ready"] = sum(1 for t in tasks.values() if _is_ready(tasks, t))
        return stat
    except Exception as e:                                       # noqa: BLE001
        return {"error": "summary 失败：%s" % e}


def ready_tasks(owner=None):
    """可直接开工的 pending 任务（供 Lead 派活）。"""
    return list_tasks(status="pending", owner=owner, ready=True)

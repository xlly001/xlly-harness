"""任务队列：状态机 + 持久化 + 优先级。"""
import os, json, time, threading, tempfile, shutil
import sys
from ...quiet import note as _qnote

PENDING="pending"; RUNNING="running"; DONE="done"
FAILED="failed"; CANCELLED="cancelled"
#: 已发出但拿不到"受理证据"（例如 HTTP 2xx 但响应里没有 id/ok/error）。
#: [2026-11-07 修·假 DONE] 以前这种结果直接记 DONE，等于把"没验证"当"做成"。
UNVERIFIED="unverified"
TERMINAL={DONE,FAILED,CANCELLED,UNVERIFIED}
TRANS={PENDING:{RUNNING,CANCELLED}, RUNNING:{DONE,FAILED,CANCELLED,UNVERIFIED},
       DONE:set(), FAILED:{PENDING}, CANCELLED:set(), UNVERIFIED:set()}
_lock = threading.RLock()
_pending=[]; _running={}; _done={}
#: 上次进程遗留的 pending/running 记录：只展示，不重跑、不改盘
#: （多进程共用同一数据根时，贸然改写会把别人正在跑的任务标死）。
_orphans=[]

def _dir():
    try:
        from ... import config
        return os.path.join(config.ROOT_DIR, "tasks")
    except Exception:
        _qnote(sys.exc_info()[1], "capabilities/tasks/queue:16")
        return os.path.expanduser("~/.xlly_harness/tasks")

class Task:
    def __init__(self, name, kind="shell", params=None, priority=5, timeout=600):
        import uuid
        self.id=uuid.uuid4().hex[:12]; self.name=name; self.kind=kind
        self.params=params or {}; self.priority=int(priority); self.timeout=int(timeout)
        self.status=PENDING; self.created=time.time()
        self.started=None; self.finished=None
        self.result=None; self.error=None; self.retries=0; self.max_retries=2
    def transit(self,s):
        if s not in TRANS.get(self.status,set()):
            raise ValueError(f"{self.status}->{s}")
        self.status=s
        if s==RUNNING and not self.started: self.started=time.time()
        if s in TERMINAL: self.finished=time.time()
    def elapsed(self):
        if self.started and self.finished: return round(self.finished-self.started,2)
        if self.started: return round(time.time()-self.started,2)
        return 0
    def to_dict(self):
        return {"id":self.id,"name":self.name,"kind":self.kind,"status":self.status,
                "priority":self.priority,"created":self.created,"started":self.started,
                "finished":self.finished,"elapsed":self.elapsed(),
                "result":str(self.result)[:500] if self.result else None,
                "error":self.error,"retries":self.retries}
    @classmethod
    def from_dict(cls, d):
        """从落盘记录还原（只还原展示/查询需要的字段）。"""
        t=cls(str(d.get("name") or "?"), str(d.get("kind") or "shell"), {},
              int(d.get("priority") or 5))
        if isinstance(d.get("id"), str) and d["id"]: t.id=d["id"]
        st=d.get("status")
        t.status=st if st in TERMINAL|{PENDING,RUNNING} else FAILED
        t.created=d.get("created") or t.created
        t.started=d.get("started"); t.finished=d.get("finished")
        t.result=d.get("result"); t.error=d.get("error")
        try: t.retries=int(d.get("retries") or 0)
        except Exception: t.retries=0
        return t

def _persist(t):
    try:
        os.makedirs(_dir(),exist_ok=True)
        p=os.path.join(_dir(),f"{t.id}.json")
        fd,tmp=tempfile.mkstemp(dir=_dir(),suffix=".tmp")
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(t.to_dict(),f,ensure_ascii=False,indent=2)
            # [2026-10-13 修·审计发现] 补 flush + fsync（原来只有 tmp + replace）。
            # 队列任务是"派出去的活"的持久记录：掉电留空文件后，`_pending` 与盘上
            # 对不上，web 端"待办列表"会显示成空的（而任务其实还没做完）。
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception as _e_fsync:                        # noqa: BLE001
                _qnote(_e_fsync, "capabilities/tasks/queue:_persist:fsync")
        os.replace(tmp,p)
    except Exception:
        _qnote(sys.exc_info()[1], "capabilities/tasks/queue:50")
        pass

def submit(task):
    with _lock:
        _pending.append(task)
        _pending.sort(key=lambda x:(x.priority,x.created))
    _persist(task); return task

def take_next():
    with _lock:
        if not _pending: return None
        t=_pending.pop(0); t.transit(RUNNING); _running[t.id]=t
        return t

def finish(tid,status,result=None,error=None):
    with _lock:
        t=_running.pop(tid,None)
        if not t: return None
        t.result=result; t.error=error
        try: t.transit(status)
        except Exception:
            _qnote(sys.exc_info()[1], "capabilities/tasks/queue:70")
            t.status=status
        _done[tid]=t
        while len(_done)>100: _done.pop(next(iter(_done)))
    _persist(t); return t

def cancel(tid):
    with _lock:
        for i,t in enumerate(_pending):
            if t.id==tid:
                _pending.pop(i); t.transit(CANCELLED); _done[tid]=t
                _persist(t); return t
    return None

def get(tid):
    with _lock:
        for t in _pending:
            if t.id==tid: return t
        if tid in _running: return _running[tid]
        for t in _orphans:
            if t.id==tid: return t
        return _done.get(tid)

def is_orphan(tid):
    with _lock:
        return any(t.id==tid for t in _orphans)
def list_orphans():
    with _lock: return list(_orphans)

def stats():
    with _lock:
        return {"pending":len(_pending),"running":len(_running),"done":len(_done),
                "orphaned":len(_orphans),
                "total":len(_pending)+len(_running)+len(_done)+len(_orphans)}

def list_pending():
    with _lock: return list(_pending)
def list_running():
    with _lock: return list(_running.values())
def list_done(n=20):
    with _lock: return list(_done.values())[-n:]

def _load(max_records=200):
    """启动时回读落盘记录。

    [2026-11-07 修·重启后全空] 旧实现只 `_persist()` 写盘，**从不读回**，
    进程重启后 `task_queue_list` 必然空——不是设计为"仅本进程内有效"，
    而是读写不对称的缺陷。这里把终态记录装回 `_done` 供查询；上次进程
    遗留的 pending/running 只放进 `_orphans` 展示，**不重跑、不改盘**：
    这些任务可能属于另一个仍活着的进程，贸然改写会把它标死。
    """
    try:
        names=[n for n in os.listdir(_dir()) if n.endswith(".json")]
    except OSError:
        return
    items=[]
    for n in names:
        try:
            with open(os.path.join(_dir(),n),encoding="utf-8") as f:
                d=json.load(f)
            if isinstance(d,dict): items.append(d)
        except Exception:
            _qnote(sys.exc_info()[1], "capabilities/tasks/queue:_load")
    items.sort(key=lambda x: x.get("created") or 0)
    with _lock:
        for d in items[-int(max_records):]:
            t=Task.from_dict(d)
            if t.status in TERMINAL: _done[t.id]=t
            else: _orphans.append(t)

try: _load()
except Exception:
    _qnote(sys.exc_info()[1], "capabilities/tasks/queue:_load:boot")

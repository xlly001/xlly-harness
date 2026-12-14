"""Turn 管理，支持中断和延迟清理。"""
import threading
import uuid
import time
import queue as _q
from datetime import datetime

_turns = {}
_lock = threading.Lock()
_KEEP_SECONDS = 300


class Turn:
    def __init__(self, session, workspace=None):
        self.id = uuid.uuid4().hex[:10]
        self.session = session
        # [2026-09-29 isolation] 回合自带工作区归属：保存历史时显式使用，
        # 不再依赖全局 STATE（用户运行中切/建对话会把历史写错文件）。
        self.workspace = workspace or "default"
        self.stop = threading.Event()
        self.started = datetime.now().isoformat()
        self.started_ts = time.time()
        self.thread = None
        self.buffer = None
        self.images = []
        self.done_ts = None
        self.inbox = _q.Queue()

    def pull_inbox(self):
        msgs = []
        while True:
            try:
                msgs.append(self.inbox.get_nowait())
            except _q.Empty:
                break
        return msgs

    def to_dict(self):
        return {
            "id": self.id,
            "session": self.session,
            "workspace": self.workspace,
            "started": self.started,
            "stopped": self.stop.is_set(),
            "done": self.done_ts is not None,
        }


def _gc():
    now = time.time()
    to_del = []
    with _lock:
        for tid, t in _turns.items():
            if t.done_ts and now - t.done_ts > _KEEP_SECONDS:
                to_del.append(tid)
            elif not t.done_ts and now - t.started_ts > 3600:
                to_del.append(tid)
        for tid in to_del:
            _turns.pop(tid, None)


def create(session, workspace=None):
    _gc()
    t = Turn(session, workspace=workspace)
    with _lock:
        _turns[t.id] = t
    return t


def get(turn_id):
    with _lock:
        return _turns.get(turn_id)


def finish(turn_id):
    t = get(turn_id)
    if t:
        t.done_ts = time.time()


def interrupt(turn_id):
    t = get(turn_id)
    if not t:
        return False
    t.stop.set()
    return True


def interrupt_all():
    """请求停止**所有在跑的**回合，返回实际请求到的个数。

    [2026-10-16 修] 原来把**已结束**的回合（`done_ts` 已置）也一起算进去 ——
    调用方（关停路径）拿这个数字报告"已请求停止 N 个"，于是 N 里混着早已收尾的回合，
    报出来的数字比事实大。现在跳过已结束的：**没在跑的不算"请求停止"**。
    """
    with _lock:
        ids = list(_turns.keys())
    n = 0
    for i in ids:
        t = get(i)
        if t is None or t.done_ts:
            continue
        if interrupt(i):
            n += 1
    return n


def list_active():
    with _lock:
        return [t.to_dict() for t in _turns.values() if not t.done_ts]

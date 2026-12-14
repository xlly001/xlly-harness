
import os
import json
import time
import threading
from datetime import datetime, date
from .. import config
# [2026-11-01 修] 模块级绑定，别在函数体里再 import —— 局部 import 会让这个名字
# 在整个函数里变成局部名，早于它的使用点会抛 UnboundLocalError。
from ..quiet import note as _qnote

TRACE_DIR = os.path.join(config.ROOT_DIR, "traces")
os.makedirs(TRACE_DIR, exist_ok=True)

_local = threading.local()
# [2026-11-03] 并行工具会在多个线程同时写同一个 trace 文件（span_start/span_end）。
# 实测并发 append 偶发丢行（并行 2 工具，3 次里 2 次少一条 span_start/end），
# 这里用进程内锁把「打开 + 写一行 + 关闭」串行化：代价可忽略（只在有 trace 时）。
_WRITE_LOCK = threading.Lock()


def _today_dir():
    d = os.path.join(TRACE_DIR, str(date.today()))
    os.makedirs(d, exist_ok=True)
    return d


def _now():
    return datetime.now().isoformat(timespec="milliseconds")


def _write(record):
    tid = record.get("trace_id")
    if not tid:
        return
    # [2026-11-01 修] `_today_dir()` 原来在 try **外面**：磁盘只读/目录被占用/
    # makedirs 抛 OSError 时，异常会直接冲出 trace 这一层，撞进主循环的
    # `_emit()` —— 而那里历史上有局部 import 遮蔽 `_qnote` 的坑，用户最终看到
    # 的是 "cannot access local variable '_qnote'"，真因（写不了 traces 目录）被
    # 彻底盖住。trace 只是旁路观测，任何情况都不许影响回合。
    try:
        path = os.path.join(_today_dir(), f"{tid}.jsonl")
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with _WRITE_LOCK:
            with open(path, "a", encoding="utf-8") as f:
                f.write(line)
    except Exception as _e:
        _qnote(_e, "trace/recorder:33")


def start_trace(name="turn"):
    import uuid
    tid = uuid.uuid4().hex[:12]
    _local.trace_id = tid
    _local.stack = []
    _local.start_ts = time.time()
    _write({"type": "trace_start", "trace_id": tid,
            "name": name, "ts": _now()})
    return tid


def end_trace(status="ok"):
    tid = getattr(_local, "trace_id", None)
    if not tid:
        return
    _write({
        "type": "trace_end", "trace_id": tid, "status": status,
        "duration_ms": int((time.time() - getattr(_local, "start_ts", time.time())) * 1000),
        "ts": _now(),
    })
    _local.trace_id = None
    _local.stack = []


class _Span:
    def __init__(self, name, kind, meta):
        import uuid
        self.name = name
        self.kind = kind
        self.meta = meta
        self.span_id = uuid.uuid4().hex[:8]
        self.parent = None
        self.start = None

    def __enter__(self):
        tid = getattr(_local, "trace_id", None)
        if not tid:
            return self
        stack = getattr(_local, "stack", None)
        if stack is None:
            _local.stack = []
            stack = _local.stack
        self.parent = stack[-1] if stack else None
        stack.append(self.span_id)
        self.start = time.time()
        _write({
            "type": "span_start", "trace_id": tid,
            "span_id": self.span_id, "parent": self.parent,
            "name": self.name, "kind": self.kind, "meta": self.meta,
            "ts": _now(),
        })
        return self

    def __exit__(self, exc_type, exc_val, tb):
        tid = getattr(_local, "trace_id", None)
        if not tid:
            return
        stack = getattr(_local, "stack", [])
        if self.span_id in stack:
            stack.remove(self.span_id)
        _write({
            "type": "span_end", "trace_id": tid,
            "span_id": self.span_id, "name": self.name,
            "duration_ms": int((time.time() - self.start) * 1000),
            "error": str(exc_val) if exc_val else None,
            "ts": _now(),
        })


def span(name, kind="generic", meta=None):
    return _Span(name, kind, meta or {})


def event(name, data=None, trace_id=None):
    """写一条事件。

    [2026-11-09 增] 可选 `trace_id`：回合级召回发生在 `start_trace` **之前**，
    只能等本回合 `run_agent` 返回后才知道它的 id。那时 `end_trace` 已清掉
    thread-local，所以必须允许显式指定目标 trace；不传时行为与原来完全一致。
    """
    cur = getattr(_local, "trace_id", None)
    tid = trace_id or cur
    if not tid:
        return
    # 显式指定了别的 trace 时，不能借用当前 trace 的 span 栈
    stack = getattr(_local, "stack", []) if tid == cur else []
    _write({
        "type": "event", "trace_id": tid, "name": name,
        "span_id": stack[-1] if stack else None,
        "data": data or {}, "ts": _now(),
    })


def current_trace_id():
    return getattr(_local, "trace_id", None)


def current_context():
    """把当前线程的 trace 上下文拍一份快照（跨线程传播用）。无 trace 返回 None。"""
    tid = getattr(_local, "trace_id", None)
    if not tid:
        return None
    return {"trace_id": tid,
            "stack": list(getattr(_local, "stack", []) or []),
            "start_ts": getattr(_local, "start_ts", time.time())}


def adopt(ctx):
    """在子线程/子任务里沿用父线程的 trace 上下文（上下文管理器）。

    [2026-11-03] 工具并行执行在 ThreadPoolExecutor / 自建线程里跑，而 recorder
    用的是 threading.local —— 不传播的话工具 span 会全部丢失。用完恢复原上下文。
    """
    import contextlib

    @contextlib.contextmanager
    def _cm():
        old = (getattr(_local, "trace_id", None),
               getattr(_local, "stack", None),
               getattr(_local, "start_ts", None))
        if ctx:
            _local.trace_id = ctx.get("trace_id")
            _local.stack = list(ctx.get("stack") or [])
            _local.start_ts = ctx.get("start_ts") or time.time()
        try:
            yield
        finally:
            _local.trace_id, _local.stack, _local.start_ts = old

    return _cm()


def list_traces(day=None):
    d = os.path.join(TRACE_DIR, day or str(date.today()))
    if not os.path.isdir(d):
        return []
    return [f[:-6] for f in sorted(os.listdir(d)) if f.endswith(".jsonl")]


def load_trace(trace_id, day=None):
    d = os.path.join(TRACE_DIR, day or str(date.today()))
    path = os.path.join(d, f"{trace_id}.jsonl")
    if not os.path.exists(path):
        return []
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            try:
                rows.append(json.loads(line))
            except Exception as _e:
                _qnote(_e, "trace/recorder:141")
    return rows

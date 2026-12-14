
import threading
import queue
from datetime import datetime
from .. import logger


class Event:
    __slots__ = ("kind", "data", "ts", "source")

    def __init__(self, kind, data=None, source="system"):
        self.kind = kind
        self.data = data or {}
        self.source = source
        self.ts = datetime.now().isoformat()

    def to_dict(self):
        return {"kind": self.kind, "data": self.data,
                "source": self.source, "ts": self.ts}


class Bus:
    #: 订阅队列上限。[2026-10-05 硬化] 原来是 `queue.Queue()` **无上限**：
    #: 慢消费者（读得比发布慢）会让队列无限增长，直到把内存吃掉。
    #: 兄弟实现 `server/sse.py` 的 SSEManager 早就是 `maxsize=500` + 满则丢弃，
    #: 这里对齐；不同点是**丢最旧的**而不是最新的 —— 触发器关心的是"现在发生了什么"
    #: （电池低电、文件变了），保留最新事件比保留最旧更有用。丢弃会计数，便于诊断。
    _QUEUE_MAX = 500

    def __init__(self):
        self._subs = []
        self._lock = threading.Lock()
        self._history = []
        self._max_history = 200
        self._dropped = 0

    def subscribe(self, pattern="*"):
        q = queue.Queue(maxsize=self._QUEUE_MAX)
        with self._lock:
            self._subs.append((pattern, q))
        return q

    def dropped(self):
        """累计丢弃条数（队列满时丢最旧）。诊断用。"""
        with self._lock:
            return self._dropped

    def unsubscribe(self, q):
        with self._lock:
            self._subs = [(p, x) for p, x in self._subs if x is not q]

    def publish(self, event):
        if isinstance(event, dict):
            event = Event(event.get("kind", "unknown"), event.get("data", {}),
                          event.get("source", "system"))
        with self._lock:
            self._history.append(event)
            if len(self._history) > self._max_history:
                self._history = self._history[-self._max_history:]
            subs = list(self._subs)
        matched = 0
        dropped_now = 0
        for pattern, q in subs:
            if _match(pattern, event.kind):
                try:
                    q.put_nowait(event)
                    matched += 1
                except queue.Full:
                    # 队列满 = 消费方跟不上：腾掉最旧的一条再放新的，绝不阻塞发布方
                    try:
                        q.get_nowait()
                        q.put_nowait(event)
                        matched += 1
                        dropped_now += 1
                    except Exception as _e:
                        from ..quiet import note as _qnote
                        _qnote(_e, "events/bus:drop")
                except Exception as _e:
                    from ..quiet import note as _qnote
                    _qnote(_e, "events/bus:53")
        if dropped_now:
            with self._lock:
                self._dropped += dropped_now
            logger.log(f"EVENT 订阅队列已满，丢弃最旧 {dropped_now} 条（累计 {self._dropped}）")
        try:
            from .db import insert as _db_insert
            _db_insert(event)
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "events/bus:58")
        # 转发器：异常隔离（渠道坏了不能拖垮发布方）
        with _FW_LOCK:
            fws = list(_FORWARDERS)
        for fn, kinds in fws:
            if kinds and not any(_match(k, event.kind) for k in kinds):
                continue
            try:
                fn(event)
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "events/bus:forwarder")
        logger.log(f"EVENT {event.kind} -> {matched} 订阅者")
        return matched

    def history(self, kind=None, limit=50):
        with self._lock:
            h = list(self._history)
        if kind:
            h = [e for e in h if _match(kind, e.kind)]
        return h[-limit:]

    def wait_for(self, pattern, timeout=30):
        q = self.subscribe(pattern)
        try:
            return q.get(timeout=timeout)
        except queue.Empty:
            return None
        finally:
            self.unsubscribe(q)


def _match(pattern, kind):
    if pattern == "*" or pattern == kind:
        return True
    if pattern.endswith(".*"):
        return kind.startswith(pattern[:-2] + ".")
    return False


_BUS = Bus()


def bus():
    return _BUS


# ── 发布转发器（bus -> UI/渠道 的桥）──────────────────────────
# [2026-11-03 主动闸门接渠道] 触发引擎跑在进程内，它 publish 到这条 bus 的事件
# 原来**到不了任何界面**：`server/app.py` 的 SSE 只读 `server/sse.py` 自己的队列。
# 这里留一个进程内钩子，由服务端启动时注册「把哪些 kind 转发到 SSE」。
_FORWARDERS = []
_FW_LOCK = threading.Lock()


def add_forwarder(fn, kinds=None):
    """注册发布转发器：`fn(event)`；kinds 为 None 表示全部，否则按模式匹配。

    返回 fn 本身，便于调用方在测试/关停时 remove_forwarder(fn)。
    """
    with _FW_LOCK:
        _FORWARDERS.append((fn, tuple(kinds) if kinds else None))
    return fn


def remove_forwarder(fn):
    with _FW_LOCK:
        _FORWARDERS[:] = [(f, k) for f, k in _FORWARDERS if f is not fn]


def publish(kind, data=None, source="system"):
    return _BUS.publish(Event(kind, data, source))

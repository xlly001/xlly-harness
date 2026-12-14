"""SSE 事件推送。线程安全。"""
import json
import queue
import threading


class SSEManager:
    """管理所有 SSE 订阅者。"""

    def __init__(self):
        self._subs = []   # [(topic, queue)]
        self._lock = threading.Lock()

    def subscribe(self, topic="*"):
        q = queue.Queue(maxsize=500)
        with self._lock:
            self._subs.append((topic, q))
        return q

    def unsubscribe(self, q):
        with self._lock:
            self._subs = [(t, x) for t, x in self._subs if x is not q]

    def publish(self, topic, data):
        payload = f"event: {topic}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
        with self._lock:
            subs = list(self._subs)
        sent = 0
        for t, q in subs:
            if t == "*" or t == topic or topic.startswith(t.rstrip("*")):
                try:
                    q.put_nowait(payload)
                    sent += 1
                except queue.Full:
                    pass
        return sent


MANAGER = SSEManager()


def publish(topic, data):
    return MANAGER.publish(topic, data)


def subscribe(topic="*"):
    return MANAGER.subscribe(topic)


def unsubscribe(q):
    return MANAGER.unsubscribe(q)

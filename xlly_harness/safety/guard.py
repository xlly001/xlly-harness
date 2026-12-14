"""确认闸门：阻塞等用户批准。"""

import threading
import time
import uuid

CONFIRM_TIMEOUT = 300  # 5 分钟未响应自动拒绝


class Guard:
    def __init__(self):
        self._pending = {}   # request_id -> {"event": Event, "approved": bool, "req": dict}
        self._lock = threading.Lock()
        self._current_turn = None

    def set_turn(self, turn):
        self._current_turn = turn

    def request_confirm(self, tool_name, args, level, reason):
        """阻塞等用户批准。返回 (approved, msg)。"""
        rid = uuid.uuid4().hex[:8]
        ev = threading.Event()
        req = {
            "id": rid,
            "tool": tool_name,
            "args": args,
            "level": level,
            "reason": reason,
            "ts": time.time(),
        }
        with self._lock:
            self._pending[rid] = {"event": ev, "approved": False, "req": req}

        # 通过 turn.buffer 推给前端
        pushed = False
        try:
            if self._current_turn and self._current_turn.buffer:
                self._current_turn.buffer.push("confirm_request", req)
                pushed = True
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "safety/guard:39")

        # 如果推不出去（比如无前端），直接拒绝
        if not pushed:
            with self._lock:
                self._pending.pop(rid, None)
            return False, "无法向前端发出确认请求，默认拒绝"

        # 阻塞等
        got = ev.wait(timeout=CONFIRM_TIMEOUT)
        with self._lock:
            info = self._pending.pop(rid, None)
        if not got:
            return False, "超时未响应（5 分钟），默认拒绝"
        approved = bool(info.get("approved", False)) if info else False
        return approved, "用户批准" if approved else "用户拒绝"

    def respond(self, request_id, approved):
        with self._lock:
            info = self._pending.get(request_id)
        if not info:
            return False
        info["approved"] = bool(approved)
        info["event"].set()
        return True

    def pending_count(self):
        with self._lock:
            return len(self._pending)


GUARD = Guard()

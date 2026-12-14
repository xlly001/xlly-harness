"""自主任务队列：把任务排队，xlly 空闲时自己处理。"""

import os
import json
import uuid
import threading
import time
from datetime import datetime
from .. import config, logger

QUEUE_FILE = os.path.join(config.ROOT_DIR, "task_queue.json")
_worker = None
_stop = False


def _load():
    if not os.path.exists(QUEUE_FILE):
        return {"tasks": []}
    try:
        with open(QUEUE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"tasks": []}


def _save(d):
    try:
        from ..utils.io import save_json
        save_json(QUEUE_FILE, d, backup=False)
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "growth/queue:29")


def add(task, priority=0):
    d = _load()
    tid = uuid.uuid4().hex[:8]
    d["tasks"].append({
        "id": tid,
        "task": task,
        "priority": priority,
        "status": "pending",
        "result": None,
        "created": datetime.now().isoformat(),
        "started": None,
        "finished": None,
    })
    _save(d)
    return tid


def list_tasks(status=None):
    d = _load()
    items = d["tasks"]
    if status:
        items = [t for t in items if t["status"] == status]
    return items


def _set(tid, **kw):
    d = _load()
    for t in d["tasks"]:
        if t["id"] == tid:
            t.update(kw)
            _save(d)
            return True
    return False


def remove(tid):
    d = _load()
    before = len(d["tasks"])
    d["tasks"] = [t for t in d["tasks"] if t["id"] != tid]
    if len(d["tasks"]) < before:
        _save(d)
        return True
    return False


def clear_done():
    d = _load()
    d["tasks"] = [t for t in d["tasks"] if t["status"] != "done"]
    _save(d)


def _run_one(task):
    """执行一个任务：走正常的 agent 循环，独立会话。"""
    from ..state import STATE
    from ..storage import memory, sessions
    from ..agent.loop import run_agent
    from ..agent.prompt import build_system_prompt
    from ..tools import load_builtin

    memory.init()
    load_builtin()

    old_session = STATE.get("session", "default")
    STATE["session"] = "queue"
    history = sessions.load(session="queue") or []
    if not history or history[0].get("role") != "system":
        history.insert(0, {"role": "system",
                           "content": build_system_prompt()})

    import io
    import contextlib
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            result = run_agent(task["task"], history)
    except Exception as e:
        result = f"[执行失败] {e}"
    sessions.save(history, session="queue")
    STATE["session"] = old_session
    return result or "(空)"


def _loop():
    # [2026-09-28] 移除冗余的 global _stop（本函数只读取，不赋值）
    while not _stop:
        pending = [t for t in list_tasks("pending")]
        if not pending:
            time.sleep(5)
            continue
        pending.sort(key=lambda t: (-t.get("priority", 0), t["created"]))
        task = pending[0]
        _set(task["id"], status="running",
             started=datetime.now().isoformat())
        logger.log(f"QUEUE run {task['id']}: {task['task'][:60]}")
        try:
            result = _run_one(task)
        except Exception as e:
            result = f"[异常] {e}"
        _set(task["id"], status="done", result=result,
             finished=datetime.now().isoformat())
        logger.log(f"QUEUE done {task['id']}: {result[:120]}")
        _notify_done(task, result)


def _notify_done(task, result):
    import shutil
    import subprocess
    if not shutil.which("termux-notification"):
        return
    try:
        subprocess.run(
            ["termux-notification",
             "--title", "XLLY 队列任务完成",
             "--content", f"{task['task'][:80]}：{result[:120]}",
             "--id", "xlly-queue"],
            check=False, timeout=3,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "growth/queue:150")


def start_worker():
    global _worker, _stop
    if _worker and _worker.is_alive():
        return _worker
    _stop = False
    _worker = threading.Thread(target=_loop, daemon=True, name="queue-worker")
    _worker.start()
    return _worker


def stop_worker():
    global _stop
    _stop = True

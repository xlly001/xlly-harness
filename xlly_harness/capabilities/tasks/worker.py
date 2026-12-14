"""后台执行器：从队列取任务 → 分发到 kind 执行器 → 回写结果。"""
import json, threading, time, subprocess, os, traceback
from . import queue
from .queue import PENDING, DONE, FAILED, RUNNING, UNVERIFIED
import sys
from ...quiet import note as _qnote

_stop = threading.Event()
_thread = None
_running_lock = threading.Lock()
_active = 0
_pool = []

def _exec_shell(params):
    cmd = params.get("cmd") or params.get("command") or ""
    if not cmd: raise ValueError("缺 cmd 参数")
    cwd = params.get("cwd") or os.path.expanduser("~")
    to = int(params.get("timeout", 300))
    from ...utils.os_compat import shell_popen
    argv, sh = shell_popen(cmd)
    r = subprocess.run(argv, shell=sh, cwd=cwd, capture_output=True, text=True, timeout=to)
    return {"rc": r.returncode, "stdout": r.stdout[-5000:], "stderr": r.stderr[-2000:]}

def _exec_python(params):
    code = params.get("code") or ""
    if not code: raise ValueError("缺 code 参数")
    r = subprocess.run(["python3", "-c", code], capture_output=True, text=True,
                       timeout=int(params.get("timeout", 60)))
    return {"rc": r.returncode, "stdout": r.stdout[-5000:], "stderr": r.stderr[-2000:]}

def _exec_tool(params):
    from ...tools.registry import execute
    name = params.get("tool")
    if not name: raise ValueError("缺 tool 参数")
    return {"result": str(execute(name, params.get("args") or {}))[:5000]}

_ACCEPT_STATUS = {"ok", "done", "accepted", "queued", "submitted", "success",
                  "running", "pending"}


def _http_verdict(status, body):
    """HTTP 回执 -> (True 已受理 / False 明确拒绝 / None 未验证, 证据说明)。

    [2026-11-07 修·假 DONE] 旧实现只要拿到响应就记 DONE：对端回 200 但
    `{"ok": false, "error": "..."}` 也照样"完成"。受理与否必须看响应里的
    结构化事实，看不到就返回 None（未验证），由 `_run` 记 UNVERIFIED。
    """
    if status >= 400:
        return False, "HTTP %d" % status
    try:
        obj = json.loads(body)
    except ValueError:
        obj = None
    if isinstance(obj, dict):
        if obj.get("ok") is False:
            return False, "响应 ok=false"
        err = obj.get("error")
        if isinstance(err, str) and err.strip():
            return False, "响应 error=%s" % err.strip()[:80]
        if obj.get("ok") is True:
            return True, "响应 ok=true"
        for k in ("accepted", "queued", "submitted"):
            if obj.get(k) is True:
                return True, "响应 %s=true" % k
        for k in ("id", "task_id", "job_id"):
            if obj.get(k) not in (None, ""):
                return True, "响应含 %s" % k
        st = obj.get("status")
        if isinstance(st, str) and st.lower() in _ACCEPT_STATUS:
            return True, "响应 status=%s" % st
    return None, "HTTP %d 但响应中没有受理证据" % status


def _exec_http(params):
    import urllib.request, urllib.error
    url = params.get("url")
    if not url: raise ValueError("缺 url 参数")
    # [2026-10-23 D4.3] 任务出站也走网络出口边界
    from ...safety import egress
    method = str(params.get("method") or "GET").upper()
    data = (json.dumps(params["data"], ensure_ascii=False).encode("utf-8")
            if params.get("data") is not None else None)
    headers = {"Content-Type": "application/json"} if data is not None else {}
    headers.update({str(k): str(v) for k, v in (params.get("headers") or {}).items()})
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    # [2026-11-07 修·假 DONE] 旧实现构造了 req 却把 **url 字符串** 传给
    # safe_urlopen，method/body 全被丢掉，实际发出去的是默认 GET；任务却回 DONE。
    # 这里直接用携带 body/method 的 req 走同一条出口校验与 opener。
    ok, why = egress.validate_url(url)
    if not ok:
        raise urllib.error.URLError("网络出口拒绝：%s" % why)
    with egress.build_opener().open(req, timeout=int(params.get("timeout", 30))) as r:
        status = int(getattr(r, "status", 200) or 200)
        body = r.read(5000).decode("utf-8", "replace")
    accepted, evidence = _http_verdict(status, body)
    if accepted is False:
        raise RuntimeError("HTTP 提交未被受理：%s；body=%s"
                           % (evidence, body[:200]))
    return {"status": status, "body": body,
            "accepted": accepted, "evidence": evidence}

_EXEC = {"shell": _exec_shell, "python": _exec_python, "tool": _exec_tool, "http": _exec_http}

def _run(task):
    global _active
    with _running_lock: _active += 1
    try:
        fn = _EXEC.get(task.kind)
        if not fn: raise ValueError(f"未知类型 {task.kind}")
        try:
            result = fn(task.params)
            # [2026-11-07 修·假 DONE] HTTP 任务拿不到受理证据时记 UNVERIFIED，
            # 不再默认 DONE：未验证不是成功。
            verdict = result.get("accepted", True) if isinstance(result, dict) else True
            if verdict is None:
                queue.finish(task.id, UNVERIFIED, result=result,
                             error="已发出，但响应未提供受理证据：%s"
                                   % result.get("evidence"))
            else:
                queue.finish(task.id, DONE, result=result)
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
            if task.retries < task.max_retries:
                task.retries += 1
                task.status = PENDING
                queue.submit(task)
            else:
                queue.finish(task.id, FAILED, error=err)
    finally:
        with _running_lock: _active -= 1

def _loop():
    while not _stop.is_set():
        try:
            t = queue.take_next()
            if not t:
                time.sleep(0.3); continue
            th = threading.Thread(target=_run, args=(t,), daemon=True)
            th.start()
            _pool.append(th)
            _pool[:] = [x for x in _pool if x.is_alive()]
        except Exception:
            time.sleep(0.5)

def start():
    global _thread
    if _thread and _thread.is_alive(): return False
    _stop.clear()
    _thread = threading.Thread(target=_loop, name="task-worker", daemon=True)
    _thread.start()
    return True

def stop():
    _stop.set()
    if _thread: _thread.join(timeout=2)
    return True

def stats():
    with _running_lock:
        return {"active": _active, "pool": len(_pool), "running": is_running()}

def is_running():
    return _thread is not None and _thread.is_alive()

# 导入即启动
try: start()
except Exception:
    _qnote(sys.exc_info()[1], "capabilities/tasks/worker:100")
    pass

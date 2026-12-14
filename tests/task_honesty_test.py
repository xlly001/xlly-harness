#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tests/task_honesty_test.py — tasks 模块「报成功但没做成」回归测试。

覆盖 B7 评审实测的四条：
  1. task_submit / _exec_http：旧实现把 url 字符串交给 safe_urlopen，
     POST body 与 method 全被丢掉；任务却回 DONE。本测试用本地 HTTP 桩
     记录真实收到的 method/body，并对照改前行为。
  2. 受理证据：HTTP 200 但响应无 id/ok/error → UNVERIFIED（旧：DONE）；
     200 + {"ok": false} → FAILED（旧：DONE）。
  3. task_cancel：不存在 / pending / running / 终态 / 上次进程遗留
     五种状态给出不同回执，只有真的 pending→cancelled 才 [ok]。
  4. task_queue_list：落盘记录在新进程里能被回读（终态进 done，
     遗留 pending 进 orphan 且标注「本进程不执行」）。
  5. task_notify_test：没有可用通道时不得回 [ok]。

运行：python tests/task_honesty_test.py    （退出码 0 = 全通过）
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

HARNESS = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if HARNESS not in sys.path:
    sys.path.insert(0, HARNESS)

# 数据根隔离：必须在导入 config / queue 之前设置。
_TMP = tempfile.mkdtemp(prefix="xlly_task_honesty_")
os.environ["XLLY_DATA"] = _TMP
os.environ["XLLY_ROOT"] = _TMP

from xlly_harness.safety import egress as E  # noqa: E402
from xlly_harness.capabilities.tasks import queue, worker, notifier, tools  # noqa: E402
from xlly_harness.tools.registry import result_ok  # noqa: E402

# 导入 package 时 worker 会自动起线程；本测试手工驱动 _run，先停掉避免竞争。
worker.stop()

_ORIG_POLICY = E._load_policy


def _allow_loopback():
    """仅供测试：放行回环，让本地 HTTP 桩可被访问。"""
    E._load_policy = lambda: {"allowed_hosts": ["127.0.0.1", "localhost"],
                              "egress_allow_private": False}


def _restore_policy():
    E._load_policy = _ORIG_POLICY


# ---------------------------------------------------------------------------
# 本地 HTTP 桩：记录真实收到的 method / path / body
# ---------------------------------------------------------------------------

class _Recorder(BaseHTTPRequestHandler):
    seen = []

    def do_GET(self):
        self._handle()

    def do_POST(self):
        self._handle()

    def do_PUT(self):
        self._handle()

    def do_DELETE(self):
        self._handle()

    def _handle(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        type(self).seen.append((self.command, self.path, raw))
        if self.path == "/reject":
            body = json.dumps({"ok": False, "error": "payload missing"}).encode()
        elif self.path == "/noevent":
            body = b"accepted"          # 纯文本：没有任何结构化受理证据
        elif self.path == "/ok":
            body = json.dumps({"ok": True, "task_id": "abc123"}).encode()
        else:
            body = b"? "
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def _serve():
    srv = HTTPServer(("127.0.0.1", 0), _Recorder)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def _old_exec_http(params):
    """复刻改前实现（git HEAD）：url 字符串交给 safe_urlopen，method/body 丢失。"""
    import urllib.request
    from xlly_harness.safety.egress import safe_urlopen
    method = params.get("method", "GET").upper()
    data = json.dumps(params["data"]).encode() if params.get("data") else None
    req = urllib.request.Request(params["url"], data=data, method=method)
    with safe_urlopen(params["url"], timeout=int(params.get("timeout", 30)),
                      headers=dict(req.header_items())) as r:
        return {"status": r.status,
                "body": r.read(5000).decode("utf-8", "replace")}


def _fresh_running_task(params):
    t = queue.Task("honesty", "http", params, priority=5)
    t.max_retries = 0                      # 本测试只观察一次执行结果
    queue.submit(t)
    got = queue.take_next()
    assert got is t, "队列取出的不是刚提交的任务"
    return t


# ---------------------------------------------------------------------------
# 1) body / method 是否真的送达
# ---------------------------------------------------------------------------

def test_submit_really_sends_method_and_body():
    _allow_loopback()
    srv, port = _serve()
    try:
        url = "http://127.0.0.1:%d/ok" % port
        params = {"url": url, "method": "POST", "data": {"order": "42"}}

        # 改前：实际发出 GET、无 body；旧 _run 仍无条件记 DONE。
        _Recorder.seen.clear()
        old = _old_exec_http(params)
        old_seen = _Recorder.seen[-1]
        assert old["status"] == 200
        assert old_seen[0] == "GET", "改前应实际发出 GET（body 被丢），实际 %r" % (old_seen,)
        assert old_seen[2] == b"", "改前不应带 body，实际 %r" % (old_seen,)

        # 改后：POST + JSON body 真实送达，且响应含受理证据。
        _Recorder.seen.clear()
        out = worker._exec_http(params)
        new_seen = _Recorder.seen[-1]
        assert new_seen[0] == "POST", "改后必须是 POST，实际 %r" % (new_seen,)
        assert json.loads(new_seen[2].decode("utf-8")) == {"order": "42"}, \
            "改后 body 必须是提交内容，实际 %r" % (new_seen,)
        assert out["status"] == 200 and out["accepted"] is True, out
        assert "ok=true" in out["evidence"] or "task_id" in out["evidence"], out

        # method 保留：PUT 不能被降级成 POST。
        _Recorder.seen.clear()
        worker._exec_http({"url": url, "method": "PUT", "data": {"a": 1}})
        assert _Recorder.seen[-1][0] == "PUT", \
            "PUT 被降级：%r" % (_Recorder.seen[-1],)
    finally:
        srv.shutdown()
        srv.server_close()
        _restore_policy()


# ---------------------------------------------------------------------------
# 2) 受理证据：无证据 -> UNVERIFIED；ok:false -> FAILED
# ---------------------------------------------------------------------------

def test_no_evidence_is_unverified():
    _allow_loopback()
    srv, port = _serve()
    try:
        t = _fresh_running_task({"url": "http://127.0.0.1:%d/noevent" % port,
                                 "method": "POST", "data": {"x": 1}})
        worker._run(t)                      # 改前：_run 无条件 finish(DONE)
        got = queue.get(t.id)
        assert got.status == queue.UNVERIFIED, \
            "无受理证据必须记 UNVERIFIED，实际 %s" % got.status
        assert "未提供受理证据" in (got.error or ""), got.error
    finally:
        srv.shutdown()
        srv.server_close()
        _restore_policy()


def test_rejected_response_is_failed():
    _allow_loopback()
    srv, port = _serve()
    try:
        t = _fresh_running_task({"url": "http://127.0.0.1:%d/reject" % port,
                                 "method": "POST", "data": {"x": 1}})
        worker._run(t)                      # 改前：200 -> DONE；改后：FAILED
        got = queue.get(t.id)
        assert got.status == queue.FAILED, \
            "明确拒绝必须记 FAILED，实际 %s" % got.status
        assert "未被受理" in (got.error or ""), got.error
    finally:
        srv.shutdown()
        srv.server_close()
        _restore_policy()


def test_accepted_response_is_done():
    _allow_loopback()
    srv, port = _serve()
    try:
        t = _fresh_running_task({"url": "http://127.0.0.1:%d/ok" % port,
                                 "method": "POST", "data": {"x": 1}})
        worker._run(t)
        got = queue.get(t.id)
        assert got.status == queue.DONE, "有受理证据应记 DONE，实际 %s" % got.status
    finally:
        srv.shutdown()
        srv.server_close()
        _restore_policy()


def test_peer_unreachable_is_failed():
    # 取一个刚释放的端口，保证拒绝连接（egress 白名单只放行回环地址本身）
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    _allow_loopback()
    try:
        t = _fresh_running_task({"url": "http://127.0.0.1:%d/ok" % port,
                                 "method": "POST", "data": {"x": 1}})
        worker._run(t)
        got = queue.get(t.id)
        assert got.status == queue.FAILED, "对端不可达必须 FAILED，实际 %s" % got.status
    finally:
        _restore_policy()


# ---------------------------------------------------------------------------
# 3) task_cancel：五种状态分别回执
# ---------------------------------------------------------------------------

def test_cancel_nonexistent():
    r = tools.task_cancel("does-not-exist")
    assert r.startswith("[!!]") and "未找到" in r, r


def test_cancel_pending_reports_ok():
    t = queue.Task("cancel-me", "shell", {"cmd": "echo hi"})
    queue.submit(t)
    r = tools.task_cancel(t.id)
    assert r.startswith("[ok]") and "pending -> cancelled" in r, r
    assert queue.get(t.id).status == queue.CANCELLED


def test_cancel_running_is_honest():
    t = queue.Task("running", "shell", {"cmd": "echo hi"})
    queue.submit(t)
    taken = queue.take_next()
    assert taken is t
    r = tools.task_cancel(t.id)
    assert r.startswith("[!!]") and "正在执行" in r, r
    assert "中断机制" in r, r
    queue.finish(t.id, queue.DONE, result="done")


def test_cancel_terminal_is_honest():
    t = queue.Task("done-already", "shell", {"cmd": "echo hi"})
    queue.submit(t)
    queue.take_next()
    queue.finish(t.id, queue.DONE, result="ok")
    r = tools.task_cancel(t.id)
    assert r.startswith("[!!]") and "终态" in r, r


def test_cancel_orphan_is_honest():
    t = queue.Task("orphan", "shell", {"cmd": "echo hi"})
    with queue._lock:
        queue._orphans.append(t)
    try:
        r = tools.task_cancel(t.id)
        assert r.startswith("[!!]") and "上次进程遗留" in r, r
        assert "本进程不会执行" in r, r
    finally:
        with queue._lock:
            queue._orphans[:] = [x for x in queue._orphans if x.id != t.id]


# ---------------------------------------------------------------------------
# 4) 重启后队列非空：终态回读 + 遗留 orphan 标注
# ---------------------------------------------------------------------------

def test_queue_reloads_across_process():
    root = tempfile.mkdtemp(prefix="xlly_q_reload_")
    tdir = os.path.join(root, "tasks")
    os.makedirs(tdir)
    done_id, pend_id = "aaaaaaaaaaaa", "bbbbbbbbbbbb"
    with open(os.path.join(tdir, done_id + ".json"), "w", encoding="utf-8") as f:
        json.dump({"id": done_id, "name": "old-done", "kind": "shell",
                   "status": "done", "priority": 5, "created": 1,
                   "started": 1, "finished": 2, "result": "ok",
                   "error": None, "retries": 0}, f)
    with open(os.path.join(tdir, pend_id + ".json"), "w", encoding="utf-8") as f:
        json.dump({"id": pend_id, "name": "old-pending", "kind": "shell",
                   "status": "pending", "priority": 5, "created": 2,
                   "started": None, "finished": None, "result": None,
                   "error": None, "retries": 0}, f)
    code = (
        "import os, json\n"
        "os.environ['XLLY_DATA'] = %r\n"
        "os.environ['XLLY_ROOT'] = %r\n"
        "from xlly_harness.capabilities.tasks import queue as q\n"
        "s = q.stats()\n"
        "print(json.dumps({'done': q.get(%r).status,\n"
        "                  'pending': q.get(%r).status,\n"
        "                  'stats': s}))\n"
        % (root, root, done_id, pend_id)
    )
    p = subprocess.run([sys.executable, "-c", code], cwd=HARNESS,
                       capture_output=True, text=True, timeout=90)
    assert p.returncode == 0, p.stderr[-2000:]
    data = json.loads(p.stdout.strip().splitlines()[-1])
    assert data["done"] == "done", "终态记录未回读：%r" % data
    assert data["pending"] == "pending", "遗留记录未展示：%r" % data
    assert data["stats"]["done"] >= 1
    assert data["stats"]["orphaned"] >= 1


def test_queue_list_marks_orphan_and_unverified():
    orig_done = queue.list_done
    orig_orphans = queue.list_orphans
    d = queue.Task("u", "shell", {})
    d.status = queue.UNVERIFIED
    o = queue.Task("o", "shell", {})
    o.status = queue.PENDING
    queue.list_done = lambda n=20: [d]
    queue.list_orphans = lambda: [o]
    try:
        out = tools.task_queue_list("all")
        assert "[??]" in out and "unverified" in out, out
        assert "上次进程遗留" in out and "本进程不执行" in out, out
    finally:
        queue.list_done = orig_done
        queue.list_orphans = orig_orphans


# ---------------------------------------------------------------------------
# 5) task_notify_test：不得恒成功
# ---------------------------------------------------------------------------

def test_notify_test_never_claims_success():
    orig_n, orig_v = notifier.termux_notify, notifier.termux_vibrate
    try:
        notifier.termux_notify = lambda *a, **k: False
        notifier.termux_vibrate = lambda *a, **k: False
        r = tools.task_notify_test()
        assert "[未验证]" in r and "未发出" in r, r
        assert getattr(r, "ok", None) is False, "无通道时 ok 必须是 False"
        assert result_ok(r) is False, "无通道时不得被判成功"

        notifier.termux_notify = lambda *a, **k: True
        notifier.termux_vibrate = lambda *a, **k: True
        r2 = tools.task_notify_test()
        assert "已发出" in r2 and "无法确认对端收到" in r2, r2
        assert getattr(r2, "ok", None) is False, \
            "只发出、未验证对端收到时 ok 必须是 False"
    finally:
        notifier.termux_notify, notifier.termux_vibrate = orig_n, orig_v


if __name__ == "__main__":
    import traceback
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for fn in fns:
        try:
            fn()
            print("PASS  %s" % fn.__name__)
        except Exception as e:                                   # noqa: BLE001
            failed += 1
            print("FAIL  %s: %s" % (fn.__name__, e))
            traceback.print_exc()
    print("\n%d/%d passed" % (len(fns) - failed, len(fns)))
    sys.exit(1 if failed else 0)

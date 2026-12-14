"""[已弃用 2026-10-01] 旧的独立 Web 服务实现。

取代者：xlly_harness/server/app.py（xlly-server 入口）。

为什么保留文件：xlly_harness/web/static/ 仍是当前前端页面的静态资源目录，
server/app.py 的 static_dir() 指向它，所以本包不能删；但本模块自带的
HTTP 服务已无用途。

弃用依据（2026-10-01 逐条核对）：本文件实现的 43 个 /api/* 路径，在
server/app.py 中全部有对应实现（同名 /v1/* 路径或 compat 映射表），
无功能缺口。两套实现都监听 8765，同时启动必然端口冲突。

新代码请勿在此添加路由，改 server/app.py + server/routes_*.py。
"""

import json
import os
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from .. import config
from ..state import STATE
from ..storage import memory, sessions, vector
from ..ui import C

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
WEB_DIR = os.path.dirname(__file__)
SUBSCRIBERS = []
#: [A3] do_POST 的「本组没匹配到」哨兵：与 None/响应元组区分开。
_NO_ROUTE = object()


def broadcast(event, data):
    payload = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
    for q in list(SUBSCRIBERS):
        try:
            q.put_nowait(payload)
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "web/server:22")


def _mime(path):
    if path.endswith(".html"): return "text/html; charset=utf-8"
    if path.endswith(".js"):   return "application/javascript; charset=utf-8"
    if path.endswith(".css"):  return "text/css; charset=utf-8"
    if path.endswith(".json"): return "application/json; charset=utf-8"
    if path.endswith(".svg"):  return "image/svg+xml"
    return "text/plain; charset=utf-8"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="text/plain; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False),
                   "application/json; charset=utf-8")

    def do_GET(self):
        url = urlparse(self.path)
        path = url.path

        if path == "/":
            return self._serve_static("index.html")
        if path == "/index.html":
            return self._serve_static("index.html")
        if path == "/events.html":
            return self._serve_static("events.html")
        if path == "/traces.html":
            return self._serve_static("traces.html")
        if path == "/workflows.html":
            return self._serve_static("workflows.html")
        if path == "/sw.js":
            p = os.path.join(WEB_DIR, "sw.js")
            if os.path.isfile(p):
                with open(p, "rb") as f:
                    return self._send(200, f.read(), "application/javascript; charset=utf-8")
            return self._send(404, "not found")
        if path.startswith("/static/"):
            return self._serve_static(path[len("/static/"):])

        if path == "/api/status":
            return self._json({
                "session": STATE["session"], "cwd": STATE["cwd"],
                "model": STATE["model"] or config.MODEL,
                "tokens": STATE["tokens"],
            })
        if path == "/api/sessions":
            return self._json({"sessions": sessions.list_all(),
                               "current": STATE["session"]})
        if path == "/api/history":
            h = sessions.load() or []
            return self._json({"history": [m for m in h if m.get("role") != "system"]})
        if path == "/api/memory":
            q = parse_qs(url.query).get("q", [""])[0]
            rows = memory.search(q) if q else memory.all_()
            return self._json({"memories": [{"scope": s, "key": k, "value": v}
                                            for s, k, v in rows]})
        if path == "/api/events":
            return self._sse()
        if path == "/api/events/rules":
            from ..events.store import list_all
            return self._json({"rules": list_all()})
        if path == "/api/events/history":
            qs = parse_qs(url.query)
            kind = qs.get("kind", [None])[0]
            limit = int(qs.get("limit", ["50"])[0])
            from ..events.db import query
            return self._json({"events": query(kind=kind, limit=limit)})
        if path == "/api/traces":
            from ..trace.recorder import list_traces, load_trace
            ids = list_traces()[-30:]
            out = []
            for tid in ids:
                rows = load_trace(tid)
                start = next((r for r in rows if r["type"] == "trace_start"), None)
                end = next((r for r in rows if r["type"] == "trace_end"), None)
                spans = sum(1 for r in rows if r["type"] == "span_start")
                out.append({
                    "id": tid, "ts": start["ts"] if start else "",
                    "duration_ms": end.get("duration_ms", 0) if end else 0,
                    "spans": spans,
                })
            return self._json({"traces": out})
        if path.startswith("/api/traces/"):
            tid = path[len("/api/traces/"):]
            from ..trace.recorder import load_trace
            return self._json({"records": load_trace(tid)})
        if path == "/api/stats":
            from ..trace.stats import collect
            return self._json(collect(1))
        if path == "/api/workflows":
            from ..workflow.store import list_all
            return self._json({"workflows": list_all()})
        if path == "/api/workflows/runs":
            from ..workflow.engine import list_runs
            return self._json({"runs": list_runs(limit=30)})

        # ── 面板：技能 / 人格 / 工作区 / 任务 ──
        if path == "/api/skills":
            from ..skills import store as _sk
            return self._json({"skills": _sk.list_skills(), "stats": _sk.stats()})
        if path == "/api/skills/detail":
            from ..skills import store as _sk
            nm = parse_qs(url.query).get("name", [""])[0]
            try:
                d = _sk.load_skill(nm)
            except Exception as e:
                return self._json({"error": str(e)}, 404)
            return self._json({"name": nm, "meta": d.get("meta", {}),
                               "body": d.get("body", "")})
        if path == "/api/personas":
            from ..persona import store as _pe
            return self._json({"personas": _pe.list_personas(),
                               "current": _pe.get_current()})
        if path == "/api/workspaces":
            from ..server import routes_workspaces as _W
            return self._json(_W.list_all())
        if path == "/api/workspaces/sessions":
            from ..server import routes_workspaces as _W
            ws = parse_qs(url.query).get("ws", [""])[0]
            return self._json(_W.list_sessions_api({"ws": ws}))
        if path == "/api/tasks":
            from ..storage import tasks as _tk
            sess = STATE.get("session") or "main"
            return self._json({"summary": _tk.summary(sess),
                               "tasks": _tk.listing(sess)})

        return self._send(404, "not found")

    def _post_events_workflows(self, path, payload):
        """[A3] 对话 / 清空 / 事件 / 工作流：返回响应元组或 `_NO_ROUTE`。"""
        if path == "/api/send":
            text = (payload.get("text") or "").strip()
            if not text:
                return self._json({"error": "empty"}, 400)
            threading.Thread(target=_run_turn, args=(text,), daemon=True).start()
            return self._json({"ok": True})
        if path == "/api/clear":
            history = [{"role": "system", "content": ""}]
            sessions.save(history)
            return self._json({"ok": True})
        if path == "/api/events/add":
            from ..events.store import add
            rid = add(payload.get("on", "*"), payload.get("action", "notify"),
                      payload.get("params") or {}, payload.get("when") or {},
                      payload.get("name", ""))
            return self._json({"ok": True, "id": rid})
        if path == "/api/events/del":
            from ..events.store import remove
            return self._json({"ok": remove(payload.get("id", ""))})
        if path == "/api/events/toggle":
            from ..events.store import set_enabled
            ok = set_enabled(payload.get("id", ""), bool(payload.get("enabled")))
            return self._json({"ok": ok})
        if path == "/api/events/nlp":
            from ..events.nlp import compile_nlp
            from ..events.store import add
            try:
                rule = compile_nlp(payload.get("text", ""))
            except Exception as e:
                return self._json({"error": str(e)}, 400)
            if payload.get("save"):
                rid = add(rule["on"], rule["action"],
                          rule.get("params") or {}, rule.get("when") or {},
                          payload.get("text", "")[:30])
                rule["id"] = rid
            return self._json({"ok": True, "rule": rule})
        if path == "/api/workflows/nlp":
            from ..workflow.nlp import compile_nlp
            from ..workflow.store import add
            try:
                wf = compile_nlp(payload.get("text", ""))
            except Exception as e:
                return self._json({"error": str(e)}, 400)
            if payload.get("save"):
                wid = add(wf["name"], wf.get("trigger") or {}, wf["steps"])
                wf["id"] = wid
            return self._json({"ok": True, "workflow": wf})
        if path == "/api/workflows/run":
            from ..workflow.store import get
            from ..workflow.engine import run_workflow
            wf = get(payload.get("id", ""))
            if not wf:
                return self._json({"error": "工作流不存在"}, 404)
            run = run_workflow(wf, payload.get("trigger") or {})
            return self._json({"ok": True, "run": run.to_dict()})
        if path == "/api/workflows/del":
            from ..workflow.store import remove
            return self._json({"ok": remove(payload.get("id", ""))})
        return _NO_ROUTE

    def _post_panels(self, path, payload):
        """[A3] 技能 / 人格 / 工作区 / 会话 / 任务面板：返回响应元组或 `_NO_ROUTE`。"""
        # ── 面板：技能 / 人格 / 工作区 / 任务 ──
        if path == "/api/skills/status":
            from ..skills import store as _sk
            return self._json({"ok": bool(_sk.set_status(
                payload.get("name", ""), payload.get("status", "draft")))})
        if path == "/api/skills/delete":
            from ..skills import store as _sk
            return self._json({"ok": bool(_sk.delete_skill(payload.get("name", "")))})
        if path == "/api/skills/run":
            name = (payload.get("name") or "").strip()
            if not name:
                return self._json({"error": "缺少技能名"}, 400)
            inp = (payload.get("input") or "").strip()
            text = "执行技能 " + name + ("。输入：" + inp if inp else "")
            # 复用已有的「一轮对话」通道：技能执行走同一条链路，
            # 结果直接出现在会话视图里，不用另做一套流式协议。
            threading.Thread(target=_run_turn, args=(text,), daemon=True).start()
            return self._json({"ok": True, "dispatched": text})
        if path == "/api/personas/switch":
            from ..persona import store as _pe
            _pe.set_current(payload.get("name", ""))
            return self._json({"ok": True, "current": _pe.get_current()})
        if path == "/api/personas/save":
            from ..persona import store as _pe
            ok = _pe.save_persona(payload.get("name", ""), payload.get("label", ""),
                                  payload.get("desc", ""), payload.get("body", ""))
            return self._json({"ok": bool(ok)})
        if path == "/api/personas/delete":
            from ..persona import store as _pe
            return self._json({"ok": bool(_pe.delete_persona(payload.get("name", "")))})
        if path == "/api/workspaces/switch":
            from ..server import routes_workspaces as _W
            return self._json(_W.switch_ws(payload))
        if path == "/api/workspaces/create":
            from ..server import routes_workspaces as _W
            return self._json(_W.create(payload))
        if path == "/api/workspaces/delete":
            from ..server import routes_workspaces as _W
            return self._json(_W.delete_ws(payload))
        if path in ("/api/sessions/switch", "/api/sessions/create",
                    "/api/sessions/delete"):
            from ..server import routes_workspaces as _W
            fn = {"/api/sessions/switch": _W.switch_session_api,
                  "/api/sessions/create": _W.create_session_api,
                  "/api/sessions/delete": _W.delete_session_api}[path]
            return self._json(fn(payload))
        if path == "/api/tasks/add":
            from ..storage import tasks as _tk
            sess = STATE.get("session") or "main"
            # [2026-10-01 fix-2] 直接 int() 遇非数字抛 ValueError，
            # 异常没兜住 -> 连接被断开，客户端看不到任何错误。
            from ..server.routes_admin import _as_int
            _raw_pri = payload.get("priority")
            _pri = 0
            if _raw_pri not in (None, ""):
                _pri = _as_int(_raw_pri)
                if _pri is None:
                    return self._json({"ok": False,
                                       "error": "priority 必须是整数"}, 400)
            task = _tk.add(sess, payload.get("title", ""),
                           payload.get("note", "") or "", _pri)
            # [2026-10-01 fix] add 返回的是 task dict，不是 id
            return self._json({"ok": True, "id": task.get("id")})
        if path == "/api/tasks/update":
            from ..storage import tasks as _tk
            sess = STATE.get("session") or "main"
            # [2026-10-01 fix] 同 app.py：update 返回 (task, err) 元组，
            # 元组当布尔恒为真，会把失败报成成功。
            _t, err = _tk.update(sess, payload.get("id", ""),
                                 status=payload.get("status"),
                                 note=payload.get("note"))
            return self._json({"ok": bool(_t), "error": err or ""})
        if path == "/api/tasks/remove":
            from ..storage import tasks as _tk
            sess = STATE.get("session") or "main"
            return self._json({"ok": bool(_tk.remove(sess, payload.get("id", "")))})
        if path == "/api/tasks/clear":
            from ..storage import tasks as _tk
            sess = STATE.get("session") or "main"
            _tk.clear(sess, bool(payload.get("done_only", True)))
            return self._json({"ok": True})
        return _NO_ROUTE

    def do_POST(self):
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        try:
            payload = json.loads(body.decode("utf-8")) if body else {}
        except Exception:
            payload = {}

        _r = self._post_events_workflows(path, payload)
        if _r is not _NO_ROUTE:
            return _r
        _r = self._post_panels(path, payload)
        if _r is not _NO_ROUTE:
            return _r

        return self._send(404, "not found")

    def _serve_static(self, rel):
        p = os.path.join(STATIC_DIR, rel)
        if not os.path.isfile(p):
            return self._send(404, "not found")
        with open(p, "rb") as f:
            data = f.read()
        self._send(200, data, _mime(p))

    def _sse(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        q = queue.Queue()
        SUBSCRIBERS.append(q)
        try:
            self.wfile.write(b"event: hello\ndata: {\"ok\":true}\n\n")
            self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=15)
                    self.wfile.write(msg.encode("utf-8"))
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "web/server:233")
        finally:
            if q in SUBSCRIBERS:
                SUBSCRIBERS.remove(q)


def _stream_to_web(messages):
    from ..llm.client import _post_json, _endpoint
    from ..tools.registry import get_tools
    from ..state import current_model, track_usage

    body = {
        "model": current_model(),
        "messages": messages,
        "tools": get_tools(),
        "tool_choice": "auto",
        "temperature": 0.3,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    resp = _post_json(_endpoint(), body, config.API_KEY, stream=True, timeout=180)
    content = ""
    tool_calls = {}
    usage = None
    for raw_line in resp:
        line = raw_line.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        if line.startswith("data: "):
            payload = line[6:]
        elif line.startswith("data:"):
            payload = line[5:]
        else:
            continue
        if payload == "[DONE]":
            break
        try:
            chunk = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if chunk.get("usage"):
            usage = chunk["usage"]
        choices = chunk.get("choices") or []
        if not choices:
            continue
        delta = choices[0].get("delta") or {}
        if delta.get("content"):
            broadcast("chunk", {"text": delta["content"]})
            content += delta["content"]
        if delta.get("tool_calls"):
            for tc in delta["tool_calls"]:
                idx = tc.get("index", 0)
                if idx not in tool_calls:
                    tool_calls[idx] = {"id": "", "name": "", "arguments": ""}
                if tc.get("id"):
                    tool_calls[idx]["id"] = tc["id"]
                fn = tc.get("function") or {}
                if fn.get("name"):
                    tool_calls[idx]["name"] = fn["name"]
                if fn.get("arguments"):
                    tool_calls[idx]["arguments"] += fn["arguments"]
    if usage:
        p = usage.get("prompt_tokens", 0) or 0
        c = usage.get("completion_tokens", 0) or 0
        t = usage.get("total_tokens", p + c) or (p + c)
        track_usage(p, c, t)
    msg = {"role": "assistant", "content": content}
    if tool_calls:
        msg["tool_calls"] = [
            {"id": v["id"], "type": "function",
             "function": {"name": v["name"], "arguments": v["arguments"]}}
            for _, v in sorted(tool_calls.items())]
    return msg


def _run_turn(text):
    broadcast("turn_start", {"text": text})
    sessions.set_current(sessions.get_saved_current())
    history = sessions.load() or []
    from ..agent.prompt import build_system_prompt
    if not history or history[0].get("role") != "system":
        history.insert(0, {"role": "system", "content": build_system_prompt()})
    from ..tools.registry import execute
    from ..agent.compact import compact_history

    try:
        history.append({"role": "user", "content": text})
        for _ in range(config.MAX_STEPS):
            compact_history(history)
            try:
                msg = _stream_to_web(history)
            except Exception as e:
                broadcast("error", {"error": str(e)})
                break
            history.append(msg)
            if not msg.get("tool_calls"):
                break
            for tc in msg["tool_calls"]:
                name = tc["function"]["name"]
                try:
                    args = json.loads(tc["function"]["arguments"] or "{}")
                except json.JSONDecodeError:
                    args = {}
                broadcast("tool", {"name": name, "args": args})
                result = execute(name, args)
                preview = result if len(result) < 500 else result[:500] + "..."
                broadcast("tool_result", {"preview": preview})
                history.append({"role": "tool", "tool_call_id": tc["id"],
                                "content": result})
    finally:
        sessions.save(history)
        broadcast("turn_end", {"ok": True})


def start(host="127.0.0.1", port=8765):
    vector.init()
    server = ThreadingHTTPServer((host, port), Handler)
    print(f"{C.MAGENTA}Web UI 已启动：http://{host}:{port}/{C.RESET}")
    print(f"{C.DIM}   手机浏览器输入 http://127.0.0.1:{port}/{C.RESET}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print(f"\n{C.MAGENTA}Web UI 停止{C.RESET}")
    finally:
        server.server_close()

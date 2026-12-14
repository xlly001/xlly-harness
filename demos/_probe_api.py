#!/usr/bin/env python3
"""接口体检：真实 HTTP 打一遍，记录状态码 + 返回体前缀 + 是否 JSON。"""
import json
import urllib.request
import urllib.error

BASE = "http://127.0.0.1:8765"
TOKEN = None

GETS = [
    "/v1/status", "/v1/health", "/v1/workspaces", "/v1/workspaces/sessions",
    "/v1/sessions", "/v1/tools", "/v1/tools/active", "/v1/turns/active",
    "/v1/quick/presets", "/v1/logs", "/v1/logs/stats",
    "/v1/web/system", "/v1/web/config", "/v1/web/presets", "/v1/web/tools/status",
    # 事件
    "/v1/events/recent", "/v1/events/rules", "/v1/events/history", "/v1/events/stats",
    # 工作流
    "/v1/workflows", "/v1/workflows/runs",
    # 轨迹 / 统计
    "/v1/traces", "/v1/stats",
    # 记忆相关
    "/v1/memory/lessons", "/v1/memory/skills", "/v1/memory/episodes", "/v1/rag/docs",
    "/v1/queue", "/v1/self", "/v1/skills", "/v1/personas", "/v1/tasks",
    # 旧 /api 兼容
    "/api/status", "/api/sessions", "/api/history", "/api/memory",
    "/api/events", "/api/events/rules", "/api/events/history", "/api/events/stats",
    "/api/traces", "/api/stats", "/api/workflows", "/api/workflows/runs",
    # 静态页自动发现
    "/app.html", "/manage.html", "/events.html", "/traces.html", "/workflows.html",
    "/", "/health",
    # 故意不存在
    "/v1/nope_xyz",
]


def call(method, path, body=None):
    url = BASE + path
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if TOKEN:
        headers["X-XLLY-Token"] = TOKEN
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            raw = r.read()
            return r.status, r.headers.get("Content-Type", ""), raw
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read()
    except Exception as e:
        return -1, "", str(e).encode()


def brief(raw):
    try:
        s = raw.decode("utf-8", "replace")
    except Exception:
        return "<binary>"
    return s[:70].replace("\n", " ")


print("=== GET ===")
bad = []
for p in GETS:
    st, ct, raw = call("GET", p)
    isjson = "json" in ct
    flag = ""
    if st == -1:
        flag = " ERR"
    elif p.startswith("/v1/") and p != "/v1/nope_xyz" and not isjson and st == 200:
        flag = " NOT-JSON"
    elif st == 404 and p != "/v1/nope_xyz":
        flag = " 404!!"
    if flag:
        bad.append((p, st, flag))
    print("%-32s %3s %-24s %s%s" % (p, st, ct.split(";")[0][:24], brief(raw), flag))

print("\n=== POST ===")
POSTS = [
    ("/v1/events/nlp", {"text": "当有通知时震动", "save": False}),
    ("/v1/events/add", {"on": "test", "action": "vibrate", "params": {}, "when": {}}),
    ("/v1/events/del", {"id": "__none__"}),
    ("/v1/events/toggle", {"id": "__none__", "enabled": False}),
    ("/v1/workflows/nlp", {"text": "先震动再通知", "save": False}),
    ("/v1/workflows/del", {"id": "__none__"}),
    ("/v1/traces/diff", {"a": "", "b": ""}),
    ("/api/events/nlp", {"text": "当收到短信时通知", "save": False}),
]
for p, body in POSTS:
    st, ct, raw = call("POST", p, body)
    print("%-32s %3s %-24s %s" % (p, st, ct.split(";")[0][:24], brief(raw)))

print("\n=== 汇总：异常 GET ===")
print(json.dumps(bad, ensure_ascii=False, indent=1) if bad else "无")

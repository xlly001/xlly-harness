"""FastAPI 版 Web 后端（双轨升级 · 轨道二）。

设计要点
--------
1. **零改动复用核心**：server/routes_*.py 里的都是纯函数，这里直接 import
   调用，不复制、不改写任何业务逻辑。指令要求"严禁改核心"，本文件只在
   旁边加了一层壳。

2. **可选依赖**：fastapi/uvicorn/websockets 不是核心依赖。没装时本模块
   不会在 import 期就把整个包炸掉——只有真正 import 它才会报错，启动脚本
   据此决定是否回退到零依赖的 stdlib 服务（server/app.py）。

3. **WebSocket 流式**：把 routes_chat.stream_sse() 的 SSE 生成器桥接成
   WS 帧，前端就能用 onmessage 做打字机效果，无需 EventSource。

4. **强制本机监听**：默认 127.0.0.1，不暴露公网（指令安全要求）。

启动：
    python -m xlly_harness.webapp.app          # 默认 127.0.0.1:8766
    XL LY_WEB_HOST / XLLY_WEB_PORT 可覆盖
"""
from __future__ import annotations

import json
import os
import sys

try:
    from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
    from fastapi.responses import JSONResponse, HTMLResponse, PlainTextResponse
    from fastapi.staticfiles import StaticFiles
except Exception as _e:  # pragma: no cover
    sys.stderr.write(
        "[webapp] 缺少 fastapi：%s\n"
        "  安装：pip install -r requirements.txt\n"
        "  或退回零依赖模式：python -m xlly_harness.server.app\n" % _e
    )
    raise SystemExit(2)

from ..server import routes_status, routes_chat, routes_sessions, routes_workspaces
from ..quiet import note as _qnote
from ..utils.os_compat import parse_port

app = FastAPI(title="XLLY Web API", version="1.0")

_STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


def _to_json(obj):
    """纯函数返回值 -> JSON。已经是 dict/list 的直接给，异常包成错误体。"""
    try:
        return JSONResponse(content=obj if obj is not None else {})
    except Exception as e:
        return JSONResponse(content={"error": str(e)}, status_code=500)


def _call(fn, *a, **kw):
    """调用核心纯函数并兜异常，保证服务不因单个接口炸掉。"""
    try:
        return _to_json(fn(*a, **kw))
    except Exception as e:
        return JSONResponse(content={"error": str(e)}, status_code=500)


# ── 健康 / 状态 / 余额 ────────────────────────────────
@app.get("/health")
def health():
    return _call(routes_status.health)


@app.get("/v1/status")
def status():
    return _call(routes_status.status)


@app.get("/v1/balance")
def balance():
    return _call(routes_status.balance)


@app.get("/v1/tools")
def tools():
    fn = getattr(routes_status, "tools_list", None)
    return _call(fn) if fn else JSONResponse(content={"tools": []})


# ── 工作区 / 会话 ────────────────────────────────────
@app.get("/v1/workspaces")
def workspaces():
    fn = getattr(routes_workspaces, "list_workspaces", None)
    return _call(fn) if fn else JSONResponse(content={"workspaces": []})


@app.get("/v1/sessions")
def sessions():
    # 统一走主服务同一实现，返回 {name,msgs,updated,title}
    return _call(routes_workspaces.list_sessions_api, {})


@app.get("/v1/sessions/{sid}/history")
def history(sid: str):
    fn = getattr(routes_sessions, "history", None)
    if fn is None:
        return JSONResponse(content={"history": []})
    try:
        return _to_json(fn(sid))
    except Exception as e:
        return JSONResponse(content={"error": str(e)}, status_code=500)


# ── 对话（HTTP 版）────────────────────────────────────
@app.post("/v1/chat")
async def chat(req: Request):
    try:
        payload = await req.json()
    except Exception:
        payload = {}
    return _call(routes_chat.start, payload)


@app.get("/v1/chat/poll/{turn_id}")
def chat_poll(turn_id: str, since: int = 0):
    return _call(routes_chat.poll, turn_id, since)


@app.post("/v1/chat/interrupt")
async def chat_interrupt(req: Request):
    try:
        payload = await req.json()
    except Exception:
        payload = {}
    return _call(routes_chat.interrupt, payload)


# ── 对话（WebSocket 流式，打字机效果）─────────────────
@app.websocket("/ws/chat/{turn_id}")
async def ws_chat(ws: WebSocket, turn_id: str):
    """把 stream_sse() 的 SSE 生成器桥接成 WebSocket 推送。

    SSE 帧格式是 "event: X\\ndata: {...}\\n\\n"，这里拆出来以
    {"event": ..., "data": ...} 的 JSON 发给前端，前端按 event 分发。
    """
    await ws.accept()
    since = 0
    try:
        q = ws.query_params
        if q and q.get("since"):
            since = int(q.get("since") or 0)
    except Exception:
        since = 0

    try:
        for frame in routes_chat.stream_sse(turn_id, since=since):
            ev, data = "message", ""
            for line in str(frame).splitlines():
                if line.startswith("event:"):
                    ev = line[6:].strip()
                elif line.startswith("data:"):
                    data += line[5:].strip()
            if not data and ev == "message":
                continue
            await ws.send_text(json.dumps({"event": ev, "data": data},
                                          ensure_ascii=False))
    except WebSocketDisconnect:
        pass
    except Exception as e:
        try:
            await ws.send_text(json.dumps({"event": "error", "data": str(e)},
                                          ensure_ascii=False))
        except Exception as _e:
            _qnote(_e, "webapp/app.py:168")
    finally:
        try:
            await ws.close()
        except Exception as _e:
            _qnote(_e, "webapp/app.py:173")


# ── 静态前端 ─────────────────────────────────────────
@app.get("/")
def index():
    fp = os.path.join(_STATIC, "index.html")
    if not os.path.isfile(fp):
        return PlainTextResponse("前端未生成：缺少 static/index.html", 404)
    with open(fp, encoding="utf-8") as f:
        return HTMLResponse(f.read())


if os.path.isdir(_STATIC):
    try:
        app.mount("/static", StaticFiles(directory=_STATIC), name="static")
    except Exception as _e:
        _qnote(_e, "webapp/app.py:190")


def main():
    import uvicorn
    host = os.environ.get("XLLY_WEB_HOST", "127.0.0.1")   # 指令：强制本机
    # [2026-10-18 修·坏输入直接崩] 同 server/app.py：端口写错要给可读错误，不要 traceback。
    port, _perr = parse_port(os.environ.get("XLLY_WEB_PORT", "8766"))
    if _perr:
        print("[!!] 环境变量 XLLY_WEB_PORT %s" % _perr)
        print("     修法：改成 1-65535 的整数（默认 8766）")
        raise SystemExit(2)
    print("[webapp] XLLY Web (FastAPI) -> http://%s:%d/" % (host, port))
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()

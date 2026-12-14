# -*- coding: utf-8 -*-
"""[D2.1] mock_provider：OpenAI 兼容本地 mock 服务（零网络、可复现）。

实现 POST {base}/chat/completions（OpenAI 格式，**SSE 流式 + 非流式**）：
  · 按「轨道」推进：第 1 轮返回第 1 个 tool_call，收到工具结果后第 2 轮返回第 2 个，
    …最后返回 final 文本（final 优先回显最近 3 条真实工具结果，保证断言命中真实执行）。
  · 轨道由 run.py 在每例开始前 POST /reset 注入：{"tool_calls":[{"name":..,"args":{}}..],
    "final":"..."}；轨道用尽后一律返回 final（不额外发工具调用）。
  · 流式（stream=true）按 OpenAI SSE chunk 协议回包；agent 循环走流式（实测）。

用法（由 evals/run.py 管理，本文件也可单独起）：
    python evals/mock_provider.py --port 8901
"""
from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

_LOCK = threading.Lock()
_TRACK = {"tool_calls": [], "step": 0, "final": "ok"}


def reset(payload: dict) -> None:
    with _LOCK:
        _TRACK["tool_calls"] = list(payload.get("tool_calls", []))
        _TRACK["step"] = 0
        _TRACK["final"] = payload.get("final", "ok")


def _next_response(has_tool_results: bool, tool_contents: list[str]) -> dict:
    """按轨道推进。has_tool_results=第 2 轮起；轨道用尽时 final 回显工具结果。"""
    with _LOCK:
        calls = _TRACK["tool_calls"]
        i = _TRACK["step"]
        if not calls or i >= len(calls):
            if tool_contents:                # 真实工具结果回显 → 断言可命中
                final = "；".join(tool_contents[-3:])[:600]
            else:
                final = _TRACK["final"]
            return {"content": final, "tool_calls": None}
        tc = calls[i]
        _TRACK["step"] = i + 1
        return {
            "content": "",
            "tool_calls": [{
                "id": "call_%d" % i,
                "type": "function",
                "function": {"name": tc["name"],
                             "arguments": json.dumps(tc.get("args", {}),
                                                     ensure_ascii=False)},
            }],
        }


def _completion(body: dict) -> dict:
    messages = body.get("messages") or []
    # 最后一条如果是 tool 结果（role=tool），说明上轮 tool_call 已执行 → 继续轨道
    tool_contents = [m.get("content", "") for m in messages
                     if m.get("role") == "tool" and m.get("content")]
    r = _next_response(bool(tool_contents), tool_contents)
    if r["tool_calls"]:
        return {
            "id": "mock-%d" % time.time_ns(),
            "object": "chat.completion",
            "created": int(time.time()),
            "model": body.get("model", "mock"),
            "choices": [{"index": 0, "message": {
                "role": "assistant", "content": r["content"],
                "tool_calls": r["tool_calls"]},
                "finish_reason": "tool_calls"}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 10,
                      "total_tokens": 60},
        }
    return {
        "id": "mock-%d" % time.time_ns(),
        "object": "chat.completion",
        "created": int(time.time()),
        "model": body.get("model", "mock"),
        "choices": [{"index": 0,
                     "message": {"role": "assistant", "content": r["content"]},
                     "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 50, "completion_tokens": 20,
                  "total_tokens": 70},
    }


def _completion_stream(body: dict) -> str:
    """SSE 流式响应（OpenAI 格式）。"""
    full = _completion(body)
    choice = full["choices"][0]
    chunks = []
    if choice.get("message", {}).get("tool_calls"):
        tc = choice["message"]["tool_calls"][0]
        chunks.append({
            "id": full["id"], "object": "chat.completion.chunk",
            "created": full["created"], "model": full["model"],
            "choices": [{"index": 0, "delta": {
                "role": "assistant",
                "tool_calls": [{"index": 0, "id": tc["id"], "type": "function",
                                "function": {"name": tc["function"]["name"],
                                             "arguments": tc["function"]["arguments"]}}]},
                "finish_reason": None}]})
        chunks.append({
            "id": full["id"], "object": "chat.completion.chunk",
            "created": full["created"], "model": full["model"],
            "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]})
    else:
        content = choice["message"].get("content", "")
        mid = len(content) // 2 if content else 0
        for part, fr in ((content[:mid], None), (content[mid:], "stop")):
            if not part and fr != "stop":
                continue
            chunks.append({
                "id": full["id"], "object": "chat.completion.chunk",
                "created": full["created"], "model": full["model"],
                "choices": [{"index": 0, "delta": {"content": part},
                             "finish_reason": fr}]})
    lines = []
    for c in chunks:
        lines.append("data: " + json.dumps(c, ensure_ascii=False))
    lines.append("data: [DONE]")
    return "\n\n".join(lines) + "\n\n"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):            # 静默访问日志
        pass

    def _send(self, code: int, obj: dict) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.rstrip("/").endswith("/health"):
            self._send(200, {"ok": True})
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send(400, {"error": "bad json"})
            return
        if self.path.rstrip("/").endswith("/reset"):
            reset(body)
            self._send(200, {"ok": True, "track": len(body.get("tool_calls", []))})
        elif self.path.rstrip("/").endswith("/chat/completions"):
            try:
                if body.get("stream"):
                    text = _completion_stream(body)
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Content-Length", str(len(text.encode("utf-8"))))
                    self.end_headers()
                    self.wfile.write(text.encode("utf-8"))
                else:
                    self._send(200, _completion(body))
            except Exception as e:          # noqa: BLE001
                self._send(500, {"error": "%s: %s" % (type(e).__name__, e)})
        else:
            self._send(404, {"error": "not found: %s" % self.path})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8901)
    a = ap.parse_args()
    srv = HTTPServer(("127.0.0.1", a.port), Handler)
    print("mock_provider listening on 127.0.0.1:%d/v1/chat/completions" % a.port)
    srv.serve_forever()


if __name__ == "__main__":
    main()

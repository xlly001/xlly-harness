# -*- coding: utf-8 -*-
"""假厂商：OpenAI 兼容的 SSE，用来在**无外网**下跑真端到端。

用途（2026-10-18）：本机连不上 api.deepseek.com（WinError 10060/10061），
所以把 base_url 指到这里，用"脚本化的模型"驱动真实链路：

    Web /v1/mode/goal -> 自续引擎 -> 真回合 -> 真工具执行 -> goal_done -> 证据核查

行为（按请求里的 messages 决定，不改任何产品代码）：
  1) 最后一条是 tool 结果  -> 返回收尾正文（finish_reason=stop）
  2) 否则                 -> 返回**两个工具调用**：write_file + goal_done
     （同一条 assistant 消息里，模拟模型"落盘后立刻宣告达成"）
  每个请求都追加一行到 fake_llm.log，便于核对调用次数与入参。

用法：
  python fake_llm.py --port 8899 --answer <要写入的文件路径> --text 42
"""
from __future__ import annotations

import argparse
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOG_LOCK = threading.Lock()
#: 日志路径由 --log 覆盖（默认不写进仓库目录，避免污染 tests/）
LOG_PATH = os.path.join(os.environ.get("TEMP", "/tmp"), "xlly_fake_llm.log")


def _log(obj):
    with LOG_LOCK:
        try:
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(json.dumps(obj, ensure_ascii=False)[:2000] + "\n")
        except OSError:
            pass


def _chunk(delta, finish=None, usage=None):
    obj = {"id": "chatcmpl-fake", "object": "chat.completion.chunk",
           "created": int(time.time()), "model": "fake-model",
           "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
    if usage:
        obj["choices"] = []
        obj["usage"] = usage
    return "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n"


class H(BaseHTTPRequestHandler):
    answer_path = ""
    answer_text = "42"
    mode = "done-first"
    calls = 0
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):        # 静音
        pass

    def _send_sse(self, body):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))
        self.wfile.flush()

    def do_GET(self):
        if self.path.startswith("/v1/models"):
            body = json.dumps({"data": [{"id": "fake-model", "object": "model"}]})
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body.encode())
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            req = json.loads(raw.decode("utf-8", "replace"))
        except Exception:
            req = {}
        msgs = req.get("messages") or []
        last_role = (msgs[-1] or {}).get("role") if msgs else ""
        has_tool_result = any((m or {}).get("role") == "tool" for m in msgs)
        H.calls += 1
        _log({"path": self.path, "last_role": last_role,
              "has_tool_result": has_tool_result, "call_no": H.calls,
              "model": req.get("model"), "n_msgs": len(msgs)})

        # 判定"这一轮是在工具结果之后（该收尾了）"还是"新一轮刚开始"，
        # 要看**最后一条消息的角色**。原来用"历史里出现过 tool 结果"判断，
        # 于是第 2 轮起永远只回正文、不再声称达成（E2E 场景 C 实测到）。
        if last_role == "tool":
            # 工具跑完了：给最终正文 + usage
            txt = "已完成：42 已写入文件。\n"
            # bad-evidence 模式要能连着跑多轮：每轮都写一条「下一步」，
            # 否则会先被"没写下一步"的空转保护拦下（那是另一道闸，E2E 已覆盖）。
            if self.mode == "bad-evidence":
                txt += "下一步：再确认一次声称的产出物路径。\n"
            body = ""
            body += _chunk({"role": "assistant", "content": txt})
            body += _chunk({"content": ""}, finish="stop")
            body += _chunk({}, usage={"prompt_tokens": 1200, "completion_tokens": 30,
                                      "total_tokens": 1230})
            body += "data: [DONE]\n\n"
            self._send_sse(body)
            return

        # resume 场景：第 1 次调用只给正文（不宣告达成）-> 跑满轮数落 PAUSED；
        # resume 之后的那次才给工具调用。用来端到端验证 resume 走的是自续。
        if self.mode == "content-then-tools" and H.calls == 1:
            body = ""
            body += _chunk({"role": "assistant",
                            "content": "先确认目标：把 42 写进文件。\n下一步：用 write_file 写入。"})
            body += _chunk({"content": ""}, finish="stop")
            body += _chunk({}, usage={"prompt_tokens": 1000, "completion_tokens": 20,
                                      "total_tokens": 1020})
            body += "data: [DONE]\n\n"
            self._send_sse(body)
            return

        # stop 场景：第一次调用**故意慢**（睡几秒再回正文），
        # 让测试有时间在"回合进行中"发 /v1/mode/stop。
        if self.mode == "slow" and H.calls == 1:
            time.sleep(8.0)
            body = ""
            body += _chunk({"role": "assistant", "content": "慢慢想…"})
            body += _chunk({"content": ""}, finish="stop")
            body += "data: [DONE]\n\n"
            self._send_sse(body)
            return

        # 第一轮：同时给 write_file + goal_done 两个工具调用
        a = json.dumps({"path": self.answer_path, "content": self.answer_text},
                       ensure_ascii=False)
        # bad-evidence：真写文件，但**声称的产出物指向一个不存在的路径**，
        # 用来端到端验证"完成只认盘上证据"（声明必须被驳回，不能 COMPLETED）。
        claim_path = self.answer_path
        if self.mode == "bad-evidence":
            claim_path = self.answer_path + ".NOT_THERE"
        g = json.dumps({"summary": "已把 42 写入 %s" % claim_path,
                        "outputs": claim_path}, ensure_ascii=False)
        body = ""
        body += _chunk({"role": "assistant", "content": ""})
        body += _chunk({"tool_calls": [{"index": 0, "id": "call_w", "type": "function",
                                        "function": {"name": "write_file", "arguments": a}}]})
        body += _chunk({"tool_calls": [{"index": 1, "id": "call_d", "type": "function",
                                        "function": {"name": "goal_done", "arguments": g}}]})
        body += _chunk({}, finish="tool_calls")
        body += "data: [DONE]\n\n"
        self._send_sse(body)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8899)
    ap.add_argument("--answer", required=True)
    ap.add_argument("--text", default="42")
    ap.add_argument("--mode", default="done-first",
                    choices=["done-first", "content-then-tools", "bad-evidence",
                             "slow"])
    ap.add_argument("--log", default="", help="调用日志路径（默认写到 %%TEMP%%）")
    a = ap.parse_args()
    global LOG_PATH
    if a.log:
        LOG_PATH = os.path.abspath(a.log)
    H.answer_path = os.path.abspath(a.answer)
    H.answer_text = a.text
    H.mode = a.mode
    H.calls = 0
    try:
        os.unlink(LOG_PATH)
    except OSError:
        pass
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), H)
    print("fake LLM on http://127.0.0.1:%d/v1  (answer=%s)"
          % (a.port, H.answer_path), flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()

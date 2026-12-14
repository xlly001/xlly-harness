# -*- coding: utf-8 -*-
"""`client/transport.py` 的传输契约：httpx 优先、urllib 回退、SSE 分帧、超时。

为什么需要这个测试
------------------
P2「去自研轮子」把 HTTP/SSE 传输从 `client/api.py` 里抽出来，换成
「httpx 在就走 httpx、不在走标准库 urllib」。这条改造最容易出两类事故：

1. **缺库机器起不来**：httpx 被写在模块顶层 import；
2. **两条后端行为不一致**：返回结构、错误文案、SSE 帧解析分叉，
   表现为「装了库的机器 TUI 正常，云端精简包发消息没反应」。

所以本测试用本地 `http.server` 桩，把「有库 / 无库」两条路**跑同一套断言**：
post_json / get_json / HTTP 错误体 / 超时 / SSE 分帧 / api.py 接线 / 重试门槛。
`XLLY_NO_OPTIONAL=1` 会在同一进程内强制切到回退路径再跑一遍。

运行：
    python tests/client_transport_test.py
    XLLY_NO_OPTIONAL=1 python tests/client_transport_test.py
"""
import ast
import http.server
import json
import os
import socket
import sys
import threading
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

sys.path.insert(0, str(ROOT))

from xlly_harness.client import transport          # noqa: E402
from xlly_harness.client.api import XllyClient     # noqa: E402

fails = []

#: 「连接被拒」在两种后端下的错误文案，最后对拍是否一致
refused_msgs = {}


def check(name, ok, detail=""):
    print(("  [ok] " if ok else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not ok else ""))
    if not ok:
        fails.append(name)


# ─────────────────────────────────────────────────────────────
# 本地 http.server 桩
# ─────────────────────────────────────────────────────────────

class StubHandler(http.server.BaseHTTPRequestHandler):
    # HTTP/1.0：没有 Content-Length 的流式响应靠连接关闭界帧，SSE 才能读完。
    protocol_version = "HTTP/1.0"

    def log_message(self, *a):        # 静音
        pass

    # ── 工具 ──
    def _send(self, status, ctype, body):
        try:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except Exception:             # 客户端先超时走了会 BrokenPipe，忽略
            pass

    def _json(self, obj, status=200):
        self._send(status, "application/json; charset=utf-8",
                   json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _sse(self, frames, stall_after=None):
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            for f in frames:
                self.wfile.write(f.encode("utf-8"))
                self.wfile.flush()
                time.sleep(0.01)
            if stall_after:
                time.sleep(stall_after)
        except Exception:             # 同上：超时后对端已断开
            pass

    # ── GET ──
    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/health":
            return self._json({"ok": True})
        if path == "/json":
            return self._json({"ok": True, "value": "值"})
        if path == "/list":
            return self._json([1, 2, 3])
        if path == "/text":
            return self._send(200, "text/plain; charset=utf-8", b"hello")
        if path == "/missing":
            return self._json({"error": "没有这个路由"}, 404)
        if path == "/err-plain":
            return self._send(500, "text/plain; charset=utf-8", b"boom")
        if path == "/slow":
            time.sleep(2.0)
            return self._json({"ok": True})
        if path == "/sse":
            return self._sse([
                ": ping\n\n",
                'event: delta\ndata: {"text": "你"}\n\n',
                'event: delta\ndata: {"text": "好"}\n\n',
                'event: done\ndata: {"ok": true, "n": 2}\n\n',
            ])
        if path == "/sse-crlf":
            return self._sse([
                'event: delta\r\ndata: {"text": "crlf"}\r\n\r\n',
            ])
        if path == "/sse-stall":
            # 先给一帧心跳，然后长时间不说话 → 客户端读超时
            return self._sse([": ping\n\n"], stall_after=5.0)
        if path.startswith("/v1/chat/stream/"):
            return self._sse([
                'event: delta\ndata: {"text": "流"}\n\n',
                'event: done\ndata: {"ok": true}\n\n',
            ])
        return self._json({"error": "not found"}, 404)

    # ── POST ──
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:                                     # noqa: BLE001
            data = None
        self._json({
            "echo": data,
            "token": self.headers.get("X-XLLY-Token"),
            "ctype": self.headers.get("Content-Type"),
        })


class StubServer(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):  # 静音（超时用例会有 BrokenPipe）
        pass


# ─────────────────────────────────────────────────────────────
# A) 纯逻辑：后端选择 / 代理 / SSE 分帧
# ─────────────────────────────────────────────────────────────

def test_parse_sse():
    print("\n[A1] SSE 分帧解析（兼容 server/routes_chat._sse_frame 的格式）")
    lines = [
        ": ping", "",
        "event: a", 'data: {"x": 1}', "",
        "event: b", "data: line1", "data: line2", "",
        'data:{"z":1}', "",
        "event: c", "data: [1,2]", "",
        "id: 7", "retry: 1000", "",
    ]
    got = list(transport.parse_sse_lines(lines))
    want = [("a", {"x": 1}), ("b", "line1\nline2"),
            ("message", {"z": 1}), ("c", [1, 2])]
    check("event/data/注释/多行 data/无空格 data 都正确", got == want, got)

    # 与真实服务端编码器对拍：帧格式一旦漂移这里立刻红
    try:
        from xlly_harness.server.routes_chat import _sse_frame
    except Exception as e:                                    # noqa: BLE001
        _sse_frame = None
        print("  [..] 跳过服务端编码器对拍：%r" % (e,))
    if _sse_frame:
        payload = {"text": "你好\n世界", "n": 2}
        frame = _sse_frame("delta", payload)
        got = list(transport.parse_sse_lines(frame.splitlines(True)))
        check("服务端 _sse_frame 产出的帧能被原样解析",
              got == [("delta", payload)], got)
        check("帧格式是 event+data+空行", frame.endswith("\n\n")
              and frame.startswith("event: delta\ndata: "))


def test_proxy():
    print("\n[A2] 代理：回环强制直连，非回环读环境变量")
    old = {k: os.environ.get(k) for k in
           ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")}
    try:
        for k in old:
            os.environ.pop(k, None)
        os.environ["HTTP_PROXY"] = "http://proxy.local:8080"
        os.environ["HTTPS_PROXY"] = "http://proxy.local:8443"
        check("回环 http 强制直连（不被系统代理劫持）",
              transport.proxy_for("http://127.0.0.1:8765/x") is None)
        check("localhost 强制直连",
              transport.proxy_for("http://localhost:8765/x") is None)
        check("非回环 http 读 HTTP_PROXY",
              transport.proxy_for("http://example.com/x") == "http://proxy.local:8080")
        check("非回环 https 读 HTTPS_PROXY",
              transport.proxy_for("https://example.com/x") == "http://proxy.local:8443")
        os.environ["NO_PROXY"] = "example.com"
        check("NO_PROXY 生效",
              transport.proxy_for("http://example.com/x") is None)
        check("显式 proxy='' 强制直连",
              transport.proxy_for("http://example.com/x", "") is None)
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_no_toplevel_httpx():
    print("\n[A3] httpx 只在函数体内 import（缺库机器不能 import 崩）")
    for rel in ("xlly_harness/client/transport.py", "xlly_harness/client/api.py"):
        path = os.path.join(str(ROOT), rel.replace("/", os.sep))
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=path)
        bad = []
        for node in tree.body:                 # 只看模块顶层
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            if "httpx" in names:
                bad.append(node.lineno)
        check("%s 顶层无 httpx" % rel, not bad, bad)


# ─────────────────────────────────────────────────────────────
# B) 重试门槛（打桩 fetch，不依赖真实网络时序）
# ─────────────────────────────────────────────────────────────

def test_retry_policy():
    print("\n[B] 重试门槛：只有幂等/未发出的请求才重试")
    real_fetch = transport.fetch
    calls = {"n": 0}

    def fake_factory(exc_factory, ok_after=None):
        def fake(method, url, payload=None, **kw):
            calls["n"] += 1
            if ok_after is None or calls["n"] <= ok_after:
                raise exc_factory()
            return transport.Response(status=200, data={"ok": 1},
                                      text='{"ok": 1}', raw_json={"ok": 1})
        return fake

    try:
        # 1) POST + 连接被拒（请求没发出去）→ 允许重试
        calls["n"] = 0
        transport.fetch = fake_factory(
            lambda: transport.TransportError(ConnectionRefusedError("refused"),
                                             transient=True, sent=False),
            ok_after=2)
        r = transport.request_json("POST", "http://127.0.0.1:1/x", {"a": 1},
                                   retries=3, retry_delay=0, quiet=True)
        check("POST 连接被拒会重试并最终成功",
              r == {"ok": 1} and calls["n"] == 3, (r, calls["n"]))

        # 2) POST + 读超时（请求已发出）→ 默认不重试（避免重复回合）
        calls["n"] = 0
        transport.fetch = fake_factory(
            lambda: transport.TransportTimeout(TimeoutError("timed out"), sent=True),
            ok_after=None)
        r = transport.request_json("POST", "http://127.0.0.1:1/x", {"a": 1},
                                   quiet=True)
        check("POST 读超时不重试（只发一次）", calls["n"] == 1, calls["n"])
        check("POST 读超时返回网络错误体",
              isinstance(r, dict) and r.get("transient") is True
              and str(r.get("error", "")).startswith("网络错误"), r)

        # 3) GET + 读超时 → 幂等，按预算重试
        calls["n"] = 0
        transport.fetch = fake_factory(
            lambda: transport.TransportTimeout(TimeoutError("timed out"), sent=True),
            ok_after=None)
        r = transport.request_json("GET", "http://127.0.0.1:1/x",
                                   retries=1, retry_delay=0, quiet=True)
        check("GET 读超时会重试（共 2 次）", calls["n"] == 2, calls["n"])
        check("GET 重试耗尽返回网络错误体",
              str(r.get("error", "")).startswith("网络错误"), r)

        # 4) retries=0 → 只探一次
        calls["n"] = 0
        transport.fetch = fake_factory(
            lambda: transport.TransportError(ConnectionRefusedError("refused"),
                                             transient=True, sent=False),
            ok_after=0)
        r = transport.request_json("GET", "http://127.0.0.1:1/x",
                                   retries=0, quiet=True)
        check("retries=0 只请求一次", calls["n"] == 1, calls["n"])
    finally:
        transport.fetch = real_fetch


# ─────────────────────────────────────────────────────────────
# C) 真实 HTTP：post_json / get_json / 错误体 / 超时 / SSE
# ─────────────────────────────────────────────────────────────

def _closed_port():
    """拿一个「刚 vacate 掉、必然没人听」的本机端口（测连接被拒）。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


def network_suite(base, label):
    print("\n[C·%s] 真实 HTTP 断言（后端=%s）"
          % (label, transport.backend()))

    # post_json
    r = transport.post_json(base + "/echo", {"a": 1, "中文": "值"},
                            retries=0, quiet=True)
    check("post_json 发送 JSON 并原样回显", r.get("echo") == {"a": 1, "中文": "值"}, r)
    check("post_json 带 Content-Type: application/json",
          "application/json" in (r.get("ctype") or ""), r.get("ctype"))

    # get_json
    r = transport.get_json(base + "/json", retries=0, quiet=True)
    check("get_json 解析 JSON dict",
          r == {"ok": True, "value": "值"}, r)

    r = transport.get_json(base + "/list", retries=0, quiet=True)
    check("非 dict JSON 包成 {'raw': ...}",
          r == {"raw": [1, 2, 3]}, r)

    r = transport.get_json(base + "/text", retries=0, quiet=True)
    check("非 JSON 响应包成 {'raw': 文本}",
          r == {"raw": "hello"}, r)

    # HTTP 错误：服务在场，直接返回服务端错误体（不抛、不重试）
    r = transport.get_json(base + "/missing", retries=0, quiet=True)
    check("404 返回服务端 JSON 错误体", r == {"error": "没有这个路由"}, r)

    r = transport.get_json(base + "/err-plain", retries=0, quiet=True)
    check("500 非 JSON 返回 {'error': 'HTTP 500'}",
          r == {"error": "HTTP 500"}, r)

    # 超时
    t0 = time.time()
    r = transport.get_json(base + "/slow", timeout=0.35, retries=0,
                           quiet=True)
    dt = time.time() - t0
    check("超时请求快速返回（<1.8s，实际 %.2fs）" % dt, dt < 1.8, dt)
    check("超时返回『网络错误』且 transient=True",
          isinstance(r, dict) and r.get("transient") is True
          and str(r.get("error", "")).startswith("网络错误"), r)

    # 连接被拒：两种后端必须给人同一句人话（HTTP 层差异不外泄）
    r = transport.get_json("http://127.0.0.1:%d/x" % _closed_port(),
                           timeout=8.0, retries=0, quiet=True)
    refused_msgs[transport.backend()] = r.get("error")
    check("连接被拒返回『网络错误：后端未就绪（连接被拒）…』",
          r.get("error") == "网络错误：后端未就绪（连接被拒），请稍候重试", r)

    # SSE 分帧
    events = list(transport.stream_sse(base + "/sse", timeout=10))
    want = [("delta", {"text": "你"}), ("delta", {"text": "好"}),
            ("done", {"ok": True, "n": 2})]
    check("stream_sse 跨帧/中文/心跳注释都正确", events == want, events)

    events = list(transport.stream_sse(base + "/sse-crlf", timeout=10))
    check("stream_sse 支持 CRLF 帧",
          events == [("delta", {"text": "crlf"})], events)

    # SSE 读超时
    t0 = time.time()
    timed_out = False
    try:
        list(transport.stream_sse(base + "/sse-stall", timeout=0.4))
    except transport.TransportError as e:
        timed_out = transport.is_transient(e)
    dt = time.time() - t0
    check("SSE 静默超时抛瞬态 TransportError（实际 %.2fs）" % dt,
          timed_out and dt < 1.8, (timed_out, dt))

    # api.py 接线（同一套底层，返回结构与旧 _req 一致）
    c = XllyClient(base)
    r = c.health(retries=0)
    check("XllyClient.health() 走 transport 返回 {'ok': True}",
          r == {"ok": True}, r)

    old_tok = os.environ.get("XLLY_TOKEN")
    os.environ["XLLY_TOKEN"] = "test-token-123"
    try:
        r = c._req("POST", "/echo", {"b": 2})
        check("api._req 注入 X-XLLY-Token",
              r.get("token") == "test-token-123" and r.get("echo") == {"b": 2}, r)
    finally:
        if old_tok is None:
            os.environ.pop("XLLY_TOKEN", None)
        else:
            os.environ["XLLY_TOKEN"] = old_tok

    check("wait_ready() 探活成功", c.wait_ready(timeout=3, interval=0.1) is True)

    events = list(c.stream_events("t1", timeout=10))
    check("XllyClient.stream_events() 产出与 stream() 同构的 (event, data)",
          events == [("delta", {"text": "流"}), ("done", {"ok": True})], events)


# ─────────────────────────────────────────────────────────────
# main
# ─────────────────────────────────────────────────────────────

def main():
    print("transport 后端 = %s（XLLY_NO_OPTIONAL=%r）"
          % (transport.backend(), os.environ.get("XLLY_NO_OPTIONAL")))

    test_parse_sse()
    test_proxy()
    test_no_toplevel_httpx()
    test_retry_policy()

    srv = StubServer(("127.0.0.1", 0), StubHandler)
    port = srv.server_address[1]
    base = "http://127.0.0.1:%d" % port
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        # 当前真实后端（httpx 或 urllib）跑全量
        network_suite(base, transport.backend())

        # 有 httpx 时，同一进程内强制切回退路径再跑一遍，验证「两条后端行为一致」
        if transport.available_backend():
            os.environ["XLLY_NO_OPTIONAL"] = "1"
            try:
                check("XLLY_NO_OPTIONAL=1 时后端切成 urllib",
                      transport.backend() == "urllib", transport.backend())
                network_suite(base, "urllib")
            finally:
                os.environ.pop("XLLY_NO_OPTIONAL", None)
            check("恢复环境后后端回到 httpx",
                  transport.backend() == "httpx", transport.backend())

        if len(refused_msgs) == 2:
            check("两种后端的『连接被拒』错误文案完全一致",
                  len(set(refused_msgs.values())) == 1, refused_msgs)
    finally:
        srv.shutdown()
        srv.server_close()

    print("\n" + "=" * 56)
    if fails:
        print("失败 %d 项：%s" % (len(fails), fails))
        return 1
    print("client/transport 契约测试全部通过（后端=%s）" % transport.backend())
    return 0


if __name__ == "__main__":
    sys.exit(main())

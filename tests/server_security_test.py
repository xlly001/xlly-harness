#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""server/app.py 安全加固测试（满分计划 D4.4 · Python 服务端）。

起一个真实后端进程，逐项断言：
  1. ?token= 查询参数承载的令牌**不再被接受**（已删除该通道）。
  2. 令牌走 X-XLLY-Token 头正常放行；错误令牌 401。
  3. 常量时间比较生效（正确/错误令牌均可判别，无异常）。
  4. Host 头白名单：伪造 Host（DNS rebinding 形态）→ 421 拒绝；本机 Host 放行。
  5. 安全响应头：X-Content-Type-Options、X-Frame-Options、Referrer-Policy。
  6. 速率限制：短窗口内打 API 超限 → 429。
  7. SSE 端点（/v1/events/stream）无令牌 401。
  8. 请求体畸形（合法 JSON 但不是对象）：400 JSON，不再是"空响应/断连"。
  9. 未捕获异常：结构化 500，异常原文与堆栈不回给客户端（只进服务端 stderr）。
 10. 静态资源按扩展名给 Content-Type（图片/图标/清单不再一律 text/plain）。
 11. 查询串参数越界（days/limit 超大或非数字）：400 通用文案，不回 Python 异常原文。
 12. ASGI 分发未捕获异常：500 通用文案，异常原文只进服务端 stderr。

运行：python tests/server_security_test.py   （退出码 0 = 全通过）
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

# 隔离数据根：绝对不碰真实配置/凭据
_X = tempfile.mkdtemp(prefix="xlly_sec_test_")
os.environ["XLLY_DATA"] = _X
os.environ["XLLY_TOKEN"] = "test-token-abc123"   # 环境注入令牌（D4.4 口径）

FAILS = []
PY = sys.executable


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _req(port, path, token=None, host=None, method="GET", body=None, raw=None):
    """发原始请求（可控制 Host 头与令牌），返回 (status, headers, body)。

    raw 用于发送**非法/非对象**的原始 body（body= 会先 json.dumps，表达不了裸串）。
    """
    import http.client
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    hdrs = {}
    if token is not None:
        hdrs["X-XLLY-Token"] = token
    if host is not None:
        hdrs["Host"] = host
    if raw is not None:
        hdrs["Content-Type"] = "application/json"
        data = raw if isinstance(raw, bytes) else raw.encode()
        conn.request(method, path, body=data, headers=hdrs)
    elif body is not None:
        hdrs["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
        conn.request(method, path, body=data, headers=hdrs)
    else:
        conn.request(method, path, headers=hdrs)
    resp = conn.getresponse()
    status = resp.status
    hdrs = dict(resp.getheaders())
    body = resp.read()
    conn.close()
    return status, hdrs, body


def _check_http_guard():
    """进程内验证 `_http_guard`：异常 → 500 JSON；已发头时只关连接、不写第二个响应。"""
    from xlly_harness.server import app as srv_app

    class _Stub:
        _headers_sent = False
        _server_error = srv_app.Handler._server_error   # 复用真实实现

        def __init__(self):
            self.sent = []
            self.close_connection = False

        def _send(self, code, ctype, body):
            self.sent.append((code, ctype, body))

    def _boom(self):
        raise ValueError("SECRET-INTERNAL-42")

    stub = _Stub()
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        srv_app._http_guard(_boom)(stub)
    check("未捕获异常 → 500（不再断连）",
          len(stub.sent) == 1 and stub.sent[0][0] == 500,
          "sent=%r" % ([(s[0], s[1]) for s in stub.sent],))
    raw = stub.sent[0][2].decode("utf-8") if stub.sent else ""
    check("500 响应体不含异常原文", "SECRET-INTERNAL-42" not in raw, raw[:200])
    check("500 响应体是结构化 JSON",
          '"error"' in raw and "服务端处理该请求时出错" in raw, raw[:200])
    check("堆栈只记服务端 stderr", "SECRET-INTERNAL-42" in err.getvalue(),
          err.getvalue()[:200])

    def _boom_after_headers(self):
        # 模拟 SSE/原始字节流：头已经发出去之后才抛异常
        self._headers_sent = True
        raise RuntimeError("late-boom-after-headers")

    stub2 = _Stub()
    with contextlib.redirect_stderr(io.StringIO()):
        srv_app._http_guard(_boom_after_headers)(stub2)
    check("已发响应头后不再写第二个响应",
          stub2.sent == [] and stub2.close_connection is True,
          "sent=%r close=%r" % (stub2.sent, stub2.close_connection))


def _check_static_mime():
    """进程内验证 `_serve_static` 按扩展名给 Content-Type。

    旧实现只认 html/js/css/json/svg，其余一律 text/plain：png/ico 被浏览器当
    文本（nosniff 下直接不渲染成图），webmanifest 解析失败，map 当不成 JSON。
    这里用临时目录 + 打桩 `_static_root`，不碰仓库里的 web/static。
    """
    from xlly_harness.server import app as srv_app

    d = tempfile.mkdtemp(prefix="xlly_static_mime_")
    files = {
        "x.png": (b"\x89PNG\r\n\x1a\n", "image/png"),
        "x.ico": (b"\x00\x00\x01\x00", "image/x-icon"),
        "site.webmanifest": (b'{"name":"x"}', "application/manifest+json"),
        "app.js.map": (b"{}", "application/json"),
        "index.html": (b"<html></html>", "text/html"),
        "thing.xyz": (b"zz", "application/octet-stream"),
    }
    for name, (data, _want) in files.items():
        with open(os.path.join(d, name), "wb") as f:
            f.write(data)

    class _Stub:
        def __init__(self):
            self.sent = None

        def _send(self, code, ctype, body):
            self.sent = (code, ctype, len(body))

    orig_root = srv_app._static_root
    srv_app._static_root = lambda: d
    try:
        for name, (data, want) in files.items():
            stub = _Stub()
            srv_app.Handler._serve_static(stub, name)
            got = stub.sent or (None, "", 0)
            check("静态 %s → 200" % name, got[0] == 200, "got %r" % (got,))
            check("静态 %s 的 Content-Type 含 %s" % (name, want),
                  want in got[1], "got %r" % (got[1],))
            if name.endswith(".png") or name.endswith(".ico"):
                check("静态 %s 不再被当文本" % name,
                      "text/plain" not in got[1], "got %r" % (got[1],))
    finally:
        srv_app._static_root = orig_root


def _check_asgi_no_leak():
    """进程内验证 ASGI 分发未捕获异常时不把异常原文回给客户端。"""

    class _Sink:
        streaming = False

        def __init__(self):
            self.status = None
            self.headers = []
            self.body = b""

        def start(self, code):
            self.status = code

        def header(self, k, v):
            self.headers.append((k, v))

        def end_headers(self):
            pass

        def write(self, data):
            self.body += data

    class _Boom:
        def __init__(self, *a, **k):
            pass

        def do_GET(self):
            raise RuntimeError("SECRET-INTERNAL-42 C:/secret/path")

    from xlly_harness.server import asgi as srv_asgi

    sink = _Sink()
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        srv_asgi._dispatch(_Boom, "GET", "/v1/status", {}, b"",
                           ("127.0.0.1", 1234), sink)
    raw = sink.body.decode("utf-8", "replace")
    check("ASGI 未捕获异常 → 500", sink.status == 500, "got %s" % (sink.status,))
    check("ASGI 500 不含异常原文", "SECRET-INTERNAL-42" not in raw
          and "RuntimeError" not in raw and "C:/secret/path" not in raw, raw[:200])
    check("ASGI 500 是结构化 JSON", '"error"' in raw, raw[:200])
    check("ASGI 堆栈只进 stderr", "SECRET-INTERNAL-42" in err.getvalue(),
          err.getvalue()[:200])


def main():
    _check_http_guard()
    _check_static_mime()
    _check_asgi_no_leak()
    port = _free_port()
    # [2026-10-26] 默认配置豁免本机回环限流（TUI 自己打本机 server 不应被 429）。
    # 本用例要验证限流机制本身，显式在临时数据根写 config.toml 把本机限流打开。
    cfg_path = os.path.join(_X, "config.toml")
    with open(cfg_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("[server]\nrate_limit_localhost = true\n")
    # 起真实后端；输出落到临时文件（管道不读会积压阻塞）
    logf = os.path.join(_X, "server.log")
    with open(logf, "wb") as lf:
        proc = subprocess.Popen(
            [PY, "-m", "xlly_harness.server.app", "--port", str(port)],
            cwd=ROOT,
            env=dict(os.environ, XLLY_PORT=str(port)),
            stdout=lf, stderr=subprocess.STDOUT,
        )
    base = "http://127.0.0.1:%d" % port
    # 等就绪（沙箱里 bootstrap 可能较慢，给 60s）
    ready = False
    for _ in range(240):
        if proc.poll() is not None:
            break
        try:
            with urllib.request.urlopen(base + "/health", timeout=2) as r:
                if r.status == 200:
                    ready = True
                    break
        except Exception:
            time.sleep(0.25)
    if not ready:
        tail = ""
        try:
            with open(logf, "rb") as f:
                tail = f.read().decode("utf-8", "replace")[-800:]
        except Exception:
            pass
        print("[!!] 服务未就绪（exit=%s），进程输出尾段：\n%s" % (proc.poll(), tail))
        try:
            proc.kill()
        except Exception:
            pass
        sys.exit(1)

    try:
        # ── 1) ?token= 通道已删除 ──
        st, _, _ = _req(port, "/v1/status?token=test-token-abc123")
        check("?token= 不再被接受（401）", st == 401, "got %s" % st)

        # ── 2) X-XLLY-Token 头正常 ──
        st, _, _ = _req(port, "/v1/status", token="test-token-abc123")
        check("X-XLLY-Token 正确令牌放行", st == 200, "got %s" % st)
        st, _, _ = _req(port, "/v1/status", token="wrong-token")
        check("错误令牌 401", st == 401, "got %s" % st)

        # ── 3) 常量时间比较：正确 vs 错误 均应给出确定结果，无异常 ──
        st_ok, _, _ = _req(port, "/v1/status", token="test-token-abc123")
        st_bad, _, _ = _req(port, "/v1/status", token="test-token-abc124")
        check("常量时间比较：正确 200 / 错误 401",
              st_ok == 200 and st_bad == 401, "ok=%s bad=%s" % (st_ok, st_bad))

        # ── 4) Host 白名单 ──
        st, _, _ = _req(port, "/v1/status", host="evil.example.com")
        check("伪造 Host → 421 拒绝", st == 421, "got %s" % st)
        st, _, _ = _req(port, "/v1/status", token="test-token-abc123",
                        host="127.0.0.1:%d" % port)
        check("本机 Host 放行", st == 200, "got %s" % st)

        # ── 5) 安全响应头 ──
        st, hdrs, body = _req(port, "/", host="127.0.0.1:%d" % port)
        check("X-Content-Type-Options: nosniff",
              hdrs.get("X-Content-Type-Options") == "nosniff", str(hdrs))
        check("Referrer-Policy: no-referrer",
              hdrs.get("Referrer-Policy") == "no-referrer", str(hdrs))
        # / 是迁移页（HTML）应有 X-Frame-Options / CSP；若被判定非 html 则跳过该断言
        ctype = hdrs.get("Content-Type", "")
        if "html" in ctype:
            check("HTML 页 X-Frame-Options",
                  hdrs.get("X-Frame-Options") == "SAMEORIGIN", str(hdrs))
            check("HTML 页 CSP 存在", "Content-Security-Policy" in hdrs, str(hdrs))

        # ── 5.5) 请求体畸形：合法 JSON 但不是对象（必须回 400，不能断连）──
        # 旧实现：payload 是 str/list/None 时各 `_post_*` 在 `payload.get(...)`
        # 上抛 AttributeError，且 do_POST 没有顶层兜底 → socketserver 打完
        # traceback 就关连接，客户端只看到 RemoteDisconnected（无状态码），
        # 界面把它显示成"网络异常，无法连接网关"（与真实原因完全无关）。
        for raw, label in ((b"null", "null"), (b'"x"', "字符串"), (b"[]", "数组")):
            st, hdrs, b = _req(port, "/v1/chat", token="test-token-abc123",
                               method="POST", raw=raw)
            check("body=%s 回 400（不再断连）" % label, st == 400, "got %s" % st)
            obj = None
            try:
                obj = json.loads(b.decode("utf-8"))
            except Exception as e:
                obj = None
                check("body=%s 的 400 是合法 JSON" % label, False, "%r %r" % (e, b[:120]))
            if obj is not None:
                check("body=%s 的 400 带 error 文案" % label,
                      isinstance(obj, dict) and bool(obj.get("error")), str(obj)[:200])
            check("body=%s 不泄露 Python 异常原文" % label,
                  b"AttributeError" not in b and b"Traceback" not in b,
                  b[:200].decode("utf-8", "replace"))

        # ── 5.6) 查询串参数越界：400 通用文案（不再 500 + Python 异常原文）──
        # 旧实现 trace_stats/events_history 在 try 里直接 int()/SQL，超大值抛
        # "Python int too large to convert to SQLite INTEGER" / "date value out
        # of range"，except 把 str(e) 原样回 500 —— 等于把内部异常文本给客户端。
        bad_param_paths = (
            "/v1/stats?days=x",
            "/v1/stats?days=999999999999",
            "/v1/events/history?limit=9999999999999999999999",
            "/v1/events/history?limit=5000",
        )
        for path in bad_param_paths:
            st, _, b = _req(port, path, token="test-token-abc123")
            check("%s 回 400" % path, st == 400, "got %s" % st)
            raw = b.decode("utf-8", "replace")
            check("%s 不泄露 Python 异常原文" % path,
                  "invalid literal" not in raw and "int too large" not in raw
                  and "out of range" not in raw and "Traceback" not in raw,
                  raw[:200])
            try:
                obj = json.loads(raw)
            except Exception:
                obj = None
            check("%s 的 400 带通用文案" % path,
                  isinstance(obj, dict) and bool(obj.get("error")), raw[:200])
        # 旧行为保留：limit 非数字仍宽松回落默认 50（不因这次修复变成 400）
        st, _, _ = _req(port, "/v1/events/history?limit=abc",
                        token="test-token-abc123")
        check("limit 非数字仍宽松回落（200）", st == 200, "got %s" % st)
        st, _, _ = _req(port, "/v1/stats?days=1", token="test-token-abc123")
        check("days=1 正常 200", st == 200, "got %s" % st)

        # ── 6) 速率限制：连打 /v1/status 直到 429 ──
        got_429 = False
        for _ in range(320):   # 默认 300/min
            st, _, _ = _req(port, "/v1/status", token="test-token-abc123")
            if st == 429:
                got_429 = True
                break
        check("速率限制触发 429", got_429, "320 次内未触发")

        # ── 7) SSE 端点无令牌 401 ──
        st, _, _ = _req(port, "/v1/events/stream")
        check("SSE 无令牌 401", st == 401, "got %s" % st)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()

    print()
    if FAILS:
        print("[!!] 失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        sys.exit(1)
    print("全部通过：server 安全加固（D4.4 Python 端）")


if __name__ == "__main__":
    main()

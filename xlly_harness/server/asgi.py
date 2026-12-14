#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""可选 ASGI 传输层（starlette + uvicorn）—— 只换传输层，**不重写路由**。

## 为什么能这么薄

`server/app.py` 的 `Handler` 看起来和 socket 绑死（`do_GET` 里 161 条路由全在
一个 if 链里），但实际上它的 I/O 只落在四个属性上：

    self.headers        # 请求头（只读）
    self.rfile          # 请求体（只读）
    self.client_address # 客户端地址（鉴权/限流用）
    self.wfile          # 响应：write()/flush()
    self.send_response / self.send_header / self.end_headers

本模块把这几样换成内存对象，把 `Handler.do_GET/do_POST/do_OPTIONS` 原样跑在
线程里，输出收集成 ASGI 响应 —— 161 条路由、鉴权、限流、CORS、静态页一条都没复制。
好处是路由表永远只有一份：以后在 `server/app.py` 加端口，ASGI 模式自动跟着有。

## 流式（SSE）

`_sse_turn` / `_sse_generic` 是边算边 `wfile.write()` 的：不能等 handler 返回再
拼响应。这里给 streaming 模式一个线程安全队列，handler 每写一帧就 push 一帧，
ASGI 侧用 `StreamingResponse` 逐帧吐出去，帧内容原样透传（`event: X\\ndata: ...`）。
客户端断开时置 `client_gone`，handler 下一次 write 抛 `ConnectionResetError`，
它自己的 `except/finally` 会收尾退订 —— 不改路由代码。

## 已知边界（诚实清单，不是"能起就行"）

* 方法：支持 GET / POST / OPTIONS。HEAD 返回 501（标准库路径同样没有 do_HEAD）；
  WebSocket 不支持（本服务没有 WS 路由）。
* 请求头按名合并（重复头以 ", " 拼接）。原实现（http.client.HTTPMessage）会保留
  重复行；现有路由只读单值头，所以行为等价。
* Server/Date 响应头由 ASGI 服务器（uvicorn）自己发，值可能与标准库路径不同；
  其余响应头（Content-Type、CORS、安全头、限流头）与标准库路径逐字一致。
* SSE 客户端断开后，`/v1/events/stream` 的 handler 线程最多再等一个
  `q.get(timeout=20)` 才退出（该阻塞在路由代码里，不改路由就绕不开）；
  `_sse_turn` 是 0.1s tick，几乎立即退出。
* TLS（XLLY_TLS_CERT/XLLY_TLS_KEY）交给 uvicorn 的 ssl_certfile/ssl_keyfile，
  不再打印证书指纹（标准库路径有）。

## 依赖探测（只收紧不放松）

`missing_deps()` 的探测面只收「实测缺了就跑不起来」的包；后端那一项还要再过一层
**实测交叉校验**（`_actual_testclient_backend()`）：真的去 `import starlette.testclient`，
看导入后实际落在 `httpx2` 还是 `httpx`。按名探测与实测冲突时**以实测为准**，并单独
打印一条 `[i]` 诊断说明差异成因。`self_check()` 再兜底：清单为空且 starlette 在，
`from starlette.testclient import TestClient` 必须成功，否则显式失败（不是环境问题）。

`XLLY_NO_OPTIONAL=1` 是「强制模拟缺库」的验证开关，属故意的降级模拟，不参与实测
交叉校验（否则开关会失效，缺库分支无法验证）。

## 开关

* 环境变量 `XLLY_SERVER_ASGI=1`（注意是 XLLY，不是 XLY）；
* 或 `python run_server.py --asgi`。
两者都没有时走原来的标准库 `http.server`，行为零变化。

缺库（未装 starlette/uvicorn 或 `XLLY_NO_OPTIONAL=1`）时 `--asgi` 只打印一行
原因 + 回退提示，退出码 2，**不抛 traceback**。
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import sys
import threading

from .. import optional_deps
from ..i18n import t as _ti18n

#: 显式开关：置 1 即走 ASGI（与 run_server.py --asgi 等价）
ENV_SWITCH = "XLLY_SERVER_ASGI"

#: 运行时必需（缺任一 = ASGI 起不来）
RUNTIME_MODULES = ("starlette", "uvicorn")

#: starlette 的**隐式**硬依赖：`import starlette` 本身能成功，但
#: `starlette.testclient` / `starlette.requests` 顶层就 `import anyio`。
#: 实测（本机 winpython 注入 `ModuleNotFoundError` 阻断 anyio）：`available("starlette")`
#: 仍为 True，`from starlette.testclient import TestClient` 抛 ModuleNotFoundError ——
#: 只探 starlette 会再次出现「清单为空但跑不起来」，与 R13 同一缺陷类。
IMPLICIT_MODULES = ("anyio",)

#: `starlette.testclient` 的客户端后端。与 `starlette/testclient.py:26-39` 逐行对应：
#: `import httpx2 as httpx` 优先，缺它才退 `import httpx`（带 DeprecationWarning），
#: 两者都缺才抛 `RuntimeError: requires the httpx2 package`。
TESTCLIENT_BACKENDS = ("httpx2", "httpx")

#: 后端全缺时在缺失清单里的合称（人类可读；`pip install` 会展开成具体包名）
BACKEND_TOKEN = "httpx2|httpx"

#: 本模块探测的全部名字（`capabilities()["deps"]` 用；缺哪个就报哪个）
#: [2026-11-08 修·R13] 补 `httpx`；[2026-11-09 修·R13-2] 再补 `anyio` 与 `httpx2`，
#: 探测面按「实测会让 testclient 导入失败」取证，不凭印象加：
#: `python_multipart` 虽是 starlette 软依赖，但 `formparsers.py:27` 用
#: `ModuleNotFoundError` 兜底且本适配器不走表单解析，缺它实测 TestClient 仍可用，故**不探**。
DEP_MODULES = RUNTIME_MODULES + IMPLICIT_MODULES + TESTCLIENT_BACKENDS

#: 「按名探测 vs 实测导入」不一致的诊断留痕（去重、按发生顺序）
_DIAGS: list = []

#: 缺失清单里少数名字需要比 `optional_deps.explain()` 更贴切的解释
_MISSING_EXPLAIN = {
    BACKEND_TOKEN: "starlette.testclient 的 HTTP 客户端后端（httpx2 优先，httpx 兜底）",
    "anyio": "starlette 的异步运行时底座（testclient / requests 顶层硬依赖）",
}

#: SSE 端点清单（与 server/app.py 的实际路由保持一一对应）
SSE_GET_PATHS = ("/v1/events/stream", "/api/events")
SSE_GET_PREFIXES = ("/v1/chat/stream/",)
SSE_POST_PATHS = ("/v1/chat/stream",)

#: 等 SSE 响应头的上限；超时说明 handler 卡在发头之前，按 504 回，不挂死连接。
HEADER_TIMEOUT_S = 30.0

#: 响应里要丢掉的逐跳头（由 ASGI 服务器自己决定）
_HOP_BY_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade",
}


# ══════════════════════════════════════════════════════════════════════
# 开关 / 能力查询（无第三方依赖，缺库也能 import 本模块）
# ══════════════════════════════════════════════════════════════════════
def requested(argv=None) -> bool:
    """环境变量或命令行是否要求走 ASGI（不检查依赖是否可用）。"""
    env = (os.environ.get(ENV_SWITCH) or "").strip()
    if env not in ("", "0", "false", "False"):
        return True
    args = list(sys.argv[1:] if argv is None else argv)
    return "--asgi" in args


def _actual_testclient_backend():
    """**实测** `starlette.testclient` 真正用的是哪个后端（`None` = 本次不可实测）。

    返回 `(name, detail)`：

    * `(None, why)` —— 不实测：`XLLY_NO_OPTIONAL=1` 强制降级，或 starlette 本身
      不可用。此时沿用按名探测结论。**强制关库是「故意模拟缺库」，不是探测误差**，
      若让实测翻案，`XLLY_NO_OPTIONAL=1` 就不再能把有库机器当缺库机器验证，
      缺库分支（回退提示 / 退出码 2）直接失效 —— 所以这一路不参与交叉校验。
    * `("", why)` —— 实测导入失败（`why` 是异常原文）：按实测判「无后端」。
    * `("httpx2"/"httpx", why)` —— 实测导入成功，`why` 说明判据。

    `why` 只用 ASCII：它是给诊断拼句用的机器原因，中文话术在调用方 `_diag()` /
    `print()` 处拼（`server_i18n_guard_test` 把「return 出去的中文」算用户可见文案）。

    判据是「`from starlette.testclient import TestClient` 能不能导入、导入后
    `sys.modules` 里实际落的是哪个后端」，而不是「某个模块名看起来在不在」。
    """
    if optional_deps.disabled():
        return None, "forced-off via %s" % optional_deps.ENV_DISABLE
    if not optional_deps.available("starlette"):
        return None, "starlette not importable"
    import importlib
    import warnings

    with warnings.catch_warnings():
        # httpx 兜底路径会发 StarletteDeprecationWarning；探测不该污染启动输出
        warnings.simplefilter("ignore")
        try:
            importlib.import_module("starlette.testclient")
        except Exception as e:                                # noqa: BLE001
            return "", "starlette.testclient import failed: %s: %s" % (
                type(e).__name__, e)
    for name in TESTCLIENT_BACKENDS:
        # 注意 `sys.modules[name] is None` 表示「被拦截」，不是「已导入」
        if sys.modules.get(name) is not None:
            return name, "sys.modules backend=%s" % name
    return "", ("starlette.testclient imported, but none of %s is in sys.modules"
                % "/".join(TESTCLIENT_BACKENDS))


def _diag(msg: str) -> None:
    """记录并打印一条「探测 vs 实测」不一致诊断（同一条只打印一次）。"""
    if msg in _DIAGS:
        return
    _DIAGS.append(msg)
    try:
        print("[i] ASGI 后端探测交叉校验：%s" % msg, file=sys.stderr, flush=True)
    except Exception:                                        # noqa: BLE001
        pass


def diagnostics() -> list:
    """本进程内已记录的「探测 vs 实测」不一致诊断（去重、按发生顺序）。"""
    return list(_DIAGS)


def testclient_backend() -> str:
    """返回 `starlette.testclient` 实际可用的 HTTP 客户端后端名（都不可用返回 ""）。

    与 `starlette/testclient.py` 的 import 顺序一致：`httpx2` 优先，`httpx` 兜底。
    只认 `httpx` 会反向误报 —— 装了 `httpx2` 却卸了 `httpx` 的机器会被判成
    环境缺失（假 ENV-MISSING），有库分支白跳。

    [2026-11-09 修·交叉校验] 按名探测（`optional_deps.available`）只是**推测**；
    真正的判据是实测导入 `starlette.testclient`（见 `_actual_testclient_backend()`）。
    两者不一致时**以实测为准**，并单独输出一条诊断说明差异成因（例如「按名看
    httpx2 在，但 testclient 实际退回 httpx」或「httpx 可导入，但 testclient 因
    anyio 缺失抛 RuntimeError」）。不可实测（强制关库 / starlette 缺）时沿用推测。
    """
    probe = ""
    for name in TESTCLIENT_BACKENDS:
        if optional_deps.available(name):
            probe = name
            break
    actual, detail = _actual_testclient_backend()
    if actual is None:
        return probe
    if actual != probe:
        _diag("按名探测=%r，实测=%r；以实测为准。%s" % (probe, actual, detail))
    return actual


def missing_deps() -> list:
    """返回本机不可用的可选库名列表（空列表 = 可以起 ASGI）。

    探测面必须与真实依赖一致，且只收「实测缺了就跑不起来」的包：
    `starlette` / `uvicorn` 是运行时；`anyio` 是 starlette 的隐式硬依赖
    （`import starlette` 成功但 testclient 导入失败）；`httpx2|httpx` 是
    `starlette.testclient` 的客户端后端。少探一个就会出现「报缺依赖，但
    缺失清单是空的」这种自我矛盾提示（R13）。

    后端那一项由 `testclient_backend()` 给出，后者按「实测导入优先」交叉校验；
    本函数只负责把结论排版成名单，不另做第二次判断。
    """
    missing = [name for name in RUNTIME_MODULES + IMPLICIT_MODULES
               if not optional_deps.available(name)]
    if not testclient_backend():
        missing.append(BACKEND_TOKEN)
    return missing


def self_check():
    """自洽断言：`missing_deps()` 为空且 starlette 可用 ⇒ TestClient 必须可导入。

    返回 `(applicable, problems)`：

    * `applicable is False`：前置条件不成立（缺库态已由 `missing_deps()` 自己报），
      本检查不参与判定。这**不是 skip**：调用方仍须断言 `missing` 非空，说明
      「是因为缺 X 才不适用」，而不是含糊地略过。
    * `applicable is True` 且 `problems` 非空：探测面漏网。**不许**归因「环境问题」、
      不许抬阈值、不许改测试迁就 —— 必须显式失败并修探测面。

    [2026-11-09 修·交叉校验] 这是 R13 缺陷类的正面拦截：清单为空却跑不起来，
    以前只能在有库分支里以一个笼统的 `RuntimeError` 暴露；现在由本函数点名。
    """
    missing = missing_deps()
    if missing:
        return False, []
    if not optional_deps.available("starlette"):
        return False, []
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            from starlette.testclient import TestClient  # noqa: F401
        except Exception as e:                                # noqa: BLE001
            # ASCII 原因：中文话术统一在 main() 的 print 处拼（i18n 守卫口径）
            return True, ["testclient import failed while missing_deps()==[] and "
                          "starlette is importable: %s: %s"
                          % (type(e).__name__, e)]
    return True, []


def capabilities() -> dict:
    """能力声明（给 doctor / 测试 / 汇报用）：支持什么、不支持什么一目了然。"""
    return {
        "transport": "asgi",
        "server": "starlette + uvicorn",
        "routes": "复用 server/app.py 的 Handler 路由表（不复制）",
        "methods": ["GET", "POST", "OPTIONS"],
        "sse": {
            "GET": list(SSE_GET_PATHS) + [p + "<turn_id>" for p in SSE_GET_PREFIXES],
            "POST": list(SSE_POST_PATHS),
            "frame_format": "与标准库路径逐字一致（event:/data:/空行）",
        },
        "not_supported": {
            "HEAD": "501（标准库路径同样未实现 do_HEAD）",
            "websocket": "本服务无 WS 路由",
            "duplicate_headers": "按名合并，不保留重复行",
            "tls_fingerprint_print": "TLS 交给 uvicorn，不打印证书指纹",
        },
        "deps": {name: optional_deps.available(name) for name in DEP_MODULES},
    }


def _is_sse(method: str, path: str) -> bool:
    """这个请求是不是 SSE 流式端点（决定缓冲还是边写边发）。"""
    p = (path or "").split("?", 1)[0]
    m = (method or "").upper()
    if m == "GET":
        return p in SSE_GET_PATHS or any(p.startswith(x) for x in SSE_GET_PREFIXES)
    if m == "POST":
        return p in SSE_POST_PATHS
    return False


# ══════════════════════════════════════════════════════════════════════
# Handler 所需的替身对象
# ══════════════════════════════════════════════════════════════════════
class _NullConnection:
    """`_sse_generic` 的 finally 会调 connection.shutdown(SHUT_WR)；

    ASGI 下连接归服务器管，这里给个不响应的空实现即可。
    """

    def shutdown(self, *_a, **_k):
        return None

    def close(self):
        return None


class _Headers(dict):
    """大小写不敏感的请求头映射（只支持 .get / in / []，够路由用）。"""

    def __setitem__(self, key, value):
        super().__setitem__(str(key).lower(), value)

    def __getitem__(self, key):
        return super().__getitem__(str(key).lower())

    def get(self, key, default=None):
        return super().get(str(key).lower(), default)

    def __contains__(self, key):
        return super().__contains__(str(key).lower())


class _Sink:
    """`self.wfile` 的替身：把 Handler 的写操作收成响应数据。

    * buffered（默认）：攒进内存，handler 返回后一次性成 Response；
    * streaming（SSE）：入 asyncio.Queue，ASGI 侧边收边发。
    """

    def __init__(self, streaming=False, loop=None, aq=None):
        self.streaming = bool(streaming)
        self._loop = loop
        self._aq = aq
        self.status = None
        self.headers = []
        self.client_gone = threading.Event()
        self._body = []

    # ── Handler 输出面（send_response / send_header / end_headers / write）──
    def start(self, status, message=None):
        self.status = int(status)

    def header(self, keyword, value):
        self.headers.append((str(keyword), str(value)))

    def end_headers(self):
        if self.streaming:
            self._push(("start", self.status, list(self.headers)))

    def write(self, data):
        if isinstance(data, str):
            data = data.encode("utf-8")
        if self.client_gone.is_set():
            # SSE 客户端已断开：让路由代码里那些 except/finally 走收尾分支
            raise ConnectionResetError("ASGI client disconnected")
        if self.streaming:
            self._push(("chunk", bytes(data)))
        else:
            self._body.append(bytes(data))

    def flush(self):
        # 帧在 write 时已经 push；ASGI 侧不额外缓冲
        return None

    # ── 内部 ──
    def _push(self, item):
        try:
            self._loop.call_soon_threadsafe(self._aq.put_nowait, item)
        except RuntimeError:
            # 事件循环已关闭（进程收尾）：丢弃剩余帧，标记断开
            self.client_gone.set()

    def body(self) -> bytes:
        return b"".join(self._body)


def _make_handler_class():
    """构造不碰 socket 的 Handler 子类（继承路由，而不是复制路由）。"""
    from . import app as _app

    class _ASGIHandler(_app.Handler):
        """把 BaseHTTPRequestHandler 的 socket 初始化换成内存对象。"""

        def __init__(self, method, path, headers, body, client_address, sink):
            # 刻意不调 BaseHTTPRequestHandler.__init__：它会建 socket + handle()
            self.command = method
            self.path = path
            self.request_version = "HTTP/1.1"
            self.requestline = "%s %s HTTP/1.1" % (method, path)
            self.headers = headers
            self.rfile = io.BytesIO(body or b"")
            self.wfile = sink
            self.client_address = client_address
            self.connection = _NullConnection()
            self.close_connection = True
            self.server = None

        # ── 输出面全部转到 sink ──
        def log_request(self, *a, **k):
            return None

        def log_error(self, *a, **k):
            return None

        def send_response(self, code, message=None):
            self.wfile.start(code)

        def send_response_only(self, code, message=None):
            self.wfile.start(code)

        def send_header(self, keyword, value):
            self.wfile.header(keyword, value)

        def end_headers(self):
            self.wfile.end_headers()

    return _ASGIHandler


def _headers_from_scope(scope) -> _Headers:
    out = _Headers()
    for raw_k, raw_v in scope.get("headers") or []:
        try:
            k = raw_k.decode("latin-1")
            v = raw_v.decode("latin-1")
        except Exception:                                    # noqa: BLE001
            continue
        prev = out.get(k)
        out[k] = (prev + ", " + v) if prev else v
    return out


def _target(scope) -> str:
    """还原 Handler.self.path（含查询串，与原始 HTTP 请求行一致）。"""
    raw = scope.get("raw_path")
    if isinstance(raw, (bytes, bytearray)) and raw:
        target = bytes(raw).decode("latin-1")
    else:
        target = str(scope.get("path") or "/")
    if "?" in target:                       # raw_path 可能已带 query，去掉后统一拼
        target = target.split("?", 1)[0]
    qs = scope.get("query_string") or b""
    if qs:
        target += "?" + bytes(qs).decode("latin-1")
    return target


async def _read_body(receive, limit):
    """读完请求体；超过上限返回 (None, 字节数) 交给调用方回 413。"""
    chunks = []
    total = 0
    while True:
        msg = await receive()
        if msg.get("type") == "http.disconnect":
            return b"", total
        body = msg.get("body") or b""
        total += len(body)
        if total > limit:
            return None, total
        chunks.append(body)
        if not msg.get("more_body"):
            break
    return b"".join(chunks), total


def _dispatch(handler_cls, method, path, headers, body, client_address, sink):
    """在独立线程里跑现有路由（do_GET/do_POST/do_OPTIONS）。"""
    h = handler_cls(method, path, headers, body, client_address, sink)
    try:
        if method == "GET":
            h.do_GET()
        elif method == "POST":
            h.do_POST()
        elif method == "OPTIONS":
            h.do_OPTIONS()
        elif method == "HEAD":
            h._send(501, "text/plain; charset=utf-8",
                    b"ASGI adapter does not implement HEAD")
        else:
            h._send(405, "text/plain; charset=utf-8", b"method not allowed")
    except Exception as e:                                   # noqa: BLE001
        # [2026-11-11 修·500 泄露] 原来回 _ti18n("asgi.handler.error", err=e)，
        # 等于把 Python 异常原文（含文件路径等内部细节）直接写进 HTTP 响应。
        # 现在堆栈只进服务端 stderr，客户端拿通用文案。
        try:
            import traceback as _tb
            _tb.print_exc(file=sys.stderr)
        except Exception:                                    # noqa: BLE001
            pass
        try:
            from ..quiet import note as _qnote
            _qnote(e, "server/asgi:dispatch")
        except Exception:                                    # noqa: BLE001
            pass
        if sink.status is None:
            sink.start(500)
            sink.header("Content-Type", "application/json; charset=utf-8")
            sink.end_headers()
            try:
                sink.write(json.dumps(
                    {"error": _ti18n("server.error.internal")},
                    ensure_ascii=False).encode("utf-8"))
            except Exception:                                # noqa: BLE001
                pass
    finally:
        if sink.streaming:
            try:
                sink._push(("done",))
            except Exception:                                # noqa: BLE001
                pass


def _clean_headers(headers):
    """逐跳头由 ASGI 服务器重发；Content-Length 交给 Response/StreamingResponse 重算。

    标准库 `_send` 会自己写 Content-Length；ASGI 下由响应对象决定（否则 204 或空
    body 时长度会和状态行打架），所以这里一律丢掉。
    """
    out = {}
    for k, v in headers:
        lk = k.lower()
        if lk in _HOP_BY_HOP:
            continue
        if lk == "content-length":
            continue
        out[k] = v
    return out


class _Adapter:
    """纯 ASGI 应用：把 scope 变成 Handler 的一次调用。"""

    def __init__(self):
        from . import app as _app
        self._app = _app
        self._handler_cls = _make_handler_class()

    async def __call__(self, scope, receive, send):
        stype = scope.get("type")
        if stype == "lifespan":
            while True:
                msg = await receive()
                if msg.get("type") == "lifespan.startup":
                    await send({"type": "lifespan.startup.complete"})
                elif msg.get("type") == "lifespan.shutdown":
                    await send({"type": "lifespan.shutdown.complete"})
                    return
        elif stype == "websocket":
            # 本服务没有 WS 路由；明确拒绝，不静默挂起
            await send({"type": "websocket.close", "code": 1003})
            return
        elif stype != "http":
            return

        from starlette.responses import Response, StreamingResponse

        method = str(scope.get("method") or "GET").upper()
        path = _target(scope)
        headers = _headers_from_scope(scope)
        client = scope.get("client") or ("", 0)
        body, total = await _read_body(receive, self._app.MAX_BODY_BYTES)
        if body is None:
            mb = self._app.MAX_BODY_BYTES // (1024 * 1024)
            resp = Response(
                json.dumps({"error": _ti18n("api.body.too_large",
                                            size=total, mb=mb),
                            "hint": _ti18n("api.body.too_large_hint")},
                           ensure_ascii=False),
                status_code=413,
                media_type="application/json; charset=utf-8")
            await resp(scope, receive, send)
            return

        if _is_sse(method, path):
            await self._handle_stream(scope, receive, send, Response,
                                      StreamingResponse, method, path,
                                      headers, body, client)
        else:
            await self._handle_buffered(scope, receive, send, Response,
                                        method, path, headers, body, client)

    async def _handle_buffered(self, scope, receive, send, Response,
                               method, path, headers, body, client):
        sink = _Sink()
        await asyncio.to_thread(_dispatch, self._handler_cls, method, path,
                                headers, body, client, sink)
        status = sink.status or 500
        content = sink.body()
        if status in (204, 304):
            content = b""
        resp = Response(content=content, status_code=status,
                        headers=_clean_headers(sink.headers))
        await resp(scope, receive, send)

    async def _handle_stream(self, scope, receive, send, Response,
                             StreamingResponse, method, path, headers, body,
                             client):
        loop = asyncio.get_running_loop()
        aq = asyncio.Queue()
        sink = _Sink(streaming=True, loop=loop, aq=aq)
        threading.Thread(
            target=_dispatch,
            args=(self._handler_cls, method, path, headers, body, client, sink),
            name="xlly-asgi-sse", daemon=True,
        ).start()

        try:
            first = await asyncio.wait_for(aq.get(), HEADER_TIMEOUT_S)
        except asyncio.TimeoutError:
            sink.client_gone.set()
            resp = Response(
                json.dumps({"error": _ti18n("asgi.sse.not_ready",
                                            secs=int(HEADER_TIMEOUT_S))},
                           ensure_ascii=False),
                status_code=504,
                media_type="application/json; charset=utf-8")
            await resp(scope, receive, send)
            return
        if first[0] != "start":
            # handler 在发头之前就结束了（异常/无响应）
            sink.client_gone.set()
            status = sink.status or 500
            content = sink.body() or json.dumps(
                {"error": _ti18n("asgi.sse.ended")},
                ensure_ascii=False).encode("utf-8")
            resp = Response(content=content, status_code=status,
                            headers=_clean_headers(sink.headers))
            await resp(scope, receive, send)
            return

        status, out_headers = first[1], first[2]

        async def gen():
            try:
                while True:
                    item = await aq.get()
                    if item[0] == "chunk":
                        if item[1]:
                            yield item[1]
                    else:
                        return
            finally:
                sink.client_gone.set()

        resp = StreamingResponse(gen(), status_code=status,
                                 headers=_clean_headers(out_headers))
        await resp(scope, receive, send)


def build_app():
    """构造 ASGI 应用（starlette 为可选依赖，只在函数体内 import）。"""
    optional_deps.require("starlette", purpose="可选 ASGI 传输层")
    from starlette.applications import Starlette
    from starlette.routing import Mount

    adapter = _Adapter()
    # Mount 透传 scope，等价于"所有路径都进 Handler"
    return Starlette(routes=[Mount("/", app=adapter)])


# ══════════════════════════════════════════════════════════════════════
# 启动入口（run_server.py --asgi）
# ══════════════════════════════════════════════════════════════════════
def _print_missing_deps(missing):
    """缺库：逐个点名 + 一句话原因 + 回退提示，绝不 traceback。

    [2026-11-08 修·R13] 安装指引按**实际缺的包**生成，不再写死
    `starlette uvicorn` —— 写死会把 `httpx` 这类后来补进探测面的包漏在提示外，
    用户照着装完仍然缺库。
    [2026-11-09 修·R13-2] 合称 token（`httpx2|httpx`）不能直接进 pip 命令行，
    这里展开成首选后端；解释文本优先用手写的精确文案。
    """
    detail = "、".join(missing)
    if optional_deps.disabled():
        why = "（当前 %s=1，可选库被强制视为不可用）" % optional_deps.ENV_DISABLE
    else:
        why = ""
    print("[!!] --asgi 缺少可选依赖：%s%s。" % (detail, why),
          file=sys.stderr, flush=True)
    for name in missing:
        print("     · %s" % _MISSING_EXPLAIN.get(name, optional_deps.explain(name)),
              file=sys.stderr, flush=True)
    print("     回退：去掉 --asgi、且不设 %s=1，即走标准库 http.server"
          "（默认路径，行为与原来一致）。" % ENV_SWITCH,
          file=sys.stderr, flush=True)
    install = []
    for name in missing:
        install.extend(TESTCLIENT_BACKENDS[:1] if name == BACKEND_TOKEN else [name])
    print("     安装：python -m pip install %s" % " ".join(install),
          file=sys.stderr, flush=True)
    if BACKEND_TOKEN in missing:
        print("     注：%s 也可换成 %s（starlette 把它标记为弃用路径，但可用）。"
              % (TESTCLIENT_BACKENDS[0], TESTCLIENT_BACKENDS[1]),
              file=sys.stderr, flush=True)


def main(argv=None):
    """`run_server.py --asgi` 的真实入口（无 traceback 失败）。"""
    argv = list(sys.argv[1:] if argv is None else argv)
    argv = [a for a in argv if a != "--asgi"]

    missing = missing_deps()
    if missing:
        _print_missing_deps(missing)
        return 2

    # [2026-11-09 修·交叉校验] 名单为空就代表「能起」，必须当场用实测兑现；
    # 兑现不了就是探测面漏了依赖，显式失败，不退回「环境问题」。
    _, _problems = self_check()
    if _problems:
        for _p in _problems:
            print("[!!] 探测自洽性失败：%s" % _p, file=sys.stderr, flush=True)
        print("     这不是环境问题：缺失清单已为空，说明探测面漏了依赖；"
              "请修 server/asgi.py 的探测面，不要抬阈值或改测试。",
              file=sys.stderr, flush=True)
        return 2

    from ..utils.os_compat import parse_port
    from . import app as _app

    port, perr = parse_port(os.environ.get("XLLY_PORT") or 8765)
    if perr:
        print("[!!] 环境变量 XLLY_PORT %s" % perr, file=sys.stderr, flush=True)
        print("     修法：改成 1-65535 的整数，例如 XLLY_PORT=8765；"
              "或删掉该变量用默认 8765", file=sys.stderr, flush=True)
        return 2
    host = os.environ.get("XLLY_HOST") or "127.0.0.1"
    for i, a in enumerate(argv):
        if a == "--port" and i + 1 < len(argv):
            port, perr = parse_port(argv[i + 1])
            if perr:
                print("[!!] 参数 --port %s" % perr, file=sys.stderr, flush=True)
                return 2
        if a == "--host" and i + 1 < len(argv):
            host = argv[i + 1]

    # 与 app.main 完全一致的外绑闸门：对外监听必须先有 token
    if host not in ("127.0.0.1", "localhost", "::1"):
        if not _app._server_token():
            print("[!!] 拒绝启动：监听 %s 会把 HTTP 接口（含 /v1/tools/call）"
                  "暴露给本机之外，但 [server].token 未配置。" % host,
                  file=sys.stderr, flush=True)
            print("     二选一：① 改回 --host 127.0.0.1；"
                  "② 先写 [server] token = \"<随机串>\" 到配置再启动。",
                  file=sys.stderr, flush=True)
            return 2

    try:
        from .. import config as _cfg
        _rr = _cfg.root_report()
        print("[数据根] %s（来源 %s）" % (_rr["root"], _rr["origin"]),
              file=sys.stderr, flush=True)
        if _rr.get("divergence"):
            print("[!!] %s" % _rr["divergence"], file=sys.stderr, flush=True)
    except Exception:                                        # noqa: BLE001
        pass

    return serve(host, port)


def serve(host="127.0.0.1", port=8765):
    """起 uvicorn 跑 ASGI 应用；bootstrap/看门狗/关停收尾与标准库路径同源。"""
    from . import app as _app

    print("XLLY Server 启动中…（ASGI 传输层：starlette + uvicorn）")
    _app._start_parent_watchdog()
    _pw = _app._ensure_persistent_cwd()
    if _pw:
        print("[工作目录] 一次性目录 -> %s（相对路径产物会落在这里，重启不丢）" % _pw)
    try:
        from ..state import STATE as _st
        _st["_server_port"] = port
        _st["_server_host"] = host
        _st["_server_transport"] = "asgi"
    except Exception:                                        # noqa: BLE001
        pass
    _app._bootstrap()
    print()
    print("✓ 服务已就绪（ASGI）")
    print("  TUI: http://%s:%s/" % (host, port))
    print("  Web: http://%s:%s/  (浏览器)" % (host, port))
    print("  Ctrl+C 停止")
    print()

    import uvicorn

    app = build_app()
    kw = {"host": host, "port": port, "log_level": "warning"}
    cert = (os.environ.get("XLLY_TLS_CERT") or "").strip()
    key = (os.environ.get("XLLY_TLS_KEY") or "").strip()
    if cert and key:
        kw["ssl_certfile"] = cert
        kw["ssl_keyfile"] = key
        print("✓ TLS 已启用（%s；ASGI 路径不打印证书指纹）" % cert)

    rc = 0
    try:
        uvicorn.run(app, **kw)
    except KeyboardInterrupt:
        print("\n停止中…")
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else 1
        if code:
            rc = code
            print("[错误] ASGI 服务未能启动（端口 %s 被占用？见上方 uvicorn 日志）。"
                  % port, file=sys.stderr, flush=True)
            print("       回退：去掉 --asgi 走标准库路径；或换 --port。",
                  file=sys.stderr, flush=True)
    finally:
        # 复用标准库 serve() 的完整收尾：停回合/worker，并关闭通用 SQLite、
        # events.db、history_db、user_model 与 superagent 宿主。只停前两项会
        # 漏掉独立连接，导致 WAL 无法 checkpoint、Windows 句柄继续被占用。
        try:
            _app._serve_shutdown()
        except Exception:                                    # noqa: BLE001
            pass
    return rc


__all__ = [
    "ENV_SWITCH", "DEP_MODULES", "RUNTIME_MODULES", "IMPLICIT_MODULES",
    "TESTCLIENT_BACKENDS", "BACKEND_TOKEN",
    "requested", "testclient_backend", "missing_deps", "self_check",
    "diagnostics", "capabilities", "build_app", "main", "serve",
]

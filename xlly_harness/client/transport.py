"""统一 HTTP/SSE 传输层：httpx 优先，标准库 urllib 回退。

## 为什么有这个模块

`client/api.py` 原来把「发请求 / 解析 JSON / 重试 / 错误翻译 / SSE 行解析」
全塞在 `XllyClient._req` 里，而 httpx（更好的超时、代理、连接池、流式语义）
是可选依赖 —— 缺库必须还能跑。所以把**传输能力**单独收口到本模块：

* `httpx` 在：走 httpx（`optional_deps.available("httpx")`）；
* `httpx` 不在：走标准库 urllib 封装，**行为与旧 `_req` 一致**。

零第三方运行时依赖的纪律见 `xlly_harness/optional_deps.py`：httpx 只在
**函数体内** import，绝不出现在模块顶层（否则缺库机器整个包 import 就崩）。

## 对外契约（`api.py` 依赖，别随手改）

1. `post_json()` / `get_json()` 返回**已解析的 dict**；HTTP 4xx/5xx **不抛异常**，
   而是回退成 `{"error": ...}`（可能是服务端 JSON 体，也可能是 `{"error": "HTTP 404"}`）。
   这是历史契约：TUI/CLI 都靠 `r.get("error")` 判断失败，不许改成抛异常。
2. 网络错误（连接被拒 / 超时 / 断流）返回
   `{"error": "网络错误：…", "transient": True}`；其中「后端未就绪」「响应超时」
   的文案在 `friendly_net_error()` 里，上层按前缀识别，改文案等于改协议。
3. 重试只对**可安全重放**的请求发生：
   * 幂等方法（GET/HEAD/OPTIONS）可以重试；
   * 非幂等请求（POST）只有在「请求确定没发出去」（连接被拒 / DNS 失败 /
     连接超时）或调用方**显式**给了 `retries` / `retry_delay` / `wait_seconds`
     时才重试 —— 避免超时后重放把一条 chat 变成两条回合。
   * 退避序列默认 `BACKOFF_SEQ`（0.5/1/2/4/8/16/30…），也可由调用方给
     `retries + retry_delay` 用固定间隔（`api.py` 的旧语义）。
4. 代理：**回环地址强制直连**（见 `api.py` 顶部 2026-10-02 事故注释：Windows
   注册表代理会把 127.0.0.1 塞进隧道导致 TUI「发消息后无响应」）；只有非回环
   地址才读 `HTTP(S)_PROXY` / `ALL_PROXY` 并遵守 `NO_PROXY`。可用 `proxy=`
   参数显式覆盖（`""` = 强制直连）。
5. `stream_sse()` 解析的帧格式与 `server/routes_chat.py:_sse_frame()` 完全一致：

       event: delta\n
       data: {"text": "..."}\n
       \n

   即「`event:`/`data:` 字段 + 空行分帧」，支持注释行 `: ping`（心跳，不产出）、
   多行 `data:`（以 `\\n` 拼回）、CRLF、`data:` 后无空格、UTF-8 中文。

## 测试

`tests/client_transport_test.py`（本地 `http.server` 桩）：
`python tests/client_transport_test.py` 与
`XLLY_NO_OPTIONAL=1 python tests/client_transport_test.py` 两条路径都要通过。
"""
from __future__ import annotations

import http.client
import json
import os
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Iterator

from ..optional_deps import available

__all__ = [
    "BACKOFF_SEQ",
    "DEFAULT_TIMEOUT",
    "Response",
    "TransportError",
    "TransportHTTPError",
    "TransportTimeout",
    "available_backend",
    "backend",
    "fetch",
    "friendly_net_error",
    "get_json",
    "is_transient",
    "parse_sse_lines",
    "post_json",
    "probe",
    "proxy_for",
    "request_json",
    "stream_sse",
]

#: 默认单请求超时（秒）。与旧 `XllyClient._req` 的默认值一致。
DEFAULT_TIMEOUT = 30.0

#: 后端重启空窗的重连退避序列：0.5/1/2/4/8/16/30…，封顶 30。
#: 旧实现里叫 `_BACKOFF`，这里收口成唯一事实源。
BACKOFF_SEQ = (0.5, 1.0, 2.0, 4.0, 8.0, 16.0, 30.0, 30.0, 30.0)

#: 幂等方法：失败后可以安全重放。
IDEMPOTENT_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})

#: JSON 解析失败/未解析的哨兵（区分「JSON null」与「不是 JSON」）。
_MISSING = object()


# ─────────────────────────────────────────────────────────────
# 后端选择
# ─────────────────────────────────────────────────────────────

def available_backend() -> bool:
    """httpx 此刻是否可用（受 `XLLY_NO_OPTIONAL=1` 强制关闭影响）。"""
    return bool(available("httpx"))


def backend() -> str:
    """当前真实使用的传输后端：`"httpx"` 或 `"urllib"`。"""
    return "httpx" if available_backend() else "urllib"


# ─────────────────────────────────────────────────────────────
# 错误类型与翻译（文案是上层契约，别改）
# ─────────────────────────────────────────────────────────────

class TransportError(OSError):
    """传输层失败（连接/超时/断流），携带「是否瞬态」「请求是否已发出」。"""

    def __init__(self, reason: Any, *, transient: bool | None = None,
                 sent: bool = True, backend_name: str = "") -> None:
        self.reason = reason
        self.transient = _looks_transient(reason) if transient is None else bool(transient)
        self.sent = bool(sent)
        self.backend_name = backend_name
        super().__init__(str(reason))


class TransportTimeout(TransportError):
    """读/写/连接超时（便于调用方区分于「连接被拒」）。"""

    def __init__(self, reason: Any = None, *, sent: bool = True,
                 backend_name: str = "") -> None:
        super().__init__(reason or TimeoutError("timed out"),
                         transient=True, sent=sent, backend_name=backend_name)


class TransportHTTPError(TransportError):
    """流式请求收到 4xx/5xx：状态码与响应体一并带走。"""

    def __init__(self, status: int, text: str = "", backend_name: str = "") -> None:
        self.status = int(status)
        self.text = text
        super().__init__("HTTP %d: %s" % (self.status, text[:200]),
                         transient=False, sent=True, backend_name=backend_name)


def _looks_transient(e: Any) -> bool:
    """连接被拒/超时/中断属于瞬态错误，通常是后端重启的空窗，值得重试。

    [2026-09-28] 原实现（`client/api.py`）文案与判定保持不变，这里只做搬家；
    上层（TUI/CLI）可能按 `transient` 字段做提示，不要收窄。
    """
    reason = getattr(e, "reason", e)
    if isinstance(reason, (ConnectionRefusedError, ConnectionResetError,
                           TimeoutError, socket.timeout)):
        return True
    text = str(reason).lower()
    return ("refused" in text or "timed out" in text
            or "reset" in text or "unreachable" in text)


def is_transient(e: Any) -> bool:
    """该异常是否瞬态（TransportError 直接读标记，其余按旧关键字判定）。"""
    if isinstance(e, TransportError):
        return e.transient
    return _looks_transient(e)


def friendly_net_error(e: Any) -> str:
    """把底层 socket 报错翻译成人话，保留「网络错误」前缀以兼容上层判定。"""
    if isinstance(e, TransportError):
        e = e.reason
    reason = getattr(e, "reason", e)
    text = str(reason).lower()
    if isinstance(reason, ConnectionRefusedError) or "refused" in text:
        return "网络错误：后端未就绪（连接被拒），请稍候重试"
    if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in text:
        return "网络错误：后端响应超时，请稍候重试"
    return f"网络错误：{reason}"


def _sent_reason(e: Exception) -> Any:
    """取 urllib 异常的底层原因（URLError.reason 才是有用信息）。"""
    return getattr(e, "reason", e)


#: 「连接被拒」在跨平台异常链里的可识别特征（WinError 10061 / 英文 refused /
#: 中文「积极拒绝」），httpx 会把真正的 ConnectionRefusedError 包进 cause 链。
_REFUSED_MARKERS = ("refused", "10061", "积极拒绝", "拒绝连接")


def _chain(e: BaseException, limit: int = 6) -> list:
    """沿 `__cause__` / `__context__` 展开异常链（httpx 的根因常在两三层下）。"""
    out = []
    cur = e.__cause__ or e.__context__
    while cur is not None and len(out) < limit:
        out.append(cur)
        cur = cur.__cause__ or cur.__context__
    return out


def _looks_refused(e: BaseException) -> bool:
    """这次失败是不是「连接被拒」（请求确定没发出去）。"""
    for node in [e] + _chain(e):
        if isinstance(node, ConnectionRefusedError):
            return True
        if getattr(node, "winerror", None) == 10061:
            return True
    text = str(e).lower()
    return any(m in text for m in _REFUSED_MARKERS)


def _req_was_sent(e: Exception) -> bool:
    """urllib 异常里「请求是否已发出」：连接/解析失败 = 没发出去。"""
    reason = _sent_reason(e)
    text = str(reason).lower()
    if isinstance(reason, (ConnectionRefusedError, socket.gaierror)):
        return False
    if getattr(reason, "winerror", None) == 10061:
        return False
    for kw in ("refused", "name or service", "getaddrinfo", "10061",
               "temporary failure in name resolution", "nodename nor servname",
               "积极拒绝"):
        if kw in text:
            return False
    return True



# ─────────────────────────────────────────────────────────────
# 代理（回环强制直连）
# ─────────────────────────────────────────────────────────────

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "localhost."})


def _is_loopback_host(host: str) -> bool:
    h = (host or "").strip().lower()
    if h in _LOOPBACK_HOSTS:
        return True
    return h.startswith("127.")


def _no_proxy(host: str) -> bool:
    """自己解析 NO_PROXY：不碰系统注册表代理（Windows 上那是个坑）。"""
    spec = (os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or "")
    h = (host or "").strip().lower()
    for item in spec.split(","):
        item = item.strip().lower().lstrip(".")
        if not item:
            continue
        if item == "*":
            return True
        if h == item or h.endswith("." + item):
            return True
    return False


def proxy_for(url: str, explicit: str | None = None) -> str | None:
    """该 URL 应该用哪个代理。

    * `explicit is None`：回环直连；非回环读环境变量（HTTP(S)_PROXY/ALL_PROXY）；
    * `explicit == ""`：强制直连；
    * 其它：原样使用（`NO_PROXY` 仍对显式值生效会反而奇怪，故显式值优先）。
    """
    if explicit is not None:
        return explicit.strip() or None
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception:                                          # noqa: BLE001
        return None
    host = (parsed.hostname or "").lower()
    # 回环永远直连 —— 这是 2026-10-02 TUI「发消息后无响应」事故的根因修复。
    if _is_loopback_host(host):
        return None
    if not host:
        return None
    if _no_proxy(host):
        return None
    scheme = (parsed.scheme or "http").lower()
    names = (("HTTPS_PROXY", "https_proxy") if scheme == "https"
             else ("HTTP_PROXY", "http_proxy"))
    for name in names + ("ALL_PROXY", "all_proxy"):
        val = (os.environ.get(name) or "").strip()
        if val:
            return val
    return None


# ─────────────────────────────────────────────────────────────
# 单次请求（不重试）
# ─────────────────────────────────────────────────────────────

@dataclass
class Response:
    """一次 HTTP 响应（含任意状态码）。

    * `status`：HTTP 状态码；
    * `data`：按旧 `_req` 规则归一化后的 dict（非 JSON / 非对象会被包成 `{"raw": ...}`）；
    * `text`：原始响应文本；
    * `raw_json`：JSON 解析结果；不是 JSON 时为 `_MISSING`（供错误体还原）。
    """
    status: int
    data: dict = field(default_factory=dict)
    text: str = ""
    headers: dict = field(default_factory=dict)
    raw_json: Any = _MISSING


def _parse_body(raw: bytes, headers: dict | None = None) -> tuple[str, Any, dict]:
    """把响应体解码 + 解析成 (text, raw_json, 归一化 dict)。规则同旧 `_req`。"""
    text = raw.decode("utf-8", errors="replace")
    try:
        value = json.loads(text)
    except Exception:                                          # noqa: BLE001
        return text, _MISSING, {"raw": text}
    if isinstance(value, dict):
        return text, value, value
    return text, value, {"raw": value}


def _make_response(status: int, raw: bytes, headers: dict | None = None) -> Response:
    text, value, data = _parse_body(raw)
    return Response(status=int(status), data=data, text=text,
                    headers=headers or {}, raw_json=value)


def _http_error_result(resp: Response) -> dict:
    """把 4xx/5xx 响应还原成旧 `_req` 的返回结构。

    旧实现走 `urllib.error.HTTPError` 分支：
      * body 是 JSON 对象 → 原样返回该 dict；
      * body 是其它 JSON → `{"error": "HTTP <code>", "raw": <值>}`；
      * body 不是 JSON → `{"error": "HTTP <code>"}`。
    """
    if isinstance(resp.raw_json, dict):
        return resp.raw_json
    if resp.raw_json is not _MISSING:
        return {"error": "HTTP %d" % resp.status, "raw": resp.raw_json}
    return {"error": "HTTP %d" % resp.status}


def _httpx_client(timeout: float, proxy: str | None, insecure_tls: bool):
    """建一个短命 httpx.Client（第三方只能在函数体内 import）。"""
    import httpx  # noqa: F401  ← 函数内 import 是硬约束

    kw = dict(timeout=timeout, follow_redirects=True, trust_env=False)
    if insecure_tls:
        # 只给同机回环自调用（自签证书没有可信 CA，校验无意义）。
        kw["verify"] = False
    if proxy:
        try:
            return httpx.Client(proxy=proxy, **kw)
        except TypeError:                                  # pragma: no cover
            # httpx < 0.26 用的是 proxies=
            return httpx.Client(proxies=proxy, **kw)
    return httpx.Client(**kw)


def _urllib_opener(proxy: str | None, insecure_tls: bool):
    """按需构造 opener：代理为空表 = 强制直连；insecure_tls 用不校验证书上下文。"""
    handlers = []
    if proxy:
        parsed = urllib.parse.urlparse(proxy)
        scheme = parsed.scheme or "http"
        handlers.append(urllib.request.ProxyHandler({scheme: proxy}))
    else:
        handlers.append(urllib.request.ProxyHandler({}))
    if insecure_tls:
        try:
            handlers.append(urllib.request.HTTPSHandler(
                context=ssl._create_unverified_context()))
        except Exception:                                  # pragma: no cover
            pass
    return urllib.request.build_opener(*handlers)


def _chain_has(e: BaseException, types: tuple) -> bool:
    """异常链里是否出现某类根因。"""
    return any(isinstance(node, types) for node in _chain(e))


def _httpx_error(e: Exception) -> TransportError:
    """把 httpx 异常翻译成 TransportError（原因/瞬态/是否已发出）。"""
    import httpx
    if isinstance(e, (httpx.ConnectTimeout, httpx.PoolTimeout, httpx.ProxyError)):
        return TransportTimeout(TimeoutError(str(e) or "timed out"),
                                sent=False, backend_name="httpx")
    if isinstance(e, (httpx.ReadTimeout, httpx.WriteTimeout)):
        return TransportTimeout(TimeoutError(str(e) or "timed out"),
                                sent=True, backend_name="httpx")
    if isinstance(e, httpx.ConnectError):
        # 连接失败 = 请求没发出去；若是「连接被拒」，把根因还原成
        # ConnectionRefusedError，让 friendly_net_error() 与 urllib 后端
        # 给出**同一句**人话（两种模式行为一致是本层硬要求）。
        if _looks_refused(e):
            return TransportError(ConnectionRefusedError(str(e)),
                                  transient=True, sent=False,
                                  backend_name="httpx")
        text = str(e).lower()
        # 证书校验失败 / DNS 解析失败与 urllib 保持一致：非瞬态，立刻报错，
        # 不把 10 秒退避预算浪费在重试上。
        if (_chain_has(e, (ssl.SSLError,)) or "certificate verify failed" in text):
            return TransportError(_sent_reason(e), transient=False, sent=False,
                                  backend_name="httpx")
        if (_chain_has(e, (socket.gaierror,))
                or "getaddrinfo" in text or "name or service" in text):
            return TransportError(_sent_reason(e), transient=False, sent=False,
                                  backend_name="httpx")
        return TransportError(_sent_reason(e), transient=True, sent=False,
                              backend_name="httpx")
    if isinstance(e, (httpx.RemoteProtocolError, httpx.ReadError,
                      httpx.WriteError, httpx.DecodingError)):
        return TransportError(e, transient=True, sent=True,
                              backend_name="httpx")
    # 其它 httpx 异常（不支持协议、重定向过多等）不是瞬态网络故障。
    return TransportError(e, transient=False, sent=True, backend_name="httpx")


def _urllib_error(e: Exception) -> TransportError:
    reason = _sent_reason(e)
    if isinstance(reason, (TimeoutError, socket.timeout)):
        return TransportTimeout(reason, sent=_req_was_sent(e),
                                backend_name="urllib")
    return TransportError(reason, transient=_looks_transient(e),
                          sent=_req_was_sent(e), backend_name="urllib")


def fetch(method: str, url: str, payload: Any = None, *,
          headers: dict | None = None, timeout: float = DEFAULT_TIMEOUT,
          insecure_tls: bool = False, proxy: str | None = None) -> Response:
    """发一次 HTTP 请求（**不重试**），返回 Response；网络故障抛 TransportError。

    `payload is not None` 时按 JSON 编码发送（UTF-8，ensure_ascii=False）。
    """
    method = (method or "GET").upper()
    hdrs = {"Accept": "application/json"}
    body: bytes | None = None
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)
    effective_proxy = proxy_for(url, proxy)
    timeout = float(timeout or DEFAULT_TIMEOUT)

    if available_backend():
        try:
            client = _httpx_client(timeout, effective_proxy, insecure_tls)
            try:
                r = client.request(method, url, content=body, headers=hdrs)
                raw = r.read()
                return _make_response(r.status_code, raw, dict(r.headers))
            finally:
                client.close()
        except Exception as e:                             # noqa: BLE001
            import httpx
            if isinstance(e, httpx.HTTPError):
                raise _httpx_error(e) from e
            raise

    req = urllib.request.Request(url, data=body, headers=hdrs, method=method)
    opener = _urllib_opener(effective_proxy, insecure_tls)
    try:
        with opener.open(req, timeout=timeout) as r:
            raw = r.read()
            status = getattr(r, "status", None) or getattr(r, "code", 200)
            return _make_response(status, raw, dict(r.headers or {}))
    except urllib.error.HTTPError as e:
        # 服务在场但拒绝：仍然算「有响应」，由调用方决定要不要当错误返回。
        try:
            raw = e.read()
        except Exception:                                  # noqa: BLE001
            raw = b""
        return _make_response(e.code, raw, dict(getattr(e, "headers", {}) or {}))
    except (OSError, http.client.HTTPException) as e:
        raise _urllib_error(e) from e


def probe(url: str, *, timeout: float = 3.0, insecure_tls: bool = False,
          proxy: str | None = None) -> Response:
    """单次快速探测（`wait_ready` 用）：返回状态码，不重试、不吞网络错误。"""
    return fetch("GET", url, headers={"Accept": "application/json"},
                 timeout=timeout, insecure_tls=insecure_tls, proxy=proxy)


# ─────────────────────────────────────────────────────────────
# 带重试的 JSON 请求（api.py 的主入口）
# ─────────────────────────────────────────────────────────────

def _retry_plan(retries: int | None, retry_delay: float | None,
                wait_seconds: float | None):
    """还原旧 `_req` 的两套重试预算语义。

    * 给了 `retries`/`retry_delay` → 固定间隔重试 N 次，不看总预算；
    * 只给 `wait_seconds`（或什么都不给）→ 按 `BACKOFF_SEQ` 指数退避，
      总等待不超过 `wait_seconds`（默认 10 秒）。
    """
    if retries is not None or retry_delay is not None:
        n = retries if retries is not None else 3
        return None, tuple([retry_delay if retry_delay is not None else 0.6] * int(n))
    return float(wait_seconds if wait_seconds is not None else 10.0), BACKOFF_SEQ


def _may_retry(err: TransportError, method: str, explicit: bool) -> bool:
    """重试门槛：幂等方法随便重试；非幂等只在「没发出去」或显式要求时。"""
    if not err.transient:
        return False
    if method in IDEMPOTENT_METHODS:
        return True
    if not err.sent:
        return True
    return bool(explicit)


def request_json(method: str, url: str, payload: Any = None, *,
                 headers: dict | None = None, timeout: float = DEFAULT_TIMEOUT,
                 retries: int | None = None, retry_delay: float | None = None,
                 wait_seconds: float | None = None, quiet: bool = False,
                 insecure_tls: bool = False,
                 proxy: str | None = None) -> dict:
    """带重试的 JSON 请求，返回结构见模块顶部「对外契约」。

    重试参数与旧 `XllyClient._req` 完全同义（`api.py` 直接透传）：
      * `retries=0` → 只探一次；
      * `retries=N, retry_delay=D` → 固定间隔重试（旧调用方语义）；
      * 都不给 → 指数退避 + `wait_seconds`（默认 10 秒）总预算。
    """
    method = (method or "GET").upper()
    budget, seq = _retry_plan(retries, retry_delay, wait_seconds)
    explicit = (retries is not None or retry_delay is not None
                or wait_seconds is not None)
    hdrs = {"Accept": "application/json"}
    if payload is not None:
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)

    attempt = 0
    waited = 0.0
    last_err: TransportError | None = None
    while True:
        try:
            resp = fetch(method, url, payload, headers=hdrs, timeout=timeout,
                         insecure_tls=insecure_tls, proxy=proxy)
        except TransportError as e:
            if not _may_retry(e, method, explicit):
                return {"error": friendly_net_error(e), "transient": True}
            last_err = e
            if budget is not None:
                if waited >= budget:
                    break
                delay = seq[min(attempt, len(seq) - 1)]
                delay = min(delay, max(0.0, budget - waited))
            else:
                if attempt >= len(seq):
                    break
                delay = seq[attempt]
            attempt += 1
            if delay > 0:
                if not quiet:
                    print("[..] 等待后端重启中… (%d 秒)" % int(waited + delay))
                time.sleep(delay)
                waited += delay
            continue
        if resp.status >= 400:
            return _http_error_result(resp)
        return resp.data
    return {"error": friendly_net_error(last_err), "transient": True}


def post_json(url: str, payload: Any = None, **kwargs: Any) -> dict:
    """POST JSON（非幂等：默认只在请求确定没发出去时重试）。"""
    return request_json("POST", url, payload, **kwargs)


def get_json(url: str, **kwargs: Any) -> dict:
    """GET JSON（幂等：瞬态错误按退避预算重试）。"""
    return request_json("GET", url, **kwargs)


# ─────────────────────────────────────────────────────────────
# SSE：解析 + 流式读取
# ─────────────────────────────────────────────────────────────

def _to_text(line: Any) -> str:
    if isinstance(line, bytes):
        return line.decode("utf-8", errors="replace")
    return str(line)


def parse_sse_lines(lines: "Iterator[Any]") -> Iterator[tuple[str, Any]]:
    """把 SSE 行序列解析成 `(event, data)`。

    兼容服务端 `routes_chat._sse_frame()` 的实际格式：
      * `event: <名字>`；
      * `data: <单行 JSON>`（也接受 `data:<无空格>` 与多行 `data:` 拼接）；
      * 空行分帧；注释行（`: ping`）忽略；`id:`/`retry:` 忽略；
      * `\\r\\n` / `\\n` / 文件末尾截断（宽容：末尾未空行的帧也产出）。

    `data` 能解析成 JSON 就是对象，否则保持原始文本。
    """
    event: str | None = None
    data: str | None = None

    def _finish():
        nonlocal event, data
        if event is None and data is None:
            return None
        name = event or "message"
        if data is None:
            out = (name, None)
        else:
            try:
                out = (name, json.loads(data))
            except Exception:                              # noqa: BLE001
                out = (name, data)
        event, data = None, None
        return out

    for line in lines:
        s = _to_text(line).rstrip("\r\n")
        if s == "":
            ev = _finish()
            if ev is not None:
                yield ev
            continue
        if s.startswith(":"):
            # 注释/心跳（`server/routes_chat.py` 每 ping_every 秒发一次 `: ping`）
            continue
        name, sep, value = s.partition(":")
        if sep and value.startswith(" "):
            value = value[1:]
        if name == "event":
            event = value
        elif name == "data":
            data = value if data is None else (data + "\n" + value)
        # id: / retry: 等字段对上层无意义，忽略
    ev = _finish()
    if ev is not None:
        yield ev


def _httpx_sse_lines(client, method: str, url: str, headers: dict):
    """httpx 流式迭代（逐行），把 httpx 异常翻译成 TransportError。"""
    import httpx
    try:
        with client.stream(method, url, headers=headers) as r:
            if r.status_code >= 400:
                body = r.read().decode("utf-8", errors="replace")
                raise TransportHTTPError(r.status_code, body, backend_name="httpx")
            for line in r.iter_lines():
                yield line
    except httpx.HTTPError as e:
        raise _httpx_error(e) from e


def _urllib_sse_lines(url: str, headers: dict, opener, timeout: float):
    """urllib 流式迭代（逐行）。"""
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        resp = opener.open(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", errors="replace")
        except Exception:                                  # noqa: BLE001
            body = ""
        raise TransportHTTPError(e.code, body, backend_name="urllib") from e
    except (OSError, http.client.HTTPException) as e:
        raise _urllib_error(e) from e
    try:
        for line in resp:
            yield line
    except (OSError, http.client.HTTPException) as e:
        raise _urllib_error(e) from e
    finally:
        try:
            resp.close()
        except Exception:                                  # noqa: BLE001
            pass


def stream_sse(url: str, *, headers: dict | None = None,
               timeout: float = 60.0, insecure_tls: bool = False,
               proxy: str | None = None) -> Iterator[tuple[str, Any]]:
    """连上 SSE 端点，逐帧产出 `(event, data)`；注释/心跳不产出。

    超时语义：`timeout` 是**单次读超时**（两个后端一致）。服务端每
    `ping_every` 秒发心跳，所以默认 60 秒足够判断「连接是否还活着」。
    网络故障抛 `TransportError` 子类；4xx/5xx 抛 `TransportHTTPError`。
    已产出的帧不重放 —— 重连由调用方按业务（例如 `since=` 断点）自行处理。
    """
    hdrs = {"Accept": "text/event-stream"}
    if headers:
        hdrs.update(headers)
    effective_proxy = proxy_for(url, proxy)
    timeout = float(timeout or 60.0)

    if available_backend():
        client = _httpx_client(timeout, effective_proxy, insecure_tls)
        try:
            yield from parse_sse_lines(_httpx_sse_lines(client, "GET", url, hdrs))
        finally:
            try:
                client.close()
            except Exception:                              # noqa: BLE001
                pass
        return

    opener = _urllib_opener(effective_proxy, insecure_tls)
    yield from parse_sse_lines(_urllib_sse_lines(url, hdrs, opener, timeout))

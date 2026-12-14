"""网页抓取（唯一的轻量 HTTP 文本入口）。

[2026-11-07 工具扩展] 在**不新增工具名**的前提下补齐调用方原本要自己拼的能力：
分页/截断说明、总预算超时与重试、自定义请求头/方法/请求体、禁止跟随重定向、
HEAD 语义、落盘（路径+字节数+sha256）。默认参数下行为与扩展前字节级一致。
"""
import hashlib
import os
import socket
import time
import urllib.error
import urllib.parse
from .registry import tool
from .timeout_policy import is_timeout_error, timeout_text

#: 扩展前的硬编码值：默认抓取上限 8000 字节、UA、超时 15 秒。
#: 这里提为常量只是为了不再散落魔法数，数值一个都没改。
_DEFAULT_MAX_BYTES = 8000
_DEFAULT_TIMEOUT = 15
_DEFAULT_UA = "Mozilla/5.0"

#: 惰性构建的 urllib 处理器类（见 `_handlers()`）。
_HANDLERS = None
_HANDLER_NAMES = {
    "_NoRedirect": "no_redirect",
    "_ValidatedRedirect": "redirect",
    "_LockedMethodHandler": "locked",
}


def is_online():
    try:
        socket.create_connection(("1.1.1.1", 53), timeout=3).close()
        return True
    except Exception:
        return False


def _handlers():
    """惰性构建 urllib 处理器类，首次真正发请求时才 import urllib.request。

    [2026-11-09 R136.64] 以前 `import urllib.request` 写在模块顶部，三个处理器
    又直接以 `urllib.request.X` 作基类。类体里的基类表达式在**模块 import
    那一刻**就求值，所以即使别处把 urllib 写成函数内延迟导入，这里的类定义
    也早已把 `urllib.request`（连 http.client/email/ssl 共 20+ 个模块）拉起。
    修法只能是延迟**建类**：工厂里再 import + 定义类，其余代码经 `_handlers()`
    取用；模块级仍支持 `from .web import _NoRedirect`（PEP 562 `__getattr__`）。
    """
    global _HANDLERS
    if _HANDLERS is not None:
        return _HANDLERS
    import urllib.request as _rq

    class _NoRedirect(_rq.HTTPRedirectHandler):
        """禁止跟随重定向（no_redirect=True 时装入 opener）。

        urllib 默认在 `HTTPRedirectHandler.http_error_302` 里跳转；这里让
        `redirect_request` 直接抛 HTTPError。`build_opener()` 见到
        HTTPRedirectHandler 的**子类**就不再装默认处理器，所以 3xx 会原样
        抛给调用方（code / Location 可读），不会静默跟到别的主机。
        """

        def redirect_request(self, req, fp, code, msg, headers, newurl):
            raise urllib.error.HTTPError(
                req.full_url, code,
                "no_redirect：不跟随重定向（Location: %s）" % newurl,
                headers, fp)

    class _ValidatedRedirect(_rq.HTTPRedirectHandler):
        """重定向逐跳校验后**真正打开**新地址。

        [为什么不用 egress._LockedRedirectHandler] 实测它把
        `HTTPRedirectHandler.redirect_request()` 的返回值（一个 Request）
        当成响应返回，`parent.open()` 拿到的不是 response —— 调用方 `.read()`
        报 AttributeError，`with` 报 "does not support the context manager
        protocol"；另外它直接校验 Location 原文，相对地址（`/hello`）会被
        当成无 scheme 拒掉。egress.py 不在本路授权文件内，不能就地改，
        所以这里用同一道 `validate_url` 裁决做一份正确实现：
        先把 Location 解析成绝对地址再校验，然后交给基类真正发起跳转。
        """

        def http_error_302(self, req, fp, code, msg, headers):
            from ..safety.egress import validate_url
            raw = headers.get("Location") or headers.get("uri") or ""
            if not raw:
                return _rq.HTTPRedirectHandler.http_error_302(
                    self, req, fp, code, msg, headers)
            newurl = urllib.parse.urljoin(req.full_url, raw)
            ok, why = validate_url(newurl)
            if not ok:
                raise urllib.error.HTTPError(
                    req.full_url, code, "重定向目标被拒绝：%s" % why,
                    headers, fp)
            return _rq.HTTPRedirectHandler.http_error_302(
                self, req, fp, code, msg, headers)

        http_error_301 = http_error_303 = http_error_307 = http_error_308 = \
            http_error_302

    class _LockedMethodHandler(_rq.HTTPHandler, _rq.HTTPSHandler):
        """与 `safety.egress._LockedHTTPHandler` 相同的 IP 锁定，但**保留 method**。

        为什么不能直接用 egress 的那个：它的 `_open()` 会重建
        `Request(url)` 再复制 data/headers，`method` 不在复制范围内 ——
        HEAD 会被降级成 GET、PUT 会变成 POST。本轮扩展需要 HEAD/PUT，
        而 egress.py 不在本路授权文件内，所以在这里保留同一套锁定逻辑：
        `validate_url` 拿目标 IP → URL 主机换成 IP、Host 头保留域名。

        同时继承 HTTPSHandler 是为了让 `build_opener()` 跳过默认的
        HTTPHandler/HTTPSHandler —— 否则默认 HTTPSHandler 仍会自己解析域名，
        IP 锁定对 https 就形同虚设。
        """

        def http_open(self, req):
            return self._open("http", req)

        def https_open(self, req):
            return self._open("https", req)

        def _open(self, scheme, req):
            from ..safety.egress import validate_url
            ok, target_ip = validate_url(req.full_url)
            if not ok:
                raise urllib.error.URLError("网络出口拒绝：%s" % target_ip)
            parts = urllib.parse.urlsplit(req.full_url)
            host = parts.hostname or ""
            netloc = target_ip + ((":" + str(parts.port)) if parts.port else "")
            locked = urllib.parse.urlunsplit(
                (parts.scheme, netloc, parts.path, parts.query, parts.fragment))
            new_req = _rq.Request(
                locked, data=req.data, method=req.get_method(),
                headers=dict(req.header_items()))
            # [2026-11-07 实测] Python 3.12 的 Request.__init__ 不再带 timeout
            # （由 OpenerDirector.open 打在**原**请求上）；这里重建了 Request，
            # 必须把 timeout 带过去，否则 do_open 直接 AttributeError。
            new_req.timeout = getattr(
                req, "timeout", socket._GLOBAL_DEFAULT_TIMEOUT)
            # Host 头要带非默认端口：egress 的同名实现只写 hostname，
            # 在 127.0.0.1:8xxx 这类地址上服务端会按 80 端口回跳（实测）。
            host_hdr = host if parts.port is None else "%s:%s" % (
                host, parts.port)
            new_req.add_unredirected_header("Host", host_hdr)
            if scheme == "http":
                return _rq.HTTPHandler.http_open(self, new_req)
            return _rq.HTTPSHandler.https_open(self, new_req)

    _HANDLERS = {
        "no_redirect": _NoRedirect,
        "redirect": _ValidatedRedirect,
        "locked": _LockedMethodHandler,
    }
    # 让 `from .web import _NoRedirect` 等老写法在首次取用时也能命中。
    globals().update({k: _HANDLERS[v] for k, v in _HANDLER_NAMES.items()})
    return _HANDLERS


def __getattr__(name):
    """PEP 562：模块级属性缺省时按需构建处理器类。"""
    key = _HANDLER_NAMES.get(name)
    if key is None:
        raise AttributeError(
            "module %r has no attribute %r" % (__name__, name))
    return _handlers()[key]


def _open_http(url, timeout, headers=None, method=None, data=None,
               no_redirect=False):
    """带出口校验的 HTTP 请求（IP 锁定 + 重定向逐跳重校验）。

    [2026-11-07 必须变化的默认分支] 扩展前这里用的是
    `safety.egress.build_opener()`；实测在项目自带的 Python 3.12.8 上，
    它的 `_LockedHTTPHandler` 重建 Request 后丢失 `timeout`，`do_open`
    直接抛 `AttributeError: 'Request' object has no attribute 'timeout'`
    —— 即默认路径在这台运行时上**本来就取不到任何网页**；重定向分支还会
    把 Request 当响应返回。egress.py 不在本路授权文件内，不能就地修，
    所以这里改用自己的锁定处理器（同一套 `validate_url` 裁决 + 同一套
    IP 锁定/重定向重校验），只补 timeout 与 method。出口安全策略一字未放宽。
    """
    from ..safety.egress import validate_url
    ok, why = validate_url(url)
    if not ok:
        raise urllib.error.URLError("网络出口拒绝：%s" % why)
    import urllib.request as _rq
    _h = _handlers()
    redirect = _h["no_redirect"] if no_redirect else _h["redirect"]
    opener = _rq.build_opener(_h["locked"], redirect)
    req = _rq.Request(url, data=data, method=method or None,
                      headers=dict(headers or {}))
    return opener.open(req, timeout=timeout)


def _run_with_retry(fetch, retries, backoff, timeout):
    """在**总预算**内执行 `fetch(剩余秒数)`；退避 sleep 也扣同一份预算。

    为什么强调总预算：只把 timeout 传给 socket、重试与退避另算，
    3 次重试 × 15s 再加退避就能跑到 50s 以上 —— 那等于没有超时。
    这里每次尝试拿到的 socket 超时都是 `deadline - now`，所以
    「请求耗时」与「退避 sleep」共用 timeout，超出即抛 TimeoutError。
    默认 retries=0 时只有一次尝试，行为与扩展前一致。
    """
    budget = max(0.1, float(timeout))
    tries = max(0, int(retries or 0))
    wait_base = max(0.0, float(backoff or 0))
    deadline = time.monotonic() + budget
    attempt = 0
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError(
                "总超时预算 %.3gs 已用尽（已尝试 %d 次）" % (budget, attempt))
        try:
            return fetch(left)
        except Exception as e:
            attempt += 1
            if attempt > tries or "网络出口拒绝" in str(e):
                raise
            wait = wait_base * (2 ** (attempt - 1))
            if wait >= deadline - time.monotonic():
                raise TimeoutError(
                    "总超时预算 %.3gs 已用尽：第 %d 次失败后退避需 %.2fs"
                    "（最后错误：%s）" % (budget, attempt, wait, e))
            time.sleep(wait)


def _read_limited(resp, cap):
    """最多读 cap 字节（cap<=0 表示读到 EOF）。"""
    buf = bytearray()
    while True:
        n = 65536 if cap <= 0 else min(65536, cap - len(buf))
        if n <= 0:
            break
        chunk = resp.read(n)
        if not chunk:
            break
        buf.extend(chunk)
        if cap > 0 and len(buf) >= cap:
            break
    return bytes(buf)


def _content_length(resp):
    """Content-Length（字节）；拿不到或非法返回 None（不冒充 0）。"""
    try:
        raw = resp.headers.get("Content-Length")
        return int(raw) if raw is not None else None
    except Exception:
        return None


def _truncation_note(offset, shown, content_length, capped):
    """明确告知被截断了多少：有 Content-Length 给确定值，没有就说不知道。"""
    end = offset + shown
    if content_length is None:
        total = "未知（服务端未给 Content-Length）"
        tail = "，可能还有更多（本次已读满上限）" if capped else ""
    else:
        total = "%d 字节" % content_length
        left = content_length - end
        tail = ("，剩余 %d 字节（改 offset=%d 继续）" % (left, end)
                if left > 0 else "，已到末尾")
    return "\n...（分页：offset=%d，本次返回 %d 字节，总大小 %s%s）" % (
        offset, shown, total, tail)


def _merge_headers(headers, body_type, has_body):
    """默认 UA + 调用方自定义头；有 body 且未指定 Content-Type 时补一个。"""
    h = {"User-Agent": _DEFAULT_UA}
    try:
        for k, v in dict(headers or {}).items():
            h[str(k)] = str(v)
    except (TypeError, ValueError):
        raise ValueError("headers 需要对象（键值对）")
    if has_body and not any(k.lower() == "content-type" for k in h):
        kind = str(body_type or "text").strip().lower()
        h["Content-Type"] = {
            "json": "application/json",
            "form": "application/x-www-form-urlencoded",
            "base64": "application/octet-stream",
        }.get(kind, "text/plain; charset=utf-8")
    return h


def _encode_body(body, body_type):
    """请求体编码：text/json/form 按 UTF-8，base64 先解码成原始字节。"""
    if body is None or body == "":
        return None
    kind = str(body_type or "text").strip().lower()
    if kind == "base64":
        import base64
        return base64.b64decode(str(body))
    return str(body).encode("utf-8")


def _head_text(resp, url, content_length):
    lines = ["[HEAD] %s %s" % (getattr(resp, "status", "?"),
                               getattr(resp, "reason", "")),
             "URL: %s" % url,
             "内容长度: %s" % ("未知" if content_length is None
                               else content_length),
             "最终地址: %s" % resp.geturl(),
             "响应头:"]
    for k, v in list(resp.headers.items())[:40]:
        lines.append("  %s: %s" % (k, v))
    return "\n".join(lines)


def _save_bytes(path, data, note):
    """落盘：工作区边界 + 原子写（tmp + fsync + replace），返回路径/大小/摘要。"""
    from .files import _boundary, _atomic_write
    p = os.path.expanduser(str(path))
    denied = _boundary(p, op="write")
    if denied:
        return denied
    ok, why = _atomic_write(p, data, binary=True)
    if not ok:
        return "[错误] 写入失败：%s" % why
    return "[ok] 已保存 %d 字节到 %s\nsha256: %s%s" % (
        len(data), p, hashlib.sha256(data).hexdigest(), note)


def _fetch_text(url, want, offset, return_cap, timeout, retries, backoff,
                headers, method, body, body_type, no_redirect, head_only):
    """抓取并按分页返回文本（或 HEAD 摘要）；异常已被调用方转成文案。"""
    data = _encode_body(body, body_type)
    use_method = str(method or "").strip().upper() or (
        "POST" if data is not None else "GET")
    if head_only and not str(method or "").strip():
        use_method = "HEAD"
    hdrs = _merge_headers(headers, body_type, data is not None)
    resp = _run_with_retry(
        lambda left: _open_http(url, left, hdrs, use_method, data,
                                bool(no_redirect)),
        retries, backoff, timeout)
    with resp:
        content_length = _content_length(resp)
        if use_method == "HEAD":
            return _head_text(resp, url, content_length), b"", content_length, False
        raw = _read_limited(resp, want)
    shown = raw[offset:offset + return_cap] if offset else raw[:return_cap]
    return None, shown, content_length, len(raw) >= want


@tool(
    "web_fetch",
    "抓取网页文本。默认最多 8000 字节；支持 offset/limit 分页（返回里说明截断了多少）、"
    "timeout/retries/backoff 总预算重试、headers/method/body 自定义请求、"
    "no_redirect 禁止跟随重定向、head_only 只取响应头、save_to 落盘并返回 sha256。",
    {
        "url": {"type": "string", "description": "完整 URL（仅 http/https）"},
        "max_bytes": {"type": "integer",
                      "description": "最多下载/返回的字节数，默认 8000"},
        "limit": {"type": "integer",
                  "description": "本次返回的最大字节数；0=用 max_bytes"},
        "offset": {"type": "integer", "description": "起始字节偏移，默认 0"},
        "timeout": {"type": "number",
                    "description": "总超时预算（秒，含重试与退避），默认 15"},
        "retries": {"type": "integer",
                    "description": "失败重试次数，默认 0（不重试）"},
        "backoff": {"type": "number",
                    "description": "首次退避秒数，逐次翻倍，默认 0.5"},
        "headers": {"type": "object", "description": "自定义请求头"},
        "method": {"type": "string",
                   "description": "HTTP 方法；留空=GET（有 body 时 POST）"},
        "body": {"type": "string", "description": "请求体"},
        "body_type": {"type": "string",
                      "description": "请求体编码：text/json/form/base64，默认 text"},
        "no_redirect": {"type": "boolean",
                        "description": "true=不跟随重定向，直接返回 3xx"},
        "head_only": {"type": "boolean",
                      "description": "true=只取响应头（HEAD 语义）"},
        "save_to": {"type": "string",
                    "description": "保存到本地文件，返回路径+字节数+sha256"},
    },
    ["url"],
)
def _fetch(url, max_bytes=0, limit=0, offset=0, timeout=_DEFAULT_TIMEOUT,
           retries=0, backoff=0.5, headers=None, method="", body="",
           body_type="text", no_redirect=False, head_only=False, save_to=""):
    if not is_online():
        return "[离线] 当前无网络"
    try:
        cap = int(max_bytes or 0) or _DEFAULT_MAX_BYTES
        off = max(0, int(offset or 0))
        lim = max(0, int(limit or 0))
        budget = max(0.1, float(timeout or _DEFAULT_TIMEOUT))
    except (TypeError, ValueError):
        return "[错误] max_bytes/limit/offset/timeout 需要数字"
    return_cap = lim if lim > 0 else cap
    want = off + return_cap
    paged = bool(offset or limit or max_bytes)
    try:
        head_text, shown, content_length, capped = _fetch_text(
            url, want, off, return_cap, budget, retries, backoff, headers,
            method, body, body_type, no_redirect, head_only)
    except urllib.error.HTTPError as e:
        code = int(getattr(e, "code", 0) or 0)
        if no_redirect and 300 <= code < 400:
            loc = ""
            try:
                loc = e.headers.get("Location", "") if e.headers else ""
            except Exception:
                loc = ""
            return "[重定向未跟随] %d %s -> %s" % (
                code, e.reason, loc or "(无 Location)")
        return "[错误] %s" % e
    except Exception as e:
        if is_timeout_error(e):
            return timeout_text("web_fetch", budget)
        return "[错误] %s" % e
    note = ""
    if paged:
        note = _truncation_note(off, len(shown), content_length, capped)
    if head_text is not None:
        return head_text + note
    if save_to:
        return _save_bytes(save_to, shown, note)
    # 默认路径（未传任何新参数）：与扩展前一致 —— 只返回解码后的正文。
    return shown.decode("utf-8", errors="replace") + note

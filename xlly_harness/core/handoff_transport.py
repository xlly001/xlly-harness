# -*- coding: utf-8 -*-
"""跨设备检查点传输层：本机可达的 HTTP 通道（纯标准库）。

为什么需要它
------------
``core/checkpoint_bundle`` 只解决了「包长什么样」，``SuperagentRuntime`` 只解决了
「包怎么导出 / 怎么恢复续跑」。两者之间还差最后一公里：**包怎么从 A 到 B**。
上一版靠人工拷文件，等于「手机丢任务、云服务器接着跑」并没有真正打通。

本模块把这一公里做成可验证的传输面：

  · ``HandoffServer``：对端接收端，进程内起 ``127.0.0.1:0`` 的最小 HTTP 服务；
  · ``HandoffClient``：发起端，把检查点包 POST 过去，拿回结构化结果；
  · 不依赖共享盘、不依赖第三方库、不引入网络协议栈之外的东西。

协议（v1）
----------
::

    POST /v1/handoff/push
      Header: X-XLLY-Handoff-Protocol: 1
      Body:   检查点包（纯 JSON，即 checkpoint_bundle 的产物）
    200 {"ok": true,  "protocol": 1, "received": {...}}
    400 {"ok": false, "code": "protocol_mismatch" | "schema_mismatch" | "truncated"}
    500 {"ok": false, "code": "remote_error", "detail": "..."}

    GET /v1/handoff/ping
    200 {"ok": true, "protocol": 1, "schema": "xlly.session.checkpoint", "version": 1}

    POST /v1/handoff/context           （内容层，R136.69；见 core/handoff_context）
      Header: X-XLLY-Handoff-Protocol: 1
      Body:   context bundle（schema=xlly.handoff.context）
    200 {"ok": true, "received": {...}, "digest": {...}, "loss_count": N}
    400 {"ok": false, "code": "digest_mismatch" | "context_incomplete"
          | "loss_report_missing" | "version_mismatch" | "schema_mismatch",
         "missing": {...}, "notice": "..."}
       （与 push 共用协议版本、截断校验、安全层；落盘到 <root>/handoff-context/，
         与检查点收件箱分开，互不覆盖。）

安全层（R136.58，可选；配置了 PSK 即强制）
------------------------------------------
请求头追加（见 ``core/handoff_security``）::

    X-XLLY-Handoff-Auth:   v1
    X-XLLY-Handoff-Ts:     <unix 秒>
    X-XLLY-Handoff-Nonce:  <8–128 位 [A-Za-z0-9_-]>
    X-XLLY-Handoff-Sig:    HMAC-SHA256(psk, METHOD\\nPATH\\nTS\\nNONCE\\nSHA256(body))

401 {"ok": false, "code": "auth_failed"}       签名错 / 缺签名 / 正文被改
409 {"ok": false, "code": "replay_rejected"}   时间戳越界 / nonce 复用
   （TLS 握手或证书校验失败在 HTTP 之前发生，客户端映射为 ``tls_error``）

三种异常必须有确定行为（不许静默）
--------------------------------
1. **对端不可达**（拒绝连接 / 超时 / DNS）：返回 ``degraded=True``、``local=True``
   和用户可读 ``notice``——调用方据此**本机继续跑**，但用户明确知道这次没协同成功。
2. **版本 / 格式不一致**：返回 ``degraded=False``、``code=schema_mismatch``（或
   ``protocol_mismatch``）。这是数据/配置问题，**不降级**：静默本机跑会让人误以为
   云服务器已经在跑那份上下文。
3. **检查点被截断**：接收端按 ``Content-Length`` 校验实际字节数，不足即
   ``code=truncated`` 并拒收；客户端读响应不足同样判截断。绝不把半个包当完整的用。

只在「不可达」这一支允许本机兜底，是刻意设计：环境问题可以降级，数据问题不行。
"""
from __future__ import annotations

import http.client as _http_client
import json
import os
import socket
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib import error as _urlerror
from urllib import request as _urlrequest

from . import checkpoint_bundle as _ckpt
from . import handoff_context as _hctx
from . import handoff_security as _sec

#: 传输协议版本（与检查点包自身的 ``checkpoint.version`` 是两个维度）。
PROTOCOL_VERSION = 1
PROTOCOL_HEADER = "X-XLLY-Handoff-Protocol"
PATH_PUSH = "/v1/handoff/push"
PATH_PING = "/v1/handoff/ping"
#: 上下文包接收点（内容层，见 ``core/handoff_context``）；与检查点 push 并存。
PATH_CONTEXT = "/v1/handoff/context"

#: 单包上限：检查点含全量工具结果，给足余量但拒绝无界读。
MAX_BODY = 64 * 1024 * 1024

#: 接收端读 body 的超时（秒）：半开连接不能把线程挂死。
READ_TIMEOUT = 10.0

CODES = ("unreachable", "protocol_mismatch", "schema_mismatch", "truncated",
         "remote_error", "not_found", "auth_failed", "replay_rejected",
         "tls_error", "context_incomplete", "digest_mismatch",
         "version_mismatch", "loss_report_missing", "invalid_context")


def _notice(key: str, **kw) -> str:
    """取 i18n 文案；底座异常时退回 key，绝不因提示语失败而中断交接。"""
    try:
        from ..i18n import t            # 函数内 import：i18n 变更不影响本模块加载
        return t(key, **kw)
    except Exception:                    # noqa: BLE001
        return key


def _safe_name(text: str) -> str:
    """把 session_id 变成安全文件名（不影响包内容）。"""
    keep = "".join(c if (c.isalnum() or c in "-_.") else "_" for c in str(text))
    return (keep or "session")[:120]


def _decode(raw: bytes) -> dict:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _result(code: str, *, degraded: bool = False, **extra) -> dict:
    """统一结果形状：``ok`` 为真才算交接成功。"""
    out = {"ok": False, "degraded": bool(degraded), "code": code}
    out.update(extra)
    return out


# ── 接收端 ────────────────────────────────────────────────────────

class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "XLLY-Handoff/1"

    # 默认静默：测试与生产都不该把每次推送刷到 stderr。
    def log_message(self, fmt, *args):            # noqa: A003
        if not getattr(self.server, "handoff_verbose", False):
            return
        super().log_message(fmt, *args)

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.close_connection = True

    def _reject_unread(self, status: int, payload: dict) -> None:
        """正文还没读走就拒绝：必须断开，绝不能复用连接。

        否则残留正文会被 ``handle_one_request`` 当成下一个请求行（没有版本号 →
        按 HTTP/0.9 处理），``send_error(400)`` 不写状态行、只追加一份 HTML 正文，
        客户端读到的是「一份 JSON + 一份 HTML」两份响应体。
        """
        self.close_connection = True
        self._send(status, payload)

    def _check_security(self, method: str, route: str, body: bytes) -> bool:
        """安全层校验：未配置时直接放行（保持 R136.53 语义）。

        鉴权 / 重放 / 存储失败一律**不降级**：返回可区分失败码并拒收。
        """
        guard = getattr(self.server, "handoff_security", None)
        if guard is None:
            return True
        try:
            guard.verify(method, route, self.headers, body)
            return True
        except _sec.HandoffSecurityError as exc:
            code = exc.code if exc.code in CODES else "remote_error"
            if code == "auth_failed":
                status = 401
            elif code == "replay_rejected":
                status = 409
            else:
                status = 500
            self._send(status, _result(code, detail=exc.detail,
                                       notice=exc.notice))
            return False

    # GET：探活 + 协议对账
    def do_GET(self):                             # noqa: N802
        route = self.path.split("?", 1)[0]
        if route != PATH_PING:
            self._reject_unread(404, _result("not_found"))
            return
        if not self._check_security("GET", route, b""):
            return
        self._send(200, {
            "ok": True,
            "protocol": PROTOCOL_VERSION,
            "schema": _ckpt.SCHEMA,
            "version": _ckpt.VERSION,
        })

    # POST：收包 → 硬校验 → 安全校验 → 交给上层落盘/入队
    def do_POST(self):                            # noqa: N802
        route = self.path.split("?", 1)[0]
        if route == PATH_CONTEXT:
            self._post_context(route)
            return
        if route != PATH_PUSH:
            self._reject_unread(404, _result("not_found"))
            return

        raw_proto = self.headers.get(PROTOCOL_HEADER)
        try:
            peer_proto = int(str(raw_proto).strip())
        except (TypeError, ValueError):
            peer_proto = None
        if peer_proto != PROTOCOL_VERSION:
            self._reject_unread(400, _result(
                "protocol_mismatch", peer=peer_proto,
                expect=PROTOCOL_VERSION,
                notice=_notice("handoff.transport.protocol_mismatch",
                               peer=peer_proto, expect=PROTOCOL_VERSION)))
            return

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            length = -1
        if length <= 0 or length > MAX_BODY:
            self._reject_unread(400, _result(
                "truncated", expect=max(0, length), got=0,
                notice=_notice("handoff.transport.truncated",
                               expect=max(0, length), got=0)))
            return

        try:
            self.connection.settimeout(float(getattr(
                self.server, "handoff_read_timeout", READ_TIMEOUT)))
            raw = self.rfile.read(length)
        except (socket.timeout, TimeoutError, OSError):
            self.close_connection = True
            self._send(400, _result(
                "truncated", expect=length, got=-1,
                notice=_notice("handoff.transport.truncated",
                               expect=length, got=-1)))
            return

        if len(raw) != length:
            self.close_connection = True
            self._send(400, _result(
                "truncated", expect=length, got=len(raw),
                notice=_notice("handoff.transport.truncated",
                               expect=length, got=len(raw))))
            return

        # 正文完整后才验签：签名覆盖 body 摘要，半截包无法算对。
        if not self._check_security("POST", route, raw):
            return

        bundle = _decode(raw)
        ok, why = _ckpt.validate(bundle)
        if not ok:
            self._send(400, _result(
                "schema_mismatch", detail=why,
                notice=_notice("handoff.transport.schema_mismatch", detail=why)))
            return

        try:
            received = self.server.handoff_accept(bundle) or {}
        except _ckpt.CheckpointError as exc:
            self._send(400, _result(
                "schema_mismatch", detail=str(exc),
                notice=_notice("handoff.transport.schema_mismatch",
                               detail=str(exc))))
            return
        except Exception as exc:                  # noqa: BLE001
            detail = "%s: %s" % (type(exc).__name__, exc)
            self._send(500, _result(
                "remote_error", detail=detail,
                notice=_notice("handoff.transport.remote_error", detail=detail)))
            return

        self._send(200, {
            "ok": True,
            "protocol": PROTOCOL_VERSION,
            "received": received,
        })

    # POST /v1/handoff/context：内容层接收点（最小接入，不改既有 push 语义）
    def _post_context(self, route: str) -> None:
        """收上下文包 → 协议/截断/验签/Schema/摘要/完整性 → 落盘。"""
        raw_proto = self.headers.get(PROTOCOL_HEADER)
        try:
            peer_proto = int(str(raw_proto).strip())
        except (TypeError, ValueError):
            peer_proto = None
        if peer_proto != PROTOCOL_VERSION:
            self._reject_unread(400, _result(
                "protocol_mismatch", peer=peer_proto,
                expect=PROTOCOL_VERSION,
                notice=_notice("handoff.transport.protocol_mismatch",
                               peer=peer_proto, expect=PROTOCOL_VERSION)))
            return

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            length = -1
        if length <= 0 or length > MAX_BODY:
            self._reject_unread(400, _result(
                "truncated", expect=max(0, length), got=0,
                notice=_notice("handoff.transport.truncated",
                               expect=max(0, length), got=0)))
            return

        try:
            self.connection.settimeout(float(getattr(
                self.server, "handoff_read_timeout", READ_TIMEOUT)))
            raw = self.rfile.read(length)
        except (socket.timeout, TimeoutError, OSError):
            self.close_connection = True
            self._send(400, _result(
                "truncated", expect=length, got=-1,
                notice=_notice("handoff.transport.truncated",
                               expect=length, got=-1)))
            return
        if len(raw) != length:
            self.close_connection = True
            self._send(400, _result(
                "truncated", expect=length, got=len(raw),
                notice=_notice("handoff.transport.truncated",
                               expect=length, got=len(raw))))
            return

        # 正文完整后才验签（签名覆盖 body 摘要，半截包无法算对）。
        if not self._check_security("POST", route, raw):
            return

        bundle = _decode(raw)
        outcome = _hctx.verify_result(bundle)
        if not outcome.get("ok"):
            self._send(400, _result(
                str(outcome.get("code") or "invalid_context"),
                detail=outcome.get("detail", ""),
                missing=outcome.get("missing") or {},
                notice=outcome.get("notice", "")))
            return

        try:
            received = self.server.handoff_context_accept(bundle) or {}
        except _hctx.HandoffContextError as exc:
            self._send(400, _result(
                exc.code, detail=exc.detail, missing=exc.missing,
                notice=exc.notice))
            return
        except Exception as exc:                  # noqa: BLE001
            detail = "%s: %s" % (type(exc).__name__, exc)
            self._send(500, _result(
                "remote_error", detail=detail,
                notice=_notice("handoff.transport.remote_error", detail=detail)))
            return

        self._send(200, {
            "ok": True,
            "protocol": PROTOCOL_VERSION,
            "received": received,
            "digest": bundle.get("digest") or {},
            "loss_count": len(bundle.get("loss_report") or []),
        })


class _TlsThreadingHTTPServer(ThreadingHTTPServer):
    """在 accept 阶段包一层 TLS：握手失败不进入 HTTP 处理器。

    握手放在 ``get_request`` 里，必须先设超时——否则一个半开 TLS 连接会把
    ``serve_forever`` 主线程挂死，后续请求全部排队（比明文更糟）。
    """

    def __init__(self, address, handler, ssl_context, handshake_timeout=READ_TIMEOUT):
        self._ssl_context = ssl_context
        self._handshake_timeout = float(handshake_timeout)
        super().__init__(address, handler)

    def get_request(self):
        sock, addr = super().get_request()
        try:
            sock.settimeout(self._handshake_timeout)
            return self._ssl_context.wrap_socket(sock, server_side=True), addr
        except Exception:                              # noqa: BLE001
            try:
                sock.close()
            except OSError:
                pass
            raise


class HandoffServer:
    """检查点接收端：收包 → 原子落盘到 ``<root>/handoff-inbox`` → 回调。

    默认只绑定 ``127.0.0.1``：不开鉴权时跨机器请走 SSH 隧道 / VPN，避免把
    「能收包」变成「对公网可写」。传入 :class:`handoff_security.HandoffSecurity`
    即启用 PSK 签名 + 防重放；配置 ``tls_cert/tls_key`` 后再启用 HTTPS。
    ``on_bundle(bundle, path)`` 可选，返回值并入响应里的 ``received``。
    """

    def __init__(self, root: str, *, host: str = "127.0.0.1", port: int = 0,
                 on_bundle=None, quiet: bool = True,
                 read_timeout: float = READ_TIMEOUT, security=None):
        if security is None and not _sec.is_loopback(host):
            # 未配置鉴权只允许回环：对外监听必须显式提供 PSK/TLS 配置。
            raise _sec.AuthError("auth_required", notice=_notice(
                "handoff.transport.auth_required", host=host))
        self.root = os.path.abspath(str(root))
        self.inbox = os.path.join(self.root, "handoff-inbox")
        os.makedirs(self.inbox, exist_ok=True)
        # 内容层交接包的独立收件箱：与检查点 push 分开落盘，互不覆盖。
        self.context_inbox = os.path.join(self.root, "handoff-context")
        os.makedirs(self.context_inbox, exist_ok=True)
        self._on_bundle = on_bundle
        self.security = security
        ssl_ctx = security.server_context() if security is not None else None
        if ssl_ctx is not None:
            self._scheme = "https"
            self._httpd = _TlsThreadingHTTPServer(
                (host, int(port)), _Handler, ssl_ctx, read_timeout)
        else:
            self._scheme = "http"
            self._httpd = ThreadingHTTPServer((host, int(port)), _Handler)
        self._httpd.daemon_threads = True
        self._httpd.handoff_verbose = not quiet
        self._httpd.handoff_read_timeout = float(read_timeout)
        self._httpd.handoff_accept = self._accept
        self._httpd.handoff_context_accept = self._accept_context
        self._httpd.handoff_security = security
        self._thread = None

    # 生命周期 -----------------------------------------------------

    @property
    def url(self) -> str:
        host, port = self._httpd.server_address[:2]
        return "%s://%s:%d" % (self._scheme, host, port)

    def start(self) -> str:
        if self._thread is None:
            self._thread = threading.Thread(
                target=self._httpd.serve_forever,
                kwargs={"poll_interval": 0.05},
                name="xlly-handoff", daemon=True)
            self._thread.start()
        return self.url

    def stop(self) -> None:
        try:
            self._httpd.shutdown()
        finally:
            self._httpd.server_close()
            if self._thread is not None:
                self._thread.join(timeout=5.0)
                self._thread = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc_info):
        self.stop()

    # 收包 ---------------------------------------------------------

    def _accept(self, bundle: dict) -> dict:
        sid = str(bundle.get("session_id") or "unknown")
        path = os.path.join(self.inbox, "%s.json" % _safe_name(sid))
        # 失败显式抛（→ 500），宁可对端报错也不留半份包。
        _ckpt.save(bundle, path)
        received = {
            "session_id": sid,
            "path": path,
            "data_root": self.root,
            "bytes": os.path.getsize(path),
        }
        if self._on_bundle is not None:
            extra = self._on_bundle(bundle, path)
            if isinstance(extra, dict):
                received.update(extra)
        return received

    # 内容层接收 ---------------------------------------------------

    def _accept_context(self, bundle: dict) -> dict:
        """上下文包：委托 ``handoff_context.accept`` 校验后原子落盘。

        与 ``_accept`` 分开：两者 schema 不同，混用会互相拒收。
        """
        return _hctx.accept(bundle, self.root)


# ── 发起端 ────────────────────────────────────────────────────────

class HandoffClient:
    """把检查点包推给对端；网络失败返回结构化结果，不抛裸异常。"""

    def __init__(self, base_url: str, *, timeout: float = 5.0, security=None):
        self.base_url = str(base_url or "").rstrip("/")
        self.timeout = float(timeout)
        self.security = security

    # 探活 ---------------------------------------------------------

    def ping(self) -> dict:
        headers = {}
        if self.security is not None:
            headers.update(self.security.sign_headers("GET", PATH_PING, b""))
        req = _urlrequest.Request(self.base_url + PATH_PING, headers=headers)
        try:
            with self._open(req) as resp:
                payload = _decode(resp.read())
        except _urlerror.HTTPError as exc:
            payload = _decode(exc.read())
            return self._from_peer(payload, fallback="remote_error")
        except _sec.HandoffSecurityError as exc:
            return self._security_error(exc)
        except _http_client.HTTPException as exc:
            if self._is_tls_error(exc):
                return self._tls_error(exc)
            return self._unreachable(exc)
        except (_urlerror.URLError, socket.timeout, TimeoutError,
                ConnectionError, OSError) as exc:
            if self._is_tls_error(exc):
                return self._tls_error(exc)
            return self._unreachable(exc)
        if not payload.get("ok"):
            return self._from_peer(payload, fallback="remote_error")
        return {"ok": True, "degraded": False, "peer": self.base_url,
                "protocol": payload.get("protocol"),
                "schema": payload.get("schema"),
                "version": payload.get("version")}

    # 推送 ---------------------------------------------------------

    def push(self, bundle: dict) -> dict:
        """推送一个检查点包。

        返回字段：
          · ``ok``       是否真的交接成功；
          · ``degraded`` 是否走「本机单跑」兜底（仅不可达时为真）；
          · ``code``     ``unreachable`` / ``schema_mismatch`` / ``protocol_mismatch``
                         / ``truncated`` / ``remote_error``；
          · ``notice``   给用户看的说明（i18n）。

        本地先按同一把尺子校验，避免把明显不合法的包发出去再被对端拒。
        """
        ok, why = _ckpt.validate(bundle)
        if not ok:
            return _result(
                "schema_mismatch", detail=why,
                notice=_notice("handoff.transport.schema_mismatch", detail=why))

        body = json.dumps(bundle, ensure_ascii=False).encode("utf-8")
        headers = {
            "Content-Type": "application/json; charset=utf-8",
            PROTOCOL_HEADER: str(PROTOCOL_VERSION),
        }
        if self.security is not None:
            headers.update(self.security.sign_headers("POST", PATH_PUSH, body))
        req = _urlrequest.Request(
            self.base_url + PATH_PUSH, data=body, method="POST",
            headers=headers)
        try:
            with self._open(req) as resp:
                payload = _decode(resp.read())
        except _urlerror.HTTPError as exc:
            payload = _decode(exc.read())
            return self._from_peer(payload, fallback="remote_error")
        except _sec.HandoffSecurityError as exc:
            return self._security_error(exc)
        except _http_client.IncompleteRead as exc:
            return _result(
                "truncated", got=len(exc.partial or b""),
                notice=_notice("handoff.transport.truncated",
                               expect=-1, got=len(exc.partial or b"")))
        except _http_client.HTTPException as exc:
            if self._is_tls_error(exc):
                return self._tls_error(exc)
            return self._unreachable(exc)
        except (_urlerror.URLError, socket.timeout, TimeoutError,
                ConnectionError, OSError) as exc:
            if self._is_tls_error(exc):
                return self._tls_error(exc)
            return self._unreachable(exc)

        if not payload.get("ok"):
            return self._from_peer(payload, fallback="remote_error")
        return {
            "ok": True,
            "degraded": False,
            "peer": self.base_url,
            "protocol": payload.get("protocol"),
            "schema": _ckpt.SCHEMA,
            "received": payload.get("received") or {},
        }

    # 内部 ---------------------------------------------------------

    def _open(self, req):
        """统一出口：https 且配置了客户端证书/CA 时套自定义 SSLContext。

        自签场景用「固定信任」：``CERT_REQUIRED`` + 指定 cafile，关闭主机名校验。
        未配 CA 时保持 urllib 默认校验（系统 CA），绝不因为自签失败就明文重试。
        """
        ctx = None
        if (self.security is not None
                and req.full_url.lower().startswith("https://")):
            ctx = self.security.client_context()
        if ctx is None:
            return _urlrequest.urlopen(req, timeout=self.timeout)
        opener = _urlrequest.build_opener(
            _urlrequest.HTTPSHandler(context=ctx))
        return opener.open(req, timeout=self.timeout)

    @staticmethod
    def _is_tls_error(exc) -> bool:
        """从 urllib 包装里认出 TLS 失败：证书/握手错误不得归为「不可达」。"""
        if isinstance(exc, (ssl.SSLError, ssl.CertificateError)):
            return True
        reason = getattr(exc, "reason", None)
        if isinstance(reason, (ssl.SSLError, ssl.CertificateError)):
            return True
        text = str(exc).upper()
        return "SSL" in text or "CERTIFICATE_VERIFY_FAILED" in text

    def _tls_error(self, exc) -> dict:
        detail = "%s: %s" % (type(exc).__name__, exc)
        # 证书/握手失败是安全问题：不降级，不回退明文。
        return _result("tls_error", degraded=False, peer=self.base_url,
                       detail=detail,
                       notice=_notice("handoff.transport.tls_error",
                                      detail=detail))

    def _security_error(self, exc) -> dict:
        """本地安全配置错误（如 CA 文件缺失）：同样是显式失败。"""
        code = exc.code if exc.code in CODES else "remote_error"
        return _result(code, degraded=False, peer=self.base_url,
                       detail=exc.detail, notice=exc.notice)

    def _unreachable(self, exc) -> dict:
        detail = "%s: %s" % (type(exc).__name__, exc)
        return _result(
            "unreachable", degraded=True, local=True,
            peer=self.base_url, detail=detail,
            notice=_notice("handoff.transport.unreachable",
                           peer=self.base_url, err=detail))

    def _from_peer(self, payload: dict, *, fallback: str) -> dict:
        code = str(payload.get("code") or fallback)
        if code not in CODES:
            code = fallback
        detail = str(payload.get("detail") or payload.get("notice") or "")
        if code == "truncated":
            notice = _notice("handoff.transport.truncated",
                             expect=payload.get("expect", -1),
                             got=payload.get("got", -1))
        elif code == "protocol_mismatch":
            notice = _notice("handoff.transport.protocol_mismatch",
                             peer=payload.get("peer"),
                             expect=payload.get("expect", PROTOCOL_VERSION))
        elif code == "schema_mismatch":
            notice = _notice("handoff.transport.schema_mismatch", detail=detail)
        elif code == "auth_failed":
            notice = _notice("handoff.transport.auth_failed")
        elif code == "replay_rejected":
            notice = _notice("handoff.transport.replay_rejected")
        elif code == "tls_error":
            notice = _notice("handoff.transport.tls_error", detail=detail)
        else:
            notice = _notice("handoff.transport.remote_error", detail=detail)
        # 只有「不可达」才允许本机兜底；对端明确拒绝一律不降级。
        return _result(code, degraded=False, peer=self.base_url,
                       detail=detail, notice=notice)

# -*- coding: utf-8 -*-
"""跨设备会话交接的传输安全层：预共享密钥 + HMAC 签名 + 防重放 + 可选 TLS。

为什么单独成层
--------------
``core/handoff_transport`` 解决的是「包怎么从 A 到 B」，但它默认把端口开在
``127.0.0.1`` 且不鉴权——任何人只要能把包 POST 到端口，就能把上下文塞进别人的
agent。本模块给传输面补上**开端口的前提**，且全部使用标准库
（``hmac`` / ``hashlib`` / ``secrets`` / ``ssl``），零第三方依赖。

安全模型（默认最保守）
----------------------
1. **未配置 PSK**：保持 R136.53 的回环语义，只允许绑定回环地址；
   非回环地址直接拒绝启动（见 :class:`HandoffSecurity` 与 ``HandoffServer``）。
2. **配置 PSK**（``secrets.toml`` 的 ``[handoff] psk`` 或环境变量
   ``XLLY_HANDOFF_PSK``）：强制签名、时间窗、nonce 去重，三者缺一即拒收。
3. **TLS 默认关闭**：关闭时只应绑定回环或可信内网网段；开启需显式提供
   ``tls_cert`` / ``tls_key``（服务端）与 ``tls_ca``（客户端自签固定信任）。

签名口径
--------
::

    canonical = METHOD \n PATH \n TIMESTAMP \n NONCE \n SHA256(body).hex()
    signature = HMAC-SHA256(psk, canonical).hex()

请求头：

  · ``X-XLLY-Handoff-Auth``：签名方案版本（目前 ``v1``）
  · ``X-XLLY-Handoff-Ts``：Unix 秒
  · ``X-XLLY-Handoff-Nonce``：随机串（8–128 位 ``[A-Za-z0-9_-]``）
  · ``X-XLLY-Handoff-Sig``：上述 HMAC 十六进制

失败语义（均为**不降级**的数据/安全问题）
----------------------------------------
  · ``auth_failed``     签名缺失 / 版本不对 / 密钥不一致 / 正文被改；
  · ``replay_rejected`` 时间戳超出 ``±window`` 或 nonce 已用过；
  · ``tls_error``       证书加载失败 / 握手失败 / 证书校验失败。

密钥纪律：PSK 只参与 HMAC 计算，**绝不**进入日志、异常消息、``repr`` 或返回体；
异常里只出现「签名不一致」这类不含密钥原因的短语。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets as _secrets
import ssl
import threading
import time

#: 签名方案版本（与传输协议版本、检查点 schema 版本是三个维度）。
AUTH_VERSION = "v1"
HEADER_AUTH = "X-XLLY-Handoff-Auth"
HEADER_TS = "X-XLLY-Handoff-Ts"
HEADER_NONCE = "X-XLLY-Handoff-Nonce"
HEADER_SIG = "X-XLLY-Handoff-Sig"

#: 默认时间窗（秒）：允许 ±5 分钟时钟偏差。
DEFAULT_WINDOW = 300.0
#: nonce 缓存保留时长（秒）：需覆盖时间窗，否则窗口内重放仍可能漏过。
DEFAULT_NONCE_TTL = 900.0
#: nonce 长度与字符集上限：避免无界键把内存/磁盘撑爆。
_NONCE_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")

#: 回环地址集合（未配置鉴权时只允许这些）。``localhost`` 由本机解析。
_LOOPBACK_HOSTS = frozenset(("127.0.0.1", "::1", "localhost", "localhost.localdomain"))


def _msg(key: str, **kw) -> str:
    """取 i18n 文案；底座异常时退回 key，不让提示语失败拖垮安全校验。"""
    try:
        from ..i18n import t
        return t(key, **kw)
    except Exception:                                    # noqa: BLE001
        return key


def is_loopback(host: str) -> bool:
    """判断绑定地址是否回环；``0.0.0.0`` / 内网 IP 均返回 False。"""
    return str(host or "").strip().lower() in _LOOPBACK_HOSTS


# ── 异常：code 可直接映射到传输层失败码 ──────────────────────────

class HandoffSecurityError(Exception):
    """安全层统一异常：``code`` 是给调用方/传输层看的稳定失败码。"""

    code = "auth_failed"

    def __init__(self, detail: str = "", *, notice: str = ""):
        self.detail = str(detail)
        self.notice = notice or _msg("handoff.transport." + self.code,
                                     detail=self.detail)
        super().__init__(self.detail or self.code)


class AuthError(HandoffSecurityError):
    """鉴权失败（缺签名 / 签名错 / 版本不对）。"""
    code = "auth_failed"


class ReplayError(HandoffSecurityError):
    """防重放拒绝（时间戳越界 / nonce 复用）。"""
    code = "replay_rejected"


class TlsError(HandoffSecurityError):
    """TLS 配置或握手失败（证书缺失 / 载入失败 / 校验失败）。"""
    code = "tls_error"


class StoreError(HandoffSecurityError):
    """nonce 落盘失败：显式失败，不静默退化成「仅内存」。"""
    code = "remote_error"


# ── 签名 ──────────────────────────────────────────────────────────

def body_digest(body: bytes) -> str:
    """正文摘要：只签摘要，避免对大包做两次 HMAC。"""
    return hashlib.sha256(body or b"").hexdigest()


def canonical(method: str, path: str, ts, nonce: str, body: bytes) -> str:
    """规范串：方法 + 路径 + 时间戳 + nonce + 正文摘要，字段间用换行分隔。"""
    return "\n".join([
        str(method or "").upper(),
        str(path or ""),
        str(int(ts)),
        str(nonce or ""),
        body_digest(body),
    ])


def signature(psk: str, method: str, path: str, ts, nonce: str,
              body: bytes) -> str:
    """用预共享密钥算 HMAC-SHA256；没配密钥返回空串（调用方必须拒绝）。"""
    key = str(psk or "").encode("utf-8")
    if not key:
        return ""
    return hmac.new(key, canonical(method, path, ts, nonce, body).encode("utf-8"),
                    hashlib.sha256).hexdigest()


# ── nonce 去重缓存（内存 + 可选落盘）────────────────────────────

class NonceCache:
    """有界 nonce 缓存：默认只在内存；给了 ``path`` 就跨进程/重启落盘。

    落盘文件只含 ``nonce -> 过期时间``，不含密钥。文件损坏时按项目约定改名为
    ``<path>.corrupt-<ts>`` 后从空缓存继续，绝不覆盖原文件。
    """

    def __init__(self, path: str = "", ttl: float = DEFAULT_NONCE_TTL):
        self.path = os.path.abspath(str(path)) if str(path or "").strip() else ""
        try:
            self.ttl = max(1.0, float(ttl))
        except (TypeError, ValueError):
            self.ttl = DEFAULT_NONCE_TTL
        self._lock = threading.Lock()
        self._items: dict[str, float] = {}
        if self.path:
            self._load()

    # 读/写 -----------------------------------------------------

    def _load(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return
        except Exception:                                # noqa: BLE001
            self._quarantine()
            return
        if not isinstance(data, dict):
            self._quarantine()
            return
        now = time.time()
        self._items = {
            str(k): float(v) for k, v in data.items()
            if isinstance(v, (int, float)) and float(v) > now
        }

    def _quarantine(self) -> None:
        """损坏文件改名留档（不删除、不覆盖），然后从空缓存继续。"""
        try:
            os.replace(self.path, "%s.corrupt-%d" % (self.path, int(time.time())))
        except Exception:                                # noqa: BLE001
            pass

    def _persist(self) -> None:
        if not self.path:
            return
        from ..utils.io import save_json
        ok, why = save_json(self.path, dict(self._items), backup=False)
        if not ok:
            raise StoreError("nonce_store_write: %s" % why)

    def _prune(self, now: float) -> None:
        for key in [k for k, exp in self._items.items() if exp <= now]:
            self._items.pop(key, None)

    # 对外 -------------------------------------------------------

    def accept(self, nonce: str, *, now: float = None) -> None:
        """登记一个新 nonce；已存在且未过期则抛 :class:`ReplayError`。"""
        now = time.time() if now is None else float(now)
        with self._lock:
            self._prune(now)
            if self._items.get(nonce, 0.0) > now:
                raise ReplayError("nonce_reused")
            self._items[nonce] = now + self.ttl
            self._persist()


# ── 配置 ──────────────────────────────────────────────────────────

def _secrets_table(section: str) -> dict:
    """只读取 ``secrets.toml`` 的指定段；失败返回空表，绝不打印内容。"""
    try:
        from .. import config_loader as _cl
        loader = getattr(_cl, "_load_secrets", None)
        data = loader() if callable(loader) else {}
    except Exception:                                    # noqa: BLE001
        return {}
    table = data.get(section) if isinstance(data, dict) else None
    return table if isinstance(table, dict) else {}


class HandoffSecurity:
    """一次交接的安全配置，服务端与客户端共用。

    参数
    ----
    psk
        预共享密钥。为空且 ``require_auth=None`` 时表示「回环开放模式」。
    window
        时间窗（秒），默认 300；时间戳越界即按重放拒绝。
    nonce_path
        可选 nonce 落盘文件；为空则只用内存。
    tls_cert / tls_key
        服务端证书与私钥；两者同时给出才启用 TLS。
    tls_ca
        客户端固定信任的自签证书（``check_hostname=False`` + ``CERT_REQUIRED``）。
    tls_verify
        客户端未给 ``tls_ca`` 时是否走系统 CA；显式 ``False`` 才关闭校验。
    require_auth
        强制鉴权开关；``None`` 表示「配了 psk 就强制」。
    """

    def __init__(self, psk: str = "", *, window=DEFAULT_WINDOW,
                 nonce_ttl=DEFAULT_NONCE_TTL, nonce_path: str = "",
                 tls_cert: str = "", tls_key: str = "", tls_ca: str = "",
                 tls_verify: bool = True, require_auth=None):
        self.psk = str(psk or "").strip()
        try:
            self.window = max(1.0, float(window))
        except (TypeError, ValueError):
            self.window = DEFAULT_WINDOW
        self.tls_cert = str(tls_cert or "").strip()
        self.tls_key = str(tls_key or "").strip()
        self.tls_ca = str(tls_ca or "").strip()
        self.tls_verify = bool(tls_verify)
        self.require_auth = (bool(self.psk) if require_auth is None
                             else bool(require_auth))
        if self.require_auth and not self.psk:
            raise AuthError("missing_psk", notice=_msg(
                "handoff.transport.auth_required", host="?"))
        if bool(self.tls_cert) != bool(self.tls_key):
            raise TlsError("tls_keypair_incomplete", notice=_msg(
                "handoff.transport.tls_error",
                detail="tls_cert 与 tls_key 必须同时配置"))
        self.nonces = NonceCache(nonce_path, nonce_ttl)

    # 构造 -------------------------------------------------------

    @classmethod
    def from_env_or_secrets(cls, **overrides):
        """按「环境变量 > ``secrets.toml [handoff]`` > 默认值」装配。"""
        table = _secrets_table("handoff")

        def pick(env_key, sec_key, default=""):
            value = os.environ.get(env_key)
            if value is None or not str(value).strip():
                value = table.get(sec_key)
            if value is None or not str(value).strip():
                value = default
            return str(value).strip()

        kwargs = {
            "psk": pick("XLLY_HANDOFF_PSK", "psk", ""),
            "window": pick("XLLY_HANDOFF_AUTH_WINDOW", "window", DEFAULT_WINDOW),
            "nonce_ttl": pick("XLLY_HANDOFF_NONCE_TTL", "nonce_ttl",
                              DEFAULT_NONCE_TTL),
            "nonce_path": pick("XLLY_HANDOFF_NONCE_STORE", "nonce_store", ""),
            "tls_cert": pick("XLLY_HANDOFF_TLS_CERT", "tls_cert", ""),
            "tls_key": pick("XLLY_HANDOFF_TLS_KEY", "tls_key", ""),
            "tls_ca": pick("XLLY_HANDOFF_TLS_CA", "tls_ca", ""),
        }
        kwargs.update(overrides)
        return cls(**kwargs)

    # 展示 -------------------------------------------------------

    def __repr__(self) -> str:                          # 绝不回显 psk
        return ("HandoffSecurity(auth=%s, window=%ss, nonce_store=%s, tls=%s)"
                % (self.require_auth, int(self.window),
                   bool(self.nonces.path), self.tls_enabled))

    @property
    def tls_enabled(self) -> bool:
        return bool(self.tls_cert and self.tls_key)

    # TLS --------------------------------------------------------

    def server_context(self):
        """服务端 SSLContext；未启用 TLS 返回 ``None``。"""
        if not self.tls_enabled:
            return None
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        try:
            ctx.load_cert_chain(self.tls_cert, self.tls_key)
        except Exception as exc:                         # noqa: BLE001
            detail = "%s: %s" % (type(exc).__name__, exc)
            raise TlsError("cert_load_failed", notice=_msg(
                "handoff.transport.tls_error", detail=detail)) from None
        return ctx

    def client_context(self):
        """客户端 SSLContext；返回 ``None`` 表示走系统默认校验。

        自签证书走「固定信任」：``cafile`` 指向那把证书，``CERT_REQUIRED``，
        但关闭主机名校验（证书 CN/SAN 常是内网名，与既有 agents_lang 同口径）。
        """
        if self.tls_verify is False:
            return ssl._create_unverified_context()      # noqa: SLF001
        if not self.tls_ca:
            return None
        if not os.path.isfile(self.tls_ca):
            raise TlsError("ca_missing", notice=_msg(
                "handoff.transport.tls_error", detail="CA 证书不存在"))
        ctx = ssl.create_default_context(cafile=self.tls_ca)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_REQUIRED
        return ctx

    # 签名头 -----------------------------------------------------

    def sign_headers(self, method: str, path: str, body: bytes = b"",
                     *, ts=None, nonce=None) -> dict:
        """生成签名头；未启用鉴权返回空 dict（保持原协议）。"""
        if not self.require_auth:
            return {}
        ts = int(time.time()) if ts is None else int(ts)
        nonce = nonce or _secrets.token_hex(16)
        sig = signature(self.psk, method, path, ts, nonce, body)
        return {
            HEADER_AUTH: AUTH_VERSION,
            HEADER_TS: str(ts),
            HEADER_NONCE: str(nonce),
            HEADER_SIG: sig,
        }

    # 校验 -------------------------------------------------------

    def verify(self, method: str, path: str, headers, body: bytes = b"",
               *, now: float = None) -> dict:
        """校验签名 + 时间窗 + nonce；失败抛对应异常，成功返回元信息。"""
        if not self.require_auth:
            return {"auth": False}
        get = getattr(headers, "get", None)
        if not callable(get):
            raise AuthError("bad_headers")
        version = str(get(HEADER_AUTH) or "").strip()
        if version != AUTH_VERSION:
            raise AuthError("auth_version")
        sig = str(get(HEADER_SIG) or "").strip()
        nonce = str(get(HEADER_NONCE) or "").strip()
        raw_ts = str(get(HEADER_TS) or "").strip()
        if not sig:
            raise AuthError("missing_signature")
        if not _NONCE_RE.match(nonce):
            raise AuthError("bad_nonce")
        try:
            ts = int(raw_ts)
        except (TypeError, ValueError):
            raise AuthError("bad_timestamp") from None

        want = signature(self.psk, method, path, ts, nonce, body)
        if not want or not hmac.compare_digest(sig, want):
            raise AuthError("bad_signature")

        now = time.time() if now is None else float(now)
        if abs(now - ts) > self.window:
            raise ReplayError("stale_timestamp", notice=_msg(
                "handoff.transport.replay_rejected",
                window=int(self.window), detail="stale_timestamp"))

        try:
            self.nonces.accept(nonce, now=now)
        except ReplayError as exc:
            raise ReplayError(exc.detail or "nonce_reused", notice=_msg(
                "handoff.transport.replay_rejected",
                window=int(self.window),
                detail=exc.detail or "nonce_reused")) from None
        return {"auth": True, "ts": ts, "nonce": nonce}

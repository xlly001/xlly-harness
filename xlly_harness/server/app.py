"""XLLY 后端服务入口。"""

# [2026-10-11 修] 这个作用域里用了 _qnote(_e, ...) 但没绑定它 ——
# except 真触发时就是 NameError（静态扫描抓到 29 处，全在这一类）。
try:
    from ..quiet import note as _qnote
except Exception:                                    # pragma: no cover
    def _qnote(*_a, **_k):
        return None

from ..utils.os_compat import parse_port
import json
import os
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
from . import sse as sse_mod
from . import (routes_status, routes_sessions, routes_chat,
               routes_admin, routes_web, routes_logs, routes_quick,
               routes_workspaces, routes_webui, routes_jobs, routes_backups,
               routes_plugins, routes_plan, routes_git, routes_llm)
from ..i18n import t as _ti18n

# ── [2026-11-03 主动闸门接渠道] bus -> SSE 桥 ───────────────────────
# 触发引擎在进程内 publish bus 事件，而 `/v1/events/stream` 只读 server/sse 的
# 队列 —— 两套队列此前互不相通，主动提醒永远到不了界面。这里注册一个转发器，
# 只转发 `proactive`（其余 bus 事件保持原样，避免把电量/短信等内部事件刷到界面）。
# 转发器句柄在进程内保存，serve() 退出时注销（避免测试/重启用例之间串台）。
_PROACTIVE_FW = None
try:
    from ..events.bus import add_forwarder, remove_forwarder
    _PROACTIVE_FW = add_forwarder(
        lambda _ev: sse_mod.MANAGER.publish(_ev.kind, _ev.data),
        kinds=("proactive",))
except Exception as _e_fw:                                   # noqa: BLE001
    from ..quiet import note as _qnote_fw
    _qnote_fw(_e_fw, "server/app:proactive-sse-bridge")

# ── [2026-10-18 修·体检发现] 非 UTF-8 输出会让后端**启动即死** ──────────────
# 现场：`python run.py`（不经过 xlly.bat 的 PYTHONUTF8/PYTHONIOENCODING）在 GBK
# 环境里拉起后端，serve() 打 "✓ 服务已就绪" 抛 UnicodeEncodeError: 'gbk' codec
# can't encode '\u2713' → 父进程只看到「后端启动超时」，用户以为服务挂了。
# 日常走 xlly.bat 没事，但重定向进日志、计划任务、服务管理器全都会踩。
# 修法：只放宽**编码失败**的策略（不换码表，控制台照旧 GBK），编不出的字符
# 退化成 '?'，进程不再因为一句提示自杀。
try:                                                     # pragma: no cover
    import sys as _sys
    for _stream in (_sys.stdout, _sys.stderr):
        if _stream is not None and hasattr(_stream, "reconfigure"):
            _stream.reconfigure(errors="replace")
except Exception as _e:                                   # pragma: no cover
    _qnote(_e, "server/app.py:encoding-guard")


def _json(obj, code=200):
    if isinstance(obj, tuple):
        obj, code = obj
    return (code, "application/json; charset=utf-8",
            json.dumps(obj, ensure_ascii=False).encode("utf-8"))


# ── [2026-09-28 fix] 可选 token 鉴权 ─────────────────────────────
# 背景：服务 CORS 全开且 API 零鉴权，同网段任意设备可调 /v1/chat 操控手机。
# 方案：在 ~/.xlly_harness/config.toml 增加 [server] token = "xxx" 即启用；
# 未配置时行为不变（本机/信任局域网场景向后兼容）。进程启动时读取一次。
# 静态页面与 /health 豁免（页面本身无敏感数据）；API 必须携带
# X-XLLY-Token 头，或 Authorization: Bearer <token>。
# 【2026-10-23 D4.4】`?token=` 通道已删除，理由见 `_authorized`（:834-836）。
_TOKEN_CACHE = {"v": None, "loaded": False}

#: 请求体上限。[2026-10-05 硬化] 原来 _read_json 按 Content-Length **无上限**读入内存，
#: base64 解码后还要再翻几倍 —— 一个声明了巨大长度的请求就能把本服务的内存打满。
#: 注意 CORS 挡不住这类请求：CORS 只限制"能不能读响应"，不阻止请求被发出。
MAX_BODY_BYTES = 32 * 1024 * 1024


class _BodyTooLarge(Exception):
    """请求体超过 MAX_BODY_BYTES（由 do_POST 转成 413）。"""


_AUTH_EXEMPT = {"/", "/index.html", "/sw.js",
                "/favicon.ico", "/health",
                # [2026-10-11 新增] agent's lang 的两个口**不走**服务端 token：
                #   它们是设备之间的口，自带群口令 HMAC 签名 + 白名单 + fail-closed
                #   （没配群口令一律 401，见 routes_agents_lang）。
                #   为什么不复用 [server].token：那是**本机最高权限**的凭据
                #   （能调 /v1/tools/call 执行 run_shell），绝不能发给每一台设备。
                "/v1/agents/lang/message", "/v1/agents/lang/queue",
                # GET 面（[2026-10-11 补] 实测踩到）：do_GET 也会过一次 _authorized，
                # 漏了这两个就永远 401 —— hello 是有意的公开自我介绍（非敏感），
                # peers 自带群口令签名校验（见 routes_agents_lang.peers）。
                "/v1/agents/lang/hello", "/v1/agents/lang/peers"}

#: 浏览器跨源白名单（[server] cors_origins）。默认空 = **一个 CORS 头都不发**。
_CORS_CACHE = {"v": None, "loaded": False}


# ── [2026-10-23 D4.4] 速率限制 ─────────────────────────────
# 内存滑动窗口限速：按 (客户端IP, API大类前缀) 计数，超限回 429。
# 默认每 IP 每分钟 300 次（config [server] rate_per_min 可调）；
# 静态资源、/health 不参与计数（走 do_GET 的静态分支，不经过 API 段）。
#
# [2026-10-26 修·误伤] 服务默认只 bind 127.0.0.1（见 routes_mode.py，
# 0.0.0.0/:: 也会被强制改回回环），外部设备根本连不进来——于是这个桶
# 实际只会计数「本机 TUI 自己打本机 server」：侧栏刷新、事件 SSE 重连、
# 任务面板轮询都在 /v1 一个大桶里，活跃时 300/min 很容易打满，界面
# 随即弹「请求过于频繁」。所以默认**豁免受信来源**：本机回环/本机网卡地址，
# 以及「同一局域网的其他设备（如连同一 WiFi 的手机 App）」与
# config [server] rate_limit_allow_cidrs 显式指定的网段——这些都是「自己人」，
# 高频轮询/事件流不应被打 429。非受信（陌生外网）来源仍在下面正常限流。
# 需要连本机/局域网也限流（安全测试/特殊加固）时设
# config [server] rate_limit_localhost = true。
_RATE_CACHE = {"window": {}, "per_min": None, "limit_local": None,
               "loaded": False, "local_ips": None,
               "local_subnets": None, "allow_cidrs": None}


def _rate_settings():
    """返回 (per_min, limit_local)；limit_local=True 时本机也参与限流。"""
    if _RATE_CACHE["loaded"]:
        return _RATE_CACHE["per_min"], _RATE_CACHE["limit_local"]
    try:
        from .. import config_loader
        cfg = config_loader.load() or {}
        srv = cfg.get("server") or {}
        v = int(srv.get("rate_per_min") or 300)
        _RATE_CACHE["per_min"] = max(10, min(100000, v))
        _RATE_CACHE["limit_local"] = bool(srv.get("rate_limit_localhost"))
    except Exception:
        _RATE_CACHE["per_min"] = 300
        _RATE_CACHE["limit_local"] = False
    _RATE_CACHE["loaded"] = True
    return _RATE_CACHE["per_min"], _RATE_CACHE["limit_local"]


def _rate_per_min():
    return _rate_settings()[0]


def _local_ip_set():
    """本机地址集合：回环 + 全部网卡 IP（缓存）。

    本机进程用「本机局域网 IP」连自己时，client_address 会是那块网卡的
    地址而非 127.0.0.1（例如 TUI 配成连 192.168.1.10:8765），所以不能只
    认 127.*；getaddrinfo(主机名) 列网卡，UDP 连通法兜底拿到默认出口 IP。
    其他设备连进来时 client_address 是对端地址，绝不会落进这个集合。
    """
    if _RATE_CACHE["local_ips"] is not None:
        return _RATE_CACHE["local_ips"]
    ips = {"127.0.0.1", "::1"}
    try:
        import socket as _sock
        try:
            for info in _sock.getaddrinfo(_sock.gethostname(), None):
                ips.add(info[4][0])
        except Exception:
            pass
        try:
            s = _sock.socket(_sock.AF_INET, _sock.SOCK_DGRAM)
            try:
                s.connect(("8.8.8.8", 80))   # 不真发包，只为解析默认出口 IP
                ips.add(s.getsockname()[0])
            finally:
                s.close()
        except Exception:
            pass
    except Exception:
        pass
    _RATE_CACHE["local_ips"] = ips
    return ips


def _is_local_ip(ip):
    """回环或本机网卡地址 → True。"""
    if not ip or ip == "?":
        return False
    ip = str(ip)
    if ip.startswith("::ffff:"):
        ip = ip[7:]
    if ip.startswith("127.") or ip == "::1":
        return True
    return ip in _local_ip_set()


def _local_networks():
    """本机所在 IPv4 网段集合（按 /24 近似）：用于豁免「同一局域网的其他设备」
    （如连同一 WiFi 的手机 App）。只在非严格模式下启用。

    取本机所有非回环 IPv4 网卡地址，取前 24 位作为网段。家庭/办公 WiFi
    几乎都是 /24，足以覆盖「手机连自家服务」的场景。需要更精确或跨网段时
    用 config [server] rate_limit_allow_cidrs 显式指定。
    """
    if _RATE_CACHE.get("local_subnets") is not None:
        return _RATE_CACHE["local_subnets"]
    nets = set()
    try:
        import socket as _sock
        ips = set()
        try:
            for info in _sock.getaddrinfo(_sock.gethostname(), None):
                ips.add(info[4][0])
        except Exception:
            pass
        try:
            s = _sock.socket(_sock.AF_INET, _sock.SOCK_DGRAM)
            try:
                s.connect(("8.8.8.8", 80))   # 不真发包，只为解析默认出口 IP
                ips.add(s.getsockname()[0])
            finally:
                s.close()
        except Exception:
            pass
        for ip in ips:
            if "." not in ip:
                continue
            if ip.startswith("127.") or ip.startswith("169.254."):
                continue
            try:
                a, b, c, _d = (int(x) for x in ip.split("."))
            except Exception:
                continue
            nets.add(((a << 24) | (b << 16) | (c << 8)) & 0xFFFFFF00)
    except Exception:
        pass
    _RATE_CACHE["local_subnets"] = list(nets)
    return _RATE_CACHE["local_subnets"]


def _allow_cidrs():
    """config [server] rate_limit_allow_cidrs：逗号分隔 CIDR，视为受信、不限流。"""
    if _RATE_CACHE.get("allow_cidrs") is not None:
        return _RATE_CACHE["allow_cidrs"]
    out = []
    try:
        from .. import config_loader
        cfg = config_loader.load() or {}
        raw = (cfg.get("server") or {}).get("rate_limit_allow_cidrs") or ""
        for piece in str(raw).split(","):
            piece = piece.strip()
            if not piece:
                continue
            if "/" in piece:
                base, pref = piece.split("/", 1)
                try:
                    pref = int(pref)
                except Exception:
                    continue
            else:
                base, pref = piece, 32
            octs = base.split(".")
            if len(octs) != 4:
                continue
            try:
                addr = ((int(octs[0]) << 24) | (int(octs[1]) << 16) |
                        (int(octs[2]) << 8) | int(octs[3]))
                pref = max(0, min(32, pref))
            except Exception:
                continue
            mask = ((0xFFFFFFFF << (32 - pref)) & 0xFFFFFFFF) if pref else 0
            out.append((addr & mask, mask))
    except Exception:
        pass
    _RATE_CACHE["allow_cidrs"] = out
    return out


def _is_trusted_peer(ip):
    """受信来源：本机回环 / 本机网卡 / 同一局域网设备 / 显式信任网段。

    仅当 rate_limit_localhost=false（默认）时由 _rate_check 用于豁免；
    rate_limit_localhost=true 时 _rate_check 不会调用本函数（连本机也限流）。
    """
    if not ip or ip == "?":
        return False
    ip = str(ip)
    if ip.startswith("::ffff:"):
        ip = ip[7:]
    if _is_local_ip(ip):
        return True
    if "." not in ip:
        return False
    try:
        a, b, c, d = (int(x) for x in ip.split("."))
    except Exception:
        return False
    addr = (a << 24) | (b << 16) | (c << 8) | d
    if (addr & 0xFFFFFF00) in _local_networks():
        return True
    for (cnet, cmask) in _allow_cidrs():
        if addr & cmask == cnet:
            return True
    return False


def _rate_bucket(key):
    """滑动窗口：返回 (ok, remain, retry_after_s)。窗口 60s。"""
    now = time.time()
    per_min = _rate_per_min()
    with _RATE_LOCK:
        win = _RATE_CACHE["window"]
        if len(win) > 50000:            # 防止长期运行内存膨胀：清掉过期桶
            cutoff = now - 120
            for k in [k for k, v in win.items() if v[-1] < cutoff]:
                win.pop(k, None)
        hist = win.get(key, [])
        hist = [t for t in hist if t > now - 60]
        if len(hist) >= per_min:
            win[key] = hist
            retry = int(60 - (now - hist[0])) + 1
            return False, 0, max(1, retry)
        hist.append(now)
        win[key] = hist
        return True, per_min - len(hist), 0


_RATE_LOCK = threading.RLock()


def _rate_check(self, p):
    """API 限速检查：超限回 429。返回 True=放行。

    注意：放行分支**不能**在这里 send_header —— `send_response` 尚未调用，
    send_header 会把头写进响应缓冲导致 http.client 把第一行当头状态行
    （实测 BadStatusLine）。额度记到 self._rate_remain，由 _send 统一输出。
    """
    try:
        ip = self.client_address[0] or "?"
        if str(ip).startswith("::ffff:"):
            ip = str(ip)[7:]
    except Exception:
        ip = "?"
    if p.startswith("/v1/agents/lang/"):
        # 设备互联口走群口令 + 白名单，本机/设备间低频互调，不参与普通限速
        return True
    per_min, limit_local = _rate_settings()
    # 非严格模式：读接口（GET/HEAD）不参与限速。
    # 活跃会话的 UI 在自家轮询状态、SSE 事件流重连、聊天长轮询、日志尾随时会高频
    # 打 GET；这些路径前缀都是 /v1/*，一旦后端不在本机/局域网（比如桌面版连远端部署、
    # 或手机 App 走公网），所有 GET 会全部落到同一个 (ip, "v1") 桶里，轻松超过 300/min
    # → 429「请求过于频繁」→ 正在跑的 agent 会话被直接掐断。读接口只返回数据、不改
    # 状态，放开限速不会带来写操作滥用风险；真正要拦的写/动作（POST 发起对话、工具
    # 调用、删除…）仍走下面的桶正常限流。严格模式（rate_limit_localhost=true）下读
    # 接口也照限，安全测试不变。
    if not limit_local and str(getattr(self, "command", "")).upper() in ("GET", "HEAD"):
        self._rate_remain = per_min
        return True
    if not limit_local and _is_trusted_peer(ip):
        # 受信来源（本机回环 / 本机网卡 / 同一局域网设备 / 显式信任网段）
        # 高频轮询、事件 SSE 重连、任务面板刷新都不计数 —— 否则界面/手机 App
        # 自己会被打出 429「请求过于频繁」，活跃会话直接被掐断。非受信来源
        # 仍在下面正常限流。
        self._rate_remain = per_min
        return True
    key = (ip, p.split("/")[1] if p.count("/") >= 1 else p)
    ok, remain, retry = _rate_bucket(key)
    self._rate_remain = remain
    if not ok:
        try:
            self.send_response(429)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Retry-After", str(retry))
            self.send_header("X-RateLimit-Remaining", "0")
            body = json.dumps({"error": _ti18n("api.rate_limited"),
                               "retry_after": retry}, ensure_ascii=False)
            self.send_header("Content-Length", str(len(body.encode("utf-8"))))
            self.end_headers()
            self.wfile.write(body.encode("utf-8"))
        except Exception:
            pass
        return False
    return True


def _cors_allow(origin):
    """返回该回给浏览器的 Access-Control-Allow-Origin 值；空串表示不发 CORS 头。

    [2026-10-05 安全修复] 本服务原来在三处无条件发 `Access-Control-Allow-Origin: *`
    （通用响应、对话 SSE、事件 SSE）。而网关虽然收紧了 CORS，却会把**上游响应头原样透传** ——
    于是任意网页仍能用**简单请求**（GET，无需预检）读走响应，包括 /v1/web/config
    （里面有模型 API Key）。本服务与控制台同源，本来不需要 CORS；
    要跨源接入必须在 config.toml 的 `[server] cors_origins` 里显式列出（写 "*" 才全放行）。
    """
    if not origin:
        return ""
    if not _CORS_CACHE["loaded"]:
        try:
            from .. import config_loader
            cfg = config_loader.load() or {}
            raw = (cfg.get("server") or {}).get("cors_origins") or []
            _CORS_CACHE["v"] = [str(x).strip() for x in raw if str(x).strip()] \
                if isinstance(raw, list) else []
        except Exception:
            _CORS_CACHE["v"] = []
        _CORS_CACHE["loaded"] = True
    for o in _CORS_CACHE["v"]:
        if o == "*":
            return "*"
        if o.rstrip("/").lower() == origin.rstrip("/").lower():
            return origin
    return ""

# 允许直接当静态资源下发的后缀（含页面与资源）
_STATIC_SUFFIXES = (".html", ".css", ".js", ".json", ".svg", ".png",
                    ".jpg", ".jpeg", ".ico", ".webmanifest", ".map", ".txt")

# [2026-11-11 修·静态 MIME] 扩展名 → Content-Type 的显式映射。
# 不用 mimetypes：Windows 上它会读注册表，.js 有时被映射成 text/plain，
# 结果随机器而变、无法复现。未知扩展名回落 application/octet-stream。
_STATIC_CTYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".map": "application/json; charset=utf-8",
    ".webmanifest": "application/manifest+json; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".xml": "application/xml; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".wasm": "application/wasm",
}


def _static_ctype(path):
    """按扩展名给出静态资源的 Content-Type（未知回落 octet-stream）。

    [2026-11-11 修·静态 MIME] 原先 _serve_static 只认 html/js/css/json/svg，
    其余一律 text/plain：`.png`/`.ico` 会被浏览器当文本（_send 带
    X-Content-Type-Options: nosniff 时直接不渲染成图），`.webmanifest` 解析失败，
    `.map` 当不成 JSON。按真实类型下发，图片/图标/清单/字体才显示得出来。
    """
    return _STATIC_CTYPES.get(os.path.splitext(path)[1].lower(),
                              "application/octet-stream")


def _static_root():
    """web/static 目录绝对路径（延迟导入，避免循环依赖）。"""
    from . import static_dir
    return os.path.abspath(static_dir())


def _resolve_static(rel):
    """把相对路径解析成 static 目录下的真实文件路径。

    返回绝对路径；越界（.. 逃逸）或文件不存在时返回 None。
    [2026-09-30 fix] 统一做越界校验，避免页面白名单和 /static/ 两条路各写一套。
    """
    if not rel:
        return None
    rel = rel.lstrip("/")
    parts = [x for x in rel.split("/") if x not in ("", ".")]
    if any(x == ".." for x in parts):
        return None
    root = _static_root()
    fp = os.path.abspath(os.path.join(root, *parts))
    if fp != root and not fp.startswith(root + os.sep):
        return None
    return fp if os.path.isfile(fp) else None


def _is_static_page(p):
    """判断路径是否是 web/static 下真实存在的静态页面。

    [2026-09-30 fix] 原来页面名单写死成
    {app,manage,events,traces,workflows}.html，每加一个页面都得改服务器代码，
    漏写就 404。改成按目录自动发现：凡是 static 下真实存在的 .html 都认。

    [2026-10-04] web/static 已随「只保留 saas 版 Web」删除；目录不存在时
    本函数自然全部返回 False，调用方会走 _web_moved() 给出迁移说明。
    """
    if not p or p == "/":
        return True
    if not p.lower().endswith(".html"):
        return False
    return _resolve_static(p) is not None


def _server_token():
    # [2026-10-11 修] 优先读**环境变量**：公网绑定时用 systemd 的 Environment 注入，
    # 不再把令牌写进**共享的** config.toml —— 写进去会让同一数据根下 CLI 临时
    # 拉起的 8765 后端也要求令牌，而旧客户端不发这个头，表现为 SSH 里敲什么都
    # 「未授权：缺少或错误的访问令牌」（实测踩到）。环境变量只影响这一个进程。
    _env = (os.environ.get("XLLY_TOKEN")
            or os.environ.get("XLLY_SERVER_TOKEN") or "").strip()
    if _env:
        return _env
    if not _TOKEN_CACHE["loaded"]:
        try:
            from .. import config_loader
            cfg = config_loader.load() or {}
            _TOKEN_CACHE["v"] = ((cfg.get("server") or {}).get("token") or "").strip()
        except Exception:
            _TOKEN_CACHE["v"] = ""
        _TOKEN_CACHE["loaded"] = True
    return _TOKEN_CACHE["v"]


#: 路由族未命中哨兵（`_get_*` 返回它表示继续往下走）
_NO_ROUTE = object()


def _rewrite_api_path(p: str, post: bool = False) -> str:
    """兼容旧路径：/api/X -> /v1/X，只保留"目标与 /v1/X 不同"的特例。

    【2026-10-05 修】这里原来是一张**手写表**，外加一行算了就丢掉的
    `_ = p[len("/api/"):]`（从没赋回 p）—— 后果是只有表里那几个路径能从
    **直连 agent** 的客户端访问，其余一律 404。实测（隔离实例、不经网关）：
      /api/status 200 · /api/plan/pending 200 · /api/jobs 200
      /api/backups 404 · /api/plugins 404 · /api/web/presets 404 · /api/tools 404
      /api/health 404 · /api/memory/episodes 404
    也就是"同一套接口，走网关能用、直连不能用"—— 两条路行为不一致，早晚咬人。
    （同一批注释里曾把 jobs 那次的 404 归因成"Web 一律走 /api/*、别名漏了"，
     那是**误诊**：Web 流量走 Go 网关，网关自己把 /api/* 映射成 /v1/*
     —— 见 gateway/internal/server/server.go 的 handleAPI，Web 从不经过这里。）
    """
    if not p.startswith("/api/"):
        return p
    # 旧名指 SSE 流，不是 /v1/events
    _special = {"/api/events": "/v1/events/stream"}
    if post:
        # POST 侧另有两条旧名（send/clear），目标与 /v1/X 不同
        _special.update({"/api/send": "/v1/chat",
                         "/api/clear": "/v1/sessions/clear"})
    return _special.get(p) or ("/v1/" + p[len("/api/"):])


# [2026-11-11 修·空响应] do_GET / do_POST 的顶层异常兜底。
#
# 旧行为：这两个入口**没有** try/except。任何一个 `_post_*` / `_get_*` 里漏出来的
# 异常都会被 socketserver 打到 stderr（一份 traceback），然后**直接关连接**——
# 客户端拿到的是空响应（http.client 的 `RemoteDisconnected`，没有状态码），
# 前端把它显示成「网络异常，无法连接网关」并点亮离线横幅，真实原因只躺在
# 服务端日志里。实测能稳定复现：POST JSON `null` / `"x"` / `[]` 去打
# /v1/chat 之类的接口，后端在 `payload.get(...)` 上抛 AttributeError。
#
# 用装饰器而不是把函数体包进 try：路由清单工具（tests/routes_smoke_test.py）
# 按 do_GET 到 do_POST 之间的源码片段抽 /v1 字面量路由，函数体形状不能变；
# 装饰器只加一行，函数体逐字不动。
def _http_guard(fn):
    """把未捕获异常变成结构化 500（堆栈只记服务端），响应已开始时只关连接。"""

    def wrapper(self, *a, **kw):
        # 每个请求独立：keep-alive 下同一 Handler 实例会连续处理多个请求，
        # 上一次的"已发头"绝不能影响这一次的兜底判断。
        self._headers_sent = False
        try:
            return fn(self, *a, **kw)
        except (BrokenPipeError, ConnectionResetError):
            # 客户端先走了（刷新/关页/网关超时）：不算服务端错误，静默收尾
            self.close_connection = True
            return None
        except Exception as exc:                      # noqa: BLE001
            self._server_error(fn.__name__, exc)
            return None

    wrapper.__name__ = getattr(fn, "__name__", "handler")
    wrapper.__doc__ = fn.__doc__
    return wrapper


class Handler(BaseHTTPRequestHandler):
    # [2026-10-01 stepC] 默认 HTTP/1.0 会让浏览器把 event-stream 攒满才给，
    # 且无 Content-Length 时响应边界无法界定。升到 1.1，配合 SSE 的
    # Connection: close 才能逐帧到达。（本类其余代码一行未动）
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _cors_headers(self):
        """按白名单决定要不要发 CORS 头（默认不发，见模块级 _cors_allow 的注释）。"""
        try:
            origin = self.headers.get("Origin") or ""
        except Exception:
            origin = ""
        allowed = _cors_allow(origin)
        if not allowed:
            return
        try:
            self.send_header("Access-Control-Allow-Origin", allowed)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-XLLY-Token, Authorization")
            self.send_header("Access-Control-Allow-Methods", "GET,POST,DELETE,OPTIONS")
        except Exception as _e:
            _qnote(_e, "server/app.py:157")

    def _send(self, code, ctype, body):
        # [2026-10-11 修·真 bug] 原来直接 `len(body)` + `wfile.write(body)`：
        # 传 str 时（很多调用点都是 `json.dumps(...)`）二进制 wfile 会抛 TypeError，
        # 而异常正好被下面的 except 吞掉 —— 于是**头已经发出去、body 是空的**，
        # 客户端看到 `IncompleteRead`/空响应（实测：新加的 403 就这样）。
        # 这里统一按 UTF-8 编码后再算长度，str/bytes 都吃。
        if isinstance(body, str):
            body = body.encode("utf-8")
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            # [2026-10-23 D4.4] 安全响应头：统一加防嗅探/点击劫持/泄露头。
            # X-Content-Type-Options 对 SSE 也无害；CSP 只对 HTML 页生效。
            self.send_header("X-Content-Type-Options", "nosniff")
            if ctype.startswith("text/html"):
                self.send_header("X-Frame-Options", "SAMEORIGIN")
                self.send_header("Content-Security-Policy",
                                 "default-src 'self'; "
                                 "img-src 'self' data:; "
                                 "style-src 'self' 'unsafe-inline'; "
                                 "script-src 'self' 'unsafe-inline'")
            self.send_header("Referrer-Policy", "no-referrer")
            rem = getattr(self, "_rate_remain", None)
            if rem is not None:
                self.send_header("X-RateLimit-Remaining", str(rem))
            self._cors_headers()
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "server/app:62")

    def end_headers(self):
        # [2026-11-11] 记录"响应头已经发出去"，供 _server_error 判断还能不能写
        # 第二个响应。放在 end_headers 里覆盖所有出口：_send、SSE 的
        # _sse_turn/_sse_generic/_sse_superagent、/v1/chat/completions 的流式
        # 分支、/v1/workspaces/raw 的图片字节流都是手写 send_response 的。
        self._headers_sent = True
        return super().end_headers()

    def _server_error(self, where, exc):
        """未捕获异常的统一出口：500 回给客户端，堆栈只进服务端 stderr。

        [2026-11-11 修] 两件事必须同时成立：
          1. 客户端**不能**再收到空响应（否则界面报"网络异常"，与真实原因无关）；
          2. 异常原文/堆栈**不能**回给客户端（错误页泄露内部信息）。
        所以 HTTP 侧只给通用文案 + 定位用的入口名，堆栈打到 stderr（服务端日志）。
        """
        try:
            import traceback
            sys.stderr.write("[错误] HTTP %s 处理异常（已回 500，堆栈仅记服务端）：%r\n"
                             % (where, exc))
            traceback.print_exc(file=sys.stderr)
        except Exception:
            pass
        if getattr(self, "_headers_sent", False):
            # SSE / 原始字节流已经发了头和部分 body：绝不能追加第二个响应，
            # 那会让客户端收到串在一起的垃圾帧。关连接让流按"边界结束"收尾。
            self.close_connection = True
            return
        try:
            self._send(500, "application/json; charset=utf-8", json.dumps({
                "error": _ti18n("server.error.internal"),
                "handler": where,
            }, ensure_ascii=False).encode("utf-8"))
        except Exception:
            self.close_connection = True

    def _read_json(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except Exception:
            n = 0
        if n <= 0:
            return {}
        if n > MAX_BODY_BYTES:
            # 不读进来，直接让调用方回 413（并关连接，丢掉未读的请求体）
            self.close_connection = True
            raise _BodyTooLarge(n)
        body = self.rfile.read(n)
        try:
            return json.loads(body.decode("utf-8"))
        except Exception:
            return {}

    def _is_loopback_client(self):
        """请求是否来自本机回环。

        [2026-10-10 新增] 用于「未配 token」时的边界收敛。判不出来时返回 False
        （fail-closed）：`/v1/tools/call` 能执行 run_shell / write_file，
        把"判不出来"当成"是自己人"等于把这层闸门白送。
        """
        try:
            host = str(self.client_address[0] or "")
        except Exception:
            return False
        if host.startswith("::ffff:"):          # IPv4-mapped IPv6
            host = host[7:]
        return host in ("127.0.0.1", "::1", "localhost") or host.startswith("127.")

    def _host_allowed(self):
        """Host 头白名单校验（满分计划 D4.4）——防 DNS rebinding / host header 攻击。

        规则：
          · Host 缺失或空 → 拒绝（HTTP/1.0 裸请求默认按拒绝处理，fail-closed）；
          · Host 是回环（127.0.0.1 / localhost / ::1 / 127.x）→ 放行；
          · 其余 Host 必须在 config `[server] allowed_hosts` 显式列出；
          · 白名单匹配忽略大小写与结尾端口。
        返回 True=放行；False=拒绝。
        """
        try:
            host = (self.headers.get("Host") or "").strip()
        except Exception:
            return False
        if not host:
            return False
        # 去掉端口（IPv6 的 [::1]:8765 也正确处理）
        h = host.lower()
        if h.startswith("["):
            # [::1]:port
            end = h.find("]")
            if end == -1:
                return False
            bare = h[1:end]
        else:
            # host:port —— 只从右侧切一次：IPv4 的 127.0.0.1 里也有冒号
            # （若 split(":")[0] 会把 127.0.0.1 截成 "127"，误伤本机请求）
            bare = h.rsplit(":", 1)[0] if ":" in h else h
        if bare in ("127.0.0.1", "localhost", "::1") or bare.startswith("127."):
            return True
        try:
            from .. import config_loader
            cfg = config_loader.load() or {}
            allowed = (cfg.get("server") or {}).get("allowed_hosts") or []
            for a in allowed:
                a = str(a).strip().lower()
                if a and (a == bare or a == h or a == (h + ":")):
                    return True
        except Exception:
            return False
        return False

    def _host_check(self):
        """请求入口统一 Host 白名单检查；未通过直接回 421 并关连接。"""
        if not self._host_allowed():
            try:
                self.send_response(421)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", "0")
                self.end_headers()
            except Exception:
                pass
            return False
        return True

    #: 远程（非回环）唯一放行的路径前缀。
    # [2026-10-11 安全加固] 云主机把服务挂到公网时，**整台 API**（/v1/tools/call 能执行
    # run_shell、/v1/chat 能花你的钱）本来只靠一个令牌守着；令牌一旦被嗅探/日志泄漏，
    # 等于把 shell 交出去。这里改成"远程只有设备互联口"：
    #   · 设备互联口（/v1/agents/lang/*）自带**群口令 HMAC 签名 + 白名单**，不依赖服务端令牌；
    #   · 其余 /v1/* 一律**只认回环**（想远程用就 SSH 隧道，或自己显式开 XLLY_REMOTE_API=1）。
    # 默认生效（fail-closed），需要放开时用环境变量明确表示。
    _REMOTE_OK_PREFIX = ("/v1/agents/lang/",)
    _REMOTE_OK_EXACT = ("/health", "/favicon.ico", "/", "/index.html", "/sw.js")

    def _remote_allowed(self, p) -> bool:
        """非回环客户端能不能碰这个路径（默认：只能碰设备互联口）。"""
        if self._is_loopback_client():
            return True
        if str(os.environ.get("XLLY_REMOTE_API") or "") == "1":
            return True                     # 明确要求"整台 API 对外"（风险自负）
        if p in self._REMOTE_OK_EXACT:
            return True
        return any(p.startswith(pre) for pre in self._REMOTE_OK_PREFIX)

    def _origin_cross_site(self):
        """这次请求是不是**跨站浏览器**发来的（有 Origin 且与 Host 不同源）。

        [2026-10-15 修·实跑发现] `_authorized` 只看"归属"（回环 / 令牌），不看
        Origin。而"未配 token 即信任回环"意味着：用户访问的**任意网页**都能用
        免预检的简单 POST 打到 `/v1/tools/call`（= run_shell），这是 drive-by
        RCE 的经典形态。Go 网关那边有 `CheckOrigin`（还有跨站测试守着），
        Python 这个 8765 直连面此前没有。

        口径（与网关一致）：无 Origin 放行（CLI / 桌面 wui / 手机原生客户端本来
        就不带）；有 Origin 必须与 Host 同源；`Origin: null`（沙箱 iframe、file://）
        一律按跨站处理。
        """
        origin = (self.headers.get("Origin") or "").strip()
        if not origin:
            return False
        if origin.lower() == "null":
            return True
        host = (self.headers.get("Host") or "").strip()
        try:
            from urllib.parse import urlsplit
            return (urlsplit(origin).netloc or "") != host
        except Exception:
            return True

    def _authorized(self, p):
        """[2026-09-28 fix] API 鉴权检查。

        [2026-10-15 加固] 补 Origin 校验：跨站浏览器请求**不许**走"回环信任"
        那条路（见 `_origin_cross_site`）。同源页面、CLI、wui、手机端行为不变。

        [2026-10-10 修] 原来「未配置 token 恒为 True（向后兼容）」——那条兼容
        在 HTTP 面留了个洞：`/v1/tools/call` 直接进 registry.execute，默认档下        `decide()` 返回 allow，**不弹审批**，于是任何本机网页/进程都能执行全部
        已注册工具（含 run_shell）。绑定地址又能用 XLLY_HOST / --host 改，
        项目自己的引导文案还在建议 `--host 0.0.0.0`。
        现在改成：没配 token 时只信任**回环**来源；非回环必须有 token。
        本机自用的默认体验一丝不变。

        [2026-10-11 加固] 再加一层**面**的限制：非回环只准碰设备互联口（见
        `_remote_allowed`）—— 令牌只是第二道门，不再是唯一那道。
        """
        if not self._remote_allowed(p):
            return False
        tok = _server_token()
        if not tok:
            # [2026-10-15 加固] 跨站浏览器请求不许走"回环信任"这条路
            if self._origin_cross_site():
                return False
            return self._is_loopback_client()
        if (p in _AUTH_EXEMPT or p.startswith("/static/")
                or p == "/health" or _is_static_page(p)):
            return True
        got = self.headers.get("X-XLLY-Token") or ""
        if not got:
            auth = self.headers.get("Authorization") or ""
            if auth.startswith("Bearer "):
                got = auth[len("Bearer "):]
        # [2026-10-23 D4.4] 删除 ?token= 查询参数承载：token 进 URL 会留在
        # 浏览器历史、Referer 与访问日志里。SSE 客户端可用 EventSource 无法带
        # 自定义头的限制由两条头通道覆盖（X-XLLY-Token / Authorization）。
        # 常量时间比较，避免用响应时间逐字符试探令牌（本服务可执行工具）。
        import hmac as _hmac
        if not got or not tok:
            return False
        return _hmac.compare_digest(got.encode("utf-8"), tok.encode("utf-8"))

    def _deny(self):
        # [2026-10-15] 跨站被拒时给**可区分**的 403：401 会让人以为"钥匙不对"，
        # 而实际是"这个来源根本不许访问"。
        if self._origin_cross_site():
            self._send(403, "application/json; charset=utf-8", json.dumps(
                {"error": _ti18n("app.deny.cross_site")},
                ensure_ascii=False).encode("utf-8"))
            return
        self._send(401, "application/json; charset=utf-8", json.dumps(
            {"error": _ti18n("app.deny.unauthorized")},
            ensure_ascii=False).encode("utf-8"))

    def do_OPTIONS(self):
        if not self._host_check():
            return
        self._send(204, "text/plain", b"")

    # ── GET ───────────────────────────────────
    @_http_guard
    def do_GET(self):
        if not self._host_check():
            return
        u = urlparse(self.path)
        p = u.path
        qs = parse_qs(u.query)
        # [2026-10-11 加固] GET 面原来完全不设门（只有 POST 走 _authorized）——
        # 公网口上 /v1/status、/v1/sessions、/v1/tools 这些读接口就这么露着。
        # 现在同样按 `_remote_allowed` 收窄：远程只能碰设备互联口 + 几个静态口。
        if not self._remote_allowed(p):
            return self._send(403, "application/json; charset=utf-8",
                              json.dumps({"error": _ti18n("app.remote.not_open"),
                                          "hint": _ti18n("app.remote.hint")},
                                         ensure_ascii=False))

        # 兼容旧路径：/api/* -> /v1/*（特例表见 _rewrite_api_path）
        p = _rewrite_api_path(p)
        if self._get_static(p):
            return

        # ── API 鉴权（[2026-09-28 fix]，静态资源已在上方豁免）──
        if not self._authorized(p):
            return self._deny()
        if not _rate_check(self, p):
            return

        # ── API v1 ──
        _r = self._get_status(p, qs)
        if _r is not _NO_ROUTE:
            return _r
        _r = self._get_workspace(p, qs)
        if _r is not _NO_ROUTE:
            return _r
        _r = self._get_events(p, qs)
        if _r is not _NO_ROUTE:
            return _r
        _r = self._get_ops(p, qs)
        if _r is not _NO_ROUTE:
            return _r
        _r = self._get_memory(p, qs)
        if _r is not _NO_ROUTE:
            return _r
        _r = self._get_chat(p, qs)
        if _r is not _NO_ROUTE:
            return _r

        self._send(404, "text/plain", b"not found")

    def _get_static(self, p) -> bool:
        """静态资源（鉴权前豁免）：首页/sw.js/static/favicon；返回 True=已响应。"""
        if p == "/":
            # [2026-10-04] 唯一保留的 Web 是 xlly-saas（Vue + Go 网关，默认 8780）。
            # 本服务自带的 stdlib Web（web/static）已删除，所以当 index.html
            # 不存在时不再返回裸 404，而是给一页说明 + 跳转链接 —— 浏览器书签、
            # 通知栏的「Web」按钮、旧的 xlly_web.* 入口都还指着这个地址。
            if _resolve_static("index.html") is None:
                self._web_moved()
                return True
            self._serve_static("index.html")
            return True
        # [2026-09-30 fix] 页面按 static 目录自动发现，不再写死名单
        if _is_static_page(p):
            self._serve_static(p)
            return True
        if p == "/sw.js":
            from . import static_dir
            fp = os.path.join(os.path.dirname(static_dir()), "sw.js")
            if os.path.isfile(fp):
                with open(fp, "rb") as f:
                    self._send(200, "application/javascript", f.read())
            else:
                self._send(404, "text/plain", b"")
            return True
        if p.startswith("/static/"):
            self._serve_static(p[len("/static/"):])
            return True
        if p == "/favicon.ico":
            self._send(204, "text/plain", b"")
            return True
        return False

    def _get_status(self, p, qs):
        """状态/配置/工作区/日志/健康/上传/工具。"""
        if p == "/health":
            return self._ok(routes_status.health())
        if p == "/v1/status":
            return self._ok(routes_status.status())
        if p == "/v1/balance":
            return self._ok(routes_status.balance())
        if p == "/v1/config":
            return self._ok(routes_status.config_view())
        # [2026-10-22] 团队任务板只读视图（编排底座 §5.4）：写操作仍只走
        # team_task_* 工具（CAS + 证据闸门），界面只展示。
        if p == "/v1/team/tasks":
            _q = parse_qs(urlparse(self.path).query)
            return self._ok(routes_status.team_tasks(
                status=(_q.get("status") or [""])[0],
                owner=(_q.get("owner") or [""])[0],
                ready=(_q.get("ready") or [""])[0]))
        # [2026-10-22] 重启后接管父进程看门狗（GET 只读当前目标 pid）。
        # 注入本模块的实现：`-m xlly_harness.server.app` 下本模块是 __main__，
        # 经 routes_status 再 import .app 会拿到第二份副本、状态分叉
        # （GET 读不到 env 目标 / POST 0 关不掉真正的看门狗）。
        if p == "/v1/server/parent":
            return self._ok(routes_status.parent_watchdog_get(
                _watch_parent_pid))
        if p == "/v1/workspaces":
            return self._ok(routes_workspaces.list_all())
        if p == "/v1/workspaces/raw":
            # [2026-11-05] WebUI 文件 tab 图片预览：图片字节直出（非 JSON）
            _raw = routes_workspaces.read_raw(
                {"path": (qs.get("path") or [""])[0]})
            if isinstance(_raw, tuple) and isinstance(_raw[0], dict):
                return self._ok((_raw[0], _raw[1]))
            _data, _ctype = _raw
            self.send_response(200)
            self.send_header("Content-Type", _ctype)
            self.send_header("Content-Length", str(len(_data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(_data)
            return
        if p == "/v1/workspaces/files":
            # [2026-11-05] WebUI 右栏「文件」：只读列工作区目录（dirs-first）
            return self._ok(routes_workspaces.list_files(
                {"path": (qs.get("path") or [""])[0]}))
        if p == "/v1/workspaces/preview":
            # [2026-11-03] DSH 右侧文件预览：只读、cwd 内相对路径、≤200KB
            return self._ok(routes_workspaces.preview_file({
                "path": (qs.get("path") or [""])[0],
                "offset": (qs.get("offset") or [""])[0],
                "limit": (qs.get("limit") or [""])[0],
            }))
        if p == "/v1/workspaces/sessions":
            return self._ok(routes_workspaces.list_sessions_api(
                {"workspace": (qs.get("workspace") or [None])[0]}))
        if p == "/v1/quick/presets":
            return self._ok(routes_quick.list_presets())
        if p == "/v1/logs":
            # [2026-10-13 修·审计发现] `int(qs...)` 直接裸转：传 ?limit=abc 会抛
            # ValueError，而 do_GET 没有兜底 -> socketserver 打完 traceback 就关连接，
            # 客户端只看到 "Remote end closed"（零信息）。与仓库自己在 POST 侧
            # 修过的同一故障同源（routes_admin._as_int 的注释就是为它写的）。
            limit = routes_admin._as_int(qs.get("limit", ["100"])[0], 100)
            level = qs.get("level", [None])[0]
            tag = qs.get("tag", [None])[0]
            return self._ok(routes_logs.logs_recent(limit, level, tag))
        if p == "/v1/logs/stats":
            return self._ok(routes_logs.logs_stats())
        if p == "/v1/logs/files":
            return self._ok(routes_logs.logs_files())
        if p == "/v1/health":
            try:
                from ..boot.health import quick_health
                return self._ok(quick_health())
            except Exception as e:
                return self._ok({"error": str(e)})
        if p == "/v1/web/system":
            return self._ok(routes_web.system_status())
        if p == "/v1/web/config":
            return self._ok(routes_web.config_get())
        if p == "/v1/web/presets":
            return self._ok(routes_web.presets_list())
        if p == "/v1/models":
            return self._ok(routes_web.models_catalog_api())
        if p == "/v1/web/providers":
            return self._ok(routes_web.providers_api())
        if p == "/v1/web/tools/status":
            return self._ok(routes_web.tools_status())
        if p == "/v1/web/uploads":
            return self._ok(routes_web.list_uploads())
        if p.startswith("/v1/uploads/"):
            fn = p[len("/v1/uploads/"):]
            body, mime = routes_web.serve_upload(fn)
            if body is None:
                return self._send(404, "text/plain", b"not found")
            return self._send(200, mime, body)
        if p == "/v1/tools":
            return self._ok(routes_status.tools_list())
        if p == "/v1/tools/active":
            return self._ok(routes_status.list_active_tools())
        return _NO_ROUTE

    def _get_workspace(self, p, qs):
        """会话历史/记忆/回合状态/活动流。"""
        if p == "/v1/sessions":
            return self._ok(routes_workspaces.list_sessions_api(
                {"workspace": (qs.get("workspace") or [None])[0]}))
        if p == "/v1/sessions/search":
            # [2026-11-03] 跨会话正文检索（只读、限量；CLI/TUI/WebUI 共用）
            r = routes_sessions.search_sessions(
                (qs.get("q") or [""])[0],
                (qs.get("limit") or ["5"])[0],
                (qs.get("days") or ["0"])[0])
            if isinstance(r, tuple):
                return self._ok((r[0], r[1]))
            return self._ok(r)
        if p == "/v1/sessions/lineage/tree":
            # [2026-11-03] 分叉树（放在 <name>/lineage 之前，避免被当成会话名）
            return self._ok(routes_sessions.lineage_tree())
        if p.startswith("/v1/sessions/") and p.endswith("/history"):
            sn = p[len("/v1/sessions/"):-len("/history")]
            from ..storage import sessions as _ss
            from ..state import STATE as _st
            # [2026-11-04] DSH 会话同步要跨工作区读历史：?workspace=<name> 优先
            ws_q = (qs.get("workspace") or [None])[0]
            h = _ss.load(workspace=ws_q or _st.get("workspace"),
                         session=sn) or []
            return self._ok({"session": sn,
                             "messages": [m for m in h
                                          if m.get("role") != "system"]})
        if p.startswith("/v1/sessions/") and p.endswith("/lineage"):
            sn = p[len("/v1/sessions/"):-len("/lineage")]
            r = routes_sessions.lineage(sn)
            if isinstance(r, tuple):
                return self._ok((r[0], r[1]))
            return self._ok(r)
        # ── [2026-09-30 fix] 旧 /api/history、/api/memory 兼容表指向的目标，
        # 之前只在旧 web/server.py 里实现过，导致这两条兼容路径直接 404 ──
        if p == "/v1/history":
            return self._ok(routes_sessions.history(
                qs.get("session", [None])[0]))
        if p == "/v1/memory":
            return self._ok(routes_workspaces.memory_view(
                {"workspace": qs.get("workspace", [None])[0]}))
        # [2026-10-31 P2] 记忆关系图只读接口：三界面共用；查询走 q，不给 q 返回快照。
        if p == "/v1/memory/graph":
            return self._ok(routes_admin.memory_graph_view(qs))
        if p == "/v1/turns/active":
            return self._ok(routes_chat.active())
        # [2026-10-01 fix] 供客户端自动接续：有没有被中断、等续接的回合
        if p == "/v1/turns/pending":
            _pl = {"pending": False}
            try:
                from ..boot import journal as _jn
                _d = _jn.pending()
                if _d:
                    _pl = {"pending": True,
                           "turn_id": _d.get("turn_id", ""),
                           "step": _d.get("step", 0),
                           "session": _d.get("session", ""),
                           "workspace": _d.get("workspace", ""),
                           "task": (_d.get("text") or "")[:200]}
            except Exception as _e:
                from ..quiet import note as _qn
                _qn(_e, "server/app:turns_pending")
            return self._ok(_pl)
        if p == "/v1/activity":
            # [2026-10-02] 后台活动流：定时任务启动/完成、子 agent 进度。
            # 客户端带 since=<seq> 增量拉取；不带则给最近若干条。
            from .. import activity as _act
            try:
                _since = int((qs.get("since") or ["0"])[0])
            except Exception:
                _since = 0
            if _since > 0:
                items = _act.since(_since)
            else:
                try:
                    _n = int((qs.get("n") or ["20"])[0])
                except Exception:
                    _n = 20
                items = _act.snapshot(_n)
            return self._ok({"items": items,
                             "latest": _act.latest_seq()})
        return _NO_ROUTE

    def _get_events(self, p, qs):
        """事件规则/历史/统计、SSE、工作流、轨迹、性能。"""
        if p == "/v1/events/recent":
            return self._ok(routes_admin.events_recent())
        # [2026-11-03 主动闸门接渠道] 出件箱：判定→投递→可追溯（三界面共用）
        if p == "/v1/proactive/outbox":
            return self._ok(routes_admin.proactive_outbox(qs))
        if p == "/v1/proactive/stats":
            return self._ok(routes_admin.proactive_stats(qs))
        # [2026-11-03 记忆卫生] 只读审计：重复 key / 层级可疑 / 长期未更新
        if p == "/v1/memory/audit":
            return self._ok(routes_admin.memory_audit(qs))
        # [2026-11-03 评测驱动] 最近一次 xlly eval all + 基线（三界面共用）
        if p == "/v1/eval/last":
            return self._ok(routes_admin.eval_last_report(qs))
        if p == "/v1/events/stream":
            return self._sse_generic()
        # [2026-11-07 新增] Superagent 最小 HTTP 接入：状态只读 + 事件流。
        # 运行时首次被访问时才在专用 loop 线程里启动（见 server/superagent_service.py）。
        if p == "/v1/superagent/status":
            from . import routes_superagent
            return self._ok(routes_superagent.status())
        if p == "/v1/superagent/events/stream":
            return self._sse_superagent(qs)
        # ── [2026-09-30] 控制台扩展接口（事件规则/历史/统计、工作流、轨迹、性能）──
        # 这些此前只在旧的 web/server.py 里实现，导致 events/workflows/traces
        # 页面在新服务器下 404。现统一走 /v1。
        if p == "/v1/events/rules":
            return self._ok(routes_webui.events_rules())
        if p == "/v1/events/history":
            return self._ok(routes_webui.events_history(
                kind=qs.get("kind", [None])[0],
                limit=qs.get("limit", ["50"])[0]))
        if p == "/v1/events/stats":
            return self._ok(routes_webui.events_stats())
        if p == "/v1/workflows":
            return self._ok(routes_webui.workflows_list())
        if p == "/v1/workflows/runs":
            return self._ok(routes_webui.workflows_runs(
                {"id": qs.get("id", [None])[0]}))
        if p == "/v1/stats":
            return self._ok(routes_webui.trace_stats(
                qs.get("days", ["1"])[0]))
        if p == "/v1/traces":
            return self._ok(routes_webui.traces_list())
        if p.startswith("/v1/traces/"):
            return self._ok(routes_webui.traces_detail(p[len("/v1/traces/"):]))
        return _NO_ROUTE

    def _get_ops(self, p, qs):
        """队列/后台进程/改动审查/计划/模式引擎/备份/插件。"""
        if p == "/v1/queue":
            return self._ok(routes_admin.queue_list({"status": qs.get("status", [None])[0]}))
        # [2026-10-05] 后台进程（storage/jobs）：CLI 的 /jobs 与 /joblog 缺口
        # 注意与 /v1/queue 不是一回事：queue 是 agent 自己的任务队列，这里是
        # run_shell_bg / run_shell 超时接管产生的真实进程。
        if p == "/v1/jobs":
            return self._ok(routes_jobs.list_jobs())
        # [2026-10-27 G1] 改动审查（**只读**）：/v1/git/diff[?file=]。
        # 只跑 git status/diff，不提供 commit/checkout；拒绝恢复走每轮快照。
        if p == "/v1/git/diff":
            _f = (qs.get("file") or [""])[0]
            return self._ok(routes_git.file_diff(_f) if _f
                            else routes_git.list_git_diff())
        # [2026-10-05] 模式/计划状态**只读**暴露。为什么只读见 routes_plan.py 顶部：
        # Web 的 HTTP 链路命中 /plan 后是"直接执行"，从不进 awaiting_approval；
        # 要让 Web 也能批准就得改行为（拦写操作直到批准），未经要求不做。
        if p == "/v1/plan/pending":
            return self._ok(routes_plan.plan_pending())
        # [2026-10-09] 模式引擎的服务端入口（Web/接口端**真的**跑 /goal /team）。
        # 此前 HTTP 链路只注入提示词、不进引擎；这里把引擎当后台任务跑，
        # 进度可轮询、可停、可续跑。详见 routes_mode.py 顶部。
        if p == "/v1/mode/status":
            from . import routes_mode
            return self._ok(routes_mode.status())
        # [2026-10-11 新增] run 账本（只读）：/v1/mode/ledger[?run_id=xxx]
        if p == "/v1/mode/ledger":
            from . import routes_mode
            return self._ok(routes_mode.ledger((qs.get("run_id") or [""])[0],
                                               (qs.get("limit") or ["12"])[0]))
        # [2026-10-18 新增] runlog 哈希链校验（只读）：/v1/mode/verify[?run_id=xxx]
        # 日志被改过一行就会 ok=false —— "取证可核对"的对外入口。
        if p == "/v1/mode/verify":
            from . import routes_mode
            return self._ok(routes_mode.verify_runlog(
                (qs.get("run_id") or [""])[0], (qs.get("limit") or ["20"])[0],
                (qs.get("anchor") or [""])[0]))
        # [2026-10-18 新增] 取证包清单（只读、不写盘）：/v1/mode/evidence[?run_id=]
        if p == "/v1/mode/evidence":
            from . import routes_mode
            return self._ok(routes_mode.evidence((qs.get("run_id") or [""])[0]))
        # [2026-10-20 新增] 目标时间线（只读）：/v1/mode/timeline[?limit=]
        if p == "/v1/mode/timeline":
            from . import routes_mode
            return self._ok(routes_mode.timeline((qs.get("limit") or ["40"])[0]))
        if p == "/v1/mode/job":
            from . import routes_mode
            return self._ok(routes_mode.job((qs.get("jid") or [""])[0],
                                            (qs.get("offset") or ["0"])[0]))
        if p.startswith("/v1/jobs/") and p.endswith("/tail"):
            _jid = p[len("/v1/jobs/"):-len("/tail")]
            return self._ok(routes_jobs.job_tail(
                _jid, (qs.get("lines") or ["40"])[0]))
        # [2026-10-05] 项目备份（CLI 的 /backups）：列出时带未提交改动数，回滚会覆盖它们
        if p == "/v1/backups":
            return self._ok(routes_backups.list_backups())
        # [2026-10-05] 插件盘点（CLI 的 /plugins）：文件 + 是否已加载 + 注册了哪些工具 + 热加载错误
        if p == "/v1/plugins":
            return self._ok(routes_plugins.list_plugins())
        return _NO_ROUTE

    def _get_memory(self, p, qs):
        """agentlang 名册/记忆面板/技能/人格/任务/定时。"""
        # [2026-10-11 新增] agent's lang：跨设备 agent 互联（名册=设置里的 agents 组）
        # [2026-10-11 新增] agent's lang：名册管理（设置界面用；**只读**列出）
        if p == "/v1/agents/lang/roster":
            from . import routes_agents_lang
            _rb, _rc = routes_agents_lang.roster({"action": "list"})
            return self._ok(_rb)
        if p == "/v1/agents/lang/hello":
            from . import routes_agents_lang
            return self._ok(routes_agents_lang.hello())
        if p == "/v1/agents/lang/peers":
            from . import routes_agents_lang
            _pb, _pc = routes_agents_lang.peers(
                sig=(self.headers.get("X-XLLY-Sig")
                     or (qs.get("sig") or [""])[0]))
            if _pc == 200:
                return self._ok(_pb)
            return self._send(_pc, "application/json; charset=utf-8",
                              json.dumps(_pb, ensure_ascii=False))
        if p == "/v1/memory/lessons":
            return self._ok(routes_admin.lessons_list())
        if p == "/v1/memory/skills":
            return self._ok(routes_admin.skills_list())
        if p == "/v1/memory/episodes":
            return self._ok(routes_admin.episodes_list())
        # [2026-10-04] 用户画像：user_model 一直在注入提示词，但此前没有接口，
        # Web 上完全看不到它在记什么（详见 routes_admin.user_model_view 注释）
        if p == "/v1/memory/user_model":
            return self._ok(routes_admin.user_model_view())
        if p == "/v1/rag/docs":
            return self._ok(routes_admin.rag_list())
        if p == "/v1/self":
            return self._ok(routes_admin.self_panel())
        # [2026-10-05] 专家团 / 专家名册（只读）：团队定义与专家工具白名单此前
        # 只能通过 list_teams 工具拿到一行文本，Web 上无法呈现成员分工。
        if p == "/v1/teams":
            return self._ok(routes_webui.teams_view())
        # ── 技能库（含正文、运行、状态、删除）──
        if p == "/v1/skills":
            from ..skills import store as _sk
            return self._ok({"skills": _sk.list_skills(), "stats": _sk.stats()})
        if p == "/v1/skills/stats":
            # [2026-11-03] 只读统计（数量/状态分布/使用排行/从未使用）
            return self._ok(routes_webui.skills_stats())
        if p == "/v1/skills/detail":
            from ..skills import store as _sk, runner as _sr
            nm = qs.get("name", [""])[0]
            meta = _sk.get_meta(nm)
            if not meta:
                return self._ok(({"error": _ti18n("app.skill.not_found", name=nm)}, 404))
            return self._ok({"meta": _sk.load_skill(nm) or meta,
                             "names": _sr.list_skill_names()})
        # ── 人格 ──
        if p == "/v1/personas":
            from ..persona import store as _ps
            return self._ok({"personas": _ps.list_personas(),
                             "current": _ps.get_current()})
        # ── 任务清单（跟随当前会话）──
        if p == "/v1/tasks":
            from ..storage import tasks as _tk
            from ..state import STATE as _ST
            sess = _ST.get("session") or "main"
            return self._ok({"tasks": _tk.listing(sess),
                             "summary": _tk.summary(sess), "session": sess})
        # ── 定时任务 ──
        if p == "/v1/schedule":
            return self._ok(routes_admin.schedule_list())
        return _NO_ROUTE

    def _get_chat(self, p, qs):
        """回合轮询与 SSE 流式推送。"""
        if p.startswith("/v1/chat/poll/"):
            tid = p[len("/v1/chat/poll/"):]
            # [2026-10-13 修·审计发现] 同 /v1/logs：裸 int() 遇 ?since=abc 会断连接
            since = routes_admin._as_int(qs.get("since", ["0"])[0], 0)
            return self._ok(routes_chat.poll(tid, since))
        # [2026-10-01 stepC] 新增：回合 SSE 流式推送（形态B：先 POST 拿 turn_id）
        if p.startswith("/v1/chat/stream/"):
            return self._sse_turn(p[len("/v1/chat/stream/"):])
        return _NO_ROUTE

    # ── POST ──────────────────────────────────
    @_http_guard
    def do_POST(self):
        if not self._host_check():
            return
        # ── API 鉴权（[2026-09-28 fix]，POST 全部为 API）──
        p0 = urlparse(self.path).path
        if not self._authorized(p0):
            return self._deny()
        if not _rate_check(self, p0):
            return
        p = p0
        try:
            payload = self._read_json()
        except _BodyTooLarge as e:
            mb = MAX_BODY_BYTES // (1024 * 1024)
            return self._send(413, "application/json; charset=utf-8", json.dumps(
                {"error": _ti18n("api.body.too_large", size=e, mb=mb),
                 "hint": _ti18n("api.body.too_large_hint")},
                ensure_ascii=False).encode("utf-8"))
        # [2026-11-11 修·空响应] 合法 JSON 但不是对象（null / "x" / [] / [1]）时，
        # 各 `_post_*` 会在 `payload.get(...)` 上抛 AttributeError —— 旧实现没有
        # 兜底，客户端只收到断连（界面显示"网络异常"）。这里显式回 400，讲清楚要求。
        if not isinstance(payload, dict):
            return self._send(400, "application/json; charset=utf-8", json.dumps({
                "error": _ti18n("server.error.bad_request",
                                type=type(payload).__name__),
            }, ensure_ascii=False).encode("utf-8"))

        # 兼容旧路径：/api/* -> /v1/*（与 GET 侧同一套规则：通用改写 + 目标不同的特例）
        # 注意：**Web 流量不依赖这里** —— 网关对 /api/* 统一映射到 /v1/*
        # （gateway/internal/server/server.go 的 handleAPI），Web 能不能调到只取决于
        # "本进程有没有加载那个 /v1 路由"。这里只管直连 8765 的客户端。
        if p.startswith("/api/"):
            p = _rewrite_api_path(p, post=True)
        _r = self._post_chat(p, payload)
        if _r is not _NO_ROUTE:
            return _r
        # [2026-11-03] OpenAI 兼容桥：DSH 官方前端可把 XLLY agent 当模型用
        _r = self._post_llm(p, payload)
        if _r is not _NO_ROUTE:
            return _r
        _r = self._post_vault_tools(p, payload)
        if _r is not _NO_ROUTE:
            return _r
        _r = self._post_agents_lang(p, payload)
        if _r is not _NO_ROUTE:
            return _r
        _r = self._post_workspaces(p, payload)
        if _r is not _NO_ROUTE:
            return _r
        _r = self._post_settings(p, payload)
        if _r is not _NO_ROUTE:
            return _r
        _r = self._post_sessions(p, payload)
        if _r is not _NO_ROUTE:
            return _r
        _r = self._post_ops(p, payload)
        if _r is not _NO_ROUTE:
            return _r
        _r = self._post_skills_personas(p, payload)
        if _r is not _NO_ROUTE:
            return _r
        _r = self._post_tasks(p, payload)
        if _r is not _NO_ROUTE:
            return _r
        _r = self._post_superagent(p, payload)
        if _r is not _NO_ROUTE:
            return _r
        # [2026-10-04] 删掉一条用户画像的纠正记录（记错了要能自己清）
        if p == "/v1/memory/user_model/corr_del":
            return self._ok(routes_admin.user_model_corr_del(payload))

        # ── 定时任务 ──
        if p == "/v1/schedule/add":
            return self._ok(routes_admin.schedule_add(payload))
        if p == "/v1/schedule/remove":
            return self._ok(routes_admin.schedule_remove(payload))
        if p == "/v1/schedule/toggle":
            return self._ok(routes_admin.schedule_toggle(payload))
        if p == "/v1/schedule/global":
            return self._ok(routes_admin.schedule_global(payload))
        if p == "/v1/schedule/preview":
            return self._ok(routes_admin.schedule_preview(payload))

        self._send(404, "text/plain", b"not found")

    def _post_llm(self, p, payload):
        """OpenAI 兼容模型端点：DSH 原版 UI ⇄ /v1/chat/completions ⇄ XLLY agent。

        - 非流式：直接返回 chat.completion；
        - 流式：自己写 SSE（沿用 _sse_turn 的 close-delimited 约定），
          agent 在后台线程跑，content delta 实时转发。
        """
        if p != "/v1/chat/completions":
            return _NO_ROUTE
        if payload.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self._cors_headers()
            self.end_headers()
            try:
                for chunk in routes_llm.stream_chunks(payload):
                    self.wfile.write(chunk.encode("utf-8"))
                    self.wfile.flush()
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "server/app:llm-sse")
            return True
        return self._ok(routes_llm.completion(payload))

    def _post_chat(self, p, payload):
        """对话开始/流式/续接/中断/插话/问答 + 看门狗接管。"""
        if p == "/v1/chat":
            return self._ok(routes_chat.start(payload))
        # [2026-10-01 stepC] 新增：一步到位版（POST 直接返回 SSE 流）
        if p == "/v1/chat/stream":
            r = routes_chat.start(payload)
            tid = r.get("turn_id") if isinstance(r, dict) else ""
            if tid:
                return self._sse_turn(tid)
            return self._ok(r)
        if p == "/v1/turns/resume":
            # [2026-10-01 fix] 客户端重连后调它，把 pending 回合接上
            try:
                from ..boot import resume as _rs
                _rr = _rs.check_and_resume(force=True, verbose=False)
                return self._ok({"resumed": bool(_rr.get("resumed")),
                                 "turn_id": _rr.get("turn_id", ""),
                                 "reason": _rr.get("reason", "")})
            except Exception as _e:
                return self._ok({"resumed": False, "reason": str(_e)})
        # [2026-10-22] 重启后的新后端没有 owner：重连的客户端把看门狗重新
        # 指向自己（传 pid<=0 = 关闭），避免关掉客户端留下孤儿后端。
        # 同样注入本模块实现，避免 __main__ / .app 两份模块状态分叉。
        if p == "/v1/server/parent":
            return self._ok(routes_status.parent_watchdog_set(
                payload, _rearm_parent_watchdog))
        if p == "/v1/chat/interrupt":
            return self._ok(routes_chat.interrupt(payload))
        if p == "/v1/chat/steer":
            return self._ok(routes_chat.steer(payload))
        if p == "/v1/chat/answer":
            return self._ok(routes_chat.answer(payload))
        if p == "/v1/chat/ask":
            return self._ok(routes_chat.pending_ask(payload))
        return _NO_ROUTE

    def _post_vault_tools(self, p, payload):
        """保险库状态/解锁/落盘 + 工具调用。"""
        # [2026-10-16 新增] 保险库：状态 / 解锁 / 落盘。
        # 由来见 routes_vault.py 顶部：原语齐全、配置开关在界面上、启动提示叫用户
        # 「请用 /vault 命令」，但那个命令与这些函数全都不存在调用者。
        if p == "/v1/vault/status":
            from . import routes_vault
            return self._ok(routes_vault.status())
        if p == "/v1/vault/unlock":
            from . import routes_vault
            return self._ok(routes_vault.unlock(payload))
        if p == "/v1/vault/save":
            from . import routes_vault
            return self._ok(routes_vault.save(payload))
        if p == "/v1/tools/call":
            return self._ok(routes_status.tools_call(payload))
        return _NO_ROUTE

    def _post_agents_lang(self, p, payload):
        """agent's lang：名册管理 + 设备间消息/队列（签名与白名单在路由层）。"""
        # [2026-10-11 新增] agent's lang：别的设备把消息发到这里
        #（信封 + 签名都在 body/头里；验签、白名单、分发都在 routes_agents_lang 里）
        # [2026-10-11 新增] agent's lang 的**名册管理**（给设置界面/脚本用）：
        # 与设备间口（message/queue）不同，这个走常规 /v1 鉴权（要 X-XLLY-Token）。
        if p == "/v1/agents/lang/roster":
            from . import routes_agents_lang
            _rb, _rc = routes_agents_lang.roster(payload)
            if _rc == 200:
                return self._ok(_rb)
            return self._send(_rc, "application/json; charset=utf-8",
                              json.dumps(_rb, ensure_ascii=False))
        if p == "/v1/agents/lang/message":
            from . import routes_agents_lang
            body, code = routes_agents_lang.message(
                payload,
                sig=(self.headers.get("X-XLLY-Sig") or ""),
                sender=(self.headers.get("X-XLLY-From") or ""),
                client_ip=(self.client_address[0] if self.client_address else ""))
            if code == 200:
                return self._ok(body)
            return self._send(code, "application/json; charset=utf-8",
                              json.dumps(body, ensure_ascii=False))
        # [2026-10-11 新增] agent's lang 的 pull 模式口：从机来取待办 / 回传结果
        if p == "/v1/agents/lang/queue":
            from . import routes_agents_lang
            _qbody, _qcode = routes_agents_lang.queue(
                payload, sig=(self.headers.get("X-XLLY-Sig") or ""),
                client_ip=(self.client_address[0] if self.client_address else ""))
            if _qcode == 200:
                return self._ok(_qbody)
            return self._send(_qcode, "application/json; charset=utf-8",
                              json.dumps(_qbody, ensure_ascii=False))
        return _NO_ROUTE

    def _post_workspaces(self, p, payload):
        """工作区增删改/切目录/浏览/记忆（含单条遗忘）/历史大小。"""
        if p == "/v1/workspaces/create":
            return self._ok(routes_workspaces.create(payload))
        if p == "/v1/workspaces/switch":
            return self._ok(routes_workspaces.switch_ws(payload))
        if p == "/v1/workspaces/delete":
            return self._ok(routes_workspaces.delete_ws(payload))
        if p == "/v1/workspaces/purge_empty":
            return self._ok(routes_workspaces.purge_empty(payload))
        if p == "/v1/workspaces/rename":
            return self._ok(routes_workspaces.rename_ws(payload))
        if p == "/v1/workspaces/set_cwd":
            return self._ok(routes_workspaces.set_cwd(payload))
        if p == "/v1/workspaces/browse":
            return self._ok(routes_workspaces.browse(payload))
        if p == "/v1/workspaces/memory":
            return self._ok(routes_workspaces.memory_view(payload))
        if p == "/v1/workspaces/memory_clear":
            return self._ok(routes_workspaces.memory_clear(payload))
        # [2026-10-05 新增] 工作区记忆原本只能整体清空，删单条没有入口
        if p == "/v1/workspaces/memory_forget":
            return self._ok(routes_workspaces.memory_forget(payload))
        if p == "/v1/workspaces/history_size":
            return self._ok(routes_workspaces.history_size(payload))
        return _NO_ROUTE

    def _post_settings(self, p, payload):
        """快捷预设 / 日志级别 / 自检修复 / Web 配置与工具解锁 / 上传。"""
        if p == "/v1/quick/run":
            return self._ok(routes_quick.run(payload))
        if p == "/v1/quick/presets/add":
            return self._ok(routes_quick.add_preset(payload))
        if p == "/v1/quick/presets/remove":
            return self._ok(routes_quick.remove_preset(payload))
        if p == "/v1/logs/level":
            return self._ok(routes_logs.logs_set_level(payload))
        if p == "/v1/logs/clear":
            return self._ok(routes_logs.logs_clear())
        if p == "/v1/health/fix":
            try:
                from ..boot.health import boot_health
                rep = boot_health(auto_fix=True, verbose=False)
                return self._ok({
                    "fixed": len(rep.fixes),
                    "fixes": rep.fixes,
                    "checks": rep.checks,
                })
            except Exception as e:
                return self._ok({"error": str(e)})
        if p == "/v1/web/providers/create":
            return self._ok(routes_web.provider_create(payload))
        if p == "/v1/web/models/fetch":
            return self._ok(routes_web.models_fetch(payload))
        if p == "/v1/web/models/add":
            return self._ok(routes_web.models_add(payload))
        if p == "/v1/web/config/set":
            return self._ok(routes_web.config_set(payload))
        if p == "/v1/web/config/reload":
            return self._ok(routes_web.config_reload())
        if p == "/v1/web/presets/apply":
            return self._ok(routes_web.presets_apply(payload))
        if p == "/v1/web/tools/unlock_all":
            return self._ok(routes_web.tools_unlock_all())
        if p == "/v1/web/tools/lock_all":
            return self._ok(routes_web.tools_lock_all())
        if p == "/v1/web/tools/unlock":
            return self._ok(routes_web.tools_unlock(payload))
        if p == "/v1/web/upload":
            return self._ok(routes_web.upload_image(payload))
        if p == "/v1/tools/unlock_all":
            return self._ok(routes_status.unlock_all())
        if p == "/v1/tools/lock_all":
            return self._ok(routes_status.lock_all_tools())
        return _NO_ROUTE

    def _post_sessions(self, p, payload):
        """会话增删改/清空/列表 + 压缩/分叉/撤销/回退/重做。"""
        if p == "/v1/sessions/create":
            return self._ok(routes_workspaces.create_session_api(payload))
        if p == "/v1/sessions/switch":
            return self._ok(routes_workspaces.switch_session_api(payload))
        if p == "/v1/sessions/delete":
            return self._ok(routes_workspaces.delete_session_api(payload))
        if p == "/v1/sessions/rename":
            return self._ok(routes_workspaces.rename_session_api(payload))
        if p == "/v1/sessions/clear":
            from ..storage import sessions as _ss
            from ..agent.prompt import build_system_prompt
            _ss.save([{"role": "system", "content": build_system_prompt()}])
            return self._ok({"ok": True})
        if p == "/v1/sessions/list":
            return self._ok(routes_workspaces.list_sessions_api({}))
        if p == "/v1/sessions/compact":
            from . import routes_sessions as _rsc
            return self._ok(_rsc.compact(payload))
        if p == "/v1/sessions/fork":
            from . import routes_sessions as _rsf
            return self._ok(_rsf.fork(payload))
        if p == "/v1/sessions/undo":
            from . import routes_sessions as _rsu
            return self._ok(_rsu.undo(payload))
        if p == "/v1/sessions/rewind":
            from . import routes_sessions as _rsw
            return self._ok(_rsw.rewind(payload))
        if p == "/v1/sessions/redo":
            from . import routes_sessions as _rsr
            return self._ok(_rsr.redo(payload))
        return _NO_ROUTE

    def _post_ops(self, p, payload):
        """队列/后台进程/模式引擎/备份/事件规则/工作流/轨迹/RAG。"""
        if p == "/v1/queue/add":
            return self._ok(routes_admin.queue_add(payload))
        if p == "/v1/queue/remove":
            return self._ok(routes_admin.queue_remove(payload))
        # [2026-10-05] 终止后台进程（CLI 的 /kill 缺口）。按 kill 的真实返回值汇报，
        # 不把"任务不存在/已结束"说成"已终止"。
        if p == "/v1/jobs/kill":
            return self._ok(routes_jobs.job_kill(payload))
        # [2026-10-09] 模式引擎启动/停止（Web/接口端）。单实例：同一时刻只允许一个
        # 引擎任务，第二个返回 409 并指出谁在跑（goal_state 是全局单槽，见 routes_mode）。
        # [2026-10-21 修] TUI 计划模式发 POST /v1/mode/plan 返回 404：
        # 这条路由一直没注册。计划模式只做拆解、不执行写操作。
        if p in ("/v1/mode/goal", "/v1/mode/team", "/v1/mode/plan",
                 "/v1/mode/resume"):
            from . import routes_mode
            _kind = p.rsplit("/", 1)[-1]
            return self._ok(routes_mode.start(_kind, payload.get("text") or ""))
        # [2026-10-11 新增·多架构] 按指定架构跑一个目标（POST {"text":..., "arch":...}）
        if p == "/v1/mode/arch":
            from . import routes_mode
            return self._ok(routes_mode.start("arch", payload.get("text") or "",
                                              payload.get("arch") or ""))
        if p == "/v1/mode/stop":
            from . import routes_mode
            return self._ok(routes_mode.stop(payload))
        # [2026-10-22] 只读开关：TUI 切计划模式要真正落到工具闸门上
        if p == "/v1/mode/readonly":
            from . import routes_plan
            return self._ok(routes_plan.set_readonly(bool(payload.get("on"))))
        # [2026-10-05] 备份的创建与回滚（CLI 的 /backup /rollback）。
        # 回滚会覆盖项目目录里除 .git 外的一切，所以 routes_backups 里加了两道护栏：
        # 备份名严格校验（裸条目名）、回滚前自动做安全备份且失败就放弃回滚。
        if p == "/v1/backups/create":
            return self._ok(routes_backups.create_backup(payload))
        if p == "/v1/backups/rollback":
            return self._ok(routes_backups.rollback(payload))
        if p == "/v1/events/publish":
            return self._ok(routes_admin.events_publish(payload))
        if p == "/v1/proactive/clear":
            return self._ok(routes_admin.proactive_clear(payload))
        # [2026-11-03 评测驱动] 界面触发离线评测（单飞锁；忙时 ok=False,busy=True）
        if p == "/v1/eval/run":
            return self._ok(routes_admin.eval_run(payload))
        # ── [2026-09-30] 控制台扩展接口（POST：事件规则 / 工作流 / 轨迹对比）──
        if p == "/v1/events/add":
            return self._ok(routes_webui.events_add(payload))
        if p == "/v1/events/del":
            return self._ok(routes_webui.events_del(payload))
        if p == "/v1/events/toggle":
            return self._ok(routes_webui.events_toggle(payload))
        if p == "/v1/events/nlp":
            return self._ok(routes_webui.events_nlp(payload))
        if p == "/v1/workflows/nlp":
            return self._ok(routes_webui.workflows_nlp(payload))
        if p == "/v1/workflows/run":
            return self._ok(routes_webui.workflows_run(payload))
        if p == "/v1/workflows/del":
            return self._ok(routes_webui.workflows_del(payload))
        if p == "/v1/workflows/toggle":
            return self._ok(routes_webui.workflows_toggle(payload))
        if p == "/v1/traces/diff":
            return self._ok(routes_webui.traces_diff(payload))
        if p == "/v1/rag/index":
            return self._ok(routes_admin.rag_index(payload))
        if p == "/v1/rag/index_dir":
            return self._ok(routes_admin.rag_index_dir(payload))
        if p == "/v1/rag/search":
            return self._ok(routes_admin.rag_search(payload))
        return _NO_ROUTE

    def _post_skills_personas(self, p, payload):
        """技能运行/状态/删除 + 人格切换/保存/删除。"""
        # ── 技能库 ──
        if p == "/v1/skills/run":
            from ..skills.runner import build_skill_prompt
            from ..skills.store import bump_use
            from ..agents.orchestrator import run_one
            nm = payload.get("name", "")
            prompt, err = build_skill_prompt(nm, payload.get("input", ""))
            if err:
                return self._ok({"error": err})
            try:
                _, result = run_one({"task": prompt, "role": "general",
                                     "id": "skill-%s" % nm})
            except Exception as e:
                bump_use(nm, ok=False)
                return self._ok({"error": _ti18n("app.skill.run_failed", err=e)})
            ok = not str(result).lstrip().startswith(("[错误]", "[API 错误]"))
            bump_use(nm, ok=ok)
            return self._ok({"ok": ok, "result": str(result)})
        if p == "/v1/skills/status":
            from ..skills.store import set_status
            nm = payload.get("name", "")
            if not nm:
                return self._ok(({"error": _ti18n("api.err.needs", field="name")}, 400))
            if not set_status(nm, payload.get("status", "draft")):
                return self._ok(({"ok": False,
                                  "error": _ti18n("app.skill.not_found", name=nm)}, 404))
            return self._ok({"ok": True})
        if p == "/v1/skills/delete":
            from ..skills.store import delete_skill
            nm = payload.get("name", "")
            if not nm:
                return self._ok(({"error": _ti18n("api.err.needs", field="name")}, 400))
            if not delete_skill(nm):
                return self._ok(({"ok": False,
                                  "error": _ti18n("app.skill.not_found", name=nm)}, 404))
            return self._ok({"ok": True})
        # ── 人格 ──
        # ── 人格（[2026-09-30] 失败统一走 HTTP 状态码）──
        if p == "/v1/personas/switch":
            from ..persona import store as _ps
            nm = (payload.get("name") or "").strip()
            if not nm:
                return self._ok(({"error": _ti18n("api.err.needs", field="name")}, 400))
            if not _ps.set_current(nm):
                return self._ok(({"ok": False, "error": _ti18n("app.persona.not_found", name=nm),
                                  "current": _ps.get_current()}, 404))
            return self._ok({"ok": True, "current": _ps.get_current()})
        if p == "/v1/personas/save":
            from ..persona import store as _ps
            nm = payload.get("name", "")
            if not nm:
                return self._ok(({"error": _ti18n("api.err.needs", field="name")}, 400))
            try:
                _ps.save_persona(nm, payload.get("label") or nm,
                                 payload.get("desc", ""), payload.get("body", ""))
                return self._ok({"ok": True})
            except Exception as e:
                return self._ok(({"error": str(e)}, 500))
        if p == "/v1/personas/delete":
            from ..persona import store as _ps
            nm = payload.get("name", "")
            if not nm:
                return self._ok(({"error": _ti18n("api.err.needs", field="name")}, 400))
            if not _ps.delete_persona(nm):
                return self._ok(({"ok": False,
                                  "error": _ti18n("app.persona.not_found", name=nm)}, 404))
            return self._ok({"ok": True})
        return _NO_ROUTE

    def _post_tasks(self, p, payload):
        """任务清单增删改清（失败统一走 HTTP 状态码）。"""
        # ── 任务清单（[2026-09-30] 失败统一走 HTTP 状态码）──
        if p == "/v1/tasks/add":
            from ..storage import tasks as _tk
            from ..state import STATE as _ST
            sess = _ST.get("session") or "main"
            title = (payload.get("title") or "").strip()
            if not title:
                return self._ok(({"error": _ti18n("api.err.needs", field="title")}, 400))
            # [2026-10-01 fix] 原实现在这里直接 int()，传非数字会抛
            # ValueError，异常没兜住 -> 连接被断开，客户端什么也看不到。
            # 同时 add() 返回的是整个 task dict，原来当成 id 返回，
            # 前端拿到的 "id" 其实是对象。
            # [2026-10-01 fix-2] _as_int 的 default 必须传 None：
            # 传 0 当 default 时，非数字会静默降级成 0，下面的校验
            # 分支永远进不去，用户传 "abc" 会被当成优先级 0 存下。
            _raw_pri = payload.get("priority")
            if _raw_pri is None or _raw_pri == "":
                _pri = 0
            else:
                _pri = routes_admin._as_int(_raw_pri)
                if _pri is None:
                    return self._ok(({"error": _ti18n("api.priority.invalid")}, 400))
            _task = _tk.add(sess, title, payload.get("note", ""),
                            _pri, payload.get("parent", ""))
            return self._ok({"ok": True, "id": _task.get("id"),
                             "tasks": _tk.listing(sess),
                             "summary": _tk.summary(sess)})
        if p == "/v1/tasks/update":
            from ..storage import tasks as _tk
            from ..state import STATE as _ST
            sess = _ST.get("session") or "main"
            # [2026-10-01 fix] update 返回 (task, err) 元组，
            # 原实现把元组当布尔判空——非空元组恒为真，导致
            # 不存在的任务也返回 200 ok:true（静默成功）。
            _pri = payload.get("priority")
            if _pri is not None and _pri != "":
                _pri = routes_admin._as_int(_pri)
                if _pri is None:
                    return self._ok(({"ok": False,
                                      "error": _ti18n("api.priority.invalid"),
                                      "tasks": _tk.listing(sess),
                                      "summary": _tk.summary(sess)}, 400))
            _t, err = _tk.update(sess, payload.get("id", ""),
                                 payload.get("status"), payload.get("note"),
                                 _pri, payload.get("title"))
            if err:
                _code = 404 if "不存在" in err else 400
                return self._ok(({"ok": False, "error": err,
                                  "tasks": _tk.listing(sess),
                                  "summary": _tk.summary(sess)}, _code))
            return self._ok({"ok": True, "tasks": _tk.listing(sess),
                             "summary": _tk.summary(sess)})
        if p == "/v1/tasks/remove":
            from ..storage import tasks as _tk
            from ..state import STATE as _ST
            sess = _ST.get("session") or "main"
            ok = _tk.remove(sess, payload.get("id", ""))
            if not ok:
                return self._ok(({"ok": False, "error": _ti18n("app.task.not_found"),
                                  "tasks": _tk.listing(sess),
                                  "summary": _tk.summary(sess)}, 404))
            return self._ok({"ok": True, "tasks": _tk.listing(sess),
                             "summary": _tk.summary(sess)})
        if p == "/v1/tasks/clear":
            from ..storage import tasks as _tk
            from ..state import STATE as _ST
            sess = _ST.get("session") or "main"
            n = _tk.clear(sess, payload.get("done_only", True))
            return self._ok({"ok": True, "cleared": n, "tasks": _tk.listing(sess),
                             "summary": _tk.summary(sess)})
        return _NO_ROUTE

    def _post_superagent(self, p, payload):
        """Superagent 最小 HTTP 接入：建会话/提交、审批、快照恢复。

        业务全部在 ``core/superagent_runtime.py``；这里只做分发。审批端点是
        进程内作用域（``pending_approvals`` 不跨进程），响应里会带
        ``process_scoped: true``。
        """
        from . import routes_superagent
        if p == "/v1/superagent/sessions":
            return self._ok(routes_superagent.create_or_submit(payload))
        if p == "/v1/superagent/approve":
            return self._ok(routes_superagent.approve(payload))
        if p == "/v1/superagent/restore":
            return self._ok(routes_superagent.restore(payload))
        return _NO_ROUTE

    # ── 辅助 ──────────────────────────────────
    def _ok(self, obj):
        code, ctype, body = _json(obj)
        self._send(code, ctype, body)

    def _web_moved(self):
        """旧 Web 已下线：给一页带跳转链接的说明，而不是裸 404。

        [2026-10-04] 本项目决定只保留 xlly-saas 一套 Web（Vue + Go 网关）。
        agent 自带的 stdlib Web（web/static）与 FastAPI 版（webapp/）已移除。
        但仍有几处还指着这个地址：浏览器书签、boot/daemon.py 通知栏的
        「Web」按钮、旧的 xlly_web.* 启动脚本。与其让它们撞 404，不如说清楚
        去哪儿。目标地址优先读 XLLY_SAAS_URL（与 cli/web_entry.py 同口径）。
        """
        import os as _os
        base = (_os.environ.get("XLLY_SAAS_URL") or "http://127.0.0.1:8780").rstrip("/")
        html = f"""<!doctype html><html lang="{_ti18n('app.web.moved_lang')}"><meta charset="utf-8">
<title>{_ti18n('app.web.moved_title')}</title>
<style>
 body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
       background:#0f1115;color:#e6e6e6;font:15px/1.7 system-ui,-apple-system,"Segoe UI",sans-serif}}
 .box{{max-width:520px;padding:28px 32px;border:1px solid #2a2f3a;border-radius:12px;background:#161a21}}
 h1{{font-size:17px;margin:0 0 12px}} a{{color:#5b9dff}}
 code{{background:#0f1115;padding:2px 6px;border-radius:4px;font-size:13px}}
 p{{margin:10px 0;color:#b9c0cc}}
</style>
<div class="box">
 <h1>{_ti18n('app.web.moved_h1')}</h1>
 <p>{_ti18n('app.web.moved_body')}</p>
 <p>{_ti18n('app.web.moved_visit')}<a href="{base}/">{base}/</a></p>
 <p>{_ti18n('app.web.moved_gateway_hint')}<code>xlly-saas\\gateway\\start-windows.bat</code></p>
 <p>{_ti18n('app.web.moved_api_note')}</p>
</div></html>"""
        self._send(200, "text/html; charset=utf-8", html.encode("utf-8"))

    def _serve_static(self, rel):
        fp = _resolve_static(rel)
        if not fp:
            return self._send(404, "text/plain", b"not found")
        with open(fp, "rb") as f:
            self._send(200, _static_ctype(fp), f.read())

    def _sse_turn(self, turn_id):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        # [2026-10-01 stepC] keep-alive -> close：HTTP/1.1 下没有 Content-Length
        # 的流式响应必须靠连接关闭界定边界，否则浏览器会一直等。
        self.send_header("Connection", "close")
        self._cors_headers()
        self.end_headers()
        try:
            for chunk in routes_chat.stream_sse(turn_id):
                self.wfile.write(chunk.encode("utf-8"))
                self.wfile.flush()
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "server/app:386")

    def _sse_generic(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self._cors_headers()
        self.end_headers()
        q = sse_mod.subscribe("*")
        try:
            self.wfile.write(b"event: hello\ndata: {\"ok\":true}\n\n")
            self.wfile.flush()
            import queue as qmod
            while True:
                try:
                    msg = q.get(timeout=20)
                    self.wfile.write(msg.encode("utf-8"))
                    self.wfile.flush()
                except qmod.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "server/app:409")
        finally:
            sse_mod.unsubscribe(q)
            try:
                self.wfile.flush()
                self.connection.shutdown(socket.SHUT_WR)
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "server/app:416")

    def _sse_superagent(self, qs):
        """GET /v1/superagent/events/stream：``core.event_bus`` -> 本连接的 SSE。

        订阅生命周期：
          1. ``attach_sse`` 在运行时 loop 线程里调 ``bus.subscribe``，返回独立队列；
          2. 总线回调只把事件回投 loop 并写入队列（不写 socket）；
          3. 本方法在请求线程里读队列写 socket；
          4. 连接断开（写失败/客户端关闭）走 ``finally`` -> ``detach_sse``
             精确 ``bus.unsubscribe``，不残留订阅。
        """
        from . import routes_superagent
        import queue as _qmod
        topic = (qs.get("topic") or ["*"])[0]
        replay = routes_admin._as_int((qs.get("replay") or ["0"])[0], 0)
        try:
            q, detach = routes_superagent.open_event_stream(topic, replay=replay)
        except Exception as _e:                               # noqa: BLE001
            from ..quiet import note as _qnote
            _qnote(_e, "server/app:superagent-sse-open")
            return self._send(
                503, "application/json; charset=utf-8",
                json.dumps({"ok": False,
                            "error": _ti18n("app.superagent.sse_unavailable", err=_e),
                            "code": "runtime_unavailable"},
                           ensure_ascii=False))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self._cors_headers()
        self.end_headers()
        try:
            self.wfile.write(b"event: hello\ndata: {\"ok\":true}\n\n")
            self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=20)
                    self.wfile.write(msg.encode("utf-8"))
                    self.wfile.flush()
                except _qmod.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
        except Exception as _e:                               # noqa: BLE001
            from ..quiet import note as _qnote
            _qnote(_e, "server/app:superagent-sse")
        finally:
            try:
                detach()
            except Exception as _e:                           # noqa: BLE001
                from ..quiet import note as _qnote
                _qnote(_e, "server/app:superagent-sse-detach")
            try:
                self.wfile.flush()
                self.connection.shutdown(socket.SHUT_WR)
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "server/app:superagent-sse-shutdown")


def _bootstrap():
    """启动时完整初始化：配置、工具、存储、事件、调度。"""
    cfg = _boot_config()
    _boot_vault(cfg)
    _boot_storage()
    # 4/5 工具与插件：**后台渐进加载**（先监听、界面先可用，见 _boot_tools_and_plugins）
    import threading as _th
    _th.Thread(target=_boot_tools_and_plugins, name="xlly-boot-tools",
               daemon=True).start()
    _boot_events(cfg)
    _boot_queue()
    _boot_mcp(cfg)
    _boot_scheduler()
    _boot_resume()


def _boot_config():
    """1. 加载配置并回灌到 config 全局（横幅/状态栏/参数三处同源）。"""
    from .. import config_loader, config as cfgmod
    cfg = config_loader.load()
    cfgmod.apply(cfg)
    print(f"  provider: {cfgmod.PROVIDER}")
    print(f"  model:    {cfgmod.MODEL}")
    print(f"  base_url: {cfgmod.BASE_URL}")
    return cfg


def _boot_vault(cfg) -> None:
    """2. 保险库：启用但未解锁时提示一次（`auto_prompt` 关掉则完全静默）。"""
    try:
        from .. import vault
        _vcfg = cfg.get("vault") or {}
        if _vcfg.get("enabled") and vault.exists():
            # [2026-10-16 修·真缺陷] 这里原来写「请用 /vault 命令」，可那个命令
            # **当时并不存在**（vault 的 load/save/apply 全是零调用）——
            # 用户被指向空气。现在 `/vault` 已经真的接上了（routes_vault + CLI）。
            # [2026-10-26] `vault.auto_prompt` 此前是死键（零消费者，界面上被摘掉）。
            # 语义定为「启动时是否自动提示解锁」，关掉则完全静默。
            if _vcfg.get("auto_prompt", True):
                print("  (保险库已启用但未解锁：用 `/vault unlock` 输密码后本进程生效)")
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "server/app:436")


def _boot_storage() -> None:
    """3. 存储：记忆/向量 + 一次性迁移 + 恢复上次工作区会话 + 情节/检索。"""
    from ..storage import memory, sessions, vector
    memory.init()
    vector.init()
    # [2026-10-16 新增] 一次性迁移（幂等）：旧会话布局、历史用量结转。
    # 不跑的话，升级后旧会话"看起来全没了"、历史用量"少算"。见函数注释。
    try:
        _mig = _one_time_migrations()
        if _mig.get("sessions_moved"):
            print("  已迁移 %d 个旧布局的会话到工作区目录" % _mig["sessions_moved"])
        if _mig.get("stats_carry"):
            print("  已补记历史用量结转：%d token" % _mig["stats_carry"])
        for _e_mig in (_mig.get("errors") or []):
            print("  (迁移提示：%s)" % _e_mig)
    except Exception as _e_mig2:                                # noqa: BLE001
        from ..quiet import note as _qnote
        _qnote(_e_mig2, "app:one_time_migrations")
    # [2026-09-28 fix] 重启自动挂载：恢复上次活跃的「工作区+会话」。
    # 旧写法只恢复会话名，工作区会回退到 default，导致挂载错对话。
    try:
        _ws, _sn = sessions.restore_last_state()
        print(f"  已挂载上次会话：{_ws} / {_sn}")
    except Exception:
        sessions.set_current(sessions.get_saved_current())
    try:
        from ..memory import episodic, rag
        episodic.init()
        rag.init()
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "server/app:454")


def _boot_tools_and_plugins() -> None:
    """4/5. 工具注册 + 插件加载（后台线程）。

    [2026-10-16 用户要求：提升首次加载速度、改成不断加载、优先用户为主]
    这几步要 import 119 个模块、注册 553 个工具（实测 1~4 秒），原来卡在
    `serve()` **之前** —— 用户必须先等它跑完才看得到界面、才连得上。
    现在：先监听、界面先可用，这些在后台补齐；**真要发工具请求的那一轮**
    由 tools.ensure_loaded() 兜住（那是唯一允许等待的地方，见 tools/__init__.py）。
    """
    from .. import config as cfgmod
    from ..tools import load_builtin
    load_builtin()
    try:
        from ..tools import parallel as _p  # noqa
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "server/app:462")
    try:
        from ..tools import self_upgrade, plugin_dev, growth_tools, rag_tools  # noqa
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "server/app:466")

    # 5. 插件
    try:
        import os as _os
        import importlib.util as _iu
        from ..tools.registry import tool as _tool
        if _os.path.isdir(cfgmod.PLUGIN_DIR):
            for fname in sorted(_os.listdir(cfgmod.PLUGIN_DIR)):
                if not fname.endswith(".py") or fname.startswith("_"):
                    continue
                modname = fname[:-3]
                try:
                    spec = _iu.spec_from_file_location(
                        modname, _os.path.join(cfgmod.PLUGIN_DIR, fname))
                    mod = _iu.module_from_spec(spec)
                    spec.loader.exec_module(mod)
                    if hasattr(mod, "register"):
                        mod.register(_tool)
                except Exception as e:
                    print(f"  插件 {modname} 加载失败：{e}")
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "server/app:488")


def _boot_events(cfg) -> None:
    """6. 事件系统（可选）：库初始化 + 源启动 + 触发器引擎。"""
    try:
        if cfg.get("events", {}).get("enabled"):
            from ..events import db as evt_db
            evt_db.init()
            from ..events import sources
            from ..events.triggers import TriggerEngine
            from ..events import store as evt_store
            sources.start_all(cfg["events"])
            eng = TriggerEngine(evt_store)
            eng.start()
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "server/app:502")


def _boot_queue() -> None:
    """7. 任务队列 worker。"""
    try:
        from ..growth import queue as _q
        _q.start_worker()
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "server/app:509")


def _boot_mcp(cfg) -> None:
    """8. MCP：注册外部工具。"""
    try:
        from ..mcp.tools import register_mcp_tools
        from ..tools.registry import tool as _tool2
        n, _ = register_mcp_tools(cfg, _tool2)
        if n:
            print(f"  MCP: {n} 个工具")
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "server/app:519")


def _boot_scheduler() -> None:
    """9. 定时任务调度器（后台线程，随服务常驻）。

    [2026-09-29] 此前调度器只有独立进程模式（xlly-sched），实际从未运行，
    整个定时任务系统处于休眠。现随 server 启动后台线程，任务即刻可用。
    **历史结构**：工具计数与启动自检写在 except 分支里（仅调度器启动失败时执行），
    本轮拆分逐字保留，不改行为。
    """
    try:
        from ..scheduler import store as _sstore
        from ..scheduler.runner import start_thread as _sched_start
        _sched_start()
        print(f"  调度器:  后台线程已启动（{len(_sstore.list_all())} 个任务）")
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "server/app:scheduler")

        # 统计工具数
        try:
            from ..tools.registry import list_names
            print(f"  tools:    {len(list_names())} 个已加载")
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "server/app:526")

        # 启动自检 + 自动修复
        try:
            from ..boot.health import boot_health
            boot_health(auto_fix=True, verbose=True)
        except Exception as e:
            print(f"  [!!] 自检异常：{e}")


def _boot_resume() -> None:
    """10. 重启自动接任务：清理 restart.pending，把被硬杀中断的任务续上。"""
    # [2026-09-30] 上一次进程被硬杀（看门狗重启 / 误 pkill 自己 / 系统回收）
    # 时，running_turn.json 会残留——因为没有任何代码去清它。这里检查这份
    # 残留，把被中断的任务自动续上，避免「断在半路没人接手」。
    try:
        from ..boot import resume as _resume
        _r = _resume.check_and_resume()
        # [2026-10-01 fix] 服务已就绪：清掉「正在重启」标记，客户端据此
        # 把重连窗口从 120s 收回 60s
        try:
            import os as _os2
            from .. import config as _cf2
            _rp = _os2.path.join(_cf2.ROOT_DIR, "restart.pending")
            if _os2.path.exists(_rp):
                _os2.remove(_rp)
                print("  重启标记：restart.pending 已清除")
        except Exception as _e:
            from ..quiet import note as _qnote
            _qnote(_e, "server/app.py:1113")
        if _r.get("resumed"):
            print(f"  续接任务：{(_r.get('task') or '')[:50]}"
                  f"（第 {_r.get('attempt')} 次，会话 "
                  f"{_r.get('workspace')}/{_r.get('session')}）")
        elif _r.get("reason") and "没有残留" not in str(_r["reason"]):
            print(f"  续接检查：{_r['reason']}")
    except Exception as e:
        print(f"  [!!] 续接检查异常：{e}")


def _pid_alive(pid):
    """进程还活着吗？Windows 走 OpenProcess，POSIX 走 kill(0)。"""
    try:
        pid = int(pid)
    except Exception:
        return True
    if pid <= 0:
        return True
    if os.name == "nt":
        try:
            import ctypes
            k = ctypes.windll.kernel32
            h = k.OpenProcess(0x1000, False, pid)   # QUERY_LIMITED_INFO
            if not h:
                return False
            code = ctypes.c_ulong()
            ok = k.GetExitCodeProcess(h, ctypes.byref(code))
            k.CloseHandle(h)
            return bool(ok) and code.value == 259    # STILL_ACTIVE
        except Exception:
            return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except Exception:
        return True


# ── 父进程看门狗的目标 pid（可由客户端接管）──────────────────────────
# [2026-10-22 FIX · 重启后静默自杀 / 重启后变孤儿]
# 旧实现把 pid 闭包在 watchdog 线程里，两个后果：
#  1) 重启后的新后端只会继承旧服务环境里的 XLLY_PARENT_PID（旧 CLI/TUI 的
#     pid），旧客户端一退，新后端 5~17 秒内静默 os._exit(0)；
#  2) 就算没继承，重启后的后端也没有 owner，关掉重连的 TUI 会留下孤儿后端。
# 改成模块级可变目标：初始值仍取 env（行为不变），重连的客户端可以调
# POST /v1/server/parent 把看门狗重新指向自己，或 pid<=0 关闭。
# 并发：watchdog 线程只读、路由线程只写，读写都持 _WATCH_LOCK。
_WATCH_LOCK = threading.Lock()
_WATCH_PARENT_PID = None
_WATCHER_STARTED = False


def _watch_parent_pid():
    """当前看门狗盯着的 pid；0/None 表示没在盯。线程安全。"""
    with _WATCH_LOCK:
        return _WATCH_PARENT_PID


def _server_log_path():
    """本数据根的 logs/server.log（看门狗死因要落盘，不能只进黑洞控制台）。"""
    try:
        from .. import config as _cfg
        root = _cfg.ROOT_DIR
    except Exception:                                        # noqa: BLE001
        root = (os.environ.get("XLLY_DATA")
                or os.path.join(os.path.expanduser("~"), ".xlly_harness"))
    return os.path.join(root, "logs", "server.log")


def _parent_gone(pid):
    """父进程没了：flush 输出、落一行死因、退出。

    [2026-10-22 FIX] 旧实现直接 os._exit(0)，stdout 还是块缓冲，于是
    「后端为什么自己没了」一行证据都没有（launcher 又把新后端输出丢进
    隐藏控制台）。现在先 flush，再显式追加 logs/server.log，最后才退出。
    """
    msg = "[..] 父进程 %d 已退出，后端自动关停" % pid
    try:
        print(msg)
    except Exception as _e:                                  # noqa: BLE001
        _qnote(_e, "server/app.py:parent-gone-print")
    for _s in (sys.stdout, sys.stderr):
        try:
            if _s is not None:
                _s.flush()
        except Exception as _e:                              # noqa: BLE001
            _qnote(_e, "server/app.py:parent-gone-flush")
    try:
        _path = _server_log_path()
        os.makedirs(os.path.dirname(_path), exist_ok=True)
        with open(_path, "a", encoding="utf-8") as _f:
            _f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
            _f.flush()
    except Exception as _e:                                  # noqa: BLE001
        _qnote(_e, "server/app.py:parent-gone-log")
    os._exit(0)


def _rearm_parent_watchdog(pid):
    """把看门狗重新指向 pid（pid<=0/None = 关闭）。返回规范化后的目标 pid。

    供 routes_status 的 POST /v1/server/parent 调用：重启后的新后端没有
    owner，重连的 CLI/TUI 用这个把生命周期重新绑到自己身上，避免关掉客户端
    留下孤儿后端；传 0 则显式解除看管（手动 xlly-server 场景）。
    """
    try:
        pid = int(pid or 0)
    except Exception:                                        # noqa: BLE001
        pid = 0
    if pid < 0 or pid == os.getpid():
        pid = 0
    global _WATCH_PARENT_PID
    with _WATCH_LOCK:
        _WATCH_PARENT_PID = pid or None
    _start_parent_watchdog()      # 幂等：只保证线程在跑，不会重置上面的目标
    return pid


def _start_parent_watchdog():
    """父进程（拉起我们的那个 CLI）没了就自杀，不留下孤儿后端。

    [2026-10-03 新增 · 孤儿后端根因]
    现象：关掉终端后 server.app 不跟着退，占着端口和内存，跑的还可能是
    旧代码 —— 实测残留过两个（11:52 起的听 8946、12:12 起的听 8889）。

    原因：_ensure_server 是 start_new_session=True 拉起的（故意脱离会话，
    想跨 CLI 重启复用一个后端）。可 Windows 上端口是按 ppid 派生的，
    重开终端父 PID 就变、端口也跟着变 —— 复用压根没生效，只剩「每次漏
    一个孤儿」这一个副作用。

    所以让后端自己看住父进程：XLLY_PARENT_PID 由 _ensure_server 显式传入；
    没传就不启用看门狗（线程仍在，只是目标为 None 时单纯睡觉）。
    [2026-10-22] 目标改为可接管（_rearm_parent_watchdog），见模块级说明。
    """
    global _WATCHER_STARTED, _WATCH_PARENT_PID
    with _WATCH_LOCK:
        if _WATCHER_STARTED:
            # 幂等：线程已在跑就只返回，**绝不重新读 env**。
            # [2026-10-22 修] 旧版这里每次都重新读 XLLY_PARENT_PID：POST
            # /v1/server/parent {"pid":0} 先把目标清成 None，再调本函数，
            # 于是又把 env 里那个旧 owner 装回去 —— 「关闭看门狗」实际无效，
            # 而且 GET 读回来仍是旧 pid。env 只允许作为**首次启动**的初值。
            return
        # 初次启动：只认显式传入的 XLLY_PARENT_PID，**不**退回 os.getppid()。
        # 原因：restart_safely 那类「短命助手进程」拉起后端后会立刻退出；若退回
        # getppid()，看门狗会在 5 秒宽限后把刚起好的后端自己杀掉 —— 重启就废了。
        # 没传 = 不启用看门狗（手动 xlly-server 场景，用户自己负责生命周期）。
        if _WATCH_PARENT_PID is None:
            try:
                raw = (os.environ.get("XLLY_PARENT_PID") or "").strip()
                pid = int(raw) if raw else 0
            except Exception:                                # noqa: BLE001
                pid = 0
            if pid > 0 and pid != os.getpid():
                _WATCH_PARENT_PID = pid
        _WATCHER_STARTED = True

    def _watch():
        time.sleep(5.0)          # 启动初期别误判
        while True:
            with _WATCH_LOCK:
                target = _WATCH_PARENT_PID
            # 目标为 None（未接管/已关闭）时只是睡，不退出。
            if target and not _pid_alive(target):
                _parent_gone(target)
            time.sleep(3.0)

    try:
        threading.Thread(target=_watch, name="parent-watchdog",
                         daemon=True).start()
    except Exception as _e:                                  # noqa: BLE001
        _qnote(_e, "server/app.py:1201")


def _needs_persistent_cwd(cwd: str = "") -> bool:
    """当前工作目录是不是**一次性**的（解密包挂在 /dev/shm，重启/退出即消失）。"""
    c = str(cwd or os.getcwd())
    return c.startswith("/dev/shm/") or "/.xlly-enc" in c


def _ensure_persistent_cwd(cwd: str = "") -> str:
    """应急：在一次性目录里启动时，切到 `<数据根>/work`（持久、可写）。

    [2026-10-18 修·云端实测] 云主机跑的是**加密包**：wrapper 解密到
    `/dev/shm/xlly-<pkg>/xlly-harness` 再在那里起 python。于是 agent 用相对路径
    写出的产物全落在 tmpfs —— 进程一退出/换包就没了；实测云端 `/goal` 把
    `cloud_goal_probe.txt` 写进 `/dev/shm/...`，证据核查随后判"盘上不存在"。
    桌面不受影响（cwd 是持久仓库目录），所以这里只在**一次性 cwd** 时切换。
    `cwd` 参数只给测试/显式调用用；生产不传 = 看当前进程。
    返回切换后的目录（没切换返回空串）。
    """
    if not _needs_persistent_cwd(cwd):
        return ""
    try:
        from .. import config as _cfg
        base = os.path.join(_cfg.ROOT_DIR, "work")
        os.makedirs(base, exist_ok=True)
        os.chdir(base)
        return base
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "server/app.py:persist-cwd")
        return ""


def serve(host="127.0.0.1", port=8765):
    """启动后端服务。"""
    _serve_preflight(host, port)
    srv = _serve_make_server(host, port)
    if srv is None:
        return
    _serve_enable_tls(srv)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n停止中…")
    finally:
        srv.server_close()
        # 注销 bus->SSE 桥（见模块顶部 _PROACTIVE_FW）：不注销的话，同进程里
        # 重建服务/跑测试会重复注册，一条主动提醒会在界面上出现多次。
        try:
            if _PROACTIVE_FW is not None:
                remove_forwarder(_PROACTIVE_FW)
        except Exception as _e_uf:                           # noqa: BLE001
            from ..quiet import note as _qnote_uf
            _qnote_uf(_e_uf, "server/app:proactive-sse-unbridge")
        _serve_shutdown()


def _serve_preflight(host, port) -> None:
    """看门狗 / 持久工作区 / 端口广播 / 完整初始化 / 就绪提示。"""
    print("XLLY Server 启动中…")
    # [2026-10-03] 先挂上看门狗：父 CLI 一死就自己退，不留孤儿
    _start_parent_watchdog()
    # [2026-10-18] 一次性目录（云端解密包）里启动时切到持久工作区，见函数注释
    _pw = _ensure_persistent_cwd()
    if _pw:
        print(f"[工作目录] 一次性目录 -> {_pw}（相对路径产物会落在这里，重启不丢）")
    # [2026-10-02 fix] 把本实例监听端口/地址记进进程内 STATE。
    # 方案 B 下每个终端一套独立实例，工具自请求必须打到「本进程」，
    # 否则会把状态改到别的实例上（表现为「切了工作区本终端没变」）。
    try:
        from ..state import STATE as _st
        _st["_server_port"] = port
        _st["_server_host"] = host
    except Exception as _e:
        _qnote(_e, "server/app.py:1217")
    _bootstrap()
    print()
    print("✓ 服务已就绪")
    print(f"  TUI: http://{host}:{port}/")
    print(f"  Web: http://{host}:{port}/  (浏览器)")
    print("  Ctrl+C 停止")
    print()


def _addr_in_use(exc) -> bool:
    """判定「端口被占用/不可绑定」这类值得重试再报告的监听失败（跨平台）。

    [2026-11-11 修·端口占用] 旧判据只认 `errno in (98, 48)`（Linux EADDRINUSE /
    macOS EADDRINUSE）。Windows 上实测：先用普通 socket 占住端口，再以
    `SO_REUSEADDR` 去 bind，抛的是 `PermissionError errno=13 winerror=10013`
    （另有 WSAEADDRINUSE=10048 的形态）——两个数都不在 (98, 48) 里，于是
    ① 不重试（旧进程还在退时直接就失败）；② 最后只打通用「无法监听 + WinError
    原文」，用户看不出其实是端口被占。
    Windows 只能看 `winerror`：`errno 13` 在 POSIX 是 EACCES（权限问题），
    把它当端口占用会让真正的权限错误白白重试。
    """
    if getattr(exc, "winerror", None) in (10048, 10013):
        return True
    return getattr(exc, "errno", None) in (98, 48, 10048)


def _serve_make_server(host, port):
    """按地址族建服务并处理端口占用；失败返回 None（给出排查命令，不出 traceback）。"""
    # [2026-09-28 fix] 端口被占用（上个进程没退干净或处于 TIME_WAIT）时，
    # 此前直接抛 OSError traceback 退出，用户只看到一堆栈。现在：
    # 1) 显式复用地址，减少 TIME_WAIT 造成的假冲突；
    # 2) 仍冲突则重试若干次，给旧进程退出留时间；
    # 3) 最终失败给出人话提示 + 可执行排查命令，而不是 traceback。
    import time as _time
    srv = None
    # [2026-10-11 修·IPv6] `ThreadingHTTPServer` 继承的 `address_family` 是 **AF_INET**，
    # 所以 `--host ::` 会直接 `[Errno -9] Address family for hostname not supported`
    # （实测：想把服务挂到 IPv6 让手机连，结果服务起来就崩）。
    # 这里按 host 选地址族：带 `:` 的（`::` / `::1` / v6 字面量）走 AF_INET6。
    # Linux 上 AF_INET6 默认 dual-stack（v4-mapped 也收），所以绑 `::` 不会把 v4 掐掉。
    _family = socket.AF_INET6 if ":" in str(host) else socket.AF_INET

    class _Srv(ThreadingHTTPServer):
        address_family = _family

        def server_bind(self):
            try:
                if self.address_family == socket.AF_INET6:
                    # 明确要求 dual-stack：绑 `::` 时也接 v4-mapped（跨平台一致）
                    self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            except Exception as _e:                              # noqa: BLE001
                _qnote(_e, "server/app.py:ipv6-v6only")
            ThreadingHTTPServer.server_bind(self)

        # [2026-10-23 D4.4] 慢请求超时：新连接 30s 内必须读到完整请求头，
        # 否则按慢速攻击处理断开（防 Slowloris 类连接占用）。
        def get_request(self):
            sock, addr = ThreadingHTTPServer.get_request(self)
            try:
                sock.settimeout(30)
            except Exception:
                pass
            return sock, addr
    for attempt in range(6):
        try:
            srv = _Srv((host, port), Handler)
            break
        except OSError as e:
            _busy = _addr_in_use(e)
            if _busy and attempt < 5:
                print(f"[等待] 端口 {port} 被占用，1s 后重试"
                      f"（{attempt + 1}/5）…")
                _time.sleep(1.0)
                continue
            if _busy:
                # [2026-11-11 修·端口占用] 重试用尽仍占着：点名「端口被占用」，
                # 而不是把 WinError 原文混在通用「无法监听」里（用户看不出原因）。
                print(f"[错误] 端口 {port} 被占用，无法在 {host} 上监听")
                print(f"       原因：{e}")
            else:
                print(f"[错误] 无法监听 {host}:{port}：{e}")
            _rc = ""
            try:
                from ..platforms import get_platform_adapter
                _rc = get_platform_adapter().get_restart_cmd()
            except Exception:
                _rc = "手动重启 xlly-harness 服务"
            print(f"       排查：结束占用 {port} 端口的进程，或换端口启动"
                  f"（--port <其它端口> / XLLY_PORT=<其它端口>）")
            print(f"             或执行安全重启：{_rc}")
            return None
    return srv


def _serve_enable_tls(srv) -> None:
    """公网口自签 TLS（客户端用固定指纹校验）；未配置则明文并提示。"""
    # [2026-10-11 新增·TLS] 公网口上套一层自签 TLS（客户端用**固定指纹**校验，
    # 不依赖 CA 体系 —— 自签证书走系统 CA 反而得关校验，那是更差的做法）。
    # 触发方式：环境变量 XLLY_TLS_CERT + XLLY_TLS_KEY 都指向 PEM 文件。
    # 不给就还是明文 HTTP（本机自用、回环场景零影响）。
    _cert = (os.environ.get("XLLY_TLS_CERT") or "").strip()
    _key = (os.environ.get("XLLY_TLS_KEY") or "").strip()
    if _cert and _key:
        try:
            import ssl as _ssl
            _ctx = _ssl.SSLContext(_ssl.PROTOCOL_TLS_SERVER)
            _ctx.load_cert_chain(_cert, _key)
            srv.socket = _ctx.wrap_socket(srv.socket, server_side=True)
            print(f"✓ TLS 已启用（自签证书 {_cert}）")
            try:
                import hashlib as _hl
                _der = _ssl.PEM_cert_to_DER_cert(open(_cert, encoding="utf-8").read())
                print("  证书指纹 sha256:%s"
                      % _hl.sha256(_der).hexdigest()[:32])
                print("  客户端要固定这个指纹 / 或把该证书当唯一 CA（见 agents_lang 文档）")
            except Exception:                                    # noqa: BLE001
                pass
        except Exception as e:                                   # noqa: BLE001
            import sys as _sys
            print(f"[!!] TLS 启用失败（{type(e).__name__}: {e}）—— 已回退明文 HTTP",
                  file=_sys.stderr)
    else:
        print("  （明文 HTTP：未设 XLLY_TLS_CERT/XLLY_TLS_KEY；回环自用无妨，"
              "公网请配 TLS）")


def _serve_shutdown() -> None:
    """合作式收尾：停回合 -> 停后台 worker -> 关 SQLite/事件库（WAL checkpoint）。"""
    # [2026-10-16 修·接线] 先**合作式**停掉在跑的回合再拆库：
    # 否则引擎线程被硬杀，盘上留"进行中"，重启后只能靠 resume 猜。
    try:
        _asked_sh, _left_sh = _stop_turns_on_shutdown()
        if _asked_sh:
            print("  已请求停止 %d 个在跑的回合%s"
                  % (_asked_sh,
                     "（%d 个没来得及收尾，进度已落盘、可续跑）" % _left_sh
                     if _left_sh else "（都已干净收尾）"))
    except Exception as _e_sh:                              # noqa: BLE001
        from ..quiet import note as _qnote
        _qnote(_e_sh, "app:shutdown turns")
    # [2026-10-16 修·接线] 后台 worker 也要合作式收（见 _stop_background_workers）
    try:
        _w_stopped = _stop_background_workers()
        if _w_stopped:
            print("  已请求停止后台 worker：%s" % "、".join(_w_stopped))
    except Exception as _e_w:                               # noqa: BLE001
        from ..quiet import note as _qnote
        _qnote(_e_w, "app:shutdown workers")
    # [2026-10-05] 关掉常驻 SQLite 连接。SQLite 在**最后一个连接关闭**时会对 WAL 做
    # checkpoint，把数据并回主库文件 —— 否则用户手工拷贝 data/xxx.db 只会拿到空库
    # （实测过：events.db 主文件 0 字节，数据全在 events.db-wal 里）。
    # 关停路径必须尽力而为：这里出错不能影响退出。
    try:
        from ..storage import sqlite_conn as _sqc
        _sqc.close_all()
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "app:shutdown sqlite")
    try:
        from ..events import db as _edb
        _edb.close()
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "app:shutdown events db")
    # history_db 也使用独立全局连接；漏关会占用 history.db 并阻止 WAL checkpoint。
    try:
        from ..storage import history_db as _hdb
        _hdb.close()
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "app:shutdown history db")
    # user_model 使用自己的模块级连接，不在 sqlite_conn 的登记表里；
    # 漏关会使 user_model.db / -wal 在 Windows 上被占用，也无法在退出时 checkpoint。
    try:
        from ..memory.user_model import store as _ums
        _ums.close()
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "app:shutdown user_model db")
    # [2026-11-07] Superagent HTTP 宿主：停掉专用 loop 线程并优雅关停运行时
    # （取消在飞会话、落快照）。没被访问过时这里是空操作。
    try:
        from . import routes_superagent
        routes_superagent.shutdown()
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "app:shutdown superagent")


def _stop_turns_on_shutdown(grace=5.0):
    """关停时**合作式**停掉所有在跑的回合；返回 `(请求停止数, 宽限期内没停下的数)`。

    [2026-10-16 修·接线] 由来：`server/turns.interrupt_all()`（模块 docstring 写着
    "Turn 管理，支持中断和延迟清理"）一直存在，但**全仓没有任何调用者** ——
    于是 Ctrl-C 关服务时，正在跑的引擎线程（goal / team）是被进程退出**硬杀**的：
    盘上留下"进行中"的状态，重启后只能靠 `boot/resume` 猜是不是断在半路。
    现在：先置停止标记（引擎会在下一个事件边界停下并**落 PAUSED**，进度可续跑），
    再给一小段宽限时间让它们落盘。**有界**（不吃掉用户按 Ctrl-C 的耐心），
    并且如实报出"还有几个没来得及" —— 不假装都干净收尾了。
    """
    import time as _time
    from . import turns as _turns
    try:
        asked = int(_turns.interrupt_all() or 0)
    except Exception as _e:                                     # noqa: BLE001
        from ..quiet import note as _qnote
        _qnote(_e, "app:shutdown interrupt_all")
        return 0, 0
    left = 0
    if asked:
        try:
            _deadline = _time.time() + max(0.0, float(grace or 0.0))
            while _time.time() < _deadline:
                left = len(_turns.list_active())
                if not left:
                    break
                _time.sleep(0.2)
            left = len(_turns.list_active())
        except Exception as _e:                                 # noqa: BLE001
            from ..quiet import note as _qnote
            _qnote(_e, "app:shutdown wait")
            left = 0
    return asked, left


def _stop_background_workers():
    """关停时**合作式**收拾后台 worker；返回被请求停止的 worker 名列表。

    [2026-10-16 修·接线] `growth/queue.py` 的 worker 在启动时被 `start_worker()` 起
    （见本文件 bootstrap），但 `stop_worker()` **零调用** —— 关停时它可能在写
    "学习队列"文件的半途被进程退出打断（它是 daemon，进程一走线程就没了）。
    这里只置停止标记（合作式：worker 会在下一轮循环边界自己退出），不阻塞退出。
    """
    stopped = []
    try:
        from ..growth import queue as _gq
        _gq.stop_worker()
        stopped.append("growth-queue")
    except Exception as e:                                      # noqa: BLE001
        print("  (队列 worker 收尾提示：%s)" % e)
    return stopped


def _one_time_migrations():
    """启动时的一次性数据迁移（**幂等**）。

    返回 `{"sessions_moved": n, "stats_carry": d, "errors": [...]}`。

    [2026-10-16 修·接线] 这两个函数一直存在、注释也写明各自用途，但全仓**零调用**：

      · `storage/sessions.migrate_old()` —— 老版把会话放在 `sessions/<名>.json`，
        新版读 `sessions/<工作区>/<名>.json`。不迁移的话，升级后用户的旧会话
        **看起来"全没了"**（文件其实还在，只是不再被列出）；
      · `storage/token_stats.backfill_carry()` —— 把"按日统计启用之前"的历史累计
        记为结转（幂等）。不补的话日报/月报/年报**少算**那段历史。

    两个都是幂等的，所以放在启动引导里跑一次；失败只记账，**绝不影响启动**。
    """
    out = {"sessions_moved": 0, "stats_carry": 0, "errors": []}
    try:
        from ..storage import sessions as _ses
        out["sessions_moved"] = int(_ses.migrate_old() or 0)
    except Exception as e:                                      # noqa: BLE001
        out["errors"].append("sessions.migrate_old: %s" % e)
    try:
        from ..storage import token_stats as _ts
        _diff, _wrote = _ts.backfill_carry()
        out["stats_carry"] = int(_diff or 0) if _wrote else 0
    except Exception as e:                                      # noqa: BLE001
        out["errors"].append("token_stats.backfill_carry: %s" % e)
    return out


def main():
    import sys
    # [2026-10-02] 支持环境变量指定端口/地址，供多实例隔离使用：
    # 每个实例一套 XLLY_DATA + 一个 XLLY_PORT，互不干扰。
    # 命令行参数优先级更高，便于临时覆盖。
    # [2026-10-18 修·坏输入直接崩] 端口解析统一走 os_compat.parse_port：
    # 环境变量/命令行写错时给一句人能看懂的话并非零退出，而不是 ValueError traceback。
    port, _perr = parse_port(os.environ.get("XLLY_PORT") or 8765)
    if _perr:
        print("[!!] 环境变量 XLLY_PORT %s" % _perr)
        print("     修法：改成 1-65535 的整数，例如 XLLY_PORT=8765；或删掉该变量用默认 8765")
        raise SystemExit(2)
    host = os.environ.get("XLLY_HOST") or "127.0.0.1"
    for i, a in enumerate(sys.argv):
        if a == "--port" and i + 1 < len(sys.argv):
            port, _perr = parse_port(sys.argv[i + 1])
            if _perr:
                print("[!!] 参数 --port %s" % _perr)
                raise SystemExit(2)
        if a == "--host" and i + 1 < len(sys.argv):
            host = sys.argv[i + 1]
    # [2026-10-10 新增] 对外绑定必须先有 token。
    # 闸门在 _authorized 里是"运行时"的（未配 token 只信回环），但把服务绑到
    # 0.0.0.0 却没有任何令牌，等于把一个能执行 run_shell 的接口挂到网上，
    # 靠请求时再拒绝太晚了（还可能被 /health、静态页误导成"已经安全"）。
    # 这里直接拒绝启动并给出可复制的修法 —— fail-closed，且不静默。
    if host not in ("127.0.0.1", "localhost", "::1"):
        if not _server_token():
            print("[!!] 拒绝启动：监听 %s 会把 HTTP 接口（含 /v1/tools/call）"
                  "暴露给本机之外，但 [server].token 未配置。" % host,
                  file=sys.stderr, flush=True)
            print("     二选一：① 改回 --host 127.0.0.1；"
                  "② 先写 [server] token = \"<随机串>\" 到配置再启动。",
                  file=sys.stderr, flush=True)
            raise SystemExit(2)
    # [2026-10-09 新增] 启动时如实打印数据根与来源：两个数据根（便携 data/ 与
    # ~/.xlly_harness）并存过，读错库时界面毫无提示，插件/经验/历史全空。
    try:
        from .. import config as _cfg
        _rr = _cfg.root_report()
        print("[数据根] %s（来源 %s）" % (_rr["root"], _rr["origin"]),
              file=sys.stderr, flush=True)
        if _rr.get("divergence"):
            print("[!!] %s" % _rr["divergence"], file=sys.stderr, flush=True)
    except Exception as _e:
        _qnote(_e, "server/app.py:1314")
    serve(host, port)


if __name__ == "__main__":
    main()

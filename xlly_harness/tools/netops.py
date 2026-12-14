"""网络诊断工具（跨平台，纯标准库）。

[2026-10-02 新增 · 网络能力扩展]

现有网络工具偏「取内容」（web_search / web_read / http_fetch / download）。
本模块补「查网络本身」：

  net_dns        域名解析（A / 多地址）
  net_ping       连通性与延迟
  net_http_probe 探测 URL 状态码 / 响应头 / 重定向
  net_cert       TLS 证书链与到期时间

全部不依赖外部命令也能工作（能用就并发用命令），失败给可读原因。
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import urllib.request

from .registry import tool
from .timeout_policy import is_timeout_error
from ..utils import os_compat as osc
from ..quiet import note as _qnote


def _run(cmd, timeout=12):
    # [2026-10-02 编码] 同 sysops：收原始字节再智能解码，
    # 别用 text=True + encoding="utf-8"（Windows 系统命令是 GBK）。
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return r.returncode, osc.decode_bytes((r.stdout or b"") + (r.stderr or b""))
    except Exception:
        return 1, ""


@tool("net_dns",
      "解析域名，返回 IP 地址（相当于 nslookup）。跨平台，纯标准库。",
      {"host": {"type": "string", "description": "域名，如 example.com"}},
      ["host"])
def _dns(host):
    h = str(host or "").strip().replace("http://", "").replace("https://", "")
    h = h.split("/")[0]
    if not h:
        return "[!!] 需要域名"
    out = []
    try:
        infos = socket.getaddrinfo(h, None)
        ips = sorted({i[4][0] for i in infos})
        out.append("解析 %s ->" % h)
        for ip in ips[:10]:
            out.append("  %s" % ip)
    except Exception as e:
        out.append("[!!] 解析失败：%s" % e)
    return "\n".join(out)


@tool("net_ping",
      "测试到主机的连通性与延迟。Windows 用 ping -n，类 Unix 用 ping -c。",
      {"host": {"type": "string", "description": "域名或 IP"},
       "count": {"type": "integer", "description": "次数，默认 4"}},
      ["host"])
def _ping(host, count=4):
    h = str(host or "").strip()
    if not h:
        return "[!!] 需要主机"
    try:
        n = max(1, min(int(count or 4), 10))
    except Exception:
        n = 4
    if osc.is_windows():
        cmd = ["ping", "-n", str(n), h]
    elif sys.platform == "darwin":
        cmd = ["ping", "-c", str(n), h]
    else:
        cmd = ["ping", "-c", str(n), h]
    rc, out = _run(cmd, timeout=20)
    if out.strip():
        return "ping %s（%d 次）:\n%s" % (h, n, out.strip()[:1200])
    return "[!!] ping 不可用或无输出（Android 部分环境需要权限）"


# [2026-11-07 统一口径] `import time` 与下面的 `Budget` 类**故意**放在文件
# 中段而不是顶部：第 74 行的 sys.platform 被
# tests/platform_concentration_test.py 按**行号**冻结为基线，顶部多一行都会
# 让该行漂移，守卫立刻报「基线外新增 + 基线滞留」。Budget 供网络类工具共用
# （browser_cdp / pc_link 从本模块 import）；更彻底的做法是新建
# tools/_budget.py，但新文件不在本路授权内。
import time


class Budget:
    """总超时预算：只认**真实流逝时间**（time.monotonic），不是「只算 sleep」。

    [2026-11-07 统一口径] 这类工具的典型错法是同一个：
        t0 = time.time()
        while time.time() - t0 < tmo:      # 只量到了 sleep
            do_something()                 # 它自己的 timeout 不计入
            time.sleep(iv)
    于是一次 CDP 往返（20s）或一次 TCP connect（5s）可以整段落在预算外面，
    声明 20 秒实际能阻塞 26–40 秒，回执却写「等了 20 秒」。
    正例是 `tools/web.py::_run_with_retry`：它把 `deadline - now` 作为
    剩余秒数交给每次尝试。本类是同一做法的跨线程版本：

      · `cap(want)`：把子操作的超时压到剩余预算内（子操作自己必须真的用它）；
      · `sleep(want)`：按剩余预算截短的 sleep；
      · `expired()` / `spent()` / `left()`：预算状态的唯一事实源。

    边界：`cap()` 在预算已耗尽时仍返回 `floor`（默认 50ms），所以总耗时上限是
    「total + floor」，不会因为子操作下限而无限外溢。
    """

    def __init__(self, total):
        try:
            self.total = max(0.0, float(total))
        except (TypeError, ValueError):
            self.total = 0.0
        self._t0 = time.monotonic()

    def left(self):
        """剩余预算（秒，最小 0）。"""
        return max(0.0, self.total - (time.monotonic() - self._t0))

    def spent(self):
        """已用真实耗时（秒）。"""
        return time.monotonic() - self._t0

    def expired(self):
        return self.left() <= 0.0

    def cap(self, want, floor=0.05):
        """子操作该用的超时：不超过剩余预算；耗尽时给 floor 粒度的下限。"""
        try:
            w = max(float(floor), float(want))
        except (TypeError, ValueError):
            w = max(float(floor), 1.0)
        left = self.left()
        return w if left >= w else max(float(floor), left)

    def sleep(self, want):
        """按剩余预算截短的 sleep；返回 True 表示还有预算可继续。"""
        try:
            w = max(0.0, float(want))
        except (TypeError, ValueError):
            w = 0.0
        iv = min(w, self.left())
        if iv > 0:
            time.sleep(iv)
        return not self.expired()


# [2026-11-07 工具扩展] 本文件第 74 行的 sys.platform 被
# tests/platform_concentration_test.py 按**行号**冻结为基线，所以扩展一律
# 落在该行之下：本段只给 net_http_probe / net_cert 加参数，不动 net_dns、
# net_ping，也不新增工具名。
def _probe_one(u, timeout, retries, backoff, headers, method, body,
               no_redirect, head_only):
    """探测单个 URL，返回 (ok, 状态码/错误类, 毫秒, 多行详情)。

    默认参数（retries=0 / 无 header / GET / 不禁止重定向）与扩展前逐字一致：
    仍是 urllib.request.urlopen + 同一套输出行。探测**不**走 egress 出口
    裁决 —— 它是内网/本机诊断工具，走裁决会连局域网地址都探不了（与扩展前
    的行为保持一致）。
    """
    import time
    from .web import _run_with_retry
    use_method = str(method or "").strip().upper() or (
        "HEAD" if head_only else "GET")
    data = str(body).encode("utf-8") if body else None
    hdrs = {"User-Agent": "xlly-probe/1.0"}
    try:
        hdrs.update(dict(headers or {}))
    except (TypeError, ValueError):
        return False, "参数错误", 0.0, "[!!] headers 需要对象（键值对）"

    def once(left):
        req = urllib.request.Request(u, data=data, method=use_method,
                                     headers=hdrs)
        if no_redirect:
            from .web import _NoRedirect
            return urllib.request.build_opener(_NoRedirect).open(req,
                                                                 timeout=left)
        return urllib.request.urlopen(req, timeout=left)

    t0 = time.time()
    try:
        resp = _run_with_retry(once, retries, backoff, timeout)
        with resp:
            ms = (time.time() - t0) * 1000
            lines = ["URL: %s" % u,
                     "状态码: %s %s" % (resp.status, resp.reason),
                     "耗时: %.0f ms" % ms,
                     "最终地址: %s" % resp.geturl(),
                     "响应头:"]
            for k, v in list(resp.headers.items())[:12]:
                lines.append("  %s: %s" % (k, v))
            return True, "%s %s" % (resp.status, resp.reason), ms, "\n".join(lines)
    except urllib.error.HTTPError as e:
        ms = (time.time() - t0) * 1000
        code = int(getattr(e, "code", 0) or 0)
        if no_redirect and 300 <= code < 400:
            try:
                loc = (e.headers.get("Location", "") if e.headers else "")
            except Exception:
                loc = ""
            return False, "%d 未跟随" % code, ms, (
                "[重定向未跟随] %d %s -> %s" % (code, e.reason,
                                                loc or "(无 Location)"))
        return False, type(e).__name__, ms, (
            "[!!] 探测失败（%.0f ms）：%s: %s" % (ms, type(e).__name__, e))
    except Exception as e:
        ms = (time.time() - t0) * 1000
        prefix = "[超时]" if is_timeout_error(e) else "[!!]"
        return False, type(e).__name__, ms, (
            "%s 探测失败（%.0f ms）：%s: %s"
            % (prefix, ms, type(e).__name__, e))


def _probe_many(items, timeout, retries, backoff, headers, method, body,
                no_redirect, head_only, workers):
    """并发探测一组 URL；单项失败只影响该项自己的结果行。"""
    import time
    from concurrent.futures import ThreadPoolExecutor
    w = max(1, min(int(workers or 4), 16))
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=min(w, len(items))) as ex:
        results = list(ex.map(
            lambda x: _probe_one(x, timeout, retries, backoff, headers,
                                 method, body, no_redirect, head_only),
            items))
    total_ms = (time.time() - t0) * 1000
    lines = ["[批量] 共 %d 项 / 并发 %d / 总耗时 %.0f ms" % (
        len(items), w, total_ms)]
    for i, (u, r) in enumerate(zip(items, results), 1):
        ok, code, ms, _detail = r
        lines.append("[%d] %s  %s  %s （%.0f ms）" % (
            i, "ok" if ok else "!!", u, code, ms))
    return "\n".join(lines)


@tool("net_http_probe",
      "探测 URL：状态码 / 响应头 / 是否重定向 / 耗时。纯标准库实现。"
      "可传 headers/method/body/no_redirect/head_only 控制请求，"
      "retries/backoff 控制重试；传 targets 可并发探测一组 URL，"
      "返回每项成败与耗时，单项失败不影响其余。",
      {"url": {"type": "string", "description": "完整 URL，如 https://example.com"},
       "targets": {"type": "array", "items": {"type": "string"},
                   "description": "批量探测的 URL 列表（与 url 二选一）"},
       "timeout": {"type": "number", "description": "单项超时秒数，默认 10"},
       "retries": {"type": "integer", "description": "失败重试次数，默认 0"},
       "backoff": {"type": "number", "description": "退避基数秒数，默认 0.5"},
       "headers": {"type": "object", "description": "自定义请求头"},
       "method": {"type": "string", "description": "HTTP 方法，默认 GET"},
       "body": {"type": "string", "description": "请求体"},
       "no_redirect": {"type": "boolean",
                       "description": "true=不跟随重定向，直接报 3xx"},
       "head_only": {"type": "boolean", "description": "true=只用 HEAD 探测"},
       "workers": {"type": "integer",
                   "description": "批量并发数，默认 4（上限 16）"}},
      ["url"])
def _http_probe(url="", timeout=10, retries=0, backoff=0.5, headers=None,
                method="", body="", no_redirect=False, head_only=False,
                targets=None, workers=4):
    try:
        tmo = max(2, min(float(timeout or 10), 60))
    except (TypeError, ValueError):
        tmo = 10
    if isinstance(targets, str):
        items = [targets.strip()] if targets.strip() else []
    else:
        items = [str(x).strip() for x in (targets or []) if str(x).strip()]
    if items:
        norm = [x if x.startswith(("http://", "https://")) else "https://" + x
                for x in items]
        return _probe_many(norm, tmo, retries, backoff, headers, method, body,
                           no_redirect, head_only, workers)
    u = str(url or "").strip()
    if not u:
        return "[!!] 需要 URL"
    if not u.startswith(("http://", "https://")):
        u = "https://" + u
    _ok, _code, _ms, detail = _probe_one(
        u, tmo, retries, backoff, headers, method, body, no_redirect,
        head_only)
    return detail


@tool("net_cert",
      "查看一个 HTTPS 站点的 TLS 证书：主体 / 签发者 / 有效期 / 剩余天数。"
      "可传 timeout/retries/backoff 控制连接超时与重试。",
      {"host": {"type": "string", "description": "域名，如 example.com"},
       "port": {"type": "integer", "description": "端口，默认 443"},
       "timeout": {"type": "number", "description": "连接超时秒数，默认 10"},
       "retries": {"type": "integer", "description": "失败重试次数，默认 0"},
       "backoff": {"type": "number", "description": "退避基数秒数，默认 0.5"}},
      ["host"])
def _cert(host, port=443, timeout=10, retries=0, backoff=0.5):
    import ssl
    import datetime
    h = str(host or "").strip().replace("https://", "").split("/")[0]
    h = h.split(":")[0]
    if not h:
        return "[!!] 需要域名"
    try:
        p = int(port or 443)
    except Exception:
        p = 443
    try:
        tmo = max(2, min(float(timeout or 10), 60))
    except (TypeError, ValueError):
        tmo = 10
    try:
        from .web_advanced import _with_retry_socket

        def attempt():
            ctx = ssl.create_default_context()
            with socket.create_connection((h, p), timeout=tmo) as sock:
                with ctx.wrap_socket(sock, server_hostname=h) as ss:
                    return (ss.getpeercert(binary_form=True), ss.getpeercert())

        der, cert = _with_retry_socket(attempt, retries, backoff)
    except Exception as e:
        return "[!!] 取证书失败：%s: %s" % (type(e).__name__, e)
    lines = ["主机: %s:%d" % (h, p)]
    subj = cert.get("subject") or []
    issuer = cert.get("issuer") or []
    lines.append("主体: %s" % _flatten(subj))
    lines.append("签发者: %s" % _flatten(issuer))
    nb = cert.get("notBefore", "")
    na = cert.get("notAfter", "")
    lines.append("生效: %s" % nb)
    lines.append("到期: %s" % na)
    try:
        exp = datetime.datetime.strptime(na, "%b %d %H:%M:%S %Y %Z")
        days = (exp - datetime.datetime.utcnow()).days
        lines.append("剩余天数: %d %s" % (days, "（即将过期！）" if days < 14 else ""))
    except Exception as _e:
        _qnote(_e, "tools/netops.py:155")
    try:
        lines.append("指纹(sha256 长度): %d 字节 DER" % len(der or b""))
    except Exception as _e:
        _qnote(_e, "tools/netops.py:159")
    return "\n".join(lines)


def _flatten(rdns) -> str:
    try:
        parts = []
        for tup in rdns:
            for k, v in tup:
                if k in ("commonName", "organizationName"):
                    parts.append("%s=%s" % (k, v))
        return ", ".join(parts) or "(无)"
    except Exception:
        return "(无)"

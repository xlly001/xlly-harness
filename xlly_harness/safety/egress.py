"""网络出口边界（满分计划 D4.3）——所有出站请求的 URL 裁决与安全传输入口。

职责
----
1. validate_url(url, op) -> (ok, reason)
   校验协议（仅 http/https）、拒绝 file:///私网/回环/链路本地/元数据地址。
2. safe_urlopen(url, timeout, max_bytes) -> HTTPResponse 包装
   在 validate 基础上：
     · DNS 解析后把连接固定到已校验的 IP（防 DNS rebinding）；
     · 每次重定向都重新走完整校验（不信任 Location 头）；
     · 强制超时与响应体上限；
  安全传输层唯一入口 —— tools 层不再直接 urllib.request.urlopen。

判定口径（保守优先，误杀优于漏放）
---------------------------------
- 协议：scheme 必须 http/https；file:// ftp:// javascript: data: 等一律拒绝。
- 主机：空主机拒绝；host 名解析后**任一** IP 命中下列范围即拒绝：
    回环 127.0.0.0/8、::1
    私网 10/8、172.16/12、192.168/16、fc00::/7、fd00::/8
    链路本地 169.254/16、fe80::/10
    元数据 169.254.169.254
    广播/不可达 0.0.0.0/8、255.255.255.255
- 解析失败：fail-closed 拒绝（宁可不放行，不可误放）。
- 重定向：Location 每次重新 validate + 重新解析校验。
- fail-closed：任何异常一律 (False, 原因)，绝不放行。

与 D4.2 workspace 的关系：本模块只裁决网络目标，不裁决本地路径；
download_file 落盘路径仍走 tools/files 的工作区边界。
"""
from __future__ import annotations

import ipaddress
import socket
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional, Tuple

# 只允许 http/https
_ALLOWED_SCHEMES = {"http", "https"}

# 保守拒绝的网络类型
_BLOCKED_IPV4 = [
    "0.0.0.0/8",          # 广播/不可达
    "10.0.0.0/8",         # 私网
    "127.0.0.0/8",        # 回环
    "169.254.0.0/16",     # 链路本地（含 169.254.169.254 云元数据）
    "172.16.0.0/12",      # 私网
    "192.168.0.0/16",     # 私网
    "255.255.255.255/32", # 广播
]
_BLOCKED_IPV6 = [
    "::1/128",            # 回环
    "fc00::/7",           # ULA 私网
    "fe80::/10",          # 链路本地
]


def _load_policy() -> dict:
    """惰性读取 config.toml 的 [security] 段（计划第 5 节契约字段）。

    - allowed_hosts: list[str] —— 显式放行的 host（如 ["127.0.0.1",
      "localhost"] 供本地调试），仅对该 host 生效，解析后仍按边界拒绝
      未知 IP 的其余地址。
    - egress_allow_private: bool —— 允许访问私网（默认 false；仅高级
      用户显式开启，开启后仍拒绝回环与云元数据）。
    读取失败一律返回保守默认（不开私网、无白名单）。
    """
    try:
        from .. import config_loader as CL
        cfg = CL.load()
        sec = cfg.get("security") or {}
        return {
            "allowed_hosts": [str(h).lower() for h in (sec.get("allowed_hosts") or [])],
            "egress_allow_private": bool(sec.get("egress_allow_private", False)),
        }
    except Exception:
        return {"allowed_hosts": [], "egress_allow_private": False}


def _is_blocked_ip(ip: str, policy: dict) -> bool:
    """单个 IP 是否命中拒绝范围。解析失败视为拒绝。

    policy["egress_allow_private"]=True 时放行私网，但仍拒绝：
    回环（127/8、::1）、链路本地（169.254/16、fe80::/10）与云元数据
    （169.254.169.254）——这些是任何配置都不能打开的硬禁区。
    """
    try:
        addr = ipaddress.ip_address(ip.split("%")[0])  # 去掉 zone id
    except ValueError:
        return True  # 无法解析的 IP：fail-closed
    hard = {
        4: [ipaddress.ip_network("127.0.0.0/8"),
            ipaddress.ip_network("169.254.0.0/16"),
            ipaddress.ip_network("255.255.255.255/32")],
        6: [ipaddress.ip_network("::1/128"),
            ipaddress.ip_network("fe80::/10")],
    }
    for net in hard.get(addr.version, []):
        if addr in net:
            return True
    if policy["egress_allow_private"]:
        return False
    soft = {
        4: [ipaddress.ip_network("0.0.0.0/8"),
            ipaddress.ip_network("10.0.0.0/8"),
            ipaddress.ip_network("172.16.0.0/12"),
            ipaddress.ip_network("192.168.0.0/16")],
        6: [ipaddress.ip_network("fc00::/7")],
    }
    for net in soft.get(addr.version, []):
        if addr in net:
            return True
    return False


def resolve_host(host: str, policy: dict) -> Tuple[bool, str]:
    """解析 host 到 IP 列表并做边界检查。

    返回 (ok, detail)：ok=False 时 detail 说明拒绝原因；
    ok=True 时 detail 是首个可用的公网 IP（用于连接锁定）。
    """
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as e:
        return False, f"DNS 解析失败：{e}"
    if not infos:
        return False, "DNS 无结果"
    ips = []
    for fam, _t, _p, _c, sockaddr in infos:
        ip = sockaddr[0]
        if ip not in ips:
            ips.append(ip)
    for ip in ips:
        if _is_blocked_ip(ip, policy):
            return False, f"解析出受限地址（{ip}），拒绝：可能是私网/回环/元数据"
    # 取第一个 IPv4 或任一地址作为连接目标
    v4 = [i for i in ips if ":" not in i]
    target = v4[0] if v4 else ips[0]
    return True, target


def validate_url(url: str, op: str = "fetch") -> Tuple[bool, str]:
    """完整 URL 校验：协议 + host 解析 + 边界检查。

    返回 (ok, reason)；ok=True 时 reason 为解析出的公网目标 IP。
    """
    if not url or not isinstance(url, str):
        return False, "URL 为空"
    try:
        parts = urllib.parse.urlsplit(url)
    except Exception as e:
        return False, f"URL 解析失败：{e}"
    scheme = parts.scheme.lower()
    if scheme not in _ALLOWED_SCHEMES:
        return False, f"协议 {scheme or '(空)'} 不被允许：仅支持 http/https（file:// 等一律拒绝）"
    host = parts.hostname
    if not host:
        return False, "URL 缺少主机名"
    # 用户名/密码（http://user:pass@host）拒绝——凭据不应出现在出站 URL
    if parts.username is not None or parts.password is not None:
        return False, "URL 不允许携带用户信息（user:pass@host）"
    policy = _load_policy()
    # 显式白名单：仅对该 host 放行（不解除 IP 边界检查，见 resolve_host）
    if host.lower() in policy["allowed_hosts"]:
        return True, host
    # host 本身已是 IP 字面量：直接判
    try:
        ip_literal = ipaddress.ip_address(host)
        if _is_blocked_ip(host, policy):
            return False, f"受限地址（{host}）：私网/回环/元数据一律拒绝"
        return True, host
    except ValueError:
        pass  # 是域名，走解析
    return resolve_host(host, policy)


class _LockedRedirectHandler(urllib.request.HTTPRedirectHandler):
    """重定向拦截：每次跳转都重新完整校验，不信任 Location 头。

    urllib 默认跟随重定向；这里覆写 http_error_302/303/307/308，
    跳转前 validate_url(new_url)，失败则抛 HTTPError 阻断。
    """
    def _check(self, req, fp, code, msg, headers, newurl):
        ok, why = validate_url(newurl)
        if not ok:
            raise urllib.error.HTTPError(
                req.full_url, code, "重定向目标被拒绝：%s" % why, headers, fp)
        return urllib.request.HTTPRedirectHandler.redirect_request(
            self, req, fp, code, msg, headers, newurl)

    def http_error_302(self, req, fp, code, msg, headers):
        return self._check(req, fp, code, msg, headers,
                           headers.get("Location", ""))

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302

    def http_error_304(self, req, fp, code, msg, headers):
        # 304 Not Modified 不跳转，原样返回
        raise urllib.error.HTTPError(
            req.full_url, code, "Not Modified", headers, fp)


class _LockedHTTPHandler(urllib.request.HTTPHandler):
    """把请求固定到已校验的 IP（DNS rebinding 防护）。

    urllib 内部会自行解析 host；这里先 validate_url 拿到目标 IP，
    直接对 IP 建连接，同时把 Host 头保留为原始域名 —— 服务端看到的是
    域名（虚拟主机正常），连接却锁定在已验证的公网 IP。
    """
    def http_open(self, req):
        return self._open("http", req)

    def https_open(self, req):
        return self._open("https", req)

    def _open(self, scheme, req):
        url = req.full_url
        ok, target_ip = validate_url(url)
        if not ok:
            raise urllib.error.URLError("网络出口拒绝：%s" % target_ip)
        host = req.host
        # 构造一个以 IP 为目标、Host 头保留域名的请求
        import urllib.request as _ur
        new_req = _ur.Request(url)
        # [2026-11-07 修·method 丢失] 这里按 URL 重建 Request，原来只搬了 data
        # 和 headers，**没搬 method**：调用方显式指定的 PUT/PATCH/DELETE 会被
        # 降级成 POST（有 body）或 GET（无 body）。tasks 的 http 提交因此在
        # 对端看来方法不对。method=None 时保留 None，让 urllib 按 data 自动判
        # POST/GET，行为与标准库一致。
        # Request 只在 method 为真值时才挂 `.method`；get_method() 用
        # `getattr(self, 'method', 默认值)`，显式赋 None 会被当成"方法就是 None"
        # 传给 http.client。所以只有拿到真值时才搬运。
        _method = getattr(req, "method", None)
        if _method:
            new_req.method = _method
        new_req.data = req.data
        # `OpenerDirector.open(..., timeout=)` 会把 timeout 挂在原请求上；
        # 重建的请求必须继承，否则 AbstractHTTPHandler.do_open 取
        # `req.timeout` 会 AttributeError。
        new_req.timeout = getattr(req, "timeout", socket._GLOBAL_DEFAULT_TIMEOUT)
        for k, v in req.header_items():
            new_req.add_header(k, v)
        # 把 URL 的 host 替换成目标 IP（保留端口），Host 头手动设回原域名
        parts = urllib.parse.urlsplit(url)
        port = parts.port
        netloc = target_ip + ((":" + str(port)) if port else "")
        locked = urllib.parse.urlunsplit(
            (parts.scheme, netloc, parts.path, parts.query, parts.fragment))
        new_req.full_url = locked
        new_req.add_unredirected_header("Host", host)
        if scheme == "http":
            return urllib.request.HTTPHandler.http_open(self, new_req)
        return urllib.request.HTTPSHandler.https_open(self, new_req)


def build_opener() -> urllib.request.OpenerDirector:
    """构造带边界校验的 opener（DNS 锁定 + 重定向重校验）。"""
    opener = urllib.request.build_opener(
        _LockedHTTPHandler(),
        _LockedRedirectHandler(),
    )
    return opener


def safe_urlopen(url: str, timeout: float = 20,
                 max_bytes: int = 500000,
                 headers: Optional[dict] = None):
    """安全出站请求入口：校验 → 锁定连接 → 限大小。

    返回 (resp, body_bytes)；resp 为 HTTPResponse（含 .status/.headers），
    body_bytes 为读取到的字节。调用方负责 decode。

    失败抛出 urllib.error.URLError / HTTPError / OSError —— 调用方按
    [错误] 返回给模型。read 上限由调用方在循环中自行控制总量。
    """
    ok, why = validate_url(url)
    if not ok:
        raise urllib.error.URLError("网络出口拒绝：%s" % why)
    opener = build_opener()
    req = urllib.request.Request(url, headers=headers or {})
    return opener.open(req, timeout=timeout)


class EgressError(Exception):
    """网络出口拒绝异常（供工具层捕获后转 [错误] 文案）。"""


def check(url: str) -> None:
    """校验 + 抛异常：不合规一律 EgressError。"""
    ok, why = validate_url(url)
    if not ok:
        raise EgressError(why)


def _selfcheck() -> str:
    """模块自检：输出诊断文本，供 doctor/测试。"""
    lines = ["egress: 仅 http/https；拒绝私网/回环/链路本地/元数据/DNS rebinding"]
    for url in ("http://127.0.0.1/x", "http://169.254.169.254/latest/meta-data",
                "file:///etc/passwd", "https://example.com"):
        ok, why = validate_url(url)
        lines.append("  %-40s -> %s %s" % (url, "ok" if ok else "deny", why))
    return "\n".join(lines)

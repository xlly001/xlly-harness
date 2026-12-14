"""侦察与 CTF 工具集（2026-10-03）。

定位：与 tools/secops.py（对外侦察）、tools/infosec.py（对内取证）互补，
本模块补「编码链 / 指纹 / 公开信息查询」这一段。

[!] 使用边界：只对你自己拥有、或已获授权 的目标使用。本模块全部是
    单次读取或单次探测，不含爆破、不写目标、不绕过认证、不生成攻击载荷。

纯 stdlib，零第三方依赖。
"""
import base64
import binascii
import json
import re
import socket
import urllib.parse
import urllib.request

from .registry import tool
from ..quiet import note as _qnote


# ── 编码链 ─────────────────────────────────────────────

@tool("hack_codec",
      "编码/解码转换（CTF 与排查乱码通用）。action=encode|decode；"
      "scheme 取 base64 / base64url / hex / url / html / rot13 / binary / reverse。",
      {"action": {"type": "string"}, "text": {"type": "string"},
       "scheme": {"type": "string"}}, ["action", "text", "scheme"])
def _hack_codec(action, text, scheme):
    import codecs as _c
    act = (action or "").strip().lower()
    sc = (scheme or "").strip().lower()
    s = text or ""
    enc = {
        "base64": lambda x: base64.b64encode(x.encode()).decode(),
        "base64url": lambda x: base64.urlsafe_b64encode(x.encode()).decode(),
        "hex": lambda x: x.encode().hex(),
        "url": lambda x: urllib.parse.quote(x, safe=""),
        "html": lambda x: x.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"),
        "rot13": lambda x: _c.encode(x, "rot13"),
        "binary": lambda x: " ".join(format(b, "08b") for b in x.encode()),
        "reverse": lambda x: x[::-1],
    }
    dec = {
        "base64": lambda x: base64.b64decode(x + "=" * (-len(x) % 4)).decode("utf-8", "replace"),
        "base64url": lambda x: base64.urlsafe_b64decode(x + "=" * (-len(x) % 4)).decode("utf-8", "replace"),
        "hex": lambda x: binascii.unhexlify(re.sub(r"[\s:.-]", "", x)).decode("utf-8", "replace"),
        "url": lambda x: urllib.parse.unquote(x),
        "html": lambda x: x.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&"),
        "rot13": lambda x: _c.encode(x, "rot13"),
        "binary": lambda x: bytes(int(b, 2) for b in x.split()).decode("utf-8", "replace"),
        "reverse": lambda x: x[::-1],
    }
    table = enc if act.startswith("e") else dec
    if sc not in table:
        return "[错误] scheme 只能取：" + " / ".join(sorted(enc))
    try:
        return table[sc](s)
    except Exception as e:
        return f"[错误] {sc} {act} 失败：{type(e).__name__}: {e}"


# ── 识别与解析 ──────────────────────────────────────────

def _rev_dns(ip):
    try:
        return socket.gethostbyaddr(ip)[0]
    except Exception:
        return "(无 PTR 记录)"


@tool("hack_hash_id", "根据长度和字符集推测一段哈希可能是什么算法（启发式，不保证唯一）。",
      {"hash": {"type": "string"}}, ["hash"])
def _hack_hash_id(hash):
    h = (hash or "").strip()
    if not h:
        return "[错误] 请给一段哈希"
    hits = []
    if re.fullmatch(r"\$2[aby]\$.{56}", h):
        hits.append("bcrypt")
    if re.fullmatch(r"\$1\$[./\w]{8}\$[./\w]{22}", h):
        hits.append("MD5-crypt")
    if re.fullmatch(r"\$5\$[./\w]+\$[./\w]+", h):
        hits.append("SHA-256-crypt")
    if re.fullmatch(r"\$6\$[./\w]+\$[./\w]+", h):
        hits.append("SHA-512-crypt")
    if re.fullmatch(r"[0-9a-fA-F]+", h):
        for name, ln in (("MD5/NTLM", 32), ("SHA-1", 40), ("MySQL5", 41),
                         ("SHA-256", 64), ("SHA-512", 128), ("CRC32", 8)):
            if len(h) == ln:
                hits.append(name)
    if not hits:
        kind = "十六进制" if re.fullmatch(r"[0-9a-fA-F]+", h) else "其他字符集"
        return f"[*] 没匹配到常见类型。长度 {len(h)}，{kind}"
    return "[ok] 可能是：" + " / ".join(hits) + f"\n  长度 {len(h)}"


@tool("hack_ip_info",
      "判断 IP 类型：公网/内网、版本、是否回环/保留，并做反向 DNS 解析。",
      {"ip": {"type": "string"}}, ["ip"])
def _hack_ip_info(ip):
    import ipaddress
    try:
        a = ipaddress.ip_address((ip or "").strip())
    except Exception as e:
        return f"[错误] 不是合法 IP：{e}"
    tags = [f"IPv{a.version}", "内网" if a.is_private else "公网"]
    if a.is_loopback:
        tags.append("回环")
    if a.is_multicast:
        tags.append("组播")
    if a.is_reserved:
        tags.append("保留")
    if a.is_link_local:
        tags.append("链路本地")
    return f"[ok] {a}\n  " + " / ".join(tags) + f"\n  反向解析: {_rev_dns(str(a))}"


@tool("hack_jwt",
      "拆解 JWT 三段（header / payload / 签名长度），看算法与过期时间。只解析，不破解密钥。",
      {"token": {"type": "string"}}, ["token"])
def _hack_jwt(token):
    import time
    parts = (token or "").strip().split(".")
    if len(parts) != 3:
        return "[错误] JWT 应该由 . 分成三段"
    out = []
    for name, seg in (("header", parts[0]), ("payload", parts[1])):
        try:
            pad = seg + "=" * (-len(seg) % 4)
            data = json.loads(base64.urlsafe_b64decode(pad).decode("utf-8", "replace"))
            out.append(f"[{name}]")
            for k, v in data.items():
                mark = ""
                if k in ("exp", "iat", "nbf") and isinstance(v, int):
                    mark = "  <- " + time.strftime("%Y-%m-%d %H:%M", time.localtime(v))
                out.append(f"  {k}: {v}{mark}")
        except Exception as e:
            out.append(f"[{name}] 解析失败：{e}")
    out.append(f"[签名] {len(parts[2])} 字符（不破解）")
    return "\n".join(out)


@tool("hack_banner",
      "连目标端口读一段欢迎横幅，用于识别服务与版本。只做一次连接，不爆破。"
      "仅用于自己拥有或已授权的目标。",
      {"host": {"type": "string"}, "port": {"type": "integer"},
       "timeout": {"type": "integer"}}, ["host", "port"])
def _hack_banner(host, port, timeout=5):
    try:
        s = socket.create_connection((str(host), int(port)), timeout=int(timeout or 5))
    except Exception as e:
        return f"[错误] 连接 {host}:{port} 失败：{e}"
    data = b""
    try:
        s.settimeout(float(timeout or 5))
        try:
            s.sendall(("HEAD / HTTP/1.0\r\nHost: %s\r\n\r\n" % host).encode())
        except Exception as _e:
            _qnote(_e, "tools/hackkit.py:159")
        data = s.recv(2048)
    except Exception as _e:
        _qnote(_e, "tools/hackkit.py:162")
    finally:
        try:
            s.close()
        except Exception as _e:
            _qnote(_e, "tools/hackkit.py:167")
    if not data:
        return f"[*] {host}:{port} 连得上，但没吐横幅（不主动报版本的服务）。"
    text = data.decode("utf-8", "replace").strip()
    return f"[ok] {host}:{port} 横幅：\n" + "\n".join("  " + l for l in text.splitlines()[:12])


def _whois_query(server, query, limit=20000):
    s = socket.create_connection((server, 43), timeout=8)
    try:
        s.sendall((query + "\r\n").encode())
        buf, total = [], 0
        while total < limit:
            chunk = s.recv(4096)
            if not chunk:
                break
            buf.append(chunk)
            total += len(chunk)
        return b"".join(buf).decode("utf-8", "replace")
    finally:
        try:
            s.close()
        except Exception as _e:
            _qnote(_e, "tools/hackkit.py:190")


@tool("hack_whois",
      "查询域名的 WHOIS 公开注册信息（注册商、创建/到期时间、DNS 服务器）。"
      "走标准 43 端口，只读公开数据。",
      {"domain": {"type": "string"}}, ["domain"])
def _hack_whois(domain):
    d = (domain or "").strip().lower()
    for p in ("http://", "https://"):
        if d.startswith(p):
            d = d[len(p):]
    d = d.split("/")[0]
    if not d or "." not in d:
        return "[错误] 请给一个域名，例如 example.com"
    try:
        first = _whois_query("whois.iana.org", d)
    except Exception as e:
        return f"[错误] WHOIS 查询失败（可能没网）：{e}"
    ref = ""
    for line in first.splitlines():
        if line.lower().startswith("refer:"):
            ref = line.split(":", 1)[1].strip()
            break
    text = first
    if ref:
        try:
            text = _whois_query(ref, d)
        except Exception as _e:
            _qnote(_e, "tools/hackkit.py:219")
    keep = [l for l in text.splitlines() if re.search(
        r"domain name|registrar:|creation|created|expiry|expiration|updated|name server|nserver|status|注册", l, re.I)]
    body = "\n".join(keep[:25]) if keep else text[:1500]
    return f"[ok] {d} 的 WHOIS：\n" + "\n".join("  " + l.strip() for l in body.splitlines() if l.strip())


@tool("hack_web_fp",
      "从一次 HTTP 响应推测 Web 技术栈（服务器/框架/CMS/前端库）。只发一次 GET，不做任何写入。",
      {"url": {"type": "string"}}, ["url"])
def _hack_web_fp(url):
    u = (url or "").strip()
    if not u:
        return "[错误] 请给 URL"
    if not u.startswith(("http://", "https://")):
        u = "http://" + u
    try:
        req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0 (xlly-recon)"})
        with urllib.request.urlopen(req, timeout=10) as r:
            headers = dict(r.headers.items())
            body = r.read(80000).decode("utf-8", "replace")
            code = getattr(r, "status", 0)
    except Exception as e:
        return f"[错误] 请求失败：{e}"
    lines = [f"[ok] {u}  HTTP {code}"]
    for k in ("Server", "X-Powered-By", "X-Generator", "Via"):
        for hk, hv in headers.items():
            if hk.lower() == k.lower():
                lines.append(f"  {k}: {hv}")
    sig = {
        "WordPress": r"wp-content|wp-includes",
        "React": r"react(\.production)?\.min\.js",
        "Vue": r"vue(\.min)?\.js|data-v-[0-9a-f]{6}",
        "jQuery": r"jquery[.-]?[\d.]*\.js",
        "Bootstrap": r"bootstrap(\.min)?\.(css|js)",
        "Next.js": r"__NEXT_DATA__",
        "Nuxt": r"__NUXT__",
        "Tailwind": r"tailwind",
        "PHP": r"\.php\b",
        "Nginx": r"nginx",
        "Apache": r"apache",
        "Cloudflare": r"cloudflare",
        "xlly": r"xlly",
    }
    found = [k for k, pat in sig.items() if re.search(pat, body, re.I)]
    if found:
        lines.append("  特征命中: " + " / ".join(found))
    else:
        lines.append("  没命中已知特征（可能是自研或做了混淆）")
    lines.append(f"  正文 {len(body)} 字符")
    return "\n".join(lines)


_COMMON_SUBS = ("www", "mail", "api", "dev", "test", "admin", "blog", "shop",
                "ftp", "vpn", "git", "wiki", "cdn", "static", "img", "m")


@tool("hack_subdomain",
      "用常见前缀做子域枚举（只做 DNS 解析，不发任何请求）。"
      "盘点自己域名的暴露面时用。words 可传自定义前缀，逗号分隔。",
      {"domain": {"type": "string"}, "words": {"type": "string"}}, ["domain"])
def _hack_subdomain(domain, words=""):
    d = (domain or "").strip().lower()
    if not d or "." not in d:
        return "[错误] 请给主域名，例如 example.com"
    extra = [w.strip() for w in str(words or "").split(",") if w.strip()]
    cands = list(dict.fromkeys(list(extra) + list(_COMMON_SUBS)))
    hits = []
    for pre in cands:
        host = pre + "." + d
        try:
            hits.append((host, socket.gethostbyname(host)))
        except Exception as _e:
            _qnote(_e, "tools/hackkit.py:292")
    if not hits:
        return f"[*] {d}：试了 {len(cands)} 个前缀，都没解析出来。"
    lines = [f"[ok] {d} 解析出 {len(hits)} 个子域："]
    for h, ip in hits:
        lines.append("  - %s  -> %s" % (h, ip))
    return "\n".join(lines)


_PATHS = ("/", "/admin", "/login", "/api", "/robots.txt", "/.git/config",
          "/.env", "/backup.zip", "/phpinfo.php", "/wp-admin",
          "/server-status", "/swagger", "/docs", "/.well-known/security.txt")


@tool("hack_dir_enum",
      "对给定 URL 逐个试常见路径，看哪些存在（只看状态码，全是 GET，不提交数据）。"
      "仅用于自己拥有或已获授权的站点。paths 可传自定义路径，逗号分隔。",
      {"url": {"type": "string"}, "paths": {"type": "string"}}, ["url"])
def _hack_dir_enum(url, paths=""):
    import urllib.error
    base = (url or "").strip().rstrip("/")
    if not base:
        return "[错误] 请给 URL"
    if not base.startswith(("http://", "https://")):
        base = "http://" + base
    extra = [p.strip() for p in str(paths or "").split(",") if p.strip()]
    cands = list(dict.fromkeys(list(extra) + list(_PATHS)))
    rows = []
    for p in cands:
        if not p.startswith("/"):
            p = "/" + p
        try:
            req = urllib.request.Request(base + p, headers={"User-Agent": "Mozilla/5.0 (xlly-recon)"})
            with urllib.request.urlopen(req, timeout=6) as r:
                code = getattr(r, "status", 0)
                size = len(r.read(2000))
        except urllib.error.HTTPError as e:
            code, size = e.code, 0
        except Exception:
            code, size = "ERR", 0
        if code != 404:
            rows.append((p, code, size))
    if not rows:
        return "[*] %s：%d 个路径全部 404 或不可达。" % (base, len(cands))
    lines = ["[ok] %s 命中 %d/%d：" % (base, len(rows), len(cands))]
    for p, code, size in rows:
        lines.append("  %s  %s" % (code, p) + ("  (%dB)" % size if size else ""))
    return "\n".join(lines)

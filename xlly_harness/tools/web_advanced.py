"""联网进阶：搜索、智能读取、下载、RSS。

[2026-11-07 工具扩展] 四个既有工具均只**加参数**、不改工具名：
总预算超时与重试退避、正文字符分页（明确告知截断量）、下载落盘返回
sha256/字节数、下载支持自定义 header 与禁止跟随重定向。
默认参数下输出与扩展前一致。
"""
import hashlib
import os
import re
import tempfile
import time
import urllib.parse
import html
from .registry import tool
from .timeout_policy import is_timeout_error, timeout_text
from ..quiet import note as _qnote


UA = {"User-Agent": "Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36"}


def _safe_url(url):
    """把 URL 里的非 ASCII 字符（中文路径/查询、全角符号）做百分号编码。

    urllib 发请求时会按 ASCII 编码整个 URL，遇到中文会抛
    "'ascii' codec can't encode characters"（日志里 web_read 的真实报错）。
    这里提前转义，safe 里保留 % 以免把已有的 %XX 二次编码。
    """
    if not url:
        return url
    try:
        from urllib.parse import urlsplit, urlunsplit, quote
        parts = urlsplit(url)
        netloc = parts.netloc
        try:
            if any(ord(ch) > 127 for ch in netloc):
                host, _, port = netloc.partition(":")
                host = host.encode("idna").decode("ascii")
                netloc = host + (":" + port if port else "")
        except Exception as _e:
            _qnote(_e, "tools/web_advanced.py:31")
        safe = "/%:@&=+$,;~*'()!-._"
        path = quote(parts.path, safe=safe)
        query = quote(parts.query, safe=safe + "?")
        fragment = quote(parts.fragment, safe=safe + "?")
        return urlunsplit((parts.scheme, netloc, path, query, fragment))
    except Exception:
        return url


def _get(url, timeout=20, max_bytes=500000, retries=0, backoff=0.5,
         headers=None):
    """抓取文本。默认参数与扩展前一致：一次尝试、socket 超时=timeout。

    新增 retries/backoff 时走 web._run_with_retry 的**总预算**（退避
    也扣预算），headers 会覆盖同名默认头。
    """
    from .web import _open_http, _read_limited, _run_with_retry
    req_url = _safe_url(url)
    hdrs = dict(UA)
    try:
        hdrs.update(dict(headers or {}))
    except (TypeError, ValueError):
        raise ValueError("headers 需要对象（键值对）")

    def once(left):
        with _open_http(req_url, left, headers=hdrs) as r:
            return _read_limited(r, max_bytes).decode("utf-8", errors="replace")

    return _run_with_retry(once, retries, backoff, timeout)


def _with_retry_socket(fn, retries, backoff):
    """按次数重试（每次尝试各自享有 timeout 的 socket 空闲超时）。

    为什么下载不用总预算：大文件传输耗时本来就长，把 60s 当**总**预算
    会让原本能下完的文件中途失败（默认行为变激进）。这里保持与扩展前
    同义的「单次读空闲超时」，重试只是多给几次机会。
    """
    tries = max(0, int(retries or 0))
    wait_base = max(0.0, float(backoff or 0))
    attempt = 0
    while True:
        try:
            return fn()
        except Exception:
            attempt += 1
            if attempt > tries:
                raise
            time.sleep(wait_base * (2 ** (attempt - 1)))


def _download_once(url, dest, timeout, limit, headers, no_redirect):
    """单次下载：临时文件 + fsync + 原子替换，返回 (sha256, 字节数, 是否超限)。

    直接写目标文件在断电/超限中止时会留下半截内容；这里先写同目录临时
    文件，成功后再 `os.replace` 原子换名，失败则删临时文件。
    """
    from .web import _open_http
    folder = os.path.dirname(dest) or "."
    fd, tmp = tempfile.mkstemp(prefix=".xlly-dl-", dir=folder)
    digest = hashlib.sha256()
    total = 0
    truncated = False
    try:
        with os.fdopen(fd, "wb") as f:
            with _open_http(url, timeout, headers=headers,
                            no_redirect=no_redirect) as r:
                while True:
                    chunk = r.read(65536)
                    if not chunk:
                        break
                    room = limit - total
                    if len(chunk) > room:
                        chunk = chunk[:max(0, room)]
                        truncated = True
                    f.write(chunk)
                    digest.update(chunk)
                    total += len(chunk)
                    if truncated:
                        break
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, dest)
        return digest.hexdigest(), total, truncated
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _page_text(text, max_chars, offset, limit):
    """正文分页：默认分支与扩展前逐字一致，显式分页时写明截断量。"""
    total = len(text)
    if not offset and not limit:
        if total > max_chars:
            return text[:max_chars] + f"\n...（共 {total} 字符，已截断）"
        return text
    cap = limit if limit > 0 else max_chars
    start = max(0, offset)
    shown = text[start:start + cap]
    left = total - (start + len(shown))
    if left > 0:
        tail = "，剩余 %d 字符（改 offset=%d 继续）" % (left, start + len(shown))
    else:
        tail = "，已到末尾"
    return shown + "\n...（分页：offset=%d，本次返回 %d 字符，共 %d 字符%s）" % (
        start, len(shown), total, tail)


def _strip_tags(s):
    s = re.sub(r"<script[\s\S]*?</script>", " ", s, flags=re.I)
    s = re.sub(r"<style[\s\S]*?</style>", " ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


@tool("web_search",
      "联网搜索。返回标题 + URL + 摘要列表。"
      "用户问'查一下 xxx''搜 xxx''xxx 是什么'时用。"
      "可传 timeout/retries/backoff 控制每个搜索源的重试预算。",
      {"query": {"type": "string", "description": "搜索词"},
       "limit": {"type": "integer", "description": "返回条数，默认 8"},
       "timeout": {"type": "number",
                   "description": "单个搜索源的总超时预算（秒），默认 12"},
       "retries": {"type": "integer", "description": "每源失败重试次数，默认 0"},
       "backoff": {"type": "number", "description": "退避基数秒数，默认 0.5"}},
      ["query"])
def _web_search(query, limit=8, timeout=12, retries=0, backoff=0.5):
    if not query:
        return "[错误] query 为空"
    q = urllib.parse.quote_plus(query)

    # 多个搜索源，逐个尝试
    sources = [
        ("bing_cn", f"https://cn.bing.com/search?q={q}&ensearch=0"),
        ("bing_intl", f"https://www.bing.com/search?q={q}"),
        ("baidu", f"https://www.baidu.com/s?wd={q}"),
    ]

    last_err = ""
    raw = ""
    used = ""
    timeouts = 0
    for name, url in sources:
        try:
            raw = _get(url, timeout=timeout, max_bytes=800000,
                       retries=retries, backoff=backoff)
            used = name
            break
        except Exception as e:
            last_err = f"{name}: {e}"
            if is_timeout_error(e):
                timeouts += 1
            continue

    if not raw:
        if timeouts == len(sources):
            return timeout_text("web_search", timeout)
        return f"[搜索失败] 所有源都不可用：{last_err}"

    results = []

    if "bing" in used:
        # 必应：<li class="b_algo">...<h2><a href="URL">TITLE</a></h2>...<p>SNIPPET</p>
        blocks = re.findall(r'<li class="b_algo"[\s\S]*?</li>', raw, re.I)
        for b in blocks[:limit]:
            m = re.search(r'<h2[^>]*><a[^>]*href="([^"]+)"[^>]*>([\s\S]*?)</a>',
                          b, re.I)
            if not m:
                continue
            url_, title = m.group(1), _strip_tags(m.group(2))
            snip_m = re.search(r'<p[^>]*>([\s\S]*?)</p>', b, re.I)
            snip = _strip_tags(snip_m.group(1))[:200] if snip_m else ""
            results.append(f"{len(results)+1}. {title[:120]}\n   {url_}\n   {snip}")

    elif used == "baidu":
        # 百度：<h3 class="t"><a href="...">TITLE</a></h3>
        blocks = re.findall(r'<h3[^>]*class="[^"]*t[^"]*"[^>]*>[\s\S]*?</h3>',
                            raw, re.I)
        for b in blocks[:limit]:
            m = re.search(r'<a[^>]*href="([^"]+)"[^>]*>([\s\S]*?)</a>', b, re.I)
            if not m:
                continue
            url_, title = m.group(1), _strip_tags(m.group(2))
            if url_.startswith("/"):
                url_ = "https://www.baidu.com" + url_
            results.append(f"{len(results)+1}. {title[:120]}\n   {url_}\n   (百度)")

    if not results:
        return f"[搜索无结果] 源={used}，原始 HTML {len(raw)} 字符。可能页面结构变化。"
    return "\n\n".join(results)


@tool("web_read",
      "智能读取网页正文。自动去广告、导航、脚本，只留主要内容。"
      "抓到的网页要分析时优先用它，而不是 web_fetch。"
      "可传 offset/limit 做字符分页，返回里说明本次取了多少、还剩多少。",
      {"url": {"type": "string"},
       "max_chars": {"type": "integer", "description": "返回最大字符数，默认 5000"},
       "offset": {"type": "integer", "description": "跳过正文字符数，默认 0"},
       "limit": {"type": "integer",
                 "description": "本次返回字符数；0=用 max_chars"},
       "max_bytes": {"type": "integer", "description": "下载上限字节，默认 1000000"},
       "timeout": {"type": "number", "description": "总超时预算（秒），默认 25"},
       "retries": {"type": "integer", "description": "失败重试次数，默认 0"},
       "backoff": {"type": "number", "description": "退避基数秒数，默认 0.5"},
       "headers": {"type": "object", "description": "自定义请求头"}},
      ["url"])
def _web_read(url, max_chars=5000, offset=0, limit=0, max_bytes=1000000,
              timeout=25, retries=0, backoff=0.5, headers=None):
    if not url:
        return "[错误] url 为空"
    try:
        raw = _get(url, timeout=timeout, max_bytes=max_bytes,
                   retries=retries, backoff=backoff, headers=headers)
    except Exception as e:
        if is_timeout_error(e):
            return timeout_text("web_read", timeout)
        return f"[读取失败] {e}"

    # 去掉导航/页脚/侧栏
    for tag in ("script", "style", "nav", "aside", "header", "footer",
                "form", "iframe", "noscript", "svg"):
        raw = re.sub(rf"<{tag}[\s\S]*?</{tag}>", " ", raw, flags=re.I)

    # 优先抓 <article> 或 <main>
    m = re.search(r"<article[\s\S]*?</article>", raw, re.I) \
        or re.search(r"<main[\s\S]*?</main>", raw, re.I)
    if m:
        raw = m.group(0)

    text = _strip_tags(raw)
    try:
        text = _page_text(text, int(max_chars), int(offset or 0),
                          int(limit or 0))
    except (TypeError, ValueError):
        return "[错误] max_chars/offset/limit 需要数字"
    return text or "(无法提取正文)"


@tool("download_file",
      "下载文件到本地。适合图片、PDF、APK、压缩包。"
      "可传 timeout/retries/backoff 控制重试、max_bytes 控制大小上限、"
      "headers/no_redirect 控制请求、checksum=true 额外返回 sha256 与字节数。",
      {"url": {"type": "string"},
       "path": {"type": "string", "description": "保存路径，如 ~/storage/downloads/x.pdf"},
       "timeout": {"type": "number",
                   "description": "单次读的 socket 空闲超时（秒），默认 60"},
       "retries": {"type": "integer", "description": "失败重试次数，默认 0"},
       "backoff": {"type": "number", "description": "退避基数秒数，默认 0.5"},
       "max_bytes": {"type": "integer",
                     "description": "大小上限（字节），默认 104857600（100MB）"},
       "headers": {"type": "object", "description": "自定义请求头"},
       "no_redirect": {"type": "boolean", "description": "true=不跟随重定向"},
       "checksum": {"type": "boolean",
                    "description": "true=额外返回 sha256 与实际字节数"}},
      ["url", "path"])
def _download_file(url, path, timeout=60, retries=0, backoff=0.5,
                   max_bytes=100 * 1024 * 1024, headers=None,
                   no_redirect=False, checksum=False):
    if not url or not path:
        return "[错误] url 和 path 不能为空"
    p = os.path.expanduser(path)
    # [2026-10-23 D4.3] 落盘路径先过工作区边界（D4.2），URL 先过网络出口（D4.3）
    from .files import _boundary
    denied = _boundary(p, op="write")
    if denied:
        return denied
    try:
        limit = max(1, int(max_bytes or 0))
        tmo = max(0.1, float(timeout))
    except (TypeError, ValueError):
        return "[错误] timeout/max_bytes 需要数字"
    hdrs = dict(UA)
    try:
        hdrs.update(dict(headers or {}))
    except (TypeError, ValueError):
        return "[错误] headers 需要对象（键值对）"
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    try:
        digest, total, truncated = _with_retry_socket(
            lambda: _download_once(url, p, tmo, limit, hdrs,
                                   bool(no_redirect)),
            retries, backoff)
    except Exception as e:
        if is_timeout_error(e):
            return timeout_text("download_file", tmo)
        return f"[下载失败] {e}"
    if truncated:
        if limit >= 1024 * 1024:
            mb = limit // (1024 * 1024)
            return "[中止] 超过 %dMB，只下了前 %dMB" % (mb, mb)
        return "[中止] 超过 %d 字节，只下了前 %d 字节" % (limit, limit)
    msg = f"[ok] 已下载 {total // 1024} KB 到 {p}"
    if checksum:
        msg += "\nsha256: %s\nbytes: %d" % (digest, total)
    return msg


@tool("rss_read",
      "读 RSS / Atom 订阅，返回最近条目。"
      "可传 offset/limit 翻页，timeout/retries/backoff 控制重试。",
      {"url": {"type": "string"},
       "limit": {"type": "integer", "description": "条数，默认 10"},
       "offset": {"type": "integer", "description": "跳过前 N 条，默认 0"},
       "max_bytes": {"type": "integer", "description": "下载上限字节，默认 500000"},
       "timeout": {"type": "number", "description": "总超时预算（秒），默认 20"},
       "retries": {"type": "integer", "description": "失败重试次数，默认 0"},
       "backoff": {"type": "number", "description": "退避基数秒数，默认 0.5"}},
      ["url"])
def _rss_read(url, limit=10, offset=0, max_bytes=500000, timeout=20,
              retries=0, backoff=0.5):
    import xml.etree.ElementTree as ET
    if not url:
        return "[错误] url 为空"
    try:
        raw = _get(url, timeout=timeout, max_bytes=max_bytes,
                   retries=retries, backoff=backoff)
        root = ET.fromstring(raw)
    except Exception as e:
        if is_timeout_error(e):
            return timeout_text("rss_read", timeout)
        return f"[读取失败] {e}"

    items = root.findall(".//item") or root.findall(
        ".//{http://www.w3.org/2005/Atom}entry")
    try:
        start = max(0, int(offset or 0))
        count = max(1, int(limit or 0))
    except (TypeError, ValueError):
        return "[错误] limit/offset 需要数字"
    out = []
    for it in items[start:start + count]:
        title = (it.findtext("title") or it.findtext(
            "{http://www.w3.org/2005/Atom}title") or "?").strip()
        link = it.findtext("link") or ""
        if not link:
            link_el = it.find("{http://www.w3.org/2005/Atom}link")
            if link_el is not None:
                link = link_el.get("href", "")
        date = (it.findtext("pubDate") or
                it.findtext("{http://www.w3.org/2005/Atom}updated") or "")
        out.append(f"- {title}\n  {link}\n  {date}")
    body = "\n".join(out) or "(无条目)"
    if start:
        left = len(items) - (start + len(out))
        body += "\n...（分页：offset=%d，本次 %d 条，共 %d 条%s）" % (
            start, len(out), len(items),
            "，剩余 %d 条" % left if left > 0 else "，已到末尾")
    return body

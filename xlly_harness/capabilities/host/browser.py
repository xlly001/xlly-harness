"""浏览器控制：走 Chrome DevTools Protocol（CDP）。

[2026-10-02 新增] 用户要的「控制浏览器」。

原理：Chrome / Edge / Chromium 用 --remote-debugging-port=9222 启动后，
会在本地开一个 HTTP 接口，可以列标签页、开新页、导航、关页。

为什么不用 selenium / playwright：项目至今零第三方依赖（dependencies = []），
引入任何一个都是给部署加一道坎。CDP 的这批端点用标准库 urllib 就能打。

能用到的端点（HTTP，无需 WebSocket）：
  GET  /json/version      浏览器版本
  GET  /json/list         标签页列表
  GET  /json/new?url=     开新标签页（新版 Chrome 要求 PUT）
  GET  /json/close/<id>   关标签页

注意：需要在目标页内执行 JS、抓 DOM 的操作要走 WebSocket，本模块暂不提供，
需要时再补一个极简 WS 客户端。
"""
from __future__ import annotations

import json
import socket
import urllib.error
import urllib.request

from . import probe
from ...quiet import note as _qnote

DEFAULT_PORTS = (9222, 9223, 9229)
TIMEOUT = 4


def _req(url, method="GET"):
    try:
        req = urllib.request.Request(url, method=method)
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return True, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        # /json/new 在新版 Chrome 里只接受 PUT，GET 会回 405
        return False, "HTTP %s" % e.code
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, e)


def find_port(port=0):
    """探测可用的调试端口。找到返回端口号，找不到返回 0。"""
    ports = [int(port)] if port else list(DEFAULT_PORTS)
    for p in ports:
        s = socket.socket()
        s.settimeout(0.3)
        try:
            if s.connect_ex(("127.0.0.1", p)) == 0:
                return p
        except Exception as _e:
            _qnote(_e, "capabilities/host/browser.py:54")
        finally:
            s.close()
    return 0


def status(port=0):
    """浏览器是否可控 + 版本信息。"""
    p = find_port(port)
    if not p:
        return ("[!!] 没找到调试端口（试过 %s）。\n"
                "     启动方式：chrome.exe --remote-debugging-port=9222\n"
                "     Linux：google-chrome --remote-debugging-port=9222"
                % ", ".join(str(x) for x in DEFAULT_PORTS))
    ok, body = _req("http://127.0.0.1:%d/json/version" % p)
    if not ok:
        return "[!!] 端口 %d 开着但不是 CDP：%s" % (p, body)
    try:
        d = json.loads(body)
    except Exception:
        return "[!!] 版本响应不是 JSON"
    return "[ok] 端口 %d | %s | %s" % (
        p, d.get("Browser", "?"), d.get("webSocketDebuggerUrl", "")[:60])


def tabs(port=0):
    """列出所有标签页。"""
    p = find_port(port)
    if not p:
        return status(port)
    ok, body = _req("http://127.0.0.1:%d/json/list" % p)
    if not ok:
        return "[!!] 取标签页失败：%s" % body
    try:
        items = json.loads(body)
    except Exception:
        return "[!!] 标签页响应不是 JSON"
    pages = [t for t in items if t.get("type") == "page"]
    if not pages:
        return "(没有 page 类型的标签)"
    lines = ["  %-6s %-42s %s" % ("序号", "标题", "URL")]
    for i, t in enumerate(pages, 1):
        lines.append("  %-6d %-42s %s"
                     % (i, (t.get("title") or "?")[:42],
                        (t.get("url") or "")[:70]))
    return "@@TABLE\n" + "\n".join(lines)


def open_url(url, port=0, new_tab=True):
    """打开 URL。new_tab=True 开新标签，否则复用第一个标签导航。"""
    p = find_port(port)
    if not p:
        return status(port)
    if not url:
        return "[!!] 没给 url"
    if not url.startswith(("http://", "https://", "file://")):
        url = "https://" + url

    if not new_tab:
        # 复用第一个标签：CDP 的 /json/list 拿到 id 后没有纯 HTTP 的导航端点，
        # 只能新开。明确告知，不假装成功。
        return ("[!!] 复用标签导航需要 WebSocket（本模块暂不支持）。\n"
                "     请用 new_tab=True，或改用浏览器命令行。")

    for method in ("PUT", "GET"):
        ok, body = _req("http://127.0.0.1:%d/json/new?%s" % (p, url), method=method)
        if ok:
            try:
                d = json.loads(body)
                return "[ok] 已打开 %s\n     标签 id=%s" % (d.get("url", url),
                                                         d.get("id", "?"))
            except Exception:
                return "[ok] 已打开 %s" % url
    return "[!!] 打开失败：%s" % body


def close_tab(index=1, port=0):
    """关闭第 index 个标签页（按 tabs 的序号，从 1 开始）。"""
    p = find_port(port)
    if not p:
        return status(port)
    ok, body = _req("http://127.0.0.1:%d/json/list" % p)
    if not ok:
        return "[!!] 取标签页失败：%s" % body
    try:
        pages = [t for t in json.loads(body) if t.get("type") == "page"]
    except Exception:
        return "[!!] 标签页响应不是 JSON"
    try:
        t = pages[int(index) - 1]
    except (IndexError, ValueError):
        return "[!!] 序号越界：共 %d 个标签" % len(pages)
    ok, body = _req("http://127.0.0.1:%d/json/close/%s" % (p, t["id"]))
    return "[ok] 已关闭：%s" % t.get("title", "?")[:50] if ok else \
        "[!!] 关闭失败：%s" % body


def launch_hint():
    """给出怎么用调试模式启动浏览器的提示（各平台）。"""
    oid = probe.osid()
    if oid == probe.WIN:
        return ("Windows：\n"
                '  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe" '
                "--remote-debugging-port=9222\n"
                "  或 Edge：msedge.exe --remote-debugging-port=9222")
    if oid in (probe.LINUX, probe.MACOS):
        return ("Linux/macOS：\n"
                "  google-chrome --remote-debugging-port=9222\n"
                "  chromium --remote-debugging-port=9222\n"
                "  （macOS: /Applications/Google\\ Chrome.app/Contents/MacOS/"
                "Google\\ Chrome --remote-debugging-port=9222）")
    return "Android 没有桌面浏览器调试端口，请用 termux-open-url 打开链接"

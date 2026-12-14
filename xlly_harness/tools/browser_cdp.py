# -*- coding: utf-8 -*-
"""浏览器深度操控（自研 CDP 客户端，不依赖 Playwright / selenium）。

[2026-10-03 新增 · P1] 为什么自己写而不是包 Playwright：
目标机（U 盘插到任意电脑）大概率没装 Playwright，也没法联网下浏览器内核
（约 150MB）。而 CDP（Chrome DevTools Protocol）是浏览器自带的调试协议，
只要机器上有 Edge 或 Chrome 就能用。再加上 runtime 里本来就有 websockets 库，
自己实现一条 CDP 通道是最省事、最可靠的路。

后端优先级（自动选）：
    1. CDP 直连（websockets + 本机 Edge/Chrome）—— 本次实现的主路
    2. Playwright（若用户自己装了）—— 检测到就提示可用，不强制
    3. 系统默认浏览器（只 open_url，无自动化能力）—— 最后的兜底

八个工具：
    browser_start      启动/连接浏览器（可 headless）
    browser_goto       导航到 URL
    browser_click      点元素（CSS 选择器）
    browser_fill       填表单（含 input 事件触发）
    browser_extract    抽取文本/HTML/属性/多条
    browser_screenshot 截图（整页或视口）
    browser_wait       等条件成立（元素/文本/URL）
    browser_tabs       标签页管理

实现取舍：点击、填表、抽取这些全部走 Runtime.evaluate 执行 JS，
而不是逐个 CDP 域（Input.* / DOM.*）。少写几百行，鲁棒性反而更好。
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from .registry import tool
from .netops import Budget
from ..quiet import note as _qnote

# ── 会话状态（模块级，工具调用之间共享）──────────────────────
_SESSION = {
    "port": 0,
    "proc": None,
    "target_id": None,
    "user_dir": "",
    "headless": False,
}

_DEFAULT_PORT = 9222
_EDGE_PATHS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]
_CHROME_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
]
_UNIX_BROWSERS = ["google-chrome", "chromium", "chromium-browser",
                  "microsoft-edge", "brave-browser"]


def _find_browser():
    """返回 (可执行文件路径, 名字)。找不到返回 (None, 原因)。"""
    if sys.platform.startswith("win"):
        for p in _CHROME_PATHS:
            if os.path.exists(p):
                return p, "Chrome"
        for p in _EDGE_PATHS:
            if os.path.exists(p):
                return p, "Edge"
    for name in _UNIX_BROWSERS:
        p = shutil.which(name)
        if p:
            return p, name
    if sys.platform == "darwin":
        for p in ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"):
            if os.path.exists(p):
                return p, os.path.basename(p)
    return None, "没找到 Chrome / Edge / Chromium"


def _port_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) != 0


def _http_json(path, port=None, timeout=3):
    p = port or _SESSION.get("port") or _DEFAULT_PORT
    url = "http://127.0.0.1:%d%s" % (p, path)
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "ignore"))


def _pick_target(prefer_new=False, timeout=3):
    """挑一个页面标签（page 类型），返回 {id, webSocketDebuggerUrl, url}。

    timeout 是 `/json/list` 这次探测的预算；`_cdp` 会把它压到剩余预算里，
    不再固定 3 秒（固定值会让单次 _js 的耗时比调用方给的 timeout 还长）。
    """
    port = _SESSION.get("port") or _DEFAULT_PORT
    try:
        items = _http_json("/json/list", port, timeout=timeout)
    except Exception as e:
        return None, "连不上浏览器调试端口 %d：%s" % (port, e)
    pages = [t for t in items if t.get("type") == "page"]
    if not pages:
        return None, "浏览器里没有页面标签"
    # [2026-10-03 修] 先认记住的那个 ID
    tid = _SESSION.get("target_id")
    if tid:
        for t in pages:
            if t.get("id") == tid:
                return t, None
    # 其次跳过浏览器内部页（Edge 首启会自带 edge://sync-confirmation-dialog
    # 之类的标签，盲选 pages[0] 会跑到它上面去，表现成「元素找不到」）
    _INTERNAL = ("edge://", "chrome://", "devtools://", "about:blank")
    real = [t for t in pages
            if not str(t.get("url") or "").startswith(_INTERNAL)]
    if real:
        t = real[-1]
        _SESSION["target_id"] = t.get("id")
        return t, None
    t = pages[0]
    _SESSION["target_id"] = t.get("id")
    return t, None


def _cdp(method, params=None, timeout=20, ws_url=None):
    """发一条 CDP 命令，返回 result（失败抛异常）。

    [2026-11-07 修·假超时] `timeout` 是**整条命令**的预算，不是「等回复」的
    预算：选标签的 `/json/list` 探测（原来固定 3s）、WebSocket 建连
    （open_timeout）和等回复共用同一个 deadline。改之前这三段各算各的，
    单次 `_js` 能比 timeout 多出 3 秒以上，`browser_wait` 的「等 20 秒」
    于是变成 26 秒以上，回执却仍写「等了 20 秒」。
    预算实现见 `tools/netops.py::Budget`（与 web.py::_run_with_retry 同口径）。
    """
    import asyncio
    b = Budget(timeout)
    if ws_url is None:
        t, err = _pick_target(timeout=b.cap(3.0))
        if err:
            raise RuntimeError(err)
        ws_url = t.get("webSocketDebuggerUrl")
        _SESSION["target_id"] = t.get("id")
    if not ws_url:
        raise RuntimeError("拿不到 WebSocket 调试地址")

    import websockets

    async def _run():
        async with websockets.connect(ws_url, max_size=32 * 1024 * 1024,
                                      open_timeout=b.cap(5.0)) as ws:
            mid = 1
            await ws.send(json.dumps({"id": mid, "method": method,
                                      "params": params or {}}))
            while not b.expired():
                raw = await asyncio.wait_for(
                    ws.recv(), timeout=b.cap(1.0))
                msg = json.loads(raw)
                if msg.get("id") == mid:
                    if "error" in msg:
                        raise RuntimeError("CDP 错误：%s" % msg["error"])
                    return msg.get("result") or {}
            raise RuntimeError("CDP 超时（预算 %.1f 秒用尽）" % b.total)

    return asyncio.run(_run())


def _js(expr, timeout=20, await_promise=True, ws_url=None):
    """执行 JS 表达式，返回它的值（returnByValue）。"""
    r = _cdp("Runtime.evaluate", {
        "expression": expr,
        "returnByValue": True,
        "awaitPromise": bool(await_promise),
        "userGesture": True,
    }, timeout=timeout, ws_url=ws_url)
    res = r.get("result") or {}
    if r.get("exceptionDetails"):
        det = r["exceptionDetails"]
        txt = (det.get("exception") or {}).get("description") or det.get("text")
        raise RuntimeError("JS 抛错：%s" % str(txt)[:200])
    return res.get("value")


# ── 启动与导航 ────────────────────────────────────────────────


@tool("browser_start",
      "启动（或连接）浏览器并开好 CDP 调试通道。headless=True 无窗口运行。"
      "port 默认 9222；profile 传目录可复用登录态（默认用临时目录，关掉即清）。"
      "已经启动过会直接复用，不会重复开",
      {"headless": {"type": "boolean"}, "port": {"type": "integer"},
       "profile": {"type": "string"}, "browser": {"type": "string"}},
      [])
def browser_start(headless=False, port=_DEFAULT_PORT, profile="", browser=""):
    p = int(port or _DEFAULT_PORT)

    # 已经连过？先探一下端口活没活
    if _SESSION.get("port"):
        try:
            v = _http_json("/json/version", _SESSION["port"], timeout=2)
            return ("[ok] 已经在用了：%s（端口 %d，%s）\n"
                    "  当前标签：%s"
                    % (v.get("Browser", "?"), _SESSION["port"],
                       "无头" if _SESSION.get("headless") else "有窗口",
                       _SESSION.get("target_id") or "(自动选)"))
        except Exception:
            _SESSION["port"] = 0

    exe, name = _find_browser()
    if not exe:
        return ("[错误] %s。\n"
                "  装一个 Edge / Chrome 就行；或者用 open_url 让系统默认浏览器"
                "打开（那种方式没有自动化能力）。" % name)
    if browser:
        exe = str(browser)

    if not _port_free(p):
        # 端口已被占用：可能是别的实例带着这个调试端口，直接连
        try:
            v = _http_json("/json/version", p, timeout=2)
            _SESSION.update({"port": p, "headless": bool(headless)})
            return ("[ok] 端口 %d 上已经有调试服务，直接接管：%s"
                    % (p, v.get("Browser", "?")))
        except Exception:
            return ("[错误] 端口 %d 被占用，但不是浏览器调试端口。\n"
                    "  换个 port 试试" % p)

    udir = str(profile) if profile else os.path.join(
        tempfile.gettempdir(), "xlly_edge_profile")
    try:
        os.makedirs(udir, exist_ok=True)
    except Exception:
        udir = tempfile.mkdtemp(prefix="xlly_edge_")

    args = [exe, "--remote-debugging-port=%d" % p,
            "--user-data-dir=%s" % udir,
            "--no-first-run", "--no-default-browser-check",
            # [2026-10-03 加] Edge 会弹「同步你的浏览数据」，那是个真标签，
            # 会跟我们要操作的页面抢 _pick_target 的位置。
            "--disable-sync", "--disable-sync-promo",
            "--disable-features=Translate,OptimizationHints,msEdgeSyncPromo,"
            "EdgeSyncPromo,SigninInterception",
            "--remote-allow-origins=*"]
    if headless:
        args.append("--headless=new")
    args.append("about:blank")

    try:
        proc = subprocess.Popen(args, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
    except Exception as e:
        return "[错误] 启动浏览器失败：%s: %s" % (type(e).__name__, e)

    _SESSION.update({"port": p, "proc": proc, "user_dir": udir,
                     "headless": bool(headless), "target_id": None})

    t0 = time.time()
    while time.time() - t0 < 20:
        try:
            v = _http_json("/json/version", p, timeout=2)
            return ("[ok] %s 已启动（端口 %d，%s，数据目录 %s）\n"
                    "  版本：%s"
                    % (name, p, "无头" if headless else "有窗口", udir,
                       v.get("Browser", "?")))
        except Exception:
            time.sleep(0.5)
    return ("[!!] 浏览器进程起来了，但 20 秒内调试端口 %d 没就绪。\n"
            "  可能原因：安全软件拦截、端口被占、这个版本不支持 --headless=new\n"
            "  建议：换个 port，或把 headless 设成 false 试试" % p)


@tool("browser_goto",
      "让当前标签导航到 url，并等页面加载完（最多 timeout 秒）。"
      "返回标题和最终地址（可能是重定向后的）",
      {"url": {"type": "string"}, "timeout": {"type": "integer"},
       "new_tab": {"type": "boolean"}},
      ["url"])
def browser_goto(url, timeout=25, new_tab=False):
    u = str(url).strip()
    if not u:
        return "[错误] url 是空的"
    # [2026-10-23 D4.3] 网络出口边界：browser 导航也走 egress ——
    # 拒绝 file://、私网/回环/元数据。about: 空白页是本机浏览器内部
    # 页（不是出站网络），放行。
    if not u.lower().startswith("about:"):
        from ..safety.egress import check
        try:
            if u.lower().startswith("file://"):
                from ..safety.egress import EgressError
                raise EgressError("协议 file 不被允许：仅支持 http/https")
            check(u if u.lower().startswith(("http://", "https://"))
                  else "https://" + u)
        except Exception as e:
            return "[错误] 导航被网络出口拒绝：%s" % e
    if not u.lower().startswith(("http://", "https://", "file://", "about:")):
        u = "https://" + u
    tmo = max(3, min(120, int(timeout or 25)))
    # [2026-11-07 统一口径] 导航与「等 DOM」共用一份真实耗时预算（Budget），
    # 每个子步骤的超时都压到剩余预算内。原来 Page.navigate 吃满 tmo、等待
    # 循环又各给 _js 5 秒且只量 sleep，最坏是 2×tmo 再加几次 5 秒。
    b = Budget(tmo)
    try:
        if not _SESSION.get("port"):
            r = browser_start()
            if r.startswith("[错误]") or r.startswith("[!!]"):
                return r
        if new_tab:
            t = _http_json("/json/new?" + urllib.request.quote(u, safe=":/?&=%"),
                           _SESSION["port"], timeout=b.cap(8))
            _SESSION["target_id"] = t.get("id")
        else:
            _cdp("Page.navigate", {"url": u}, timeout=b.cap(tmo))
        # 等 DOM 可用。
        # [2026-10-03 修] 原来死等 readyState==complete，但无头 Edge 遇到
        # 外部资源（广告、统计脚本）卡住时，loading 能挂几十秒不结束 ——
        # 实测 example.com 等了 25 秒还在 loading，而 DOM 其实早就可用了，
        # 结果后续 querySelector('h1') 报「没匹配到元素」。
        # 现在 interactive 就放行，再给 0.6 秒静置让框架把首屏渲染完。
        last = ""
        last_err = ""
        dom_ready = False
        while not b.expired():
            try:
                st = _js("document.readyState", timeout=b.cap(5))
            except Exception as _e:
                # 不吞：连 readyState 都读不到时必须能说清是哪类失败
                last_err = "%s: %s" % (type(_e).__name__, _e)
                b.sleep(0.4)
                continue
            last = str(st)
            if st in ("interactive", "complete"):
                dom_ready = True
                if st == "complete":
                    break
                # interactive：再确认一次 body 真的在了
                try:
                    if _js("!!document.body", timeout=b.cap(5)):
                        break
                except Exception as _e:
                    _qnote(_e, "tools/browser_cdp.py:330")
            b.sleep(0.4)
        if dom_ready:
            b.sleep(0.6)
        # 结果读取给 1 秒宽限：预算已用尽时仍要能报出标题/地址，
        # 否则「加载完了但拿不到结果」比超时更难排查（外溢上限就是这 1 秒）。
        info = _js("JSON.stringify({t: document.title, u: location.href, "
                   "n: document.body ? document.body.innerText.length : 0})",
                   timeout=b.cap(8, floor=1.0))
        try:
            d = json.loads(info)
        except Exception:
            d = {"t": "", "u": u, "n": 0}
        tail = ""
        if last and last != "complete":
            tail = ("（readyState 最后是 %s；DOM 已可用，"
                    "要等全部资源就再调 browser_wait）" % last)
        if last_err and not dom_ready:
            tail += "\n  等待期间读 readyState 报错：%s" % last_err
        return ("[ok] 已加载：%s\n  标题：%s\n  地址：%s\n  正文约 %s 字符%s"
                % (u, d.get("t") or "(无标题)", d.get("u") or u,
                   d.get("n") or 0, tail))
    except Exception as e:
        return "[错误] 导航失败：%s: %s" % (type(e).__name__, e)


@tool("browser_tabs",
      "标签页管理。action=list 列出 / new 新建（url 可选）/ switch 切换"
      "（index 从 0 开始）/ close 关闭当前 / activate 把浏览器窗口提到前台",
      {"action": {"type": "string"}, "url": {"type": "string"},
       "index": {"type": "integer"}},
      [])
def browser_tabs(action="list", url="", index=0):
    a = str(action or "list").lower()
    try:
        if not _SESSION.get("port"):
            r = browser_start()
            if r.startswith("[错误]"):
                return r
        port = _SESSION["port"]
        if a in ("list", "ls"):
            items = _http_json("/json/list", port)
            pages = [t for t in items if t.get("type") == "page"]
            if not pages:
                return "[ok] 没有页面标签"
            rows = ["[ok] 共 %d 个标签：" % len(pages)]
            for i, t in enumerate(pages):
                mark = " <- 当前" if t.get("id") == _SESSION.get("target_id") else ""
                rows.append("  [%d] %s\n      %s%s"
                            % (i, (t.get("title") or "(无标题)")[:60],
                               (t.get("url") or "")[:90], mark))
            return "\n".join(rows)
        if a == "new":
            u = str(url or "about:blank")
            t = _http_json("/json/new?" + urllib.request.quote(u, safe=":/?&=%"),
                           port, timeout=8)
            _SESSION["target_id"] = t.get("id")
            return "[ok] 已新建标签并切过去：%s" % u
        if a in ("switch", "select"):
            pages = [t for t in _http_json("/json/list", port)
                     if t.get("type") == "page"]
            i = int(index or 0)
            if not (0 <= i < len(pages)):
                return "[错误] 序号越界：只有 %d 个标签" % len(pages)
            t = pages[i]
            _SESSION["target_id"] = t.get("id")
            return "[ok] 已切到 [%d] %s" % (i, t.get("url") or "")
        if a in ("close", "cls"):
            t, err = _pick_target()
            if err:
                return "[错误] " + err
            # [2026-10-03 修] /json/close 返回空体，用 _http_json 会
            # JSONDecodeError。裸请求，拿到 200 就算成功。
            try:
                urllib.request.urlopen(
                    "http://127.0.0.1:%d/json/close/%s" % (port, t["id"]),
                    timeout=5).read()
            except Exception as e:
                return "[!!] 关闭标签时出错（可能已经关了）：%s" % e
            url = t.get("url") or ""
            _SESSION["target_id"] = None
            return "[ok] 已关闭标签：%s" % url
        if a in ("activate", "front"):
            t, err = _pick_target()
            if err:
                return "[错误] " + err
            _cdp("Page.bringToFront", {}, timeout=8)
            return "[ok] 已把窗口提到前台"
        return "[错误] 未知 action：%s（可用 list/new/switch/close/activate）" % a
    except Exception as e:
        return "[错误] 标签操作失败：%s: %s" % (type(e).__name__, e)


# ── 交互 ──────────────────────────────────────────────────────


@tool("browser_click",
      "点页面上某个元素（CSS 选择器）。index 指定第几个（从 0 开始）。"
      "会自动滚到可见区再点。wait_after 是点完等多久（秒），等异步加载用",
      {"selector": {"type": "string"}, "index": {"type": "integer"},
       "wait_after": {"type": "number"}, "timeout": {"type": "integer"}},
      ["selector"])
def browser_click(selector, index=0, wait_after=0.6, timeout=20):
    sel = json.dumps(str(selector))
    idx = int(index or 0)
    expr = """(() => {
  const els = document.querySelectorAll(%s);
  if (!els.length) return {ok:false, err:'选择器没匹配到任何元素', count:0};
  const el = els[%d];
  if (!el) return {ok:false, err:'序号越界', count:els.length};
  el.scrollIntoView({block:'center', inline:'center'});
  const r = el.getBoundingClientRect();
  const info = {tag: el.tagName, txt: (el.innerText||el.value||'').slice(0,80),
                x: Math.round(r.x + r.width/2), y: Math.round(r.y + r.height/2)};
  try { el.focus(); } catch(e) {}
  el.click();
  return {ok:true, count:els.length, info};
})()""" % (sel, idx)
    try:
        if not _SESSION.get("port"):
            r = browser_start()
            if r.startswith("[错误]"):
                return r
        res = _js(expr, timeout=max(5, int(timeout or 20)))
        if not isinstance(res, dict) or not res.get("ok"):
            cnt = (res or {}).get("count", "?")
            return ("[!!] 点击失败：%s（匹配到 %s 个元素）"
                    % ((res or {}).get("err", "未知"), cnt))
        info = res.get("info") or {}
        time.sleep(max(0.0, min(10.0, float(wait_after or 0.6))))
        return ("[ok] 已点击 <%s>「%s」\n  页面坐标 (%s, %s)，该选择器共 %d 个匹配"
                % (info.get("tag", "?"), info.get("txt", "")[:50],
                   info.get("x"), info.get("y"), res.get("count", 0)))
    except Exception as e:
        return "[错误] 点击失败：%s: %s" % (type(e).__name__, e)


@tool("browser_fill",
      "往输入框填内容。会同时触发 input 和 change 事件（很多前端框架靠这个"
      "才认账，只设 value 是不够的）。submit=True 填完按回车",
      {"selector": {"type": "string"}, "value": {"type": "string"},
       "index": {"type": "integer"}, "submit": {"type": "boolean"},
       "clear_first": {"type": "boolean"}},
      ["selector", "value"])
def browser_fill(selector, value, index=0, submit=False, clear_first=True):
    sel = json.dumps(str(selector))
    val = json.dumps(str(value))
    expr = """(() => {
  const els = document.querySelectorAll(%s);
  if (!els.length) return {ok:false, err:'选择器没匹配到任何元素', count:0};
  const el = els[%d];
  if (!el) return {ok:false, err:'序号越界', count:els.length};
  el.scrollIntoView({block:'center'});
  try { el.focus(); } catch(e) {}
  const old = el.value;
  if (%s || !el.value) {
    el.value = '';
    el.dispatchEvent(new Event('input', {bubbles:true}));
  }
  el.value = %s;
  el.dispatchEvent(new Event('input', {bubbles:true}));
  el.dispatchEvent(new Event('change', {bubbles:true}));
  if (%s) {
    el.dispatchEvent(new KeyboardEvent('keydown', {key:'Enter', keyCode:13, bubbles:true}));
    el.dispatchEvent(new KeyboardEvent('keyup', {key:'Enter', keyCode:13, bubbles:true}));
    const f = el.form;
    if (f && typeof f.requestSubmit === 'function') { try { f.requestSubmit(); } catch(e) {} }
  }
  return {ok:true, count:els.length, old: String(old).slice(0,40),
          now: String(el.value).slice(0,40), tag: el.tagName};
})()""" % (sel, int(index or 0), "true" if clear_first else "false",
           val, "true" if submit else "false")
    try:
        if not _SESSION.get("port"):
            r = browser_start()
            if r.startswith("[错误]"):
                return r
        res = _js(expr, timeout=20)
        if not isinstance(res, dict) or not res.get("ok"):
            return "[!!] 填表失败：%s" % (res or {}).get("err", "未知")
        return ("[ok] 已填入 <%s>（%r -> %r）%s"
                % (res.get("tag", "?"), res.get("old", ""), res.get("now", ""),
                   "，并已回车" if submit else ""))
    except Exception as e:
        return "[错误] 填表失败：%s: %s" % (type(e).__name__, e)


@tool("browser_extract",
      "从页面抽取内容。mode=text 取文本 / html 取 HTML / attr 取属性（配合 "
      "attr 参数，如 href/src）/ links 取所有链接。index<0 表示取全部匹配",
      {"selector": {"type": "string"}, "mode": {"type": "string"},
       "attr": {"type": "string"}, "index": {"type": "integer"},
       "limit": {"type": "integer"}},
      [])
def browser_extract(selector="body", mode="text", attr="", index=-1, limit=60):
    sel = json.dumps(str(selector or "body"))
    md = str(mode or "text").lower()
    at = json.dumps(str(attr or "href"))
    idx = int(index if index is not None else -1)
    lim = max(1, min(500, int(limit or 60)))
    if md == "links":
        expr = """(() => {
  const out = [];
  document.querySelectorAll('a[href]').forEach(a => {
    out.push({text: (a.innerText||'').trim().slice(0,80), href: a.href});
  });
  return {ok:true, total: out.length, items: out.slice(0, %d)};
})()""" % lim
    elif md == "attr":
        expr = """(() => {
  const els = document.querySelectorAll(%s);
  const out = [];
  els.forEach((e,i) => out.push({i, v: e.getAttribute(%s), t: (e.innerText||'').slice(0,60)}));
  if (%d >= 0) return {ok:true, total: els.length, single: out[%d] || null};
  return {ok:true, total: els.length, items: out.slice(0, %d)};
})()""" % (sel, at, idx, idx, lim)
    else:
        prop = "innerHTML" if md == "html" else "innerText"
        expr = """(() => {
  const els = document.querySelectorAll(%s);
  if (!els.length) return {ok:false, err:'没匹配到元素', total:0};
  if (%d >= 0) {
    const e = els[%d];
    return {ok:true, total: els.length, single: String(e.%s || '').slice(0, 20000)};
  }
  const out = [];
  els.forEach((e,i) => { if (i < %d) out.push(String(e.%s || '').trim().slice(0, 2000)); });
  return {ok:true, total: els.length, items: out};
})()""" % (sel, idx, idx, prop, lim, prop)
    try:
        if not _SESSION.get("port"):
            r = browser_start()
            if r.startswith("[错误]"):
                return r
        res = _js(expr, timeout=25)
        if not isinstance(res, dict) or not res.get("ok"):
            return "[!!] 抽取失败：%s" % (res or {}).get("err", "未知")
        if "single" in res:
            return "[ok] 命中 1 项（共 %s 个匹配）：\n%s" % (
                res.get("total"), res.get("single"))
        items = res.get("items") or []
        if not items:
            return "[!!] 抽取到 0 项（共 %s 个匹配，可能都是空的）" % res.get("total")
        lines = ["[ok] 抽到 %d 项（共 %s 个匹配）：" % (len(items), res.get("total"))]
        for i, it in enumerate(items[:lim]):
            if isinstance(it, dict):
                if "href" in it:
                    lines.append("  [%d] %s\n      %s" % (i, it.get("text") or "", it["href"]))
                else:
                    lines.append("  [%d] %s" % (i, it.get("v")))
            else:
                lines.append("  [%d] %s" % (i, str(it)[:300].replace("\n", " ")))
        return "\n".join(lines)
    except Exception as e:
        return "[错误] 抽取失败：%s: %s" % (type(e).__name__, e)


# ── 截图与等待 ────────────────────────────────────────────────


@tool("browser_screenshot",
      "给当前页面截图存成 PNG。full_page=True 截整页（含滚动区），"
      "selector 传了就只截那个元素",
      {"path": {"type": "string"}, "full_page": {"type": "boolean"},
       "selector": {"type": "string"}},
      ["path"])
def browser_screenshot(path, full_page=False, selector=""):
    p = os.path.abspath(os.path.expanduser(str(path or "browser_shot.png")))
    try:
        if not _SESSION.get("port"):
            r = browser_start()
            if r.startswith("[错误]"):
                return r
        if selector:
            sel = json.dumps(str(selector))
            box = _js("""(() => {
  const e = document.querySelector(%s);
  if (!e) return null;
  e.scrollIntoView({block:'center'});
  const r = e.getBoundingClientRect();
  return {x:r.x, y:r.y, w:r.width, h:r.height, s:window.devicePixelRatio||1};
})()""" % sel, timeout=15)
            if not box:
                return "[!!] 没找到元素：%s" % selector
            clip = {"x": float(box["x"]), "y": float(box["y"]),
                    "width": float(box["w"]), "height": float(box["h"]),
                    "scale": 1}
            r = _cdp("Page.captureScreenshot",
                     {"format": "png", "clip": clip, "captureBeyondViewport": True},
                     timeout=40)
        else:
            params = {"format": "png"}
            if full_page:
                params["captureBeyondViewport"] = True
            r = _cdp("Page.captureScreenshot", params, timeout=40)
        data = r.get("data")
        if not data:
            return "[!!] CDP 没返回截图数据"
        import base64 as _b64
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        with open(p, "wb") as f:
            f.write(_b64.b64decode(data))
        size = os.path.getsize(p)
        return ("[ok] 已截图%s：%s（%.1f KB）"
                % ("（整页）" if full_page else
                   ("（元素 %s）" % selector if selector else "（视口）"),
                   p, size / 1024.0))
    except Exception as e:
        return "[错误] 截图失败：%s: %s" % (type(e).__name__, e)


@tool("browser_wait",
      "等页面上的某个条件成立，最多 timeout 秒（默认 20，上限 120）。"
      "mode=selector 等元素出现 / text 等文本出现 / url 等地址含某串 / "
      "gone 等元素消失。返回等待耗时",
      {"target": {"type": "string"}, "mode": {"type": "string"},
       "timeout": {"type": "integer"}, "interval": {"type": "number"}},
      ["target"])
def browser_wait(target, mode="selector", timeout=20, interval=0.5):
    t = str(target)
    md = str(mode or "selector").lower()
    tmo = max(1, min(120, int(timeout or 20)))
    iv = max(0.2, min(5.0, float(interval or 0.5)))
    if md == "selector":
        cond = "!!document.querySelector(%s)" % json.dumps(t)
    elif md == "text":
        cond = "(document.body ? document.body.innerText.indexOf(%s) >= 0 : false)" % json.dumps(t)
    elif md == "url":
        cond = "location.href.indexOf(%s) >= 0" % json.dumps(t)
    elif md == "gone":
        cond = "!document.querySelector(%s)" % json.dumps(t)
    else:
        return "[错误] mode 只支持 selector / text / url / gone"
    # [2026-11-07 修·P0 假超时] 原来只有 time.sleep(iv) 落在预算里，单次
    # `_js` 自带的 6 秒完全不计入，声明 20 秒实际能阻塞 26–40 秒，回执还写
    # 「等了 20 秒」。现在把预算做成 Budget（真实耗时），并把每次 _js 的
    # timeout 压到剩余预算，于是「声明多少，最多就花多少」。
    b = Budget(tmo)
    last_err = ""
    try:
        if not _SESSION.get("port"):
            r = browser_start()
            if r.startswith("[错误]"):
                return r
            if b.expired():
                return ("[!!] 预算 %d 秒已用尽，且都花在启动浏览器上（实测 %.1f 秒）；"
                        "条件未检查（%s=%r）" % (tmo, b.spent(), md, t))
        while not b.expired():
            try:
                if _js(cond, timeout=b.cap(6)):
                    return ("[ok] 条件成立（%s=%r），等了 %.1f 秒"
                            % (md, t, b.spent()))
            except Exception as e:
                last_err = "%s: %s" % (type(e).__name__, e)
            if not b.sleep(iv):
                break
        return ("[!!] 预算 %d 秒已用尽，条件仍未成立（%s=%r，实测耗时 %.1f 秒）%s"
                % (tmo, md, t, b.spent(),
                   ("\n  过程中出错：%s" % last_err) if last_err else ""))
    except Exception as e:
        return "[错误] 等待失败：%s: %s" % (type(e).__name__, e)

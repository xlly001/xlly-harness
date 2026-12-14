# -*- coding: utf-8 -*-
r"""agent's lang 的**传输层**：怎么把一封信送到另一台设备上的 agent。

只用标准库 `urllib`（零新依赖，手机/服务器都能跑）：

    POST http://<host>:<port>/v1/agents/lang/message
      body   = 信封 JSON
      header = X-XLLY-Sig: <HMAC 签名>   X-XLLY-From: <本机名>

对端返回的也是**一个信封**（reply/status），本层只负责搬运 + 说清楚失败原因：
超时、连不上、被拒（带对端给的原因）、返回体不是信封。
"""
from __future__ import annotations

import json
import os
import socket
import urllib.error
import urllib.request

from . import protocol as P
from . import registry as R

MSG_PATH = "/v1/agents/lang/message"
HELLO_PATH = "/v1/agents/lang/hello"
PEERS_PATH = "/v1/agents/lang/peers"
QUEUE_PATH = "/v1/agents/lang/queue"


def _timeout(timeout=None) -> float:
    if timeout:
        return float(timeout)
    try:
        from .. import config as _c
        return float(getattr(_c, "AGENTS_LANG_TIMEOUT", 60) or 60)
    except Exception:                                            # noqa: BLE001
        return 60.0


def _hosts(peer: dict) -> list:
    """一个 peer 可以写**多个地址**（按顺序试），写法：host 里用逗号分隔。

    [2026-10-11 新增·IPv6 口径] 主人的要求是「手机和U盘没有固定 IP，不要用 IPv4」：
      · 云主机有原生 IPv6，手机也有（实测都能走），所以就写 v6 字面量：
            peers = "cloud@[2402:4e00:c052:1100:4260:5978:ea5e:0]:8765"
      · 但有的设备（比如这台 Windows）只有 link-local，v6 根本出不去 —— 那种情况
        才把 v4 或主机名作为**后一个**候选写进去，顺序即优先级：
            peers = "cloud@[2402:...:0]:8765, cloud@cloud.example:8765"
        第一个通就用第一个，不再碰后面的（"优先 v6，必要时才回落"）。
    """
    p = peer or {}
    raw = []
    for chunk in str(p.get("host") or "").replace("|", ",").split(","):
        if chunk.strip():
            raw.append(chunk.strip())
    port = int(p.get("port") or R.DEFAULT_PORT)
    if not raw:
        return []
    out = []
    for h in raw:
        h2 = R.normalize_host(h)
        # 单个地址自己也允许带端口：`[::1]:8765` / `1.2.3.4:9000`
        if h2.startswith("["):
            m = __import__("re").match(r"^\[(.+)\](?::(\d+))?$", h2)
            if m:
                out.append((m.group(1), int(m.group(2) or port)))
                continue
        elif h2.count(":") == 1:
            host, _, pn = h2.partition(":")
            if pn.isdigit():
                out.append((host, int(pn)))
                continue
        out.append((h2, port))
    return out


def base_url(peer: dict, host: str = None, port: int = None) -> str:
    p = peer or {}
    if host is None:
        hs = _hosts(p)
        if not hs:
            return ""
        host, port = hs[0]
    port = int(port or p.get("port") or R.DEFAULT_PORT)
    if ":" in host and not host.startswith("["):
        host = "[%s]" % host                      # 裸 IPv6 要加方括号
    scheme = "http"
    if str(p.get("scheme") or "").lower() == "https":
        scheme = "https"
    return "%s://%s:%d" % (scheme, host, port)


def _tls_context(peer: dict):
    """按 peer 的 `ca` 字段造一个**只信任指定证书**的 SSLContext（指纹固定）。

    [2026-10-11 新增·TLS 固定指纹] 云主机的公网口挂的是**自签证书**。
    自签证书没法走系统 CA：要么关掉校验（等于没有 TLS），要么用系统 CA 报错。
    正确做法是**固定证书**——把对端证书（PEM）当唯一 CA：
      ctx.load_verify_locations(cafile=ca)
      ctx.verify_mode = CERT_REQUIRED     # 链路必须由那把钥匙签出来
      ctx.check_hostname = False          # 证书 CN/SAN 常是内网名，靠指纹而不是域名
    这样即使中间人拿系统 CA 签了合法证书，也过不了（它签不出对端那把钥匙的链）。
    """
    import ssl
    ca = str((peer or {}).get("ca") or "").strip()
    if not ca:
        return None
    if not os.path.isabs(ca):
        # 便携盘换盘符是常态，所以 `ca` 允许写**相对数据根**的路径（如 tls/xlly-cloud.pem）
        try:
            from .. import config as _c
            ca = os.path.join(str(_c.ROOT_DIR), ca)
        except Exception:                                        # noqa: BLE001
            ca = os.path.abspath(ca)
    if not os.path.isfile(ca):
        raise FileNotFoundError("固定指纹用的证书不存在：%s" % ca)
    ctx = ssl.create_default_context(cafile=ca)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_REQUIRED
    return ctx


def _ssl_matches(peer: dict, url: str):
    """返回三种东西之一：
      · None        —— 明文 http，不需要 TLS；
      · SSLContext  —— https 且固定指纹就绪；
      · str         —— **错误说明**（证书缺失/格式坏/https 却没配 ca）。

    [2026-10-11 修] 原来这里把 `ssl.SSLError: PEM lib` 这样的裸异常直接抛出去，
    agent 只能看到 traceback。现在统一折成"人话错误"，由 `_request` 变成
    (ok=False, err=...) 返回，失败原因能一路传到用户面前。
    """
    if not str(url or "").lower().startswith("https"):
        return None
    try:
        ctx = _tls_context(peer)
    except Exception as e:                                       # noqa: BLE001
        return "固定指纹配置有问题（%s: %s）—— 检查名册里 `ca` 指向的证书" % (
            type(e).__name__, e)
    if ctx is None:
        return ("对端用 https，但名册里这条没配 `ca`（固定指纹证书路径）—— "
                "拒绝以不校验的方式连接")
    return ctx


def _request(url: str, payload: bytes = None, headers: dict = None,
             timeout=None, method: str = "", ssl_ctx=None) -> tuple:
    """发一个请求。返回 (ok, status, body_bytes, err)。"""
    if isinstance(ssl_ctx, str):
        return False, 0, b"", ssl_ctx      # 固定指纹没配好：不发请求，直接说原因
    req = urllib.request.Request(url, data=payload,
                                 method=method or ("POST" if payload else "GET"))
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    if payload is not None:
        req.add_header("Content-Type", "application/json; charset=utf-8")
    try:
        if ssl_ctx is not None:
            opener = urllib.request.build_opener(
                urllib.request.HTTPSHandler(context=ssl_ctx))
            with opener.open(req, timeout=_timeout(timeout)) as r:
                return True, int(getattr(r, "status", 200)), r.read(), ""
        with urllib.request.urlopen(req, timeout=_timeout(timeout)) as r:
            return True, int(getattr(r, "status", 200)), r.read(), ""
    except urllib.error.HTTPError as e:
        try:
            body = e.read()
        except Exception:                                        # noqa: BLE001
            body = b""
        return False, int(getattr(e, "code", 0) or 0), body, "HTTP %s" % getattr(e, "code", "?")
    except urllib.error.URLError as e:
        return False, 0, b"", "连不上 %s：%s" % (url, getattr(e, "reason", e))
    except socket.timeout:
        return False, 0, b"", "超时（%ss）" % _timeout(timeout)
    except Exception as e:                                       # noqa: BLE001
        return False, 0, b"", "%s: %s" % (type(e).__name__, e)


def _verify_from(env: dict, got_sig: str, peer: dict) -> tuple:
    """按"来自 peer"验签：peer 配了 per-peer 子口令就**只认它**（不回退群口令，
    否则成对保护形同虚设）；没配才回退群口令（与 v1 逐字节一致）。"""
    sec = str((peer or {}).get("secret") or "")
    if sec:
        return P.verify(env, got_sig, sec)
    return P.verify(env, got_sig)


def send(peer: dict, env: dict, timeout=None) -> dict:
    """把信封发给 peer。**一定会返回一个 dict**（成功=对端信封，失败=带 error 的壳）。

    多地址 peer（v6 优先、必要时回落）会按顺序试，第一个通就用它。
    [v2 M1] 发给配了子口令的对端时用子口令签名；回信按同一条链验。
    """
    p = peer or {}
    if not p:
        return {"ok": False, "error": "没有这个 peer"}
    hosts = _hosts(p)
    if not hosts:
        return {"ok": False, "error": "这个 peer 没有地址（name-only 条目只能等它来取）",
                "peer": p.get("name")}
    sig = P.sign(env, str(p.get("secret") or ""))
    headers = {"X-XLLY-Sig": sig, "X-XLLY-From": str(env.get("from") or ""),
               "X-XLLY-Proto": P.PROTO}
    body_env = dict(env)
    body_env["sig"] = sig          # 签名同时放信封里（对端只认一个来源也能验）
    errs = []
    for i, (h, port) in enumerate(hosts):
        url = base_url(p, h, port) + MSG_PATH
        ok, status, body, err = _request(url, payload=P.dump(body_env), headers=headers,
                                         timeout=timeout, ssl_ctx=_ssl_matches(p, url))
        if not ok:
            detail = ""
            try:
                detail = (json.loads(body.decode("utf-8", "replace")) or {}).get("error", "")
            except Exception:                                    # noqa: BLE001
                detail = (body or b"").decode("utf-8", "replace")[:200]
            errs.append("%s%s" % (err, ("；对端说：" + detail) if detail else ""))
            continue
        try:
            reply = P.load(body)
        except P.BadEnvelope as e:
            errs.append("对端回的不是信封：%s" % e)
            continue
        # [2026-10-11] 回信也要验签：不然中间人能把"它说的结论"改掉
        rsig = str(reply.get("sig") or "")
        vok, vwhy = _verify_from(reply, rsig, p)
        if not vok:
            return {"ok": False, "error": "回信验签失败：%s" % vwhy, "peer": p.get("name"),
                    "reply": reply}
        return {"ok": True, "reply": reply, "peer": p.get("name"), "via": h}
    return {"ok": False, "error": "；".join(errs) or "所有地址都试过了，不通",
            "peer": p.get("name")}


def hello(peer: dict, timeout=None) -> dict:
    """握手：问对端"你是谁、版本多少"。GET，不需要签名（只返回非敏感信息）。"""
    errs = []
    for h, port in (_hosts(peer) or []):
        url = base_url(peer, h, port) + HELLO_PATH
        ok, status, body, err = _request(url, timeout=timeout or 15,
                                         ssl_ctx=_ssl_matches(peer, url))
        if not ok:
            errs.append(err)
            continue
        try:
            return {"ok": True, "info": json.loads(body.decode("utf-8", "replace")),
                    "peer": (peer or {}).get("name"), "via": h}
        except Exception as e:                                   # noqa: BLE001
            errs.append("hello 返回不是 JSON：%s" % e)
    return {"ok": False, "error": "；".join(errs) or "没有可用地址",
            "peer": (peer or {}).get("name")}


def peers(peer: dict, timeout=None) -> dict:
    """[2026-10-11 新增] 读**对端**的名册/队列/收件箱（走固定挑战签名）。

    为什么要这个方法：那个 GET 口原来用服务端自己的名字算签名，客户端永远算不出来
    （谁调都 401）。改成固定挑战后，客户端一行就能读对端名册。
    """
    for h, port in (_hosts(peer) or []):
        url = base_url(peer, h, port) + PEERS_PATH
        ok, status, body, err = _request(
            url, headers={"X-XLLY-Sig": P.sign_peers()}, timeout=timeout or 15,
            ssl_ctx=_ssl_matches(peer, url))
        if not ok:
            continue
        try:
            return json.loads(body.decode("utf-8", "replace"))
        except Exception:                                        # noqa: BLE001
            continue
    return {"ok": False, "error": "读不到对端名册（连不上或签名被拒）"}


def ask(peer: dict, kind: str = "ping", text: str = "", timeout=None) -> dict:
    """发一条问答型消息（ping/status/hello）并等回信。"""
    env = P.make(kind, text=text, sender=R.self_name(), to=str((peer or {}).get("name") or ""))
    return send(peer, env, timeout=timeout)


def fetch_caps(peer: dict, timeout=None) -> dict:
    """[2026-10-17 v2 M2] 现场问对端要能力清单（kind=status 回信的 extra.caps）。

    返回：
      {"ok":True,  "caps":{...}, "stale_peer":False, "peer":...}   拿到了
      {"ok":True,  "caps":None,  "stale_peer":True,  "peer":...}   对端是旧版本（没带 caps）
      {"ok":True,  "caps":None,  "stale_peer":False, "error":...}  在线但组装失败（caps_error）
      {"ok":False, "error":...,  "caps":None,        "peer":...}   连不上/被拒
    """
    p = peer or {}
    if not p:
        return {"ok": False, "error": "没有这个 peer", "caps": None}
    r = ask(p, "status", timeout=timeout or 20)
    if not r.get("ok"):
        return {"ok": False, "error": r.get("error"), "caps": None, "peer": p.get("name")}
    reply = r.get("reply") or {}
    extra = reply.get("extra")
    extra = extra if isinstance(extra, dict) else {}
    caps = extra.get("caps")
    if isinstance(caps, dict) and caps:
        return {"ok": True, "caps": caps, "stale_peer": False, "peer": p.get("name")}
    if extra.get("caps_error"):
        return {"ok": True, "caps": None, "stale_peer": False, "peer": p.get("name"),
                "error": "对端组装 caps 失败：%s" % extra.get("caps_error")}
    return {"ok": True, "caps": None, "stale_peer": True, "peer": p.get("name")}


class _Early:
    """占位，避免 lint 抱怨；真正作用见下面 delegate 的排队分支。"""
    pass


def queue_url(peer: dict) -> str:
    return base_url(peer) + "/v1/agents/lang/queue"


def _control(peer: dict, body: dict, timeout=None) -> dict:
    """发一个控制请求（队列 fetch/result/...），带控制签名。

    [v2 M1] `ts` 改**真实时间戳**（参与防重放校验；旧端收到新 ts 不影响验签——
    两边都从同一份 body 折算 canonical）；`id` 改**本次唯一**（旧代码固定 "queue"，
    没法区分"重放的同一条请求"）；发给配了子口令的对端时用子口令签名。
    """
    env = dict(body or {})
    env.setdefault("ts", __import__("time").time())
    env.setdefault("from", R.self_name())
    env.setdefault("to", str((peer or {}).get("name") or ""))
    if not env.get("id") or env.get("id") == "queue":
        env["id"] = "c" + P.new_id()
    sig = P.sign_control(env, str((peer or {}).get("secret") or ""))
    headers = {"X-XLLY-Sig": sig, "X-XLLY-From": str(env.get("from") or ""),
               "X-XLLY-Proto": P.PROTO}
    errs = []
    for h, port in (_hosts(peer) or []):
        _u = base_url(peer, h, port) + QUEUE_PATH
        ok, status, resp, err = _request(_u, payload=P.dump(env), headers=headers,
                                         timeout=timeout,
                                         ssl_ctx=_ssl_matches(peer, _u))
        if not ok:
            detail = ""
            try:
                detail = (json.loads(resp.decode("utf-8", "replace")) or {}).get("error", "")
            except Exception:                                    # noqa: BLE001
                detail = (resp or b"").decode("utf-8", "replace")[:200]
            errs.append("%s%s" % (err, ("；对端说：" + detail) if detail else ""))
            continue
        try:
            return json.loads((resp or b"{}").decode("utf-8", "replace"))
        except Exception as e:                                   # noqa: BLE001
            errs.append("对端回的不是 JSON：%s" % e)
    return {"ok": False, "error": "；".join(errs) or "没有可用地址"}


def fetch_tasks(master: dict, limit: int = 5, wait: int = 0, timeout=None) -> dict:
    """[pull 模式] 从机来取主排给它的活。

    [v2 M6] `wait`>0 时长轮询（设计稿 §5.6.3）：主在 outbox 上等着，有活即回、
    超时回空。默认 0 **不带该字段** = 与以前逐字节一致（旧端无感）。
    """
    body = {"action": "fetch", "from": R.self_name(), "limit": limit}
    if wait:
        body["wait"] = int(wait)
    to = timeout or (int(wait) + 15 if wait else 20)
    return _control(master, body, timeout=to)


def post_result(master: dict, task_id: str, text: str, status: str = "done",
                timeout=None) -> dict:
    """[pull 模式] 从机把跑完的结果回传给主。"""
    return _control(master, {"action": "result", "from": R.self_name(),
                             "task_id": task_id, "text": text, "status": status},
                    timeout=timeout or 20)


# ── [v2 M1] 可靠投递的新控制动作 ────────────────────────────────
def post_progress(master: dict, task_id: str, text: str, phase: str = "",
                  step=None, timeout=None) -> dict:
    """[pull 模式] 从机把长任务进度回传给主（落进主的 outbox 进度环）。"""
    body = {"action": "progress", "from": R.self_name(),
            "task_id": task_id, "text": text}
    if phase:
        body["phase"] = phase
    if step is not None:
        body["step"] = step
    return _control(master, body, timeout=timeout or 10)


def poll_cancel(master: dict, task_id: str, timeout=None) -> dict:
    """[pull 模式] 从机问主："这件活还要继续吗"。主回 {cancel: true/false}。"""
    return _control(master, {"action": "cancel_poll", "from": R.self_name(),
                             "task_id": task_id}, timeout=timeout or 10)


def fetch_status(peer: dict, task_id: str, timeout=None) -> dict:
    """[v2 M1] 查对端某件活的执行存档（worker 的 done 存档）。"""
    return _control(peer, {"action": "task_status", "from": R.self_name(),
                           "task_id": task_id}, timeout=timeout or 10)


def fetch_trace(peer: dict, task_id: str, timeout=None) -> dict:
    """[2026-10-17 新增·v2 M3] 取对端某件活的执行轨迹（设计稿 §5.3.2）。

    返回对端的原始回包：
      {"ok":True,  "trace":{trace_id,records,...}, ...}   拿到了
      {"ok":True,  "trace":None, "reason":...}            对端如实说"没有"（不编数据）
      {"ok":False, "error":...}                           连不上/被拒
    """
    return _control(peer, {"action": "trace_fetch", "from": R.self_name(),
                           "task_id": str(task_id or "")}, timeout=timeout or 15)


def cancel_task(peer: dict, task_id: str, timeout=None) -> dict:
    """[v2 M1] 请对端合作式停下某件活（kind=cancel）。返回回信壳。"""
    env = P.make("cancel", sender=R.self_name(),
                 to=str((peer or {}).get("name") or ""), task_id=str(task_id or ""))
    return send(peer, env, timeout=timeout)


def delegate(peer: dict, text: str, timeout=None, task_id: str = "",
             want_usage: bool = False, want_task_result: bool = False,
             trace_id: str = "") -> dict:
    """把一件事**委托**给对端 agent 去做：kind=task，等它把结果回过来。

    [主从模式] 如果连不上、且开了 pull（`[agents] pull = true`），就把活排进本机队列，
    等对端自己来取（连不到从机时的兜底）——返回里 `queued=True`，**不假装已经做了**。

    [2026-10-17 v2 M3] 分布式轨迹（设计稿 §5.3.2）：本机有 trace 上下文（比如
    这一轮是在 agent 里发的委托）时，信封 `extra.trace` 带上本机 trace id，
    并用一个 `agents_lang.delegate` span 包住这次发送；没有上下文就**不设**
    （老端无视 extra，行为与以前逐字节一致）。远端执行侧在 done 存档里记 trace。

    [2026-10-17 v2 M4] `want_usage=True` 时信封 `extra.want_usage` 请求对端
    回信带上这次执行的真实用量（拿不到就不带 —— 调用方按 null 处理）。
    默认 False 时 extra 与以前逐字节一致，老端/老测试不受影响。
    """
    if not str(text or "").strip():
        return {"ok": False, "error": "委托内容不能为空"}
    try:
        env = P.make("task", text=str(text), sender=R.self_name(),
                     to=str((peer or {}).get("name") or ""), task_id=task_id)
    except P.BadEnvelope as e:
        return {"ok": False, "error": str(e)}
    from ..trace import recorder as _rec
    tid = str(env.get("task_id") or env.get("id") or "")
    # 编排级 trace（observe/trace）优先；没有才回落到 turn 级 recorder。
    cur = str(trace_id or _rec.current_trace_id() or "")
    if cur or want_usage or want_task_result:
        ex = env.get("extra")
        ex = dict(ex) if isinstance(ex, dict) else {}
        if cur:
            ex["trace"] = cur
        if want_usage:
            ex["want_usage"] = True
        if want_task_result:
            # 请求对端把回信 text 写成 TaskResult JSON；旧端不看这个字段，
            # 不请求时回信仍是纯文本，行为逐字节不变。
            ex["want_task_result"] = True
        env["extra"] = ex
    with _rec.span("agents_lang.delegate", kind="generic",
                   meta={"peer": str((peer or {}).get("name") or ""), "task_id": tid}):
        r = send(peer, env, timeout=timeout)
    if not r.get("ok") and _pull_enabled():
        rec = R.queue_task(str((peer or {}).get("name") or ""), str(text))
        return {"ok": True, "queued": True, "task_id": rec["id"],
                "note": "连不上，已排队等它来取（pull 模式）", "prev_error": r.get("error"),
                "peer": (peer or {}).get("name")}
    return r


def _pull_enabled() -> bool:
    try:
        from .. import config as _c
        return bool(getattr(_c, "AGENTS_LANG_PULL", False))
    except Exception:                                            # noqa: BLE001
        return False


def send_handoff(peer: dict, pkg: dict, timeout=None) -> dict:
    """[v2 M5] 发一个会话接力包（设计稿 §5.5.1）：kind=handoff，包体在 extra.handoff。

    与 delegate 的区别：这不是"派活等结果"，是一次**投递**——成功与否看对端的
    handoff_status（stored/refused/rejected/error）；transport 只如实转达，不判语义。
    """
    if not isinstance(pkg, dict) or not pkg:
        return {"ok": False, "error": "接力包不能为空"}
    try:
        env = P.make("handoff", text=str(pkg.get("summary") or ""),
                     sender=R.self_name(), to=str((peer or {}).get("name") or ""),
                     extra={"handoff": pkg})
    except P.BadEnvelope as e:
        return {"ok": False, "error": str(e)}
    from ..trace import recorder as _rec
    with _rec.span("agents_lang.handoff", kind="handoff",
                   meta={"peer": str((peer or {}).get("name") or ""),
                         "handoff_id": str(pkg.get("id") or "")}):
        return send(peer, env, timeout=timeout)


def lessons_digest(peer: dict, timeout=None) -> dict:
    """[v2 M5] 问对端要经验库摘要 {count, ids}（§5.5.2 第一段）。

    对端 AGENTS_LANG_SYNC_LESSONS=0（默认）时回 ok=False + 明确原因——不假装成功。
    """
    return _control(peer, {"action": "lessons_digest"}, timeout=timeout)


def lessons_fetch(peer: dict, ids, timeout=None) -> dict:
    """[v2 M5] 按 id 从对端取经验条目（§5.5.2 第二段，≤200 条/≤256KB）。"""
    return _control(peer, {"action": "lessons_fetch", "ids": list(ids or [])},
                    timeout=timeout)


def broadcast(text: str, kind: str = "notify", timeout=None) -> list:
    """群发（逐台发，不做中继）。返回每台的结果。"""
    out = []
    for p in R.list_peers(include_disabled=False):
        if R.is_self(p):
            continue
        try:
            env = P.make(kind, text=str(text), sender=R.self_name(), to=p["name"])
        except P.BadEnvelope as e:
            out.append({"ok": False, "peer": p["name"], "error": str(e)})
            continue
        r = send(p, env, timeout=timeout)
        r["peer"] = p["name"]
        out.append(r)
    return out

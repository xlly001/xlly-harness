"""架构层的远端工位：默认 peer_runner 与编队名册（v2 M4，设计稿 §5.4）。

干什么：
  · `default_peer_runner(peer, prompt)` —— union 的分布式 lane / fleet 的扇出
    用它把一份提示送到对端 agent，收回统一的五字段
    `{"ok","text","status","seconds","usage","why"}`。底层就是 agent's lang 的
    `transport.delegate`（带 `want_usage`；对端没回用量就是 None —— 不编数）。
  · `roster_text()` —— SPLIT 提示词里附的编队清单（名册名 + 标签 + caps 摘要，
    只读缓存、**不发网络请求**）：清单只是给 planner 的建议面，某台设备此刻
    不在线不该把切分阶段卡住。

铁律沿用架构层：零新依赖（stdlib + 现有模块）；不写 print；任何异常都降级成
"这条工位不可用"的返回值，绝不往上抛 —— 调用方（架构）负责如实记录 why。
"""

from ..quiet import note as _qnote


def _cfg(name, default=None):
    try:
        from .. import config as _c
        v = getattr(_c, name, default)
        return default if v in (None, "") else v
    except Exception as _e:                                       # noqa: BLE001
        _qnote(_e, "arch/peers.py:_cfg")
        return default


def default_peer_runner(peer, prompt, timeout=None):
    """默认远端工位：委托对端 agent 干活，回统一结构。

    对端"已接手"（超时先回 accepted）在本层算**这一轮没拿到** —— 异步回传
    的结果架构不等（等它会拖死整单）；队列模式（queued，pull 兜底）同理。
    """
    name = str(peer or "")
    p = {}
    try:
        from ..agents_lang import registry as R
        p = R.get(name) or {}
    except Exception as _e:                                       # noqa: BLE001
        _qnote(_e, "arch/peers.py:default_peer_runner")
    if not p:
        return {"ok": False, "text": "", "status": "no-peer", "seconds": 0.0,
                "usage": None, "why": "名册里没有这台设备：%s" % name}
    try:
        from ..agents_lang import transport as T
        if timeout in (None, ""):
            timeout = float(_cfg("ARCH_FLEET_TIMEOUT", 120) or 120)
        r = T.delegate(p, str(prompt or ""), timeout=timeout, want_usage=True)
    except Exception as e:                                        # noqa: BLE001
        return {"ok": False, "text": "", "status": "error", "seconds": 0.0,
                "usage": None, "why": "%s: %s" % (type(e).__name__, e)}
    if not isinstance(r, dict) or not r.get("ok"):
        r = r if isinstance(r, dict) else {}
        if r.get("queued"):
            return {"ok": False, "text": "", "status": "queued", "seconds": 0.0,
                    "usage": None,
                    "why": str(r.get("note") or "连不上，已排队等它来取（本轮不等待）")}
        return {"ok": False, "text": "", "status": "unreachable", "seconds": 0.0,
                "usage": None, "why": str(r.get("error") or "委托失败")}
    reply = r.get("reply") or {}
    ex = reply.get("extra") or {}
    if ex.get("accepted"):
        return {"ok": False, "text": str(reply.get("text") or ""),
                "status": "accepted", "seconds": 0.0, "usage": None,
                "why": "对端先回『已接手』（异步结果不在这里等）"}
    status = str(ex.get("task_status") or "")
    try:
        seconds = float(ex.get("seconds") or 0.0)
    except (TypeError, ValueError):
        seconds = 0.0
    usage = ex.get("usage") if isinstance(ex.get("usage"), dict) else None
    text = str(reply.get("text") or "").strip()
    if status in ("", "done") and text:
        return {"ok": True, "text": str(reply.get("text") or ""),
                "status": status or "done", "seconds": seconds,
                "usage": usage, "why": ""}
    return {"ok": False, "text": str(reply.get("text") or ""),
            "status": status or "empty", "seconds": seconds, "usage": usage,
            "why": "对端回来的状态是 %s%s"
                   % (status or "空", "" if text else "（无正文）")}


def roster_text(max_peers=8):
    """编队清单文本（SPLIT 提示词用）。只读缓存，不发网络请求；没有就如实说。"""
    try:
        from ..agents_lang import registry as R
        from ..agents_lang import caps as _Caps
    except Exception as _e:                                       # noqa: BLE001
        _qnote(_e, "arch/peers.py:roster_text")
        return "（编队清单取不到；全部 lane 都将由本机执行）"
    try:
        me = R.self_name()
        rows = []
        for p in R.list_peers():
            if len(rows) >= max(1, int(max_peers or 8)):
                break
            name = str((p or {}).get("name") or "")
            if not name or name == me or not (p or {}).get("enabled", True):
                continue
            caps = {}
            try:
                caps = _Caps.cached(name) or {}
            except Exception as _e:                               # noqa: BLE001
                _qnote(_e, "arch/peers.py:roster_text/caps")
            bits = []
            try:
                tools = caps.get("tools") or {}
                tags = [str(t) for t in (tools.get("tags") or []) if str(t).strip()]
            except Exception:                                     # noqa: BLE001
                tags = []
            if tags:
                bits.append("标签=%s" % ",".join(tags[:6]))
            if caps:
                bits.append("正忙" if str(caps.get("busy") or "") else "空闲")
                ver = str(caps.get("version") or "")
                if ver:
                    bits.append("v%s" % ver)
            else:
                bits.append("能力未取到（没探过活）")
            rows.append("- %s：%s" % (name, "，".join(bits)))
        if not rows:
            return "（名册里现在没有别的设备；全部 lane 都将由本机执行）"
        return "本机（local）\n" + "\n".join(rows)
    except Exception as e:                                        # noqa: BLE001
        _qnote(e, "arch/peers.py:roster_text")
        return "（编队清单取不到；全部 lane 都将由本机执行）"

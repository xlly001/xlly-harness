# -*- coding: utf-8 -*-
r"""agent's lang 的**工具面**：让模型自己会用"别的设备上的 agent"。

工具清单（都在 `tools/` 下自动加载，零新依赖）：
    peer_list()                      看 agents 组 + 各台是否在线（顺手 ping 一下）
    peer_ask(name, question)         问对端一句（它的状态/它那边的情况）
    peer_task(name, task)            **把活委托过去**，拿回它的结果（本模块的主角）
    peer_caps(name)                  看某台/全组能力（平台/版本/标签/技能/电量）
    peer_route(task, tags)           按标签给**派活建议**（建议不是命令）
    peer_notify(name, text)          只通知，不等它干活
    peer_broadcast(text)             群发通知给名册里所有启用的设备

设计取舍：
  · 这些工具**只读名册 + 走 HTTP**，不替对端做决定；对端收不收、做不做由它的权限门说了算；
  · 委托回来的结果**如实贴出来**（含对端名字与耗时），失败也如实说（连不上/被拒/超时）；
  · 名字可以从名册里挑，也可以直接给 `名字@IP:端口`（临时试一台，不进名册）。
"""
from __future__ import annotations

from .registry import tool                        # noqa: F401

# ── 惰性绑定（[2026-11-09] 冷启动优化）──────────────────────────────
# `agents_lang` 包在导入期就会拉起 transport -> urllib.request ->
# http.client -> email.parser 一整串，实测给工具注册表冷启动加 ~46ms；
# 而这 7 个工具在模型没调用之前根本用不到它。
# 保留模块级名字 R/S/T 不变：既有测试会 `TL.T = TT` 直接注入重载后的模块，
# 所以只在名字仍为 None 时补绑定，绝不覆盖外部注入。
R = S = T = None


def _libs():
    """首次调用时才 import agents_lang 的三块；外部已注入的不覆盖。"""
    global R, S, T
    if R is None:
        from ..agents_lang import registry as _r
        R = _r
    if S is None:
        from ..agents_lang import service as _s
        S = _s
    if T is None:
        from ..agents_lang import transport as _t
        T = _t
    return R, S, T


def _peer_of(name: str) -> dict:
    """按名字找名册里的 peer；也接受 `名字@host:port` 直接指一台。"""
    _libs()
    s = str(name or "").strip()
    if not s:
        return {}
    p = R.get(s)
    if p:
        return p
    if "@" in s or ":" in s:
        try:
            d = R.parse_target(s)
        except ValueError:
            return {}
        p = R.get(d["name"]) or d
        return p
    return {}


def _offline_hint() -> str:
    return ("名册是空的：先在设置里加 agents 组的设备（或 `/agents add 名字@IP:端口`）"
            "，并确认两边 config 的 `[agents] token` 是同一串。")


@tool("peer_list",
      "列出 agent 互联名册（设置里的 agents 组）：哪些设备、IP 端口、是否启用、是否在线。\n"
      "什么时候用：要跨设备干活前先看有哪些设备可用；用户问「另一台在不在」时。",
      {"ping": {"type": "boolean",
                "description": "是否顺手探活（默认 true；关掉更快）"}},
      [])
def peer_list(ping: bool = True):
    _libs()
    peers = R.list_peers()
    if not peers:
        return "[空] " + _offline_hint()
    lines = ["我是 %s（%s）｜ 名册 %d 台：" % (R.self_name(),
                                             S.status_payload().get("platform") or "?",
                                             len(peers))]
    for p in peers:
        tag = "" if p.get("enabled", True) else "（已停用）"
        try:
            _hs = T._hosts(p)
            _addr = " | ".join("%s:%s" % (h, pt) for h, pt in _hs) if _hs \
                else "(无地址：等它来取)"
        except Exception:                                        # noqa: BLE001
            _addr = ("%s:%s" % (p["host"], p["port"])) if p.get("host") else "(无地址)"
        line = "  - %s%s  %s" % (p["name"], tag, _addr)
        if p.get("tags"):
            line += "  标签=%s" % ",".join(map(str, p["tags"]))
        if ping and p.get("enabled", True):
            r = T.hello(p, timeout=5)
            if r.get("ok"):
                info = r.get("info") or {}
                line += "  [在线] %s/%s" % (info.get("platform") or "?",
                                            info.get("model") or "?")
            else:
                line += "  [离线] %s" % (r.get("error") or "?")
        lines.append(line)
    return "\n".join(lines)


@tool("peer_ask",
      "问另一台设备上的 agent 一句话（先探活再问状态），拿它的回话。\n"
      "什么时候用：想知道对端平台/模型/在忙什么；想让它**先看一眼**再决定要不要委托。",
      {"name": {"type": "string", "description": "名册里的名字，或 名字@IP:端口"},
       "question": {"type": "string", "description": "要问的话（可空，空=只问状态）"},
       "timeout": {"type": "integer", "description": "等多久，默认 30 秒"}},
      ["name"])
def peer_ask(name: str, question: str = "", timeout: int = 30):
    _libs()
    p = _peer_of(name)
    if not p:
        return "[失败] 名册里没有这台：%s。%s" % (name, _offline_hint())
    r = T.ask(p, kind="status", text=question or "", timeout=timeout or 30)
    if not r.get("ok"):
        return "[失败] 问 %s 没成功：%s" % (p.get("name"), r.get("error"))
    reply = r.get("reply") or {}
    return "【%s 的回话】%s\n%s" % (p.get("name"), reply.get("text") or "",
                                   _fmt_extra(reply))


@tool("peer_task",
      "把一件活**委托给另一台设备上的 agent 去做**，等它把结果回来。\n"
      "什么时候用：本机看不到的东西（手机上的相册/短信/传感器）、对端更擅长的活"
      "（那台有 GPU、有某个工具）、或者用户明确说「让另一台去做」。\n"
      "注意：对端有它自己的权限门，可能被它自己拒掉；结果会如实返回，别把「已接手」当成功。",
      {"name": {"type": "string", "description": "名册里的名字，或 名字@IP:端口"},
       "task": {"type": "string", "description": "要它做的活，写清楚期望的产出"},
       "timeout": {"type": "integer",
                   "description": "最多等多久秒（默认用 config 的 AGENTS_LANG_TIMEOUT）"}},
      ["name", "task"])
def peer_task(name: str, task: str, timeout: int = 0):
    _libs()
    p = _peer_of(name)
    if not p:
        return "[失败] 名册里没有这台：%s。%s" % (name, _offline_hint())
    if R.is_self(p):
        return ("[跳过] %s 指向本机自己（回环/同名）—— 委托给自己会绕圈，"
                "直接在本机做或换个名字。" % p.get("name"))
    r = T.delegate(p, task, timeout=timeout or None)
    if r.get("queued"):
        # [pull 模式] 连不上 -> 排在队列里等它来取。**不假装做完了**。
        return ("[已排队] %s 现在连不上（%s）。活已排进本机队列（id=%s），"
                "它下次来取就会跑，结果用 `/agents results` 看。"
                % (p.get("name"), r.get("prev_error") or "不可达", r.get("task_id")))
    if not r.get("ok"):
        return "[失败] 委托给 %s 没成功：%s" % (p.get("name"), r.get("error"))
    reply = r.get("reply") or {}
    extra = reply.get("extra") or {}
    head = "【%s 的结果】" % p.get("name")
    if extra.get("accepted"):
        head = "【%s 已接手（还没跑完）】" % p.get("name")
    body = str(reply.get("text") or "").strip() or "（它没给正文）"
    tail = ""
    if extra.get("seconds") is not None:
        tail = "\n（对端耗时 %ss）" % extra.get("seconds")
    st = str(extra.get("task_status") or "")
    if extra.get("error") or st in ("error", "refused"):
        tail += "\n（对端%s：%s）" % ("拒了" if st == "refused" else "报错",
                                     extra.get("error") or st)
    return head + "\n" + body + tail


@tool("peer_notify",
      "只给另一台设备的 agent 发一条通知，不等它干活（它记进收件箱，不打扰它的对话）。",
      {"name": {"type": "string", "description": "名册里的名字，或 名字@IP:端口"},
       "text": {"type": "string", "description": "通知内容"},
       "timeout": {"type": "integer", "description": "等回执秒数，默认 15"}},
      ["name", "text"])
def peer_notify(name: str, text: str, timeout: int = 15):
    _libs()
    p = _peer_of(name)
    if not p:
        return "[失败] 名册里没有这台：%s。%s" % (name, _offline_hint())
    r = T.ask(p, kind="notify", text=text, timeout=timeout or 15)
    if not r.get("ok"):
        return "[失败] 通知 %s 没送到：%s" % (p.get("name"), r.get("error"))
    return "【已通知 %s】%s" % (p.get("name"),
                              (r.get("reply") or {}).get("text") or "（已送达）")


@tool("peer_broadcast",
      "给名册里所有启用的设备**群发**一条通知（逐台发，不做中继）。",
      {"text": {"type": "string", "description": "通知内容"},
       "timeout": {"type": "integer", "description": "每台等回执秒数，默认 15"}},
      ["text"])
def peer_broadcast(text: str, timeout: int = 15):
    _libs()
    res = T.broadcast(text, kind="notify", timeout=timeout or 15)
    if not res:
        return "[空] " + _offline_hint()
    lines = []
    for r in res:
        if r.get("ok"):
            lines.append("  [ok] %s" % r.get("peer"))
        else:
            lines.append("  [!!] %s：%s" % (r.get("peer"), r.get("error")))
    return "群发 %d 台：\n%s" % (len(res), "\n".join(lines))


def _fleet_timeout() -> float:
    """现场问对端要 caps 的等待秒数（config 的 AGENTS_LANG_FLEET_TIMEOUT）。"""
    try:
        from .. import config as _c
        return float(getattr(_c, "AGENTS_LANG_FLEET_TIMEOUT", 3) or 3)
    except Exception:                                            # noqa: BLE001
        return 3.0


def _fmt_caps_line(name: str, caps: dict) -> str:
    """把一份 caps 压成一行人话（缺的字段不编，直接不写）。"""
    if not isinstance(caps, dict) or not caps:
        return "  - %s：（没有能力数据）" % name
    tools = caps.get("tools") if isinstance(caps.get("tools"), dict) else {}
    sk = caps.get("skills") if isinstance(caps.get("skills"), dict) else {}
    res = caps.get("resources") if isinstance(caps.get("resources"), dict) else {}
    bits = []
    if caps.get("platform"):
        bits.append("platform=%s" % caps.get("platform"))
    if caps.get("arch"):
        bits.append("arch=%s" % caps.get("arch"))
    ver = str(caps.get("version") or "")
    if ver:
        g = str(caps.get("git") or "")
        bits.append("版本=%s%s" % (ver, (" (%s)" % g) if g else ""))
    if tools:
        cnt = tools.get("count")
        bits.append("工具=%s%s" % ("已加载" if tools.get("loaded") else "未加载",
                                   ("×%s" % cnt) if cnt is not None else ""))
        tg = tools.get("tags") or []
        if tg:
            bits.append("标签=%s" % ",".join(map(str, tg)))
    if sk.get("count") is not None:
        bits.append("技能=%s" % sk["count"])
    bits.append(("正忙=%s" % str(caps.get("busy"))[:40]) if caps.get("busy") else "空闲")
    if res.get("battery_pct") is not None:
        bits.append("电量=%s%%%s" % (res.get("battery_pct"),
                                    "（充电中）" if res.get("charging") else ""))
    return "  - %s：%s" % (name, " ｜ ".join(bits))


@tool("peer_caps",
      "看某台设备（或全组）的能力清单：平台/架构/版本/工具标签/技能数/电量/忙不忙。\n"
      "什么时候用：派活前先看哪台合适（比如谁有摄像头、谁在充电、谁不忙）；"
      "名字留空=全组概览。工具标签由对端配置（[agents] caps_tags）决定。",
      {"name": {"type": "string", "description": "名册里的名字，或 名字@IP:端口；空=全组概览"},
       "timeout": {"type": "integer", "description": "现场问的等待秒数，默认按配置 3 秒"}},
      [])
def peer_caps(name: str = "", timeout: int = 0):
    _libs()
    from ..agents_lang import caps as C
    to = float(timeout) if timeout else _fleet_timeout()
    want = str(name or "").strip()
    if want:
        p = _peer_of(want)
        if not p:
            return "[失败] 名册里没有这台：%s。%s" % (want, _offline_hint())
        r = C.probe(p, timeout=to)
        if not r.get("ok"):
            return "[失败] 取 %s 的能力没成功：%s" % (p.get("name"), r.get("error"))
        caps = r.get("caps")
        if not caps:
            return ("[旧版本] %s 在线，但它的版本还不带能力清单——"
                    "两端都升级到含 v2 M2 的版本后就有。" % p.get("name"))
        lines = ["【%s 的能力】" % p.get("name"), _fmt_caps_line(p.get("name"), caps)]
        w = C.drift(caps)
        if w:
            lines.append("  ！%s" % w)
        if r.get("stored"):
            lines.append("  （已记进本机缓存，%s 秒内不再问它）" % int(C.CACHE_TTL))
        return "\n".join(lines)
    peers = [p for p in R.list_peers(include_disabled=False) if not R.is_self(p)]
    if not peers:
        return "[空] " + _offline_hint()
    lines = ["我 %s ｜ 全组能力概览（%d 台）：" % (R.self_name(), len(peers))]
    errs = []
    for p in peers:
        c = C.cached(p["name"])
        if not c:
            r = C.probe(p, timeout=to)
            c = r.get("caps") if r.get("ok") else None
            if r.get("error"):
                errs.append("%s：%s" % (p["name"], r.get("error")))
        w = C.drift(c) if c else ""
        lines.append(_fmt_caps_line(p["name"], c or {}) + ("  ！%s" % w if w else ""))
    if errs:
        lines.append("（有取不到的：%s）" % "；".join(errs))
    return "\n".join(lines)


@tool("peer_route",
      "按任务需要的标签，给名册排一个**派活建议**（谁最合适、为什么）。\n"
      "什么时候用：有多台可选、拿不准派给谁时。评分看：标签命中、能力新不新鲜、"
      "空不空闲、版本一致；离线的直接标不推荐。**这只是建议不是命令**——"
      "真要派活用 peer_task(name=...)。",
      {"task": {"type": "string", "description": "要做的事（给建议用的说明，可短）"},
       "tags": {"type": "string", "description": "这台设备要有的标签，逗号分隔（可空）"},
       "timeout": {"type": "integer", "description": "现场取能力的等待秒数，默认按配置 3 秒"}},
      ["task"])
def peer_route(task: str, tags: str = "", timeout: int = 0):
    from ..agents_lang import caps as C
    need = [t.strip() for t in str(tags or "").replace("，", ",").split(",") if t.strip()]
    r = C.route(need_tags=need, timeout=float(timeout) if timeout else None)
    ranked = r.get("ranked") or []
    if not ranked:
        return "[空] " + _offline_hint()
    head = str(task or "?").strip() or "?"
    lines = ["派活建议（任务：%s%s）：" % (head,
                                        ("；要 " + ",".join(need)) if need else "")]
    n = 0
    for it in ranked:
        if it.get("score") is None:
            lines.append("  [不推荐] %s —— %s" % (it["name"], "；".join(it.get("reasons") or [])))
        else:
            n += 1
            lines.append("  %d. %s（评分 %s）：%s" % (n, it["name"], it["score"],
                                                     "；".join(it.get("reasons") or [])))
        w = (r.get("drift") or {}).get(it["name"])
        if w:
            lines.append("       ！%s" % w)
    for e in (r.get("errors") or []):
        lines.append("  （%s 探活失败：%s）" % (e.get("name"), e.get("error")))
    top = next((it for it in ranked if it.get("score") is not None), None)
    if top:
        lines.append("→ 拍板后真派活：peer_task(name=\"%s\", task=\"...\")" % top["name"])
    return "\n".join(lines)


@tool("agents_lang",
      "agent's lang（也叫 agentlang / 设备互联）：**和别的设备上的 agent 说话、互相干活**。\n"
      "一个入口做完所有事：看名册、探活、委托干活、发通知、群发、加/删设备。\n"
      "action 取值：\n"
      "  list   —— 看 agents 组（哪些设备、在不在线）［默认］\n"
      "  ping   —— 只探活\n"
      "  ask    —— 问某台一句话（name=对端，text=问题）\n"
      "  task   —— **把活委托给某台**，等它回结果（name=对端，text=要它做的事）\n"
      "  caps   —— 看某台（name 留空=全组）的能力：平台/版本/标签/技能/电量\n"
      "  route  —— 按 text=任务、tags=需要的标签，给一个派活建议（建议非命令）\n"
      "  notify —— 只通知不等（name=对端，text=内容）\n"
      "  broadcast —— 群发给名册里所有启用的设备（text=内容）\n"
      "  add / remove / enable / disable —— 管名册（name=设备名，host=IP或IPv6，port=端口）\n"
      "什么时候用：要让另一台设备干活（手机/云主机/U 盘）、要问对端状态、"
      "或用户说「让另一台去做」「云主机上有什么」。\n"
      "注意：对端有自己的权限门；连不上/排队/被拒都会**如实**告诉你，别当成成功了。",
      {"action": {"type": "string",
                  "description": "list|ping|ask|task|caps|route|notify|broadcast|add|remove|enable|disable"},
       "name": {"type": "string", "description": "对端名字（名册里的），或 名字@IP:端口"},
       "text": {"type": "string", "description": "要说的话 / 要它做的活 / 通知内容"},
       "tags": {"type": "string", "description": "route 时用：这台设备要有的标签，逗号分隔"},
       "host": {"type": "string", "description": "add 时用：IP 或 IPv6（可写多个用 | 分隔）"},
       "port": {"type": "integer", "description": "add 时用：端口（默认 8765）"},
       "timeout": {"type": "integer", "description": "等多久秒（默认按配置）"}},
      [])
def agents_lang(action: str = "list", name: str = "", text: str = "",
                host: str = "", port: int = 0, timeout: int = 0, tags: str = ""):
    """agent's lang 的总入口（常驻核心工具，模型一眼能看见）。"""
    _libs()
    act = (str(action or "list").strip().lower() or "list")
    if act in ("list", "ls", "组", "名册"):
        return peer_list(ping=True)
    if act == "ping":
        return peer_list(ping=True)
    if act == "ask":
        return peer_ask(name, text, timeout or 30)
    if act == "task":
        return peer_task(name, text, timeout or 0)
    if act in ("caps", "cap", "能力"):
        return peer_caps(name, timeout or 0)
    if act in ("route", "派活", "建议", "路由"):
        return peer_route(text, tags, timeout or 0)
    if act == "notify":
        return peer_notify(name, text, timeout or 15)
    if act == "broadcast":
        return peer_broadcast(text, timeout or 15)
    if act == "add":
        try:
            if host:
                p = R.upsert(name, host, port or R.DEFAULT_PORT, note="由 agent 添加")
            else:
                p = R.upsert(name, "", 0, note="只等它来取（无固定地址）", enabled=False)
        except Exception as e:                                   # noqa: BLE001
            return "[失败] 加不进去：%s" % e
        return "【已加进 agents 组】%s -> %s" % (p["name"], p.get("host") or "（无地址）")
    if act in ("remove", "rm", "del"):
        return ("【已移出名册】%s" % name) if R.remove(name) else "[..] 名册里没有：%s" % name
    if act in ("enable", "disable"):
        on = act == "enable"
        ok = R.enable(name, on)
        return ("【已%s】%s" % ("启用" if on else "停用", name) if ok
                else "[..] 名册里没有：%s" % name)
    return ("[..] 认不出 action：%s（可用 list|ping|ask|task|caps|route|notify|broadcast|"
            "add|remove|enable|disable）" % act)


def _fmt_extra(reply: dict) -> str:
    st = (reply.get("extra") or {}).get("status") or {}
    if not st:
        return ""
    bits = [k for k in ("name", "platform", "model", "arch") if st.get(k)]
    return "　" + " ｜ ".join("%s=%s" % (k, st[k]) for k in bits)

# [2026-10-11 补] 别名：用户/agent 习惯搜「agentlang」这个词。
# 代码里模块叫 agents_lang、显示名叫 agent's lang，直接搜 "agentlang" 会搜不到 ——
# 另一个会话里的 agent 就报过「项目里没有叫 agentlang 的东西」。
# 所以给同一个实现登记一个别名。
#
# [2026-10-11 修·不变量] 别名**不能**直接塞进 TOOL_MAP：那会让
# `len(TOOL_MAP)` 比 `len(TOOLS)` 多 1，体检的「实现与 schema 一一对应」当场失败
# （实测 553 vs 552，还把双机体检拖红）。现在走专门的别名表：
# 计数不受影响，`execute("agentlang", ...)` 仍然能调到 agents_lang。
from .registry import TOOL_ALIASES as _TOOL_ALIASES              # noqa: E402
_TOOL_ALIASES.setdefault("agentlang", "agents_lang")
# -*- coding: utf-8 -*-
r"""agent's lang 的 HTTP 面：**别的设备上的 agent 通过这几个口跟我说话**。

    GET  /v1/agents/lang/hello      我是谁（协议版本/平台/模型/架构）—— 免签，只给非敏感信息
    GET  /v1/agents/lang/peers      我的名册 + 最近收件箱（**要签名**，别让同网的随便读）
    POST /v1/agents/lang/message    收一条消息：{信封}，返回 {回信信封}

安全口径（与 service/protocol 一致，fail-closed）：
  · 关掉 agent's lang（`[agents] enabled=false`）-> 503，什么都不做；
  · 信封不合法 -> 400；签名不对 -> 401；**对端名字不在我的 agents 组里 -> 403**；
  · 回信也带签名（放在信封的 `sig` 字段里），对面能验，防止中间人改回信。
"""
from __future__ import annotations

import time

from ..agents_lang import guard as G
from ..agents_lang import protocol as P
from ..agents_lang import registry as R
from ..agents_lang import service as S
from ..i18n import t as _ti18n


def _cfg(name, default=None):
    try:
        from .. import config as _c
        return getattr(_c, name, default)
    except Exception:                                            # noqa: BLE001
        return default


def enabled() -> bool:
    return bool(_cfg("AGENTS_LANG_ENABLED", True))


def _signed(env: dict, passphrase: str = "") -> dict:
    """回信带上签名（放在信封里，不依赖自定义响应头）。

    [v2 M1] 对端配了子口令时，回信也用**与该对的子口令**签（对方按同一条链验）。
    """
    out = dict(env or {})
    out["sig"] = P.sign(out, passphrase)
    return out


def _mask(items) -> list:
    """名册脱敏：子口令只存在本机（显示层永远打码）。[v2 M1]"""
    out = []
    for p in items or []:
        q = dict(p) if isinstance(p, dict) else p
        if isinstance(q, dict) and q.get("secret"):
            q["secret"] = "***"
        out.append(q)
    return out


def _verify_chain(env: dict, got_sig: str) -> tuple:
    """[v2 M1] per-peer 验签链：from 配了子口令只认子口令；没配回退群口令（v1 行为）。"""
    frm = str((env or {}).get("from") or "")
    peer = R.get(frm) if frm else {}
    sec = str((peer or {}).get("secret") or "")
    if sec:
        return P.verify(env, got_sig, sec)
    return P.verify(env, got_sig)


def hello() -> dict:
    """免签的自我介绍：只说"我是谁"，不泄露名册/收件箱。

    [2026-10-17 v2 M3] 加 `v=2`（能力提示：本端认识 trace 委托与 trace_fetch）
    与 version/git/role —— 都是免签级别的非敏感信息，`/fleet` 一屏靠它们判漂移。
    """
    st = S.status_payload()
    out = {"ok": True, "proto": P.PROTO, "name": st.get("name"),
           "platform": st.get("platform"), "model": st.get("model"),
           "arch": st.get("arch"), "enabled": enabled(),
           "device_id": st.get("device_id") or "",
           "needs_token": bool(P.secret()), "v": 2,
           "role": str(_cfg("AGENTS_LANG_ROLE", "master"))}
    try:
        from ..agents_lang import caps as _Caps
        _v, _g = _Caps.local_version()
        out["version"] = _v
        out["git"] = _g
    except Exception as e:                                       # noqa: BLE001
        out["version"] = ""
        out["git"] = ""
        out["version_error"] = "%s: %s" % (type(e).__name__, e)
    return out


def peers(sig: str = "") -> tuple:
    """我的名册 + 收件箱（**要签名**：同网其它设备不该读到）。

    注意：GET 面没有服务端 token 闸门（只有 POST 有），所以这里的签名校验不是
    "可选装饰"，而是这个口唯一的门 —— 没配群口令就一律 401。
    [v2 M1] 名册里子口令已脱敏（secret -> ***）。
    [v2 M3] 扩展 version/git/outbox_summary（含最近完成时间）/caps_age —— 只加字段，
    旧端多的字段不认也无感（设计稿 §4.5）。
    """
    ok, why = P.verify_peers(sig)
    if not ok:
        return ({"ok": False, "error": why}, 401)
    try:
        from ..agents_lang import caps as _Caps
        _lv, _lg = _Caps.local_version()
        _caps_age = _Caps.local_age()
    except Exception:                                            # noqa: BLE001
        _lv, _lg, _caps_age = "", "", None
    return ({"ok": True, "self": R.self_name(), "peers": _mask(R.list_peers()),
             "inbox": R.read_inbox(10), "outbox": R.list_outbox(limit=10),
             "role": str(_cfg("AGENTS_LANG_ROLE", "master")),
             "enabled": enabled(),
             "version": _lv, "git": _lg,
             "outbox_summary": R.outbox_counts(),
             "caps_age": _caps_age}, 200)


def message(payload, sig: str = "", sender: str = "", client_ip: str = "") -> tuple:
    """收一条消息。返回 (body, http_code)。

    [2026-10-11 主从口径] 主人的要求是「一个主 agent，在设置里加设备就能用」：
    从机**不该**还得把主加一遍名册。所以：
      · role=worker 且 accept_master=1（默认）：只要**签名对**就收 —— 主只填从的 IP 即可；
      · role=master（或关掉 accept_master）时保持严格白名单（403 + 告诉你怎么加）；
      · auto_learn=1 时把找上门的设备自动记进名册（"谁找过我"一目了然）。

    [v2 M1] 接收链（设计稿 §5.1.1）：验签（per-peer 链）-> 新鲜度 409 -> 限流 429
    -> 已见 id 409（task 命中 done 存档则回缓存）-> 白名单/业务。审计 opt-in。
    """
    _t0 = time.time()
    if not enabled():
        return ({"ok": False, "error": _ti18n("agents.err.disabled")}, 503)
    try:
        env = P.load(payload)
    except P.BadEnvelope as e:
        return ({"ok": False, "error": _ti18n("agents.err.bad_envelope", err=e)}, 400)

    frm = str(env.get("from") or "")
    use_sig = str(sig or (payload or {}).get("sig") or "")
    ok, why = _verify_chain(env, use_sig)
    if not ok:
        G.audit({"dir": "in", "kind": env.get("kind"), "from": frm, "code": 401,
                 "decision": "deny", "reason": why, "remote_ip": client_ip,
                 "ms": round((time.time() - _t0) * 1000)})
        return ({"ok": False, "error": why}, 401)

    fok, fwhy = G.fresh_enough(env)
    if not fok:
        G.audit({"dir": "in", "kind": env.get("kind"), "from": frm, "code": 409,
                 "decision": "deny", "reason": fwhy, "remote_ip": client_ip})
        return ({"ok": False, "error": fwhy}, 409)

    rok, rwhy, rretry = G.rate_ok("m:" + (frm or "?"))
    if not rok:
        G.audit({"dir": "in", "kind": env.get("kind"), "from": frm, "code": 429,
                 "decision": "deny", "reason": rwhy, "remote_ip": client_ip})
        return ({"ok": False, "error": rwhy, "retry_after": rretry}, 429)

    mid = str(env.get("id") or "")
    if mid and mid != "queue" and G.seen_before(mid, ttl=G._skew() or 3600):
        if str(env.get("kind") or "") == "task":
            hid = str(env.get("task_id") or mid)
            crec = R.done_get(hid)
            if crec:
                reply = P.make("reply", text=str(crec.get("text") or "")[:8000],
                               sender=R.self_name(), to=frm, reply_to=mid,
                               task_id=hid,
                               extra={"task_status": crec.get("status") or "done",
                                      "seconds": crec.get("seconds"), "cached": True})
                return (_signed(reply, _secret_of(frm)), 200)
        G.audit({"dir": "in", "kind": env.get("kind"), "from": frm, "code": 409,
                 "decision": "deny", "reason": "重复消息（重放）", "remote_ip": client_ip})
        return ({"ok": False, "error": _ti18n("agents.err.duplicate_message")}, 409)

    known = {p["name"] for p in R.list_peers()}
    if frm not in known:
        if not _accept_unknown():
            G.audit({"dir": "in", "kind": env.get("kind"), "from": frm, "code": 403,
                     "decision": "deny", "reason": "不在白名单", "remote_ip": client_ip})
            return ({"ok": False,
                     "error": _ti18n("agents.err.not_in_roster", peer=frm)}, 403)
        # 从机模式：签名对就放行，并顺手记下"谁来找过我"
        if _cfg("AGENTS_LANG_AUTO_LEARN", True):
            try:
                R.learn_peer(frm, client_ip, int(env.get("port") or 0) or R.DEFAULT_PORT,
                             note=_ti18n("agents.note.auto_learn", name=frm))
            except Exception:                                    # noqa: BLE001
                pass
    # [v2 M6·F] 来源 IP 自动更新（设计稿 §5.6.2）：验签已过，用来源地址补/跟
    # 空地址与 auto/discovered 条目；手填地址永不覆盖（registry 里判）。
    if frm:
        try:
            R.update_from_source(frm, client_ip, int(env.get("port") or 0))
        except Exception:                                        # noqa: BLE001
            pass
    try:
        reply = S.handle_message(env)
    except Exception as e:                                       # noqa: BLE001
        G.audit({"dir": "in", "kind": env.get("kind"), "from": frm, "code": 500,
                 "decision": "deny", "reason": "%s: %s" % (type(e).__name__, e),
                 "remote_ip": client_ip})
        return ({"ok": False, "error": _ti18n("agents.err.handle_failed",
                                              kind=type(e).__name__, err=e)}, 500)
    G.audit({"dir": "in", "kind": env.get("kind"), "from": frm,
             "task_id": env.get("task_id"), "code": 200, "decision": "allow",
             "remote_ip": client_ip, "text": env.get("text"),
             "ms": round((time.time() - _t0) * 1000)})
    return (_signed(reply, _secret_of(frm)), 200)


def _secret_of(name: str) -> str:
    """取与某台的子口令（没配返回空串=群口令）。"""
    p = R.get(str(name or ""))
    return str((p or {}).get("secret") or "")


def _accept_unknown() -> bool:
    """从机是否接受"还没加进名册但签名对"的请求（默认开）。"""
    if not bool(_cfg("AGENTS_LANG_ACCEPT_MASTER", True)):
        return False
    return str(_cfg("AGENTS_LANG_ROLE", "master")).lower() == "worker"


def roster(payload=None) -> tuple:
    """名册管理（给**设置界面**用的）：看 / 加 / 删 / 启用停用 / 改角色。

    [2026-10-11 补] 用户问「为什么设置里面不能添加和管理 agent lang」——
    上一版只有 `/agents` 命令行和一个 peers 文本框，Web/图形设置里没有管理入口。
    这里把名册的增删改做成**走同一份数据**的接口（data/agents_lang.json），
    任何界面（Web 设置页、手机端、脚本）都能调。

    鉴权：走服务端的常规 /v1 鉴权（POST 面已由 app._authorized 守，需 X-XLLY-Token），
    与 agent's lang 的设备间口（message/queue，用群口令 HMAC）区分开。
    """
    act = str((payload or {}).get("action") or "list").lower()
    if act == "list":
        return ({"ok": True, "self": R.self_name(),
                 "role": str(_cfg("AGENTS_LANG_ROLE", "master")),
                 "enabled": enabled(),
                 "has_token": bool(P.secret()),
                 "peers": _mask(R.list_peers()),
                 "outbox": R.list_outbox(limit=10),
                 "inbox": R.read_inbox(10)}, 200)
    if act == "add":
        name = str((payload or {}).get("name") or "").strip()
        host = str((payload or {}).get("host") or "").strip()
        # [2026-10-14 修·审计发现] 裸 int()：port 传 "abc" 抛 ValueError
        # 但本函数无 try -> 断连接。改宽松转型，非法/为 0 时退回默认端口。
        from .routes_admin import _as_int
        port = _as_int((payload or {}).get("port"), None) or R.DEFAULT_PORT
        note = str((payload or {}).get("note") or "")
        if not name:
            return ({"ok": False, "error": _ti18n("api.err.required", field="name")}, 400)
        try:
            p = R.upsert(name, host, port, note=note, enabled=bool(host))
        except Exception as e:                                   # noqa: BLE001
            return ({"ok": False, "error": str(e)}, 400)
        return ({"ok": True, "peer": _mask([p])[0]}, 200)
    if act in ("remove", "rm"):
        ok = R.remove(str((payload or {}).get("name") or ""))
        return ({"ok": ok, "removed": str((payload or {}).get("name") or "")}, 200)
    if act in ("enable", "disable"):
        ok = R.enable(str((payload or {}).get("name") or ""), act == "enable")
        return ({"ok": ok}, 200 if ok else 404)
    if act == "set_secret":
        # [v2 M1] per-peer 子口令：空串=清除；值永远不回显（只回 ok）
        ok = R.set_secret(str((payload or {}).get("name") or ""),
                          str((payload or {}).get("value") or ""))
        return ({"ok": ok}, 200 if ok else 404)
    if act in ("set_role", "set_token", "set_self"):
        from .. import config_loader as CL
        if act == "set_role":
            v = str((payload or {}).get("value") or "").lower()
            if v not in ("master", "worker"):
                return ({"ok": False, "error": _ti18n("agents.err.role_invalid")}, 400)
            CL.set_value("agents", "role", v)
        elif act == "set_token":
            CL.set_value("agents", "token", str((payload or {}).get("value") or ""))
        else:
            CL.set_value("agents", "self_name", str((payload or {}).get("value") or ""))
        return ({"ok": True}, 200)
    return ({"ok": False, "error": _ti18n(
        "agents.err.unknown_action", action=act,
        actions="list|add|remove|enable|disable|set_secret|set_role|set_token|set_self")}, 400)


def queue(payload, sig: str = "", client_ip: str = "") -> tuple:
    """pull 模式的口：从机来取待办、回传结果、报进度、问取消（主连不到从时用）。

    body: {"action":"fetch"|"result"|"progress"|"cancel_poll"|"task_status"|"trace_fetch", ...}
    口径：**必须验签**；fetch 只给"名册里有的那台"的活（主的白名单仍然是准绳）。

    [v2 M1] 接收链同 message 口（验签 -> 新鲜度 -> 限流 -> 已见 id）；
    旧版控制请求 id 固定 "queue"（没法区分重放），该 id 跳过已见检查，其余照查。
    """
    if not enabled():
        return ({"ok": False, "error": _ti18n("agents.err.disabled_short")}, 503)
    body = payload or {}
    act = str(body.get("action") or "fetch").lower()
    frm = str(body.get("from") or "")
    denied = _queue_guard(body, act, frm, sig, client_ip)
    if denied is not None:
        return denied
    if act == "fetch":
        return _queue_fetch(body, frm)
    _hit = _queue_actions(act, body)
    if _hit is not None:
        return _hit
    if act == "trace_fetch":
        # [2026-10-17 新增·v2 M3] 取某件活的执行轨迹（设计稿 §5.3.2）：
        # worker 的 done 存档里记着本机（worker 侧）trace_id，按它读盘。
        # 没有就**如实**回 trace=None + 原因，绝不拿别的轨迹顶替。
        return _queue_trace(body)
    if act in ("lessons_digest", "lessons_fetch"):
        # [2026-10-17 v2 M5] 记忆增量交换（设计稿 §5.5.2）：两段式——先 digest
        # 报 {count, ids}，再按 id 取（≤200 条 / ≤256KB）。**默认关**：关掉时
        # 明确 403（不假装成功，也不偷偷给数据）。
        return _queue_lessons(act, body)
    return ({"ok": False, "error": _ti18n(
        "agents.err.unknown_action", action=act,
        actions=("fetch|result|progress|cancel_poll|task_status|trace_fetch|"
                 "lessons_digest|lessons_fetch"))}, 400)


def _queue_guard(body, act, frm, sig, client_ip):
    """接收链：验签 -> 新鲜度 -> 限流 -> 已见 id -> 名册（fail-closed）。

    返回拒绝用的 `(dict, code)`；全部通过返回 None。
    """
    # 队列口用同一个协议签名：两边都用 protocol.control_env() 折算，谁也别自己拼
    sec = _secret_of(frm)
    ok, why = P.verify_control(body, sig, sec) if sec else P.verify_control(body, sig)
    if not ok:
        G.audit({"dir": "in", "kind": "queue:" + act, "from": frm, "code": 401,
                 "decision": "deny", "reason": why, "remote_ip": client_ip})
        return ({"ok": False, "error": why}, 401)

    fok, fwhy = G.fresh_enough(body)
    if not fok:
        G.audit({"dir": "in", "kind": "queue:" + act, "from": frm, "code": 409,
                 "decision": "deny", "reason": fwhy, "remote_ip": client_ip})
        return ({"ok": False, "error": fwhy}, 409)

    rok, rwhy, rretry = G.rate_ok("q:%s@%s" % (frm or "?", client_ip or "-"))
    if not rok:
        G.audit({"dir": "in", "kind": "queue:" + act, "from": frm, "code": 429,
                 "decision": "deny", "reason": rwhy, "remote_ip": client_ip})
        return ({"ok": False, "error": rwhy, "retry_after": rretry}, 429)

    mid = str(body.get("id") or "")
    if mid and mid != "queue" and G.seen_before(mid, ttl=G._skew() or 3600):
        G.audit({"dir": "in", "kind": "queue:" + act, "from": frm, "code": 409,
                 "decision": "deny", "reason": "重复请求（重放）", "remote_ip": client_ip})
        return ({"ok": False, "error": _ti18n("agents.err.duplicate_request")}, 409)

    known = {p["name"] for p in R.list_peers()}
    self_name = R.self_name()
    if frm not in known:
        # [2026-10-13 修·审计发现] 这里原来是 `if known and frm not in known` ——
        # **名册为空时整条校验被跳过**（fail-open），而 `frm` 完全来自请求体：
        # 验签只证明"知道群口令"，不证明"这个名字属于我"。默认装机状态
        # （名册为空，或 role=worker）下，任何持口令者都能把 from 填成主 agent
        # 正在派活的真实设备名，直接 `take_queued` 取走待办，或用
        # `action=result` 覆盖任务结果 —— 与「主的白名单是准绳」的承诺相反。
        #
        # 现在与 message 口同一口径（那处本来就是 fail-closed）：
        #   · 名册里没有这个名字 -> 403，并说明怎么加（而不是静默放行）；
        #   · 唯一例外：**worker 角色 + 明确允许接受未登记的主**，且这个名字确实
        #     在等我派活（`take_queued` 会按 to 过滤，取不到东西）。
        #     这条例外的存在理由：worker 的名册天然可以是空的（主来连它是常态），
        #     全禁会把"来取活"这条路一起堵死。
        if frm == self_name:
            return ({"ok": False, "error": _ti18n("agents.err.self_from")}, 403)
        if _cfg("AGENTS_LANG_ROLE", "master") != "worker" or \
                not _cfg("AGENTS_LANG_ACCEPT_MASTER", True):
            return ({"ok": False,
                     "error": _ti18n("agents.err.not_in_roster_cmd", peer=frm)}, 403)
    # [v2 M6·F] 来源 IP 自动更新（与 message 口同口径，设计稿 §5.6.2）
    if frm:
        try:
            R.update_from_source(frm, client_ip)
        except Exception:                                        # noqa: BLE001
            pass
    return None


def _queue_fetch(body, frm) -> tuple:
    """fetch：长轮询取待办（wait 缺省 0 = 旧行为逐字节一致）。"""
    from .routes_admin import _as_int
    limit = _as_int(body.get("limit"), None) or 5
    # [v2 M6] 长轮询（设计稿 §5.6.3）：带 wait 时在 outbox 上等，有活即回、
    # 超时回空；上限 AGENTS_LANG_MAX_WAIT。
    try:
        _mw = int(_cfg("AGENTS_LANG_MAX_WAIT", 25) or 0)
    except (TypeError, ValueError):
        _mw = 25
    wait_s = max(0, min(_as_int(body.get("wait"), 0) or 0, max(0, _mw)))
    tasks, cancels = R.fetch_queued(frm, limit=limit, wait=wait_s)
    return ({"ok": True, "tasks": tasks, "cancels": cancels,
             "self": R.self_name()}, 200)


def _queue_actions(act, body):
    """result / progress / cancel_poll / task_status；不属于这四个返回 None。"""
    if act == "result":
        hit = R.put_result(str(body.get("task_id") or ""), str(body.get("text") or ""),
                           str(body.get("status") or "done"))
        if not hit:
            return ({"ok": False, "error": _ti18n("agents.err.queue_task_missing",
                                                  id=body.get("task_id"))}, 404)
        return ({"ok": True, "stored": True}, 200)
    if act == "progress":
        hit = R.add_progress(str(body.get("task_id") or ""), str(body.get("text") or ""),
                             str(body.get("phase") or ""), body.get("step"))
        if not hit:
            return ({"ok": False, "error": _ti18n("agents.err.queue_task_missing",
                                                  id=body.get("task_id"))}, 404)
        return ({"ok": True, "stored": True}, 200)
    if act == "cancel_poll":
        it = R.get_task(str(body.get("task_id") or ""))
        cancel = bool(it.get("cancel_requested")) and it.get("status") in (
            "pending", "delivered")
        return ({"ok": True, "cancel": cancel}, 200)
    if act == "task_status":
        rec = R.done_get(str(body.get("task_id") or ""))
        if not rec:
            return ({"ok": False, "error": _ti18n("agents.err.queue_archive_missing",
                                                  id=body.get("task_id"))}, 404)
        return ({"ok": True, "status": rec.get("status"), "text": rec.get("text"),
                 "seconds": rec.get("seconds"), "ts": rec.get("ts")}, 200)
    return None


def _queue_trace(body) -> tuple:
    """trace_fetch：按 worker 存档里的 trace_id 读盘；没有就如实回 None + 原因。"""
    from ..trace import recorder as _rec
    tid = str(body.get("task_id") or "")
    crec = R.done_get(tid)
    wtid = str(crec.get("trace_id") or "")
    if not wtid:
        return ({"ok": True, "trace": None,
                 "reason": _ti18n("agents.err.trace_missing")}, 200)
    rows = _rec.load_trace(wtid)
    if not rows:
        return ({"ok": True, "trace": None,
                 "reason": _ti18n("agents.err.trace_rotated", id=wtid)}, 200)
    return ({"ok": True, "trace": {"trace_id": wtid, "records": rows[:2000],
                                   "truncated": len(rows) > 2000,
                                   "task_id": tid,
                                   "status": crec.get("status"),
                                   "seconds": crec.get("seconds")}}, 200)


def _queue_lessons(act, body) -> tuple:
    """lessons_digest / lessons_fetch：两段式记忆增量交换（默认关，关掉明确 403）。"""
    if not bool(_cfg("AGENTS_LANG_SYNC_LESSONS", False)):
        return ({"ok": False,
                 "error": _ti18n("agents.err.lessons_disabled")}, 403)
    from ..agents_lang import handoff as _hd
    try:
        from ..growth import reflector as _rf
        lessons = list((_rf._load() or {}).get("lessons") or [])
    except Exception as e:                                   # noqa: BLE001
        return ({"ok": False, "error": _ti18n("agents.err.lessons_read_failed",
                                              kind=type(e).__name__, err=e)}, 500)
    if act == "lessons_digest":
        return ({"ok": True, **_hd.lessons_digest(lessons)}, 200)
    got, why = _hd.lessons_fetch(lessons, body.get("ids") or [])
    if got is None:
        return ({"ok": False, "error": why}, 400)
    return ({"ok": True, "lessons": got, "count": len(got)}, 200)

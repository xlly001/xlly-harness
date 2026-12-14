# -*- coding: utf-8 -*-
r"""agent's lang 的「编队观测」：一屏看全队 + 跨设备轨迹合并（v2 M3，设计稿 §5.3）。

    /fleet               一屏：我是谁 / 各台在线与版本 / 队列与最近完成 / 漂移提示
    /fleet trace 任务ID  跨设备轨迹：本机 delegate span + 远端 trace_fetch，按时间线合并

口径（与设计稿 §5.3 一致）：
  · **只读观测**：不触发模型调用、不花钱；探活超时用 AGENTS_LANG_FLEET_TIMEOUT（默认 3s）；
  · **不编数字**：连不上写"离线（原因）"、读不到队列写"看不到"、远端轨迹拿不到如实标注，
    绝不用旧数据/本机数据顶替（拿不到就是拿不到）；
  · 采集（collect/trace_lines，碰网络）与渲染（render_lines，纯函数）分开 ——
    CLI 与测试共用同一份输出，测试不需要连网就能钉住每一行。

对外（懒加载；**不**进 agents_lang/__init__ 的启动链）：
    collect(timeout=None)               采集全队快照（hello + peers 扩展 + caps 缓存）
    render_lines(rep)                   把快照渲染成一屏（纯函数，返回字符串列表）
    trace_lines(task_id, peer_name="")  合并本机 + 远端轨迹（返回字符串列表）
"""
from __future__ import annotations

import json

from . import caps as CAPS
from . import registry as R
from . import transport as T


def _cfg(name, default=None):
    try:
        from .. import config as _c
        return getattr(_c, name, default)
    except Exception:                                            # noqa: BLE001
        return default


def _timeout(timeout=None) -> float:
    """探活超时：显式参数 > AGENTS_LANG_FLEET_TIMEOUT（默认 3）；非法值退回 3。"""
    if timeout:
        try:
            v = float(timeout)
            return v if v > 0 else 3.0
        except (TypeError, ValueError):
            return 3.0
    try:
        v = float(_cfg("AGENTS_LANG_FLEET_TIMEOUT", 3) or 3)
        return v if v > 0 else 3.0
    except (TypeError, ValueError):
        return 3.0


def _platform_name() -> str:
    try:
        from ..platforms import current_platform_name
        return str(current_platform_name() or "")
    except Exception:                                            # noqa: BLE001
        return ""


def _role() -> str:
    return str(_cfg("AGENTS_LANG_ROLE", "master"))


def _local_device_id() -> str:
    try:
        from . import identity as _I
        return _I.device_id()
    except Exception:                                            # noqa: BLE001
        return ""


def _human_age(sec) -> str:
    """秒 -> 人话（"2 小时"）。拿不到回 "?"（不编数字）。"""
    try:
        s = max(0, int(float(sec)))
    except (TypeError, ValueError):
        return "?"
    if s < 60:
        return "%d 秒" % s
    if s < 3600:
        return "%d 分钟" % (s // 60)
    if s < 86400:
        return "%d 小时" % (s // 3600)
    return "%d 天" % (s // 86400)


def _ver_str(version, git) -> str:
    v = str(version or "")
    g = str(git or "")
    if not v:
        return ""
    return "%s (%s)" % (v, g) if g else v


# ── 采集（碰网络；失败一律如实记原因，不抛）────────────────────
def _peer_report(p: dict, to: float) -> dict:
    """采集一台设备的快照：hello（免签）+ peers 扩展（签名）+ caps 缓存。"""
    pr = {"name": str(p.get("name") or ""), "enabled": bool(p.get("enabled", True)),
          "online": False, "error": "", "info": {}, "remote": None,
          "remote_error": "", "caps": CAPS.cached(p.get("name") or "") or None,
          "caps_age": CAPS.age(p.get("name") or ""), "drift": ""}
    h = T.hello(p, timeout=to)
    if not h.get("ok"):
        pr["error"] = str(h.get("error") or "连不上")
        return pr
    pr["online"] = True
    info = h.get("info")
    pr["info"] = info if isinstance(info, dict) else {}
    # 队列/版本详情要签名（peers 口）；拿不到如实记原因，不影响"在线"结论
    rp = T.peers(p, timeout=to)
    if isinstance(rp, dict) and rp.get("ok"):
        pr["remote"] = rp
    else:
        pr["remote_error"] = str((rp or {}).get("error") or "读不到对端队列（签名被拒？）")
    # 能力：老端 hello 不带 caps（免签只给非敏感）；缓存没有就现场问一次（status 回信）
    if not pr["caps"]:
        r = CAPS.probe(p, timeout=to)
        if r.get("ok") and isinstance(r.get("caps"), dict):
            pr["caps"] = r["caps"]
            pr["caps_age"] = CAPS.age(pr["name"])
    return pr


def collect(timeout=None) -> dict:
    """采集全队快照。**只读**：hello + peers + caps 缓存/status，不调模型。"""
    to = _timeout(timeout)
    lv, lg = CAPS.local_version()
    rep = {"ok": True,
           "self": {"name": R.self_name(), "platform": _platform_name(),
                    "role": _role(), "version": lv, "git": lg,
                    "device_id": _local_device_id(),
                    "outbox": R.outbox_counts(), "caps_age": CAPS.local_age()},
           "peers": []}
    for p in R.list_peers(include_disabled=False):
        if R.is_self(p):
            continue
        rep["peers"].append(_peer_report(p, to))
    for pr in rep["peers"]:
        if not pr.get("online"):
            continue
        caps = pr.get("caps")
        if not isinstance(caps, dict) or not caps:
            # hello 的 version/git 也能支撑漂移判定（caps 拿不到时不看 git 对比）
            info = pr.get("info") or {}
            caps = {"version": info.get("version"), "git": info.get("git")}
        w = CAPS.drift(caps)
        if w:
            pr["drift"] = w
    return rep


# ── 渲染（纯函数：CLI 与测试共用，不碰网络）────────────────────
def _queue_brief(q) -> str:
    """队列快照 -> 一段短话。拿不到（None/坏数据）如实写"看不到"。"""
    if not isinstance(q, dict):
        return "看不到"
    out = "p%s d%s done%s fail%s" % (q.get("pending", 0), q.get("delivered", 0),
                                     q.get("done", 0), q.get("failed", 0))
    if q.get("error"):
        out += " err%s" % q.get("error")
    if q.get("cancelled"):
        out += " cancel%s" % q.get("cancelled")
    ts = str(q.get("last_done_ts") or "")
    if ts:
        out += " 最近 %s 完成" % (ts[11:16] if len(ts) >= 16 else ts)
    return out


def render_lines(rep: dict) -> list:
    """把 collect() 的快照渲染成一屏（纯函数，返回字符串列表）。"""
    rep = rep or {}
    s = rep.get("self") or {}
    peers = rep.get("peers") or []
    head = "我是 %s（%s）" % (s.get("name") or "?", s.get("platform") or "?")
    ver = _ver_str(s.get("version"), s.get("git"))
    if ver:
        head += " ｜ " + ver
    if s.get("role"):
        head += " ｜ " + str(s.get("role"))
    head += " ｜ 名册 %d 台 ｜ 本地队列 %s" % (len(peers), _queue_brief(s.get("outbox")))
    out = [head]
    if not peers:
        out.append("  （名册里没有别的设备：/agents add 名字@IP:端口）")
        return out
    for pr in peers:
        name = pr.get("name") or "?"
        if pr.get("online"):
            info = pr.get("info") or {}
            remote = pr.get("remote") or {}
            line = "● %s %s 在线" % (name, info.get("platform") or "?")
            pv = _ver_str(info.get("version") or (pr.get("caps") or {}).get("version"),
                          info.get("git") or (pr.get("caps") or {}).get("git"))
            if pv:
                line += " " + pv
            prole = str(info.get("role") or remote.get("role") or "")
            if prole:
                line += " " + prole
            caps = pr.get("caps") or {}
            line += " busy=%s" % (str(caps.get("busy"))[:40] if caps.get("busy") else "—")
            if isinstance(remote, dict) and remote.get("outbox_summary"):
                line += " ｜ 队列 %s" % _queue_brief(remote.get("outbox_summary"))
            else:
                line += " ｜ 队列 看不到（%s）" % (pr.get("remote_error") or "未取到")
            out.append(line)
        else:
            line = "○ %s 离线（%s）" % (name, str(pr.get("error") or "连不上")[:120])
            if pr.get("caps_age") is not None:
                line += " ｜ 上次联系 %s前（能力缓存）" % _human_age(pr.get("caps_age"))
            out.append(line)
        if pr.get("drift"):
            out.append("    (!) %s" % pr.get("drift"))
    return out


# ── 轨迹：本机（delegate span）+ 远端（trace_fetch）按时间线合并 ──
def _local_traces(task_id: str) -> list:
    """在本机（今天 + 昨天）的轨迹里找带这个 task_id 的 delegate span。

    返回 [{"trace_id","day","records","peer"}]（可能多条/空）。读坏文件如实留痕、跳过。
    """
    from ..trace import recorder as _rec
    import datetime as _dt
    hits = []
    today = _dt.date.today()
    for day in (str(today), str(today - _dt.timedelta(days=1))):
        for tid in _rec.list_traces(day=day):
            try:
                rows = _rec.load_trace(tid, day=day)
            except Exception as e:                               # noqa: BLE001
                from ..quiet import note as _qnote
                _qnote(e, "agents_lang/fleet:_local_traces")
                continue
            for r in rows:
                if r.get("type") != "span_start" or r.get("name") != "agents_lang.delegate":
                    continue
                meta = r.get("meta") if isinstance(r.get("meta"), dict) else {}
                if str(meta.get("task_id") or "") == task_id:
                    hits.append({"trace_id": tid, "day": day, "records": rows,
                                 "peer": str(meta.get("peer") or "")})
                    break
    return hits


def _resolve_peer(task_id: str, peer_name: str, local: list) -> dict:
    """找这条任务归哪台设备：显式参数 > 队列记录 > 本机 delegate span 的 meta。"""
    if peer_name:
        return R.get(peer_name)
    it = R.get_task(task_id)
    to = str((it or {}).get("to") or "")
    if to:
        p = R.get(to)
        if p:
            return p
    for h in local:
        if h.get("peer"):
            p = R.get(h["peer"])
            if p:
                return p
    return {}


def _fmt_rec(side: str, rec: dict) -> str:
    """一条轨迹记录 -> 合并视图里的紧凑一行（不认识/坏记录返回空串跳过）。"""
    ts = str(rec.get("ts") or "")
    hhmm = ts[11:23] if len(ts) >= 23 else (ts or "--:--")
    t = str(rec.get("type") or "")
    if t == "trace_start":
        return "%s [%s] 开始 %s" % (hhmm, side, rec.get("name") or "")
    if t == "trace_end":
        return "%s [%s] 结束 %s 耗时%sms" % (hhmm, side, rec.get("status") or "?",
                                             rec.get("duration_ms", "?"))
    if t == "span_start":
        meta = rec.get("meta") if isinstance(rec.get("meta"), dict) else {}
        brief = ",".join("%s=%s" % (k, str(v)[:40]) for k, v in meta.items()
                         if v not in (None, ""))
        return "%s [%s] > %s%s" % (hhmm, side, rec.get("name") or "",
                                   (" (" + brief[:80] + ")") if brief else "")
    if t == "span_end":
        e = (" 错误:%s" % str(rec.get("error"))[:60]) if rec.get("error") else ""
        return "%s [%s] < %s 用时%sms%s" % (hhmm, side, rec.get("name") or "",
                                            rec.get("duration_ms", "?"), e)
    if t == "event":
        d = rec.get("data") or {}
        try:
            brief = json.dumps(d, ensure_ascii=False)[:80]
        except Exception:                                        # noqa: BLE001
            brief = str(d)[:80]
        return "%s [%s] - %s %s" % (hhmm, side, rec.get("name") or "", brief)
    return ""


def trace_lines(task_id: str, peer_name: str = "", timeout=None) -> list:
    """合并本机 + 远端轨迹（设计稿 §5.3.2），返回可直接打印的字符串列表。

    找法：本机按 delegate span 的 meta.task_id 扫今天/昨天的轨迹；
    远端按 队列记录/span meta 找到归属设备后 `trace_fetch`；两边都没有就如实说。
    """
    tid_in = str(task_id or "").strip()
    if not tid_in:
        return ["  用法：/fleet trace 任务ID [设备名]"]
    to = _timeout(timeout)
    local = _local_traces(tid_in)
    peer = _resolve_peer(tid_in, peer_name, local)
    remote = None
    remote_err = ""
    if peer:
        r = T.fetch_trace(peer, tid_in, timeout=to)
        if r.get("ok") and isinstance(r.get("trace"), dict):
            remote = r["trace"]
        elif r.get("ok"):
            remote_err = str(r.get("reason") or "远端没有这条任务的轨迹")
        else:
            remote_err = str(r.get("error") or "取远端轨迹失败")
    else:
        remote_err = "不知道这条任务归哪台设备（可写 /fleet trace 任务ID 设备名 指定）"
    lt = local[0] if local else None
    head = "任务轨迹 %s" % tid_in
    head += (" ｜ 本地 %s" % lt["trace_id"]) if lt else " ｜ 本地 无记录"
    head += (" ｜ 远端 %s" % (remote.get("trace_id") or "?")) if remote is not None \
        else " ｜ 远端 未取到"
    out = ["  " + head]
    merged = []
    if lt:
        merged.extend(("本地", r) for r in lt.get("records") or [])
    if remote:
        merged.extend(("远端", r) for r in remote.get("records") or [])
    merged.sort(key=lambda x: str((x[1] or {}).get("ts") or ""))
    for side, r in merged:
        line = _fmt_rec(side, r)
        if line:
            out.append("    " + line)
    if not merged:
        out.append("    （两侧都没有轨迹记录）")
    if remote_err:
        out.append("    （远端：%s —— 如实标注，不拿别的顶替）" % remote_err)
    return out

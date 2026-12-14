"""模式引擎的服务端入口：让 Web / 接口端**真的**能跑 /goal 与 /team。

[2026-10-09 新增] 为什么需要它 —— 独立评审三位成员各自取证到同一件事：
  · `server/routes_chat.py:99-117` 命中 `/plan|/team|/goal` 时**只把模式提示词
    塞进 system prompt**，从不进引擎；
  · `server/routes_plan.py:1-15` 自己写着"HTTP 链路是注入约束后直接执行，
    从不进入待批准状态"—— 所以 Web 端的 `/plan` 连写闸门都不生效；
  · 结果：Web 上三个模式"没有状态机、没有熔断、不能落盘、不能 resume"，
    而用户以为用的是同一个东西。

这里把引擎作为**服务端后台任务**跑起来，并给出可轮询的进度：
  POST /v1/mode/goal     {"text": "..."}  -> {"jid": ...}
  POST /v1/mode/team     {"text": "..."}  -> {"jid": ...}
  POST /v1/mode/resume   {}               -> {"jid": ...}（目标续跑）
  GET  /v1/mode/job?jid=&offset=N         -> 状态 + 增量进度事件
  POST /v1/mode/stop     {"jid": "..."}   -> 请求停止（合作式）
  GET  /v1/mode/status                    -> 引擎当前状态（只读）

设计取舍：
  · **单实例**：goal_state 是全局单槽（架构评审指出多进程会互相覆盖），所以同一
    时刻只允许一个引擎任务，第二个直接拒绝并说明原因 —— 这是有意的单写者约束。
  · **停止是合作式的**：goal 在事件回调里抛 CircuitBreak（引擎既有的收尾路径，
    落 GOAL_PAUSED，可 resume）；team 在下个阶段边界停（Budget 熔断），已完成的
    专家产出保留在 team_state 里可续跑。不谎报"已终止"。
  · 事件既在内存也在 `data/mode_jobs/<jid>.json`，进程重启后仍能查到结果。
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from ..quiet import note as _qnote
from ..i18n import t as _ti18n

_LOCK = threading.RLock()
_JOBS = {}          # jid -> dict(...)
_ACTIVE = {"jid": ""}


def _dir() -> str:
    try:
        from .. import config
        root = getattr(config, "ROOT_DIR", "") or "."
    except Exception:
        root = "."
    p = os.path.join(root, "mode_jobs")
    try:
        os.makedirs(p, exist_ok=True)
    except Exception as _e:
        _qnote(_e, "server/routes_mode.py:49")
    return p


def _persist(jid: str):
    with _LOCK:
        d = _JOBS.get(jid) or {}
        snap = {k: d.get(k) for k in
                ("jid", "kind", "text", "status", "started", "ended",
                 "result", "error")}
    try:
        tmp = os.path.join(_dir(), jid + ".json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False, indent=1)
            # [2026-10-13 修·审计发现] 补 flush + fsync（原来只有 tmp + replace）。
            # 服务端模式任务的落盘快照是"刷新页面还能看到进度/结果"的依据，
            # 掉电留空文件后查询接口会把它当成"任务不存在"。
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception as _e_fsync:                        # noqa: BLE001
                _qnote(_e_fsync, "server/routes_mode:_persist:fsync")
        os.replace(tmp, os.path.join(_dir(), jid + ".json"))
    except Exception as _e:
        _qnote(_e, "server/routes_mode.py:65")


def _ev(jid: str, kind: str, text: str, **extra):
    """追加一条进度事件（带时间戳）。

    [2026-11-07 P2-01] `extra` 用来携带结构化标识（如 ask_id），
    老消费方只读 kind/text，不受影响。
    """
    with _LOCK:
        d = _JOBS.get(jid)
        if d is None:
            return
        ev = {"i": len(d.get("events") or []),
              "t": time.strftime("%H:%M:%S"), "kind": kind,
              "text": str(text)[:400]}
        ev.update(extra)
        d.setdefault("events", []).append(ev)


def _ask_event_fields(d):
    """``ask_user`` 事件的透传字段（含审批原因代码/原话）。

    [2026-11-10 L14 五审] 原来这里只挑 question/ask_id/options，审批原因在
    这一跳被丢掉，前端永远拿不到 ``reason_code``。抽成函数是为了让
    「工具 payload → 事件字典」这条链路可以被测试直接驱动，而不是只测
    一份复制出来的字段表。缺省一律空串，**不补默认原因码**。
    """
    d = d if isinstance(d, dict) else {}
    return {
        "ask_id": str(d.get("ask_id") or ""),
        "options": list(d.get("options") or []),
        "reason_code": str(d.get("reason_code") or ""),
        "reason": str(d.get("reason") or ""),
    }


def _stopped(jid: str) -> bool:
    with _LOCK:
        d = _JOBS.get(jid) or {}
        return bool(d.get("stop"))


def _active_job():
    with _LOCK:
        jid = _ACTIVE.get("jid") or ""
        d = _JOBS.get(jid) or {}
        if d and d.get("status") == "running":
            return jid, d
    return "", {}


# ── 引擎驱动 ────────────────────────────────────────────────
def _goal_events(jid):
    def _cb(kind, step):
        if _stopped(jid):
            from ..goal_mode.engine import CircuitBreak
            raise CircuitBreak(_ti18n("mode.err.stopped_user_short"))
        idx = int((step or {}).get("idx") or 0) + 1
        title = str((step or {}).get("title") or "")
        if kind == "step_start":
            _ev(jid, kind, _ti18n("mode.ev.step_start", idx=idx, title=title))
        elif kind == "step_done":
            _ev(jid, kind, _ti18n("mode.ev.step_done", idx=idx, title=title))
        elif kind == "step_retry":
            _ev(jid, kind, _ti18n(
                "mode.ev.step_retry", idx=idx, title=title,
                err=str((step or {}).get("error") or "")[:80]))
        elif kind == "step_failed":
            _ev(jid, kind, _ti18n(
                "mode.ev.step_failed", idx=idx, title=title,
                err=str((step or {}).get("error") or "")[:80]))
        elif kind == "planned":
            _ev(jid, kind, _ti18n("mode.ev.planned",
                                  total=(step or {}).get("total", "?")))
        elif kind == "plan_start":
            _ev(jid, kind, _ti18n("mode.ev.plan_start"))
        elif kind == "note":
            # [2026-10-18 修·可观测缺口] 引擎的 `on_event("note", {...})` 原来在这里
            # **被直接丢掉**：只有 step_* 与 plan_* 会被转成接口事件。于是 Web 端看不到
            # 自续最要紧的几条提示 —— "完成声明被驳回（缺哪些产出物）"、"同一缺口连续
            # 多次已停止重试"、"预算熔断"、"空转停下"。用户只看到轮次在走、最后突然
            # paused，原因全在日志里。现在如实转成 note 事件。
            _txt = str((step or {}).get("text") or "").strip()
            if _txt:
                _ev(jid, "note", _txt[:500])
        elif kind in ("interrupted", "stop"):
            # [2026-11-09 补] 上限停止事件带 msg/reason；原来只读 text，
            # 会让 Web 端把"因哪条上限停止"显示成通用的"已中断"。
            _txt = str((step or {}).get("text") or (step or {}).get("msg")
                       or (step or {}).get("reason")
                       or _ti18n("mode.ev.interrupted"))
            _ev(jid, kind, _txt[:300])
    return _cb


def _server_base() -> str:
    """服务端自己的回环 base URL。

    [2026-10-18 新增] 自续要在服务端进程里跑「一个正常回合」。CLI 那条路的
    `run_turn` 就是 `client.chat` + `client.stream`（走 `/v1/chat`），所以这里
    让服务端**以客户端身份调自己**，而不是去复制 `routes_chat._run_turn_inner`
    的内部约定（Turn / TurnBuffer / 独立线程）。这样两端语义才真的同一套：
    历史落盘、权限审批、记账、回合日志、`/v1/chat/interrupt` 全部复用。

    [2026-10-18 修·手机实测] 原来只认环境变量 `XLLY_PORT`（回退 8765）。可是服务
    也可以用 `--port 8899` 启动、而环境变量没设 —— 手机真机端到端第一次就撞上：
    自调用打到 8765「连接被拒」，自续第 1 轮直接 `GOAL_PAUSED`。
    现在**优先用服务进程自己记下的绑定端口**（`serve()` 写的 STATE），env 只作回退。
    """
    host, port = "", 0
    try:
        from ..state import STATE as _st
        _ph = str(_st.get("_server_host") or "").strip()
        _pp = _st.get("_server_port")
        if _pp:
            host = _ph
            port = int(_pp)
    except Exception:                                            # noqa: BLE001
        pass
    if not host:
        host = (os.environ.get("XLLY_HOST") or "").strip() or "127.0.0.1"
    if not port:
        try:
            port = int(os.environ.get("XLLY_PORT") or 8765)
        except (TypeError, ValueError):
            port = 8765
    if host in ("0.0.0.0", "::", "[::]"):
        host = "127.0.0.1"
    # [2026-10-18 修·云端实测] 云端服务是 **TLS**（XLLY_TLS_CERT/KEY 指向自签证书），
    # 而自调 base 原来永远是 `http://` —— 自续第 1 轮就会因为"明文打到 TLS 端口"失败。
    # 同一个进程自己调自己：用 https + 不校验自签证书（见 XllyClient 的 insecure_tls）。
    _tls = ((os.environ.get("XLLY_TLS_CERT") or "").strip()
            and (os.environ.get("XLLY_TLS_KEY") or "").strip())
    scheme = "https" if _tls else "http"
    return "%s://%s:%d" % (scheme, host, port)


def _usage_of(client):
    """读一次全局用量快照；拿不到返回 None（**不编数**）。"""
    try:
        r = client.status()
        t = (r or {}).get("tokens") or {}
        return {"total": int(t.get("total") or 0), "calls": int(t.get("calls") or 0)}
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "server/routes_mode:_usage_of")
        return None


def _usage_meta(client, before):
    """本轮用量 = 前后差值。与 CLI 的 `_turn_usage_meta` 同口径：
    只在"调用次数真的增加了"时透出 `usage_source=provider`，否则不填。"""
    if not before:
        return {}
    after = _usage_of(client)
    if not after:
        return {}
    if after["calls"] <= before["calls"]:
        return {}
    delta = after["total"] - before["total"]
    if delta < 0:
        return {}
    return {"tokens": delta, "usage_source": "provider"}


def _selfdrive_run_turn(jid=""):
    """给自续引擎用的 `run_turn(prompt) -> (reply, meta)`。

    每一轮都是**真回合**（POST /v1/chat 并轮询它的事件流）。停止请求在轮询间隙检查
    —— Web 端没有 Ctrl+C，不查这里就停不下来；一旦发现停止，先 `interrupt` 掉这个
    正在跑的回合，再抛 `CircuitBreak` 让引擎走它既有的收尾路径（落 PAUSED，可 resume）。
    """
    from ..client.api import XllyClient

    client = XllyClient(_server_base(),
                        insecure_tls=_server_base().startswith("https://"))
    holder = {"tid": ""}

    def _interrupt(reason=""):
        tid = str(holder.get("tid") or "")
        if not tid:
            return
        try:
            client.interrupt(tid)
            _ev(jid, "reason", _ti18n(
                "mode.ev.interrupt_requested",
                reason=(reason or _ti18n("mode.reason.user_stop"))))
        except Exception as _e:                                  # noqa: BLE001
            _qnote(_e, "server/routes_mode:_selfdrive_run_turn:interrupt")

    def _on_idle():
        if jid and _stopped(jid):
            _interrupt(_ti18n("mode.reason.api_stop"))
            from ..goal_mode.engine import CircuitBreak
            raise CircuitBreak(_ti18n("mode.err.stopped_user_short"))

    def _turn(prompt):
        before = _usage_of(client)
        # [2026-11-08 产品策略] goal 回合标记：非人工判据自动继续、判据命中暂停。
        r = client.chat(prompt, goal_auto=True)
        tid = str((r or {}).get("turn_id") or "")
        if not tid:
            raise RuntimeError(_ti18n("mode.err.turn_create_failed", value=r))
        holder["tid"] = tid
        parts, tools, stop, decision = [], 0, "", {}
        try:
            from ..client.api import stream_of as _stream_of
            for ev, data in _stream_of(client)(tid, on_idle=_on_idle):
                d = data if isinstance(data, dict) else {}
                if ev == "content":
                    parts.append(str(d.get("text") or ""))
                elif ev in ("tool_call", "tool_start"):
                    tools += 1
                elif ev == "error":
                    raise RuntimeError(str(d.get("error")
                                           or _ti18n("mode.err.turn_error")))
                elif ev == "ask_user":
                    # 把人工判据的提问透传到任务事件流，Web 端可经
                    # /v1/chat/answer 作答；没人答就由回合以 needs-decision 暂停。
                    _ev(jid, "ask_user", str(d.get("question") or ""),
                        turn_id=tid, **_ask_event_fields(d))
                elif ev == "end":
                    stop = str(d.get("status") or d.get("reason") or "").strip()
                    if isinstance(d.get("decision"), dict):
                        decision = dict(d["decision"])
        finally:
            holder["tid"] = ""
        text = "".join(parts)
        meta = {"content_chars": len(text.strip()), "tools": tools}
        if stop:
            meta["stop"] = stop
        if decision:
            meta["decision"] = decision
        meta.update(_usage_meta(client, before))
        return (text, meta)

    return _turn


def _run_goal_selfdrive(text: str, jid: str, resume: bool = False):
    """自续执行（与 CLI 的 `/goal` 完全同一条路）。"""
    from ..goal_mode import engine as ge
    return ge.run_selfdrive(text, _selfdrive_run_turn(jid),
                            on_event=_goal_events(jid), resume=bool(resume))


def _team_events(jid, holder):
    def _cb(role, task, n):
        if _stopped(jid):
            # team 的 on_stage 异常会被引擎吞掉，所以这里改用预算熔断：
            # 把 max_rounds 压到 0，下一阶段边界就会 PAUSED 收尾（产出保留可续跑）。
            try:
                t = holder.get("team")
                if t is not None:
                    t.budget.max_rounds = 0
            except Exception as _e:
                _qnote(_e, "server/routes_mode.py:130")
        _ev(jid, "stage", _ti18n(
            "mode.ev.stage", n=int(n or 0), role=role,
            task=str(task or "")[:60]))
    return _cb


def _arch_events(jid):
    """架构运行的进度回调：把 (kind, payload) 翻成接口端的进度事件。

    与 _goal_events 同一套事件通道，所以 Web 端不需要为架构层另写渲染。
    """
    def _cb(kind, data):
        if _stopped(jid):
            # [2026-10-13 修·审计发现] 原来这里抛的是 `KeyboardInterrupt`：
            # 它是 BaseException，`arch/base.py` 里那些 `except Exception` 拦不住，
            # 会一路穿到 worker（原来 worker 只捕 Exception）→ 线程带异常退出、
            # 终态不写、`_ACTIVE` 不清 → 模式引擎槽位永久卡死（之后所有
            # /v1/mode/* 都 409）。改成与 goal 路径**同一套**合作式停止信号
            # （CircuitBreak 是 Exception），让沿途的收尾逻辑正常工作。
            from ..goal_mode.engine import CircuitBreak
            raise CircuitBreak(_ti18n("mode.err.stopped_user_arch"))
        txt = ""
        if isinstance(data, dict):
            txt = str(data.get("text") or "")
            if not txt and data.get("title"):
                txt = str(data["title"])
        _ev(jid, kind, txt or kind)
    return _cb


def _arch_ask_hook(jid):
    """架构运行的提问通道：把 ask_user 推进任务流，前端用 /v1/chat/answer 回答。

    [2026-10-11 修·交互通道] 没有它，架构子循环会以 interactive=False 跑，
    `clear_hook()` 之后任何审批都拿不到通道 -> 一律保守拒绝（用户看到满屏被拒）。
    这里的 hook 只负责**把问题送到前端**；答案由前端 POST /v1/chat/answer
    -> ask_tools.submit_answer() 唤醒等待方（同进程全局信箱）。
    """
    def _h(event, data):
        if str(event) != "ask_user" or not isinstance(data, dict):
            return
        q = str(data.get("question") or "")
        opts = " / ".join(str(x) for x in (data.get("options") or []))
        try:
            _ev(jid, "ask_user", _ti18n(
                "mode.ev.ask_user", question=q,
                options=(_ti18n("mode.ev.ask_user_options", options=opts)
                         if opts else "")),
                ask_id=str(data.get("ask_id") or ""))
        except Exception as _e:                                  # noqa: BLE001
            _qnote(_e, "server/routes_mode.py:170")
    return _h


def _worker(jid: str):
    with _LOCK:
        d = _JOBS.get(jid) or {}
        kind = d.get("kind")
        text = d.get("text") or ""
        arch_name = d.get("arch") or ""
    holder = {}
    try:
        if kind == "goal":
            from ..goal_mode import engine as ge
            # [2026-10-18 修·工程级分裂] 原来这里**无条件**走老拆步链 `run_goal`，
            # 而终端里（`cli/slash_commands.py:_goal_selfdrive`）在
            # `selfdrive_enabled()` 时走 `run_selfdrive` —— 同一个 /goal，从 Web 发和
            # 从终端发**语义不同**：老链按步拆、子 agent 逐步执行；新链是"每轮一个
            # 正常回合 + 自我发送下一句"。用户看到的进度、能否 goal_done 收尾、
            # 续跑上限全部跟着入口变。
            # 现在与 CLI 同一分流：开关打开就走自续，否则保持老链（行为不变）。
            if ge.selfdrive_enabled():
                _ev(jid, "arch", _ti18n("mode.ev.selfdrive"))
                res = _run_goal_selfdrive(text, jid, resume=False)
            else:
                res = ge.run_goal(text, on_event=_goal_events(jid))
        elif kind == "arch":
            # [2026-10-11 新增·多架构] 按架构跑；arch 为空 -> 当前默认（react）
            from ..arch import ArchContext, get_arch, run_arch
            a = get_arch(arch_name or None)
            ctx = ArchContext(goal=text, history=[], on_step=_arch_events(jid),
                              hook=_arch_ask_hook(jid), interactive=True)
            res = run_arch(a.name, text, ctx=ctx)
            _ev(jid, "arch", _ti18n(
                "mode.ev.arch_result", arch=res.get("arch"),
                rounds=res.get("rounds"), tokens=res.get("tokens"),
                source=res.get("usage_source"), elapsed=res.get("elapsed")))
        elif kind == "team":
            from ..agents import team_engine as te
            team = te.ExpertTeam(text, on_stage=_team_events(jid, holder))
            holder["team"] = team
            with _LOCK:
                _JOBS[jid]["_team"] = team
            res = team.run()
        elif kind == "plan":
            # [2026-10-21 新增] TUI 计划模式（Tab → Plan）走服务端引擎。
            # 只调用 planner 拆解目标，**不执行任何步骤/写操作**；结束后面板
            # 自动收起，用户看到的就是一份计划。
            from ..agents import autopilot
            _ev(jid, "plan_start", _ti18n("mode.ev.plan_mode"))
            res = autopilot.plan(text)
            steps = list(res.get("steps") or [])
            _ev(jid, "planned", _ti18n("mode.ev.plan_done", n=len(steps)))
            for _s in steps:
                _ev(jid, "step_start", _ti18n(
                    "mode.ev.plan_step", idx=int(_s.get("idx") or 0) + 1,
                    title=(_s.get("title") or "")))
            res = {"ok": True, "status": "done", "steps": len(steps),
                   "plan": res}
        elif kind == "resume":
            from ..goal_mode import engine as ge
            # [2026-10-18 修·工程级分裂] 同 goal：盘上是自续目标就必须用自续续跑。
            # 原来无条件 `resume_goal`（老拆步链的续跑），它会去 load 一个**没有
            # steps** 的自续目标，于是立刻又落回 PAUSED —— 终端里那一轮已经把这条
            # 修好了（"resume 没用"的实测症状），Web 端一直没跟上。
            if ge.selfdrive_enabled() and ge.selfdrive_resumable():
                _ev(jid, "arch", _ti18n("mode.ev.resume_selfdrive"))
                res = _run_goal_selfdrive("", jid, resume=True)
            else:
                res = ge.resume_goal(on_event=_goal_events(jid))
        else:
            res = {"ok": False,
                   "reason": _ti18n("mode.err.unknown_kind", kind=kind)}
        status = "done"
        if isinstance(res, dict):
            _st = str(res.get("status") or "")
            if res.get("budget_blocked"):
                status = "blocked"
            elif _st in ("paused",) or res.get("state") == "GOAL_PAUSED":
                status = "paused"
            elif res.get("ok") is False:
                status = "failed"
            if res.get("reason"):
                _ev(jid, "reason", str(res["reason"]))
    except BaseException as e:                                # noqa: BLE001
        # [2026-10-13 修·审计发现] 这里原来是 `except Exception` —— 而 **停止架构运行**
        # 走的正是 `_arch_events` 抛的 `KeyboardInterrupt`（BaseException），
        # Exception 拦不住它：worker 线程带着异常退出，下面那段"写 end 事件 +
        # 翻终态 + 清 _ACTIVE + 落盘"全被跳过 → `_JOBS[jid]` 永远停在 running、
        # `_ACTIVE["jid"]` 永不清空，之后所有 `/v1/mode/goal|team|resume|arch`
        # 一律 409（指向一个死 jid），进程内无法恢复，只能重启。
        # goal 路径用的是 CircuitBreak(Exception) 所以一直正常 —— 这也是它没被发现的原因。
        # 改捕 BaseException：无论怎么退出，收尾都要跑完（收尾自身再出错也不许漏）。
        _ki = isinstance(e, KeyboardInterrupt)
        # [2026-10-18 修·落盘失败缺指引] `goal_mode.state.save_state` 是**故意
        # fail-fast** 的（写不进去就抛，绝不假装"状态已保存"）。它抛到这儿时，
        # 原来只给用户一句 "OSError: [Errno 28] No space left on device" ——
        # 磁盘满/只读/权限被拒是线上最常见的三种故障，而用户拿不到任何处置指引，
        # 也不知道进度有没有丢。这里对 OSError 单独给可执行的说明。
        if _ki:
            res = {"ok": False, "reason": _ti18n("mode.err.stopped_user")}
        elif isinstance(e, OSError):
            res = {"ok": False,
                   "reason": _ti18n("mode.err.disk_failed",
                                    typ=type(e).__name__, err=e),
                   "disk_error": True}
        else:
            res = {"ok": False, "reason": "%s: %s" % (type(e).__name__, e)}
        status = "paused" if _ki else "error"
        _ev(jid, "error" if not _ki else "reason", res["reason"])
    # [2026-10-09 修] 顺序很重要：先写收尾事件、再在**同一把锁内**翻终态并落盘。
    # 反过来的话，客户端一看到 status=done 就可能去读事件/快照，而那时收尾事件
    # 还没追加、快照还是 running —— 测试实测到了这个窗口（T1 缺 end 事件、
    # T4 快照仍写 running）。job() 与这里用的是同一把 RLock，所以"看到终态"
    # 现在保证"事件与快照都已就绪"。
    _ev(jid, "end", _ti18n("mode.ev.end", status=status))
    with _LOCK:
        d = _JOBS.get(jid) or {}
        d.update({"status": status, "result": res if isinstance(res, dict)
                  else {"ok": False}, "ended": time.time()})
        if _ACTIVE.get("jid") == jid:
            _ACTIVE["jid"] = ""
        _persist(jid)


def start(kind: str, text: str = "", arch: str = "") -> dict:
    """启动一个引擎任务。同一时刻只允许一个（goal_state 是全局单槽）。

    [2026-10-11 新增·多架构] kind="arch"：按指定架构跑一个目标，
    复用同一套 job/轮询/停止机制（不另开一条链路）。
    """
    kind = str(kind or "").strip().lower()
    if kind not in ("goal", "team", "plan", "resume", "arch"):
        return {"error": _ti18n("mode.err.bad_kind")}, 400
    if kind in ("goal", "team", "plan", "arch") and not str(text or "").strip():
        return {"error": _ti18n("api.err.required", field="text")}, 400
    # [2026-10-22 fix·用户反馈「我就发个你好你为什么还要完成任务」]
    # CLI 的 /goal 和引擎 run_selfdrive 都已加闸，但 Web 这条是「先建 job、
    # 再在后台线程里调引擎」：实测 POST /v1/mode/goal {"text":"你好"}
    # 仍会返回 200 + jid，事件流里打出「目标引擎已启动」然后才 failed，
    # 前端会先闪一下"在跑"。这里提到建 job 之前，直接 400 拒绝。
    if kind in ("goal", "team", "plan", "arch"):
        try:
            from ..goal_mode import engine as _ge
            if _ge.looks_like_chitchat(text):
                return {"error": _ti18n("mode.err.chitchat",
                                        text=str(text)[:30]),
                        "status": "not_a_task"}, 400
        except ImportError:
            pass
    if kind == "arch":
        # 未知架构名如实拒绝（不静默退化成 react —— 那会让用户以为跑的是它选的）
        try:
            from ..arch import list_archs
            names = [a["name"] for a in list_archs()]
        except Exception:
            names = []
        want = str(arch or "").strip().lower()
        if want and want not in names:
            return {"error": _ti18n("mode.err.unknown_arch", arch=want),
                    "available": names}, 400
    jid, cur = _active_job()
    if jid:
        return {"error": _ti18n("mode.err.busy", kind=cur.get("kind"),
                                jid=jid),
                "jid": jid, "active": True}, 409
    new = uuid.uuid4().hex[:8]
    with _LOCK:
        _JOBS[new] = {"jid": new, "kind": kind, "text": str(text or ""),
                      "arch": str(arch or "").strip().lower(),
                      "status": "running", "started": time.time(),
                      "events": [], "stop": False, "result": {}}
        _ACTIVE["jid"] = new
    _ev(new, "start", {
        "goal": _ti18n("mode.start.goal"),
        "team": _ti18n("mode.start.team"),
        "plan": _ti18n("mode.start.plan"),
        "resume": _ti18n("mode.start.resume"),
        "arch": _ti18n(
            "mode.start.arch",
            arch=(str(arch or "").strip().lower()
                  or _ti18n("mode.start.arch_default"))),
    }.get(kind, kind))
    _persist(new)
    th = threading.Thread(target=_worker, args=(new,), daemon=True,
                          name="xlly-mode-%s" % new)
    th.start()
    with _LOCK:
        _JOBS[new]["thread"] = th
    return {"ok": True, "jid": new, "kind": kind,
            "poll": "/v1/mode/job?jid=%s" % new}, 200


def job(jid: str, offset: int = 0) -> dict:
    """任务状态 + 增量进度事件。"""
    jid = str(jid or "").strip()
    if not jid:
        return {"error": _ti18n("api.err.required", field="jid")}, 400
    with _LOCK:
        d = _JOBS.get(jid)
        if d is None:
            try:
                with open(os.path.join(_dir(), jid + ".json"),
                          encoding="utf-8") as f:
                    snap = json.load(f)
                return {"job": snap, "events": [], "offset": 0,
                        "note": _ti18n("mode.note.restart_snapshot")}, 200
            except Exception:
                return {"error": _ti18n("job.err.not_found", id=jid)}, 404
        evs = list(d.get("events") or [])
        snap = {"jid": jid, "kind": d.get("kind"), "status": d.get("status"),
                "started": d.get("started"), "ended": d.get("ended"),
                "result": d.get("result") or {},
                "stop_requested": bool(d.get("stop"))}
    try:
        off = max(0, int(offset or 0))
    except Exception:
        off = 0
    new = [e for e in evs if int(e.get("i") or 0) >= off]
    return {"job": snap, "events": new, "offset": len(evs)}, 200


def stop(payload) -> dict:
    """合作式停止：不谎报"已终止"，如实说明何时会停、产出保不保得住。"""
    jid = str((payload or {}).get("jid") or "").strip()
    with _LOCK:
        d = _JOBS.get(jid) if jid else None
        if d is None:
            jid2, cur = _active_job()
            d = cur or None
            jid = jid or jid2
        if not d:
            return {"error": _ti18n("mode.err.no_active_job",
                                    jid=(jid or _ti18n("mode.jid_empty")))}, 404
        if d.get("status") != "running":
            return {"ok": False, "jid": jid, "status": d.get("status"),
                    "message": _ti18n("mode.note.already_ended",
                                      status=d.get("status"))}, 200
        d["stop"] = True
        kind = d.get("kind")
    _ev(jid, "stop", _ti18n("mode.ev.stop_received"))
    msg = (_ti18n("mode.stop.goal")
           if kind in ("goal", "resume") else
           _ti18n("mode.stop.plan")
           if kind == "plan" else
           _ti18n("mode.stop.team"))
    return {"ok": True, "jid": jid, "kind": kind, "message": msg}, 200


def status() -> dict:
    """引擎当前状态（只读）：模式状态 + 目标/团队落盘状态 + 是否有任务在跑。"""
    out = {"active": None, "goal": {}, "team": {}, "mode": {}, "arch": {}}
    jid, cur = _active_job()
    if jid:
        out["active"] = {"jid": jid, "kind": cur.get("kind"),
                         "started": cur.get("started"),
                         "events": len(cur.get("events") or [])}
    # [2026-10-11 新增·多架构] 当前架构可见（与 CLI 的 /arch 同一份事实源）
    try:
        from ..arch import current_name as _arch_cur, list_archs as _arch_list
        out["arch"] = {"current": _arch_cur(),
                       "available": [a["name"] for a in _arch_list()]}
    except Exception:
        out["arch"] = {"current": "", "available": []}
    try:
        from ..goal_mode import state as gs
        st = gs.load_state() or {}
        out["goal"] = {k: st.get(k) for k in
                       ("goal_id", "state", "reason", "steps_executed",
                        "tokens", "updated", "started_at")}
        # [2026-10-26 补·TUI 计划逐步进度] 目标引擎的逐步进度：从 autopilot 的
        # 目标计划里数"已完成/总步数"。goal_state 只存 steps_executed（done），
        # 没有总步数，TUI 因此画不出百分比 —— 这里补上权威 done/total。
        # 没有目标计划（老链/纯自续）时 total=0，前端退化为只显示"已执行 N 步"。
        try:
            from ..agents import autopilot as _ap
            _g = _ap.load(str(st.get("goal_id") or "")) or {}
            _steps = (_g.get("steps", []) if isinstance(_g, dict) else [])
            _total = len(_steps)
            _done = sum(1 for s in _steps
                        if str((s or {}).get("status") or "") == "done")
            out["goal"]["done"] = _done
            out["goal"]["total"] = _total
        except Exception as _e_dpt:                              # noqa: BLE001
            _qnote(_e_dpt, "server/routes_mode.py:status:done_total")
            out["goal"]["done"] = 0
            out["goal"]["total"] = 0
        # [2026-10-18 新增·可观测] 让接口端能回答"这台实例跑 /goal 用的是哪种语义"。
        # 之前只有走了才知道：Web 无条件老链、终端按开关走自续，而 /status 里
        # 一个字都没有 —— 排障时看不出差别，UI 也无法提示"达成只认 goal_done"。
        try:
            from ..goal_mode import engine as ge
            from ..goal_mode import state as gs
            sd = gs.selfdrive_of(st)          # 唯一口径（坏值当空）
            out["goal"]["selfdrive"] = {
                "enabled": bool(ge.selfdrive_enabled()),
                "resumable": bool(ge.selfdrive_resumable()),
                "armed": gs.selfdrive_armed(st),
                "round": gs.selfdrive_round(st),
                "max_rounds": gs.selfdrive_max_rounds(st)
                              or int(ge.selfdrive_max_rounds() or 0),
                "next_step": gs.selfdrive_next_step(st),
                "outputs_done": [str(x)[:200] for x in
                                 (sd.get("outputs_done") or [])[-8:]],
                "verify_gap": gs.selfdrive_verify_gap(st)[:400],
            }
        except Exception as _e_sd:                              # noqa: BLE001
            _qnote(_e_sd, "server/routes_mode.py:status:selfdrive")
    except Exception as _e:
        _qnote(_e, "server/routes_mode.py:358")
    try:
        from ..agents import team_engine as te
        out["team"] = {"status": te.load_team_state() is not None}
    except Exception as _e:
        _qnote(_e, "server/routes_mode.py:363")
    try:
        from ..modes import state as ms
        st2 = ms.load_mode_state()
        out["mode"] = {"modes": st2.get("modes"), "phase": st2.get("phase"),
                       "awaiting_approval": bool(st2.get("awaiting_approval")),
                       "updated": st2.get("updated")}
    except Exception as _e:
        _qnote(_e, "server/routes_mode.py:371")
    return out, 200


def ledger(run_id: str = "", limit: int = 12) -> tuple:
    """run 账本（只读）：不传 run_id 给列表，传了给这一 run 的逐 attempt 明细。

    [2026-10-11 新增] 与 CLI 的 `/goal ledger` 同源。这里刻意把
    `verified_budget_claim` 的原话带出去：拿不到厂商真 usage（mock/unknown）时
    调用方**不许**显示"预算闸已验证" —— 那是这次事故里最贵的一句假话。
    """
    try:
        from ..goal_mode import ledger as L
    except Exception as e:                                   # noqa: BLE001
        return {"error": "%s: %s" % (type(e).__name__, e)}, 500
    rid = str(run_id or "").strip()
    # [2026-10-13 修·审计发现] 原来是裸 `int(limit or 12)`：GET
    # `/v1/mode/ledger?limit=abc` 抛 ValueError，handler 没有兜底 -> 连接被关，
    # 客户端只看到 "Remote end closed"。用 routes_admin 的宽松取整数（同仓既有口径）。
    try:
        from .routes_admin import _as_int as _qint
        _lim = _qint(limit, 12) or 12
    except Exception:                                            # noqa: BLE001
        _lim = 12
    if not rid:
        runs = []
        for d in L.list_runs(int(_lim)):
            _rid = d.get("run_id", "")
            s = L.run_summary(_rid)
            runs.append({
                "run_id": _rid,
                "goal_id": d.get("goal_id", ""),
                "goal": (d.get("manifest") or {}).get("goal", ""),
                "started": (d.get("start") or {}).get("at_str", ""),
                "resumed": bool((d.get("manifest") or {}).get("resumed")),
                "ended": bool((d.get("end") or {}).get("at")),
                "end_state": (d.get("end") or {}).get("state", ""),
                "reason": (d.get("end") or {}).get("reason", ""),
                "attempts": s.get("attempts", 0),
                "retries": s.get("retries", 0),
                "usage_sources": s.get("usage_sources") or {},
                "tokens_recorded": s.get("tokens_recorded", 0),
                "gates": len(s.get("gates") or []),
                "reroutes": len(s.get("reroutes") or []),
                "verified_budget_claim": L.verified_budget_claim(_rid),
            })
        return {"runs": runs, "count": len(runs)}, 200
    doc = L.load_run(rid)
    if not doc:
        return {"error": _ti18n("mode.err.run_not_found", run=rid)}, 404
    s = L.run_summary(rid)
    return {
        "run": doc,
        "summary": s,
        "attempts": [a for a in L.load_steps(rid) if a.get("kind") == "attempt"],
        "gates": s.get("gates") or [],
        "reroutes": s.get("reroutes") or [],
        "verified_budget_claim": L.verified_budget_claim(rid),
    }, 200


def timeline(limit: str = "40") -> dict:
    """目标时间线（只读、不写盘）：`GET /v1/mode/timeline[?limit=]`。

    [2026-10-20 新增] 与终端 `/goal timeline` 同源：把 `goal_state.history` 与
    `selfdrive.rounds` 合成一行一条（开始/续跑/每轮/驳回/预算/中断/达成…）。
    只做如实合并（不猜跨天顺序），坏记录跳过并计数。
    """
    try:
        from ..goal_mode import timeline as _tl
    except Exception as e:                                   # noqa: BLE001
        return {"ok": False, "reason": "%s: %s" % (type(e).__name__, e)}
    try:
        from .routes_admin import _as_int as _qint
        n = _qint(limit, 40) or 40
    except Exception:                                        # noqa: BLE001
        n = 40
    return _tl.build(limit=n)


def evidence(run_id: str = "") -> dict:
    """取证包清单（只读、**不写盘**）：`GET /v1/mode/evidence[?run_id=]`。

    [2026-10-18 新增] 把一次运行的可核对材料（ledger、runlog 哈希链、goal_state 片段、
    校验结论、每个文件的 sha256）一次性给出来。要落盘交付请用 CLI `/goal export`
    （GET 不该有副作用，所以接口只返回清单）。
    """
    try:
        from ..goal_mode import bundle as B
    except Exception as e:                                   # noqa: BLE001
        return {"ok": False, "reason": "%s: %s" % (type(e).__name__, e)}
    info = B.build(str(run_id or "").strip())
    # 包内的绝对路径对调用方没用（还是本机路径），去掉减少泄露面
    for f in info.get("files") or []:
        f.pop("src", None)
    return info


def verify_runlog(run_id: str = "", limit: str = "20", anchor: str = "") -> dict:
    """校验 runlog 哈希链（只读）：`GET /v1/mode/verify[?run_id=…]`。

    [2026-10-18 新增] runlog 从 §102 起由自续写入（逐轮明细 + 哈希链 + manifest 的
    整文件 sha256），但**只有 API、人没法用**。这个函数给它一个"一键校验"入口：
      · 不传 run_id：校验最近 N 份，返回每份 ok/原因；
      · 传 run_id：只校验对应的那一份（按 manifest 里的 run_id，兼容按文件名片段匹配）。
    校验口径与 `runlog.verify()` 完全一致：重算每行哈希链 + 对齐 manifest 的整文件 sha256
    与链尾。**改过任何一行都会 False**（这正是它存在的意义）。
    """
    try:
        from ..goal_mode import runlog as RL
    except Exception as e:                                   # noqa: BLE001
        return {"error": "%s: %s" % (type(e).__name__, e), "count": 0, "all_ok": False}
    rid = str(run_id or "").strip()
    try:
        from .routes_admin import _as_int as _qint
        _lim = _qint(limit, 20) or 20
    except Exception:                                        # noqa: BLE001
        _lim = 20
    items = []
    for m in RL.list_runs(limit=max(1, min(200, _lim))):
        mp = str(m.get("manifest_path") or "")
        if not mp:
            continue
        jp = mp[:-len(".manifest.json")] + ".jsonl"
        _mid = str(m.get("run_id") or "")
        if rid and rid not in (_mid, os.path.basename(jp)) \
                and not os.path.basename(jp).startswith(rid):
            continue
        v = RL.verify(jp)
        items.append({
            "run_id": _mid, "goal_id": str(m.get("goal_id") or ""),
            "started": str(m.get("started") or ""),
            "state": str(m.get("state") or ""), "status": str(m.get("status") or ""),
            "records": int(v.get("records") or 0),
            "tokens_total": int(m.get("tokens_total") or 0),
            "ok": bool(v.get("ok")), "reason": str(v.get("reason") or ""),
            "path": jp,
        })
    # [2026-10-20 新增] 账本哈希链：链是否完整 + 已封 run 的文件至今是否未变。
    # 与 runlog 校验放在同一个"一键核对"入口里，用户不必记两个接口。
    _chain = {"ok": None, "reason": ""}
    try:
        from ..goal_mode import ledger as _L
        _chain = _L.verify_chain()
    except Exception as e:                                   # noqa: BLE001
        _chain = {"ok": False, "reason": "%s: %s" % (type(e).__name__, e)}
    # [2026-10-20 新增] 外发凭据核对：`?anchor=xly1:<笔数>:<链尾16>:<sha16>:<epoch>`。
    # 这是"把锚点拷到别处"之后真正能闭合边界的用法：本地重造的链对不上这段文本。
    _anchor_check = None
    if str(anchor or "").strip():
        try:
            from ..goal_mode import ledger as _L0
            _anchor_check = _L0.verify_against_anchor(str(anchor).strip())
        except Exception as e:                               # noqa: BLE001
            _anchor_check = {"ok": False, "reason": "%s: %s" % (type(e).__name__, e)}
    return {"count": len(items),
            "all_ok": all(x["ok"] for x in items) if items else True,
            "filter": rid,
            "runs": items,
            "ledger_chain": _chain,
            "anchor_check": _anchor_check,
            "hint": _ti18n("mode.hint.verify")}
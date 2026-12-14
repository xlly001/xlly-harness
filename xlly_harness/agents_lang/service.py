# -*- coding: utf-8 -*-
r"""agent's lang 的**服务端处理**：别人把消息发到我这台，我怎么回。

    hello / ping   -> 立刻回一个 hello/status 信封（我是谁、在跑什么）
    status         -> 回状态（模型、平台、当前架构、有没有在跑任务）
    notify         -> 收下（落盘到收件箱），回一个 reply 确认；**不打扰当前对话**
    task           -> **委托干活**：在本机跑一轮 agent（一个独立会话），
                      把结果用 reply 回过去；超过 AGENTS_LANG_TASK_MAX_SECONDS
                      就先回"已接手，还在跑"，跑完的结果照样落收件箱

安全口径（fail-closed）：
  · 没配群口令 -> 一律拒收（`protocol.verify` 已保证）；
  · 只有 `AGENTS_LANG_ALLOW_TASKS=1`（默认 1）才允许别人让你干活；
  · 委托正文里**不做任何特权提升**：它就是一段普通用户输入，走正常的一轮 agent，
    审批/权限门那道闸照旧（跟人自己敲进去没有区别）。
"""
from __future__ import annotations

import io
import contextlib
import threading
import time

from . import protocol as P
from . import registry as R


def _cfg(name, default=None):
    try:
        from .. import config as _c
        return getattr(_c, name, default)
    except Exception:                                            # noqa: BLE001
        return default


def enabled() -> bool:
    return bool(_cfg("AGENTS_LANG_ENABLED", True))


def status_payload() -> dict:
    """我这一台的状态（给 /agents、hello、status 共用）。"""
    out = {"name": R.self_name(), "proto": P.PROTO, "enabled": enabled(),
           "platform": "", "model": "", "arch": "", "peers": len(R.list_peers()),
           "device_id": "", "busy": _BUSY.get("task", "")}
    try:
        from . import identity as _I
        out["device_id"] = _I.device_id()
    except Exception:                                            # noqa: BLE001
        pass
    try:
        from ..platforms import current_platform_name
        out["platform"] = str(current_platform_name() or "")
    except Exception:                                            # noqa: BLE001
        pass
    try:
        from .. import config as _c
        out["model"] = str(getattr(_c, "MODEL", "") or "")
    except Exception:                                            # noqa: BLE001
        pass
    try:
        from ..arch import current_name
        out["arch"] = str(current_name() or "")
    except Exception:                                            # noqa: BLE001
        pass
    return out


#: 正在跑的委托（名字 -> 任务描述）；只用于状态展示与去重提示
_BUSY = {}

# ── [v2 M1] 取消 / 运行登记 / 任务上下文 ────────────────────────
# 取消口径（设计稿 §5.1.4）：**合作式**——主发 kind=cancel，worker 把 task_id 记进
# 进程内取消集；运行中的默认执行器每步用 check_inbox 注入一条停止指令（R1 针脚
# 结论：hook 抛异常会被 agent/loop._emit 吞掉，注入才是可靠路径）。
# pull 模式没有"主来敲门"的通道，改由 check_inbox 按 CANCEL_POLL_INTERVAL 节流去问主。
_RUNNING = {}                                     # task_id -> 描述（在跑的活）
_CANCELS = set()                                  # task_id（被要求取消的活）
_CANCEL_LOCK = threading.Lock()
_TASK_CTX = threading.local()                     # 每任务线程的上下文（task_id/发起方/进度）
_CANCEL_MSG = ("（系统提示·取消）主人已要求取消本任务。请立刻停止手上的工作，"
               "用一两句话如实说明已做到哪一步，然后结束；不要再调用任何工具。")


def request_cancel(task_id: str, peer: dict = None) -> bool:
    """登记"这个任务要被取消"（内存集，重启即失效——如实口径）。

    [v2 M1] 给了 peer（主侧：活是推给这台跑的）就顺带把 cancel 通知出去；
    通知失败**不吞**——记进收件箱（"看起来取消了、其实对端还在跑"必须看得见），
    本地登记照旧（合作式取消本来就是尽力而为）。
    """
    tid = str(task_id or "")
    if not tid:
        return False
    with _CANCEL_LOCK:
        _CANCELS.add(tid)
    if peer:
        pname = str((peer or {}).get("name") or "")
        try:
            from . import transport as _T
            r = _T.cancel_task(peer, tid)
            if not r.get("ok"):
                R.push_inbox({"ts": R._now_str(), "kind": "cancel-failed",
                              "from": pname, "task_id": tid,
                              "text": "取消通知没送出去：%s" % r.get("error")})
        except Exception as e:                                   # noqa: BLE001
            R.push_inbox({"ts": R._now_str(), "kind": "cancel-failed",
                          "from": pname, "task_id": tid,
                          "text": "取消通知异常：%s: %s" % (type(e).__name__, e)})
    return True


def cancelled(task_id: str) -> bool:
    with _CANCEL_LOCK:
        return str(task_id or "") in _CANCELS


def _register_running(task_id: str, desc: str = "") -> None:
    tid = str(task_id or "")
    if not tid:
        return
    with _CANCEL_LOCK:
        _RUNNING[tid] = str(desc or "")[:80]


def _unregister_running(task_id: str) -> None:
    with _CANCEL_LOCK:
        _RUNNING.pop(str(task_id or ""), None)


def _cancel_state(task_id: str) -> str:
    """cancel 的回执状态：running（在跑，下步停）/ too_late（已结束）/ unknown。"""
    tid = str(task_id or "")
    if not tid:
        return "unknown"
    with _CANCEL_LOCK:
        if tid in _RUNNING:
            return "running"
    if R.done_get(tid):
        return "too_late"
    return "unknown"


def _cancel_inbox(ctx: dict) -> list:
    """默认执行器的 check_inbox：该停就返回停止指令；否则空表（零开销路径）。"""
    tid = str((ctx or {}).get("task_id") or "")
    if not tid:
        return []
    if ctx.get("master"):
        return [_CANCEL_MSG] if _pull_cancel_check(ctx) else []
    return [_CANCEL_MSG] if cancelled(tid) else []


def _pull_cancel_check(ctx: dict) -> bool:
    """pull 模式：按 AGENTS_LANG_CANCEL_POLL_INTERVAL 节流去问主"还要不要干"。"""
    if ctx.get("_pull_cancelled"):
        return True
    try:
        iv = max(1, int(_cfg("AGENTS_LANG_CANCEL_POLL_INTERVAL", 15) or 15))
    except (TypeError, ValueError):
        iv = 15
    now = time.time()
    try:
        if now - float(ctx.get("_pull_last") or 0) < iv:
            return False
    except (TypeError, ValueError):
        pass
    ctx["_pull_last"] = now
    try:
        from . import transport as _T
        r = _T.poll_cancel(ctx["master"], str(ctx.get("task_id") or ""), timeout=5)
        if r.get("ok") and r.get("cancel"):
            ctx["_pull_cancelled"] = True
            return True
    except Exception:                                            # noqa: BLE001
        pass
    return False


def _progress_hook(ctx: dict):
    """进度钩子：按 want_progress 秒节流，把步进事件回发给任务发起方。"""
    try:
        iv = max(0.0, float(ctx.get("want_progress") or 0))
    except (TypeError, ValueError):
        iv = 0.0
    last = [time.time()]

    def _hook(event_type, data):
        if event_type not in ("step", "tool_call"):
            return
        now = time.time()
        if iv > 0 and now - last[0] < iv:
            return
        last[0] = now
        _progress_send(ctx, event_type, dict(data or {}))
    return _hook


def _progress_send(ctx: dict, event_type: str, data: dict) -> None:
    """best-effort 发一条进度：失败即止、不重试、绝不影响任务本体。"""
    try:
        tid = str((ctx or {}).get("task_id") or "")
        if not tid:
            return
        if event_type == "step":
            text = "已经跑到第 %s 步" % (data.get("n", "?"))
        else:
            text = "正在调用 %s" % str(data.get("name", "工具"))
        step = data.get("n")
        from . import transport as _T
        if ctx.get("master"):
            _T.post_progress(ctx["master"], tid, text, step=step, timeout=5)
            return
        sender = str(ctx.get("sender") or "")
        p = R.get(sender) if sender else {}
        if not (p and (p.get("host") or "")):
            return
        env = P.make("progress", text=text, sender=R.self_name(),
                     to=str(p.get("name") or ""), task_id=tid,
                     extra={"event": event_type, "step": step})
        _T.send(p, env, timeout=10)
    except Exception:                                            # noqa: BLE001
        pass


def _task_reply_text(env: dict, res: dict) -> str:
    """回信文本：默认纯文本；请求 `want_task_result` 时回 TaskResult JSON。

    兼容口径：
      · 老调用方不请求 -> 与以前逐字节一致，仍是纯文本；
      · 新 PeerWorker 请求 -> text 是 TaskResult，外层 reply 仍由 transport 签名，
        所以 evidence 在签名范围内，不依赖不签名的 extra。
    """
    text = str(res.get("text") or "")
    extra = (env or {}).get("extra")
    if not isinstance(extra, dict) or not extra.get("want_task_result"):
        return text[:8000]
    try:
        from ..protocol import contract as _C
        status = str(res.get("status") or "done")
        ok = status == "done"
        ev = []
        if ok:
            ev = [{"kind": "task", "cmd": "agents_lang.task",
                   "out": text[:500], "status": status,
                   "seconds": res.get("seconds")}]
        # T1 跨设备 trace：请求方在 extra.trace 带了编排级 trace_id 时回传同一个，
        # 让主端能把对端事件挂回同一条链；没带才用本机 turn trace。
        _trace = str((extra or {}).get("trace") or "")
        r = _C.make_result(
            ok, text, ev,
            error="" if ok else text[:500],
            worker=R.self_name(),
            trace_id=_trace or str(res.get("trace_id") or ""),
            caveats=[] if ok else ["status=%s" % status],
        )
        return _C.encode(r)
    except Exception as e:                                       # noqa: BLE001
        # 契约组装失败不能把回信也弄丢：退回纯文本，并让状态字段如实保留。
        R.push_inbox({"ts": R._now_str(), "kind": "task-result-pack-error",
                      "task_id": str((env or {}).get("id") or ""),
                      "text": "%s: %s" % (type(e).__name__, e)})
        return text[:8000]


def _send_back(sender: str, task_id: str, env: dict, res: dict) -> None:
    """[v2 M1·治 G3] 异步结果主动回传：push 模式跑完，一次机会把结果送回主。

    失败即止（不重试风暴），成功与否都如实记收件箱。**调用前 done 存档必须已落盘**
    （先落盘后发货：宁可重发，也不谎报）。
    """
    try:
        p = R.get(sender) if sender else {}
        if not p or R.is_self(p) or not (p.get("host") or ""):
            return
        from . import transport as _T
        extra = {"task_status": res.get("status"), "seconds": res.get("seconds"),
                 "cached": False}
        if res.get("usage"):
            extra["usage"] = res["usage"]
        out = P.make("reply", text=_task_reply_text(env, res),
                     sender=R.self_name(), to=str(p.get("name") or ""),
                     reply_to=str((env or {}).get("id") or ""),
                     task_id=task_id, extra=extra)
        try:
            tmo = min(30, int(_cfg("AGENTS_LANG_TIMEOUT", 60) or 60))
        except (TypeError, ValueError):
            tmo = 30
        r = _T.send(p, out, timeout=tmo)
        R.push_inbox({"ts": R._now_str(), "kind": "task-back",
                      "from": str(p.get("name") or ""), "task_id": task_id,
                      "text": "结果回传" + ("成功" if r.get("ok")
                                            else "失败：" + str(r.get("error"))[:300]),
                      "status": "ok" if r.get("ok") else "error"})
    except Exception as e:                                       # noqa: BLE001
        try:
            R.push_inbox({"ts": R._now_str(), "kind": "task-back", "task_id": task_id,
                          "text": "结果回传异常：%s: %s" % (type(e).__name__, e),
                          "status": "error"})
        except Exception:                                        # noqa: BLE001
            pass


def _call_runner(run, text: str, peer: str, cap: dict = None) -> str:
    """调执行器，兼容 1 参（老写法/测试桩）与 2 参（要按设备分会话）。

    [2026-10-17 v2 M3] 传 `cap`（dict）时，顺带把**本次真正用到的 trace id**
    记进 `cap["tid"]`：原因是 `agent/loop.run_agent` 每轮自己 `start_trace`（名字=
    任务文本）、跑完 `end_trace` 清掉线程本地 —— 服务层事后读不到，只能在本线程
    的调用窗口内包一层 start_trace 把它截下来（只认本线程，不碰别的线程）。
    执行器不是 run_agent（测试桩/外接 runner）时截不到，trace_id 如实留空。
    """
    if cap is None:
        try:
            return run(text, peer)
        except TypeError:
            return run(text)
    from ..trace import recorder as _rec
    orig = getattr(_rec, "start_trace", None)
    me = threading.get_ident()

    def _start(name="turn"):
        t = orig(name)
        if threading.get_ident() == me:
            cap["tid"] = str(t or "")
        return t

    _rec.start_trace = _start
    try:
        try:
            return run(text, peer)
        except TypeError:
            return run(text)
    finally:
        if getattr(_rec, "start_trace", None) is _start:
            _rec.start_trace = orig


def _run_with_session(text: str, peer: str) -> str:
    """[每台设备独立会话] 远程来的活：带上**它自己**的历史跑一轮，跑完写回。

    主人口径：「云 agent 永久运行，所有 cli 独立运行」——
    所以云端不共用历史：phone 的上下文只属于 phone，usb 的只属于 usb，
    云本机 CLI 的会话完全不受影响（那是另一个进程 + 另一份数据文件）。

    [v2 M1] 任务上下文（`_run_task_async` / `run_pull_task` 起跑前挂线程本地）存在时：
    取消 -> check_inbox 注入停止指令；want_progress>0 -> 挂进度钩子。上下文不在时
    调用形状与 v1 **逐字节一致**（老测试桩/老调用不受影响）。
    """
    from ..agent.loop import run_agent
    history = R.load_session(peer) if peer else []
    buf = io.StringIO()
    ctx = getattr(_TASK_CTX, "ctx", None)
    if ctx:
        hook = _progress_hook(ctx) if int(ctx.get("want_progress") or 0) > 0 else None
        with contextlib.redirect_stdout(buf):
            res = run_agent(str(text), list(history), hook=hook, interactive=False,
                            check_inbox=lambda: _cancel_inbox(ctx))
    else:
        with contextlib.redirect_stdout(buf):
            res = run_agent(str(text), list(history), hook=None, interactive=False)
    if peer:
        try:
            hist = list(history)
            hist.append({"role": "user", "content": str(text)})
            hist.append({"role": "assistant", "content": str(res or "")})
            R.save_session(peer, hist)
        except Exception:                                        # noqa: BLE001
            pass
    return str(res or "")


def _default_runner(text: str, peer: str = "") -> str:
    """默认执行器：在本机跑一轮普通 agent（独立历史，非交互）。

    [为什么用 run_agent 而不是架构层] 委托来的活就是"一句话任务"，
    跟人在 CLI 里敲一句是同一件事；走主循环能自动享受工具/审批/记忆的全部既有行为。
    """
    return _run_with_session(str(text), str(peer or ""))


def _usage_snapshot() -> dict:
    """本进程**真实用量**快照（arch 层同一套账；拿不到就零值）。"""
    try:
        from ..arch.base import token_snapshot
        return token_snapshot()
    except Exception:                                            # noqa: BLE001
        return {"prompt": 0, "completion": 0, "total": 0, "calls": 0}


def _usage_delta(before: dict) -> dict:
    """[v2 M4] 委托方要用量时回填的真实差值。

    口径如实：这是 **process 级** token 账的前后差 —— 本机同时有别的活在跑时
    差值会偏大（与 arch 层"并行按整段聚合"同一性质）。账没动（测试桩/没走厂商）
    就不带字段 —— 拿不到=null，不编数。
    """
    try:
        from ..arch.base import token_delta
        d = token_delta(before)
    except Exception:                                            # noqa: BLE001
        return {}
    out = {"prompt": d.get("prompt"), "completion": d.get("completion"),
           "total": d.get("total"), "calls": d.get("calls"), "source": "provider"}
    return out if out.get("total") else {}


def _run_task_async(env: dict, runner, timeout: float, out: dict):
    """在一个线程里跑委托，超时先回；结果落收件箱 + **主动回传 + 幂等存档**（v2 M1）。"""
    sender = str(env.get("from") or "?")
    tid = str(env.get("task_id") or env.get("id") or "")
    extra = env.get("extra") or {}
    try:
        wp = int(extra.get("want_progress") or 0)
    except (TypeError, ValueError):
        wp = 0
    # [v2 M4] 委托方显式请求用量（arch 的 peer_runner 会带）：跑完把真实差值回填。
    want_usage = bool(extra.get("want_usage"))
    _BUSY["task"] = "%s: %s" % (sender, str(env.get("text") or "")[:60])
    _register_running(tid, _BUSY["task"])
    _TASK_CTX.ctx = {"task_id": tid, "sender": sender, "want_progress": wp,
                     "master": None, "_pull_last": 0.0, "_pull_cancelled": False}
    _tcap = {"tid": ""}          # [v2 M3] 本次真正用到的 trace id（拿不到留空）
    t0 = time.time()
    _before_use = _usage_snapshot() if want_usage else None
    try:
        text = _call_runner(runner, str(env.get("text") or ""), sender, _tcap)
        res = {"status": "done", "text": str(text or ""), "seconds": round(time.time() - t0, 2)}
    except Exception as e:                                       # noqa: BLE001
        res = {"status": "error", "text": "%s: %s" % (type(e).__name__, e),
               "seconds": round(time.time() - t0, 2)}
    finally:
        _BUSY["task"] = ""
        _TASK_CTX.ctx = None
    if want_usage and _before_use is not None:
        _use = _usage_delta(_before_use)
        if _use:
            res["usage"] = _use
    res["trace_id"] = _tcap["tid"]
    # [v2 M1] 取消过 -> 终态记 cancelled（合作式停下也要如实标注，别冒充 done）
    if tid and cancelled(tid):
        res["status"] = "cancelled"
    # [v2 M1] 先落盘后发货：幂等存档写成功（或没有 task id）才回传
    stored = True
    if tid:
        stored = R.done_put(tid, {"status": res.get("status"),
                                  "text": str(res.get("text") or "")[:16000],
                                  "seconds": res.get("seconds"),
                                  "attempts": 1, "from": sender,
                                  # [v2 M4] 用量随存档一起留（缓存回信也如实带）
                                  "usage": res.get("usage"),
                                  # [v2 M3] 轨迹挂钩：本机 trace + 主的 trace（没带就是空）
                                  "trace_id": _tcap["tid"],
                                  "remote_trace": str(extra.get("trace") or "")})
    out.update(res)
    R.push_inbox({"ts": R._now_str(), "kind": "task-result", "from": sender,
                  "task_id": env.get("id"), "text": res.get("text", "")[:4000],
                  "status": res.get("status")})
    if stored:
        _send_back(sender, tid, env, res)
    _unregister_running(tid)


def handle_message(env: dict, runner=None) -> dict:
    """处理一条**已经验签通过**的消息，返回要回给对端的信封（dict）。

    调用方（HTTP 路由）负责：解析、验签、enabled 检查；本函数负责业务。
    """
    kind = str(env.get("kind") or "").lower()
    sender = str(env.get("from") or "?")
    me = R.self_name()

    if kind in ("hello", "ping"):
        return P.make("reply", text="", sender=me, to=sender, reply_to=env.get("id", ""),
                      extra={"status": status_payload(), "pong": True})

    if kind == "status":
        extra = {"status": status_payload()}
        # [2026-10-17 v2 M2] 回信带能力清单（对端 peer_caps/路由靠它）。
        # 组装失败如实报 caps_error，不拦回信——旧端没这个字段也完全无感。
        try:
            from . import caps as _caps
            extra["caps"] = _caps.build()
        except Exception as e:                                   # noqa: BLE001
            extra["caps_error"] = "%s: %s" % (type(e).__name__, e)
        return P.make("reply", text=_status_text(), sender=me, to=sender,
                      reply_to=env.get("id", ""), extra=extra)

    if kind == "notify":
        R.push_inbox({"ts": R._now_str(), "kind": "notify", "from": sender,
                      "text": str(env.get("text") or "")[:4000]})
        return P.make("reply", text="收到（已记录到收件箱，不打扰当前对话）",
                      sender=me, to=sender, reply_to=env.get("id", ""))

    if kind == "task":
        return _hm_task(env, sender, me, runner)

    if kind == "progress":
        # [v2 M1] worker -> master 的长任务进度：落进 outbox 记录的进度环 + 收件箱
        tid = str(env.get("task_id") or "")
        extra = env.get("extra") or {}
        R.add_progress(tid, str(env.get("text") or ""),
                       str(extra.get("phase") or ""), extra.get("step"))
        R.push_inbox({"ts": R._now_str(), "kind": "progress", "from": sender,
                      "task_id": tid, "text": str(env.get("text") or "")[:500]})
        return P.make("reply", text="收到进度", sender=me, to=sender,
                      reply_to=env.get("id", ""), extra={"ack": True, "task_id": tid})

    if kind == "cancel":
        # [v2 M1] master -> worker 的合作式取消：记进内存集，运行中的活下一步停
        tid = str(env.get("task_id") or env.get("id") or "")
        state = _cancel_state(tid)
        if state != "too_late" and tid:
            request_cancel(tid)
        if state == "running":
            text = "已请求取消：任务会在下一步停下（步骤间的合作式取消）"
        elif state == "too_late":
            text = "这条任务已经结束了，取消无效（幂等：不改终态）"
        else:
            text = "没找到正在跑的同名任务；已记录取消（若它稍后开跑会立刻停）"
        return P.make("reply", sender=me, to=sender, reply_to=env.get("id", ""),
                      text=text, task_id=tid, extra={"cancel_state": state})

    if kind == "handoff":
        return _hm_handoff(env, sender, me)

    if kind == "reply":
        R.push_inbox({"ts": R._now_str(), "kind": "reply", "from": sender,
                      "reply_to": env.get("reply_to", ""),
                      "text": str(env.get("text") or "")[:4000]})
        return P.make("reply", text="收到你的回信", sender=me, to=sender,
                      reply_to=env.get("id", ""))

    return P.make("reply", text="", sender=me, to=sender, reply_to=env.get("id", ""),
                  extra={"status": {"error": "这个类型我不处理：%s" % kind}})


def _hm_task(env, sender, me, runner):
    """task：幂等缓存 -> 受控执行（超时转 accepted）-> 回信带用量。"""
    if not bool(_cfg("AGENTS_LANG_ALLOW_TASKS", True)):
        # [口径统一] task 的结果字段固定用 task_status（字符串），
        # 不跟 hello/status 那套 dict 型 status 混用（混用过一次，工具侧直接崩）
        return P.make("reply", sender=me, to=sender, reply_to=env.get("id", ""),
                      text="", extra={"task_status": "refused",
                                      "error": "本机关闭了跨设备委托"
                                               "（AGENTS_LANG_ALLOW_TASKS=0）"})
    # [v2 M1] 幂等：这条任务跑过就直接回缓存（cached=true），不重跑、不计 attempts
    tid = str(env.get("task_id") or env.get("id") or "")
    cached = R.done_get(tid) if tid else {}
    if cached:
        _cex = {"task_status": cached.get("status") or "done",
                "seconds": cached.get("seconds"), "cached": True}
        # [v2 M4] 存档里留过用量就带上（没有就不带 —— 老存档/老端无感）
        if isinstance(cached.get("usage"), dict) and cached["usage"]:
            _cex["usage"] = cached["usage"]
        return P.make("reply", text=_task_reply_text(env, cached),
                      sender=me, to=sender, reply_to=env.get("id", ""),
                      task_id=tid, extra=_cex)
    run = runner or _default_runner
    cap = float(_cfg("AGENTS_LANG_TASK_MAX_SECONDS", 120) or 120)
    box = {}
    th = threading.Thread(target=_run_task_async,
                          args=(env, run, cap, box), daemon=True)
    th.start()
    th.join(cap)
    if th.is_alive():
        R.push_inbox({"ts": R._now_str(), "kind": "task-accepted", "from": sender,
                      "task_id": env.get("id"),
                      "text": str(env.get("text") or "")[:1000]})
        return P.make("reply", sender=me, to=sender, reply_to=env.get("id", ""),
                      text="已接手，还在跑（超过 %ss 先回你；结果会落收件箱"
                           "并主动回传）" % int(cap),
                      extra={"accepted": True, "task_id": env.get("id"),
                             "task_status": "accepted"})
    if not box:
        # 线程异常退出且没留下结果：如实报 error，不把空 box 当 done。
        box = {"status": "error", "text": "任务线程异常（没有结果）",
               "seconds": 0}
    _tex = {"task_status": box.get("status"),
            "seconds": box.get("seconds")}
    # [v2 M4] 委托方要过用量（extra.want_usage）且账里有数 -> 实时回信如实带上
    if isinstance(box.get("usage"), dict) and box["usage"]:
        _tex["usage"] = box["usage"]
    return P.make("reply", text=_task_reply_text(env, box), sender=me, to=sender,
                  reply_to=env.get("id", ""), extra=_tex)


def _hm_handoff(env, sender, me):
    """handoff：硬校验 -> 存成独立分支（绝不碰原会话）-> 落收件箱并回执。"""
    # [2026-10-17 v2 M5] 会话接力（设计稿 §5.5.1）：包体在 extra.handoff。
    # 口径：默认收（AGENTS_LANG_ACCEPT_HANDOFF=true，理由=只影响 v2+ 新 kind，
    # 不改变任何既有端点行为）；收到就存成**独立分支**，绝不碰原会话 messages。
    # 硬校验不过直接拒（不截断、不"帮忙修好"），拒因如实写进回信。
    pkg = (env.get("extra") or {}).get("handoff") if isinstance(
        env.get("extra"), dict) else None
    if not bool(_cfg("AGENTS_LANG_ACCEPT_HANDOFF", True)):
        return P.make("reply", sender=me, to=sender, reply_to=env.get("id", ""),
                      text="", extra={"handoff_status": "refused",
                                      "error": "本机关闭了会话接力"
                                               "（AGENTS_LANG_ACCEPT_HANDOFF=0）"})
    from . import handoff as _hd
    okv, whyv = _hd.validate(pkg)
    if not okv:
        return P.make("reply", sender=me, to=sender, reply_to=env.get("id", ""),
                      text="", extra={"handoff_status": "rejected", "error": whyv})
    try:
        keep = int(_cfg("AGENTS_LANG_HANDOFF_KEEP", 5) or 5)
    except (TypeError, ValueError):
        keep = 5
    kept = R.save_handoff(sender, pkg, keep=keep)
    if not kept:
        return P.make("reply", sender=me, to=sender, reply_to=env.get("id", ""),
                      text="", extra={"handoff_status": "error",
                                      "error": "接力包落盘失败（没存上，别当已存）"})
    R.push_inbox({"ts": R._now_str(), "kind": "handoff", "from": sender,
                  "text": "接力包 %s：%s" % (pkg.get("id"),
                                            str(pkg.get("summary") or "")[:300]),
                  "handoff_id": str(pkg.get("id") or "")})
    return P.make("reply", text="接力包已收下（存成独立分支；要接入当前会话用 "
                                "/agents resume %s）" % sender,
                  sender=me, to=sender, reply_to=env.get("id", ""),
                  extra={"handoff_status": "stored",
                         "id": str(pkg.get("id") or ""), "kept": kept})


def run_remote_task(text: str, runner=None) -> dict:
    """跑一件"从主那边领来的活"，返回 {"status","text","seconds"}。

    [pull 模式] 从机轮询取到任务后调它：跟收到 task 消息走的是同一套执行器
    （默认 = 在本机跑一轮普通 agent，照旧过审批/权限门）。
    """
    run = runner or _default_runner
    t0 = time.time()
    try:
        out = str(_call_runner(run, str(text or ""), "") or "")
        return {"status": "done", "text": out, "seconds": round(time.time() - t0, 2)}
    except Exception as e:                                       # noqa: BLE001
        return {"status": "error", "text": "%s: %s" % (type(e).__name__, e),
                "seconds": round(time.time() - t0, 2)}


def run_pull_task(text: str, master_peer: dict, task_id: str, runner=None) -> dict:
    """[v2 M1] pull 模式跑一件领来的活：带**取消轮询**（check_inbox）+ 幂等存档。

    与 run_remote_task 的差别：知道"谁派的活"（master），所以跑过程中能按
    `AGENTS_LANG_CANCEL_POLL_INTERVAL` 去问主"还要不要继续"；同一件活重复领到
    （主没收到回传）走 done 存档回缓存，不重跑。
    """
    run = runner or _default_runner
    tid = str(task_id or "")
    cached = R.done_get(tid) if tid else {}
    if cached:
        return {"status": cached.get("status") or "done",
                "text": str(cached.get("text") or ""), "seconds": 0, "cached": True}
    ctx = {"task_id": tid, "sender": "", "want_progress": 0,
           "master": master_peer, "_pull_last": 0.0, "_pull_cancelled": False}
    _register_running(tid, "pull 任务")
    _TASK_CTX.ctx = ctx
    _tcap = {"tid": ""}          # [v2 M3] 同 _call_runner 的捕获口径
    t0 = time.time()
    try:
        out = str(_call_runner(run, str(text or ""), "", _tcap) or "")
        res = {"status": "done", "text": out, "seconds": round(time.time() - t0, 2)}
    except Exception as e:                                       # noqa: BLE001
        res = {"status": "error", "text": "%s: %s" % (type(e).__name__, e),
               "seconds": round(time.time() - t0, 2)}
    finally:
        _TASK_CTX.ctx = None
        _unregister_running(tid)
    if tid and (cancelled(tid) or ctx.get("_pull_cancelled")):
        res["status"] = "cancelled"
    if tid:
        R.done_put(tid, {"status": res.get("status"),
                         "text": str(res.get("text") or "")[:16000],
                         "seconds": res.get("seconds"), "attempts": 1, "from": "pull",
                         "trace_id": _tcap["tid"]})
    return res


def role() -> str:
    return str(_cfg("AGENTS_LANG_ROLE", "master")).lower()


def is_master() -> bool:
    return role() != "worker"


def _status_text() -> str:
    s = status_payload()
    return ("我是 %s（%s）｜ 模型 %s ｜ 架构 %s ｜ 名册 %d 台 ｜ %s"
            % (s.get("name"), s.get("platform") or "?", s.get("model") or "?",
               s.get("arch") or "?", s.get("peers") or 0,
               ("正在跑：%s" % s["busy"]) if s.get("busy") else "空闲"))

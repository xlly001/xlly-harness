"""后台子 Agent 运行表 + 信箱：`spawn_agent` 派活后**不阻塞**调用方。

与 `tools/subagent.py` 的分工（不要混用）
---------------------------------------
- `spawn_subagent`：同步派活，结果直接回文本，调用方一路阻塞到子 Agent 结束。
  保持原样（§4 明确要求"普通 spawn_subagent 保持不变"）。
- 本模块 `spawn_agent`：**后台线程**跑 `agents.orchestrator.run_one`，立刻返回
  `sa-xxxx`；之后用 `agent_wait` 收、`agent_send` 插话、`agent_list` / `agent_result`
  查。运行表落盘在 `storage/subagent_registry.py`（§3），跨进程可读。

为什么不自己写一个迷你循环
------------------------
子 Agent 的工具面 / 系统提示 / 用量记账 / 递归深度护栏全在
`agents/orchestrator.run_one` 那一条链路里（`tools/subagent.py` 顶部注释记着
当年"另养一套迷你循环"踩过的坑）。本模块只负责**并发、登记、信箱、回收**；
**不修改 orchestrator 主体**，只调用它的公开函数。

信箱注入点（不改 orchestrator 的前提下能拿到的最早时机）
--------------------------------------------------
`run_one` 没有回调钩子，工具名单也不许我们扩展。所以读信箱发生在两处：
1. **spawn 起跑前**：把未读消息作为「补充说明」拼进任务描述 → 进它的首轮上下文；
2. **run_one 结束后**：再读一次，仍未读的内容附在结果尾部并登记已读。
代价（如实说明）：**本轮运行中发来的插话，要等它下一轮 / 结束才被读到**，
做不到"步与步之间立刻生效"。这一点写进结果里，不假装。

错误处理
--------
工具一律返回字符串、**不抛**（与 `@tool` 约定一致）。存储层 import 失败、
函数缺失、运行表写失败，都降级成一条能照着修的 `[错误]` 文本 ——
模块本身仍能正常 import，不会把 `tools` 包整体拖垮。
"""
import threading
import time

from .registry import tool
from ..state import STATE


# ── 进程内运行表（活动线程 / 事件 / 内存快照）──────────────────
#
# 落盘登记表负责"给别人看"，这里只管"本进程怎么等"。线程对象与 Event
# 不能序列化，所以两份状态并存，key 都是 sa-xxxx。
_LOCK = threading.RLock()
_THREADS = {}      # sid -> Thread
_DONE = {}         # sid -> threading.Event
_MEM = {}          # sid -> {"state","output","error","started","ended"}

#: 执行器覆盖点：**只给自测 / 端到端脚本**换桩用（`set_runner(fn)`），
#: 生产永远走 orchestrator.run_one。挪成一个模块级开关而不是给工具加参数，
#: 是为了不给模型留一个"能指定执行器"的洞。
_RUNNER = {}

DEFAULT_WAIT = 180.0
MIN_WAIT = 1.0
MAX_WAIT = 3600.0
_TERMINAL = ("done", "failed", "cancelled")


# ── 存储层延迟接入（与 tools/team_tools.py 同口径）──────────────

def _reg():
    """取 storage/subagent_registry.py。失败返回 (None, 错误文本)。"""
    try:
        from ..storage import subagent_registry as reg
        return reg, ""
    except ImportError as e:
        return None, ("子 Agent 运行表 storage/subagent_registry.py 不可用"
                      "（%s: %s）。检查该文件是否存在、是否与 docs/ai/TEAM.md §3 同契约。"
                      % (type(e).__name__, e))
    except Exception as e:                                       # noqa: BLE001
        return None, ("子 Agent 运行表 storage/subagent_registry.py 加载异常"
                      "（%s: %s）。" % (type(e).__name__, e))


def _call(fn_name, **kw):
    """调用 registry 函数。返回 (结果, 错误文本)。永不抛。"""
    reg, err = _reg()
    if reg is None:
        return None, err
    fn = getattr(reg, fn_name, None)
    if not callable(fn):
        return None, ("子 Agent 运行表缺少 %s()：storage/subagent_registry.py 与 "
                      "docs/ai/TEAM.md §3 契约不一致。" % fn_name)
    try:
        res = fn(**kw)
    except Exception as e:                                       # noqa: BLE001
        return None, "运行表 %s() 执行异常（%s: %s）" % (
            fn_name, type(e).__name__, e)
    return res, ""


def _err(res, fallback="操作失败"):
    if isinstance(res, dict) and res.get("error"):
        return str(res["error"])
    return fallback


def _rec(res):
    """从 registry 的返回里捞出单条记录（不同实现可能包一层 agent/subagent）。"""
    if not isinstance(res, dict):
        return {}
    if res.get("error"):
        return {}
    for key in ("agent", "subagent", "record"):
        v = res.get(key)
        if isinstance(v, dict) and v.get("id"):
            return v
    if res.get("id"):
        return res
    return {}


def _items(res):
    """从 registry 的返回里捞出记录列表。"""
    if not isinstance(res, dict):
        return []
    for key in ("agents", "subagents", "items", "tasks"):
        v = res.get(key)
        if isinstance(v, list):
            return [x for x in v if isinstance(x, dict)]
    return []


def _brief(s, n=1000):
    """输出摘要：头部 n 字符 + 截断标注。"""
    t = "" if s is None else str(s)
    if len(t) <= n:
        return t
    return t[:n] + "…（截断，共 %d 字符；完整内容用 agent_result）" % len(t)


def _head(s, n=800):
    t = " ".join(str(s or "").split())
    return t[:n] + ("…" if len(t) > n else "")


def _as_list(v):
    """把 JSON 参数收敛成非空字符串列表：接受 list，也接受逗号分隔字符串。"""
    if v is None:
        return []
    if isinstance(v, (list, tuple, set)):
        raw = [str(x) for x in v]
    else:
        raw = [x for x in str(v).replace("，", ",").split(",")]
    out = []
    for x in raw:
        s = str(x or "").strip()
        if s and s not in out:
            out.append(s)
    return out


def _clamp_timeout(v, default=DEFAULT_WAIT):
    if v is None or str(v).strip() == "":
        return default
    try:
        t = float(v)
    except (TypeError, ValueError):
        return default
    if t <= 0:
        return default
    return max(MIN_WAIT, min(MAX_WAIT, t))


# ── 信箱 ─────────────────────────────────────────────────────────

def _inbox_items(res):
    if not isinstance(res, dict):
        return []
    for key in ("inbox", "messages", "items"):
        v = res.get(key)
        if isinstance(v, list):
            return [m for m in v if isinstance(m, dict)]
    return []


def _drain_inbox(sid, mark=True):
    """读出未读信箱并标为已读。返回拼接文本（可能为空串）。"""
    res, _e = _call("inbox", sid=sid, unread_only=True)
    texts, ids = [], []
    for m in _inbox_items(res):
        text = str(m.get("text") or "").strip()
        if not text:
            continue
        texts.append("[%s] %s" % (m.get("from") or "lead", text))
        if m.get("id") is not None:
            ids.append(m.get("id"))
    if mark and ids:
        _call("mark_read", sid=sid, ids=ids)
    return "\n".join(texts)


# ── 终态登记 ─────────────────────────────────────────────────────

def _finish(sid, state, output="", error=""):
    """写终态：先记内存（本进程权威），再落存储层。返回告警文本（可能空）。"""
    with _LOCK:
        snap = _MEM.setdefault(sid, {})
        snap.update({"state": state, "output": output or "",
                     "error": error or "", "ended": time.time()})
    res, err = _call("finish", sid=sid, state=state, output=output or "",
                     error=error or "")
    if res is not None and isinstance(res, dict) and res.get("error"):
        return "（运行表写入失败：%s）" % _err(res)
    if err:
        return "（运行表写入失败：%s）" % err
    return ""


def _load_runner():
    """取执行器。缺省就是 orchestrator.run_one（全项目唯一子 Agent 链路）。"""
    override = _RUNNER.get("fn")
    if override is not None:
        return override
    from ..agents.orchestrator import run_one
    return run_one


def _heartbeat_loop(sid, stop):
    """[2026-11-03 P2a] 租约心跳：每 TTL/3 秒刷一次 lease_ts，直到 stop。

    作用：父进程还活着时，reap_stale 的「租约过期」判据永远不会误杀；
    父进程一死，心跳停止，另一个进程（或下次 list）就能在 TTL 内把这条
    running 记录回收成 failed。
    """
    try:
        ttl = 120.0
        try:
            from .. import config as _c
            ttl = float(getattr(_c, "SUBAGENT_LEASE_TTL", 0) or 120.0)
        except Exception:                                    # noqa: BLE001
            pass
        interval = max(5.0, ttl / 3.0)
        while not stop.wait(interval):
            _call("heartbeat", sid=sid)
    except Exception:                                        # noqa: BLE001
        pass


def _run_bg(sid, spec, progress):
    """后台线程主体：跑执行器，收信箱尾巴，落终态。异常一律收敛成 failed。"""
    state, output, error = "done", "", ""
    stop = threading.Event()
    _hb = threading.Thread(target=_heartbeat_loop, args=(sid, stop),
                           daemon=True, name="subagent-heartbeat")
    _hb.start()
    try:
        runner = _load_runner()
        try:
            _tid, out = runner(spec, progress=progress)
        except Exception as e:                                   # noqa: BLE001
            state = "failed"
            error = "%s: %s" % (type(e).__name__, e)
        else:
            output = "" if out is None else str(out)
            if output.lstrip().startswith(("[失败]", "[异常]", "[超时]")):
                state, error = "failed", _head(output, 2000)
    except BaseException as e:                                   # noqa: BLE001
        # 连 orchestrator 都 import 不了：如实记失败，别让线程静默死掉。
        state = "failed"
        error = "启动失败 %s: %s" % (type(e).__name__, e)
    finally:
        stop.set()
        if state != "failed":
            # 结束后再读一次信箱：本轮没读到的补充说明并进结果，不让它无声消失。
            try:
                tail = _drain_inbox(sid)
            except Exception:                                    # noqa: BLE001
                tail = ""
            if tail:
                output = (output or "") + "\n\n【结束后读到的信箱】\n" + tail
        warn = _finish(sid, state, output, error)
        if warn:
            with _LOCK:
                snap = _MEM.get(sid) or {}
                if state == "failed":
                    snap["error"] = (snap.get("error") or "") + warn
                else:
                    snap["output"] = (snap.get("output") or "") + warn
        ev = _DONE.get(sid)
        if ev is not None:
            ev.set()


# ── 状态查询（本进程优先，落盘兜底）─────────────────────────────

def _state_of(sid):
    """返回 (state, output, error)。查不到返回 ("", "", "")。"""
    th = _THREADS.get(sid)
    if th is not None and th.is_alive():
        return "running", "", ""
    snap = _MEM.get(sid)
    if snap:
        return (snap.get("state") or "running"), snap.get("output") or "", \
            snap.get("error") or ""
    rec = _rec(_call("get", sid=sid)[0])
    if rec:
        return (str(rec.get("state") or "running"), rec.get("output") or "",
                rec.get("error") or "")
    return "", "", ""


def _name_of(sid):
    rec = _rec(_call("get", sid=sid)[0])
    return str(rec.get("name") or "")


def _wait_event(sid, timeout):
    """等本进程那个线程结束（最多 timeout 秒）。返回是否已结束。"""
    ev = _DONE.get(sid)
    if ev is None:
        return True
    return bool(ev.wait(max(0.0, float(timeout))))


def _wait_all_mem(ids, timeout):
    """等多个：**全部结束**或超时才返回（§4 是「收齐」，不是收到第一个就走）。"""
    deadline = time.monotonic() + max(0.0, float(timeout))
    for sid in ids:
        left = deadline - time.monotonic()
        if left <= 0:
            return
        _wait_event(sid, left)


def _wait_poll(ids, timeout):
    """没有本进程 Event（跨进程 / 重启后）时按落盘状态轮询。"""
    deadline = time.monotonic() + max(0.0, float(timeout))
    while True:
        if all(_state_of(s)[0] in _TERMINAL for s in ids):
            return
        if time.monotonic() >= deadline:
            return
        time.sleep(0.25)


def _one_line(sid):
    state, output, error = _state_of(sid)
    if not state:
        return "%s：查不到这个子 Agent（用 agent_list 看全部）" % sid
    if state == "running":
        return "%s（%s）：仍在运行" % (sid, _name_of(sid) or "?")
    if state == "failed":
        return "%s：失败 —— %s" % (sid, _brief(error or output, 600))
    tail = ""
    if error:
        tail = "\n  " + "\n  ".join(str(error).splitlines()[:6])
    return "%s：完成 —— %s%s" % (sid, _brief(output, 600), tail)


# ── 实现（工具与脚本/自测共用）──────────────────────────────────

def spawn_agent_impl(task, role="general", name="", task_id="", history=None):
    """真正干活的实现（工具与自测/脚本共用）。返回 {"id": ..., "state": ...} 或
    {"error": ...}。执行器由 `set_runner()` 决定，缺省 orchestrator.run_one。"""
    txt = str(task or "").strip()
    if not txt:
        return {"error": "task 不能为空"}
    if STATE.get("power_save"):
        return {"error": "[省电模式] 子 Agent 已禁用"}
    reg, err = _reg()
    if reg is None:
        return {"error": err}
    hist = history
    if hist is None:
        try:
            from ..agent.loop import current_history
            hist = list(current_history() or [])
        except Exception:                                        # noqa: BLE001
            hist = []
    try:
        res = reg.register(name=str(name or ""), role=str(role or "general"),
                           task=txt, task_id=str(task_id or ""),
                           thread=threading.current_thread().name)
    except Exception as e:                                       # noqa: BLE001
        return {"error": "登记子 Agent 失败（%s: %s）" % (type(e).__name__, e)}
    sid = str(_rec(res).get("id") or "")
    if not sid:
        return {"error": "登记子 Agent 失败：%s" % _err(res, "返回里没有 id")}
    # 起跑前先读一次信箱：上一轮留下的补充说明要进它的首轮上下文。
    prefix = _drain_inbox(sid)
    full = txt if not prefix else (
        txt + "\n\n【来自 Lead 的补充说明（信箱）】\n" + prefix)
    spec = {"id": sid, "role": str(role or "general"), "task": full}
    if hist:
        spec["history"] = hist
    ev = threading.Event()
    with _LOCK:
        _DONE[sid] = ev
        _MEM[sid] = {"state": "running", "output": "", "error": "",
                     "started": time.time(), "ended": 0}
    try:
        th = threading.Thread(target=_run_bg, args=(sid, spec, False),
                              name="teamagent-%s" % sid, daemon=True)
        th.start()
    except Exception as e:                                       # noqa: BLE001
        _finish(sid, "failed", "", "线程启动失败 %s: %s" % (type(e).__name__, e))
        ev.set()
        return {"error": "子 Agent 线程启动失败（%s: %s）" % (type(e).__name__, e)}
    with _LOCK:
        _THREADS[sid] = th
    return {"id": sid, "state": "running"}


def set_runner(fn=None):
    """换执行器（自测/端到端脚本用）。fn(spec, progress) -> (tid, text)；传 None 还原。"""
    with _LOCK:
        if fn is None:
            _RUNNER.pop("fn", None)
        else:
            _RUNNER["fn"] = fn
    return _RUNNER.get("fn")


# ── 工具（§4，名字固定）──────────────────────────────────────────

@tool("spawn_agent",
      "后台派一个子 Agent 做一件事，立刻返回 sa-xxxx（不阻塞本轮）。之后用 agent_wait "
      "收结果、agent_send 插话、agent_list 看运行表；task_id 可关联团队任务。",
      {"task": {"type": "string", "description": "交给子 Agent 的完整任务描述"},
       "role": {"type": "string",
                "description": "可选角色：general/researcher/coder/critic/"
                               "summarizer/planner，默认 general"},
       "name": {"type": "string", "description": "显示名，缺省 agent-<id后4位>"},
       "task_id": {"type": "string", "description": "关联的团队任务 id（可空）"}},
      ["task"])
def _spawn_agent(task, role="general", name="", task_id=""):
    out = spawn_agent_impl(task, role=role, name=name, task_id=task_id)
    if out.get("error"):
        return "[错误] " + str(out["error"])
    sid = out.get("id", "")
    shown = str(name or "") or ("agent-%s" % sid[-4:] if len(sid) >= 4 else sid)
    return ("已派出 %s（%s，role=%s，后台运行中）—— agent_wait 等待结果，"
            "agent_send 可追加说明，agent_list 看全部。"
            % (sid, shown, role or "general"))


@tool("agent_send",
      "给子 Agent 留言（写进它的信箱）。它在下一轮任务或结束时会读到；"
      "本次运行中才发出的话会一并写进结果尾注，不会丢。",
      {"agent_id": {"type": "string"},
       "text": {"type": "string", "description": "要追加的说明/纠正"},
       "sender": {"type": "string", "description": "发送者，缺省 lead"}},
      ["agent_id", "text"])
def _agent_send(agent_id, text, sender="lead"):
    sid = str(agent_id or "").strip()
    body = str(text or "").strip()
    if not sid:
        return "[错误] agent_id 不能为空"
    if not body:
        return "[错误] text 不能为空"
    res, err = _call("send", sid=sid, text=body, sender=str(sender or "lead"))
    if res is None:
        return "[错误] " + err
    if isinstance(res, dict) and res.get("error"):
        return "[错误] 留言失败：%s" % _err(res)
    return "已留言给 %s；它在下一轮任务或结束时会读到。" % sid


@tool("agent_wait",
      "阻塞等待子 Agent 结束（默认 180 秒）。可传 agent_id，或 agent_ids（逗号分隔，"
      "**全部**结束才返回）。超时如实回报哪些「仍在运行」，不假装完成。",
      {"agent_id": {"type": "string"},
       "agent_ids": {"type": "string", "description": "多个 id，逗号分隔"},
       "timeout": {"type": "number", "description": "最长等待秒数，默认 180"}},
      [])
def _agent_wait(agent_id="", agent_ids="", timeout=None):
    ids = []
    for x in ([agent_id] if str(agent_id or "").strip() else []) + \
            _as_list(agent_ids):
        s = str(x or "").strip()
        if s and s not in ids:
            ids.append(s)
    if not ids:
        return "[错误] 需要 agent_id 或 agent_ids"
    secs = _clamp_timeout(timeout)
    if any(s in _DONE for s in ids):
        _wait_all_mem(ids, secs)
    else:
        _wait_poll(ids, secs)
    lines, still = [], []
    for sid in ids:
        lines.append(_one_line(sid))
        if _state_of(sid)[0] == "running":
            still.append(sid)
    if still:
        head = ("超时（%.0fs）：%s 仍在运行，未完成。可稍后继续 agent_wait，"
                "或先干别的。" % (secs, ", ".join(still)))
    else:
        head = "等待结束（%d 个）：%s" % (len(ids), ", ".join(ids))
    return head + "\n" + "\n".join(lines)


@tool("agent_list",
      "列出子 Agent 运行表。state 可选 running/done/failed/cancelled；"
      "跨进程读落盘运行表。",
      {"state": {"type": "string"}}, [])
def _agent_list(state=""):
    st = str(state or "").strip() or None
    reg, err = _reg()
    if reg is None:
        return "[错误] " + err
    res, err2 = _call("list_agents", state=st)
    if res is None:
        return "[错误] " + (err2 or "读取运行表失败")
    items = _items(res)
    if not items:
        if isinstance(res, dict) and res.get("error"):
            return "[错误] " + _err(res)
        return "运行表为空" + ("（state=%s）" % st if st else "")
    lines = ["子 Agent 运行表（共 %d 个）" % len(items)]
    for a in items:
        sid = str(a.get("id") or "")
        cur = _state_of(sid)[0] or str(a.get("state") or "?")
        mark = {"running": ">", "done": "x", "failed": "!",
                "cancelled": "-"}.get(cur, "?")
        lines.append("  [%s] %s (%s, role=%s%s) %s" % (
            mark, sid, a.get("name") or "agent-", a.get("role") or "general",
            (", " + str(a["task_id"])) if a.get("task_id") else "",
            _head(a.get("task"), 60)))
    return "\n".join(lines)


@tool("agent_result",
      "读一个子 Agent 的完整输出。仍在运行会如实说明；失败会给出原因。",
      {"agent_id": {"type": "string"}}, ["agent_id"])
def _agent_result(agent_id):
    sid = str(agent_id or "").strip()
    if not sid:
        return "[错误] agent_id 不能为空"
    state, output, error = _state_of(sid)
    if not state:
        return "[错误] 查不到子 Agent：%s（agent_list 看全部）" % sid
    if state == "running":
        return "%s 仍在运行，还没有结果。用 agent_wait 等它结束。" % sid
    if state == "failed":
        return "%s 失败：\n%s%s" % (sid, error or "（无原因）",
                                   ("\n\n" + output) if output else "")
    return "%s 完成，输出：\n%s" % (sid, output or "（空）")

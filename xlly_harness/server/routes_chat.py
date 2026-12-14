"""Chat API：轮询拉事件。"""

# [2026-10-11 修] 这个作用域里用了 _qnote(_e, ...) 但没绑定它 ——
# except 真触发时就是 NameError（静态扫描抓到 29 处，全在这一类）。
try:
    from ..quiet import note as _qnote
except Exception:                                    # pragma: no cover
    def _qnote(*_a, **_k):
        return None

import io
import json
import os
import threading
import time
import contextlib
import traceback
from datetime import datetime
from ..storage import sessions
from ..state import STATE
from ..i18n import t as _ti18n
from . import turns


def _turns_finish(turn_id):
    """标记回合结束（`done_ts`）。**每条收尾路径都要调**。

    [2026-10-13 修·审计发现] `turns.finish()` 原来全仓零调用：`done_ts` 永远是
    None，于是 `/v1/turns/active` 把已结束的回合报成"运行中"、`switch_session_api`
    对已结束回合回 409（同一工作区 1 小时内切不了会话）、`steer` 恒回
    `{"ok": true}` 但消息进了死回合的 inbox 被静默丢弃。这里包一层是防"以后
    又多一条收尾路径忘了标"：拿不到 turns 也绝不让回合收尾本身失败。
    """
    try:
        turns.finish(turn_id)
    except Exception as _e:                                     # noqa: BLE001
        _qnote(_e, "server/routes_chat:_turns_finish")


class TurnBuffer:
    def __init__(self):
        self.events = []
        self.done = False
        self.lock = threading.Lock()

    def push(self, event, data):
        with self.lock:
            self.events.append({
                "event": event,
                "data": data,
                "ts": datetime.now().isoformat(),
            })
            # [2026-10-01 fix] 只有「服务端终局的 end」才算回合结束。
            # agent 内部也会发 end（agent/loop.py 的 _emit(hook, "end", ...)，
            # 不带 turn_id），那是 agent 层收尾，不是本回合终局。若在这里
            # 就置 done=True，前端轮询会立刻 resolve，而 routes_chat 随后的
            # final 事件还没 push —— 表现为「回复偶尔只剩半截/内容不显示」。
            if event == "end" and (data or {}).get("turn_id"):
                self.done = True

    def read_since(self, since=0):
        with self.lock:
            chunk = self.events[since:]
            return chunk, self.done, len(self.events)


# ── 回合并发准入（2026-11-03）────────────────────────────
# 每个回合起一个线程跑 agent；没有上限时，前端连点/多端并发会把线程数和
# 模型调用一起堆上去（内存、限流、账单同时遭殃）。这里做一层**有界排队**：
#   · 同时执行 ≤ MAX_CONCURRENT_TURNS（默认 4，env XLLY_MAX_CONCURRENT_TURNS）；
#   · 排队上限 = 并发数×4，超过直接拒绝（不再无限堆线程）；
#   · 单个回合等待上限 XLLY_TURN_QUEUE_TIMEOUT（默认 120s），超时按繁忙结束。
_TURN_SEM = None
_TURN_WAIT = 0
_TURN_LOCK = threading.Lock()


def _max_turns():
    try:
        env = os.environ.get("XLLY_MAX_CONCURRENT_TURNS")
        if env:
            return max(1, int(env))
    except (TypeError, ValueError):
        pass
    try:
        from .. import config
        return max(1, int(getattr(config, "MAX_CONCURRENT_TURNS", 4) or 4))
    except (TypeError, ValueError):
        return 4


def _queue_limit():
    return max(1, _max_turns() * 4)


def _queue_timeout():
    try:
        env = os.environ.get("XLLY_TURN_QUEUE_TIMEOUT")
        if env:
            return max(1.0, float(env))
    except (TypeError, ValueError):
        pass
    return 120.0


def _slot():
    global _TURN_SEM
    with _TURN_LOCK:
        if _TURN_SEM is None:
            _TURN_SEM = threading.BoundedSemaphore(_max_turns())
        return _TURN_SEM


def _acquire_slot(turn):
    """争取执行槽位。返回 'started' / 'timeout' / 'full'。"""
    global _TURN_WAIT
    sem = _slot()
    if sem.acquire(blocking=False):
        return "started"
    with _TURN_LOCK:
        if _TURN_WAIT >= _queue_limit():
            return "full"
        _TURN_WAIT += 1
    try:
        turn.buffer.push("queue", {
            "turn_id": str(getattr(turn, "id", "")),
            "message": _ti18n("chat.busy.queued"),
        })
    except Exception as _e:                                  # noqa: BLE001
        _qnote(_e, "server/routes_chat:queue-push")
    ok = sem.acquire(timeout=_queue_timeout())
    with _TURN_LOCK:
        _TURN_WAIT -= 1
    return "started" if ok else "timeout"


def _release_slot():
    try:
        _slot().release()
    except Exception as _e:                                  # noqa: BLE001
        _qnote(_e, "server/routes_chat:release-slot")


def _reset_slots():          # 测试用：重建信号量/清零排队计数
    global _TURN_SEM, _TURN_WAIT
    with _TURN_LOCK:
        _TURN_SEM = None
        _TURN_WAIT = 0


def _turn_stats():
    """运行态快照（诊断/测试用）。"""
    sem = _slot()
    return {"max": _max_turns(), "queue_limit": _queue_limit(),
            "waiting": _TURN_WAIT,
            "available": getattr(sem, "_value", None)}


def _run_turn(turn, user_text):
    from .. import logger
    from ..power import wakelock
    from .. import turn_context as _tc
    _got = _acquire_slot(turn)
    if _got != "started":
        msg = (_ti18n("chat.busy.queue_timeout", secs=_queue_timeout())
               if _got == "timeout" else _ti18n("chat.busy.queue_full"))
        try:
            turn.buffer.push("error", {"text": msg})
            turn.buffer.push("end", {"turn_id": str(getattr(turn, "id", "")),
                                     "status": "busy"})
        except Exception as _e:                              # noqa: BLE001
            _qnote(_e, "server/routes_chat:busy-push")
        _turns_finish(str(getattr(turn, "id", "")))
        logger.warn("回合未执行（%s）：%s" % (_got, getattr(turn, "id", "")),
                    tag="chat")
        return
    wakelock.acquire(f"chat-{turn.id}")
    # [2026-10-25 回合隔离] 整轮绑定自己的上下文：并发回合的 session/workspace/
    # cwd 各存各的（Runtime v2 的 G1），不再靠写全局 STATE 互相覆盖。
    _ctx = _tc.new(turn_id=str(getattr(turn, "id", "")),
                   session=str(getattr(turn, "session", "") or ""),
                   workspace=str(getattr(turn, "workspace", "") or ""),
                   goal_auto="1" if getattr(turn, "goal_auto", False) else "0")
    try:
        with _tc.bind(_ctx):
            _run_turn_inner(turn, user_text)
    finally:
        wakelock.release(f"chat-{turn.id}")
        _release_slot()


def _mode_meta(user_text):
    """命中模式前缀时返回"本端是降级执行"的元数据；没有前缀返回 None。

    [2026-10-09 新增] 这是给前端的**如实交代**：HTTP 链路不进引擎。
    真机烟测抓到过一个 NameError —— 这段判断原写在 `_run_turn_inner`（跑回合的线程）
    里，而响应体是在 `start()` 拼的，两边各写一份必然走偏；现在统一成这一个函数，
    start() 与线程内都调它。
    """
    try:
        from ..modes.router import parse_modes as _pmodes
        names, rest = _pmodes(user_text)
        if not names:
            return None
        names = list(names)
        api = None
        if "goal" in names:
            api = "/v1/mode/goal"
        elif "team" in names:
            api = "/v1/mode/team"
        notes = []
        if "goal" in names or "team" in names:
            notes.append(_ti18n("chat.mode.downgraded_engine",
                                api=(api or "/goal")))
        if "plan" in names:
            notes.append(_ti18n("chat.mode.downgraded_plan"))
        return {"modes": names, "rest": rest, "engine": False,
                "engine_api": api, "downgraded": True,
                "notice": " ".join(notes)}
    except Exception:
        return None


def _run_turn_inner(turn, user_text):
    from .. import logger
    logger.info(f"对话开始 turn={turn.id} session={turn.session}",
                tag="chat", text=user_text[:100])
    from ..agent.loop import run_agent
    from ..tools import load_builtin
    from ..storage import memory

    images = getattr(turn, "images", None) or []
    mode_meta = getattr(turn, "mode_meta", None)

    memory.init()
    load_builtin()

    _ws, _sn = _bind_turn_scope(turn)
    _journal = _begin_turn_journal(turn, _ws, _sn, user_text)
    history = sessions.load(workspace=_ws, session=_sn) or []
    _maybe_auto_title(history, _ws, _sn, user_text)
    sys_msg, user_text = _build_turn_sys_msg(mode_meta, user_text)
    if history and history[0].get("role") == "system":
        history[0] = sys_msg
    else:
        history.insert(0, sys_msg)

    # [2026-11-03 P3-D-2] 真·步级续跑：把中断前回放的消息接在已有历史之后
    # （必须早于 _graph_start，避免把这些消息当成本轮新消息重复写进关系图）。
    _apply_resume_messages(turn, history)

    # 构造 user content（可能是 str 或 multimodal blocks）
    user_content = _build_user_content(user_text, images)
    # [2026-10-31 P2] 本轮起点：收尾时只把本轮消息写进关系图（不重复历史）。
    turn._graph_start = len(history)

    hook = _make_turn_hook(turn, _journal)

    turn.buffer.push("start", {
        "turn_id": turn.id,
        "session": turn.session,
    })

    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            # [2026-10-24] 单机自编排已收口到 run_agent 内核（唯一入口）。
            # 这里只做两件事：模式前缀/图片回合显式跳过内核；其余交给内核按
            # XLLY_SELF_ORCHESTRATION 自动判断。不再在这里单独接一条自编排路径。
            result = run_agent(
                user_content, history,
                hook=hook,
                check_inbox=turn.pull_inbox,
                # 正常回合有前端在轮询，ask_user 能真的等到用户回答；
                # 自动续接轮默认非交互，避免无人值守时把回合卡死。
                interactive=getattr(turn, "interactive", True),
                orchestrate=False if (mode_meta or images) else None,
            )
    except KeyboardInterrupt:
        _finish_turn_interrupted(turn, history, _ws, _sn, _journal)
        return
    except Exception as e:
        traceback.print_exc()
        _finish_turn_error(turn, e, _journal)
        return

    _finish_turn_ok(turn, result, buf, history, _ws, _sn, _journal)


def _bind_turn_scope(turn):
    """绑定本回合 workspace/session（并同步 cwd）+ 叠加会话级覆盖配置。"""
    # [2026-09-29 isolation] 回合全程绑定自己的 workspace+session，读写都显式
    # 传参：用户运行中新建/切换对话时，本轮历史绝不会被写进别的对话文件。
    from ..isolation import turn_scope
    _ws, _sn = turn_scope(turn)
    # [2026-10-25 回合隔离] 写进**本回合上下文**（`_run_turn` 已 bind）。
    from .. import turn_context as _tc
    _tc.set("workspace", _ws)
    _tc.set("session", _sn)
    # [2026-10-23 修·工作区路径不符] 回合开始同步工作区目录（否则 shell 还在
    # 进程启动目录里干活，与系统提示/文件工具认定的工作区不一致）。
    try:
        import os as _os
        from . import routes_workspaces as _rws
        _wscwd = (_rws._load().get("workspaces", {}).get(_ws) or {}).get("cwd") or ""
        if _wscwd and _os.path.isdir(_wscwd):
            _tc.set("cwd", _wscwd)
    except Exception as _e:
        _qnote(_e, "server/routes_chat:cwd")
    # [2026-10-02] 会话级配置：set_config 写覆盖文件，这里读覆盖文件，两边配对。
    try:
        from .. import config_loader as _cl
        from .. import config as _cfgmod
        _ovp = _cl.overlay_path(_ws, _sn)
        _cfgmod.apply(_cl.load(overlay=_ovp))
    except Exception as _e:
        # [2026-10-13 修·审计发现] 这里曾用**局部** `_qnote` 导入，把 `_qnote`
        # 变成整个函数的局部名 -> 其余 except 分支抛 UnboundLocalError，
        # 回合线程被打穿、buffer 永远拿不到 error/end。必须用模块级绑定。
        _qnote(_e, "server/routes_chat:overlay")
    return _ws, _sn


def _begin_turn_journal(turn, ws, sn, user_text):
    """回合日志：把「本轮在干什么」落盘（硬杀残留供 boot/resume 接续）。"""
    try:
        from ..boot import journal as _journal
        _journal.begin(turn.id, sn, ws,
                       getattr(turn, "resume_text", "") or user_text,
                       attempt=getattr(turn, "resume_attempt", 0),
                       resumed=bool(getattr(turn, "resume_attempt", 0)))
        return _journal
    except Exception:
        return None


def _maybe_auto_title(history, ws, sn, user_text) -> None:
    """第一轮自动命名：从第一条用户消息提取可读标题（文件名保持稳定）。"""
    try:
        _has_user = any(isinstance(m, dict) and m.get("role") == "user"
                        for m in history)
        if not _has_user:
            sessions.set_session_title(
                ws, sn, sessions.title_from_text(user_text),
                only_if_empty=True)
    except Exception as _e:
        _qnote(_e, "server/routes_chat:auto-title")


def _build_turn_sys_msg(mode_meta, user_text):
    """重建系统提示词并注入模式约束；返回 (sys_msg, 规范化后的用户文本)。"""
    from ..agent.prompt import build_system_prompt
    # 每轮都重建：会话名/工作区/电量/后台任务都是动态的。
    sys_msg = {"role": "system", "content": build_system_prompt()}
    # [2026-10-09 改·诚实降级] HTTP 链路上的 /plan /team /goal 是降级执行，
    # 没有状态机/熔断/落盘/续跑；`mode` 元数据随响应回给调用方，前端可自行升级。
    try:
        from ..modes.router import route as _mroute
        _mrest = (mode_meta or {}).get("rest")
        if mode_meta:
            _mr = _mroute(" ".join("/" + m for m in mode_meta["modes"])
                          + " " + str(_mrest or ""))
            # 用 route() 处理后的 rest（已去引号），别把引号带进正文/目标
            _mbody = _mr.get("rest") or _mrest or user_text
            user_text = _mbody
            if _mr.get("prompt_extension"):
                sys_msg["content"] += "\n\n" + _mr["prompt_extension"]
            from ..modes import state as _mstate
            _st = _mstate.load_mode_state()
            _st.update({"modes": _mr["modes"], "goal": _mbody, "phase": "executing"})
            _mstate.save_mode_state(_st)
    except Exception as _e:
        _qnote(_e, "server/routes_chat.py:160")
    return sys_msg, user_text


def _apply_resume_messages(turn, history):
    """[2026-11-03 P3-D-2] 真·步级续跑：把续接回合携带的「中断前回放消息」接进 history。

    安全约束（宁可退回精确重放，也不喂坏历史）：
      · 只认 user/assistant/tool；单条正文截断 8k；条数 ≤200；总字符 ≤200k；
      · assistant.tool_calls 与 tool 结果必须成对：找不到调用的 tool 结果 → **整批放弃**。
    返回注入条数（0 = 没注入）。
    """
    raw = getattr(turn, "resume_messages", None) or []
    if not isinstance(raw, list) or not raw:
        return 0
    clean = []
    total = 0
    open_ids = set()
    for m in raw:
        if not isinstance(m, dict) or len(clean) >= 200:
            break
        role = m.get("role")
        if role not in ("user", "assistant", "tool"):
            continue
        c = {"role": role, "content": str(m.get("content") or "")[:8000]}
        if role == "assistant" and m.get("tool_calls"):
            calls = []
            for tc in m["tool_calls"]:
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") or {}
                cid = str(tc.get("id") or "")
                calls.append({"id": cid, "type": "function",
                              "function": {"name": str(fn.get("name") or ""),
                                           "arguments": str(fn.get("arguments") or "")}})
                if cid:
                    open_ids.add(cid)
            c["tool_calls"] = calls
        if role == "tool":
            cid = str(m.get("tool_call_id") or "")
            if cid not in open_ids:
                return 0          # 配对不合法：整批放弃
            open_ids.discard(cid)
            c["tool_call_id"] = cid
            if m.get("name"):
                c["name"] = str(m["name"])[:80]
        total += len(c["content"])
        if total > 200_000:
            return 0
        clean.append(c)
    if not clean:
        return 0
    history.extend(clean)
    return len(clean)


def _build_user_content(user_text, images):
    """user content：纯文本，或带图片的 multimodal blocks。"""
    if not images:
        return user_text
    blocks = []
    if user_text:
        blocks.append({"type": "text", "text": user_text})
    for img in images:
        url = img.get("data_url") or img.get("url", "")
        if url:
            blocks.append({"type": "image_url", "image_url": {"url": url}})
    return blocks or user_text


def _make_turn_hook(turn, journal):
    """回合事件钩子：中断即抛 KeyboardInterrupt；顺带刷新 journal 心跳并推事件。"""
    def hook(event_type, data):
        if turn.stop.is_set():
            raise KeyboardInterrupt("用户中断")
        # 刷新回合日志：重启后才知道中断在第几步、最后干了什么
        if journal is not None:
            try:
                if event_type == "step":
                    journal.heartbeat(step=data.get("n"))
                elif event_type == "tool_call":
                    journal.heartbeat(
                        last_tool=f"{data.get('name', '?')} "
                                  f"{str(data.get('args', ''))[:120]}")
                elif event_type == "content":
                    journal.heartbeat(last_content=data.get("text", ""))
            except Exception as _e:
                # 心跳失败不该影响回合本身；journal 只是保险
                _qnote(_e, "server/routes_chat.py:197")
        turn.buffer.push(event_type, data)
    return hook


def _finish_turn_interrupted(turn, history, ws, sn, journal) -> None:
    """中断收尾：标记回合结束 -> 写盘（消费返回值）-> 报漏插话 -> end。"""
    from .. import logger
    if journal is not None:
        journal.finish("interrupted")
    # [2026-10-13 修·审计发现] 回合真的结束时必须 `turns.finish()` ——
    # 全仓原来**没有任何调用者**，于是 done_ts 永远是 None：
    # `/v1/turns/active` 把已结束的回合报成运行中、`/switch` 对已结束回合回 409、
    # `steer` 恒回 ok:true 而消息被丢进死回合的 inbox（谎报成功）。
    _turns_finish(turn.id)
    # [2026-10-15] 先写盘、再收尾，并且**消费** sessions.save 的返回值。
    _i_ok, _i_why = sessions.save(history, workspace=ws, session=sn)
    if not _i_ok:
        logger.info("中断回合历史未落盘：%s" % _i_why, tag="chat")
        turn.buffer.push("note", {
            "text": _ti18n("chat.history.not_saved_interrupted", why=_i_why)})
    _report_missed_steers(turn)
    turn.buffer.push("end", {"turn_id": turn.id, "status": "interrupted"})


def _finish_turn_error(turn, e, journal) -> None:
    """异常收尾：journal(error) -> 标回合结束 -> error 事件 -> end。"""
    if journal is not None:
        journal.finish("error")
    _turns_finish(turn.id)
    turn.buffer.push("error", {"error": str(e)})
    _report_missed_steers(turn)
    turn.buffer.push("end", {"turn_id": turn.id, "status": "error"})


def _finish_turn_ok(turn, result, buf, history, ws, sn, journal) -> None:
    """正常收尾：写盘 -> 标结束 -> journal 终态（交棒/写失败保留现场）-> final/end。"""
    from .. import logger
    # [2026-10-15] 正常收尾同样**消费**返回值：写失败要如实告诉用户，
    # 并且**不清 journal**（保留现场，可 resume），见下面的分支。
    _saved, _swhy = sessions.save(history, workspace=ws, session=sn)
    # [2026-10-31 P2] 关系图：只从本轮「工具调用 + 结论句」抽实体/关系；
    # 失败绝不影响回合收尾（调用方只留痕）。
    try:
        from ..memory import graph
        _gstart = int(getattr(turn, "_graph_start", 0) or 0)
        graph.record_messages(ws, sn, str(turn.id), history[_gstart:])
    except Exception as _e_g:                                 # noqa: BLE001
        _qnote(_e_g, "server/routes_chat:memory-graph")
    # [2026-10-13 修·审计发现] 正常收尾同样要标回合结束。
    _turns_finish(turn.id)
    # [2026-10-01 fix] 交棒/等重连的回合**不能清 journal**：
    # 那份残留正是新服务启动时判断「有活没干完」的唯一凭据。
    _handed = False
    try:
        from ..state import STATE as _S
        _handed = bool(_S.get("_handed_over"))
        # [2026-10-13 修·审计发现] 交棒标记**用完就要复位**：它原来只被置位、
        # 全仓没有复位点，于是交棒过一次后每轮正常收尾都不再清 journal，
        # 重启会把早已完成的任务当"断在半路"重跑。标记必须只对当轮生效。
        if _handed:
            _S["_handed_over"] = False
    except Exception as _e:
        _qnote(_e, "server/routes_chat.py:247")
    if journal is not None and not _handed:
        if _saved:
            journal.finish("ok")
            # [2026-10-22 修·断点僵尸] 正常收尾补一次终态标记（中断/异常/交棒不标）。
            try:
                from ..storage import task_checkpoint as _ckp
                _ckp.finish_current(sn, "done")
            except Exception as _e_ck:
                _qnote(_e_ck, "server/routes_chat.py:ckpt-done")
        else:
            # [2026-10-15 修·实跑发现] 历史没落盘时保留 journal（可 resume 重试）。
            logger.info("历史未落盘，保留 journal：%s" % _swhy, tag="chat")
    elif _handed:
        logger.info("交棒回合：保留 journal 供新服务接续", tag="chat")
    logger.info(f"对话结束 turn={turn.id}",
                tag="chat", result_len=len(result or ""))

    if not _saved:
        turn.buffer.push("note", {
            "text": _ti18n("chat.history.not_saved_finished", why=_swhy)})

    turn.buffer.push("final", {
        "turn_id": turn.id,
        "content": result or "",
        "stdout": buf.getvalue()[-2000:],
    })
    _report_missed_steers(turn)
    # [2026-11-08 产品策略] goal 回合若命中人工判据且没拿到批准，本轮必须以
    # needs-decision 收尾；否则 goal 引擎只看到 status=ok，会继续下一轮，
    # 用户会以为目标跑完了。取一次即清，避免污染后续回合。
    _dec = None
    try:
        from ..safety.human_judgment import take_pending as _take_dec
        _dec = _take_dec()
    except Exception:                                       # noqa: BLE001
        _dec = None
    _end = {"turn_id": turn.id,
            "status": "needs-decision" if _dec else "ok"}
    if _dec:
        _end["decision"] = _dec
        logger.info(f"目标暂停等待用户决定 turn={turn.id} tool={_dec.get('tool')}",
                    tag="chat")
    turn.buffer.push("end", _end)


def _report_missed_steers(turn):
    """回合收尾前，把**没赶上**的插话如实报出来。

    [2026-10-16 修·真缺陷] 由来：主循环只在几个固定时点收插话
    （步首 `_drain_inbox`、工具批次前、执行工具前）。用户在**最后一次收集之后**
    插的话会留在 `turn.inbox` 里，而回合一旦结束就再没人取它 —— 这句话**静默消失**，
    可 CLI 已经回过「[..] 已插话，继续中」、接口也回过 `{"ok": true}`：
    **两边都报了成功，上下文里却没有这句话**（本项目最该防的那一类）。

    同一类问题修过一半：`steer` 投进**已结束**回合恒回 ok（那是"死回合"那半，
    已由 `_turns_finish` 修掉，见上面中断分支的注释）。这里补的是**活回合收尾**这半。

    [P2-06] pull 与 `steer` 的 put 必须互斥：先关闸再拉队列。关闸之后到达的
    插话由 `steer` 直接回 409，客户端会改走本地排队并如实提示；关闸之前投进来
    的必然被这次 pull 看到，进 missed 报告。两端都不会再静默丢。
    """
    try:
        _lock = getattr(turn, "_steer_lock", None)
        if _lock is None:
            left = turn.pull_inbox() or []
        else:
            with _lock:
                turn._steer_open = False
                left = turn.pull_inbox() or []
    except Exception as _e:                                     # noqa: BLE001
        _qnote(_e, "server/routes_chat:missed-steer")
        return
    left = [str(x).strip() for x in left if str(x or "").strip()]
    if not left:
        return
    _qnote(RuntimeError("回合结束时仍有 %d 条插话没被消费：%s"
                        % (len(left), " ｜ ".join(x[:60] for x in left[:3]))),
           "server/routes_chat:missed-steer")
    brief = " ｜ ".join(x[:40] for x in left[:2])
    more = "…" if len(left) > 2 else ""
    turn.buffer.push("note", {
        "text": _ti18n("chat.steer.missed", n=len(left),
                       brief=brief, more=more)})


def start(payload):
    text = (payload.get("text") or "").strip()
    images = payload.get("images") or []
    if not text and not images:
        return {"error": _ti18n("chat.err.text_or_images_required")}, 400

    # [2026-10-01 C方案·统一会话真相] 前端传来的 session 只当「建议」，
    # 必须落在本工作区真实存在的会话上，否则回退到服务端当前会话。
    # 之前直接信 payload：前端本地 STATE 一旦漂移（页面久开、切会话失败、
    # 另一端改了当前会话），历史就会被写进错的甚至新建的文件，表现为串会话。
    # 这里从服务端兜住，并把归一后的 workspace/session 回给前端对齐。
    ws = STATE.get("workspace", "default")
    session = (payload.get("session") or "").strip()
    try:
        existing = sessions.list_sessions(ws)
    except Exception:
        existing = []
    if session and session in existing:
        if session != STATE.get("session"):
            try:
                sessions.set_current_session(ws, session)
            except Exception as _e:
                _qnote(_e, "server/routes_chat.py:289")
            STATE["session"] = session
    else:
        session = STATE.get("session") or "main"
        if existing and session not in existing:
            session = existing[0]

    # [2026-10-14 修·审计发现] resume 来自请求体：传字符串时 `.get` 抛
    # AttributeError、attempt 传非数字时 int() 抛 ValueError —— 本函数无 try，
    # 两者都会断连接。先判类型，再宽松转型。
    resume_meta = payload.get("resume")
    if not isinstance(resume_meta, dict):
        resume_meta = {}
    t = turns.create(session, workspace=ws)
    t.buffer = TurnBuffer()
    t.images = images
    # [P2-06] 插话收尾闸：`steer` 的 put 与收尾前的「最后一次拉取」共用一把锁。
    # 没这把锁时存在一个窗口：steer 查完 done_ts（还没结束）→ 收尾置 done_ts
    # 并拉空队列 → steer 再 put，消息既不进上下文也不进 missed 报告。
    t._steer_lock = threading.Lock()
    t._steer_open = True
    # [2026-09-30] 续接元数据 + 交互开关。
    # interactive：自动续接轮默认非交互，避免无人值守时被 ask_user 卡死；
    # resume_attempt：由回合日志落盘，跨重启累计，到上限才停止续接。
    t.interactive = bool(payload.get("interactive", True))
    # [2026-11-08 产品策略] goal 回合标记：由 CLI / TUI / 服务端自续在请求体里
    # 透传。只有 goal 回合才允许"非人工判据自动继续、判据命中就暂停"。
    # 普通对话不传 → False，逐条审批行为逐字节不变。
    t.goal_auto = bool(payload.get("goal_auto", False))
    from .routes_admin import _as_int
    t.resume_attempt = _as_int(resume_meta.get("attempt"), 0)
    t.resume_text = str(resume_meta.get("orig_text") or "")
    # [2026-11-03 P3-D-2] 真·步级续跑：中断前回放出来的消息（已在 boot/resume 里
    # 用 step_journal 校验过配对），本回合在 _run_turn_inner 里注入。
    _rm = payload.get("resume_messages")
    t.resume_messages = _rm if isinstance(_rm, list) else []

    # [2026-10-09] 模式元数据在**这里**算好并挂到 turn 上：响应体由本函数拼，
    # 而模式约束/状态落盘在跑回合的线程里做 —— 两边共用 _mode_meta 与同一个值，
    # 避免"线程里算一份、响应里写另一个变量名"这种走偏（真机烟测抓到过 NameError）。
    t.mode_meta = _mode_meta(text)
    th = threading.Thread(target=_run_turn, args=(t, text), daemon=True)
    t.thread = th
    th.start()

    _out = {"ok": True, "turn_id": t.id, "session": session}
    if t.mode_meta:
        # 让前端能如实告诉用户"本端是降级执行"，而不是让人以为网页上跑的
        # 就是终端那个带熔断/落盘/续跑的引擎。
        _out["mode"] = t.mode_meta
    return _out


def poll(turn_id, since=0):
    t = turns.get(turn_id)
    if not t:
        return {"error": "turn not found", "done": True,
                "events": [], "seq": since}
    buf = getattr(t, "buffer", None)
    if buf is None:
        return {"error": "no buffer", "done": True,
                "events": [], "seq": since}
    chunk, done, seq = buf.read_since(since)
    return {
        "events": chunk,
        "done": done,
        "seq": seq,
        "turn_id": turn_id,
    }


def interrupt(payload):
    turn_id = payload.get("turn_id") or ""
    if not turn_id:
        return {"error": _ti18n("chat.err.turn_id_required")}, 400
    ask_id = (payload.get("ask_id") or "").strip()
    ok = turns.interrupt(turn_id)
    # [2026-10-16 修·接线] 停的同时把**正在等待用户回答**的提问也打断掉。
    # 否则回合线程还卡在 `ask_raw` 的等待里（`ask_user` 默认 180s、权限确认是
    # `get_confirm_timeout()`），而 CLI 已经打印「已中断」、Web 已显示「已停止」
    # —— 界面替后端宣布了结果，实际那一轮还在等一个永远不会来的回答。
    # `ask_tools.cancel_wait()` 一直存在、文档也写明"用户点停止时让工具尽快返回"，
    # 但全仓只有 demo 与测试调过它（产品代码从没接线）。
    # [2026-11-07 修·P2-01] 只取消**本回合**的待答提问。旧实现是不带参数全局取消：
    # A 回合按停止，会把 B 回合正在等的提问一起打断（答案错配的另一半）。
    _cancelled_ask = 0
    try:
        from ..tools import ask_tools as _ask
        # [2026-11-07 P2-01] 带 ask_id 时精确取消那一条；否则按回合取消。
        if ask_id:
            _cancelled_ask = _ask.cancel_wait(ask_id=ask_id)
        else:
            _cancelled_ask = _ask.cancel_wait(turn_id=turn_id)
        if not _cancelled_ask and not ask_id:
            pend = _ask.pending_info()
            # 老通道没写 turn_id（只 set_hook(fn)），而当前只有一条待答：
            # 它不可能是别的回合的，才允许当作本回合的那条取消。
            if pend and pend.get("pending_count") == 1 \
                    and not (pend.get("turn_id") or ""):
                _cancelled_ask = _ask.cancel_wait(ask_id=pend.get("ask_id"))
    except Exception as _e:                                     # noqa: BLE001
        _qnote(_e, "server/routes_chat:interrupt-cancel-ask")
    return {"ok": ok, "cancelled_ask": bool(_cancelled_ask)}


def steer(payload):
    turn_id = payload.get("turn_id") or ""
    text = (payload.get("text") or "").strip()
    if not turn_id or not text:
        return {"error": _ti18n("chat.err.turn_id_and_text_required")}, 400
    t = turns.get(turn_id)
    if not t:
        return {"error": _ti18n("chat.err.turn_not_found")}, 404
    # [P2-06] 与 `_report_missed_steers` 的「关闸 + 拉队列」互斥：只要这里
    # 回了 ok，这条消息就一定在队列里、且收尾那次 pull 一定看得到它；
    # 收尾一旦开始就明确拒绝，不再出现「回了 ok 却谁也没收到」。
    _lock = getattr(t, "_steer_lock", None)
    if _lock is None:
        if getattr(t, "done_ts", None):
            return {"error": _ti18n("chat.err.turn_finished")}, 400
        t.inbox.put(text)
    else:
        with _lock:
            if not getattr(t, "_steer_open", True):
                return {"error": _ti18n("chat.steer_closing")}, 409
            if getattr(t, "done_ts", None):
                return {"error": _ti18n("chat.err.turn_finished")}, 400
            t.inbox.put(text)
    return {"ok": True, "queued": text}


#: [P2-10] answer 幂等回执：idem -> 已提交的答案文本。有界（字典按插入序，
#: 超限丢最旧的），进程内有效即可 —— 重试发生在响应丢失后的几秒内。
_ANSWER_RECEIPTS = {}
_ANSWER_RECEIPTS_LOCK = threading.Lock()
_ANSWER_RECEIPT_MAX = 256


def _remember_answer(idem, text):
    if not idem:
        return
    with _ANSWER_RECEIPTS_LOCK:
        _ANSWER_RECEIPTS[idem] = text
        while len(_ANSWER_RECEIPTS) > _ANSWER_RECEIPT_MAX:
            try:
                _ANSWER_RECEIPTS.pop(next(iter(_ANSWER_RECEIPTS)))
            except (StopIteration, KeyError):
                break


def answer(payload):
    """回答 ask_user 提出的问题（选项或自由输入）。

    [2026-11-07 修·P2-01] 多条提问可能同时在等。按 ask_id 精确投递；
    老客户端只带 turn_id 时投给该回合队头；两者都没带才投给全局队头。
    ask_id 对不上时直接 400，绝不把答案塞给另一条提问。

    [P2-10] 幂等：客户端带 `idem` 时，成功落一份回执。响应丢失后的重试
    直接命中回执返回 ok —— 否则提问已经消费掉，重试只能拿到「提问已经
    结束了」，面板会永久悬挂。
    """
    text = (payload.get("text") or "").strip()
    turn_id = (payload.get("turn_id") or "").strip()
    ask_id = (payload.get("ask_id") or "").strip()
    idem = str(payload.get("idem") or "").strip()
    if idem:
        with _ANSWER_RECEIPTS_LOCK:
            _hit = _ANSWER_RECEIPTS.get(idem)
        if _hit is not None:
            return {"ok": True, "answer": _hit, "replayed": True}
    try:
        from ..tools import ask_tools
    except Exception as e:
        return {"error": _ti18n("chat.err.ask_module_unavailable", err=e)}, 500
    pend = ask_tools.pending_info()
    if not pend:
        return {"error": _ti18n("chat.err.no_pending_ask")}, 400
    rows = pend.get("pending") or [pend]
    if ask_id:
        # 精确投递：对不上就是"已经结束了"，绝不退回到队头
        if not any(r.get("ask_id") == ask_id for r in rows):
            return {"error": _ti18n("chat.err.ask_finished")}, 400
        target = ask_id
    elif turn_id:
        hit = [r for r in rows if str(r.get("turn_id") or "") == turn_id]
        if hit:
            target = hit[0].get("ask_id")
        elif len(rows) == 1 and not (rows[0].get("turn_id") or ""):
            # 老通道没标回合（arch/CLI 的 set_hook(fn)），且只有这一条待答：
            # 无歧义，按老的单槽语义收下。
            target = rows[0].get("ask_id")
        else:
            return {"error": _ti18n("chat.err.ask_turn_mismatch")}, 409
    else:
        # 老单槽语义：没有任何标识才投给队头（单提问时与旧行为一致）
        target = None
    if not ask_tools.submit_answer(text, ask_id=target):
        return {"error": _ti18n("chat.err.ask_finished")}, 400
    _remember_answer(idem, text)
    return {"ok": True, "answer": text}


def pending_ask(payload=None):
    """查询当前有没有问题在等回答（前端刷新后可恢复选项框）。"""
    try:
        from ..tools import ask_tools
    except Exception:
        return {"pending": None}
    return {"pending": ask_tools.pending_info()}


def active():
    return {"turns": turns.list_active()}


# ── SSE 流式推送（[2026-10-01] 新增，不改动上面任何函数）──────

def _sse_frame(event, data):
    """把一条事件编成 SSE 帧：单行 JSON，帧间用空行分隔。"""
    try:
        payload = json.dumps(data, ensure_ascii=False, default=str)
    except Exception:
        payload = json.dumps({"raw": str(data)}, ensure_ascii=False)
    payload = payload.replace("\r", "").replace("\n", "\\n")
    return "event: %s\ndata: %s\n\n" % (event, payload)


def stream_sse(turn_id, since=0, ping_every=15.0, max_idle=900.0):
    """[2026-10-01] 把回合缓冲区变成 SSE 事件流，供浏览器逐帧消费。

    只做「读缓冲区 -> 转发」这一层，回合本身仍跑在原来的线程里。
    所以连接断开不会影响回合执行；真要停下得调 interrupt()。
    """
    t = turns.get(turn_id)
    if not t:
        yield _sse_frame("error", {"error": "turn not found",
                                   "turn_id": turn_id})
        return
    buf = getattr(t, "buffer", None)
    if buf is None:
        yield _sse_frame("error", {"error": "no buffer", "turn_id": turn_id})
        return

    tick = 0.1
    idle = 0.0
    waited = 0.0
    while True:
        chunk, done, seq = buf.read_since(since)
        if chunk:
            for ev in chunk:
                if not isinstance(ev, dict):
                    continue
                yield _sse_frame(ev.get("event") or "message",
                                 ev.get("data"))
            since = seq
            idle = 0.0
            waited = 0.0
        if done:
            return
        if idle >= max_idle:
            yield _sse_frame("error", {"error": "stream idle timeout",
                                       "turn_id": turn_id})
            return
        time.sleep(tick)
        idle += tick
        waited += tick
        if waited >= ping_every:
            waited = 0.0
            yield ": ping\n\n"

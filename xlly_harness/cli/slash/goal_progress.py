# -*- coding: utf-8 -*-
"""目标进度与心跳：进度快照、beat 线程、上下文、状态渲染。

本文件由 cli/slash_commands.py 按域切出；对外符号仍经主文件重导出。
"""

import os
import sys
import threading
import time
from ...quiet import note as _qnote
from ...ui import C

_BEAT = {"stop": None, "th": None}

_STALE_SECONDS = 600

from .common import (
    _k,
    _one_line,
)

from .goal_ledger import (
    _fmt_goal_result,
)


def _goal_progress():
    """返回目标模式的 on_event 回调：把每一步进度即时打到屏幕上。

    [2026-10-09 新增] /goal 之前在终端里**全程无声**：一个 7 步的目标要跑
    十几分钟，用户看到光标停着不动，只能 Ctrl+C —— 实测就是这么被中断的
    （中断发生在第 2/7 步，而第 1 步其实已经执行并通过验证）。进度不可见
    不是"体验问题"，它会让一个能跑的功能看起来像卡死。

    [2026-10-09 补·心跳] 只有"步骤边界"的进度还不够：单个步骤内部是一次
    子 agent 循环（最多 200 次模型往返、单次最坏几分钟），期间 TTY 下一行都不
    输出（orchestrator.run_one 在 TTY 不打印）。所以长步骤里加一条每 15 秒的
    心跳行（带真实计量）—— 用户至少能区分"在跑"和"卡死"。非 TTY（管道/测试）
    自动不打，可用 XLLY_NO_HEARTBEAT=1 关掉。

    [2026-10-13 补·真机实测发现] 光有"运行中"仍然看不出在干什么：真机
    `/goal 测评` 在第 1 步上挂了 60s+ 就被中断。现在**步骤边界带上真内容** ——
    开始时打出这一步的任务（前 160 字），完成时打出这一步的结果（前 200 字，
    并提示 `/goal status` 看全文）。两样都是 step 里现成的字段（autopilot 在事件
    里本来就带着），零额外模型调用。
    """
    t0 = {}

    def _p(kind, step):
        idx = int(step.get("idx") or 0) + 1
        title = str(step.get("title") or "")[:28]
        now = time.time()
        if kind == "plan_start":
            # 规划阶段（一次模型调用，可能要十几秒）原来完全无声，
            # 用户只看到光标停着 —— "理解目标"这一步必须先说出来。
            print(f"{C.DIM}  [目标] 正在理解目标并拆解步骤…（一次模型调用）{C.RESET}",
                  flush=True)
            _beat_start("理解目标中")
        elif kind == "planned":
            _beat_stop()
            print(f"{C.DIM}  [目标] 已拆解为 {step.get('total', '?')} 步，开始执行"
                  f"{C.RESET}", flush=True)
        elif kind == "step_start":
            t0[idx] = now
            print(f"{C.DIM}  [目标 {idx}] {title} → 运行中…{C.RESET}", flush=True)
            _task = _one_line(step.get("task"), 160)
            if _task:
                print(f"{C.DIM}     任务：{_task}{C.RESET}", flush=True)
            _beat_start("第 %d 步 %s" % (idx, title))
        elif kind == "step_done":
            _beat_stop()
            print(f"{C.GREEN}  [目标 {idx}] {title} ✓ 完成"
                  f"（{now - t0.get(idx, now):.0f}s）{C.RESET}", flush=True)
            _raw = str(step.get("result") or "")
            _res_txt = _one_line(_raw, 200)
            if _res_txt:
                _more = "（全文：/goal status）" if len(_raw) > 200 else ""
                print(f"{C.DIM}     结果：{_res_txt}{_more}{C.RESET}", flush=True)
        elif kind == "step_retry":
            _beat_stop()
            print(f"{C.YELLOW}  [目标 {idx}] {title} ↻ 未通过，重试："
                  f"{str(step.get('error') or '')[:60]}{C.RESET}", flush=True)
        elif kind == "step_failed":
            _beat_stop()
            print(f"{C.RED}  [目标 {idx}] {title} ✗ 失败："
                  f"{str(step.get('error') or '')[:80]}{C.RESET}", flush=True)
        elif kind == "note":
            # [2026-11-09 补·可观测] 引擎的 note（连续失败重试、预算/上限提示）
            # 原来在 CLI 里完全无声，用户只看到"停住了"。
            _txt = str(step.get("text") or "").strip()
            if _txt:
                print(f"{C.DIM}  [目标] {_txt[:300]}{C.RESET}", flush=True)
        elif kind in ("stop", "interrupted"):
            # [2026-11-09 补] 上限停止的**用户可见输出**：文案已在引擎侧按
            # i18n 生成（msg），这里只负责显示，不重复翻译。
            _beat_stop()
            _txt = str(step.get("text") or step.get("msg")
                       or step.get("reason") or "").strip()
            if _txt:
                print(f"{C.YELLOW}  [目标] {_txt[:300]}{C.RESET}", flush=True)

    return _p


def _beat_should_continue(state: str) -> bool:
    """心跳是否还该继续：盘上状态已不是"运行中"就停。

    为什么（2026-10-18 手机实测）：闸门/熔断在引擎里是 `raise CircuitBreak`，发生在
    `on_event(step_failed)` **之前** —— CLI 收不到"停"的事件，心跳线程会一直喷，
    手机 `/goal 测试` 因此表现为"暂停之后又卡了 3 分钟"。这里让心跳自己看状态兜底。
    """
    return str(state or "").strip() not in ("GOAL_PAUSED", "GOAL_COMPLETED",
                                            "GOAL_FAILED")


def _beat_start(label: str, every: float = 15.0):
    """长步骤心跳。

    [2026-10-13 补·真机实测发现] 原来只有"运行中 Ns"——用户看着一步跑 60s+
    仍然无法区分"在干活"和"卡死"（真机 `/goal 测评` 就是这样被中断的）。
    现在心跳带上**真实计量**：本步已用 token、本次 run 合计/上限、已完成步数。
    这些数就是 state 里现成的（engine 每个事件都会 note_step_tokens），
    零额外成本。间隔也从 30s 收到 15s。
    """
    _beat_stop()
    try:
        if not sys.stdout.isatty() or os.environ.get("XLLY_NO_HEARTBEAT"):
            return                     # 管道/测试/显式关闭：不喷日志
    except Exception:
        return
    stop = threading.Event()

    def _loop():
        t0 = time.time()
        while not stop.wait(every):
            meter = ""
            try:
                from ...goal_mode import state as _gs
                from ...goal_mode import guard as _gg
                from ...agents import autopilot as _ap
                st = _gs.load_state() or {}
                # [2026-10-18 修·手机实测] 闸门/熔断触发时引擎是 `raise CircuitBreak`，
                # 发生在 `on_event(step_failed)` **之前** —— 于是 CLI 永远收不到"停"的事件，
                # 心跳线程会一直喷（手机 `/goal 测试` 表现为"暂停后还卡了 3 分钟"）。
                # 现在心跳自己看盘上状态：已经不是运行中就直接退出（最多多一行）。
                _st = str((st or {}).get("state") or "")
                if not _beat_should_continue(_st):
                    return
                step_tok = int((st.get("step_tokens") or {}).get("tokens") or 0)
                tot = int(st.get("tokens") or 0)
                lim = int(_gg.limits().get("max_tokens") or 0)
                _g = _ap.load(str(st.get("goal_id") or "")) or {}
                _steps = _g.get("steps") or []
                _done = sum(1 for s in _steps if s.get("status") == "done")
                if step_tok or tot:
                    meter = "｜本步 %s｜合计 %s%s" % (
                        _k(step_tok), _k(tot), ("/" + _k(lim)) if lim else "")
                if _steps:
                    meter += "｜步 %d/%d" % (_done, len(_steps))
            except Exception:
                meter = ""
            try:
                print(f"{C.DIM}  [心跳] {label} 运行中 {int(time.time() - t0)}s"
                      f"{meter}…{C.RESET}", flush=True)
            except Exception:
                return

    th = threading.Thread(target=_loop, daemon=True, name="xlly-goal-heartbeat")
    _BEAT.update({"stop": stop, "th": th})
    th.start()


def _beat_stop():
    try:
        stop = _BEAT.get("stop")
        if stop is not None:
            stop.set()
        _BEAT.update({"stop": None, "th": None})
    except Exception as _e:
        _qnote(_e, "cli/slash_commands.py:526")


def _stop_server_engine(client):
    """请**服务端**把正在跑的引擎停下来（`POST /v1/mode/stop`）。

    返回 `(是否确认已停, 给人看的一句话)`。

    [2026-10-16 修·真缺陷] 由来：CLI 的 `/goal stop` 原来只调 `mark_interrupted()`
    （写本地 PAUSED 标记）然后打印「已停下」。可引擎有两个入口：

      · CLI 当场跑（in-process）—— 想停它只能 Ctrl-C，这个命令够不到；
      · **服务端后台跑**（`/v1/mode/*`，即 Web 控制台起的那些）—— 那才需要打这个接口。

    实测后果：在 Web 上起一个目标/专家团，再回 CLI 打 `/goal stop`，界面说「已停下」，
    **服务端那一轮照跑照烧 token**（`routes_mode.stop` 才是真的合作式停止；
    `agents/engine_lock.py` 自己也提示「接口端: /v1/mode/stop」）。
    现在：先问接口端，问到什么就说什么；问不到就**明说问不到**，绝不代替它宣布"已停"。
    """
    if client is None:
        return False, "没有连到后端（本命令此时只能标本地状态）"
    try:
        r = client.mode_stop("")
    except Exception as e:                                       # noqa: BLE001
        return False, "接口端没连上（%s）" % e
    if not isinstance(r, dict):
        return False, "接口端返回不可用：%r" % (r,)
    if r.get("error"):
        return False, str(r["error"])
    if r.get("ok"):
        return True, str(r.get("message") or "已请求停止")
    return False, str(r.get("message") or "接口端没有在跑的任务")


def _goal_context(status, limit: int = 6) -> str:
    """取最近几轮对话作为"目标理解"的背景，喂给规划者。

    [2026-10-09 新增] 目标模式原来是**拿着半句话冷启动**：/goal "自己找自己的bug"
    这种指代全靠猜，跟平常对话（有上下文）完全两个样。ap.plan 支持 context，
    这里把当前会话最近几轮压成一段文字带进去。取不到就算了 —— 绝不能因为
    读历史失败而挡住目标模式。
    """
    try:
        from ...storage import sessions as _ss
        from ...state import STATE
        st = status if isinstance(status, dict) else {}
        ws = st.get("workspace") or STATE.get("workspace") or "default"
        sn = st.get("session") or STATE.get("session") or "default"
        hist = _ss.load(workspace=ws, session=sn) or []
        parts = []
        for m in hist[-max(2, int(limit)):]:
            role = str(m.get("role") or "")
            if role not in ("user", "assistant"):
                continue
            c = " ".join(str(m.get("content") or "").split())
            if not c:
                continue
            parts.append(("用户" if role == "user" else "助手") + "：" + c[:300])
        return "\n".join(parts)
    except Exception as _e:                                  # noqa: BLE001
        _qnote(_e, "cli/slash_commands:_goal_context")
        return ""


def _team_progress(role, task, n):
    """专家团进度回调：每位专家开口前打一行，别让终端干等。"""
    print(f"{C.DIM}  [专家团 {n}] {role} 工作中…{C.RESET}", flush=True)


def _goal_interrupted(tag: str = "") -> str:
    """中断收尾：落 PAUSED、回显进度、给出续跑命令。返回要打印的整段文本。"""
    from ...goal_mode import mark_interrupted as _mi
    lines = [f"{C.YELLOW}[!!] 已中断{tag}{C.RESET}"]
    try:
        lines.append(_fmt_goal_result(_mi()))
    except Exception as _e:                                  # noqa: BLE001
        lines.append(f"{C.DIM}[..] 中断状态落盘失败：{_e}{C.RESET}")
    lines.append(f"{C.DIM}已完成的步骤都留在盘上，输 /goal resume 可从断点继续{C.RESET}")
    return "\n".join(lines)


def _goal_start_hint() -> str:
    return (f"{C.DIM}提示：不达目标不停 —— 某步失败会自动换路重排，直到达成或触发熔断"
            f"（Token/时间/连续失败/步数）；中断不丢进度，可 /goal resume 续跑{C.RESET}")


def _goal_status(arg: str = "") -> str:
    """目标进度：不传看当前目标，传 id 看指定目标，list 看全部。

    [2026-10-09 新增] goal 模式现在是"不达目标不停"，那用户就更需要随时
    查得到"它跑到哪了、卡在哪一步、还差多少"。之前只有跑完那一行结果，
    半路中断后完全看不到现场。
    """
    from ...agents import autopilot as _ap
    from ...goal_mode import state as _gs
    st_cur = _gs.load_state() or {}
    sub = str(arg or "").strip()
    if sub.lower() in ("list", "all", "列表", "全部"):
        rows = ["  %-18s %-9s %-7s %s" % ("id", "状态", "进度", "标题")]
        # [2026-10-09 补] 每个目标的运行态现在各自落一份记录，列表里就能显示
        # "它当初跑到什么状态"，而不是只看到计划文件的 ready/running。
        _records = {}
        try:
            _records = {str(r.get("goal_id") or ""): r
                        for r in _gs.list_goal_states(30)}
        except Exception:
            _records = {}
        for g in _ap.list_goals(12):
            done = sum(1 for s in g.get("steps", [])
                       if s.get("status") == "done")
            _rec = _records.get(str(g.get("id") or "")) or {}
            _state = str(_rec.get("state") or g.get("status") or "?")
            rows.append("  %-18s %-9s %d/%-5d %s" % (
                g.get("id", "?"), _state, done,
                len(g.get("steps", [])), str(g.get("title", ""))[:34]))
        return "\n".join(rows) if len(rows) > 1 else "(还没有任何目标)"
    gid = sub or st_cur.get("goal_id") or ""
    if not gid:
        return "(还没有目标；先 /goal \"目标\")"
    g = _ap.load(gid)
    if not g:
        return "[!!] 找不到目标 %s" % gid
    # [2026-10-09 补] 查指定目标时读它自己的运行态记录：跑过别的目标之后，
    # `/goal status <旧目标>` 仍然能看到它当初的状态与计数（原来只有全局单槽
    # 会被后来的目标覆盖）。
    st = (_gs.load_state(gid) or {}) if sub else st_cur
    lines = [_ap.render(g, full=False)]
    if st.get("goal_id") == gid:
        _why = str(st.get("reason") or "").strip()
        up = str(st.get("updated") or "").strip()
        age = _age_text(up)
        _state = str(st.get("state") or "?")
        # [2026-10-09 新增] 死进程不许装作在跑：非终态 + updated 已经很旧 ⇒ 明确说
        # 疑似已停。盘上真实案例：goal_state.json 停在 GOAL_VERIFYING（15:49），
        # 步骤还在 running，而进程早就没了 —— 原来的输出会让人以为它还在跑。
        _TERMINAL = ("GOAL_COMPLETED", "GOAL_FAILED", "GOAL_PAUSED")
        if _state not in _TERMINAL and age and age[1] >= _STALE_SECONDS:
            lines.append("  运行态：%s　%s" % (
                _state, age[0]))
            lines.append("  [!!] 已经 %s没有更新，**疑似进程已退出**（不是还在跑）。"
                         "接着跑：/goal resume；不要了：/goal stop"
                         % _human_span(age[1]))
        else:
            lines.append("  运行态：%s%s（已记录 %s 次步骤事件）%s" % (
                _state, ("　" + _why) if _why else "",
                st.get("steps_executed", 0),
                ("　最后更新 %s" % age[0]) if age else ""))
        # [2026-10-13 补·自续] 自续目标的进度单位是"轮"，不是"步"：只显示
        # steps_executed 会让用户看到 0 次事件却已经跑了 5 轮。顺手把已跑轮数、
        # 上限、最后一轮自己写的下一步摊开——resume 前最需要知道的就是这些。
        # [2026-10-20 收敛] 读 selfdrive 段统一走 state 的唯一口径（坏值当空/0/False）。
        from ...goal_mode import state as _gs
        _sd = _gs.selfdrive_of(st)
        if _sd:
            _rnd = _gs.selfdrive_round(st)
            _cap = _gs.selfdrive_max_rounds(st) or _ge_rounds()
            _nxt = _gs.selfdrive_next_step(st)
            _armed = "还能续跑" if _gs.selfdrive_armed(st) else "已收尾（达成/已停）"
            # [2026-10-15 修·实跑发现] next_step 为空时原来**整句"下一步"都不印**：
            # resume 前用户最需要知道的就是"它上一轮有没有写下下一步"，没有更该明说
            # （否则"没写"和"这块没渲染"看起来一样）。现在空也照印并写明是空的。
            lines.append("  自续：第 %d/%d 轮　%s　下一步：%s" % (
                _rnd, _cap, _armed,
                (_nxt[:60] if _nxt else "（上一轮没写）")))
            _claim = str(_sd.get("done_claimed") or "").strip()
            if _claim:
                lines.append("  达成声明（goal_done）：%s（第 %s 轮）" % (
                    _claim[:80], _sd.get("done_round") or "?"))
            # [2026-10-18 修·可观测缺口] 上面只显示了轮次/下一步/声明，**没显示
            # "上一次声明为什么被驳回"**（verify_gap）与连续驳回计数 —— 而这恰恰是
            # 用户当场做决定（去补文件 / 改目标 / 放弃）最需要的信息：不给它，用户
            # 只看到"paused"，只能去翻 logs。连续接近上限时还要明确提醒"再驳回就停"。
            _gap = _gs.selfdrive_verify_gap(st)
            try:
                _streak = int(_sd.get("claim_reject_streak") or 0)
            except Exception:                                # noqa: BLE001
                _streak = 0
            if _gap:
                _tail = "（连续第 %d 次，达到上限会停止重试）" % _streak if _streak else ""
                lines.append("  [!!] 上次完成声明被驳回%s：%s"
                             % (_tail, _gap[:200]))
            elif _streak:
                lines.append("  连续驳回计数：%d（同一批缺失证据达到 3 次会停止重试）"
                             % _streak)
            _done_outs = [str(x) for x in (_sd.get("outputs_done") or [])
                          if str(x).strip()]
            if _done_outs:
                lines.append("  已确认落盘：%s" % "、".join(
                    x[:60] for x in _done_outs[-3:]))
    lines.append("  /goal resume 接着跑未完成的；/goal stop 主动停下")
    return "\n".join(lines)


def _ge_rounds() -> int:
    """自续轮数上限（读 config；取不到用引擎默认）。给 /goal status 显示用。"""
    try:
        from ...goal_mode import engine as _ge
        return int(_ge.selfdrive_max_rounds())
    except Exception:                                           # noqa: BLE001
        return 20


def _human_span(sec: float) -> str:
    sec = int(max(0, sec))
    if sec < 90:
        return "%d 秒" % sec
    if sec < 3600:
        return "%d 分钟" % (sec // 60)
    return "%d 小时 %d 分钟" % (sec // 3600, (sec % 3600) // 60)


def _age_text(updated: str):
    """把 "YYYY-MM-DD HH:MM:SS" 变成 ("HH:MM:SS（N 分钟前）", 秒数)。拿不到返回 None。"""
    s = str(updated or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%H:%M:%S"):
        try:
            t = time.mktime(time.strptime(s[:19], fmt))
            if fmt == "%H:%M:%S":
                t = time.mktime(time.localtime()[:3] + time.strptime(s, fmt)[3:])
            age = time.time() - t
            if age < -60:          # 时钟异常，不硬报负数
                return None
            return ("%s（%s前）" % (s[-8:] if len(s) >= 8 else s,
                                   _human_span(age)), max(0.0, age))
        except Exception:
            continue
    return None

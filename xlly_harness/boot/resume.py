"""重启自动接任务：服务启动时检查残留 journal，把中断的任务续上。

与 boot/journal.py 的分工：
  journal —— 只负责「记录 / 读取 / 清除」这一轮的落盘状态；
  resume  —— 只负责「判断该不该接 / 怎么接」。

续接做三件事：
1. 读残留 journal，按配置判断是否自动续接；
2. 把「原任务 + 中断点 + 避免重复破坏性操作」拼成一条新的用户消息；
3. 用原会话、原工作区重新投一轮（走 routes_chat.start，后台线程跑）。

安全阀：
- 续接次数超过 max_attempts（默认 3）就放弃，并推通知，避免死循环；
- 续接轮按非交互模式跑（interactive=False），ask_user 会秒回默认值，
  不会把无人值守的续接卡死；
- 全程 try 包裹，任何异常都不影响服务启动。
"""
import time

from .. import config
from . import journal
from ..quiet import note as _qnote


def _cfg():
    try:
        from .. import config_loader
        c = (config_loader.load() or {}).get("resume") or {}
    except Exception:
        c = {}
    return {
        "auto": bool(c.get("auto", True)),
        "max_attempts": int(c.get("max_attempts", 3) or 3),
        "interactive": bool(c.get("interactive", False)),
        "notify": bool(c.get("notify", True)),
        # [2026-11-03 P3-D-2] 真·步级注入开关：有合法 step_journal 时把中断前
        # 的消息回放进会话，否则自动退回 P3-B 的精确重放提示词。
        "inject_steps": bool(c.get("inject_steps", True)),
        "reconnect_timeout": float(c.get("reconnect_timeout", 180) or 180),
        "reconnect_interval": max(
            0.5, float(c.get("reconnect_interval", 2) or 2)),
    }


def _notify(title, content):
    try:
        import shutil
        import subprocess
        if not shutil.which("termux-notification"):
            return
        subprocess.run(
            ["termux-notification", "--title", title,
             "--content", str(content)[:400],
             "--id", "xlly-resume", "--priority", "high",
             "--group", "xlly"],
            check=False, timeout=10, capture_output=True, text=True)
    except Exception as _e:
        # 通知失败不影响续接本身
        _qnote(_e, "boot/resume.py:53")


def checkpoint_context(session=""):
    """取该会话最新「运行中」自动断点的现场；拿不到返回 {}。

    [2026-11-03 P3-B] 这是「精确重放」的素材：journal 只有步号和最后动作；
    断点（storage/task_checkpoint）里多了钉住结论、子任务状态和最近几条历史尾巴。
    拿不到/坏了都返回空，绝不影响续接本身。
    """
    try:
        from ..storage import task_checkpoint as cp
    except Exception:                                        # noqa: BLE001
        return {}
    try:
        sid = ""
        if session:
            try:
                sid = cp._autosave_target(str(session))
            except Exception:                                # noqa: BLE001
                sid = ""
        rec = cp.load(sid) if sid else None
        if not rec:
            for it in cp.listing(limit=50):
                if it.get("status") != "running":
                    continue
                r = cp.load(it.get("task_id") or "")
                if not r:
                    continue
                if not session or r.get("session") == session:
                    rec = r
                    break
        if not rec:
            return {}
        rec = dict(rec)
        rec["path"] = cp.path(rec.get("task_id") or "") or ""
        return rec
    except Exception:                                        # noqa: BLE001
        return {}


def build_prompt(d, attempt, max_attempts):
    """拼续接用的用户消息：把中断上下文交代清楚，重点是别重犯致命操作。

    [2026-11-03 P3-B] 精确重放：除 journal 的步号/最后动作外，再取该会话最新的
    自动断点，把钉住结论、子任务状态、最近历史尾巴写进提示词。

    **做不到真·「从第 N 步直接接着跑」**：主循环的 messages / tool 配对只活在
    进程内，逐步骤没有落盘；强行注入半截 history 会破坏 assistant/tool 配对。
    这里的边界是「把现场交给模型，让它先核对再推进」，不是伪造续跑。
    """
    text = (d.get("text") or "").strip()
    step = d.get("step") or 0
    last_tool = (d.get("last_tool") or "").strip()
    last_content = (d.get("last_content") or "").strip()
    lines = [
        f"[系统·自动续接 第 {attempt}/{max_attempts} 次]",
        "上一轮任务在运行中被强行中断（进程被硬杀，不是用户取消），"
        "系统已重启服务并自动接续。原任务如下：",
        "",
        text,
        "",
        f"中断前进到第 {step} 步。",
    ]
    if last_tool:
        lines.append(f"中断前最后一个动作：{last_tool}")
    if last_content:
        lines.append(f"中断前最后的输出片段：{last_content[:200]}")
    ck = checkpoint_context(d.get("session") or "")
    if ck:
        lines += ["", "断点现场（自动断点 %s）：" % (ck.get("task_id") or "?")]
        pins = ck.get("pins") or []
        if pins:
            lines.append("· 已钉住的关键结论："
                         + " ｜ ".join(str(p)[:80] for p in pins[:5]))
        subs = ck.get("subtasks") or []
        if subs:
            lines.append("· 子任务状态："
                         + "；".join("%s(%s)" % (s.get("title") or s.get("id"),
                                                 s.get("status"))
                                    for s in subs[:6]))
        tail = ck.get("history_tail") or []
        if tail:
            lines.append("· 断点前最后几步：")
            for m in tail[-4:]:
                if not isinstance(m, dict):
                    continue
                role = m.get("role") or "?"
                txt = str(m.get("content") or "").replace("\n", " ")[:120]
                if txt:
                    lines.append("  - %s：%s" % (role, txt))
        if ck.get("path"):
            lines.append("· 断点文件（含最近历史）：%s" % ck["path"])
    lines += [
        "",
        "续接要求：",
        "1. 先用只读命令确认当前实际状态（文件/进程/输出），别假设上次做完了；",
        "2. 跳过已经完成的步骤，只推进没做完的部分；",
        "3. 别再执行会把本进程杀掉的命令（如 pkill -f xlly / kill 自己的 pid）；",
        "   需要重启服务就调 restart_safely 工具，它会脱离进程组安全重启；",
        "4. 不要重新问需求，直接把任务做完，最后给一份完整总结。",
    ]
    if ck:
        lines.append("5. 断点里标为 done 的子任务不要重跑；断点与现场不符时，以现场为准。")
    return "\n".join(lines)


def step_injection(d):
    """真·步级注入素材：从 step_journal 回放该回合并校验。

    返回 (messages, why)：messages 非空表示可以做「上下文回放」；否则 why 说明
    为什么退回精确重放（没有日志 / 配对不合法 / 读失败）。
    """
    try:
        from ..storage import step_journal as SJ
    except Exception as e:                                   # noqa: BLE001
        return None, "日志模块不可用：%s" % e
    try:
        tid = str((d or {}).get("turn_id") or "")
        if not tid:
            return None, "回合日志没有 turn_id"
        got = SJ.load(tid)
        if not got.get("ok"):
            errs = got.get("errors") or ["没有可回放的消息"]
            return None, "日志不可用：" + "；".join(str(e) for e in errs[:2])
        msgs = list(got.get("messages") or [])
        if not msgs:
            return None, "日志为空"
        return msgs, ""
    except Exception as e:                                   # noqa: BLE001
        return None, "日志读取失败：%s" % e


def build_continue_prompt(d):
    """真·步级续跑用的短提示词：上下文已回放进会话，只需要「核对现场 + 接着干」。"""
    step = d.get("step") or 0
    lines = [
        "[系统·自动续接·上下文已回放]",
        "上一轮在运行时被强行中断。系统已把中断前这一回合的消息（含工具调用与结果）",
        "原样回放进本会话 —— 你现在看到的就是当时的现场。",
        "",
        f"中断发生在第 {step} 步之后。",
        "续接要求：",
        "1. 先只读核对现场（文件/进程/输出），别假设上一步已经完成；",
        "2. 从断点继续推进，已经完成的动作不要重跑；",
        "3. 别再执行会杀掉本进程的命令；需要重启服务就调 restart_safely；",
        "4. 直接干完并给完整总结，不要再问需求。",
    ]
    if d.get("last_tool"):
        lines.append("中断前最后一个动作：%s" % d["last_tool"])
    if d.get("last_content"):
        lines.append("中断前最后的输出：%s" % str(d["last_content"])[:160])
    return "\n".join(lines)


def _submit(text, session, workspace, interactive=False, attempt=0,
            messages=None):
    """在指定会话/工作区投一轮任务（后台线程）。返回 turn_id 或空串。

    尝试次数、交互开关都通过 payload 传给 turn，由 routes_chat 在
    回合开始时统一登记 journal —— 不在这里直接 journal.begin，
    否则会和回合自己的登记打架、把累加的次数冲成 0。
    """
    from ..state import STATE
    from ..server import routes_chat
    # 续接要落进「原会话」，所以先把全局态摆正，再投递
    if workspace:
        STATE["workspace"] = workspace
    if session:
        STATE["session"] = session
    payload = {
        "text": text,
        "session": session,
        "interactive": bool(interactive),
        # attempt 会一路带到 journal：保证「已续接几次」跨重启累计，
        # 到上限才停，不会无限续接
        "resume": {"attempt": int(attempt or 0), "orig_text": text},
        # [2026-11-03 P3-D-2] 真·步级续跑：中断前回放出来的消息，由 routes_chat
        # 在「读历史之后、记 graph_start 之前」注入（已通过配对校验）。
        "resume_messages": list(messages or []),
    }
    r = routes_chat.start(payload)
    if isinstance(r, tuple):
        r = r[0]
    return (r or {}).get("turn_id") or ""


def check_and_resume(force=False, verbose=True):
    """服务启动后调用一次：发现残留任务就自动续接。

    force=True 时忽略「自动开关」和「尝试上限」（供手动 resume_now 用）。
    返回 {"resumed": bool, "reason": str, ...}
    """
    try:
        d = journal.pending()
    except Exception as e:
        return {"resumed": False, "reason": f"读取 journal 失败：{e}"}

    if not d:
        return {"resumed": False, "reason": "没有残留任务"}

    cfg = _cfg()
    if not cfg["auto"] and not force:
        journal.clear()
        return {"resumed": False, "reason": "自动续接已关闭（resume.auto=false）"}

    attempt = int(d.get("attempt") or 0)
    max_attempts = cfg["max_attempts"]
    if attempt >= max_attempts and not force:
        journal.clear()
        msg = (f"任务「{(d.get('text') or '')[:60]}」连续中断 {attempt} 次，"
               f"已停止自动续接，请手动检查。")
        if cfg["notify"]:
            _notify("XLLY 放弃自动续接", msg)
        if verbose:
            print(f"  [resume] {msg}")
        return {"resumed": False, "reason": "超过最大续接次数",
                "attempt": attempt, "task": d.get("text", "")}

    need = attempt + 1
    prompt = build_prompt(d, need, max_attempts)
    injected = None
    mode = "replay"
    why = ""
    if cfg.get("inject_steps", True):
        injected, why = step_injection(d)
        if injected:
            prompt = build_continue_prompt(d)
            mode = "inject"
    try:
        tid = _submit(prompt, d.get("session"), d.get("workspace"),
                      interactive=cfg["interactive"], attempt=need,
                      messages=injected)
    except Exception as e:
        return {"resumed": False, "reason": f"投递失败：{e}"}

    if not tid:
        return {"resumed": False, "reason": "投递未返回 turn_id"}

    if cfg["notify"]:
        how = ("回放 %d 条消息" % len(injected)) if mode == "inject" else "精确重放"
        _notify("XLLY 已自动续接任务",
                f"第 {need}/{max_attempts} 次续接（{how}）："
                f"{(d.get('text') or '')[:80]}")
    if verbose:
        print(f"  [resume] 已自动续接第 {need}/{max_attempts} 次（{mode}）："
              f"{(d.get('text') or '')[:60]}")
        if why:
            print(f"  [resume] 没做上下文回放：{why}")
    return {"resumed": True, "turn_id": tid, "attempt": need, "mode": mode,
            "injected": len(injected or []), "inject_skipped": why,
            "session": d.get("session"), "workspace": d.get("workspace"),
            "task": d.get("text", "")}


def status():
    """查看当前待续接状态（供工具展示）。"""
    d = journal.pending()
    cfg = _cfg()
    return {"pending": journal.describe(d) if d else "",
            "raw": d, "config": cfg}


def cancel():
    """放弃自动续接：清掉残留标记。"""
    had = journal.pending() is not None
    journal.clear()
    return had


# ═══════════════════════════════════════════════════════════
# 重连等待：有未完成工作时，等新服务接上再继续
# ═══════════════════════════════════════════════════════════
# 需求背景：agent 自己发起的重启（restart_safely / 自杀保护改写）会让旧进程
# 马上被替换。这时如果放任它正常收尾，回合就以「完成」结束——可活其实没干完。
# 所以：只要检测到「还有未完成的工作」，就先原地停住等新服务重连；连上就继续。

# 续接提示词的指纹：用来识别「这一轮本身就是续接轮」，避免无限续接
WRAP_KEY = "[系统·自动续接"


def is_resume_prompt(text):
    """这一轮是不是「自动续接」轮（续接提示词由本模块 build_prompt 生成）。"""
    return WRAP_KEY in str(text or "")


def _port():
    try:
        from .. import config_loader
        cfg = config_loader.load() or {}
        return int(((cfg.get("server") or {}).get("port")) or 8765)
    except Exception:
        return 8765


def server_alive(timeout=1.5):
    """本机 xlly 服务是否已经起来（不依赖任何状态，直接探活）。"""
    import urllib.request
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{_port()}/v1/status")
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def wait_for_service(timeout=None, interval=None):
    """有未完成工作时，在这里等新服务重连上来再继续。

    返回 {"ok": bool, "waited": 秒, "reason": str}
    """
    cfg = _cfg()
    if timeout is None:
        timeout = float(cfg.get("reconnect_timeout", 180) or 180)
    if interval is None:
        interval = max(0.5, float(cfg.get("reconnect_interval", 2) or 2))
    t0 = time.time()
    # 先给旧进程一点时间退场，免得刚探就命中「还没死」的旧服务
    time.sleep(min(1.5, interval))
    while time.time() - t0 < timeout:
        if server_alive():
            return {"ok": True, "waited": round(time.time() - t0, 1),
                    "reason": "服务已重连"}
        time.sleep(interval)
    return {"ok": False, "waited": round(time.time() - t0, 1),
            "reason": "等待重连超时"}


def request_reconnect():
    """挂上「本轮要重启」的标记（自杀保护改写前、restart_safely 调用时）。"""
    try:
        from ..state import STATE
        STATE["_pending_resume"] = True
        return True
    except Exception:
        return False


def sync_progress():
    """旧回合用它判断：继续等，还是可以交棒了。

    返回 "wait" / "stop"：
      - 标记没了 / 状态不是 running  -> stop（活已经有人干完了）
      - 标记还在但 pid 换了进程      -> stop（新服务已经接管这轮任务）
      - 标记还在且就是本进程         -> wait（活没干完，继续等重连）
    """
    import os as _os
    d = journal.read()
    if not d or d.get("status") != "running":
        return "stop"
    if int(d.get("pid") or 0) != _os.getpid():
        return "stop"
    return "wait"


_RETRY_MARK = "reconnect_retry.mark"
# 看门狗最多重试几次（防止「一启动就崩」时无限重启）
_MAX_RETRIES = 3


def spawn_retry_watchdog(after=40, interval=2.0):
    """起一个脱离进程组的看门狗：等一会儿还没等到服务，就再拉一次。

    为什么要它：agent 自己重启自己时，旧进程马上会没。如果重启脚本没把新
    服务拉起来（改坏了代码、端口被占、被系统回收），就没人管了——任务会
    永远停在那里。这个看门狗活在新会话里，不受旧进程死活影响，兜住这种
    情况：到点还没服务，就自己再跑一次重启脚本（最多 3 次）。

    返回 True 表示已经安排（或已有一个在跑），False 表示本次不安排。
    """
    import os
    import subprocess
    import sys

    # [2026-10-02 W1] 平台适配层拿端口与投递方式，本函数不再有平台字面量。
    try:
        from ..platforms import get_platform_adapter
        adapter = get_platform_adapter()
    except Exception:
        return False

    try:
        d = os.path.join(config.ROOT_DIR, _RETRY_MARK)
        # 去重：最近 5 分钟内已经安排过就不再安排，避免多次重启叠一堆看门狗
        if os.path.exists(d) and time.time() - os.path.getmtime(d) < 300:
            return False
        with open(d, "w", encoding="utf-8") as f:
            f.write(str(time.time()))
    except Exception as _e:
        # 去重标记写不出来也照常安排：多一个看门狗比没人兜底强
        _qnote(_e, "boot/resume.py:305")

    # 内嵌代码里**没有**任何平台假设：
    #   - 端口来自 ad.get_port()（配置优先）
    #   - 重启动作来自 ad.spawn_restart()（POSIX 走 setsid+nohup，
    #     Windows 走独立新进程，具体由适配层决定）
    # 原实现这里写死了 ~/xlly-harness/restart_server.sh 并 Popen(['bash', ...])，
    # 在 Windows 与便携盘（项目不在 HOME）两种场景下都必然失败。
    code = (
        "import sys, time, urllib.request\n"
        "from xlly_harness.platforms import get_platform_adapter\n"
        "ad = get_platform_adapter()\n"
        "port = ad.get_port()\n"
        f"deadline = time.time() + {float(after)}\n"
        "def alive():\n"
        "    try:\n"
        "        urllib.request.urlopen(\n"
        "            'http://127.0.0.1:%d/v1/status' % port, timeout=2)\n"
        "        return True\n"
        "    except Exception:\n"
        "        return False\n"
        "while time.time() < deadline:\n"
        "    if alive():\n"
        "        sys.exit(0)\n"
        f"    time.sleep({float(interval)})\n"
        f"for _ in range({_MAX_RETRIES}):\n"
        "    ok, _msg = ad.spawn_restart()\n"
        "    if not ok:\n"
        "        sys.exit(1)\n"
        "    for _ in range(40):\n"
        "        time.sleep(2)\n"
        "        if alive():\n"
        "            sys.exit(0)\n"
    )
    try:
        kw = dict(adapter.background_kwargs())          # POSIX: 新会话；Win: 独立进程组
        kw.update(env=adapter.env_for_child(),          # XLLY_DATA/PYTHONPATH 钉死
                  cwd=adapter.get_agent_dir(),
                  stdout=subprocess.DEVNULL,
                  stderr=subprocess.DEVNULL,
                  stdin=subprocess.DEVNULL)
        subprocess.Popen([sys.executable, "-c", code], **kw)
        return True
    except Exception:
        return False

# -*- coding: utf-8 -*-
"""多架构：/arch 列表、选择、本地/钩子询问与运行。

本文件由 cli/slash_commands.py 按域切出；对外符号仍经主文件重导出。
"""

from ...quiet import note as _qnote
from ...ui import C

from .agents import (
    _agents_command,
    _fleet_command,
)

from .common import (
    _UNHANDLED,
    _unquote_arg,
)

from .goal_progress import (
    _goal_progress,
)


def _arch_history(status):
    """取当前会话最近的消息作为架构运行的 history（拿不到就给空表）。

    架构的 ReAct 子循环需要"有上下文"—— 跟 main 循环同一份历史来源，
    但**用副本**：架构运行是"旁路回合"，不该把它的内部轨迹写回会话历史。
    """
    try:
        from ...storage import sessions as _ss
        from ...state import STATE
        st = status if isinstance(status, dict) else {}
        ws = st.get("workspace") or STATE.get("workspace") or "default"
        sn = st.get("session") or STATE.get("session") or "default"
        return list(_ss.load(workspace=ws, session=sn) or [])
    except Exception:
        return []


def _fmt_arch_list() -> str:
    from ...arch import current_name as _cur, list_archs as _ls
    cur = _cur()
    lines = ["  当前架构：%s" % cur, ""]
    for a in _ls():
        mark = "●" if a["name"] == cur else "○"
        lines.append("  %s %-13s %s" % (mark, a["name"], a["desc"]))
        lim = a.get("limits") or {}
        lines.append("      %s轮次 %s｜token %s" % (
            " " * 11, lim.get("max_rounds", "-"), lim.get("max_tokens", "-")))
    lines.append("")
    lines.append("  用法：/arch <名字> \"目标\"（跑一次）｜/arch <名字>（设为当前）"
                 "｜/arch reset（回默认）")
    lines.append("  与模式叠加：/plan /arch debate \"目标\" —— 模式先拦截，架构再决定怎么跑")
    return "\n".join(lines)


def _arch_ask_local(question, options, timeout=None):
    """本地提问：**原生弹窗优先**，退回终端 input()；拿不到答案返回空串。

    为什么弹窗优先：TUI/REPL 自己也在抢输入焦点，`tools/dialogs` 就是为这个场景写的
    （Windows WinForms / Linux zenity / macOS osascript / Termux 弹窗）。
    为什么要有它：[2026-10-11 实测] 架构侧跑时若没有提问通道，`run_shell` 一旦命中
    开发方向规则就直接被保守拒绝（"无交互通道 -> 拒绝"），用户看到满屏被拒，
    `/arch xlly` 等于**用不了**。
    """
    opts = [str(x) for x in (options or []) if str(x).strip()]
    try:
        from ...tools import dialogs as _dlg
        r = _dlg.ask_dialog(question, options=opts or None,
                            default=(opts[0] if opts else ""),
                            title="XLLY 需要你拍板",
                            timeout=int(timeout or 0) or 0)
        s = str(r or "")
        for o in opts:            # 弹窗回的是一句话（如"[ok] 用户选择：批准"），要还原成选项
            if o and o in s:
                return o
        if s and not s.startswith("[xx]"):
            return s
    except Exception as _e:                                            # noqa: BLE001
        _qnote(_e, "cli/slash_commands.py:750")
    try:
        hint = ("　选项：" + " ｜ ".join(opts)) if opts else ""
        print(f"{C.YELLOW}[需要你拍板] {question}{C.RESET}{hint}", flush=True)
        return input("你的回答> ").strip()
    except Exception:                                            # noqa: BLE001
        return ""


def _arch_ask_hook(progress=None):
    """架构运行的 hook：进度照常转给 on_step，`ask_user` 就地交给用户拍板。

    答案经 `ask_tools.submit_answer()` 唤醒等待中的调用方（同一进程内的全局信箱）。
    """
    def _h(event, data):
        if progress is not None:
            try:
                progress(event, data)
            except Exception as _e:                                    # noqa: BLE001
                _qnote(_e, "cli/slash_commands.py:769")
        if str(event) != "ask_user":
            return
        payload = data if isinstance(data, dict) else {}
        q = str(payload.get("question") or "").strip()
        if not q:
            return
        ans = _arch_ask_local(q, payload.get("options") or [], payload.get("timeout"))
        try:
            from ...tools import ask_tools as _ask
            _ask.submit_answer(ans or "")
        except Exception as _e:                                        # noqa: BLE001
            _qnote(_e, "cli/slash_commands.py:781")
    return _h


def _arch_run_goal(arch_name: str, goal: str, status=None) -> str:
    """按指定架构跑一个目标，并打印可核对的收尾（架构/轮次/token/来源/耗时）。"""
    from ...arch import ArchContext, get_arch, run_arch
    arch = get_arch(arch_name)
    _ev = _goal_progress()          # 复用目标模式的进度回调（同一套事件）
    print(f"{C.DIM}架构 {arch.name}：{arch.desc}{C.RESET}")
    # [2026-10-11 修] 交互性按"本进程是不是真终端"判定，并装上提问通道：
    #   · 有终端 -> interactive=True + _arch_ask_hook：需要审批的动作能问到人；
    #   · 管道/无人值守 -> False：保持保守语义（审批即拒绝），并如实说一句。
    _tty = False
    try:
        import sys as _sys
        _tty = bool(_sys.stdin.isatty())
    except Exception:                                            # noqa: BLE001
        _tty = False
    if not _tty:
        print(f"{C.DIM}（没有交互终端：需要审批的动作会被保守拒绝；"
              f"要让它能问，请在真终端里跑）{C.RESET}")
    ctx = ArchContext(goal=goal, history=_arch_history(status), on_step=_ev,
                      hook=_arch_ask_hook(), interactive=_tty)
    try:
        res = run_arch(arch.name, goal, ctx=ctx)
    except KeyboardInterrupt:
        print(f"{C.YELLOW}[!!] 已中断（架构 {arch.name}）{C.RESET}")
        return ""
    except Exception as e:                                   # noqa: BLE001
        print(f"{C.RED}[!!] 架构 {arch.name} 失败：{type(e).__name__}: {e}{C.RESET}")
        return ""
    head = (f"{C.GREEN if res.get('ok') else C.YELLOW}"
            f"[{'ok' if res.get('ok') else '!!'}] 架构 {res.get('arch')}"
            f"｜轮次 {res.get('rounds')}｜token {res.get('tokens')}"
            f"（{res.get('usage_source')}）｜{res.get('elapsed')}s"
            f"{C.RESET}")
    if res.get("reason"):
        head += f"　{res['reason'][:160]}"
    return head + "\n" + str(res.get("output") or "")


def _arch_command(arg: str, status=None) -> str:
    """`/arch` 的实现：查/设/跑/重置。"""
    try:
        from ...arch import current_name as _cur, list_archs as _ls
        from ...arch import set_sticky as _set, clear_sticky as _clear
    except Exception as e:                                   # noqa: BLE001
        return f"{C.RED}[!!] 架构层不可用：{e}{C.RESET}"
    body = str(arg or "").strip()
    if not body:
        return _fmt_arch_list()
    head, _, tail = body.partition(" ")
    name = head.strip().lower()
    tail = _unquote_arg(tail.strip())

    if name in ("reset", "default", "默认"):
        got = _clear()
        return f"{C.GREEN}[ok] 架构已回默认：{got}{C.RESET}"
    if name in ("list", "列表", "?"):
        return _fmt_arch_list()
    if name not in [a["name"] for a in _ls()]:
        return (f"{C.YELLOW}[!!] 没有这个架构：{name}{C.RESET}\n"
                + _fmt_arch_list())
    got = _set(name)
    if not tail:
        return f"{C.GREEN}[ok] 当前架构 = {got}{C.RESET}（下次 /arch 或模式叠加时生效）"
    print(f"{C.DIM}架构已设为 {got}，现在按它跑这次目标{C.RESET}")
    return _arch_run_goal(got, tail, status)


def _slash_arch_cmds(op, line, status):
    """`/arch`、`/agents`（含别名）、`/fleet`：架构与跨设备观测入口。"""
    if op == "/arch":
        # [2026-10-11 新增·多架构] 查看 / 选择 / 直接按架构跑一个目标。
        # 这一步**不经过** modes 的拦截逻辑（它不是模式），但模式叠加写法
        # `/plan /arch debate "x"` 会在上面被摘掉 /arch 段落，落到 plan 分支。
        _aarg = line.split(maxsplit=1)[1].strip() if len(line.split(maxsplit=1)) > 1 else ""
        print(_arch_command(_aarg, status))
        return None
    if op in ("/agents", "/lang", "/peers", "/agentlang", "/agentslang"):
        # [2026-10-11 新增] agent's lang：跨设备 agent 互联（设置里的「agents 组」）
        _larg = line.split(maxsplit=1)[1].strip() if len(line.split(maxsplit=1)) > 1 else ""
        print(_agents_command(_larg))
        return None
    if op == "/fleet":
        # [2026-10-17 新增·v2 M3] 编队观测：一屏看全队 + 跨设备轨迹合并（设计稿 §5.3）
        _farg = line.split(maxsplit=1)[1].strip() if len(line.split(maxsplit=1)) > 1 else ""
        print(_fleet_command(_farg))
        return None
    return _UNHANDLED

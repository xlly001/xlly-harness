# -*- coding: utf-8 -*-
"""团队、计划与审批：/team /plan /approve /reject。

本文件由 cli/slash_commands.py 按域切出；对外符号仍经主文件重导出。
"""

from ...quiet import note as _qnote
from ...ui import C

from .arch import (
    _arch_run_goal,
)

from .common import (
    _UNHANDLED,
    _unquote_arg,
)

from .goal_ledger import (
    _fmt_goal_result,
)

from .goal_progress import (
    _beat_stop,
    _goal_context,
    _goal_interrupted,
    _goal_progress,
    _goal_start_hint,
    _stop_server_engine,
    _team_progress,
)


def _slash_team_cmd(op, line, client):
    """`/team`：专家团运行 / 续跑 / 状态 / 停止 / 丢弃。"""
    if op != "/team":
        return _UNHANDLED
    # [2026-10-02 Expert Team Mode] 专家团入口。
    # 用法：/team "复杂目标" ｜ /team resume ｜ /team status
    # [2026-10-09] 加断点续跑：每跑完一位专家就落盘，中断不再等于全丢。
    _arg = _unquote_arg(
        line.split(maxsplit=1)[1].strip() if len(line.split(maxsplit=1)) > 1 else "")
    _head = _arg.split(maxsplit=1)[0] if _arg else ""
    from ...agents.team_engine import (run_team, format_report,
                                      resume_team, team_status_text)
    if _head in ("resume", "continue", "续跑"):
        print(f"{C.DIM}专家团：从断点续跑（跳过已完成的专家）…{C.RESET}")
        try:
            _res = resume_team(on_stage=_team_progress)
        except KeyboardInterrupt:
            print(f"{C.YELLOW}[!!] 已中断{C.RESET}")
            print(f"{C.DIM}进度都在盘上，再输 /team resume 可接着跑{C.RESET}")
            return None
        except Exception as _e:
            print(f"{C.RED}[!!] 续跑失败：{_e}{C.RESET}")
            return None
        print(format_report(_res))
        return None
    if _head in ("status", "状态", "进度"):
        print(team_status_text())
        return None
    # [2026-10-16 新增] /team stop：与 /goal stop 同一套（先问服务端接口，
    # 问不到就如实说明）。前台跑着的专家团仍按 Ctrl+C 停 —— 这条命令够不到它。
    if _head in ("stop", "kill", "停止", "停"):
        _ok, _why = _stop_server_engine(client)
        if _ok:
            print(f"{C.GREEN}[ok] {_why}{C.RESET}")
            print(f"{C.DIM}已完成的专家产出保留在 team_state，"
                  f"可 /team resume 接着跑{C.RESET}")
        else:
            print(f"{C.YELLOW}[!] 没能停下：{_why}{C.RESET}")
            print(f"{C.DIM}若专家团是在**本终端前台**跑的，请按 Ctrl+C；"
                  f"停下后可 /team resume 续跑{C.RESET}")
        return None
    # [2026-10-16 新增] /team reset：丢弃上轮未跑完的进度。
    # 由来：`team_engine.clear_team_state()`（删 team_state 文件）**零调用** ——
    # 想甩掉一次跑歪的实验只能手动去删文件，否则 `/team resume` 会接着它继续。
    # 这里只做"明确由用户发起的丢弃"，不碰其它语义；先看有没有可清的，再动手，
    # **没有就说没有**（不做"假装清掉了"的成功）。
    if _head in ("reset", "clear", "丢弃", "重置", "清空"):
        from ...agents import team_engine as _te
        _before = _te.load_team_state() or {}
        if not _before:
            print(f"{C.DIM}没有可清的专家团进度（team_state 本来就是空的）{C.RESET}")
            return None
        _te.clear_team_state()
        _after = _te.load_team_state() or {}
        if _after:
            print(f"{C.RED}[!!] 清进度失败：team_state 还在{C.RESET}")
            return None
        _steps = len(_before.get("experts") or _before.get("results") or []) or 0
        print(f"{C.GREEN}[ok] 已丢弃上轮专家团进度{C.RESET}"
              f"（原有 {_steps} 位专家的产出记录）")
        print(f"{C.DIM}/team resume 不会再接上它；要重新跑就 /team \"目标\"{C.RESET}")
        return None
    if not _arg:
        print(f"{C.YELLOW}[!!] 用法：/team \"复杂目标\"（跑一轮）"
              f"｜/team resume（接着上次没跑完的）"
              f"｜/team status（看上轮进度）"
              f"｜/team stop（停下服务端在跑的那一轮）"
              f"｜/team reset（丢弃上轮进度）{C.RESET}")
        return None
    print(f"{C.DIM}专家团启动：架构师拆解 -> 编码 x 测试 -> 审查 -> 汇总…{C.RESET}")
    print(f"{C.DIM}提示：每位专家都要调模型+跑工具，可能要几分钟；"
          f"终端会逐位报进度，中断后可 /team resume 接着跑{C.RESET}")
    try:
        _res = run_team(_arg, on_stage=_team_progress)
    except KeyboardInterrupt:
        print(f"{C.YELLOW}[!!] 已中断{C.RESET}")
        print(f"{C.DIM}已完成的部分已落盘（架构师方案 + 本轮已完成的专家），"
              f"输 /team resume 可接着跑{C.RESET}")
        return None
    except Exception as _e:
        print(f"{C.RED}[!!] 专家团运行失败：{_e}{C.RESET}")
        return None
    print(format_report(_res))
    return None


def _slash_plan_cmd(op, line):
    """`/plan`：计划模式（拦截写操作，落盘待批准，再产出计划）。"""
    if op != "/plan":
        return _UNHANDLED
    # [2026-10-02 模块化多模式] 计划模式：拦截写操作，先读先规划，等 /approve。
    # [2026-10-09 修] 用 route(**整行**) 解析，而不是自己拼 "/plan 目标"：
    # 叠加写法 `/plan /team /goal "x"` 里，team/goal 原来在解析这一步就被
    # 丢掉了，mode_state 只剩 ["plan"]，/approve 批准后自然不知道该跑什么
    # （只打印一句「仅计划模式」）。整行解析才能把完整 modes 落盘。
    from ...modes import state as _ms
    from ...modes.router import route as _route
    _r = _route(line)
    _goal = (_r.get("rest") or "").strip()
    if not _goal:
        print(f"{C.YELLOW}[!!] 用法：/plan \"目标\"{C.RESET}")
        return None
    # [2026-10-09 修] 先把"待批准+plan"落盘，**再**去规划：写操作闸门
    # （tools/registry._mode_gate）看的就是这个状态，晚一步落盘就等于
    # 规划阶段那一小段没有任何拦截。
    _st = _ms.load_mode_state()
    _st.update({"modes": _r["modes"], "phase": "planning",
                "goal": _goal, "plan": "", "awaiting_approval": True})
    _ms.save_mode_state(_st)
    # 规划者手里的写工具直接摘掉（执行层还有全局闸门，这里是更早更明确的信号）
    _allowed = None
    try:
        from ...tools import ensure_loaded
        ensure_loaded()
        from ...tools.registry import list_names as _ln
        from ...modes.mode_registry import WRITE_TOOLS as _WT
        _cand = [n for n in _ln() if n not in _WT]
        if len(_cand) > 10:                 # 拿不到工具表就别限制（宁可放开也不锁死）
            _allowed = _cand
    except Exception as _e:                              # noqa: BLE001
        _qnote(_e, "cli/slash_commands:plan_allowed")
    from ...agents.orchestrator import run_one as _ron
    print(f"{C.DIM}计划模式：先读现状再规划（写操作已拦截，"
          f"/approve 之前不会真的改文件）…{C.RESET}")
    try:
        _, _plan = _ron({"id": "plan", "role": "planner",
                         "allowed_tools": _allowed,
                         "task": "为下面目标产出一份结构化实施计划"
                                 "（目标/现状/步骤清单/风险），不要修改任何文件：\n" + _goal})
    except Exception as _e:
        _st.update({"phase": "idle", "awaiting_approval": False})
        _ms.save_mode_state(_st)
        print(f"{C.RED}[!!] 生成计划失败：{_e}{C.RESET}")
        return None
    _st.update({"phase": "awaiting_approval", "plan": _plan,
                "awaiting_approval": True})
    _ms.save_mode_state(_st)
    print(_plan)
    _after = [m for m in (_r.get("modes") or []) if m != "plan"]
    if _after:
        # 别再说空话：明确告诉用户批准之后会依次跑哪些模式
        print(f"{C.DIM}批准后将继续执行：{' -> '.join(_after)}{C.RESET}")
    print(f"{C.YELLOW}输入 /approve 批准后执行，/reject 放弃"
          f"（在此之前写文件会被真拦下）{C.RESET}")
    return None


def _slash_approve_cmd(op, status):
    """`/approve` 批准后按模式栈顺序执行；`/reject` 放弃待批准计划。"""
    if op == "/approve":
        from ...modes import state as _ms
        _st = _ms.load_mode_state()
        if not _st.get("awaiting_approval"):
            print(f"{C.DIM}[..] 当前没有待批准的计划{C.RESET}")
            return None
        _st["awaiting_approval"] = False
        _st["phase"] = "executing"
        _ms.save_mode_state(_st)
        print(f"{C.GREEN}[ok] 计划已批准，进入执行{C.RESET}")
        _goal = _st.get("goal", "")
        if not _goal:
            return None
        # [2026-10-09] 目标模式不再有"待确认"这一档（它是"不达目标不停"，
        # 确认门属于 /plan）。旧状态文件里可能还留着 goal_steps，直接清掉。
        if _st.get("goal_steps"):
            _st["goal_steps"] = []
            _ms.save_mode_state(_st)
        # [2026-10-09 修] 原来批准后**无条件只跑 team**：/plan /goal "x" 里
        # 的 goal 被静默丢掉，`批准后将继续执行 goal` 是句空承诺。
        # 现在按 mode_state 里记的 modes（plan 之后的部分）依次真执行。
        _after = [m for m in (_st.get("modes") or []) if m != "plan"]
        if not _after:
            print(f"{C.DIM}[..] 仅计划模式，没有后续模式要跑{C.RESET}")
            _st["phase"] = "done"
            _ms.save_mode_state(_st)
            return None
        print(f"{C.DIM}[模式叠加] 按顺序执行：{' -> '.join(_after)}{C.RESET}")
        for _m in _after:
            if _m == "team":
                from ...agents.team_engine import run_team as _rt, format_report as _fr
                print(f"{C.DIM}[模式叠加] 执行专家团…{C.RESET}")
                try:
                    print(_fr(_rt(_goal, on_stage=_team_progress)))
                except Exception as _e:
                    print(f"{C.RED}[!!] 专家团失败：{_e}{C.RESET}")
            elif _m == "goal":
                # [2026-10-11 新增·多架构] 模式先拦截（批准门已经过了），
                # 接下来"怎么跑"交给架构层：选了非 react 架构就按它跑；
                # 没选（默认 react）走原路 —— 逐字节不变。
                _arch_now = "react"
                try:
                    from ...arch import current_name as _cn
                    _arch_now = _cn()
                except Exception:
                    _arch_now = "react"
                if _arch_now != "react":
                    _plan_note = ("用户已批准的计划（请据此执行）：\n" + (_st.get("plan") or "")) \
                        if _st.get("plan") else ""
                    _goal_txt = _goal + (("\n\n" + _plan_note) if _plan_note else "")
                    try:
                        print(_arch_run_goal(_arch_now, _goal_txt, status))
                    except KeyboardInterrupt:
                        print(_goal_interrupted())
                        return None
                    continue
                from ...goal_mode import run as _rg2
                # [2026-10-09 修] 把用户**批准过的那份计划**作为规划背景带上：
                # 原来批准完就把计划丢了、目标引擎从零重新拆解，"批准"等于白批。
                _pctx = "\n".join(x for x in [
                    _goal_context(status),
                    ("用户已批准的计划（请据此执行，不要另起炉灶）：\n"
                     + (_st.get("plan") or "")) if _st.get("plan") else "",
                ] if x)
                print(f"{C.DIM}目标模式：拆解并循环执行，直到达成或触发熔断…{C.RESET}")
                print(_goal_start_hint())
                try:
                    _res2 = _rg2(_goal, on_event=_goal_progress(), context=_pctx)
                except KeyboardInterrupt:
                    print(_goal_interrupted())
                    return None
                except Exception as _e:
                    print(f"{C.RED}[!!] 目标模式失败：{_e}{C.RESET}")
                    continue
                finally:
                    _beat_stop()
                print(_fmt_goal_result(_res2))
            else:
                print(f"{C.DIM}[..] 跳过未知模式 {_m}{C.RESET}")
        _st["phase"] = "done"
        _st["goal_steps"] = []
        _ms.save_mode_state(_st)
        return None
    if op == "/reject":
        # [2026-10-02 P3] 放弃待批准的计划 / [2026-10-09] 也包括待确认的目标理解。
        from ...modes import state as _ms
        _st = _ms.load_mode_state()
        if not _st.get("awaiting_approval"):
            print(f"{C.DIM}[..] 当前没有待批准的计划{C.RESET}")
            return None
        _st["awaiting_approval"] = False
        _st["phase"] = "rejected"
        _st["plan"] = ""
        _st["goal_steps"] = []
        _st["goal_extra"] = ""
        _ms.save_mode_state(_st)
        print(f"{C.YELLOW}[..] 计划已放弃{C.RESET}")
        return None
    return _UNHANDLED

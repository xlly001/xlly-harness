# -*- coding: utf-8 -*-
"""`/goal` 子命令解析、查询分支、启动入口。

本文件由 cli/slash_commands.py 按域切出；对外符号仍经主文件重导出。
"""

from ...ui import C

from .common import (
    _UNHANDLED,
    _unquote_arg,
)

from .goal_ledger import (
    _fmt_goal_result,
    _goal_anchor,
    _goal_export,
    _goal_ledger,
    _goal_reset,
    _goal_timeline,
    _goal_verify,
)

from .goal_progress import (
    _beat_stop,
    _goal_context,
    _goal_interrupted,
    _goal_progress,
    _goal_status,
    _stop_server_engine,
)

from .goal_run import (
    _goal_exec,
    _goal_selfdrive,
)


def _slash_goal_queries(_arg, _head, client, status):
    """`/goal` 的查询/控制子命令（resume/status/ledger/…/stop/用法）。

    返回 `_UNHANDLED` 表示「不是查询子命令」，交回调用方继续走真正的
    目标执行路径（自续或理解-执行）。
    """
    # [2026-10-02 模块化多模式] 目标模式：不限步循环直到达成或熔断。
    # [2026-10-09 定稿] 用户澄清了语义：**goal 模式是不达目标就不停止**。
    # 所以「目标理解」只作为第一段展示（先理解、再继续），**不设确认门** ——
    # 设了门就成了 /plan（plan 才是"先给方案等批准"）。
    # `/goal!` 保留为同义写法（老习惯，不影响行为）。

    # resume：断点续跑。**先看盘上是哪种模式**——自续目标必须走自续，
    # 否则 `resume_goal` 会去 load 一个没有 steps 的自续目标、立刻又落回
    # PAUSED（实测表现就是"resume 没用"）。
    if _head in ("resume", "continue", "续跑"):
        from ...goal_mode import engine as _ge
        if _ge.selfdrive_resumable():
            print(f"{C.DIM}目标模式（自续）：接着上次的目标继续跑…{C.RESET}")
            try:
                _res = _goal_selfdrive(client, "", status=status,
                                       resume=True)
            except KeyboardInterrupt:
                print(_goal_interrupted("（续跑）"))
                return None
            except Exception as _e:
                print(f"{C.RED}[!!] 续跑失败：{_e}{C.RESET}")
                return None
            print(_fmt_goal_result(_res))
            return None
        from ...goal_mode import resume as _rsg
        print(f"{C.DIM}目标模式：从断点续跑…{C.RESET}")
        try:
            _res = _rsg(on_event=_goal_progress())
        except KeyboardInterrupt:
            print(_goal_interrupted("（续跑）"))
            return None
        except Exception as _e:
            print(f"{C.RED}[!!] 续跑失败：{_e}{C.RESET}")
            return None
        finally:
            _beat_stop()
        print(_fmt_goal_result(_res))
        return None

    # status / list：看进度（不等它跑完也能查，中断后尤其有用）
    if _head in ("status", "list", "状态", "列表", "进度"):
        _rest = _arg[len(_head):].strip()
        if _head in ("list", "列表"):
            _rest = "list"
        print(_goal_status(_rest))
        return None

    # ledger：看 run 账本（token 明细 + 用量来源 + 闸门/换路 + 能否声称已验证）
    if _head in ("ledger", "账本", "run", "runs"):
        _rest = _arg[len(_head):].strip()
        print(_goal_ledger(_rest))
        return None

    # verify：校验 runlog 哈希链（"这份日志有没有被改过"）
    if _head in ("verify", "校验", "hash", "runlog"):
        _rest = _arg[len(_head):].strip()
        print(_goal_verify(_rest))
        return None

    # export：导出取证包（账本 + 哈希链日志 + 校验结论 + 每个文件 sha256）
    if _head in ("export", "导出", "bundle", "evidence"):
        _rest = _arg[len(_head):].strip()
        print(_goal_export(_rest))
        return None

    # anchor：给账本哈希链打锚点（防"整条链被重造"）
    if _head in ("anchor", "锚点", "seal"):
        _rest = _arg[len(_head):].strip()
        print(_goal_anchor(_rest))
        return None

    # timeline：它到底经历了什么（history + 逐轮记录合成一条时间线）
    if _head in ("timeline", "时间线", "history", "历史"):
        _rest = _arg[len(_head):].strip()
        print(_goal_timeline(_rest))
        return None

    # reset：丢弃当前目标（不删账本/日志；引擎在跑时拒绝）
    if _head in ("reset", "clear", "丢弃", "重置", "清空"):
        _rest = _arg[len(_head):].strip()
        print(_goal_reset(_rest))
        return None

    # stop：主动停下。**先问服务端**（Web 控制台起的引擎只有这个接口能停），
    # 问不到就如实说"没确认到"，绝不再代替它宣布"已停下"。本地标记照旧做兜底。
    if _head in ("stop", "kill", "停止", "停"):
        _ok, _why = _stop_server_engine(client)
        if _ok:
            print(f"{C.GREEN}[ok] {_why}{C.RESET}")
        else:
            print(f"{C.YELLOW}[!] 没能确认服务端已停：{_why}{C.RESET}")
        from ...goal_mode import mark_interrupted as _mi
        _res = _mi("用户主动停止（/goal stop）")
        if isinstance(_res, dict) and _res.get("ok") is False:
            print(f"{C.DIM}本地状态未改动：{_res.get('reason', '')}{C.RESET}")
        else:
            print(_fmt_goal_result(_res))
        print(f"{C.DIM}目标：当前步骤跑完即暂停，可 /goal resume 续跑"
              f"；专家团请用 /team stop{C.RESET}")
        return None

    if not _arg:
        print(f"{C.YELLOW}[!!] 用法：/goal \"目标\"（先理解，然后一路执行到达成）"
              f"｜/goal status|list（看进度）｜/goal timeline [条数]（看它经历了什么）"
              f"｜/goal ledger [run_id]（看账本）｜/goal verify（校验日志/账本有没有被改）"
              f"｜/goal export [run_id]（取证包）｜/goal anchor（锚点+外发凭据）"
              f"｜/goal stop（停下）｜/goal resume（接着跑）"
              f"｜/goal reset（丢弃当前目标，不删证据）{C.RESET}")
        return None
    return _UNHANDLED


def _goal_run_start(client, _arg, status):
    """`/goal "目标"` 真正开跑的入口：自续优先，否则理解后交引擎执行。"""
    # [2026-10-13 修·用户定稿的链路] 自续语义的链路就是：
    #   /goal '提示词' → **这条提示词本身**作为第一轮正常回合（完整上下文 + 全套工具）
    #   → 之后由引擎按它一路续跑，中途不再需要用户输入。
    # 所以这里**不再预先单独发一次"理解目标"调用**：那多花一次模型调用，而且是在
    # 一个只有"最近 6 条消息摘要"的上下文里理解的（真机实测里它据此提了一堆
    # 早已确定的"待确认项"）。现在就发原样提示词，理解/规划/开工全在这一轮里。
    from ...goal_mode import engine as _ge_first
    if _ge_first.selfdrive_enabled():
        _cap0 = _ge_first.selfdrive_max_rounds()
        print(f"{C.DIM}目标模式（自续）：第 1 轮就是你这句话（正常回合），"
              f"之后每轮自我发送接着推进（最多 {_cap0} 轮）；"
              f"达成由 goal_done 判定，中途不用你输入{C.RESET}")
        _res0 = _goal_selfdrive(client, _arg, status=status)
        if _res0 is not None:
            print(_fmt_goal_result(_res0))
        return None

    from ...goal_mode import understand as _gu, render_understanding as _gr
    _ctx = _goal_context(status)
    print(f"{C.DIM}目标模式：先理解目标，然后一路执行到达成"
          f"（推不动会自动换路重排，不达目标不停）…{C.RESET}")
    print(f"{C.DIM}  [目标] 正在理解目标并拆解步骤…（一次模型调用）{C.RESET}")
    try:
        _u = _gu(_arg, context=_ctx)
    except KeyboardInterrupt:
        print(f"{C.YELLOW}[!!] 已中断{C.RESET}")
        return None
    except Exception as _e:                              # noqa: BLE001
        _u = {"ok": False, "reason": "%s: %s" % (type(_e).__name__, _e)}
    _steps = []
    if _u.get("ok"):
        print(_gr(_u))
        _steps = _u.get("steps") or []
    else:
        # 理解失败也不停：退回引擎自带拆解继续跑。目标模式不该因为一次
        # 理解失败就原地不动（引擎自己会退化成单步，至少能推进）。
        print(f"{C.YELLOW}[!] 目标理解没成功（{_u.get('reason')}），"
              f"改用引擎自带拆解继续执行{C.RESET}")
    _res = _goal_exec(_arg, _steps, _ctx,
                      understanding=(_u.get("understanding") or {}))
    if _res is None:
        return None
    print(_fmt_goal_result(_res))
    return None


def _slash_goal_cmd(op, line, client, status):
    """`/goal` 总入口：先查子命令，再走执行路径。"""
    if op not in ("/goal", "/goal!"):
        return _UNHANDLED
    _arg = line.split(maxsplit=1)[1].strip() if len(line.split(maxsplit=1)) > 1 else ""
    _head = _arg.split(maxsplit=1)[0] if _arg else ""
    _lc = _slash_goal_queries(_arg, _head, client, status)
    if _lc is not _UNHANDLED:
        return _lc
    _arg = _unquote_arg(_arg)

    # [2026-10-22 fix] 寒暄不许进目标模式。
    # 这里是所有 /goal 的总入口，再往里走会「第一轮就是你这句话」先跑
    # 一个正常回合，然后按 goal_selfdrive 自续最多 20 轮，每轮都真花钱。
    # 实测事故：`/goal 你好` 建出 goal_state.json 里一条 goal="你好"、
    # 跑了 1 步、还 arm 了自续。用户原话「我就发个你好你为什么还要完成任务」。
    # 引擎里 run_selfdrive 已有一道闸，这里提前到入口，省掉一次模型调用，
    # 也避免打印那句误导性的「第 1 轮就是你这句话」。
    from ...goal_mode import engine as _ge_chk
    if _ge_chk.looks_like_chitchat(_arg):
        print(f"{C.YELLOW}「{str(_arg)[:30]}」看起来是寒暄或没有具体要办的事，"
              f"不当作目标。{C.RESET}")
        try:
            _mr = _ge_chk.selfdrive_max_rounds()
        except Exception:                                 # noqa: BLE001
            _mr = 20
        print(f"{C.DIM}目标模式会把你这句话当成任务正文一路拆解执行，"
              f"并按 goal_selfdrive 自续最多 {_mr} 轮。确实要做的话，"
              f"请说清做什么、到哪算完成。{C.RESET}")
        return None
    return _goal_run_start(client, _arg, status)

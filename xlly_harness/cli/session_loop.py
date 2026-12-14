"""对话主循环与回合执行（[2026-10-01 P1] 从 cli/repl.py 拆出）。

纯搬运。_chat_loop 是 CLI 模式的主循环（读输入 -> 分流 -> 跑回合 -> 渲染），
_run_turn 是一次回合的执行体（发请求 -> 拉事件流 -> 落盘历史）。

拆完之后 repl.py 只剩入口和少量工具函数——改主循环不用再在三千行里翻。
状态归属同其他界面模块：共享全局仍定义在 repl，走 _RPL() 延迟取用。
"""
from ..utils import os_compat
import os
import re
import sys
import time

from .. import config
from ..quiet import note as _qnote
from ..ui import C
from . import logo  # [2026-10-22] 分隔线跟随终端宽
from .inputbox import (_drain_kernel_paste, _ibox_info, _ibox_reflow,
                       _ibox_topline, _read_user_input_nonblock, _user_box,
                       _win_stdin_queue)
from .slash_commands import (_route_input, _settings_menu, _slash,
                             is_command_line, normalize_command)
from .statusbar import (_dw, _status_clear, _status_start, _status_stop,
                        _status_tick)
from .turn_render import _flush_md, _log, _print_event, _print_turn_meta




def _note_said(text):
    """把用户原话喂给安全闸门的授权票据层。

    [2026-10-05 新增] 票据是智能闸门的地基：approval_gate 判定 danger
    动作时，先查用户在对话里有没有明确同意过。这条链路必须由 CLI 在
    收到用户消息时驱动——note_user_said 故意不注册成工具，agent 自己
    调不到，否则票据就成了自我批准。
    """
    t = str(text or "").strip()
    if not t:
        return
    try:
        from ..tools.sandbox import note_user_said
        g = note_user_said(t)
        if g:
            _log("%s[..] 已记录用户授权：%s 覆盖 %d 项%s"
                 % (C.DIM, g.get("code", "?"),
                    len(g.get("targets") or []), C.RESET))
    except Exception as _e:
        _qnote(_e, "cli/session_loop.py:48")


def _RPL():
    """延迟取得 repl 模块（避免循环导入）。"""
    from . import repl
    return repl


def _read_stdin_nonblock():
    """非阻塞检查 stdin，有完整一行就返回。"""
    try:
        if os.name == "nt":
            # [2026-09-28 fix] Windows 路径：select 不支持 stdin，走队列
            try:
                line = _win_stdin_queue().get_nowait()
            except Exception:
                return None
            if not line:
                return None
            return line.rstrip("\n")
        import select
        r, _, _ = select.select([sys.stdin], [], [], 0)
        if not r:
            return None
        line = sys.stdin.readline()
        if not line:
            return None
        return line.rstrip("\n")
    except Exception:
        return None


#: 主提示符行编辑后端缓存（同一个 prompt_toolkit session 才能连续翻历史）
_LINE_READER = {}


def _line_reader():
    """主提示符的行式输入后端：交互终端用 prompt_toolkit，其余走标准库。

    [2026-10-25 · 去自研轮子改造 P1] 只有 stdin/stdout 都是真实 TTY 才启用
    prompt_toolkit：`echo ... | xlly`、输出重定向这类场景下它建不了 console
    （创建期抛 NoConsoleScreenBufferError），而标准库 input() 本来就支持，
    行为必须与改造前一致。缺库时 `line_reader()` 内部直接返回标准库实现。
    """
    rd = _LINE_READER.get("reader")
    if rd is not None:
        return rd
    from .tui.terminal.input import line_reader as _make
    try:
        interactive = bool(sys.stdin.isatty() and sys.stdout.isatty())
    except Exception:
        interactive = False
    rd = _make(backend="" if interactive else "stdlib")
    _LINE_READER["reader"] = rd
    return rd


def _mark_turn_interrupted(rpl=None):
    """把**这一轮**标记为"用户中断"，让自续引擎据此停下。

    为什么（2026-10-18 手机实测）：用户在 `/goal` 自续途中按 Ctrl+C，
    `_run_turn` 的 KeyboardInterrupt 分支原来只调 `client.interrupt()` 并打印
    「已中断」，然后**正常返回** —— 于是 `_goal_selfdrive` 拿到的 meta 里没有
    `stop`，引擎以为这一轮正常结束，接着发下一轮（用户看到"按了 Ctrl+C 目标还在跑"）。
    引擎本来就认 `meta.stop == "interrupted"`（见 `_run_selfdrive_impl` 的 _STOP_BAD），
    只是 CLI 这一侧没把事实告诉它。这里补上，只写一个字段，不影响普通对话。
    """
    try:
        obj = rpl
        if obj is None:
            obj = _RPL()
        tm = getattr(obj, "_TURN_META", None)
        if not isinstance(tm, dict):
            obj._TURN_META = tm = {}
        tm["stop"] = "interrupted"
        return True
    except Exception as _e:                                      # noqa: BLE001
        _qnote(_e, "cli/session_loop:_mark_turn_interrupted")
        return False


def _cli_resubscribe(client, old_turn_id=""):
    """旧回合丢失后接上服务端续跑的回合（契约：`cli/session.resubscribe`）。

    [2026-10-22 · 自重启链路] 原来这段逻辑内联在 `_run_turn` 里（reconnect +
    active_turns + pending_turn/resume_turn），TUI 那边又抄了一份。现在统一走
    `session.resubscribe`，REPL 与 TUI 共享同一份实现。

    返回新的 turn_id；确实没有可接续回合时返回 ""（调用方给可操作提示）。
    """
    try:
        from . import session as _session
    except Exception as e:                                       # noqa: BLE001
        print(f"{C.DIM}[*] 客户端会话模块不可用：{e}{C.RESET}")
        return ""
    fn = getattr(_session, "resubscribe", None)
    if not callable(fn):
        print(f"{C.DIM}[*] 客户端自动接续未就绪（session.resubscribe 缺失）；"
              f"请把上一条重新发一次{C.RESET}")
        return ""
    print(f"{C.YELLOW}[..] 这一轮已随后端重启丢失，正在重连并接续…{C.RESET}")
    try:
        r = fn(client, old_turn_id,
               log=lambda m: print(f"{C.DIM}{m}{C.RESET}")) or {}
    except Exception as e:                                       # noqa: BLE001
        print(f"{C.RED}[!!] 接续失败：{e}{C.RESET}")
        return ""
    _tid = str((r or {}).get("turn_id") or "")
    _how = str((r or {}).get("how") or "")
    if _tid:
        _why = {"active": "服务端已在续跑",
                "resumed": "已续接残留回合"}.get(_how, "已接上续跑回合")
        print(f"{C.GREEN}[ok] {_why}，接上回合 {_tid}{C.RESET}")
    else:
        print(f"{C.DIM}[*] 确实没有待接续的任务，"
              f"请把上一条重新发一次{C.RESET}")
    return _tid


def _run_turn(client, text, goal_auto=False):
    # [2026-10-02 fix] turn 运行期间激活 stdin 泵（Windows）：非阻塞收集
    # 用户插话；turn 结束由 _chat_loop 顶部的 win_pump_stop 归还 stdin，
    # 否则泵与 input() 抢 stdin，第二次对话必死。
    _start_stdin_pump()
    _reset_turn_state()

    r = client.chat(text, goal_auto=goal_auto)
    if "error" in r:
        # [2026-09-28 fix] 后端可能刚重启/崩溃：自动重连并重试一次，
        # 避免用户以为"无法输入"。CLI 原先遇错直接返回，不重连。
        if _RPL()._reconnect(client):
            r = client.chat(text, goal_auto=goal_auto)
        if "error" in r:
            print(f"{C.RED}[!!] 发起失败: {r['error']}{C.RESET}")
            return
    turn_id = r["turn_id"]

    on_idle = _make_on_idle(client, turn_id)

    try:
        # [2026-10-22 · 自重启链路] 回合重订阅收敛到 `session.resubscribe`
        _consume_stream(client, turn_id, on_idle)
    except KeyboardInterrupt:
        _status_stop()
        # [2026-10-18 修·手机实测] 原来只中断后端回合、然后正常返回 —— 自续引擎以为
        # 这一轮结束了，接着发下一轮（"Ctrl+C 后目标还在跑"）。这里必须把事实写进
        # 本轮 meta，engine 的 _STOP_BAD 才认账并落 PAUSED。
        _mark_turn_interrupted()
        client.interrupt(turn_id)
        print(f"\n{C.YELLOW}[!!] 已中断{C.RESET}")
    except Exception as e:
        _status_stop()
        # [2026-09-28 fix] 流中断多半是后端重启/崩溃。尝试重连，
        # 让下一轮输入能正常继续，而不是卡死在"无法输入"。
        print(f"{C.DIM}[stream ended: {e}]{C.RESET}")
        if not _RPL()._reconnect(client, quiet=True):
            print(f"{C.YELLOW}[!!] 后端已断开，请重新运行 xlly{C.RESET}")
    finally:
        _flush_md()
        _status_stop()
        try:
            # 兜底：流异常/中断导致 final 事件没到时，也把用量框打出来
            _print_turn_meta()
        except Exception as _e:
            _qnote(_e, "cli/repl:1351")
        try:
            sys.stdout.flush()
        except Exception as _e:
            _qnote(_e, "cli/repl:1355")
        print()


def _start_stdin_pump() -> None:
    """turn 运行期间激活 stdin 泵（Windows）：非阻塞收集用户插话。"""
    try:
        from .inputbox import win_pump_start
        win_pump_start()
    except Exception as _e:
        _qnote(_e, "cli/session_loop.py:89")


def _reset_turn_state() -> None:
    """开新一轮：把上一轮的渲染/工具/用量状态全部复位。"""
    _RPL()._TURN_META = {
        "start": time.time(), "steps": 0, "tools": 0,
        "tools_time": 0.0, "tokens": 0, "content_chars": 0,
        "had_content": False, "printed": False,
    }
    _RPL()._REASONING_BUF = ""
    _RPL()._REASONING_SHOWN = False
    _RPL()._RICH_STATE = {"skip_next_result": False, "content_started": False,
                   "streaming": False, "think_open": False, "_rline": ""}
    _RPL()._TOOL_START = {}
    _RPL()._TOOL_TOTAL = 0
    _RPL()._TOOL_DONE = 0
    _RPL()._TOOL_CALLED = 0
    _RPL()._LAST_USAGE = {}
    _RPL()._MD_BUF = ""


def _make_on_idle(client, turn_id):
    """回合空闲回调：回答提问 / 中断 / 插话，三选一，绝不串路。"""
    def on_idle():
        _status_tick()
        # 检查用户插话
        line = _read_user_input_nonblock()
        if line is None:
            return
        line = line.strip()
        if not line:
            return
        _note_said(line)   # 用户插话里的确认也要能授权（智能闸门）
        _act, _val = _route_input(line)
        if _act == "noop":
            return
        if _act == "interrupt":
            # [2026-10-16 修·对端] 中断 = 提问作废：**本地提问态必须一起清掉**，
            # 否则接下来几句会被当成"回答"投给一个已经不存在的提问。
            _RPL()._ASK_STATE["active"] = False
            client.interrupt(turn_id)
            _log(f"{C.YELLOW}[>>] 已请求中断{C.RESET}")
            return
        if _act == "reject":
            _log(f"{C.YELLOW}[..] {_val}{C.RESET}")
            return
        if _act == "answer":
            # 等答案期间的输入一律走 answer，不再当插话。
            _RPL()._ASK_STATE["active"] = False
            _r = client.answer(turn_id, _val)
            if not isinstance(_r, dict):
                _r = {"ok": bool(_r)}
            if _r.get("ok"):
                _RPL()._STEER_ECHOED.append(line)
                _log(_user_box(line, tag="回答"))
                _status_start("[..] 已回答，继续中")
            else:
                # 提交失败说明后端还在等：恢复提问态，
                # 否则用户下一句就被误判成插话投出去了。
                _RPL()._ASK_STATE["active"] = True
                _log(f"{C.RED}[!!] 回答提交失败: {_r.get('error')}{C.RESET}")
            return
        # 剩下才是插话
        r = client.steer(turn_id, line)
        if not isinstance(r, dict):
            r = {"ok": bool(r), "error": None if r else "无响应"}
        if r.get("ok"):
            _RPL()._STEER_ECHOED.append(line)
            # [2026-09-29] 插话用同款输入框：底边同样显示模型/余额/模式
            try:
                _sc_cols = os_compat.get_terminal_width()
            except Exception:
                _sc_cols = 80
            _log(_user_box(line, tag="插话",
                           footer=_ibox_info(_sc_cols)))
            _status_start("[..] 已插话，继续中")
        else:
            _log(f"{C.RED}[!!] 插话失败: {r.get('error')}{C.RESET}")
    return on_idle


def _consume_stream(client, turn_id, on_idle) -> None:
    """订阅回合事件流；旧回合随重启消失时换新回合继续订阅（最多重试 2 次）。"""
    # [2026-10-22 · 自重启链路] 回合重订阅收敛到 `session.resubscribe`
    # （原来这里内联了一份 reconnect + active_turns + pending/resume 逻辑，
    #  TUI 那边又各写一份，容易漂）。旧回合随重启消失时换成新回合继续订阅。
    _cur_tid = turn_id
    for _retry in range(2):
        _resub = False
        from ..client.api import stream_of as _stream_of
        for event, data in _stream_of(client)(_cur_tid, on_idle=on_idle):
            # [2026-09-28 fix] 流内 error 事件（后端断线时 yield，不抛异常）
            if event == "error":
                _msg = str((data or {}).get("error", ""))
                if "turn not found" in _msg:
                    _new_tid = _cli_resubscribe(client, _cur_tid)
                    if _new_tid:
                        _cur_tid = _new_tid
                        _resub = True
                        break
                    break
                if any(k in _msg for k in ("网络错误", "HTTP", "后端")):
                    _RPL()._reconnect(client, quiet=False)
            # 单个事件渲染失败不应该打断整轮对话
            try:
                _print_event(event, data)
            except Exception as _ee:
                _log(f"{C.DIM}[!!] 事件 {event} 渲染跳过: {_ee}{C.RESET}")
        if not _resub:
            break


_CODE_DIRS = {"xlly-harness", "xlly-saas"}


def _loop_header(client, app_status):
    """每轮重新拉状态，并把真实会话名/工作区/cwd 同步进 STATE。"""
    try:
        r = client.status()
        session = r.get("session") or app_status.get("session", "default")
        workspace = (r.get("workspace")
                     or app_status.get("workspace", "default"))
        cwd = r.get("cwd", "")
        app_status["session"] = session
        app_status["workspace"] = workspace
    except Exception:
        session = app_status.get("session", "default")
        workspace = app_status.get("workspace", "default")
        cwd = ""
    # [2026-09-29 fix] 把真实会话名同步进 STATE：_print_turn_meta 用
    # STATE 拼记账 key（工作区/会话）。此前从不同步，所有 CLI 用量都记进占位桶。
    try:
        from ..state import STATE as _stt
        _stt["session"] = session
        _stt["workspace"] = workspace
        # [2026-10-09 修] cwd 也要同步：/plan /team /goal 的子 agent 在前端进程
        # 里跑，工具按 STATE["cwd"] 解析相对路径。只在目录真实存在时才采用
        # （工作区里存的可能是别的平台路径）。
        if cwd and os.path.isdir(cwd):
            _stt["cwd"] = cwd
    except Exception as _e:
        _qnote(_e, "repl:session_sync")
    home = config.HOME
    if cwd.startswith(home):
        cwd_disp = "~" + cwd[len(home):]
    else:
        cwd_disp = cwd
    # [2026-11-01 修] 旧逻辑直接切尾巴，C:\xlly\xlly-portable\xlly-harness 被截成
    # "...portable\xlly-harness"，看不出是哪个工作区。现在保留 basename，
    # 且当 cwd 落在代码目录（xlly-harness 等 submodule）里时，回退一层显示
    # 真正的工作区根，避免状态条和左侧工作区列表对不上。
    _base = os.path.basename(os.path.normpath(cwd_disp))
    _parent = os.path.dirname(os.path.normpath(cwd_disp))
    if _base in _CODE_DIRS and _parent and os.path.basename(_parent):
        cwd_disp = _parent if not cwd_disp.startswith("~") else cwd_disp
        _base = os.path.basename(os.path.normpath(cwd_disp))
    if len(cwd_disp) > 24:
        # basename 本身就长时，留尾巴比留无意义的盘符前缀更有用
        if len(_base) > 16:
            cwd_disp = "…" + cwd_disp[-21:]
        else:
            _head = cwd_disp[: max(4, 22 - len(_base))]
            cwd_disp = _head.rstrip("\\/") + "…" + _base
    return session, workspace, cwd_disp


def _loop_prompt(workspace, session, cwd_disp):
    """输入框提示符 + 上边框信息；返回 (tag, info, prompt_full, disp, cols)。"""
    try:
        _cols, _ = os_compat.get_terminal_size()
    except Exception:
        _cols = 80

    tag = f"{workspace}/{session}" if workspace else session
    # [2026-09-29 三次升级] 信息（模型/余额/模式）统一挪到上边框：
    # input() 期间只显示提示符，底边框画不出来，上边框打字时一直可见。
    _info = ""
    try:
        _info = _ibox_info(_cols)
        _status_clear()
        sys.stdout.write(_ibox_topline(f"你·{tag}", _cols) + "\n")
        sys.stdout.flush()
    except Exception:
        _qnote(sys.exc_info()[1], "cli/repl:2880")
        pass
    # _prompt_disp 用来算软换行占了几个屏幕行（擦除时要用）
    _prompt_disp = f"{cwd_disp} XLLY > "
    prompt_full = _rl_prompt(
        f"{C.DIM}{cwd_disp}{C.RESET} {C.MAGENTA}XLLY{C.RESET} > ")
    return tag, _info, prompt_full, _prompt_disp, _cols


def _loop_read(prompt_full):
    """先吃泵队列遗留行，再读一行；返回 (line, 信号)，信号 ∈ quit/continue。"""
    # [2026-10-02 fix] 用户在上一轮尾声输入、未被 on_idle 消费的行当作本轮输入。
    try:
        from .inputbox import _drain_win_pending
        _queued = _drain_win_pending()
    except Exception:
        _queued = None
    if _queued is not None:
        print(f"{C.DIM}[..] 收到排队输入，继续处理{C.RESET}")
        return _queued, None
    # [2026-10-25 · P1] 行编辑后端（prompt_toolkit 可选；缺库/非 TTY
    # 时 _line_reader() 内部就是标准库 input()，行为与改造前一致）。
    # EOF 语义保持原样：Ctrl-D / 管道读完 -> None -> "quit"。
    try:
        line = _line_reader().read_line(prompt_full)
    except KeyboardInterrupt:
        return "", "continue"
    if line is None:
        return "", "quit"
    return line, None


def _loop_paste(line):
    """粘贴兜底：合并内核/控制台缓冲残留行，统一换行并 strip。"""
    # [2026-10-03 fix · Windows 多行粘贴被拆成多次提交] nt 上
    # _drain_kernel_paste 恒返回 None（平台守卫），而泵此时已停、队列为空；
    # 补一条直接读控制台缓冲的路（见 inputbox._drain_win_console_paste）。
    _merged = _drain_kernel_paste(line)
    if _merged is None and os.name == "nt":
        try:
            from .inputbox import _drain_win_console_paste
            _merged = _drain_win_console_paste(line)
        except Exception:
            _merged = None
    if _merged is not None:
        line = _merged
    # [2026-09-29 fix] 统一粘贴带回的 \r\n / 裸 \r
    line = line.replace("\r\n", "\n").replace("\r", "\n")
    return line.strip()


def _loop_single_word(client, first, low, app_status):
    """单字/短词命令；返回 quit / continue / None。"""
    if first in ("exit", "quit", "q", "退出", "再见"):
        return "quit"
    if first in ("设置", "配置", "setting", "settings", "config", "菜单", "menu"):
        _settings_menu()
        return "continue"
    if first in ("help", "帮助", "?"):
        # [2026-10-16] 与 /help 同口径：只打用户可见版（注释行不外泄）。
        from .help_text import visible as _help_visible
        print(_help_visible())
        return "continue"
    if low in ("clear", "清空"):
        r = client.clear_session()
        print("[ok] 已清空" if r.get("ok") else "[!!] 失败")
        return "continue"
    if low in ("解锁全部", "全部解锁", "unlock all"):
        r = client.unlock_all()
        print(f"[ok] 已解锁全部 {r.get('count', 0)} 个工具")
        return "continue"
    if low in ("重置解锁", "lock all"):
        r = client.lock_all()
        print("[ok] 已重置")
        return "continue"
    if low in ("自检", "health", "体检"):
        _slash(client, "/health", app_status)
        return "continue"
    if low in ("修复", "fix", "自修复"):
        _slash(client, "/fix", app_status)
        return "continue"
    if low in ("r", "思考", "展开", "reasoning"):
        _slash(client, "/r", app_status)
        return "continue"
    if low in ("工作区", "workspaces", "ws"):
        _slash(client, "/ws", app_status)
        return "continue"
    if low in ("日志", "logs", "log"):
        _slash(client, "/logs", app_status)
        return "continue"
    return None


def _loop_dispatch(client, line, app_status, is_multi):
    """快捷命令 + 裸命令层（含 /plan /team /goal 叠加）；返回 (line, 信号)。"""
    # [2026-09-29] 快捷命令：本地直处理（如"新对话"），不进 AI、不改目录。
    try:
        from . import quick_cmds
        _qc_out = quick_cmds.try_handle(line, client, app_status)
    except Exception as _e:
        _qnote(_e, "cli/repl:quick_cmds")
        _qc_out = None
    if _qc_out is not None:
        print(_qc_out)
        return line, "continue"

    # [0.28] 裸命令（ckg build / save-task / plugin list）也走命令层。
    # 判定交给共享的 is_command_line()：不认识的裸词仍当聊天发给模型。
    if not is_multi and is_command_line(line):
        line = normalize_command(line)
        # [2026-10-02 P2] 多模式叠加拦截：/plan /team /goal 可组合。
        try:
            from ..modes.router import parse_modes as _pmodes, route as _mroute, describe_stack as _dstack
            _modes, _ = _pmodes(line)
        except Exception:
            _modes = []
        if len(_modes) >= 2:
            from ..modes import state as _ms
            _r = _mroute(line)
            print(f"{C.CYAN}[模式叠加] {_dstack(_r['modes'])}{C.RESET}")
            _st = _ms.load_mode_state()
            _st.update({"modes": _r["modes"], "goal": _r["rest"],
                        "phase": "planning" if "plan" in _r["modes"] else "executing"})
            _ms.save_mode_state(_st)
            # 编排：plan 先规划等审批；否则 team 组队后再叠加 goal 循环。
            # [2026-10-02 fix] 原用 elif，/team /goal 叠加时只跑 team、丢掉 goal。
            if "plan" in _r["modes"]:
                # [2026-10-09 修] 把**整行**交给 /plan：它会再解析一次，
                # 把完整模式写进 mode_state，/approve 后才真的接着跑 team/goal。
                _slash(client, line, app_status)
            else:
                if "team" in _r["modes"]:
                    _slash(client, "/team " + _r["rest"], app_status)
                if "goal" in _r["modes"]:
                    _slash(client, "/goal " + _r["rest"], app_status)
            return line, "continue"
        r = _slash(client, line, app_status)
        if r == "back":
            return line, "back"
        if r == "quit":
            return line, "quit"
        return line, "continue"
    return line, None


def _loop_optimize(line):
    """末尾 ?? / ？？ 触发提示词优化；失败按原文发送，不丢消息。"""
    _opt_hit, _core = _split_opt_marker(line)
    if not _opt_hit:
        return line
    print(f"{C.DIM}[..] 提示词优化中…{C.RESET}")
    _opt = None
    try:
        from ..llm import client as _llm
        _opt = _llm.optimize_prompt(_core)
    except Exception as _e:
        _qnote(_e, "cli/repl:optimize")
        _msg = str(_e)[:80]
        print(f"{C.YELLOW}[!] 优化失败（{type(_e).__name__}: {_msg}），"
              f"按原文发送{C.RESET}")
    if _opt and _opt != _core:
        print(f"  {C.DIM}原文：{_core}{C.RESET}")
        print(f"  {C.CYAN}优化：{_opt}{C.RESET}")
        return _opt
    return line


def _mask(k):
    if not k:
        return "(未配置)"
    if len(k) <= 12:
        return k[:4] + "***"
    return k[:8] + "..." + k[-4:]


def _rl_prompt(s):
    """把提示符里的 ANSI 颜色序列包上 readline 不可见标记 chr(1)/chr(2)。

    [2026-09-29 fix] readline 会把 ANSI 转义按可见字符计算宽度，提示符
    宽度算错后输入跨行、退格重绘时光标错位，出现残影/覆盖。包上
    RL_PROMPT_START_IGNORE/END_IGNORE 标记后按 0 宽处理。
    """
    return re.sub("\x1b\\[[0-9;]*m",
                  lambda m: chr(1) + m.group(0) + chr(2), s)


def _save_history():
    if not _RPL()._HIST_FILE:
        return
    try:
        import readline
        readline.write_history_file(str(_RPL()._HIST_FILE))
    except Exception as _e:
        _qnote(_e, "cli/repl:2016")


def _split_opt_marker(text):
    """[2026-09-30] 提示词优化标记检测：末尾 ?? / ？？（允许尾随空白）。

    返回 (是否触发, 去标记后的正文)。剥掉标记后为空（如只输入"？?"）
    则不触发，交由后续流程按普通消息处理。
    """
    t = text.rstrip()
    if t.endswith("??") or t.endswith("？？"):
        core = t[:-2].strip()
        if core:
            return True, core
    return False, text


_ACT_STATE = {"seq": 0, "shown": 0}


def _poll_activity(client):
    """拉取后台活动并在 CLI 里显示。返回本次显示的条数。

    [2026-10-02 新增] 定时任务跑在服务端，客户端原本完全看不到——
    用户反馈「定时任务跑了我不知道」。这里带 seq 增量拉取，把新活动
    渲染出来：task_start 用与用户输入同样的 `>>` 样式，让「谁在跑、
    跑的是什么提示词」一眼可见，而不是只留一条系统通知。

    节流：只在有增量时打印；异常一律吞掉——拉活动失败不该影响主循环。
    """
    # [2026-10-02 需求反转] 定时任务与子 agent 进度一律走后台 + 通知栏，
    # 前台 CLI 不再显示。FOREGROUND_KINDS 留空即"全部不在前台显示"；
    # 以后若想把某类活动拉回前台，把它的 kind 加进来即可，不用改别处。
    FOREGROUND_KINDS = ()
    try:
        since = int(_ACT_STATE.get("seq") or 0)
        r = client.activity(since)
        if not isinstance(r, dict):
            return 0
        items = r.get("items") or []
        if r.get("latest") is not None:
            _ACT_STATE["seq"] = int(r["latest"])
        shown = 0
        for it in items:
            k = it.get("kind", "")
            # 拉取指针照样前移（否则每次都要重拉），但不渲染不在白名单的
            if FOREGROUND_KINDS and k not in FOREGROUND_KINDS:
                continue
            txt = str(it.get("text", ""))
            ts = it.get("ts", "")
            if k == "task_start":
                print(logo.divider())
                print(f"{C.DIM}{ts} 定时任务启动{C.RESET}")
                for _ln in txt.split("\n"):
                    print(f"{C.CYAN}>> {_ln}{C.RESET}")
            elif k == "task_done":
                print(f"{C.GREEN}[ok] {txt}{C.RESET}")
            elif k == "task_error":
                print(f"{C.RED}[!!] {txt}{C.RESET}")
            elif k == "subagent":
                print(f"{C.DIM}  -> {txt}{C.RESET}")
            shown += 1
        if shown:
            _ACT_STATE["shown"] += shown
        return shown
    except Exception:
        return 0



def _chat_loop(client, app_status):
    # [2026-10-09 fix] 进循环前把内置工具加载齐全 —— 前端进程也必须有一张完整的工具表。
    # 原因：/plan /team /goal 的子 agent 是在**本进程**里跑的（普通对话才发给后端），
    # 而本进程此前从不调 load_builtin()。偏偏本文件的票据链会
    # `from ..tools.sandbox import note_user_said`，顺手注册出
    # approval_gate + emergency_stop 两个工具 —— 于是注册表"非空但不完整"，
    # 任何"空了才加载"的兜底都会被这俩挡过去，子 agent 只能回"我没有文件系统工具"，
    # 三个模式全部空转（这就是第二轮 /goal 仍然 0/6 的原因）。
    # 幂等：ensure_loaded() 内部只看一个 _LOADED 标志，只花一次启动时间。
    try:
        from ..tools import ensure_loaded
        ensure_loaded()
    except Exception as _e:
        _qnote(_e, "cli/session_loop:ensure_loaded")
    _last_alive = True
    while True:
        # [2026-10-02 fix] 回到输入框前先停 stdin 泵：泵活着会把用户
        # 输入抢进队列，input() 永远等不到（CLI 第二轮死亡根因）。
        try:
            from .inputbox import win_pump_stop
            win_pump_stop()
        except Exception as _e:
            _qnote(_e, "cli/session_loop.py:388")
        # [2026-09-28 fix] 每轮开始检查后端存活；断开则自动拉起，
        # 并在恢复后重新同步会话（挂载旧对话）。
        now_alive = _RPL()._reconnect(client, quiet=True)
        if now_alive and not _last_alive:
            print(f"{C.GREEN}[ok] 后端已恢复，会话继续{C.RESET}")
            try:
                rr = client.status()
                if isinstance(rr, dict) and rr.get("session"):
                    app_status["session"] = rr["session"]
                    app_status["workspace"] = rr.get(
                        "workspace", app_status.get("workspace", "default"))
            except Exception as _e:
                _qnote(_e, "cli/repl:2034")
        _last_alive = now_alive

        bar = logo.divider()
        _status_clear()
        print(f"\n{bar}")
        session, workspace, cwd_disp = _loop_header(client, app_status)

        # 输入框：输入时只给短提示符，输入完整体重绘成带底边信息的框
        tag, _info, prompt_full, _prompt_disp, _cols = _loop_prompt(
            workspace, session, cwd_disp)

        line, _sig = _loop_read(prompt_full)
        if _sig == "quit":
            return "quit"
        if _sig == "continue":
            continue

        _note_said(line)   # 主输入路径：喂给闸门票据层

        line = _loop_paste(line)
        if not line:
            continue

        # 擦掉「打印过的上边框 + 原始回显」，重绘成完整输入框
        # 上边框：你·工作区/会话  ←→  模型 · 余额 · 模式
        try:
            _ibox_reflow(line, line, _dw(_prompt_disp), _cols, "",
                         f"你·{tag}", _info, top_rows=1)
        except Exception:
            _qnote(sys.exc_info()[1], "cli/repl:2910")
            pass
        is_multi = "\n" in line
        low = line.lower()
        # [2026-09-28 fix] 取首个词匹配命令：原实现精确匹配整个 low，
        # 输入混入尾随空格/标点/全角字符时 exit/设置 静默失灵，用户误以为无法退出
        first = re.split(r"[\s。，,.!?！？~～]+", low)[0] if low else ""
        if is_multi:
            # 多行内容不做命令匹配：首行恰是 exit/清空 等词时不误触发
            first, low = "", "\n"
        # 单字命令
        _sig = _loop_single_word(client, first, low, app_status)
        if _sig == "quit":
            return "quit"
        if _sig == "continue":
            continue

        line, _sig = _loop_dispatch(client, line, app_status, is_multi)
        if _sig == "back":
            return "back"
        if _sig == "quit":
            return "quit"
        if _sig == "continue":
            continue

        # [2026-09-30] 提示词优化：末尾 ?? / ？？ 标记（交互方式经用户确认）。
        line = _loop_optimize(line)

        # 附加之前 /pick 选中的文件
# [P1 搬运] 原 global 声明已移除：这些名字归 repl 模块，统一走 _RPL() 访问
        if _RPL()._PICKED_FILES:
            from . import media_picker
            line = media_picker.build_input(line, _RPL()._PICKED_FILES)
            _RPL()._PICKED_FILES = []

        # 多轮分隔
# [P1 搬运] 原 global 声明已移除：这些名字归 repl 模块，统一走 _RPL() 访问
        _RPL()._TURN_COUNT += 1
        from datetime import datetime as _dt
        ts = _dt.now().strftime("%H:%M:%S")
        try:
            _cols, _ = os_compat.get_terminal_size()
        except Exception:
            _cols = 80
        title = f" 第 {_RPL()._TURN_COUNT} 轮 · {ts} "
        fill = max(4, _cols - len(title) - 4)
        left = "─" * (fill // 2)
        right = "─" * (fill - fill // 2)
        print(f"\n  {C.DIM}{left}{title}{right}{C.RESET}")

        _run_turn(client, line)

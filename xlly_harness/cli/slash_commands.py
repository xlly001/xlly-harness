# -*- coding: utf-8 -*-
"""斜杠命令注册表与分发入口（[2026-11-10] 按域拆分后的主文件）。

命令实现按域放在 cli/slash/ 下；本文件只保留：
  1. 命令注册表 COMMAND_DOMAINS（命令名 → 实现域）；
  2. 分发入口 _slash / run_command_capture；
  3. 向后兼容重导出：所有外部调用点无需改动。

拆分前的 4447 行单文件不再存在；行为等价性由黄金样本回放证明。
"""
import os
import re
import sys
import threading
import time

from .. import config
from ..quiet import note as _qnote
from ..ui import C

# ── 向后兼容重导出（外部调用点零改动） ────────────────────────
from .slash.common import (
    _RPL,
    _dispatch_new,
    _k,
    _one_line,
    _unquote_arg,
    _UNHANDLED,
)
from .slash.entry import (
    _advanced_params,
    _command_words,
    _detect_media_intent,
    _help_command_names,
    _init_readline,
    _reload_self,
    _route_input,
    _settings_menu,
    _try_commands_module,
    is_command_line,
    normalize_command,
    COMMAND_WORDS,
    _COMMAND_WORDS_CACHE,
)
from .slash.settings import (
    _slash_i18n_cmd,
    _slash_params_cmd,
    _slash_setup_cmds,
    _slash_view_cmds,
)
from .slash.ops import (
    _slash_ops_cmds,
)
from .slash.basic import (
    _slash_basic_cmds,
)
from .slash.goal_ledger import (
    _fmt_goal_result,
    _goal_anchor,
    _goal_export,
    _goal_ledger,
    _goal_ledger_oneline,
    _goal_reset,
    _goal_timeline,
    _goal_verify,
)
from .slash.goal_progress import (
    _age_text,
    _beat_should_continue,
    _beat_start,
    _beat_stop,
    _ge_rounds,
    _goal_context,
    _goal_interrupted,
    _goal_progress,
    _goal_start_hint,
    _goal_status,
    _human_span,
    _stop_server_engine,
    _team_progress,
    _BEAT,
    _STALE_SECONDS,
)
from .slash.goal_run import (
    _goal_exec,
    _goal_selfdrive,
    _turn_reply_text,
    _turn_usage_meta,
)
from .slash.goal_cmd import (
    _goal_run_start,
    _slash_goal_cmd,
    _slash_goal_queries,
)
from .slash.team import (
    _slash_approve_cmd,
    _slash_plan_cmd,
    _slash_team_cmd,
)
from .slash.agents import (
    _agents_command,
    _agents_discover_cmd,
    _agents_fleet_cmds,
    _agents_handoff_cmd,
    _agents_lessons_cmd,
    _agents_probe_cmds,
    _agents_registry_cmds,
    _agents_resume_cmd,
    _fleet_command,
    _fmt_caps_cli,
    _lang_secret,
)
from .slash.arch import (
    _arch_ask_hook,
    _arch_ask_local,
    _arch_command,
    _arch_history,
    _arch_run_goal,
    _fmt_arch_list,
    _slash_arch_cmds,
)
from .slash.observe import (
    _slash_audit_cmd,
    _slash_channels_eval_cmds,
    _slash_dsh_cmd,
    _slash_eval_cmd,
    _slash_proactive_cmd,
    _slash_trace_cmd,
)
from .slash.data import (
    _slash_data_cmds,
    _slash_misc_cmds,
)
from .slash.sessions import (
    _resume_replay,
    _resume_show_list,
    _slash_fork,
    _slash_resume_cmd,
    _slash_sessions,
    _slash_turn_cmd,
)
from .slash.memory import (
    _slash_memory_cmds,
    _slash_self_cmd,
    _slash_skills_cmd,
)
from .slash.workspace import (
    _slash_ws_cmd,
    _ws_pick_interactive,
)


def run_command_capture(client, line, status=None):
    """执行一条命令并捕获 stdout，把文本返回给调用方。

    [0.28] 自绘全屏界面（fcli / tui_native2 / wui）不能直接让命令 print —— 会
    打乱画面。此前只有 wui 自己用 redirect_stdout 兜住，fcli 干脆另写了一套
    命令层，于是新增命令在 fcli 里永远拿不到。这里把「捕获」收成一个共用函数。
    """
    import contextlib
    import io

    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            r = _slash(client, line, status)
    except SystemExit:
        raise
    except Exception as e:                              # noqa: BLE001
        return f"[!!] 命令执行失败：{type(e).__name__}: {e}"
    out = buf.getvalue()
    if r == "quit":
        out += "[quit]"
    elif r == "back":
        out += "[back]"
    return out


def _superagent_slash(a1, a2, status=None):
    """`/superagent`：与 `xlly superagent` 共用一份实现（强制文本模式）。"""
    from .superagent_cmd import run_slash
    return run_slash(a1, a2, status)


def _slash(client, line, status):
    # [0.28] 裸命令与斜杠命令在这里归一，四处前端只需判断 is_command_line()
    line = normalize_command(line)
    parts = line.split(maxsplit=2)
    op = parts[0].lower()
    a1 = parts[1] if len(parts) > 1 else ""
    a2 = parts[2] if len(parts) > 2 else ""
    # [2026-10-11 新增·多架构] 前缀串里的 `/arch <name>`：先落"临时选择"，
    # 再把去掉它的整行交给模式/命令层 —— **模式优先于架构**：模式照常拦截
    # （写权限/审批门），架构只决定"这一轮怎么想"。
    # 注意：`/arch` 自己作为命令时不在这里剥（下面的分支要读它的参数）。
    if op != "/arch":
        try:
            from ..modes.router import split_arch_prefix
            _sel, _line2 = split_arch_prefix(line)
            if _sel:
                from ..arch import set_sticky as _ss
                _ss(_sel)
                line = _line2 or line
                parts = line.split(maxsplit=2)
                op = parts[0].lower()
                a1 = parts[1] if len(parts) > 1 else ""
                a2 = parts[2] if len(parts) > 2 else ""
                print(f"{C.DIM}[架构] 本次按 {_sel} 跑（模式仍优先拦截）{C.RESET}")
        except Exception as _e:                                  # noqa: BLE001
            _qnote(_e, "cli/slash_commands:arch prefix")
    if op in ("/exit", "/quit", "/q"):
        return "quit"
    if op in ("/reload", "/restart"):
        # [2026-09-29 五次修复] help_text 里一直挂着 /reload，但此前没有实现，
        # 敲了等于没反应。这里补成「原地重启客户端」：改完源码 /reload 即生效，
        # 不用手动退出重进。execv 失败会返回，退回下面的正常退出流程。
        _reload_self()
        return "quit"
    if op == "/menu": return "back"
    if op == "/superagent": return _superagent_slash(a1, a2, status)  # 并发内核，同 `xlly superagent`
    # ── [2026-09-30] 补上一直缺失的设置入口 ──────────────
    # help_text 里一直写着 /setup /models /config /test，但 repl 从来没实现过
    # 它们（commands.py 里有一份实现，而 commands.handle 全项目无人调用），
    # 所以敲了等于没反应。这里把设置菜单接进真正在跑的 REPL。
    # 这些操作**全在本地完成，不调用模型、零 token**。
    _lc = _slash_setup_cmds(op, a1, a2)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _slash_i18n_cmd(op, a1)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _slash_params_cmd(op, client)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _slash_view_cmds(op, a1)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _slash_ops_cmds(op, a1, client)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _slash_team_cmd(op, line, client)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _slash_plan_cmd(op, line)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _slash_goal_cmd(op, line, client, status)
    if _lc is not _UNHANDLED:
        return _lc
    if op == "/dsh":
        return _slash_dsh_cmd(op, a1, a2)
    _lc = _slash_resume_cmd(op, a1, client, status)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _slash_misc_cmds(op, a1, a2)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _slash_audit_cmd(op, a1)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _slash_channels_eval_cmds(op, a1, client)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _slash_data_cmds(op, a1, a2, client)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _slash_trace_cmd(op, line)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _slash_arch_cmds(op, line, status)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _slash_approve_cmd(op, status)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _slash_ws_cmd(op, a1, a2, client, status)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _slash_self_cmd(op, a1, client)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _slash_skills_cmd(op, a1, a2)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _slash_memory_cmds(op, a1, a2, client)
    if _lc is not _UNHANDLED:
        return _lc
    _lc = _slash_basic_cmds(op, a1, client, status, a2)
    if _lc is not _UNHANDLED:
        return _lc
    # [2026-10-04 fix] 未命中先别急着报未知：commands.py 里自有一套实现，
    # 那批命令长期无人调用，详见 _try_commands_module 的说明。
    if not _try_commands_module(line):
        _word = (line or "").strip().split(" ", 1)[0]
        _sug = []
        try:
            from . import completion as _CP
            _sug = _CP.suggest(_word, limit=8)
        except Exception:
            _sug = []
        print("[!!] 未知命令" + (("：" + _word) if _word else ""))
        if _sug:
            print("  你是不是要：%s" % "  ".join(_sug))
        print("  Tab 补全 ｜ /help 看全部命令")
    return None


def handle_mode_stack(client, line, status=None):
    """处理「多个模式前缀叠加」的自由输入。

    例：/plan /team /goal "修复终端表格渲染错位"
      -> 按 plan(先规划,等 /approve) -> team(组队) -> goal(不达目标不停) 编排。

    返回 True 表示这行已被模式叠加消费，调用方应 continue；
    只有一个模式前缀（或没有）时返回 False，交给原 _slash 逻辑。

    [2026-10-09 改成薄壳] 这个方法以前自己重写了一套编排，而且和真正在跑的
    session_loop 内联分支**行为已经分叉**（比如它给 /plan 传的是拼接后的
    "/plan 目标"，叠加的 team/goal 会在入口丢掉，只能靠事后补写 mode_state
    打补丁）。全仓库又只有定义、没有调用者 —— 典型的"两套逻辑，其中一套是死的"。
    现在删掉重复实现，只做转发：真正的编排在 session_loop._chat_loop，
    单模式命令在 _slash 各分支里（/plan 自己会 route(整行) 记住完整 modes）。
    """
    try:
        from ..modes.router import parse_modes
    except Exception:
        return False
    modes, rest = parse_modes(line)
    if len(modes) <= 1:
        return False
    if not rest:
        print(f"{C.YELLOW}[!!] 模式叠加后缺少目标，用法：/plan /team /goal \"目标\"{C.RESET}")
        return True
    # 整行交给命令层：各分支自己解析完整前缀（/plan 会落 modes、/approve 照着跑）
    _slash(client, line, status)
    return True

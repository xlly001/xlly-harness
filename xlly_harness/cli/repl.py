"""TUI 前端 v2：底部状态行 + 单字命令 + 设置菜单。纯 ASCII。"""
# [2026-10-01] Windows 兼容垫片必须最先执行：它要在任何可能触碰
# POSIX 专有模块的代码之前就位。不加 try/except——它就是来兜底的，
# fail 就要立刻暴露，不能静默降级。
from . import _win_compat  # noqa: F401
import os
# [2026-09-28] 输出工具拆到独立模块（P1 拆分 repl.py）
from .output_util import (_phys_lines, _text_to_blocks,
                          _render_to_block)
import sys
import shutil
import subprocess
import time
import re
import unicodedata
from ..ui import C
from ..quiet import note as _qnote   # [2026-10-01] 统一到模块级：
# 原先散落在各函数里的局部导入会让 _qnote 变成局部名，
# 异常分支若没走到那行就 UnboundLocalError（_chat_loop 已中招）
from .. import config
from . import logo
from . import toolstyle as _ts
from .banner import _banner

WAKE_HELD = False
_PICKED_FILES = []
_LAST_USAGE = {}
_LAST_GOOD = {}   # 上一轮成功拿到的用量，用于流异常时兜底
_RICH_STATE = {"content_started": False, "skip_next_result": False, "streaming": False, "think_open": False, "_rline": ""}
# 已本地回显过的插话，用于对服务端 steer 事件去重
_STEER_ECHOED = []
# ask_user 提问状态：等待回答时，用户的下一次输入当作答案提交，而不是插话
_ASK_STATE = {"active": False, "question": "", "options": [], "allow_input": True}
_TOOL_START = {}
_TOOL_TOTAL = 0
_TOOL_DONE = 0
_TOOL_CALLED = 0   # [2026-09-29] 工具调用下标（独立于完成计数，修复全显示 1/N）
_MD_BUF = ""
_REASONING_BUF = ""   # 累积 reasoning
_THINK_DISP = None
_TURN_COUNT = 0
_LAST_REPLY = {"text": "", "ts": ""}
_TURN_META = {
    "start": 0.0,
    "steps": 0,
    "tools": 0,
    "tools_time": 0.0,
    "tokens": 0,
    "content_chars": 0,
    "had_content": False,
}
_LIVE_TICK = {"last": 0.0, "line_on": False}


_REASONING_SHOWN = False


# ── 宽度工具 ─────────────────────────────────






# ── 底部状态行 ───────────────────────────────
# 设计：状态行只在“空闲且没在打印内容/工具输出”时绘制。
# 一旦开始输出正文或工具结果，先清掉状态行并暂停（suppress），
# 到行尾的自然暂停再恢复，避免 \r 覆盖正文造成串行、串乱。
_STATUS = {"base": "", "active": False, "t0": 0.0, "suppress": False}






















# ── 输入框底边信息（模型 / 余额 / 模式） ─────
_IBOX = {"refreshing": False}












# [2026-10-02 fix] 初始状态写全：原来只有 {"q": None}，缺 active/thread，
# win_pump_start 时才补上——状态残缺让「线程是否还活着」的判断更容易出错。
_WIN_STDIN_PUMP = {"q": None, "active": False, "thread": None}




# ── 输入分流：回答提问 / 插话 / 中断 ───────────
_ABORT_WORDS = {"stop", "停", "取消", "interrupt", "中断"}










# ── 输出守卫：确保每轮回答都经过富文本渲染 ──
import re as _re_guard
import unicodedata as _ud_guard
from .inputbox import (_box_geom, _user_box, _ibox_info,
                        _ibox_rows, _ibox_reflow, _ibox_topline,
                        _read_user_input_nonblock, _ask_box,
                        _win_stdin_queue, _drain_kernel_paste)
from .turn_render import (_print_event, _print_turn_meta,
                          _flush_md, _close_think_box,
                          _think_summary, _out_push_text,
                          _out_push_rich, _out_close_text,
                          _out_flush, _log, _err_hint,
                          _hsl_to_rgb)
from .slash_commands import (_slash, _settings_menu,
                             _advanced_params, _reload_self,
                             _detect_media_intent, _route_input,
                             _init_readline)
from .session_loop import (_chat_loop, _run_turn,
                           _read_stdin_nonblock, _rl_prompt,
                           _save_history, _mask,
                           _split_opt_marker)
from .statusbar import (_live_tick, _dw, _tw, _wrap_width,
                        _status_draw, _status_start, _status_tick,
                        _status_pause, _status_resume,
                        _status_clear, _status_stop)







# ── Markdown 兜底 ────────────────────────────
# ── 延迟输出队列 ──────────────────────────────
# [2026-09-29 四次修复] 用户要求：所有给用户看的输出结果必须最后按顺序
# 一次性优化输出，不允许「出一段结果 -> 又冒出思考 -> 再出一段」的交错。
# 因此正文与富文本块统一入队，等整轮 final/end 时按生成顺序渲染；
# 思考框、工具执行行、intent 旁白仍实时显示，作为过程反馈。
_OUT_QUEUE = []













# ── 用量 ─────────────────────────────────────
def _render_plan(args):
    """渲染计划卡片。"""
    title = args.get("title", "计划")
    steps = args.get("steps", [])
    print()
    print(f"{C.BOLD}{C.MAGENTA}== 计划: {title} =={C.RESET}")
    print(logo.divider())
    for i, s in enumerate(steps, 1):
        action = s.get("action", "")
        why = s.get("why", "")
        tool_name = s.get("tool", "")
        print(f"  {C.CYAN}{i}.{C.RESET} {action}")
        meta = []
        if tool_name:
            meta.append(f"tool: {C.YELLOW}{tool_name}{C.RESET}")
        if why:
            meta.append(why)
        if meta:
            print(f"     {C.DIM}{'  |  '.join(meta)}{C.RESET}")
    print(logo.divider())
    print()





def _rainbow_bar(ratio, width):
    """HSL 色相 120°→360° 均匀插值（放松→紧张）。"""
    ratio = max(0.0, min(1.0, ratio))
    filled = max(0, min(width, int(round(ratio * width))))
    try:
        from . import ui_spec as _U
        if not _U.enabled():
            return "\u2588" * filled + "\u2591" * (width - filled)
    except Exception:
        pass
    out = []
    for i in range(filled):
        t = i / max(1, width - 1)
        h = 120.0 + 240.0 * t
        _r, _g, _b = _hsl_to_rgb(h, 0.95, 0.55)
        out.append("\033[38;2;" + str(_r) + ";" + str(_g) + ";" + str(_b) + "m\u2588")
    empty = width - filled
    if empty > 0:
        out.append("\033[90m")
        out.append("\u2591" * empty)
    out.append("\033[0m")
    return "".join(out)


def _box_row(text, inner_w):
    from .widths import dw as _wdw, sw as _wsw   # [2026-10-04] 收敛宽度/ANSI
    plain = _wsw(text)
    vw = _wdw(plain)
    if vw > inner_w:
        acc, cut = 0, []
        for ch in plain:
            cw = _wdw      # [2026-10-04] 宽度走 widths 单一事实源
            if acc + cw > inner_w - 1:
                break
            cut.append(ch)
            acc += cw
        text = "".join(cut) + "…"
        vw = acc + 1
    pad = " " * max(0, inner_w - vw)
    print(f"  {C.CYAN}\u2502{C.RESET} {text}{pad} {C.CYAN}\u2502{C.RESET}")




# ── render 工具块归一 ────────────────────────





def _trunc(s, n):
    s = str(s)
    return s if len(s) <= n else s[:n - 3] + "..."


def _indent_lines(text, prefix="       | ", max_lines=6):
    lines = str(text).split("\n")
    for l in lines[:max_lines]:
        print(f"{C.DIM}{prefix}{l}{C.RESET}")
    if len(lines) > max_lines:
        print(f"{C.DIM}{prefix}...（省略 {len(lines) - max_lines} 行）{C.RESET}")


def _ctx_ratio():
    """返回 (used_chars, limit, ratio)。

    [2026-10-01 fix] 原先是空壳——注释写着「从后端拿历史大小」，实际硬编码
    return 0，谁调用都拿到「占用 0%」。口径统一走 agent.context：
    分母是 history + 固定开销的整请求预算，和治理日志、状态栏同源。
    """
    try:
        from ..agent import context as _ctx
        from ..storage import sessions
        h = sessions.load() or []
        return _ctx.total_chars(h), _ctx.budget_chars(), _ctx._ratio(h)
    except Exception:
        from .. import config as _c
        return 0, int(getattr(_c, "MAX_CONTEXT_CHARS", 60000) or 60000), 0.0


def _ctx_bar(ratio, width=20):
    filled = int(round(ratio * width))
    if ratio >= 0.9:
        color = C.RED2
    elif ratio >= 0.7:
        color = C.ORANGE
    else:
        color = C.GREEN2
    return f"{color}{'█' * filled}{C.DIM}{'·' * (width - filled)}{C.RESET}"




def _tool_meta(preview):
    """统计工具结果的规模。"""
    text = str(preview)
    lines = text.count("\n") + 1
    chars = len(text)
    return lines, chars










# ── 思考框真彩渐变（[2026-09-29 三次升级]）──────────────
# 参照 color.py 真彩系统：边框沿色标逐行流动，长思考时有"呼吸感"。
# 不支持真彩时 color 模块自动降级 256 色；全不可用则退回原灰色。
_THINK_EDGE_SPAN = 30          # 一个渐变循环覆盖的行数
# 边框渐变色标：青 -> 蓝 -> 紫 -> 回青（首尾同色，循环处不跳变）
_THINK_EDGE_STOPS = [
    (0.00, (80, 200, 230)),
    (0.33, (120, 150, 255)),
    (0.66, (180, 140, 240)),
    (1.00, (80, 200, 230)),
]


def _seq(rgb):
    """按终端能力把 RGB 转成前景色转义：真彩 -> 256 色 -> 空串。"""
    try:
        from .color import truecolor as _tc, _rgb2xterm as _x2
        r, g, b = rgb
        if _tc():
            return "\033[38;2;%d;%d;%dm" % (r, g, b)
        return "\033[38;5;%dm" % _x2(r, g, b)
    except Exception:
        return ""


def _think_edge(idx):
    """按行号取思考框边框色（渐变循环流动）。

    真彩不可用时降级为 256 色，但仍然逐行取不同色 —— 效果是"流动感"
    而不是"整框一个死灰色"。颜色总开关关闭时返回空串（不吐转义码）。
    """
    on = False
    try:
        from .color import multi_lerp as _ml, enabled as _ce
        on = bool(_ce())
        if on:
            t = (int(idx) % _THINK_EDGE_SPAN) / float(_THINK_EDGE_SPAN)
            s = _seq(_ml(_THINK_EDGE_STOPS, t))
            if s:
                return s
    except Exception:
        on = True   # 判断不了能力就按能上色处理，走灰色兜底
    return (chr(27) + "[38;5;66m") if on else ""


def _think_body_color():
    """思考正文色：柔和浅灰蓝，长文久看不累。"""
    try:
        from .color import enabled as _ce
        if not _ce():
            return ""
    except Exception:
        _qnote(sys.exc_info()[1], "cli/repl:1305")
        pass
    return _seq((196, 208, 222)) or (chr(27) + "[38;5;250m")


def _think_title():
    """思考框标题：逐字渐变 thinking（青蓝 -> 淡紫）。"""
    try:
        from .color import multi_lerp as _ml, enabled as _ce
        if _ce():
            word = "thinking"
            n = len(word)
            stops = [(0.0, (90, 220, 235)), (1.0, (180, 150, 255))]
            out = []
            for i, ch in enumerate(word):
                t = 0.0 if n <= 1 else i / float(n - 1)
                out.append((_seq(_ml(stops, t)) or "") + ch)
            out.append("\033[0m")
            return " " + "".join(out) + " "
    except Exception:
        _qnote(sys.exc_info()[1], "cli/repl:1324")
        pass
    return " thinking "











# ── 设置菜单 ─────────────────────────────────


_ADV_FIELDS = [
    ("temperature", "温度", float),
    ("max_tokens", "最大输出 tokens", int),
    ("max_context_chars", "最大上下文字符", int),
    ("tool_timeout", "工具超时(秒)", int),
    ("llm_timeout", "模型超时(秒)", int),
    ("retry_times", "重试次数", int),
    ("plan_threshold", "规划阈值(步)", int),
]






# ── 斜杠命令 ─────────────────────────────────






# ── 对话循环 ─────────────────────────────────


_HIST_FILE = None














# ── 启动 ─────────────────────────────────────
def _acquire():
    global WAKE_HELD
    if not config.WAKE_LOCK or WAKE_HELD or not shutil.which("termux-wake-lock"):
        return
    subprocess.run(["termux-wake-lock"], check=False, timeout=8)
    WAKE_HELD = True


def _release():
    global WAKE_HELD
    if WAKE_HELD and shutil.which("termux-wake-unlock"):
        subprocess.run(["termux-wake-unlock"], check=False, timeout=8)
        WAKE_HELD = False


def _instance_port():
    """本终端应使用的服务端端口。

    [2026-10-05 收敛 · P0-2] 实现已移到 cli/session.py（唯一副本），
    这里保留同名薄包装，避免既有调用点改动。

    顺带修掉一个稳定性 bug：原实现在拿不到 ttyname 时会回退用 ppid 派生，
    而 ppid 每个新进程都不同 —— 实测同一终端连开三次得到 8942/8989/8880，
    等于每次启动都换端口、找不到共享后端。详见 session.instance_port 注释。
    """
    from .session import instance_port
    return instance_port()


def _server_base():
    """本终端对应的服务端地址。"""
    from .session import server_base
    return server_base()


def _ensure_server(timeout=8.0):
    """拉起后端并等待就绪（实现见 cli/session.spawn_backend）。"""
    from .session import spawn_backend
    return spawn_backend(wait=timeout, log=print)


def _load_client():
    """返回 (client, alive)；地址解析与连接都走 cli/session。"""
    from .session import connect
    return connect(log=print)


def _reconnect(client, quiet=False):
    """后端断线时自动重连（实现见 cli/session.reconnect）。

    [2026-09-28 fix] TUI 原先只在启动时 _ensure_server 一次；运行中后端
    重启/崩溃后，发消息会一直失败，用户看起来就是"无法输入"。
    这里做：探测 -> 不在就拉起 -> 等待就绪 -> 返回是否恢复。
    """
    from .session import reconnect
    return reconnect(quiet=quiet, log=print)


def _fit_terminal(target_cols=80, target_rows=28):
    """把终端网格调整到标准尺寸，之后锁住不改。
    注意：Termux 会通过缩字号来适配新网格，字体大小程序改不了。"""
    import shutil
    import time as _t
    try:
        cur_cols, cur_rows = shutil.get_terminal_size()
    except Exception:
        return
    # 已经比目标大 -> 不动（尊重大屏）
    if cur_cols >= target_cols and cur_rows >= target_rows:
        return
    new_cols = max(cur_cols, target_cols)
    new_rows = max(cur_rows, target_rows)
    # CSI 8 ; rows ; cols t  —— 请求终端调整为 rows×cols 网格
    try:
        sys.stdout.write(f"\033[8;{new_rows};{new_cols}t")
        sys.stdout.flush()
        _t.sleep(0.15)
    except Exception as _e:
        _qnote(_e, "cli/repl:2258")


def _lock_terminal_size():
    """启动后忽略 SIGWINCH，避免用户缩放让布局错乱。"""
    import signal as _sig
    try:
        _sig.signal(_sig.SIGWINCH, _sig.SIG_IGN)
    except Exception as _e:
        _qnote(_e, "cli/repl:2267")




def _probe_backend(client, timeout=60):
    """取后端状态。重启空窗里静默等待，不把栈抛给用户。

    [2026-10-01 fix] 此前 main() 里直接 client.status()，
    裸调没兜底：后端还没起来就抛异常，主循环根本进不去。
    """
    st = client.status()
    if isinstance(st, dict) and not st.get("error"):
        return st
    print("[!!] 后端正在重启，等待 %d 秒…" % timeout)
    if client.wait_ready(timeout=timeout):
        print("[ok] 后端已恢复")
        st = client.status()
        if isinstance(st, dict) and not st.get("error"):
            return st
    # [2026-10-16 修·路径唯一事实源] 原来写死 `~/.xlly_harness/logs/server.log`，
    # 而真实日志在**数据根**下（U 盘布局就是 <XLLY_DATA>/logs/）→ 用户照做找不到。
    try:
        from .. import config as _C
        _logdir = os.path.join(_C.ROOT_DIR, "logs")
    except Exception:                                            # noqa: BLE001
        _logdir = "(数据根)/logs"
    print("[!!] 后端未恢复，请查看 %s" % os.path.join(_logdir, "server.log"))
    return {"error": "后端未恢复"}


def _auto_resume(client):
    """重连成功后自动接续上一轮未完成的任务，用户零输入。

    [2026-10-01 fix] 原先只有服务端在启动时 check_and_resume，客户端
    从不主动问；后端重启期间客户端报错退出，用户被迫手打「继续」。
    """
    try:
        p = client.pending_turn()
        if not (isinstance(p, dict) and p.get("pending")):
            return False
        t = p.get("turn") or {}
        tid = t.get("turn_id") or p.get("turn_id") or ""
        print("[-] 发现待续接任务，正在自动接续…")
        r = client.resume_turn(tid)
        if isinstance(r, dict) and r.get("resumed"):
            print("[ok] 已自动接续：%s" % (r.get("turn_id") or tid))
        else:
            print("[*] 接续未生效：%s" % ((r or {}).get("reason") or "未知"))
        return True
    except Exception:
        return False


def _show_resumed_history():
    """启动时把当前会话的历史完整画出来。

    [2026-10-02 按用户要求改成完整恢复] 前一版只给最近 6 条做「定位」，
    用户明确要求「恢复完整历史对话」——那就全放，不再截条数、不再截行数。

    实测成本：一个 1400 条的对话渲染 3480 行只要 0.1 秒左右，
    所以「完整」在性能上完全不是负担，唯一代价是屏幕会刷得比较长
    （手机窄屏下 5800 行左右，往上滚查看即可）。

    仍然跳过的：系统注入的头消息（「当前会话：xxx 工作目录：yyy」）和
    「（系统提示…）」那类——它们不是真实对话内容，出现在回放里很突兀。
    """
    try:
        from ..storage import sessions
        from ..state import STATE
        from .inputbox import _user_box
        ws = STATE.get("workspace", "default")
        sn = sessions.get_current_session(ws)
        # [2026-10-02] 走 load_fast：DB 优先（有索引、快），JSON 保底
        h = sessions.load_fast(ws, sn) or []
    except Exception:
        return
    msgs = []
    for m in h:
        role = m.get("role")
        txt = str(m.get("content") or "")
        if not txt.strip():
            continue
        # [2026-10-02 修] 跳过 system 消息：历史里存着系统提示词本身
        # （实测回放里会出现「【说话方式 · 最高优先级】」这种提示词原文，
        #  甚至把总行数从三千多撑到一万二——那些不是对话内容）。
        if role in ("system", "tool"):
            continue
        if role == "user" and txt.startswith(
                ("当前会话：", "当前会话:", "（系统", "(系统")):
            continue
        msgs.append((role, txt))
    if not msgs:
        return
    try:
        buf = []
        n_user = n_asst = 0
        for role, txt in msgs:
            if role == "user":
                n_user += 1
                buf.append(_user_box(txt, tag="你"))
            else:
                n_asst += 1
                # [CLI 输出规范 v1] 回放正文用与实时输出同一条渲染链路：
                # 之前是 `绿色█ + 原文逐行`，历史里的 Markdown/代码块在回放时
                # 全是裸文本，和实时渲染完全两副样子（用户会以为"以前的消息坏了"）。
                try:
                    from . import body_render as _body_mod
                    from .widths import term_width as _twidth
                    buf.extend(_body_mod.render_text(txt, cols=_twidth(80)))
                except Exception:
                    for l in txt.split("\n"):
                        buf.append(f"{C.GREEN}\u2588{C.RESET} {l}")
        out = "\n".join(buf)
        print(f"\n{C.DIM}── 完整恢复对话 {C.CYAN}{sn}{C.DIM}"
              f"（{n_user} 轮 / agent {n_asst} 条，共 {out.count(chr(10)) + 1} 行）──{C.RESET}")
        print(out)
        print(f"{C.DIM}── 换对话或重看用 {C.RESET}{C.CYAN}/resume{C.RESET}"
              f"{C.DIM}；直接问就行 ──{C.RESET}\n")
    except Exception as _e:
        _qnote(_e, "cli/repl.py:628")


def _cli_usage() -> str:
    """命令行用法（供 --help 用）。"""
    return (
        "XLLY 命令行\n"
        "\n"
        "不带子命令：进入交互界面（原有行为，不变）。\n"
        "带子命令：按命令行执行，可被脚本 / CI / 编辑器调用：\n"
        "  xlly run -p <任务内容>   非交互执行一轮（--json / --jsonl）\n"
        "  xlly sessions [--json]   列出会话（当前会话带 *）\n"
        "  xlly version             打印版本号\n"
        "  xlly help                查看子命令用法\n"
        "\n"
        "其他入口：\n"
        "  python -m xlly_harness.cli.repl          本入口\n"
        "  python -m xlly_harness.boot.bootstrap    便携总入口"
        "（--ui repl|wui、--portable-info）\n"
        "  python run_server.py                     HTTP 后端（默认 8765）\n"
        "\n"
        "进入界面后用 /help 查看全部斜杠命令。\n"
    )


def main(argv=None):
    """入口。

    [2026-10-04 fix] 原签名是 main()（无参数），而
    xlly_harness/boot/bootstrap.py:226 专门用 co_argcount 判断要不要把参数
    转交过来 —— 结果永远走「不传」那条路，命令行参数被**静默丢弃**：
    写 --help 也毫无反应，界面照常起来，用户只会以为参数没生效（或者自己写错了）。
    这类「不报错、只是没反应」正是本项目的主要故障形态，所以这里把参数接住，
    并且对不认识的参数**明确报出来**，而不是继续吞掉。
    argv 为 None 时仍读 sys.argv[1:]，因此直接
    `python -m xlly_harness.cli.repl --help` 也终于有反应了。
    """
    argv = list(sys.argv[1:] if argv is None else argv)
    # [2026-10-20 新增] 子命令门面：xlly run / sessions / version / help。
    # 只在明确传了已知子命令时才转交；空参数照旧进交互界面（默认行为不变）。
    # 未知参数也返回 None，仍走下面原来的「忽略不认识的参数」路径。
    if argv:
        try:
            from . import entry as _entry
            _sub_rc = _entry.dispatch(argv)
        except Exception as _e:                                  # noqa: BLE001
            # [D6.1] 子命令执行出错不能静默吞掉：报出来并以退出码 2 收场，
            # 绝不「假装没认出来」然后进入交互界面（用户铁律：不谎报完成）。
            _qnote(_e, "cli/repl.py:cli_subcommand")
            sys.stderr.write("[cli] 子命令执行出错：%s\n" % _e)
            _sub_rc = 2
        if _sub_rc is not None:
            return int(_sub_rc)
    if any(a in ("-h", "--help") for a in argv):
        print(_cli_usage())
        return 0
    unknown = [a for a in argv if a.startswith("-")]
    if unknown:
        print(f"[..] 忽略不认识的参数：{' '.join(unknown)}（--help 看用法）")

    from .. import config_loader, config as cfgmod
    cfg = config_loader.load()
    cfgmod.apply(cfg)

    _init_readline()

    # [2026-10-02] 缺 API Key 时给一次交互引导：让用户粘贴并写入明文
    # secrets.toml。已有 Key / 非 TTY 时静默跳过，不影响启动。
    try:
        from .. import config_loader as _cl
        _cl.ensure_api_key(interactive=True)
    except Exception as _e:
        _qnote(_e, "cli/repl.py:678")

    _ensure_server()
    client, alive = _load_client()
    if not alive:
        # [2026-10-02 fix] 连不上后端时给出清晰指引并优雅退出，
        # 不再让前端在重试里无限等待。
        print(f"\n{C.RED}[!!] 无法连接后端（未启动或启动失败）{C.RESET}")
        print("    后台启动方法（任选其一）：")
        try:
            from ..platforms import get_platform_adapter
            print(f"      {get_platform_adapter().get_restart_cmd()}")
        except Exception:
            print("      nohup xlly-server >/dev/null 2>&1 &")
        print("    启动后再运行：xlly")
        return 1

    _banner(client)
    # [2026-10-09 新增] 启动时如实打印数据根与来源。便携版曾出现"启动入口没注入
    # XLLY_DATA → 落到 ~/.xlly_harness → 插件/经验/历史全读空库，界面毫无提示"。
    # 一行灰字比事后排查便宜得多；两个数据根真有分歧时给出明确告警。
    try:
        from .. import config as _cfg
        from ..ui import C as _C
        _rr = _cfg.root_report()
        print("%s  数据根：%s（来源 %s）%s"
              % (_C.DIM, _rr["root"], _rr["origin"], _C.RESET))
        if _rr.get("divergence"):
            print("%s  [!!] %s%s" % (_C.YELLOW, _rr["divergence"], _C.RESET))
    except Exception as _e:
        _qnote(_e, "cli/repl.py:708")

    _acquire()
    try:
        _auto_resume(client)
        # [2026-10-02 历史对话恢复] 启动时把上次对话的尾巴画出来，
        # 免得用户对着空屏幕不知道自己在哪。
        _show_resumed_history()
        while True:
            try:
                status = _probe_backend(client)
                r = _chat_loop(client, status)
                _save_history()
                if r == "quit":
                    break
            except KeyboardInterrupt:
                print()
                try:
                    ans = input("退出？(y/N) ").strip().lower()
                    if ans == "y":
                        break
                except (EOFError, KeyboardInterrupt):
                    print()
                    break
    finally:
        _release()
    print(f"\n{C.MAGENTA}再见{C.RESET}")
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)

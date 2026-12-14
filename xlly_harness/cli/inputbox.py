"""TUI 输入框与提问框（[2026-10-01 P1] 从 cli/repl.py 拆出）。

纯搬运。这里放的是「用户怎么把字打进来、框怎么画」的一整套：
输入框几何、余额信息条、Windows 下的 stdin 泵、非阻塞读、提问框。

跟 statusbar 一样，repl 里的共享全局一律走 _R() 延迟取用，保证等价。
"""
from ..utils import os_compat
import os
import re
import sys
import time

from .. import config
from ..quiet import note as _qnote
from ..ui import C
from .statusbar import _dw, _status_clear




def _RPL():
    """延迟取得 repl 模块（避免循环导入）。"""
    from . import repl
    return repl


def _box_geom(cols, head, info=None):
    """输入框/用户框共用的几何计算。

    返回 (inner, top, bottom)：
      inner  框内可用宽度
      top    顶边整行（含 2 空格缩进，head 居左、info 居右嵌在顶边）
      bottom 底边整行（光板，不带信息）

    [2026-09-29 三次升级] 用户反馈：终端里 input() 期间底边不显示，
    底边挂信息等于白挂。故所有信息（模型/余额/模式）统一挪到上边框，
    输入时先打印上边框，信息一眼可见。
    上边框布局：  ╭─ 你·ws/sess ──── 模型 · 余额 · 模式 ─╮
    宽度不够时先按部件裁 info，再裁 head，保证左右框线对齐。
    """
    # [2026-10-02 fix] 去掉 66 列硬上限:实时宽度已被收口层拿到,
    # 再 cap 66 就把输入框钉回半截(用户看到的「输入框短」)。
    # min(16, ...) 下限保留,防极端窄屏。
    inner = max(16, cols - 6)
    head_s = head if head.startswith(" ") else f" {head} "
    info_s = f" {info} " if info else ""
    # 顶边可用宽 = inner + 2(左右角) - 2(╭‑/尾) ... 与原实现等宽
    avail = inner - 1 - _dw(head_s)
    while info_s and _dw(info_s) > avail - 2:
        parts = [p for p in info_s.strip().split(" \u00b7 ")]
        if len(parts) <= 1:
            info_s = ""
            break
        parts.pop()
        info_s = " " + " \u00b7 ".join(parts) + " "
    used = _dw(head_s) + _dw(info_s)
    fill = max(1, inner - 1 - used)
    if info_s:
        left = max(1, fill // 2)
        right = max(1, fill - left)
        top = ("  \u256d\u2500" + head_s + "\u2500" * left + info_s
               + "\u2500" * right + "\u256e")
    else:
        top = "  \u256d\u2500" + head_s + "\u2500" * fill + "\u256e"
    bottom = "  \u2570" + "\u2500" * inner + "\u256f"
    return inner, top, bottom


def _user_box(text, tag="你", color=None, footer=None):
    """把用户输入 / 插话渲染成带上下边框的输入框。

    text 为输入内容，tag 显示在顶边左侧，footer（模型/余额等信息）
    嵌在顶边右侧 —— 与输入框保持一致，避免底边信息看不到。
    """
    try:
        from .rich import _wrap_display
    except Exception:
        _wrap_display = None
    if color is None:
        color = C.CYAN if str(tag).startswith("你") else C.ORANGE
    # [2026-10-02 补] 与 _reply_box 同理：走统一宽度入口，
    # 别让「块」和「框」各拿一个宽度。
    try:
        from . import widths as _widths
        cols = _widths.term_width(80)
    except Exception:
        try:
            cols = os_compat.get_terminal_width()
        except Exception:
            cols = 80
    inner, top, bottom = _box_geom(cols, f" {tag} ", footer)
    lines = [f"{color}{top}{C.RESET}"]
    body = str(text).split("\n") if text not in (None, "") else ([] if text == "" else [""])
    for para in body:
        segs = (_wrap_display(para, inner - 2) if _wrap_display
                else [para]) or [""]
        for seg in segs:
            pad = max(0, inner - 2 - _dw(seg))
            # [CLI 输出规范 v1] 用户输入正文用 user 角色色（青蓝），与边框同色系；
            # 之前正文是终端默认白，和 agent 正文糊在同一屏里。
            try:
                from . import ui_spec as _U
                _seg = _U.style(seg, "user")
            except Exception:
                _seg = seg
            lines.append(
                f"  {color}\u2502{C.RESET} {_seg}{' ' * pad} {color}\u2502{C.RESET}")
    lines.append(f"{color}{bottom}{C.RESET}")
    return "\n".join(lines)


def _reply_box(text, tag="XLLY", color=None, footer=None):
    """把 agent 的正文回复包成与用户输入框同款的上下边框。

    [2026-10-02 新增] 用户要求：agent 正文也用同样的边框，只换颜色——
    这样一问一答在滚动里是一对对称的框，一眼分得清谁说的。

    与 _user_box 的关键区别：正文通常已经排过版（标题渐变、列表对齐、
    代码块缩进），所以**不主动重排**——只有某行确实超出框内宽度时才折，
    否则会把已经对齐好的内容重新打散。

    颜色约定：用户框青色（你），agent 框绿色（XLLY），插话橙色。
    """
    try:
        from .rich import _wrap_display
    except Exception:
        _wrap_display = None
    if color is None:
        color = C.GREEN
    # [2026-10-02 补] 原来直连 os_compat，绕过了统一宽度入口——
    # 结果是 XLLY_COLUMNS 这类覆盖只对块渲染生效、对边框不生效，
    # 同一个屏幕上出现两种宽度的框。现在和渲染块走同一个事实源。
    try:
        from . import widths as _widths
        cols = _widths.term_width(80)
    except Exception:
        try:
            cols = os_compat.get_terminal_width()
        except Exception:
            cols = 80
    inner, top, bottom = _box_geom(cols, f" {tag} ", footer)
    avail = max(8, inner - 2)
    lines = [f"{color}{top}{C.RESET}"]
    for para in str(text).split("\n"):
        if _wrap_display is not None and _dw(para) > avail:
            segs = _wrap_display(para, avail) or [""]
        else:
            segs = [para]
        for seg in segs:
            pad = max(0, avail - _dw(seg))
            lines.append(
                f"  {color}\u2502{C.RESET} {seg}{' ' * pad} {color}\u2502{C.RESET}")
    lines.append(f"{color}{bottom}{C.RESET}")
    return "\n".join(lines)


def _ibox_topline(tag, cols):
    """生成输入态的上边框（含模型/余额/模式），供 input() 前打印。"""
    _, top, _ = _box_geom(cols, f" {tag} ", _ibox_info(cols))
    return f"{C.CYAN}{top}{C.RESET}"


def _ibox_refresh_balance():
    """后台线程刷新余额缓存：绝不在输入回显时同步联网，避免卡住打字。

    [2026-09-29] balance.query_balance 有 30 秒缓存，缓存过期时同步调用
    会阻塞若干秒（手机网络更慢）。这里只在过期时后台拉一次，本轮先显示
    上一次的已知值，下次刷新自然更新。
    """
    if _RPL()._IBOX.get("refreshing"):
        return
    _RPL()._IBOX["refreshing"] = True

    def _worker():
        try:
            from .. import balance as _bal_mod
            _bal_mod.query_balance(timeout=3)
        except Exception:
            _qnote(sys.exc_info()[1], "cli/repl:284")
            pass
        finally:
            _RPL()._IBOX["refreshing"] = False

    try:
        import threading
        threading.Thread(target=_worker, daemon=True).start()
    except Exception:
        _RPL()._IBOX["refreshing"] = False


def _ibox_balance_text():
    """读余额缓存；过期就后台刷新，返回当前已知值（不阻塞输入）。"""
    try:
        from .. import balance as _bal_mod
        cache = getattr(_bal_mod, "_BAL_CACHE", {}) or {}
        res = cache.get("result")
        # 节流：至少间隔 30 秒才发起一次后台查询，避免每敲一句都发请求
        now = time.time()
        try:
            _last_try = float(_RPL()._IBOX.get("last_try", 0.0))
        except (TypeError, ValueError):
            # 内部状态被写坏（比如手工改过渲染态）时不该让渲染路径崩，按"没查过"处理
            _last_try = 0.0
        if now - _last_try >= 30:
            _RPL()._IBOX["last_try"] = now
            _ibox_refresh_balance()
        if res and res.get("available"):
            sym = {"USD": "$", "CNY": "\u00a5"}.get(res.get("currency", "CNY"),
                                                    "\u00a5")
            return f"{sym}{float(res['balance']):.2f}"
    except Exception:
        _qnote(sys.exc_info()[1], "cli/repl:311")
        pass
    return "--"


def _ibox_info(width):
    """输入框底边信息文本：模型 · 余额 · 模式（窄屏从尾部裁剪）。"""
    parts = []
    # [2026-09-29 fix2] 输入框底行也走 status_facts()，和状态栏/横幅同源，
    # 避免同一屏里模型名、预设中文名出现两种写法。
    try:
        _f = config.status_facts()
        if _f.get("model"):
            parts.append(_f["model"])
    except Exception:
        _qnote(sys.exc_info()[1], "cli/repl:325")
        pass
    parts.append("\u4f59\u989d " + _ibox_balance_text())
    try:
        if _f.get("preset"):
            parts.append(_f["preset"])
    except Exception:
        _qnote(sys.exc_info()[1], "cli/repl:331")
        pass
    text = " \u00b7 ".join(parts)
    limit = max(10, width - 10)
    while len(parts) > 1 and _dw(text) > limit:
        parts.pop()
        text = " \u00b7 ".join(parts)
    return text


def _ibox_rows(echo_text, prompt_w, cols):
    """输入回显实际占了几行（含软换行），用于算准擦除行数。"""
    rows = 0
    first = True
    for seg in str(echo_text).split("\n"):
        w = _dw(seg) + (prompt_w if first else 0)
        rows += max(1, (w + cols - 1) // cols) if cols > 0 else 1
        first = False
    return max(1, rows)


def _ibox_reflow(echo_text, show_text, prompt_w, cols, head, tag, footer,
                 top_rows=0):
    """擦掉输入时的原始回显，改画成完整输入框（信息在上边框）。

    [2026-09-29 三次升级] 输入前会先打印一行上边框（含模型/余额/模式），
    所以要额外多擦 top_rows 行（默认 1）把它一起抹掉，再重绘成完整框。

    安全阀：算出的擦除行数 >14 行时不擦，退化为「保留原回显 + 只补下框线」，
    避免行数算错（软换行/宽字符）把上方正文吃掉。
    """
    rows = _ibox_rows(echo_text, prompt_w, cols) + max(0, int(top_rows))
    wiped = False
    if rows <= 14:
        try:
            sys.stdout.write("\r\x1b[2K" + ("\x1b[A\r\x1b[2K" * rows))
            sys.stdout.flush()
            wiped = True
        except Exception:
            wiped = False
    if not wiped:
        _status_clear()
        _, _, bottom = _box_geom(cols, f" {tag} ", footer)
        print(f"{C.CYAN}{bottom}{C.RESET}")
        return
    _status_clear()
    print(_user_box(show_text, tag=tag, footer=footer))


def _win_stdin_queue():
    """[2026-09-28 fix] Windows 下 select 只支持 socket、对 stdin 直接抛
    OSError（被 except 吞掉后主循环永远读不到输入）。改用后台守护线程
    读行 + 队列，向调用方提供等价的非阻塞语义。懒加载，仅 nt 使用。

    [2026-10-02 fix · TUI 第二轮死亡根因] 旧泵是
    while True: sys.stdin.readline() —— 永不停止地抢 stdin。第一次
    turn 的 stream 期间泵被拉起后，turn 结束回到 input() 时**泵仍在
    阻塞读**：用户打的下一行被泵抢进队列，而队列只在 turn 运行时
    （on_idle）才被消费 —— 主线程 input() 永远等不到那行字，
    表现为「第一次对话后 TUI 死亡、输入有回显但程序收不到」。

    新泵：msvcrt 轮询逐字符攒行，只在 _WIN_STDIN_PUMP["active"] 为真
    （turn 运行期）时读；win_pump_stop() 置 False 后线程 <=0.05s 自行
    退出，stdin 归还主线程 input()。非 nt 直接不读（input() 独占）。"""
    import queue as _queue
    import threading as _threading
    st = _RPL()._WIN_STDIN_PUMP
    if st.get("q") is None:
        st["q"] = _queue.Queue()
    # [2026-10-02 fix · 插话失效根因] 判据必须是「线程还活着吗」，而不是
    # 「引用是不是 None」。泵在 active=False 时自行退出循环，但 st["thread"]
    # 仍然指着那个已死的线程对象；下一轮 turn 再 win_pump_start 时，旧判据
    # 看到 thread 非 None 就认为「泵已经在跑」，于是**不启动新线程**——
    # 表现为「第一轮还能插话，从第二轮起怎么打字都插不进去」。
    _th = st.get("thread")
    if st.get("active") and (_th is None or not _th.is_alive()):
        _th = _threading.Thread(target=_pump, daemon=True)
        st["thread"] = _th
        _th.start()
    return st["q"]


def _pump():
    """可停 stdin 泵：msvcrt 轮询逐字符攒行（仅 nt 调用）。"""
    import msvcrt
    import signal as _signal
    import time as _t
    st = _RPL()._WIN_STDIN_PUMP
    buf = ""

    def _redraw_echo(cur):
        """覆盖式重画输入回显：先清行再写，保证只占自己那一行。

        [2026-10-02 修] 原来是逐字符 append，一旦有别的输出插进来，
        后面画的字就会和输出粘在同一行。
        """
        try:
            sys.stdout.write("\r\x1b[2K  > " + cur)
            sys.stdout.flush()
        except Exception as _e:
            _qnote(_e, "cli/inputbox.py:322")

    def _clear_echo():
        """擦掉输入回显那一行，把屏幕还给正文输出。"""
        try:
            sys.stdout.write("\r\x1b[2K")
            sys.stdout.flush()
        except Exception as _e:
            _qnote(_e, "cli/inputbox.py:330")

    while st.get("active"):
        try:
            if not msvcrt.kbhit():
                _t.sleep(0.03)
                continue
            ch = msvcrt.getwch()
        except Exception:
            _t.sleep(0.1)
            continue
        if ch in ("\r", "\n"):
            st["q"].put(buf + "\n")
            # [2026-10-02 修] 提交后必须擦掉屏幕上那行打字回显。
            # 不擦的话它会和随后渲染的「插话」框粘在同一行，
            # 实测显示成「插话  ╭─ 插话 ─...」——用户看到的是
            # 「插话没生效」，其实早就投递成功了。
            _clear_echo()
            buf = ""
            st["typing"] = ""
        elif ch in ("\x08", "\x7f"):
            buf = buf[:-1]
            st["typing"] = buf
            _redraw_echo(buf)
        elif ch in ("\xe0", "\x00"):
            try:
                msvcrt.getwch()
            except Exception as _e:
                _qnote(_e, "cli/inputbox.py:358")
        elif ch == "\x03":
            os.kill(os.getpid(), _signal.SIGINT)
        else:
            buf += ch
            st["typing"] = buf
            if ch.isprintable():
                _redraw_echo(buf)
    # 退出：半行无法回放 stdin，丢弃（边缘情况，可重输）


def win_pump_typing():
    """用户当前正在输入但还没回车的内容。非 nt 或泵没跑时返回空串。

    [2026-10-02 新增 · 插话体验根因] 状态行每 0.15 秒用 \\r 原地重绘一次
    （「工具运行中 N 个 · 3.2s」），而 on_idle 的第一步就是刷新状态行。
    用户一打字，字符被泵回显出来，下一帧状态行又把整行擦掉——
    屏幕上看就是「打字没反应 / 打不进去」，其实字进去了又被擦了。

    所以状态行刷新前先问这里：有人在打字就让开这一行，别抢。
    """
    if os.name != "nt":
        return ""
    try:
        return _RPL()._WIN_STDIN_PUMP.get("typing") or ""
    except Exception:
        return ""


def win_pump_start():
    """turn 运行期间激活 stdin 泵（仅 nt；非 nt 为 no-op）。"""
    if os.name != "nt":
        return
    st = _RPL()._WIN_STDIN_PUMP
    st["active"] = True
    _win_stdin_queue()


def win_pump_stop():
    """turn 结束后停泵：stdin 归还主线程 input()（修复第二轮死亡）。"""
    if os.name != "nt":
        return
    _RPL()._WIN_STDIN_PUMP["active"] = False


def _drain_win_pending():
    """[2026-10-02 fix] 回收泵队列里遗留的完整行（用户在上一轮尾声输入、
    未被 on_idle 消费的），返回合并文本（可含多行）；无则 None。"""
    try:
        if os.name != "nt":
            return None
        q = _RPL()._WIN_STDIN_PUMP.get("q")
        if q is None:
            return None
        lines = []
        while True:
            try:
                x = q.get_nowait()
            except Exception:
                break
            if x and x.strip():
                lines.append(x.rstrip("\r\n").strip())
        if not lines:
            return None
        return "\n".join(lines)
    except Exception:
        return None


def _ask_box(question, options, allow_input=True, footer=None):
    """渲染提问框：顶边打标题，中间是问题，下面列编号选项，末行给提示。"""
    try:
        from .rich import _wrap_display
    except Exception:
        _wrap_display = None
    try:
        cols = os_compat.get_terminal_width()
    except Exception:
        cols = 80
    inner, top, bottom = _box_geom(cols, " 需要你定一下 ", footer)
    out = [f"{C.CYAN}{top}{C.RESET}"]

    def put(text, color=""):
        segs = (_wrap_display(str(text), inner - 2)
                if _wrap_display else [str(text)]) or [""]
        for seg in segs:
            pad = max(0, inner - 2 - _dw(seg))
            out.append(f"  {C.CYAN}\u2502{C.RESET} {color}{seg}{C.RESET}"
                       f"{' ' * pad} {C.CYAN}\u2502{C.RESET}")

    put(question)
    opts = list(options or [])
    if opts:
        put("")
        for i, o in enumerate(opts, 1):
            put(f"{i}) {o}", C.YELLOW)
    put("")
    if opts and allow_input:
        hint = "回数字选一个，或直接打字说你的想法"
    elif opts:
        hint = "回数字选一个"
    else:
        hint = "直接打字回答"
    put(f"-> {hint}", C.DIM)
    out.append(f"{C.CYAN}{bottom}{C.RESET}")
    return "\n".join(out)


def _read_user_input_nonblock():
    """非阻塞检查 stdin。有完整一行就返回，否则 None。"""
    try:
        if os.name == "nt":
            # [2026-09-28 fix] Windows 路径：从队列取后台线程读到的行
            try:
                line = _win_stdin_queue().get_nowait()
            except Exception:
                return None
            if not line:
                return None
            line = line.rstrip("\n")
            # [2026-10-02 fix] 多行粘贴：把队列里已就绪的后续行合并进来，
            # 否则它们会被后续轮次当成「插话」逐条吃掉。
            _merged_win = _drain_win_paste(line)
            if _merged_win is not None:
                line = _merged_win
            line = re.sub(r"\x1b\[[0-9;]*[A-Za-z~]", "", line)
            line = re.sub(r"\x1b.", "", line)
            line = line.strip()
            return line or None
        import select
        r, _, _ = select.select([sys.stdin], [], [], 0)
        if not r:
            return None
        line = sys.stdin.readline()
        if not line:
            return None
        line = line.rstrip("\n")
        # [2026-09-29 fix] 多行粘贴：把立即就绪的后续行合并为一条插话，
        # 避免一次粘贴被拆成多条消息连续轰炸。
        _merged = _drain_kernel_paste(line)
        if _merged is not None:
            line = _merged
        line = re.sub(r"\x1b\[[0-9;]*[A-Za-z~]", "", line)
        line = re.sub(r"\x1b.", "", line)
        line = line.strip()
        if not line:
            return None
        return line
    except Exception:
        return None


def _drain_win_paste(first_line, max_lines=2000, gap=0.06):
    """Windows 版「粘贴合并」：从后台 stdin 队列里收走已就绪的后续行。

    [2026-10-02 fix] 原来的 _drain_kernel_paste 在 os.name=="nt" 时直接
    return None，而 Windows 输入分支也压根没调它 —— 结果在 Windows 上
    粘贴多行时，第一行进 input()，其余行从这个队列里被逐条取走，
    表现为「粘贴内容变成一条条插话、且第一行先被发出去」。

    Windows 上没有 select(stdin)，但已有 _win_stdin_queue 这个后台读行
    队列，直接从中搬运即可。多行粘贴是分批到的，所以用「收完一行续期」
    的方式等待，避免误把下一轮真正的新输入也吞掉。
    """
    try:
        if os.name != "nt":
            return None
        q = _win_stdin_queue()
        lines = [first_line]
        import time as _t
        deadline = _t.time() + gap
        while len(lines) < max_lines:
            try:
                nxt = q.get_nowait()
            except Exception:
                if _t.time() > deadline:
                    break
                _t.sleep(0.005)
                continue
            if not nxt:
                break
            lines.append(nxt.rstrip("\r\n"))
            deadline = _t.time() + gap
        if len(lines) <= 1:
            return None
        return "\n".join(lines)
    except Exception:
        return None


def _drain_kernel_paste(first_line, max_lines=2000, gap=0.04):
    """把回车瞬间仍在缓冲里的后续整行并回当前输入（粘贴兜底）。

    [2026-09-29 fix] 终端不支持 bracketed paste 时，多行粘贴只有首行
    走 input()，其余行残留在内核缓冲，下一轮 input() 会立刻读走它们
    并逐条自动发送（表现为「粘贴第一行先发出去、其余行轰炸式发出」）。
    这里在 input() 返回瞬间检查是否已有后续完整行；有就一并收进来。
    非 tty / 无数据 / 异常场景一律返回 None（保持原行为不变）。
    """
    try:
        if os.name == "nt" or not sys.stdin.isatty():
            return None
        import select as _sel
        lines = [first_line]
        while len(lines) < max_lines:
            r, _, _ = _sel.select([sys.stdin], [], [], gap)
            if not r:
                break
            nxt = sys.stdin.readline()
            if not nxt:
                break
            lines.append(nxt.rstrip("\r\n"))
        if len(lines) <= 1:
            return None
        return "\n".join(lines)
    except Exception:
        return None


def _drain_win_console_paste(first_line, gap=0.05, max_lines=2000,
                             max_chars=200000):
    """Windows 主提示符上的粘贴合并：直接读走控制台缓冲里的剩余字符。

    [2026-10-03 fix · TUI 多行粘贴被拆成多次提交的根因]
    主输入走的是阻塞 input()，那时 win_pump_stop() 已经把泵停掉
    （不停会和 input() 抢 stdin，第二轮必死）。于是两条既有兜底都不通：

      - _drain_kernel_paste 在 nt 上有平台守卫，恒返回 None；
      - _drain_win_paste 读的是泵队列，而此刻泵没跑 -> 队列是空的。

    结果是主提示符上的多行粘贴**从来没被合并过**：input() 只收走第一行
    并立即提交，剩余字符留在控制台缓冲里；紧接着 _run_turn 调
    win_pump_start()，泵把它们逐行收进队列，再被 on_idle 当「插话」
    一条条吃掉 —— 用户看到的就是「第一行先发出去、其余被拆成好几次提交」。

    这里在 input() 返回的瞬间用 msvcrt 把缓冲里剩余的字符读走、拼回
    完整多行文本。泵此时是停的，不会有人抢。每收到一个字符就把 deadline
    续期，收不到就按 gap 收手，避免把「下一轮真正的新输入」也吞掉。
    找不到残留时返回 None，行为与改动前完全一致。
    """
    try:
        if os.name != "nt" or not sys.stdin.isatty():
            return None
        import msvcrt
        import time as _t
        lines = [first_line]
        buf = ""
        total = len(first_line)
        last_cr = False
        deadline = _t.time() + gap
        while len(lines) < max_lines and total < max_chars:
            try:
                ready = msvcrt.kbhit()
            except Exception:
                break
            if not ready:
                if _t.time() > deadline:
                    break
                _t.sleep(0.005)
                continue
            try:
                ch = msvcrt.getwch()
            except Exception:
                break
            total += 1
            deadline = _t.time() + gap
            if ch == "\r":
                lines.append(buf)
                buf = ""
                last_cr = True
            elif ch == "\n":
                # [2026-10-03 修] Windows 的换行是 \r\n。若把 \r 和 \n 都当
                # 断行，每个换行都会多吐一个空行（"a\r\nb" -> "a\n\nb"）。
                # 紧跟 \r 的那个 \n 必须吞掉。
                if last_cr:
                    last_cr = False
                else:
                    lines.append(buf)
                    buf = ""
            elif ch in ("\x08", "\x7f"):
                buf = buf[:-1]
                last_cr = False
            elif ch in ("\xe0", "\x00"):
                # 方向键等功能键是双字节扫描码，吃掉第二个字节
                try:
                    msvcrt.getwch()
                    total += 1
                except Exception as _e:
                    _qnote(_e, "cli/inputbox.py:646")
                last_cr = False
            else:
                buf += ch
                last_cr = False
        if buf:
            # 粘贴内容末尾常常没有换行，尾行也要算上
            lines.append(buf)
        if len(lines) <= 1:
            return None
        return "\n".join(lines)
    except Exception:
        return None

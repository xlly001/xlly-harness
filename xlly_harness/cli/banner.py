"""启动横幅：纯 ASCII logo + 信息框 + 手机自检行。

从 cli/repl.py 拆出（P1 降低单文件复杂度）。
"""

# [2026-10-11 修] 这个作用域里用了 _qnote(_e, ...) 但没绑定它 ——
# except 真触发时就是 NameError（静态扫描抓到 29 处，全在这一类）。
try:
    from ..quiet import note as _qnote
except Exception:                                    # pragma: no cover
    def _qnote(*_a, **_k):
        return None

from ..utils import os_compat
import os
import sys
import time
import re

from ..ui import C
from .. import config


def _fade_step():
    """banner 渐入节拍：动画开启且是 TTY 时才小睡一下。

    [2026-10-02] 给 PC 端加的观感效果——逐行吐框，像展开一样。
    重定向/管道下自动不睡，不拖慢脚本调用。
    """
    try:
        from . import anim as _a
        if _a.enabled():
            time.sleep(0.012)
    except Exception as _e:
        _qnote(_e, "cli/banner.py:25")


def backup_warning_texts():
    """数据备份异常提示文案（从未/失败/过期/进行中）；正常返回 []。

    [2026-11-09] 备份失败不能只落日志：启动横幅是用户一定会看到的位置。
    状态来自 ``data_backup.backup_state()``（落盘于 backup_data/state.json）。
    """
    try:
        from ..data_backup import backup_state
        from ..i18n import t
        st = backup_state()
        state = st.get("state")
        if state == "never":
            return [t("backup.never")]
        if state == "failed":
            return [t("backup.failed", err=str(st.get("error") or "?")[:160])]
        if state == "stale":
            return [t("backup.stale", days=int(st.get("age_days") or 0))]
        if state == "running":
            return [t("backup.running", secs=int(st.get("running_seconds") or 0))]
    except Exception as _e:
        _qnote(_e, "cli/banner:backup")
    return []


def backup_warning_lines():
    """带颜色的提示行（经典 CLI 横幅用）。"""
    return [C.YELLOW + "[!] " + _m + C.RESET for _m in backup_warning_texts()]


def _banner(client):
    """启动横幅：纯 ASCII logo + ASCII 边框。"""
    # [2026-09-29 fix3] 原来 会话/工作区/目录 三样只有后端 /v1/status 一个来源，
    # 后端没起来就全退化成 ? 和空串，框里出现「目录」后面一片空白、「工具 ? 个可用」。
    # 现在后端只当首选，拿不到就退回本地真值（STATE / os.getcwd），界面上不留空。
    st = _banner_status(client)
    model = st["model"]
    session = st["session"]
    ws_disp = st["ws_disp"]
    cwd_disp = st["cwd_disp"]
    tools_n = st["tools_n"]
    restored = st["restored"]

    try:
        cols = os_compat.get_terminal_width()
    except Exception:
        cols = 80
    cols = max(cols, 40)

    runtime_line, pyver, now, host = _banner_runtime()

    info_lines = _banner_info_lines(model, ws_disp, session, cwd_disp, tools_n,
                                    restored, runtime_line, pyver, now, host)
    info_w = max(_banner_dw(l) for l in info_lines)
    gap = 3

    logo_big, logo_mini, chosen, layout, content_w, lg_w = _banner_layout(
        cols, info_w, gap)
    box_w, top_line, bot_line = _banner_box(cols, content_w)
    inner_w = box_w - 2
    content_area = inner_w - 2

    print()
    print(f"  {C.DIM}{top_line}{C.RESET}")
    _fade_step()
    _banner_render(chosen, info_lines, layout, content_area, info_w, lg_w, gap)
    print(f"  {C.DIM}{bot_line}{C.RESET}")
    _banner_color_diag()
    for _warn in backup_warning_lines():
        print("  " + _warn)
    print()


def _banner_dw(s) -> int:
    """显示宽度。[2026-10-02] 收敛：委托 cli.widths 单一事实源。"""
    from . import widths as _widths
    return _widths.dw(s)


def _banner_status(client) -> dict:
    """状态采集：后端优先，拿不到退回本地真值（STATE / getcwd），界面上不留空。"""
    try:
        st = client.status() if client is not None else {}
        if not isinstance(st, dict):
            st = {}
    except Exception:
        st = {}
    model = st.get("model") or "?"
    session = st.get("session") or "?"
    ws_disp = st.get("workspace") or ""
    cwd = st.get("cwd") or ""
    try:
        from ..state import STATE as _ST0
    except Exception:
        _ST0 = {}
    if not cwd:
        cwd = _ST0.get("cwd") or os.getcwd()
    if not ws_disp:
        ws_disp = _ST0.get("workspace") or "default"
    home = config.HOME
    # [2026-09-29 fix2] 模型以配置为真源（就是真正发给模型的那个名），
    # 后端报的只在不一致时作为警告附上，保证横幅/状态栏/params 三处一致。
    try:
        _cm = config.status_facts().get("model") or ""
    except Exception:
        _cm = ""
    if _cm:
        if model and model not in ("?", _cm):
            model = f"{_cm}  [!!] 后端 {model}"
        else:
            model = _cm
    if cwd.startswith(home):
        cwd_disp = "~" + cwd[len(home):]
    else:
        cwd_disp = cwd
    if len(cwd_disp) > 22:
        cwd_disp = "..." + cwd_disp[-19:]

    try:
        ti = client.web_tools_status() if client is not None else {}
        _tn = ti.get("active") if isinstance(ti, dict) else None
        tools_n = _tn if isinstance(_tn, int) and _tn > 0 else None
    except Exception:
        tools_n = None
    if tools_n is None:
        # [2026-09-29 fix3] 后端拿不到就退本地注册表实数；再拿不到也不显示 ?，
        # 统一显示 -- 。
        try:
            from ..tools.registry import list_names as _ln
            _n = len(_ln())
            tools_n = _n if _n > 0 else None
        except Exception:
            tools_n = None
    if not session or session == "?":
        # 同理，会话名后端拿不到就用内存状态，别在界面上留 ?
        try:
            from ..state import STATE as _ST
            session = _ST.get("session") or "default"
        except Exception:
            session = "default"

    # [2026-09-28] 会话恢复提示：显示当前会话已挂载多少条历史消息。
    restored = 0
    try:
        _ss = client.sessions()
        for _s in (_ss.get("sessions") or []):
            if _s.get("name") == session:
                restored = int(_s.get("msgs", 0) or 0)
                break
    except Exception:
        restored = 0
    return {"model": model, "session": session, "ws_disp": ws_disp,
            "cwd_disp": cwd_disp, "tools_n": tools_n, "restored": restored}


def _banner_runtime():
    """运行时行（预设/思考/色深）+ Python 版本 + 时间 + 主机。"""
    # [2026-09-28 fix] cfgmod/cfg 原来自检段裸用但只在 main() 里定义，
    # 函数作用域不共享 -> NameError 被静默吞掉，预设/思考永远不显示。
    try:
        from .. import config_loader as _cl
        cfgmod = config
        cfg = _cl.load()
        # [2026-09-29 fix2] 光 load 不 apply，config 全局仍是默认值，
        # 横幅会显示内置默认模型而不是当前配置。这里补回灌。
        cfgmod.apply(cfg)
    except Exception:
        cfgmod = config
        cfg = {}
    try:
        # [2026-09-29 fix2] 预设/思考档位改走 status_facts()，与状态栏同源。
        _facts = config.status_facts()
        _effort_cn = _facts.get("effort", "")
        _effort_raw = _facts.get("effort_key", "")
        if _effort_cn and _effort_raw and _effort_cn != _effort_raw:
            _effort_cn = f"{_effort_cn}（{_effort_raw}）"
    except Exception:
        _effort_cn = ""
    try:
        _preset_cn = config.status_facts().get("preset", "")
    except Exception:
        _preset_cn = ""

    _pyver = ".".join(str(x) for x in __import__("sys").version_info[:3])
    _now = __import__("time").strftime("%H:%M:%S")
    _host = os.uname().machine if hasattr(os, "uname") else ""

    _runtime_bits = []
    if _preset_cn:
        _runtime_bits.append(f"预设 {_preset_cn}")
    if _effort_cn:
        _runtime_bits.append(f"思考 {_effort_cn}")
    # [CLI 输出规范 v1] 启动时如实告诉用户「这次是按什么色深渲染的」。
    try:
        from . import ui_spec as _u
        _runtime_bits.append("输出 " + _u.level_name())
    except Exception:
        pass
    if _runtime_bits:
        _runtime_line = "  ·  ".join(_runtime_bits)
    else:
        _runtime_line = "默认配置"
    return _runtime_line, _pyver, _now, _host


def _banner_info_lines(model, ws_disp, session, cwd_disp, tools_n, restored,
                       runtime_line, pyver, now, host) -> list:
    """信息行：版本/分隔线/模型/会话/目录/工具 + 手机状态/磁盘/账户/环境。"""
    from .. import __version__
    _bal_line = ""
    try:
        from .. import balance as _bal
        # [2026-10-13 修·状态栏口径] 失败时退回 balance_note()：
        # 有历史真值就显示带星号的数，没有才留空，绝不伪装成"没有这一行"。
        # [2026-10-16 修] 横幅同样不联网：缓存/上次真值。
        _br = _bal.query_balance(timeout=5, allow_network=False)
        if _br.get("available"):
            _sym = "¥" if _br.get("currency") == "CNY" else "$"
            # [2026-09-29 fix3] 原来写「账户余额 ¥4.04」，外面又加「账户」行标，
            # 渲染出来重复两遍。这里只给数值。
            _bal_line = f"{_sym}{_br['balance']:.2f}"
        else:
            _bal_line = _bal.balance_note(_br)
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "cli/banner:121")

    info_lines = [
        f"{C.BOLD}{C.MAGENTA}XLLY{C.RESET} {C.DIM}v{__version__}{C.RESET}",
        # [2026-09-29 fix3] 分隔线改用占位符 \x01，渲染时按内宽铺满。
        f"{C.DIM}\x01{C.RESET}",
        f"{C.CYAN}模型{C.RESET}   {model}"
        + (f"  {C.GREEN}{runtime_line}{C.RESET}" if runtime_line != "默认配置" else ""),
        f"{C.CYAN}会话{C.RESET}   {ws_disp}/{session}"
        + (f"  {C.GREEN}已恢复 {restored} 条对话{C.RESET}" if restored else ""),
        f"{C.CYAN}目录{C.RESET}   {cwd_disp}",
        f"{C.CYAN}工具{C.RESET}   {tools_n if tools_n is not None else '--'} 个可用",
    ]
    # ── 手机自检行（电量 / 温度）──
    try:
        import subprocess as _sp
        import json as _j
        _bo = _sp.run(["termux-battery-status"], capture_output=True,
                      text=True, timeout=3).stdout
        _bd = _j.loads(_bo)
        _sb = []
        if _bd.get("percentage") is not None:
            _sb.append(f"电量 {_bd['percentage']}%")
        if _bd.get("temperature") is not None:
            _sb.append(f"{_bd['temperature']}°C")
        if _sb:
            info_lines.append(f"{C.CYAN}状态{C.RESET}   " + "  ".join(_sb))
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "cli/banner:148")
    try:
        import shutil as _sh
        # [2026-10-02 fix] 优先算项目根所在盘（便携版在 U 盘上时报 U 盘余量）。
        _dk_path = getattr(config, "ROOT_DIR", "") or os.getcwd()
        try:
            _dk = _sh.disk_usage(_dk_path)
        except Exception:
            _dk = _sh.disk_usage(config.HOME)
        info_lines.append(
            f"{C.CYAN}磁盘{C.RESET}   剩余 {_dk.free / (1024**3):.1f}G")
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "cli/banner:155")
    if _bal_line:
        info_lines.append(f"{C.CYAN}账户{C.RESET}   {_bal_line}")
    info_lines.append(f"{C.DIM}环境{C.RESET}   Python {pyver}  {host}  {now}")
    return info_lines


def _banner_layout(cols, info_w, gap):
    """三级降级：大 logo 横排 -> 大 logo 纵排 -> 小 logo -> 仅信息。"""
    # XLLY 大字母（纯 ASCII，5 行，每行 28 字符，严格等宽）
    logo_big = [
        r"__  __ _      _      __   __",
        r"\ \/ /| |    | |     \ \ / /",
        r" \  / | |    | |      \ V / ",
        r" /  \ | |___ | |___    | |  ",
        r"/_/\_\|_____||_____|   |_|  ",
    ]

    # 小 logo（紧凑版，10 列内）
    logo_mini = [
        r"╔═╗╦ ╦╦  ╦╦ ╦",
        r"╠═╣╠═╣║  ║╚╦╝",
        r"╩ ╩╩ ╩╩═╝╩ ╩ ",
    ]

    chosen = None
    lg_w = max(_banner_dw(l) for l in logo_big)
    mn_w = max(_banner_dw(l) for l in logo_mini)

    if lg_w + gap + info_w + 4 <= cols - 3:
        chosen = logo_big          # 横向排列：大 logo + 右侧信息
    elif lg_w + 4 <= cols - 1:
        chosen = logo_big          # 大 logo 单独一行，信息在下方
    elif mn_w + 4 <= cols - 1:
        chosen = logo_mini         # 小 logo 单独一行
    # 否则 chosen = None（信息仅显示）

    # 布局选择：横排 / 纵排 / 仅信息
    if chosen and lg_w + gap + info_w + 4 <= cols - 3:
        layout = "row"
        content_w = lg_w + gap + info_w
    elif chosen:
        layout = "col"
        content_w = max(lg_w, info_w)
    else:
        layout = "info"
        content_w = info_w
    return logo_big, logo_mini, chosen, layout, content_w, lg_w


def _banner_box(cols, content_w) -> tuple:
    """框宽：撑满终端（-4 空边，最小 64）且不超 cols-2；返回 (box_w, top, bot)。"""
    box_w = content_w + 4
    _target_w = max(64, cols - 4)
    if box_w < _target_w:
        box_w = _target_w
    if box_w > cols - 2:
        box_w = cols - 2
    top_line = "+" + "-" * (box_w - 2) + "+"
    bot_line = "+" + "-" * (box_w - 2) + "+"
    return box_w, top_line, bot_line


def _banner_render(chosen, info_lines, layout, content_area, info_w, lg_w, gap):
    """逐行打印框内内容：横排（logo 左/信息右）、纵排（logo 上/信息下）、仅信息。"""
    def _emit_row(content):
        # [2026-09-29 fix3] 分隔线占位符 \x01 按内宽铺满；横排布局下分隔线
        # 只能占信息区宽度，否则会把左边的 logo 挤出去、撑破框。
        if "\x01" in content:
            _sn = info_w if layout == "row" else content_area
            content = content.replace("\x01", "\u2500" * max(0, _sn))
        cw = _banner_dw(content)
        pad = " " * max(0, content_area - cw)
        print(f"  {C.DIM}|{C.RESET} {content}{pad} {C.DIM}|{C.RESET}")
        _fade_step()

    if layout == "row":
        n_rows = max(len(chosen), len(info_lines))
        logo_offset = 0
        if len(chosen) < len(info_lines):
            logo_offset = (len(info_lines) - len(chosen)) // 2
        for i in range(n_rows):
            li = i - logo_offset
            left = chosen[li] if 0 <= li < len(chosen) else ""
            left_c = f"{C.BOLD}{C.CYAN}{left}{C.RESET}"
            left_line = left_c + " " * (lg_w - _banner_dw(left)) + " " * gap
            right = info_lines[i] if i < len(info_lines) else ""
            _emit_row(left_line + right)
    elif layout == "col":
        for line in chosen:
            cw = _banner_dw(line)
            pad_l = " " * max(0, (content_area - cw) // 2)
            pad_r = " " * max(0, content_area - cw - len(pad_l))
            print(f"  {C.DIM}|{C.RESET} {pad_l}{C.BOLD}{C.CYAN}{line}{C.RESET}{pad_r} {C.DIM}|{C.RESET}")
        _emit_row(f"{C.DIM}{chr(45) * content_area}{C.RESET}")
        for line in info_lines:
            _emit_row(line)
    else:
        for line in info_lines:
            _emit_row(line)


def _banner_color_diag() -> None:
    """[2026-10-11 新增·上色诊断] 一眼看出"为什么不上色 + 怎么打开"。"""
    try:
        from . import color as _color
        if not _color.enabled():
            _why = []
            if os.environ.get("NO_COLOR"):
                _why.append("NO_COLOR=%s" % os.environ.get("NO_COLOR"))
            if os.environ.get("XLLY_NO_COLOR"):
                _why.append("XLLY_NO_COLOR=%s" % os.environ.get("XLLY_NO_COLOR"))
            if (os.environ.get("TERM") or "") == "dumb":
                _why.append("TERM=dumb")
            try:
                if not sys.stdout.isatty():
                    _why.append("stdout 不是终端（管道/重定向）")
            except Exception as _e:                                    # noqa: BLE001
                _qnote(_e, "cli/banner.py:340")
            print("  %s[上色已关]%s 原因：%s" % (C.YELLOW, C.RESET,
                                              "；".join(_why) or "未知"))
            print("  %s想上色：%s  set XLLY_FORCE_COLOR=1（临时强制）"
                  " ｜ 清掉 NO_COLOR 再启动（永久）" % (C.DIM, C.RESET))
    except Exception as _e:                                            # noqa: BLE001
        _qnote(_e, "cli/banner.py:346")


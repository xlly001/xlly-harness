# -*- coding: utf-8 -*-
"""TUI v2 交互层：终端（备用屏幕/差分帧/键盘）+ 后端线程 + 主循环。

[2026-10-20 新增 · 第二轮] 把上一轮的渲染核心接成能真的跑的全屏 TUI。

分层：
  Terminal        备用屏幕、尺寸、差分帧、光标；Windows(msvcrt) + POSIX(termios)
  App             状态机：输入编辑 / leader 键 / 对话框 / 提交 / 中断 / 滚动
  backend worker  client.chat + stream → 事件队列（主线程消费，避免并发写状态）

可以不用真 TTY 测：App 接受注入的假 client 与假 Terminal（见 tests/tui_app_test.py）。
"""
from __future__ import annotations

import os
import queue
import sys

import threading
import time

from . import tui_app as V
# [2026-10-27 第二十三刀] 输入卫生（`clean_text` / `has_residue` /
# `scrub_buffer`）的消费者已随 `_insert_paste` / `_edit` 迁入 `tui_composer`，
# `LE`（lineedit）同理；这里不再导入，避免留下未用导入。
from . import completion as CP
# [2026-11-11 修·leader 空壳设置] 窗口秒数的合法范围与设置页/回读共用同一
# 单一来源（tui_state），避免又出现「设置 0.1–30、消费方只认别的区间」。
from .tui_state import LEADER_TIMEOUT_MAX, LEADER_TIMEOUT_MIN
# [2026-10-27 第十八刀] 主题名/主题列表的直绑导入随「外观/档位」簇迁到
# `tui_prefs`（那里直接 `from .ui_spec import theme_name, theme_names`，
# 孤儿审计仍按"谁导入了谁"认引用，不受影响）。
from .tui.terminal.services.clipboard import (
    read_clipboard, set_clipboard_out,
    # [2026-10-29 修复·复制其实是坏的] TuiClipboard.copy() 走
    # `from .... import tui_loop as L; L.write_clipboard(...)`，这里原来只导入
    # read_clipboard —— copy 每条路径都 AttributeError、被 except 吞成 False，
    # 复制功能静默失效（tests/tui_terminal_adapter_test.py T6 逮到）。
    # 静态扫描会报 unused-import：它是给 clipboard 模块按属性访问用的，别删。
    write_clipboard,
    # [2026-11-08 ③] 三态版本（ok / sent / failed）：OSC 52 只能报「已发送」。
    write_clipboard_ex,
)

from .tui_goal import GoalModeMixin
from .tui_status import StatusMixin
from .tui_server import ServerMixin
from .tui_events import EventMixin
from .tui_reconnect import ReconnectMixin
# [2026-11-07 第七十刀就地拆] 回合生命周期（发起/worker/中断）整块迁出，
# 本文件只保留事件消费与调用点（行数棘轮见 tui_module_split_test）。
from .tui_turn import TurnMixin
from .tui_mouse import MouseMixin
from .tui_view import ViewMixin
from .tui_sessions import SessionMixin
from .tui_settings import SettingsMixin
from .tui_models import ModelsMixin
from .tui_mcp import McpMixin
from .tui_rewind import RewindMixin
from .tui_jobs import JobsMixin
from .tui_diff import DiffMixin
from .tui_files import FilesMixin
from .tui_workspaces import WorkspacesMixin
from .tui_dialogs import DialogsMixin
from .tui_commands import CommandsMixin
from .tui_panels import PanelsMixin
from .tui_cmdrun import CmdRunMixin
from .tui_render import RenderMixin
from .tui_prefs import PrefsMixin
from .tui_console import ConsoleMixin
from .tui_popups import PopupsMixin
from .tui_cfg import CfgMixin
from .tui_keys import KeysMixin
from .tui_composer import ComposerMixin
from .tui_session_ops import SessionOpsMixin
from .tui_copy import CopyMixin
from .tui_i18n import t
from .tui_common import (
    _git_branch, fuzzy_score,
)
#: [2026-10-27 第十八刀后补] 按钮/命令目录下沉到 `tui_catalog`（纯数据、零依赖）：
#: `tui_loop` 与 `tui_commands` / `tui_dialogs` / `tui_prefs` 都从那里取。
#: 反向 `from .tui_loop import` 会被 `tests/no_new_cycles_test.py` 记成新环
#: （白名单只减不增）。这里保留同名重导出：测试与旧代码仍可按
#: `tui_loop.CLI_NATIVE` / `META_ACTIONS` / `fuzzy_score` 等旧路径访问。
from .tui_catalog import (
    QUICK_ACTIONS, META_ACTIONS, CLI_NATIVE, HIDDEN_IN_PANEL, HELP_ITEMS,
)
# [R97 模块D] 监控大屏接线独立成 mixin（行数棘轮见 tui_module_split_test）：
# 该模块导入时即把 `/monitor` 登记进上面那个 CLI_NATIVE（同一 dict 对象）。
from .tui_monitor_view import MonitorViewMixin

WIN = os.name == "nt"

LEADER_TIMEOUT = 2.0          # ctrl+x 后等第二个键的秒数（opencode 默认 2000ms）


def leader_wait_seconds(st):
    """leader 面板的空闲收起秒数：读设置 `ui.leader_timeout`，夹到合法范围。

    [2026-11-11 修·空壳旋钮] 这个设置项此前只被写/显示/回读（`tui_console`
    应用、`tui_settings` 显示、`tui_status` 回读），全仓没有第二个消费方：
    按 Ctrl+X 后 which-key 面板会一直挂着，改设置对交互毫无影响。现在
    `_open_leader()` 用它写 `st.leader_until` / `st.leader_window`，
    `tui_render.run` 每轮按截止时间收起无按键的面板。

    非法/空值回退 `LEADER_TIMEOUT`，避免一个坏配置让面板秒关或永挂。
    """
    try:
        secs = float(getattr(st, "leader_timeout", LEADER_TIMEOUT)
                     or LEADER_TIMEOUT)
    except (TypeError, ValueError):
        secs = LEADER_TIMEOUT
    return max(LEADER_TIMEOUT_MIN, min(LEADER_TIMEOUT_MAX, secs))


LEADER_ITEMS = (
    ("l", "会话"), ("n", "新建会话"), ("m", "模型"),
    ("b", "侧栏（计划/任务/队列）"), ("h", "展开/收起思考"),
    ("t", "主题（dark/light）"),
    ("o", "工具详情"), ("y", "复制最后回复"),
    ("Y", "复制指定消息"),
    ("u", "跳到上一条我的消息"), ("r", "重连后端"),
    ("s", "状态视图"),
    ("a", "后台活动"),
    ("p", "循环权限档位（手动/自动/全权）"),
    ("c", "压缩上下文（/compact）"),
    ("e", "用外部编辑器编辑输入（/editor）"),
    ("x", "导出会话 Markdown（/export）"),
    # 键盘路径（审计 A-01/A-09/A-10）：说明文本在 _open_leader 里走 i18n。
    ("f", ""), ("E", ""),
    ("?", "帮助"), ("q", "退出"),
)

#: LEADER_ITEMS 中说明文本改由 i18n 提供的键位（其余沿用表内中文）。
LEADER_I18N = {
    "f": "leader.sidebar_focus",
    "E": "leader.edit_resend",
}


def _leader_toggle_sidebar(app):
    app._sidebar_user = True
    app.st.sidebar = not app.st.sidebar
    if not app.st.sidebar:
        app.st.sidebar_focus = -1      # 收起侧栏时释放键盘焦点，避免隐藏态吃掉方向键
    app._config_set("ui.sidebar", bool(app.st.sidebar))
    app.refresh_sidebar()
    app.dirty = True


def _leader_reconnect(app):
    app.st.connected = False
    app._notice("正在重连后端…")
    app._start_connect()


LEADER_ACTIONS = {
    "l": lambda a: a._open_sessions(),
    "n": lambda a: a._run_ui_command("new"),
    "m": lambda a: a._open_models(),
    "b": _leader_toggle_sidebar,
    "h": lambda a: a._toggle_thinking(),
    "t": lambda a: a._cycle_theme(),
    "o": lambda a: a._toggle_tool(),
    "y": lambda a: a._copy_last(),
    "Y": lambda a: a._open_copy_message(),
    "u": lambda a: a._jump_last_user(),
    "r": _leader_reconnect,
    "s": lambda a: a._open_status_view(),
    "a": lambda a: a._open_activity(),
    "p": lambda a: a._cycle_permission(),
    "c": lambda a: a._open_confirm_compact(),
    "e": lambda a: a._run_ui_command("editor"),
    "x": lambda a: a._run_ui_command("export"),
    "?": lambda a: a._open_help(),
    "f": lambda a: a._sidebar_focus_enter(),
    "E": lambda a: a._edit_last_user(),
    "q": lambda a: a._request_quit(),
}

#: 设置中心（kind=slash）特殊条目 -> App 方法名；注册表在 tui_settings
#: （SETTINGS_FLAGS，2026-10-25 迁出以遵守行数棘轮），新增设置项去那里登记。


# ══════════════════════════════════════════════════════
# 键盘解码（纯函数，可单测）
# ══════════════════════════════════════════════════════
#: Windows 方向键的扩展码（msvcrt 读到 \x00/\xe0 后的第二字节）

#: Windows 控制字符 → 语义键（opencode 风格）


# ══════════════════════════════════════════════════════
# 终端
# ══════════════════════════════════════════════════════
# [2026-10-25 拆模块] Terminal 整类搬到 tui/terminal/term.py；
# 这里保留同名导入，App 与测试仍可 `tui_loop.Terminal`。
from .tui.terminal.term import Terminal      # noqa: E402


# ══════════════════════════════════════════════════════
# 应用
# ══════════════════════════════════════════════════════
#: [2026-10-19] 旧的 Ctrl+P「命令面板」已并入 `/` 设置中心，
#: TUI 里调出设置和命令只有 `/` 一个入口（Ctrl+P 只是同一个面板的别名）。


#: `/` 是 TUI 里**唯一**的设置/命令入口（Ctrl+P 是同一个面板的别名）。
#: 面板按分组渲染（_header 行不可选中），设置项直接读写 /v1/web/config。
#: [2026-10-26 第六刀] 面板构建与底部提示（SLASH_HINT）都在 tui_settings。

#: 模型设置组的组名与手写项在 tui_settings；`ARCH_NAMES` 的消费者是
#: tui_prefs（第十八刀随「架构循环」迁走，这里不再导入）。






































def _opt_marker(text):
    """CLI 同款提示词优化标记：末尾 ?? / ？？（去掉标记后为空则不触发）。"""
    t = str(text or "").rstrip()
    if t.endswith("??") or t.endswith("？？"):
        core = t[:-2].strip()
        if core:
            return True, core
    return False, str(text or "")


class App(GoalModeMixin, StatusMixin, ServerMixin, EventMixin, ReconnectMixin, TurnMixin, MouseMixin, ViewMixin, SettingsMixin, ModelsMixin, McpMixin, RewindMixin, JobsMixin, DiffMixin, SessionMixin, FilesMixin, WorkspacesMixin, DialogsMixin, CommandsMixin, PanelsMixin, MonitorViewMixin, CmdRunMixin, RenderMixin, PrefsMixin, ConsoleMixin, PopupsMixin, CfgMixin, KeysMixin, ComposerMixin, SessionOpsMixin, CopyMixin):
    def __init__(self, client=None, term=None, log=None):
        self.st = V.State()
        self.term = term or Terminal()
        set_clipboard_out(getattr(self.term, "out", None))
        self.client = client
        self.say = log or (lambda _m: None)
        self.events = queue.Queue()
        # [2026-10-21 审计 P0] 真终端下菜单/系统选择器放后台，避免主线程
        # 同步 HTTP/GUI 阻塞输入与重绘；FakeTerm 测试仍走同步路径。
        self._async_ui = type(self.term).__name__ == "Terminal"
        self._jobs = {}
        self._job_seq = 0
        self.running = False
        self.turn_id, self._ask_draft = "", None      # _ask_draft: 面板前草稿
        # [2026-10-25 审计] 之前只在 run() 里赋值；非 run() 路径调 _draw_frame
        # 会抛 AttributeError 被全捕获 → 一帧都不画（表现为画面冻住）。
        self.terminal_session = None
        self.dirty = True
        self.history = []
        self.hist_pos = 0
        self._c_quit_at = 0.0
        self._closed = False
        self.root = os.getcwd()
        self.file_provider = self._default_file_provider
        # [2026-10-21 终端适配 Phase 1b] 剪贴板先走 TerminalServices；
        # 旧 clipboard_provider 保留为可注入的 paste 兼容入口。
        self.terminal_caps = None
        self.services = None
        try:
            from .tui.terminal.base import TerminalServices
            from .tui.terminal.services.clipboard import TuiClipboard
            from .tui.terminal.services.notifier import TuiTerminalNotifier
            from .tui.terminal.services.opener import PlatformOpener
            from .tui.terminal.services.picker import SystemFolderPicker
            self.services = TerminalServices(
                clipboard=TuiClipboard(),
                picker=SystemFolderPicker(),
                notifier=TuiTerminalNotifier(
                    lambda: getattr(self.term, "out", None)),
                opener=PlatformOpener(),
            )
            self.clipboard_provider = self.services.clipboard.paste
        except Exception:                                    # noqa: BLE001
            self.clipboard_provider = read_clipboard
        try:
            from .tui.terminal.capabilities import detect_capabilities
            _tui_cfg = {}
            try:
                from .. import config_loader
                _cfg = config_loader.load() or {}
                _tui_cfg = _cfg.get("tui") if isinstance(_cfg.get("tui"), dict) else {}
            except Exception:                                # noqa: BLE001
                _tui_cfg = {}
            self.terminal_caps = detect_capabilities(
                is_tty=bool(sys.stdin.isatty() and sys.stdout.isatty()),
                config=_tui_cfg)
        except Exception:                                    # noqa: BLE001
            self.terminal_caps = None
        # [2026-10-21] 不再按类名判断“真终端”：必须真实可交互（ANSI）才异步。
        self._async_ui = bool(
            type(self.term).__name__ == "Terminal"
            and self.terminal_caps is not None
            and self.terminal_caps.ansi)
        self.pending = []                 # 回合中没插进去、等下一轮发的消息
        self.shell_hist = []              # shell 模式命令历史
        self.shell_pos = 0
        self.model_switch = None          # 测试/嵌入可注入
        self._connecting = False
        self._sidebar_user = False
        self._turn_reasoning = None
        self._turn_asst = None          # 本轮最后一条 assistant 正文（final 兜底判重用）
        self._last_user_text = ""       # 上一条用户消息（重启丢回合后放回输入框）
        self._shell_running = False     # shell 模式下是否已有后台命令在跑
        self._refresh_busy = False      # 定时刷新线程在跑（不叠加）
        self._interrupted = False
        self._interrupt_requested = False   # Esc 早于 turn_id 到达时，等回合起来再发
        self._cfg = None                    # / 面板用的配置快照（None=下次重读）
        self._ask = None                    # 正在等待回答的 ask_user（权限确认同通道）
        self._ask_queue = []                # [P2-02] 面板占用时排队，不覆盖旧提问
        self._ask_input = False             # 正在用输入框回答提问
        self._rename_old = None             # 会话重命名：旧名字
        self._rename_input = False          # 正在用输入框输入新会话名
        self._fork_old = None               # 会话 fork：源会话
        self._fork_input = False            # 正在用输入框输入新会话名（fork）
        self._paste_store = {}              # 大段粘贴：占位符 -> 全文
        self._paste_seq = 0
        self._composer_undo = []            # 输入框撤销栈：(buf, cur)
        self._composer_redo = []            # 输入框重做栈
        self._persist_history = False       # 真实运行才读写 cli_history.txt
        self._hist_draft = ""               # ↑ 翻历史前正在输入的内容
        self._act_seq = 0                   # /v1/activity 增量拉取游标
        self._activity = []                 # 最近后台活动（侧栏显示）
        self._activity_entries = []         # 最近活动原始条目（任务树用）
        self._pending_images = []           # 待随消息发送的图片（data_url）
        self._image_max = 4                 # 单条消息最多图片数
        self._plan_ignore = None            # 已放弃/隐藏的计划签名（避免重复弹出）
        #: [2026-10-26 审计] 启动时配置就是「计划」模式的场合，只读闸门要补一次
        #: 同步（否则界面写「计划中」、后端照样能写文件）。只同步「开」，不同步「关」，
        #: 免把别人 `/plan` 的待批准计划清掉。
        self._readonly_synced = False
        self._ctx_warned = False            # 上下文接近上限只提醒一次
        self._key_input = False             # 正在输入 API Key（/connect）
        self._ws_input = False              # 正在输入新工作区名
        self._mcp_edit = None               # 正在输入 MCP 服务器一行配置
        self.editor_cmd = None              # 外部编辑器（测试可注入）
        self.voice_session_fn = None        # 语音模式（测试可注入）
        self._voice_history = None          # 语音模式使用的会话历史（测试可注入）
        self.favorites_file = None          # 模型收藏文件（测试可注入）
        self._favorites = None              # 收藏模型名列表（懒加载）
        self.st.connected = False
        self._at_start = None             # '@' 在输入框里的位置
        self.st.cwd = os.getcwd()          # footer 显示真实工作目录
        self.st.branch = _git_branch(self.st.cwd)

    # ── 后端 ──
    def connect(self):
        if self.client is not None:
            self.st.connected = True
            return True
        if os.environ.get("XLLY_TUI_OFFLINE"):
            # PTY 验证/截图用：界面照常，但不拉起后端（离线也能看 UI）
            self._startup_notice("离线模式（XLLY_TUI_OFFLINE=1）：未连接后端")
            return False
        try:
            from .session import connect
            # 显式 XLLY_SERVER 是远端地址，本地 spawn 只会白等 8s
            client, alive = connect(
                spawn=False if os.environ.get("XLLY_SERVER") else True,
                log=self.say)
        except Exception as e:                               # noqa: BLE001
            self._startup_notice("后端连接失败：%s" % e)
            return False
        self.client = client
        self._quiet_client(client)
        self.st.connected = bool(alive)
        if not alive:
            self._startup_notice("后端不可用：先运行 xlly-server，或重试")
        return bool(alive)

    # ── 事件 ──
    def pump(self):
        while True:
            try:
                ev, data = self.events.get_nowait()
            except queue.Empty:
                break
            data = data if isinstance(data, dict) else {}
            # [2026-10-22 · 自重启链路] 回合接续/会话恢复事件在 TUI 层消费
            # （实现在 tui_reconnect.ReconnectMixin，需主线程合并 st.msgs）。
            if self._pump_special(ev, data):
                continue
            self.apply_event(ev, data)
            self.dirty = True

    def _notice(self, text, follow=None):
        self.st.msgs.append(V.Msg("notice", text))
        # [2026-10-26] 非流式拉回底部；跳转类提示必须 follow=False，否则被这句撤销。
        if follow is None:
            follow = not getattr(self.st, "streaming", False)
        if follow:
            self.st.follow = True
        self.dirty = True

    def _startup_notice(self, text):
        """启动期提示：不塞进对话，否则欢迎屏会被一条 notice 顶掉（opencode 欢迎屏不出）。"""
        if self.st.msgs:
            self._notice(text)
            return
        self.st.hint = str(text or "")
        self.st.hint_until = time.time() + 12.0
        self.dirty = True

    # [P2-02/P2-03 · 行数棘轮] 提问面板簇（`_open_ask` / `_ask_labels` /
    # `_ask_selected` / `_clear_ask` / `_clear_ask_for` / `_answer_ask`）已整段
    # 迁入 `tui_composer.ComposerMixin`：它和输入框是同一块交互面（底部
    # composer 上方的待答面板），方法仍由 App 经 MRO 提供，调用点不变。
    def _request_quit(self):
        """[P2-13] 退出前检查进行中的回合，统一收口四处退出路径。

        原来 Ctrl+D、Ctrl+C 双击、`/quit`、菜单退出都直接置 `st.quit`：
        服务端那一轮还在跑，关掉终端等于放任它继续烧 token/写盘，重启后
        还会看到「上一轮跑到一半」。这里先中断（走既有的 interrupt 文案），
        再退出；没有活回合时行为不变。
        """
        if getattr(self, "running", False):
            try:
                self.interrupt()
            except Exception:                     # noqa: BLE001
                pass
        self.st.quit = True


    def _cur_msg(self):
        m = V.Msg("assistant", "")
        return m

    def submit(self, text):
        text = text.rstrip("\n")
        # [P2-09] 排队消息回放（`_drain_pending`）不能被输入态截获：排队的正文
        # 是发给模型的，不是对当前提问 / 重命名 / fork / key / ws / mcp 的回答。
        _queued = bool(getattr(self, "_draining", False))
        if not _queued and getattr(self.st, "ask", None):
            txt = text.strip()
            if txt and not bool(self.st.ask.get("allow_input", True)):
                self._notice("这道题只能选择上面的按钮")
                return
            self.st.composer = ""
            self.st.cur = 0
            self._answer_ask(txt if txt else self._ask_selected())
            return
        if not _queued and self._ask_input:
            # 输入框处于"回答提问"模式：Enter 直接提交给 /v1/chat/answer。
            # 只有提交成功 `_clear_ask` 才退出该模式；失败时保留它，Enter 即重试。
            self.st.composer = ""
            self.st.cur = 0
            self._answer_ask(text.strip())
            return
        if not _queued and self._rename_input:
            # 输入框处于"会话重命名"模式
            self._rename_input = False
            self.st.composer = ""
            self.st.cur = 0
            self._do_rename(text.strip())
            return
        if not _queued and self._fork_input:
            # 输入框处于"会话 fork"模式
            self._fork_input = False
            self.st.composer = ""
            self.st.cur = 0
            self._do_fork(text.strip())
            return
        if not _queued and self._key_input:
            # 输入框处于"设置 API Key"模式（不把 key 打进对话）
            self._key_input = False
            self.st.mask_input = False
            self.st.composer = ""
            self.st.cur = 0
            self._do_set_key(text.strip())
            return
        if not _queued and self._ws_input:
            # 输入框处于"新建工作区"模式
            self._ws_input = False
            self.st.composer = ""
            self.st.cur = 0
            self._create_workspace(text.strip())
            return
        if not _queued and getattr(self, "_mcp_edit", None):
            # 输入框处于"MCP 服务器一行配置"模式：Enter 直接提交，不进对话
            self._mcp_commit_edit()
            return
        text = self._expand_pastes(text)
        text = text.rstrip("\n")
        if not text.strip():
            if getattr(self, "_pending_images", None):
                self._start_turn("", display_text="（图片）")
            return
        if getattr(self.st, "mode", "normal") == "shell":
            self.history.append(text)
            self._save_history()
            self.hist_pos = len(self.history)
            self.st.composer = ""
            self.st.cur = 0
            self._run_shell(text)
            return
        # 与 CLI 同源：裸命令（不带 /）也当命令处理（sessions ≡ /sessions）
        try:
            from .slash_commands import normalize_command
            if not text.startswith("/"):
                _norm = normalize_command(text)
                if _norm.startswith("/"):
                    text = _norm
        except Exception:                                    # noqa: BLE001
            pass
        if text.startswith("/"):
            # 命令提交后清空输入（与 opencode 一致；否则命令文本会留在输入框里）
            self.st.composer = ""
            self.st.cur = 0
            self._composer_undo = []
            self._composer_redo = []
            self._run_command(text)
            return
        # CLI 同款：末尾 ?? / ？？ 先把提示词优化再发（只作用于发给模型的消息）
        _hit, _core = _opt_marker(text)
        if _hit:
            self.history.append(text)
            self._save_history()
            self.hist_pos = len(self.history)
            self.st.composer = ""
            self.st.cur = 0
            self._notice("提示词优化中…（?? 标记）")
            threading.Thread(target=self._optimize_worker,
                             args=(_core,), daemon=True).start()
            return
        _am = str(getattr(self.st, "agent_mode", "build") or "build")
        if _am in ("plan", "goal", "team"):
            # [2026-10-22 修] 目标模式必须由服务端 `goal_mode.engine` 驱动：
            # 状态机/预算/证据校验/账本/续跑都在引擎里，TUI 只发起 + 轮询 + 显示。
            # 之前 TUI 自己写的"轮次间自动续跑 + 关键词判达成"是假实现，已删除。
            # plan/team 仍走普通回合 + 前缀（显示与 build 同构）。
            self.st.composer = ""
            self.st.cur = 0
            self._composer_undo = []
            self._composer_redo = []
            if _am == "goal":
                if bool(getattr(__import__("xlly_harness.config", fromlist=["x"]), "GOAL_LIGHT", False)):
                    # [2026-10-27 新增·轻量目标模式] 普通回合 + 回合结束自动续轮。
                    # 不走服务端引擎：那条路另开 turn、和用户对话抢同一个
                    # session，用户一发消息就把当前轮顶成 interrupted。
                    self._goal_light_arm(text)
                    self._start_turn(text)
                else:
                    self._goal_start(text)
            else:
                self._start_turn("/" + _am + " " + text, display_text=text)
            return
        self._start_turn(text)

    def _optimize_worker(self, core):
        try:
            opt = self._optimize_prompt(core)
        except Exception as e:                               # noqa: BLE001
            self.events.put(("_optimized", {"core": core, "text": "",
                                            "error": str(e)}))
            return
        self.events.put(("_optimized", {"core": core,
                                        "text": str(opt or "")}))

    def _optimize_prompt(self, core):
        """可注入（测试覆盖）；默认走 llm.client.optimize_prompt。"""
        from ..llm import client as _llm
        return _llm.optimize_prompt(core)

    def _new_session(self):
        """新建会话：清空当前对话，换一个后端会话名。"""
        if self.client is None:
            self._notice("后端未连接，无法新建会话")
            return
        name = time.strftime("chat-%m%d-%H%M")
        try:
            if hasattr(self.client, "new_session"):
                r = self.client.new_session(name)
            else:
                r = self.client.new_session(name)
        except Exception as e:                               # noqa: BLE001
            self._notice("新建会话失败：%s" % e)
            return
        if isinstance(r, dict) and r.get("error"):
            self._notice("新建会话失败：%s" % r["error"])
            return
        _new_name = str((r or {}).get("session") or (r or {}).get("name") or name)
        # [P1-02] `/new` 也必须接隔离那一套：先作废旧回合（代次 +1、登记迟到
        # turn_id），再清运行态。否则 `running/turn_id` 还留在旧会话上，
        # 下一句话会被 `_start_turn` 判成「插话」steer 到已经不看的旧回合。
        self._retire_old_turn(_new_name)
        self._clear_turn_runtime()
        self.st.msgs = []
        self.st.follow = True
        self.st.view_top = 0
        self.st.step = 0
        self._turn_reasoning = None
        self._turn_asst = None
        self.st.session = _new_name
        self._notice("已新建会话：%s" % self.st.session)
        self.dirty = True

    # ── 键处理 ──
    def _close_top_modal(self):
        """Esc：只关闭优先级最高的一个弹层；返回 True 表示已消费。"""
        stack = V.modal_stack(self.st)
        if not stack:
            return False
        kind = stack[0]
        if kind == "popup":
            self.st.popup = None
            self.dirty = True
            return True
        if kind == "dialog":
            if str((self.st.dialog or {}).get("kind") or "") == "choice":
                # 取消选择：回设置面板原位置，别把设置也一起关掉
                self._choice_apply = None
                self._open_slash(keep_pos=True)
                return True
            return bool(self._dialog_key("esc"))
        if kind == "plan":
            p = self.st.plan_pending or {}
            self._plan_ignore = (p.get("goal"), p.get("plan"),
                                 p.get("steps"))
            self.st.plan_pending = None
            self.dirty = True
            return True
        if kind == "ask":
            self._answer_ask("")
            return True
        return False


    def _open_help(self):
        """帮助面板（F1 表 / `Ctrl+X ?`）。

        静态表末尾追加两条键盘路径（审计 A-01/A-09/A-10）：文案走
        `tui_i18n`，中英齐全；不把中文写死在 help 条目里。
        """
        items = list(HELP_ITEMS) + [
            ("Ctrl+X F", t("leader.sidebar_focus")),
            ("Ctrl+X E", t("leader.edit_resend")),
        ]
        self._open_dialog("help", "快捷键", items, "Esc 关闭")

    def _quick_button(self, action):
        fn = getattr(self, QUICK_ACTIONS.get(str(action or "")), None)
        if fn is not None:
            fn()
        self.dirty = True

    def _complete(self):
        st = self.st
        if not st.composer.startswith("/"):
            return
        cands, s, e = CP.complete(st.composer, st.cur)
        if not cands:
            return
        if len(cands) == 1:
            st.composer, st.cur = CP.apply(st.composer, cands, s, e, 0)
        else:
            new, nc, changed = CP.expand_common(st.composer, cands, s, e)
            if changed:
                st.composer, st.cur = new, nc
            else:
                self._notice("候选：" + "  ".join(c.text for c in cands[:8]))
        self.dirty = True

    # ── 对话框（/ 设置中心 / 会话 / 模型 / 文件 / 帮助 / 配置）──
    def _open_palette(self):
        # [2026-10-21 定稿] `/` 归命令（打斜杠就是要看斜杠命令），Ctrl+P 归设置。
        # 前后试过两种映射，最后按用户的实际期待定：斜杠=命令，Ctrl+P=设置中心。
        self._open_slash()

    # ── which-key：Ctrl+X 之后显示可用组合 ──
    def _cycle_permission(self):
        """leader p：权限档位循环 手动→自动→全权→手动。"""
        order = ["manual", "auto", "full"]
        labels = {"manual": "手动", "auto": "自动", "full": "全权"}
        cur = str(self.st.permission or "manual")
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "manual"
        if self._config_set("permission.level", nxt):
            self.st.permission = nxt
            self._notice("权限档位：%s（%s）" % (labels[nxt], nxt))
            self.dirty = True
        else:
            self._notice("切换权限档位失败")

    def _open_leader(self):
        items = []
        for k, desc in LEADER_ITEMS:
            note = t(LEADER_I18N[k]) if k in LEADER_I18N else desc
            items.append({"label": k, "note": note, "_leader": k})
        self.st.dialog = {"kind": "leader", "title": "快捷键 · leader",
                          "items": items, "all": list(items), "sel": 0,
                          "filter": "",
                          "hint": "按字母执行 · ↑↓ + Enter · Esc 关闭"}
        # [2026-11-11 修·空壳旋钮] 面板打开即开始空闲计时；主循环按键会推后
        # 截止，超时自动收起（以前这里没有截止，面板会一直挂着）。
        _secs = leader_wait_seconds(self.st)
        self.st.leader_until = time.time() + _secs
        self.st.leader_window = _secs
        self.dirty = True

    def _leader_action(self, ch):
        ch = str(ch or "")
        fn = LEADER_ACTIONS.get(ch)
        if fn is not None:
            fn(self)
        else:
            self._notice("leader 组合未识别：%s" % ch)
        self.dirty = True

    def _palette_click_index(self, dlg, cols, rows, x, y):
        """内联候选（palette/commands）的行命中：渲染与命中同一套几何。

        面板贴在 composer 上方最后 n 行；返回候选项下标（None = 没点中）。
        """
        try:
            items = list(dlg.get("items") or [])
            if not items:
                return None
            if not self.st.msgs:
                # 欢迎屏：候选由 _home_geometry 插在输入框上方
                geo = V._home_geometry(self.st, cols, rows)
                n = max(2, min(len(items), 8))
                visible = min(n, len(items))
                sel = int(dlg.get("sel") or 0)
                start = 0
                if len(items) > visible:
                    start = max(0, min(len(items) - visible,
                                       sel - visible + 1))
                top = int(geo["top"]) + int(geo["comp_idx"]) - n
                if not (1 <= int(y) <= rows):
                    return None
                if not (top <= int(y) < top + visible):
                    return None
                idx = start + (int(y) - top)
                return idx if 0 <= idx < len(items) else None
            g = self._conversation_geom()
            m, w, conv_h = int(g["m"]), int(g["w"]), int(g["conv_h"])
            if not (m < int(x) <= m + w and 1 <= int(y) <= conv_h):
                return None
            n = max(2, min(len(items), max(2, conv_h - 4)))
            if str(dlg.get("kind") or "") == "commands":
                n = min(n, 10)
            visible = min(n, len(items))
            sel = int(dlg.get("sel") or 0)
            start = 0
            if len(items) > visible:
                start = max(0, min(len(items) - visible,
                                   sel - visible + 1))
            top = conv_h - visible + 1
            if int(y) < top:
                return None
            idx = start + (int(y) - top)
            return idx if 0 <= idx < len(items) else None
        except Exception:                                # noqa: BLE001
            return None

    def _notify(self, text):
        """桌面通知（OSC 9）：opencode attention 的通知部分，默认关。"""
        if not getattr(self.st, "notify", False):
            return
        if self.services is not None and self.services.notifier is not None:
            try:
                self.services.notifier.notify("xlly", str(text or "")[:120])
                return
            except Exception:                                # noqa: BLE001
                pass
        try:
            out = getattr(self.term, "out", None)
            if out is not None:
                out.write("\x1b]9;%s\x07" % str(text or "xlly")[:120])
                out.flush()
        except Exception:                                    # noqa: BLE001
            pass

    def _ring(self, done=False):
        """attention：完成/出错/提问时响铃/通知；done=True 受 notify.on_done 控制。"""
        if done and not self.notify_on_done():
            return
        self._notify("xlly：需要你的注意")
        if not getattr(self.st, "bell", False):
            return
        try:
            out = getattr(self.term, "out", None)
            if out is not None:
                out.write("\a")
                out.flush()
        except Exception:                                    # noqa: BLE001
            pass

    def _do_rename(self, new):
        old = self._rename_old
        self._rename_old = None
        self._rename_input = False
        new = str(new or "").strip()
        if not old or not new or new == old:
            self._open_sessions()
            return
        try:
            if self.client is None:
                raise RuntimeError("后端未连接")
            if hasattr(self.client, "rename_session"):
                r = self.client.rename_session(old, new)
            else:
                r = self.client.rename_session(old, new)
            if isinstance(r, dict) and r.get("error"):
                raise RuntimeError(str(r.get("error")))
            if not (isinstance(r, dict) and r.get("ok", True)):
                raise RuntimeError("服务端未确认重命名")
            if str(self.st.session or "") == old:
                self.st.session = new
            self._notice("已重命名会话：%s → %s" % (old, new))
        except Exception as e:                               # noqa: BLE001
            self._notice("重命名失败：%s" % e)
        self._open_sessions()

    def _jump_last_user(self):
        st = self.st
        idx = next((i for i in range(len(st.msgs) - 1, -1, -1)
                    if st.msgs[i].kind == "user"), None)
        if idx is None:
            self._notice("还没有用户消息")
            return
        try:
            cols, _rows = self._size()
            bc = V.body_cols(st, cols)
            w = V.content_width(bc)
            _lines, owner = V.conversation_lines_map(st, w)
            line = next((i for i, ow in enumerate(owner) if ow == idx), 0)
        except Exception:                                    # noqa: BLE001
            line = 0
        st.follow = False
        st.view_top = max(0, int(line) - 1)
        self._notice("已跳到上一条我的消息", follow=False)
        self.dirty = True

    def _run_ui_command(self, cmd):
        """斜杠菜单选中的命令（不经过服务端斜杠命令解析的界面动作）。"""
        if self._monitor_ui_command(cmd):                # R97 模块D：/monitor 分发在 mixin
            return
        if cmd == "help":
            self._open_help()
        elif cmd == "config":
            self._open_config()
        elif cmd == "status":
            try:
                self.st.msgs.extend(self._status_lines())
                # [2026-10-26 修] 状态是"贴到对话里"的反馈：必须滚到底才能看见，
                # 否则回看中的人会觉得「状态」按钮没反应。
                self.st.follow = True
            except Exception as e:                           # noqa: BLE001
                self._notice("读取状态失败：%s" % e)
        elif cmd == "compact":
            self._open_confirm_compact()
        elif cmd == "jump_user":
            self._jump_last_user()
        elif cmd == "new":
            # [2026-10-21] 菜单「新建会话」(_cmd=new) 原来没有分支 → 点了没反应
            self._new_session()
        elif cmd == "fork":
            self._fork_start(str(self.st.session or ""))
        elif cmd == "init":
            self._init_agents_md()
        elif cmd == "editor":
            self._run_editor()
        elif cmd == "apikey":
            self._apikey_start()
        elif cmd == "statusview":
            self._open_status_view()
        elif cmd == "context":
            self._open_context()
        elif cmd == "cost":
            self._open_cost()
        elif cmd == "perf":
            self._open_perf()
        elif cmd == "proactive":
            self._open_proactive()
        elif cmd == "eval":
            self._open_eval()
        elif cmd == "todos":
            self._open_todos()
        elif cmd == "rewind":
            self._open_rewind()
        elif cmd == "theme":
            self._cycle_theme()
        elif cmd == "themes":
            self._open_themes()
        elif cmd == "permissions":
            self._open_permissions()
        elif cmd == "vim":
            self._toggle_vim()
        elif cmd == "tree":
            self._open_tree()
        elif cmd == "images":
            self._open_images()
        elif cmd == "statusline":
            self._open_statusline()
        elif cmd == "mcp":
            self._open_mcp()
        elif cmd == "doctor":
            self._open_doctor()
        elif cmd == "workspaces":
            self._open_workspaces()
        elif cmd == "undo":
            self._open_confirm_undo()
        elif cmd == "redo":
            self._do_redo()
        elif cmd == "models":
            self._open_models()
        elif cmd == "sessions":
            self._open_sessions()
        # [2026-10-26 审计] 原第二个 `elif cmd == "new"`（run_command_capture）为死代码，已删。
        elif cmd == "thinking":
            self._toggle_thinking()
        elif cmd == "tools":
            self._toggle_tool()
        elif cmd == "sidebar":
            self._toggle_sidebar()
        elif cmd == "timestamps":
            self.st.show_ts = not bool(self.st.show_ts)
            self._config_set_bg("ui.show_ts", bool(self.st.show_ts))
            self.st._line_cache.clear()
            self._notice("时间戳已%s" % ("显示" if self.st.show_ts else "隐藏"))
        elif cmd == "export":
            self._export_markdown()
        elif cmd == "copy":
            self._copy_last()
        elif cmd == "files":
            self._open_files()
        elif cmd == "commands":
            self._open_commands()
        elif cmd == "settings":
            self._open_slash()
        elif cmd == "voice_unavailable":
            self._notice("语音模式需要终端录音，TUI 里暂不可用（CLI 仍可用 /voice）")
        elif cmd == "voice":
            self._run_voice()
        elif cmd == "clihelp":
            self._run_command("/help")
        elif cmd == "shell":
            self.st.mode = "shell"
            self.st.ph_idx = int(getattr(self.st, "ph_idx", 0)) + 1
        elif cmd == "reconnect":
            self.st.connected = False
            self._notice("正在重连后端…")
            self._start_connect()
        elif cmd == "clear":
            self.st.msgs = []
        elif cmd == "quit":
            self._request_quit()                 # P2-13：有活回合先中断再退出
        else:
            # [2026-10-26 审计] 未知的界面命令原来静默落到 `self.dirty = True`：
            # 设置项/按钮绑了 `_cmd` 却拼错一个字母，用户体感就是「点了毫无反应」。
            # 这里显式提示，让"入口没有动作"这类问题当场可见。
            if cmd:
                self._notice("未识别的界面命令：%s（请反馈给维护者）" % cmd)
        self.dirty = True

    def _open_dialog(self, kind, title, items, hint):
        lst = []
        for a, b in items:
            if isinstance(a, dict):
                lst.append(a)
            else:
                lst.append({"label": str(a), "note": str(b)})
        self.st.dialog = {"kind": kind, "title": title, "items": lst,
                          "all": list(lst), "sel": 0, "filter": "",
                          "hint": hint}
        self.dirty = True

    def _spawn_job(self, name, fn, done):
        """把阻塞操作丢后台；完成后通过事件队列回主线程执行 done(res)。

        [2026-10-21 审计 P0] 菜单打开/系统选择器不能再阻塞主循环。
        """
        self._job_seq = int(getattr(self, "_job_seq", 0)) + 1
        token = "%s:%d" % (name, self._job_seq)
        self._jobs[token] = {"name": name, "done": done}

        def _work():
            try:
                res = fn()
                err = ""
            except Exception as e:                           # noqa: BLE001
                res, err = None, "%s: %s" % (type(e).__name__, e)
            try:
                self.events.put(("_job_done", {"token": token,
                                               "res": res, "err": err}))
            except Exception:                                # noqa: BLE001
                pass

        threading.Thread(target=_work, daemon=True,
                         name="xlly-tui-job-%s" % name).start()

    # ── 设置中心动作（注册表分发；行为与旧 if/elif 一致）──
    def _settings_toggle_term(self, it):
        tt = it.get("_toggle_term")
        if tt:
            self._page_open_toggle_term(it)


    def _settings_info(self, it):
        """只读说明条目（Z1 权限边界）：把整段文字贴进对话区，可滚动/复制。

        不做任何配置写入 —— 说明条目只解释规则，不改变规则。
        """
        txt = str(it.get("label") or "")
        if txt:
            self._notice(txt)


    def _settings_cmd(self, it):
        cmd = str(it.get("_cmd") or "")
        if not cmd:
            return
        self._run_ui_command(cmd)
        # [2026-10-26 统一] 「配置一览」是从设置点进去的只读页：Esc 回设置原位置。
        # 其它 _cmd（新建/导出/压缩…）是动作型命令，按原语义回到对话。
        if cmd == "config":
            _dlg = self.st.dialog
            if isinstance(_dlg, dict) and str(_dlg.get("kind") or "") == "config":
                _dlg["_from_slash"] = True


def run_app():
    """真实终端入口。非 TTY（被脚本调用/重定向）时明确报错而不是画花屏。"""
    try:
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            sys.stderr.write("xlly tui 需要真实终端（当前 stdin/stdout 不是 TTY）。\n")
            return 2
    except Exception:                                        # noqa: BLE001
        pass
    app = App(log=lambda m: None)
    app.run()
    return 0

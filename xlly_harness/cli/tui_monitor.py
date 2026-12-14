# -*- coding: utf-8 -*-
"""TUI 多会话监控大屏（模块 D）：三区布局 + 真实事件总线订阅 + 纯函数渲染。

为什么单独成模块
----------------
多会话并发时，主对话界面只能看一个 Session；用户需要一眼看到「谁在跑、
谁在等审批、各自烧了多少 token」。本模块把监控视图做成**独立于主循环**的
状态机 + 纯渲染函数：

    EventBus ──publish──▶ Monitor.handle_event / pump ──▶ MonitorState（按 session_id 分流）
                                                              │
                                                  render_monitor(state, cols, rows)
                                                              │
                                                              ▼
                                                         list[str] 文本帧

渲染函数只读状态、不写终端、不 print；数据只从事件总线订阅进入。

三区布局
--------
::

    顶部状态栏：活跃会话数 · 累计 token · 运行时长 · 焦点
    焦点视图：当前 Focus 的 Session 详细事件流（尾部对齐）
    ────────────────────────────────────────────────
    任务面板标题：并发会话 + 滚动位置
    任务面板：所有 Session 一行一个，按首次出现顺序稳定排列
    底部提示：Tab/Shift+Tab 切换焦点 · j/k 滚动 · q 返回

快捷键
------
- ``Tab`` / ``Shift+Tab``：在全部 Session 之间循环切换焦点（不重排任务面板）；
- ``j`` / ``k``（或 ↓ / ↑）：滚动底部任务面板，与焦点解耦；
- ``g`` / ``G``（或 Home / End）：任务面板跳到顶部 / 底部；
- ``q`` / ``Esc`` / ``Ctrl+C``：退出监控视图（仅 `mount_monitor` 消费）。

真实接入（主包可用，不是 Mock）
------------------------------
真实依赖已经落地：``core/events.py``（事件外壳 + 5 个 kind）与
``core/event_bus.py``（异步总线，``subscribe("*", handler) -> token``、
``unsubscribe(token)``、``replay=N``）。本模块的兜底仅在依赖缺失时生效。

最小挂载用法（由集成会话在 TUI 入口调用）::

    from xlly_harness.cli.tui_monitor import mount_monitor

    # term_session 是 cli/tui/terminal 的 TerminalSession（或 Terminal）
    # app_loop 是 EventBus 所在的 asyncio 事件循环
    mount_monitor(bus=app_loop_bus, term=term_session, loop=app_loop, fps=12)

`mount_monitor` 不调用 ``print``，只用 ``term.size()`` / ``term.draw(frame)`` /
``term.read_event(timeout)``，与 ``TerminalAdapter`` 契约一致；它不接管
``start()/stop()``，备用屏幕的生命周期仍由调用方负责。

集成接入点（本轮按约束**不改**主循环文件，仅登记 TODO）
----------------------------------------------------
TODO(接入点 1): ``cli/tui_keys.py`` 的 ``_key_edit`` 里 ``tab`` 分支当前用于
    输入补全、``shift+tab`` 用于架构循环。监控视图激活时必须在它们**之前**
    拦截这两个键，转交 ``Monitor.handle_key``。
TODO(接入点 2): ``cli/tui_loop.py`` 需要 ``/monitor``（或同等）命令调用
    ``mount_monitor(...)``；挂载时主循环必须暂停自己的读键，避免两个读键方
    同时消费 stdin。
TODO(接入点 3): 总线事件循环与 TUI 线程不同时，用 ``loop=`` 走线程安全桥；
    同线程（TUI 本身跑在 asyncio 里）时才用 ``Monitor.attach(bus)``。

零第三方依赖：只用标准库 + 项目内 ``ui_spec`` / ``tui_text`` / ``tui_state``。
"""
from __future__ import annotations

import queue
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from enum import Enum

from . import ui_spec as U
from ..quiet import note as _qnote
from .tui_i18n import t
from .tui_state import est_gen_tokens
from .tui_text import _crop_cols, _fill_bg, _lr, _p
# v2 逐会话 UI 状态与纯函数（R136.73）：单向依赖，本模块不反向导入
from .tui.monitor_v2 import (
    SessionUiState,
    TERMINAL_STATES,
    _as_float,
    _as_int,
    _focus_session,
    _state_value,
    active_count,
    edit_key,
    focus_window,
    scroll_focus,
    session_ui,
    status_counts,
    toggle_follow,
    toggle_select_at,
)

# ── R136.96 下沉模块重导出：渲染/状态模型/键位归一化原样对外，
#    ``tui_monitor.render_monitor`` 等既有调用点零改动。
from .tui_monitor_render import (  # noqa: F401
    EventLine, MonitorState, SessionView, _CONTROL_KEYS, _KIND_KEYS,
    _KIND_ROLES, _MAX_FACT_CHARS, _STATE_KEYS, _STATE_ROLES, _char_key,
    _column_widths, _draft_row, _duration_text, _event_text, _first_text,
    _focus_body_rows, _get, _is_quit_key, _kind_label, _kind_role,
    _normalize_key, _panel_height, _panel_start, _panel_title, _panel_window,
    _payload, _popup_row, _scroll_panel, _sep_text, _state_label, _state_role,
    _token_amount, _visible_panel_rows, render_focus_view, render_hint,
    render_monitor, render_status_bar, render_task_panel, render_top_bar,
)
# ══════════════════════════════════════════════════════
# 一、依赖：core.events / core.types / core.event_bus
#    （真实模块已存在；兜底只为并行开发或裁剪包，不改变对外契约）
# ══════════════════════════════════════════════════════
try:                                                    # pragma: no cover
    from ..core.events import (                          # type: ignore
        ApprovalRequestEvent,
        Event,
        SessionStateEvent,
        TaskStateEvent,
        TokenEvent,
        ToolCallEvent,
    )
    EVENTS_AVAILABLE = True
except ImportError:                                     # 依赖缺失：本地兜底
    EVENTS_AVAILABLE = False

    @dataclass
    class Event:
        """事件兜底模型：字段与 core.events.Event 契约一致。"""

        kind: str = ""
        session_id: str = ""
        task_id: str = ""
        parent_id: str = ""
        ts: float = 0.0
        seq: int = 0
        payload: dict = field(default_factory=dict)

    @dataclass
    class TokenEvent(Event):
        kind: str = "token"

    @dataclass
    class ToolCallEvent(Event):
        kind: str = "tool_call"

    @dataclass
    class ApprovalRequestEvent(Event):
        kind: str = "approval_request"

    @dataclass
    class TaskStateEvent(Event):
        kind: str = "task_state"

    @dataclass
    class SessionStateEvent(Event):
        kind: str = "session_state"


try:                                                    # pragma: no cover
    from ..core.types import SessionState                # type: ignore
except ImportError:                                     # 兜底：与核心枚举同值
    class SessionState(str, Enum):
        IDLE = "idle"
        RUNNING = "running"
        WAITING_APPROVAL = "waiting_approval"
        PAUSED = "paused"
        DONE = "done"
        FAILED = "failed"


try:                                                    # pragma: no cover
    from ..core.event_bus import EventBus                # type: ignore
except ImportError:                                     # 仅用于类型提示
    EventBus = None                                     # type: ignore


# ══════════════════════════════════════════════════════
# 二、状态模型（已下沉至 cli/tui_monitor_render.py，本模块重导出）
# ══════════════════════════════════════════════════════
#: 线程安全桥的默认收件箱上限（慢渲染不能无限吃内存）
_INBOX_MAX = 8192


# 事件行 / 会话视图 / 监控状态模型与取值辅助（_get/_payload … MonitorState）
# 同样下沉至 cli/tui_monitor_render.py，本模块重导出，调用点零改动。


# ══════════════════════════════════════════════════════
# 三、事件接入（纯状态迁移，无 I/O）
# ══════════════════════════════════════════════════════
def ensure_session(state, session_id, now=None):
    """取得（必要时创建）Session 视图；首次出现时登记稳定顺序。"""
    sid = str(session_id or "").strip() or t("monitor.session.anonymous")
    sess = state.sessions.get(sid)
    if sess is None:
        sess = SessionView(
            session_id=sid,
            started_at=_as_float(now, time.time()),
            events=deque(maxlen=max(1, _as_int(state.max_events, 200))),
        )
        state.sessions[sid] = sess
        state.order.append(sid)
    return sess


def apply_event(state, ev, now=None):
    """把一条总线事件并入状态；返回受影响的 SessionView。

    分流规则：``ev.session_id`` 决定归属，不同 Session 的事件互不串流。
    """
    now = time.time() if now is None else _as_float(now, time.time())
    kind = str(_get(ev, "kind", "") or "event").strip().lower() or "event"
    sess = ensure_session(state, _get(ev, "session_id", ""), now)
    payload = _payload(ev)
    seq = _as_int(_get(ev, "seq", 0))

    line = EventLine(
        seq=seq or (state.events_received + 1),
        ts=_as_float(_get(ev, "ts", 0.0), now) or now,
        kind=kind,
        text=_first_text(payload),
    )

    if kind == "token":
        # 兼容「累计值」事件：payload.total / total_tokens 是绝对值，不重复累加。
        absolute = payload.get("total_tokens", payload.get("total"))
        if absolute is not None:
            new_total = max(0, _as_int(absolute))
            delta = max(0, new_total - sess.tokens)
            sess.tokens = max(sess.tokens, new_total)
            sess.token_frac = 0.0
        else:
            sess.token_frac += _token_amount(payload)
            delta = int(sess.token_frac)                  # 只结算整数部分
            sess.token_frac -= delta
            sess.tokens += delta
        state.total_tokens += delta
        line.n = delta

    elif kind == "tool_call":
        line.name = str(payload.get("name") or payload.get("tool") or "")[:80]
        sess.task_id = str(_get(ev, "task_id", "") or sess.task_id)

    elif kind == "approval_request":
        sess.pending_approvals += 1
        sess.state = SessionState.WAITING_APPROVAL.value

    # 会话状态只认 session_state；task_state 是节点级状态，不能覆盖会话状态
    new_state = _state_value(payload.get("state") or _get(ev, "state", ""))
    if kind == "session_state":
        if new_state:
            sess.state = new_state
            line.state = new_state
            if new_state != SessionState.WAITING_APPROVAL.value:
                sess.pending_approvals = 0
    elif kind == "task_state":
        line.state = new_state
        sess.task_id = str(_get(ev, "task_id", "") or sess.task_id)

    sess.last_ts = line.ts
    sess.last_kind = kind
    sess.events.append(line)
    sess.revision = _as_int(getattr(sess, "revision", 0), 0) + 1
    state.events_received += 1
    return sess


# ══════════════════════════════════════════════════════
# 四、按键（纯状态迁移；焦点切换不重排、不重置面板滚动）
# ══════════════════════════════════════════════════════
#: 控制字符 -> 键名（真实终端把 Ctrl+C 等作为 char 事件送入）
# 键盘归一化与面板滚动（_CONTROL_KEYS/_char_key/_normalize_key/
# _visible_panel_rows/_scroll_panel）已下沉至 cli/tui_monitor_render.py。


def handle_key(state, key, panel_rows=None, focus_rows=None):
    """监控视图按键入口；返回 True 表示已消费。

    ``panel_rows`` 是底部任务面板当前可视行数；``focus_rows`` 是焦点视图的
    事件行数（不含标题）。两者都由调用方按终端尺寸传入，用于把滚动位置
    钳制在合法区间；传 None 时只做下界保护。

    v2 新增（均不改变既有键位语义）：
    - ``Tab``/``Shift+Tab`` 在编辑态下仍然切换焦点（草稿留在原会话）；
    - ``i`` 进入草稿编辑，``Esc``/``Enter`` 退出编辑（不删草稿）；
    - ``[``/``PageUp``、``]``/``PageDown`` 滚动焦点视图；
    - ``f`` 开关「跟随最新」；空格选中/取消当前块。
    """
    key = _normalize_key(key)
    if key == "tab":
        if not state.order:
            return False
        state.focus = (int(state.focus or 0) + 1) % len(state.order)
        return True
    if key in ("shift+tab", "backtab", "btab"):
        if not state.order:
            return False
        state.focus = (int(state.focus or 0) - 1) % len(state.order)
        return True

    ui = session_ui(state) if state.order else None
    if ui is not None and ui.editing:
        return edit_key(ui, key)
    if key == "i" and ui is not None:
        ui.editing = True
        return True

    if key in ("j", "down"):
        return _scroll_panel(state, 1, panel_rows)
    if key in ("k", "up"):
        return _scroll_panel(state, -1, panel_rows)
    if key in ("g", "home"):
        state.panel_scroll = 0
        return True
    if key in ("shift+g", "end"):
        visible = _visible_panel_rows(state, panel_rows)
        total = len(state.order)
        state.panel_scroll = 0 if visible is None else max(0, total - visible)
        return True
    if key in ("[", "pageup", "pgup"):
        return scroll_focus(state, -1, focus_rows)
    if key in ("]", "pagedown", "pgdn"):
        return scroll_focus(state, 1, focus_rows)
    if key == "f":
        return toggle_follow(state, body_rows=focus_rows)
    if key == " ":
        return toggle_select_at(state, body_rows=focus_rows)
    return False


# 五、纯函数渲染：状态 + 尺寸 -> 文本帧
#     已下沉至 cli/tui_monitor_render.py（本模块重导出，调用点零改动）。


# ══════════════════════════════════════════════════════
# 六、驱动器：真实总线订阅 + 线程安全桥 + 帧率节流
# ══════════════════════════════════════════════════════
class Monitor:
    """监控大屏驱动器：订阅真实 EventBus、聚合状态、按 fps 节流出帧。

    两种接法（都只依赖契约 ``subscribe("*", handler) -> token``）：

    - ``attach(bus)``：TUI 与总线在**同一个** asyncio 循环里；
    - ``attach_threadsafe(bus, loop)``：同步 TUI 线程 + 后台 asyncio 循环。
      handler 在总线线程只做 ``put_nowait``，状态迁移由 TUI 线程的
      ``pump()`` 单线程完成（避免跨线程写 ``MonitorState``）。

    渲染是纯函数；``frame()`` / ``tick()`` 不 print。
    """

    def __init__(self, bus=None, fps=12.0, state=None, max_events=200,
                 inbox_max=_INBOX_MAX):
        self.state = state or MonitorState(
            max_events=max(1, _as_int(max_events, 200)))
        self.fps = 0.0
        self.min_interval = 0.0
        self.set_fps(fps)
        self._lock = threading.Lock()
        self._subscriptions = []
        self._closed = False
        self._inbox = queue.Queue(maxsize=max(1, _as_int(inbox_max, _INBOX_MAX)))
        self.dropped_events = 0
        self.subscribe_error = ""
        # v2 节流证据：强制帧数 / 被跳过 tick 数 / 单帧耗时（毫秒）
        self.forced_frames = 0
        self.throttled_ticks = 0
        self.rendered_frames = 0
        self.last_frame_ms = 0.0
        self.total_frame_ms = 0.0
        self.max_frame_ms = 0.0
        self._last_focus_key = None
        if bus is not None:
            self.attach(bus)

    # ── 节流 ──────────────────────────────────────────
    def set_fps(self, fps):
        """设置刷新帧率；0 或负数表示不节流（每 tick 都出帧）。"""
        self.fps = max(0.0, _as_float(fps, 0.0))
        self.min_interval = (1.0 / self.fps) if self.fps > 0 else 0.0
        self.state.fps = self.fps

    def due(self, now=None):
        """距离上一帧是否已达最小间隔。"""
        now = time.time() if now is None else _as_float(now, time.time())
        if self.min_interval <= 0:
            return True
        return (now - _as_float(self.state.last_frame_at, 0.0)) \
            >= self.min_interval - 1e-9

    def frame(self, cols=100, rows=30, now=None):
        return render_monitor(self.state, cols, rows, now)

    def _focus_key(self):
        """焦点会话的（sid, 修订号）：修订变化说明焦点有实时新内容。"""
        sess = _focus_session(self.state)
        if sess is None:
            return ("", 0)
        return (str(getattr(sess, "session_id", "") or ""),
                _as_int(getattr(sess, "revision", 0), 0))

    @property
    def avg_frame_ms(self):
        if not self.rendered_frames:
            return 0.0
        return self.total_frame_ms / self.rendered_frames

    def is_editing(self):
        """焦点会话是否处于草稿编辑态（退出键需让位给编辑）。"""
        sess = _focus_session(self.state)
        ui = getattr(sess, "ui", None) if sess is not None else None
        return bool(getattr(ui, "editing", False))

    def tick(self, cols=100, rows=30, now=None):
        """先排空事件，再到期出帧；未到期返回 None（调用方跳过重绘）。

        v2：焦点会话的修订号变化会绕过节流强制出帧（焦点视图实时）；
        其它会话的事件不改变焦点键，仍按 fps 节流（底部状态栏可慢半拍）。
        """
        self.pump()
        now = time.time() if now is None else _as_float(now, time.time())
        focus_key = self._focus_key()
        focus_dirty = (self._last_focus_key is not None
                       and focus_key != self._last_focus_key)
        if not self.due(now) and not focus_dirty:
            self.throttled_ticks += 1
            return None
        was_due = self.due(now)
        started = time.perf_counter()
        frame = self.frame(cols, rows, now)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        self.last_frame_ms = elapsed_ms
        self.total_frame_ms += elapsed_ms
        self.max_frame_ms = max(self.max_frame_ms, elapsed_ms)
        self.rendered_frames += 1
        if focus_dirty and not was_due:
            self.forced_frames += 1
        self._last_focus_key = focus_key
        self.state.last_frame_at = now
        self.state.frames = int(self.state.frames or 0) + 1
        return frame

    # ── 同循环订阅 ────────────────────────────────────
    def handle_event(self, ev):
        """总线回调（同循环接法）：事件 -> 状态。"""
        return apply_event(self.state, ev)

    def _enqueue_event(self, ev):
        """总线回调（线程安全桥）：只入队，不跨线程写状态。"""
        try:
            self._inbox.put_nowait(ev)
        except queue.Full:
            with self._lock:
                self.dropped_events += 1

    def pump(self, limit=1024):
        """TUI 线程排空收件箱并应用事件；返回本次处理条数。"""
        handled = 0
        while handled < max(0, _as_int(limit, 1024)):
            try:
                ev = self._inbox.get_nowait()
            except queue.Empty:
                break
            apply_event(self.state, ev)
            handled += 1
        # [2026-11-15 S2] 每个 tick 刷新一次丢弃口径：发布侧（总线背压）+ 渲染侧
        # （收件箱满）。两处都只累加不清零，状态栏直接显示，不许静默丢。
        self._refresh_drops()
        return handled

    def _refresh_drops(self):
        """把「因为满了被丢掉」的累计数同步到状态模型（渲染层只读模型）。"""
        total = _as_int(getattr(self, "dropped_events", 0), 0)
        try:
            from .. import turn_events as _te
            total += _as_int(_te.stats().get("dropped", 0), 0)
        except Exception as _e:                          # noqa: BLE001
            _qnote(_e, "cli/tui_monitor:refresh_drops")
        self.state.bus_dropped = total

    def _subscribe(self, bus, handler, replay=0):
        """只依赖契约的最小订阅；真实总线额外支持 replay。"""
        if replay > 0:
            try:
                return bus.subscribe("*", handler, replay=int(replay))
            except TypeError:                            # 旧实现无 replay 参数
                pass
        return bus.subscribe("*", handler)

    def _record_token(self, token):
        """登记订阅 token；若已进入退订流程则返回 False（调用方应立即退订）。

        [2026-11-15 S2] 订阅成功即视为「数据源已接入」：`source_connected` 置真，
        空态文案从「没有发布者」切回「暂时没有事件」。
        """
        with self._lock:
            if self._closed:
                return False
            self._subscriptions.append(token)
            self.state.source_connected = True
            return True

    def attach(self, bus, replay=0):
        """在**当前**线程/循环订阅全部事件（要求 bus 与本视图同循环）。"""
        if bus is None:
            raise ValueError(t("monitor.error.no_bus"))
        with self._lock:
            self._closed = False
        try:
            token = self._subscribe(bus, self.handle_event, replay)
        except Exception as e:                           # noqa: BLE001
            self._set_subscribe_error(e)
            return None
        if not self._record_token(token):
            try:
                bus.unsubscribe(token)
            except Exception as e:                       # noqa: BLE001
                self._set_subscribe_error(e)
            return None
        return token

    def attach_threadsafe(self, bus, loop, replay=0):
        """从同步 TUI 线程订阅运行在 ``loop`` 上的真实总线。

        返回 None（token 在 loop 线程内回填）。订阅失败写入
        ``subscribe_error``，由界面/调用方展示，不静默。
        """
        if bus is None:
            raise ValueError(t("monitor.error.no_bus"))
        if loop is None:
            raise ValueError(t("monitor.error.no_loop"))
        with self._lock:
            self._closed = False

        def _do_subscribe():
            try:
                token = self._subscribe(bus, self._enqueue_event, replay)
            except Exception as e:                       # noqa: BLE001
                self._set_subscribe_error(e)
                return
            if not self._record_token(token):
                # 订阅回调到达前调用方已 detach：在 loop 线程内立即退订，避免泄漏
                try:
                    bus.unsubscribe(token)
                except Exception as e:                   # noqa: BLE001
                    self._set_subscribe_error(e)

        loop.call_soon_threadsafe(_do_subscribe)
        return None

    def _set_subscribe_error(self, exc):
        with self._lock:
            self.subscribe_error = "%s: %s" % (type(exc).__name__, exc)

    @property
    def subscription_count(self):
        """已登记的订阅数（诊断/挂载前等待用；线程安全）。"""
        with self._lock:
            return len(self._subscriptions)

    def detach(self, bus=None):
        """注销已登记的订阅（需在 bus 所在循环线程调用）。"""
        with self._lock:
            self._closed = True
            tokens = list(self._subscriptions)
            self._subscriptions.clear()
        if bus is None:
            return len(tokens)
        removed = 0
        for token in tokens:
            try:
                if bus.unsubscribe(token):
                    removed += 1
            except Exception as e:                       # noqa: BLE001
                self._set_subscribe_error(e)
        return removed

    def detach_threadsafe(self, bus, loop):
        """在 ``loop`` 线程内注销订阅（同步 TUI 线程退出时用）。"""
        if bus is None or loop is None:
            return 0
        with self._lock:
            self._closed = True
            tokens = list(self._subscriptions)
            self._subscriptions.clear()

        def _do_unsubscribe():
            for token in tokens:
                try:
                    bus.unsubscribe(token)
                except Exception as e:                   # noqa: BLE001
                    self._set_subscribe_error(e)

        loop.call_soon_threadsafe(_do_unsubscribe)
        return len(tokens)

    def handle_key(self, key, panel_rows=None, focus_rows=None):
        return handle_key(self.state, key, panel_rows, focus_rows)


# ══════════════════════════════════════════════════════
# 七、真实挂载：TerminalAdapter / TerminalSession -> 主循环可调用
# ══════════════════════════════════════════════════════
def _term_size(term):
    """读取终端尺寸 (cols, rows)；异常时退回 80×24，不打断监控。"""
    try:
        size = term.size()
        if isinstance(size, (tuple, list)) and len(size) >= 2:
            return max(1, int(size[0])), max(1, int(size[1]))
    except Exception:                                    # noqa: BLE001
        pass
    return 80, 24


def _read_input(term, timeout):
    """统一读取一次按键：TerminalSession.read_event 或 Terminal.read_key。"""
    reader = getattr(term, "read_event", None)
    if callable(reader):
        return reader(timeout)
    reader = getattr(term, "read_key", None)
    if callable(reader):
        return reader(timeout)
    raise TypeError(t("monitor.error.no_reader"))




def mount_monitor(bus=None, term=None, *, loop=None, fps=12.0,
                  max_events=200, replay=0, max_ticks=None,
                  draw=True, monitor=None, state=None):
    """把监控大屏挂到真实终端上（最小可运行入口，供 TUI 主循环调用）。

    参数
    ----
    bus : core.event_bus.EventBus 实例；None 时显示空态（便于纯 UI 联调）。
    term : TerminalSession / Terminal / 任何实现 ``size()``、``draw(frame)``
        与 ``read_event(timeout)``（或 ``read_key(timeout)``）的对象。
    loop : 总线所在的 asyncio 循环。给出时走 ``attach_threadsafe``；否则在
        当前线程直接 ``attach``（要求调用方已在同一循环内）。
    fps : 出帧帧率；0 表示每轮都出帧。
    max_ticks : 最多循环轮数（测试/嵌入用）；None 表示直到用户按 q/Esc。
    draw : False 时不调用 ``term.draw``（只做状态推进，便于嵌入测试）。
    monitor : 已有 Monitor（集成方持有状态/订阅时传入）；与 state 二选一。
    state : 已有 MonitorState（只挂 UI、不重建状态时传入）。

    返回
    ----
    Monitor：包含最终状态、帧数、订阅错误与丢事件计数。

    约束
    ----
    不调用 ``term.start()/stop()``，备用屏幕生命周期由调用方负责；不 print。
    """
    if term is None:
        raise ValueError(t("monitor.error.no_term"))
    mon = monitor or Monitor(fps=fps, max_events=max_events, state=state)
    if bus is not None:
        if loop is not None:
            mon.attach_threadsafe(bus, loop, replay=replay)
        else:
            mon.attach(bus, replay=replay)

    interval = (1.0 / fps) if fps and fps > 0 else 0.05
    # 读键轮询比出帧间隔更密：焦点会话有新事件时可立即强制出帧
    poll = max(0.001, min(interval, 0.02))
    loops = 0
    try:
        while max_ticks is None or loops < int(max_ticks):
            loops += 1
            key = _read_input(term, poll)
            if key is not None:
                name = _normalize_key(key)
                # Ctrl+C 永远可退出；q/Esc 在草稿编辑态让位给「退出编辑」
                if name in ("ctrl+c", "ctrl+q") or (
                        name in ("q", "esc") and not mon.is_editing()):
                    break
                cols, rows = _term_size(term)
                mon.handle_key(key, panel_rows=_panel_height(mon.state, rows),
                               focus_rows=_focus_body_rows(mon.state, rows))
            cols, rows = _term_size(term)
            frame = mon.tick(cols, rows)
            if frame is not None:
                if draw:
                    term.draw(frame)
            elif interval > 0:
                # 未到帧间隔：让出 CPU，避免 Fake/非阻塞终端忙等
                time.sleep(min(0.01, interval))
            else:
                time.sleep(0.001)
    finally:
        if bus is not None:
            if loop is not None:
                mon.detach_threadsafe(bus, loop)
            else:
                mon.detach(bus)
    return mon


__all__ = [
    "ApprovalRequestEvent", "Event", "EventBus", "EventLine",
    "EVENTS_AVAILABLE", "Monitor", "MonitorState", "SessionState",
    "SessionStateEvent", "SessionUiState", "SessionView", "TaskStateEvent",
    "TokenEvent", "ToolCallEvent", "active_count", "apply_event",
    "ensure_session", "handle_key", "mount_monitor", "render_focus_view",
    "render_hint", "render_monitor", "render_status_bar", "render_task_panel",
    "render_top_bar",
]

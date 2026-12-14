"""监控大屏的纯函数渲染层（原 ``cli/tui_monitor.py`` 二/五节，R136.96 下沉）。

状态模型（``MonitorState`` / ``SessionView`` / ``EventLine``）、取值辅助、
键位归一化与全部 ``render_*`` 纯函数都在这里。``cli/tui_monitor.py``
原样重导出，``tui_monitor.render_monitor(...)`` 等既有调用点零改动。

渲染是纯函数（状态 -> 文本帧），不 print、不碰终端；``Monitor`` 驱动器
留在 ``tui_monitor.py``，本模块不反向导入它（避免循环）。

``SessionState`` 仍优先取 ``core.types`` 的同一对象；只有在裁剪包里
``core.types`` 缺失时才落到本地兜底枚举（与核心枚举同值）。
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from enum import Enum

from . import ui_spec as U
from .tui_i18n import t
from .tui_state import est_gen_tokens
from .tui_text import _crop_cols, _fill_bg, _lr, _p
from .tui_roles import focus as _focus
from .tui.monitor_v2 import (
    SessionUiState,
    _as_float,
    _as_int,
    _focus_session,
    _state_value,
    active_count,
    focus_window,
    status_counts,
)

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

_STATE_KEYS = {
    "idle": "monitor.state.idle",
    "pending": "monitor.state.pending",
    "running": "monitor.state.running",
    "waiting_approval": "monitor.state.waiting_approval",
    "paused": "monitor.state.paused",
    "success": "monitor.state.success",
    "done": "monitor.state.done",
    "failed": "monitor.state.failed",
    # 旧事件把错误写成 state="error"；沿用「已失败」文案，不新增 key
    "error": "monitor.state.failed",
    "skipped": "monitor.state.skipped",
    "cancelled": "monitor.state.cancelled",
}

#: 状态值 -> 语义色 role
_STATE_ROLES = {
    "idle": "text.faint",
    "pending": "text.dim",
    "running": "ok",
    "waiting_approval": "warn",
    "paused": "text.dim",
    "success": "ok",
    "done": "info",
    "failed": "error",
    "error": "error",
    "skipped": "text.faint",
    "cancelled": "warn",
}

#: 已知事件 kind -> i18n key（未知 kind 如实显示原始 kind 文本）
_KIND_KEYS = {
    "token": "monitor.kind.token",
    "tool_call": "monitor.kind.tool_call",
    "approval_request": "monitor.kind.approval_request",
    "task_state": "monitor.kind.task_state",
    "session_state": "monitor.kind.session_state",
}

#: 事件 kind -> 事件流行的语义色
_KIND_ROLES = {
    "token": "text.dim",
    "tool_call": "block.tool",
    "approval_request": "warn",
    "task_state": "block.meta",
    "session_state": "block.meta",
}

#: 事件正文在状态里的最大保留字符数（渲染还会按列宽再裁一次）
_MAX_FACT_CHARS = 200

def _get(ev, name, default=None):
    """同时兼容事件对象与字典（测试/旧调用方常直接传 dict）。"""
    if isinstance(ev, dict):
        value = ev.get(name, default)
    else:
        value = getattr(ev, name, default)
    return default if value is None else value


def _payload(ev):
    value = _get(ev, "payload", {})
    return value if isinstance(value, dict) else {}


def _state_label(value):
    return t(_STATE_KEYS.get(_state_value(value), "monitor.state.unknown"))


def _state_role(value):
    return _STATE_ROLES.get(_state_value(value), "text.dim")


def _kind_label(kind):
    """事件 kind 的展示文本：已知的走 i18n，未知的如实显示原始 kind。"""
    key = _KIND_KEYS.get(kind)
    return t(key) if key else (str(kind or "") or t("monitor.kind.event"))


def _kind_role(kind):
    return _KIND_ROLES.get(kind, "block.meta")


def _first_text(payload):
    """从 payload 里挑一个可展示的事实文本，并限长。

    真实契约：TokenEvent 用 ``text``；ToolCallEvent 用 ``tool``；
    ApprovalRequestEvent 用 ``action`` / ``detail``；状态事件用 ``state``。
    """
    for key in ("detail", "action", "text", "summary", "message"):
        raw = payload.get(key)
        if raw is None:
            continue
        text = " ".join(str(raw).split())
        if text:
            return text[:_MAX_FACT_CHARS]
    return ""


def _token_amount(payload):
    """TokenEvent 的增量（float）：显式数值优先，其次 prompt+completion，最后按文本估算。

    真实 ``TokenEvent`` 的 payload 只有 ``text``；`est_gen_tokens` 返回 float，
    调用方需保留小数余量，避免每片 ASCII 增量被逐次取整丢成 0。
    """
    for key in ("tokens", "delta", "count"):
        if key in payload:
            return float(max(0, _as_int(payload.get(key))))
    total = _as_int(payload.get("prompt")) + _as_int(payload.get("completion"))
    if total:
        return float(max(0, total))
    text = payload.get("text")
    if text:
        try:
            return max(0.0, float(est_gen_tokens(str(text))))
        except Exception:                                # noqa: BLE001
            return 0.0
    return 0.0


@dataclass
class EventLine:
    """事件流里的一行：只存事实，不存格式化文案（语言切换后仍可重渲染）。"""

    seq: int = 0
    ts: float = 0.0
    kind: str = ""
    text: str = ""
    n: int = 0
    name: str = ""
    state: str = ""


@dataclass
class SessionView:
    """单个 Session 的监控视图状态。"""

    session_id: str
    state: str = SessionState.IDLE.value
    tokens: int = 0
    #: token 小数余量：流式文本按 est_gen_tokens 估算时不能逐片取整
    token_frac: float = 0.0
    started_at: float = 0.0
    last_ts: float = 0.0
    last_kind: str = ""
    task_id: str = ""
    pending_approvals: int = 0
    #: 有界事件窗：长事件流不会无限吃内存，渲染也只取尾部
    events: deque = field(default_factory=deque)
    #: v2 逐会话 UI 状态：切焦点只换读取对象，绝不重置
    ui: SessionUiState = field(default_factory=SessionUiState)
    #: 事件修订号：焦点会话的修订变化会绕过节流强制出帧
    revision: int = 0


@dataclass
class MonitorState:
    """监控大屏的全部可变状态（渲染函数只读它）。"""

    sessions: dict = field(default_factory=dict)      # sid -> SessionView
    #: 首次出现顺序。**只追加不重排**：焦点切换不能让任务面板跳来跳去。
    order: list = field(default_factory=list)
    focus: int = 0
    panel_scroll: int = 0
    started_at: float = field(default_factory=time.time)
    total_tokens: int = 0
    events_received: int = 0
    #: 每个 Session 保留的事件条数（有界队列）
    max_events: int = 200
    #: 底部任务面板占屏比例与行列钳制
    panel_ratio: float = 0.32
    panel_min_rows: int = 3
    panel_max_rows: int = 14
    #: 帧率与节流（由 Monitor 驱动，渲染本身不限速）
    fps: float = 12.0
    last_frame_at: float = 0.0
    frames: int = 0
    #: 底部提示是否展示 a/r 审批键（仅 TUI 内 `/superagent` 挂载时置真）
    approval_keys: bool = False
    #: [2026-11-15 Z4] 事件总线是否已接入主循环（真实发布者）。
    #: 默认 False：此时大屏稳定为空是**预期**，必须显式告诉用户，
    #: 否则「空帧」与「真的没在跑」无法区分。接线方（S2）启动时置真。
    source_connected: bool = False
    #: [2026-11-15 S2] 因背压被丢弃的事件数（发布侧 + 渲染侧收件箱）。
    #: 口径是「只累加、不清零」，状态栏直接显示，**不许静默丢**。
    bus_dropped: int = 0

_CONTROL_KEYS = {"\x03": "ctrl+c", "\x11": "ctrl+q", "\x1b": "esc"}


def _char_key(ch):
    """字符键归一化：大写字母视为 Shift+字母（G 跳底部，g 跳顶部）。"""
    ch = str(ch or "")
    if ch in _CONTROL_KEYS:
        return _CONTROL_KEYS[ch]
    if len(ch) == 1 and ch.isalpha() and ch.isupper():
        return "shift+" + ch.lower()
    return ch.lower()


def _normalize_key(key):
    """兼容 TUI 的 ``("char", "j")``、KeyEvent、纯字符串三种形式。"""
    if isinstance(key, tuple) and len(key) == 2:
        return _char_key(key[1]) if key[0] == "char" else str(key[0]).lower()
    if hasattr(key, "key"):                              # KeyEvent
        name = str(getattr(key, "key", "") or "")
        if name == "char":
            return _char_key(getattr(key, "char", ""))
        mods = getattr(key, "mods", frozenset()) or frozenset()
        if name == "tab" and "shift" in mods:
            return "shift+tab"
        return name.lower()
    return _char_key(key) if isinstance(key, str) else str(key or "").lower()


def _visible_panel_rows(state, panel_rows=None):
    """任务面板可视行数；未知时返回 None（滚动不设上界，渲染时再钳制）。"""
    if panel_rows is None:
        return None
    return max(0, _as_int(panel_rows, 0))


def _scroll_panel(state, delta, panel_rows=None):
    visible = _visible_panel_rows(state, panel_rows)
    total = len(state.order)
    upper = 10 ** 9 if visible is None else max(0, total - visible)
    state.panel_scroll = max(0, min(int(state.panel_scroll or 0) + int(delta),
                                    upper))
    return True

def _duration_text(seconds):
    total = max(0, int(_as_float(seconds, 0.0)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    return t("monitor.duration", h=hours, m=minutes, s=secs)


def _event_text(line):
    """事件行的事实描述（渲染时按当前语言现算，切换语言后旧行也会更新）。"""
    if line.kind == "token":
        return t("monitor.event.token", n=line.n) if line.n else ""
    if line.kind == "tool_call":
        return t("monitor.event.tool", name=line.name) if line.name else ""
    if line.kind == "approval_request":
        return (t("monitor.event.approval", text=line.text) if line.text
                else t("monitor.kind.approval_request"))
    if line.kind in ("session_state", "task_state"):
        return (t("monitor.event.state", state=_state_label(line.state))
                if line.state else "")
    return t("monitor.event.generic", text=line.text) if line.text else ""


def _sep_text(cols):
    """一行横向分隔线（走字形表，ASCII 终端自动降级）。"""
    return U.glyph("horiz") * max(1, int(cols))


def render_top_bar(state, cols, now=None):
    """顶部全局状态栏：活跃会话数 / 累计 token / 运行时长 / 焦点。"""
    now = time.time() if now is None else _as_float(now, time.time())
    cols = max(1, int(cols))
    parts = [
        _p(t("monitor.title"), "text.strong", bold=True),
        _p(t("monitor.top.sessions", n=active_count(state)), "hud.val"),
        _p(t("monitor.top.tokens", n=int(state.total_tokens)), "hud.val"),
        _p(t("monitor.top.uptime",
             t=_duration_text(now - _as_float(state.started_at, now))),
           "hud.val"),
    ]
    focus = _focus_session(state)
    if focus is not None:
        parts.append(_p(t("monitor.top.focus", id=focus.session_id), "accent"))
    joiner = " " + U.glyph("kv") + " "
    return _fill_bg(" " + joiner.join(parts), "sunken", cols)


def render_status_bar(state, cols, now=None):
    """底部状态栏：会话总数 / 待审批会话数 / 错误会话数 / 当前焦点。

    计数全部来自 ``status_counts(state)``（与真实状态同源），不做估算；
    会话数与失败数改用带 ``{n}`` 占位符的 ``monitor.status.*``，避免「固定词
    + 空格 + 数字」在德/日/韩等语序下不自然（R136.73 待改进项，2026-11-09 收口）。
    """
    counts = status_counts(state)
    parts = [
        _p(t("monitor.status.sessions", n=counts["sessions"]), "hud.key"),
        _p(t("monitor.hint.approval_pending", n=counts["pending"]), "hud.val"),
        _p(t("monitor.status.errors", n=counts["errors"]),
           "error" if counts["errors"] else "hud.val"),
    ]
    if counts["focus"]:
        parts.append(_p(t("monitor.top.focus", id=counts["focus"]), "accent"))
    # [2026-11-15 S2] 背压丢弃数必须可见：有丢弃才显示，避免常态噪声。
    _dropped = _as_int(getattr(state, "bus_dropped", 0), 0)
    if _dropped > 0:
        parts.append(_p(t("monitor.bus.dropped", n=_dropped), "warn"))
    joiner = " " + U.glyph("kv") + " "
    return _fill_bg(" " + joiner.join(parts), "sunken", max(1, int(cols)))


def _draft_row(ui, cols):
    """草稿行：光标块只改背景色（前景色与正文逐字节一致）。"""
    text = str(ui.draft or "")
    pos = max(0, min(len(text), _as_int(ui.cursor, 0)))
    ch = text[pos] if pos < len(text) else " "
    row = ("   " + _p(text[:pos], "text.strong")
           + _p(ch, "text.strong", bg="sel")
           + _p(text[pos + 1:], "text.strong"))
    return _fill_bg(row, "canvas", cols)


def _popup_row(ui, cols):
    """弹窗/询问行：原样展示 payload 的 prompt/detail/text 与 options。"""
    popup = ui.popup if isinstance(ui.popup, dict) else {}
    text = str(popup.get("prompt") or popup.get("detail")
               or popup.get("text") or "")
    options = popup.get("options") or ()
    if options:
        idx = _as_int(popup.get("index", 0), 0)
        text += "  " + " / ".join(
            (">" if i == idx else "") + str(opt) for i, opt in enumerate(options))
    return _fill_bg("   " + _p(U.glyph("warn"), "warn") + " "
                    + _p(text, "warn"), "canvas", cols)


def render_focus_view(state, cols, height, now=None):
    """中部焦点视图：当前 Focus 的 Session 详细事件流。

    v2：滚动位置/跟随最新/选中块/草稿/弹窗/分页全部来自 ``sess.ui``，
    Tab 切走再切回读取同一对象；选中态只换整行背景色，前景色不变。
    """
    cols = max(1, int(cols))
    height = max(0, int(height))
    lines = []
    sess = _focus_session(state)

    title = (" " + _p(U.glyph("heading"), "accent") + " "
             + _p(t("monitor.focus.title"), "heading2", bold=True))
    if sess is None:
        lines.append(_fill_bg(title, "canvas", cols))
        # [2026-11-15 Z4] 零会话态的两种含义必须分开画：
        #   source_connected=False → 总线没人发布，空是**预期**（说清数据源）；
        #   source_connected=True  → 真接了主循环只是当前无事件（沿用原文案）。
        if not getattr(state, "source_connected", False):
            if height > 1:
                lines.append(_fill_bg("   " + _p(t("monitor.no_source"),
                                                 "text.faint"), "canvas", cols))
            if height > 2:
                lines.append(_fill_bg("   " + _p(t("monitor.no_source.hint"),
                                                 "text.faint"), "canvas", cols))
        elif height > 1:
            lines.append(_fill_bg("   " + _p(t("monitor.focus.empty"),
                                             "text.faint"), "canvas", cols))
        while len(lines) < height:
            lines.append(_fill_bg("", "canvas", cols))
        return lines[:height]

    ui = getattr(sess, "ui", None)
    if not isinstance(ui, SessionUiState):
        ui = SessionUiState()
        sess.ui = ui
    title += ("  " + _p(sess.session_id, "text.strong", bold=True)
              + "  " + _p(_state_label(sess.state), _state_role(sess.state))
              + "  " + _p(t("monitor.focus.meta", n=int(sess.tokens)),
                          "text.dim"))
    if ui.pages:
        title += ("  " + _p(t("monitor.tasks.scroll", pos=ui.page + 1,
                              total=ui.pages), "text.faint"))
    lines.append(_fill_bg(title, "canvas", cols))

    body_h = max(0, height - 1)
    has_popup = bool(ui.popup)
    has_draft = bool(ui.draft or ui.editing)
    reserve = (1 if has_popup else 0) + (1 if has_draft else 0)
    stream_h = max(0, body_h - reserve)
    _start, events, _total = focus_window(sess, stream_h)
    if not events and stream_h:
        lines.append(_fill_bg("   " + _p(t("monitor.events.empty"),
                                         "text.faint"), "canvas", cols))
    for line in events:
        head = t("monitor.event.line", seq=line.seq,
                 kind=_kind_label(line.kind))
        fact = _event_text(line)
        if fact:
            head += " " + U.glyph("kv") + " " + fact
        selected = bool(ui.selection and ui.selected_seq
                        and _as_int(getattr(line, "seq", 0), 0) == ui.selected_seq)
        lines.append(_fill_bg(
            "   " + _p(U.glyph("bullet"), "bullet") + " "
            + _p(head, _kind_role(line.kind)),
            "sel" if selected else "canvas", cols))
    if has_popup and len(lines) < height:
        lines.append(_popup_row(ui, cols))
    if has_draft and len(lines) < height:
        lines.append(_draft_row(ui, cols))

    while len(lines) < height:
        lines.append(_fill_bg("", "canvas", cols))
    return lines[:height]


def _panel_height(state, rows):
    """底部任务面板高度：按比例并受上下限约束。"""
    ratio_rows = int(round(max(0, int(rows)) * _as_float(state.panel_ratio, 0.32)))
    lo = max(1, _as_int(state.panel_min_rows, 3))
    hi = max(lo, _as_int(state.panel_max_rows, 14))
    return max(lo, min(hi, ratio_rows))


def _focus_body_rows(state, rows):
    """焦点视图的事件行数（不含标题），与 ``render_monitor`` 布局同口径。"""
    rows = max(8, int(rows))
    task_h = min(_panel_height(state, rows), max(1, rows - 6))
    return max(0, rows - 5 - task_h - 1)


def _column_widths(cols):
    """任务面板列宽：标记 / 会话 / 状态 / token / 最近事件。"""
    mark = 2
    id_w = max(8, min(28, int(cols * 0.28)))
    state_w = max(6, min(16, int(cols * 0.18)))
    tok_w = max(6, min(12, int(cols * 0.12)))
    last_w = max(4, int(cols) - (mark + id_w + state_w + tok_w + 6))
    return mark, id_w, state_w, tok_w, last_w


def _panel_start(state, visible):
    total = len(state.order)
    return max(0, min(int(state.panel_scroll or 0), max(0, total - visible)))


def _panel_window(state, visible):
    start = _panel_start(state, visible)
    return start, state.order[start:start + max(0, visible)]


def render_task_panel(state, cols, height, now=None):
    """底部任务面板：所有并发 Session 一行一个，按稳定顺序滚动展示。"""
    cols = max(1, int(cols))
    height = max(0, int(height))
    if height <= 0:
        return []

    mark_w, id_w, state_w, tok_w, last_w = _column_widths(cols)
    header = (" " + U.pad(t("monitor.col.session"), id_w + mark_w)
              + "  " + U.pad(t("monitor.col.state"), state_w)
              + "  " + U.pad(t("monitor.col.tokens"), tok_w, "right")
              + "  " + U.pad(t("monitor.col.last"), last_w))
    lines = [_fill_bg(" " + _p(header, "hud.key"), "surface", cols)]

    rows = max(0, height - 1)
    _start, visible_ids = _panel_window(state, rows)
    if not visible_ids and rows:
        lines.append(_fill_bg(" " + _p(t("monitor.tasks.empty"), "text.faint"),
                              "surface", cols))

    focus = _focus_session(state)
    for sid in visible_ids:
        sess = state.sessions.get(sid) or SessionView(session_id=sid)
        focused = focus is not None and focus.session_id == sid
        marker = U.glyph("code_badge") if focused else ""
        # [2026-11-10 R136.99] 焦点只叠背景：会话 ID 的前景角色 / 粗细与
        # 未聚焦行逐字符一致（此前是 text -> text.strong + bold，属违例）。
        sid_txt = _p(U.pad(U.trunc(sid, id_w), id_w), "text")
        if focused:
            sid_txt = _focus(sid_txt)
        row = (" " + _p(U.pad(marker, mark_w), "accent", bold=True)
               + sid_txt
               + "  " + _p(U.pad(_state_label(sess.state), state_w),
                           _state_role(sess.state))
               + "  " + _p(U.pad("{:,}".format(int(sess.tokens)), tok_w, "right"),
                           "text.dim")
               + "  " + _p(U.pad(_kind_label(sess.last_kind) if sess.last_kind
                                 else "", last_w), "text.faint"))
        lines.append(_fill_bg(row, "surface", cols))

    while len(lines) < height:
        lines.append(_fill_bg("", "surface", cols))
    return lines[:height]


def _panel_title(state, cols):
    """任务面板标题行：标题 + 计数（左），滚动位置（右）。"""
    total = len(state.order)
    start = _panel_start(state, total)
    left = (" " + _p(U.glyph("heading"), "accent") + " "
            + _p(t("monitor.tasks.title"), "heading2", bold=True)
            + "  " + _p("{}".format(total), "text.dim"))
    right = _p(t("monitor.tasks.scroll", pos=start + 1 if total else 0,
                 total=total), "text.faint") + " "
    return _fill_bg(_lr(left, right, cols), "surface", cols)


def render_hint(state, cols):
    """底部操作提示行。

    ``state.approval_keys`` 为真时（TUI 内 `/superagent` 挂载）在左侧追加
    审批键说明；有待审批会话时再追加数量，让「还有几个要处理」一眼可见。
    这行只读状态，不改变任何审批逻辑，`/monitor` 的原有提示不受影响。
    """
    text = t("monitor.hint")
    if getattr(state, "approval_keys", False):
        pending = sum(
            1 for sid in state.order
            if _as_int(getattr(state.sessions.get(sid),
                              "pending_approvals", 0), 0) > 0)
        head = t("monitor.hint.approval")
        if pending:
            head = t("monitor.hint.approval_pending", n=pending) + " · " + head
        text = head + " · " + text
    return _fill_bg(" " + _p(text, "text.faint"),
                    "sunken", max(1, int(cols)))


def render_monitor(state, cols=100, rows=30, now=None):
    """对外入口：三区合成一帧文本。

    与 ``tui_frame.render_frame`` 同口径：内部按 24×8 下限排版，最后裁到
    真实尺寸，保证「行数严格等于 rows、每行显示宽度不超过 cols」。
    """
    real_cols, real_rows = int(cols), int(rows)
    cols = max(24, real_cols)
    rows = max(8, real_rows)
    now = time.time() if now is None else _as_float(now, time.time())

    # 顶栏 + 分隔线 + 面板标题 + 底部状态栏 + 底部提示
    overhead = 5
    max_task = max(1, rows - overhead - 1)
    task_h = min(_panel_height(state, rows), max_task)
    focus_h = max(1, rows - overhead - task_h)

    frame = [render_top_bar(state, cols, now)]
    frame.append(_fill_bg(_p(_sep_text(cols), "hud.line"), "sunken", cols))
    frame.extend(render_focus_view(state, cols, focus_h, now))
    frame.append(_panel_title(state, cols))
    frame.extend(render_task_panel(state, cols, task_h, now))
    frame.append(render_status_bar(state, cols, now))
    frame.append(render_hint(state, cols))

    frame = [_crop_cols(ln, real_cols) for ln in frame]
    pad = _fill_bg("", "canvas", real_cols)
    while len(frame) < real_rows:
        frame.append(pad)
    return frame[:real_rows]

def _is_quit_key(key):
    return _normalize_key(key) in ("q", "esc", "ctrl+c", "ctrl+q")

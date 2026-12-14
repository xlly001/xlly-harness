# -*- coding: utf-8 -*-
"""本模块当前无生产调用方，仅测试覆盖。

[L15 · 多会话监控大屏] 三区布局的纯函数渲染 + 差量重绘 + 节流。

为什么还没接线（2026-11-10 裁决①）
----------------------------------
接线要改 ``cli/tui_loop.py``（或 ``tui_app`` 的主循环），那是别的线持有的文件；
本线的文件清单只有本模块与 ``tests/tui_supervisor_test.py``。在拿到那个文件的
写权限之前，本文件**只被测试调用**，不要在汇报里把它写成「已接入运行界面」。
接线点已经设计好：主循环每收到一条会话事件就 ``request(snapshot)``，每帧渲染前
``poll()``，拿到 ``RedrawPlan`` 后按 ``RowUpdate.row`` 逐行写回，不必整屏重画。

为什么要有这块屏
----------------
几十个会话并发时，逐条输出会互相挤占同一个视口，用户既看不清「谁在等我
审批」，也不知道「总量跑到哪了」。本模块把全局压成固定的三区：

    第 1 行         顶部状态栏：活跃会话数 / 待审批数 / 累计 token / 当前时间
    中间 rows-2 行  焦点视图：只画当前聚焦会话的详细流，**滚动到底跟随**
    最后 1 行       会话带：每个会话一个状态标记，按优先级稳定排序后一行铺开

三条硬约束（与任务的验收一一对应）
----------------------------------
1. **渲染是纯函数**：``render(snapshot, cols, rows)`` 只读快照、不写 stdout，
   返回 ``SupervisorFrame``（行列表 + 光标位置）。每一行都补齐到 ``cols``
   列，因此「行数 == rows、每行宽度 == cols」可以直接断言。
2. **差量重绘**：``SupervisorRedrawer`` 记住上一帧，只对内容变化的行产出
   ``RowUpdate``；整屏重画被禁止，几十个会话才不会刷屏闪烁。
3. **节流合并**：事件密集时多次 ``request()`` 只出一次帧，最小重绘间隔可配；
   测试注入假时钟即可验证合并计数，不需要真的 sleep。

焦点与选中态
------------
``Tab`` / ``Shift-Tab`` 在会话之间循环（``handle_key`` / ``cycle_focus``）。
选中态走 ``tui_roles.focus``：**只叠背景，前景 SGR 一个字节都不改**——这是
项目从 2026-11-07 起定死的红线（用户四次投诉字色被换掉）。

宽度口径
--------
本模块不算宽度：``U.dw`` / ``U.trunc`` / ``U.pad`` 全部委托
``cli/widths.py``（``ui_text`` 再委托一层，额外处理 ANSI 零宽序列）。
CJK、emoji 簇、窄终端截断因此与其余界面完全一致。

所有新增文案走 ``tui.supervisor.*`` 的 i18n key；本文件内不出现中文界面
字面量（注释/文档字符串不算），i18n 注册中心的中文字面量棘轮不会变红。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, replace

from ..i18n import t
from . import tui_roles as R
from . import ui_spec as U
from .tui.monitor_v2 import TERMINAL_STATES

__all__ = [
    "RedrawPlan",
    "RowUpdate",
    "SessionView",
    "SupervisorFrame",
    "SupervisorRedrawer",
    "SupervisorSnapshot",
    "active_count",
    "cycle_focus",
    "focus_index",
    "handle_key",
    "pending_count",
    "render",
    "total_tokens",
]

#: 会话 id 在会话带里的最大显示宽度（避免一个超长 id 吃掉整条带）。
_SID_MAX = 16

#: 状态 -> 字形名（走 ``U.glyph``，ASCII 模式整体降级）。
_STATE_GLYPH = {
    "running": "tool_dot",
    "pending": "tool_dot",
    "waiting_approval": "warn",
    "paused": "bullet",
    "failed": "cross",
    "error": "cross",
    "cancelled": "cross",
    "done": "ok",
    "success": "ok",
    "skipped": "ok",
}

#: 状态 -> 前景角色（只给未选中态用；选中态只叠背景）。
_STATE_ROLE = {
    "running": "info",
    "pending": "text.dim",
    "waiting_approval": "warn",
    "paused": "text.dim",
    "failed": "error",
    "error": "error",
    "cancelled": "error",
    "done": "ok",
    "success": "ok",
    "skipped": "ok",
}

#: 会话带排序优先级：**「要不要人动手」优先于「跑没跑」**，分三档。
#:
#:   0-1  卡住了，不处理就停：waiting_approval（不点审批永远不动）、
#:        failed（已经断了，只能人去看日志/重试）
#:   2-4  活着，且按「人要不要动手」再排：paused（点了才继续）→
#:        pending（排队，到点自己开）→ running（健康，无需关注）
#:   5-9  不需要盯：cancelled / idle / unknown / success / done / skipped
#:
#: [2026-11-10 裁决④] 旧表把 failed 放在 paused 之后、pending 之前，理由是
#: 「按流水线阶段排」。这站不住：failed 是**已经失败**，不会自己前进；paused
#: 是**等人恢复**；pending 是**会自己开始**。按紧迫度，failed 必须紧跟
#: waiting_approval，排在所有「能自走」的状态之前。
#:
#: 同一优先级内按原下标稳定排序（``sorted`` 是稳定排序，键里显式带上下标，
#: 不依赖实现细节），因此同一批会话每帧顺序一致。
_STATE_PRIORITY = {
    "waiting_approval": 0,
    "failed": 1,
    "error": 1,
    "paused": 2,
    "pending": 3,
    "running": 4,
    "cancelled": 5,
    "idle": 6,
    "unknown": 7,
    "success": 8,
    "done": 8,
    "skipped": 9,
}


# ══════════════════════════════════════════════════════
# 数据模型：快照只读，渲染纯函数
# ══════════════════════════════════════════════════════
@dataclass(frozen=True)
class SessionView:
    """一个会话的只读快照（由事件总线/调用方构造，本模块不持有可变状态）。"""

    sid: str = ""
    state: str = "idle"
    tokens: int = 0
    pending: int = 0
    lines: tuple = ()


@dataclass(frozen=True)
class SupervisorSnapshot:
    """整屏的一次状态快照。``now`` 由调用方给，渲染不会去读真实时钟。"""

    sessions: tuple = ()
    focus: int = 0
    now: float = 0.0
    clock_fmt: str = "%H:%M:%S"


@dataclass(frozen=True)
class SupervisorFrame:
    """一帧渲染结果：行列表 + 光标位置（1 基 ``(row, col)``，指向会话带选中项）。"""

    lines: tuple
    cursor: tuple
    width: int
    height: int


@dataclass(frozen=True)
class RowUpdate:
    """差量重绘的一行（``row`` 为 0 基行号，``text`` 是整行新内容）。"""

    row: int
    text: str


@dataclass(frozen=True)
class RedrawPlan:
    """一次重绘计划：``rows`` 为空表示画面无变化，调用方什么都不用写。"""

    rows: tuple = ()
    full: bool = False

    def __bool__(self):
        return bool(self.rows)


# ══════════════════════════════════════════════════════
# 快照归一化 / 计数
# ══════════════════════════════════════════════════════
def _as_int(value, default=0):
    """宽松转 int：快照可能来自外部总线，坏值不能把整帧渲染打断。"""
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _state(session):
    return str(getattr(session, "state", "") or "idle").strip().lower()


def _view(item):
    """把 ``SessionView`` / dict / 任意属性对象统一成 ``SessionView``。"""
    if isinstance(item, SessionView):
        return item
    if isinstance(item, dict):
        sid = item.get("sid") or item.get("session_id") or item.get("id") or ""
        lines = item.get("lines") or item.get("flow") or ()
        return SessionView(
            sid=str(sid), state=str(item.get("state") or "idle"),
            tokens=_as_int(item.get("tokens")), pending=_as_int(item.get("pending")),
            lines=tuple(str(x) for x in lines))
    return SessionView(
        sid=str(getattr(item, "sid", "") or getattr(item, "session_id", "") or ""),
        state=str(getattr(item, "state", "") or "idle"),
        tokens=_as_int(getattr(item, "tokens", 0)),
        pending=_as_int(getattr(item, "pending", 0)),
        lines=tuple(str(x) for x in (getattr(item, "lines", ()) or ())))


def _normalize(snapshot):
    """把任意输入压成 ``SupervisorSnapshot``，并保证会话是 tuple。"""
    if isinstance(snapshot, dict):
        snapshot = SupervisorSnapshot(
            sessions=tuple(snapshot.get("sessions") or ()),
            focus=_as_int(snapshot.get("focus")),
            now=float(snapshot.get("now") or 0.0),
            clock_fmt=str(snapshot.get("clock_fmt") or "%H:%M:%S"))
    if not isinstance(snapshot, SupervisorSnapshot):
        snapshot = SupervisorSnapshot()
    sessions = tuple(_view(s) for s in (snapshot.sessions or ()))
    return replace(snapshot, sessions=sessions)


#: 终态：``monitor_v2.TERMINAL_STATES`` 的公开口径 + success/skipped/cancelled
#: 三个等价终态。多出来的三个只影响状态栏「活跃数」，不影响既有监控语义。
_INACTIVE_STATES = tuple(TERMINAL_STATES) + ("success", "skipped", "cancelled")


def active_count(snapshot):
    """活跃会话数：未进入终态的会话。"""
    snap = _normalize(snapshot)
    return sum(1 for sv in snap.sessions if _state(sv) not in _INACTIVE_STATES)


def pending_count(snapshot):
    """待审批总数：各会话上报的 ``pending`` 之和（负值按 0 处理）。"""
    snap = _normalize(snapshot)
    return sum(max(0, _as_int(sv.pending)) for sv in snap.sessions)


def total_tokens(snapshot):
    """累计 token：各会话 ``tokens`` 之和（负值按 0 处理）。"""
    snap = _normalize(snapshot)
    return sum(max(0, _as_int(sv.tokens)) for sv in snap.sessions)


def focus_index(snapshot):
    """当前聚焦下标；没有会话返回 ``-1``。越界值夹到合法区间。"""
    snap = _normalize(snapshot)
    total = len(snap.sessions)
    if total <= 0:
        return -1
    return max(0, min(_as_int(snap.focus), total - 1))


def cycle_focus(snapshot, delta=1):
    """Tab（``delta=1``）/ Shift-Tab（``delta=-1``）循环切换焦点。"""
    snap = _normalize(snapshot)
    total = len(snap.sessions)
    if total <= 0:
        return snap
    cur = focus_index(snap)
    return replace(snap, focus=(cur + _as_int(delta, 1)) % total)


def handle_key(snapshot, key):
    """处理焦点切换按键，返回 ``(新快照, 是否消费)``。"""
    text = str(key or "")
    if text == "\t":
        return cycle_focus(snapshot, 1), True
    if text in ("\x1b[Z", "shift-tab", "shift_tab", "backtab"):
        return cycle_focus(snapshot, -1), True
    return _normalize(snapshot), False


# ══════════════════════════════════════════════════════
# 渲染原语（宽度全部委托 widths 口径）
# ══════════════════════════════════════════════════════
_CTRL = str.maketrans({"\r": " ", "\n": " ", "\t": " "})


def _clean(text):
    """把事件文本里的换行/制表符压成空格，保证「一行 = 一个物理行」。"""
    return ("" if text is None else str(text)).translate(_CTRL)


def _fit(text, cols):
    """裁到 ``cols`` 并补满；返回字符串的显示宽度恰好等于 ``cols``。"""
    text = _clean(text)
    if U.dw(text) > cols:
        text = U.trunc(text, cols)
    return U.pad(text, cols)


def _lr(left, right, cols):
    """左对齐 + 右对齐，中间补空格；放不下时先裁右边。"""
    lw, rw = U.dw(left), U.dw(right)
    if lw + rw + 1 > cols:
        right = U.trunc(right, max(0, cols - lw - 1))
        rw = U.dw(right)
    return left + " " * max(1, cols - lw - rw) + right


def _clock_text(snapshot):
    """按 ``clock_fmt`` 格式化 ``snapshot.now``；坏值退回占位符，不抛异常。"""
    try:
        return time.strftime(str(snapshot.clock_fmt or "%H:%M:%S"),
                             time.localtime(float(snapshot.now)))
    except (TypeError, ValueError, OverflowError, OSError):
        return "--:--:--"


#: 状态 -> 既有 ``monitor.state.*`` 文案键。只登记已知状态，未知/缺省统一 unknown，
#: 免得对不存在的 key 调用 ``t()`` 触发「缺少 i18n key」告警。
_STATE_KEY = {
    "idle": "monitor.state.idle",
    "pending": "monitor.state.pending",
    "running": "monitor.state.running",
    "waiting_approval": "monitor.state.waiting_approval",
    "paused": "monitor.state.paused",
    "success": "monitor.state.success",
    "done": "monitor.state.done",
    "failed": "monitor.state.failed",
    "skipped": "monitor.state.skipped",
    "cancelled": "monitor.state.cancelled",
    "error": "monitor.state.failed",
    "unknown": "monitor.state.unknown",
}


def _state_label(state):
    """状态人话：复用既有 ``monitor.state.*`` 目录，缺键退回 unknown。"""
    return t(_STATE_KEY.get(state, "monitor.state.unknown"))


def _glyph(state):
    return U.glyph(_STATE_GLYPH.get(state, "bullet"))


def _role(state):
    return _STATE_ROLE.get(state, "text.faint")


def _top_line(snapshot, cols):
    left = "  ".join((
        t("tui.supervisor.top.sessions", n=active_count(snapshot)),
        t("tui.supervisor.top.approvals", n=pending_count(snapshot)),
        t("tui.supervisor.top.tokens", n=total_tokens(snapshot)),
    ))
    right = t("tui.supervisor.top.clock", t=_clock_text(snapshot))
    return U.style(_fit(_lr(left, right, cols), cols), "text.dim")


def _header_line(session, cols):
    if session is None:
        text = t("tui.supervisor.focus.empty")
    else:
        text = t("tui.supervisor.focus.title", name=session.sid,
                 state=_state_label(_state(session)))
    return U.style(_fit(text, cols), "table.header", bold=True)


def _body_lines(session, height, cols):
    """焦点视图正文：底部对齐（跟随最新输出），空行也补满宽度。"""
    if height <= 0:
        return []
    if session is None:
        return [" " * cols for _ in range(height)]
    source = []
    for raw in (session.lines or ()):
        source.extend(_clean(part) for part in str(raw).split("\n"))
    if not source:
        source = [t("tui.supervisor.focus.stream_empty")]
    tail = source[-height:]
    out = [" " * cols for _ in range(height - len(tail))]
    out.extend(_fit(line, cols) for line in tail)
    return out


# ══════════════════════════════════════════════════════
# 会话带：一行铺开，溢出按状态排序后截断 + 省略数
# ══════════════════════════════════════════════════════
def _chip(session):
    sid = U.trunc(_clean(session.sid), _SID_MAX)
    return " %s %s " % (_glyph(_state(session)), sid)


def _more_text(count):
    return t("tui.supervisor.band.more", n=count)


def _band_plan(snapshot, cols):
    """返回 ``(可见条目序列, 溢出省略数)``。

    [2026-11-10 裁决⑤] 顺序**只由会话集合决定，与窗口宽度无关**：先按
    ``_STATE_PRIORITY`` 稳定排序（同档按原下标），再从**尾部**截断。旧实现
    「没溢出走原顺序、溢出才排序」会让同一批会话从 8 个涨到 12 个时整体重排，
    原本第 1 位的会话可能突然消失——用户看到的是标记乱跳。

    现在宽度变窄只会少掉末尾几个，前缀顺序一字不动；因此
    「会话集合不变时标记的相对顺序稳定、截断只删尾部」可以直接断言。
    """
    ordered = sorted(
        enumerate(snapshot.sessions),
        key=lambda pair: (_STATE_PRIORITY.get(_state(pair[1]), 99), pair[0]))
    chips = [(idx, _chip(sv)) for idx, sv in ordered]
    placed, used = [], 0
    for pos, (idx, text) in enumerate(chips):
        remaining = len(chips) - pos - 1
        reserve = U.dw(_more_text(remaining)) if remaining else 0
        if used + U.dw(text) + reserve <= cols:
            placed.append((idx, text))
            used += U.dw(text)
        else:
            break
    return placed, len(chips) - len(placed)


def _band_line(snapshot, cols, focus):
    """渲染会话带，返回 ``(整行文本, 选中项起始列 1 基, 选中项是否可见)``。"""
    placed, dropped = _band_plan(snapshot, cols)
    parts, used, cursor_col, visible = [], 0, 1, False
    for idx, text in placed:
        styled = U.style(text, _role(_state(snapshot.sessions[idx])))
        if idx == focus:
            cursor_col, visible = used + 2, True
            styled = R.focus(styled)
        parts.append(styled)
        used += U.dw(text)
    if dropped:
        parts.append(U.style(_more_text(dropped), "text.faint"))
        used += U.dw(_more_text(dropped))
    line = _fit("".join(parts), cols) if parts else " " * cols
    return line, cursor_col, visible


# ══════════════════════════════════════════════════════
# 纯函数渲染入口
# ══════════════════════════════════════════════════════
def render(snapshot, cols, rows):
    """把状态快照渲染成一帧。

    参数
    ----
    snapshot : SupervisorSnapshot | dict | 兼容对象
    cols, rows : 终端可视区大小（``cols``/``rows`` 至少为 1）

    返回
    ----
    SupervisorFrame
        ``lines`` 恰好 ``rows`` 行，每行显示宽度恰好 ``cols``；
        ``cursor`` 是 1 基 ``(row, col)``，指向会话带里的选中项。选中项
        因溢出被截掉时退化为 ``(rows, 1)``。
    """
    cols = max(1, _as_int(cols, 1))
    rows = max(1, _as_int(rows, 1))
    snap = _normalize(snapshot)
    focus = focus_index(snap)
    session = snap.sessions[focus] if focus >= 0 else None

    lines = [_top_line(snap, cols)]
    cursor_row, cursor_col = rows, 1
    if rows >= 2:
        if rows >= 3:
            lines.append(_header_line(session, cols))
            lines.extend(_body_lines(session, rows - 3, cols))
        band, cursor_col, visible = _band_line(snap, cols, focus)
        lines.append(band)
        cursor_row = rows
        if not visible:
            cursor_col = 1
    lines = list(lines[:rows])
    lines.extend(" " * cols for _ in range(rows - len(lines)))
    return SupervisorFrame(tuple(lines), (cursor_row, cursor_col), cols, rows)


# ══════════════════════════════════════════════════════
# 差量重绘 + 节流
# ══════════════════════════════════════════════════════
class SupervisorRedrawer:
    """持有上一帧的渲染驱动器：只产出变化行，事件密集时合并。

    ``clock`` 可注入（默认 ``time.monotonic``），测试用假时钟即可验证节流，
    不必真的等待。``coalesced`` = 已合并进帧的事件数（不含每帧的第一条）。
    """

    def __init__(self, cols, rows, *, min_interval=0.1, clock=time.monotonic):
        self.cols = max(1, _as_int(cols, 1))
        self.rows = max(1, _as_int(rows, 1))
        self.min_interval = max(0.0, float(min_interval))
        self._clock = clock
        self._prev = ()
        self._pending = None
        self._pending_events = 0
        self._last_emit = None
        self.events = 0
        self.frames = 0
        self.coalesced = 0
        self.last_frame = None

    # ── 输入 ──────────────────────────────────────────
    def request(self, snapshot):
        """提交一次状态变化；实际绘制交给 ``poll()`` 按节流窗口决定。"""
        self.events += 1
        self._pending_events += 1
        self._pending = snapshot
        return self

    def resize(self, cols, rows):
        """尺寸变化：清空基线，下一次必然全量重绘。"""
        self.cols = max(1, _as_int(cols, 1))
        self.rows = max(1, _as_int(rows, 1))
        self._prev = ()
        return self

    # ── 输出 ──────────────────────────────────────────
    def poll(self):
        """到点则产出一帧差量；未到点返回 ``None``（事件继续合并）。"""
        if self._pending is None:
            return None
        now = self._clock()
        if (self._last_emit is not None
                and (now - self._last_emit) < self.min_interval):
            return None
        return self._emit(self._pending, now)

    def force(self, snapshot):
        """不受节流约束地出帧（首帧、焦点切换、尺寸变化用）。"""
        return self._emit(snapshot, self._clock())

    # ── 内部 ──────────────────────────────────────────
    def _emit(self, snapshot, now):
        self.coalesced += max(0, self._pending_events - 1)
        self._pending = None
        self._pending_events = 0
        frame = render(snapshot, self.cols, self.rows)
        plan = self._diff(frame.lines)
        self._prev = frame.lines
        self._last_emit = now
        self.frames += 1
        self.last_frame = frame
        return plan

    def _diff(self, lines):
        if not self._prev:
            return RedrawPlan(tuple(RowUpdate(i, text)
                                    for i, text in enumerate(lines)), full=True)
        updates = tuple(
            RowUpdate(i, text) for i, text in enumerate(lines)
            if i >= len(self._prev) or self._prev[i] != text)
        return RedrawPlan(updates)

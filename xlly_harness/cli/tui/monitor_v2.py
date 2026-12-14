# -*- coding: utf-8 -*-
"""多会话监控大屏 v2：逐会话 UI 状态与焦点保持（R136.73）。

为什么独立成模块
----------------
`cli/tui_monitor.py` 已有 1059 行，项目单元行数预算是 1200；把「逐会话
视角状态 + 纯状态迁移」下沉到既有 ``cli/tui`` 子包，既给渲染器留出增量
空间，也避免状态再次散落进渲染函数的局部变量。

边界
----
本模块**不 import** ``tui_monitor``（单向依赖，避免循环），只依赖标准库；
渲染仍在 ``tui_monitor.render_focus_view`` 内完成，本模块只提供：
  · 每个 Session 的「眼手」状态（滚动/跟随/选中/草稿/弹窗/分页）；
  · 这些状态的读写纯函数（切焦点只换读取对象，绝不重置）；
  · 底部状态栏需要的真实计数。
"""
from __future__ import annotations

from dataclasses import dataclass, field

__all__ = [
    "SessionUiState", "TERMINAL_STATES", "active_count", "clear_draft",
    "clear_popup", "clear_selection", "draft_backspace", "draft_insert",
    "edit_key", "focus_window", "scroll_focus", "select_event",
    "session_ui", "set_draft", "set_draft_cursor", "set_follow",
    "set_pagination", "set_popup", "status_counts", "toggle_follow",
    "toggle_select_at",
]

#: 视为「终态」的会话状态（顶部活跃数不计入；``error`` 是旧事件的兼容别名）
TERMINAL_STATES = ("done", "failed", "error")


def _as_int(value, default=0):
    """宽松转 int：坏值不抛异常（事件来自外部总线，必须容错）。"""
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _as_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _state_value(value):
    """SessionState / TaskState / 字符串 / 任意枚举 -> 小写状态值。"""
    if value is None:
        return ""
    raw = getattr(value, "value", value)
    return str(raw or "").strip().lower()


@dataclass
class SessionUiState:
    """单个 Session 的「眼手」状态。

    这些字段全部挂在 ``SessionView`` 上而不是渲染函数局部变量里，Tab 切走
    再切回时读取到的仍是同一个对象，因此状态天然不丢。字段语义：

    follow
        True = 跟随最新（窗口永远贴尾部）；False = 停在 ``scroll_anchor_seq``。
    scroll_anchor_seq
        follow=False 时窗口首行的事件 seq。事件被有界队列淘汰时按「找不到
        就贴尾」钳制，不会因为索引漂移把窗口错位到别的行。
    selected_seq / selection
        选中块（事件行）的 seq 与选中态；选中只改背景色，不改前景色。
    draft / cursor / editing
        输入框草稿、光标位置与编辑态；逐会话独立，切焦点不丢字。
    popup
        当前弹窗/询问（dict，原样保存 prompt/options/index 等字段）。
    page / pages
        未完成的分页状态（0 基页码 + 总页数；pages=0 表示无分页）。
    """

    follow: bool = True
    scroll_anchor_seq: int = 0
    selected_seq: int = 0
    selection: bool = False
    draft: str = ""
    cursor: int = 0
    editing: bool = False
    popup: dict = field(default_factory=dict)
    page: int = 0
    pages: int = 0


def _focus_session(state):
    """当前焦点 SessionView；没有会话时返回 None。"""
    if not state.order:
        return None
    idx = max(0, min(int(state.focus or 0), len(state.order) - 1))
    return state.sessions.get(state.order[idx])


def session_ui(state, session_id=None):
    """取得（必要时补建）某个 Session 的 UI 状态；无此会话返回 None。"""
    if session_id is None:
        sess = _focus_session(state)
    else:
        sess = state.sessions.get(str(session_id))
    if sess is None:
        return None
    ui = getattr(sess, "ui", None)
    if not isinstance(ui, SessionUiState):
        ui = SessionUiState()
        sess.ui = ui
    return ui


def focus_window(sess, body_rows):
    """返回 ``(起始索引, 可视事件, 事件总数)``。

    follow=True（或没有锚点）时贴尾；follow=False 时从锚点 seq 开始，
    锚点已滚出有界队列则钳到当前最早可见行，保证窗口始终是合法切片。
    """
    events = list(getattr(sess, "events", []) or [])
    total = len(events)
    if body_rows is None:
        body_rows = total
    else:
        body_rows = max(0, _as_int(body_rows, 0))
    if body_rows <= 0 or total == 0:
        return 0, [], total

    max_start = max(0, total - body_rows)
    ui = getattr(sess, "ui", None)
    if not isinstance(ui, SessionUiState) or ui.follow or not ui.scroll_anchor_seq:
        return max_start, events[max_start:], total

    start = None
    for idx, line in enumerate(events):
        if _as_int(getattr(line, "seq", 0), 0) >= int(ui.scroll_anchor_seq):
            start = idx
            break
    if start is None:
        start = max_start
    start = max(0, min(start, max_start))
    return start, events[start:start + body_rows], total


def scroll_focus(state, delta, body_rows=None, session_id=None):
    """滚动焦点视图；滚到尾部自动恢复 follow（跟随最新）。"""
    sess = (_focus_session(state) if session_id is None
            else state.sessions.get(str(session_id)))
    if sess is None:
        return False
    events = list(getattr(sess, "events", []) or [])
    total = len(events)
    if not total:
        return False
    visible = total if body_rows is None else max(0, _as_int(body_rows, 0))
    if visible <= 0:
        return False
    max_start = max(0, total - visible)
    start, _events, _total = focus_window(sess, visible)
    new_start = max(0, min(max_start, start + _as_int(delta, 0)))
    ui = session_ui(state, sess.session_id)
    if new_start >= max_start:
        ui.follow = True
        ui.scroll_anchor_seq = 0
    else:
        ui.follow = False
        ui.scroll_anchor_seq = _as_int(events[new_start].seq, 0)
    return True


def set_follow(state, follow, session_id=None, body_rows=None):
    """显式开关「跟随最新」；关闭时把锚点钉在当前窗口首行。"""
    ui = session_ui(state, session_id)
    if ui is None:
        return False
    ui.follow = bool(follow)
    if ui.follow:
        ui.scroll_anchor_seq = 0
        return True
    sess = (_focus_session(state) if session_id is None
            else state.sessions.get(str(session_id)))
    events = list(getattr(sess, "events", []) or [])
    if not events:
        ui.scroll_anchor_seq = 0
        return True
    start, visible, _total = focus_window(sess, body_rows)
    if visible:
        ui.scroll_anchor_seq = _as_int(visible[0].seq, 0)
    else:
        ui.scroll_anchor_seq = _as_int(events[-1].seq, 0)
    return True


def toggle_follow(state, session_id=None, body_rows=None):
    """切换「跟随最新」，返回切换后的状态。"""
    ui = session_ui(state, session_id)
    if ui is None:
        return False
    set_follow(state, not ui.follow, session_id=session_id, body_rows=body_rows)
    return True


def select_event(state, seq, session_id=None):
    """选中指定 seq 的事件块（选中态只影响背景色）。"""
    ui = session_ui(state, session_id)
    if ui is None or not _as_int(seq, 0):
        return False
    ui.selected_seq = _as_int(seq, 0)
    ui.selection = True
    return True


def toggle_select_at(state, session_id=None, body_rows=None):
    """选中当前窗口最后一行；再次触发选中同一行则取消。"""
    ui = session_ui(state, session_id)
    if ui is None:
        return False
    sess = (_focus_session(state) if session_id is None
            else state.sessions.get(str(session_id)))
    events = list(getattr(sess, "events", []) or [])
    if not events:
        return False
    if body_rows is None:
        target = events[-1]
    else:
        _start, visible, _total = focus_window(sess, body_rows)
        target = visible[-1] if visible else events[-1]
    target_seq = _as_int(getattr(target, "seq", 0), 0)
    if ui.selection and ui.selected_seq == target_seq:
        return clear_selection(state, session_id)
    return select_event(state, target_seq, session_id)


def clear_selection(state, session_id=None):
    ui = session_ui(state, session_id)
    if ui is None:
        return False
    ui.selection = False
    ui.selected_seq = 0
    return True


def set_draft(state, text, cursor=None, session_id=None):
    """写入草稿并钳制光标；cursor=None 表示移到末尾。"""
    ui = session_ui(state, session_id)
    if ui is None:
        return False
    ui.draft = str(text or "")
    if cursor is None:
        cursor = len(ui.draft)
    ui.cursor = max(0, min(len(ui.draft), _as_int(cursor, 0)))
    return True


def set_draft_cursor(state, cursor, session_id=None):
    ui = session_ui(state, session_id)
    if ui is None:
        return False
    ui.cursor = max(0, min(len(ui.draft), _as_int(cursor, 0)))
    return True


def clear_draft(state, session_id=None):
    ui = session_ui(state, session_id)
    if ui is None:
        return False
    ui.draft = ""
    ui.cursor = 0
    return True


def draft_insert(state, text, session_id=None):
    """在光标处插入文本；返回插入后的光标位置。"""
    ui = session_ui(state, session_id)
    if ui is None:
        return -1
    chunk = str(text or "")
    pos = ui.cursor
    ui.draft = ui.draft[:pos] + chunk + ui.draft[pos:]
    ui.cursor = pos + len(chunk)
    return ui.cursor


def draft_backspace(state, session_id=None):
    """删除光标前一个字符；返回删除后的光标位置。"""
    ui = session_ui(state, session_id)
    if ui is None:
        return -1
    pos = ui.cursor
    if pos > 0:
        ui.draft = ui.draft[:pos - 1] + ui.draft[pos:]
        ui.cursor = pos - 1
    return ui.cursor


def set_popup(state, popup, session_id=None):
    """保存当前弹窗/询问（原样 dict，渲染时才决定展示哪些字段）。"""
    ui = session_ui(state, session_id)
    if ui is None:
        return False
    ui.popup = dict(popup) if isinstance(popup, dict) else {"text": str(popup or "")}
    return True


def clear_popup(state, session_id=None):
    ui = session_ui(state, session_id)
    if ui is None:
        return False
    ui.popup = {}
    return True


def set_pagination(state, page, pages, session_id=None):
    """记录未完成的分页；页码钳制在 ``[0, pages-1]``。"""
    ui = session_ui(state, session_id)
    if ui is None:
        return False
    ui.pages = max(0, _as_int(pages, 0))
    upper = max(0, ui.pages - 1)
    ui.page = max(0, min(upper, _as_int(page, 0)))
    return True


def edit_key(ui, key):
    """编辑态按键：只改草稿/光标；返回 True 表示已消费。

    编辑态吞掉所有未识别键（避免 j/k 同时滚动底部面板）；``esc``/``enter``
    只退出编辑态，不删除草稿 —— 草稿属于会话，切焦点不丢。
    """
    if not isinstance(ui, SessionUiState):
        return False
    key = str(key or "")
    text = str(ui.draft or "")
    pos = max(0, min(len(text), _as_int(ui.cursor, 0)))
    if key in ("esc", "enter", "return"):
        ui.editing = False
        return True
    if key in ("backspace", "\b", "\x7f"):
        if pos > 0:
            ui.draft = text[:pos - 1] + text[pos:]
            ui.cursor = pos - 1
        return True
    if key == "delete":
        if pos < len(text):
            ui.draft = text[:pos] + text[pos + 1:]
        return True
    if key in ("left", "arrow_left"):
        ui.cursor = max(0, pos - 1)
        return True
    if key in ("right", "arrow_right"):
        ui.cursor = min(len(text), pos + 1)
        return True
    if key == "home":
        ui.cursor = 0
        return True
    if key == "end":
        ui.cursor = len(text)
        return True
    ch = ""
    if len(key) == 1 and key.isprintable():
        ch = key
    elif key.startswith("shift+") and len(key) == 7 and key[-1].isalpha():
        ch = key[-1].upper()
    if ch:
        ui.draft = text[:pos] + ch + text[pos:]
        ui.cursor = pos + 1
    return True


def active_count(state):
    """活跃 Session 数：未进入 DONE / FAILED / ERROR 的会话。"""
    return sum(1 for sid in state.order
               if _state_value(getattr(state.sessions.get(sid), "state", ""))
               not in TERMINAL_STATES)


def status_counts(state):
    """底部状态栏的真实计数：会话总数 / 待审批会话数 / 错误会话数 / 焦点。"""
    pending = 0
    errors = 0
    for sid in state.order:
        sess = state.sessions.get(sid)
        if _as_int(getattr(sess, "pending_approvals", 0), 0) > 0:
            pending += 1
        if _state_value(getattr(sess, "state", "")) in ("failed", "error"):
            errors += 1
    focus = _focus_session(state)
    return {
        "sessions": len(state.order),
        "pending": pending,
        "errors": errors,
        "focus": str(getattr(focus, "session_id", "") or ""),
    }

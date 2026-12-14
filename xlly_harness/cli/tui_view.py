# -*- coding: utf-8 -*-
"""TUI 视口交互：滚动、滚轮、侧栏滚动与点击。

[2026-10-22 · 路线图 0.35「TUI 拆模块」第六刀]
从 `tui_loop.py` 迁出（先搬后改：行为零变更）。

包含：
  · `_panel_height` / `_conv_view`：可视区高度与当前视口
  · `_scroll` / `_scroll_delta` / `_scroll_lines` / `_wheel`：正文滚动
  · `_scroll_sidebar` / `_sidebar_open_index` / `_sidebar_click`：侧栏滚动与点击

依赖约定：方法跑在 `tui_loop.App` 上，`st / dirty / _toast` 等由 App
与其它 mixin 提供；本模块不反向 import tui_loop。
"""
from __future__ import annotations

import time

from . import tui_app as V
from .tui_i18n import t


class ViewMixin:
    """视口与侧栏交互（滚动/滚轮/侧栏条目点击）。"""

    def _panel_height(self):
        try:
            cols, _rows = self._size()
            bc = V.body_cols(self.st, cols)
            w = V.content_width(bc)
            ask, plan, ex = V._panel_rows(self.st, w)
            return ask + plan + ex
        except Exception:                                    # noqa: BLE001
            return 0

    def _conv_view(self):
        """当前视口几何：返回 (对话总行数, 可显示行数)。"""
        st = self.st
        cols, rows = self._size()
        body_cols = V.body_cols(st, cols)
        w = V.content_width(body_cols)
        total = V.conversation_total(st, w)
        comp = V.composer_layout(st, body_cols)
        # [2026-10-31 多排按钮] 窄屏按钮折行会多占行，预算读 composer_block_h。
        conv_h = max(1, rows - V.composer_block_h(st, comp)
                     - self._panel_height() - 1)
        return total, conv_h

    def _scroll(self, direction):
        """PgUp/PgDn：按页移动视口；滚到底自动恢复跟随。"""
        st = self.st
        total, conv_h = self._conv_view()
        max_top = max(0, total - conv_h)
        page = max(1, conv_h - 2)
        if direction > 0:                       # 向上（看更早）
            if st.follow:
                st.view_top = max_top
                st.follow = False
            st.view_top = max(0, st.view_top - page)
        else:                                   # 向下（看更新）
            cur = st.view_top if not st.follow else max_top
            cur = min(max_top, cur + page)
            st.view_top = cur
            if cur >= max_top:
                st.follow = True
        self.dirty = True

    def _scroll_delta(self, delta):
        """滚轮：按行滚动，到底自动恢复跟随（opencode scroll speed=3）。"""
        st = self.st
        if not st.msgs:
            return
        total, conv_h = self._conv_view()
        max_top = max(0, total - conv_h)
        cur = max_top if st.follow else min(int(st.view_top or 0), max_top)
        top = max(0, min(max_top, cur + int(delta)))
        st.view_top = top
        st.follow = top >= max_top
        self.dirty = True

    def _scroll_lines(self, delta):
        """Shift+↑/↓ 按行、Alt+↑/↓ 半页（复用滚轮的落位规则）。"""
        self._scroll_delta(delta)

    def _wheel(self, kind, mx, my):
        """滚轮：落在右侧栏上方滚侧栏，否则滚对话（都带连续加速）。"""
        st = self.st
        # [2026-10-24 用户反馈] 弹窗打开时滚轮 = 翻弹窗自己的列表，
        # 不再滚背后对话（以前命令面板滚不动）。
        if getattr(st, "dialog", None):
            try:
                self._dialog_wheel(-1 if kind == "wheel_up" else 1)
            except Exception:                            # noqa: BLE001
                pass
            return
        if getattr(st, "popup", None):
            fn = getattr(self, "_popup_key", None)
            if callable(fn):
                try:
                    fn("wheel_up" if kind == "wheel_up" else "wheel_down")
                except Exception:                        # noqa: BLE001
                    pass
            return
        try:
            cols, _ = self._size()
        except Exception:                                # noqa: BLE001
            cols = 80
        over_side = (V._use_side(st, cols)
                     and mx is not None
                     and int(mx) >= V.body_cols(st, cols) + 4)
        # 滚动加速：连续滚同一方向时 3→6→9 行/格（opencode scroll_acceleration）
        now = time.time()
        if now - float(getattr(self, "_wheel_at", 0.0)) < 0.18:
            self._wheel_streak = min(3, int(getattr(self, "_wheel_streak", 1)) + 1)
        else:
            self._wheel_streak = 1
        self._wheel_at = now
        _speed = max(1, int(getattr(st, "scroll_speed", 3) or 3))
        _streak = int(self._wheel_streak) if getattr(st, "scroll_accel", True) else 1
        step = _speed * _streak
        if over_side:
            self._scroll_sidebar(-step if kind == "wheel_up" else step)
            return
        self._scroll_delta(-step if kind == "wheel_up" else step)

    def _scroll_sidebar(self, delta):
        """右侧栏滚动：内容溢出时才移动 sidebar_top，否则不动。"""
        st = self.st
        try:
            cols, rows = self._size()
        except Exception:                                # noqa: BLE001
            cols, rows = 80, 24
        if not V._use_side(st, cols):
            return
        width = V._sidebar_width(cols)
        max_top = V.sidebar_max_top(st, width, rows - 1)
        if max_top <= 0:
            st.sidebar_top = 0
            self.dirty = True
            return
        cur = max(0, min(int(st.sidebar_top or 0), max_top))
        st.sidebar_top = max(0, min(max_top, cur + int(delta)))
        self.dirty = True

    def _sidebar_selectable(self):
        """侧栏正文里可点条目的行下标（与鼠标命中同源：sidebar_meta）。"""
        try:
            cols, _rows = self._size()
            meta = V.sidebar_meta(self.st, V._sidebar_width(cols))
        except Exception:                                # noqa: BLE001
            return []
        return [i for i, hit in enumerate(meta) if hit]

    def _sidebar_focus_enter(self):
        """leader f：把键盘焦点移入侧栏（审计 A-01 / A-10）。

        侧栏关着时复用 `_toggle_sidebar` 的展开/拒绝逻辑，不另写一套开关；
        选中态只记 `st.sidebar_focus`，移动/展开详情都从这里派生。
        """
        st = self.st
        if not st.sidebar:
            self._toggle_sidebar()
            if not st.sidebar:
                return
        rows = self._sidebar_selectable()
        if not rows:
            st.sidebar_focus = -1
            self._notice(t("sidebar.focus.empty"))
            self.dirty = True
            return
        cur = getattr(st, "sidebar_focus", -1)
        try:
            cur = int(cur)
        except (TypeError, ValueError):
            cur = -1
        if cur not in rows:
            cur = rows[0]
        st.sidebar_focus = cur
        self._sidebar_reveal(cur)
        self._notice(t("sidebar.focus.on"))
        self.dirty = True

    def _sidebar_focus_exit(self, notice=True):
        """退出侧栏焦点；文字输入前的静默退出不弹提示。"""
        self.st.sidebar_focus = -1
        if notice:
            self._notice(t("sidebar.focus.off"))
        self.dirty = True

    def _sidebar_focus_move(self, key):
        """焦点在侧栏时移动选中条目，并让视口跟随（键盘版滚轮）。"""
        rows = self._sidebar_selectable()
        if not rows:
            self._sidebar_focus_exit()
            return
        cur = getattr(self.st, "sidebar_focus", -1)
        try:
            pos = rows.index(int(cur))
        except (TypeError, ValueError):
            pos = 0
        try:
            _cols, screen_rows = self._size()
        except Exception:                                # noqa: BLE001
            screen_rows = 24
        page = max(1, int(screen_rows) - 4)
        if key == "up":
            pos -= 1
        elif key == "down":
            pos += 1
        elif key == "pgup":
            pos -= page
        elif key == "pgdn":
            pos += page
        elif key == "home":
            pos = 0
        elif key == "end":
            pos = len(rows) - 1
        pos = max(0, min(len(rows) - 1, pos))
        self.st.sidebar_focus = rows[pos]
        self._sidebar_reveal(rows[pos])
        self.dirty = True

    def _sidebar_focus_open(self):
        """Enter：打开当前选中条目的详情（复用鼠标点击的动作函数）。"""
        cur = getattr(self.st, "sidebar_focus", -1)
        try:
            idx = int(cur)
        except (TypeError, ValueError):
            return
        if idx < 0:
            return
        self._sidebar_open_index(idx)

    def _sidebar_reveal(self, idx):
        """把 sidebar_top 调到能看见 idx 的位置（与 sidebar_lines 同一几何）。"""
        st = self.st
        try:
            cols, rows = self._size()
        except Exception:                                # noqa: BLE001
            return
        if not V._use_side(st, cols):
            return
        width = V._sidebar_width(cols)
        max_top = V.sidebar_max_top(st, width, rows - 1)
        avail = max(1, (rows - 1) - 3)
        try:
            top = int(st.sidebar_top or 0)
        except (TypeError, ValueError):
            top = 0
        top = max(0, min(top, max_top))
        if idx < top:
            top = idx
        elif idx >= top + avail:
            top = idx - avail + 1
        st.sidebar_top = max(0, min(max_top, top))

    def _sidebar_open_index(self, idx):
        st = self.st
        try:
            cols, _rows = self._size()
            meta = V.sidebar_meta(st, V._sidebar_width(cols))
        except Exception:                                # noqa: BLE001
            return
        if not (0 <= int(idx) < len(meta)):
            return
        hit = meta[int(idx)]
        if not hit:
            return
        kind, obj = hit
        text = self._sidebar_detail_text(str(kind), obj)
        if not text:
            return
        label = {"plan": "计划", "task": "任务", "queue": "队列",
                 "activity": "活动", "dsh": "DSH 官方会话"}.get(str(kind), str(kind))
        self._open_text_view("%s · 详情" % label, text,
                             copy_label="复制详情")

    @staticmethod
    def _sidebar_detail_text(kind, obj):
        """把侧栏条目的完整对象整理成可读详情（状态/ID/时间/结果）。"""
        if not isinstance(obj, dict):
            return str(obj or "").strip()
        status_map = {"pending": "等待中", "running": "执行中",
                      "done": "已完成", "failed": "失败",
                      "error": "失败", "cancel": "已取消"}
        rows = []
        if kind == "dsh":
            sid = str(obj.get("id") or "")
            rows.append("会话：%s" % (obj.get("title") or "未命名"))
            rows.append("轮数：%s" % obj.get("turns", 0))
            rows.append("ID：%s" % sid)
            try:
                from . import dsh_cmds as _dc
                _cache = _dc._load_cache(_dc._home(), sid)
                _outline = _dc._row_val(_cache, "turnOutline") or {}
                _items = (_outline.get("turns")
                          if isinstance(_outline, dict) else []) or []
                for _it in _items[:30]:
                    rows.append("")
                    rows.append("你：%s" % str(_it.get("prompt") or "")
                                .split("\n")[0][:120])
                    _resp = str(_it.get("response") or "").strip()
                    if _resp:
                        rows.append("▍%s" % _resp[:300].replace("\n", " "))
                if not _items:
                    rows.append("")
                    rows.append("（该会话还没有可预览的轮次）")
                elif len(_items) > 30:
                    rows.append("")
                    rows.append("…… 还有 %s 轮（/dsh preview 编号 --from 31 看更多；"
                                "↑↓/PgUp/PgDn 滚动）" % (len(_items) - 30))
            except Exception:                            # noqa: BLE001
                rows.append("")
                rows.append("（预览失败：读取投影缓存异常）")
        elif kind == "queue":
            task = str(obj.get("task") or obj.get("text") or "").strip()
            rows.append("任务：%s" % task if task else "任务：—")
            rows.append("状态：%s" % status_map.get(
                str(obj.get("status") or ""), str(obj.get("status") or "—")))
            rows.append("优先级：%s" % obj.get("priority", 0))
            rows.append("ID：%s" % (obj.get("id") or "—"))
            for key, name in (("created", "创建"), ("started", "开始"),
                              ("finished", "完成")):
                rows.append("%s：%s" % (name, obj.get(key) or "—"))
            if obj.get("result"):
                rows.append("结果：")
                rows.append(str(obj.get("result")))
        elif kind == "task":
            txt = str(obj.get("text") or obj.get("title")
                      or obj.get("task") or "").strip()
            rows.append("任务：%s" % txt if txt else "任务：—")
            done = bool(obj.get("done") or obj.get("completed"))
            st = obj.get("status") or ("done" if done else "")
            rows.append("状态：%s" % (status_map.get(str(st), str(st))
                                     if st else ("已完成" if done else "未完成")))
            if obj.get("id"):
                rows.append("ID：%s" % obj.get("id"))
            if obj.get("created"):
                rows.append("创建：%s" % obj.get("created"))
        elif kind == "plan":
            goal = str(obj.get("goal") or obj.get("plan") or "").strip()
            rows.append("目标：%s" % (goal or "—"))
            if obj.get("steps"):
                rows.append("步骤数：%s" % obj.get("steps"))
            if obj.get("status"):
                rows.append("状态：%s" % obj.get("status"))
            steps = obj.get("step_list") or obj.get("items") or []
            for i, step in enumerate(steps, 1):
                if isinstance(step, dict):
                    rows.append("%d. %s" % (i, step.get("text")
                                             or step.get("title") or step))
                else:
                    rows.append("%d. %s" % (i, step))
        return "\n".join(rows).strip()

    def _sidebar_click(self, y):
        """点击右侧栏：命中计划/任务/队列/活动条目时弹出全文详情。"""
        try:
            cols, rows = self._size()
        except Exception:                                # noqa: BLE001
            return
        if not (1 <= int(y) <= int(rows) - 1):
            return
        hit = V.sidebar_hit_map(self.st, cols, rows).at(
            V.body_cols(self.st, cols) + 4, y)
        if hit is not None:
            self._sidebar_open_index(int(hit.action))

    # [2026-10-27 第二十五刀] 视口/显示开关从 `tui_loop` 并入本 mixin：
    # `_jump_top` / `_jump_bottom`（跳到顶/底）与 `_toggle_thinking` /
    # `_toggle_tool`（Ctrl+T / Ctrl+O 展开折叠）本来就只改 `st` 的视口/显示字段，
    # 和滚动同属「看什么、看多少」这一层。
    def _jump_top(self):
        self.st.follow = False
        self.st.view_top = 0
        self.dirty = True

    def _jump_bottom(self):
        self.st.follow = True
        self.dirty = True

    def _toggle_thinking(self):
        st = self.st
        st.show_thinking = not st.show_thinking
        self._config_set_bg("ui.show_thinking", st.show_thinking)
        self._notice("思考块已%s（Ctrl+T）"
                     % ("展开" if st.show_thinking else "收起"))
        self.dirty = True

    def _toggle_tool(self):
        st = self.st
        st.show_tool_detail = not st.show_tool_detail
        self._config_set_bg("ui.show_tool_detail", st.show_tool_detail)
        self._notice("工具详情已%s（Ctrl+O）"
                     % ("展开" if st.show_tool_detail else "收起"))
        self.dirty = True


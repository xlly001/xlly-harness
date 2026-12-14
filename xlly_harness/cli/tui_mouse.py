# -*- coding: utf-8 -*-
"""TUI 鼠标与选区：命中计算、拖选/长按选词、点击分发。

[2026-10-22 · 路线图 0.35「TUI 拆模块」第五刀]
从 `tui_loop.py` 迁出（先搬后改：行为零变更）。

包含：
  · `_conversation_geom` / `_in_conversation_area`：对话区几何与命中判定
  · `_hover_mouse`：悬停高亮（按钮/侧栏/块）
  · `_mouse_down` / `_mouse_drag_to` / `_mouse_up`：拖选与长按选字
  · `_selection_text` / `_word_at` / `_copy_selection`：选区文本
  · `_click`：点击总入口（对话框 → 侧栏 → footer → 计划/提问 → composer → 正文）

依赖约定：方法跑在 `tui_loop.App` 上，其余 `self.*` 由各 mixin 提供；
本模块不反向 import tui_loop。
"""
from __future__ import annotations

import time

from . import tui_app as V
from .tui_hit import conversation_content_span, sidebar_rail_geometry
from .tui_state import SEL_SRC_POINTER
from .tui_i18n import t
from .tui_msgview import (COPY_PILL_KINDS, _conv_bottom, code_pill_rect,
                          conversation_view_map, copy_pill_geometry,
                          strip_copy_prefix)


def half_open_contains(x, y, x0, y0, x1, y1):
    """半开区间命中判定：``[x0, x1) × [y0, y1)``。

    [2026-11-10 用户第三次反馈「鼠标移出终端还是选中状态」] 屏幕网格是
    「宽 × 高」个格子，用闭区间描述就会多算一条边：``x == x1`` 或
    ``y == y1`` 本来没有任何格子，却被判成命中，于是越界松手也被钳成
    「最后一列/最后一行」并完成一次用户没做的拖选。这里把唯一的越界
    判据写成半开区间：右/下边界本身不算命中。

    ``HitRegion.contains`` 保持闭区间语义不变（它的 x1/y1 是**含端点**
    的屏幕列/行，历史命中图全部按这个约定构建），越界判定只走本函数，
    避免一次全局语义翻转把现有所有命中的最后一列改坏。
    """
    try:
        return (int(x0) <= int(x) < int(x1)
                and int(y0) <= int(y) < int(y1))
    except (TypeError, ValueError):
        return False


def grid_contains(cols, rows, x, y):
    """屏幕网格坐标是否有效：``[1, cols+1) × [1, rows+1)``（1-based）。

    终端上报的坐标是 1-based；``x == cols + 1`` / ``y == rows + 1`` 已经
    在窗口外，必须判为无命中，不能再钳进边界当成有效点。
    """
    try:
        return half_open_contains(x, y, 1, 1, int(cols) + 1, int(rows) + 1)
    except (TypeError, ValueError):
        return False


# [2026-11-07 修·鼠标移出窗口后选区永久残留] 拖拽 watchdog 阈值。
# 1003 悬停跟踪常开，真实指针即使慢速拖动也会持续产生 motion 事件；
# 连续这么久没有任何**有效拖拽事件**，说明事件流已断（指针移出窗口，
# release 永远不再上报）。只在「已形成非空选区」时判定，按下未移动不会被误杀。
_DRAG_IDLE_ABORT_S = 3.0

# [2026-11-10 第三次修·release 丢失] 连续多少条「无按键位」的 motion
# 视为松手丢失。解码口径见 `tui/terminal/input.py`：SGR 1003 的
# ``mouse_move`` 表示「有运动、但低两位按键位为 3（没有任何键按下）」
# —— 它本身就是「按钮已抬起」的直接证据。单条容忍（历史上出现过终端
# 丢按键位、路过一条 motion 被误判成松手），连续两条即判定 release 丢失。
_DRAG_ABORT_MOTION_STREAK = 2

# [2026-11-10 · L08「只按不放然后输入流结束」] 按下后一个事件都不再到来
# （指针移出窗口松手、终端挂断、SSH 断流）时，``_press`` 会永久留着。
# 这种情况下画面上没有选区（按下还没移动），用户看不见异常，但状态机停在
# 「正在拖选」的中间态：下一次事件若是 ``mouse_drag``，会从一个早已不成立
# 的锚点继续画；若恰好在别处长按，还会被长按选字分支吃掉。
#
# 阈值刻意比 ``_DRAG_IDLE_ABORT_S`` 长得多：已形成选区时的静默是「事件流
# 断了」的铁证，而按下未移动时的静默可能只是用户「按住想一会儿再拖」。
# 10 秒是「读一段正文再开始拖」与「真的断流」之间的分界，取长不取短。
_PRESS_IDLE_ABORT_S = 10.0

#: 拖选阶段（`drag_phase()` 的返回值）。只有 PHASE_PRESSED / PHASE_DRAGGING
#: 属于「正在拖」，对应「按键仍处于按下状态」。
PHASE_IDLE = "idle"          # 没有按下、没有选区
PHASE_PRESSED = "pressed"    # 已按下、还没移动（可能变成拖选或点击）
PHASE_DRAGGING = "dragging"  # 已按下且已形成选区
PHASE_FINAL = "final"        # 拖选已结束，选区定型（高亮保留，可复制）


class MouseMixin:
    """鼠标与选区（`_click` 是所有鼠标点击的统一入口）。"""

    def _conversation_geom(self):
        st = self.st
        cols, rows = self._size()
        bc = V.body_cols(st, cols)
        w = V.content_width(bc)
        m = V._margin(bc, w)
        total = V.conversation_total(st, w)
        comp = V.composer_layout(st, bc)
        # [2026-10-31 多排按钮] 输入块可能多折出按钮行，行预算读同一份公式。
        conv_h = max(1, rows - V.composer_block_h(st, comp)
                     - self._panel_height() - 1)
        max_top = max(0, total - conv_h)
        top = (max_top if getattr(st, "follow", True)
               else max(0, min(int(st.view_top or 0), max_top)))
        return {"cols": cols, "rows": rows, "bc": bc, "w": w, "m": m,
                "conv_h": conv_h, "top": top}

    def _in_conversation_area(self, x, y):
        try:
            g = self._conversation_geom()
            # [A-06] 横向边界与命中图同源，别再各算一套。
            x0, x1 = conversation_content_span(self.st, g["cols"])
        except Exception:                                    # noqa: BLE001
            return False
        return x0 <= int(x) <= x1 and 1 <= int(y) <= g["conv_h"]

    def _hover_mouse(self, x, y):
        """鼠标悬停：只处理按钮（快捷按钮/meta 按钮/footer 工作区）。"""
        st = self.st
        if self.drag_is_open():
            # [2026-11-10 第三次修·release 丢失] 拖拽期间**不再刷新**
            # `_last_mouse_t`：旧实现把这个时间戳写成「任何鼠标事件」，
            # 指针移回窗口后的 hover 洪水会把它一直喂饱，watchdog 永远
            # 等不到 3 秒静默，拖拽态与边缘高亮就永久残留（用户原话
            # 「鼠标已经离开终端了，但是最边上的还是选中状态」）。
            #
            # 走到这里的 motion 是解码器判定的 ``mouse_move``：有运动、
            # 但按键位为空 —— 这是「按钮已经抬起」的直接证据。release
            # 丢失时只有它能收敛。单条容忍（终端偶发丢按键位），连续
            # ``_DRAG_ABORT_MOTION_STREAK`` 条即判定事件流不可信。
            try:
                cols, rows = self._size()
            except Exception:                            # noqa: BLE001
                cols = rows = None
            if cols is not None and self._drag_grid_changed(cols, rows):
                self.clear_drag_state("resize")
                return
            if cols is not None:
                # [2026-11-10 · L08 鼠标离开] 按下期间的 motion 坐标落到网格
                # 之外，说明指针已经离开终端窗口：这就是丢失的「离开」信号，
                # 立即收尾，不必再等两条 motion 或 3 秒静默。留在「正在拖」
                # 的中间态没有任何意义 —— 后续 drag 事件会从一个已经出窗的
                # 锚点继续画，正是用户报的「最边上还是选中」。
                try:
                    _inside = grid_contains(cols, rows, x, y)
                except (TypeError, ValueError):
                    _inside = True
                if not _inside:
                    self.clear_drag_state("leave-window")
                    return
            self._drag_motion_streak = int(
                getattr(self, "_drag_motion_streak", 0)) + 1
            if self._drag_motion_streak >= _DRAG_ABORT_MOTION_STREAK:
                self.clear_drag_state("release-lost-motion")
            return
        self._last_mouse_t = time.time()
        try:
            cols, rows = self._size()
        except Exception:                                # noqa: BLE001
            return
        x, y = int(x), int(y)
        action = ""
        try:
            if st.dialog:
                _kind = str(st.dialog.get("kind") or "")
                if _kind in ("palette", "commands"):
                    idx = self._palette_click_index(
                        st.dialog, cols, rows, x, y)
                else:
                    idx = V.dialog_click_index(st.dialog, st, cols, rows, x, y)
                new_hover = int(idx) if idx is not None else -1
                if int(st.dialog.get("_hover", -1) or -1) != new_hover:
                    st.dialog["_hover"] = new_hover
                    # [2026-10-21 用户反馈] 鼠标指到哪一行，那一行就是橙色
                    # 「选中」行（不再有灰色 hover 与橙色选中两套语义）。
                    if new_hover >= 0:
                        st.dialog["sel"] = new_hover
                    self.dirty = True
                return
            elif y == rows:
                # [2026-10-31] footer 的工作区按钮（文件夹路径）可点
                x0, x1 = V.footer_workspace_span(st, cols)
                if x0 <= x <= x1:
                    action = "workspace"
                else:
                    # [2026-10-31] 上下文进度条也可点：点开占用明细弹窗
                    cx0, cx1 = V.footer_ctx_span(st, cols)
                    if cx0 and cx0 <= x <= cx1:
                        action = "ctx"
            elif not st.msgs:
                # [2026-10-31 多排按钮] 首页也走命中图：窄屏折行后按钮在状态行
                # **上方**，旧实现只认状态行那一行，按钮 hover 不到也点不中。
                hit = V.composer_hit_map(st, cols, rows).at(x, y)
                if hit is not None and hit.kind in ("quick", "meta"):
                    action = hit.action
            else:
                hit = V.composer_hit_map(st, cols, rows).at(x, y)
                if hit is not None and hit.kind in ("quick", "meta"):
                    action = hit.action
        except Exception:                                # noqa: BLE001
            action = ""
        if action != str(getattr(st, "hover", "") or ""):
            st.hover = action
            self.dirty = True
        # [2026-11-10 P0-1b] 鼠标每动一次，最近交互源就切到指针——哪怕指针
        # 仍停在同一个按钮上（键盘刚把焦点移走时，用户轻微移动鼠标就该夺回
        # 高亮）。渲染期据此裁决，不再靠「hover 非空」猜谁更近。
        # 作用域只到 composer 按钮条：弹窗/侧栏不读这一位，鼠标划过弹窗
        # 也不会污染 composer 的来源标记（`composer_sel_src`）。
        if str(getattr(st, "composer_sel_src", "") or "") != SEL_SRC_POINTER:
            st.composer_sel_src = SEL_SRC_POINTER
            self.dirty = True
        # [2026-11-01] 对话区的可点击项（用户消息 / 思考 / 工具）也要跟着亮，
        # 否则用户根本看不出哪块能点、点哪儿会有反应。
        conv_hv = None
        if not action and not st.dialog and st.msgs:
            try:
                if self._in_conversation_area(x, y):
                    _h = V.conversation_hit_map(st, cols, rows).at(x, y)
                    if _h is not None:
                        _i = int(_h.action)
                        if 0 <= _i < len(st.msgs):
                            _k = str(getattr(st.msgs[_i], "kind", "") or "")
                            # [2026-11-07] 助手/shell 块悬停要露出「复制」胶囊，
                            # 所以它们也进入 hover 跟踪（底色仍只给旧的几类）。
                            if (_k in ("thinking", "tool")
                                    or _k in COPY_PILL_KINDS):
                                conv_hv = (_i, _k)
            except Exception:                        # noqa: BLE001
                conv_hv = None
        if getattr(st, "_conv_hover", None) != conv_hv:
            st._conv_hover = conv_hv
            self.dirty = True

    def _clamp_to_conversation(self, x, y):
        """把坐标钳进对话区：越界事件保留下来并按边界处理，不整条丢弃。"""
        try:
            g = self._conversation_geom()
        except Exception:                                # noqa: BLE001
            return int(x), int(y)
        try:
            cx = max(int(g["m"]) + 1, min(int(x), int(g["m"]) + int(g["w"])))
            cy = max(1, min(int(y), int(g["conv_h"])))
        except (KeyError, TypeError, ValueError):
            return int(x), int(y)
        return cx, cy

    def _drag_grid_changed(self, cols, rows):
        """按下时的终端尺寸是否已变（resize 会让旧选区的行列失效）。"""
        g = getattr(self, "_drag_grid", None)
        if not g:
            return False
        try:
            return (int(g[0]), int(g[1])) != (int(cols), int(rows))
        except (TypeError, ValueError, IndexError):
            return False

    def drag_phase(self):
        """当前鼠标拖选阶段（**纯派生**，不引入第二份状态字段）。

        [2026-11-10 · L08] 拖选状态此前是隐式的：``_press`` 是否为 None 决定
        「按键还按着吗」，``st.selection`` 决定「画不画高亮」。两者组合出四种
        阶段，但没有任何一处把它写成一条可断言的不变量，于是「只按不放后
        事件流断掉」这种中间态没人能测。

        **契约（测试锁死）**：``_press is None`` 时返回值只可能是
        ``PHASE_IDLE`` 或 ``PHASE_FINAL`` —— 也就是「没有按键按下 ⇒ 画面
        不会处于正在拖选的状态」。``PHASE_FINAL`` 不是残留：那是拖选已结束、
        高亮定型（原生应用里松手后高亮本来就会保留，Ctrl+C 还能复制）。
        """
        if getattr(self, "_press", None) is not None:
            return (PHASE_DRAGGING if getattr(self.st, "selection", None)
                    else PHASE_PRESSED)
        if getattr(self.st, "selection", None):
            return PHASE_FINAL
        return PHASE_IDLE

    def drag_is_open(self):
        """按键是否仍处于按下状态（= 拖选尚未收尾）。"""
        return getattr(self, "_press", None) is not None

    def clear_drag_state(self, reason="", keep_selection=False):
        """**公开入口**：清空拖拽态与半截选区，返回本次是否真的清掉了东西。

        [2026-11-10 用户第三次反馈] resize / 失焦 / 新帧无事件 / release
        丢失都应当走这一个入口，不要再各自复制一份"复位字段"的代码。
        ``reason`` 只用于排障标注，不参与判定；``keep_selection=True`` 用于
        「只清拖拽、保留已定型高亮」的正常收尾（原 ``_end_drag(abort=False)``）。

        设计约束：**终端在指针移出窗口后不上报 release**，所以"只等
        release"的实现注定漏；本入口就是那条与 release 无关的复位路径。
        """
        had_press = getattr(self, "_press", None) is not None
        had_sel = getattr(self.st, "selection", None) is not None
        self._press = None
        if had_press:
            # [2026-11-10 · L08 体检] 只有真的按着过才领取「吞下一次 release」
            # 的令牌。此前无条件置位，于是空清（弹窗分支每帧都可能调一次）
            # 也会留下令牌，把用户下一次真实 release 当残留吞掉 —— 表现为
            # 「点了一下没反应」。没有按下就没有需要抹掉的迟到 release。
            self._swallow_release = True
        self._drag_motion_streak = 0
        self._drag_grid = None
        if had_sel and not keep_selection:
            self.st.selection = None
        if had_press or (had_sel and not keep_selection):
            self.dirty = True
        return had_press or had_sel

    def _end_drag(self, abort=False):
        """结束当前拖拽：清掉按下态，按 ``abort`` 决定是否连选区一起清。

        [2026-11-07 修·鼠标移出窗口后选中状态永久残留] 松手若发生在窗口外，
        终端不上报 release，``_press`` 会永远留着：高亮停住，下一次点击还会
        被当成从旧锚点继续拖。这里只清拖拽态、不抹已选文字；同时吞掉这一次
        迟到的 release，避免它被当成一次普通点击。

        ``abort=True`` 用于「事件流断了」的异常收敛（越界 / 失焦 / 按键 /
        watchdog / 连续无键位 motion）：此时并不存在一次完成的拖选，保留
        半截选区就会把最后一行钉成悬空高亮——这正是用户反复报的「最边上
        那块还在选中」。正常 ``mouse_release`` 不走这里，复制流程不受影响。

        [2026-11-10] 实现已收口到公开入口 ``clear_drag_state``；保留本方法
        作为既有调用点（`tui_keys` 等）的兼容壳，**不再自己复制一份复位
        字段**（上一版只口头收口、abort=False 分支仍手写，两份实现已经漂移：
        一份清选区、一份不清）。
        """
        if getattr(self, "_press", None) is None:
            return False
        if abort:
            return self.clear_drag_state("abort")
        self.clear_drag_state("end-keep-selection", keep_selection=True)
        return True

    def _drag_watchdog(self, now=None):
        """长时间无鼠标事件的拖拽视为事件流已断，收敛并清掉悬空高亮。

        两档阈值，对应两种静默：

        * **已形成选区**（``PHASE_DRAGGING``）：静默 3 秒就是铁证 —— 1003
          any-event 模式下指针只要在动就一定有 motion，3 秒没有事件说明
          指针已出窗、release 不再上报。
        * **只按下未移动**（``PHASE_PRESSED``）：静默可能是「按住想一会儿
          再拖」，所以用 ``_PRESS_IDLE_ABORT_S``（10 秒）这一档。不收敛的
          话，事件流一旦结束（终端挂断/SSH 断流/指针出窗后松手），
          ``_press`` 会永久停在「正在拖选」的中间态。

        [2026-11-10 · L08] 第二档是本次补的：旧实现只看 ``st.selection``，
        「只按不放然后输入流结束」这条路径完全不收敛。
        """
        if getattr(self, "_press", None) is None:
            return False
        t = time.time() if now is None else float(now)
        last = float(getattr(self, "_last_mouse_t", 0.0) or 0.0)
        if last <= 0:
            return False
        if self.drag_phase() == PHASE_DRAGGING:
            if t - last < _DRAG_IDLE_ABORT_S:
                return False
            return self._end_drag(abort=True)
        if t - last < _PRESS_IDLE_ABORT_S:
            return False
        # 只按不放：没有选区可清，收尾动作就是复位按下态本身。
        return self.clear_drag_state("press-idle-abort")

    def _mouse_down(self, x, y):
        """按下：对话区先记候选点（可能是短按/长按/拖选），其他区域直接点击。"""
        self._last_mouse_t = time.time()
        if getattr(self, "_press", None) is not None:
            # [2026-11-10 第三次修·release 丢失] 上一次按下没有对应 release
            # 只可能是「指针移出窗口松手」：那是没完成的拖选，旧实现用
            # `_end_drag()`（abort=False）只清 _press 却把半截选区留在画面上，
            # 用户再点任何地方都不消失。这里改为连高亮一起清。
            self.clear_drag_state("new-press")
        self._swallow_release = False
        self._drag_motion_streak = 0
        try:
            cols, rows = self._size()
        except Exception:                                # noqa: BLE001
            cols = rows = None
        if cols is not None and not grid_contains(cols, rows, x, y):
            # 越界坐标判为无命中：半开网格 [1, cols+1)×[1, rows+1) 之外
            # 没有任何格子，既不能开始拖选，也不能被钳进对话区。
            return False
        if self.st.dialog or getattr(self.st, "ask", None):
            return False
        if not self.st.msgs:
            return False          # 首页没有对话可选，按钮/输入框直接响应
        if not self._in_conversation_area(x, y):
            return False
        x, y = self._clamp_to_conversation(x, y)
        self._press = {"x": int(x), "y": int(y), "t": time.time()}
        self._drag_grid = (int(cols), int(rows)) if cols is not None else None
        self.st.selection = None
        self.dirty = True
        return True

    def _mouse_drag_to(self, x, y):
        p = getattr(self, "_press", None)
        if not p:
            return False
        try:
            cols, rows = self._size()
        except Exception:                                # noqa: BLE001
            cols = rows = None
        if cols is not None and not grid_contains(cols, rows, x, y):
            # [2026-11-07] 坐标落到终端网格外说明事件流已不可信（指针很可能
            # 已移出窗口，松手不会再上报）：这一段拖选不算完成，直接收敛
            # 并清掉高亮，避免把最后一行钉成悬空选区。
            # [2026-11-10] 判定改用半开区间 `[1, cols+1)×[1, rows+1)`，
            # `x == cols+1` / `y == rows+1` 不再被误当成最后一格。
            self.clear_drag_state("drag-outside-grid")
            return True
        if cols is not None and self._drag_grid_changed(cols, rows):
            # 拖拽途中 resize：旧锚点已不属于同一套行列，作废而不是继续画。
            self.clear_drag_state("resize")
            return True
        self._last_mouse_t = time.time()
        self._drag_motion_streak = 0
        cx, cy = self._clamp_to_conversation(x, y)
        self.st.selection = {"y0": p["y"], "y1": cy,
                             "x0": p["x"], "x1": cx}
        self.dirty = True
        return True

    def _viewport_lines(self, decorate=True):
        """当前屏幕行 → (显示行, 归属消息)；与渲染/命中图**同一套**行。

        [2026-11-07 修·拖选复制拿不到文字] 旧实现读 `conversation_lines_map`
        （整段对话、且会裁掉首尾空行），再用 `top` 偏移换算屏幕行；但在
        跟随态渲染走的是 `_conv_bottom` 的视口行，两者行号错位一行，
        于是「选中的那行」永远落在边界外，复制结果为空。

        [2026-11-08 ① 复制源不许带覆盖物] `decorate=False` 取的是**内容行**
        （`_msg_lines` 的产物），不含悬停底色与「复制」/「复制代码」胶囊。
        复制与选词一律走这一份；行号与装饰版完全一致，只是没有装饰字符。
        """
        g = self._conversation_geom()
        if getattr(self.st, "follow", True):
            lines, owner, _unc = _conv_bottom(
                self.st, g["w"], g["conv_h"], decorate=decorate)
        else:
            lines, owner = conversation_view_map(
                self.st, g["w"], g["top"], g["conv_h"], decorate=decorate)
        return g, lines, owner

    def _selection_text(self, sel):
        try:
            g, conv, owner = self._viewport_lines(decorate=False)
            y0, y1 = int(sel["y0"]), int(sel["y1"])
            x0, x1 = int(sel["x0"]), int(sel["x1"])
            if y1 < y0 or (y1 == y0 and x1 < x0):
                y0, y1, x0, x1 = y1, y0, x1, x0
            out = []
            for y in range(y0, y1 + 1):
                idx = int(y) - 1
                if not (0 <= idx < len(conv)):
                    continue
                _own = owner[idx] if idx < len(owner) else None
                # 生成中的状态行（不属于任何消息）不是正文，不参与复制
                if _own is None:
                    continue
                try:
                    _kind = str(getattr(self.st.msgs[int(_own)], "kind", "") or "")
                except (AttributeError, IndexError, TypeError, ValueError):
                    _kind = ""
                plain = V.U.plain(conv[idx])
                # [2026-10-21 用户反馈「选字还是一整个画面」] 屏幕列要换算成
                # 正文内容列：正文首列在屏幕第 m+1 列。以前直接拿屏幕 x 当
                # 字符下标，复制结果整体右移，选一小段会像选了一整行。
                _m = int(g["m"])
                a = max(1, x0 - _m) if y == y0 else 1
                b = max(1, x1 - _m) if y == y1 else 10 ** 6
                si, ei = V._col_bounds(plain, a, b)
                seg = plain[si:ei].rstrip()
                # 从行首开始选时才剥前缀；从正文中间开始选的要保留原样。
                if y != y0 or a <= 1:
                    seg = strip_copy_prefix(_kind, seg)
                    if seg is None:
                        continue        # 整行都是装饰（元信息/徽标/时间戳）
                out.append(seg)
            return "\n".join(out).strip("\n")
        except Exception:                                    # noqa: BLE001
            return ""

    def _word_at(self, x, y):
        try:
            # [2026-11-07 同一处行号错位修复] 长按选词也必须读视口行，
            # 不能读整段对话行（跟随态会整体差一行）。
            # [2026-11-08 ①] 同上：选词也要内容行，不能把胶囊标签选进来。
            g, conv, _owner = self._viewport_lines(decorate=False)
            idx = int(y) - 1
            if not (0 <= idx < len(conv)):
                return ""
            plain = V.U.plain(conv[idx])
            i = max(0, min(len(plain) - 1, int(x) - g["m"] - 1))
            if i < 0 or i >= len(plain):
                return ""

            def _wordch(ch):
                return (not ch.isspace()) and ch not in "，。！？；：、（）【】「」…·—"

            a = i
            while a > 0 and _wordch(plain[a - 1]):
                a -= 1
            b = i + 1
            while b < len(plain) and _wordch(plain[b]):
                b += 1
            return plain[a:b].strip()
        except Exception:                                    # noqa: BLE001
            return ""

    def _copy_selection(self, text, clear=True):
        text = str(text or "").strip()
        if clear:
            self.st.selection = None
        if not text:
            self._toast(t("msg.copy_empty"))
            self.dirty = True
            return
        try:
            status = str(self._copy_text_ex(text))
        except Exception as e:                               # noqa: BLE001
            status, err = "failed", str(e)
        else:
            err = ""
        if status == "ok":
            self._toast(t("msg.copied", chars=len(text),
                          lines=text.count("\n") + 1))
        elif status == "sent":
            # [2026-11-08 ③] OSC 52 只写不读：只能说「已发送」，不能说「已复制」。
            self._toast(t("msg.copy_unverified"))
        else:
            # [2026-10-21 用户反馈「只显示复制了、剪贴板里啥都没有」]
            # 以前不检查返回值，失败也弹「已复制」。现在如实报错并给替代路径。
            self._toast(t("msg.copy_failed") + ((": " + err) if err else ""))
        self.dirty = True

    def _mouse_up(self, x, y):
        self._last_mouse_t = time.time()
        p = getattr(self, "_press", None)
        if not p and getattr(self, "_swallow_release", False):
            # 拖拽已由失焦/移动事件定稿，这次迟到的 release 不再当点击。
            self._swallow_release = False
            self.dirty = True
            return True
        if not p:
            # [2026-10-28 修·一次点击被分发两次] 按下（mouse_click）已经
            # 分发过 _click，SGR 终端的抬起（mouse_release）不能再点一遍：
            # 否则同一坐标连点两下，命令面板刚弹出就被判「面板外」关掉。
            prev = getattr(self, "_press_click", None)
            self._press_click = None
            if (prev and abs(int(x) - int(prev[0])) <= 1
                    and abs(int(y) - int(prev[1])) <= 1
                    and time.time() - float(prev[2]) <= 0.8):
                return True
            # [2026-10-27 修·所有按钮点了没弹窗] _mouse_down 只给**对话区**
            # 记 _press（那里才可能要选字/长按）；composer 按钮、侧栏、footer
            # 按下时压根不记，于是抬起这里拿不到 p 就直接 return —— _click
            # 一次都没执行。表现就是：模型/预设/思考/权限/设置/quick 按钮
            # 全部点不动，一个弹窗都出不来。
            # 没有 press 时按"纯点击"处理，交给 _click 分发坐标；只发抬起
            # 事件的终端（没有 mouse_click）靠这条兜底。
            self.st.selection = None
            self._click(int(x), int(y))
            self.dirty = True
            return True
        # [2026-11-07 修·越界松手被丢弃] 只有拖拽路径需要钳位：松手落在
        # 对话区外（甚至终端网格外）时钳进边界继续收尾，不能整条事件丢掉；
        # 非拖拽的纯点击必须保留原始坐标，否则按钮/侧栏会被点到错误位置。
        #
        # [2026-11-10 第三次修·越界松手 = 无命中] 上面这条"钳进边界"正是
        # 用户反复投诉的残留高亮来源：闭区间把 `x == cols+1` 也算成最后一
        # 格，于是指针移出窗口后的松手被补成一次**用户没做的**拖选/复制，
        # 选区钉在最后一行/最后一列上。现在先做半开网格判定：网格之外没有
        # 任何格子 → 清掉拖拽态、不复制、不选中，并吞掉这次迟到 release。
        try:
            cols, rows = self._size()
        except Exception:                                # noqa: BLE001
            cols = rows = None
        if cols is not None:
            if not grid_contains(cols, rows, x, y):
                self.clear_drag_state("release-outside-grid")
                return True
            if self._drag_grid_changed(cols, rows):
                self.clear_drag_state("release-after-resize")
                return True
        x, y = self._clamp_to_conversation(x, y)
        self._press = None
        held = time.time() - float(p.get("t") or 0)
        sel = self.st.selection
        if sel:
            # 钳位后的松手坐标就是这次拖拽的终点；不更新的话越界松手会
            # 停在最后一次拖动事件处，和用户实际松手位置对不上。
            sel["y1"] = int(y)
            sel["x1"] = int(x)
        # 点击抖动容忍：横向 <3 列且纵向 <2 行仍算点击（否则选字会吃掉折叠/展开操作）
        moved = (abs(int(x) - p["x"]) >= 3 or abs(int(y) - p["y"]) >= 2)
        if moved and sel:
            # 复制后保留选区：原生应用里 Ctrl+C 不会把高亮抹掉。
            self._copy_selection(self._selection_text(sel), clear=False)
            return True
        # [2026-10-21 用户反馈] 面板里的条目「点了没反应」：长按选字（≥0.45s）
        # 抢在点击前面，而面板里没有对话文字可选 → _word_at 返回空 →
        # 弹一句"没有选中文字"就把这次点击吞了。鼠标按久一点很常见，
        # 所以在对话框打开时取消长按选字，一律当点击处理。
        if held >= 0.45 and not self.st.dialog:
            # 长按不动：选光标下这个词并复制（手机长按选字的手感）
            self._copy_selection(self._word_at(p["x"], p["y"]))
            return True
        self.st.selection = None
        self._click(p["x"], p["y"])
        return True

    def _click(self, x, y):
        """点击：对话框条目 / composer 右侧文字按钮 / 对话里的块。"""
        st = self.st
        try:
            cols, rows = self._size()
        except Exception:                                # noqa: BLE001
            return
        if st.dialog:
            self._click_dialog(st, cols, rows, x, y)
            return
        if self._click_chrome(st, cols, rows, x, y):
            return
        if getattr(st, "plan_pending", None):
            hit = V.plan_click_hit(st, cols, rows, x, y)
            if hit is not None:
                self._plan_action(hit == "approve")
                return
        if getattr(st, "ask", None):
            # 底部提问按钮可直接点（跳过返回 ""）
            hit = V.ask_click_hit(st, cols, rows, x, y)
            if hit is not None:
                self._answer_ask(hit)
                return
        if self._click_composer(st, cols, rows, x, y):
            return
        self._click_conversation(st, cols, rows, x, y)

    def _click_dialog(self, st, cols, rows, x, y):
        """弹窗内点击：面板外关闭 / Esc 按钮 / 会话 chip / 筛选行 / 条目。"""
        kind = str(st.dialog.get("kind") or "")
        # [2026-10-24 用户要求] 非全屏弹窗：点面板外任意位置直接关闭
        _rect = V.dialog_outer_rect(st.dialog, st, cols, rows)
        if _rect is not None:
            _x, _y = int(x), int(y)
            if not (_rect[0] <= _x <= _rect[2]
                    and _rect[1] <= _y <= _rect[3]):
                self.handle_key("esc")
                return
        # [2026-10-21 用户反馈「搜索框无法选中」] 点筛选行 = 聚焦搜索框。
        hit = V.dialog_hit_map(st.dialog, st, cols, rows).at(x, y)
        if hit is not None and hit.kind == "dialog_esc":
            # 标题栏的「Esc」按钮：直接复用键盘 Esc 的完整路径。
            self.handle_key("esc")
            return
        if hit is not None and hit.kind == "sess_chip":
            # [2026-10-25 修] HitRegion 字段是 action（此前误写 arg）。
            self._run_session_chip(str(hit.action or ""))
            return
        if hit is not None and hit.kind == "dialog_filter":
            st.dialog["_filter_focus"] = True
            self.dirty = True
            return
        if kind in ("palette", "commands"):
            # 内联候选（贴输入框上方）：点击行 = 选中并执行
            idx = self._palette_click_index(st.dialog, cols, rows, x, y)
            if idx is not None:
                st.dialog["sel"] = idx
                self._dialog_select()
            return
        # [2026-10-20] 对话框条目支持鼠标点击（之前只能键盘）
        if kind == "slash" and st.dialog.get("_split"):
            # [2026-10-28] 设置中心分栏：左栏点击切分类、右栏点击选条目。
            sc = V.split_click(st.dialog, st, cols, rows, x, y)
            if sc is None:
                return
            _side, _idx = sc
            if _side == "left":
                self._settings_split_goto(_idx)
                return
            st.dialog["sel"] = _idx
            st.dialog["_split_focus"] = "right"
            self.dirty = True
            self._dialog_select()
            return
        idx = V.dialog_click_index(st.dialog, st, cols, rows, x, y)
        if idx is None:
            return
        kind = str(st.dialog.get("kind") or "")
        st.dialog["sel"] = idx
        if kind in ("help", "config", "status"):
            self.dirty = True
            return
        self._dialog_select()

    def _click_chrome(self, st, cols, rows, x, y) -> bool:
        """分隔带手柄 / 侧栏条目 / footer 工作区按钮（必须先于条目命中）。"""
        if V._use_side(st, cols):
            # [A-04] 分隔带里的 `›` 手柄是「收起侧栏」按钮：此前渲染画了手柄、
            # 点击分支却没接，点它反而落进侧栏条目热区、打开了别的内容。
            # 现在手柄 / 分隔带空白 / 侧栏条目三类点击用同一份几何分开判定。
            _rail = sidebar_rail_geometry(st, cols, rows)
            if int(x) == _rail["handle_x"] and int(y) in _rail["handle_rows"]:
                self._toggle_sidebar()
                return True
            if int(y) < int(rows) and int(x) > V.body_cols(st, cols):
                # 分隔带空白：吞掉点击（不落到条目、也不落到正文）；
                # 只有进入侧栏正文首列之后才查条目热区。
                if int(x) >= _rail["item_x0"]:
                    hit = V.sidebar_hit_map(st, cols, rows).at(x, y)
                    if hit is not None:
                        self._sidebar_open_index(int(hit.action))
                return True
        # [2026-10-31 用户「为什么工作区点不了了」] footer 的文件夹路径就是
        # 工作区按钮：点它打开工作区菜单（切换/新建）。
        if int(y) == int(rows):
            x0, x1 = V.footer_workspace_span(st, cols)
            if x0 <= int(x) <= x1:
                self._open_workspaces()
                return True
            # [2026-10-31] 上下文进度条：点它弹出占用明细弹窗（/context 同款）
            cx0, cx1 = V.footer_ctx_span(st, cols)
            if cx0 and cx0 <= int(x) <= cx1:
                self._open_context()
                return True
        return False

    def _click_composer(self, st, cols, rows, x, y) -> bool:
        """composer 按钮 / footer 工作区 / 状态行按钮（几何与渲染同源）。"""
        # 统一命中图：composer 按钮 / footer 工作区，几何与渲染同源。
        try:
            hm = V.composer_hit_map(st, cols, rows)
            hit = hm.at(x, y)
            if hit is not None:
                if hit.kind == "quick":
                    self._quick_button(hit.action)
                elif hit.kind == "meta":
                    self._meta_action(hit.action)
                return True
        except Exception:                                # noqa: BLE001
            pass
        # [2026-10-26 专家团] composer 状态行按钮的点击判定不再自算坐标：
        # 之前这里用 `m+2+x0`、命中图用 `m+3+x0`、真实绘制是 `m+1+x0`，
        # 三套并存导致"看得见点不中"。统一读 V.composer_geom() 的屏幕列。
        # [2026-10-31 多排] 按钮行 / meta 行都可能折到状态行上方：命中项自带行号。
        try:
            _geo = V.composer_geom(st, cols, rows)
            for action, x0, x1, yy in _geo["quick"]:
                if int(y) == int(yy) and x0 <= int(x) <= x1:
                    self._quick_button(action)
                    return True
            for action, x0, x1, yy in _geo["meta"]:
                if int(y) == int(yy) and x0 <= int(x) <= x1:
                    self._meta_action(action)
                    return True
        except Exception:                            # noqa: BLE001
            pass
        if int(y) == int(rows) - 1 or not st.msgs:
            return True
        return False

    def _copy_pill_at(self, st, x, y, idx=None, hit=None):
        """点到了复制胶囊 → ``("msg", idx, None)`` 或
        ``("block", idx, code)``，否则 None。

        [2026-11-08 ④ 冷点胶囊] 旧实现先读 `st._conv_hover`，没悬停过就直接
        `return None` —— 用户直接点胶囊（还没悬停）什么也不会发生，而命中图
        后面的助手分支又不处理，点击被静默吞掉。
        现在从**对话命中图**直接取这一行归属哪条消息，再按同一份几何算胶囊
        子矩形；`_conv_hover` 只作为取不到命中图时的兜底。
        """
        try:
            cols, rows = self._size()
        except Exception:                                    # noqa: BLE001
            return None
        if idx is None:
            if hit is None:
                try:
                    hit = V.conversation_hit_map(st, cols, rows).at(x, y)
                except Exception:                        # noqa: BLE001
                    hit = None
            if hit is not None:
                try:
                    idx = int(hit.action)
                except (TypeError, ValueError):
                    idx = None
            if idx is None:
                hv = getattr(st, "_conv_hover", None)
                if not hv:
                    return None
                try:
                    idx = int(hv[0])
                except (TypeError, ValueError, IndexError):
                    return None
        g = self._conversation_geom()
        # 这一调用同时会把 `st._code_pills` 按当前视口、以 `idx` 为热消息
        # 重算一遍，后面 `code_pill_rect` 才有坐标可比（冷点也能命中块级）。
        label, pw, row = copy_pill_geometry(st, g["w"], idx, g["top"],
                                            g["conv_h"], hot_idx=idx)
        # [2026-11-07 代码块级复制] 先看块级胶囊（画在 `▸ 语言` 首行），
        # 再看消息级胶囊（末行）；两者行号不同，多块同屏不会串。
        _blk = code_pill_rect(st, g["m"], g["w"], x, y)
        if _blk is not None:
            return ("block", int(_blk[0]), _blk[1])
        if pw <= 0:
            return None
        if int(row) != int(y):
            return None
        x0 = g["m"] + g["w"] - pw + 1
        if not (x0 <= int(x) <= g["m"] + g["w"]):
            return None
        return ("msg", idx, None)

    def _copy_code_block(self, code):
        """复制单个代码块：只取块内完整代码正文，不动整条消息。"""
        text = str(code or "")
        if not text.strip():
            self._toast(t("code.copy_empty"))
            self.dirty = True
            return
        try:
            status = str(self._copy_text_ex(text))
        except Exception:                                # noqa: BLE001
            status = "failed"
        if status == "ok":
            self._toast(t("code.copied", lines=text.count("\n") + 1))
        elif status == "sent":
            self._toast(t("code.copy_unverified"))
        else:
            self._toast(t("code.copy_failed"))
        self.dirty = True

    def _click_conversation(self, st, cols, rows, x, y):
        """对话区点击：复制胶囊 > 用户消息弹菜单 > 思考/工具折叠切换。"""
        # [2026-11-08 ④] 命中图只算一次：胶囊判定与后续块点击共用同一份。
        hit = V.conversation_hit_map(st, cols, rows).at(x, y)
        # [2026-11-07 用户反馈「你给我的我怎么复制啊」] 胶囊优先于块点击，
        # 否则点按钮会被当成点消息（用户块会弹菜单、助手块无反应）。
        _pill = self._copy_pill_at(st, x, y, hit=hit)
        if _pill is not None:
            _kind, _idx, _code = _pill
            if 0 <= _idx < len(st.msgs):
                st._conv_flash = (_idx, time.time())
                if _kind == "block":
                    self._copy_code_block(_code)
                else:
                    self._copy_body_of(st.msgs[_idx])
                return
        if hit is None:
            return
        idx = int(hit.action)
        if not (0 <= idx < len(st.msgs)):
            return
        m = st.msgs[idx]
        # [2026-11-01] 点击反馈：闪一下底色再褪，让用户确认这一下点到了
        st._conv_flash = (idx, time.time())
        self.dirty = True
        if m.kind == "user":
            self._open_message_menu(m)
            self.dirty = True
            return
        if m.kind == "assistant":
            # 复制改为长按拖选文字；短按助手消息不再弹菜单
            return
        if m.kind in ("thinking", "tool"):
            m.expanded = not bool(getattr(m, "expanded", False))
            self.dirty = True


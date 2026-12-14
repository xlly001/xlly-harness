# -*- coding: utf-8 -*-
"""TUI 帧循环簇：尺寸探测、差分帧绘制、侧栏自动展开、终端事件读取与 `run`。

[2026-10-27 · 0.44.2 第十七刀] 从 `cli/tui_loop.py` 整段迁出，行为逐字不变：
  `_size` / `cursor` / `_check_resize` / `_draw_frame` / `_toggle_sidebar` /
  `_auto_sidebar` / `_legacy_key_from_event` / `_clear_terminal` /
  `_set_terminal_mouse` / `_read_terminal_event` / `run`。

这一簇是「帧循环」本身：读尺寸 → 读事件 → 按键分发 → 标脏重绘 → 退出清理。
它只经 `V`（ui_spec 渲染契约）与 `self.*`（其它 mixin 的动作）协作，不持有业务
状态；留在 `tui_loop` 里会让主循环和所有功能簇挤在同一屏，改一处要滚三千行。

依赖说明（为什么顶层只放标准库与 `V`）：
  `tui_loop` 在模块级 `from .tui_render import RenderMixin`，本文件顶层再
  `import tui_loop` 会形成导入环。`build_terminal_session`（终端适配器构建）与
  `tui.terminal.base` 的事件类型原本就在方法体内延迟导入，随方法一起搬、
  保持原位；因此这里只需要 `os` / `time` 与 `V`。
"""
from __future__ import annotations

import os
import time

from . import tui_app as V


class RenderMixin:
    """帧循环：尺寸、绘制、侧栏、终端事件与主循环。"""

    def _size(self):
        """终端尺寸：优先 TerminalSession，回退旧 Terminal。"""
        _sess = getattr(self, "terminal_session", None)
        if _sess is not None:
            try:
                return _sess.size()
            except Exception:                            # noqa: BLE001
                pass
        return self.term.size()

    def cursor(self):
        if self.st.dialog:
            return None
        _c, _r = self._size()
        return V.composer_cursor(self.st, _c, _r)

    def _check_resize(self):
        """终端尺寸变化 → 立即重排。

        [2026-10-21 审计 P0] 主循环原来只在 dirty 时重绘，也没有 SIGWINCH；
        窗口缩放后不输入就停在旧宽度。这里每轮比较 size，变化就清差分缓存
        并标脏。
        """
        try:
            size = self._size()
        except Exception:                                    # noqa: BLE001
            return False
        last = getattr(self, "_last_size", None)
        if size == last:
            return False
        self._last_size = size
        sess = getattr(self, "terminal_session", None)
        try:
            if sess is not None:
                sess.invalidate()
            else:
                self.term._prev = []      # 差分帧缓存作废，否则旧行宽会残留
        except Exception:                                    # noqa: BLE001
            try:
                self.term._prev = []
            except Exception:                                # noqa: BLE001
                pass
        self.dirty = True
        return True

    def _draw_frame(self):
        try:
            _sess = getattr(self, "terminal_session", None)
            if _sess is not None:
                cols, rows = _sess.size()
                _sess.draw(V.render_frame(self.st, cols, rows),
                           cursor=self.cursor())
            else:
                cols, rows = self._size()
                self.term.draw(V.render_frame(self.st, cols, rows),
                               cursor=self.cursor())
            self.dirty = False
            self._draw_failed = False
            return True
        except Exception as e:                               # noqa: BLE001
            # [2026-10-21 审计 P0] 不能静默 return False：渲染炸了用户只看到
            # 界面冻住，日志里一行都没有。记录可观测线索 + footer 提示。
            self._draw_failed = True
            self._draw_errors = int(getattr(self, "_draw_errors", 0)) + 1
            try:
                from ..quiet import note as _qnote
                _qnote(e, "cli/tui_render.py:_draw_frame")
            except Exception:                            # noqa: BLE001
                pass
            if self._draw_errors <= 3:
                self.st.hint = ("界面渲染异常（已记录日志）：%s"
                                % type(e).__name__)
                self.st.hint_until = time.time() + 8.0
            return False

    def _toggle_sidebar(self):
        """开关侧栏；小屏拒绝打开（小屏默认不打开，避免正文被挤没）。"""
        try:
            cols, _rows = self._size()
        except Exception:                                    # noqa: BLE001
            cols = 0
        want = not bool(self.st.sidebar)
        if want:
            # [2026-10-22] 手动打开忽略基准：用户点了就是想要，不能因为
            # 「比上次打开时窄」就拒绝（那正是侧栏消失后点不开的原因）。
            if not V.sidebar_allowed(self.st, cols, ignore_base=True):
                self._notice(V.sidebar_open_reason(self.st, cols))
                return
            # [2026-10-22 用户反馈「全屏了但侧栏没有」] _use_side 还要求
            # sidebar_has_content：侧栏里没有计划/任务/队列时，即使把
            # st.sidebar 置真，界面也不会变，用户点了把手会以为坏了。
            # 这里提前说清楚，别让它变成「点了没反应」。
            if not V.sidebar_has_content(self.st):
                self._notice("侧栏暂时没有内容（计划/任务/队列都空着），"
                             "跑点活就会自动出现")
                return
            V.sidebar_mark_base(self.st, cols)
        self._sidebar_user = True
        self.st.sidebar = want
        self._config_set_bg("ui.sidebar", want)
        if want:
            self.refresh_sidebar()
        self.dirty = True

    def _auto_sidebar(self):
        """超宽屏才自动展开侧栏（用户手动切过后不再自动）。

        [2026-10-20] TUI 主体是对话、侧栏是辅助；抬到 160 列以上才自动开。
        """
        try:
            cols, _rows = self._size()
        except Exception:                                    # noqa: BLE001
            return
        if not V.sidebar_allowed(self.st, cols):
            if self.st.sidebar:
                self.st.sidebar = False
                self.dirty = True
            return
        if getattr(self, "_sidebar_user", False):
            return
        # 大屏自动展开：阈值可配置（ui.sidebar_auto_wide / ui.sidebar_auto_min_cols）
        ui = {}
        try:
            _cfg = self._cfg_get() or {}
            ui = _cfg.get("ui") or {}
        except Exception:                                    # noqa: BLE001
            ui = {}
        if not bool(ui.get("sidebar_auto_wide", True)):
            want = False
        else:
            try:
                _minc = int(ui.get("sidebar_auto_min_cols", V.SIDEBAR_AUTO_MIN_COLS))
            except (TypeError, ValueError):
                _minc = V.SIDEBAR_AUTO_MIN_COLS
            want = (cols >= max(V.SIDEBAR_MIN_COLS, _minc)
                    and V.sidebar_has_content(self.st))
        if want != bool(self.st.sidebar):
            self.st.sidebar = want
            if want:
                self.refresh_sidebar()
                V.sidebar_mark_base(self.st, cols)
            self.dirty = True

    @staticmethod
    def _legacy_key_from_event(ev):
        """TerminalEvent → 旧 handle_key 的键格式（迁移期兼容桥）。"""
        if ev is None:
            return None
        try:
            from .tui.terminal.base import (FocusEvent, KeyEvent, MouseEvent,
                                            PasteEvent, ResizeEvent)
        except Exception:                                    # noqa: BLE001
            return None
        if isinstance(ev, KeyEvent):
            if ev.key == "char":
                return ("char", ev.char) if ev.char else None
            return ev.key
        if isinstance(ev, MouseEvent):
            action = ev.action
            if action in ("wheel_up", "wheel_down"):
                return (action, ev.x, ev.y)
            if action in ("click", "drag", "release", "move"):
                return ("mouse_" + action, ev.x, ev.y)
            return None
        if isinstance(ev, ResizeEvent):
            return "resize"
        if isinstance(ev, PasteEvent):
            return ("paste", ev.text)
        if isinstance(ev, FocusEvent):
            return None
        return None

    def _clear_terminal(self):
        """清屏：优先走 TerminalSession，回退旧 Terminal。"""
        sess = getattr(self, "terminal_session", None)
        if sess is not None:
            try:
                sess.clear()
                return
            except Exception:                            # noqa: BLE001
                pass
        try:
            self.term.clear()
        except Exception:                                # noqa: BLE001
            pass

    def _set_terminal_mouse(self, on):
        """运行时开关鼠标：优先 TerminalSession。"""
        sess = getattr(self, "terminal_session", None)
        if sess is not None:
            try:
                sess.set_mouse("hover" if on else "off")
                return
            except Exception:                            # noqa: BLE001
                pass
        try:
            self.term.set_mouse(bool(on))
        except Exception:                                # noqa: BLE001
            pass

    def _read_terminal_event(self, timeout=0.06):
        """读取终端事件；适配器异常时降级为 None 并记录，不让主循环崩掉。"""
        try:
            _sess = getattr(self, "terminal_session", None)
            if _sess is not None:
                return _sess.read_event(timeout)
            return self.term.read_key(timeout)
        except Exception as e:                                # noqa: BLE001
            self._read_errors = getattr(self, "_read_errors", 0) + 1
            if self._read_errors <= 3:
                try:
                    self._notice("终端读取失败：%s" % e)
                except Exception:                            # noqa: BLE001
                    pass
            return None

    def _leader_window_tick(self, now, activity=False):
        """leader 面板空闲窗口：按键刷新截止，无按键到点自动收起。

        [2026-11-11 修·空壳旋钮] `ui.leader_timeout` 之前没有任何消费方，
        按 Ctrl+X 后 which-key 面板会一直挂着（设置页却承诺「N 秒」）：
        改了设置完全没效果，用户只能自己按 Esc。现在 `_open_leader()` 写
        `st.leader_until` / `st.leader_window`，这里每轮按截止时间收起；
        `activity=True`（本轮有按键）时把截止推后一个完整窗口，边翻边选
        不会被踢。

        只认 `kind == "leader"` 的模态面板：面板若已按 Esc/字母/鼠标关掉，
        顺手清掉残留截止，避免下一次打开前误关别的对话框。
        """
        dlg = getattr(self.st, "dialog", None)
        _leader = bool(dlg) and dlg.get("kind") == "leader"
        _until = float(getattr(self.st, "leader_until", 0.0) or 0.0)
        _secs = float(getattr(self.st, "leader_window", 0.0) or 0.0)
        if not _leader:
            if _until:
                self.st.leader_until = 0.0
                self.st.leader_window = 0.0
            return
        if not _until or _secs <= 0:
            return                              # 没设窗口：保持旧行为，不主动关
        if activity:
            self.st.leader_until = now + _secs
            return
        if now >= _until:
            self.st.dialog = None
            self.st.leader_until = 0.0
            self.st.leader_window = 0.0
            self._toast("leader 面板已收起（%.1f 秒内无按键）" % _secs)
            self.dirty = True

    def run(self):
        # [2026-10-21 终端适配 Phase 1b] App 生命周期开始走 TerminalSession；
        # 输入/绘制仍由旧 Terminal 承担，下一阶段再替换 read_event/size。
        # 按能力开启 bracketed paste（OpenCode 同样由终端 capability 控制）
        try:
            self.term._bracketed_paste = bool(
                self.terminal_caps and self.terminal_caps.bracketed_paste)
        except Exception:                                    # noqa: BLE001
            pass
        self.terminal_session = None
        try:
            from .tui.terminal import build_terminal_session
            self.terminal_session = build_terminal_session(
                term=self.term, env=os.environ, is_tty=True,
                services=self.services)
            self.terminal_session.start()
        except Exception:                                    # noqa: BLE001
            self.terminal_session = None
            self.term.enter()
        # 鼠标能力以终端实际启用结果为准（Windows 无 VT 输入时降级为仅点击
        # 上报，仍可点击；只有能力层显式 mouse=off 才会是完全关闭）
        self.st.mouse = bool(getattr(self.term, "_mouse_on", True))
        if not self.st.mouse:
            self._startup_notice("当前终端未启用鼠标上报：选项请用键盘（↑↓/Enter），"
                                 "或检查终端是否支持鼠标")
        self._load_persistent_history()
        self.st.connecting = (
            self.client is None and not os.environ.get("XLLY_TUI_OFFLINE"))
        if self.client is not None:
            self.st.connected = True
        if os.environ.get("XLLY_TUI_DEMO"):
            # 演示/验证用：灌一段长对话，让滚动与折叠可被真终端检验
            self.st.msgs = V.demo_messages()
            self.st.tokens = {"ctx": "1M", "prompt": 12000,
                              "completion": 300, "cache_pct": 80.0}
            self.st.streaming = False
        self._auto_sidebar()
        self.dirty = True
        self._draw_frame()
        self._start_connect()
        last_status = 0.0
        try:
            while not self.st.quit:
                try:
                    self._check_resize()
                    self.pump()
                    # [2026-11-07 修·鼠标移出窗口后选区永久残留] 事件流可能
                    # 在没有任何后续事件的情况下死掉（指针离开终端，release
                    # 与 motion 都不再来）：每轮循环检查拖拽是否长时间静默。
                    _wd = getattr(self, "_drag_watchdog", None)
                    if _wd is not None:
                        _wd()
                    k = self._legacy_key_from_event(
                        self._read_terminal_event(0.06))
                    if k is not None:
                        if k == "resize":
                            self.dirty = True
                        elif (isinstance(k, tuple) and k
                              and k[0] == "paste"):
                            self._insert_paste(str(k[1]))
                        else:
                            self.handle_key(k)
                    now = time.time()
                    # [2026-11-11 修·leader 空壳设置] which-key 面板的空闲窗口：
                    # 本轮有按键就推后截止，无按键到点收起（见 _leader_window_tick）。
                    self._leader_window_tick(now, activity=k is not None)
                    # [2026-10-21] 工作时底部滑动状态条要动：streaming 期间
                    # 以 ~12fps 标脏重绘（只在工作时，空闲不浪费 CPU）。
                    if (getattr(self.st, "streaming", False)
                            and now - float(getattr(self, "_anim_at", 0.0))
                            >= 0.08):
                        self._anim_at = now
                        self.dirty = True
                    if now - last_status > 5.0:
                        last_status = now
                        # 后台刷新（HTTP 不再占用主线程）
                        self._refresh_periodic()
                        self.dirty = True
                    self._auto_sidebar()
                    if self.st.toast and time.time() > float(
                            self.st.toast_until or 0):
                        self.st.toast = ""
                        self.dirty = True
                    if (self.st.status_chip and time.time()
                            > float(self.st.status_chip_until or 0)):
                        self.st.status_chip = ""
                        self.dirty = True
                    if self.dirty:
                        self._draw_frame()
                except KeyboardInterrupt:
                    # Windows 控制台把 Ctrl+C 变成控制事件（不是 0x03 字节），
                    # Python 主线程抛 KeyboardInterrupt —— 翻译成同一个键语义。
                    self.handle_key("ctrl+c")
        finally:
            _sess = getattr(self, "terminal_session", None)
            if _sess is not None:
                try:
                    _sess.stop()
                except Exception:                            # noqa: BLE001
                    self.term.leave()
            else:
                self.term.leave()

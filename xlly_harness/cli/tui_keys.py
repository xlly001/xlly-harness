# -*- coding: utf-8 -*-
"""TUI 键分发簇：`handle_key` 的整条守卫链。

[2026-10-27 · 0.44.2 第二十二刀] 从 `cli/tui_loop.py` 整段迁出，行为逐字不变：
  `handle_key`（约 395 行）。

为什么单独成模块：它是**唯一**的按键入口，几乎每个功能域都在这里有分支
（弹层/对话框/计划待批/提问/滚动/按钮焦点/历史/快捷键/编辑/字符输入）。
留在 `tui_loop` 里会让「主循环 + 全部键位知识」继续挤在同一个文件；
迁出后 `tui_loop` 只剩模块装配、提交/回合、会话动作与少量 UI 命令分发。

顺序即语义（不能调换）：
  1. `esc` 先尝试关闭最上层模态；
  2. 小弹窗 → 鼠标 → 对话框 → 计划待批 → 提问 → Vim 普通模式；
  3. 滚轮/滚动、按钮焦点、历史；
  4. Ctrl 组合键、Esc 的各种语义、Enter 提交；
  5. 编辑/字符输入（半截 CSI/鼠标残段在这里被挡掉）。

依赖说明：顶层只需 `time`（Ctrl+C 双击判定）、`V`（`QUICK_BUTTONS` 兜底）
与 `clean_text as _clean_typed`（输入卫生；与 `tui_loop` 保持同一别名，
孤儿审计按「谁导入了谁」归属引用）。其余全部经 `self.*` 委派给各 mixin。
"""
from __future__ import annotations

import time

from . import tui_app as V
from . import tui_focus as _focus
from . import tui_hit as _hit
from .tui_state import SEL_SRC_KEYS
from .tui.terminal.sanitize import clean_text as _clean_typed


class KeysMixin:
    """把按键事件分发到各功能域（唯一按键入口）。"""

    def handle_key(self, k):
        """唯一按键入口：按优先级交给各域，任一域消费即返回。

        [2026-10-27 A3] 原 395 行单函数按域拆成 7 个方法。每个方法返回
        True = 「已消费，调用方应返回」；False = 「继续往下分发」。
        顺序即语义，与拆分前逐段一致。
        """
        _mk = k[0] if isinstance(k, tuple) and k else ""
        if _mk not in ("mouse_click", "mouse_drag", "mouse_release",
                       "mouse_move"):
            # [2026-11-07 修·鼠标移出窗口后选中状态永久残留] 松手发生在
            # 窗口外时终端不会上报 release。任何非鼠标事件都说明事件流已
            # 中断：收敛拖拽态并清掉半截选区，避免它把最后一行钉成悬空
            # 高亮。正常松手后 `_press` 已为空，这里不会动已完成的选区。
            _end_drag = getattr(self, "_end_drag", None)
            if _end_drag is not None:
                _end_drag(abort=True)
        if self._key_overlays(k):
            return
        if self._key_panels(k):
            return
        if self._key_sidebar_focus(k):
            return
        if self._key_scroll(k):
            return
        if self._key_buttons(k):
            return
        if self._key_ctrl(k):
            return
        # [R97 模块D 接线] 多会话监控激活时，Tab/Shift+Tab 是「切换焦点会话」，
        # 必须先于输入补全（_key_edit 的 tab 分支）与架构循环（shift+tab）被截获。
        # 用 getattr 探测：没接监控的宿主（历史测试/独立视图）完全没有这个方法，
        # 行为与改动前逐字一致。
        _monitor_key = getattr(self, "_monitor_key", None)
        if _monitor_key is not None and _monitor_key(k):
            return
        if self._key_edit(k):
            return
        self._key_char(k)

    def _key_overlays(self, k):
        """Esc 关模态 → 按钮弹窗 → 鼠标 → 整屏对话框。"""
        st = self.st
        if k in ("focus_out", "focus_in"):
            # [2026-11-07] DEC 1004 焦点事件：不产生可输入字符，只用于
            # 让上层把拖拽态定稿（真正复位在上面的 handle_key 入口）。
            return True
        if k == "esc":
            # [2026-11-10 焦点栈接线] Esc 不再直接串行调用 `_close_top_modal`：
            # 统一经 `tui_focus.KeyRouter` 决策。`tui_hit.modal_stack()` 只负责
            # 报告「有哪些层、谁在上」，路由负责「谁消费 / 栈空是否上冒」。
            _esc = _hit.esc_router(self.st, self._close_top_modal).route("esc")
            if _esc.consumed and not _esc.closed:
                return True
            if _esc.closed:
                # 栈顶拒收（或抛异常）：本地栈已弹掉，但真实状态没关。
                # 保持上冒，绝不把「没关成」伪装成已消费。
                return False
        dlg = st.dialog
        if getattr(st, "popup", None):
            # 按钮上方的小弹窗（预设/思考/权限）优先消费事件：点条目选、
            # 点外面关闭并吞掉这次点击，不做选字/不落到对话。
            if isinstance(k, tuple) and k[0] in (
                    "mouse_click", "mouse_drag", "mouse_release",
                    "mouse_move"):
                if k[0] == "mouse_click":
                    self._popup_mouse(int(k[1]), int(k[2]))
                    # [2026-11-08 B-02] 弹窗里这一下按下已经被 `_popup_mouse`
                    # 消费（选中并关窗，或点外面关窗）。必须和下面 :117 的主
                    # 点击路径一样登记「这次按下已分发」，让 SGR 终端配对的
                    # mouse_release 在 `_mouse_up` 里按坐标被吞掉；否则弹窗
                    # 关掉之后抬起又分发一次 _click，落到弹窗底下那一层
                    # （底层对话/按钮）再动作一次。
                    self._press_click = (int(k[1]), int(k[2]), time.time())
                elif k[0] == "mouse_move":
                    self._popup_hover(int(k[1]), int(k[2]))
                else:
                    # [2026-11-10 · L08 松手被弹窗吞掉] 旧实现在这里对
                    # `mouse_drag` / `mouse_release` 一律 `return True` 之后就
                    # 结束了：拖选期间弹窗一旦出现，释放事件再也到不了
                    # `_mouse_up`，`_press` 永久留着 —— 画面停在「正在拖」，
                    # 下一次点击还会从旧锚点继续拉选区（用户报的「松手没
                    # 修复」）。弹窗打开时不做拖选，但**收尾**必须执行。
                    _clear = getattr(self, "clear_drag_state", None)
                    if _clear is not None:
                        _clear("popup-" + str(k[0]))
                return True
            if self._popup_key(k):
                return True
        if isinstance(k, tuple) and k[0] in ("mouse_click", "mouse_drag",
                                             "mouse_release", "mouse_move"):
            ev, mx, my = k[0], k[1], k[2]
            if ev == "mouse_move":
                self._hover_mouse(mx, my)
                return True
            if ev == "mouse_drag":
                self._mouse_drag_to(mx, my)
                return True
            if ev == "mouse_release":
                self._mouse_up(mx, my)
                return True
            if self._mouse_down(mx, my):
                return True
            # [2026-10-28 修·一次点击被分发两次] SGR 鼠标一次点击 = 按下
            # (mouse_click) + 抬起 (mouse_release)。按下这里已经 _click 分发过，
            # 抬起若再分发一次，等于同一坐标连点两下：命令面板刚弹出就被
            # 第二下判成「点面板外」关掉（闪一下就没了），设置项也会被重复
            # 选中而跳回对话页。记下这次按下已分发，_mouse_up 按坐标吞掉
            # 成对的抬起；只有抬起（没有按下）的终端仍走原路径。
            self._press_click = (int(mx), int(my), time.time())
            self._click(mx, my)
            return True
        if dlg is not None:
            # [2026-11-10 修静默吞键] 旧代码无视 `_dialog_key` 返回值，无条件
            # `return True`：对话框没绑定的键（Ctrl+C/Ctrl+D/Ctrl+L/Ctrl+R/
            # Ctrl+X、F2、Alt+*…）全被吃掉。现在按三态决定：
            #   CONSUMED   → 已处理；
            #   UNCONSUMED → 继续走全局键处理链，绝不静默丢弃；
            #   ERROR      → 上报用户可见提示后同样放行（异常≠已消费）。
            _state, _err = _focus.invoke_key(self._dialog_key, k)
            if _state is _focus.KEY_CONSUMED:
                return True
            if _state is _focus.KEY_ERROR:
                self._notice(_focus.handler_error_text("dialog", _err))
            return False
        return False

    def _key_panels(self, k):
        """计划待批 → 底部提问 → Vim 模式。"""
        st = self.st
        if getattr(st, "plan_pending", None):
            # 计划待批准面板：←→ 选，Enter 批准/放弃，Esc 暂时收起
            p = st.plan_pending
            try:
                sel = int(p.get("sel") or 0) % 2
            except (TypeError, ValueError):
                sel = 0
            if k in ("left", "right", "tab"):
                p["sel"] = (sel + (1 if k in ("right", "tab") else -1)) % 2
                self.dirty = True
                return True
            if k == "enter" and not str(st.composer or "").strip():
                # [2026-10-26 修·用户实测「莫名其妙…让我批准」] 输入框里已经有字
                # 时，Enter 属于「发送消息」而不是「批准计划」：否则用户正打字，
                # 计划面板恰好弹出，一次回车就被当成批准（真机出现过一次）。
                # 空输入框才按面板的当前选中项批准/放弃（保持原快捷键）。
                self._plan_action(sel == 0)
                return True
            if k == "esc":
                self._plan_ignore = (p.get("goal"), p.get("plan"),
                                     p.get("steps"))
                st.plan_pending = None
                self.dirty = True
                return True
        if getattr(st, "ask", None):
            # 底部提问面板：←→/↑↓ 选按钮；有文字时方向键仍编辑输入；Enter 提交
            labels = self._ask_labels()
            try:
                sel = int(st.ask.get("sel") or 0) % len(labels)
            except (TypeError, ValueError, ZeroDivisionError):
                sel = 0
            if k == "esc":
                self._answer_ask("")
                return True
            if k == "enter":
                txt = str(st.composer or "").strip()
                if txt:
                    if not bool(st.ask.get("allow_input", True)):
                        self._notice("这道题只能选择上面的按钮")
                        return True
                    st.composer, st.cur = "", 0
                    self._answer_ask(txt)
                else:
                    label = labels[sel] if labels else ""
                    # [2026-11-08 B-04/R3] 「内置丢弃整题按钮 → 空答案」的
                    # 判断只剩一个口径（`_ask_value`）：内置按钮的文案已改成
                    # i18n `ask.dismiss`（跳过此问 / Skip question），这里再写
                    # 裸「跳过」比对就会把服务端那条同名回答当成丢弃整题。
                    self._answer_ask(self._ask_value(label))
                return True
            if (not str(st.composer or "").strip()
                    and k in ("left", "right", "up", "down", "tab")):
                delta = -1 if k in ("left", "up") else 1
                st.ask["sel"] = (sel + delta) % max(1, len(labels))
                self.dirty = True
                return True
        if getattr(st, "vim_mode", False):
            if getattr(st, "vim_normal", False):
                if k == "enter":
                    pass
                elif self._vim_normal_key(k):
                    return True
                elif isinstance(k, tuple) and k[0] == "char":
                    return True      # 普通模式吞字符（i/a 等已在上面处理）
                elif k == "esc":
                    return True
            elif k == "esc":
                st.vim_normal = True
                self._notice("VIM 普通模式")
                self.dirty = True
                return True
        return False

    def _key_sidebar_focus(self, k):
        """侧栏键盘焦点（审计 A-01 / A-10）。

        进入焦点后（leader f）把方向键/PgUp/PgDn/Home/End 从「对话滚动」
        借给侧栏：移动的是侧栏选中条目，视口自动跟随（等价于滚轮）；Enter
        调用的仍是鼠标点击用的 `_sidebar_open_index`，没有第二套动作逻辑。
        直接打字视为「想回输入框」：释放焦点后字符继续走正常输入，不吞字。
        """
        st = getattr(self, "st", None)
        if st is None:          # 只做按键接线的宿主（历史测试/独立视图）
            return False
        cur = getattr(st, "sidebar_focus", -1)
        try:
            focused = cur is not None and int(cur) >= 0
        except (TypeError, ValueError):
            focused = False
        if not focused:
            return False
        try:
            cols, _rows = self._size()
            visible = bool(st.sidebar) and V._use_side(st, cols)
        except Exception:                                # noqa: BLE001
            visible = True
        if not visible:
            self._sidebar_focus_exit(notice=False)
            return False
        if k in ("up", "down", "pgup", "pgdn", "home", "end"):
            self._sidebar_focus_move(k)
            return True
        if k == "enter":
            self._sidebar_focus_open()
            return True
        if k == "esc":
            self._sidebar_focus_exit()
            return True
        if isinstance(k, tuple) and k[0] == "char":
            self._sidebar_focus_exit(notice=False)
            return False
        return False

    def _key_scroll(self, k):
        """滚轮 / 半页滚动 / shell 历史。"""
        st = self.st
        if isinstance(k, tuple) and k[0] in ("wheel_up", "wheel_down"):
            self._wheel(k[0], k[1], k[2])
            return True
        if k in ("wheel_up", "wheel_down"):
            # 字符串形式（测试 / 无坐标来源）：一律当对话滚动
            self._wheel(k, None, None)
            return True
        if k == "shift+up":
            self._scroll_lines(-1)
            return True
        if k == "shift+down":
            self._scroll_lines(1)
            return True
        if k in ("alt+up", "alt+down"):
            try:
                _total, _ch = self._conv_view()
                _half = max(1, _ch // 2)
            except Exception:                                # noqa: BLE001
                _half = 5
            self._scroll_lines(-_half if k == "alt+up" else _half)
            return True
        if k in ("up", "down") and getattr(st, "mode", "normal") == "shell":
            # opencode composer.shell.up/down：shell 模式翻阅命令历史
            self._shell_hist_move(-1 if k == "up" else 1)
            return True
        return False

    def _key_buttons(self, k):
        """底部按钮焦点循环 + 普通模式输入历史。"""
        st = self.st
        # [2026-11-10 P0-1b] 走到这条路径的都是键盘事件：最近交互源 = 键盘。
        # 只在这里标记一次，←→/↑/Esc/Enter 全族共用；渲染期读它做互斥裁决。
        if str(getattr(st, "composer_sel_src", "") or "") != SEL_SRC_KEYS:
            st.composer_sel_src = SEL_SRC_KEYS
            self.dirty = True
        if getattr(st, "button_focus", -1) >= 0:
            # 焦点在底部按钮：←→ 在 meta（模式/预设/思考/模型/权限）与
            # quick（设置/命令/会话/帮助）之间统一循环；Enter 按段分发
            n = self._button_count()
            idx = int(st.button_focus) % n
            if k == "left":
                st.button_focus = (idx - 1) % n
                self.dirty = True
                return True
            if k == "right":
                st.button_focus = (idx + 1) % n
                self.dirty = True
                return True
            if k in ("up", "esc"):
                self._blur_buttons()
                return True
            if k == "down":
                return True
            if k == "enter":
                buttons = self._focusable_now()
                _kind, act = buttons[idx] if idx < len(buttons) \
                    else ("quick", V.QUICK_BUTTONS[0][1])
                self._blur_buttons()
                if _kind == "meta":
                    self._meta_action(act)
                else:
                    self._quick_button(act)
                return True
            if isinstance(k, tuple) and k[0] == "char":
                # 直接打字：焦点回到输入框，字符继续走正常输入
                self._blur_buttons()
            else:
                return True
        if k in ("up", "down") and getattr(st, "mode", "normal") == "normal":
            if k == "down":
                # 还能往"更新"翻历史就先翻；翻到底/输入框已在最后一行才切按钮
                if self.hist_pos < len(self.history):
                    self._hist_move(1)
                    return True
                if (not st.composer) or (("\n" in st.composer)
                                         and self._composer_at_last_line()):
                    self._focus_buttons(0)
                    return True
                return True
            self._hist_move(-1)
            return True
        return False

    def _key_ctrl(self, k):
        """Ctrl 组合键与各语境下的 Esc。"""
        st = self.st
        if k == "ctrl+r" and getattr(st, "mode", "normal") == "normal":
            # CLI 同款：Ctrl+R 反向搜索输入历史
            self._open_histsearch()
            return True
        if k == "ctrl+l":
            # CLI readline 同款：清屏 + 整帧重绘（不丢对话/输入）
            self._clear_terminal()
            self.st._line_cache.clear()
            self.dirty = True
            return True
        if k == "ctrl+v":
            self._paste()
            return True
        if k == "ctrl+c":
            # 原生应用式：有文字选区时 Ctrl+C = 复制选中文字，不退出/不清输入。
            if getattr(st, "selection", None):
                txt = self._selection_text(st.selection)
                if txt:
                    self._copy_selection(txt, clear=False)
                    return True
            now = time.time()
            if now - self._c_quit_at < 1.5:
                # 窗口内的第二次（或清空后的下一次）Ctrl+C：退出（P2-13 收口）
                self._request_quit()
                return True
            self._c_quit_at = now
            if st.composer:
                st.composer, st.cur = "", 0
                self._notice("已清空输入（再按一次 Ctrl+C 退出）")
            else:
                self._notice("再按一次 Ctrl+C 退出（或 ctrl+d）")
            self.dirty = True
            return True
        if k == "ctrl+d":
            self._request_quit()                 # P2-13：有活回合先中断再退出
            return True
        if k == "ctrl+z":
            self._composer_undo_step()
            return True
        if k == "ctrl+y":
            self._composer_redo_step()
            return True
        if k == "ctrl+p":
            self._open_palette()
            return True
        if k == "ctrl+x":
            # which-key：弹出快捷键面板，再按对应字母执行（opencode which_key）
            self._open_leader()
            return True
        if k == "esc" and getattr(st, "selection", None) \
                and not self.st.dialog and not getattr(self.st, "popup", None):
            st.selection = None
            self.dirty = True
            return True
        if k == "esc" and (self._rename_input or self._fork_input
                           or self._key_input or self._ws_input
                           or getattr(self, "_mcp_edit", None)):
            _was_mcp = bool(self._mcp_edit)
            self._rename_input = False
            self._rename_old = None
            self._fork_input = False
            self._fork_old = None
            self._key_input = False
            self._ws_input = False
            self._mcp_edit = None
            self.st.mask_input = False
            self.st.composer, self.st.cur = "", 0
            if _was_mcp:
                # [2026-10-26 补·TUI 功能 backlog] MCP 编辑取消：回到 MCP 列表，
                # 不要丢回主输入（和 rename/fork 不同，MCP 编辑是从面板进来的）
                self._open_mcp()
            self._notice("已取消")
            self.dirty = True
            return True
        if k == "esc" and getattr(st, "goal_active", None) \
                and not st.dialog and not getattr(st, "popup", None):
            # [2026-10-21 用户反馈] 目标/计划/团队引擎在跑时，Esc 直接停止，
            # 不等用户去记 /goal stop（面板一收起就恢复输入）。
            self._goal_stop()
            return True
        if k == "esc":
            if getattr(st, "mode", "normal") == "shell":
                self.st.mode = "normal"
                self.dirty = True
                return True
            if self.running:
                self.interrupt()
            elif not st.follow:
                self._jump_bottom()
                self._notice("已回到底部（跟随后续内容）")
            return True
        return False

    def _key_edit(self, k):
        """Enter 提交、行编辑键、滚动/模式/显示开关。"""
        st = self.st
        if k == "enter":
            self.submit(st.composer)
            return True
        if k in ("ctrl+left", "alt+left", "alt+b"):
            self._edit("word_left")
            return True
        if k in ("ctrl+right", "alt+right", "alt+f"):
            self._edit("word_right")
            return True
        if k in ("ctrl+w", "alt+backspace", "alt+bs"):
            self._edit("ctrl_w")
            return True
        if k == "alt+d":
            self._edit("del_word_fwd")
            return True
        if k == "f2":
            self._cycle_model()
            return True
        if isinstance(k, tuple) and k[0] == "alt":
            ch = str(k[1] or "")
            if ch in ("b", "B"):
                self._edit("word_left")
            elif ch in ("f", "F"):
                self._edit("word_right")
            elif ch in ("d", "D"):
                self._edit("del_word_fwd")
            elif ch in ("\x7f", "\x08"):
                self._edit("ctrl_w")
            return True
        if k == "newline":
            # Shift+Enter / Ctrl+J：插入换行，不提交（多行输入框）
            self._edit("newline")
            return True
        if k == "backspace":
            if (getattr(self.st, "mode", "normal") == "shell"
                    and not self.st.composer):
                self.st.mode = "normal"
                self.dirty = True
                return True
            self._edit("backspace")
            return True
        if k == "del":
            self._edit("delete")
            return True
        if k == "left":
            self._edit("left")
            return True
        if k == "right":
            self._edit("right")
            return True
        if k == "home":
            self._edit("home")
            return True
        if k == "end":
            self._edit("end")
            return True
        if k == "ctrl+a":
            # opencode：Ctrl+A 在空输入时是模型/提供方列表；有内容时仍是行首
            if not str(st.composer or "").strip() and not st.dialog:
                self._open_models()
                return True
            self._edit("home")
            return True
        if k == "ctrl+e":
            self._edit("end")
            return True
        if k in ("ctrl+home", "ctrl+shift+home"):
            # [2026-11-09 R136.81] Home/End 是**当前行**首尾；Ctrl+Home/End
            # 才是整个多行缓冲区的首尾（与主流编辑器一致）。
            self._edit("buf_home")
            return True
        if k in ("ctrl+end", "ctrl+shift+end"):
            self._edit("buf_end")
            return True
        if k == "ctrl+u":
            self._edit("ctrl_u")
            return True
        if k == "ctrl+k":
            self._edit("ctrl_k")
            return True
        if k == "ctrl+t":
            self._toggle_thinking()
            return True
        if k == "ctrl+o":
            self._toggle_tool()
            return True
        if k == "ctrl+g":
            self._jump_top()
            self._notice("已跳到最上面（PgDn/Esc 回到底部）", follow=False)
            return True
        if k == "pgup":
            self._scroll(+1)
            return True
        if k == "pgdn":
            self._scroll(-1)
            return True
        if k == "tab":
            # 用户要求：Tab 切换 Agent 模式（build/plan/goal/chat）；
            # 有输入时 Tab 仍是补全。
            if (not str(st.composer or "").strip() and not st.dialog):
                self._cycle_mode()
                return True
            self._complete()
            return True
        if k == "shift+tab":
            # opencode Tab = agent 循环；xlly 的 Tab 已给补全，这里用 Shift+Tab 循环架构
            self._cycle_arch()
            return True
        if k == ("char", "?"):
            # 交给字符输入域（与原实现一致：此处只是不拦截）
            return False
        return False

    def _key_char(self, k):
        """字符输入：! shell 模式、/ 命令面板、普通字符。"""
        if not (isinstance(k, tuple) and k[0] == "char" and k[1]):
            return
        # [2026-10-25 输入卫生] 半截鼠标/CSI 残段不许进输入框（SSH 高发）。
        _ch = _clean_typed(str(k[1]))
        if not _ch:
            return
        k = ("char", _ch)
        st = self.st
        # [2026-11-09 R136.81] 输入法一次提交的可能是**多个字符**
        # （"你好" / "ni3"）。命令/文件触发只认**单字符**事件，
        # 否则中文输入过程中的提交串会被当成命令开头。
        single = len(k[1]) == 1
        if (single and k[1] == "!" and getattr(st, "mode", "normal") == "normal"
                and not st.composer and int(st.cur or 0) == 0
                and not st.dialog):
            # opencode: 空输入、光标在 0 时按 ! 进入 shell 模式
            st.mode = "shell"
            st.ph_idx = int(getattr(st, "ph_idx", 0)) + 1
            self.dirty = True
            return
        if (single and k[1] == "/" and not st.composer
                and int(st.cur or 0) == 0 and not st.dialog):
            # [2026-10-21 用户反馈] 敲 `/` 应该看到**斜杠命令**，不是设置项。
            # 原来这里开的是设置中心（会话/模型/显示…），用户的原话：
            # 「/ 弹窗里面是错误的内容，应该是 / 相关的命令」。
            st.composer = "/"
            st.cur = 1
            self._open_commands()
            self.dirty = True
            return
        self._edit("char", k[1])
        if single and k[1] == "@" and not self.st.dialog:
            self._open_files()

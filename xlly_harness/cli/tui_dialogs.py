# -*- coding: utf-8 -*-
"""TUI 对话框簇：按键分发 / 选中导航 / 筛选 / 回车执行。

[2026-10-27 · 0.44.2 第十三刀] 从 `cli/tui_loop.py` 整段迁出，行为逐字不变：
  · 第一段：`_dialog_key` / `_is_pure_header` / `_sel_first` / `_sel_last` /
    `_dialog_wheel` / `_move_sel` / `_refilter`
  · 第二段：`_dialog_select`

对话框簇自成一类：它只读写 `self.st.dialog` 与 `self.dirty`，具体动作都经
`self.*` 委派给各功能 Mixin（设置 / MCP / 会话 / 模型 / 工作区…），自身不持有
持久状态；把它单独成类后，tui_loop 只留主循环与键盘入口。

依赖说明（为什么 2026-10-27 后可以顶层导入 `fuzzy_score` 等）：
  原先这些模块级名字住在 `tui_loop`，只能延迟导入；但延迟导入同样会被
  `tests/no_new_cycles_test.py` 统计成 `tui_loop ↔ tui_dialogs` 的 import 环。
  现在 `fuzzy_score` 在 `cli/tui_common.py`（只依赖标准库），命令登记在
  `cli/tui_catalog.py`（纯数据、零依赖），两边都从叶子模块取，方向单向。
  其余 helper（`clean_text as _clean_typed` / `has_residue` / `scrub_buffer`、
  `SETTINGS_FLAGS`、`theme_names`）仍按需要在方法体内导入，保证顶层只依赖
  标准库、`V` 与两个叶子模块（`tui_app` 不依赖 `tui_loop`，可安全顶层导入）。
"""
from __future__ import annotations

from . import tui_app as V
from . import tui_focus as _focus
from .tui_catalog import CLI_NATIVE
from .tui_common import fuzzy_score


class DialogsMixin:
    def _dialog_key(self, k):
        """对话框内按键：返回 `tui_focus` 三态（消费 / 未消费 / 异常）。

        [2026-11-10 修静默吞键] 旧实现多处裸 `return`（None），而调用方
        `_key_overlays` 无条件 `return True`，于是任何对话框没绑定的键
        （Ctrl+C / Ctrl+D / Ctrl+L / Ctrl+R / Ctrl+X / F2 / Alt+* …）都被
        静默吃掉。现在每个出口都显式给三态，调用方按返回值决定是否放行：
          · `KEY_CONSUMED`   —— 已处理（含「模态捕获」：目标被弹层遮住）；
          · `KEY_UNCONSUMED` —— 明确不处理，交给全局键处理链；
          · `KEY_ERROR`      —— 由 `tui_focus.invoke_key` 在抛异常时产生。
        """
        from .tui.terminal.sanitize import clean_text as _clean_typed
        dlg = self.st.dialog
        # [2026-10-25 输入卫生] 面板里的「打字即筛选」必须先洗一遍：鼠标残段
        # （`[<65;74;66M` 之类）一旦进了 filter，面板会因为一条都不匹配而**变空**。
        # 洗成空串就当作已消费，别把控制字符塞进 filter。
        if isinstance(k, tuple) and k[0] == "char":
            _ch = _clean_typed(str(k[1] or ""))
            if not _ch:
                return _focus.KEY_CONSUMED
            k = ("char", _ch)
        # [2026-10-27] paste 不是单字符，必须原样下传（见各分支的 paste 处理）。
        items = dlg.get("items") or []
        kind = dlg.get("kind")
        # [2026-10-27 G1] /diff 面板的 a/r/e/Del 在 DiffMixin（其余键仍走通用逻辑）
        if kind in ("diff", "diff_file") and self._diff_hotkey(k, items, dlg):
            return _focus.KEY_CONSUMED
        # [2026-10-26 用户要求「每一个设置打开后要有自己的页面」] 设置项页面
        # （kind=setting）的按键全部交给 tui_setting_pages；Esc/Enter/输入/上下
        # 都在那里处理，避免和 slash 面板的筛选语义纠缠。
        if kind == "setting" and self._setting_page_key(k):
            return _focus.KEY_CONSUMED
        if k == "esc":
            self._dialog_key_esc(dlg, kind)
            return _focus.KEY_CONSUMED
        kk = k[0] if isinstance(k, tuple) else k
        # [2026-10-28] 设置中心分栏根视图：左右/左栏上下先于通用导航处理。
        # 右栏 Enter 由 _settings_split_key 放行（return False）→ 落到
        # `_dialog_select` 打开设置页。
        if kind == "slash" and self._settings_split_key(k):
            return _focus.KEY_CONSUMED
        # [2026-11-03 评测驱动] `/eval` 面板内按 r 重跑（后台单飞，不阻塞主循环）
        if kind == "eval" and kk in ("r", "R"):
            self._run_eval_job()
            return _focus.KEY_CONSUMED
        if self._dialog_key_nav(k, kk, dlg, items, kind):
            return _focus.KEY_CONSUMED
        if k == "enter":
            if kind == "slash" and dlg.get("_editing"):
                # [2026-10-24] 面板内输入编辑：Enter 提交新值（校验在 tui_settings）
                self._settings_edit_commit()
                return _focus.KEY_CONSUMED
            self._dialog_select()
            return _focus.KEY_CONSUMED
        # [2026-10-26 真机实测] leader 面板写着「按字母执行」，但真机按 b/t
        # 都没反应：键盘适配层对可打印字符可能给的是裸字符串（"t"），
        # 这里只认 ("char","t") 元组就漏掉了。两种形态都接。
        if kind == "leader":
            _ch = ""
            if isinstance(k, tuple) and k[0] == "char" and k[1]:
                _ch = str(k[1])
            elif isinstance(k, str) and len(k) == 1 and k.isprintable():
                _ch = k
            if _ch:
                self.st.dialog = None
                self._leader_action(_ch)
                return _focus.KEY_CONSUMED
        # [2026-10-26] 面板内输入框（_editing）收 paste 整段文本与 Ctrl+V。
        if (isinstance(k, tuple) and k and k[0] == "paste") or k == "ctrl+v":
            if kind == "slash" and dlg.get("_editing"):
                self._editing_key(dlg, k)
                return _focus.KEY_CONSUMED
            # [2026-11-10 修复 ctrl+v 真吞键] 非编辑态旧代码 `return`（None）
            # 且调用方无条件 True → 粘贴被吃且毫无反应。这里显式放行，
            # 交给 `_key_ctrl` 的全局粘贴链路。
            return _focus.KEY_UNCONSUMED
        if self._dialog_key_char(k, dlg, kind):
            return _focus.KEY_CONSUMED
        # [2026-11-10] 模态捕获：文本/光标/补全类键的目标（输入框、按钮）
        # 此刻被弹层遮住，归对话框消费；这是**有意的**，不是静默吞键。
        if k in ("tab", "shift+tab", "left", "right", "del"):
            return _focus.KEY_CONSUMED
        # 其余未绑定键（Ctrl+C/Ctrl+D/Ctrl+L/Ctrl+R/Ctrl+X、F2..F12、Alt+*…）
        # 显式放行，绝不静默吞掉。None/False 一律按未消费处理。
        return _focus.KEY_UNCONSUMED

    def _dialog_key_esc(self, dlg, kind):
        """对话框内的 Esc：编辑退编辑、二级页回上一层、其余关面板。"""
        if kind == "slash" and dlg.get("_editing"):
            # [2026-10-24] 面板内输入编辑：Esc 只退出编辑，不关面板。
            # 返回 True：_close_top_modal 把它当「已消费」，外层不再补一次 esc。
            dlg.pop("_editing", None)
            dlg["filter"] = ""
            self.dirty = True
            return
        # [2026-10-26 修] 弹层被 Esc 关掉时务必返回 True，让 _close_top_modal
        # 把它当「已消费」——否则 esc 会穿透到 handle_key 末段的全局中断逻辑
        # （line 1954 的 self.interrupt()），导致正在跑的对话被误中断。
        if kind == "ask":
            self.st.dialog = None
            self._answer_ask("")     # 跳过 = 空回答（权限确认按拒绝处理）
            return
        if kind == "confirm_delete":
            self._open_sessions()
            return
        if kind != "slash" and dlg.get("_from_slash"):
            # [2026-10-26 统一] 从设置面板打开的二级页（全部命令/配置一览）：
            # Esc 只回上一层，设置面板按原组、原选中项恢复。
            # 必须先把当前页置空：keep_pos 才会回落到 `_slash_keep_label`
            # （设置项标签），而不是拿二级页的选中项去设置列表里匹配。
            self.st.dialog = None
            self._open_slash(keep_pos=True)
            return
        if kind == "slash" and (dlg.get("_group_path") or dlg.get("_group")
                                or dlg.get("_from_slash")):
            # [2026-10-28] 分栏根视图没有独立的"上一级"（左栏分类常驻、右栏即
            # 分类条目），Esc 直接关整个面板，不回顶层。
            if dlg.get("_split"):
                self._slash_group_now = ""
                dlg.pop("_group_path", None)
                self.st.composer, self.st.cur = "", 0
                self.st.dialog = None
                self.dirty = True
                return
            # 二级页 Esc 回一级并选中原组；先清 _slash_group_now，否则 keep_pos 会重建组子页。
            self._slash_keep_label = str(
                dlg.get("_group_path") or dlg.get("_group") or "")
            self._slash_group_now = ""
            self.st.dialog = None
            self._open_slash(keep_pos=True)
            return
        if kind == "slash":
            # 菜单取消：连同输入框里的 "/xxx" 一起收掉，避免留下半截命令
            self.st.composer, self.st.cur = "", 0
        self.st.dialog = None
        self.dirty = True

    def _dialog_key_nav(self, k, kk, dlg, items, kind):
        """滚轮 / 方向键 / 翻页 / 首尾 / 各面板热键。返回 True = 已消费。"""
        if kk in ("wheel_up", "wheel_down"):
            # [2026-10-21 用户要求] 滚轮先翻页；选中条只由鼠标/方向键改变。
            self._dialog_wheel(-1 if kk == "wheel_up" else 1)
            return True
        if kk in ("up", "down"):
            self._move_sel(-1 if kk == "up" else 1)
            return True
        # [2026-10-25 修] Sessions 面板里 Ctrl+N 是「新建会话」
        # （_sessions_hotkey，下方 4614 行统一处理）；此前这里无条件拦截
        # 成「列表下移」，导致新建会话快捷键永远不触发——用户报"快捷键不管用"。
        if k == "ctrl+n" and kind != "sessions":
            self._move_sel(1)
            return True
        if k == "ctrl+p":
            self._move_sel(-1)
            return True
        if k in ("pgup", "pgdn"):
            step = max(1, min(8, len(items) // 2 or 1))
            self._move_sel(-step if k == "pgup" else step)
            return True
        if k == "home":
            dlg["sel"] = self._sel_first(items)
            self.dirty = True
            return True
        if k == "end":
            dlg["sel"] = self._sel_last(items)
            self.dirty = True
            return True
        if kind == "models" and k == "ctrl+f" and items:
            it = items[int(dlg.get("sel") or 0) % len(items)]
            self._toggle_favorite(str(it.get("_model") or ""))
            return True
        # [2026-10-22] 会话热键集中在 SessionMixin：新建/重命名/删除/分叉
        if kind == "sessions" and self._sessions_hotkey(k, items, dlg):
            return True
        # [2026-10-26 补·TUI 功能 backlog] MCP 面板：Del 删除选中服务器
        if kind == "mcp" and k == "del":
            it = items[int(dlg.get("sel") or 0) % len(items)]
            if it.get("_mcp_act") == "edit":
                self._mcp_confirm_delete(int(it.get("_idx") or 0))
            return True
        # [2026-10-27 G2] 后台任务面板：k/Del 终止选中任务
        if kind == "jobs" and self._jobs_hotkey(k, items, dlg):
            return True
        return False

    def _dialog_key_char(self, k, dlg, kind):
        """面板内打字 = 筛选（或编辑新值）；退格删除。返回 True = 已消费。"""
        if isinstance(k, tuple) and k[0] == "char":
            if kind == "slash" and dlg.get("_editing"):
                # [2026-10-24] 面板内输入编辑：字符进输入缓冲（filter 复用），
                # 不触发筛选（这是"新值"不是筛选词）
                dlg["filter"] = str(dlg.get("filter") or "") + k[1]
                self.dirty = True
                return True
            if kind in ("slash", "commands"):
                # 面板打开时继续敲字 = 过滤。两种来源分开处理：
                #   · 打 `/` 进来的：输入框同步成 /xxx（CLI 手感，看得见自己敲了什么）
                #   · Ctrl+P / 顶栏按钮进来的：输入框是空的，别往里塞字，只过滤面板
                if str(self.st.composer).startswith("/"):
                    self.st.composer = str(self.st.composer) + k[1]
                    self.st.cur = len(self.st.composer)
                    dlg["filter"] = self.st.composer[1:]
                else:
                    dlg["filter"] = str(dlg.get("filter") or "") + k[1]
                self._refilter()
                self.dirty = True
                return True
            if kind in V.FILTER_KINDS:
                dlg["filter"] = str(dlg.get("filter") or "") + k[1]
                self._refilter()
                self.dirty = True
            return True
        if k == "backspace":
            if kind == "slash" and dlg.get("_editing"):
                dlg["filter"] = str(dlg.get("filter") or "")[:-1]
                self.dirty = True
                return True
            if kind in ("slash", "commands"):
                comp = str(self.st.composer or "")
                if comp.startswith("/"):
                    comp = comp[:-1]
                    self.st.composer, self.st.cur = comp, len(comp)
                    if not comp:                   # 退到空 → 关面板，回对话
                        self.st.dialog = None
                        self.dirty = True
                        return True
                    dlg["filter"] = comp[1:]
                else:
                    # Ctrl+P/按钮进来的：输入框为空，退格只删筛选词；
                    # 删空了也不关面板（刚打开就按退格不该把面板关掉）
                    filt = str(dlg.get("filter") or "")
                    if not filt:
                        return True
                    dlg["filter"] = filt[:-1]
                self._refilter()
                self.dirty = True
                return True
            if kind in V.FILTER_KINDS:
                dlg["filter"] = str(dlg.get("filter") or "")[:-1]
                self._refilter()
                self.dirty = True
            return True
        return False

    @staticmethod
    def _is_pure_header(it):
        """装饰标题（_header 且非 _group 入口）不可选中/过滤；组头是入口可选中。"""
        return bool(it.get("_header")) and not bool(it.get("_group"))

    def _sel_first(self, items):
        return next((i for i, it in enumerate(items)
                     if not self._is_pure_header(it)), 0)

    def _sel_last(self, items):
        return next((i for i in range(len(items) - 1, -1, -1)
                     if not self._is_pure_header(items[i])), 0)

    def _dialog_wheel(self, direction):
        """滚轮翻页：不改选中条；到底/到顶后继续滚也不改选中。"""
        dlg = self.st.dialog
        if not dlg:
            return
        try:
            cols, rows = self._size()
        except Exception:                                # noqa: BLE001
            cols, rows = 100, 30
        kind = str(dlg.get("kind") or "")
        grid = V.dialog_is_grid(kind, cols)
        key = "scroll_row" if grid else "scroll"
        cur = int(dlg.get("_view_start") or dlg.get(key) or 0)
        step = 3 if not grid else 2
        next_v = max(0, cur + int(direction) * step)
        dlg[key] = next_v
        dlg["_view_start"] = next_v
        self.dirty = True

    def _move_sel(self, delta):
        """上下移动选中行；跳过分组标题（_header 不可选）。"""
        dlg = self.st.dialog
        items = dlg.get("items") or []
        n = len(items)
        if not n:
            return
        i = int(dlg.get("sel") or 0)
        for _ in range(n):
            i = (i + delta) % n
            if not self._is_pure_header(items[i]):
                break
        dlg["sel"] = i
        # 方向键移动选中后，视口回到“跟随选中”模式。
        dlg.pop("scroll", None)
        dlg.pop("scroll_row", None)
        self.dirty = True

    def _refilter(self):
        from .tui.terminal.sanitize import has_residue, scrub_buffer
        dlg = self.st.dialog
        # [2026-10-25 输入卫生] 旧状态里可能已混进鼠标残段（表现为「设置面板空」）：
        # 匹配前先洗一次；洗掉后为空就回到全量列表。
        _raw_f = str(dlg.get("filter") or "")
        if has_residue(_raw_f):
            _fixed = scrub_buffer(_raw_f)
            dlg["filter"] = _fixed
            try:
                if self.st.composer == _raw_f:
                    self.st.composer = _fixed
                    self.st.cur = min(int(self.st.cur or 0), len(_fixed))
            except Exception:                                # noqa: BLE001
                pass
            self.dirty = True
        f = str(dlg.get("filter") or "").strip()
        all_items = dlg.get("all") or []
        if not f:
            dlg["items"] = list(all_items)
        else:
            scored = []
            for idx, it in enumerate(all_items):
                if self._is_pure_header(it):
                    continue
                label = str(it.get("label", ""))
                note = str(it.get("note", ""))
                kw = str(it.get("kw", ""))
                s1 = fuzzy_score(f, label)
                s2 = fuzzy_score(f, note)
                s3 = fuzzy_score(f, kw)
                if s1 is None and s2 is None and s3 is None:
                    continue
                base = (s1 or 0) * 2 + (s2 or 0) + (s3 or 0)
                scored.append((-base, idx, it))
            scored.sort(key=lambda x: (x[0], x[1]))
            dlg["items"] = [it for _s, _i, it in scored]
        if dlg.get("kind") == "slash":
            dlg["items"] = self._fold_slash_items(dlg["items"])
        dlg["sel"] = self._sel_first(dlg["items"])
        dlg.pop("scroll", None)
        dlg.pop("scroll_row", None)

    def _dialog_select(self):
        # [2026-10-27 A3] 两处局部导入随各自域方法迁走（SETTINGS_FLAGS →
        # `_dialog_closed_slash`，theme_names → `_dialog_closed_picker`），
        # 这里不再保留未用导入。
        dlg = self.st.dialog
        items = dlg.get("items") or []
        if not items:
            self.st.dialog = None
            return
        it = items[int(dlg.get("sel") or 0) % len(items)]
        kind = dlg.get("kind")
        # [2026-10-27 G1] /diff 三处面板的 Enter/点击在 DiffMixin（不经过通用关闭）
        if kind in ("diff", "diff_file", "confirm_diff_reject") and self._diff_select(it):
            return
        # [2026-10-26] 设置项独立页：鼠标点击也走同一条 Enter 分发
        if kind == "setting":
            self._setting_page_enter(it)
            return
        # [2026-10-26 补·TUI 功能 backlog] MCP 管理：启用/停用、新增、编辑、
        # 删除都走这里分发；add/edit 会关掉对话框、切到 composer 输入框。
        if kind == "mcp" and it.get("_mcp_act"):
            act = str(it.get("_mcp_act"))
            if act == "toggle":
                self._mcp_toggle_enabled(not bool(it.get("_on")))
            elif act == "add":
                self._mcp_begin_edit(None)
            elif act == "edit":
                self._mcp_begin_edit(int(it.get("_idx") or 0))
            return
        if kind == "mcp" and it.get("_refresh") == "mcp":
            # 刷新：丢弃配置快照并重读（后端写入需要重启才生效，这里只刷新视图）
            self._cfg = None
            self._open_mcp()
            return
        if kind == "confirm_mcp_del":
            if it.get("_mcp_del") is None:
                self._open_mcp()
                return
            idx = int(it.get("_mcp_del"))
            cfg = self._cfg_get() or {}
            mcp = cfg.get("mcp") if isinstance(cfg.get("mcp"), dict) else {}
                # [2026-10-28] 走 as_list：配置里若是字符串（历史坏文件 "[]"），
            # list("[]") 会拆成两个字符的列表再被写回，MCP 配置就彻底坏了。
            from ..config_loader import as_list
            servers = as_list(mcp.get("servers"))
            if 0 <= idx < len(servers):
                removed = servers.pop(idx)
                if self._config_set("mcp.servers", servers):
                    self._notice("已删除 MCP 服务器 %s"
                                 % str(removed.get("name")
                                       if isinstance(removed, dict) else removed))
            self._open_mcp()
            return
        # [2026-10-24] 轮换型设置项：设置面板保持打开，在项上弹选择浮层
        if kind == "slash" and (it.get("_cycle") or it.get("_cycle_term")
                                or it.get("_cycle_theme")):
            # [2026-10-26 真机实测] 锚点必须用「屏幕行」（面板垂直居中时要算
            # 面板顶偏移），统一走 tui_settings._slash_item_row。
            self._slash_anchor_row = self._slash_item_row(dlg, it)
            self._slash_keep_label = str(it.get("label") or "")
            # 设置页面保持打开：二级弹窗叠在它上面

            if it.get("_cycle"):
                self._settings_cycle(it)
            elif it.get("_cycle_theme"):
                self._settings_cycle_theme(it)
            else:
                self._settings_cycle_term(it)
            return
        # [2026-10-24 用户反馈「输入还要跳转到输入框」] 自由输入项：面板内编辑
        if kind == "slash" and it.get("_edit"):
            self._slash_keep_label = str(it.get("label") or "")
            self._settings_edit(it)
            return
        # [2026-10-24 用户反馈「一下 200 多项滑动很麻烦」] 两级导航：
        # 组头进组子页 / 返回项回组列表，都不关面板。
        # 设置树导航（顶层组 / 高级子组 / 返回上一级）抽在 tui_settings
        if kind == "slash" and self._settings_nav(it):
            return
        # [2026-10-26 用户要求「按钮要和显示文字关联、统一」+ 真机实测]
        # `_presets` 也必须走"面板保持打开"这条路：它打开的是贴项的选择浮层，
        # 不是整页。若先 `st.dialog=None` 再弹浮层，用户看到的就是「设置没了、
        # 浮层飘在对话上」——真机按 Ctrl+P → 模型与生成 → 预设 复现。
        if kind == "slash" and (it.get("_agents") or it.get("_persona")
                                or it.get("_presets")):
            self._slash_anchor_row = self._slash_item_row(dlg, it)
            self._slash_keep_label = str(it.get("label") or "")
            if it.get("_agents"):
                self._settings_agents(it)
            elif it.get("_persona"):
                self._settings_persona(it)
            else:
                self._settings_presets(it)
            return
        # [2026-10-24 用户反馈「点任何菜单项都跳回第一个」] 设置项执行后
        # 会重建面板；先把选中标签记下来，重建时恢复位置。
        if kind == "slash":
            self._slash_keep_label = str(it.get("label") or "")
            # 记住该设置项的屏幕行：后面弹「选择」浮层要贴在这一行
            self._slash_anchor_row = self._slash_item_row(dlg, it)
        self.st.dialog = None
        self.dirty = True
        # [2026-10-27 A3] 关闭面板后的分发按原有顺序切成 6 段（见各 helper），
        # 每段返回 True = 已消费，顺序即原 if 链顺序。
        if self._dialog_closed_text(kind, it):
            return
        if self._dialog_closed_confirms(kind, it):
            return
        if self._dialog_closed_slash(kind, it):
            return
        if self._dialog_closed_state(kind, it, dlg):
            return
        if self._dialog_closed_picker(kind, it, dlg):
            return
        self._dialog_closed_label(it)

    def _dialog_closed_text(self, kind, it):
        """copy_message / choice / presets / ask（关闭面板后的文本与选择类）。"""
        if kind == "copy_message":
            target = str(it.get("_copy") or "")
            if not target:
                self._toast("这条没有可复制的文字")
                return True
            if self._copy_text(target):
                self._toast("已复制所选消息（%d 字）" % len(target))
            else:
                self._toast("剪贴板不可用，复制失败")
            return True
        if kind == "choice":
            # [2026-10-24] 选择弹窗：应用选中值后回到设置面板原位置
            # [2026-10-26 防御性修复] 与 _popup_select choice 分支对齐：
            # 1) 异常不再静默 pass，改 _notice 提示
            # 2) _fn 可能把 _editing 挂回面板（设备管理探活/委派的输入框），
            #    检测到就 return，别用 _open_slash 重建冲掉
            _fn = getattr(self, "_choice_apply", None)
            self._choice_apply = None
            if callable(_fn):
                try:
                    _fn(it.get("_value"))
                except Exception as _e:                 # noqa: BLE001
                    self._notice("选择项动作失败：%s: %s"
                                 % (type(_e).__name__, str(_e)[:80]))
            _dlg = self.st.dialog
            if isinstance(_dlg, dict) and _dlg.get("_editing"):
                self.dirty = True
                return True
            self._open_slash(keep_pos=True)
            return True
        if kind == "presets":
            name = str(it.get("_preset") or "")
            label = str(it.get("label") or name)
            if name:
                # 设置页与输入框预设弹窗走同一条应用路径，避免一边更新
                # st.preset、另一边漏更新的状态漂移。
                self._apply_preset(name, label)
            self.dirty = True
            return True
        if kind == "ask":
            if it.get("_header"):
                return True
            act = str(it.get("_act") or "")
            if act == "input":
                self._ask_input = True
                self._notice("输入回答后按 Enter 提交（空 Enter = 跳过）")
                return True
            if act == "skip":
                self._answer_ask("")
                return True
            self._answer_ask(str(it.get("_answer") or it.get("label") or ""))
            return True
        return False

    def _dialog_closed_confirms(self, kind, it):
        """confirm_compact / confirm_undo / leader / 信息页 / confirm_delete。"""
        if kind == "confirm_compact":
            if it.get("_compact"):
                self._do_compact()
            return True
        if kind == "confirm_undo":
            if it.get("_undo"):
                self._do_undo(files=bool(it.get("_files")))
            return True
        if kind == "leader":
            ch = str(it.get("_leader") or "")
            if ch:
                self._leader_action(ch)
            return True
        # [2026-11-05] 上下文面板里的三项入口 + 档位二级列表。
        # 原来这些行点下去只会关面板，用户会以为「没反应」。
        if kind == "ctx_pick":
            self._ctx_apply_pick(it)
            return True
        if kind == "context" and it.get("_ctx_act"):
            self._ctx_open_pick(it.get("_ctx_act"))
            return True
        if kind in ("status", "context", "cost", "config", "doctor",
                    "todos", "tree", "mcp", "goal"):
            # 信息页也必须有底层行为：按钮刷新/目标启停，普通行 Enter 关闭。
            act = str(it.get("_goal_act") or "")
            if kind == "goal" and act == "stop":
                self._goal_stop()
                self._open_goal_status()
                return True
            if kind == "goal" and act == "resume":
                self._goal_resume()
                self._open_goal_status()
                return True
            ref = str(it.get("_refresh") or "")
            if ref == "todos":
                self._open_todos()
            elif ref == "tree":
                self._open_tree()
            elif ref == "mcp":
                self._open_mcp()
            elif ref == "doctor":
                self._open_doctor()
            elif ref == "goal":
                self._open_goal_status()
            elif ref == "context":
                self._open_context()
            elif ref == "cost":
                self._open_cost()
            elif ref == "status":
                self._open_status_view()
            elif ref == "config":
                self._open_config()
            self.dirty = True
            return True
        if kind == "confirm_delete":
            name = str(it.get("_del") or "")
            if not name:
                self._open_sessions()
                return True
            try:
                if self.client is None:
                    raise RuntimeError("后端未连接")
                if hasattr(self.client, "delete_session"):
                    r = self.client.delete_session(name)
                else:
                    r = self.client.delete_session(name)
                if isinstance(r, dict) and r.get("error"):
                    raise RuntimeError(str(r.get("error")))
                self._notice("已删除会话 %s" % name)
            except Exception as e:                           # noqa: BLE001
                self._notice("删除失败：%s" % e)
            self._open_sessions()
            return True
        return False

    def _dialog_closed_slash(self, kind, it):
        """设置面板（kind=slash）的 Enter：完整命令优先，否则按项动作分发。"""
        if kind != "slash":
            return False
        # [2026-10-21 修·「菜单里的命令都是假的」] 原来这里无条件把回车当成
        # "选中当前设置项"：用户敲 `/exit` 回车，面板列表里恰好停着别的条目，
        # 于是命令根本没执行、面板还开着 —— 看起来就是"菜单是假的"。
        # 现在：输入框里是**完整命令**（精确命中 HELP 清单，或带参数）就执行它。
        _comp = str(self.st.composer or "").strip()
        if _comp.startswith("/"):
            _name = _comp.split(None, 1)[0]
            try:
                from .completion import load_commands
                _known = set(load_commands()[0])
            except Exception:                            # noqa: BLE001
                _known = set()
            if _name in _known:
                self.st.dialog = None
                self.st.composer, self.st.cur = "", 0
                _native = CLI_NATIVE.get(_name)
                if _native and " " not in _comp:
                    self._run_ui_command(_native)
                else:
                    self._run_command(_comp)
                return True
        self.st.composer, self.st.cur = "", 0
        if it.get("_header"):
            # [2026-10-24] 两级导航：组头回车 = 进组子页（不再行内折叠）
            if it.get("_group"):
                self._open_slash_group(it)
            return True
        from .tui_settings import SETTINGS_FLAGS
        for flag, meth in SETTINGS_FLAGS.items():
            if it.get(flag):
                getattr(self, meth)(it)
                return True
        self._notice("设置项未绑定动作：%s" % str(it.get("label") or ""))
        return True

    def _dialog_closed_state(self, kind, it, dlg):
        """config / message / commands / activity / jobs / rewind / 权限 / 历史 /
        输出 / confirm_cmd。"""
        if kind == "config":
            return True
        if kind == "message":
            act = str(it.get("_act") or "")
            text = str(dlg.get("_text") or "")
            if act == "copy":
                if not text:
                    self._toast("这条消息没有文字")
                elif self._copy_text(text):
                    self._toast("已复制这条消息（%d 字 / %d 行）"
                                % (len(text), text.count("\n") + 1))
                else:
                    self._toast("复制失败：系统剪贴板不可用（可试 /copy）")
            elif act == "edit":
                self._edit_message_text(text)
            self.dirty = True
            return True
        if kind == "commands":
            self._command_chosen(it)
            return True
        if kind == "activity":
            if it.get("_jobs_open"):
                self._open_jobs()
                return True
            txt = it.get("_copy_all")
            if txt is None:
                txt = it.get("_act") or it.get("label")
            if txt is not None:
                if self._copy_text(str(txt)):
                    self._toast("已复制活动")
                else:
                    self._toast("复制失败：系统剪贴板不可用")
                self.st.dialog = dlg
                self.dirty = True
            return True
        if kind == "jobs":
            self._jobs_select(it)
            return True
        if kind == "confirm_kill_job":
            self._confirm_kill_select(it)
            return True
        if kind == "rewind":
            if it.get("_turn"):
                self._open_rewind_action(it)
            else:
                nu = it.get("_nu")
                if nu:
                    self._do_rewind(nu)
            return True
        if kind == "rewind_action":
            self._do_rewind_action(str(it.get("_rw") or ""), it.get("_nu"), it.get("_turn"))
            return True
        if kind == "permissions":
            lvl = str(it.get("_perm") or "")
            if lvl and self._config_set("permission.level", lvl):
                self._notice("权限档位：%s" % lvl)
                self.refresh_status()
            return True
        if kind == "histsearch":
            val = str(it.get("_hist") or it.get("label") or "")
            self.st.composer = val
            self.st.cur = len(val)
            self._notice("已从历史填入输入框（Enter 发送 / 可编辑）")
            self.dirty = True
            return True
        if kind == "output":
            txt = it.get("_copy_all")
            if txt is not None:
                if self._copy_text(str(txt)):
                    self._toast("已复制全文（%d 字）" % len(str(txt)))
                else:
                    self._toast("复制失败：系统剪贴板不可用")
                # 复制后保留输出视图，方便继续滚动/再复制
                self.st.dialog = dlg
                self.dirty = True
            return True
        if kind == "confirm_cmd":
            if it.get("_yes"):
                self._run_command(str(dlg.get("_cmd") or ""))
            return True
        return False

    def _dialog_closed_picker(self, kind, it, dlg):
        """modes / dirpick / workspaces / sessions / models / themes / export /
        files / images。"""
        if kind == "modes":
            self._set_mode(it.get("_mode"))
            return True
        if kind == "dirpick":
            # 新建工作区先挑位置（以前只能拿默认目录，选不了文件夹）
            if it.get("_pick"):
                self._create_workspace_from_dir(str(it["_pick"]))
            elif it.get("_dir"):
                self._open_dir_pick(str(it["_dir"]))
            return True
        if kind == "workspaces":
            if it.get("_new_ws"):
                self._new_workspace_native()
                return True
            name = str(it.get("_ws") or "")
            if name:
                self._switch_workspace(name)
            return True
        if kind == "sessions":
            name = it.get("_name") or it.get("label")
            if self.client is not None and name:
                self._switch_session(name)
            return True
        if kind == "models":
            # 动作行（添加自定义模型 / 配 key）抽在 tui_models，给巨石文件让行数
            if self._model_action(it):
                return True
            if it.get("_key_edit"):
                # [2026-10-26] 设置里的「所有模型（配置 key）」弹层：Enter = 就地填 key
                self._model_key_enter(it)
                return True
            name = it.get("_model")
            if name:
                if it.get("_need_key"):
                    # [2026-10-26 用户要求] 没配 key 的模型可以看见但不能切
                    self._notice("%s 还没有单独的 key：设置 → 模型与出口 → "
                                 "「所有模型（配置 key）」，或 /models key %s <key>"
                                 % (name, name))
                else:
                    self._apply_model(str(name))
            return True
        if kind == "themes":
            from .ui_spec import theme_names
            name = str(it.get("_theme") or "")
            try:
                _names = list(theme_names())
            except Exception:                            # noqa: BLE001
                _names = ["dark", "light"]
            if name in _names:
                self.st.theme = name
                try:
                    V.U.set_theme(name)
                except Exception:                        # noqa: BLE001
                    pass
                self._config_set("ui.theme", name)
                self.st._line_cache.clear()
                self._notice("主题：%s" % name)
            return True
        if kind == "export":
            path = str(it.get("_open_path") or it.get("_copy_path") or "")
            if it.get("_copy_path"):
                if self._copy_text(path):
                    self._toast("已复制路径")
                else:
                    self._toast("复制失败：系统剪贴板不可用")
                return True
            if it.get("_open_path"):
                self._open_external(path)
            return True
        if kind == "files":
            path = it.get("_file")
            if path:
                if str(dlg.get("_pick") or "") == "image":
                    self._attach_image(str(path))
                    return True
                pos = (self._at_start if self._at_start is not None
                       else len(self.st.composer))
                text = self.st.composer[:pos] + "@" + str(path) + " "
                self.st.composer = text + self.st.composer[self.st.cur:]
                self.st.cur = len(text)
                self._at_start = None
                self.dirty = True
            return True
        if kind == "images":
            if it.get("_clear_images"):
                self._pending_images = []
                self.st.attach_count = 0
                self._notice("已清空待发送图片")
                self.dirty = True
            return True
        return False

    def _dialog_closed_label(self, it):
        """无 kind 的快捷按钮：按 label 文案分派（最后兜底，总会消费）。"""
        label = it.get("label") or ""
        if label == "切换会话":
            self._open_sessions()
        elif label == "切换模型":
            self._open_models()
        elif "重连后端" in label:
            self.st.connected = False
            self._notice("正在重连后端…")
            self._start_connect()
        elif "复制最后" in label:
            self._copy_last()
        elif "Shell 模式" in label:
            self.st.mode = "shell"
            self.dirty = True
        elif "侧栏" in label:
            self._toggle_sidebar()
            self.dirty = True
        elif label.startswith("帮助"):
            self._open_help()
        elif "引用文件" in label:
            self._open_files()
        elif "思考" in label:
            self._toggle_thinking()
        elif "工具" in label:
            self._toggle_tool()
        elif label == "清空对话":
            self.st.msgs = []
            self.dirty = True
        elif label == "退出":
            self._request_quit()                 # P2-13：有活回合先中断再退出

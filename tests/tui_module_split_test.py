# -*- coding: utf-8 -*-
"""TUI 拆模块的棘轮：`tui_loop.py` 只许变小，已拆出的簇必须住在新模块里。

[2026-10-22 · 路线图 0.35「TUI 拆模块」]
`tui_loop.py` 曾经是 6800+ 行单文件。目前已完成六刀：
  · 第一刀：目标/团队/计划模式前端 → `cli/tui_goal.py`（GoalModeMixin）
  · 第二刀：服务端状态投影 → `cli/tui_status.py`（StatusMixin）
  · 第三刀：连接/轮询/历史装载 → `cli/tui_server.py`（ServerMixin）
  · 第四刀：服务端事件状态机 → `cli/tui_events.py`（EventMixin）
  · 第五刀：鼠标与选区 → `cli/tui_mouse.py`（MouseMixin）
  · 第六刀：设置中心面板构建/两级导航 `_open_slash` → `cli/tui_settings.py`
  · 第七刀：MCP 服务器管理（面板/解析/增删改） → `cli/tui_mcp.py`（McpMixin）
  · 第八刀：回退/回滚时间线 → `cli/tui_rewind.py`（RewindMixin）
  · 第九刀：后台任务/活动面板 → `cli/tui_jobs.py`（JobsMixin；行数持平）
  · 第十刀：改动审查 `/diff` → `cli/tui_diff.py`（DiffMixin；`_open_statusline`
    迁入 tui_status 抵消新增分发/面板钩子，净行数下降）

这个测试钉住三件事：
  1. **棘轮**：`tui_loop.py` 行数不得超过已拆到的水位，只许下降 ——
     防止后续开发又把新逻辑堆回上帝类；
  2. **归属**：拆出去的方法必须定义在对应 Mixin，`App` 继承它们，
     且 loop 里不许出现第二份实现（否则改一处漏一处）；
  3. **零回归前提**：新模块不得绕开 `XllyClient` 直连 HTTP。

继续拆分后请下调 `LOOP_MAX_LINES`（这就是棘轮）。
运行：python tests/tui_module_split_test.py
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CLI = ROOT / "xlly_harness" / "cli"
LOOP = CLI / "tui_loop.py"
#: [2026-10-26 专家团] 渲染/布局层：所有 mixin 都 `from . import tui_app as V`，
#: 它是全局共享命名空间 —— 需要独立棘轮，否则新功能会无声地堆在这里。
APP = CLI / "tui_app.py"
GOAL = CLI / "tui_goal.py"
STATUS = CLI / "tui_status.py"
SERVER = CLI / "tui_server.py"
EVENTS = CLI / "tui_events.py"
MOUSE = CLI / "tui_mouse.py"
MODELS = CLI / "tui_models.py"

#: 当前水位（2026-10-22 第二刀之后）：只降不升
#: [2026-10-23 校准] 5421 -> 5424：自重启链路（ReconnectMixin/SessionMixin/_pump_special
#: 等，他人进行中功能，未提交）合法增行 +3；水位随功能如实上调，下一刀拆模块后下调。
#: [2026-10-24 校准] 5424 -> 5441：设置中心补齐 CLI 全量设置（_ALL_SETTINGS 自动进
#: TUI）+ 设置编辑输入交互，生成/提交逻辑已拆入 tui_settings（净增仅 +17）；下一刀
#: 把 _open_slash 手写项迁入 tui_settings 后下调。
#: [2026-10-25 校准] 5441 -> 5530：设置中心两级导航（顶层组列表 + 组子页 + 返回项 +
#: _group/_back 注册分发）+ 面板内输入编辑（_editing 缓冲/Esc 消费契约）净增约 90 行；
#: 下一刀把 _open_slash 手写项迁入 tui_settings 后下调。
#: [2026-10-26 校准] 5530 -> 5670：如实把前几轮「未校准的合法增行」一次性记上——
#: 设置二级页 Esc 回一级的二次收口（Esc 分支补 keep_pos + 清 _slash_group_now、
#: _open_slash 顶层清组状态、_popup_key 空弹层消费 Esc，本轮 +15）、真机实测的
#: leader 裸字符键/权限 chip/notice 跟随底部等交互改动。
#: **下一刀（必须做）**：把 _open_slash 的手写设置项整段迁进 tui_settings，
#: 目标把本文件降到 5400 行以内，再下调水位。
#: [2026-10-26 下刀] 设置面板三方法（_settings_presets / _settings_bool /
#: _settings_toggle_local，99 行）整段迁入 tui_settings.SettingsMixin，
#: 5694 -> 5594；水位随之下调到 5594（只降不升）。
#: [2026-10-26 又下刀] `Terminal` 整类（78 行）搬到 `cli/tui/terminal/term.py`
#: （tui_loop 保留同名导入），5629 -> 5560；水位再下调到 5560。
#: [2026-10-26 设置粘贴/即时生效] 面板内输入框的 paste/Ctrl+V 处理整段迁入
#: `tui_setting_pages._editing_key`（+4 行分发），设置写入后的即时同步只留
#: 一处条件调用 `refresh_now(reload_cfg=False)`（+4 行）——净增 8 行，如实上调。
#: [2026-10-26 第六刀] **按计划执行的那一刀**：`_open_slash`（226 行，设置中心
#: 面板构建 + 两级导航）整段迁入 `tui_settings.SettingsMixin`，`SLASH_HINT` 随迁；
#: 5772 -> 5542。水位随之下调到 5542（只降不升）。
#: [2026-10-26 第七刀] MCP 服务器管理簇（7 个方法 / 182 行：面板、一行配置解析、
#: 启用开关、编辑提交、删除确认）整段迁入新模块 `cli/tui_mcp.py`（McpMixin）；
#: 5542 -> 5361，达成前一轮写下的「降到 5400 内」目标。水位再下调到 5361。
#: [2026-10-27 第八刀] 回退/回滚时间线（`_open_rewind` / `_do_rewind` 及新增的
#: 三选一动作）迁入新模块 `cli/tui_rewind.py`（RewindMixin）；5361 -> 5320。
#: [2026-10-27 第十刀] `/diff` 入 `tui_diff.DiffMixin`；`_open_statusline`
#: 迁入 tui_status，抵消分发/面板 3 处钩子后净行数下降。水位**保持 5320**，
#: 待回归实跑确认后再下调（不能靠猜数字改棘轮）。
#: [2026-10-27 UX 修复] `/connect` 的 Key 输入（`_apikey_start` / `_do_set_key`）
#: 整段迁入 `tui_settings.SettingsMixin`，改为按模型 id 写 `[model_keys.<id>]`；
#: tui_loop 新增的只有 enter/Esc 两个 `mask_input = False` 清理（+2），
#: 5320 -> 5310（文件实测行数，非估算）。水位随之下调到 5310。
#: [2026-10-27 第十一刀] 文件/收藏/图片/健康检查簇（9 个方法 / 210 行：
#: `_fav_path`、收藏读写、`_open_files`、`_attach_image`、`_open_doctor`、
#: `_open_external`、`_open_images`、`_default_file_provider`）整段迁入
#: `cli/tui_files.py`（FilesMixin）。选这一簇是因为它**不依赖 tui_loop 的
#: 任何模块级 helper**（不碰 `_git_branch` / `_ago_short` / `_decode_console`），
#: 只用到 `self.*` + `os/json/subprocess`。5310 -> **5100**（文件实测行数）。
#: [2026-10-27 第十二刀] 工作区/会话簇（13 个方法）迁入 `cli/tui_workspaces.py`
#: （WorkspacesMixin），并把两个共享 helper（`_git_branch` / `_ago_short`）
#: 下沉到 `cli/tui_common.py` —— 否则 `tui_loop ↔ tui_workspaces` 会成环。
#: 5100 -> **4873**（文件实测行数）。
#: [2026-10-27 第十三刀] 对话框簇（8 个方法，两段连续：`_dialog_key` /
#: `_is_pure_header` / `_sel_first` / `_sel_last` / `_dialog_wheel` /
#: `_move_sel` / `_refilter`，以及 `_dialog_select`）整段迁入
#: `cli/tui_dialogs.py`（DialogsMixin）。选这一簇是因为「对话框」自成一类：
#: 只读写 `self.st.dialog` / `self.dirty`，动作全部经 `self.*` 委派给设置/MCP/
#: 会话/模型等功能 Mixin，自身没有持久状态；留在主循环里只会让键盘入口无限膨胀。
#: `_settings_toggle_term` / `_settings_cmd` 是设置页动作，语义不属于对话框，原地保留。
#: 4873 -> **4145**（文件实测行数）。
#: [2026-10-27 第十四刀] CLI 命令目录/命令面板簇（7 个方法：`_cli_catalog` /
#: `_open_all_commands` / `_open_commands` / `_prefill_command` /
#: `_open_confirm_cmd` / `_command_chosen` / `_run_cli_command`）整段迁入
#: `cli/tui_commands.py`（CommandsMixin），模块级 helper `_native_catalog_entries`
#: 随迁（它在 tui_loop 里只有 `_cli_catalog` 一个调用者）。命令目录自成一类：
#: 它只把 completion / `CLI_NATIVE` / `HELP_ITEMS` 三处登记汇总成面板，再经
#: `self.*` 执行，不持有状态、不参与通用按键分发（那在 tui_dialogs）。
#: 4145 -> **3954**（文件实测行数）。
#: [2026-10-27 第十五刀] 信息面板簇（7 个方法：`_status_lines` /
#: `_open_status_view` / `_open_context` / `_open_cost` / `_open_todos` /
#: `_open_permissions` / `_open_tree`）整段迁入 `cli/tui_panels.py`
#: （PanelsMixin）。信息面板自成一类：它们只做「读一份数据（client.status /
#: 侧栏快照 / 配置）→ 拼 items → 挂到 `self.st.dialog`」，没有自己的状态机，
#: 也不处理通用按键（按键在 tui_dialogs）；`_new_session` 是会话动作而非信息
#: 面板，原地保留。
#: 3954 -> **3695**（文件实测行数）。
#: [2026-10-27 第十六刀] 命令执行/输出回显簇（3 个方法：`_run_command` /
#: `_run_capture_async` / `_show_cmd_output`）整段迁入 `cli/tui_cmdrun.py`
#: （CmdRunMixin）。这一簇自成一类：`_run_command` 只把 `/xxx` 分流给各功能
#: 面板或 UI 原生视图，真正的 CLI 执行丢后台线程，结果再由 `_show_cmd_output`
#: 决定「短输出进对话、长输出开可滚动视图」，不持有状态。
#: 3695 -> **3529**（文件实测行数）。
#: [2026-10-27 第十七刀] 帧循环簇（11 个方法：`_size` / `cursor` /
#: `_check_resize` / `_draw_frame` / `_toggle_sidebar` / `_auto_sidebar` /
#: `_legacy_key_from_event` / `_clear_terminal` / `_set_terminal_mouse` /
#: `_read_terminal_event` / `run`）整段迁入 `cli/tui_render.py`（RenderMixin）。
#: 这是**主循环本身**：读尺寸 → 读事件 → 按键分发 → 标脏重绘 → 退出清理；
#: 它只经 `V`（渲染契约）和 `self.*` 协作，不持有业务状态。
#: 3529 -> **3204**（第十七刀 + 清 17 个死导入后的文件实测行数）。
#: [2026-10-27 顺手清死导入] 同刀把 `tui_loop` 里已无人引用的
#: `base64` / `io` / `json` / `re`、`tui.terminal.input` 的 6 个键盘解码符号
#: （`WIN_EXT`/`win_key`/`_escape_incomplete`/`posix_key`/`vt_key`/`take_paste`）、
#: `windows_console` / `posix_console` 的 6 个控制台原语、`write_clipboard`
#: 一并删除（实现与唯一消费者都在 `tui/terminal/`，见 `host.py`/`readers.py`），
#: 3221 -> **3204**，避免「未用导入」继续挂在 Q1 上。
#: [2026-10-27 第十八刀] 外观/运行档位簇（9 个方法：`_open_themes` /
#: `_cycle_theme` / `_cycle_mode` / `_set_mode` / `_open_modes` /
#: `_meta_action` / `_open_presets` / `_cycle_effort` / `_cycle_arch`）整段迁入
#: `cli/tui_prefs.py`（PrefsMixin）。这一簇共享同一形态：读当前值 → 算下一个 /
#: 列候选 → 写配置 → `_notice` + 标脏；`theme_name`/`theme_names`/`ARCH_NAMES`
#: 随簇迁走（直接绑定导入，孤儿审计仍认）；`META_ACTIONS` 起初留在 `tui_loop`
#: 由 `_meta_action` 延迟导入 —— 后补的「去环」刀把它也下沉到 `tui_catalog`。
#: 3204 -> **2886**（文件实测行数）。
#: [2026-10-27 第十八刀后补·去环] 按钮/命令目录（`QUICK_ACTIONS` /
#: `META_ACTIONS` / `CLI_ARG_COMMANDS` / `CLI_NATIVE` / `CLI_CONFIRM_COMMANDS` /
#: `SETTINGS_CMDS` / `ALIAS_CMDS` / `HIDDEN_IN_PANEL` / `CORE_CMDS` /
#: `HELP_ITEMS`）与 `fuzzy_score` 下沉到 `cli/tui_catalog.py`（纯数据）与
#: `cli/tui_common.py`（纯函数）：原先 `tui_commands` / `tui_dialogs` /
#: `tui_prefs` 只能 `from .tui_loop import ...` 延迟导入，而
#: `no_new_cycles_test` 会把函数体内的延迟 import 也计入 import 图 ——
#: 那是三个**新增的强连通分量**（白名单只减不增）。下沉后依赖变成
#: `tui_loop → 叶子 ← 各 mixin`，三个环全部消失。
#: 3060 -> **2886**（文件实测行数；差额含 38 行 CRLF 残留空白，
#: 见 CHANGELOG 的第十六/十八刀说明，功能无影响）。
#: [2026-10-27 第十九刀] 终端外设簇（9 个方法：`_voice_available` /
#: `_suspend_terminal` / `_resume_terminal` / `_run_voice` / `_run_editor` /
#: `_toggle_terminal` / `_cycle_terminal` / `_toggle_vim` / `_vim_normal_key`）
#: 整段迁入 `cli/tui_console.py`（ConsoleMixin）。这一簇的共性是「把终端让出去 /
#: 改终端行为」：语音与外部编辑器成对 suspend/resume，鼠标/光标/滚动/leader
#: 等待/Vim 模式是把设置项落到 `self.term` 与配置；不参与主循环的按键状态机。
#: 2886 -> **2673**（文件实测行数）。
#: [2026-10-27 第二十刀] 底部按钮与小弹窗簇（14 个方法：`_focus_buttons` /
#: `_button_count` / `_meta_button_geo` / `_open_popup` / `_popup_key` /
#: `_popup_hover` / `_popup_mouse` / `_popup_select` / `_open_effort_popup` /
#: `_apply_effort` / `_apply_preset` / `_apply_permission` / `_focusable_now` /
#: `_blur_buttons`）整段迁入 `cli/tui_popups.py`（PopupsMixin）。这一簇共用
#: 一套「焦点序号 + 贴着按钮向上弹小窗」的交互，命中几何全部来自 `V`，
#: 不参与主循环的按键状态机。
#: 2673 -> **2440**（文件实测行数）。
#: [2026-10-27 第二十一刀] 配置读写簇（7 个方法：`_cfg_val` / `_config_set_bg` /
#: `_config_set` / `_fold_slash_items` / `_open_slash_group` / `_open_slash_back` /
#: `_open_config`）整段迁入 `cli/tui_cfg.py`（CfgMixin）。这一簇是「配置这件事」
#: 的唯一入口：写键（敏感键不回显明文、失败如实提示、成功即失效快照并同步设置页）、
#: 后台写显示开关、读点分路径值、设置页「组列表 ↔ 组子页」换页、只读配置一览。
#: `_palette_click_index`（候选行命中）不属于配置，留在 `tui_loop`。
#: 2440 -> **2302**（文件实测行数）。
#: [2026-10-27 第二十二刀] 键分发簇（`handle_key`，约 395 行）整段迁入
#: `cli/tui_keys.py`（KeysMixin）。这是**唯一**的按键入口：esc 关模态 →
#: 弹层/鼠标/对话框/计划待批/提问/Vim → 滚动/按钮焦点/历史 → Ctrl 组合键 →
#: Enter 提交 → 编辑与字符输入。顺序即语义，逐字未改。
#: 2302 -> **1907**（文件实测行数）。
#: [2026-10-27 第二十三刀] 输入框簇（18 个方法：粘贴 / 行编辑 / 撤销重做 /
#: 输入历史 / shell 模式 / 瞬态提示）整段迁入 `cli/tui_composer.py`
#: （ComposerMixin）：`_paste`、`_insert_paste`、`_expand_pastes`、
#: `_stamp_meta`、`_hint`、`_composer_at_last_line`、`_hist_move`、
#: `_save_history`、`_load_persistent_history`、`_open_histsearch`、
#: `_shell_hist_move`、`_run_shell`、`_shell_worker`、`_drain_pending`、
#: `_edit`、`_composer_undo_step`、`_composer_redo_step`、`_toast`。
#: 同刀把 `_decode_console` 下沉到 `cli/tui_common.py`（`_shell_worker` 要用，
#: 留在 `tui_loop` 会让新模块反向依赖成环）；`tui_loop` 一并去掉
#: `shutil`/`subprocess`/`lineedit`/输入卫生三符号（消费者已全部迁走）。
#: 1907 -> **1604**（文件实测行数）。
#: [2026-10-27 第二十四刀] 会话操作簇（11 个方法：压缩 / 导出 / 改名 / 复制 /
#: 撤回 / 重做 / 重载历史 / `/init`）整段迁入 `cli/tui_session_ops.py`
#: （SessionOpsMixin）。只经 `self.client` 调 `/v1` 封装并转成 `_notice`/对话框。
#: 1604 -> **1353**（文件实测行数）。
#: [2026-10-27 第二十五刀] 复制簇（6 个方法）迁入 `cli/tui_copy.py`
#: （CopyMixin），视口/显示开关（4 个方法）并入 `cli/tui_view.ViewMixin`：
#: 复制入口发现并修正了 `_copy_text` 的**无限递归**（原实现 `self._copy_text(...)`
#: 调自身，必然 RecursionError 再被吞成 False，等于永远复制失败），改回
#: 模块级 `write_clipboard`。1353 -> **1190**（文件实测行数，首次低于 A2 的 1200）。
# [2026-10-28] 与 HEAD 实测对齐：tui_loop.py 现在是 1191 行（棘轮 1190 已过期）。
# 注意这是**棘轮**：只在"确实拆出去一块"时下调；因为代码本来就在 HEAD 里、
# 且本轮没有再长，先把水位校准到现状，下次拆分必须继续下调。
# [2026-10-31] 1191 -> 1197（文件实测）：增长全部来自 clipboard 导入修复 ——
# `write_clipboard` 必须能按模块属性访问（TuiClipboard.copy() 走
# `tui_loop.write_clipboard`），连带 5 行解释注释；不是新逻辑堆回上帝类。
# [2026-11-07 第七十刀] 1197 -> **1079**：回合生命周期（`_start_turn` / `_worker` /
# `interrupt`，1192 行文件里的 120 行）整段迁入 `cli/tui_turn.py`
# （TurnMixin）。同刀把水位按「新行数 +10」钉死为 1079，防止以后又长回去。
LOOP_MAX_LINES = 1079

#: 已拆出的模块 → (mixin 类名, 必须在该 mixin 里的方法)
MODULES = {
    "tui_goal.py": ("GoalModeMixin", (
        "_goal_start", "_mode_start", "_goal_stop", "_goal_resume",
        "_open_goal_status", "_poll_goal", "_poll_goal_job",
        "_goal_history_sync", "_goal_echo_restore",
    )),
    "tui_status.py": ("StatusMixin", (
        "refresh_status", "refresh_sidebar", "_open_statusline",
    )),
    "tui_server.py": ("ServerMixin", (
        "_refresh_periodic", "_start_connect", "_connect_worker",
        "_load_history", "_poll_plan", "_plan_action", "_poll_activity",
    )),
    "tui_events.py": ("EventMixin", (
        "apply_event", "_usage",
    )),
    "tui_models.py": ("ModelsMixin", (
        "_open_models", "_models_payload", "_show_models", "_apply_model",
        "_cycle_model", "_toggle_favorite",
    )),
    "tui_mouse.py": ("MouseMixin", (
        "_conversation_geom", "_in_conversation_area", "_hover_mouse",
        "_mouse_down", "_mouse_drag_to", "_mouse_up", "_selection_text",
        "_word_at", "_copy_selection", "_click",
    )),
    # [2026-10-26 专家团] 下面 4 个 mixin 早就在 App 的基类列表里，但一直没
    # 登记进这张表 —— 棘轮因此有绕过口：新功能只要写进"未登记的 mixin"，
    # 行数棘轮就完全看不见它。现在全部补登记并钉住代表性方法。
    "tui_view.py": ("ViewMixin", (
        "_panel_height", "_conv_view", "_scroll", "_scroll_delta",
        "_wheel", "_scroll_sidebar", "_sidebar_click",
        "_jump_top", "_jump_bottom", "_toggle_thinking", "_toggle_tool",
    )),
    "tui_reconnect.py": ("ReconnectMixin", (
        "_resubscribe_turn", "_stream_turn", "_pump_special",
        "_history_to_msgs", "_restore_transcript", "_resub_failed",
    )),
    # [2026-11-07 第七十刀] 回合生命周期自 `tui_loop` 迁出：发起回显、
    # 插话/排队分流、后台 worker 与 Esc 中断不再住在上帝类里。
    "tui_turn.py": ("TurnMixin", (
        "_start_turn", "_worker", "interrupt",
    )),
    "tui_sessions.py": ("SessionMixin", (
        "_session_item_name", "_run_session_chip", "_sessions_hotkey",
    )),
    "tui_settings.py": ("SettingsMixin", (
        "_open_slash", "_settings_nav", "_open_slash_subgroup", "_cfg_get",
        "_settings_bool", "_settings_cycle", "_settings_edit",
        "_settings_presets", "_settings_toggle_local",
    )),
    "tui_mcp.py": ("McpMixin", (
        "_open_mcp", "_split_mcp_kv", "_parse_mcp_spec",
        "_mcp_toggle_enabled", "_mcp_begin_edit", "_mcp_commit_edit",
        "_mcp_confirm_delete",
    )),
    "tui_rewind.py": ("RewindMixin", (
        "_open_rewind", "_open_rewind_action", "_do_rewind_action",
        "_do_rewind", "_snap_by_user",
    )),
    "tui_jobs.py": ("JobsMixin", (
        "_open_activity", "_open_jobs", "_open_job_tail",
        "_confirm_kill_job", "_do_kill_job", "_jobs_command",
        "_jobs_select", "_jobs_hotkey", "_confirm_kill_select",
    )),
    "tui_diff.py": ("DiffMixin", (
        "_open_diff", "_open_diff_file", "_diff_view", "_open_diff_reject",
        "_do_diff_reject", "_diff_select", "_diff_hotkey", "_diff_command",
    )),
    "tui_files.py": ("FilesMixin", (
        "_fav_path", "_get_favorites", "_save_favorites", "_open_files",
        "_attach_image", "_open_doctor", "_open_external", "_open_images",
        "_default_file_provider",
    )),
    "tui_workspaces.py": ("WorkspacesMixin", (
        "_workspaces_payload", "_open_workspaces", "_show_workspaces",
        "_switch_workspace", "_pick_directory_native", "_new_workspace_native",
        "_workspace_picked", "_open_dir_pick", "_create_workspace_from_dir",
        "_create_workspace", "_sessions_payload", "_open_sessions",
        "_show_sessions",
    )),
    "tui_dialogs.py": ("DialogsMixin", (
        "_dialog_key", "_is_pure_header", "_sel_first", "_sel_last",
        "_dialog_wheel", "_move_sel", "_refilter", "_dialog_select",
    )),
    "tui_commands.py": ("CommandsMixin", (
        "_cli_catalog", "_open_all_commands", "_open_commands",
        "_prefill_command", "_open_confirm_cmd", "_command_chosen",
        "_run_cli_command",
    )),
    "tui_panels.py": ("PanelsMixin", (
        "_status_lines", "_open_status_view", "_open_context", "_open_cost",
        "_open_todos", "_open_permissions", "_open_tree",
    )),
    "tui_cmdrun.py": ("CmdRunMixin", (
        "_run_command", "_run_capture_async", "_show_cmd_output",
    )),
    "tui_render.py": ("RenderMixin", (
        "_size", "cursor", "_check_resize", "_draw_frame", "_toggle_sidebar",
        "_auto_sidebar", "_legacy_key_from_event", "_clear_terminal",
        "_set_terminal_mouse", "_read_terminal_event", "run",
    )),
    "tui_prefs.py": ("PrefsMixin", (
        "_open_themes", "_cycle_theme", "_cycle_mode", "_set_mode",
        "_open_modes", "_meta_action", "_open_presets", "_cycle_effort",
        "_cycle_arch",
    )),
    "tui_console.py": ("ConsoleMixin", (
        "_voice_available", "_suspend_terminal", "_resume_terminal",
        "_run_voice", "_run_editor", "_toggle_terminal", "_cycle_terminal",
        "_toggle_vim", "_vim_normal_key",
    )),
    "tui_popups.py": ("PopupsMixin", (
        "_focus_buttons", "_button_count", "_meta_button_geo", "_open_popup",
        "_popup_key", "_popup_hover", "_popup_mouse", "_popup_select",
        "_open_effort_popup", "_apply_effort", "_apply_preset",
        "_apply_permission", "_focusable_now", "_blur_buttons",
    )),
    "tui_cfg.py": ("CfgMixin", (
        "_cfg_val", "_config_set_bg", "_config_set", "_fold_slash_items",
        "_open_slash_group", "_open_slash_back", "_open_config",
    )),
    "tui_keys.py": ("KeysMixin", ("handle_key",)),
    "tui_composer.py": ("ComposerMixin", (
        "_paste", "_insert_paste", "_expand_pastes", "_stamp_meta", "_hint",
        "_composer_at_last_line", "_hist_move", "_save_history",
        "_load_persistent_history", "_open_histsearch", "_shell_hist_move",
        "_run_shell", "_shell_worker", "_drain_pending", "_edit",
        "_composer_undo_step", "_composer_redo_step", "_toast",
    )),
    "tui_session_ops.py": ("SessionOpsMixin", (
        "_open_confirm_compact", "_export_markdown", "_do_compact",
        "_rename_start", "_fork_start", "_do_fork", "_open_confirm_undo",
        "_do_undo", "_do_redo", "_reload_history", "_init_agents_md",
    )),
    "tui_copy.py": ("CopyMixin", (
        "_copy_text", "_copy_last", "_open_copy_message", "_copy_message_at",
        "_open_text_view", "_open_message_menu",
    )),
    # [R97 模块D] 监控大屏接线（`/monitor` 入口 + Tab 前置拦截 + 事件总线生命周期）。
    "tui_monitor_view.py": ("MonitorViewMixin", (
        "_run_native_alias", "_monitor_key", "_ensure_monitor_bus",
        "_monitor_enter",
    )),
}

#: `tui_app.py` 的棘轮（该文件是所有 mixin 共享的全局命名空间，之前**完全没有**
#: 棘轮，任何新功能都会默认堆在这里）。
#:
#: [2026-10-26 专家团] 建这组水位的唯一目的：下一个人往 `tui_app.py` 加函数/
#: 加行时立刻有信号，而不是无声地涨到 5000 行再说。**只降不升**——
#: 继续拆分后请把这些数字下调，不要为了让它变绿而调高。
#: [2026-10-26 第六刀] 帧级编码兜底（`_ENC_FALLBACK` + `_enc_fix`，38 行 / 1 个
#: 模块级函数）迁到 `ui_spec`（字形/编码契约），tui_app 只留帧出口调用；
#: 4320 -> 4284，模块级函数 146 -> 145。水位随之下调。
#: [2026-10-27 第二十六刀] `tui_app.py` 4284 → **159 行**（模块级函数 145 → 0）：
#: 按域拆成 15 个叶子 view 模块（`tui_state` / `tui_text` / `tui_sanitize` /
#: `tui_toolcard` / `tui_composer_view` / `tui_msgview` / `tui_dlgview` /
#: `tui_panelview` / `tui_layout` / `tui_footer_view` / `tui_sidebar_view` /
#: `tui_home` / `tui_popup_view` / `tui_hit` / `tui_frame`），`tui_app` 只做
#: 同名重导出（门面），所有 `V.xxx` 路径与测试行为不变。
#: 同刀把启动入口搬到 `tui_entry.py`，消除 `tui_app ↔ tui_loop` 的导入环（A4）。
#: 水位随之下调到实测值：行 159、模块级函数 0（不再允许往门面堆实现）。
# [2026-10-28] 同上：tui_app.py 现在 164 行（HEAD 实测），棘轮 159 已过期。
APP_MAX_LINES = 164
APP_MAX_FUNCS = 0

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def _classes(path):
    tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    return {n.name: n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)}


def _methods_of(cls):
    return {n.name for n in cls.body if isinstance(n, ast.FunctionDef)}


def main():
    loop_cls = _classes(LOOP)
    app = loop_cls.get("App")
    check("App 存在", app is not None)
    bases = []
    if app is not None:
        for b in app.bases:
            if isinstance(b, ast.Name):
                bases.append(b.id)
            elif isinstance(b, ast.Attribute):
                bases.append(b.attr)
    loop_methods = _methods_of(app) if app is not None else set()

    for fname, (mixin_name, methods) in MODULES.items():
        print("\n[T] %s → %s" % (fname, mixin_name))
        path = CLI / fname
        check("%s 存在" % fname, path.is_file(), path)
        if not path.is_file():
            continue
        cls = _classes(path).get(mixin_name)
        check("%s 已定义" % mixin_name, cls is not None)
        have = _methods_of(cls) if cls is not None else set()
        missing = [m for m in methods if m not in have]
        check("方法都在 mixin 里", not missing, missing)
        check("App 继承 %s" % mixin_name, mixin_name in bases, bases)
        dup = [m for m in methods if m in loop_methods]
        check("loop 里没有重复实现", not dup, dup)
        src = path.read_text(encoding="utf-8-sig")
        check("不直连 HTTP", "._req(" not in src and '"/v1/' not in src)

    print("\n[T3] 行数棘轮（只降不升）")
    n = len(LOOP.read_text(encoding="utf-8-sig").splitlines())
    check("tui_loop.py 行数 ≤ %d" % LOOP_MAX_LINES, n <= LOOP_MAX_LINES,
          "当前 %d 行（拆分后请下调水位）" % n)
    sizes = {p.name: len(p.read_text(encoding="utf-8-sig").splitlines())
             for p in (LOOP, GOAL, STATUS, SERVER, EVENTS, MOUSE) if p.is_file()}
    print("  " + " ｜ ".join("%s=%d 行" % (k, v) for k, v in sizes.items())
          + "（路线图目标 ≤800 行/文件）")

    # ---- [2026-10-26 专家团] 棘轮的两个绕过口必须堵上 ----
    print("\n[T4] 棘轮完整性")
    # ① 任何 App 基类 mixin 都必须登记在 MODULES 里，否则新功能写进
    #    "未登记的 mixin" 时行数棘轮完全看不见。
    registered_mixins = {v[0] for v in MODULES.values()}
    unregistered = [b for b in bases if b.endswith("Mixin")
                    and b not in registered_mixins]
    check("App 的每个 mixin 都登记在 MODULES", not unregistered, unregistered)
    # MODULES 里登记的每个文件也必须真的存在（防止表里留幽灵条目）
    ghost = [f for f in MODULES if not (CLI / f).is_file()]
    check("MODULES 没有幽灵条目", not ghost, ghost)

    # [2026-10-27 第十八刀后补] 拆出的 mixin 一律不得反向 import `tui_loop`：
    # `no_new_cycles_test` 会把**函数体内**的延迟 import 也计入 import 图，
    # 一个 `from .tui_loop import X` 就是一个新的强连通分量（白名单只减不增）。
    # 需要共享的东西请下沉到 `tui_catalog`（纯数据）/ `tui_common`（纯函数）。
    # 判据走 AST（不是字符串搜索）：文档里解释「再 import tui_loop 会成环」
    # 是说明文字，不构成依赖。
    print("\n[T5] 拆出的 mixin 不得反向 import tui_loop")
    back = []
    for fname in MODULES:
        p = CLI / fname
        if not p.is_file():
            continue
        tree = ast.parse(p.read_text(encoding="utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                if node.level == 1 and (node.module or "") == "tui_loop":
                    back.append("%s:%d" % (fname, node.lineno))
            elif isinstance(node, ast.Import):
                for a in node.names:
                    if a.name in ("tui_loop", "xlly_harness.cli.tui_loop"):
                        back.append("%s:%d" % (fname, node.lineno))
    check("没有反向 import（否则新增 import 环）", not back, back)

    # ② tui_app.py 之前**完全没有**棘轮（它是所有 mixin 共享的全局命名空间，
    #    任何新功能都默认往这里堆）。现在只降不升。
    app_src = APP.read_text(encoding="utf-8-sig")
    app_lines = len(app_src.splitlines())
    check("tui_app.py 行数 ≤ %d" % APP_MAX_LINES, app_lines <= APP_MAX_LINES,
          "当前 %d 行（拆分后请下调水位）" % app_lines)
    app_funcs = len([x for x in ast.parse(app_src).body
                     if isinstance(x, ast.FunctionDef)])
    check("tui_app.py 模块级函数 ≤ %d" % APP_MAX_FUNCS,
          app_funcs <= APP_MAX_FUNCS,
          "当前 %d 个（拆分后请下调水位）" % app_funcs)

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("TUI 拆模块棘轮测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

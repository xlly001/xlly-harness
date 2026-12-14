# -*- coding: utf-8 -*-
"""XLLY 全屏 TUI v2 渲染层的**门面**（2026-10-27 第二十六刀拆模块后）。

[2026-10-20 新增] 为什么重做（旧版 tui_native2 的问题，逐条对照截图）
------------------------------------------------------------------
1. **巨型 logo + 右侧三块常驻面板（Plan/Todos/Tasks）+ 统计框**：垂直空间被
   吃光，对话只占中间一小条；而三块面板在 90% 的时间里都是空的（"No active plan"
   "No active tasks"）。opencode 的做法是**全屏对话主列**，辅助信息内联进消息
   （工具卡、折叠的 thinking、状态行），需要时再开对话框。
2. **对话是 (tag, text) 平铺**：没有消息块边界、没有 Markdown、没有工具卡、
   没有折叠；长对话和代码块混成一片。
3. **没有交互层**：没有命令面板、没有会话/模型选择对话框、没有 leader 键、
   没有多行输入；输入框永远 1 行。
4. **只有 Windows 输入**（直接调 msvcrt），Termux/Linux 起不来。

本模块的设计依据（本机 opencode 1.19.3 + 官方文档）：
  · TUI：https://opencode.ai/docs/tui/  —— @ 文件引用、! shell、/ 命令、
    leader(ctrl+x) 快捷键、命令面板(ctrl+p)、会话/模型/主题/帮助对话框、
    thinking 显示开关、diff 渲染。
  · Keybinds：https://opencode.ai/docs/keybinds/ —— leader 机制、输入编辑键
    （ctrl+a/e/k/u/w）、历史上下键、对话框导航、分页/半页滚动。
  · 布局要点：无边框全屏、一条对话主列、底部多行编辑器、一行状态栏、
    操作靠对话框而不是常驻侧栏。

体量与分层（A2：单文件 ≤1200 行）
--------------------------------
`tui_app.py` 曾经是 4284 行的"渲染核心 + mock"，同时又是所有 mixin 共享的
全局命名空间（`from . import tui_app as V`）。第二十六刀把它按域拆成叶子模块，
本文件只做**同名重导出**，因此：

  · 所有 `V.xxx` 调用、测试里的 `tui_app.xxx` 路径行为完全不变；
  · 依赖方向变成单向：`tui_app → 各 view 模块（叶子）`，view 模块之间也不成环；
  · 新增渲染逻辑请写进对应 view 模块，不要再堆回本文件（`APP_MAX_LINES` 棘轮）。

模块索引
--------
  tui_state       Msg / State / 全局常量（纯数据）
  tui_text        文本宽度、折行、框线、底色、chip、筛选契约
  tui_sanitize    外部文本清洗 / 帧出口转义白名单
  tui_toolcard    工具卡（图标 / 摘要 / 参数 / diff）
  tui_composer_view 正文宽度、composer 布局与状态行
  tui_msgview     消息块 → 显示行、对话视口组装
  tui_dlgview     对话框整屏 / 浮层 / 内联命令面板
  tui_panelview   计划待批 / 进度 / 目标 / 提问卡片
  tui_layout      主体与侧栏列宽几何、侧栏开关策略
  tui_footer_view footer 与自定义 statusline
  tui_sidebar_view 侧栏正文与右端把手
  tui_home        空态首页版式
  tui_popup_view  按钮上方小弹窗
  tui_hit         命中几何（鼠标 / 键盘焦点 / 外接矩形）
  tui_frame       一帧合成与帧出口
  tui_mock        离线 mock 帧数据
  tui_entry       启动入口（真实交互 / mock），独立于本文件以消除导入环

mock 帧命令（离线渲染，可写成文件做设计基线）：
  python -m xlly_harness.cli.tui_entry --mock chat --cols 100 --rows 30
"""
from __future__ import annotations

import os
import sys
from .. import __version__

# mock 输出是管道（非 TTY）→ 强制真彩，保证 PNG 预览看到的是真实配色。
# （tui_state 也会设置一次；这里保留是为了兼容只 import 本门面的旧调用方。）
if not sys.stdout.isatty():
    os.environ.setdefault("XLLY_CLI_COLOR", "truecolor")

from . import ui_spec as U                    # noqa: E402,F401  (V.U 兼容路径)
from . import body_render as BR               # noqa: E402,F401  (V.BR 兼容路径)
from . import tool_render as TR               # noqa: E402,F401  (V.TR 兼容路径)

#: 版本位：从包版本 `__version__` 派生（不写字面量）。`State.version` 的默认值在
#: `tui_state.VERSION`，两者同源；校验器会检查「真派生」，防止假派生。
VERSION = __version__

from .tui_state import (                      # noqa: E402,F401
    MAX_CONTENT, MIN_CONTENT, COMPOSER_MAX, COMPOSER_MIN,
    Msg, State, _now, _ts_text,
)
from .tui_sanitize import (                   # noqa: E402,F401
    _CTRL_RE, _ALLOWED_ESC, clean_text, clean_external, _clean_frame_line,
    _strip_foreign_esc, _drop_escapes, balance_osc8,
)
from .tui_text import (                       # noqa: E402,F401
    _dw, _ANSI_SEQ_RE, _crop_cols, _fit, _lr, _center, _wrap_plain, _g,
    _col_bounds,
    _box_v, _box_h, _box_top, _box_bottom, _box_sep,
    _BOX_DIALOG_KINDS, _is_box_kind,
    _p, _FILL_SEQ_CACHE, _fill_seq, _fit_plain, _reapply_bg, _fill_bg,
    ESC_CHIP_TEXT, ESC_CHIP_W, esc_chip,
    SESSION_CHIPS, CHIP_PAD, chip_width, dialog_chips,
    hint_esc_parts, _hint_esc_offset, _esc_span,
    FILTER_KINDS, GRID_KINDS, dialog_is_grid, _scroll_start,
    BLOCK_ROLES, _progress_bar, _ctx_meter,
)
from .tui_toolcard import (                   # noqa: E402,F401
    _TOOL_ICONS, _TOOL_ROLE_GLYPHS, _TOOL_FALLBACK_GLYPHS, _TOOL_ICON_ASCII,
    _TOOL_PREVIEW_LINES, _TOOL_PREVIEW_DEFAULT, _ARG_HINT_KEYS,
    _LABELED_ROLES, _ROLE_LABELS,
    _diff_rows, _diff_stat, _arg_hint, tool_icon, _enc_icon, tool_color_role,
    _tool_summary, _fmt_arg_value, _tool_arg_lines, _tool_lines,
)
from .tui_composer_view import (              # noqa: E402,F401
    content_width, _margin, dialog_panel_width, composer_layout,
    SHELL_PLACEHOLDERS, PLACEHOLDERS, QUICK_BUTTONS,
    AGENT_MODES, MODE_LABELS, MODE_ORDER, MODE_ROLES, mode_label,
    quick_button_layout, quick_button_spans, composer_block_h,
    composer_status_layout, composer_placeholder, composer_meta_segments,
    _fit_meta_segments, composer_meta_spans, _meta_styled, composer_lines,
)
from .tui_msgview import (                    # noqa: E402,F401
    _user_lines, _assistant_lines, _thinking_lines, _shell_lines,
    _notice_lines, _k_chars, _streaming_line, _msg_lines, _MSG_BG,
    conversation_lines_map, _conv_seq, conversation_bounds,
    conversation_total, conversation_view_map, _conv_bottom,
    _prefetch_conv_lines, conversation_window)
from .tui_dlgview import (                    # noqa: E402,F401
    _dialog_lines, palette_lines, _box_fill, _overlay_geometry,
    dialog_box_lines, overlay_dialog,
)
from .tui_panelview import (                  # noqa: E402,F401
    plan_panel, plan_progress_panel, _fmt_elapsed, goal_progress_panel,
    _panel_rows, ASK_PANEL_MAX_ROWS, ask_panel,
)
from .tui_layout import (                     # noqa: E402,F401
    SIDEBAR_GAP, SIDEBAR_RATIO, SIDEBAR_RATIO_MAX, SIDEBAR_MIN_COLS,
    SIDEBAR_AUTO_MIN_COLS, sidebar_allowed, sidebar_has_content,
    sidebar_open_reason, sidebar_mark_base, RAIL_BTN_W, rail_button_text,
    _sidebar_width, _use_side, body_cols,
)
from .tui_footer_view import (                # noqa: E402,F401
    _ctx_num, the_footer_tokens, _statusline_vars, statusline_text,
    footer_workspace_label, footer_workspace_span, footer_ctx_span,
    footer_line, footer_body_cols)
from .tui_sidebar_view import (               # noqa: E402,F401
    _sidebar_rows, _sidebar_body, sidebar_meta, sidebar_max_top,
    sidebar_lines, _rail_footer_line, _rail_glyph, _rail_button_line,
)
from .tui_home import (                       # noqa: E402,F401
    _wordmark_lines, _home_block, _home_geometry,
)
from .tui_popup_view import (                 # noqa: E402,F401
    popup_geometry, _popup_box_chars, _boxify_popup, popup_lines,
)
from .tui_hit import (                        # noqa: E402,F401
    HitRegion, HitMap, COMPOSER_COL0, COMPOSER_TEXT_COL0,
    composer_geom, composer_hit_map, sidebar_hit_map, conversation_hit_map,
    modal_stack, dialog_chip_rects, dialog_hit_map, dialog_esc_rect,
    dialog_hint_rect, popup_esc_rect, popup_hit_map, focusable_buttons,
    plan_click_hit, ask_click_hit, composer_cursor,
    dialog_filter_row, dialog_click_index, dialog_outer_rect, popup_outer_rect,
)
from .tui_frame import (                      # noqa: E402,F401
    apply_toast, _rev_at_cols, apply_selection, render_frame,
    _render_frame_inner,
)
from .tui_mock import (                       # noqa: E402,F401
    _sample_chat, demo_messages, build_mock,
)

#: 启动入口在 `tui_entry.py`（[2026-10-27 A4] 消除 `tui_app ↔ tui_loop` 导入环）。
#: 本文件不再定义 `main()`：需要真实交互或 mock 帧请调用
#: `xlly_harness.cli.tui_entry.main`（`xlly tui` 子命令已指向那里）。

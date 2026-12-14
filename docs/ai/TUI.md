# TUI 现状（代码事实）

入口：`xlly tui` / `boot.bootstrap` → `cli/tui_entry.main`（v2）；离线出帧用
`python -m xlly_harness.cli.tui_entry --mock chat`。不可用时启动器回退 `tui_native2`。
核心：`cli/tui_loop.py`（输入、事件、状态、动作）+ `cli/tui_app.py`（**渲染门面**，
只做同名重导出；实现分散在 15 个叶子 view 模块，见下表）。

## 布局

- 全屏对话列 + 底部 composer + footer。
- composer 左侧竖轨；状态行：模式按钮、模型按钮、权限按钮、右侧快捷按钮（设置/命令/会话/帮助）。
- footer 左侧工作区按钮 + 分支；右侧 tokens/缓存/上下文占用 + 快捷键提示。
- 对话块：用户（蓝轨）、助手正文（绿轨）、思考（紫色）、工具调用（青色）、工具结果（灰）、notice/warn/error。

## 交互

- Tab（空输入）：build → plan → goal → chat，模式按钮变色。
- Shift+Tab：循环 Agent 架构。
- `/`：输入框上方内联设置面板（纯设置），命令去右侧「命令」页。
- `@`：文件引用；`!`：Shell 模式；Ctrl+O 工具详情；Ctrl+X leader 组合键。
- 鼠标：SSE/SGR 点击、滚轮、长按拖选、按钮/菜单项 hover。
- 工作区：footer 按钮打开菜单，可切换/新建；会话菜单只列当前工作区。
- 模型/权限：composer 状态行的模型名和「权限:...」可点开菜单。

## 关键模块

| 文件 | 职责 |
|---|---|
| `cli/tui_entry.py` | 启动入口：真实交互 `run_app` / `--mock` 离线帧（A4 去环后从 tui_app 迁出） |
| `cli/tui_app.py` | **渲染门面**（物理 164 行，`@31647725`；旧记 159 行）：版本位 + 全部同名重导出，保持 `V.xxx` 兼容路径 |
| `cli/tui_loop.py` | 模块入口（`App` 组装 + `run_app`）、键解码表、提交/事件/配置写入、工作区/会话/模型/权限动作 |
| `cli/tui_state.py` | `Msg` / `State` / 全局常量（纯数据，零本地依赖） |
| `cli/tui_text.py` | 文本宽度/折行/框线/底色/chip/筛选契约/进度条 |
| `cli/tui_sanitize.py` | 外部文本清洗（入口）+ 帧出口转义白名单 |
| `cli/tui_toolcard.py` | 工具卡：图标/摘要/参数/diff/结果预览；`data_table` 画**真表格**（结构走 `tools.dataviz.present`、排版走 `body_render.render_table`，与正文 Markdown 表格同一套） |
| `cli/tui_table_gfx.py` | 表格图形化唯一触点（R136.49）：读 `XLLY_TERM_GRAPHICS=off\|auto\|braille`（默认 `off`），`data_table` 数值列在文字表格前追加盲文柱状图；宽度取真实列数、上限 80，<40 列只回既有 `table.overflow_fallback`。实现见 `render/graphics/bridge.py`；B 路线只探测不实做 |
| `cli/tui_composer_view.py` | 正文列宽、composer 布局/状态行/快捷按钮/输入行 |
| `cli/tui_msgview.py` | 消息块 → 显示行、对话视口组装与缓存 |
| `cli/tui_dlgview.py` | 对话框整屏/浮层/内联命令面板版式 |
| `cli/tui_panelview.py` | 计划待批/计划进度/目标进度/提问卡片 |
| `cli/tui_layout.py` | 主体/侧栏列宽几何、侧栏开关策略与右端把手常量 |
| `cli/tui_footer_view.py` | footer、上下文占用条、自定义 `/statusline` |
| `cli/tui_sidebar_view.py` | 侧栏正文与右端把手渲染 |
| `cli/tui_home.py` | 空态首页（字标/居中输入框/快捷键/Tip） |
| `cli/tui_popup_view.py` | 按钮上方小弹窗（几何/描边/覆盖绘制） |
| `cli/tui_hit.py` | 命中几何：鼠标/键盘焦点/外接矩形（渲染与点击唯一出口） |
| `cli/tui_frame.py` | 一帧合成、选区反显、toast、帧出口裁剪/补满 |
| `cli/tui_render_bind.py` | 渲染接线薄适配：把 `theme_tokens`+`tui_palette` 的令牌绑到 `ui_spec` 真实取色表、把 `tui_box` 的列宽几何接进 `tui_layout.body_cols`、把 `tui_widgets.Dialog` 接到提问卡片。开关拆两半：`XLLY_TUI_BIND_COLOR`（默认 `0`，关=旧取色 56 色）与 `XLLY_TUI_BIND_GEOM`（默认 `1`，关=旧列宽/旧面板）；旧整包名 `XLLY_TUI_BIND` 已删，存在时向 stderr 提示一次（i18n `tui.bind.legacy_env`），详见 `docs/design/ui/TUI-RENDER-BIND.md` §26–§27 |
| `cli/tui_mock.py` | 离线 mock 帧数据（设计基线） |
| `cli/tui_render.py` | 帧循环：尺寸/差分帧/重排、侧栏开关与自动展开、终端事件读取、`run` 主循环（第十七刀） |
| `cli/tui_prefs.py` | 主题、Agent 模式、预设、思考档位、Agent 架构的切换与列表（第十八刀） |
| `cli/tui_catalog.py` | 按钮/命令目录（动作注册表、CLI 命令分类、`HELP_ITEMS`），纯数据零依赖（去环刀） |
| `cli/tui_console.py` | 终端外设：语音、外部编辑器、鼠标/光标/滚动档位、Vim 普通模式（第十九刀） |
| `cli/tui_popups.py` | 底部按钮焦点、按钮上方小弹窗（预设/思考/权限）、档位应用（第二十刀） |
| `cli/tui_cfg.py` | 配置键读写（敏感键不回显）、设置页两级导航、配置一览页（第二十一刀） |
| `cli/tui_keys.py` | 唯一按键入口 `handle_key`（21 行分发器）：按优先级交给 `_key_overlays` / `_key_panels` / `_key_scroll` / `_key_buttons` / `_key_ctrl` / `_key_edit` / `_key_char`（均 ≤120，返回 True=已消费；第二十二刀 + A3 拆域） |
| `cli/tui_composer.py` | 输入框：粘贴折叠/展开、行编辑与撤销重做、输入历史、shell 模式、瞬态提示（第二十三刀） |
| `cli/tui_session_ops.py` | 会话操作：压缩、导出 Markdown、改名/复制、撤回/重做、重载历史、`/init`（第二十四刀） |
| `cli/tui_copy.py` | 复制：统一剪贴板入口、复制最后/第 N 条、挑一条、全文查看、消息菜单（第二十五刀） |
| `cli/tui_files.py` | 收藏、文件引用/图片附件、`/doctor` 健康检查、外部打开（0.44.2 第十一刀） |
| `cli/tui_workspaces.py` | 工作区列表/切换/新建（原生选择器 + 目录浏览兜底）、会话列表（第十二刀） |
| `cli/tui_common.py` | 共享小工具：`_git_branch` / `_ago_short` / `fuzzy_score` / `_decode_console`（只依赖标准库） |
| `cli/tui_dialogs.py` | 对话框按键分发 / 选中导航 / 筛选 / 回车执行（第十三刀） |
| `cli/tui_commands.py` | CLI 命令目录、命令面板、确认/预填（第十四刀；含 `_native_catalog_entries`） |
| `cli/tui_panels.py` | 状态/上下文/成本/待办/权限/任务树信息面板（第十五刀） |
| `cli/tui_cmdrun.py` | 命令执行、异步捕获、输出回显（第十六刀） |
| `cli/tui_settings.py` | 设置中心面板构建（两级导航）、配置读写辅助、设置页动作 |
| `cli/tui_mcp.py` | MCP 服务器管理（启停/新增/编辑/删除） |
| `cli/tui_rewind.py` | 回退/回滚时间线（对话 + 文件快照三选一） |
| `cli/tui_jobs.py` | 后台任务/活动面板（列表/输出/终止/队列） |
| `cli/tui_diff.py` | `/diff` 改动审查（清单/单文件 diff/拒绝走快照） |
| `cli/tui_input.py` | 输入行编辑 |
| `cli/ui_spec.py` | 颜色/字形/版式契约（含 GBK 帧级编码兜底 `enc_fix`） |
| `cli/body_render.py` | 助手正文/Markdown **对外入口**（`render_text` / `make_body_stream` / `_MD_ENGINE` 探测 + 全部名字再导出，160 行） |
| `cli/render/` | 正文渲染实现子包（2026-11-09 拆分）：`inline` / `wrap` / `blocks` / `tables` / `stream` / `md_stream`，对外仍经 `body_render` 访问 |
| `cli/turn_render.py` | 工具结果/结构化块 |

### 2026-11-10 新增的 TUI 支撑模块（`@31647725`，模块存在 ≠ 已全部接线）

| 分组 | 文件 | 职责 |
|---|---|---|
| 多会话监控 | `cli/tui_monitor_render.py`（572 行）、`cli/tui_supervisor.py`、`cli/tui_frame_loop.py` | 监控大屏的纯函数出帧、会话监督与帧循环；事件经收件队列汇入 TUI 线程 |
| 视口/增量 | `cli/tui_viewport.py`、`cli/tui_dirty.py`、`cli/tui_focus.py`、`cli/tui_perf.py`、`cli/tui_quantize.py` | 视口裁剪、脏区、焦点、帧耗时与颜色量化 |
| 主题/控件 | `cli/theme_tokens.py`、`cli/tui_palette.py`、`cli/tui_box.py`、`cli/tui_widgets.py`、`cli/tui_tool_badge.py` | 设计令牌、调色板、框线几何、通用控件、工具徽标 |
| 表格 v2 | `cli/tui_table_v2.py`、`cli/text_table.py`、`cli/layout_width.py` | 二代表格栅格、纯文本表格、宽度策略 |
| 面板 | `cli/panels/`（`session_grid` / `cost_meter` / `dag_map` / `progress_bar`） | 会话网格、成本表、DAG 图、进度条 |
| 图形 | `cli/gfx/`（`blocks` / `capability` / `html` / `svg`） | 终端图形能力探测与块级图形（默认关，按需探测） |
| 斜杠拆分 | `cli/slash/`（17 个命令族模块） | 从 `slash_commands.py` 下沉的命令实现族 |
| 通用 | `cli/command_palette.py`、`cli/footer_view.py`、`cli/clipboard_bridge.py`、`cli/arg_parser.py`、`cli/ui_glyph.py`、`cli/ui_text.py`、`cli/ui_toolmap.py`、`cli/tui_codeblock.py` | 命令面板、footer、剪贴板桥、参数解析、字形/文本/工具映射、代码块 |

## 测试

- `tests/tui_app_test.py`：交互层（假终端）。
- `tests/tui_render_test.py`：5 尺寸 × 6 状态渲染几何。
- `tests/tui_table_render_test.py`：表格栅格（收列宽/单元格折行/对齐/显式换行）。
- `tests/tui_data_table_render_test.py`：`data_table` 工具卡画真表格（不 dump 参数、
  展开态、5 档宽度、失败退回、全量不截断、会话导出、CLI/TUI 同表）。
- `scripts/tui_pty_smoke.py`：真 ConPTY/PTY 冒烟。
- 运行：见 `docs/ai/TESTS.md`。

## 已知风险

- 两个模块过大，状态/渲染/动作耦合；0.35 拆分为 state/view/actions/dialogs/composer。
- 多套 TUI 并存（v2、native2、advanced、textual），入口选择要持续审计。
- 鼠标 hover 依赖 1003 any-event 终端支持；不支持时退化为点击/键盘。
- 工具卡折叠口径不一致（有意）：普通工具折叠态只给 3 行 preview，`data_table`
  折叠态也画**整张表**（150 行全画、不截断）——表格是内容本身，截断会读成
  「表格被裁坏」。数据再大应让模型用 `limit` 参数，而不是界面偷偷少画。
- `styled_output` / `render` 的非表格块（banner / kv / callout / gauge …）在 TUI
  仍按通用工具卡展示（会摊参数，但不是表格）；需要时按 `data_table` 同法接
  `blocks_render`，见 `docs/contracts/CLI-OUTPUT-SPEC.md` §8.3。
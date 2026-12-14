# `xlly_harness/cli` —— 交互界面与命令面（7 套界面 + 斜杠命令 + 渲染）

> 人工维护：2026-10-20（arch-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

一句话：**所有用户界面**（行式 REPL、固定底栏 fcli、全屏 wui、TUI v2、以及 3 套遗留 TUI）与斜杠命令/渲染。
边界：不实现业务逻辑——界面统一经 `client/api.py` 走 HTTP `/v1/*`；不决定启动哪个界面（由 `boot/bootstrap.py pick_program` 决定）。

## 关键文件（79 个模块，本表列主要 18 个）

| 文件 | 行数 | 作用 |
|---|---|---|
| `tui_loop.py` | 5,310 | TUI v2 交互主循环：终端/App 状态机/后端 worker/菜单（全包最大文件） |
| `slash_commands.py` | 3,574 | 斜杠命令总表；`_slash()` `:2000`（1,384 行） |
| `tui_app.py` | 4,284 | TUI v2 渲染/对话框；`main()` `:1945` |
| `tui_settings.py` | 1,558 | 设置中心面板构建（两级导航）+ 配置动作 + `/connect` 填 Key |
| `tui_mcp.py` | 196 | MCP 服务器管理（启停/新增/编辑/删除） |
| `tui_rewind.py` | 193 | 回退/回滚时间线（对话 + 文件快照三选一） |
| `tui_jobs.py` | 200 | 后台任务/活动面板（列表/输出/终止/队列） |
| `tui_diff.py` | 307 | `/diff` 改动审查（清单/单文件 diff/拒绝走快照） |
| `turn_render.py` | 1,884 | repl 侧事件→文本渲染（`_print_event_inner` `:1255`，601 行） |
| `rich.py` | 1,802 | 富文本块渲染 |
| `setup.py` | 1,627 | 设置菜单（模型/权限/agents_lang 等） |
| `footer.py` | 1,200 | 底栏与行编辑 |
| `fcli.py` | 903 | 固定底栏 CLI，自述不依赖 repl/session_loop/wui/tui_native2 |
| `tui_native2.py` | 870 | 旧全屏 TUI（v2 之前的实现） |
| `repl.py` | 780 | 行式 REPL；`main()` `:675`、`_ensure_server()` `:478` |
| `wui/` | 7 文件 1,539 | 全屏 wui（`entry.py main()`） |
| `entry.py` | 121 | `xlly run/sessions/switch/tui/help` 子命令门面 |

## 入口与数据流

- 入口 1：`pyproject.toml [project.scripts]` 的 `xlly` = `repl:main`、`xlly-fcli` = `fcli:main`；启动器（`xlly.bat`/`xlly.sh`/`entry/run_*`）直接调 `python -m xlly_harness.cli.repl`。
- 入口 2：`boot/bootstrap.py:185-210 pick_program()` 只认 `XLLY_UI=repl|fcli|wui|tui`，派发与回退在 `:213-248`（wui→repl、tui→repl、fcli→repl 兜底）。
- 入口 3：`cli/entry.py:91-121` 子命令；`xlly tui` 在 `:115-117` 直接进 `tui_entry.main`（2026-10-27 A4 去环后从 `tui_app` 迁出）。
- 数据流：界面 → `client/api.py`（`XllyClient`，默认 `http://127.0.0.1:8765`）→ `server/routes_*` → `agent/tools`；`repl.py:478 _ensure_server()` 负责按需拉起后端。

## 依赖方向（实测 import，含函数体内延迟 import）

- 出：`quiet` 74（延迟 45）、`config` 39（延迟 22）、`ui` 30、`config_loader` 23（延迟 20）、`goal_mode` 23（全延迟）、`tools` 21（延迟 17）。
- 入：`tools` 6（**全部函数体内延迟 import，反向依赖**）、`boot` 4（选界面）、`ui` 2、`server` 2、`daemon` 1、`share` 1。

## 相关测试（tests/）

`tui_app_test.py`（6,947 行 / 约 1,000 个 check）、`tui_render_test.py`、`block_audit.py`（49 块 × 7 档宽度）、`cli_ui_spec_test.py`、`cli_blocks_render_test.py`、`cli_body_render_test.py`、`cli_code_block_test.py`、`cli_tool_render_test.py`、`cli_help_surface_test.py`、`cli_run_test.py`、`cli_slash_sessions_test.py`、`launcher_cli_test.py`、`completion_test.py`、`lineedit_test.py`、`search_test.py`、`git_diff_route_test.py`。

## 坑 / 注意事项（带 file:line）

- **`tui_loop.py` 5,310 行 + 56 处严格吞异常**（全包第一）：改 TUI 的失败会表现为"界面没反应"。
- **两套命令系统**：TUI 自带命令表（`tui_loop.py:760`/`:829`/`:1701`）与 `slash_commands._slash`（`:2000`）并行；`slash_commands.py:3556-3559` 自述两侧 `/plan` 行为已分叉。新增命令至少要改两处。
- ❗ 反向依赖：`tools/` 有 6 处在函数体内 import `cli`（`render_tool.py:19`、`dataviz.py:190`、`styled.py:65`、`media_picker.py:56/101/152`）——`tools` 不能脱离 `cli` 做 headless 复用，且静态检查看不见。
- 遗留界面 `tui_native2`/`tui_advanced`/`tui_textual` **无自动入口**，只能手动 `python -m`（`bootstrap.py:185-248` 不派发它们）。
- 库代码不应 `print`（`xlly.md` 铁律 10），但全包实测 246 处非界面目录 print 之外的输出散在界面层，改造时用 logger/事件回调。

## 维护提示

- 改界面/命令前读 `docs/ai/UIS.md` 与 `docs/ai/TUI.md`（生成式事实文档，CI 检查漂移）。
- TUI 拆模块持续进行（2026-10-27 UX 修复后 `tui_loop.py` 5,310，
  棘轮只降不升；`_open_slash` 已进 `tui_settings`，MCP 管理已进 `tui_mcp`，
  回退/回滚已进 `tui_rewind`，后台任务已进 `tui_jobs`，`/diff` 已进
  `tui_diff`（`_open_statusline` 随之迁入 `tui_status`），`/connect` 填 Key
  已进 `tui_settings`）；动 TUI 前先跑
  `tui_app_test.py`+`tui_render_test.py`+`scripts/tui_pty_smoke.py`（PTY 冒烟在 CI 只作提示）。
- 三界面行为必须一致（AGENTS.md）：核心逻辑不要复制到界面层，统一走 `/v1/*`。

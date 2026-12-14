# 架构总览（代码事实）

> 三界面（CLI/TUI/WebUI）、四平台（Windows/Linux/macOS/Termux）、分布式 Agent。数量与清单以 `docs/ai/FACTS.md` 和生成文件为准。

## 1. 启动链

1. 启动器：`xlly.bat` / `xlly.sh` / `entry/run_*` / `xlly_tui.*` / `xlly_web.*`。
2. 便携入口：`xlly_harness.boot.bootstrap` 选择程序（`repl`/`fcli`/`wui`）并推断便携数据根。
3. CLI 服务端：`xlly_harness.cli.repl:main` 启动/连接 `server/app.py`（默认 127.0.0.1:8765）。
4. TUI：`xlly_harness.cli.tui_app` → `tui_loop.App` + `tui_app.render_frame`。
5. WebUI：`xlly_web.bat` 当前拉起仓库外 `xlly-saas`；内部 `web/static` 与可选 `webapp` 仍存在但为历史/回退。

## 2. 分层

```text
界面层    cli/entry, repl, fcli, tui_app/tui_loop, web/static, webapp
传输层    client/api.py  ->  server/app.py + routes_*
          server/routes_tools_v2.py（工具 v2 路由处理器，独立模块）
Agent 层  agent/loop.py（唯一内核入口）, text_signals.py（纯文本/用量信号）, self_orchestration.py, prompt.py, context.py, compact.py
观测/协议 observe/trace.py（编排 trace_id/span）, protocol/journal.py（append-only 事件日志 + prev 链自检）, protocol/contract.py（TaskResult 证据契约）
内核派发 core/dispatch.py（LocalWorker/PeerWorker；dispatch_many 并行 P；租约 + 幂等；P=1 与 P=N 同签名）
内核扩展  core/（2026-11-10 批量入库 65 个模块：任务图/会话托管/事件总线/预算/审计/审批/规划/
          恢复/索引/限流/沙箱/自检等；模块存在 ≠ 已接线，接线状态逐个以 import 为准）
策略目录 arch/catalog.py（12 个策略登记；不接线、默认 react）
模式层    modes/（plan/team/goal：写权限、审批、prompt 扩展）
架构层    arch/（react/plan_execute/reflexion/debate/union/fleet/...）
工具层    tools/registry.py + 各 tools/*.py
存储层    storage/（sessions/history/jobs/tasks/checkpoints/token stats）
安全层    safety/（permission/sentinel/sandbox/preflight）
分布式    agents_lang/ + /v1/agents/lang/* + arch/fleet/union/port/probe
平台层    platforms/（win/linux/macos/termux）
界面拆分  cli/slash/（`_slash` 命令族 helper）、cli/panels/、cli/gfx/、cli/*_view.py（15 个叶子 view）
```

### 2.1 Superagent 并发内核（2026-11-07）

单机并发编排是内核能力，不新增第二入口；所有需要模型思考的节点仍走
`agent/loop.run_agent`。模块归属与 JSON 形状以
`docs/architecture/superagent-contract-2026-11-07.md` 为准。

```text
契约层   core/types.py（SessionId/TaskId/六态枚举/NodeSpec/TaskResult/SessionSnapshot）
         core/events.py（Event 信封 + token/tool_call/approval_request/task_state/session_state）
调度层   core/task_graph.py（DAG：依赖/批次并发/重试/超时/断点续跑）
         core/session_manager.py（多会话托管/隔离/HITL 挂起/快照恢复/跨设备 epoch）
分发层   core/event_bus.py（asyncio 发布订阅：通配/背压/异常隔离/replay）
装配层   core/superagent_runtime.py（模式 off|dag|sessions|full，XLLY_SUPERAGENT_MODE）
展示层   cli/tui_monitor.py（三区大屏 + 纯函数渲染）、cli/tui_monitor_view.py（/monitor 接线）
         cli/superagent_cmd.py（xlly superagent / /superagent 启动路径）
HTTP 层  server/routes_superagent.py（sessions/status/approve/restore/events/stream）
         server/superagent_service.py（专用 loop 线程 + EventBus→SSE 桥）
```

- 数据只经事件总线扇出；渲染/控制台/HTTP SSE 都是订阅者，运行时不 `print`。
- 快照为纯 JSON，写入沿用 `utils.io` 原子写；坏文件改名 `.corrupt-<ts>`。
- 审批只在触发它的会话协程上挂起；`pending_approvals` 仅在进程内有效，
  HTTP 响应显式标注 `process_scoped`。
- 该内核默认 `full`；显式设为 `off` 时拒绝启动，不静默跳过。

## 3. 一次本机请求

1. 界面提交文本 → `client/api.py` 或本地 `App.submit`。
2. 服务端 `/v1/chat` 建 turn，`server/routes_chat.py` 调 `agent/loop.run_agent`。
3. `run_agent` 组装稳定 system prompt（`agent/prompt.py`）+ 运行时快照 + 项目规则（`agent/project_rules.py` 加载 AGENTS.md 家族）；复杂任务在追加 user 消息前先走 `agent/self_orchestration.py`（理解→规划→执行→验收→修复），简单任务继续 react。
4. 模型返回工具调用 → `tools/registry.execute` → 工具实现。
5. 工具结果进入上下文/历史；`agent/context.py` 负责压缩与预算。
6. 事件通过 SSE/轮询回到界面；TUI 用 `tui_app` 渲染，WebUI 用 `/v1/*`。

## 4. 分布式请求

- 入站：对端 → `/v1/agents/lang/*` → `agents_lang/guard`（时间窗/重放/限流）→ `protocol.load` → 签名/TLS 校验 → `service` 处理 `task`/`handoff` 等。
- 出站：`peer_*` / `arch/fleet` → `agents_lang/transport` → 对端 HTTP(S)。
- 默认关闭：`discovery=off`、`ARCH_FLEET_PEERS=""`、`GOAL_REMOTE_STEPS=0`；失败要如实降级并写清原因，不静默伪装成功。
- 详见 `docs/ai/DISTRIBUTED.md`。

## 5. 平台边界

- 所有 shell/后台进程/探活/杀进程/重启/打开路径/唤醒锁差异在 `platforms/base.py` 和四个 adapter。
- 业务代码禁止写 `if platform.system()` 或平台命令字面量。
- 无法识别平台 → `UnsupportedPlatformError`，明确报错。

## 6. 数据根

优先级：`XLLY_DATA` > `XLLY_ROOT` > 测试根（`XLLY_TEST_ROOT`/`~/.xlly_test_harness`）> 便携树 `data/` > `~/.xlly_harness`。
测试必须使用隔离数据根；不要污染真实 `data/`。

## 7. 会话标题（自动命名）

- 会话文件名是稳定标识（如 `chat-1020-0820`），不因自动命名而重命名。
- 每个工作区有 `_titles.json` 侧车：`name -> title`；标题是给三界面显示的可读名。
- 第一轮对话由服务端从**第一条用户消息**自动提取标题（`storage/sessions.title_from_text`），不额外调用模型、不增加会话成本；已有会话首次列列表时按首条用户消息惰性补齐。
- `rename_session` 是明确的手动命名意图：标题跟新名字走；删除会话同步清理标题。
- `/v1/sessions`、`/v1/workspaces` 的 `sessions_meta` 均带 `title`；CLI/TUI/WebUI 优先显示 title，切换/重命名/删除仍使用稳定 name。

## 8. 已知结构性问题

> **行数口径（2026-11-10）**：本节的“当时”数字保留历史；当前实测一律标注 `@31647725`，
> 且以 `tests/code_budget_test.py` 的门禁为准（该门禁函数长度按 `end_lineno - lineno`，
> 不含 `def` 行，故物理 121 行在门禁口径下读作 120）。文档数字漂移不等于超线。

- `tui_loop.py` **1025 行**（`@31647725` 实测；2026-10-27 第二十五刀后**首次 ≤1200**；文件/收藏/图片/
  doctor 迁入 `tui_files`，工作区/会话迁入 `tui_workspaces`，共享 helper 下沉
  `tui_common`，对话框簇迁入 `tui_dialogs`，命令目录/面板迁入 `tui_commands`，
  信息面板迁入 `tui_panels`，命令执行/回显迁入 `tui_cmdrun`，
  帧循环/主循环迁入 `tui_render`，主题/模式/预设/思考/架构迁入 `tui_prefs`，
  终端外设/编辑器/语音/Vim 迁入 `tui_console`，按钮与弹层迁入 `tui_popups`，
  配置读写/设置页导航迁入 `tui_cfg`，唯一按键入口迁入 `tui_keys`，
  输入框/历史/shell 迁入 `tui_composer`，会话操作迁入 `tui_session_ops`，
  复制/全文查看迁入 `tui_copy`，视口开关并入 `tui_view`；
  按钮/命令登记与四个 helper 下沉 `tui_catalog` / `tui_common`，
  拆出的 mixin 不再反向 import `tui_loop`；
  **第二十六刀**：`tui_app.py` 4284 → **159 行**（当时；`@31647725` 实测 164）（模块级函数 145 → 0），
  渲染实现按域拆成 15 个叶子 view 模块（`tui_state` / `tui_text` /
  `tui_sanitize` / `tui_toolcard` / `tui_composer_view` / `tui_msgview` /
  `tui_dlgview` / `tui_panelview` / `tui_layout` / `tui_footer_view` /
  `tui_sidebar_view` / `tui_home` / `tui_popup_view` / `tui_hit` / `tui_frame`），
  `tui_app` 只做同名重导出；启动入口迁 `tui_entry`，消除
  `tui_app ↔ tui_loop` 导入环；`config_loader.py` **1064 行**（当时；`@31647725` 实测 1153）
  （数据表 → `config_data`，预设逻辑 →
  `config_presets`，第二十七刀）均已达 ≤1200）；
  `config.py::apply` **35 行**（当时；`@31647725` 物理 50 行 / 门禁口径 49）
  （第三十八刀：厂商 / agent 前段 / 后段 / 权限预算 /
  热加载 / 预设基线六段 helper，加原有五段，全部 ≤120 且各自带完整 `global`）；
  `agent/loop.py` **1168 行**（当时；`@31647725` 实测 1199，≤1200；事件/IO → `agent/turn_io.py` 472，思考闸门 →
  `agent/guards.py` 178，消息卫生 → `agent/msgctx.py`；第二十八刀），
  `run_agent` **119 行**（当时；`@31647725` 物理 121 / 门禁口径 120；第三/四刀：模型请求/收尾闸/工具段/预算/治理/步数闸/
  重连/记账各自 ≤120 helper；A2 的 ≤300 与 A3 的 ≤120 均达标）；
  `cli/slash_commands.py::_slash` **115 行**（当时；`@31647725` 物理 121 / 门禁口径 120；第三刀：18 个命令族 helper 全 ≤120；
  `_agents_command` 502 → **43**，7 个子命令 helper；长函数基线 51 → **47**）；
  TUI 拆模块仍在进行（设置中心 `_open_slash` 已进 `tui_settings`，MCP 管理已进
  `tui_mcp`，回退/回滚时间线已进 `tui_rewind`，后台任务面板已进 `tui_jobs`，
  `/diff` 审查已进 `tui_diff`，`_open_statusline` 已迁 `tui_status`；
  行数棘轮见 `tests/tui_module_split_test.py`，只降不升）。
- 182 条去重路由（`@31647725` 复核，口径同 `ai/FACTS.md`；旧记 150 条）无机器清单；`docs/ai/API.md` 由 AST 生成，下一步应把路由表收敛为运行时 manifest
  （0.44.2 已落 `scripts/route_audit.py`，待 `--write` 生成 `server/routes_manifest.json`）。
- WebUI 三套实现并存；当前启动器指向外部 saas，内部 `web/static`、`webapp` 已定为 legacy（保留、不再作为官方入口，见 `docs/architecture/interfaces.md` legacy 清单）。【已更正 2026-11-08：旧句称"需在 0.35 明确保留/删除"，该决策已在 0.38 标弃用完成】
- 安全现状：262 条敏感项已移出 Git 索引（D4，2026-10-23）；历史提交仍含旧数据、密钥轮换未执行——见 `docs/security/SECURITY.md`。
# TUI ↔ Claude Code 差距（2026-10-20 对照）

口径：以 Claude Code 的交互功能/界面为参照，记录**已补**与**仍缺**。

## 本轮已补（原生视图，不再靠 CLI 文本回显）

| Claude Code | TUI 实现 |
|---|---|
| `/context` 上下文构成 | 设置中心/`/context`：占用条、用户/助手/思考/工具字符构成 |
| `/cost` token/花费 | `/cost`：prompt/completion/cache/花费/上下文/会话模型 |
| `/todos` 任务清单 | `/todos`：计划/任务（✓○）/队列一屏 |
| `/rewind` 回退检查点 | `/rewind`：列历史用户消息，选一条回退到它之前；尾巴存 redo 留档，`/redo` 可恢复；**只撤对话，文件不回滚**（后端 `/v1/sessions/rewind`） |
| `/permissions` 权限模式 | `/permissions`：手动/自动/全权三档，选中即写 `permission.level` |
| `/theme` 主题 | `/theme` 原生切 dark/light |

## 仍缺（按优先级）

1. **Plan 模式的界面化**：后端有 `/plan /approve /reject`，TUI 目前只能通过命令回显看到计划，
   没有"计划待审批"横幅/审批按钮/模式指示。
2. **权限/编辑模式常驻指示与快捷切换**：状态行只显示 `权限:自动`；没有 Claude Code 的
   Shift+Tab 循环模式（TUI 的 Shift+Tab 已用于 Agent 架构）。
3. **Vim 编辑模式**（`/vim`）：composer 只有 emacs 风格编辑键。
4. **图片/附件直传**：只支持文本粘贴与 `@文件` 路径；没有剪贴板图片、图片预览缩略。
5. **子 agent / Task 树**：子 agent 输出内联在对话里，没有任务树/切换视图。
6. **Hooks / MCP 管理 UI**：只能经由 CLI 命令透传。
7. **statusline 自定义 / output-style**：footer 与状态行固定。
8. **自动压缩指示**：服务端会按阈值压缩，但 TUI 没有"即将自动压缩"的仪表/提示。
9. **/resume 回放**：TUI 会话面板可切换，但不回放最近几轮。
10. IDE 集成（`/ide`、diff 在编辑器打开）不属于终端 TUI 范围。

## 验证

- T61：`/context /cost /todos /rewind` 视图与回退调用；
- T62：`/permissions` 写配置、`/theme` 原生切换；
- 后端 `/v1/sessions/rewind` 实测：5 条 → 3 条，redo 留档生成，探测会话已清理；
- `tui_app_test` / `tui_render_test` 全绿。
## 本轮已补（2026-10-20 续）

- **Plan 模式界面（第一版）**：每 5 秒轮询 `/v1/plan/pending`；有待批准计划时在
  composer 上方显示「⌁ 计划待批准」面板：目标 + 计划摘要（最多 3 行）+
  `[ 批准执行 ] [ 放弃 ]` 按钮。
  - ←→/Tab 切换，Enter 批准/放弃，Esc 暂时收起（同一计划不再重复弹）；
  - 鼠标可直接点按钮；
  - 批准/放弃通过 CLI 命令层 `/approve` `/reject` 在本地进程执行（与 TUI 共用 mode_state），
    命令后台跑、界面不卡。
- 仍缺：计划模式**常驻指示**（当前只在待批准时出现）、批准后执行进度面板、
  远程后端场景下 approve 只在连接端本地数据根生效（尚无服务端 approve 接口）。
## 本轮再补（2026-10-20 第 2 轮）

- **计划模式常驻指示**：`/v1/plan/pending` 增加只读的 `history/updated` 字段；
  TUI 每 5s 同步 `st.plan_mode`（modes/phase/goal/steps/history），
  composer 状态行追加 `计划(执行中)` / `计划(待批)` / `团队` 等 chip。
- **计划执行进度面板**：非待批准但 phase ∈ {planning,executing,paused} 时，
  composer 上方显示「⌁ 计划执行中 · 目标 / 共 N 步 / 最近两条模式历史」；
  状态回到 idle/done 自动收起。
- 测试：T64（执行中面板/状态行 chip/待批 chip/结束后清除）；两套 TUI 测试全绿。
- 仍缺：批准后的**逐步进度百分比**（mode_state 只有 history 文本，没有 step 计数）、
  远程后端 approve（仍在本机 CLI 命令层执行）、Vim/图片附件/子 agent 树等。
## 本轮再补（2026-10-20 第 3 轮）

- **自动压缩提示**：`compact` 事件不再当普通 note：显示「上下文已自动压缩（模型摘要）：
  82.5% → 40.1% · 省 12000 字符」，并同步 `ctx_ratio`；压缩后重置警告状态。
- **上下文接近上限提醒**：`refresh_status` 发现占用 ≥80% 时只提醒一次
  （「接近上限会自动压缩，也可现在 /compact」），回落到 <70% 后再次接近会重新提醒；
  footer 的占用条本身按绿/黄/红变化。
- 测试：T65（压缩前后提示、ctx 同步、接近上限只提醒一次、回落重置）；两套 TUI 测试全绿。
## 本轮再补（2026-10-20 第 4 轮）

- **`/resume` 回放**：会话列表切换后现在会调用 `_reload_history()`，把目标会话最近历史
  载入对话区（之前只清空、显示「已切换」，等于没有回放）；`/resume` 输入直接打开会话列表。
- 会话列表本身已显示当前标记与消息条数，可输入筛选、Ctrl+F fork、Ctrl+R 重命名、Del 删除。
- 测试：T66（切换后载入旧问题/旧回答、/resume 打开列表）；两套 TUI 测试全绿。
- 仍缺：子 agent/Task 树、Vim 模式、图片附件、Hooks/MCP UI、statusline/output-style、
  计划逐步百分比、远程后端 approve。
## 本轮再补（2026-10-20 第 5 轮）

- **Vim 编辑模式（常用子集）**：`/vim` 或设置中心「Vim 模式」开关，写 `ui.vim_mode`；
  - 普通模式：`h/l`（←→）移动、`0/$` 行首行尾、`i/a/I/A` 进入插入、`x` 删字符、`D` 删到行尾；
  - 插入模式：正常输入，`Esc` 回普通模式；composer 状态行显示 `VIM:N` / `VIM:I`。
  - 这是常用键子集，不含 visual 选区、寄存器、undo/redo、动作计数等完整 Vim 功能。
- 测试：T67（开关写配置、h/l/0/x/i 插入/Esc/A 行尾、状态行 VIM、再次关闭）；两套 TUI 测试全绿。
- 仍缺：子 agent/Task 树、图片附件、Hooks/MCP UI、statusline/output-style、
  计划逐步百分比、远程后端 approve。
## 本轮再补（2026-10-20 第 6 轮）

- **任务/子代理树 `/tree`**：一屏汇总
  - 计划目标；
  - 任务（✓/○）；
  - 队列；
  - 子代理/后台活动（`/v1/activity` 的 subagent/task_* 最近 6 条）；
  - 编队 peers（`/v1/agents/lang/roster`：名字 · role · 地址）。
- 直接输入 `/tree` 或命令面板选择；对话框可筛选/滚动/鼠标点选。
- 说明：这是**聚合视图**，不是 Claude Code Task tool 的逐子代理 transcript 下钻；
  子代理本身仍以活动流文本形式提供。
- 测试：T68（计划/任务/队列/子代理/编队、输入 /tree）；两套 TUI 测试全绿。
- 仍缺：图片附件、Hooks/MCP UI、statusline/output-style、计划逐步百分比、远程 approve。
## 本轮再补（2026-10-20 第 7 轮）

- **图片附件（Claude Code 图片粘贴的 TUI 版）**：
  - `/pick image` 选中的图片不再插入 `@路径`，而是读成 data_url 附加到下一条消息；
  - `client.chat(text, images=[...])` 直接走 `/v1/chat` 已有的 images 多模态通道；
  - 状态行显示 `图片×N`；`/images` 查看待发送图片并可清空；
  - 限制：单条最多 4 张、单张 ≤8MB、仅图片类型；
  - 只有图片没有文字也能发送（发空文本 + images）。
- 测试：T69（图片过滤/附加/状态行/随消息发送/清空/纯图片发送）；两套 TUI 测试全绿。
- 仍缺：PDF/音频等非图片附件、Hooks/MCP UI、statusline/output-style、计划逐步百分比、
  远程 approve。
## 本轮再补（2026-10-20 第 8 轮；另修鼠标命中）

- **自定义 footer `/statusline`**（Claude Code statusline 的模板版）：
  - `/statusline {model} · {ctx_pct}% · {branch}` 设置模板，写配置 `ui.statusline`；
  - 占位符：`{cwd} {branch} {model} {session} {ctx} {ctx_chars} {ctx_pct} {tokens}
    {cache} {cost} {perm} {arch} {mode} {vim} {queue} {hint} {time}`；
  - `/statusline reset` 恢复默认；未知占位符原样保留；无参数把光标放到 `/statusline ` 后；
  - 说明：不支持 Claude Code 那种"运行外部命令作为 statusline"，只做模板展开。
- **鼠标命中修复**：新增 `_panel_rows()` 统一底部面板行数，ask/plan/中央设置面板的
  点击几何与渲染同步；T70 覆盖叠加面板场景；启动时按终端实际 `_mouse_on` 提示。
- 测试：T71、T70；两套 TUI 测试全绿。
- 仍缺：Hooks/MCP 管理 UI、计划逐步百分比、远程后端 approve、PDF/音频附件。
## 本轮再补（2026-10-20 第 9 轮）

- **权限档位快捷键**：leader 面板新增 `p`（Ctrl+X 然后 p），循环
  手动 → 自动 → 全权 → 手动，写 `permission.level`，提示当前档位；
  composer 状态行原本就显示 `权限:手动/自动/全权`。
- leader 面板仍可直接按字母执行，也可 ↑↓ + Enter。
- 测试：T72；两套 TUI 测试全绿。
- 仍缺：Hooks/MCP 管理 UI、计划逐步百分比、远程后端 approve、PDF/音频附件。
## 本轮再补（2026-10-20 第 10 轮）

- **`/mcp` MCP 服务器盘点**（只读）：显示 `mcp.enabled`、每个 server 的 name/command/args
  或 url；未配置时提示 `config.toml [mcp] servers`；注明工具在后端启动时注册、改配置需重启。
- **`/doctor` 健康检查**（Claude Code /doctor 的 TUI 版）：后端连接、模型、会话、权限、
  架构、鼠标、Vim、上下文占用、Python 版本、磁盘可用/总量、数据根。
- 两条命令都可直接输入或从命令面板选择；测试 T73。
- 仍缺：Hooks 管理 UI（xlly 没有对应配置面）、计划逐步百分比、远程后端 approve、
  PDF/音频等非图片附件。
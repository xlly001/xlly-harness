# TUI ↔ CLI 命令对齐（2026-10-20）

目标：**CLI 有的，TUI 都要有**（本文件的口径与验收方式）。

## 单一事实源

CLI 命令清单来自 `cli/help_text.HELP`，由 `cli/completion.load_commands()` 解析成
（命令列表 + 说明）。TUI 的命令面板 `_cli_catalog()` 直接调它，**不手写第二份清单**：
- 89 个 `/命令`（含别名 `/q` `/quit` `/r` `/reason` 等）逐个进面板；
- 说明也用同一份 `desc`（过长截断显示）；
- 面板另有约 45 条常用子命令（`/models use|all|fetch|add|rm|providers`、
  `/task save|load|list|rm`、`/rag …`、`/ckg …`、`/plugin …`、`/batch …`、
  `/log …`、`/team status|resume|reset|stop`、`/goal status|ledger|stop|resume`、
  `/arch reset`、`/agents …`、`/vault …`）。

验收：`tests/tui_app_test.py` T46 断言
`completion.commands()` 里**每一个**命令都在 TUI 面板里（缺一个就报错）。

## 入口

- composer 右侧文字按钮 **命令** → CLI 命令面板（可输入筛选、↑↓、Enter）；
- 设置中心「命令 → 全部 CLI 命令…」同一入口；
- 直接输入 `/xxx`（或裸命令 `xxx`，与 CLI 的 `is_command_line/normalize_command` 同源）；
- `Ctrl+X` which-key 仍是快捷键面板，二者不混。

## 执行方式（三层）

1. **TUI 原生视图**（不把 CLI 文本倒进对话）：
   `/status`→状态摘要、`/config`→配置面板、`/models` `/model`→模型选择、
   `/sessions`→会话列表、`/new`→新建、`/pick`→文件引用面板、
   `/menu`→命令面板、`/setup` `/settings`→中央设置面板、
   `/help`→完整 CLI 帮助文本（进对话区）、`/quit|/q|/exit`→退出。
2. **需要参数**：选中后把 `/cmd ` 填进输入框，补参数回车执行。
3. **直接执行**：其余命令走 `slash_commands.run_command_capture`，输出逐行进对话区；
   `/clear /reload /restart /fix /rollback /plugin` 先弹确认框。

## CLI 独有交互在 TUI 的映射

- 输入末尾 `??` / `？？`：TUI 也生效（`_opt_marker` + 后台优化线程；失败按原文发送）。
- 裸命令（`sessions` ≡ `/sessions`）：TUI submit 先走 `normalize_command`。
- `/setup` 的终端问答菜单：TUI 换成中央设置面板（同一份配置后端）。
- `/voice`：需要终端录音，TUI 如实提示不可用（不静默失败）。
- `xlly run/sessions/switch/version/help/tui` 这类**终端子命令**不进 TUI 面板
  （它们是进程入口，不是交互命令）。

## 已知限制

- 需长耗时的命令（`/models fetch`、`/test`、`/ckg build`、`/batch run`…）在 TUI 里
  同步执行，期间界面忙（CLI 同样阻塞；后续可改成后台任务+进度）。
- 命令输出进对话区（保留全文，可复制），没有单独的命令输出分页视图。

## 验证

- T46：面板存在、89 命令全覆盖、子命令、参数预填、`/models` 原生、`/clear` 确认、裸命令、按钮存在。
- T47：`??` 优化成功发优化版、失败按原文发、全角？？、只输入标记不触发。
- `tui_app_test` / `tui_render_test` 全绿。
## 完成度（2026-10-20 · 第 8 轮收口）

交互式 CLI 能力已全部在 TUI 里可用，验证方式以测试为准：

- **命令**：`completion.load_commands()` 的 89 个 `/命令` 全部进 TUI 命令面板（T46 断言全覆盖），
  需参数的命令先填输入框、原生命令走 TUI 视图、破坏性命令先确认。
- **输入**：↑/↓ 输入历史（跨会话 `cli_history.txt`）、Ctrl+R 反向搜索、`??/？？` 提示词优化、
  多行编辑、Ctrl+W/Alt+B 等词级编辑、Ctrl+L 清屏、粘贴折叠。
- **执行**：非原生命令后台线程跑、长输出可滚动视图（分页/复制全部）。
- **状态**：composer 状态行显示模型/权限/架构；leader a 后台活动；侧栏活动区。
- **会话**：重命名/删除/fork/compact/undo/redo/导出/时间戳/模型收藏/F2、Shift+Tab 架构循环。
- **语音**：`/voice` 在装有 Termux API 的环境调用 CLI 同款 `voice_session`；没有则如实提示。
- **渲染**：助手正文 = CLI BodyStream；工具结果 = CLI `result_lines`；diff 删红/加绿；
  对话框鼠标可点；composer 右侧按钮可键盘聚焦。
- **不在 TUI 面板里的**：`xlly run / sessions / switch / version / help / tui` 这些**终端入口子命令**
  ——它们是进程入口而不是交互命令，继续在终端里用（对应能力在 TUI 内是会话面板/状态视图）。

测试覆盖：`tests/tui_app_test.py` T1–T57、`tests/tui_render_test.py`、`tests/cli_ui_spec_test.py`，
以及 CLI 命令清单一致性（T46）。真实终端最终观感仍需用户在目标终端确认。
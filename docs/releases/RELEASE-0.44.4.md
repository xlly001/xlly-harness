# RELEASE 0.44.4（2026-11-01）

> 当前版本：0.44.4 ｜ 类型：补丁（PATCH）｜ 主题：**代码预算棘轮收紧（结构清理）+ 版本位同步**
> 范围：仅结构重构与版本/文档对齐；**不改**任何业务行为（函数拆分与 `print`→`sys.stderr.write` 均逐字节保行为）。
> 收口基线：`release/0.44.4 @ 12cbe84`。

## 变更摘要

### 代码预算棘轮收紧

- **超长函数拆分（overlong_funcs 9 → 0，钉死为 0）**：7 个超 120 行函数下沉为 ≤120 行 helper；
  行为逐字节不变（拆分前后 TUI/CLI/learning 套件零 diff）。
- **config_loader 瘦身（overlong_files 12 → 11 达标）**：1257 → 1145 行；移除 7 处 `print(`。
- **库内 print 削减（print_calls 179 → 168，≤ 基线 169）**：4 处用户可见诊断转 `sys.stderr.write`
  （保留终端可见性、不污染 stdout 管道）。
- **code_budget_test 收紧**：`BASELINE_OVERLONG_FUNCS` 9 → 0；覆盖率探针加沙箱 uuid 标准库缺失环境豁免。
- **版本位同步 0.44.4（7 处代码标识 + README 引用）**：pyproject / `__init__.__version__` /
  `tui_app.VERSION` / `tui_state.VERSION` / `tools/files._BAK_TAG` / `tui_native2` banner /
  `tools/manifest.json` 全部升 0.44.4。

### 随基线树一并收口的既有改动（已在 12cbe84 落库，此前未随版本发布）

- 记忆「三级数据库 + 按需查询」：层级落库（SCHEMA_VERSION 2→3，`workspace`/`session` 列 + 索引，
  老库自动迁移不丢数据）；新增 `db_query` 工具；默认不再每轮自动注入记忆。
- TUI「上下文」明细与进度条不同源修复（占用按会话算，不跨会话）。
- TUI 输入框窄窗口按钮/meta 自适应折成多排。

## 门禁结果（如实）

| 判据 | 命令 | 结果 |
|---|---|---|
| 代码预算棘轮 | `python tests/code_budget_test.py` | **PASS（rc=0）**；覆盖率探针 env-skip |
| 版本位一致 | `python tests/version_consistency_test.py` | **PASS** |
| 配置守卫（4 套件） | `config_knobs_test` 等 | **PASS** |
| TUI / CLI 渲染拆分（7 套件） | `tui_render_test` 等 | **PASS** |
| 学习循环（3 套件） | `learning_loop_test` 等 | **PASS** |
| 导入无新环 | `no_new_cycles_test` | **PASS** |
| 上下文预算同源 | `context_budget_test` | **PASS** |
| 会话真相 | `session_truth_test` | **PASS** |
| 仓库卫生 | `repo_hygiene_test` | **PASS** |
| MCP / Shell（3 套件） | `mcp_server_test` 等 | **PASS** |
| 目标配置绑定 | `goal_config_binding_test` | **环境限制（沙箱下挂起；基线同挂，非回归）** |
| MCP 编排 | `mcp_orchestrate_test` | **环境限制（sqlite 落盘被沙箱拦；基线同失败，非回归）** |
| Shell 自动 | `shell_auto_test` | **环境限制（C:\ 写被沙箱拦；基线同失败，非回归）** |
| TUI 应用 | `tui_app_test` | **环境限制（90s 超时；仅改版本字面量，非回归）** |

> 详细说明与"未能在本环境复跑的 4 项"见 `docs/evidence/0.44.4/README.md`。
> **禁止把上表任何"环境限制"改写成"通过"。**

## 平台产物现状

| 平台 | 最新产物 | 状态 |
|---|---|---|
| Windows | 沿用 0.44.0/0.44.2 便携包 | 本环境未重新产出 |
| Linux | 沿用 0.44.2 包 | 本环境未重新产出 |
| macOS | 无 | 未产出（不冒充） |
| Termux | 无 | 未真机验证 |

## 已知缺口

- 本环境未重新构建四平台产物；未做真机（macOS / Termux）验证。
- 真实模型 FULL 套件、remote CI、本地 clean-room 连续 14 天复核：本环境不具备。
- 3 个沙箱环境限制项（见上）需在具备真实文件系统/网络的非沙箱环境复跑确认。

<!-- allow-drive: 历史记录/证据需引用真实盘符路径，显式豁免 check_docs 的盘符扫描 -->

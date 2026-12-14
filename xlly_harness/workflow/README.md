# `xlly_harness/workflow` —— 工作流引擎：多步 DAG 编排 + 重试/持久化

> 人工维护：2026-10-20（sec-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

把「多步任务」定义成有依赖的步骤图，按拓扑层执行，每步可以是工具/agent/通知/shell/等待/分支，
并持久化运行结果。**边界**：引擎只做「编排 + 执行 + 记录」；步骤实现委托 `actions.run_action`，
具体工具仍走 `tools.registry.execute`（权限闸门照常生效）。

## 关键文件

| 文件 | 行数 | 作用 |
|---|---|---|
| `engine.py` | 231 | 拓扑分层、步骤执行/重试、`WorkflowRun`、`run_workflow()`、`list_runs()` |
| `store.py` | 111 | 工作流定义存储 `<数据根>/workflows.json`（RLock + 原子写） |
| `actions.py` | 104 | 动作分发：`_tool`/`_agent`/`_notify`/`_shell`/`_wait`/`_branch` |
| `nlp.py` | 61 | 中文自然语言 → 工作流定义 |
| `model.py` | 58 | 数据模型：`Step`（depends_on/retry/on_error/timeout）、`Workflow` |

## 入口与数据流

- 触发：`server/routes_webui.py`、`mcp/server.py`（resources 里列 workflows）、旧 `web/server.py` 调用
  `engine.run_workflow`；也可被事件动作调用。
- 执行：`_topo_layers()` 分层（`engine.py:70-87`，循环依赖直接 `ValueError`）→ 逐层 `_run_step`
  （`engine.py:90-109`，`on_error=retry` 时按 `step.retry` 重试）→ `_persist_run` 落盘。
- 变量：`ctx.resolve_deep(step.params)` 支持步骤间引用（如 `{{step1.output}}`）。

## 依赖方向（实测 import）

- 被谁 import：`server/routes_webui.py`、`mcp/server.py`、旧 `web/server.py`。
- 本目录 import：`config`、`logger`、`quiet`；动作层延迟 import `tools.registry`/`agent`。

## 相关测试

无同名专用套件（实测 `tests/*workflow*` 为空）；相关保障在 `tests/atomic_write_test.py`（存储原子写）、
`tests/subprocess_timeout_guard_test.py`（动作子进程超时）。改引擎请补拓扑/重试用例。

## 坑 / 注意事项

- **动作可执行 shell/agent**（`actions.py` 的 `_shell`/`_agent`）：工作流定义来自 `<数据根>/workflows.json`
  与 HTTP/事件入口，等于可编排的执行面。新增「写定义」入口必须过权限/审计。
- 步骤输出被截断到 1000 字符（`engine.py:61-67`）；需要完整输出的场景别靠工作流结果回传。
- 循环依赖抛 `ValueError`（`engine.py:82-83`），不是静默跳过；图定义错误会导致整次 run 失败。
- `store._path()` = `config.ROOT_DIR/workflows.json`（`store.py:14-15`）；读坏文件会改名 `.corrupt-*`
  再回空库（`store.py:18-30`），别把「工作流全没了」当成代码 bug。
- 与 `events/` 的区别：events 是「发生了什么→触发一次动作」；workflow 是「多步 DAG」。别重复造。

## 维护提示

新增动作类型：同时加 `actions.py` 分发、`model.py` 的 action 合法值、并补超时（`run_action(timeout=...)`）；
跑 `python tests/run_quick.py`；改存储后跑 `scripts/gen_ai_docs.py --write` 同步文档数字。

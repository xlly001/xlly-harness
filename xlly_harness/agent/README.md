# `xlly_harness/agent` —— Agent 主循环、上下文治理、提示词与回合快照

> 人工维护：2026-10-20（arch-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

一句话：**一个回合的思考—调工具—观察循环**（`run_agent`）及其上下文/提示词治理。
边界：不实现工具（`tools/`）、不做 HTTP/鉴权（`server/`）、不选架构（`arch/` 是它之上的编排层）、不持久化（`storage/` 通过调用方接线）。

## 关键文件（15 个模块，本表列主要 12 个）

| 文件 | 行数 | 作用 |
|---|---|---|
| `loop.py` | 1,168 | Agent 唯一内核入口；`run_agent()` 在 `:958`（含自编排分流） |
| `text_signals.py` | 163 | 纯文本/用量信号：`usage_tokens`/`claims_done`/退化检测（0.44.2 从 loop 抽出） |
| `context.py` | 1,111 | 上下文占用估算→审计→清理→折叠（P1：`importance()` 打分 + 折叠先保结论行）→压缩 |
| `prompt.py` | 816 | system prompt 构造（`build_system_prompt` `:148`，577 行） |
| `turn_snapshot.py` | 370 | 每轮文件快照与回滚（针对用户代码） |
| `parallel_tools.py` | 307 | 并行工具执行器（`tool_timeout` 真正生效） |
| `compact.py` | 264 | 历史压缩：保留最近对话 + 摘要早期历史 |
| `self_orchestration.py` | 885 | 单机自编排：理解→规划→执行→验收→修复；`run_agent` 内核分流；T1/T2 trace/journal |
| `project_rules.py` | 230 | AGENTS.md 家族规则发现/加载 |
| `noise_filter.py` | 122 | 冗余日志过滤 |
| `kernel/` | 4 文件 | 规划/重试/反思内核（monkey-patch 到 loop，详见子目录 README） |
| `__init__.py` | 1 | 包初始化 |

## 入口与数据流

- 入口：`loop.py:958 run_agent()` ← `server/routes_chat.py:252`、`mcp/server.py:73`、`cli/voice_loop.py:74`、`scheduler` 队列 `queue.py:109`、`agents/orchestrator.py`、子 agent。
- 向下：`llm/client.py`（模型调用）→ `tools/registry.execute`（经 `parallel_tools.py:123`）→ `context.py/compact.py`（预算/压缩）→ `prompt.py`（下一轮）。
- 内核分流：`run_agent` 在追加 user 消息前调用 `self_orchestration.should_take_over()`；
  复杂任务走 `run_self_orchestrated()`（内部每步仍调 `run_agent`），简单任务继续 react。
  这是唯一运行时分叉，不是第二条入口。
- 补丁点：`loop.py:15 from . import kernel` + `loop.py:1761 kernel.auto_patch()`；`loop.py:1772-1774 memory.user_model.auto_patch()`。

## 依赖方向（实测 import，含函数体内延迟 import）

- 出：`quiet` 40（延迟 34）、`tools` 12（延迟 11）、`config` 9（延迟 5）、`state` 7（延迟 6）、`safety` 6（全延迟）、`logger` 5（全延迟）。
- 入：`agents_lang` 33、`cli` 32、`tools` 20、`arch` 20、`server` 19、`goal_mode` 15、`agents` 10 —— 它是被最多目录依赖的核心之一，改动影响面大。

## 相关测试（tests/）

`behavior_test.py`、`compact_noise_test.py`、`self_orchestration_test.py`、`p1_split_semantics_test.py`、`resume_journal_test.py`、`p0_regression_test.py`、`metering_test.py`、`token_meta_test.py`、`subagent_parity_test.py`、`turn_snapshot_test.py`、`tool_timeout_test.py`（另 `agent/kernel` 由 `arch_reflexion_test.py` 覆盖）。

## 坑 / 注意事项（带 file:line）

- **`run_agent` 仍是约 880 行的上帝函数**（`loop.py:693`）：改行为前先想清楚走哪个分支；不要在里面加新职责（应下沉到 `parallel_tools`/`context`/`text_signals`）。
- **kernel/user_model 是 monkey-patch 接入**：`kernel/__init__.py:4-18` 记录了"import 时 auto_patch 导致整层静默 no-op"的真实事故；`loop.py:1773` 的 user_model patch 失败只 `_qnote`（默认静默）。
- **静默吞异常点**：`turn_snapshot.py` 4 处、`context.py` 2 处、`noise_filter.py` 1 处（严格口径）。
- 数据根一律 `config.ROOT_DIR`，不要写死 `~/.xlly_harness` 或盘符。
- `run_agent(interactive=False)` 会在开头 `clear_hook()`（`arch/base.py:147` 注释）——包装它时要显式传参，别依赖默认。
- `self_orchestration.py` **不自带 ReAct 循环**：每一步都调 `run_agent`；已收口到
  `run_agent` 唯一内核入口（所有界面/队列/远程任务都经过它）。便携 data 根
  （启动器）默认 `auto`，库/测试默认 `off`；模式前缀 / 图片 / 显式架构传
  `orchestrate=False`。改这里前先跑 `tests/self_orchestration_test.py`，并确认递归保护生效。

## 维护提示

- 改 `run_agent` 签名/行为：至少跑 `behavior_test.py`、`p1_split_semantics_test.py`、`subagent_parity_test.py`；`arch/` 层通过注入 `runner/loop` 调用它，签名变更要同步 `arch/base.py:307-330`。
- 新增补丁必须幂等且失败可见（返回 False 要上报，不要 `except: pass`）。
- 一次回合相关的持久化（快照/续接）看 `turn_snapshot.py` 与 `boot/resume.py`。

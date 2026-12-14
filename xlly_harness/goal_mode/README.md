# `xlly_harness/goal_mode` —— `/goal` 不限步自主目标：状态机 + 熔断 + 证据门 + 账本

> 人工维护：2026-10-20（arch-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

一句话：把"一个大目标"跑成**带状态机/熔断/目标级验证/不限步循环**的自主执行，并留下可审计的账本与取证包。
边界：不实现执行原语（在 `agents/autopilot`）与工具；远端步骤默认 0（分布式默认关）。

## 关键文件（11 个模块，本表列主要 10 个）

| 文件 | 行数 | 作用 |
|---|---|---|
| `engine.py` | 1,924 | 引擎：`run_goal()` `:800`、`resume_goal()` `:1067`、`run_selfdrive()` `:1449`、`understand()` `:126`、证据门 `:215-428`、`_run_selfdrive_impl` `:1506`（419 行） |
| `ledger.py` | 822 | 每次 run 的账本（token/重试/manifest/start/end） |
| `state.py` | 464 | 目标状态机持久化（`:127/:246` 两处 BaseException 兜底） |
| `sandbox.py` | 387 | 工作区沙箱（`GOAL_SANDBOX_ROOT`，默认关） |
| `evidence.py` | 350 | 证据收集/校验 |
| `runlog.py` | 298 | run 日志（可验证链） |
| `bundle.py` | 254 | 取证包导出 |
| `guard.py` | 240 | 熔断/预算守卫 |
| `policy.py` | 197 | 策略（自续/远端/严格取证开关） |
| `timeline.py` | 157 | 时间线视图 |

## 入口与数据流

- 入口：`/goal <目标>` 前缀 → `cli/slash_commands` → `engine.run_goal()`；`/goal resume` → `resume_goal()`；`server/routes_mode.py` 也提供 HTTP 入口；`agents/autopilot` 复用其状态机（`autopilot_tools.py:10` 注释：`autopilot_resume` 已改用 `resume_goal`）。
- 数据：目标状态落数据根（`goal_state.json`），账本/runlog/取证包落数据根；`/goal ledger`、`/goal export`、`/goal anchor` 为查询面（`slash_commands.py:332-530`）。
- 向下：经 `run_agent`/工具执行推进；自续模式下每轮是一个正常回合，结束后由引擎自我发送下一轮提示词（`config.py:440-450` 注释）。

## 依赖方向（实测 import，含函数体内延迟 import）

- 出：`agents` 12（全延迟）、`config` 10（全延迟）、`agents_lang` 3、`cost` 3、`utils` 1。
- 入：`cli` 23（全延迟）、`server` 15（全延迟）、`tools` 2、`agents` 2、`safety` 1。

## 相关测试（tests/）

`goal_state_test.py`、`goal_budget_ledger_test.py`、`goal_evidence_sandbox_test.py`、`goal_selfdrive_faults_test.py`、`goal_ledger_chain_test.py`、`goal_longrun_soak_test.py`、`goal_contract_doc_test.py`、`goal_web_e2e_test.py`、`goal_reset_test.py`、`goal_runlog_verify_test.py`、`mode_api_test.py`。

## 坑 / 注意事项（带 file:line）

- **engine.py 1,924 行 + `_run_selfdrive_impl` 419 行**（`:1506`）：新逻辑优先拆模块，别再往 engine 里塞。
- **ledger.py 有 9 处严格吞异常**（全目录最多）：账本是"这次运行发生过什么"的证据链，静默丢记录 = 审计失效；改 ledger 口径必须跑 `goal_contract_doc_test.py`。
- `state.py:127/:246` 用 `except BaseException` 兜底（含 `# noqa` 显式登记）：写状态失败可能只留痕不抛。
- 默认关：`GOAL_SELFDRIVE=False`（`config.py`）、`GOAL_REMOTE_STEPS=0`、`GOAL_SANDBOX_ROOT=""`；文档不得把未开启能力写成默认可用（AGENTS.md）。
- "丢弃目标 ≠ 抹掉证据"：`/goal reset` 只停续跑、账本/日志/取证包必须保留（`slash_commands.py:472` 注释）。
- 有证据门与严格取证开关（`GOAL_EVIDENCE_STRICT`，默认 False）：自报达成但无证据时不判完成。

## 维护提示

- 改状态机/证据门：跑 `goal_*` 相关 20+ 套件（见上），尤其 `goal_state_test.py`、`goal_selfdrive_faults_test.py`。
- 改账本/runlog 格式：先跑 `goal_contract_doc_test.py`（契约文档一致性）与 `goal_ledger_chain_test.py`。
- 真机长跑/真模型自续属于花钱项，做不了就标"未验证"。

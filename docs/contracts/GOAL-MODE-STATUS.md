# 目标模式（Goal Mode）当前状态摘要

> 这份是**一页速查**：现在有什么、代码在哪、怎么验证、边界在哪。
> 细节与每条断言的依据在 [`GOAL-MODE-CONTRACT.md`](GOAL-MODE-CONTRACT.md)（契约，含 30 秒上手）；
> 逐次开发过程在 [`../HANDOFF.md`](../../HANDOFF.md) 的 §85–§114（开发日志，按编号）。
> 最后核对：2026-10-20（版本 0.31.x）

---

## 1. 它是什么（一句话）

`/goal "目标"` → 引擎把这句话当作**第一轮正常回合**跑，然后**自主续跑**多轮直到调用
`goal_done`；**达成只认盘上证据**，不认模型自称。跑满轮数/被驳回/被停止/进程崩溃都能
**从盘上状态续跑**，且全过程**可观察、可核对、可举证**。

## 2. 现在具备什么

| 能力 | 用户入口 | 兜底测试 |
|---|---|---|
| 开目标、自主多轮推进 | `/goal "目标"` | `goal_web_e2e_test`（6 场景）、`goal_longrun_soak_test` |
| 达成只认盘上证据（驳回→自纠） | 自动（`goal_done` + 证据核查） | `goal_web_e2e_test`、真模型场景 C |
| 停下（回合中 interrupt）/ 续跑 | `/goal stop`、`/goal resume` | `goal_web_e2e_test`、真模型场景 D |
| 丢弃目标（不删证据） | `/goal reset` | `goal_reset_test` |
| 看现状 / 看经历 | `/goal status`、`/goal timeline` | `goal_timeline_test`、`goal_selfdrive_helpers_test` |
| 看账（逐轮 token、用量来源） | `/goal ledger` | `goal_budget_ledger_test`、`goal_provider_usage_test` |
| 崩溃恢复（陈旧锁/僵尸 pid/进度不虚报） | 自动 + `/goal resume` | `goal_selfdrive_faults_test`、`goal_web_e2e_test` 场景 F |
| 防篡改（runlog 逐行链 / 账本运行级链 / 链锚点 / 外发凭据） | `/goal verify`、`/goal anchor` | `goal_runlog_verify_test`、`goal_ledger_chain_test`、`goal_chain_anchor_test`、`goal_anchor_token_test` |
| 一次性交付证据 | `/goal export` | `goal_evidence_bundle_test` |
| 接口版（只读） | `GET /v1/mode/{status,job,timeline,ledger,verify,evidence}` | `mode_api_test`、`goal_web_selfdrive_test` |
| 坏输入给可读提示、不抛、不穿越 | 全部入口 | `goal_cli_errorpaths_test` |

## 3. 代码地图（`xlly_harness/goal_mode/`）

| 文件 | 行数 | 职责 |
|---|---|---|
| `engine.py` | ~1920 | 自续主循环（回合、闸门、驳回、续跑、锁、账本/日志接线）与老拆步链 `run_goal` |
| `state.py` | ~460 | 状态原子写、状态机、历史、**selfdrive 段唯一读取口径** |
| `ledger.py` | ~780 | run 账本 + 运行级哈希链 + 锚点 + 外发凭据校验 |
| `runlog.py` | ~300 | 逐行哈希链运行日志 + manifest 校验 |
| `bundle.py` | ~250 | 取证包：清单/导出/自校验（含链结论与锚点） |
| `timeline.py` | ~160 | `history` + `rounds` → 时间线 |
| `evidence.py` / `sandbox.py` / `policy.py` / `guard.py` | 350/390/200/240 | 证据核查 / 沙箱根 / 策略 / 状态转移守卫 |

配套入口：`cli/slash_commands.py`（`/goal *`）、`server/routes_mode.py` + `server/app.py`（`/v1/mode/*`）。

## 4. 怎么验证（三层）

| 层 | 命令 | 代价 |
|---|---|---|
| 快（不花钱） | `python tests/run_quick.py` | 142 套件；目标模式相关 20 个 |
| 只跑目标模式 | 见上表"兜底测试"列，逐个 `python tests/<name>.py` | 秒级~分钟级 |
| 真模型（可选） | `XLLY_REAL_E2E=1 python tests/goal_real_e2e_test.py` | 四场景约 $0.006（≈¥0.04） |

已知环境限制（非本模块缺陷）：`health_cross_device_test`、`quickstart_plan_test` 需要 **adb**；
`cost_digest_test` 需要数据根里有**历史会话**。

## 5. 已知边界（照实说）

1. **老拆步链 `run_goal`** 仍保留（`/goal` 是否启用自续由 `agent.goal_selfdrive` 决定），
   但**它还没接 runlog**，也不在自续的证据链里；去留待定。
2. **锚点必须外发**才有意义：若把 `chain.jsonl` 与锚点一起删掉重造，本地无法分辨。
3. **时间线不猜日期**：`history`/`rounds` 只有 `HH:MM:SS`，跨天顺序不保证；精确顺序用 ledger/runlog。
4. **接口只读**：`anchor`/`export`/`reset` 只在终端（会改本地证据或服务端也在用的状态）。
5. **真模型只覆盖四场景**（单轮/多轮 resume/驳回自纠/回合中停止）；**真模型崩溃演练不做**。
6. 预算闸按**日**计（`[budget] daily_usd`），`0` 表示不限；无人值守别设 0。
   2026-11-09 起开跑前会明确告知 `usd_gate_active`：模型不在 `cost.PRICES` 内时
   金额恒 $0，美元闸**不生效**，只能靠 token/时间/工具次数/步数/连续失败兜底。
7. `selfdrive` 段的**写入**仍有 8 处散在引擎（读取已收敛），等老链去留定了再收口。

## 6. 开发日志索引（HANDOFF §85–§114）

| # | 主题 | # | 主题 |
|---|---|---|---|
| §85 | Web 与终端同一套 `/goal` 语义 + 两道护栏 | §100 | 契约文档（会自校验） |
| §86 | 假厂商真端到端 + resume 真 bug | §101 | 长跑压测（发现自续空账） |
| §87 | 轮内预算复查 + 驳回/停止进 E2E | §102 | 自续接 runlog 哈希链（先更正误判） |
| §88 | 同一缺口不无限重试 + Web 看得到原因 | §103 | `/goal verify` + `/v1/mode/verify` |
| §89 | 续跑复位驳回计数 + 补证据→resume 闭环 | §104 | 取证包（可自校验目录） |
| §90 | status 补"为什么被驳回" + 不误杀 | §105 | 账本运行级哈希链（发现截断） |
| §91 | 回归可信化 + 缓存前缀归因（0.31.0） | §106 | 链锚点（发现整链重造） |
| §92 | pid 复用导致陈旧锁挡死 resume | §107 | 锚点外发凭据（流程闭合） |
| §93 | 真因是僵尸 pid；场景 F 进自动套件 | §108 | 真模型停止演练（1.0s 停下） |
| §94 | 真模型跑通 + 配置解析失败不再静默 | §109 | 契约补「最短上手」 |
| §95 | 真模型测试固化（含真实多轮 resume） | §110 | 收敛 selfdrive 读取口径（并逮到同名遮蔽） |
| §96 | 真模型：驳回→自纠→真实产出物达成 | §111 | `/goal timeline` |
| §97 | 故障注入十条 + 续跑凭空造空目标 | §112 | 全量验收 142 套件（逼出两个真缺陷） |
| §98 | 落盘失败不再给原始异常 | §113 | `/goal reset` 补齐丢弃动作 |
| §99 | 检查点一致性（进度不虚报/用量不重复） | §114 | 入口坏输入专项 |

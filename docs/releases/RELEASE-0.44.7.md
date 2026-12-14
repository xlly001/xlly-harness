# RELEASE 0.44.7（2026-11-03）

> 版本单一源：`pyproject.toml`（0.44.7）。本版是 0.44.6 之后的累计补丁版，
> 主题：**主动链路闭环 + 评测驱动 + 记忆/上下文卫生 + 可靠性可解释 + 工具执行健壮性
> + agent 能力工具链**。快组 338 套件（含 3 个发版前新增），四平台口径不变。

## 1. 主动链路闭环

- 主动提醒 outbox（`proactive_outbox.jsonl`）：推送/读取/清空 + `webhook` 外送（仅
  http(s)、5 秒超时、不重试）；事件总线 forwarder 把 `proactive` 事件桥到 SSE。
- 三界面可见：CLI `/proactive [inbox|stats|clear]`、TUI 面板、WebUI 徽标 + 面板；
  `/v1/proactive/outbox|stats|clear`。
- **判定可审计**：每次主动判定（act / blocked）落 `proactive_decisions.jsonl`
  （512KB/500 行滚动），`/v1/proactive/stats` 给出近 7 天投递与判定分布。

## 2. 评测体系（评测驱动开发）

- `xlly eval proactive`：6 条固定夹具（2 act / 4 block），通过率/误放行/误拦截；
  支持 `--grid DIM=V1,V2` 参数扫描。
- `xlly eval memory`：13 条查询 × 8 条记忆，macro P/R、hit@k、hit@1、MRR；
  实测 **P=0.962 / R=1.0 / hit@1=100% / MRR=1.0**。
- `xlly eval compact`：5 条摘要变体，量化「补回前 60% → 补回后 100%」。
- `xlly eval all` 三套合一 + 基线 Δ；`eval_gate_test` 把指标下限写死为门禁
  （任何退步 QUICK 直接红）；WebUI 健康页展示指标与 Δ，`/v1/eval/run` 单飞触发。

## 3. 记忆与上下文卫生

- 记忆写入分层助手：`remember layer=auto` 自动选层并提示相似记忆（只提示不删）。
- **记忆库卫生审计**：跨层重复 key / 层级可疑（建议置信度≥0.6）/ 长期未更新 /
  空值 / by_layer；工具 `memory_hygiene`、CLI `/memory audit`、`/v1/memory/audit`。
- **卫生可修**：`memory_move` 默认 dry-run，显式 apply 才迁移层级；重复项永不自动删。
- 记忆关系图三界面：`/v1/memory/graph` 快照 / 1-hop，WebUI 记忆页可点实体展开。
- **跨会话主动召回**：`memory/autorecall.py` 按相对最佳命中门槛（默认 0.55）+ 去重
  + 上限 3 + 预算 800 注入 `[相关记忆]`（带来源层与相关度%，fail-open）。
- 上下文压缩：**事实守卫**（摘要丢路径/异常类名自动补回，P0 级信息不静默丢）+
  压缩统计可观测（TUI `/context`、`/v1/status.runtime.compaction`）+ 压缩线评测。

## 4. 可靠性可解释

- LLM 调用/重试/故障转移/失败计数与最近事件时间线（`runtime.llm.recent`）；
  降级时 TUI footer「降级」徽标 + WebUI 全局横幅（断连优先）。
- `providers.chain` 配置校验进 `xlly doctor`（未知名/缺字段/重复项逐条说清）。
- Fleet 就绪可解释（默认关闭如实说「未开启」）+ 委派降级记录
  （not_configured / insufficient 原因可见）。

## 5. 工具执行健壮性

- 工具执行指标（调用/成功/失败/平均耗时/最近错误，Top 榜）三界面可见。
- **串行工具超时兜底**：`@tool(timeout=)` 不再只是 parallel 的元数据；未声明工具
  保持主线程执行（不套线程）。
- **在途工具互斥**：超时后后台仍在跑的工具，同名再调用返回 `[忙碌]`，不重跑。
- **防死循环**：同一调用窗口内第 3 次起结果末尾 `[提示]`（不拦截、不改判定）。
- 并行批次分项汇总（成功/失败/超时/忙碌 + 失败名单）；换会话统一清零运行时计数。

## 6. agent 能力工具链（新增 10 个工具）

| 工具 | 作用 |
|---|---|
| `apply_patch` | 标准 unified diff，多文件/事务式/严格语境/路径安全/CRLF 保持 |
| `repo_map` | 目录结构 + 语言分布 + 入口 + 最近修改 + 最大文件 |
| `git_snapshot` | 分支/HEAD/工作区变动/diff stat/最近提交 |
| `verify_change` | 只认显式测试入口，跑测试并摘要（超时标未完成） |
| `run_single_test` | 定向重跑单测（pytest file::name；不支持过滤如实说） |
| `code_symbols` | 符号 outline（9 种语言） |
| `read_symbol` | 按符号读代码块（缩进/花括号） |
| `find_symbol` | 跨文件按名找声明 |
| `read_lines` | 按行范围/末尾读取（二进制拒绝、长行截断） |
| `review_change` | 提交前自审（密钥/调试残留/删测试/TODO） |
| `context_pack` | 给子 agent/新会话打包最小相关上下文 |

工具总数 **593**；全部登记 TUI 颜色分类，无「无颜色类别」工具。

## 7. 治理与文档

- 文档零分叉收口（`check_cli_docs` 17 项硬分叉清零；CHANGELOG/HANDOFF 按历史
  软提示处理）。
- 六轮全量体检证据留档（`docs/evidence/health-2026-11-03.md`）；
  **连续五轮全量 0 红**（311 → 317 → 322 → 326 → 335）。
- AI 文档、工具清单、版本位由脚本生成/校验（`gen_ai_docs` / `tool_audit` /
  `check_version`）。

## 8. POSIX 自包含（Linux / macOS 内嵌 Python 运行时）

0.44.6 及更早的 POSIX 安装器只有源码载荷（7.7 MiB），要求目标机自带
`python3.10+`，装完若缺可选依赖还得联网 `--deps`。0.44.7 起：

- **Linux 安装器 59.2 MiB**：内嵌 CPython 3.12（`runtime/linux`，ELF + libpython
  + pip），解包后直接用自带解释器，**无需系统 python3**；`posix.tar.gz` 43.9 MiB
  为同一份 Linux 自包含载荷。
- **macOS 安装器 27.7 MiB**：内嵌 macOS 版 CPython 3.12（Mach-O）。
- **Termux 安装器 7.7 MiB**：Termux ABI 与桌面 Linux 不同，仍用
  `pkg install python` 的系统 python（安装器里会如实提示）。
- 内嵌解释器自带 pip；`--deps` 仍可联网补可选依赖（加密/行编辑/HTTP/ASGI/
  渲染），**核心功能零第三方依赖、断网可用**。
- 本机为 Windows，Linux/macOS 载荷结构已校验（ELF/Mach-O、libpython、pip、
  源码树），**未在真实 Linux/macOS 机器上跑安装流程**——按“不冒充”原则记录。

## 9. 兼容性与边界

- 版本号仅 `0.44.6 → 0.44.7`；无破坏性接口改动。数据根、配置键、协议不变。
- 分布式仍默认关闭（discovery=off、ARCH_FLEET_PEERS 空、GOAL_REMOTE_STEPS=0）。
- 压缩/记忆注入类行为默认保守：`memory.auto_inject` 默认关；压缩只在超预算时触发。

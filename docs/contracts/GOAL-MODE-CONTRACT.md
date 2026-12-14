# 目标模式（Goal Mode）契约文档

> 面向：使用 `/goal` 的人、接入 `/v1/mode/*` 的客户端、以及接手这块代码的人。
> 维护：改行为必须同步改本文；本文的每条断言都对应代码里的位置或一个测试用例。
> 最后核对：2026-10-20（版本 0.31.x）
>
> 想先看**一页速查**（现在有什么/代码在哪/怎么验证/边界/日志索引）：
> [`GOAL-MODE-STATUS.md`](GOAL-MODE-STATUS.md)。本文是**行为契约**，更细。

---

## 0. 最短上手（30 秒看懂 / 5 分钟验证）

### 0.1 30 秒：打开、跑一个目标、看进度

```toml
# data/config.toml
[agent]
goal_selfdrive = true          # 开目标模式（自续语义）
goal_selfdrive_max_rounds = 20 # 单次最多跑多少轮；跑满落 PAUSED，可 resume

[budget]
daily_usd = 1.0                # 每日预算熔断（0 = 不限制；无人值守别设 0）
```

临时试一次不想改配置：`XLLY_GOAL_SELFDRIVE=1`（环境变量覆盖）。

然后直接说目标（终端）：

```
/goal 把排行榜前 10 名导出到 data/top10.md，完成后调用 goal_done
```

常用六句：

| 想做的事 | 命令 |
|---|---|
| 看跑到哪了 / 为什么停了 | `/goal status` |
| 它到底经历了什么（时间线） | `/goal timeline` |
| 停下（回合进行中会被 interrupt） | `/goal stop` |
| 接着跑（跑满/停下/被驳回之后） | `/goal resume` |
| **丢弃这个目标**（选错了/不要了） | `/goal reset` —— 只把 armed 置假、记一条历史；**账本/日志/取证包都保留** |
| 看这次花了多少、用量是不是真值 | `/goal ledger` |
| 怀疑被改过 / 要举证 | `/goal verify`、`/goal anchor`、`/goal export` |

### 0.2 5 分钟：验证这套能力是真的（**不花钱**）

```bash
python tests/run_quick.py          # 快组全跑（上百个套件，含本文下列目标模式相关的）
python tests/run_quick.py --list   # 只看清单
```

其中与目标模式最相关、能一次看全行为的：

- `goal_web_e2e_test.py`：**六个端到端场景**（假厂商 + 真服务端，约 40s）——
  直达成 / 跑满续跑 / 证据驳回+连续上限 / 回合中停止 / 补证据后 resume 达成 / **硬杀重启恢复**；
- `goal_selfdrive_faults_test.py`：12 条故障注入（畸形回合、落盘失败、检查点一致性…）；
- `goal_ledger_chain_test.py` + `goal_chain_anchor_test.py` + `goal_anchor_token_test.py`：
  账本哈希链 / 锚点 / 外发凭据（改一行、删一笔、整链重造都会被验出）；
- `goal_evidence_bundle_test.py`：取证包（可自校验）。

### 0.3 可选：用**真模型**跑一遍（花钱，四场景约 $0.006）

```bash
set XLLY_REAL_E2E=1
python tests/goal_real_e2e_test.py
```

四场景：单轮达成 / 真实多轮 resume / **真实证据驳回自纠** / **回合中停止**。
默认跳过（不加环境变量不会烧钱）。

### 0.4 核对与举证（怀疑它撒谎/被改过时）

| 想确认 | 命令 |
|---|---|
| **它到底经历了什么**（一条时间线） | `/goal timeline [条数]` |
| 这次运行逐轮用量、来源是不是厂商真值 | `/goal ledger [run_id]` |
| runlog 哈希链有没有被改过 | `/goal verify [run_id]` |
| 账本链有没有被改/截断/重造 | `/goal verify`（输出里带"账本哈希链"一节） |
| 把锚点外发、日后核对 | `/goal anchor` → 记下 `xly1:…` 那行；`/goal anchor check xly1:…` |
| 一次性交付证据 | `/goal export [run_id]`（目录 + `bundle.json`，每文件 sha256，可 `verify_bundle`） |
| 接口版 | `GET /v1/mode/{status,job,timeline,ledger,verify,evidence}` |

> `/goal timeline` 把 `goal_state.history`（arm/续跑/每轮/驳回/预算/中断/达成…）与
> `selfdrive.rounds`（逐轮 + 它自己写的"下一步"）合成一行一条。只做**如实合并**
> （两者只有 `HH:MM:SS`，不猜跨天顺序）；坏记录跳过并单独计数；因条数限制没显示的
> 另算一个数，**不会**把"截断"说成"坏数据"。

### 0.5 出问题按这个顺序看

1. `/goal status` —— 轮次/上限/下一步/**驳回原因与连续次数**/**已确认落盘**都在这里；
2. `/goal ledger` —— 是不是根本没记账（用量来源 unknown / 空账）；
3. `/goal verify` —— 日志/账本是否被改过；
4. `data/quiet.log`、`data/srv.log`（服务端）—— 落盘失败、锁被占、配置没生效都在这里；
5. `GET /health` —— 若 `config_ok=false`，说明**配置文件没被解析**（见 §6 的两个坑）。

### 0.6 五个最常见的坑

| 现象 | 原因 | 处理 |
|---|---|---|
| 配置怎么改都不生效 | 用记事本保存带了 **UTF-8 BOM**，或 TOML **语法错**（如 `[budget]` 重复） | 现在会剥 BOM 并在 `/health` 报 `config_warnings`；按提示修 |
| 预算熔断从来不触发 | `daily_usd = 0`（= 不限制） | 设一个上限；引擎每轮都会复查 |
| `/goal resume` 说"没有可续跑的自续目标" | 盘上 `armed` 已为假（已达成/已 stop 收尾/数据根不对） | 直接发起新 `/goal`；或确认 `XLLY_DATA` 指向同一数据根 |
| 提示"已有 目标模式 在跑" | 另一个进程（CLI 或 Web）正持有引擎锁 | 等它跑完或停掉；崩溃留下的陈旧锁会被自动接管 |
| 说完成但 `/goal status` 显示被驳回 | 它声称的产出物**盘上不存在** | 这就是设计：完成只认盘上证据；补文件后 `/goal resume` |

---

## 1. 两条链与开关

同一个 `/goal` 有两条实现，**入口不同但语义必须一致**（终端与 Web 已统一）：

| 链 | 引擎函数 | 语义 | 什么时候用 |
|---|---|---|---|
| **自续（主）** | `goal_mode.engine.run_selfdrive` | 每轮跑一个**正常回合**（同一条对话、同一套工具/权限/审批/记账），轮末由引擎**自我发送**下一句；达成**只认 `goal_done`** | `[agent] goal_selfdrive = true`（或 `XLLY_GOAL_SELFDRIVE=1/0` 临时覆盖） |
| 老拆步（fallback） | `goal_mode.engine.run_goal` | 先让模型**拆步骤**，再按 step 执行、失败换路 | 开关关闭时（保持 2026-10 之前的行为） |

分流点：`cli/slash_commands._goal_selfdrive`（终端）与 `server/routes_mode._worker`（Web）
**都按 `selfdrive_enabled()` 判**；resume 另按 `selfdrive_resumable()`（盘上 `armed` 是否为真）判，
两者不一致会导致"Web 点了 resume 没用"这类分裂（历史上出现过，见 HANDOFF §85）。

## 2. 状态机

状态常量与转移表在 `goal_mode/state.py`：

```
GOAL_IN_PROGRESS -> VERIFYING | COMPLETED | FAILED | PAUSED
GOAL_VERIFYING   -> IN_PROGRESS | COMPLETED | FAILED | PAUSED
GOAL_PAUSED      -> IN_PROGRESS | FAILED          # 注意：不能直接 -> COMPLETED
GOAL_FAILED      -> IN_PROGRESS | PAUSED
GOAL_COMPLETED   -> IN_PROGRESS | PAUSED
```

要点：

- **空状态视为初始化**，任何合法状态都允许（`load_state()` 给空 dict 时）。
- **同状态重复写是幂等**，不算违约。
- **非法转移抛 `InvalidTransitionError`**（编程错误要尽早暴露）。引擎的收尾路径走
  `_put_state()`：真出现坏转移时记 `bad_transition` + 上一屏告警 + 强制落盘，
  让用户的目标照样能显示/续跑，但**不把真实错误抹平**。
- 因此"续跑后达成"必须走 `PAUSED -> IN_PROGRESS -> COMPLETED` 两步
  （§85 记录过：原来直接 `PAUSED -> COMPLETED` 每次都触发一轮假告警）。

终态定义：`TERMINAL_STATES = (COMPLETED, FAILED)`。`PAUSED` **不是**终态——它的含义是
"停下来等你决定"，可以用 `/goal resume` 接着跑。

## 3. 自续一轮的精确语义

一轮 = 一次**正常回合**（与普通对话完全相同：历史落盘、工具、权限、审批、记账、
回合日志、`/v1/chat/interrupt` 全部复用）。CLI 直接跑；服务端以**客户端身份自调
`/v1/chat`**（`ThreadingHTTPServer`，不会死锁）。

每轮开始前，按顺序过这些闸（任一命中就落 `PAUSED` 并写明原因）：

| 顺序 | 闸 | 触发后 |
|---|---|---|
| 1 | 轮数上限 `rnd > cap` | PAUSED，"自续已跑满 N 轮仍未达成" |
| 2 | `guard.check_step`（单轮 token 预算）/ `guard.check`（总 token / 运行时长 / 连续失败） | PAUSED，原因写明撞了哪条 |
| 3 | **每日美元预算**（`cost.budget_guard`，每轮复查） | PAUSED，`note=budget_paused` |

然后发提示词（`SELFDRIVE_NEXT_PROMPT`，含：原始目标、上一轮结尾的「下一步」、轮次 n/N、
"这一轮只推进一件能验证的事并把结果落到盘上"、"没达成就别调 goal_done、并在结尾写
`下一步：…`"）。回合结束后判：

> **读 selfdrive 段的唯一口径**：一律走 `goal_mode.state.selfdrive_of(st)` 与
> `selfdrive_armed/round/max_rounds/next_step/verify_gap`。以前 5 个模块各写各的
> （有的判 `isinstance`、有的 `or {}`、有的直接下标），值损坏时默认值不一致 —— 这正是
> 两链语义漂移的温床。现在坏值统一当空 dict / 0 / False，**不抛异常**（§110）。

| 轮末判据 | 行为 |
|---|---|
| 回合终止状态 ∈ `_STOP_BAD`（截断/中断/错误等） | PAUSED，说明是回合没正常结束 |
| 既无正文也无工具调用（`content_chars==0 and tools==0`） | PAUSED，"空轮不许自续空转" |
| **连续 N 轮零工具调用**（`selfdrive.zero_tool_streak >= agent.goal_selfdrive_idle_rounds`，默认 2） | PAUSED，`stop_gate=no_tool_rounds`；有工具的轮次把连续计数清零；`tools` 字段缺失的轮次不清零也不累加（不凭空判空转） |
| 缺 `content_chars` 字段（旧宿主替身） | 记审计后按 0 处理（"未知" ≠ "没产出"） |
| 轮内被外部停掉（盘上 `armed` 变假，或状态已 `PAUSED/FAILED/COMPLETED`） | 收工，不覆盖别人的状态 |
| 有 `goal_done` 声明 | 走 §4 的证据核查 |
| 声明被驳回后，本轮的回复里**没写下一步** | PAUSED，"既没写下一步、又挂着被驳回的声明"（防空转） |
| 正常推进 | 记 `round`、`next_step`、用量，`save_state`，继续下一轮 |

> **停止信号不当失败重试（2026-11-13 P0-5 修正）**：`_sd_call_turn` 里
> `KeyboardInterrupt` 与 `CircuitBreak`（`/v1/mode/stop` 的停止请求经回调抛出）都
> **立即落 PAUSED 并返回**，不进入 `consec_fails`、不重试同一轮。原来两者落进通用
> `except Exception`，被当成"这一轮失败"重试最多 `GOAL_MAX_CONSEC_FAILS`（默认 5）次 ——
> 用户按了停止，引擎却又跑最多 4 轮。只有其它异常才计 `consec_fails`。

用量：每轮把 `tokens`（来自 provider 的真实用量）**先清零该步累计再记账**，没拿到
`tokens` 就**不记**（不编数）；`usage_source` 只在真拿到 provider 用量时写 `provider`。

**停止记录（可追溯）**：任何上限/止损停下都会调 `autonomy_stop.record("selfdrive", gate, reason,
readings=…)` 追加一行到 `data/autonomy_stops.jsonl`；`readings` 含轮次、tokens、tool_calls、
`zero_tool_streak`、`idle_rounds_limit`、steps、elapsed_s 与当时的 limits。`run_selfdrive`
返回体带 `stop_gate`（空串=不是上限停的），事件流同时发 `stop` 事件（带 `gate`/`reason`/`readings`）。

## 4. 达成判定：只认盘上证据

`goal_done(summary, outputs, evidence)` 由模型在回合内调用，写入
`selfdrive.done_claimed / done_outputs / done_round`。引擎轮末**核验**：

1. 逐个检查 `outputs` 里的路径**在盘上是否存在**（相对/绝对、沙盒根都支持）；
2. 有缺失 → **驳回**：写 `verify_gap`（含缺失清单）、清空 `done_claimed/outputs`、
   把缺口塞进下一轮提示词，继续跑；
3. `GOAL_EVIDENCE_STRICT`（严格取证）且**一个产出物都不声称**：第一次驳回并索要证据，
   第二次记 `evidence_blocked` 判不通过（防止"不填 outputs 就绕过闸门"）；
4. 全部存在 → 通过：`outputs_done` 累积、`verify_gap` 清空、`armed=False`、
   `PAUSED->IN_PROGRESS->COMPLETED`。

> **`goal_done` 的风险登记是达成链的前置条件（2026-11-13 P0-5 修正）**：
> `safety/classifier.py::TOOL_RISK["goal_done"] = ("safe", …)`。2026-11-09 H9 让
> 「未登记 = `critical`、无交互通道一律拒绝」生效后，`goal_done` 一直没进登记表，
> 于是无人值守路径（Web `/v1/mode/goal`、CLI 自续）在**唯一达成信号**处被判
> `needs-decision` → PAUSED，目标永远到不了 COMPLETED（`goal_web_e2e_test` 场景 A/E）。
> 它只写本地 `goal_state.json`，产出物仍由上面的逐项到盘核验兜底，故按 `safe` 登记；
> **不是**放松 H9 —— 新增工具仍须显式登记，未登记仍是 `critical`。

**连续驳回上限**：按"缺失路径集合"签名计连续次数，同一签名连续 **3 次**就落 PAUSED
（"已停止重试，不把预算耗在同一个无法核实的声明上"）。缺口**变了**就重新计数
（模型在换方向时不误杀）。`/goal resume` 会**复位**连续计数与 `evidence_*`
（人工介入 = 新机会）。

> **成本账不随 resume 清零（2026-11-09 复核）**：`_sd_prepare_resume` 只复位
> `consec_fails`、`stop_gate` 与 `selfdrive.zero_tool_streak`，**不清** `tokens` / `tool_calls`。续跑不能成为
> 绕过 token 闸 / 工具次数闸的后门；`/goal resume` 后 `/goal status` 里的累计
> 用量接着往上走，不会归零。

> 真模型实测（HANDOFF §96）：模型被驳回后确实读懂了 `verify_gap`，自己补写了
> 核查/收尾文档，第 3 轮用真实存在的文件达成。

## 5. 接口契约（`/v1/mode/*`）

| 端点 | 方法 | 入参 | 出参要点 |
|---|---|---|---|
| `/v1/mode/goal` | POST | `{text, arch?}` | `{ok, jid, kind, poll}`；`text` 不能空 |
| `/v1/mode/resume` | POST | `{text?}` | 同上；盘上不是自续目标时走老链 `resume_goal` |
| `/v1/mode/team` | POST | `{text}` | 专家团（与本模式共用 job 机制） |
| `/v1/mode/plan` | POST | `{text}` | 计划模式：只拆解、不执行写操作（2026-10-21 补注册，原先 404） |
| `/v1/mode/arch` | POST | `{text, arch}` | 多架构层（与本模式共用 job 机制） |
| `/v1/mode/readonly` | POST | `{on}` | 只读开关（2026-10-22）：TUI 切计划模式时真正落到工具闸门上；`on=true` 只读、`on=false` 退出 |
| `/v1/mode/stop` | POST | `{jid?}` | 标记停止；正在跑的回合会被 `interrupt` |
| `/v1/mode/status` | GET | — | 含 `goal.selfdrive = {enabled, resumable, armed, round, max_rounds, next_step, outputs_done, verify_gap}` |
| `/v1/mode/job` | GET | `?jid=&offset=` | `{job:{status,result,events,...}, events, offset}` — **注意 status/result 在嵌套的 job 里** |
| `/v1/mode/ledger` | GET | `?run_id=` | run 账本（只读） |
| `/v1/mode/verify` | GET | `?run_id=&limit=` | **runlog 哈希链校验**（只读）：逐行重算哈希链 + 对齐 manifest 的整文件 sha256/链尾；改过一行就 `ok=false` 并指出第几行 |
| `/v1/mode/evidence` | GET | `?run_id=` | **取证包清单**（只读、不写盘）：账本摘要 + runlog 校验结论 + goal_state 片段 + 每个文件的 sha256。落盘交付用 `/goal export` |
| `/v1/mode/timeline` | GET | `?limit=` | **目标时间线**（只读）：`history` + `selfdrive.rounds` 合成一行一条；`skipped_bad`（坏记录）与 `hidden_by_limit`（被条数截掉）分开计数 |

**为什么有些动作只有终端入口**：`/goal anchor`（打锚点）、`/goal export`（写取证包目录）、
`/goal reset`（丢弃目标）都会**改本地证据或目标状态**，而目标状态是服务端引擎也在用的。
接口侧只提供**只读**的等价观察（`verify?anchor=`、`evidence`、`timeline`、`ledger`），
避免两个进程各自改状态。坏输入下这些入口一律给可读提示（`goal_cli_errorpaths_test` 兜底）。

`job.status` 取值：`running` / `done` / `paused` / `failed` / `blocked`（预算熔断）/ `error`
（未捕获异常，含落盘失败）。**任何情况下都不许停在 `running`**（`_worker` 用
`except BaseException` + 收尾段保证；2026-10-13 修过一次，§97/§98 有回归）。

事件 `kind`（`_ev`）：`step_start` / `step_done` / `step_retry` / `step_failed` /
`planned` / `plan_start` / **`note`**（引擎的 `on_event("note")`：驳回、预算、空转、
停止重试等）/ `stage` / `ask_user` / `arch` / `reason` / `stop` / `error` / `end`。

`job.result`（自续）字段：`ok`/`status`/`state`/`goal_id`/`run_id`/`rounds`/`reason`/
`tokens`/`usage_source`/`selfdrive=True`；预算熔断额外 `budget_blocked`；锁被占
`engine_busy`；落盘失败 `disk_error`；无目标可续 `resume_noop`。

## 6. 配置与上限

| 键 | 位置 | 默认 | 作用 |
|---|---|---|---|
| `goal_selfdrive` | `[agent]` | `false` | 自续开关（env `XLLY_GOAL_SELFDRIVE=1/0` 临时覆盖） |
| `goal_selfdrive_max_rounds` | `[agent]` | `20` | 单次运行的轮数上限（续跑会在此基础上再加一段） |
| `goal_selfdrive_idle_rounds` | `[agent]` | `2` | 连续 N 轮零工具调用即停（`stop_gate=no_tool_rounds`）；默认 2：1 会误杀单轮规划，≥3 白烧轮次 |
| `goal_max_tokens` | `[agent]` | `500000` | 总 token 闸（`guard.check`） |
| `goal_max_seconds` | `[agent]` | `7200` | 总时长闸 |
| `goal_max_consec_fails` | `[agent]` | `5` | 连续失败闸 |
| `goal_max_steps` | `[agent]` | `200` | 老拆步链步数上限 |
| `goal_max_step_tokens` | `[agent]` | `125000` | 单轮 token 预算（`guard.check_step`） |
| `goal_retry_tokens` | `[agent]` | `10000` | 单步重试预算（老拆步链换路策略） |
| `goal_reroute_min_tokens` | `[agent]` | `20000` | 换路所需最小余量（老拆步链） |
| `goal_evidence_strict` | `[agent]` | `false` | 严格取证：自报达成但拿不出证据 → 不判完成 |
| `goal_sandbox_root` | `[agent]` | `""` | 目标模式工作区沙盒根；空 = 不启用 |
| `daily_usd` | `[budget]` | `1.0` | 每日美元预算；`0` 表示不限制 |
| `warn_at` | `[budget]` | `0.8` | 预算告警阈值 |

> 这些键都会经 `config.apply()` 映射成同名大写属性（`GOAL_MAX_TOKENS` 等）；
> 新增旋钮必须在 `apply` 的 `global` 声明里登记，**漏登记 = 旋钮静默失效**。

**金额闸是否真的生效（2026-11-09）**：美元闸依赖 `cost.py` 的单价表。模型不在表内
时单价全 0 → 花费恒 $0 → `daily_usd` **永不触发**（纸面闸）。自续/老链**开跑前**
会发一条 `note`，并写入返回体：

- `usd_gate_active=true`：既设了 `daily_usd>0`，模型也在单价表内（或按 deepseek
  同厂近似）；
- `usd_gate_active=false`：要么没设预算（`daily_usd=0`，提示会明说"本次不会因金额
  被拦"），要么模型不在单价表内（提示会明说"美元预算拦不住它"）。

`false` 时仍生效的硬闸：token / 挂钟 / 单轮工具 / 单会话工具 / 步数 / 连续失败 /
DAG 重试总次数 / 轮数；**兜不住**的是云端实际账单。判据：
`cost.pricing_status(model)["priced"]`；自建/代理/新模型请先加进 `cost.PRICES`。

配置文件的坑（都有回归）：

- **带 UTF-8 BOM** 的 `config.toml`/`secrets.toml` 以前会被整份忽略（记事本保存就带 BOM）——
  现在剥 BOM 读取（§85.5）。
- **语法错误（如重复 `[budget]` 段）** 以前静默回默认——现在 `config_loader.load_warnings()`
  留痕，`/health` 返回 `config_warnings` + `config_ok=false`（§94.3）。

## 7. 失败语义速查

| 现象 | 状态 | reason/字段 | 用户该做什么 |
|---|---|---|---|
| 跑满轮数 | PAUSED | "自续已跑满 N 轮仍未达成" | `/goal resume`（会加一段预算）或调大上限 |
| 撞 token/时长/连续失败闸 | PAUSED | 写明撞的是哪条 | 调大对应上限或缩目标 |
| 日预算熔断（开跑前/轮间） | PAUSED | `budget_paused` | 调高 `daily_usd` 或等次日 |
| 预算闸"从来不触发" | 不触发 | `usd_gate_active=false`（未设预算或模型不在单价表） | 看开跑 `note`；把模型加进 `cost.PRICES`，或改靠 token/时间/次数闸 |
| 回合被截断/中断/出错 | PAUSED | 写明回合没正常结束 | `/goal resume` |
| 空轮（没正文没工具） | PAUSED | "没有任何产出" | 检查模型/网络，`resume` 重试 |
| 声称达成但文件不在 | PAUSED（3 次后） | `verify_gap` 列缺失 | 补文件或让它改声称，`resume` |
| 用户 `/goal stop` | PAUSED | "用户中断（自续第 N 轮）" | 想继续就 `resume` |
| 引擎锁被别的进程占用 | PAUSED | `engine_busy` + 占用者 pid | 等它跑完或停掉它 |
| 进程崩溃/被硬杀 | 盘上 IN_PROGRESS + `armed=true` | — | 重启后 `resume`（陈旧锁会自动接管） |
| 写盘失败（磁盘满/只读/权限） | job `error` | `disk_error` + 处置说明 | 修磁盘/权限后 `resume`（进度不虚报） |
| 盘上没有 armed 目标却 `resume` | 原状态不变 | `resume_noop` + "没有可续跑的自续目标" | 直接发起新 `/goal` |

## 8. 可观测点

- `GET /v1/mode/status`：`goal.selfdrive.*`（开关/可续/已跑轮数/下一步/已确认产出物/缺口）。
- `GET /v1/mode/job`：事件流（含 `note`：驳回、预算、空转、停止重试）。
- 开跑 `note` + 返回体 `budget_notice` / `usd_gate_active` / `daily_limit`：
  当前模型有没有单价、美元闸是否真的生效（`usd_gate_active=false` 时明说原因）。
- 终端 `/goal status`：轮次/上限/armed/下一步/达成声明/**驳回原因与连续次数**/**已确认落盘**。
- `GET /health`：`config_warnings`（配置没生效时非空）。
- `data/goal_state.json`：`state/reason/history/selfdrive{round,max_rounds,next_step,armed,verify_gap,claim_reject_streak,outputs_done,done_outputs}`。
- `data/goal_ledger/runs/<run_id>.json` + `.steps.jsonl`：每次运行的账。
  **自续每完成一轮记一条 attempt**（`step_id=轮次`、`phase="round"`、只记本轮独立用量），
  运行结束记 `end`；`/goal ledger` 因此能看到自续的逐轮用量（2026-10-18 补，之前是空账）。
- `data/goal_ledger/runs/chain.jsonl`：**账本运行级哈希链**（2026-10-20 新增）。
  每次 `end_run` 把该 run 的文件指纹（`run_sha256` / `steps_sha256` / 记录数 / 状态）
  追加一行，`hash` 链上一行。`ledger.verify_chain()` 同时验：
  ① 链本身完整（断链/伪造追加）② 已封 run 的文件**至今未变**（谁被改报谁）
  ③ **链尾被截断**（"收口了却没入链"= 矛盾，判失败）
  ④ **整条链被重造**（内部自洽但与外发过的锚点对不上）。
  **旧数据例外**（2026-10-18 补）：封链功能上线前结束的 run 本来就没有链，归为 `legacy`
  （信息性，不算失败）—— 判据是"结束时间早于封链纪元"（有链时取链上第一笔时间，
  否则取 `2026-10-18 00:00:00`）。没有这条，任何有历史数据的机器上 `/goal verify` 都会全红
  （实测本机真实数据根 8 个旧 run 全中）。接口字段：`legacy` / `epoch`。
- `data/goal_ledger/runs/chain.anchors.jsonl`：**链锚点**（`/goal anchor [备注]`，
  锚点之间也串哈希）。锚点记录 `(笔数, 链尾哈希, 整文件 sha256)`；把这份文件拷走/外发后，
  本地把链重造就会被 `/goal verify` 判成"锚点与链不一致"。取证包会带上它。
  **外发凭据**（2026-10-20 补）：`/goal anchor` 会打印一行约 70 字符、**不含任何目标内容**的
  凭据 `xly1:<笔数>:<链尾16>:<链文件sha16>:<epoch>`。把它贴到聊天/邮件/另一台机器后，
  用 `/goal anchor check <凭据>` 或 `GET /v1/mode/verify?anchor=<凭据>` 核对当前链：
  **正常追加通过**；链变短、同一笔哈希对不上、长度不变但整文件 sha 对不上 → 失败。
  这就是"把链和锚点一起删掉重造"那条边界在**流程上**的闭合方式。
- `data/cost.json` + `data/token_stats.json`：花费（两套账现在同口径）。
- `data/goal_runlogs/<goal>-<ts>-<run>.jsonl` + `.manifest.json`：**哈希链运行日志**
  （每行 `hash` 链上一行，manifest 存整文件 sha256 与链尾）。自续每次运行写一份，
  可用 `runlog.verify(path)` 离线校验"日志没被改过"。记录 `run_start` /
  每轮 `step_done` / `run_end`（含本 run 的 token 合计）。
  **人怎么核对**：终端 `/goal verify [run_id]`，或 `GET /v1/mode/verify[?run_id=]`。
  改过任何一行 → `ok=false` + 指出第几行；删行 → 整文件 sha256 对不上。
- `data/evidence/<ts>-<run尾8>/` + `bundle.json`：**取证包**（`/goal export [run_id]` 生成）。
  内含该 run 的 ledger、ledger 明细、runlog 哈希链与 manifest、goal_state 片段、校验结论，
  以及**每个文件的 sha256**；`bundle.verify_bundle(dir)` 可对整包自校验（包内任何文件被
  改过都会 False）。接口侧 `GET /v1/mode/evidence` 只返回清单、**不写盘**。
- `data/cost.json` + `data/token_stats.json`：花费（两套账现在同口径）。

## 9. 测试矩阵（谁守着哪条）

| 测试 | 守什么 |
|---|---|
| `goal_state_test.py` | 状态机转移表、非法转移、历史 |
| `goal_budget_ledger_test.py` | 预算闸、run 账本、用量来源 |
| `goal_provider_usage_test.py` | provider 用量口径（不编数） |
| `goal_ledger_cli_test.py` | `/goal ledger` 可见性 |
| `goal_evidence_sandbox_test.py` | 证据核查、沙盒根、转移表、自续语义（T1~T21） |
| `goal_web_selfdrive_test.py` | Web=终端分流、run_turn 契约、停止即中断、预算/锁/锁释放、续跑复位、返回体用量、锁的 pid 复用与僵尸进程（T1~T17） |
| `goal_web_e2e_test.py` | **六场景真端到端**（假厂商+真服务端）：A 直达成 / B 跑满续跑 / C 证据驳回+连续上限 / D 回合中停止 / E 补证据后resume达成 / F 硬杀重启恢复 |
| `goal_selfdrive_faults_test.py` | **12 条故障注入**：畸形 run_turn、空轮、截断、驳回、负 tokens、无目标 resume、落盘失败边界、检查点一致性 |
| `goal_real_e2e_test.py` | **真模型**（需 `XLLY_REAL_E2E=1`）：A 单轮达成 / B 真实多轮 resume / C 真实证据驳回自纠 / **D 回合中停止**（真模型流更长，验 `on_idle` 能否及时看到停止并 interrupt） |
| `goal_runlog_verify_test.py` | **哈希链可校验入口**：正常验得过、改一行验不过、删一行验不过、恢复后又能验过、按 run_id 过滤 |
| `goal_evidence_bundle_test.py` | **取证包**：清单内容完整（账本/明细/日志/state 片段/sha256）、导出后复制 sha 一致、**包被改过必被发现**、恢复后又可验、CLI/接口入口存在 |
| `goal_ledger_chain_test.py` | **账本哈希链**：收口即封链；明细被改 / run 文档被改 / 链中间被改 / **链尾被截断** 四类都能验出，恢复后又能通过；CLI 与接口都暴露结论 |
| `goal_chain_anchor_test.py` | **链锚点**：打锚点后通过；**整条链被重造**（内部自洽、长度不变）与**截断到锚点前** 都必须被发现；锚点之间串哈希；CLI `/goal anchor`、`/goal verify` 与取证包都带锚点 |
| `goal_anchor_token_test.py` | **锚点外发凭据**：格式正确且不含目标内容；**正常增长仍通过**（不能天天误报）；截断到凭据前、同一笔被改/整链重造、乱码凭据 全部失败；CLI `check` 与接口 `?anchor=` 都可用 |
| `goal_selfdrive_helpers_test.py` | **selfdrive 唯一口径**：坏值（非 dict/字符串/负数/乱码）统一当空/0/False；源码层确认 5 个模块都走统一函数；**状态文件被写坏时 CLI 与 /v1/mode/status 都不许崩** |
| `goal_timeline_test.py` | **目标时间线**：已知动作有中文标签、未知动作原样显示；按时间稳定排序（不猜日期）；`hidden_by_limit` 与 `skipped_bad` **分开计数**（不许把截断说成坏数据）；坏结构不抛；CLI 与接口同源 |
| `goal_reset_test.py` | **`/goal reset`**：没有目标明说没有且不建文件；丢弃后 `armed/resumable` 变假、**账本文件一个不删**、目标文本与 `goal_id` 保留、历史记 `goal_reset`；**锁被占时拒绝且状态不动**；重复丢说明"已丢弃过"；老拆步链残留也能丢 |
| `goal_cli_errorpaths_test.py` | **入口坏输入**：每个 CLI 子命令拿不存在的 `run_id`/乱码凭据/乱码条数都**返回可读引导且不抛**；`run_id` 被消毒（`../` 越不出 `goal_runs`）；接口坏参数给 404/`ok=false` 而不抛；空库措辞是"还没有"不是"失败" |
| `preset_audit_test.py` | 配置体系（含 BOM 容错、解析失败告警） |
| `goal_contract_doc_test.py` | **本文自身**：状态/转移/状态值/事件/配置键/端点/测试矩阵 与代码一致，防文档漂移 |
| `goal_longrun_soak_test.py` | **长跑压测**：20 轮 + 2 次中断/resume，轮次单调、用量精确、账本每 run 有 attempt 与 end |

## 10. 已知限制

1. **老拆步链（`run_goal`）**仍是 fallback，未决定去留；换路（低成本重试）只存在于它里面，自续用不到。
2. 真模型下**停止/崩溃**没有演练（假厂商场景 D/F 覆盖了逻辑）。
3. 真实"只读目录/磁盘满"没在真环境演练过（用 `save_state` 注错等价验证）。
4. 自续的**轮内**美元复查是每轮一次；一轮内部花超不会当场打断（靠单轮 token 闸兜底）。
5. `boot` 的回合级接续与显式 `resume` 的关系已解清（崩溃后由用户 resume 收尾），
   但没有做"boot 自动重跑 mode 任务"。
6. **`runlog` 哈希链日志**：2026-10-18 起自续也写（每次运行一份、逐轮明细、可离线
   verify），此前该模块没有任何调用方（两条链都没在用）。老拆步链**仍未接**——
   它有自己的 ledger attempt 记录但没有哈希链日志。
7. **账本历史**已有运行级哈希链（`chain.jsonl`，2026-10-20）+ **链锚点**
   （`chain.anchors.jsonl`，`/goal anchor`）+ **外发凭据**（`/goal anchor check <凭据>`）：
   能发现改文件、断链、链尾截断、整条链重造。但**闭合依赖人真的把凭据外发**——
   若既不外发、攻击者又能把 `chain.jsonl` 与锚点**一起**删除重造，本地仍无法分辨。

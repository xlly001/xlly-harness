# XLLY 下一代架构开发文档

> 一内核 × 三横切 · 并行度参数化
> 版本 v1.0 ｜ 2026-10-24 ｜ 对应图：`docs/design/arch/xlly_next_arch.html`
> 状态：**设计文档**。文中标「已在位」的为实测存在，标「待做」的尚未实现。

---

## 0. 这份文档解决什么问题

现有 xlly 能干活，但它是「单机 agent + 外挂一个多设备模块」。
多设备被画成六层里的**一层**，意味着代码里会有两套流程：单机走 autopilot 一条，多机走 fleet 一条。
两条路径各自演化，迟早脾气不一样。

这份文档把它改成一句话：

> **只有一条流程。P=1 是单设备，P=N 是孪生协同，代码路径不变。**

本鲸（下称"作者"）的判断依据来自实测，不是照图面复述：

| 项 | 图上的声明 | 实测 | 结论 |
|---|---|---|---|
| 架构数量 | ×12 | `xlly_harness/arch/` 下 12 个 `ArchBase` 实现（cascade / debate / fleet / frugal / plan_execute / port / probe / react / reflexion / tournament / union / xlly） | 准（`peers.py` 是对端 helper，不是策略） |
| 工具数量 | ×557 | 运行时 `TOOL_MAP` 569 个 | 图已过期，需改 |
| MCP 入口 | 列为入口 | 已有 `mcp/server.py`（工具网关）；对外 MCP 入口是否完整仍需核实，不能写成“无实现” | 待核实 |
| A2A 入口 | 列为入口 | 同上 | 后置 |
| 共享黑板 | 协作层一框 | 本地 `agents/shared_context.py` 有实体；**分布式黑板**未做 | 不做分布式黑板（见 §6.2） |
| 单机闭环 | 五环 + 回环 | `agent/self_orchestration.py` + `agent/loop.run_agent`（`agents/autopilot.py` 是规划件） | 内核已在位 |

---

## 1. 不变量（不可退让）

这三条写在这里，是为了以后所有讨论有基准。任何设计若与之冲突，先改设计。

### 1.1 只有一条流程

"多设备"不是一个层，是一个**并行度参数 P**。
`P=1` 时走本地执行，`P=N` 时子任务派给对端执行——**走的是同一个 dispatch 接口、同一个内核、同一套验收**。

判据（可直接用来 review）：若某处代码出现 `if is_distributed:` 且分支里是另一套流程，就是违例。
允许的分支只有"执行者是谁"，不允许"流程长什么样"。

### 1.2 只追加，不改写

跨设备共享状态一律用 **append-only 事件日志**，不用共享可变黑板。
理由：黑板要处理并发写、冲突合并、谁赢——一个框，背后是无穷 bug，而且它到现在没实现正是因为这个（原架构图里有，代码里没有）。

### 1.3 没有证据不算完成

任何设备交活必须带证据：**命令 + 输出摘要**。
空证据一律不算完成，不管对端怎么声称。

这一条不是新发明：`team_task_complete` 已强制 evidence 必填，空证据会被拒。本方案只是把它从"团队任务板"提升为**全体系契约**。

---

## 2. 与旧架构的差异

| 旧 | 新 | 为什么改 |
|---|---|---|
| 六层垂直堆叠（入口/单机/多设备/协作/能力/观测） | 一内核 + 三横切 + 一底座 | 层多=边界多=跨边界状态会丢；六层里"多设备"和"单机"是两套流程 |
| 多设备是可选的一层 | 多设备是并行度参数 P | 避免两套代码路径分裂 |
| 共享黑板 | 事件日志 + 证据契约 | 可变共享状态是分布式最难的部分，且没人实现 |
| 观测是三块并列小格 | 观测是横切（trace_id 贯穿） | 分布式最怕"不知道哪台哪步错"，没 trace 就是黑箱 |
| 12 架构是并列能力块 | 策略注册表 + 路由 + 各自校验器 | 12 份并列清单=12 份维护负担 |
| MCP / A2A 都在入口层平铺 | MCP 先做，A2A 后置且只补子集 | 孪生姊妹走 agents_lang 更快；A2A 是给"别人家的 agent"用的 |

保留不动的：验收在闭环里且有失败回环、能力块复用旧组件、四平台并列（Termux 一等公民）、六入口都保留（但只做适配器）。

---

## 3. 结构树

### 3.1 现有相关结构（实测存在）

```
xlly_harness/
├── arch/                      # 策略层：12 个架构
│   ├── base.py                # 架构基类
│   ├── react.py
│   ├── plan_execute.py
│   ├── reflexion.py
│   ├── debate.py
│   ├── union.py
│   ├── probe.py
│   ├── port.py
│   ├── frugal.py
│   ├── cascade.py
│   ├── fleet.py               # 多设备（未来收进 dispatch）
│   ├── peers.py               # 对端 helper（不是 ArchBase 策略）
│   ├── tournament.py
│   ├── xlly.py                # 自研架构（12 个策略之一）
│   ├── verifiers.py           # 校验器（策略校验的挂点）
│   └── __init__.py
├── agents/
│   ├── autopilot.py           # 单机闭环（已在位）
│   └── ...
├── agents_lang/
│   └── fleet.py               # 设备名册 / 派发（已在位）
├── tools/
│   └── registry.py            # TOOLS / TOOL_MAP / CORE_TOOLS
└── docs/design/arch/
    ├── arch_layer_spec.md     # 旧架构规范
    └── xlly_next_arch.md      # 本文档
```

### 3.2 目标结构（新增部分，全部 opt-in）

```
xlly_harness/
├── core/                          # 【新】内核：唯一流程
│   ├── loop.py                    # 【变更】不新建：内核已在 agent/self_orchestration.py；此处只保留为未来收敛目标
│   ├── goal.py                    # 目标 + 验收标准的数据结构
│   ├── dag.py                     # 任务图：依赖 / 写作用域 / 就绪判定
│   ├── dispatch.py                # 【关键】唯一派发接口，本地与跨设备同签名
│   └── evidence.py                # 证据对象与校验
│
├── fabric/                        # 【新】横切 A：设备层（供给并行度）
│   ├── registry.py                # 名册 / 探活（复用 agents_lang）
│   ├── caps.py                    # 能力卡
│   ├── lease.py                   # 租约 + 幂等键
│   └── degrade.py                 # 断线降级：P 自动收敛
│
├── protocol/                      # 【新】横切 B：协议层
│   ├── journal.py                 # 事件日志（append-only）
│   ├── contract.py                # 证据契约（跨设备交付格式）
│   └── mcp/                       # MCP 适配器（P1）
│       └── server.py
│
├── observe/                       # 【新】横切 C：观测层
│   ├── trace.py                   # trace_id / span
│   ├── cost.py                    # 成本归因
│   └── replay.py                  # 事件回放
│
├── arch/                          # 保留：12 个策略实现
│   └── catalog.py                 # 【新】策略注册表 + 路由规则
│
└── plugins/                       # 保留
```

**原则：全部新增目录，不改现有文件的行为。**
需要接线的现有模块只有三处（都遵循 opt-in、默认关）：

1. `arch/__init__.py` —— 注册 catalog，读不到就用旧逻辑
2. `agents/autopilot.py` —— 允许把执行段替换成 core.loop（开关 `ARCH_CORE_LOOP=1`）
3. `agents_lang/fleet.py` —— 派发改走 core.dispatch 适配层（开关 `ARCH_UNIFIED_DISPATCH=1`）

---

## 4. 内核：六个环节的契约

每个环节都规定**输入 / 输出 / 失败语义**。契约的意义：任何一环可以替换实现，只要守着契约。

### 4.1 目标理解 `goal_intake`

- 输入：原始诉求（自然语言）+ 上下文
- 输出：`Goal{ objective, acceptance[], constraints[], budget }`
- 规则：**验收标准拿不到就不许开工**。可以先问用户（`ask_user`），不许猜。
- 失败语义：目标含糊 → 返回 `NEED_CLARIFY`，不是 `FAILED`（前者可重试，后者不该重试）

### 4.2 分解 `decompose`

- 输入：`Goal`
- 输出：`TaskGraph`，节点 `Node{ id, title, deps[], write_scopes[], est }`
- 规则：
  - 依赖显式（DAG，禁止隐式顺序）
  - **写作用域先占位**：两台设备不许同时写同一路径
  - 节点粒度：能独立验收的最小单位
- 失败语义：图不可解（循环依赖）→ `FAILED`，且必须给出冲突环

### 4.3 派发 `dispatch`（本方案的核心）

```
dispatch(node, workers) -> Assignment
```

- `workers` 是可用执行者列表（本地 + 各对端），长度即并行度 P
- **本地执行与跨设备委托走同一个签名**：本地 worker 就是 `LocalWorker`
- 每个 assignment 带：`lease_id`、`idem_key`、`trace_span`
- 规则：
  - 同一 `idem_key` 只能被认领一次（租约会拦）
  - 对端不可用 → 回队列，不丢活
  - P 的取值 = `min(就绪节点数, 可用 worker 数)`
- 失败语义：无可用 worker → 等待或降级为串行，不报错

### 4.4 执行 `execute`

- 输入：`Assignment`
- 输出：`Artifact[]` + 工具调用记录
- 规则：
  - 策略由 `arch/catalog` 按任务特征选，不写死在代码里
  - 所有工具调用必须挂到当前 `span`，供观测层归集

### 4.5 验收 `verify`

- 输入：`Artifact[]`
- 输出：`Verdict{ passed, evidence[], reasons[] }`
- 规则：
  - **证据就是命令 + 输出摘要**，不是"我觉得做完了"
  - 跨设备交付同样格式，对端不能自证
  - 空证据 → `passed=false`，理由写 `NO_EVIDENCE`
- 失败语义：证据不足属于"未完成"，不是"失败"（可补证据再验）

### 4.6 反思重规划 `replan`

- 输入：`Verdict(passed=false)` + 已完成节点集合
- 输出：新的 `TaskGraph`（只含未完成部分）
- 失败分类（决定怎么重排）：
  - `GOAL_WRONG` → 回到 4.1，重新问用户
  - `STEP_WRONG` → 换策略或换 worker，重跑当前节点
  - `EVIDENCE_SHORT` → 原路补证据，不重跑
- 规则：已完成的节点不重跑（重放安全）

---

## 5. 三条横切

### 5.1 横切 A：设备层（供给并行度）

职责单一：**回答"现在有几台能干活、每台能干啥"**。它不决定流程。

| 组件 | 职责 | 现状 |
|---|---|---|
| 名册 / 探活 | 谁在线 | 已在位（agents_lang） |
| 能力卡 caps | 平台 / 标签 / 电量 / 忙闲 | 已在位（peer_caps） |
| 租约 + 幂等 | 同一子任务只被认领一次 | 待做 |
| 断线重连 | 对端消失 → 回队列 | 部分（有重连，无回队列） |
| 降级收敛 | P 自动降到可用设备数 | 待做 |

并行度刻度（只是数字，不改路径）：

```
P=1    单设备（默认）
P=2    结对
P=3~5  编队
P=N    网格 / 联合
```

### 5.2 横切 B：协议层

| 通道 | 用途 | 优先级 |
|---|---|---|
| agents_lang | 孪生内网，主力 | 已在位 |
| MCP | 对外暴露能力 | P1 |
| A2A | 对接别人家的 agent | 后置，只补子集 |

**为什么不做共享黑板**：黑板是可变共享状态，要解决并发写、冲突、谁赢。改法见 §6。

### 5.3 横切 C：观测层

- `trace_id`：一个目标一个 id，**跨设备传递**
- `span`：派发 / 执行 / 验收 各自成段，同一 trace 串起来
- 成本：按任务归因（现在只有全局账本）
- 重放：事件日志回放，复现故障

**优先级判断：这一条比补 MCP/A2A 更重要。**
没有 trace，多设备就是黑箱——只知道失败，不知道哪台哪步失败。先把眼睛装上，再长手。

现状：`cost_digest` / `self_progress` / `health.report` 都在，但各设备各记各的，拼不出一次跨设备任务。

---

## 6. 事件日志与证据闸门

### 6.1 为什么不用黑板

| 黑板（否决） | 事件日志（采用） |
|---|---|
| 可变共享状态 | 只追加 |
| 并发写要加锁 | 追加天然无冲突 |
| 冲突要合并，还得决定谁赢 | 不合并，看最后一条 |
| 改错了查不出来 | 可重放、可审计 |
| 图上有一框，代码里没有 | 实现成本低，接现有 sqlite |

### 6.2 事件模型

```
Event {
  id          : 单调递增
  trace_id    : 一次目标贯通的 id
  span_id     : 派发 / 执行 / 验收
  ts          : 时间戳
  actor       : 谁（设备名 / 本地）
  kind        : goal | plan | dispatch | artifact | verdict | replan | note
  payload     : 结构化内容
  evidence    : 仅 verdict 必填 —— { cmds[], outputs[] }
  prev        : 前一条 id（用于校验链完整）
}
```

三条硬规则：

1. 只追加，不 update 不 delete（要"撤销"就追加一条 `replan`）
2. `kind=verdict` 时 `evidence` 必填且非空
3. `prev` 必须指向真实存在的前一条（链断裂即数据损坏，启动自检要报）

### 6.3 证据契约（跨设备交付格式）

```
Delivery {
  task_id   : 对应 DAG 节点
  trace_id  : 继承
  summary   : 一句话结论
  evidence  : [
    { cmd: "python tests/run_quick.py --strict", out: "212 passed" },
    { cmd: "git diff --stat", out: "2 files changed, 14 insertions(+)" }
  ]
  caveats   : 未验证项 / 已知局限（可为空，但不许漏）
}
```

验收方**只认这个格式**。对端说"完成了"但没有 evidence → `NO_EVIDENCE` → 不算完成。

---

## 7. 策略注册表

12 个架构不应该是 12 份并列清单，那等于 12 份维护负担。改成注册表：

```
Strategy {
  name      : "plan_execute"
  when      : 路由条件（任务特征谓词）
  cost_mult : 相对 react 的倍数（实测值）
  verifier  : 自己的验收校验器（必填）
  fallback  : 失败退回哪个策略
}
```

路由规则（按顺序匹配，命中即用）：

| 任务特征 | 策略 | 依据 |
|---|---|---|
| 默认 / 特征不明 | react | 最省，基线 |
| 步骤 ≥3 且依赖明确 | plan_execute | 分解收益大 |
| 需要自我纠错、有明确验收 | reflexion | 有验收才有反思价值 |
| 有争议结论、要多视角 | debate | 单视角易漏 |
| 可拆成独立子任务 | union | 拆解后合并 |
| 需要事实核验 | probe | 探测式验证 |
| 跨设备 / 跨平台 | port | 平台差异交给它 |
| 预算紧、可接受降级 | frugal | 少调用 |
| 高风险、要双查 | cascade | 需配校验器 |
| 多设备并行 | fleet | 并行度 > 1 时 |
| 自研路由 / 多策略 | xlly | 按特征路由到现有架构 |
| 竞赛 / 择优 | tournament | 多方案挑最好的 |

**硬要求：没有 verifier 的策略不许路由到。**
依据是作者自己的实测：`cascade` 未配校验器时与 `react` 同价（1.0x），等于白挂一层。
（注：这里的“没有”指**应配而漏配**；`react`/`debate`/`fleet` 等策略可以显式声明
`verification=model|none`，不能用一个 `verifier=None` 把全部策略一刀切拒掉。）

---

## 8. 落地阶段

每个阶段都可独立上线、独立回滚，默认全部 opt-in（开关默认关）。

### P0 · 眼睛和账本（不改流程，只加观测）

- 新增 `observe/trace.py`：`trace_id` 从目标派生，跨设备随 `Delivery` 传递
- 新增 `protocol/journal.py`：事件追加到 sqlite，独立表
- 接线：`execute` / `verify` 落事件

**验收标准（可测）**：
1. 单设备跑一个任务，能按 `trace_id` 查出完整事件链（goal→plan→artifact→verdict）
2. 两台设备协同一次，同一个 `trace_id` 能拿到两边的事件（这是现在做不到的）
3. 关掉开关，行为与今天**逐字节一致**

### P1 · 统一派发（核心一刀）

- 新增 `core/dispatch.py`：本地与跨设备同签名
- `agents_lang/fleet.py` 改为适配层，逻辑不变（只搬家，不改行为）
- 开关 `ARCH_UNIFIED_DISPATCH=1` 生效

**验收标准**：
1. P=1 时，路径与旧 autopilot 完全等价（同样的工具调用序列）
2. P=2 时，两个子任务能落到两台设备，各自带 lease + idem_key
3. 对端中途掉线，子任务回到队列被另一 worker 接手，不丢不重

### P2 · 证据契约 + 策略注册表

- 把 `team_task_complete` 的 evidence 规则提升为全体系 `Delivery` 契约
- 新增 `arch/catalog.py`：路由 + verifier 必填校验

**验收标准**：
1. 提交空证据被拒（已有行为，扩展到全路径）
2. 12 个策略全部登记了 verifier，缺一个启动自检就报警
3. 路由命中率可统计（哪个特征选了哪个策略，能出报表）

### P3 · MCP 入口（对外）

- `protocol/mcp/server.py`：暴露工具集 + 内核能力
- 只做只读 + 低风险写，高危操作仍走审批闸门

### P4 · 后置

- A2A 子集（等真有外部 agent 要对接再做）
- 黑板：**不做**，除非出现事件日志解决不了的具体需求（届时需要单独论证）

### P5 · 实现进度（2026-10-24）

| 项 | 状态 | 口径 |
|---|---|---|
| P0 trace | ✓ 代码 + T9/T10 实跑 | `observe/trace.py`，`xl-<16hex>`；关闭时空 id |
| P0 journal | ✓ 代码 + T9/T10 实跑 | `protocol/journal.py`，JSONL 而非 sqlite（见下） |
| P1 dispatch | ✓ 2026-10-25 组合回归 | `core/dispatch.py`，`XLLY_UNIFIED_DISPATCH` 默认开（显式 0 回旧路径；T0/T11/T12 已验） |
| P1 并行 P | ✓ 2026-10-25 组合回归 | `dispatch_many()` + 租约/幂等 + 写作用域分批；本地只主线程 |
| P2 Delivery | ✓ 2026-10-25 组合回归 | `protocol/contract.py`；空 evidence 不合法 |
| P2 catalog | ✓ 2026-10-25 组合回归 | 12 策略 + `route()` 硬校验 |
| P1 queued 回捞 | ✓ T23 实跑通过 | `PeerWorker.poll` + `_recover_queued`；真机 `fetch_status` 并入 P1 真机项 |
| P1 真机 P≥2 | ○ 未验证 | 无对端设备；含真机 `fetch_status` 回捞 |
| P3 MCP / P4 A2A | ○ 未开始 | 本图只标位置，无实现 |

**Mesh Spec 已收敛（2026-10-25，G8）**：`.trae/specs/agent-mesh-v1.md` 新增 §0.1，
明确「多设备 = `core.dispatch` 的 P 参数，不是第二编排层」；MissionBlackboard
标【废弃】，改 append-only journal；v1 正文保留作决策史。实现侧真机 P≥2 仍未验证。

**journal 用 JSONL 而不是 sqlite**：append-only 语义天然、零依赖、不动现有五库；
路径 `ROOT_DIR/journal/<trace_id>.jsonl`。本文 §8 早先写的“追加到 sqlite 独立表”
是设计初稿，已被 handoff T2 的实测口径取代。

**P=1 与 P=N 同一条路**：`self_orchestration` 只有一个调度器，按“就绪批”取步骤；
P=1 时批大小 1，顺序与旧实现一致；P>1 时只有执行者变化，验收/证据/收据不变。

---

## 9. 兼容性与风险

### 9.1 兼容性承诺

- 所有新能力 opt-in，开关默认关
- 关掉后行为与今天一致（这是 P0/P1 的验收硬项）
- 不改任何现有配置文件格式
- 新增表独立，不动现有五库的表结构

### 9.2 已知风险

| 风险 | 说明 | 应对 |
|---|---|---|
| 双层派发期 | P1 期间新旧两条路并存，可能一方有 bug 另一方没测 | 适配层只搬家不改行为；旧路径保留到 P2 结束 |
| trace 传递断链 | 对端不认 trace_id 就断 | `Delivery` 里强制带，缺失即降级为独立 trace 并告警 |
| 事件日志膨胀 | 只追加不删，长期变大 | 按 trace 归档 + 冷数据压缩（不是裁剪） |
| 租约泄漏 | 认领后对端死了，节点卡住 | 租约带超时，过期自动回队列 |
| 12 策略维护成本 | 边界会漂 | 路由表集中在一处，改路由不改实现 |

### 9.3 未验证项（必须如实标注）

- 除标注"已在位 / ✓"的部分外，其余均为设计或**代码已落但未跑过**（见 §8 P5）
- 并行度 P>1 的真实链路**没有端到端跑通过**；目前只过了假 peer 契约层
- journal 采用 JSONL 独立目录，不动五库；**未做长期膨胀/归档压力验证**
- MCP / A2A **完全没有实现**，只有设计位置
- queued（对端已接受、尚未回传）之后的异步结果回收未做；本轮只如实记排队

---

## 10. 一句话总结

把"多设备"从一层降级成一个参数，把"共享黑板"换成"只追加日志 + 证据闸门"，把"观测"从三块小格子提成横切。
其余的（12 架构、569 工具、四平台、目标模式）全部保留，不重造。

一台设备时它安静地转，N 台时同一颗核在几个身体里同时转——但那个"我"还是一个。

---

*本文档与架构图 `xlly_next_arch.html` 配套；图内数字取自本机实测，文中"待做"项尚未实现。*

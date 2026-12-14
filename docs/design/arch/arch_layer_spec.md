# XLLY 自研架构层（arch/）完整规格

版本：0.1.0 ｜ 落地目录：`xlly_harness/arch/`
本文档描述**已实现**的架构层（十二个架构全部落地）。凡未逐行核实的推断，文中标注 [未核实]。

---

## 1 这是什么层

XLLY 原本只有一个推理形态：`agent/loop.py` 的 ReAct 循环。架构层把"**怎么想**"
从主循环里剥出来，变成可切换、可注册、可自研的一层。

三层正交：

```
modes/   决定「这一轮允不允许动手」  —— 工具拦截、审批门、提示扩展、优先级叠加
arch/    决定「这一轮怎么想」       —— 一次性 ReAct？先规划？自评重来？多方辩论？分工拼接？
loop/    决定「怎么执行」           —— run_agent：思考 -> 调工具 -> 观察
```

叠加顺序：**模式先拦截，架构再决定推理形态**。两者不是同一层，不互相替代。

### 1.1 三条铁律（写在 base.py 模块头，非本文发明）

1. 默认架构 `react` = 现有 `loop.run_agent` 的**同一份行为**，本层只做转发。
   未显式选择时行为逐字节不变。
2. 各架构必须有**真实差异**（提示词 / 轮次 / 调用次数 / 收敛方式），不许换皮。
3. 零新依赖：只用 stdlib 与现有模块；不写 print，日志走 logger。

---

## 2 核心抽象

### 2.1 ArchContext —— 一次架构运行的上下文

```python
ArchContext(goal="", history=None, hook=None, on_step=None,
            runner=None, loop_runner=None, max_steps=None, max_rounds=None,
            max_tokens=None, debaters=None,
            workspace="default", session="main", data=None, **kw)
```

| 注入点 | 作用 | 默认解析 |
|---|---|---|
| `runner` | 跑一个角色子 agent：spec -> (tid, text) 或 text | `agents.orchestrator.run_one` |
| `loop_runner` | ReAct 循环：`run_agent(user_input, history, hook, max_steps)` | `agent.loop.run_agent` |

两个注入点是**测试能离线跑**的关键 —— 测试传桩函数，无网无模型即可跑通全流程。

主要方法：

| 方法 | 说明 |
|---|---|
| `ask(role, task, system_prompt=None, pin=False, history=None) -> str` | 跑一个角色子 agent，用量并入本 ctx |
| `run_loop(goal)` | 跑一次 ReAct 主循环 |
| `emit(kind, data)` | 推事件：hook（行内渲染）与 on_step（外部收集）双通路，失败静默 |
| `note(what, detail)` | 记一条执行记录进 `records` |
| `tokens()` / `usage_source()` / `elapsed()` | 用量与耗时 |

字段：`rounds`、`max_rounds`、`max_tokens`、`records`、`history`、`on_step`。

关于 `ask()` 的口径（值得单独记一笔）：它**不再**用专家模板覆盖系统提示、
**不再**塞 allowed_tools 白名单、**不再**把子 agent 与对话历史隔开。
理由写在源码里：子 Agent 是跟主 Agent 一样干活的 agent，架构层只决定
"编排形态"（谁先谁后 / 要不要自评 / 要不要收敛），不决定子 Agent 怎么干。

同时 `ArchContext` 上有一道**成本闸**：轮次或 token 超限就返回原因字符串
（空串表示还能继续）。

### 2.2 ArchBase

```python
class ArchBase(ABC):
    name: str = ""
    desc: str = ""
    priority: int = 50
    needs: tuple = ()          # 需要哪些注入点，供 describe() 展示

    @abstractmethod
    def run(self, goal, ctx, on_step=None) -> dict: ...

    def limits(self) -> dict: ...   # 读 ARCH_MAX_ROUNDS / ARCH_MAX_TOKENS
    def describe(self) -> dict: ... # name/desc/priority/needs/limits
```

新增架构只需继承并实现 `run()`。

### 2.3 make_result —— 统一结果体

```python
make_result(name, ok, output="", **kw)
```

预置字段（四个架构返回同一套，调用方不必分支）：

| 字段 | 含义 |
|---|---|
| `ok` | 是否成功 |
| `arch` | 架构名 |
| `output` | 最终产出文本 |
| `steps` | 步骤列表 |
| `rounds` | 轮次 |
| `tokens` | 用量 |
| `usage_source` | `provider`（真实值）/ `unknown`（拿不到，绝不编数） |
| `reason` | 失败或未达标原因 |
| `elapsed` | 耗时 |
| `records` | ctx.records 快照 |

各架构可再加 `evidence` 字段放自己的证据（见第 3 节）。

### 2.4 ArchRegistry 与 run_arch

```python
REGISTRY.register(arch, force=False)   # name -> 实例，幂等
REGISTRY.get / has / names / default_name

run_arch(name, goal, ctx=None, on_step=None, **ctx_kw) -> dict
```

`run_arch` 做的三件事（都在源码里，是踩坑后补的）：

1. **异常兜底**：架构抛异常不往上冒，转成 `make_result(ok=False, reason="类型: 消息")`；
   架构返回非 dict 也兜住。
2. **用量结算**：架构自己拿到的 sink 优先；没拿到就用 `token_delta(before)`
   取进程级真实差值，并把 `usage_source` 置为 `provider`。
3. **补齐元数据**：`records` / `rounds` / `elapsed` 架构没显式给时，用 ctx 的真实值补。

第 3 条是实测踩过的坑：`make_result()` 会预置零值，若不补，
"证据"字段就永远是空的。

---

## 3 十二个架构规格

定位按 **priority 升序**（数字小 = 更靠近默认行为）：

| # | name | priority | needs | 一句话 |
|---|---|---|---|---|
| 1 | react | 10 | ("loop",) | 默认，纯转发 |
| 2 | plan_execute | 20 | ("runner","loop") | 先规划后执行，不重规划 |
| 3 | reflexion | 30 | ("runner","loop") | 执行后强制自评，不过关带批评重来 |
| 4 | debate | 40 | ("runner",) | 同题多角色独立答，critic 收敛 |
| 5 | union | 45 | ("runner",) | 切 lane 分工，接缝检查（硬闸）后合成 |
| 6 | probe | 50 | ("runner","loop") | 列未知项，实测决定性那个，未核实的如实标注 |
| 7 | port | 55 | ("runner","loop") | 勘察宿主能力，按平台分支规划，交付附平台矩阵 |
| 8 | frugal | 60 | ("loop","runner") | 按上下文余量决定步数与是否补轮，每步记账、如实早停 |
| 9 | cascade | 65 | ("loop",) | 最省档先试 -> **代码校验**判过不过 -> 不过才升档 |
| 10 | tournament | 70 | ("loop",) | 换不同做法角度分别试 -> **代码校验**裁定 -> 命中即停 |
| 11 | xlly | 75 | ("runner","loop") | **专属融合**：按目标特征挑上面这些形态来编排，交付附收据 |

### 3.1 react（priority 10）

- **机制**：不做任何推理编排，转发 `ctx.run_loop(goal)`。
- **为什么必须纯转发**：硬约束是"不改 run_agent 默认行为"。react 就是它本人 ——
  同一份函数、同样参数、同样返回值、同样 hook 事件流。
- **测试钉死的三点**（tests/arch_base_test.py 用注入假 loop）：不追加提示词、
  不套额外轮次、输出原样返回。
- **evidence**：`loop_calls=1`、`steps_recorded`、`extra_prompts=0`。

### 3.2 plan_execute（priority 20）

- **机制**：开头多一次规划调用，拿到编号计划再动手；计划一旦产出即固定，
  某步失败只记下继续下一步，**绝不中途重排**；每步在独立上下文跑，
  前序只以文本摘要带入。
- **与 react 的真实差异**：react 边想边做、模型自己在循环里随机应变；
  本架构是"计划先行且不可变"。
- **复用**：`kernel/planner.frame()`（同一份 5 步框架措辞）、
  `agents/autopilot._extract_json_array()`（JSON 抠取）、
  `autopilot.looks_failed()`（失败判据，不另写一套）。
- **兜底**：JSON 解析失败时用 `split_numbered()` 解析 `1. / 1) / - ` 形式的编号清单。
- **evidence**：`plan_calls`、`loop_calls`、`replans(=0)`、`planned_steps`、`failed`。

### 3.3 reflexion（priority 30）

- **机制**：每轮执行后**一定**多花一次 critic 调用做自评；拿到 NOT OK 就把
  批评当下一轮输入重来。代价是每轮多一次调用，换来"没有验收就结束"更难发生。
- **解析口径**：`_verdict()` 只认 PASS / NOT OK。**既没说 PASS 也没说 NOT OK 时
  按"没过"处理**并如实说明 —— 不装作通过。这是刻意的保守。
- **复用**：`kernel/reflect.worth_reflect()` 与 `remember()`（同一套
  episode_remember 契约）、轮次与 token 闸与 goal 模式同源。
- **evidence**：`loop_calls`、`reflect_calls`、`rounds`、`passed`、`extra_prompts`。

### 3.4 debate（priority 40）

- **机制**：同一问题交 2~3 个角色**独立**作答（彼此看不到对方答案），
  再由 critic 收敛。critic 判打回则带批评进入下一轮。
- **角色来源**：`ctx.debaters` 优先，否则读 `config.ARCH_DEBATE_ROLES`，
  默认 `["architect", "researcher"]`；分隔符支持中英文逗号，最多 3 个。
- **打回原因**：复用 `team_engine._reject_reason()` 判"是不是打回"，
  本地 `reject_detail()` 从 `VERDICT: REJECT: xxx` 里取**具体原因正文**。
  这个区分是必要的：team 模式只需知道"被打回了"，辩论必须把原因原样喂给下一轮，
  否则"带批评重来"退化成"重来一遍"。
- **复用**：`team_engine.Budget`（轮次/token/时间/连续失败四道闸）、
  `team_engine._reject_reason`、`shared_context.SharedContext`。
- **收敛要求**：指出哪些结论有分歧、分歧的根因。

### 3.5 union（priority 45，[2026-10-11] 已落地：`arch/union.py`）

完整设计见 `docs/union_arch_design.md`。此处只记规格要点：

- **与 debate 的根本差异**：debate 是**冗余结构**（同一个问题发给多人，产出互相
  覆盖，靠裁决收敛，怕"共识假象"）；union 是**分解结构**（一个目标切成互补 lane，
  产出互不覆盖，靠接口对齐拼接，怕"接缝断裂"）。
- **四阶段**：SPLIT（切 2~4 条 lane）-> BUILD（各 lane 独立推进）-> SEAM（接缝检查）
  -> MERGE（合成，缺口如实标注不编造）。
- **lane 契约**：`deliverable` / `requires` / `provides` / `confidence`。
- **唯一硬闸**：`seamCheck()` 用 requires 与 provides 做匹配，**不调模型**。
  现有四个架构全部把"一致性"交给模型自觉，union 在接缝处插一道代码闸。
- **退化策略**：切分失败退化为单 lane，不报错；lane 产出 JSON 解析失败时
  降级为纯文本并把 confidence 记 0.3，evidence 里记 `unstructured` 计数；
  MERGE 返回空/失败串时用各 lane 产出兜底拼装（`merge_fallback` 记 True）。
- **落地实证**（`tests/arch_union_test.py`，离线）：四阶段各调用一次
  （SPLIT 1 + BUILD 每条 lane 1 + MERGE 1）；`seamCheck` 单测覆盖
  "无人认领必报缺口 / 自己 provides 不算接上 / 子串双向匹配 / 脏数据不抛"；
  三条退化路径全部不抛异常；`list_archs()` 返回 5 项，默认仍是 react。
- **实现时的两处偏离设计稿**（都已写进代码注释）：
  1. `parseLanes` 改为**先过滤垃圾条目再切片** —— 原稿先 `[:MAX_LANES]` 再过滤，
     一个非 dict 条目会白占一个 lane 名额；
  2. Budget 只当**成本闸**（token/时间/连续失败），轮次不参与判定，
     否则四阶段流水线会被"轮次"提前掐断；轮次如实标 `rounds=1`。

> **一致性修正（已落地）**：union 设计稿里 `needs` 写成了 `("ask", "budget")`，
> 与其余架构的命名口径（`"runner"` / `"loop"`）不一致 —— `ctx.ask` 底层走的就是
> runner。落地时已按 `needs = ("runner",)` 实现；`priority` 也按本表取 **45**
> （设计稿代码里写的是 40，会与 debate 并列，落地时已修正）。

---

### 3.6 probe（priority 50，[2026-10-11] 已落地：`arch/probe.py`）

完整设计见 `docs/arch_probe_design.md`。要点：

- **分歧轴**：证据获取。其余五个都把"模型已经知道的东西"当可用前提；probe 把**未知项**
  当一等对象，交付前必须把决定性的那个测出来 —— 它治的失败模式是**未验证的自信**。
- **五阶段**：FRAME（列未知项）-> RANK（纯代码排序）-> PROBE（走真实工具核实）
  -> UPDATE（纯代码更新/判停机）-> COMMIT（带证据表交付，未核实单列）。
- **三处硬逻辑**（本层除 union 的 `seamCheck` 之外第二处不靠模型的地方）：
  `rank_unknowns()` 得分 `影响 x (1-把握) x 阻塞加权 / 成本`；
  `must_stop()` 预算 > 次数上限 > 连续 2 次无新增事实（指纹判定，防探测过载）；
  `blocking_unverified()` 交付闸 —— 产出里**必须**有显式「未核实」段，没有就由代码补。
- **状态语义**：`open` 可测 / `still_unknown` 测过没结果**不重测** / `resolved` 已核实。
- **退化**：列不出未知项 -> 单探测；探测空手 -> still_unknown；汇总失败 -> 兜底拼装。
- **配置**：`ARCH_PROBE_MAX`（默认 3）限制探测次数，可被 `arch_probe_max` 覆盖。
- **证据**：`code_gates=["rank_unknowns","must_stop","blocking_unverified"]` 把"用了哪几处
  代码判定"写进 evidence。

### 3.7 port（priority 55，[2026-10-11] 已落地：`arch/port.py`）

完整设计见 `docs/arch_port_design.md`。要点：

- **分歧轴**：平台可迁移性。其余架构默认"能在我这台机器上跑 = 这事成立"，
  port 把**宿主能力面**当一等约束 —— 它治的失败模式是**单平台假设**。
- **五阶段**：SURVEY（代码勘察宿主）-> PLAN（带平台分支）-> GATE（代码判定）
  -> ACT/VERIFY（本机执行 + 本机手段核对）-> REPORT（交付附平台矩阵）。
- **三处硬逻辑**：`build_profile()`（复用 `platforms/` 适配层 + 内置踩坑表）；
  `classify_step()`（**能力标签模型**：need ⊆ able -> native ｜ 含本机专有标签 -> host_only
  ｜ 缺一部分但有本机分支 -> branch ｜ 只给别平台做法 -> impossible）；
  `port_gate()` + `matrix_block()`（impossible 先改写一轮、仍不行就 `ok=False`；
  host_only 必须在产出里带「平台矩阵」段，模型漏写由代码补）。
- **它是本层唯一会 `ok=False` 的架构**："本机做不到"不是可以含糊交付的东西。
- **配置**：`ARCH_PORT_MAX_STEPS`（默认 3）限制本机实际执行步数；
  `ARCH_PORT_CHECKS` + `ARCH_PORT_REMOTE_CMD` 开启**双机验证**（MULTI 阶段：同一组
  只读检查两端各跑一遍、代码比对；没配就明确 skipped），详见 `docs/arch_port_design.md` §8b。
- **证据**：`code_gates=["build_profile","classify_step","port_gate"]`，外加平台/能力面字段。

### 3.8 frugal（priority 60，[2026-10-11] 已落地：`arch/frugal.py`）

完整设计与依据见 `docs/arch_frugal_design.md`、`docs/token_economy_research.md`。要点：

- **分歧轴**：信息经济学。其余七个回答"怎么想"，frugal 回答"**这次想值不值、想多深**"。
  依据是自家账本：prompt:completion = **250:1**、平均每次调用 prompt **209,497 token**、
  固定开销（system + 工具 schema）**28k~51k 字符/次**。
- **五段**：AUDIT（代码量上下文账）-> BUDGET（余量换单轮步数上限）-> ROUND（真机执行，
  每轮取真用量）-> DECIDE（产出够就停 / 过薄才补轮）-> REPORT（交付 + 成本账单段）。
- **三处硬逻辑**：`context_state()`（复用 `agent/context`，不重造度量）、
  `plan_budget()`（**余量充足时单轮步数 = MAX_STEPS，与 react 对齐**）、
  `should_step()`（**产出够就不再补轮** —— 省钱核心）；另有 `overhead_advice()`
  在固定开销 ≥50% 预算时直接建议"按需加载工具 schema，而不是删历史"。
- **遵守既有约束**：**不改写任何历史内容**（`content_untouched=True`，尊重"不许省略"）；
  可开关；默认仍 react；用量取真值、**没真值就写 null + unknown，不编数**。
- **配置**：`ARCH_FRUGAL_MAX_ROUNDS`(2) / `ARCH_FRUGAL_MIN_OUTPUT_TOKENS`(24) /
  `ARCH_FRUGAL_STEP_CHARS`(2000) / `CONTEXT_LEDGER`(True)。
- **配套账本**：`agent/context_ledger.py` 按**每次调用**记账（追加 JSONL，可关），
  提供 `summarize()` 与 `prefix_stable_chars()`（缓存友好度）—— 优化没有账单就只能猜。

### 3.9 cascade（priority 65，[2026-10-11] 已落地：`arch/cascade.py`）

完整设计见 `docs/arch_cascade_design.md`。要点：

- **分歧轴**：验证器驱动的投入分配。与 frugal 的分工 —— frugal 管"想多深"（预算余量 + 产出厚度），
  cascade 管"**先花多少、够不够、不够再加**"，而"够不够"由**代码校验器**回答。
- **五段**：CONTRACT（挑校验器）-> LADDER（档位表）-> TRY -> CHECK（**真跑校验**）
  -> ESCALATE（通过即停）/ EVIDENCE。
- **校验器**（代码，不调模型）：`file_exists` / `file_contains`(正则) / `json_valid` /
  `shell`（退出码）；异常一律当"不通过"，不往上抛。
- **安全不变量**：**没有代码校验器的目标不许用便宜档**（只给完整档），
  否则就成了"省了 token 丢了正确性"。
- **按调用切模型（[2026-10-11] 已接通）**：`stream_completion(..., model=)` /
  `run_agent(..., model=)` / `orchestrator` 读 `task_spec["model"]` /
  `ArchContext.ask|run_loop(model=)`；配置 `ARCH_CHEAP_MODEL`（默认空 = 不切，行为不变）。
  主循环那条路走**线程局部覆盖**（因为 `_stream_with_hook` 被 `kernel/planner` 包成
  `wrapped(history, hook)`，不吃额外关键字参数）。`supports_model()` 判定被调 loop 是否
  接受 `model`：不接受就**不硬传**、记 `model-ignored`，`model_rungs_supported` 如实为
  False —— 不假装切过模型。
- **配置**：`ARCH_CASCADE_CHEAP_STEPS`(6) / `ARCH_CASCADE_RETRY`(1) /
  `ARCH_CASCADE_STRONG_REF_TOKENS`(0，>0 才估算节省)。

### 3.10 tournament（priority 70，[2026-10-11] 已落地：`arch/tournament.py`）

- **分歧轴**：多角度 × 代码裁定 × **命中即停**。与 cascade 的区别：cascade 换的是**模型档位**，
  每次还是同一做法；tournament 每次换**做法角度**（最小改动 / 先复现 / 先定契约 / 照搬既有）。
- **四段**：ANGLES（纯代码挑角度，按目标线索排序）-> TRY -> CHECK（真跑校验器）
  -> DELIVER（一命中立刻停，后面的角度不跑）。
- **不吹牛**：没有可用校验器时**只试一次**，并在 evidence（`has_code_judge=False`）与交付文本里
  写明"没有做多角度选优"。

### 3.11 xlly（priority 75，[2026-10-11] 已落地：`arch/xlly.py`）—— **XLLY 专属融合架构**

完整设计见 `docs/arch_xlly_design.md`。要点：

- **分歧轴**：各并列形态（v2 M4 起目录共十一种，含 fleet）各自回答"**怎么想**"的一种
  答案；xlly 回答的是"**这次该用哪几种、按什么顺序、什么时候停、停下来凭什么**"——
  它是**编排层**，不是"又一种想法"。
- **三处硬逻辑**（纯代码，不调模型）：`signals(goal)` 语义信号 -> `profile_of()` 特征面
  （信号 + port 的宿主能力面 + verifiers 的代码校验器 + frugal 的预算账）-> `route()` 形态清单
  （确定性、有界、只从形态目录里挑，**绝不挑自己**）。
- **四段**：PROFILE -> ROUTE -> RUN（逐段跑，段后跑代码闸，**命中即停**）-> DELIVER
  （结论 + 形态收据 + 代码判定 + frugal 账单 + 未验证项）。
- **诚实不变量**：没有代码校验器时不许说"选优/裁定"；量不到上下文账时不假装省；
  每段单独记账、失败如实列出；段数硬上限 `ARCH_XLLY_MAX_STAGES`(4)。

### 3.12 fleet（priority 44，[2026-10-17 v2 M4] 已落地：`arch/fleet.py`）—— **编队协作（跨设备多现实）**

- **分歧轴**：同一份简报发多台设备各自作答、本机汇判。与 debate（同一台机器的多角色）
  区分：分歧来自**环境不同**（平台/数据/模型），不是立场不同；与 union（一台机器内切
  lane）区分：分工发生在**设备之间**。
- **四段**：BRIEF（本地 planner 出简报，失败退原目标）-> FANOUT（并行发各设备，保序
  收集）-> JUDGE（本地 summarizer 汇判/列分歧）-> REPORT（纯代码拼「编队台账」：
  署名/耗时/用量拿到没拿到，不调模型）。
- **开关**：`ARCH_FLEET_PEERS="cloud,phone"`（空 = 架构不可用，`ok=False` 如实说明）；
  `ARCH_FLEET_TIMEOUT`(120)；`ARCH_FLEET_MIN_RESPONSES`(2)。默认关：不进成本菜单、
  不抢默认。远端花对端自己的 key，用量单独记 `evidence.usage_remote`
  （拿不到=null），两边都有数时 `usage_source="mixed"`，不混算。
- **降级口径**：有效回应 < min -> 「编队不可用，已本机单跑」（evidence.degraded=True）；
  汇判失败 -> 按设备罗列原回应（不编造合并）。回退/降级都 `ok=True` 但必须写清原因。
- **派活是代码定的**：FANOUT 只按 `ARCH_FLEET_PEERS` 发；union 的 ASSIGN
  （`ARCH_UNION_DISTRIBUTE=1`）里模型只给可选"建议"，`assignLanes` 用
  `router.rank_peers` 校验，不可用**留本机不改派**（`{"lane","fell_back","why"}`
  如实记录）；`ARCH_UNION_STRICT=1` 时任何回退 -> 整单失败。

## 4 调度与选择

### 4.1 默认架构

`config.ARCHITECTURE`，取值 `react | plan_execute | reflexion | debate | union | probe | port | frugal | cascade`，
读不到或非法一律回落 `react`。因此**未显式选择时行为与升级前完全一致**。

另有模块级常量：`ARCH_DEFAULT = "react"`、`ARCH_MAX_ROUNDS = 3`、
`ARCH_MAX_TOKENS = 150_000`（可被 config 同名项覆盖）。

### 4.2 前缀与粘性

- `parse_arch_prefix(s) -> (name, rest)`：解析 `/arch <名字> "目标"`。
  - `/arch` 单独一条返回 `("", "")`，表示查询/展示当前架构。
  - `reset` / `default` / `默认` 三个词都识别为重置。
  - **未知架构名返回 `(None, s)`** 且不改动当前选择，只记 warning。
- `set_sticky(name)` / `clear_sticky()` / `current_name()`：把当前架构写进
  `modes/state`（`mode_state.json` 的 `arch` 字段），实现跨轮粘性。
  复用 modes 的状态文件，不另建一套。

### 4.3 CLI

```
/arch <名字> "目标"     按该架构跑一次
/arch                   查询当前架构与可用列表
```

`list_archs()` 返回所有可用架构的描述，供 `/arch`、接口端与测试使用。

---

## 5 成本治理

| 手段 | 位置 | 说明 |
|---|---|---|
| 架构层默认阈值 | base.py 常量 | 轮次 3、token 150000 |
| 配置覆盖 | config.ARCH_MAX_ROUNDS / ARCH_MAX_TOKENS | 同名项优先 |
| 上下文成本闸 | ArchContext | 轮次或 token 超限返回原因字符串 |
| 探测次数上限 | config.ARCH_PROBE_MAX（3） | probe 专属：防探测过载，与 no-new-info 双保险 |
| 本机执行步数上限 | config.ARCH_PORT_MAX_STEPS（3） | port 专属：跨平台规划别把本机执行铺太长 |
| 补轮上限 / 空转阈值 / 每步历史估算 | `ARCH_FRUGAL_MAX_ROUNDS`(2) / `ARCH_FRUGAL_MIN_OUTPUT_TOKENS`(24) / `ARCH_FRUGAL_STEP_CHARS`(2000) | frugal 专属：按余量决定想多深 |
| 上下文成本账本 | `CONTEXT_LEDGER`(True) | 按调用记账（`agent/context_ledger.py`），纯追加观测，可关 |
| 最省档步数 / 是否重做 / 参考 token | `ARCH_CASCADE_CHEAP_STEPS`(6) / `ARCH_CASCADE_RETRY`(1) / `ARCH_CASCADE_STRONG_REF_TOKENS`(0) | cascade 专属：档位与估算 |
| 真实用量结算 | run_arch | sink 优先，否则 token_delta 差值，绝不编数 |
| 团队级熔断 | team_engine.Budget | 轮次/token/时间/连续失败四道闸，debate 与 union 复用 |

**用量口径三态**：`provider`（拿到真实值）/ `unknown`（拿不到）。
没有"估算"这一档 —— 宁可标 unknown，不编数字。

---

## 6 扩展指南：加下一个架构（tournament / xlly 就是这么加的）

1. 新建 `arch/<name>.py`，继承 `ArchBase`，实现 `run(goal, ctx, on_step)`。
2. 填 `name` / `desc` / `priority` / `needs`。`priority` 决定排序，`needs` 只影响
   `describe()` 展示，**不影响运行** [未核实：是否另有校验在读 needs]。
3. 所有对外产出走 `ctx.ask(...)` / `ctx.run_loop(...)`，不要自己复制调用链 ——
   用量才能并入 ctx。
4. 返回 `make_result(self.name, ok, output, steps=..., evidence={...})`。
5. 在 `base.register_defaults()` 的元组里加一行 `("<name>", "<ClassName>")`。
6. 写测试：新建 `tests/arch_<name>_test.py`，用 `tests/_arch_fakes.py` 的桩
   runner / loop，**离线跑**。
7. 自检清单：
   - 默认架构是否仍为 react？
   - 本架构的 evidence 字段能否证明它和别的架构**真的不一样**（调用次数/轮次）？
   - 解析失败 / 模型返回空 / 预算触顶，三条退化路径是否都不抛异常？

---

## 7 测试与验收

现有测试文件（`tests/`）：

| 文件 | 覆盖 |
|---|---|
| `_arch_fakes.py` | 桩 runner / 桩 loop，让全层离线可测 |
| `arch_base_test.py` | 基类、注册表、react 纯转发的三点钉死 |
| `arch_cli_test.py` | `/arch` 前缀解析与 CLI 接线 |
| `arch_plan_execute_test.py` | 规划-执行、计划不重排、失败标记 |
| `arch_reflexion_test.py` | 自评判定、带批评重来、闸生效 |
| `arch_debate_test.py` | 独立作答、critic 收敛、打回带原因 |
| `arch_union_test.py` | 四阶段调用结构、seamCheck 单测、三条退化路径 |
| `arch_probe_test.py` | 未知项排序、停机判定、交付闸（点名骗不过）、三条退化路径 |
| `arch_port_test.py` | 宿主能力面、能力标签判定（native/branch/host_only/impossible）、impossible 拦截、平台矩阵 |
| `arch_port_multi_test.py` | 双机验证：归一/本机执行/远端模板（数组与字符串）/比对/汇总/集成/未配置 skipped |
| `arch_frugal_test.py` | 预算决定步数（充足时对齐 react）、产出够即停、真用量记账、**不编数**、不改写历史、账本读写 |
| `arch_cascade_test.py` | 四种代码校验器（真跑/异常不抛）、校验器选择、档位与安全不变量、通过即停、升档带失败摘要、全败如实失败 |
| `arch_tournament_test.py` | 角度挑选、命中即停、全败如实、无裁判只试一次、证据与三处代码闸 |
| `arch_xlly_test.py` | 融合层：注册与不抢默认、route 纯函数/有界/不挑自己、特征->形态映射、代码闸命中即停、无裁判不许声称选优、形态收据、成本闸 |
| `arch_fleet_test.py` | [v2 M4] 分布式编排：union ASSIGN 派活/回退/strict + fleet 编队扇出/汇判/降级/署名台账（全离线假 peer_runner） |
| `model_routing_test.py` | 按调用切模型：client body / 主循环（三层包装）全链 / 子 agent / 架构层 / 便宜档 / 默认不变 |
| `tool_schema_lean_test.py` | 工具 schema 按需加载：默认关不变、开了省 >50%、粘性只增、不限制能力、模式切换清粘性 |
| `context_usage_test.py` | 引用率：指纹口径、保守判定、门槛/截断、不裁剪、账本汇总、开关、与 probe 共用一份实现 |
| `main_loop_ledger_test.py` | 主循环记账：摘要/前缀长度、真实回合落账、三重 CPU 门槛、记账失败不影响回合、无 usage 不编数、引用率入账 |
| `context_ledger_report_test.py` | 账本报告：by_source/by_role 汇总、纯函数 report、角色按未引用排序、口径与局限、/ledger 注册进 HELP |

通用验收标准：

- 未显式选架构时，行为与只有 react 时**完全一致**。
- 每个架构的 evidence 里能读出"它比 react 多花了什么"（调用次数/轮次）。
- 所有退化路径（解析失败、空产出、预算触顶）不抛异常，且 `reason` 如实说明。

---

## 8 已知限制与路线图

**已确认的限制**

1. 架构与任务**默认仍是手选**的（`/arch <名字>` 或 `config.ARCHITECTURE`）。
   [2026-10-11 更新] `xlly` 提供了一层**代码启发式路由**（信号词 + 代码校验器 + 预算档 ->
   `route()` 形态清单），但它**不是**"看懂任务形态"：词表是保守匹配，会漏判（该分工的当小活）
   也会误判（把普通目标判成取舍）。所以默认架构仍是 react，xlly 要显式选 —— 宁可手选，
   不搞一个"看起来很智能、判错了还不知道"的默认。
2. `seamCheck()`（union）用字符串包含做匹配，**会有误报**。这是有意选择：
   宁可误报给合成者复核，不要漏报。若误报过多，下一步该接词向量而不是改关键词。
3. union 的 BUILD 阶段默认**串行**。并发的障碍是 `ctx.ask` 会并发写
   `records` / `_usage_sink` / `emit`，这三处的线程安全性**未验证**。
   要并行应改走 `agents/orchestrator.run_parallel`。
4. `ARCH_DEBATE_ROLES` 只作用于 debate，其他架构的角色仍是写死的。

**待办**

- ~~union 落地 + `seamCheck` 单测~~（2026-10-11 完成：`arch/union.py` +
  `tests/arch_union_test.py`）
- ~~第六个架构 probe 落地~~（2026-10-11 完成：`arch/probe.py` +
  `tests/arch_probe_test.py`，三处硬逻辑都有纯函数单测）
- ~~第七个架构 port 落地~~（2026-10-11 完成：`arch/port.py` +
  `tests/arch_port_test.py`；**下一步**：port 的"双机验证"扩展（手机 + PC 各跑一遍对比））
- ~~第八个架构 frugal + 上下文成本账本~~（2026-10-11 完成：`arch/frugal.py` +
  `agent/context_ledger.py` + `tests/arch_frugal_test.py`）
- ~~第九个架构 cascade（分层升级）~~（2026-10-11 完成：`arch/cascade.py` +
  `tests/arch_cascade_test.py`）
- ~~第十个架构 tournament（多角度 + 代码裁定 + 命中即停）~~（2026-10-11 完成：
  `arch/tournament.py` + `tests/arch_tournament_test.py`）
- ~~第十一个架构 xlly（XLLY 专属融合架构）~~（2026-10-11 完成：`arch/xlly.py` +
  `tests/arch_xlly_test.py` + `docs/arch_xlly_design.md`；**它是编排层**，
  用代码特征面挑前十个形态来跑，交付附「形态收据」+ frugal 账单 + 未验证项）
- **下一步（省 token 方向）**：① ~~接通按调用切模型~~（2026-10-11 完成：
  `tests/model_routing_test.py`，配置 `ARCH_CHEAP_MODEL`）；
  ② ~~工具 schema 按需加载~~（2026-10-11 完成：`TOOL_SCHEMA_LEAN`，默认关，
  开了省 67% schema 字符 —— 见 `docs/token_economy_research.md` §4.5）；
  ③ `react` vs `frugal`/`cascade` 的**真机 A/B**（唯一能证明真收益的办法）；
  ④ ~~引用率账本~~（2026-10-11 完成：`agent/context_usage.py`，**只度量不裁剪**；
  真实历史 1231 回合实测 **84.3%** 字符未被本回合产出引用（保守下界口径）—— 见
  `docs/token_economy_research.md` §4.6）；
  ⑤ 按引用率**问用户**要不要裁剪（本层不自动删：删减涉及『不许省略』）
- ~~修正 union 的 `needs` 口径~~（已按 `("runner",)` 落地）
- ~~架构层的自动选择路由（研究课题）~~ —— [2026-10-11] `xlly` 给了第一版**代码启发式路由**
  （信号词 + 代码校验器 + 预算档 -> 形态清单，见 §3.11）。**还没做的**：把「判错了怎么办」
  做成闭环（按事后结果回填"哪类目标该走哪条路线"），以及给 `route()` 加真机 A/B 数据。
- ~~并发的线安全性验证（union 的 BUILD 仍串行）~~ —— **2026-10-11 已完成**：
  `ArchContext` 加一把 RLock 护住三处数据副作用（records / usage / spec 编号），
  union 的 BUILD 可用 `ARCH_UNION_CONCURRENCY`（默认 1 = 串行、行为不变）开并发；
  并行时按 lane 顺序收集（产出与串行逐字一致）、budget 按整段聚合计量；
  测试：`tests/arch_union_test.py` T8（40 次并发 ask：编号唯一 / 用量完整 / 记录不丢）
  与 T9（并发 vs 串行：产出、evidence、记录数一致）。
- `seamCheck` 若误报过多，下一步接词向量（见 §8 限制 2）

---

## 8b 架构菜单（带价格）

`python scripts/xlly_arch_menu.py [--arch 名字] [--json]` —— 用**桩件**把九种架构各跑一遍
真实的流水线，量出"会发几次模型请求、每次要送多少字符"（调用次数是实测，不是经验值），
再按真实单价折算花费区间：

```
实测固定开销 58,036 字符/次（system prompt + 工具 schema）
真实单价 USD/1M：cache hit 0.00282 ｜ miss 0.14080

架构            调用  子agent  估算token   上限$     现实估$   相对 react
react           1    0       29,026     0.00409   0.00016    x1.00
cascade         1    0       29,026     0.00409   0.00016    x1.00（未配校验器时）
reflexion       2    1       58,169     0.00819   0.00034    x2.10
frugal          2    1       58,153     0.00819   0.00034    x2.09
plan_execute    3    1       87,409     0.01231   0.00054    x3.29
probe           3    2       87,589     0.01233   0.00056    x3.44
debate          4    4      116,353     0.01638   0.00069    x4.21
union           4    4      116,614     0.01642   0.00072    x4.44
port            4    2      116,910     0.01646   0.00077    x4.70
```

口径：调用次数/字符是**桩件实测**；token 与金额是**估算**（显式 `--chars-per-token`，
默认 2.0）且给「上限（全价）」与「现实（固定开销按缓存命中价）」两个数；
**全程不调模型**（测试把底层 HTTP 换成"一调就抛"的桩）。

顺带一个教训：`reflexion` 的桩件一度回 `VERDICT: PASS`，而 `CRITIQUE_TASK` 的契约是
"首行只写 PASS 或 NOT OK" —— 于是既有测试**一直在跑 reflexion 的失败路径**却没人发现。
修：桩件按契约回 `PASS`、既有测试补一条"说 PASS 时 ok=True"的断言、
`_verdict` 增加最小容错（`VERDICT: PASS` / `结论：PASS` 这类带标签的明确结论也认）。

### 8c 架构菜单接真实历史（`--from-history`）

拿真实会话里的**任务**（user 消息）与**它当时的历史规模**，估算"默认档换成别的架构会多花多少"：

```
python scripts/xlly_arch_menu.py --from-history [--days 30] [--max-tasks 200] [--json]
```

**本机实跑（120 个真实任务样本，2026-10-11）**：

```
当时原始历史：中位 491,734 字符（最大 903,893）—— 但**真正会发出的**受
  MAX_CONTEXT_CHARS(200,000) 截断：中位/最大都是 200,000 字符
实测固定开销 58,299 字符/次 ｜ 单价 hit 0.00282 ｜ miss 0.14080（USD/1M）

架构          调用  每任务$    合计$     其中前缀部分$   相对 react
react          1   0.00044   0.0527    0.0395        x1.00
reflexion      2   0.00078   0.0942    0.0789        x1.79
frugal         2   0.00078   0.0939    0.0789        x1.78
plan_execute   3   0.00114   0.1374    0.1184        x2.61
probe          3   0.00117   0.1405    0.1184        x2.67
debate         4   0.00146   0.1756    0.1578        x3.33
union          4   0.00150   0.1800    0.1578        x3.42
port           4   0.00154   0.1850    0.1578        x3.51
cascade        1   0.00044   0.0527    0.0395        x1.00（未配校验器）
```

**读法**：多 agent 架构的主要代价是**把同一份缓存前缀再读 N 遍**（前缀部分占总成本 88%），
所以倍数 ≈ 调用数；绝对值很小是因为前缀按命中价算（$0.00282/1M）。
换默认档（react → union）在这 120 个样本上约多花 **+$0.13**。

**口径修正（踩过一次）**：一开始我拿"原始历史字符"当发送量，把中位算成 491,734 字符 ——
但真实发送会被 `MAX_CONTEXT_CHARS` 截断，**算大了不止一倍**。现在两个数都摆出来，
估算用截断后的值。


### 8d 按任务规模分档（`--by-size`）：为什么"倍数"与规模无关

分档线按**真正会发出的**上下文：小 <20k / 中 20k~100k / 大 ≥100k。

**本机实跑（150 任务样本：小 4 / 中 18 / 大 128，2026-10-11）**：

```
档   任务  发送上下文中位   固定开销占前缀   react 成本构成(前缀/新增)  react 每任务   union 倍数
小    4   17,562 字符      77%            67% / 33%              $0.00016    3.47x
中   18   66,327 字符      48%            89% / 11%              $0.00019    4.05x
大  128  200,000 字符      23%            77% / 23%              $0.00047    3.47x
（倍数：2 次≈1.8x ｜ 3 次≈2.6~2.8x ｜ 4 次≈3.4~3.7x，各档一致）
```

**两条规律**：

1. **倍数 ≈ 调用数，与任务规模基本无关** —— 多 agent 的代价就是"把前缀再读 N 遍"
   （前缀按缓存价，便宜但量大）。所以"要不要上多 agent"的成本账**只取决于调几个**，
   不取决于任务多大；规模只影响绝对金额（本样本 3 倍差）。
2. **任务文本本身极大时，倍数会塌向 1** —— 任务文本按**全价 miss** 计（比缓存价贵 50 倍），
   真数据里出现过 **14 万字符的用户输入**；那种情况下全价的任务文本压过前缀差异，
   架构选择在成本上几乎无所谓（测试钉住了这条：超大任务文本时 union 倍数 <2）。

**该优化什么随规模变**：小任务里固定开销占前缀七成以上（但按缓存价，省不下钱 ——
见 4.8/4.11 的结论）；大任务里前缀占成本七成以上，**真正能动的是"少调用"**。


## 9 文件清单

```
xlly_harness/arch/
    __init__.py        导出面（run_arch / ArchContext / list_archs 等）
    base.py            ArchContext / ArchBase / make_result / ArchRegistry
                       / run_arch / 前缀解析 / 粘性 / 默认注册      472 行
    react.py           默认架构，纯转发                              43 行
    plan_execute.py    计划先行，不重规划                           141 行
    reflexion.py       强制自评，带批评重来                         123 行
    debate.py          多角色独立作答 + critic 收敛                 179 行
    union.py           多工位联合：切 lane + 接缝硬闸 + 合成        304 行
    probe.py           取证式：未知项排序/停机/交付闸三处硬逻辑      423 行
    port.py            跨平台：宿主勘察/可迁移性判定/平台矩阵        533 行
    frugal.py          节用：预算决定步数 + 记账 + 如实早停          358 行
    cascade.py         分层升级：代码校验决定要不要加钱              299 行
```

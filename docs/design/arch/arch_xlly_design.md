# xlly 架构设计稿：XLLY Agent 的专属融合架构（第十一个）

状态：**[2026-10-11] 已落地** ｜ 文件：`xlly_harness/arch/xlly.py` ｜ 测试：`tests/arch_xlly_test.py`
定位：`priority = 75`（现有最高），`needs = ("runner", "loop")`，**默认架构仍是 react**。

---

## 1 为什么要第十一个

到 2026-10-11 为止，架构层已经有十个成员，它们各自回答"**怎么想**"的一种答案：

| 成员 | 回答的问题 | 轴 |
|---|---|---|
| react | 边想边做 | 默认行为本身 |
| plan_execute | 先规划再执行 | 计划先行、不可变 |
| reflexion | 做完自评、不过重来 | 模型自评 |
| debate | 多角色独立作答后收敛 | 分歧 → 收敛 |
| union | 切 lane 分工推进 | 分工 + 接缝 |
| probe | 先把未知弄清楚 | 证据强度 |
| port | 换平台还成不成立 | 宿主能力面 |
| frugal | 该想多深（信息经济） | 预算余量 |
| cascade | 先花多少、够不够、不够再加 | 代码校验驱动的投入 |
| tournament | 换几种做法，哪个过用哪个 | 多角度 + 代码裁定 |

**缺的那一层是**：这十种是并列的，谁都不负责回答
"**这次该用哪几种、按什么顺序、什么时候停、停下来凭什么**"。
现实里这个决定此前由**人**做（`/arch <名字>` 或 `config.ARCHITECTURE`），
或者根本没有（默认 react 一路到底）。

xlly 补的就是这一层：**它不是一个新想法，是编排层**。
用一句话区分：

> 前十个是"十种想法"，xlly 是"**这次用哪几种想法、以及怎么判断该停**"。

---

## 2 与其它十个的真实差异（不是换皮）

| 维度 | 其它十个 | xlly |
|---|---|---|
| 流程 | **写死**（react/plan_execute/debate… 的段数是常量） | 由 `route()` 按目标特征**动态生成** |
| 代码裁判 | cascade/tournament 私有的一段；其余没有 | 提为**全局机制**：段后统一跑同一份校验器 |
| 预算记账 | frugal 私有 | 提为**全局机制**：所有段共用一份余量账与停机闸 |
| 子任务 | 不编排别的架构 | **编排前十个**（`REGISTRY.get(name).run(...)`），且**不编排自己** |
| 交付 | 各自格式 | 结论 + **形态收据** + 代码判定 + 账单 + 未验证项 |

仍守住全层铁律：默认架构 `react` 逐字节不变、零新依赖、不写 print（日志走 logger）。

---

## 3 三处硬逻辑（纯代码，不调模型）

```
signals(goal)          文本 -> 语义信号（跨平台 / 不确定 / 取舍 / 多步 / 小活）+ 命中的词
profile_of(goal, ctx)  信号 + 宿主能力面(port.host_profile) + 代码校验器(verifiers.pick_verifiers)
                       + 预算账(frugal.context_state/plan_budget) -> 一次运行的特征面
route(profile)         特征面 -> 形态清单（确定性 / 有界 / 只从十种里挑 / 绝不挑自己）
```

`route()` 的规则（先到先得，每条理由都进收据）：

| 位置 | 条件 | 挑谁 | 为什么 |
|---|---|---|---|
| 前置取证 | 有「不确定/查一下/实测/复现」信号 | `probe` | 先弄清事实再动手 |
| 主执行 | 涉及平台 | `port` | 宿主能力面必须由代码勘察，交付要带平台矩阵 |
| 主执行 | 取舍/选型 **且有**代码校验器 | `tournament` | 多角度 + 代码裁定，命中即停 |
| 主执行 | 取舍/选型 **且没有**代码裁判 | `debate` | 多角色独立作答 + 收敛（**不声称选优**） |
| 主执行 | **预算紧**（余量账装不下几步） | `frugal` | 按余量定步数、每步记账，不硬撑 |
| 主执行 | 多步 + 预算宽裕 + 有校验器 | `union` | 切 lane 并行推进 + 接缝硬闸 |
| 主执行 | 多步 | `plan_execute` | 先出完整计划再逐步执行 |
| 主执行 | 有代码校验器 | `cascade` | 省档先试，代码判不过才升档 |
| 主执行 | 都没命中 | `react` | 老实跑一遍，不给自己加戏 |
| 自评 | 没有代码裁判、非小活、**预算不紧**、且主段不是 debate/port/frugal | `reflexion` | 补一次**模型自评**（标注"自评≠裁定"）；预算紧时**不加**自评段 |
| 记账 | **总是** | `frugal` | 量余量 -> 定单轮步数上限 + 生成账单 |

段数硬上限：`ARCH_XLLY_MAX_STAGES`（默认 4）。

---

## 4 四阶段与停止条件

```
PROFILE  代码：signals + host_profile + pick_verifiers + frugal 账
ROUTE    代码：route() -> [{arch, role, why}, ...]
RUN      逐段：REGISTRY.get(arch).run(goal, 子ctx)   # 注入点原样透传，子段共用同一份校验器
         ├─ 段后跑代码闸（有校验器时）：pass -> **命中即停**，后面的段不跑
         ├─ 段自述没做成（ok=False）-> 换下一段形态再试（这就是"升级"）
         └─ 下一段之前查成本闸（轮次/ token）-> 触顶就停，并写明原因
DELIVER  结论 + 形态收据 + 代码判定 + frugal 账单 + 未验证项
```

**三个诚实的"停"**：
1. **代码判定停**：校验器 pass（唯一能说"成了"的依据）；
2. **成本闸停**：轮次/token 触顶（`ctx.over_budget()`）；
3. **跑完所有段停**：没有校验器时如实写"没有代码裁定"。

---

## 5 实测（本轮真跑，桩件离线，不调模型）

命令（仓库根）：

```bash
python tests/arch_xlly_test.py        # 融合层八组断言
python scripts/xlly_arch_menu.py      # 十一架构价签（调用次数/估算花费）
```

同一份桩件（假 loop + 假 runner）下，`route()` 的实测结果：

| 目标 | 代码校验器 | route（计划） | 实跑 | 判定 | 段数 |
|---|---|---|---|---|---|
| 改个日志格式 | 无 | react | react | unknown | 1/1 |
| 改个日志格式 | 有 | cascade | cascade | pass | 1/1 |
| 把 README 的死链修掉 | 无 | react -> reflexion | react -> reflexion | unknown | 2/2 |
| 把 README 的死链修掉 | 有 | cascade | cascade | pass | 1/1 |
| 重构并实现导出配置 | 无 | plan_execute -> reflexion | plan_execute -> reflexion | unknown | 2/2 |
| 重构并实现导出配置 | 有 | union | union | pass | 1/1 |
| 该不该上 Redis 做缓存，对比一下利弊 | 无 | debate | debate | unknown | 1/1 |
| 该不该上 Redis 做缓存，对比一下利弊 | 有 | tournament | tournament | pass | 1/1 |
| 让这个仓库在 Windows / Termux / macOS 都能跑 | 无 | port | port | unknown | 1/1 |
| 让这个仓库在 Windows / Termux / macOS 都能跑 | 有 | port | port | pass | 1/1 |
| 不确定该选哪个方案，查一下再定 | 无 | probe -> debate | probe -> debate | unknown | 2/2 |
| 不确定该选哪个方案，查一下再定 | 有 | probe -> tournament | probe | pass | **1/2（提前停）** |

最后一行就是"编排"的价值所在：计划两段，**第 1 段（取证）后代码校验就过了**，
于是第 2 段（多角度尝试）**根本不跑** —— 省下的正是"不管三七二十一全试一遍"的那部分。

一段真实交付（`port` 目标，截取）：

```
【形态收据（哪几种 / 凭什么 / 判定）】
- 第 1 段 port（primary）：做成 ｜ 用量 1040 token ｜ 目标直接涉及平台（windows、termux、macos）：
  宿主能力面必须由代码勘察，交付必须带平台矩阵
- 预算记账由 frugal 的余量硬逻辑担任（量余量 -> 定单轮步数上限）；可选形态目录共 10 种

【代码校验结论（不依赖模型判断）】
- 本目标**没有**可用的代码校验器 -> 没有代码裁定；结论强度只到『模型自评或无裁定』（**不算选优**）
- 停止原因：跑完所有段

【未验证项与诚实边界】
- 跨平台段（port）只在本机验证：其它平台一律标未验证，平台矩阵见这一段自己的输出
- 没有代码裁判：本次没有任何『代码判定』背书，别把它当验收通过
- loop 型段的用量在架构层拿不到 sink：收据里的 0 是口径，不是漏记；顶层 run_arch 会用 STATE 差值补总账
```

---

## 6 诚实不变量（测试钉死的四条）

1. **没有代码校验器时不许声称选优/裁定**：交付文本写"没有代码裁定…（**不算选优**）"，
   evidence 里 `has_code_judge=False`（`tests/arch_xlly_test.py` T6 钉死）；
2. **不自我递归**：`route()` 只会从 `FORMS`（十个）里挑，清单里出现 `xlly` 即失败（T2）；
3. **量不到账不假装省**：`agent.context` 不可用时沿用步数上限，并在收据里写明"账量不到"；
4. **每段单独记账、失败如实列出**：`stage_log` 逐段记 `arch/role/why/ok/tokens/gate/reason`，
   代码校验判失败时 `ok=False`、`reason` 说清是哪几项没过（T5）。

---

## 7 怎么用

```bash
/arch xlly "让这个仓库在 Windows / Termux / macOS 都能跑"   # 一次性地跑
/arch xlly                                                  # 切成当前架构（跨进程仍在）
/arch reset                                                 # 回默认 react
```

配置（`config.toml` 的 `[arch]` 段，或 `xlly_harness/config.py`）：

| 配置 | 默认 | 作用 |
|---|---|---|
| `arch_xlly_max_stages` | 4 | 一次运行最多编排几段（成本硬闸） |
| `architecture` | `react` | 默认架构；写 `xlly` 即全局切到融合架构 |

`evidence` 关键字段（调用方/面板可读）：

| 字段 | 含义 |
|---|---|
| `forms_used` | 本次**实际跑了**的形态（含记账层 `frugal`） |
| `forms_catalogue` | 可选形态目录（十个，固定） |
| `route` | 计划清单（含每段的 `role` 与 `why`） |
| `stage_log` | 逐段记录（判定/用量/原因） |
| `has_code_judge` / `verifier_kinds` / `final_verdict` | 代码裁判口径与结论 |
| `stop_reason` / `stages_used` / `stages_planned` | 停在哪、为什么停 |
| `budget` | 预算档（roomy/normal/tight/unknown）、单轮步数、是否量到账 |
| `honest_notes` | 未验证项与诚实边界（原样进交付文本） |
| `code_gates` | 四处纯代码判定点：`signals` / `route` / `run_verifiers` / `budget_governor` |

---

## 8 已知限制与下一步（照实写）

1. **词表是保守匹配，会漏判也会误判**。`signals()` 不看语义：目标写得含蓄（"帮我把这块理顺"）
   会落到 react；写了"对比"却只是引用别人对比结论的，会被判成取舍走 debate/tournament。
   这是有意的取舍：**宁可漏判（退回省的那条路），不要瞎猜（花大钱跑错形态）**。
2. **没有从结果反哺路由**：`route()` 不会因为"上次这类目标跑砸了"而改路线。
   下一步可以把 `stage_log` 的成败按目标特征回填，做成闭环。
3. **loop 段的 token 在架构层拿不到**（sink 只在 `ctx.ask` 那条路），
   收据里 loop 段用量会显示 0，总账由顶层 `run_arch` 的 STATE 差值补 —— 口径已写明，**不编数**。
4. **真机 A/B 还没做**：本页所有数字都是桩件实测（调用次数/规模），
   真收益要跑 `python scripts/xlly_arch_menu.py` + 真机对比才能确认。
5. **`ARCH_XLLY_MAX_STAGES=4` 是拍的**：目前最长的路线（probe -> 主段 -> reflexion）正好 3 段，
   留 1 段余量；有真机数据后再调。

---

## 9 文件清单

| 文件 | 作用 |
|---|---|
| `xlly_harness/arch/xlly.py` | 融合架构本体（`signals` / `profile_of` / `route` / `XllyArch`） |
| `xlly_harness/arch/base.py` | 注册表加了第十一行 `("xlly", "XllyArch")`（v2 M4 起第十二个是 `fleet`） |
| `xlly_harness/arch/__init__.py` | 架构说明（`xlly` 标为编排层；v2 M4 起十二个） |
| `xlly_harness/config.py` | `ARCH_XLLY_MAX_STAGES`(4) + `[arch] arch_xlly_max_stages` |
| `tests/arch_xlly_test.py` | 八组断言（注册/route/映射/早停/失败如实/无裁判诚实/收据/成本闸） |
| `tests/arch_base_test.py`・`tests/arch_cli_test.py`・`tests/arch_tournament_test.py` | 数量与矩阵断言同步（v2 M4 后：十二个架构；forms 目录十一种） |
| `tests/arch_menu_test.py`・`tests/cost_digest_test.py`・`scripts/xlly_arch_menu.py`・`scripts/xlly_cost_digest.py` | 价签/成本页把 `xlly` 纳入，标题数量改为**取自注册表**（不再写死"九架构"） |
| `docs/arch_layer_spec.md` | §3.10/§3.11 新增 tournament 与 xlly 规格；陈旧表述同步 |

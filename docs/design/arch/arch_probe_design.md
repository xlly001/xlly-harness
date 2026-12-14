# probe 架构设计稿：取证式（第六个架构）

状态：**[2026-10-11] 已落地** ｜ 文件：`xlly_harness/arch/probe.py`（423 行）｜ 测试：`tests/arch_probe_test.py`
定位：`priority = 50`，`needs = ("runner", "loop")`，默认架构仍是 react。

---

## 1 为什么还要第六个

现有五个架构的分歧轴分别是：无（react）、时间（plan_execute）、自我（reflexion）、
视角（debate）、分解（union）。它们有一个**共同默认**：模型「已经知道」的东西算数。

probe 攻击的就是这个默认：

| | 现有五个 | probe |
|---|---|---|
| 一等对象 | 计划 / 批评 / 意见 / 部件 | **未知项**（unknown） |
| 动作之前 | 直接推理、直接动手 | 必须先**测量**决定性的那个未知 |
| 治的失败模式 | 跑偏 / 计划错 / 自评放水 / 共识假象 / 接缝断裂 | **未验证的自信**（把假设当事实交付） |
| 自身失败模式 | — | **探测过载**（反复测同一件事） |
| 收敛 | 模型自己收尾 / 裁决 | **代码判定**：没有阻塞性未知 / 次数上限 / 预算 / 连续两次没有新增事实 |
| 硬逻辑 | union 有 `seamCheck` | **三处**：排序、停机、交付闸 |

---

## 2 五阶段（FRAME -> RANK -> PROBE -> UPDATE -> COMMIT，带内环）

```
FRAME   列【要定什么】+【未知项】表：
        {id, question, why_matters, check, blocking, impact, confidence, cost}
RANK    纯代码：得分 = 影响面 x (1-把握) x 阻塞加权 / 成本，最高者先测
PROBE   走 ctx.run_loop（**真实工具**，只读/可逆意图），产出末尾给
        VERIFIED / REFUTED / UNKNOWN 标记
UPDATE  纯代码：标 resolved / still_unknown；算新指纹；判停机
        ↺ 回 RANK（内环）
COMMIT  交付正文 + 证据表；未核实的**必须**单列一段
```

---

## 3 三处硬逻辑（不调模型 —— 这就是"必须用代码"的地方）

### 3.1 `rank_unknowns()` —— 下一个测什么

`得分 = impact * (1 - confidence) * (1.5 if blocking else 1.0) / cost`，降序，同分按 id 升序。

模型只管列未知项和自评 impact/confidence/cost，**排序权在代码**：否则它会挑"好测的"
而不是"该测的"。同分按 id 保证可复现（测试能钉死顺序）。

### 3.2 `must_stop()` —— 何时停

优先级：**预算触顶 > 探测次数上限 > 连续 N 次没有新增事实**（N=2）。

"有没有新增事实"用**指纹**判定（`shingles`：去掉空白标点后按固定长度的连续子串取集合，
中英文通吃，不用分词）—— 这就是防探测过载的机制：模型再怎么"再想想"，说不出新东西就停。

### 3.3 `blocking_unverified()` / `has_unverified_section()` —— 交付闸

还有阻塞性未知项没核实（status 不是 resolved，或 verdict 是 refuted）时，产出里**必须**
有显式的「未核实」段；没有就由**代码补上** `unverified_block()`。

> **踩过的坑（这一版改过）**：最初的闸判据是"产出里有没有提到这条未知项的 id"。
> 结果模型写一句「U1 已核实」就能过关 —— 而"把没核实的写成已知"恰恰是本架构要治的病。
> 现在的判据是"有没有那段显式声明"，不认点名。`evidence.model_mentioned_unresolved`
> 会把"模型提过但它其实没核实"记下来，供人看这个矛盾。

---

## 4 状态语义（决定"还测不测"）

| status | 含义 | 还测吗 |
|---|---|---|
| `open` | 还没测过 | 测 |
| `still_unknown` | 测过但没取到证据 | **不重测**（防 thrash），进交付闸 |
| `resolved` | 取到证据 | 不测 |

因此 no-new-info 停机只在"**多条不同**未知项连续空手"时触发 —— 不会因为反复重测同一条而假触发。

---

## 5 三条退化路径（都不抛）

1. **FRAME 解析不出未知项** -> 退化为「核实目标里最关键的那个假设」单探测，`degraded_frame=True`，照常交付；
2. **PROBE 空手 / 工具报错** -> 标 `still_unknown`，进交付闸，不重测；
3. **COMMIT 汇总失败或为空** -> 用 `_fallback()` 兜底拼装（结论语气跟着证据走，未核实单列）。
   预算/次数触顶同样只是停机，原因是 `reason` 与 `evidence.stop_reason`。

---

## 6 evidence（证明它比 react 多花了什么、换来了什么）

`unknowns / blocking / probes / asks / loop_calls / resolved / verified / refuted /
blocking_unresolved / no_new_info_limit / stop_reason / degraded_frame / gate_appended /
model_mentioned_unresolved / probe_tokens / ranked_first / code_gates`

`code_gates = ["rank_unknowns", "must_stop", "blocking_unverified"]` —— 架构层里
唯一一个把"我用了哪几处代码判定"写进证据的架构。

---

## 7 复用与零依赖

* `agents/team_engine.Budget` —— 成本闸（token / 时间 / 连续失败），与 debate / union 同源；
* `ctx.run_loop` —— 探测的执行体就是现有 ReAct 循环（探测是一次受限意图的循环，不另写执行器）；
* `ctx.ask` —— FRAME（planner）与 COMMIT（summarizer）两个角色调用；
* 只依赖 stdlib（`json` / `re`），不写 print（进度 `ctx.emit`，明细 `ctx.note`，日志 logger）。

JSON 解析辅助件与 `union.py` 里那份同类，但**故意不互相 import**：架构之间不耦合，
任何一个都能单独替换或删除。

---

## 8 接线（4 处 + 1 个配置项）

| 位置 | 内容 |
|---|---|
| `arch/base.py` `register_defaults()` | `("probe", "ProbeArch")` |
| `arch/__init__.py` | 六架构文档 + `__version__` 0.3.0 |
| `config.py` | `ARCHITECTURE` 注释加 `probe`；新增 `ARCH_PROBE_MAX = 3`（探测次数上限，可被 `arch_probe_max` 覆盖） |
| `cli/help_text.py` | `/arch` 说明加 probe |

服务端 `/v1/mode/arch`、`routes_mode`、`/arch` 列表自动跟随 `list_archs()`，无需改动。

---

## 9 验收（已跑）

```
python tests/arch_probe_test.py        -> probe 架构测试全部通过
arch_base/plan_execute/reflexion/debate/union/probe/arch_cli  -> 7/7 rc=0
python tests/run_quick.py --strict     -> 全部测试通过
bugscan/static_scan.py                 -> 本次改动文件上新增 0 条目
```

测试钉死的七组：四阶段调用结构（探测走 `loop`、FRAME/COMMIT 走 `ask`）、
`rank_unknowns` 排序与同分规则、`must_stop` 三级优先级、**交付闸（点名骗不过）**、
no-new-info 提前停机、三条退化路径、六架构注册 + 相对优先级、辅助件（FRAME 规范化 /
指纹 / verdict 标记 / 闸清单）。

---

## 10 已知限制与不确定处

1. `impact` / `confidence` / `cost` 是**模型自评**，可能虚高或虚低 —— 排序因此可能失真。
   缓解：阻塞加权与成本除法是代码定的；后续可接"实测代价"（真实 token 用量回填 cost）。
2. 指纹判"有没有新增事实"是粗糙的：**换了说法但语义相同**会被当成新增事实（宁可多测一次）。
   反向的"同义重复"也可能被判为新，只是浪费一次探测，不会丢事实。
3. `check`（怎么核实）由模型写，代码不校验它是否可执行；探测确实可能改变现场，
   提示词要求"只做核实、不改动"，但**没有强制**（工具层没有只读沙箱时无法硬保证）。
4. 交付闸只能保证"未核实段存在"，**不能**保证语气真的收敛（语义判断不在代码能力内）。
5. 探测默认串行（`ctx.run_loop` 一次一条），与 union 的 BUILD 同一理由：并发下的
   `records` / `_usage_sink` / `emit` 线程安全性未验证。

---

## 11 它与其他五个的关系

不是替代，是补位：判断类任务用 debate，构建类用 union，**"我可能不知道"类用 probe**。
`ARCHITECTURE = "probe"` 可把默认切成它（现在默认仍是 react，未显式选择时行为不变——
这是架构层的铁律 1）。若要让 probe 成为"新 agent 的默认思维引擎"，那是 loop 层的
改造（保留 ReAct 作为降级路径），不在本次范围内。
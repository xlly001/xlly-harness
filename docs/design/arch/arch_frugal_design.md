# frugal 架构设计稿：节用（第八个架构）

状态：**[2026-10-11] 已落地** ｜ 文件：`xlly_harness/arch/frugal.py`（358 行）
配套：`xlly_harness/agent/context_ledger.py`（上下文成本账本）
测试：`tests/arch_frugal_test.py`（9 组）｜ 定位：`priority = 60`，`needs = ("loop","runner")`

---

## 1 轴：信息经济学

前七个架构都在回答「怎么想」；frugal 回答的是「**这次想值不值、想多深**」。

依据是自家账本（详见 `docs/token_economy_research.md`）：
**prompt : completion = 250 : 1**、平均每次调用 prompt **209,497 token**、
缓存命中 97.8% 但未命中 4500 万按全价、固定开销（system + 工具 schema）**28k~51k 字符/次**。

也就是：**每轮送进去的上下文**才是成本，而 react 会不管余量地跑到 `MAX_STEPS`。

---

## 2 五段

```
AUDIT   代码 context_state()：预算 / 固定开销 / 历史 / 余量 / 占用率（复用 agent.context）
BUDGET  代码 plan_budget()：余量 -> 单轮步数上限（余量充足时 = MAX_STEPS，与 react 对齐）
ROUND   ctx.run_loop(task, max_steps=上限)；每轮前后 token_snapshot/delta 取**真用量**
DECIDE  代码 should_step()：上一轮产出够 -> **停**；产出过薄 -> 补一轮（最多 max_rounds）
REPORT  交付 + 【成本账单】段（实测数字 + 估算值单独标注）
```

---

## 3 三处硬逻辑（不调模型）

### 3.1 `context_state()` —— 量清楚

复用 `agent/context` 的 `budget_chars()` / `fixed_overhead_chars()` / `total_chars()` /
`headroom_chars()` / `overall_ratio()`，**不重造度量**。本机实测（Windows）：

```
预算 200000 字符 ｜ 固定开销 51382（25.7%）｜ 历史 0 ｜ 余量 148618
```

### 3.2 `plan_budget()` —— 余量换步数

```
能装下的步数 = 余量 // 每步新增(ARCH_FRUGAL_STEP_CHARS, 默认 2000)
单轮步数上限 = min(MAX_STEPS, 能装下的步数)
```

> **修过的错（实测暴露）**：第一版把"每次调用的**固定开销**"当成"每步新增历史"，
> 于是预算 200k 只允许 **3 步** —— 把"每轮都要发的固有开销"和"历史增长"混成了一件事。
> 固定开销只影响"每次调用要发多少"，进账单与 `overhead_advice()`，**不参与步数除法**。
> 修正后：余量充足 -> 60 步（= `MAX_STEPS`，**与 react 对齐**，这是测试钉死的不变量）。

### 3.3 `should_step()` —— 要不要再花一轮（省钱核心）

```
0 轮            -> 走
达到补轮上限     -> 停
余量用尽         -> 停
上一轮产出够     -> **停**（不再花第二轮的钱）   ← 这是它比 reflexion/debate 省的根源
上一轮产出过薄   -> 补一轮（有实证的"没干完"信号，最多 ARCH_FRUGAL_MAX_ROUNDS 轮）
```

### 3.4 `overhead_advice()` —— 先动最贵的那块

固定开销占预算 ≥50% 时直接给出「按需加载工具 schema，而不是删历史」；历史超余量时
指向 `agent.context.compress`。这条建议来自实测（190 工具解锁时 schema 一项 5 万字符）。

---

## 4 遵守的既有约束（不是可选）

| 约束 | 本架构怎么遵守 |
|---|---|
| **不许省略**（`FULL_TOOL_OUTPUT=True`） | **不改写任何历史内容**：evidence 里 `content_untouched=True`，测试断言跑完 `ctx.history` 逐字节不变。省的是"少送重复/早停"，不是"藏内容"。 |
| 新增模块**可开关、不强制** | `CONTEXT_LEDGER` 可关；架构需显式选择（`/arch frugal` 或 `architecture=frugal`）；默认仍 react。 |
| 不破坏原有功能 | 余量充足时单轮步数 = `MAX_STEPS`（与 react 对齐）；不碰 `run_agent` 签名与行为。 |
| **不编数**（与 goal 账本同口径） | 用量取 `token_snapshot/delta` 真值；拿不到写 `null` + `usage_source="unknown"`；估算值只进 `estimated_saved_tokens`。 |

---

## 5 上下文成本账本（`agent/context_ledger.py`）

```
<ROOT_DIR>/context_ledger.jsonl     # 追加写；>4MB 滚成 .1；CONTEXT_LEDGER=False 时停写
  ts / arch / session ｜ prompt / completion / cache_hit / cache_miss（真 usage）
  fixed_chars / history_chars / ratio ｜ prefix_stable_chars ｜ round / loop_steps
  stop_reason / code_gates ｜ estimated_saved_tokens
```

`summarize(days)`：总量 / 按天 / 按架构 / 平均 prompt / 每千次调用 prompt / 命中率 /
未命中全价量 / unknown 调用数。`prefix_stable_chars(prev, cur)` 是缓存友好度的直接代理量
（纯函数，可单测）。

---

## 6 evidence

`budget_chars / fixed_chars / fixed_ratio / history_chars / free_chars / ratio /
loop_steps / fixed_per_call_chars / cap / rounds / round_reasons / stop_reason / advice /
ledger_rows / ledger_prompt_total / ledger_completion_total / ledger_calls /
usage_unknown_rounds / prefix_stable_chars / estimated_saved_tokens / content_untouched /
code_gates=["context_state","plan_budget","should_step"]`

---

## 7 接线

| 位置 | 内容 |
|---|---|
| `arch/base.py` `register_defaults()` | `("frugal", "FrugalArch")` |
| `arch/__init__.py` | 八架构文档 + `__version__` 0.5.0 |
| `config.py` | `ARCH_FRUGAL_MAX_ROUNDS=2`、`ARCH_FRUGAL_MIN_OUTPUT_TOKENS=24`、`ARCH_FRUGAL_STEP_CHARS=2000`、`CONTEXT_LEDGER=True` |
| `cli/help_text.py` | `/arch` 说明加 frugal |

---

## 8 验收（已跑）

```
python tests/arch_frugal_test.py   -> frugal 架构测试全部通过（9 组）
9 个 arch 套件（含 arch_cli 八架构矩阵）-> rc=0
python tests/run_quick.py --strict -> 全部测试通过
bugscan/regen_scope.py + static_scan.py -> 700 文件 / 450 条；frugal.py、context_ledger.py、
                                            arch_frugal_test.py 上 0 条
八架构成本矩阵（arch_cli_test 实测）：react 0 ｜ plan_execute 700 ｜ reflexion 700 ｜
    **frugal 700** ｜ probe 1400 ｜ port 1400 ｜ union 2100 ｜ debate 2800
```

---

## 9 已知限制与未验证

1. **真实模型下的节省没测过**：离线假件只能证明"结构正确、判定正确"，证明不了真机收益。
   要填这一格必须做一次 `react` vs `frugal` 的**真机 A/B**（账本已经能把两者摆在一起比）。
2. `ARCH_FRUGAL_STEP_CHARS=2000` 是拍的经验值（取 `CONTEXT_TOOL_CHARS` 同量级），
   真实每步新增历史应该从账本回归出来（现在账本已记 `history_chars`，可以测）。
3. "产出过薄"用 `est_tokens < 24` 判定，粗糙：真正的空转是"没有新增信息"，
   下一步应换成与 `probe` 同一套指纹判据（`new_facts`），而不是长度阈值。
4. 它不解决**固定开销**（工具 schema 28k~51k 字符/次）—— 那需要"工具按需加载"，
   属另一件事（见研究稿第 6 节）。
5. 不省略的约束下，**上下文裁剪**只能由用户显式决定；frugal 只做"少送重复 + 早停 + 记账"。
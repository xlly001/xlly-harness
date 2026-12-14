# cascade 架构设计稿：分层升级（第九个架构）

状态：**[2026-10-11] 已落地** ｜ 文件：`xlly_harness/arch/cascade.py`（299 行）
测试：`tests/arch_cascade_test.py`（9 组）｜ 定位：`priority = 65`，`needs = ("loop",)`

---

## 1 轴：验证器驱动的投入分配

与 frugal 的区别（这是"不许换皮"的判据）：

| | frugal（第八个） | cascade（第九个） |
|---|---|---|
| 判定依据 | **预算余量** + "上一轮产出够不够厚" | **代码校验器的结论** |
| 省在哪 | 早停（产出够就不补轮） | **先用最省的档做**，且敢用便宜档是因为有代码兜底 |
| 关键抽象 | 上下文账（budget/fixed/free） | **校验器**（文件在不在 / JSON 合不合法 / 正则匹不匹配 / 退出码） |
| 失败模式 | 该早停没停（烧钱） | 用了便宜档却没校验（**省了 token 丢了正确性**）→ 用安全不变量堵住 |

一句话：frugal 管"想多深"，cascade 管"**先花多少、够不够、不够再加**"，而"够不够"由**代码**回答。

---

## 2 五段

```
CONTRACT  代码 pick_verifiers()：调用方显式给 优先；否则从目标推断；判不出就是空
LADDER    代码 rungs()：0 最省档（短循环+便宜校验）/ 1 完整循环+全部校验 / 2 带失败摘要重做
TRY       ctx.run_loop(task, max_steps=该档步数)
CHECK     代码 run_verifier()：真跑校验（file_exists / file_contains / json_valid / shell rc）
ESCALATE  代码 should_escalate()：**通过就停**；fail/unknown 且还有更高档才升
EVIDENCE  档位日志、升级次数、失败摘要、estimated_saved_tokens（估算值单独标注）
```

## 3 三处硬逻辑（不调模型）

1. `pick_verifiers(goal, ctx, cwd)` —— 只认**确定性线索**（目标里点的现存测试文件 / JSON 文件）；
   显式给空列表就表示"明确不要校验"。判不出 -> 空，**不瞎猜**。
2. `run_verifier(v, cwd)` —— 四种校验真跑；**任何异常都当"不通过"**，绝不往上抛；
   相对路径按 `cwd` 解析。
3. `should_escalate(verdict, idx, ladder)` —— pass 停下（省钱核心）；fail 才升；到顶仍 fail 如实交付。

### 安全不变量（测试钉死）

> **没有代码校验器的目标，不许用便宜档** —— `rungs(has_verifier=False)` 只返回一档，
> 且该档就是完整档位（`steps = MAX_STEPS`、`cheap_only=False`），原因写明
> "没有代码校验 -> 不许用便宜档（安全不变量）"。

没有这条，cascade 就退化成"偷偷少花钱"，正是它要防的失败模式。

---

## 4 按调用切模型：**[2026-10-11 已接通]**

最初的设计里最诱人的一档是"先用便宜模型试"，但当时查证发现**这条路是断的**：
`llm/client.py` 支持 `spec["model"]`，可 `agents/orchestrator.py`、`agent/loop.run_agent`、
`llm/client.stream_completion` 都**没有模型入参**。现在已按最小改动接通：

| 位置 | 改法 |
|---|---|
| `llm/client.stream_completion(..., model=None)` | `body["model"] = resolve_model(model)` |
| `llm/client.resolve_model()` | 优先级：**显式参数 > 线程局部 > current_model()** |
| `llm/client.set_call_model()/get_call_model()` | 线程局部覆盖（见下方"为什么需要它"） |
| `agent/loop.run_agent(..., model=None)` | 在"调用那一刻"设线程局部、finally 复位 |
| `agents/orchestrator._run_one_inner` | 读 `task_spec["model"]` 并显式透传 |
| `arch/base.ArchContext.ask/run_loop` | 支持 `model=`；`run_loop` 只在被调方**真接受**时才传 |

**为什么用线程局部而不是参数**（接线时踩到的坑）：`loop._stream_with_hook` 被
`agent/kernel/planner.py` 包成 `wrapped(history, hook)` —— **不吃额外关键字参数**，
直接传 `model=` 会让主循环 `TypeError`。于是改成"只在调用那一刻设一个线程局部覆盖"，
包装器全程无感（`run_agent` 本身也被 `growth.learning_loop` 等多层包装，同样兼容）。

**诚实标注**：`ArchContext.supports_model()` 先问清楚被调 loop 是否接受 `model`
（默认 `run_agent` 因 `**kw` 兼容 = True；测试用的假 loop = False）。
不接受时**不硬传**、记一条 `model-ignored` note，evidence 里
`model_rungs_supported` 如实为 `False` —— 不假装切过模型。

配置：`ARCH_CHEAP_MODEL`（默认空 = 不切模型，行为不变）。cascade 的第 0 档在配置了它、
且运行时支持时，就会真的用便宜模型跑。

**证据**（`tests/model_routing_test.py`，7 组）：把底层 HTTP（`client._post_json`）
换成假的、抓真实请求体 —— 证明 `run_agent(..., model="cheap-x")` 发出去的
`body["model"]` 就是 `cheap-x`，不传时是 `current_model()`；这条链路上
`run_agent` 实际经过**三层包装**仍能透传。

## 5 evidence

`verifiers / verifier_kinds / rungs_available / rungs_used / started_at_rung /
final_verdict / rung_log / escalations / failures / cheap_rung_used /
model_rungs_supported / max_tokens / estimated_saved_tokens /
code_gates=["pick_verifiers","run_verifier","should_escalate"]`

---

## 6 接线

| 位置 | 内容 |
|---|---|
| `arch/base.py` `register_defaults()` | `("cascade", "CascadeArch")` |
| `arch/__init__.py` | 九架构文档 + `__version__` 0.6.0 |
| `config.py` | `ARCH_CASCADE_CHEAP_STEPS=6` / `ARCH_CASCADE_RETRY=1` / `ARCH_CASCADE_STRONG_REF_TOKENS=0` |
| `cli/help_text.py` | `/arch` 说明加 cascade |

**接线时抓到的真 bug**：`ARCH_FRUGAL_STEP_CHARS` 之前**漏在 `global` 声明里** ——
`apply()` 里赋值会变成局部变量，配置项**静默失效**。已补全（连同三个 cascade 项），
并用 AST 核对 `global` 声明与实际赋值一致。

---

## 7 验收（已跑）

```
python tests/arch_cascade_test.py  -> cascade 架构测试全部通过（9 组）
10 个 arch 套件（含 arch_cli 九架构矩阵）-> rc=0
python tests/run_quick.py --strict -> 全部测试通过
bugscan/regen_scope.py + static_scan.py -> 702 文件 / 450 条；cascade.py、
                                           arch_cascade_test.py 上 0 条
九架构成本矩阵（arch_cli_test 实测）：react 0 ｜ plan_execute 700 ｜ reflexion 700 ｜
   frugal 700 ｜ cascade 0（无校验器 -> 一档到底，不额外调子 agent）｜
   probe 1400 ｜ port 1400 ｜ union 2100 ｜ debate 2800
```

---

## 8 已知限制

1. **没接通按调用切模型**（见 §4）——"便宜档"目前只是"短循环"。
2. 校验器靠**推断**（目标里点的测试文件/JSON），判不出就不用便宜档 —— 保守但会少省；
   下一步可让上层显式传 `verifiers`（`ctx.data["verifiers"]` 已支持）。
3. `estimated_saved_tokens` 需要一个"最强档参考值"（`ARCH_CASCADE_STRONG_REF_TOKENS`），
   默认 0 = 不估算 —— 不编数。
4. 只做"档位升级"，不做"档内并行/投机"（那是另一个方向 `speculate`）。
5. 真机收益同样**未验证**：离线测试证明结构与判定正确，证明不了真实省多少钱；
   需要与 frugal 一起做真机 A/B。
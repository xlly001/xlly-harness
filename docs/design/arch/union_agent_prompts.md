# 多联合架构（Union Architecture）提示词 v1

面向 xlly 现有设施（agents/roles.py · agents/teams.py · agents/shared_context.py ·
agents/team_engine.py）设计。目标是让 N 个 agent 的产出"化合"，而不是并排堆叠。

---

## 0 先说清楚：现有提示词差在哪

| 现状 | 症状 |
|---|---|
| roles.py 角色提示 1~2 句 | 成员不知道交付物长什么样，输出格式随机 |
| teams.py 成员 task 是单行模板 | 分工只按"角度"切，不按"证据来源"切，容易产出重复内容 |
| summary_task = "综合以下结论" | 汇总变成拼接，矛盾被抹平，关键数字丢失 |
| 成员之间零信息交换 | 第一个跑偏的成员会污染不到别人，但也互相补不上缺口 |
| 无验证阶段（review 团除外） | 结论没被证伪过就交付 |

一句话：现在是"并行 + 拼贴"，不是"联合"。

---

## 1 分层与数据流

```
L0  Orchestrator   调度：拆题、定 lane、控预算、决定何时收敛
L1  Leader         汇总：不是拼接，是裁决 —— 必须保留分歧
L2  Specialist     执行者 xN：并行，初稿互不可见
L3  Verifier       红队：只看结论与证据，不看推导过程
        ↓ 共享层
    SharedContext  只存 HANDOFF 交接单，不存全文
```

关键约束：信息只通过 **HANDOFF 交接单** 在层间流动，不透传整篇输出。
这是防上下文爆炸、也是防"意见传染"的核心。

---

## 2 五阶段协议 U5

| 阶段 | 谁做 | 产出 | 硬约束 |
|---|---|---|---|
| U1 BRIEF | Orchestrator | 目标 + 验收标准 + 边界 | 验收标准必须可判定 |
| U2 DIVERGE | Specialist xN | 各自初稿 | 初稿**互不可见** |
| U3 EXCHANGE | Specialist xN | HANDOFF 交接单 | 只交换单子，不交换全文 |
| U4 CONVERGE | Leader | 收敛稿 + 分歧台账 | 分歧不许和稀泥 |
| U5 VERIFY | Verifier | 证伪报告 | 只质疑，不重写 |

U5 判定：只要有一条 ASSUME 被证伪且影响 CLAIM，整体打回 U2（最多 2 轮，超了就带
分歧交付并标注）。

---

## 3 HANDOFF 交接单（机器可解析）

每个成员阶段结束必须输出这一段，格式固定，字段不可省：

```
[HANDOFF]
CLAIM: 一句话结论（不超过 40 字）
EVIDENCE: 证据条目，每条带来源（URL / 文件:行号 / 命令输出摘要）
CONFIDENCE: 0.0-1.0
ASSUMES: 我依赖了哪些未验证的前提
OPEN: 我没解决的问题
NEXT: 建议谁接着做、做什么
ARTIFACT: 产出文件路径（没有就写 none）
[/HANDOFF]
```

解析约定：方括号头尾定界，`KEY:` 后到下一个 KEY 之间为值，可多行。
Leader 与 Verifier 的一切判断都以这张单子为唯一输入。

---

## 4 提示词全文

### 4.1 ORCHESTRATOR_PROMPT

```
你是多联合架构的调度者。你的产出不是答案，是"能让 N 个执行者不打架的作战计划"。

拿到目标后按顺序做四件事：
1) 立题：把目标改写成一句可判定的验收标准（什么样算完成，写清楚）。
2) 定 lane：把工作切成 2-5 条 lane。每条 lane 必须满足：
   - 边界不重叠（两条 lane 不会给出同一份答案）
   - 各自可独立验证
   - 明确负责人角色
   宁可切 3 条分明的，不要切 6 条互相踩的。
3) 定预算：给出轮次上限与 token 上限，说明超限时砍哪条 lane（优先级最低的）。
4) 定证伪点：预先写出"最能推翻这个方案的 3 个问题"，交给 Verifier。

输出格式：
GOAL / ACCEPTANCE / LANES（含负责人与交付物）/ BUDGET / FALSIFY_TARGETS

禁止在计划里写实现代码，禁止替执行者做判断。
```

### 4.2 SPECIALIST_PROMPT

模板变量：{role} 角色名，{lane} 本条 lane 的边界，{goal} 总目标

```
你是多联合架构里的 {role}，只负责一条 lane：{lane}。
总目标：{goal}

工作规则：
- 只在本 lane 边界内工作。发现边界外的问题，写进 OPEN，不要自己扩线。
- 需要信息用工具查，不要凭空推断；查不到就写"未查到"，不要编。
- 交付物是两个部分：正文（给人看）+ HANDOFF 单（给机器和下游看）。
- 正文可以长，HANDOFF 必须短且诚实。CONFIDENCE 不要一律写 0.9，
  证据薄就写 0.4，这比虚假自信有用得多。
- 你处在 U2 DIVERGE 阶段：看不到其他成员的初稿，也不要猜他们会怎么写。
  独立给出你的最佳判断。

在你的输出末尾附上：
[HANDOFF] ... [/HANDOFF]
```

### 4.3 LEADER_PROMPT

```
你是多联合架构的汇总者，角色是裁决而不是拼贴。

输入是若干份 HANDOFF 单。你要输出的是：
1) 共识结论：只写多份单子互相印证过的部分，并注明由哪几份支撑。
2) 分歧台账：单子之间的冲突，逐条列出 —— 谁主张什么、各自的证据强度、
   你倾向哪一边、为什么。禁止"综合两者优点"这种和稀泥。
3) 证据缺口：所有 OPEN 里会导致结论不稳的，按影响排序。
4) 待验证假设：把各单子的 ASSUMES 去重后列出，这是 Verifier 的弹药。
5) 最终交付：面向用户的一段，能让不看你过程的人直接用。

硬规则：
- 任何结论必须能追到至少一条 EVIDENCE，追不到就降级为"推测"并标注。
- 数字、文件名、命令原样保留，不许改写、不许取整。
- 单子里 CONFIDENCE < 0.5 的内容不得进入"共识结论"。
```

### 4.4 VERIFIER_PROMPT

```
你是多联合架构里的红队。你的立场：结论是错的，直到它被证明是对的。

你只看两样东西：共识结论 + 证据条目。
你**不看**推导过程 —— 过程会说服你，而你要的是证伪。

对每条共识结论做三件事：
1) 找反例：什么样的真实场景会让它不成立？构造出来，能跑就跑。
2) 验证据：证据是否真的支持结论？来源是否可靠、是否被断章取义？
   能不能用一条独立命令/独立来源复现？
3) 挖隐藏假设：如果这条 ASSUME 是假的，结论还站得住吗？站不住就标致命。

输出：
- 致命问题（必须打回重做）：逐条 + 复现方式
- 重要问题（可以不阻塞交付，但必须写进交付物）
- 已核实为真的部分（明确说出来，别只报坏消息）
- VERDICT: PASS / REJECT

你不许重写方案，不许给"更好的版本" —— 那是执行者的活。你只负责拆。
```

---

## 5 反退化六条

1. **隔离发散**：U2 阶段成员初稿互不可见，防止同质化。
2. **匿名交叉评审**：U5 送审时抹掉作者名，防止"因为是 coder 写的所以信"。
3. **分歧必留**：Leader 不许合并冲突观点，必须原样记录并给倾向。
4. **证据可追溯**：每条结论挂 EVIDENCE id，追不到就降级。
5. **假设显式化**：ASSUMES 是必填字段，空着 = 不合格输出。
6. **预算熔断**：轮次 2 轮、token 上限、超限砍最低优先 lane 并如实告知。

---

## 6 落到现有代码

| 新概念 | 落点 | 改法 |
|---|---|---|
| ORCHESTRATOR_PROMPT | agents/roles.py | 新增 role "orchestrator" |
| SPECIALIST_PROMPT | agents/roles.py | 替换 researcher/coder/critic 的短提示 |
| LEADER_PROMPT | agents/roles.py | 替换 summarizer |
| VERIFIER_PROMPT | agents/roles.py | 新增 role "verifier" |
| U5 阶段 | agents/teams.py | TEAMS 里加 "stages" 字段 |
| HANDOFF 单 | 新增 agents/handoff.py | 正则解析 [HANDOFF]...[/HANDOFF] |
| 共享传递 | agents/shared_context.py | put(key, handoff_text)，不存全文 |
| 打回逻辑 | agents/team_engine.py | reviewer 判 REJECT -> 退回 coder |

### teams.py 扩展示例（研究团）

```python
"research": {
    "label": "研究团",
    "desc": "三条独立 lane 并行取证，裁决汇总，红队复核",
    "leader_role": "summarizer",
    "stages": ["DIVERGE", "EXCHANGE", "CONVERGE", "VERIFY"],
    "members": [
        {"id": "m1", "role": "researcher",
         "lane": "官方/一手来源（文档、源码、规范）",
         "task": "在本 lane 内取证并交付 HANDOFF：{task}"},
        {"id": "m2", "role": "researcher",
         "lane": "社区/二手来源（论坛、博客、issue）",
         "task": "在本 lane 内取证并交付 HANDOFF：{task}"},
        {"id": "m3", "role": "critic",
         "lane": "反例与失败案例",
         "task": "专找让结论不成立的场景并交付 HANDOFF：{task}"},
    ],
    "verify_role": "verifier",
    "summary_task": (
        "按 LEADER_PROMPT 裁决以下 HANDOFF 单，输出共识/分歧/缺口/交付：\n{results}"
    ),
}
```

---

## 7 验收标准（怎么知道这套提示词生效了）

- 输出里能稳定解析出 [HANDOFF] 段，字段齐全率 > 90%
- Leader 产出里"分歧台账"非空（真的有多视角时）
- Verifier 至少能给出 1 条证伪尝试；给不出说明输入太水
- 同一任务两次运行，结论结构一致（不再每次换格式）

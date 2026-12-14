# 多联合 Agent 架构（UnionRuntime）设计稿

面向 xlly 现有骨架设计。目标：把「多个 agent 联合干活」从**临时拼装**变成**一等运行时设施**。

---

## 1 定位

现在这套系统里，"多 agent"其实有四套互不相干的实现：

| 实现 | 位置 | 问题 |
|---|---|---|
| 子 agent | agents/orchestrator.py `run_one` | 只负责跑一个，不管协作 |
| 专家团 | agents/team_engine.py | 自己一套状态机 + 熔断 + 落盘 |
| 目标模式 | goal_mode/ | 又一套步数/预算熔断 |
| 模式叠加 | modes/ BaseMode | 只管拦截，不管协作 |

四套里角色定义重复了三份：

- `agents/roles.py` ROLES（6 个）
- `agents/expert_registry.py` EXPERTS（架构师/coder/tester/reviewer…）
- `agents/teams.py` TEAMS 成员内联 role 字符串

同一个"评审员"，三处三份描述，改一处漏两处。这就是要收的根。

**UnionRuntime 就是第五套，但它是把这四套统一起来的那一套。**

---

## 2 目标架构：分层

```
L6 Observability   activity / trace / step_gate_log        （已有，复用）
L5 ModeLayer       Plan / Goal / Team / Union 可叠加        （已有接口，新增 UnionMode）
L4 Governance      UnionBudget 熔断 + Capability 权限收口   （新增，统一四处熔断）
L3 Orchestration   UnionOrchestrator 阶段状态机 + 打回       （新增，吸收 team_engine）
L2 Messaging       Blackboard 黑板 + Handoff 消息            （新增，替换 shared_context 字符串）
L1 Definition      AgentSpec 角色单一真源                    （新增，合并 roles/registry/teams）
L0 Kernel          loop / kernel.retry / kernel.planner      （已有，一行不改）
```

设计铁律：**L0 内核完全不动**。所有新东西挂在现有 `run_one` 之上。

---

## 3 目录变化

```
xlly_harness/agents/
    spec.py           [新]  AgentSpec + SPECS 注册表（角色单一真源）
    blackboard.py     [新]  黑板：带可见性的键值共享区
    handoff.py        [新]  Handoff 消息结构 + 解析/渲染
    union_engine.py   [新]  UnionOrchestrator 阶段状态机
    union_budget.py   [新]  统一预算与熔断
    roles.py          [改]  变薄：只做 get_system_prompt(spec) 转发，向后兼容
    expert_registry.py[改]  EXPERTS 改为从 spec.SPECS 派生（保留 register() 动态扩展）
    teams.py          [改]  团队定义加 stages / lanes 字段
    shared_context.py [改]  标记 deprecated，内部转调 blackboard
    team_engine.py    [改]  标记 deprecated，内部转调 union_engine
modes/
    union_mode.py     [新]  UnionMode(BaseMode)，把联合能力做成可叠加模式
```

老文件不删，只做转发。这样任何调用方一行不用改。

---

## 4 核心接口

### 4.1 AgentSpec —— 角色的单一真源

```python
# agents/spec.py
from dataclasses import dataclass, field

@dataclass(frozen=True)
class AgentSpec:
    name: str                      # "reviewer"
    label: str                     # "审查员"
    desc: str
    prompt: str                    # 系统提示
    allowTools: tuple = ()         # 允许的工具名（空 = 不限制，与主 agent 同面）
    denyTools: tuple = ()          # 硬禁
    deliverable: str = "text"      # text / handoff / patch / verdict
    maxSteps: int = 0              # 0 = 走全局配置

SPECS: dict[str, AgentSpec] = {}

def registerSpec(spec: AgentSpec, force: bool = False) -> bool: ...
def getSpec(name: str) -> AgentSpec: ...      # 取不到回退 generalSpec
def listSpecs() -> list[AgentSpec]: ...
```

改动收益：`roles.ROLES`、`expert_registry.EXPERTS`、`teams` 成员定义全部从 SPECS 派生。
注册一个角色只写一处。

向后兼容：`agents/roles.py` 保留 `ROLES` 字典，但由 `{k: v.prompt for k, v in SPECS.items()}` 生成。

### 4.2 Blackboard —— 黑板替代字符串共享

现在的 `shared_context.py` 本质是一个 `{key: 长字符串}` + digest 截断。
问题是：**没有可见性、没有版本、没有溯源**。

```python
# agents/blackboard.py
@dataclass
class BoardEntry:
    key: str
    value: str
    author: str            # 谁写的
    visibility: str        # "public" | "leaders" | "verifiers" | "ownerOnly"
    version: int = 1
    updatedAt: float = 0.0

class Blackboard:
    def __init__(self, goal: str, budget: int = 6000): ...
    def put(self, key: str, value: str, author: str,
            visibility: str = "public") -> None: ...
    def get(self, key: str, asRole: str = "general") -> str | None:
        """不可见的条目返回 None —— 这是隔离发散的实现点。"""
    def view(self, asRole: str) -> dict[str, str]: ...
    def digest(self, asRole: str, limit: int = 0) -> str:
        """按可见性过滤后压缩，替代旧的 digest()。"""
    def lineage(self, key: str) -> list[str]:
        """谁基于谁写的 —— 冲突溯源用。"""
```

关键改进：`get` 带 `asRole`。
U2 阶段成员写 `visibility="ownerOnly"` 的初稿，彼此读不到 -> 天然隔离发散。
U3 阶段改写成 `public` 的 handoff，才互相可见。

### 4.3 Handoff —— 结构化消息

字段用 camelCase（贴合本项目命名习惯）。

```python
# agents/handoff.py
FIELDS = ("claim", "evidence", "confidence", "assumes",
          "open", "next", "artifact")

@dataclass
class Handoff:
    author: str
    role: str
    claim: str
    evidence: list[str] = field(default_factory=list)
    confidence: float = 0.5
    assumes: list[str] = field(default_factory=list)
    openQuestions: list[str] = field(default_factory=list)
    nextOwner: str = ""
    artifact: str = "none"

    def render(self) -> str:
        """输出 [HANDOFF]...[/HANDOFF] 文本块，给模型看。"""

def parseHandoff(text: str, author: str = "") -> Handoff | None:
    """从模型输出里解析。解析不出返回 None，调用方降级为纯文本。"""
```

解析失败的降级策略很重要：**不许因为格式不对就丢产出**，
解析不出就把整段文本当 `claim`，`confidence` 记 0.3 并标注"未结构化"。

### 4.4 UnionOrchestrator —— 阶段状态机

```python
# agents/union_engine.py
STAGES = ("BRIEF", "DIVERGE", "EXCHANGE", "CONVERGE", "VERIFY", "DONE")

class UnionOrchestrator:
    def __init__(self, task: str, plan: dict, runner=None,
                 budget: "UnionBudget | None" = None): ...

    def run(self) -> dict:
        """返回 {status, stage, output, board, budget, rejectCount, reason}"""

    # 内部
    def _brief(self) -> dict: ...
    def _diverge(self) -> list[dict]:
        """并行跑 lanes。每个成员用 run_one，初稿写 ownerOnly 条目。"""
    def _exchange(self) -> None:
        """把各成员 handoff 提升为 public，写进黑板。"""
    def _converge(self) -> str:
        """leader 读黑板 digest，产出共识 + 分歧台账。"""
    def _verify(self) -> dict:
        """verifier 只拿共识结论 + evidence，不看过程。"""
    def _shouldReject(self, verdict: dict) -> bool: ...
    def _snapshot(self) -> None:
        """落盘 union_state.json，支持断点续跑。"""
```

生命周期与现有 `team_engine` 对齐：状态落盘、熔断、断点续跑都保留，只是把"架构师->coder->tester->reviewer"的**固定链**换成**可配置的 stage 序列**。

固定链的问题：所有任务都走四个角色，一个改文案的任务也拉 tester 进来。
新架构里 stage 序列由 BRIEF 阶段产生，简单任务可以只有 DIVERGE + CONVERGE。

### 4.5 UnionBudget —— 统一熔断

现在熔断散在四处：`team_engine.DEFAULTS`、`goal_mode`、`orchestrator` 深度限制、`agent` 配置。

```python
# agents/union_budget.py
@dataclass
class UnionBudget:
    maxRounds: int = 2
    maxTokens: int = 300_000
    maxSeconds: int = 1800
    maxFails: int = 3
    maxDepth: int = 2
    maxLanes: int = 5

    def tick(self, tokens: int = 0) -> None:
        """每次模型调用后记账。"""
    def exhausted(self) -> tuple[bool, str]:
        """返回 (是否超限, 原因)。"""
    def snapshot(self) -> dict: ...
    @classmethod
    def fromConfig(cls) -> "UnionBudget":
        """从 config 读，缺省用类默认值。"""
```

所有调用点（子 agent 派发、团队轮次、模式切换）统一从这里取阈值。

### 4.6 UnionMode —— 接进现有模式层

现有 `BaseMode` 接口：`enter / intercept_tool / prompt_extension / exit / lifecycle`。
约束合并规则（技能记录）：priority 升序、工具权限取最严、提示扩展拼接。

```python
# modes/union_mode.py
class UnionMode(BaseMode):
    priority = 25          # plan(10) < team(20) < union(25) < goal(30)

    def enter(self, ctx): ...
    def intercept_tool(self, action, ctx):
        """联合执行期间：禁止成员再派 subagent（防递归），
        其余按 spec 的 allowTools 判定。"""
    def prompt_extension(self):
        """把当前 stage 与 lane 边界追加进系统提示。"""
```

这样 `/union 设计一份方案` 能和 `/plan`、`/goal` 叠加，走同一套前缀解析（modes/router.py），
不需要在 CLI 和服务端各写一处拦截（技能里踩过的坑）。

---

## 5 一次联合任务的时序

```
用户: /union 目标
  |
  v
ModeOrchestrator.parse -> UnionMode.enter -> 建 UnionBudget
  |
  v
UnionOrchestrator.run
  |
  +-- BRIEF    leader=planner，产出 lanes + acceptance + falsifyTargets
  |
  +-- DIVERGE  ThreadPool 并行跑 lanes（复用 run_one）
  |              每人写 blackboard: key=f"draft/{laneId}" visibility=ownerOnly
  |
  +-- EXCHANGE 解析各自 [HANDOFF] -> 提升为 public，key=f"handoff/{laneId}"
  |
  +-- CONVERGE leader 读 digest(asRole="summarizer")
  |             产出 consensus / disagreements / gaps / final
  |             写 blackboard: key="consensus" visibility=verifiers
  |
  +-- VERIFY   verifier 只读 consensus + evidence（看不到 draft）
  |             -> verdict: PASS / REJECT
  |
  +-- REJECT ? -> rejectCount += 1，回 DIVERGE（仅被打回的 lane）
  |              超过 maxRounds -> 带分歧交付，标注未收敛
  |
  v
汇总输出（复用 styled_output）+ 落盘 union_state.json
```

---

## 6 与现有代码的映射

| 现有 | 处置 | 说明 |
|---|---|---|
| `agents/orchestrator.run_one` | 保留，成为唯一执行入口 | 新架构只调它，不复制 |
| `agents/roles.py` | 变薄 | ROLES 由 SPECS 派生 |
| `agents/expert_registry.py` | 改数据源 | EXPERTS 由 SPECS 派生，register() 保留 |
| `agents/shared_context.py` | 转调 | 内部换成 Blackboard，接口签名不变 |
| `agents/team_engine.py` | 转调 | 内部换成 UnionOrchestrator，save/load 状态保留 |
| `agents/teams.py` | 扩字段 | 加 stages / lanes / verifyRole |
| `modes/*` | 不动 | 新增 union_mode.py 注册进去 |
| `agent/loop.py` | 一行不改 | 设计铁律 |

---

## 7 迁移三阶段（每阶段可独立回滚）

**阶段 1 · 只做单一真源**（风险最低，收益立竿见影）
新建 `agents/spec.py`，把 roles / expert_registry / teams 三处角色定义合并。
老文件改为派生。跑 `tests/expert_team_test.py` 验证行为不变。

**阶段 2 · 黑板 + Handoff**
新建 `blackboard.py` / `handoff.py`，`shared_context` 转调。
这一步才开始有"结构化联合"，但流程还是老的。

**阶段 3 · UnionOrchestrator + UnionMode**
新建 `union_engine.py` / `union_budget.py` / `modes/union_mode.py`。
`team_engine` 转调，保留 `run_team` 工具名（兼容现有提示词与用户习惯）。

每阶段结束跑一遍测试，跑 `upgrade_scan` 确认没有新增缺陷。

---

## 8 风险与不确定处

- `modes/orchestrator.py` 的约束合并算法我只读到技能摘要（priority 升序 / 取最严 / 拼接），
  **没有逐行读源码**，UnionMode 的 priority 取值需要在落地时实测确认。
- 黑板 visibility 过滤依赖调用方老实用 `asRole` 传身份。这是**约定而非强制**——
  真要防串台得在 `run_one` 层把 role 注入执行上下文，属于阶段 3 的额外工作量。
- 并行成员共享同一个 SQLite / 同一份 config 写入时可能有竞争，
  现有 `engine_lock.py` 是否覆盖子 agent 并发写，未验证。

---

## 9 验收标准

- 三处角色定义变为一处，改一个角色只需动 `spec.py`
- `run_team("research", ...)` 行为与改造前一致（回归测试通过）
- 新增 `/union` 前缀，与 `/plan`、`/goal` 叠加不冲突
- Blackboard 能按 role 过滤可见性（写单测）
- Handoff 解析成功率 > 90%，解析失败不丢产出
- 熔断阈值统一到 `config`，不再散落四处

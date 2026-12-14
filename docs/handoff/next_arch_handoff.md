# XLLY 下一代架构 · 施工说明书（交给执行 AI）

> **读者：另一个负责写代码的 AI。** 你拿到这份文档就能开工，不需要再问设计意图。
> 版本 v1.0 ｜ 2026-10-24 ｜ 仓库根：`xlly-harness/`（下文所有路径都相对它）
> 配套阅读顺序：`1. 本文档` → `2. docs/design/arch/xlly_next_arch.md`（设计与理由） → `3. ../xlly.md`（项目铁律）
> 执行流程、状态图更新、DoD：见 `next_arch_dev_workflow.md`。每完成一项必须更新
> `docs/design/arch/xlly_next_arch.html` 的 ✓/◐/○ 与底部日期。
>
> **内核已收口（2026-10-25）**：本文档保留作施工史。剩余开发
> （G7 评测、真机 P≥2、Mesh 增强、T5 路由接线、MCP/A2A）见
> `next_arch_remaining_handoff.md`。

---

## 0. 一句话任务

**在现有内核上补齐「可观测 + 统一派发 + 证据契约」，不要重造内核。**

做完之后的效果：一台设备上跑和 N 台设备上跑，走的是同一条流程，只有并行度不同；
跨设备任务出了问题，能按 `trace_id` 查出是哪台、哪一步、失败在哪。

---

## 1. 先说清楚：内核已经存在，别重写

这是本任务最容易踩的坑。**你不要新建 `core/loop.py` 之类的东西**，因为下面这个文件已经把六环里的五环写完了：

### `xlly_harness/agent/self_orchestration.py`（760 行，实测存在）

| 环节 | 已有实现 | 说明 |
|---|---|---|
| 目标理解 | `_plan()` L288 | 已有，接受 planner 注入 |
| 分解 + DAG | `_normalize_steps()` L247 / `_topo_order()` L323 | 步骤表已含 `depends_on`，**已有拓扑排序** |
| 执行 | `_run_step()` L391 / `_call_loop()` L351 | 支持 `loop_runner` 注入（离线测试靠它） |
| 验收 | `_verifiers_for_step()` L414 / `_verify_step()` L443 | 走 `arch/verifiers.py`，**已规定 `unknown` 绝不当 pass** |
| 反思重规划 | `_repair_task()` L486 | 失败后生成修复任务，已有雏形 |
| 落盘 | `_persist()` L537 | 写 `ROOT_DIR/self_orchestration/<run_id>.json` |
| 入口 | `run_self_orchestrated()` L552 | 不抛普通异常，返回结构化 dict |

**步骤数据结构（已存在，直接用，别改字段名）：**

```
{
  "idx": int, "title": str, "task": str, "role": str,
  "depends_on": [int],              # DAG 依赖，已完成拓扑排序
  "acceptance_criteria": [str],
  "outputs": [str],
  "status": "pending|...", "result": str, "error": str, "attempts": int,
  "verdict": dict|None,
  "evidence": [],                    # 字段已在，但还没有填充逻辑 ← 你要做的
  "verifiers": [dict]                # 可选
}
```

**验收返回结构（已存在）：**

```
{"verdict": "pass|fail|unknown", "results": [], "passed": int,
 "total": int, "reason": str, "failed": []}
```

**开关惯例**：`XLLY_SELF_ORCHESTRATION`（已有）。你新增的开关请沿用 `XLLY_*` 前缀，默认关。
**唯一例外**：`XLLY_UNIFIED_DISPATCH` 已于 2026-10-25 翻默认开（全绿后），
显式 `0`/`false` 可回滚旧路径；其余新开关仍默认关。

**落盘惯例**：`ROOT_DIR` + `goal_mode.state.atomic_write_json`，别自己发明。

### 你要补的是这四块（对应下面 T1~T5）

1. `trace_id` 贯通（现在没有，跨设备拼不出一次任务）
2. 只追加事件日志（现在只有 run 快照，没有事件流）
3. 统一派发（现在 `_run_step` 直接调 `_call_loop`，没有"执行者"抽象）
4. 证据契约 + 策略注册表

**现状补充（实测）**：`self_orchestration.py` 里**没有任何并发**（只有 `threading.local` 存运行态），步骤按拓扑顺序串行跑。所以"并行度 P"目前等于 1，T3 的意义就是把这个 1 变成参数。

> **[2026-10-24 更新]** 这一段是 T3 前的快照。T3d 已把 P 参数化：
> 统一派发开启时 `P = min(就绪步骤, 可用对端 + 1)`，对端在各自线程跑，
> 本地仍在主线程；P=1 时批大小 1、顺序与旧实现一致。详见 §9 执行记录。
> 真实 P>=2 跨机链路仍未验证（无对端设备）。

---

## 2. 铁律（违例即返工）

这些是用户的硬约束，逐条可核对：

1. **零新依赖**：只用标准库。不引第三方包。
2. **不改默认行为**：所有新能力 opt-in，开关默认关。关掉后行为与今天**逐字节一致**。
   **例外**：`unified_dispatch` 已于 2026-10-25 翻默认开；显式 `0` 即回到逐字节旧路径。
3. **不改现有数据结构字段名**：扩展只能加字段，不能改名、不能删。
4. **路径不许硬编码**：一律 `config.ROOT_DIR` 派生。不许出现盘符或绝对路径字面量。
5. **库代码不打 `print`**：用 `_qnote` / 现有 logger。
6. **改导入要按 AST 精确改**：禁止"整行匹配"删 import —— 合并行（`import json, os, sqlite3`）被整行删掉会让同一行其他名字全部未定义。只删单个 alias。
7. **改动前先备份**：`<文件>.bak-<日期>-<原因>`。
8. **先量再改**：改前跑一遍基线测试并记录数字，改完再跑，用数字说话。
9. **中文串里内层引号用「」『』**，别嵌 ASCII 双引号。
10. **不许动**：`tools/ensure_loaded()` 的急切加载（registry 里记着"部分加载导致子 agent 没有文件系统工具"的真实事故）。

---

## 3. 任务清单

每个任务独立可交付、可回滚。**按顺序做，做一个交一个**，别一口气全改完。

### T0 · 基线（不写任何代码，30 分钟）

目的：为后面所有改动准备对比基准。

```
cd xlly-harness
python -m compileall -q xlly_harness          # 记录退出码
python tests/run_quick.py --strict            # 记录 passed/failed 数（零依赖，不用 pytest）
python scripts/xlly_quickstart.py --check     # 记录本机体检结果
```

把三个数字写进你交付报告的「基线」一节。**不做这一步的交付视为未完成**——没有基线，后面无法证明"默认行为没变"。

### T1 · trace_id 贯通（P0）

**新增文件：**

- `xlly_harness/observe/__init__.py`（空文件，导出下面三个）
- `xlly_harness/observe/trace.py`

**接口（必须照这个签名，下游要接）：**

```python
def new_trace_id() -> str:
    """生成一个 trace id，格式 xl-<16 位十六进制>。"""

def current() -> dict:
    """取当前上下文的 trace，返回 {"trace_id": str, "span": str}；没有则返回空 dict。"""

class span:
    """上下文管理器：with span('dispatch'): ... ，退出时记录耗时到事件日志（若已启用）。"""
    def __init__(self, name: str): ...
```

**改动：**

- `self_orchestration.run_self_orchestrated()`：入口处生成 `trace_id`，放进返回 dict 的顶层字段 `trace_id`，同时放进 `_persist` 的 payload。
- 子步骤执行时把当前 `trace_id` 放进步骤上下文（不要求跨进程传递，T3 才需要）。

**验收（你自己跑）：**

1. 跑一次 `run_self_orchestrated`（用注入的假 `loop_runner`，别真调模型），返回 dict 里有 `trace_id`，格式匹配 `^xl-[0-9a-f]{16}$`。
2. 落盘的 `self_orchestration/<run_id>.json` 里同样有 `trace_id`。
3. 开关关闭时该字段为空字符串，且其余行为与 T0 基线一致。

### T2 · 事件日志（P0）

**新增文件：**

- `xlly_harness/protocol/__init__.py`
- `xlly_harness/protocol/journal.py`

**为什么用 JSONL 不用 sqlite**：append-only 语义天然、零依赖、不动现有五个库的表结构（动库要一致快照 + 停服，风险不成比例）。路径：`ROOT_DIR/journal/<trace_id>.jsonl`。

**接口：**

```python
def append(kind: str, payload: dict = None, *, trace_id: str = "",
           span: str = "", actor: str = "", evidence: list = None) -> int:
    """追加一条事件，返回单调递增的序号。失败静默返回 -1（绝不影响主流程）。"""

def read(trace_id: str, limit: int = 0) -> list:
    """按顺序读回事件。"""
```

**事件字段（顺序固定，缩进 1）：**

```
{"id": int, "trace_id": str, "span": str, "ts": float, "actor": str,
 "kind": str, "payload": {}, "evidence": [], "prev": int}
```

`kind` 只允许：`goal | plan | dispatch | artifact | verdict | replan | note`

**三条硬规则：**

1. 只追加，不 update 不 delete。
2. `kind=="verdict"` 时 `evidence` 必须非空，否则拒绝写入并返回 -1。
3. 写入成功要保证 `prev` 指向真实存在的前一条（同 trace 内）。

**改动（最小侵入）：**

- `_plan()` 之后：`append("plan", {"steps": [...]})`
- 每个 `_run_step` 完成：`append("artifact", ...)`
- `_verify_step` 之后：`append("verdict", ..., evidence=[...])`
- 全部用 `try/except` 包住，日志写失败绝不能让任务失败。

**验收：**

1. 跑一次假件任务，`journal/<trace_id>.jsonl` 里至少有 `goal` / `plan` / `artifact` / `verdict` 四类事件。
2. 每行是合法 JSON（用 `python -c "import json;[json.loads(l) for l in open(...)]"` 验）。
3. `prev` 链连续。
4. `kind=="verdict"` 且 `evidence=[]` 的写入被拒。
5. 开关关闭时不生成任何文件。

### T3 · 统一派发（P1，本任务的核心一刀）

**新增文件：**

- `xlly_harness/core/__init__.py`
- `xlly_harness/core/dispatch.py`

**目标：把"谁来执行"从"怎么执行"里分出来，本地与跨设备同签名。**

```python
class Worker:
    name: str
    def available(self) -> bool: ...
    def run(self, step: dict, ctx: dict) -> dict: ...
    """返回 {"ok": bool, "result": str, "error": str, "evidence": list}"""

class LocalWorker(Worker):
    """P=1 用。内部就是调 _call_loop，行为必须与改动前完全一致。"""

class PeerWorker(Worker):
    """P>=2 用。通过 agents_lang 委托给对端；对端不可用时 available() 返回 False。"""

def dispatch(step: dict, workers: list, ctx: dict) -> dict:
    """挑执行者并执行。P = min(就绪节点数, 可用 worker 数)。
    规则：租约 + 幂等键；对端掉线 → 回队列；全部不可用 → 降级为串行本地执行，绝不报错。"""
```

**改动：**

- `self_orchestration._run_step()`：改为调用 `core.dispatch.dispatch()`，而不是直接 `_call_loop`。
- **必须保留 `loop_runner` 注入**：`LocalWorker` 内部要走注入的那个函数，否则现有离线测试全挂。
- 开关：`XLLY_UNIFIED_DISPATCH`（**默认开**）。显式 `0`/`false` 回滚旧路径。

**这是最危险的一步，验收标准最严：**

1. **P=1 行为等价**：开关打开 + 单个 LocalWorker 时，工具调用序列与 T0 基线一致（用现有假件测试对比，不是肉眼）。
2. 注入一个假的 `PeerWorker`（照抄真实返回契约，别自己编一个宽松的假件），能把某一步派出去并被正确收回到步骤结果里。
3. 假 peer 返回 `available()=False` 时，自动降级为本地执行，任务不失败。
4. 开关关闭时 `python tests/run_quick.py --strict` 结果与 T0 基线完全一致。

### T4 · 证据契约（P2）

**新增文件：**

- `xlly_harness/protocol/contract.py`

```python
def make_delivery(step: dict, summary: str, evidence: list, caveats: list = None) -> dict: ...

def validate(delivery: dict) -> dict:
    """返回 {"ok": bool, "reasons": [str]}。空 evidence 必须 ok=False。"""
```

**改动：**

- `_verify_step()`：返回值里补 `evidence`（从 verifiers 的 `results` 里提取每条 `cmd` + `out` 摘要）。
- 保留现有规则：`verdict=="unknown"` 绝不当 pass。这条已经在位，别改坏。

**验收：**

1. `validate({"evidence": []})` 返回 `ok=False`。
2. 假件任务跑完，步骤的 `evidence` 字段非空（T1 里那个字段终于被填上了）。
3. 现有 `unknown != pass` 的测试仍然绿。

### T5 · 策略注册表（P2）

**新增文件：** `xlly_harness/arch/catalog.py`

```python
STRATEGIES = [
    {"name": "react", "when": "...", "cost_mult": 1.0, "verifier": None, "fallback": None},
    ...  # 12 个全登记
]

def route(task_features: dict) -> dict:
    """按特征选策略。缺 verifier 的策略不许被路由到（硬校验，不是注释）。"""

def validate_catalog() -> list:
    """返回问题列表；空列表表示合规。启动自检调用它。"""
```

**12 个策略必须是**（实测存在于 `xlly_harness/arch/`）：
`react / plan_execute / reflexion / debate / union / probe / port / frugal / cascade / tournament / xlly / fleet`
（注：`arch/peers.py` 是对端 helper，不是 `ArchBase` 策略；第 12 个是
`arch/xlly.py`。原文误把 `peers` 写进 12 个策略并漏掉 `xlly`。）

**改动：只登记，不改路由行为。** 默认仍然是 react，别顺手改默认值。

**验收：**

1. `len(STRATEGIES) == 12`，名字与 `arch/` 下 12 个模块一一对应。
2. 故意给 `cascade` 填 `verifier=None`，`validate_catalog()` 必须返回非空问题列表。
3. 接入 `self_check`，缺 verifier 时自检要报出来（不要求修好，要求报出来）。

---

## 4. 交付格式（每个任务都要）

做完一个任务，交这四样，少一样算没做完：

1. **改了什么**：文件清单，新增/修改分开，每个文件写了多少行。
2. **验证证据**：上面每条验收标准对应的**真实命令 + 真实输出摘要**。不许写"已验证"，要贴命令和输出。
3. **遇到什么**：报错、卡点、返工。
4. **没做什么 / 未验证**：如实写。比如"跨设备真实链路没有对端设备，未验证"。

**参考格式：**

```
## T2 事件日志 · 交付

改动：
- 新增 xlly_harness/protocol/journal.py (128 行)
- 修改 xlly_harness/agent/self_orchestration.py (+14 -2)

验证：
$ python tests/self_orchestration_test.py
  10 组 [ok]（离线假件；真实模型/真机另测）
$ python -c "...统计 jsonl..."
  trace=xl-a1b2..., events=6, kinds=[goal,plan,artifact,verdict,artifact,verdict]
$ 空证据写入
  返回 -1，未写入 —— 符合预期

没做：
- 跨进程 trace 传递（等 T3）

未验证：
- 长跑事件日志膨胀（未做压力测试）
```

---

## 5. 你大概率会踩的坑（别人踩过）

| 坑 | 症状 | 怎么避 |
|---|---|---|
| 假件契约不一致 | 离线测试全绿，真机一跑就错 | 假件的返回必须照抄真实返回；不存在的文件不能返回 `None`，真实实现返回的是报错文本 |
| 整行删 import | 静态扫描冒出几十个 undefined-name | 按 AST 删单个 alias |
| 外部命令失败被当成功 | 把报错文本写成文件 | 先问存在性，再做内容自检；失败与内容必须可区分 |
| 动了急切加载 | 子 agent 丢文件系统工具 | 别碰 `tools/ensure_loaded` |
| 改了默认开关 | 用户那边行为变了却不知道 | 默认关；唯一例外 `unified_dispatch` 已翻开，必须保留"显式 0 回旧路径"的测试 |
| 只说"已完成"没证据 | 被打回 | 见 §4，贴命令和输出 |

---

## 6. 环境与工具（本机实测）

- 仓库根：`xlly-harness/`（相对 U 盘根）
- Python：3.13.15，`python` 在 PATH
- 测试文件惯例：`tests/<name>_test.py`（仓库里 238 个 `*_test.py` vs 33 个 `test_*.py`，主流是前者，**跟主流**）
- 当前测试文件总数：271（含 `scripts/tmp-*` 里 15 个临时件、第三方依赖自带 1 个）
- 已有设计文档：`docs/design/arch/xlly_next_arch.md`（设计与理由）、`docs/design/arch/arch_layer_spec.md`（旧架构规范，39KB）
- 架构图：`docs/design/arch/xlly_next_arch.html`（单文件，可直接开）

---

## 7. 一句话

**别重写内核，它已经在 `agent/self_orchestration.py` 里跑了。**
你要做的是给它装上眼睛（trace）、账本（journal）、可换的手脚（dispatch）、和一张收据（evidence）。

做完之后，P=1 和 P=N 走的是同一条路——这是整个任务唯一不可退让的东西。

---

## 8. 执行记录（2026-10-24，T1/T2 第一刀）

- 已落地：`xlly_harness/observe/trace.py`（`new_trace_id` = `xl-<16hex>`、
  `current`/`start`/`end`/`span`）与 `xlly_harness/protocol/journal.py`
  （append-only JSONL、`prev` 链、空证据 verdict 拒写）。
- 已接入：`self_orchestration.run_self_orchestrated()` 生成 `trace_id`、写入
  `goal/plan/artifact/verdict/replan/note`；开关 `XLLY_TRACE`（或
  `[agent].trace`）默认关，关闭时 `trace_id=""` 且不生成任何 journal 文件。
  `trace_id` 也写进每个步骤上下文与运行记录。
- 已加回归：`tests/self_orchestration_test.py` T9（关闭）与 T10（开启、prev 链、
  verdict 证据、空证据拒写）。**已真跑（2026-10-25）**：T0-T23 与
  `run_quick --strict` 全绿。
- 行号说明：T1/T2 让 `self_orchestration.py` 从 760 行增至约 885 行；本文前面
  的旧行号只代表 T1 前快照，后续以函数名为准。
- T3 代码：`core/dispatch.py`（LocalWorker/PeerWorker、`XLLY_UNIFIED_DISPATCH`
  默认开、显式 0 回旧路径、P=1 同路径、远端失败本地兜底、排队不重复执行）；`transport.delegate(
  want_task_result=True)` 请求对端回信写 TaskResult，`service._task_reply_text()`
  在请求时返回带 evidence 的 TaskResult，未请求仍纯文本；同步 task 回信也走
  `_task_reply_text`，长任务先回 `task_status=accepted`（PeerWorker 会当 queued，
  不重复执行）。跨设备证据已放进被外层 reply 签名的 `text`，不再依赖不签名的
  `extra`。
- T4 代码：`protocol/contract.py` 的 `Delivery` 固定为
  `ticket=xlly-delivery/1 + task_id/trace_id/summary/evidence/caveats`；
  空 evidence 判不合法；`run_self_orchestrated` 每步生成 `delivery`，
  对端 evidence 与本地 verifier 证据合并，未验证步带 caveat。
- T5 代码：`arch/catalog.py` 从 REGISTRY 生成 12 个策略（含 `xlly`、不含
  `peers`），`route()` 只给建议、不接线；`health._check_catalog()` 已接入。
- 回归已登记 `run_quick.py`：`self_orchestration_test.py`、`protocol_contract_test.py`、
  `arch_catalog_test.py`、`agents_lang_task_result_test.py`。**尚未真跑**；
  内置 Shell 连 `echo hello` 都 `process failed to start`，Computer Use 已停。
  T9/T10 已实跑通过；T3/T4/T5 待宿主机跑。`gen_ai_docs --write` 也待宿主机重跑。
- 排期与门禁：见 `.trae/specs/tasks.md` 的“下一阶段开发计划（Agent Runtime v2，T0-T5）”。
  T3-T5 代码已落；宿主机跑绿新回归与 `gen_ai_docs --check` 前，不翻任何默认开关。

## 9. 执行记录（2026-10-24，T3d 内核并行度收口）

本轮把“内核搞完”的最后一刀补上：**P 从常量 1 变成参数**，流程仍只有一条。

**改了什么**

- `core/dispatch.py`
  - `parallelism(workers)`：P = 可用对端数 + 本地 1；无对端时恒为 1。
  - `dispatch_many(steps, ...)`：前 P 个独立步骤并发，其余顺序补齐；
    **本地执行永远在主线程**（`run_agent` 的 STATE 是进程级，禁止本地多线程）；
    对端失败时只对远端槽位顺序本地兜底（本地槽位不重复跑）；`queued` 绝不兜底。
  - 租约：`claim/release/lease_of`，默认 TTL 900s；幂等键 `idem_key()` 优先
    `task_id`，其次 `trace:idx`。排队活保留租约到 TTL，避免同一子任务被重复投递。
- `agent/self_orchestration.py`
  - 调度器由“一次遍历全部步骤”改为“就绪批”：每批最多 P 个，
    只取依赖已完成的步骤；P=1 时批大小 1，顺序与原实现一致。
  - `status=queued`：对端已接受但尚未回传时如实记排队，不当失败、不本地重跑；
    依赖排队步骤的后继记 `blocked`，摘要写“排队项”。
  - `kind=dispatch` 事件：worker / parallelism / lease_id / idem_key / queued。
  - 证据投影：`_evidence_of()` 把校验结果压成 `cmd + out`；
    `_verify_step()` 返回值新增 `evidence`，`_settle_step()` 统一负责
    验收、修复回合、T4 收据，避免顺序/并行两套逻辑漂移。
  - 写作用域：`_normalize_steps()` 新增 `write_scopes`（只加字段，不改名）；
    `_batch_ready()` 把 `write_scopes`/`outputs` 冲突（同路径或目录/子路径包含）
    的步骤拆到不同批，避免两台设备同时写同一路径。
  - 幂等键跨运行唯一：trace 关闭时用 `run_id`，不会退化成 `so-local-0` 而撞车。
- `arch/catalog.py`：`route()` 增加硬校验；code 策略缺 verifier 时退回 `react`。
- `protocol/journal.py`：`recent()` / `verify_chain()`；`health._check_journal`
  接入 doctor，prev 链断裂会报出来（设计 §6.2 第 3 条）。
- 跨设备 trace：`transport.delegate(trace_id=...)` 把编排级 trace 写进
  `extra.trace`；`service._task_reply_text()` 在 TaskResult 里原样回传，
  主端能按同一 `trace_id` 拼接两端事件。

**验证**

- **已真跑（2026-10-25，宿主机 PowerShell，输出落 `_t_*.txt`）**：
  - `python -m compileall -q xlly_harness` → 无输出、退出码 0；
  - `self_orchestration_test.py` → **T0-T22 共 24 组全部 `[ok]`**；
    T23 queued 回捞已加，待组合复跑（共 25 组）；
  - `protocol_contract_test.py` / `arch_catalog_test.py` /
    `agents_lang_task_result_test.py` → 三份全部 `[ok]`；
  - `xlly_quickstart.py --check` → 平台 win、Python 3.13.15、快速档 5/5 通过；
  - `run_quick.py --strict` → **仅 1 项失败：`static_scan_guard_test.py` 退出码 1**，
    其余套件（含本轮新增回归）全部 rc0。
- `bugscan/static_findings.json` 实读：451 条发现，只有
  `unused-import` 350 / `unclosed-file-handle` 101；**undefined-name 0、
  syntax-error 0**。所以不是新代码语法/未定义名问题。
- 静态守卫 D2 全量清单已确认：实际 **28**（基线 26），多出来的正是
  `protocol/contract.py::sign_result` 与 `verify_result`——两个公开函数只有测试在调，
  产品路径实际走的是 `agents_lang.protocol` 的信封签名。已按守卫要求处理：
  - 删除这两个孤儿 API；`contract.py` 不再 import `protocol`；
  - `protocol_contract_test.py` 改为走真实路径：`P.make -> P.sign -> P.load ->
    P.verify -> json.loads -> validate_result`，仍覆盖“篡改 text 验签失败”。
- **静态守卫已复跑通过（2026-10-25）**：`_t_static2.txt` 末行
  “静态扫描守卫测试全部通过”；D2 = 26 / 基线 26，`undefined-name 0`，
  `syntax-error 0`。
- **最终组合回归全绿（2026-10-25）**：`_t_final.txt` 全部套件 rc0，
  末尾“全部通过”；T3/T4/T5/T3d 已翻 ✓。
- queued 回捞落地后再次组合回归：`_t_final2.txt` 中
  `self_orchestration_test.py` **T0-T23 共 25 组全 `[ok]`**，
  `run_quick --strict` 全部套件 rc0，末尾“全部测试通过”；
  queued 回捞已翻 ✓。真机 `fetch_status` 仍并入“真机 P≥2”未验。
- 统一派发**默认开**已验证（2026-10-25 `_t_default_on.txt`）：
  T0“统一派发默认开启”、T11“显式 0 回旧路径”、T12“P=1 等价”全绿，
  `run_quick --strict` 全部 rc0；`xlly.md` 已写明确例外。
- 回归新增覆盖：
  - T16 两个对端并发（共享计数器断言 `max_active>=2`，不靠耗时猜）；
  - T17 对端失败本地顺序兜底；
  - T18 对端排队 → `status=queued`、本地零调用；
  - T19 `dispatch` 事件带 worker/幂等键；
  - T20 证据投影（cmd 列表压平、out 取 detail）；
  - T21 租约幂等（首次认领、二次被拒、释放后可再认领）；
  - T22 写作用域冲突（同文件/目录包含）不同批并发；
  - T23 queued 回捞（对端完成后 `poll` 取回 TaskResult、释放租约、重新验收；
    对端未完成则保持 queued、保留租约）；
  - T10 追加 `verify_chain`；catalog 追加“缺 verifier 不许路由”。

**没做 / 未验证**

- 没有对端设备，P>=2 的真实跨机链路仍未跑；分发只到“假 peer 契约”层。
- queued 异步回收已实现（`PeerWorker.poll` + `_recover_queued`），但只在假对端
  T23 覆盖；真机 `fetch_status` 链路待验。T23 已加，待组合复跑。
- 每个 step 的 `task_id` 已强制传给执行者（`_run_with_lease` 覆写 ctx），
  修复了并行路径下对端 done 存档键与主端幂等键不一致的问题。
- 【待评审】`verdict=unknown` 的步骤仍记 `status=done`（摘要写“未验证”、
  Delivery 判不合法带 caveat），但整体 `ok` 只要求所有步骤 done，不要求全部有证据。
  是否把 `ok` 收紧为“全部 pass”属于产品口径变更，本轮不动，留 Spec 评审。
- WebUI/CLI/TUI 没有新增用户可见文案，故无 i18n key 变更；无新增路由/工具，
  生成文档预计不漂移，但仍需宿主机跑 `gen_ai_docs.py --check` 确认。
- 三平台打包未执行（Shell 不可用）。代码未引入平台特判，仍走 `platforms/` 适配器。
# 团队编排底座（P0）—— 契约与验收

> 2026-10-22 定稿。目标：把 XLLY 的「一次性派子 Agent」升级成「有任务板、有 owner、有依赖、
> 有信箱、有独立验证」的编排底座，做法对齐 DSH Team 的工作方式（不是照搬实现）。
> 事实来源以代码为准；本文只定义**对外契约**，实现可以不同，契约不许漂。

## 0. 为什么

现状（实测）：

| 能力 | 现状 | 缺什么 |
|---|---|---|
| 派活 | `tools/subagent.spawn_subagent`、`tools/parallel.parallel_subagents` | 一次性，结果回文本就结束 |
| 协作 | `agents/team_engine.py` 固定剧本 architect→coder→tester→reviewer | 剧本写死，不能按任务动态编排 |
| 任务 | `storage/tasks.py` + `task_*` 工具（会话级待办） | 无 owner / 依赖 / 写作用域 / 跨 Agent 共享 |
| 共享 | `agents/shared_context.py` | 只给专家团内部用 |
| 验证 | 无独立验证角色 | 完成靠自述，没证据闸门 |

本轮只做 P0：**任务板 + 子 Agent 注册表/信箱 + 等待/通知**。团队编排（Lead 驱动）放 P1。

## 1. 数据根与隔离

- 全部文件落在 `config.ROOT_DIR`（便携版即 `<根>/data`），**硬编码禁止**，测试用 `XLLY_DATA` 隔离。
- 写入一律「临时文件 + flush + fsync + os.replace」；进程内用 `threading.RLock`（与 `storage/tasks.py` 同口径）。
- 解析失败的文件改名 `*.corrupt-<时间>` 留档，不静默清空（同 `storage/tasks.py`）。

## 2. 任务板 `storage/team_board.py` → `$XLLY_DATA/team_board.json`

```json
{"version": 1, "tasks": {"task-1": {...}}}
```

任务字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | str | `task-<n>`，全库唯一，自增不复用 |
| `subject` | str | 标题（非空） |
| `description` | str | 完整要求 + 验收标准 |
| `status` | str | `pending` / `in_progress` / `completed` |
| `owner` | str | 成员名；空串=未认领 |
| `created_by` | str | 创建者（Lead 或成员名） |
| `revision` | int | 每次成功修改 +1；认领/完成必须带 `expected_revision`（CAS） |
| `blocked_by` | [str] | 依赖任务 id；未全部 `completed` 时 `ready=false` |
| `write_scopes` | [str] | 相对数据根的路径前缀（advisory，不锁文件） |
| `evidence` | str | 完成证据（命令+输出摘要），`complete` 时必填 |
| `result` | str | 结论摘要 |
| `created_ts` / `updated_ts` | iso str | 时间戳 |

状态机：`pending --claim--> in_progress --complete--> completed`；`release` 回到 `pending`（清 owner）。

API（全部返回 dict；出错返回 `{"error": "..."}`，**不抛**）：

```python
create(subject, description="", created_by="", blocked_by=None, write_scopes=None) -> {"task": {...}}
get(task_id) -> {"task": {...}} | {"error": ...}
list_tasks(status=None, owner=None, ready=None) -> {"tasks": [...], "count": n}   # ready 按 blocked_by 计算
claim(task_id, owner, expected_revision) -> {"task": {...}}                      # 仅 pending→in_progress
complete(task_id, owner, expected_revision, evidence="", result="") -> {"task": {...}}  # evidence 空则拒绝
release(task_id, owner, expected_revision) -> {"task": {...}}
update(task_id, expected_revision, **fields) -> {"task": {...}}                  # subject/description/blocked_by/write_scopes
```

CAS 失败返回 `{"error": "...", "task": {...当前值...}}`（附当前 revision，便于重试）。

## 3. 子 Agent 运行表 `storage/subagent_registry.py` → `$XLLY_DATA/subagents/<id>.json`

| 字段 | 说明 |
|---|---|
| `id` | `sa-<hex8>` |
| `name` | 显示名（spawn 时给定，缺省 `agent-<id后4位>`） |
| `role` / `task` | 角色与任务描述 |
| `task_id` | 关联的团队任务 id（可空） |
| `state` | `running` / `done` / `failed` / `cancelled` |
| `output` / `error` | 结果文本 / 失败原因 |
| `pid` / `thread` | 进程 pid、线程名（诊断用） |
| `inbox` | `[{id, from, text, ts, read}]`（进程内追加、落盘） |
| `started_ts` / `updated_ts` | 时间戳 |

API：`register(name, role, task, task_id="", thread="")`、`get(sid)`、`list_agents(state=None, host=True)`、
`send(sid, text, sender="lead")`、`inbox(sid, unread_only=True)`、`mark_read(sid, ids=None)`、
`finish(sid, state, output="", error="")`。跨进程只读（`host=false` 时读文件）。

## 4. 工具（`tools/team_tools.py` + `tools/subagent_runner.py`）

任务板工具（名字固定，UI/Lead 依赖）：

| 工具 | 参数 | 返回摘要 |
|---|---|---|
| `team_task_create` | subject, description?, blocked_by?, write_scopes? | `已建 task-1（ready）` |
| `team_task_list` | status?, owner?, ready? | 每行 `[>] task-1 (restart-core, r2) subject ...` + `ready` 标记 |
| `team_task_get` | task_id | 完整字段（含 revision、blocked_by、证据） |
| `team_task_claim` | task_id, owner?, expected_revision | 成功显示新 revision；CAS 失败**明确**提示当前 revision，并自动重读一次 |
| `team_task_complete` | task_id, expected_revision, evidence, result? | 必须带证据，否则拒绝 |
| `team_task_update` | task_id, expected_revision, subject?, description?, blocked_by?, write_scopes? | 新 revision |

子 Agent 工具：

| 工具 | 参数 | 行为 |
|---|---|---|
| `spawn_agent` | task, role?, name?, task_id? | **后台线程**跑 `agents.orchestrator.run_one`，返回 `sa-xxxx`，不阻塞调用方；普通 `spawn_subagent` 保持不变（同步） |
| `agent_send` | agent_id, text | 写入该子 Agent 信箱（本轮由子 Agent 在步与步之间读取） |
| `agent_wait` | agent_id 或 agent_ids, timeout? | 阻塞等待到完成/超时；返回状态+输出摘要；超时如实报「仍在运行」 |
| `agent_list` | state? | 运行表 |
| `agent_result` | agent_id | 完整输出（不含则说明仍在跑） |

## 5. 验收

1. `tests/team_board_test.py`（快组）：CRUD、CAS、依赖 ready、写作用域、损坏文件留档、并发 20 线程 create/claim 不丢。
2. `tests/subagent_registry_test.py`（快组）：注册/信箱/完成/跨进程只读/异常输入不抛。
3. `scripts/verify_team_orchestration.py`（端到端）：隔离根起后端 → Lead 建 3 任务（含依赖）→ 后台 spawn 3 个 `spawn_agent`（用桩 runner，避免真模型）→ `agent_send` 插话 → `agent_wait` 收齐 → 按证据 complete → 断言最终 `team_task_list` 全部 completed 且 revision 单调递增；另跑一遍**真** `spawn_subagent` 路径（无 API Key 时跳过并如实标注）。
4. 三界面一致：`/team` 模式与 TUI 侧栏任务面板能读到 `team_task_list`（本阶段只做只读展示接入，写操作仍由 agent 工具承担）。
5. 文档：`docs/ai/TEAM.md`（契约、数据位置、工具清单）+ `gen_ai_docs.py --write` 重生成计数。

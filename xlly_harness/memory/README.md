# `xlly_harness/memory` —— 分层长期记忆 + RAG/向量 + 用户模型接入

> 人工维护：2026-10-20（arch-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

一句话：跨会话的**长期记忆**（分层记忆/情节记忆/向量检索）与"更懂用户"的用户模型，经工具与主循环注入上下文。
边界：不直接注入 prompt（由 `agent/prompt.py` 或 `user_model.inject` 接线）；数据落数据根。

## 关键文件（11 个模块，本表列主要 10 个）

| 文件 | 行数 | 作用 |
|---|---|---|
| `layers.py` | 241 | 分层记忆：`save()` `:94`、`load()` `:149`、`recall()` `:164`、`prompt_block()` `:223` |
| `user_model/store.py` | 231 | 用户画像/偏好/纠正持久化 |
| `rag.py` | 194 | RAG：用 `storage.sqlite_conn` + 向量检索 |
| `episodic.py` | 131 | 情节记忆 |
| `user_model/inject.py` | 101 | 把用户模型注入上下文（`build`/`inject_into`） |
| `user_model/__init__.py` | 97 | 用户模型门面：`learn_user`/`build_context`/`auto_patch` |
| `user_model/profile.py` | 77 | 画像汇总视图 |
| `user_model/infer.py` | 69 | 从对话推断偏好 |
| `user_model/feedback.py` | 68 | 消息/工具反馈回收 |
| `user_model/context.py` | 64 | 近期上下文快照 |

## 入口与数据流

- 工具入口：`tools/memory_tools.py` 的 `remember`/`recall`/`forget` → `memory.layers.*`（实测入：`tools` 14 处，全延迟 import）。
- 主循环入口：`agent/loop.py:1772-1774 from ..memory import user_model; user_model.auto_patch()`；另有 `loop.py:1451`。
- 上下文注入：`agent/prompt.py`（`prompt_block`）与 `user_model.inject`；`server` 有用户模型视图路由（实测入：`server` 11）。
- 存储：经 `storage/sqlite_conn`（实测出：`storage` 9 条）。

## 依赖方向（实测 import，含函数体内延迟 import）

- 出：`storage` 9（延迟 7）、`quiet` 7、`config` 3、`state` 2、`llm` 2、`agent` 1。
- 入：`tools` 14（全延迟）、`server` 11（全延迟）、`cli` 5（全延迟）、`agent` 4（延迟 3）。

## 相关测试（tests/）

`rag_conn_test.py`、`data_root_test.py`、`sqlite_conn_test.py`、`knowledge_test.py`、`learning_feedback_test.py`、`startup_bench_test.py`、`static_scan_guard_test.py`、`ckg_offline_test.py`（离线零外传规格）。

## 坑 / 注意事项（带 file:line）

- **`user_model` 是 monkey-patch 接入主循环**（`agent/loop.py:1772-1774`），patch 失败只 `_qnote`（默认静默）→ 用户会感觉"它不记得我"，但没有任何报错。
- `user_model/__init__.py:17-25` 记录了 `feedback.on_tool` 曾零调用、导致"近期工具"永远为空的事故（已修）——新增反馈钩子必须有调用方。
- `layers.py` 3 处、`rag.py` 1 处严格吞异常：记忆写失败 = 静默丢记忆，属本目录最高风险。
- RAG 有离线零外传规格（`ckg_offline_test.py` 守）：不要把记忆/RAG 调用发到远端模型（除非显式设计并测试）。
- 数据根与机器专属文件规则同 `storage`；不要把 secrets 写进记忆/画像。

## 维护提示

- 改 `user_model` patch 接线：验证 patch 生效（返回 False 要上报/修，而不是只 `_qnote`）；补 `user_model` 专属测试（目前只有间接覆盖）。
- 改 `layers`/`rag` 存储格式：跑 `rag_conn_test.py`、`sqlite_conn_test.py`、`data_root_test.py`。
- 记忆注入受 token 预算限制（`prompt_block(max_chars=...)`），别把整库塞进上下文。

## 2026-10-29 新增：统一数据结构目录 + 门面（`schema.py` / `store.py`）

背景：记忆被拆成 6 套机制、9 个库（含 P2 新增的 `memory_graph.db`），每个模块自己写 `CREATE TABLE IF NOT EXISTS`，
散落在 `storage/`、`events/`、`memory/` 三处。后果实测有三条：没人能一眼看全结构、
库结构漂移无人发现、双向同步留下的 `__merge_conflict` 表长期堆积（实测 5845 行）。

| 文件 | 作用 |
|---|---|
| `schema.py` | **唯一的 schema 事实来源**：9 个库 / 15 张表的列、索引、语义，带 `SCHEMA_VERSION=2`。`check()` 只读体检（缺表/缺列/缺索引/冲突表/未声明表），`ensure()` 幂等补建（**只补不删不改**），`describe()` 查结构说明。CLI：`python -m xlly_harness.memory.schema --check [--json] [--ensure]` |
| `store.py` | **统一门面**：`health()` 结构结论、`stats()` 真实行数、`empty_stores()` 揪出「写好了没人写」的空表、`remember(kind=...)` 按记忆类型路由（fact→longterm / episode→episodic / kv→layers）、`recall_all()` 跨库召回。CLI：`python -m xlly_harness.memory.store --stats/--health/--query 文本` |

两条设计口径（改动时别推翻）：

1. **不改现有实现**：所有现有模块的 `init()` 保持原样，`schema` 只描述与体检。
   新增能力全部是纯增量，默认行为逐字节不变。
2. **`recall_all()` 不做跨库总分排序**：episodic 是衰减分（≈0~2）、longterm 是词频分
   （无上限）、vectors/rag 是余弦（0~1），量纲互不可比，混排会骗人。所以按来源分组、
   组内排序，单个来源出错只记进 `errors`。

工具入口：`tools/memory_tools.py` 的 `memory_audit`（体检 + 行数 + 空表 + 冲突行数）。
测试：`tests/memory_schema_test.py`（8 组，含空根不建库、ensure 幂等、冲突表识别、
写入路由、坏来源不影响其它来源）。

## 2026-10-31 新增：关系图（`graph.py`）与检索重排（`knowledge/rerank.py`）

背景：《Agent 能力开发计划 2026-10-31》P2 —— 五套记忆库都是 `(key, text, ts)` 平铺，
能答「我之前说过什么」，答不了「上次改的配置跟哪个模块有关」。

| 文件 | 作用 |
|---|---|
| `graph.py`（442 行） | 三张表 `entity` / `relation` / `mention`；只从**工具调用 + 结论句**抽实体（过程日志不抽）；`recall()` 先找种子再 1-hop 展开；`snapshot()` 供 `/v1/memory/graph` 只读接口；`delete_entity()` 可按名字删掉溯源 |
| `knowledge/rerank.py`（157 行） | BM25（英文词 + 中文单字/双字）+ 时间衰减（默认 72h 半衰期）+ 来源权重；`rag.search` 默认在余弦召回后调用它重排 |

写入点：`server/routes_chat._finish_turn_ok` 在回合落盘后调用
`graph.record_messages(ws, sn, turn.id, history[_graph_start:])`，只记录本轮消息；
失败只 `_qnote`，不影响回合收尾。

只读入口：`GET /v1/memory/graph`（`q=` 查询 / 不传返回快照）+
`client.memory_graph()` + 工具 `memory_graph` + CLI/TUI `/memory graph [关键词]`
（四者共用同一实现）。`ckg.query` 也默认走同一套 rerank（`rerank=False` 可回退）。

测试：`tests/memory_graph_test.py`（三轮对话后文件↔配置双向可查、噪声不建实体、
Windows 路径归一、mention 可删、CLI 视图）、`tests/rerank_test.py`
（BM25/时间/来源排序与边界）；`tests/ckg_offline_test.py` 覆盖 ckg 重排后的检索。

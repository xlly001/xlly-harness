# `xlly_harness/events` —— 事件系统：采集源 → 总线 → 触发规则 → 动作（含 shell/agent）

> 人工维护：2026-10-20（sec-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

把「本机发生了什么」（电量/SMS/位置/文件变化…）变成事件，落库、进内存总线、按规则触发动作。
**边界**：`events/` 只做「感知 + 触发」，动作的具体实现多数委托出去（工具、agent、系统通知）；
不负责 UI 展示（`server/routes_admin` 读历史）。

## 关键文件

| 文件 | 行数 | 作用 |
|---|---|---|
| `sources.py` | 194 | 采集源：电池、SMS、位置、文件变化，`start_all()` 起后台线程 |
| `db.py` | 179 | 事件持久化（SQLite `events.db`，`insert/query/cleanup`） |
| `actions.py` | 139 | 触发动作：通知/震动/TTS/`_shell`/`_agent`/`_fleet_health` |
| `bus.py` | 127 | 进程内事件总线：订阅队列（有界 500，丢最旧）、200 条历史、`publish()` |
| `store.py` | 102 | 触发规则存储（`<数据根>/events.json`，原子写） |
| `triggers.py` | 97 | 规则匹配 + 模板格式化 + `TriggerEngine` 线程 |
| `nlp.py` | 63 | 中文自然语言 → 规则/条件编译 |

## 入口与数据流

- 启动：`server/app.py:1279-1292` 在 `[events] enabled` 时 `sources.start_all(cfg)` + `TriggerEngine.start()`。
- 链路：source 线程 → `bus.publish(Event)` → `triggers.match/bus.subscribe` → `actions.run_action(...)`。
- 查询：`server/routes_admin.py` / `server/routes_webui.py` / `mcp/server.py:130-132` 读 `db.query()`。

## 依赖方向（实测 import）

- 被谁 import：`server/app.py`、`server/routes_admin.py`、`server/routes_webui.py`、`health.py`、
  `mcp/server.py`、旧 `web/server.py`。
- 本目录 import：`config`、`logger`、`quiet`；动作层延迟 import `tools.registry`/`agent`（避免环）。

## 相关测试

`tests/event_bus_backpressure_test.py`（有界队列/丢最旧）、`tests/events_db_test.py`（表结构/查询）、
`tests/wal_checkpoint_test.py`、`tests/behavior_test.py`。

## 坑 / 注意事项

- **事件动作是执行面**：`actions.py` 的 `_shell`/`_agent` 能执行命令、跑 agent（`actions.py` 函数表）。
  规则来自 `<数据根>/events.json`，能被写文件的模型/注入内容改动 → 改事件规则等于给本机加后门。
- `bus` 是进程内总线：**不跨进程**；多实例各自一套（`bus.py:22-35`），别指望另一个进程订阅到。
- 队列满时丢的是**最旧**事件并计数（`bus.py:23-28`），诊断看 `bus.dropped()`。
- `db._db_path()` = `config.ROOT_DIR/events.db`（`db.py:31-32`）；`db.init()` 历史上只在 events 启用时调，
  导致 `/v1/events/history` 新库 500，已在 `_ensure_schema` 做幂等修复（`db.py:35-45` 记录事故）。
- 采集源在桌面平台多数不可用（`_have()` 判断），失败静默——「没有事件」先确认源是否可用。

## 维护提示

新增事件源/动作时：source 必须可失败（`_have` 前置探测）、动作必须幂等可重试；改触发规则格式
要兼容旧 `events.json`（`store._load` 有降级留档）；`[events] enabled` 默认关，新增能力保持 opt-in。

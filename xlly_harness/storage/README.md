# `xlly_harness/storage` —— 会话/历史/任务/检查点/作业/token 账本持久化

> 人工维护：2026-10-20（arch-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

一句话：**所有落盘状态的读写层**：会话与标题、聊天历史、任务与检查点、后台作业、token 用量账本、SQLite 连接。
边界：不做业务规则；数据根由 `config.ROOT_DIR`（`XLLY_DATA`/`XLLY_ROOT` 优先）决定，测试必须用隔离数据根。

## 关键文件（10 个模块，全部）

| 文件 | 行数 | 作用 |
|---|---|---|
| `jobs.py` | 867 | 后台作业持久化与恢复 |
| `task_checkpoint.py` | 775 | 任务检查点（续跑/断点恢复；`:170` 注释要求函数内不要再 import `_qnote`） |
| `sessions.py` | 609 | 会话与标题：`title_from_text()` `:77`、`list_sessions()` `:248`、`create_session()` `:381`、`rename_session()` `:400` |
| `token_stats.py` | 306 | token 用量账本：`add()` `:135`、`fmt()` `:286`（llm/client 两处记账） |
| `history_db.py` | 294 | 聊天历史库 |
| `tasks.py` | 236 | 任务存储 |
| `memory.py` | 71 | memory 相关存储接缝 |
| `sqlite_conn.py` | 68 | SQLite 连接与单写者锁 |
| `vector.py` | 68 | 向量存储接缝 |
| `__init__.py` | 1 | 包初始化 |

## 入口与数据流

- `server/routes_sessions.py` → `sessions.*`（会话列表/切换/重命名/删除，`title` 侧车）。
- `cli` 会话命令与 TUI `/sessions` → 同上；`boot/resume.py` → `task_checkpoint`/`jobs` 续接。
- 记账：`llm/client.py:723/888` → `token_stats.add()`；`cli/turn_render.py`/`server/app.py` 读取展示（`/cost`）。
- 数据根：`config.py:94 ROOT_DIR`；`sqlite_conn.py` 单写者锁保护并发写。

## 依赖方向（实测 import，含函数体内延迟 import）

- 出：`quiet` 19（延迟 13）、`config` 7、`state` 5（延迟 2）、`utils` 5、`llm` 2、`logger` 1。
- 入：`server` 20（延迟 15）、`cli` 17（延迟 13）、`memory` 9（延迟 7）、`tools` 7、`web` 6、`agent` 5、`health` 3、`mcp` 3 —— 被广泛依赖，改动需谨慎。

## 相关测试（tests/）

`atomic_write_test.py`、`session_truth_test.py`、`session_count_cache_test.py`、`session_autoname_test.py`、`resume_journal_test.py`、`jobs_persistence_test.py`、`task_checkpoint_test.py`、`token_meta_test.py`、`metering_test.py`、`events_db_test.py`、`sqlite_conn_test.py`、`wal_checkpoint_test.py`、`data_root_test.py`。

## 坑 / 注意事项（带 file:line）

- 会话**文件名是稳定标识**（如 `chat-1020-0820`），标题是侧车 `_titles.json`（`sessions.py:41-77`）：重命名/自动命名不能改文件名。
- 写失败可能静默：`token_stats.py:69` 注释自述"写失败只留一条 quiet 审计"，而这份账本记的是**钱**；`sessions.py`/`token_stats.py`/`task_checkpoint.py`/`tasks.py` 各有严格吞异常点。
- SQLite 不要绕过 `sqlite_conn` 新开连接（单写者锁是并发正确性的前提）。
- 测试必须隔离数据根（`XLLY_DATA` / `XLLY_TEST_ROOT`）；直接写真实 `data/` 会污染用户数据。
- 机器专属文件与 `config.toml`/`secrets.toml` 不同步（`xlly.md` §1），storage 新增文件要区分"人的数据/机器态"。

## 维护提示

- 新增持久化：走 `data_root` helper + 原子写（参考 `agents_lang/identity.py` 的 tmp+fsync+replace 模板）。
- 改会话逻辑：跑 `session_truth_test.py` + `session_autoname_test.py` + `session_count_cache_test.py`。
- 改 token 账本口径：跑 `metering_test.py` + `token_meta_test.py`；口径变化要在文档写清（本项目铁律：不编数字）。

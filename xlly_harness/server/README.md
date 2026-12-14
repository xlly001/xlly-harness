# `xlly_harness/server` —— 本机 HTTP 后端与 `/v1/*` 路由（149 条去重路由）

> 人工维护：2026-10-20（arch-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

一句话：**本机 agent 服务的进程边界**：HTTP 路由 + CORS/令牌/请求体限制 + 把请求转成 `agent`/`tools`/`storage` 调用。
边界：不实现 agent 循环和工具逻辑；不渲染界面（WebUI 是外部 `xlly-saas`）。

## 关键文件（20 个模块，本表列主要 10 个）

| 文件 | 行数 | 作用 |
|---|---|---|
| `app.py` | 1,760 | 路由主表 + `Handler`（`do_GET` `:360` / `do_POST` `:682`）+ CORS `:82` + `main()` `:1710` + `_bootstrap()` `:1180` |
| `routes_mode.py` | 763 | `/v1/mode/*`、`/goal`、`/arch` 等（会调 `run_arch`） |
| `routes_chat.py` | 582 | `/v1/chat/*`；`_run_turn()` `:65` → `run_agent` `:252` |
| `routes_workspaces.py` | 492 | 工作区/会话管理 |
| `routes_agents_lang.py` | 439 | 设备间协议入口 `/v1/agents/lang/*`（含 device_id） |
| `routes_admin.py` | 352 | 管理面板（`:249` 反向延迟 import `cli`，全包唯一 `server→cli`） |
| `routes_web.py` | 337 | 网页端便捷路由 |
| `routes_webui.py` | 288 | WebUI 专用 API |
| `routes_status.py` | 200 | 状态/`/v1/tools/call`（`:170 registry.execute`） |
| `routes_sessions.py` | 195 | 会话列表/切换/重命名（title 侧车） |

## 入口与数据流

- 入口：`python run_server.py` / `python -m xlly_harness.server.app` / `xlly-server` = `server.app:main()`（`app.py:1710`），默认 `127.0.0.1:8765`；启动时 `_bootstrap()`（`:1180`）里 `load_builtin()`（`:1244`）。
- 上游：`cli/repl.py:478 _ensure_server()` 按需拉起；`client/api.py` HTTP 调用；外部 WebUI（`xlly-saas` 网关）反向代理。
- 下游：`agent/loop.run_agent`、`tools/registry.execute`、`storage/*`、`goal_mode.engine`、`agents_lang`.
- 实测 `/v1/*` 字面量 155 个（`docs/ai/FACTS.md` 去重后 149 条路由）。

## 依赖方向（实测 import，含函数体内延迟 import）

- 出：`quiet` 40（延迟 34）、`tools` 31（**全部延迟**）、`config` 21（延迟 20）、`storage` 20（延迟 15）、`state` 17（延迟 13）、`events` 15（全延迟）。
- 入：`web` 7（旧静态页）、`boot` 1、`webapp` 1 —— 很少被 import，说明它是**进程边界**：其他包通过 HTTP 访问而不是直接 import（健康的分层）。

## 相关测试（tests/）

`routes_smoke_test.py`、`mode_api_test.py`、`api_robustness_test.py`、`cors_allow_test.py`、`server_concurrency_test.py`、`upload_surface_test.py`、`session_truth_test.py`、`smoke_test.py`、`goal_web_e2e_test.py`。

## 坑 / 注意事项（带 file:line）

- **`do_POST` 399 行（`app.py:682`）、`do_GET` 320 行（`:360`）**：路由都堆在 app.py，新增路由优先进 `routes_*`。
- `/v1/tools/call`（`app.py:746`）直接 `registry.execute`，是安全面最高风险的路由；安全改造（token/回环限制）在 `app.py:177-310` 有大量事故注释，动之前先读审计报告。
- `routes_admin.py:249` 是唯一 `server→cli` 反向依赖（函数体内延迟 import）。
- `routes_agents_lang.py` 3 处严格吞异常；协议入口异常容易被误读成"对端没反应"。
- CORS 默认一个头都不发（`_cors_allow` `app.py:82`）；改它等于改安全边界。
- 数据/配置路径不要写死，走 `config.ROOT_DIR`。

## 维护提示

- 加/改路由后跑 `python scripts/gen_ai_docs.py --write`（`docs/ai/API.md`、`FACTS.md` 由 AST 生成，CI `--check` 会因漂移变红）。
- 任何能执行工具的路由必须走 `tools/registry.execute`（唯一出口），不要直调工具函数。
- 改动鉴权/CORS/`/v1/tools/call` 属于安全边界变更，需同步安全审计员。

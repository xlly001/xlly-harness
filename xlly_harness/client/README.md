# `xlly_harness/client` —— HTTP/SSE 客户端 SDK：CLI/TUI/wui/fcli 共用的唯一传输层

> 人工维护：2026-10-25（P2 去自研轮子：传输层拆出 transport.py）。

## 职责

把「调本机 8765 后端」收口成一个 `XllyClient`：JSON 请求、token 注入、SSE/轮询流式、
瞬态错误重试、服务存活探测。**不负责**业务语义（回合/会话/工具在 `server/routes_*`
与 `agent/`）、不负责模型出网（那是 `llm/client.py`）。

## 关键文件

| 文件 | 作用 |
|---|---|
| `transport.py` | 传输层：`post_json/get_json/request_json/fetch/probe/stream_sse/parse_sse_lines`；httpx 可选优先，缺库回退标准库 urllib；重试/超时/代理/错误翻译/SSE 行解析的唯一事实源 |
| `api.py` | 客户端 SDK：`XllyClient._req/stream/stream_events`、`is_server_running()` |
| `__init__.py` | 空包标记（入口全部在 `api.py`） |

## 入口与数据流

- 典型用法：`from xlly_harness.client.api import XllyClient` → `c._req("GET", "/v1/...")`
  /`c.stream(turn_id)` / `c.stream_events(turn_id)` → 本机 `http://127.0.0.1:8765`。
- `_req` 只做「拼 URL + 头 + 令牌」，真正的请求/重试在 `transport.request_json()`。
- 鉴权：`_client_token()`（`api.py`）读 `[server].token`/环境变量，作为 `X-XLLY-Token` 带上。
- 存活：`is_server_running()`、`wait_ready()`（后者走 `transport.probe`，只看状态码）。
- 流式两条路：
  * `stream()` —— 轮询 `/v1/chat/poll/<turn_id>`，TUI 依赖它的 `on_idle` 分片刷 spinner；
  * `stream_events()` —— 服务端推送 `GET /v1/chat/stream/<turn_id>`（SSE），
    产出同样是 `(event, data)`，失败产出 `("error", {...})`。

## 依赖方向（实测 import）

- 被谁 import：`cli/session.py`、`cli/web_entry.py`、`cli/wui/agent_link.py`、`boot/daemon.py`、
  `server/routes_mode.py`、`share.py`、`daemon.py`。
- 本目录 import：标准库 + `quiet.note` + `optional_deps`（**不 import server/tools/config**，
  保证可作为独立 SDK 复用）。httpx 只在 `transport.py` 的**函数体内** import。

## 相关测试

`tests/client_transport_test.py`（传输层契约：httpx/urllib 两后端跑同一套断言、SSE 分帧、
超时、重试门槛；`XLLY_NO_OPTIONAL=1` 走回退）、`tests/reconnect_test.py`（断线重连）、
`tests/restart_chain_test.py`（`_req` 签名/quiet）、`tests/goal_selfcall_base_test.py`
（`insecure_tls`）、`tests/tui_client_contract_test.py`（UI 不绕过 client 直连 HTTP）。

## 坑 / 注意事项

- **回环地址绝不走代理**：`transport.proxy_for()` 对 127.0.0.1/localhost 永远返回空
  （2026-10-02 真实事故：Windows 注册表代理把回环请求塞进隧道，TUI「发消息后无响应」）。
  只有**非回环**地址才读 `HTTP(S)_PROXY`/`ALL_PROXY`，并遵守 `NO_PROXY`。
- 只支持回环地址；后端 token 未配时服务端只信回环（见 `server/app.py:301-339`），跨机使用要走网关。
- 瞬态错误才重试，且**非幂等 POST 默认只在「请求确定没发出去」（连接被拒）时重试**，
  避免超时重放把一条 chat 变成两条回合；GET/HEAD 可按退避预算重试。非瞬态错误必须原样上抛。
- `_req` 的返回结构是历史契约：HTTP 4xx/5xx **不抛异常**，而是返回 `{"error": ...}`；
  网络失败返回 `{"error": "网络错误：…", "transient": True}`。改这些文案等于改上层协议。
- `stream()` 的超时/中断语义与 `agent` 的 turn 生命周期绑定；`stream_events()` 断线不自动
  重连（断点续传靠 `since`，由调用方按业务决定）。

## 维护提示

新增后端接口优先复用 `XllyClient._req`，不要在 CLI 里手写 `urllib`；改请求头/鉴权要同步
`server/app.py` 的 `_authorized`；改重试/超时/代理语义请只改 `transport.py`，两个后端
（httpx / urllib）必须保持同一行为。

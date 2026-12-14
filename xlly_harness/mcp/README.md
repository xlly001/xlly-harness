# `xlly_harness/mcp` —— MCP 两个方向：① stdio 服务暴露本机工具面 ② 把外部 MCP server 的工具注册进来

> 人工维护：2026-10-20（sec-auditor）；自动骨架由 Lead 生成后人工校准。

## 职责

- **服务端**（`server.py`）：`xlly-mcp` 入口，按 MCP stdio 协议把本机全部工具 + `agent_run`/`agent_recall`
  暴露给外部 MCP 客户端（Claude Desktop 等）。
- **客户端**（`stdio.py` + `tools.py`）：按配置启动外部 MCP server 子进程，把它们的工具注册进
  `tools.registry`（名字前缀 `mcp_<server>_<tool>`）。
- **边界**：本目录不实现工具，只是协议转换；权限闸门仍由 `tools.registry.execute` 统一执行。

## 关键文件

| 文件 | 行数 | 作用 |
|---|---|---|
| `server.py` | 272 | MCP stdio 服务：`handle_request`（initialize/tools/list/tools/call/resources）+ `run()` |
| `stdio.py` | 127 | `MCPStdioClient`：启动/握手/调用外部 MCP server 子进程 |
| `tools.py` | 73 | `register_mcp_tools(cfg)`：把外部 server 的工具注册成本地工具 |
| `client.py` | 8 | `load_servers()`：读配置里的 MCP server 列表 |
| `__init__.py` | 1 | 包标记 |

## 入口与数据流

- 服务端：`pyproject.toml:28` `xlly-mcp = xlly_harness.mcp.server:run`；`run()` 先 `load_builtin()`，
  然后一行一条 JSON-RPC（stdin/stdout，`server.py:164-179`）。
- 客户端：`server/app.py:1302-1308` 启动时 `register_mcp_tools(cfg, tool)` → `tools.py:36-51` 用配置里的
  `command/args/env` 起子进程 → 注册工具。
- 资源：`agent://sessions`、`agent://memory`、`agent://events/recent`、`agent://workflows`（`server.py:108-141`）。

## 依赖方向（实测 import）

- 被谁 import：`server/app.py`（注册外部工具）。
- 本目录 import：`tools.registry`（执行/注册）、`tools`（load_builtin）、`config_loader`、
  `agent/loop`（仅 `agent_run` 时延迟 import）、`storage`/`events`/`workflow`（资源读取）。

## 项目级配置（.mcp.json，默认不读）

克隆的仓库里放 `.mcp.json` **不会**被自动执行 —— 需要显式 opt-in：
`XLLY_MCP_PROJECT=1`（读当前目录 `.mcp.json`）或 `XLLY_MCP_CONFIG=<path>`；
仍受 `mcp.enabled` 总开关约束。格式兼容 Claude 风格
`{"mcpServers": {"名字": {"command": ..., "args": [...], "env": {...}}}}`。
同名项目项覆盖全局；坏 JSON / 超过 1MB / 形状不对只记日志并退回全局配置。
server/工具名会消毒（非 `[A-Za-z0-9_]` 变 `_`），消毒后撞名的 server 跳过。

## 相关测试

- `tests/mcp_server_requests_test.py`（2026-11-03）：server->client 请求 ——
  initialize 声明 roots、roots/list 返回 cwd、ping 空 result、sampling/未知方法
  明确 JSON-RPC error；注册路径同样可用。
- `tests/mcp_image_save_test.py`（2026-11-03）：image content 落盘 —— 相对路径/
  字节一致/sha1 去重/坏 base64/超 4MB、纯函数不落盘、工具路径输出含已保存路径。
- `tests/mcp_content_types_test.py`（2026-11-03）：非文本工具结果 —— text 拼接、
  image/audio 只给描述不内联 base64、resource 文本展开/二进制只报 uri、空结果
  兜底、未知 type 明示、isError 前缀。
- `tests/mcp_project_config_test.py`（2026-11-03）：项目级 `.mcp.json`
  （默认不读 / opt-in / 同名覆盖 / 坏 JSON / 超限 / enabled 关）+
  工具名消毒与消毒后撞名跳过。
- `tests/mcp_prompts_test.py`（2026-11-03）：prompts 双向 —— 客户端声明了
  `capabilities.prompts` 才注册 `mcp_<server>_prompts` / `mcp_<server>_get_prompt`
  （列表/参数/渲染/截断/错误）；服务端把技能库暴露成 prompts（list 列技能、
  get 返回正文、未知模板报错）。
- `tests/mcp_resources_test.py`（2026-11-03）：resources 能力 —— 声明了
  `capabilities.resources` 才注册 `mcp_<server>_resources` /
  `mcp_<server>_read_resource`；列资源、读文本/超长截断/二进制只报大小/未知 uri；
  未声明的 server 不注册（旧行为不变）。
- `tests/mcp_client_test.py`（2026-11-03）：客户端面 —— 握手/tools/list、
  `tools/call` 正常与 `isError`、未知工具报错、超时、**进程死掉快速失败**、
  UTF-8 中文参数、`register_mcp_tools` 注册进 registry、enabled 门禁。
- `tests/mcp_orchestrate_test.py`：`agent_orchestrate` 登记 + 注入 planner/loop/verifier
  的离线接线。
- `tests/mcp_server_test.py`（2026-10-27 R5）：协议面（initialize / tools/list /
  未知工具 / resources）+ 真 stdio e2e；断言**关闭 stdin 后进程正常退出**。
  ✅ 实跑通过：`_t_mcp_run.txt` → `MCP stdio 契约测试全部通过`；
  `_t_run_254.txt` → `mcp_server_test.py 0.3s（退出码 0）`。

## 坑 / 注意事项

- **stdin EOF 必须退出**：`_read()` 原来把 EOF 与空行都返回 `None`，父进程关闭
  stdin 后 `run()` 会空转（CPU 100%）。2026-10-27 起 EOF 返回 `False` 并 `return`；
  `tests/mcp_server_test.py` 用 `subprocess.run(input=...)` 钉住“关 stdin → rc0”。
- **stdio 服务默认无鉴权，但已支持工具放行清单**（2026-11-03）：设
  `XLLY_MCP_ALLOW` 后 `tools/list` 只暴露匹配项、`tools/call` 未放行返回
  `isError` 文案。语法：逗号/分号/空白分隔，精确名、`前缀*`、`*`；
  **内部工具 `agent_run`/`agent_recall`/`agent_orchestrate` 同样受控**
  （它们能间接调用全部工具，不能成为绕过口子）。不设 = 全放行（旧行为）。
  例：`XLLY_MCP_ALLOW="read_*,glob,agent_recall" python -m xlly_harness.mcp.server`。
- 信任边界：鉴权仍没有（stdio 进程本身无令牌校验）；信任边界 = 「谁拉起这个进程
  谁就能用**清单内**的本机工具」。接第三方 MCP 客户端前先想清楚。
- `_call_tool` 走 `registry.execute`，会过权限闸门；**非交互通道下 confirm 会 fail-closed（拒绝）**，
  所以 MCP 侧实际能用的是「自动放行/只读」类工具。
- **自动重连（2026-11-03）**：外部 server 断连（EOF/进程死亡）后，`mcp_*` 工具
  调用会**自动重启一次并重试一次**；重连本身失败或重试仍失败都返回 `[MCP 错误]`
  文案（不无限循环）。**只有"连接已断开"触发重连**——超时不重启（可能是工具真的
  慢，重启反而丢状态）。边界：stdio 重连会丢 server 内部状态（会话/缓存），
  只恢复"工具可用"。
- **配置即执行**：外部 server 的 `command`/`args` 来自 config（`tools.py:36-46`），改配置等于允许起任意
  子进程；不要接受不可信来源下发的 `[mcp]` 配置。
- `agent_run` 会在进程内跑完整 agent 回合（`server.py:54-77`），等于把「模型+工具」整体借给 MCP 客户端，
  可能产生费用与副作用。
- stdout 是协议通道：`run()` 用 `contextlib.redirect_stdout` 吞掉加载期的 print（`server.py:186-192`），
  新增代码严禁往 stdout 打日志，否则污染协议。

## 维护提示

改协议先对齐 MCP 版本（当前 `2024-11-05`，`server.py:147`）；新增对外工具默认不暴露，优先加 allowlist；
协议/注册逻辑改动后至少跑 `tests/mcp_server_test.py` + `tests/mcp_orchestrate_test.py`。

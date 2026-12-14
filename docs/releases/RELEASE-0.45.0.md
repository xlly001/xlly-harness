# RELEASE 0.45.0（2026-11-08）

> 版本单一源：`pyproject.toml`（0.45.0）。本版是 0.44.7 之后的累计 MINOR 版，
> 主题：**TUI 视觉与交互收口 + 会话隔离/回合标记 + 工具与配置链路收口 + GGUF
> 本地模型**。快组 391 套件 + 全量 5 套件；四平台口径不变。

## 1. TUI 视觉与交互收口（合并笔 `af44dcd`）

- **语义色**：`ui_spec` 角色表与 `docs/contracts/CLI-OUTPUT-SPEC.md` 对齐到 64 个
  角色；未登记角色改判红（禁止静默回落到默认色）；新增 `block.plan` /
  `block.approval` / `diff.add` / `diff.del`，工具角色补 4 个；选中底色由橙
  `#E8955A` 改为中性灰 `#4D4D4D`，配浅色字。
- **图标**：新增 `cli/tui_icons.py`——604 条工具双字符图标（能力域符号 + 域内
  变体）与 `BLOCK_ICONS` 消息块图标；未登记工具只做稳定派生并判红，不回落到
  同一个默认符号。宽度全部走 `cli/widths.py`（唯一事实源）。
- **表格**：`body_render` 改真栅格渲染，两段收缩（先压列宽到 8，再压到下限 3），
  仍放不下才降级为键值对并显式提示「表格超宽，按行展开」；ANSI 安全折行。
- **块级复制**：鼠标命中的是整块（不是行），复制带上块边界；越界时中止拖选，
  watchdog 兜住终端不上报 release 的情况。
- **悬停与选中**：修复悬停覆盖导致的残影；`tui_frame` 选中底色与反显兜底收敛；
  按键事件一律清拖选态。
- **焦点事件**：`terminal/host` 开启 DECSET 1004，`focus_out`/`focus_in` 不产生
  字符，只用于把拖拽态定稿。

## 2. 会话隔离、回合标记与提问幂等

- 事件流新增 `SESSION_KEY` / `EPOCH_KEY` / `TURN_KEY` 与 `tag_stream_event`；
  回合输出按 turn 打标记，避免跨会话/跨回合串流。
- `tui_reconnect` 回归：断线重连时显式带会话名 + 打 turn 标记（P1-01 / P2-15）。
- `answer_submit(..., ask_id=...)`：提问回执幂等，重复提交只生效一次；中断收尾后
  草稿还原。
- 模块拆分：`tui_loop.py` 1165 → 1023 行（测量点 `fc515f7` → `af44dcd`），提问
  面板簇迁入 `tui_composer.py`，App 经 MRO 提供，调用点零改动；棘轮
  `LOOP_MAX_LINES = 1079` 未放宽。新增 `tui_turn.py`。
- `tui_commands` 退出路径收口；CLI 大屏 `q` 退出补发 `stop`。

## 3. 工具与配置链路

- **GGUF 走 llama.cpp**：本地 GGUF 模型不再依赖内置推理后端，统一由 llama.cpp
  启动器拉起（`agent.local_llama_exe` / `local_llama_args` / `local_draft_file`）。
- **工具清单收口**：`tools/manifest.json` 与 `tool_audit` 口径一致；工具总数
  604（core 33 / extended 571）。
- **配置脱敏回灌**：导出/导入配置时对密钥类字段脱敏，回灌保留占位语义，不把
  明文写进导出文件。
- **判定诚实性**：无法判定时显式说「证据不足」，不再用默认值伪装成结论。

## 4. 发布面

- 版本位收口为**六处**：`pyproject.toml`、`xlly_harness/__init__.__version__`、
  `tui_app.VERSION`、`tui_state.VERSION`、`tools/files._BAK_TAG`、
  `tools/manifest.json`；`version_consistency_test` 同步扩到六个值。
- banner 去硬编码（方案 B）：`cli/tui_native2.py` 改为
  `render(version=__version__)`，`scripts/check_version.py` 的探针接受该形态，
  并额外断言该文件确实从包导入 `__version__`——只换名字的「假派生」会判红。
  `cli/logo.py` 的 `render` / `preview_all` 默认值同样改为跟随包版本。
- `docs/reference/TOOLS-MANIFEST.md` 版本行手改为 0.45.0。

## 5. 验收

- **六门禁**（判定对象＝提交树）：`code_budget` / `static_scan_guard` /
  `ai_docs` / `no_new_deps` / `manifest` / `platform_concentration` 全部 RC=0。
- **快组 QUICK**：391 套件，389 通过；2 项不属于代码回归——
  `server_asgi_test` 因本机缺 `httpx2` 为 **ENV-MISSING**，
  `health_cross_device_test` 在隔离工作树上因路径带 worktree 后缀而红（主工作树
  绿）。5 个套件含 skip 标记（非 `--strict` 不计失败）。
- 明细见 [`docs/evidence/0.45.0/README.md`](../evidence/0.45.0/README.md)。

## 6. 已知偏差（不隐藏）

- **P2-04 端口派生**：已按 `ttyname → GetConsoleWindow()` 句柄 → `WT_SESSION`
  三来源回退实现，但本机 `GetConsoleWindow()` 返回 0，**双终端实测待补**。
  逻辑已实现，不等同于「已修」。
- **legacy TUI 退出不中断服务端回合**：`cli/tui_native2.py` 用 `POST /v1/chat`
  起真实回合，轮询 `GET /v1/chat/poll/...`；回合线程 `daemon=True`，主进程退出
  直接被带走，`main` 的 `finally` 只做 ANSI 复位，全文无 `interrupt` 调用。
  后果是关闭 legacy 窗口后服务端仍消耗 token、继续执行工具副作用、继续写会话
  历史。可达路径：`XLLY_TUI=legacy`、v2 导入探测失败后的回退、手动
  `python -m xlly_harness.cli.tui_native2`。本轮不修，按退役门槛
  （`docs/design/ui/TUI-REDESIGN.md`）并跑一轮确认无回归后删除入口。

## 7. 升级注意

- 版本位从「四处」变「六处」后，任何按旧清单改版本号的脚本会漏掉
  `tui_state.VERSION` 与 `tools/manifest.json`；请直接跑
  `python scripts/check_version.py` 取漂移点。
- 备份文件后缀 `_BAK_TAG` 随版本变为 `0.45.0`，旧备份（`*.bak-0.44.7-*`）不受
  影响，仍可回滚。

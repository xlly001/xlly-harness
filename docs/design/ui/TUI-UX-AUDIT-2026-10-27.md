# TUI 用户体验走查（2026-10-27）

> 方法：**代码级用户旅程走查**。本机 Shell 与 Computer Use 通道均不可用
> （`process failed to start` / `Extension ide_mcp.config.ext.computer-use not found`），
> 因此本文没有真机点击证据；所有结论都给出可复现的源码位置，真机验证步骤见 §5。
> 状态口径：`P0` 阻断新用户 / `P1` 明显摩擦 / `P2` 体验优化。
>
> **2026-10-27 修复轮次**：P0-1 / P0-2 / P0-3 / P1-1 / P1-2 / P1-4 已改代码并新增
> 回归用例 `T195`（`tests/tui_app_test.py`）；P1-3 由 P0-1 的状态行提示覆盖（未单做
> 欢迎屏状态行）。所有条目标注「已实现，待实跑」——本机进程通道不可用，只有宿主机
> 跑完 §5 并把日志给我，才会把状态改成 ✅ 已验证。

## 1. 用户旅程

| 场景 | 用户期待 | 当前路径（修复后） |
|---|---|---|
| 第一次启动 | 知道下一步做什么 | `xlly tui` → 欢迎屏 + 首连后状态行提示「未配置模型 Key：按 /connect」 |
| 没有模型 Key | 被引导配置，而不是发完消息才报错 | 首连即提示；`/connect` 提示写明写入哪个模型 |
| 后端启动失败 | 知道失败原因并能重试 | 显示 `data["error"]` 真实原因 + `Ctrl+X R` 重试 |
| 配 Key | 知道写到哪个模型、输入不回显 | 提示写明 `写入模型 <name>（<id>）`；输入框按 `*` 掩码 |
| 出错恢复 | 按提示一步能修好 | 401 文案改为「按 /connect 填写」，不再指向 `secrets.toml` |
| 长任务/改动审查 | 有事可做、有反馈 | `/jobs`、`/diff`、`/rewind` 空态与确认文案基本完整 |

## 2. P0：新用户会被卡住

### P0-1 TUI 首次启动没有配 Key 引导

- **状态**：已实现（待实跑验证）。首连成功后调用
  `_maybe_key_hint()`（[tui_server.py:80-101](../../../xlly_harness/cli/tui_server.py#L80-L101)），
  当前模型无 Key 时在状态行提示 60 秒「未配置模型 Key：按 /connect 配置」，
  5 分钟内不重复。**与原建议的差异**：没有做模态对话框（会挡住发消息），
  改成不挡操作的状态行提示；Enter 引导仍由用户按 `/connect` 触发。
- **证据**：`xlly`（REPL）在 [repl.py:716-720](../../../xlly_harness/cli/repl.py#L716-L720)
  调用 `ensure_api_key(interactive=True)`；而 `xlly tui` 走
  [entry.py:150-151](../../../xlly_harness/cli/entry.py#L150-L151) →
  [tui_app.py:4269-4272](../../../xlly_harness/cli/tui_app.py#L4269-L4272) →
  `run_app()`，**没有这一步**。
- **用户感受**：欢迎屏看起来一切正常 → 输入问题 → 等一会儿 → 才看到
  「模型 API Key 无效或未配置」（[tui_events.py:34-37](../../../xlly_harness/cli/tui_events.py#L34-L37)）。
- **建议**：首次连接且 `model_keys` 为空时，用 TUI 原生对话框做一次引导：
  「未配置模型 Key · Enter 配置 / Esc 先看看」，Enter 直接进 `_apikey_start()`；
  已配置则不出现在欢迎屏。

### P0-2 API Key 在输入框里明文回显

- **状态**：已实现（待实跑验证）。`_apikey_start()` 置 `st.mask_input = True`，
  composer 渲染把每个字符替换成 `*`（[tui_app.py:2320](../../../xlly_harness/cli/tui_app.py#L2320)）；
  Enter 提交与 Esc 取消两处都会清掉掩码
  （[tui_loop.py:760](../../../xlly_harness/cli/tui_loop.py#L760)、
  [tui_loop.py:1863](../../../xlly_harness/cli/tui_loop.py#L1863)）。
  保存后的提示只报「已设置，不回显明文」。
- **证据**：原 [tui_loop.py:3299](../../../xlly_harness/cli/tui_loop.py#L3299) 明确写
  「输入会显示在输入框」；`_key_input` 模式下 composer 按普通文本渲染。
- **用户感受**：录屏、投屏、旁人可见；安全敏感用户会直接放弃配置。
- **建议**：`_key_input` 模式把 composer 渲染成 `••••••`（保留光标与退格），
  提交后只回显「已写入 providers.<prov>（末四位 1234）」；不写入历史（现状已满足）。

### P0-3 后端失败提示丢弃真实原因，且建议与自动启动矛盾

- **状态**：已实现（待实跑验证）。失败分支优先显示 `data["error"]`
  （截断 200 字）并保留 `Ctrl+X R 重试`；只有确实没有 error 时，才提示检查
  `XLLY_SERVER`（[tui_events.py:308-315](../../../xlly_harness/cli/tui_events.py#L308-L315)）。
  不再无条件建议「先运行 xlly-server」。
- **证据**：连接线程把异常放进事件
  [tui_server.py:147-149](../../../xlly_harness/cli/tui_server.py#L147-L149)，
  但消费端 [tui_events.py:307-308](../../../xlly_harness/cli/tui_events.py#L307-L308)
  只显示固定文案「先运行 xlly-server」，**没有用 `data["error"]`**。
  而 TUI 默认会自动拉起后端（[tui_server.py:145-146](../../../xlly_harness/cli/tui_server.py#L145-L146)
  `spawn = not XLLY_SERVER`），普通用户不需要手动运行。
- **用户感受**：照着提示再开一个 `xlly-server`，可能端口冲突；真正原因
  （模块缺失、端口占用、数据根不可写）完全看不到。
- **建议**：文案分两种情况——
  自动启动失败：`自动启动后端失败：<原因> · Ctrl+X R 重试 · 查看 <日志路径>`；
  外部后端不可达：`XLLY_SERVER 指向的后端不可达：<地址>`，不再建议重复启动。

## 3. P1：明显摩擦

### P1-1 `/connect` 不告诉用户 Key 会写到哪个厂商

- **状态**：已实现（待实跑验证）。`/connect` 已迁入
  [tui_settings.py:1476-1556](../../../xlly_harness/cli/tui_settings.py#L1476-L1556)：
  输入前提示「写入模型 <name>（<id>）」，保存统一走
  `model_keys.activate_with_key` → `[model_keys.<id>]`，**不再按厂商猜测点分路径**
  （模型 id 带点时也不会拆成两层子表）。后端未连接时先回退读本地 config.toml；
  本地也读不到模型名时，明确提示「写入全局 `[openai].api_key`」并真的写那里，
  不把用户堵在「先去选模型」的死路上。
- **证据**：原 [tui_loop.py:3307-3315](../../../xlly_harness/cli/tui_loop.py#L3307-L3315)
  按 `model_meta.provider` → `deepseek` → 第一个 provider → `openai` 逐级猜；
  输入前的提示只写「输入 API Key 后按 Enter」，没有目标厂商。
- **风险**：用户为 DeepSeek 粘贴 Key，可能落到 `openai.api_key`，随后仍报 401。
- **建议**：提示行显示「将写入：providers.deepseek.api_key」；无法确定时先弹
  provider 选择，再输入 Key。

### P1-2 API Key 错误提示指向了错误的配置文件/段

- **状态**：已实现（待实跑验证）。401 文案改为
  「模型 API Key 无效或未配置：按 /connect 填写，或 Ctrl+P → 模型 → 选模型配 Key」
  （[tui_events.py:34-37](../../../xlly_harness/cli/tui_events.py#L34-L37)），
  不再出现 `secrets.toml [openai]`。
- **证据**：原 [tui_events.py:36-37](../../../xlly_harness/cli/tui_events.py#L36-L37)
  让用户查 `data/secrets.toml` 的 `[openai].api_key`；TUI 实际写入
  `providers.<prov>.api_key`（[tui_loop.py:3315-3318](../../../xlly_harness/cli/tui_loop.py#L3315-L3318)）。
- **用户感受**：按提示改文件，错误照旧，信任度下降。
- **建议**：首选动作写「按 Ctrl+P → 模型 → 配 Key（或 /connect）」，
  文件路径只作为兜底，并与实际写入段一致。

### P1-3 欢迎屏不显示「模型/Key 状态」

- **状态**：由 P0-1 覆盖（待实跑验证）。未单做欢迎屏状态行：首连后状态行
  已经给出「未配置模型 Key：按 /connect」，欢迎屏本身保持简洁。
- **证据**：欢迎屏只渲染字标、输入框、快捷键与 Tip
  （[tui_app.py:1436-1447](../../../xlly_harness/cli/tui_app.py#L1436-L1447)）；
  「未配置 key」只在模型面板里出现（[tui_models.py:78](../../../xlly_harness/cli/tui_models.py#L78)）。
- **用户感受**：界面没有“还缺什么”的信号，第一问必然失败。
- **建议**：欢迎屏底部加一行状态：
  `模型 DeepSeek-V4 · 未配置 Key · 按 /connect`（已配置时不显示）。

### P1-4 设置入口的「34 项」是硬编码

- **状态**：已实现（待实跑验证）。`HELP_ITEMS` 的 Ctrl+P 文案已去掉具体数字，
  设置项增减不会再让文案过期。
- **证据**：原 [tui_loop.py:333](../../../xlly_harness/cli/tui_loop.py#L333) 写死「34 项」。
- **风险**：设置项增减后文案过期，属于低风险但会积累的不一致。
- **建议**：从 `SETTINGS_FLAGS` 计算数量，或去掉具体数字。

## 4. P2：长期体验

- **TUI 仅中文**：没有 i18n 框架（见 `.trae/specs/tui-gap-fill.md` G9），
  英文用户无法使用；新增文案仍直接写死。
- **错误原文截断 180 字**：`_short_err` 避免刷屏，但用户想复制完整错误时没有入口；
  可加「Enter 查看完整错误」。
- **自动接续提示**：「已自动接续最近会话：X（N 段历史）」中“段”偏内部术语，
  可改为「N 条消息」。

## 5. 真机验证步骤（待执行）

当前环境无法启动进程，以下步骤留给宿主机；做完把输出给我，我按实际帧复核。

```powershell
cd e:\xlly-portable\xlly-harness
$env:PYTHONUTF8="1"; $env:PYTHONIOENCODING="utf-8"
# 1) 无 TTY 也能渲染：检查欢迎屏/对话/面板在 100/80/60 列的排版与文案
python -m xlly_harness.cli.tui_app --mock welcome --cols 100 --rows 30 --out _t_ux_welcome_100x30.txt
python -m xlly_harness.cli.tui_app --mock welcome --cols 80  --rows 24 --out _t_ux_welcome_80x24.txt
python -m xlly_harness.cli.tui_app --mock welcome --cols 60  --rows 20 --out _t_ux_welcome_60x20.txt
python -m xlly_harness.cli.tui_app --mock chat      --cols 100 --rows 30 --out _t_ux_chat.txt
python -m xlly_harness.cli.tui_app --mock streaming --cols 100 --rows 30 --out _t_ux_streaming.txt
python -m xlly_harness.cli.tui_app --mock palette   --cols 100 --rows 30 --out _t_ux_palette.txt
python -m xlly_harness.cli.tui_app --mock models    --cols 100 --rows 30 --out _t_ux_models.txt
python -m xlly_harness.cli.tui_app --mock sessions  --cols 100 --rows 30 --out _t_ux_sessions.txt
python -m xlly_harness.cli.tui_app --mock help      --cols 80  --rows 24 --out _t_ux_help_80x24.txt
# 2) 真机首启（独立数据根，模拟新用户；不碰现有配置）
$env:XLLY_DATA="$env:TEMP\xlly-ux-$(Get-Date -Format yyyyMMddHHmmss)"
xlly tui
```

真机首启要观察：

1. 第一屏是否明确告诉用户下一步（配 Key/发消息）；
2. 输入 Key 时是否明文可见；
3. 未配置 Key 发送后，错误文案是否一步可修；
4. 后端启动失败时，是否给出真实原因与重试路径；
5. 60 列窄终端下，欢迎屏/输入框/Tip 是否溢出或截断。

## 6. 结论

产品在**长任务、改动审查、回退、空态**这些“第二次使用”的路径上文案与确认都比较扎实；
主要短板集中在**第一次使用**：没有配 Key 引导、Key 明文回显、失败原因被吞掉、
恢复提示指错位置。这四条都不需要改架构，属于小范围文案/对话框改动，建议作为
下一轮 UX 修复的 P0/P1 清单。

## 7. 修复记录（2026-10-27）

| 条目 | 改动文件 | 要点 |
|---|---|---|
| P0-1 | `cli/tui_server.py`、`cli/tui_events.py` | 首连 `_maybe_key_hint()`：状态行提示 `/connect`，5 分钟去重 |
| P0-2 | `cli/tui_settings.py`、`cli/tui_app.py`、`cli/tui_loop.py` | `st.mask_input` 掩码渲染；Enter/Esc 清掩码 |
| P0-3 | `cli/tui_events.py` | 失败分支显示 `data["error"]`，不再无条件建议手动启动 |
| P1-1 | `cli/tui_settings.py` | `/connect` 迁入 SettingsMixin，按模型 id 写 `[model_keys.<id>]` |
| P1-2 | `cli/tui_events.py` | 401 文案改指 `/connect`，去掉 `secrets.toml` |
| P1-4 | `cli/tui_loop.py` | 帮助文案去掉「34 项」硬编码 |

回归：`tests/tui_app_test.py` 新增 `T195`（Key 提示/掩码/401 文案/失败原因/首连提示/
无模型 id 兜底）。
行数棘轮：`tui_loop.py` 5320 → **5310**（`LOOP_MAX_LINES` 同步下调），
`tui_app.py` 保持 4284，`tui_settings.py` 1474 → 1558。

**尚未实跑**：`tui_app_test.py` / `tui_module_split_test.py` / `run_quick.py --strict`
需在能启动进程的宿主机执行；通过后把上表状态改为 ✅ 已验证。

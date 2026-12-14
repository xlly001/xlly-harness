# XLLY 0.35.2 发布说明

> 2026-10-22 · 模型切换 + 大屏侧栏 + 设置扩展

## 模型

- **移除 OpenCode 免费池**：官方接口明确返回 403 `FreeTierError`（"free tier can only be used from within OpenCode"），API key + 外部客户端无法使用，留着只会让用户切过去后每轮报错。目录里已删除 `opencode` 厂商与其免费模型。
- **模型选择器标出当前模型**：当前项前加 `✓`、备注加「当前」；当前模型已不在目录（如旧的免费池）时插入明确提示行「当前：X（不在目录，请重新选择）」。
- **切换失败不再误报成功**：`/models use` 输出含「目录里没找到 / 切换失败 / 没有权限」时不更新 `st.model`；成功后校验服务端 `status.model`，若服务端未热加载成功则提示「请重启服务端」。
- 模型选择代码拆到 `cli/tui_models.py`（`ModelsMixin`），`tui_loop.py` 降到 5391 行。

## 侧栏

- **大屏默认展开侧栏**：新增 `ui.sidebar_auto_wide`（默认开）与 `ui.sidebar_auto_min_cols`（默认 120 列）。列宽 ≥ 阈值时自动展开，手动切换过后不再自动。
- 设置里可调阈值（100/120/140/160/180 列），改动立即生效，不用等 resize。

## 设置中心新增选项

| 分组 | 新选项 | 配置键 |
|---|---|---|
| 会话与启动 | 保留最近消息 | `agent.keep_recent` |
| 模型与生成 | 重试次数 | `model_params.retry_times` |
| 模型与生成 | 工具超时 | `model_params.tool_timeout` |
| 界面与显示 | 侧栏大屏自动展开 | `ui.sidebar_auto_wide` |
| 界面与显示 | 侧栏自动展开阈值 | `ui.sidebar_auto_min_cols` |
| 界面与显示 | 换行宽度 | `ui.wrap_width` |
| 权限与安全 | 确认超时 | `permission.confirm_timeout` |

新增配置键均已登记进 `DEFAULTS` 与 `cli/setup.py` 界面组，`preset_audit_test` 通过。

## 测试

- TUI 套件 19/19 通过（新增 T7 模型切换安全、T8 大屏侧栏/设置项）
- `tui_module_split_test` 棘轮下调到 5391 行，`tui_models.py` 纳入归属检查
- `tui_app_test` T26 更新为大屏阈值 120 列；`preset_audit_test` 通过
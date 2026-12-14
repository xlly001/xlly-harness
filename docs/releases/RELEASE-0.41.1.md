# XLLY 0.41.1 发布说明

> 2026-10-25 · 补丁：TUI 设置中心「人格 / agent's lang」入口补全 + 会话面板按钮与快捷键修复

## 背景

用户在 0.41.0 上连续报出三个「入口有了、动作没接」的 TUI 问题：

1. 设置中心点「人格」→ 提示「设置项未绑定动作：人格」；
2. 「agent's lang」点进去只有 `agents.enabled` 等配置键，无法添加/管理设备（CLI 里本是完整设备管理菜单）；
3. 会话面板不能创建和管理：标题行没有按钮、`Ctrl+N` 新建快捷键无效。

根因同一类：**入口先于动作落地**（界面上的 flag/键没有注册处理），且静态守卫只看「函数是否抛异常」，抓不到「未绑定动作」这种兜底 notice，所以测试一直假绿。

## 核心变更

### 1. 人格设置入口绑定

- `tui_settings.py` 新增 `_settings_persona`：choice 弹窗列出全部人格（当前项打勾），含新建 / 编辑 / 删除三个入口；
- 新建三步（name → label → desc）、编辑「name|新label|新desc」、删除均走面板内输入，复用 `persona.store` 同一套存储；
- `_settings_edit / _settings_edit_commit` 扩展 `_apply` 回调：面板内输入的通用操作型通道，带 apply 走回调、不写配置。

### 2. agent's lang 改为设备管理（与 CLI 对齐）

- 新增 `_settings_agents`：与 CLI `setup.py::_agents_lang_menu` 一致的管理视图——查看名册、添加（支持逗号多个）、删除、启停、探活（`T.hello`）、委托（输入「名字|任务」）；
- 设备 upsert/remove/enable、parse_target 全部走 `agents_lang.registry`，无地址条目必须 `enabled=False` 等契约与 CLI 一致；
- 跨设备互联组改为 `cross_device_items()` 操作型条目（随 `SETTINGS_FLAGS` 一起从 tui_loop 迁入 tui_settings）。

### 3. 会话面板按钮与快捷键修复

- **`Ctrl+N` 新建失效**：`_dialog_key` 在所有对话框无条件把 `Ctrl+N` 拦截为「列表下移」，且位于会话热键路由之前 → 改为 sessions 面板例外，交给 `_sessions_hotkey`；
- **chip 看得见点不中**：`dialog_chip_rects` 用 `rows` 算 top，而渲染与筛选行命中都用 `h = rows - 1`（底部状态栏占一行），chip 命中矩形整体下移 1 行、正压在筛选行上 → 几何改同源；
- **点击必抛异常**：鼠标路由读 `hit.arg`，而 `HitRegion` 字段是 `action` → 修正，四个 chip（新建/改名/删除/分叉）接入 `_run_session_chip`，与热键同一套动作（删除当前会话有拦截、非当前会话有确认弹窗）；
- 清理未接线的死函数 `chip_spans` 与重复的 `except: pass`。

### 4. 测试与守卫

- 新增 `tests/tui_settings_binding_test.py`（10 项）：AST 静态守护「`_open_slash` 手写 flag 必须在 SETTINGS_FLAGS」、注册表方法必须存在、人格弹窗/切换、设备 add/rm/toggle/roster 真实改动（tmp 目录隔离）；
- 新增 `tests/session_chips_test.py`：渲染行反查 chip 列位置与命中矩形逐列交叉、四按钮鼠标点击、`Ctrl+N/R/F/Del` 全链路、sessions 之外 Ctrl+N 仍下移的回归；
- 上游遗留的 `persona_entry_test.py`（9 项）、`read_file_offset_test.py`（10 项）补入快组清单；
- 旧测试 t160 从硬编码白名单改为从 `SETTINGS_FLAGS` 动态取，并捕获「未绑定动作」notice；T153 断言补会话 chip。

## 验证

- `run_quick.py --strict` 全量：**全部测试通过，零失败**（含新增 4 个套件与 static_scan_guard 严格基线）；
- 会话 chip 几何与渲染交叉验证、人格/设备真实落盘（tmp 隔离）均由测试覆盖。

## 如实说明

- `Ctrl+R / Ctrl+F / Del` 在修复前理论可路由到会话热键，本次由 `session_chips_test.py` 实测补齐；
- 未提交工作区中另有 `web/whale-hd.html`（10-23「3D 模型超精细版」任务产物）与游离的 8899 静态服务器，已在本地停止该服务；该文件与任务的去留由用户决定，本版不包含。

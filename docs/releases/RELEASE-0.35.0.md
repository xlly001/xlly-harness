# XLLY 0.35.0 发布说明

> 2026-10-22 · branch `feature/uia-recording` · 上一版 `0.34.2`
>
> 主题：**TUI 模块化 + 弹窗体系（描边/深色底色/精确选择）**

## 一、TUI 拆模块

`tui_loop.py` 从 6870 行降到约 5435 行，行为不变，棘轮测试守住行数只降不升。

新增 mixin 模块（`xlly_harness/cli/`）：

| 文件 | 职责 | 行数 |
|---|---|---|
| `tui_goal.py` | 目标/计划/团队模式 | 435 |
| `tui_server.py` | 连接、轮询、历史回放 | 371 |
| `tui_events.py` | 引擎事件 → 界面状态 | 379 |
| `tui_mouse.py` | 鼠标、选区、点击命中 | 392 |
| `tui_status.py` | 状态栏/侧栏 | 163 |
| `tui_view.py` | 滚动/视口 | 174 |
| `tui_settings.py` | 设置中心选择浮层（本轮新增） | ~230 |

终端适配层独立为 `cli/tui/terminal/` 子包（23 个 `.py` + README），覆盖 ansi / capabilities / readers / windows_vt 等；`tui_terminal_matrix_test` 守 6 种终端 profile。

## 二、弹窗体系

- **小弹窗统一描边**：`┌ ┐ └ ┘ ─ │`（ASCII 终端降级 `+ + + + - |`），颜色 `text.dim`。
- **弹窗底色加深**：新语义色 `ui_spec.BG_ROLES["popup"]`（暗色 `#12171E`，亮色 `#EEF2F8`），比面板 `elevated` 更深，形成「画布 < 面板 < 弹窗」三级层次。
- **二级选择弹窗**：所有"点击轮换"的设置项（思考档位/温度/最大输出/架构/主题/光标样式/滚动速度/leader 等待/权限级别）改为在设置项处弹出选择列表，当前值标 `✓`，Enter 精准选中、Esc 取消并回到设置面板原位置。
- **尺寸与位置**：宽度 = 设置菜单框可见宽度，左缘对齐面板；覆盖块严格等于弹窗矩形，左右边距保持画布色（修复"灰色突出块"）。
- **按钮弹窗同款**：预设/思考/权限/主题等向上弹出的小弹窗共用同一套描边、深色底与 Esc 热区计算。

## 三、设置中心

- 按键位分 6 组：会话与启动 / 命令与数据 / 模型与生成 / 界面与显示 / 交互与提醒 / 权限与安全。
- 新增启动项：自动接续最近会话（`ui.auto_resume_session`）、接续时回放历史（`ui.resume_history`）、启动侧栏（`ui.sidebar`，即时生效）。
- 设置项生效后**保持原选中位置**，不再跳回菜单第一项（鼠标/回车都覆盖）。
- 设置类命令与别名从面板隐藏但仍可执行；第一级面板收敛为 23 个核心命令 + 「更多命令（125 条）」，全量 148 条。

## 四、启动与历史

- 启动自动接续最近有内容的会话；**没有真实会话时不伪造新对话**，显示欢迎页。
- 历史回放补齐助手消息的 meta（`Build · 模型 · 耗时`），重开会话后不再丢失底部那行。
- 历史文件不存 meta 时按当前模式 + 模型回填。

## 五、交互修复

- 命令面板可滚轮滚动（`palette_lines` 支持 `scroll/_view_start`）。
- 非全屏弹窗点外部关闭；全屏设置面板不误关。
- 修复命令面板偶发卡死：后台预排版分片（2ms）并在弹窗打开时让路。
- `/v1` 契约收敛：UI/CLI 不再直连 HTTP、不硬编码 `/v1`，统一走 client。

## 六、性能

300 条消息（含大量展开块）实测：

| 场景 | 优化前 | 优化后 |
|---|---|---|
| 滚轮事件 | 10.1 ms | 0.67–0.68 ms |
| 折叠点击 | ~3.2–4.2 ms | 同量级 |
| 稳定帧 | 7.5–8.8 ms | 5.3–6.1 ms |
| 冷启动首帧 | 274 ms | 12.7 ms |

手段：每消息渲染缓存、只组装视口、SGR 序列缓存、跟随模式走底部快速路径 + 后台渐进预排版。

## 七、测试

- `tests/run_quick.py` 收录 TUI 套件 **19 个**，全部通过。
- 新增：`tui_ui_fixes_test.py`（历史 meta / 弹窗滚轮 / 点外关闭 / 设置不跳位 / 二级弹窗行为）、`tui_goal_progress_test.py`、`tui_esc_button_test.py`、`tui_client_contract_test.py`、`tui_module_split_test.py`（行数棘轮）、`tui_depth_test.py`、`tui_mode_display_test.py`、`tui_auto_session_test.py`、`tui_block_width_test.py`。
- 真 ConPTY 冒烟 `scripts/tui_pty_smoke.py` 通过。
- `scripts/gen_ai_docs.py --check` 通过。

## 八、升级注意

- 配置默认值新增 `ui.auto_resume_session`、`ui.resume_history`，老配置无需迁移。
- 弹窗外观变化只影响 TUI，不影响 CLI/WebUI。
- 备份文件后缀跟随版本：`.bak-0.35.0-N`。

## 九、已知未做

- 确认框（`confirm_delete` / `message`）仍是平面版式，未加描边。
- 首次向上滚动仍需一次性精确排版（~80 ms，一次性），"行高估算 + 渐进精确化"待做。
- 旧 TUI 实现（`tui_native2.py` / `tui_advanced.py` / `tui_textual/`）未删除，计划 0.36 清理。

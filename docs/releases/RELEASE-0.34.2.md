# XLLY 0.34.2 —— TUI 终端适配层 + 交互/计时修复（阶段版）

> **阶段检查点版，不是 0.35。** 本版把 TUI 的终端输入/输出、弹层点击、模式与计时显示、
> 上下文压缩触发做了收口；0.35 的「入口矩阵 / 149 路由契约 / WebUI 收敛」仍未启动。
>
> 基线：分支 `feature/uia-recording`；上一版 `0.34.1`。
> 本版证据均在 `C:\xlly\xlly-portable\.eval-20261020\tui-fix\` 下，日志名见文末。
> 没有真 Linux/macOS/Termux 设备，POSIX PTY 只做到「脚本 + informational CI」，不冒充已验证。

---

## 一、TUI 终端适配层

新增 `xlly_harness/cli/tui/terminal/`：

| 文件 | 作用 |
| --- | --- |
| `base.py` | 统一 Key/Mouse/Paste/Resize/Focus 事件、`TerminalCapabilities`、`TerminalServices`、Adapter/Provider Protocol |
| `capabilities.py` | WT/conhost/kitty/WezTerm/Alacritty/tmux/SSH/WSL/Termux/iTerm2/macOS/Linux/dumb profile；`[tui]` 配置 + 环境变量覆盖 |
| `input.py` | VT/POSIX/Windows 键盘字节解码、bracketed paste 解析 |
| `readers.py` | 有状态读循环、拆包/吞残段、`InputState` |
| `host.py` | 备用屏、raw mode、VT 输入、尺寸、鼠标、光标、差分绘制 |
| `windows_console.py` / `posix_console.py` | 平台原语 |
| `dumb.py` / `legacy.py` / `windows_vt.py` / `posix.py` / `termux.py` / `windows_msvcrt.py` | 适配器 |
| `services/` | 剪贴板、原生文件夹选择、通知、外部打开 |
| `session.py` / `registry.py` | TerminalSession 组合与工厂 |

行为变化：

- App 的启动/停止、输入读取、绘制、尺寸、清屏、resize 作废、suspend/resume 走 `TerminalSession`；
- 旧 `Terminal` 保留为无会话 fallback；
- 多行终端粘贴按 `bracketed_paste` 能力开启 DEC 2004，整段插入，不再把换行当 Enter 发送；
- 读写循环异常降级为 `None`，不让 TUI 主循环崩；
- resize 先由 adapter 上报 `ResizeEvent`，不依赖 SIGWINCH；
- `XLLY_TUI_BACKEND/MOUSE/PASTE/OSC52` 与 `[tui]` 配置均有覆盖优先级：环境变量 > 配置 > 探测；
- `/doctor` 展示终端 backend/profile/能力/覆盖来源。

## 二、TUI 交互修复

- **弹窗**：统一 `popup_hit_map`，修掉「点第一项无效、点第二项选第三项」的 off-by-one；弹窗按按钮中心水平居中；宽度加大；修掉覆盖层把整行截断导致的右侧黑带。
- **对话框**：统一筛选行 HitMap；修掉多列菜单第二列点成第一列；行内 ANSI reset 后恢复行背景，消掉行内黑框。
- **按钮**：首页 quick 按钮不再全部命中第一个；鼠标悬停与点击同源；hover 与点击坐标一致。
- **对话区/侧栏**：消息行、侧栏条目纳入 HitMap；点侧栏不再误翻左侧块。
- **弹层**：新增 `ModalStack` 优先级 `popup > dialog > plan > ask`，Esc 只关最上面一个。
- **搜索**：20 种对话框的筛选行可点击聚焦；搜索过滤契约测试覆盖全部类型。
- **菜单动作**：quick/meta/leader/settings 四类动作注册表 + 全条目审计，防止「渲染有、点击没反应」。

## 三、模式、计时与上下文

- 助手消息元信息显式保存 `Msg.mode`，渲染优先用它；`mode_label()` 是唯一标签入口；中途切模式时消息跟随 footer 当前模式。
- 思考耗时改为思考块自身 `ts` 起算，不再拿整轮 `stream_t0` 冒充。
- 工具耗时：后端有 elapsed 用后端；没有则用客户端 `tool_call → tool_result` 间隔兜底；折叠卡片标题也直接显示 `· 1.3s`。
- 工具结果按 `tool_call id` 配对，并行/乱序返回不会把结果和耗时盖错卡。
- 自动压缩触发增加「条数 + 实际占用 ≥35%」双条件，低占用不再因消息条数反复压缩。
- 自动压缩增加 20 秒冷却，且按 history 对象隔离，换会话不被上一会话冷却误伤；`/compact` force 不受限。

## 四、服务端与断点

- `POST /v1/mode/plan` 路由补齐，Plan 模式只规划、不执行写操作。
- 正常回合收尾调用 `task_checkpoint.finish_current(..., "done")`，断点不再永远停在 `running`；中断/异常/交棒路径仍保留续接。
- `mark_status()` 从「全仓零调用」变成正常收尾有调用。

## 五、测试与 CI

新增：

- `tests/tui_terminal_adapter_test.py`：能力/profile/覆盖/ANSI/dumb/legacy/服务/注册表/鼠标/resize/InputState/平台导入深度；
- `tests/tui_terminal_matrix_test.py`：wt/conhost/kitty/tmux/termux/dumb 六 profile 生命周期；
- `tests/tui_dialog_contract_test.py`：20 种对话框渲染/Esc/筛选点击/条目点击/搜索过滤；
- `tests/tui_button_audit.py`：composer/footer 按钮点击有可观察后果；
- `tests/tui_platform_guard_test.py`：交互层不得重新引入平台专用调用；
- `tests/tui_perf_test.py`：100×30 / 40×12 纯渲染性能闸（本机实测约 2.1ms / 0.5ms）；
- `tests/version_consistency_test.py`：版本位四处同步；
- `scripts/tui_posix_pty_smoke.py` + CI `posix-pty`（informational，未本地验证）。

本机通过：TUI 全套、`compact_noise_test`、`compileall`、Windows 真 ConPTY 冒烟。

## 六、版本位

本版四处同步为 `0.34.2`：

- `pyproject.toml`
- `xlly_harness/__init__.py`
- `xlly_harness/cli/tui_app.py` 的 `VERSION`
- `xlly_harness/tools/files.py` 的 `_BAK_TAG`

## 七、本版**没有**完成

- 0.35 的入口矩阵、149 路由契约、WebUI 单一官方、TUI 完全拆模块；
- Linux/macOS/Termux 真 PTY/真机验证；
- 旧 `Terminal` 完全移除（当前只做兼容 fallback）；
- Phase 3/4 的无障碍、主题 golden、全菜单 CI 门禁。

## 八、复核命令

```bash
python tests/version_consistency_test.py
python tests/tui_app_test.py
python tests/tui_render_test.py
python tests/tui_terminal_adapter_test.py
python tests/tui_terminal_matrix_test.py
python tests/tui_dialog_contract_test.py
python tests/tui_button_audit.py
python tests/tui_platform_guard_test.py
python tests/tui_perf_test.py
python tests/compact_noise_test.py
python scripts/tui_pty_smoke.py
```

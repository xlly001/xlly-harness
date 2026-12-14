# Linux 自主桌面操作能力清单

> 生成：2026-10-02　状态：**待确认后开发**
> 环境备注：本清单在 Windows 端编写；Linux 桌面工具**只能在桌面 Linux 实测**，
> 不可在 Termux 验证（指令明确要求）。

标注说明
- **优先级**：P0 必做（MVP） / P1 重要 / P2 增强
- **风险**：低 / 中 / 高（高风险 = 需要二次确认或 sudo）
- **X11/Wayland**：✓ 可用 / △ 受限 / ✗ 不可用

---

## A 类：桌面基础操作

| # | 功能 | 优先级 | 依赖 | 风险 | X11 | Wayland |
|---|---|---|---|---|---|---|
| A1 | 鼠标移动/点击/右键/拖拽/滚轮 | P0 | xdotool（X11）/ pyautogui | 中 | ✓ | △ 需 ydotool(root) |
| A2 | 键盘输入/组合键/快捷键 | P0 | xdotool / ydotool / wtype | 中 | ✓ | △ wtype 仅键盘 |
| A3 | 截图（全屏/区域/窗口） | P0 | X11: scrot/maim/import<br>Wayland: grim/gnome-screenshot | 低 | ✓ | ✓ |
| A4 | 屏幕识别 OCR | P1 | pytesseract（轻）/ PaddleOCR（准） | 低 | ✓ | ✓ |
| A5 | 屏幕识别 模板匹配 | P1 | opencv-python + numpy | 低 | ✓ | ✓ |
| A6 | 剪贴板读写 | P0 | X11: xclip/xsel<br>Wayland: wl-clipboard | 低 | ✓ | ✓ |
| A7 | 窗口枚举/激活/最小化 | P0 | X11: wmctrl + xdotool<br>GNOME: gdbus<br>KDE: qdbus | 中 | ✓ | △ 接口差异大 |
| A8 | 系统信息（CPU/内存/磁盘） | P0 | psutil（跨平台） | 低 | ✓ | ✓ |
| A9 | 电源控制（关机/重启/挂起） | P2 | systemctl / loginctl | **高** | ✓ | ✓ |
| A10 | 音量控制 | P1 | amixer / pactl / wpctl | 低 | ✓ | ✓ |

---

## B 类：应用操作

| # | 功能 | 优先级 | 依赖 | 风险 | X11 | Wayland |
|---|---|---|---|---|---|---|
| B1 | 启动应用 | P0 | subprocess / gtk-launch / .desktop 解析 | 中 | ✓ | ✓ |
| B2 | 关闭应用 | P0 | pkill / psutil | 中 | ✓ | ✓ |
| B3 | 进程管理（列表/查找/结束） | P0 | psutil | 中 | ✓ | ✓ |
| B4 | 应用自动化（D-Bus 调用） | P1 | dbus-send / pydbus | 中 | ✓ | ✓ |
| B5 | 无障碍接口（AT-SPI） | P2 | pyatspi（GNOME 走此路更稳） | 中 | △ | ✓ 更好 |
| B6 | 文件对话框操控 | P2 | zenity(GNOME) / kdialog(KDE) | 低 | ✓ | ✓ |
| B7 | 桌面通知 | P0 | notify-send / D-Bus | 低 | ✓ | ✓ |

---

## C 类：浏览器操控

| # | 功能 | 优先级 | 依赖 | 风险 | 备注 |
|---|---|---|---|---|---|
| C1 | 启动浏览器（Chrome/Firefox/Chromium） | P0 | subprocess + .desktop | 低 | 三内核都要能识别 |
| C2 | 网页导航 | P0 | **playwright**（推荐） | 低 | 比 Selenium 稳、自带等待 |
| C3 | 元素操作（点击/输入/选择） | P0 | playwright | 中 | 表单自动填写靠它 |
| C4 | 数据抓取 | P1 | playwright + 现有 web_read 融合 | 低 | 优先用已有工具，避免重复 |
| C5 | 多标签管理 | P1 | playwright contexts | 低 | 每个任务一个 context |
| C6 | 持久化登录态 | P1 | playwright storage_state | 中 | 存到 `data/browser/` |
| C7 | Headless 模式 | P0 | playwright headless | 低 | 无桌面服务器的唯一选项 |

> Playwright 是额外第三方依赖，与项目「零依赖」铁律冲突——需按
> 「可选增强层」处理（同 textual / pywinauto 的做法：没装就降级，不阻塞核心）。
>
> [2026-10-04 更正] 这里原先把 fastapi 也列为范例，但 fastapi 已随 `webapp/`
> 删除、不再属于本项目依赖（见 `requirements.txt`）。可选增强的现存范例是
> **textual**（高级 TUI）与 **pywinauto**（Windows 控件操作）。

---

## D 类：自主决策与安全机制

| # | 功能 | 优先级 | 说明 |
|---|---|---|---|
| D1 | 任务规划 | P0 | 复用已有 emit_plan / goal_mode，不另起炉灶 |
| D2 | 工具选择 | P0 | 复用现有 registry / find_tools 按需解锁 |
| D3 | 状态感知（当前窗口/前台应用） | P0 | X11: xdotool getactivewindow；Wayland 受限 |
| D4 | 反馈闭环（截图→判断→再操作） | P1 | 这是"像人一样操作"的关键回路 |
| D5 | 异常恢复 | P1 | 每步之后校验状态，失败回退 |
| D6 | 人机协作（必要时问用户） | P0 | 复用现有 ask_user 机制 |
| D7 | 操作日志 | P0 | 全量落盘到 `~/.xlly_harness/logs/actions/` |
| D8 | 技能库沉淀 | P2 | 复用现有 skill_save |
| D9 | sudo 权限管理 | P0 | **禁止硬编码密码**；高-risk 走终端提示 |

---

## 安全红线（第四阶段硬要求）

| 规则 | 做法 |
|---|---|
| 高风险二次确认 | 关机/重启/删除/apt 装删/改系统配置，一律先问 |
| sudo 不硬编码 | 弹出终端让用户手输；或走 polkit / `sudo -A` 图形授权 |
| 操作日志 | 每条操作落 `~/.xlly_harness/logs/actions/YYYY-MM-DD.jsonl` |
| 紧急停止 | `pyautogui.FAILSAFE = True`（鼠标甩到左上角即中断） |
| 防死循环 | 单任务最大 **50 步 / 10 分钟**，到点强制收手 |
| 测试环境 | **禁止在 Termux 测试**；只能桌面 Linux |

---

## 依赖一览（均可选，缺失即降级）

| 用途 | 库/命令 | 必需性 |
|---|---|---|
| 桌面操作 | pyautogui、pynput、xdotool | 二选一 |
| 窗口 | python-xlib、wmctrl | 命令调用 |
| 截图 | Pillow + maim/scrot/grim | 命令调用 |
| OCR | pytesseract / PaddleOCR | 可选 |
| 浏览器 | playwright | 可选增强 |
| 系统 | psutil | 建议 |
| D-Bus | dbus-python / pydbus | 可选 |
| 通知 | notify-send | 命令调用 |

> 全部按「探测可用性 → 可用则注册工具 → 不可用则该工具不出现」的方式接入，
> 保证在没装任何依赖的机器上核心依然能跑（延续项目零依赖底线）。

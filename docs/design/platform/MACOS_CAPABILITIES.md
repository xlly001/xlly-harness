# macOS 自主桌面操作能力清单

> 生成：2026-10-02
> 说明：本清单为**设计产物**，未在此环境实测——当前机器是 Windows + Termux，无 macOS。
> 优先级：P0 必须先做（MVP）｜ P1 核心体验 ｜ P2 锦上添花
> 风险：L 低（可恢复）｜ M 中（影响面大）｜ H 高（不可逆/涉隐私/涉钱）

## 权限代号
- **AX** = 辅助功能（Accessibility）
- **SR** = 屏幕录制（Screen Recording）
- **AUTO** = 自动化（Automation，控制其他 App）
- **FDA** = 完全磁盘访问
- **无** = 不需要特殊权限

---

## A 类：桌面基础操作

| # | 功能 | 优先级 | 依赖 | 风险 | 权限 |
|---|---|---|---|---|---|
| A1 | 鼠标移动 / 点击 / 右键 / 拖拽 / 滚轮 | P0 | pyautogui 或 pyobjc(Quartz) | L | AX |
| A2 | 键盘输入文本 / 组合键（Cmd+C/V）/ 快捷键（Cmd+Tab） | P0 | pyautogui / pynput | L | AX |
| A3 | 屏幕截图：全屏 / 区域 / 窗口 | P0 | `screencapture` 系统命令 + Pillow | L | SR |
| A4 | 屏幕 OCR | P1 | macOS Vision 框架（pyobjc）优选；退路 pytesseract | L | SR（同截图） |
| A5 | 模板匹配（找图标/按钮坐标） | P1 | OpenCV(opencv-python) 或 Pillow | L | SR |
| A6 | 剪贴板读写 | P0 | `pbcopy` / `pbpaste`（零依赖） | L | 无 |
| A7 | 窗口枚举 / 激活 / 最小化 / 全屏 / 移动 | P1 | pyobjc(AppKit/Quartz) | L | AX |
| A8 | 系统信息（CPU/内存/磁盘/型号） | P1 | psutil + `system_profiler` | L | 无 |
| A9 | 音量 / 亮度控制 | P2 | `osascript` | L | AUTO |
| A10 | 电源：锁屏 / 休眠 / 重启 / 关机 | P2 | `osascript` / `pmset` | **H** | AUTO |

## B 类：应用操作

| # | 功能 | 优先级 | 依赖 | 风险 | 权限 |
|---|---|---|---|---|---|
| B1 | 启动应用（名称 / 路径 / Bundle ID） | P0 | `open -a` / `open -b` | L | 无 |
| B2 | 关闭应用（优雅 quit / 强杀） | P0 | `osascript` / `killall` | M | AUTO |
| B3 | 进程枚举与查杀 | P1 | psutil | M | 无 |
| B4 | AppleScript 执行 | P0 | `osascript -e` | M | AUTO |
| B5 | JXA（JavaScript for Automation） | P1 | `osascript -l JavaScript` | M | AUTO |
| B6 | 打开/保存对话框操控 | P2 | AX + 快捷键模拟 | M | AX |
| B7 | 多应用协同（切换 + 复制粘贴 + 传数据） | P1 | 上述组合 | M | AX+AUTO |
| B8 | 通知中心发通知 | P1 | `osascript display notification` | L | 无 |

## C 类：浏览器操控

| # | 功能 | 优先级 | 依赖 | 风险 | 权限 |
|---|---|---|---|---|---|
| C1 | 启动指定浏览器（Safari/Chrome/Firefox） | P0 | `open -a` | L | 无 |
| C2 | 网页导航（goto/back/forward） | P0 | Playwright（独立实例） | L | 无 |
| C3 | 元素点击 / 输入 / 截图 | P0 | Playwright | L | 无 |
| C4 | 数据抓取（文本/属性/HTML） | P0 | Playwright | L | 无 |
| C5 | 表单自动填写 | P1 | Playwright | M | 无 |
| C6 | 多标签管理 | P1 | Playwright | L | 无 |
| C7 | 持久化登录态（Cookies / LocalStorage） | P1 | Playwright storage_state | **M**（含凭据） | FDA 视路径 |

> 注：Playwright 走的是自己启动的浏览器实例，**不接管用户已开的浏览器**。
> 若必须操作"用户当前那个浏览器窗口"，得走 AppleScript（Safari/Chrome 支持有限且不稳），风险与难度都高，建议不做。

## D 类：自主决策与安全机制

| # | 功能 | 优先级 | 依赖 | 风险 | 权限 |
|---|---|---|---|---|---|
| D1 | 任务规划：目标 → 原子操作序列 | P0 | 复用现有 emit_plan / goal 模式 | L | 无 |
| D2 | 工具选择：按当前状态挑工具 | P0 | 复用现有工具注册表 | L | 无 |
| D3 | 状态感知：截图 + OCR + 窗口标题 | P0 | A3 + A4 + A7 | L | SR+AX |
| D4 | 反馈闭环：执行后验证（再截图比对） | P0 | A3 + A5 | L | SR |
| D5 | 异常恢复：弹窗/权限拒绝/元素找不到 | P0 | 各工具的错误分支 | M | — |
| D6 | 人机协作：高风险操作二次确认 | P0 | 复用现有 ask_user / 权限闸门 | L | 无 |
| D7 | 操作日志 + 截图回放 | P0 | 写 `~/.xlly_harness/logs/actions/` | L | 无 |
| D8 | 技能库：把成功序列存成 skill | P1 | 复用现有 skill_save | L | 无 |

---

## 落地建议（按优先级排）

**MVP（P0）**：A1 A2 A3 A6 A7 + B1 B2 B4 + C1~C4 + D1~D7
→ 能完成「打开某 App → 点几下 → 输入 → 截图确认 → 抓网页数据」这条闭环。

**第二批（P1）**：A4 A5 A8 + B3 B5 B7 B8 + C5~C7 + D8
→ 加上 OCR 与视觉定位，才能"看懂"界面，自主性上一个台阶。

**第三批（P2）**：A9 A10 + B6
→ 电源/音量/文件对话框，风险最高、收益最低，放最后。

## 依赖清单（全部非核心，装了才启用）

```
pyautogui        # 鼠标键盘（底层 pyobjc）
pyobjc-framework-Quartz   # 窗口/事件底层，比 pyautogui 更精确
pyobjc-framework-AppKit
pyobjc-framework-Vision   # 原生 OCR（优先，无需额外模型）
Pillow           # 图像处理
opencv-python    # 模板匹配
psutil           # 进程/系统信息
playwright       # 浏览器（还需 `playwright install chromium`）
pytesseract      # OCR 退路（需另装 tesseract）
```

**零依赖可用的部分**：`screencapture`（截图）、`pbcopy/pbpaste`（剪贴板）、`open`（启动应用）、`osascript`（AppleScript/通知/音量）——这些全是系统自带命令，**一个第三方库都不用装就能跑**，建议 MVP 优先用它们，把第三方依赖压到最低。

## 与项目铁律的关系

项目约定「零第三方依赖」。macOS 这套是**可选增强**，做法与 Textual / pywinauto 一致：
- 核心（清单里标"零依赖"的部分）用系统命令实现，不给核心加依赖
- 需要 pyobjc / playwright 的部分做成可选层，装了就启用，没装则**优雅降级并提示**

> [2026-10-04 更正] 原文写的是「与 FastAPI/Textual 一致」。fastapi 已随
> `webapp/` 删除、不再属于本项目依赖，故范例改为 **Textual**（高级 TUI）
> 与 **pywinauto**（Windows 控件操作）—— 这两个确实还在 `requirements.txt` 里。

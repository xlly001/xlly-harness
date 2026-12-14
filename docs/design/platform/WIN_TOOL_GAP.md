# 工具缺口分析报告

> 生成：2026-10-02　方法：`load_builtin()` 后遍历 `registry.TOOL_MAP`
> 实测：加载 66 个模块，**注册 312 个工具，失败 0 个**

---

## 一、结论先说

指令第三阶段列的 18 项 MVP 工具，**约八成已经存在**。真正缺的只有 3~4 项。
**建议：扩展已有工具包，而不是新建 `tools/windows/` 平行体系**——否则会出现两套鼠标、两套截图，
agent 面对重名工具会选错，维护也翻倍。

---

## 二、已具备清单（对照指令的 18 项）

| 指令要求 | 现有工具 | 状态 |
|---|---|---|
| 1 鼠标操作 | `mouse_control` | 有（需确认 Windows 实现） |
| 2 键盘输入 | `send_keys`、`key_event` | 有 |
| 3 屏幕截图 | `screen_capture`、`screenshot`、`vision_screenshot_analyze` | **有 3 个** |
| 4 窗口管理 | `window_list` | 有（能力待查） |
| 5 基类+注册 | `registry.py`（TOOL_MAP / set_baseline / lock 机制） | **有，且比 BaseTool 设计更完整** |
| 6 OCR | `image_ocr`、`vision_ocr` | 有 2 个 |
| 7 图像模板匹配 | —— | **缺** |
| 8 屏幕元素识别 | 部分（OCR 有，控件树无） | 半缺 |
| 9 浏览器操控 | `browser_ctl` | 有（能力待查） |
| 10 网页元素定位 | —— | 待查 |
| 11 剪贴板 | `clipboard_rw`、`termux_clipboard_get/set` | 有 3 个 |
| 12 系统通知 | `notify_send`、`termux_notify` | 有 |
| 13 进程管理 | `top_processes`、`sys_*` | 有 |
| 14 文件监控 | —— | **缺** |
| 15 屏幕感知模块 | 部分（截图 + OCR 可组合） | 半缺（缺编排） |
| 16 任务规划器 | `autopilot_plan`、`autopilot_run`、`autopilot_status` | **有** |
| 17 动作执行器 | `autopilot_run`（带验证参数） | **有** |
| 18 技能库 | `skill_*`（8 个工具） | **有** |

**额外的已有能力（指令没提但很有用）**：
- 设备互联：`pc_*`(9)、`pcrun_*`(9)、`adb_*`(5)、`smb_*`(4)、`devices_list`、`device_link`
- 安全：`safety/` 包（permission 分级、sentinel 风险判定、human-in-loop 已有雏形）
- 自主编排：`autopilot_*`(4)、`goal_mode`、`agents/`（Plan/Goal/Team 三模式已在）

---

## 三、真正缺失清单（建议开发）

| 优先级 | 缺口 | 建议实现 | 依赖 | 风险 |
|---|---|---|---|---|
| P1 | **图像模板匹配** | `opencv-python` 的 `matchTemplate` 封装成 `find_image_on_screen` | opencv-python | 低 |
| P1 | **桌面操作闭环** | 截图→定位→点击→再截图验证；复用现有截图/鼠标工具，只补"编排" | 无新依赖 | 中 |
| P2 | **控件树感知** | `pywinauto` 或 `uiautomation` 读 UIA 树，替代坐标点击 | pywinauto | 中 |
| P2 | **浏览器协议层** | 评估 `browser_ctl` 现状；不足则加 Playwright 适配 | playwright | 低 |
| P3 | **文件监控** | `watchdog` 封装 `watch_path` | watchdog | 低 |
| P3 | **屏幕元素识别** | OCR 结果 + 模板匹配融合成"可点击元素列表" | 无（自研） | 中 |

---

## 四、需要先查清的现有能力

以下工具**存在但实现未知**，直接决定要不要新写：
1. `mouse_control` —— 是 pyautogui 还是有 Windows 实现？在 Windows 上能用吗？
2. `screen_capture` / `screenshot` —— Windows 上走什么后端？
3. `window_list` —— 能激活/操作窗口，还是只能列？
4. `browser_ctl` —— 是什么原理（协议层 or 坐标）？覆盖面多大？
5. `send_keys` vs `key_event` —— 两者分工？

**建议：第二阶段设计前，先花一步把这些工具的源码读一遍**，避免重复开发。

---

## 五、与「零依赖」铁律的冲突提醒

指令要求引入 pyautogui / opencv / pytesseract / playwright / psutil / watchdog 等第三方库，
与本项目「**零第三方依赖**」铁律直接冲突。

建议沿用已验证过的方案（同 textual / pywinauto 那批）：
- 全部做成**可选层**：依赖装到 U 盘 `runtime/py-libs`，没装则工具自动隐藏
- 核心路径不受影响，U 盘插到没网的机器照常能跑基础功能
- 用 `os_compat` 收口平台差异，不散落

> [2026-10-04 更正] 原文说的是「同 fastapi/textual 那批」。fastapi 已随
> `webapp/` 删除、不再属于本项目依赖；这里指的其实一直是 **pywinauto/comtypes**
> 那一批（`requirements.txt` 里「控件级操作与录制」）。

---

## 六、下一步

按指令，第二阶段（架构设计）需要主人确认后再动手。人家建议的调整是：
**不新建平行的 `tools/windows/`，而是在现有 `tools/` 与 `capabilities/host/` 上做扩展**，
只新增 3~5 个真正缺失的工具 + 一个"桌面操作闭环"编排层。

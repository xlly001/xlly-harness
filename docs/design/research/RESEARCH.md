# RESEARCH：可移动 Agent 工作台（U 盘便携化）阶段 1 调研报告

> 生成：2026-10-01 · 阶段 1 产物 · 服务对象：boot/ 启动层 + Web/TUI 双模式 + MCU 串口适配
> 检索日期：2026-10-01，全部结论来自当日联网检索，非记忆推测。
> 环境：FAT32 OTG U 盘（无符号链接、无权限位），宿主可能是 Android Termux / Windows / Linux / macOS。

---

## 0. 检索方法

六个检索主题，各取前 5 条结果并阅读原文：

| # | 检索词 | 目的 |
|---|--------|------|
| 1 | termux TUI scroll region DECSTBM workaround 2026 | TUI 保底模式的滚动区域正确性 |
| 2 | xterm.js mobile keyboard visualViewport 2026 | Web 端手机键盘适配 |
| 3 | cross platform portable app device detection python 2026 | device_probe.py 探测依据 |
| 4 | PycoClaw ESP32 MicroPython agent framework | MCU 端 Agent 可行性对标 |
| 5 | PikaScript STM32 MicroPython lightweight 2026 | 低资源 MCU 运行时选型 |
| 6 | portable Python runtime USB drive embeddable windows 2026 | 各平台便携运行时获取方式 |

---

## 1. Termux TUI 与 DECSTBM（主题 1）

### 1.1 核心事实

- DECSTBM 语法 `ESC[T;Br`，参数 **1 基、含端点**：`ESC[2;23r` 表示第 2–23 行滚动，第 1、24 行钉死。`ESC[r` 复位为全屏。设置后**光标自动跳到滚动区左上角**（xterm-ctlseqs 引用）。
- 终端支持矩阵：xterm / Linux 控制台 / Terminal.app / iTerm2 / Windows Terminal / kitty / alacritty / WezTerm / Ghostty / GNOME / Konsole / tmux / screen 均支持；**cmd.exe / ConPTY 仅部分支持（partial）**。
- 经典陷阱「decstbm-persistent-no-reset」：TUI 崩溃后滚动区**不会自动消失**，用户 shell 会一直在 `[top..bottom]` 内滚动，直到有人发出 `ESC[r`。正确做法是把滚动区当 **try/finally 资源**：正常退出 + SIGINT/SIGTERM/SIGHUP 信号处理器里都必须发 `ESC[r`。
- FrankenTUI 的 inline 模式给出三种策略：
  - **A（DECSTBM）**：滚动区内滚日志，底部 UI 固定。省重绘，但「多路复用器对 margin 的处理不一致，退出/panic 必须复位」。
  - **B（Overlay Redraw）**：保存光标 → 清 UI 区 → 重绘 → 恢复光标。 Everywhere 可用（基线正确性）。
  - **C（Hybrid，默认）**：能力探测后自动在 A/B 间选择。
  - 这直接验证了本方案「探测失败 → 降级普通输出」的分层设计。
- portagenty 的 Termux 约束清单（TUI 保底必须遵守）：
  - 手机竖屏约 30–45 列，footer 提示按宽度三档降级（≥60 / ≥30 / <30 列）。
  - **不使用 Alt/Meta/Fn 组合键**；每个字母键操作都要有非字母回退（`↓` 对 `j`、`Home` 对 `g`）。
  - 流控 Ctrl+S 会冻结终端，需 Ctrl+Q 解冻——TUI 应主动关闭流控（`stty -ixon` 类操作）或文档化。
- 旁证：社区在手机上跑终端 Agent（Claude Code 等）的主流做法是 **tmux + SSH，Termux 只作传输层**；tmux 原生触摸滚动同样需要专门配置。印证「Termux 原生 TUI 体验差，Web 优先」的核心认知。

### 1.2 对设计的影响（写入阶段 2/3）

1. TUI 启动注入 `ESC[1;{rows-1}r`，输入框固定最后一行——可行，但**必须在信号处理器与 finally 中发 `ESC[r`**，否则崩溃后污染用户 shell。
2. 设置滚动区后光标会跳位，绘制输入框前要用 `ESC[s/ESC[u`（SCO 保存恢复）或 DECRQM 显式管理光标。
3. 需要能力探测：向 ConPTY/cmd.exe 环境降级为 Overlay Redraw（策略 B）或纯输出。
4. Termux 下 TUI 属保底：窄宽度适配（≥60/≥30/<30 三档提示）、禁用 Alt/Meta、提供 `q`/Esc 单键退出。

---

## 2. xterm.js 移动端键盘与 visualViewport（主题 2）

### 2.1 核心事实

三个 2026 年活跃项目（Codeman/aicodeman、terminalcat、OpenCode-TUI-Tunnel）提供了近乎完整的工程答案：

- **键盘高度检测**：iOS Safari 键盘弹出时缩小 visual viewport；监听 `window.visualViewport` 的 resize/scroll，重算 xterm 容器高度，让光标始终悬在键盘上沿。OpenCode-TUI-Tunnel 的经验：**visualViewport 是权威数据源，textarea focus/blur 只做临时再同步**。
- **本地回显（local echo）**：远程终端 200–300ms 输入延迟在手机上不可接受；Codeman 用「DOM 像素级本地回显」消除感知延迟。我们的 WS 链路（loopback，延迟低）可降低优先级，但高延迟场景要预留。
- **移动辅助键条（helper bar）**：手机键盘没有 Esc/Tab/Ctrl——提供一条 pill 键条：`Esc / Tab / Ctrl(粘滞) / Alt(粘滞) / 方向键 / Ctrl+C / Ctrl+D`。粘滞 Ctrl：点一次点亮，下一次按键消耗；点两次锁定；第三次释放。
- **iOS Safari 触摸吞噬 bug**：`-webkit-user-select: text` 开启时，手指落在内联 `SPAN` 上滑动会被 WebKit 文本交互启发式没收 `touchmove`（表现为滚动冻结）。修复：`.xterm-screen span { pointer-events: none; }`，触控目标提升到行级 DIV，长按复制不受影响（iOS 支持容器坐标选取）。
- **防下拉刷新断连**：终端区 `overscroll-behavior: contain`。
- **PWA 化**：manifest + `apple-mobile-web-app` meta，Add to Home Screen 后 standalone 模式；需处理 safe-area inset（刘海/小白条）与 44px 触摸目标。
- **WS 可靠性**：服务端 30s ping 清死连接；前端 visibility 探针（回到前台立即重连）；指数退避重连 1/2/4/8/16s、上限 5 次，避免死会话导致浏览器死循环。WebGL 渲染器在 tab 切换/休眠唤醒后需手动重绘（`fitAllManagersVisual` 类手法）。
- **多端订阅同一会话**：terminalcat 支持「多标签/多设备 subscribe 同一 tmux 会话」——印证「任一端输入、所有端实时看到」的广播模型技术上成立（WS 广播帧，非抢占）。
- **缩放**：双指捏合调 xterm 字号（钳制 10–24px），localStorage 持久化；浏览器级 zoom 在终端元素上用 `touch-action: pan-y` 抑制。

### 2.2 对设计的影响（写入阶段 3）

1. 用户给的键盘高度公式 `innerHeight - vv.height - vv.offsetTop` 与社区实践一致，保留；resize + scroll 双监听。
2. 布局固定 header + 滚动终端区 + 固定底部输入栏 + helper bar（Esc/Tab/粘滞 Ctrl/方向键）。
3. 必带四件套 CSS：`overscroll-behavior: contain`、`.xterm-screen span{pointer-events:none}`、safe-area padding、`touch-action: pan-y`。
4. WS 协议带心跳 + 指数退避重连 + 多端广播 session id（`/ws/terminal?session=<id>` 设计成立）。
5. @xterm/addon-fit 在 vv resize 后重新 fit；PWA manifest 一并交付。

---

## 3. 跨平台设备检测（主题 3）

### 3.1 核心事实

- CPython 官方平台矩阵：**Android 是 Tier 3 支持平台（PEP 738）**，iOS 同为 Tier 3（PEP 730）；Python 3.15 `platform` 文档已含 Android 识别接口（release / api_level 属性）。`sys.platform == 'linux'` 在 Termux 下同样成立，所以 **Termux 必须在 linux 分支内先判**。
- Termux 判别：环境变量 `$PREFIX` 形如 `/data/data/com.termux/files/usr`——`PREFIX 含 com.termux` 是事实标准判别法（无官方 API）。
- 硬件指纹（可选增强）：dmi-reader 证明「免 root 跨平台读硬件标识」可行（Linux 读 `/sys/class/dmi/id/`、Windows WMI、macOS `system_profiler`），但阶段 2 不需要，只作记录。
- 串口设备存在性探测：`/dev/ttyUSB*`、`/dev/ttyACM*`（Linux/Termux）、`COM*`（Windows）——glob 即可，无需依赖。

### 3.2 对设计的影响（阶段 2）

1. device_probe 顺序确认为：`XLLY_DEVICE` 环境变量 → `sys.platform`（win32/darwin）→ linux 内先判 Termux（`$PREFIX`）→ 再探 `/dev/ttyUSB*|ttyACM*` → linux_generic；无 TTY → 开系统终端再入。
2. 探测结果缓存于 `data/` 下，避免每次冷启动重复 fork/探测。
3. `get_preferred_mode()`：termux → `web`；桌面 → `tui`；检出串口芯片 → `serial`。与任务书一致。

---

## 4. PycoClaw 与 ESP32 MicroPython Agent（主题 4）

### 4.1 核心事实

- **PycoClaw 真实存在且活跃**（pycoclaw.com / github.com/jetpax/pycoclaw，固件诞生标记 2026.01.15）：MicroPython 实现的 OpenClaw 兼容 Agent，ESP32 上 ~2MB 固件、0.5W、双循环推理、递归工具调用、C 原生 SSE 流式、TF-IDF+向量混合记忆（SD 卡）、LVGL 触屏 UI、Telegram/Scripto Studio 多通道、**浏览器一键烧录（WebRTC/WebREPL）**、ScriptoHub 技能市场、Scripto Studio PWA 跨平台 IDE。
- OpenClaw 家族分工：MimiClaw（C，ESP32-C3 400KB SRAM，固件 <888KB，流式 JSON 解析器把内存压在 12KB 内）、ESP-Claw（ESP32-S3 8MB PSRAM，I2S 语音+TFLite）、**PycoClaw（MicroPython，脚本可热改、教育/原型友好）**、WireClaw（规则引擎叠加）。
- 结论修正一处预期：MCU 并非绝对跑不了 Agent——ESP32-S3（8MB PSRAM）+ PycoClaw 可以跑**完整 Agent 循环**；但那需要专用固件栈。STM32F103（20KB RAM）级别仍只能当被控端。

### 4.2 对设计的影响（阶段 4）

1. 本项目 mcu.py 定位「被控端」不变：主机 Agent 通过 mpremote/pyserial 推脚本，符合「5 分钟起步、零固件开发」的目标；PycoClaw 路线（刷专用固件让 MCU 自主跑 Agent）记入 **Out of Scope**，作为后续可选演进。
2. 通信通道优先级：USB 串口 REPL（mpremote）> WebREPL（无线，浏览器可直连，留接口不实现）。
3. PycoClaw 的「技能包热装、REPL 推送」模式值得借鉴：mcu.py 的 `upload/exec/read` 三原语设计与此同构。

---

## 5. PikaScript/PikaPython 与 STM32（主题 5）

### 5.1 核心事实

- **PikaPython**（曾名 PikaScript，pikasTech/pikascript，当前 v1.14.0，Gitee/GitHub 双仓）：零依赖零配置 Python 引擎，**Flash ≤64KB、RAM ≤4KB 可运行**（STM32G030C8、STM32F103C8 蓝板）；UART REPL 开箱即用；Rust 预编译器从 `.pyi` 自动生成 C 绑定；Keil/IAR/RT-Thread-Studio 支持；LVGL 绑定与 MicroPython API 兼容。
- **MicroPython v1.29.0**（2026-08-24 发布）：ESP32 移植更新至 IDF 5.5.2、支持 ESP32-H2；**mpremote 修复了 Windows Unicode 错误**（对本项目 Windows 宿主直推脚本直接相关）；新增 `c_module()` manifest 简化自定义构建；NCM USB 网络驱动。
- 选型结论：**ESP32（≥520KB RAM）→ MicroPython；STM32 低配（F103/G030，≤20KB RAM）→ PikaPython**。两者都提供 UART REPL，主机侧适配代码可以统一（REPL 协议一致），差异只在芯片能力。

### 5.2 对设计的影响（阶段 4）

1. mcu.toml 的 `target` 字段至少三值：`esp32` / `stm32_mp`（MicroPython 固件）/ `stm32_pika`（PikaPython 固件）；波特率默认 115200。
2. 上传/执行统一走 mpremote（`pip install mpremote` 独立包）；mpremote 缺失时降级 pyserial 手写 REPL 交互（Ctrl+A 进 raw REPL、`exec` 单行）。
3. Windows 宿主选 mpremote ≥1.29 配套版本，规避已修复的 Unicode bug。

---

## 6. 便携 Python 运行时（主题 6）

### 6.1 核实事实

| 平台 | 便携方案 | 要点 |
|------|----------|------|
| Windows | **WinPython dot**（2026-03 版，Python 3.13.15/3.14.7/3.15.0rc1，dot 仅 17–18MB） | 解压即用、不写注册表、可并存多份——官方定位明说支持 USB key |
| Windows | **官方 embeddable zip**（3.13.15 约 10.4MB / 3.14.7 同尺寸） | 为嵌入设计；默认禁 pip/site-packages，需解注释 `python3xx._pth` 里的 `import site` |
| Termux | `pkg install python` | Termux 官方仓库，无便携问题 |
| Linux/macOS | 系统 `python3` 优先 | 无 U 盘自带运行时的必要；缺失时提示安装（或后续引入单目录发行版，检索未覆盖，不展开） |

- WinPython「什么都不写、跑在文件夹里」模型 = 本项目 runtime_check.py 的验证样板。
- FAT32 约束提醒：**venv 依赖符号链接（Unix 端），FAT32 上不可用**——Windows 端 venv 用副本尚可，跨平台一律禁止把 venv 写进 U 盘；依赖隔离应走 `PYTHONPATH` 指向 U 盘内 `runtime/py-libs/` 目录（纯目录，FAT32 友好）。此条为设计推论，阶段 2 落地时实测验证。

### 6.2 对设计的影响（阶段 2）

1. runtime_check 逻辑：`sys.executable` 可用且 ≥3.10 → 直接用；Windows 且系统无 Python → 找 U 盘 `runtime/winpython/`（预置 dot 版）→ 都没有则给出下载指引（不自动下载，U 盘场景常离线）。
2. 所有子进程注入 `PYTHONHOME/PYTHONPATH` 相对路径 + `PYTHONUTF8=1`，Windows 另加 `chcp 65001`（任务书一致）。
3. 路径一律 `pathlib.Path` 相对化，禁止绝对路径（任务书硬约束，FAT32 挂载点各平台不同）。

---

## 7. 综合结论：对四阶段方案的确认与修正

| 原方案要点 | 调研结论 |
|-----------|----------|
| Termux 原生 TUI 体验差，Web 优先 | **确认**。社区主流就是绕开 Termux TUI；保底 TUI 需窄宽度/单键适配 |
| TUI 注入 DECSTBM + 光标保存恢复 | **确认，加两条硬要求**：finally+信号处理器必发 `ESC[r`；ConPTY 探测失败降级 Overlay 模式 |
| Web 端 visualViewport 键盘适配公式 | **确认**，并补：helper bar、span pointer-events 修复、overscroll-contain、WS 心跳+退避重连、多端广播可行 |
| MCU 跑不了完整 Agent，只当被控端 | **大体确认，边界修正**：ESP32-S3+PycoClaw 可跑完整 Agent（专用固件路线，本项目 Out of Scope）；本项目坚持 mpremote 推送模式 |
| STM32 走 PikaScript | **确认**：PikaPython 4KB RAM 可跑；ESP32 用 MicroPython；REPL 协议统一，mcu.py 一套代码两芯片 |
| U 盘便携 Python | **确认**：Windows 用 WinPython dot 或官方 embeddable（10–18MB）；FAT32 禁 venv，用 PYTHONPATH 隔离（阶段 2 实测） |

### 风险与待验证清单（带入后续阶段）

1. `ESC[s/ESC[u` 在 xterm 系是 SCO 保存、部分终端是 DECSLRR（CSI u），Termux 终端实现需实测——阶段 2 写探测。
2. mpremote 在 Termux 上对 `/dev/ttyUSB0` 的权限（Termux 无 root 需 `termux-usb` 中转）——阶段 4 实测，失败则文档化。
3. FAT32 上 PYTHONPATH 隔离的 pip 安装目标目录写权限——阶段 2 验证。
4. xterm.js 依赖需离线可用（U 盘场景常无网）：随 web build 产出到 `gateway/public/`，npm 包进 node_modules 提交——阶段 3 处理。

---

## 8. 资料来源

1. Common ANSI escape-code pitfalls · ansicode — https://ansicode.eversources.app/en/pitfalls （decstbm-persistent-no-reset、alt-screen 陷阱、信号处理器清理）
2. DECSTBM — Set Top/Bottom Margins · ansicode — https://ansicode.eversources.app/en/sequence/decstbm （1 基含端点、终端支持矩阵、ConPTY partial）
3. Screen Modes: Inline vs Alt-Screen · FrankenTUI — https://docs.frankentui.com/concepts/screen-modes （DECSTBM/Overlay/Hybrid 三策略与能力探测）
4. Termux + SSH · portagenty — https://cybersader.github.io/portagenty/getting-started/termux/ （Termux TUI 键位约束、窄宽度 footer 降级、流控冻结）
5. Codeman (aicodeman) README · npm — https://www.npmjs.com/package/aicodeman （移动端 xterm.js 本地回显、visualViewport、safe-area、44px 目标）
6. Mobile UX · terminalcat — https://terminalcat.anandsreekumar.com/mobile.html （visualViewport 键盘处理、helper bar 粘滞修饰键、长按动作单、PWA）
7. Features · terminalcat — https://terminalcat.anandsreekumar.com/features.html （多设备订阅同一会话、WS keepalive、文件传输）
8. OpenCode-TUI-Tunnel CHANGELOG — http://raw.githubusercontent.com/igovet/OpenCode-TUI-Tunnel/HEAD/CHANGELOG.md （visualViewport 权威源+focus/blur 再同步、指数退避重连、睡眠唤醒重绘）
9. terminal-lab pxterm 移动滚动优化提交 · Gitea — https://gitea.biboer.cn/gavin/terminal-lab/commit/5fbfdc651f （iOS SPAN 触摸吞噬 bug 与 pointer-events 修复）
10. PycoClaw 官网 — https://pycoclaw.com/ （MicroPython Agent 能力表、ScriptoHub/Studio、对比矩阵）
11. Introducing OpenClaw · claw-device.com — https://claw-device.com/blog/en/welcome/ （家族分工：MimiClaw/ESP-Claw/PycoClaw/WireClaw、12KB 流式解析）
12. PikaPython · Gitee — https://gitee.com/Lyon1998/pikapython （Flash≤64KB/RAM≤4KB、UART REPL、v1.14.0）
13. PikaScript · LVGL 官方文档 — https://lvgl.io/docs/open/9.2/integration/bindings/pikascript （与 MicroPython API 兼容、C 模块自动绑定）
14. MicroPython v1.29.0 ChangeLog — http://micropython.org/resources/micropython-ChangeLog.txt （mpremote Windows Unicode 修复、c_module、ESP32-H2）
15. MicroPython 官方文档 v1.28 PDF — http://docs.micropython.org/en/v1.28.0/micropython-docs.pdf （mpremote 命令、raw-paste 模式、mip 包管理）
16. WinPython 官网 — https://winpython.github.io/ （便携定位、dot 18MB、2026-03 版本线）
17. WinPython release archive — https://winpython.github.io/releases.html （dot/slim/dotf/slimf 命名与版本明细）
18. Python Releases for Windows · python.org — https://www.python.org/downloads/windows/ （embeddable package 各架构 zip、Python install manager）
19. Using Python on Windows · Python 3.15 docs — https://docs.python.org/3.15/using/windows.html （embeddable 定位与 _pth 机制、UTF-8 模式）
20. platform 模块 · Python 3.15 docs — https://docs.python.org/3.15/library/platform.html （Android 识别接口、PEP 738 Tier 3）

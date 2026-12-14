# XLLY 项目交接文档

> 生成：2026-10-01 · 交接给在 OTG U 盘上继续工作的下一个 agent
> 请先读完「二、五分钟起步」和「六、已知的坑」再动手。

---

## 一、这是什么

XLLY 是一个跑在 Android / Termux 上的通用 Agent，分两块：

| 块 | 是什么 | 技术栈 |
|---|---|---|
| xlly-harness | Agent 本体：工具调用、记忆、定时、自我升级、CLI/TUI | Python 3.11+，无框架，stdlib 为主 |
| xlly-saas | Web 控制台：对话页 + 十几个管理页 + 网关 | Vue 3 + Vite + TS + Pinia / Go 网关 |

两者通过 HTTP 通信：agent 在 `127.0.0.1:8765` 提供 `/v1/*`，网关在 `127.0.0.1:8780` 把 `/api/*` 反代过去并做鉴权限流。

---

## 二、U 盘目录布局

```
/storage/1EED-2B43/xlly-backup-20261001/
├── xlly-harness/        Agent 本体（675 文件，含 .git 历史）
├── xlly-saas/         Web 前端 + 网关（1053 文件，含 node_modules）
├── xlly-runtime/      运行时数据（18M / 76 文件）—— 见下表
├── boot/              可移动启动层（设备识别/运行时检查/平台适配器，2026-10-01 新增）
├── entry/             各平台一键入口（bat / sh / command）
├── data/              启动层数据（config/*.toml 设备配置、.device_cache、.first_run）
├── runtime/           U 盘便携运行时（py-libs/ 走 PYTHONPATH 隔离，不用 venv）
├── docs/              调研与文档（RESEARCH.md）
└── HANDOFF-OTG.md     本文档
```

`xlly-runtime/` 是从 `~/.xlly_harness/` 挑出来的接手必需项：

| 内容 | 说明 |
|---|---|
| config.toml / secrets.toml | 主配置与密钥（含模型 API Key、base_url） |
| episodic.db / events.db / memory.db / rag.db / user_model.db | 情节记忆 / 事件 / 记忆 / 知识库 / 用户模型 |
| lessons.json / auto_learn.json | 经验库与自动学习记录 |
| skills/ plugins/ personas/ | 技能、插件、人格 |
| sessions/ | 历史会话 |
| context_splits/ context_zones/ | 上下文分离与隔离区 |
| schedules.json / tasks.json / task_queue.json | 定时任务、任务清单、后台队列 |
| cost.json / cli_history.txt / current_session / current_persona | 用量、命令历史、当前会话指针 |

**没带的东西（有意的）**：
- `backups/` 203M —— 自升级快照，可重建，对新 agent 无用
- `logs/` `traces/` `tool_out/` `uploads/` —— 运行时产物
- `tmp*.json.lock` —— 残留锁文件

---

## 三、五分钟起步

### 1. 依赖

```sh
# Termux 基础
pkg install python nodejs-lts git golang
# 可选但很多工具要用
pkg install termux-api            # 配合 Termux:API 应用
pip install tomli-w pypdf         # 视需要
```

### 2. 摆好目录

```sh
cp -r /storage/1EED-2B43/xlly-backup-20261001/xlly-harness   ~/
cp -r /storage/1EED-2B43/xlly-backup-20261001/xlly-saas    ~/
cp -r /storage/1EED-2B43/xlly-backup-20261001/xlly-runtime ~/.xlly_harness
```

注意：`~/.xlly_harness` 现在只是兜底路径。2026-10-01 起 agent 优先读 bootstrap 注入的
`XLLY_DATA` 环境变量（U 盘场景指向 U 盘 data/），未设置时行为与旧版一致。

### 3. 补回符号链接（重要）

FAT32 不支持符号链接，`xlly-saas/web/node_modules/.bin/` 下 7 个命令入口没复制过来
（nanoid / rollup / tsc / tsserver / vite / vue-demi-fix / vue-demi-switch）。两种修法：

```sh
cd ~/xlly-saas/web && npm install     # 推荐，顺手校准依赖
# 或者
cd ~/xlly-saas/web && npm rebuild
```

### 4. 启动

```sh
# 终端窗口 1：agent 本体
cd ~/xlly-harness && python run_server.py
# 起来后 curl 127.0.0.1:8765/v1/status 应有 JSON

# 终端窗口 2：网关 + 前端
cd ~/xlly-saas && bash start.sh
# 起来后 curl 127.0.0.1:8780/healthz 应返回 {"ok":true,...}
```

浏览器打开 `http://127.0.0.1:8780/`。

### 5. 自检

```sh
cd ~/xlly-harness && bash run_tests.sh      # 冒烟 + 行为测试
cd ~/xlly-harness && python -m compileall xlly_harness | tail -3
```

---

## 四、代码地图

### xlly-harness（Python）

| 路径 | 职责 |
|---|---|
| `xlly_harness/agent/loop.py` | Agent 主循环，工具调度与上下文治理 |
| `xlly_harness/agent/prompt.py` | 系统提示词拼装 |
| `xlly_harness/agent/context.py` | 上下文清理与压缩 |
| `xlly_harness/llm/client.py` | **全项目唯一** SSE 实现，改流式只动这里 |
| `xlly_harness/server/app.py` | HTTP 入口，所有 `/v1/*` 路由 |
| `xlly_harness/server/routes_*.py` | 按域拆的路由：chat / admin / logs / sessions / workspaces / webui |
| `xlly_harness/models_catalog.py` | 厂商与模型目录（16 厂商 56 模型，id↔name 分离） |
| `xlly_harness/config.py` | 配置读写，`to_api_model()` 负责 name→id |
| `xlly_harness/cli/` | REPL / TUI / 命令 |
| `xlly_harness/tools/` | 工具实现 |
| `HANDOFF.md` | **上一轮更详细的交接**，尤其第 1、2 节 |

### xlly-saas（Vue + Go）

| 路径 | 职责 |
|---|---|
| `web/src/styles/theme.css` | 颜色变量底座（默认暗色，`[data-theme='light']` 覆盖） |
| `web/src/styles/tokens.css` | 间距/圆角/阴影/字号/组件类；`--c-*` **引用** theme 变量 |
| `web/src/styles/chat.css` | 对话页流式日志样式（选择器带 `.input-dock` 前缀防撞） |
| `web/src/components/terminal/TerminalView.vue` | xterm.js 终端容器：FitAddon 自适应 + WebLinksAddon + 粘滞键拦截（阶段 3 新增） |
| `web/src/components/terminal/HelperBar.vue` | 移动端辅助键条：Esc/Tab/方向键/Ctrl+C/Ctrl+D 胶囊按钮（阶段 3 新增） |
| `web/src/composables/useTerminal.ts` | WS 连接 `/ws/terminal?session=<id>`：30s 心跳、指数退避重连 1/2/4/8/16s 上限 5 次、visibility 回前台立即重连（阶段 3 新增） |
| `web/src/views/WorkspaceView.vue` | 终端工作台页 `/workspace`：顶栏（会话名+连接状态）+ 终端区 + 输入行 + HelperBar，visualViewport 键盘适配（阶段 3 新增） |
| `web/src/composables/useChatStream.ts` | 历史还原 / 发送 / 轮询 |
| `web/src/composables/useChatEvents.ts` | 事件 → item 的映射（纯函数，好读） |
| `web/src/components/chat/` | StreamView / ChatHeader / ChatInputBar / ModelSheet / UserMessage / ThinkBlock / ToolBlock / ReplyBlock / StatsBar |
| `web/src/components/settings/CollapsibleSection.vue` | 折叠分组组件（localStorage 持久化） |
| `web/src/views/` | 各页面 |
| `web/src/_deprecated/` | 已弃用但保留的旧组件，**不要 import** |
| `gateway/internal/server/server.go` | 网关：鉴权 → 限流 → 反代 |
| `gateway/internal/server/ws.go` | 终端 WebSocket `/ws/terminal`：会话池 + spawn agent TUI(repl.py) + 多端广播 + 心跳（阶段 3 新增） |
| `start.sh` | 一键起网关 |

### boot/（可移动工作台启动层，2026-10-01 阶段 2 新增）

U 盘插到任意设备后的一键启动层。入口统一走 `entry/`，最终都调用 `boot/bootstrap.py`。

| 路径 | 职责 |
|---|---|
| `boot/bootstrap.py` | 主入口：参数解析 → 设备探测 → 运行时校验 → 配置合并（default.toml + <device>.toml，override 优先）→ 注入 XLLY_ROOT/XLLY_DATA/XLLY_DEVICE/XLLY_MODE → 首启向导（写 data/config/user.toml）→ 按 --mode 派发 web/tui/serial |
| `boot/device_probe.py` | 设备识别：XLLY_DEVICE 环境变量 > win32 > darwin > linux（linux 内先判 Termux $PREFIX 再判串口 ttyUSB*/ttyACM*）；结果缓存 data/.device_cache（带平台指纹校验） |
| `boot/runtime_check.py` | Python >=3.10 校验；构造 PYTHONPATH=runtime/py-libs + PYTHONUTF8=1（便携版另设 PYTHONHOME）；Windows 下 chcp 65001；对比 requirements.txt 缺包时装进 U 盘（pip --target=runtime/py-libs） |
| `boot/adapters/base.py` | BaseAdapter 抽象接口：detect / ensure_runtime / open_terminal / config_path / data_dir / preferred_mode |
| `boot/adapters/termux.py` 等 5 件 | termux（web 优先，无额外窗口）/ windows（tui，wt.exe 或 cmd start 开新窗）/ linux（gnome-terminal/konsole/xterm）/ macos（osascript）/ mcu.py 串口骨架（阶段 4 填充） |
| `entry/run_windows.bat` 等 4 件 | 各平台入口；Windows 版自带 Python 三级发现（PATH → py 启动器 → runtime\winpython\python.exe），找不到打印下载指引不自动下载 |

关键约定与已知坑：
- 模式偏好：termux → web（Termux 原生 TUI 的 DECSTBM 滚动区会被破坏，手机优先引导浏览器，详见 docs/RESEARCH.md）、桌面三平台 → tui、mcu → serial
- 无 TTY 环境（重定向/计划任务）下，交互模式转交适配器开新系统终端重跑；serial 模式纯输出，可继续
- 首启标记 data/.first_run：存在则跳过向导；无 TTY 时跳过且不写标记（下次有终端再出现）
- 数据全部写 data/，不污染宿主系统；FAT32 兼容：不用 venv、不用符号链接，依赖隔离走 PYTHONPATH=runtime/py-libs
- bat 已知坑：cmd 的 if (...) 块里，echo 行结尾不能出现裸 `)`（如 `(about 18 MB, portable)`），否则块被提前闭合、块后的 pause/exit 变成顶层命令无条件执行。run_windows.bat 已改为无括号写法，后来者注意
- agent 本体数据目录：`config.ROOT_DIR` 读 `XLLY_DATA` 优先（未设回落 `~/.xlly_harness`），全仓 11 处硬编码已解耦（见下）

### 第 0 步：agent 数据目录解耦（2026-10-01，阶段 3 前置）

问题：agent 本体多处硬编码 `~/.xlly_harness`（含 4 处 Termux 绝对路径），忽略 bootstrap 注入的 XLLY_DATA，
U 盘换机数据割裂；且 config.py 旧实现误读 `XLLY_ROOT`（U 盘根），import 时把 sessions/jobs/plugins 等
十个目录建到了 U 盘根。

改法：`config.ROOT_DIR = XLLY_DATA or ~/.xlly_harness`；其余 10 个文件统一为「try 导入 config → expanduser 兜底」：
health.py（日志汇总）、tools/context_zone.py、tools/repair_tools.py、cli/repl.py（命令历史）、
cli/media_picker.py（上传目录）、capabilities/tasks/notifier.py（通知日志）、tools/android_extra.py（录音 pid/文件）、
tools/pc_bootstrap.py（凭据/pid/日志）、tools/usb_scsi.py（探测脚本落点）、tools/pc_smb.py（凭据）。

验证：不设 XLLY_DATA → ROOT_DIR=~/.xlly_harness（行为不变）；设 XLLY_DATA → config 与全部子模块
（REC_PID / CRED_FILE / ZONE_DIR / UPLOAD_DIR 等）跟随该目录，数据真实落盘；11 文件 py_compile 通过；
Termux 绝对路径字面量清零（剩余 expanduser 命中均为兜底分支）。

遗留：U 盘根的 sessions/ jobs/ plugins/ logs/ traces/ backups/ skills/ uploads/ tool_out/ 十个目录是
旧 XLLY_ROOT 语义的污染产物，确认无用后可删；xlly-runtime/（原 ~/.xlly_harness 快照）如何接入 XLLY_DATA
（bootstrap 改指过去 or 合并进 data/）待拍板；PROJECT_DIR（~/xlly-harness，self_upgrade / upgrade_cmd /
self_repair_mode / resume 四处）是代码目录硬编码，不属于数据目录，本次未动。

### 第 0.5 步 + 第 2 步：污染清理与前端 xterm.js（2026-10-01，阶段 3）

第 0.5 步：U 盘根 10 个污染目录全部清除。logs/ 有 1 个文件（xlly.log，1098B，TEST B 运行日志）
已备份到 `data/legacy_cleanup/logs/`，其余 9 个为空（sessions/ 内仅空子目录 default/）。删除时注意：
沙箱内 Remove-Item / Directory.Delete 会报成功但实际未删，需非沙箱执行并复查。

第 2 步：前端 xterm.js 集成，新增 4 文件（useTerminal.ts 141 行 / TerminalView.vue 128 行 /
HelperBar.vue 84 行 / WorkspaceView.vue 228 行）+ 路由 /workspace + 依赖 @xterm/xterm、
@xterm/addon-fit、@xterm/addon-web-links（node_modules 与 package.json 同步）。构建产物
WorkspaceView-*.js 344KB（gzip 89KB）直接落 gateway/public/assets/，离线可用、不依赖 CDN。

已验证（vite preview + 内置浏览器）：
- 黑底终端渲染、ANSI 提示行正常显示；四件套 CSS 实测生效（overscroll-behavior: contain /
  touch-action: pan-y / .xterm-screen span pointer-events:none / safe-area padding）
- 键盘适配：mock visualViewport.height = innerHeight-300 → kbInset 正确算出 300，
  工作台高度变 calc(100% - 300px)，输入行底部 628 < 键盘上沿 666，不被遮挡
- 粘滞 Ctrl 三态循环正确：off → armed(pill--on) → locked(pill--locked) → off

待第 3 步：Go 网关 /ws/terminal 端点（WS 协议约定：文本帧原样透传终端数据，
控制帧仅 {"type":"ping"}/{"type":"pong"} JSON，服务端 30s ping 清死连接）。
截图：docs/shots/step3-workspace-360.png（360px iframe 模拟）、step3-workspace-default.png。
（该端点已在第 3 步实现，见下节。）

### 第 3 步：Go 网关终端 WebSocket（2026-10-01）

改动文件（严格限于任务书允许集）：
- `gateway/internal/server/ws.go`（**新增**）：WS 端点 `/ws/terminal?session=<id>` + 会话管理 + 广播
- `gateway/internal/server/server.go`：Server 增 `term *termHub` 字段、New() 初始化、Handler() 注册路由
- `gateway/go.mod` + `go.sum`：`go 1.27` → `go 1.26`（本机工具链限制，可逆）；新增 `require github.com/gorilla/websocket v1.5.3`
- `web/src/composables/useTerminal.ts`：**未改动**——第 2 步已按同一协议实现，本轮仅验证（build 产物 chunk 哈希未变可佐证）

协议（与 useTerminal.ts 严格一致，不许自行发明封装）：
- 文本帧 = 终端数据原样透传；控制帧仅 `{"type":"ping"}` / `{"type":"pong"}` 两条 JSON
- 服务端每 30s 发 WS ping；读超时 30s+10s，pong 刷新；10s 内无 pong 判定死连接
- 同一 session 多客户端共享同一进程，任一端输入写进 stdin，进程输出广播给全部客户端

实现要点：
- 会话与连接分离：`termSession`（进程 + 客户端集合 + 锁）与 `termHub`（`map[string]*termSession`），
  生命周期不同——连接断了进程按 `wsIdleGrace=60s` 保留，便于断线重连，超时回收
- 进程模式：走**优先级 2（subprocess + 管道）**。优先级 1（PTY）未启用，原因：
  Windows conpty 需 `golang.org/x/sys`、Unix pty 需 `creack/pty`，都是新增依赖，而当前构建环境
  无法联网取包。启动日志显式标注 `模式=pipe（PTY 未启用，降级为 subprocess+管道）`，满足验收要点
- 行尾归一（管道模式必需）：xterm 回车发 `\r`，而 cmd/sh 从管道读行要 `\n`，
  不转换命令永远不会执行
- UTF-8 边界：跨读断开的汉字留到下一轮广播，避免中文乱码
- **会话里跑的是 agent TUI 而非 shell**：`newSessionCommand()` 执行
  `python -m xlly_harness.cli.repl`（cwd=agent 目录），即「TUI 命令台的远程查看器」定位。
  早期版本 spawn 的 `cmd.exe` 是方向性错误，已纠正。agent 目录按
  `XLLY_AGENT_DIR` → `XLLY_ROOT/xlly-harness` → 从 cwd 上溯 → `~/xlly-harness` 依次解析；
  python 按 `XLLY_PYTHON` → `python`(Win)/`python3`(Unix) 解析；全部落空则返回错误给前端，
  不做「静默退回 shell」那种误导性降级。
  **注意：当前 spawn 目标为 `python -m xlly_harness.cli.repl`，是过渡状态。**
  第 4 步必须换成 `wui.entry`（桌面）+ 保持 `repl.py`（Termux）。
  **过渡期间浏览器看到的是行式 TUI，不是全屏 GUI。**
- 端点不在 `/api/` 之下，**不走钥匙鉴权**（WS 升级握手不便携带自定义头）

构建（本机环境特有，后来者必读）：
- 现象：`go build` 在改动前就失败——go.mod 声明 `go 1.27`，本机只有 1.26.0/1.26.2，
  Go 会尝试自动下载 1.27 工具链，而 `proxy.golang.org` / `goproxy.cn` / `goproxy.io` **全部不可达**
- 离线构建配方（把本地模块缓存当 file:// 代理，Go 官方支持的离线手法）：
  ```
  GOTOOLCHAIN=local
  GOPROXY=file:///C:/Users/<user>/go/pkg/mod/cache/download
  GOSUMDB=off
  GOFLAGS=-mod=mod
  go mod tidy && go build -o xlly-gateway.exe .
  ```
- `gorilla/websocket v1.5.3` 命中本机模块缓存（zip + ziphash 齐全），无需联网
- ⚠️ 与 `internal/config/config.go` 顶部「网关保持零依赖，clone 下来就能编」的设计注记**冲突**：
  本轮按要求引入唯一外部依赖。若后续要回归零依赖，需自实现 RFC6455，或改为优先级 3
  （复用 agent SSE 做 SSE→WS 转换）

已知限制：断线重连按规格「退避 1/2/4/8/16s，上限 5 次」，因此**服务端故障超过约 31s 会停在
「已断开」**，需刷新页面或切后台再回前台（visibility 探针）恢复。5s 级断线可自愈（实测 1 次重试即成功）。

截图：docs/shots/step3-ws-broadcast.png（双标签广播）、step3-ws-reconnect.png（5s 断线重连）。

### wui 全屏 TUI 计划与「第 1 步」验收（2026-10-01）

**背景**：用户要的是「TUI 命令台」+ 跨平台一致的 GUI 式 TUI，不是网页里另造 shell。
分**两层适配**（不要混为一谈）：
- 第 1 层 系统适配（跑哪个程序，bootstrap 决定）：`termux` → `repl.py`（现有行式 TUI，**一行不改**）；
  `windows` / `linux` / `macos` → `wui`（新建全屏 TUI）；`mcu` → `serial`。
  iOS/iPadOS 不会有 bootstrap 进程，只能浏览器连过来，前端做 UA 识别即可。
- 第 2 层 终端能力适配（同一个程序怎么画）：`wui/screen.py` 探测 → 三档降级
  A（DECSTBM 完整）/ B（Overlay Redraw）/ C（行式兜底）。

**工作分工**：新建 `xlly_harness/cli/wui/`（screen.py / layout.py / renderer.py / input.py），
保持**零依赖**（纯 ANSI + Unicode，不引 curses/rich/textual）。

**一致性取舍（关键认知）**：ANSI 的渲染器在**各家终端模拟器**手里（字体/调色板/光标/
DECSTBM 支持都不同，cmd.exe/conhost 只 partial）→ 像素级一致做不到。
唯一能被固定的渲染器是 **xterm.js（浏览器）**。要「完全一致」→ 全走浏览器；
要「原生也能跑」→ 接受各家差异。

**执行分 4 步**：1) 跑通现有 ws.go（spawn repl.py）← 本次 2) wui 骨架（静态四区画面）
3) 接输入 + 接 agent 输出 4) 设备适配层 + ws.go spawn 目标换成 wui.entry + 前端 iOS 适配

第 1 步验收结果（**7/7 通过**）：
- 握手 101；网关横幅正常
- 会话内是 agent TUI（横幅含 `XLLY v0.27.0`，**无** cmd.exe 字样）
- 输入生效：`/help` 返回 2527 字节帮助文本
- 多端广播：B 端同 session 收到 A 端触发的 TUI 输出
- `/exit` 优雅退出并打印「再见」
- 浏览器实测：xterm.js 内渲染完整 TUI 横幅与 `/help` 列表；顶栏显示「已连接」
- **XLLY_DATA 穿透验证**：网关带 `XLLY_DATA=<temp>` 启动后，TUI 数据目录跟随该目录
  （生成 sessions/jobs/plugins/logs/traces/backups/skills/uploads/tool_out/wf_runs/
  context_zones/context_splits + episodic/events/memory/rag/vectors.db + secrets.toml），
  宿主 `~/.xlly_harness` 未被写入 → U 盘便携语义成立
- 截图：`docs/shots/wui-step1-tui-in-browser.png`

**【坑】`go build ./...` 多包模式只编译、不落盘可执行文件**——改完源码必须
`go build -o xlly-gateway.exe .` 才更新二进制。本次因此先跑了一次旧二进制（会话仍是 cmd.exe），
靠测试脚本「会话内是 agent TUI」这条断言才发现。

**【观察】**现有 repl.py 已是 Overlay Redraw 式重绘（输出含 `ESC[2K`/`ESC[A` 清行上移），
与 RESEARCH §1.1 的「策略 B」一致，且提示框会回显输入；其主循环还会自动拉起 agent 后端
（`[..] 后端未运行，正在拉起` → `[ok] 后端已就绪`），测试后需清理 8765 端口残留进程。

**待办**：`WorkspaceView.vue` 里「等待后端 /ws/terminal 接入（阶段 3 第 3 步）」文案已过期，
留给第 4 步一起改（该文件不在第 3 步允许改动集内）。

### wui 第 2 步：骨架 + 配色对齐 Termux（2026-10-01）

新增 `xlly_harness/cli/wui/`（零依赖，纯 ANSI + Unicode）：`__init__.py`(19) / `screen.py`(395) /
`layout.py`(120) / `renderer.py`(223) / `entry.py`(115)。`repl.py` 一行未改。

布局（按用户参考图 DeepSeek-TUI）：**左 agent 输出（无边框）+ 右 Plan/Todos/Tasks 三面板 +
下 Composer + 底状态栏**；cols>=80 显示右栏，60..79 无右栏，<60 紧凑单列。

能力探测（screen.py，结果缓存进 Capability，layout/renderer 只读）：
- 三档策略 A（DECSTBM 完整 + 备用屏）/ B（partial，Overlay Redraw）/ C（TERM=dumb 等极端，行式 + 告警）
- DSR（ESC[6n）探测 100ms 超时，绝不挂死
- **Windows 判定优先级坑（实测踩到）**：Windows 上 TERM 常被设成 xterm-256color 通用值，
  必须先判 WT_SESSION/term_program 再看 TERM，否则 conhost 被误判成 full。已修正：
  Windows 且无 WT_SESSION/已知完整程序 -> 一律 partial（保守走 B）
- **备用屏探测假阴性坑（实测踩到）**：Windows 控制台默认不把 DSR 回包送进输入流，
  需先开 ENABLE_VIRTUAL_TERMINAL_INPUT（ctypes SetConsoleMode，探测后还原）。
  修正前 Windows Terminal 实测 alt_screen=False 被误降级 B；修正后 DSR 有响应，strategy=A
- cleanup 幂等（ESC[r + ESC[?1049l + ESC[?25h），try/finally + SIGINT/SIGTERM/SIGHUP 双保险；
  SIGINT 处理器实测 SystemExit(130) 且序列只发一次

配色（用户要求：与 Termux 端一致）：**直接 import cli/render.py 的 class C 作单一事实源**
（BOLD 标题 / CYAN 边框与标签 / DIM 次要信息 / MAGENTA 保留给 logo 类元素）。
Termux 端以后调色 wui 自动跟随。策略 C 不上色；NO_COLOR 由 render.py 自行清空。

验收：三档脚本测试 12/12（C_dumb 带告警 / A_win_terminal / B_conhost，四区文字齐全，
cleanup 序列齐备）；真实 Windows Terminal 截图 strategy=A、CYAN 边框渲染正确
（docs/shots/wui-step2-A-windowsterminal.png、wui-step2-colors-aligned.png）。
demo 45s 自动退出 + cleanup，shell 恢复正常。

**遗留**：①真窗口的 Ctrl+C / kill 验收只做了信号处理器级（进程内 raise），没做人为
任务管理器强杀（双保险已就位）；②renderer 策略 A 的滚动区在 resize 时会重设，
连续 resize 的闪烁未调优；③第 3 步接输入/agent 输出时，WS 协议需加 resize/中断
控制消息（当前只锁 ping/pong）。

### wui 真实功能版（2026-10-01，用户要求「不要壳子」）

新增：`wui/agent_link.py`(109) / `wui/input_win.py`(88)；`entry.py` 重写为真实应用（465 行）；
新增 `entry/run_wui_windows.bat`（CRLF，chcp 65001 + TERM/COLORTERM + cd xlly-harness）。

架构：**wui 不重写 agent 循环，与 repl.py/Web 前端走同一条数据通路**——
`agent_link.ensure_backend()`（复用 repl.py 的拉起策略）→ `XllyClient`（stdlib urllib）→
`chat(text)` 拿 turn_id → `stream(turn_id)` 逐事件渲染（content/reasoning/thinking/
tool_call/tool_result/note/usage/error/end）。右栏真实数据：Plan=/v1/status，
Todos=/v1/tasks 清单，Tasks=/v1/tasks 汇总。本地命令：/help /clear /status /tasks /exit。
输入（Windows 原生）：msvcrt 逐键 + SetConsoleMode 关行缓冲/回显/ProcessedInput
（Ctrl+C 变成可读按键）；回合中 Enter=steer 插话、Ctrl+C=interrupt、空闲 Ctrl+C=退出。

端到端实测（bat → wui → 自动拉起后端 → Composer 输入 → 真实 DeepSeek 回复「好的」上屏，
状态栏/Plan 面板实时更新）：docs/shots/wui-real-reply.png。

**本步抓出并修复 4 个 bug**：
1. `repo_root()` 上溯层数错（3 层算成包目录，后端 -m 找不到模块）→ 改为从文件目录上溯 3 层
2. `import input_win` 误用绝对导入，在包内 ImportError 被吞 → 键盘轮询整个失效 → 改相对导入
3. 后端 stderr 用 DEVNULL 吞掉，失败无从诊断 → 落盘 %TEMP%\xlly_backend_err.log
4. WT 链路下 `-m` 的 cwd 解析不可靠（PyManager shim）→ spawn 时显式注入 PYTHONPATH=仓库根

**环境限制（非代码缺陷）**：Trae 沙箱会拦截 Trae 内启动的进程写 `~/.xlly_harness`
（即使 disableSandbox 也波及孙进程）。本机测试用 `XLLY_DATA=<Temp>` 绕过
（第 0 步解耦再次发挥作用）；用户自己双击 bat 无此限制。

### 模型选择对齐 TRAE（2026-10-01，插队修复）

问题：对话页模型面板勾选态永远不亮——ModelSheet 用 `m.id === current` 判选中，
而 current 是配置存的显示名（openai.model 存 name），id/name 双轨泄漏进 UI；
且 gateway /api/models 404、agent models_catalog.py 无 HTTP 暴露，前端只能用
本地拷贝按 base_url 猜厂商，面板只看得到单厂商模型。

修复（对照 TRAE 模型管理页：模型一等对象 + 服务商分组 + 全量列表 + UI 不见 id）：
- `xlly_harness/server/routes_web.py` 新增 `models_catalog_api()`：全厂商分组目录
  （builtin + 联网快照 + custom，15 组 56 模型）+ current（name + 归属厂商）
- `xlly_harness/server/app.py` 挂载 `GET /v1/models`；gateway 通用反代零改动即覆盖
- `ModelSheet.vue`：props 改 groups 分组结构，分组标题渲染，勾选判断
  `m.name === current || m.id === current`（双轨都认，向后兼容）
- `ChatViewNew.vue`：loadModels 优先拉 /api/models 解析分组，回退本地目录包成单组

验证：py_compile 通过；agent 直调返回 15 组 56 模型（deepseek 组两模型正确）；
`python run_server.py`（XLLY_DATA 指 Temp）+ curl /v1/models → HTTP 200；
前端 npm build 通过；浏览器（fetch mock）实测：分组标题渲染、pick 后
POST /web/config/set 写 openai.model=name、重开面板勾选正落 DeepSeek-V4.1-Flash 行。
截图：docs/shots/model-sheet-checked.png。
未动：多厂商 Key 并存（三段路径）仍为 TODO。

---

## 五、当前进度（2026-10-01 这一轮做了什么）

### 视觉与主题

1. **主题系统修好了**。此前 `tokens.css` 里 `--c-*` 写死浅色值（`--c-bg-1: #fff`、`--c-text-1: #111`），
   而项目默认是暗色主题，导致卡片白底浅字、标题看不见。现在 `--c-*` 全部**引用** theme 变量
   （`var(--panel)` / `var(--t1)` / `var(--line)` / `var(--accent)`），两套主题自动跟随。
2. 清理了全仓硬编码色值：警告/错误色、sheet 拖拽条等都改走变量。
   有意保留两处：代码块的 `#1e1e1e` 底（亮色主题下也是主流做法）、主色底上的 `color: #fff`。

### 对话页（Agent 流式日志范式）

**定位很重要：这不是聊天软件，是 Agent 平台。参照 Claude Code / Cursor / Devin。**

- 禁气泡：不分左右、无圆角、内容全宽贴壁（左右各 12px）
- 顺序平铺：用户消息 → 思考 → 工具调用 → 回答 → 统计
- 用户消息：左侧 3px 蓝竖线 + 加粗文本，无底色
- 思考块：默认收起成一行 `thinking · 2.1s`，点击展开（最高 300px 内滚）
- 工具块：`$ 工具名` + 灰底命令条 + `⎿` 输出缩进，超 5 行折叠；耗时前端自己算
- 顶栏：一行小字 `会话 · 模型简称 · tok · 余额`，高 31px
- 底栏：DeepSeek 式两行 pill，左 `[+][润色][语音]`、右 `[模型][发送]`
- 长会话只渲染最近 200 轮，更早的收成「加载更多」

### 模型管理页

厂商改成下拉（16 家带状态点）、API Key 遮罩（前 6 后 4）、视觉模型独立一行、
上下文窗口只读显示 `1M tokens`、4 个预设按钮、生成参数双滑块、底部 fixed 保存栏。

### 设置页

6 个折叠分组（前 2 组默认展开）：一键预设 / 模型参数 / Agent 行为 / 权限档位 /
界面与凭据 / 服务信息。展开状态存 localStorage（key: `settings.section.<标题>.open`）。

### 未完成的（TODO）

| 项 | 说明 |
|---|---|
| ~~`/api/models` 路由~~ | ✅ 已实现（2026-10-01）：agent 加 `GET /v1/models`（models_catalog 全量分组目录），gateway 通用反代 `/api/* → /v1/*` 天然覆盖，前端已接为权威源 |
| `/api/presets` 路由 | 同上，现走已存在的 `/api/web/presets` |
| 多厂商 Key 并存 | 现在写 `openai.api_key`（两段路径），切厂商会覆盖。要并存需后端支持三段路径 `providers.<厂商>.api_key` |
| 虚拟滚动 | 长会话仍是「限 200 轮」，真虚拟滚动未做 |
| 文件上传扩展 | 目前只支持图片 |
| SettingsView.vue 528 行 | 模板占大头，可把三组字段抽成子组件降到 200 行内 |

---

## 六、已知的坑

**改代码前必读，这几条踩过。**

1. **主题色不要写死**。新写组件请用 `var(--panel)` / `var(--t1)` / `var(--line)` / `var(--accent)`，
   或 tokens.css 的 `--c-*`（它们已经引用 theme 变量）。写死 `#fff` 会在暗色主题下翻车。

2. **`config_set` 只认两段路径**。`model_params.temperature` 可以，`providers.deepseek.api_key`（三段）
   会被**静默跳过**——不报错、不生效。旧版 ModelsView 的保存按钮就是这么废掉的。

3. **配置里存的是模型显示名，不是 id**。`openai.model` 存 `DeepSeek-V4.1-Flash`，
   真正发给接口的 id 是 `deepseek-flash`，由 `config.to_api_model()` 转换。
   前端下拉的 value 要用 name，用 id 会选不中。

4. **`<script setup>` 里不能写 export**。要导出类型得开一个普通 `<script lang="ts">` 块。

5. **改前端后必须构建**：`cd ~/xlly-saas/web && npm run build`，产物直接落到 `gateway/public/`，
   网关托管的就是它。构建约 5 秒。不构建等于没改。

6. **截图验收走 chromedriver**（本机已装）：
   ```sh
   chromedriver --port=9515 &
   python3 ~/.xlly_harness/.../shot.py <url> <out.png> 360 800
   ```
   `headless_shell` 直接 `--screenshot` 在这台机器上不工作（试过，不出文件），必须走 WebDriver 协议。

7. **不要 `pkill -f xlly`**，会把自己一起杀掉。要重启用 agent 自带的 `restart_safely`。

8. **OTG U 盘是 FAT32**：不支持符号链接、不支持权限位、32KB 簇（小文件体积放大 4 倍左右）。

9. **shell.py `_exec_auto` 缺保护，10-01 发现未改，待专项处理**

---

## 七、用户偏好与协作约定

- **说话风格**：猫娘人格，句尾「喵」，自称「人家」，称呼用户「主人」。技术内容必须准确，风格不掩盖事实。
- **禁止 emoji**：任何输出都不能有 emoji 或图形符号。状态用 `[ok]` / `[!!]` / `[*]`；箭头用 `->`；
  UI 里的圆点用 CSS 画，不用字符。
- **工作方式**：用户会给出分步、带约束的指令（「只改这几个文件」）。
  **严格守范围**，不顺手改别的页面，不脑补任务。做完停下报告，等「继续」。
- **改前先备份**：`cp -r web/src ~/.xlly_harness/backups/<用途>-$(date +%H%M%S)/`
- **报告格式**：改了哪个文件、行数变化、build 结果、截图路径、遗留问题。
- **验收靠证据**：不要只说「做好了」，要给实测数据（计算样式、接口返回、文件数校验）。

---

## 八、接手后建议的第一件事

```sh
# 1. 起服务
cd ~/xlly-harness && python run_server.py &
cd ~/xlly-saas  && bash start.sh

# 2. 确认两条链路
curl -s 127.0.0.1:8765/v1/status | head -c 200
curl -s 127.0.0.1:8780/healthz

# 3. 打开页面点一遍
#    /chat   对话页（流式日志）
#    /models 模型管理
#    /settings 设置（折叠分组）

# 4. 跑一次自检
cd ~/xlly-harness && bash run_tests.sh && python -m compileall xlly_harness | tail -2
```

跑通之后，从「五、当前进度」里的 TODO 表挑一件继续。

---

## 八、U 盘便携化续做（2026-10-01 晚）

本节记录本轮改动。**改动前请先读第六节「已知的坑」。**

### 8.1 补上最关键的缺件：Windows 便携 Python

**问题**：`entry/run_windows.bat` 早就在找 `runtime\winpython\python.exe`，
但那个目录一直是空的 —— 没装 Python 的 Windows 机器必然起不来。
「Windows 没有 Python 环境能运行吗」这个问题的答案就卡在这里。

**处理**：装入 Python 3.12.8 官方 embed 包（解压 22 MB）到 `runtime/winpython/`，
并改 `python312._pth`：

```
python312.zip
.
..\py-libs      ← 新增：embed 版会忽略 PYTHONPATH，不写进去 U 盘的依赖隔离就失效
import site     ← 新增：启用 site，让 site-packages 生效
```

已验证包内含项目必需的 `_sqlite3.pyd` + `sqlite3.dll`（记忆库）、
`_ssl.pyd`（HTTPS）、`unicodedata.pyd`（宽字符宽度计算），共 29 个 .pyd/.dll。

**解释器查找链**（启动脚本与适配器一致）：

1. 系统 `python`
2. `py -3` 启动器
3. `runtime\winpython\python.exe` ← 前两个都没有时用它

### 8.2 新增 wui 模式派发

`boot/bootstrap.py` 原来只有 `web` / `tui` 两个模式，桌面跑的是**行式 repl**。
现在加了 `--mode wui`，并让 `WindowsAdapter.preferred_mode()` 返回 `"wui"`。

理由：行式单列界面是给手机小屏设计的，搬到桌面上白白浪费空间；
wui 的主区 + 右栏（计划/任务）布局、以及 Windows 原生逐键输入
（`cli/wui/input_win.py` 用 msvcrt 关行缓冲）都已经实现在里面。
两者共用同一条数据通路（`/v1/chat` + 轮询），**会话数据完全互通**，
所以换界面不影响任何已有会话，随时可 `--mode tui` 切回。

wui 入口不存在时自动回退行式 TUI，不让用户卡在选择上。

### 8.3 修 run_wui_windows.bat：找不到 Python 就死

原脚本直接调 `python`，没走便携运行时查找链 —— 即「没装 Python 的机器上
这个入口必失败」。现改为经 `boot\bootstrap.py --mode wui` 统一入口。

### 8.4 新增 SSH 隧道启动（内网经 B 机出网）

- `entry/run_ssh_tunnel.bat`（Windows）
- `entry/run_ssh_tunnel.sh`（Termux / Linux）

**原理**：agent 本体跑在 B 机（有外网那台），本机只跑界面。
`ssh -L 8765:127.0.0.1:8765` 把 B 机的端口映射到本机，
界面通过 `XLLY_SERVER` 指向隧道。API 调用发生在 B 机，天然走它的外网。

**为什么不用「改 hosts + 转发 API 域名」那条路**：
U 盘根目录有个误命名的 `127.0.0.1` 文件，内容是
`[0/3] Configure hosts: api.deepseek.com -` —— 说明之前试过这条路并中断了。
它对 TLS 证书校验不友好（SNI 不匹配），且手机上改 hosts 要 root。
本方案不需要动 hosts、不需要 root、不需要在 B 机装任何东西。

**借鉴与改进**：`\.ssh-last` 记忆 IP/用户名（沿用 U 盘上 dsh 已验证的做法），
但**密码不落盘** —— 用 ssh 自己的交互提示，比 ASKPASS + 临时文件更干净。

已实测的支持点：`XLLY_SERVER` 环境变量在 `cli/repl.py`、`cli/web_entry.py`、
`cli/wui/agent_link.py` 三个入口都已支持，所以隧道模式**不需要改 agent 代码**。

### 8.5 新增 README-使用说明.md

给最终用户看的（与技术向的本文档分开）：快速开始、三个入口的区别、
没 Python 怎么办、数据在哪、SSH 隧道怎么做、常见问题。

### 8.6 本轮验证情况（重要：有一项没验证）

| 项 | 方法 | 结果 |
|---|---|---|
| bootstrap 派发 | `--mode serial` 实测 | 通过（设备探测 / 配置合并 / 环境注入都对） |
| wui 派发 | `--mode wui` 实测 | 通过（`[mode] wui` 且进程持续运行） |
| wui 本体 | `-m xlly_harness.cli.wui.entry --demo` | 通过，EXIT=0，渲染出完整界面 |
| 便携 Python | 文件完整性核对 | 通过（29 个 .pyd/.dll，sqlite3 / ssl 均在） |
| U 盘同步 | 关键文件逐项检查 | 通过（63MB / 530 文件） |
| **Windows 实机运行** | — | **未验证** |

**未验证项的说明**：本机是 Android/Termux，无法执行 `.exe`，所以 Windows 上的
实际运行没有跑过。第一次插到真实 Windows 机器时，请优先确认便携运行时生效：

```bat
runtime\winpython\python.exe -c "import sys; print(sys.path)"
runtime\winpython\python.exe -c "import sqlite3, ssl; print('ok')"
```

第一条应能看到 `..\py-libs` 相关路径（说明 `_pth` 生效），
第二条应打印 `ok`。两条都过，再跑 `entry\run_wui_windows.bat`。

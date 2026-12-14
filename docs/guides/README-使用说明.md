# XLLY 可移动 Agent — U 盘使用说明

插到任意电脑就能用的 AI agent。**不需要预先安装 Python** —— U 盘里自带便携运行时。

---

## 一、快速开始（Windows）

1. 把 U 盘插到电脑上
2. 打开 U 盘，进入 `entry` 文件夹
3. 双击 `run_wui_windows.bat`
4. 首次启动会问模型与 API Key，填一次即可（配置存在 U 盘 `data/` 里，跟着盘走）

> 【已更正 2026-11-08】下方 `entry/` 入口是**早期布局遗留**，其中 `run_wui_windows.bat` 指向 legacy WUI，不是官方推荐界面。
> 官方入口：Windows `启动-Windows.bat`（→ `launchers/start-windows.bat`）；macOS `启动-macOS.command`；Termux `启动-Termux.sh`。
> 官方三界面以 `docs/architecture/interfaces.md` 为准。本文表格保留原文，仅作历史参考。

### 三个入口怎么选

| 想干什么 | 双击 | 说明 |
|---|---|---|
| **全屏工作台**（推荐） | `entry\run_wui_windows.bat` | 主区对话 + 右栏计划/任务 + 状态栏，支持鼠标与快捷键 |
| **通用启动** | `entry\run_windows.bat` | 自动识别设备后启动；Windows 上默认也是全屏工作台 |
| **内网经 B 机出网** | `entry\run_ssh_tunnel.bat` | 见第四节 |

Linux / macOS：

```sh
bash entry/run_linux.sh          # Linux
bash entry/run_macos.command     # macOS
```

---

## 一·五、命令行子命令（不进界面，可被脚本调用）

在终端里直接跑（不进入交互界面），适合 CI、定时任务、手机快捷方式：

| 命令 | 作用 |
|---|---|
| `xlly run -p "任务"` | 非交互跑一轮，正文流式到 stdout |
| `xlly run --json -p "任务"` | 结束时输出一个 JSON（ok/status/text/usage/session/turn_id） |
| `xlly run --jsonl -p "任务"` | 一行一个事件（turn / tool / content / end） |
| `xlly run --resume last -p "继续"` | 续接最近会话（`--resume 名字` 指定已有会话） |
| `xlly sessions [--json]` | 列会话（当前带 `*`） |
| `xlly switch <名字>` | 切换后端当前会话（只切已有） |
| `xlly version` / `xlly help [命令]` | 版本 / 子命令用法 |

管道也行：`git diff | xlly run --json "review 这个改动"`。

退出码契约：`0` 成功 ｜ `2` 用法 ｜ `3` 后端不可用 ｜ `4` 任务失败/未结束 ｜ `130` 中断。
U 盘上如果没有全局 `xlly` 命令，用 `xlly-harness\xlly.bat run ...`（或 `launchers\xlly.cmd run ...`）。

---

## 二、没装 Python 能跑吗

**能。** U 盘里带了 Python 3.12 便携版（`runtime\winpython\`，22 MB），
解压即用、不写注册表、不改系统 PATH、不装任何服务。

启动脚本按这个顺序找解释器：

1. 系统里装好的 `python`
2. Windows 的 `py` 启动器（`py -3`）
3. **U 盘的 `runtime\winpython\python.exe`** ← 前两个都没有时用它

所以：装了 Python 的机器用它自己的；没装的，自动落到 U 盘那份。
两种情况都不需要额外操作。

> **两个 Windows 入口在这件事上不一样**（2026-10-13 实测核对，此前文档没说清）：
> - `entry\run_wui_windows.bat`（**推荐的全屏工作台**）：**系统 Python 优先**，顺序就是上面 1→2→3。
> - `entry\run_windows.bat`（通用启动）：**便携版优先**，先看 `runtime\winpython\python.exe`。
>
> 用哪个看你要什么：
> - 想"跟宿主环境一致、用宿主装好的依赖" → `run_wui_windows.bat`；
> - 想"换台机器行为完全一样、不被宿主的 Python 版本与依赖影响"（跨端同步、复现问题时）→ `run_windows.bat`。
> 两个入口共用同一份数据目录与会话，随时可以换着用。

> 便携版是官方 embed 包，已经改好 `python312._pth`：
> 加入了 `..\py-libs`（U 盘的依赖隔离目录）并启用 `import site`，
> 否则 embed 版会忽略 PYTHONPATH。

---

## 三、数据放在哪

全部在 U 盘内，**不污染宿主系统**：

```
data/          配置、设备覆盖（config/*.toml）、首次运行标记
data/config/   各设备的配置覆盖
xlly-harness/    agent 本体（代码）
runtime/       便携 Python + 依赖库（py-libs）
```

会话、记忆、密钥的位置由 `XLLY_DATA` 环境变量决定，
启动器会自动指向 U 盘的 `data/`。换一台电脑插上，会话都在。

---

## 四、没外网怎么办（SSH 隧道）

**场景**：本机在内网、上不了外网；但同一内网里有台 B 机能上外网。

**做法**：

1. **B 机**（有外网那台）：插上 U 盘，双击 `entry\run_windows.bat`，
   把 agent 跑起来（或者直接 `python run_server.py`）
2. **本机**：双击 `entry\run_ssh_tunnel.bat`
3. 按提示填 B 机的内网 IP 和登录用户名（会记住，下次免填）
4. 新弹出那个窗口会要求输入 B 机密码 —— **输完之后别关它，它就是隧道**
5. 本机界面照常用，所有模型调用都发生在 B 机，自然走 B 机的外网

**原理**：agent 本体在 B 机跑，本机只跑界面。
SSH 把 B 机的 8765 端口映射到本机的 127.0.0.1:8765，
界面通过 `XLLY_SERVER` 指向这个隧道。

Termux / Linux 上对应的脚本是 `entry/run_ssh_tunnel.sh`。

**排查清单**（隧道 30 秒还没通时）：

- B 机上 `curl 127.0.0.1:8765/v1/status` 有 JSON 吗（agent 起来了吗）
- 密码对不对（看隧道窗口的报错）
- B 机防火墙放行 22 端口了吗
- IP 填的是内网地址，不是 `127.0.0.1`

---

## 五、常见问题

**Q：双击 bat 一闪而过？**
说明前置检查没过。在 `entry` 目录里按住 Shift 右键 →「在此处打开 PowerShell」，
手动跑 `.\run_wui_windows.bat`，就能看到错误原文。

**Q：界面是乱码 / 花屏？**
脚本已经设了 `chcp 65001`（UTF-8）。若仍异常，
建议用 Windows Terminal（微软商店可装）而不是老的 conhost 窗口。

**Q：想用命令行界面而不是全屏工作台？**
```bat
runtime\winpython\python.exe boot\bootstrap.py --mode tui
```

**Q：U 盘拔了会不会留东西在电脑上？**
不会。写操作只发生在 U 盘内部。

---

## 六、目录结构

```
<U盘根>/
├── entry/             各平台一键入口（bat / sh / command）
├── boot/              启动层：设备探测 → 运行时校验 → 配置合并 → 派发
│   └── adapters/      各平台适配器（termux / windows / linux / macos / mcu）
├── runtime/
│   ├── winpython/     Windows 便携 Python（免安装）
│   └── py-libs/       依赖库隔离目录（走 PYTHONPATH，不用 venv）
├── data/              配置与随盘数据
├── docs/              调研与设计文档
├── xlly-harness/        agent 本体
└── HANDOFF-OTG.md     开发交接文档（改动前必读）
```

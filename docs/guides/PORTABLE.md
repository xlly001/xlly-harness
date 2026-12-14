# XLLY 便携部署（U 盘）指南

把整个目录拷进 U 盘，插到任意机器即可运行，无需安装、不污染目标机的 `~/.xlly_harness`。

> **[2026-10-04 更正]** 本文原先写着「本文所有参数均对照仓库代码核实」，但实测
> 有多处与代码不符。已逐条按实际布局更正（见 §1.2），无法在本机验证的
> Linux/macOS 运行时解析标注为「已知不一致，未修」（§1.3）。
>
> 这条更正本身就是教训：一份自称「已对照代码核实」的文档，比没有文档更容易
> 让人跳过验证 —— 便携运行时曾因此整整一轮没被发现根本跑不起来
> （详见 HANDOFF-OTG.md §8.7）。

## 1. 目录结构

**1.1 本 U 盘的实际布局**（以 `L:\xlly-portable\` 为例）

```
<U盘根>/
  boot/          便携启动层（设备探测 / 运行时校验 / 平台适配器）
  entry/         各平台一键入口（run_windows.bat / run_linux.sh / ...）
  xlly-harness/  agent 本体：xlly.bat、xlly.sh、xlly_harness/ 都在这一层
  xlly-saas/     Web 控制台（Vue 前端 + Go 网关）
  runtime/
    winpython/python.exe   Windows 便携运行时（官方 embed 包；本盘在用的就是这份）
    py-libs/               便携版读取的依赖目录（靠 python312._pth 里的 ..\py-libs）
  data/          配置、会话、记忆、技能、备份（跟着盘走）
  docs/          调研与交接文档
```

**1.2 与本文旧版描述的差异（逐条更正）**

| 旧文写的 | 实际 | 影响 |
|---|---|---|
| `runtime/win/python.exe` | `runtime/winpython/python.exe` | 全部启动器与 `boot/adapters/windows.py:23` 找的都是 `winpython`；按旧文放会「找不到 Python」 |
| `runtime/linux/bin/python3` | 本盘没有 | Linux/macOS 适配器只用系统 `python3`（见 §1.3） |
| `portable.flag` | 本盘没有 | 便携判定回落到「旁边有 `data/`」，功能正常，不需要它 |
| `SYNC_MANIFEST.txt` / `README.txt` | 本盘没有 | 那是 `scripts/xlly_sync.py --zip --portable` 打包 zip 时才生成的 |
| `xlly.sh` / `xlly.bat` 在盘根 | 在 `xlly-harness/` 里 | 盘根入口是 `启动-Windows.bat`、`entry/run_*.bat`、`xlly2.bat` |

**1.3 运行时目录口径（Windows 已对齐；Linux/macOS 仍未接）**

**2026-10-17 已修（Windows，本机实测）**：`scripts/fetch_runtime.py` 现在
按盘根解析（`<盘根>\xlly-harness\scripts\` → `<盘根>\runtime\`），并把
`--win` 的落点改成 `runtime\winpython`，与所有 Windows 启动器/适配器一致；
解包后还会幂等补 `python3XX._pth` 的 `..\py-libs` 与
`..\..\xlly-harness`（否则官方 embed 包能启动但 import 不到本包）。
实测 `python scripts/fetch_runtime.py --check` 能看到盘根
`runtime\winpython`（`python.exe` 在）。

仍未修（本机无法验证，不冒充验过）：

- `boot/adapters/linux.py:28` 与 `macos.py:17` 只用 `shutil.which("python3")`
  → **`--linux` / macOS 抓下来的运行时不会被使用**。
- Linux/macOS 侧接入时请先补适配器探针，再在真机跑一遍启动链。

本盘在用的 Windows 运行时仍是手工装的官方 embed 包（HANDOFF-OTG §8.1）；
`fetch_runtime --win` 现在下出来的新运行时与它同布局，可互换。

## 2. 打包 zip 时的布局（本节描述 `xlly_sync.py --zip --portable` 的产物）

```
<U盘根>/
  xlly.sh            Linux / macOS / Termux 启动脚本
  xlly.bat           Windows 启动脚本
  xlly_harness/      程序主体（Python 包）
  data/              运行数据（日志、上传、缓存）
  runtime/           盘上自带的 Python（可选，见 §4）
  README.txt         打包时生成的简要说明
  SYNC_MANIFEST.txt  打包清单（baseline / files / time / portable）
  portable.flag      便携标记（可选，强制便携模式）
```

注意「xlly_harness/ 铺在盘根」是这一种打包形态；§1.1 描述的是本 U 盘的实际
形态（`xlly-harness/` 作为一层子目录）。两者启动脚本的相对路径不同，别混用。


## 3. `data/` 的作用

便携判定在 `xlly_harness/boot/bootstrap.py` 的 `is_portable()`：**只要项目根旁存在 `portable.flag` 或 `data/` 目录，即视为便携模式**，`data_dir()` 返回 `<root>/data`，`ensure_env()` 把它写进环境变量 `XLLY_DATA`。否则数据回落 `~/.xlly_harness`。

- 判定顺序：标记文件优先，其次看 `data/` 是否存在。
- `ensure_env()` 只在 `XLLY_DATA` 未设置时才写入，尊重显式配置。
- `ensure_env()` 同时 `setdefault("PYTHONDONTWRITEBYTECODE", "1")`——FAT32 上不写 `__pycache__`。
- `data/` 可整体删除，程序会自行重建。
- 首个运行步骤遇到 `data/` 不存在时，可先建一个空 `portable.flag` 自举。

## 4. 用 fetch_runtime.py 抓自带 Python

`scripts/fetch_runtime.py` 把便携运行时下到 `runtime/`，让裸机（没装 Python）也能跑。

| 参数 | 作用 |
|------|------|
| （不带） | 按当前主机平台抓 |
| `--all` | win + linux-x86_64 + linux-aarch64 都抓（约 60MB） |
| `--win` | 只抓 Windows（python.org embeddable） |
| `--linux` | 只抓 linux-x86_64 |
| `--check` | 只看现状，不下载 |
| `--force` | 已存在也重下 |

下载版本 `PY_VER = 3.12.7`，落盘位置：`runtime/win`（`python.exe`）、`runtime/linux`（`bin/python3`）。仅用标准库 `urllib`，无第三方依赖。示例：

```
python scripts/fetch_runtime.py --all
python scripts/fetch_runtime.py --check
```

注：`fetch_runtime.py` 只覆盖 win / linux 两种；macOS 无内置下载源，需用系统 Python。

## 5. xlly.sh 与 xlly.bat

两者都只做一件事：找解释器 → 起 `xlly_harness.boot.bootstrap`，UI 与数据目录交给 bootstrap 判断。

**xlly.sh（Linux/macOS/Termux）**
1. `cd` 到脚本所在目录。
2. 找解释器，顺序：`./runtime/linux/bin/python3`（先真跑一句 `-c pass` 验证）→ 系统 `python3`/`python`（要求版本 ≥ 3.10）。
3. 设 `PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8`。
4. `XLLY_DATA` 兜底：有 `./data` 或 `./portable.flag` 则指 `$(pwd)/data`，否则 `$HOME/.xlly_harness`。
5. `exec "$PY" -m xlly_harness.boot.bootstrap "$@"`。首次可能要 `chmod +x xlly.sh`。

**xlly.bat（Windows）**
1. `chcp 65001`，设 `PYTHONUTF8/PYTHONIOENCODING`。
2. `XLLY_DATA` 默认 `%USERPROFILE%\.xlly_harness`（已定义则不覆盖）。
3. 找解释器：`runtime\win\python.exe` → `where python`。
4. `"%XLLY_PY%" -m xlly_harness.boot.bootstrap`，失败会 pause。

**bootstrap 支持的入口参数**：`--ui repl|wui`（显式指定 UI，等价环境变量 `XLLY_UI`），`--portable-info`（打印项目根/便携模式/数据目录/解释器来源/运行时目录/Termux/wui 可用性）。解释器也可用环境变量 `XLLY_PYTHON` 指定。

## 6. 打包便携包

`scripts/xlly_sync.py --zip --portable`：`--portable` 会自动强制全量（等同 `--all`），在 zip 根写入 `xlly.sh`/`xlly.bat`/`README.txt`/`SYNC_MANIFEST.txt`，并建 `data/.keep` + `data/README.txt`。`EXCLUDE_DIRS`（`.git`/`__pycache__`/`.wrap_backup`/`node_modules`/`.selftest`/`runtime`）与 `EXCLUDE_EXT`（`.pyc/.pyo/.log/.zip`）永不打包。可用 `--out` 指定输出路径。

## 7. FAT32 注意事项

- **不写字节码**：bootstrap 已设 `PYTHONDONTWRITEBYTECODE=1`；打包也排除 `__pycache__`。FAT32 上零碎文件多会拖慢启动。
- **单文件 4GB 上限 / 无 Unix 权限位**：`xlly.sh` 的可执行位在 FAT32 上不保留，需每次 `chmod +x` 或 `bash xlly.sh`。
- **符号链接**：FAT32 不支持，勿依赖软链。
- **编码**：两脚本与 bootstrap 均强制 UTF-8，避免中文路径/输出乱码。**例外**：Windows 的 `.bat` 一律以 **GBK** 保存（CMD 按系统代码页解析批处理，存 UTF-8 会把中文当乱码甚至当命令执行）。
- **架构匹配**：`xlly.sh` 会实跑验证自带解释器；x86 盘插 ARM 机、或 Termux（Bionic）用 glibc 构建会「文件在但跑不起来」。bootstrap 的 `_platform_tag()` 把 android 与 linux 分开。
- **需可写**：`data/` 必须可写，别放只读介质。

### 7.1 Windows embed 运行时的 `._pth` 是硬前提（踩过，务必先读）

官方 embed 包一旦带 `runtime/winpython/python312._pth`，**`sys.path` 完全由该文件
决定** —— 脚本所在目录、cwd、`PYTHONPATH` 一律被忽略。所以：
`boot/runtime_check.py` 里拼的 `PYTHONPATH=runtime/py-libs` 对 embed 版是**无效的**，
依赖目录必须写进 `._pth`。

正确内容（`..` 相对 `runtime/winpython/`）：

```
python312.zip
.
..\py-libs
..\..\xlly-harness      <- 缺这一行，便携版就 import 不到 agent 包
import site
```

漏掉最后一行仓库根会怎样：运行时**能启动**，但
`run_server.py` 与 `-m xlly_harness.cli.repl` 全部 `ModuleNotFoundError`。
2026-10-04 之前本盘就是这个状态 —— 「插上没装 Python 的机器也能跑」整个卖点
是空的，而 HANDOFF-OTG 只把它记成「Windows 实机运行未验证」。详见 §8.7。

自检（改完 `._pth` 后必跑）：

```bat
runtime\winpython\python.exe -c "import xlly_harness; print('ok')"
```

`boot/runtime_check.py` 现在会在启动时自动做这个探测（`agent_import_probe`），
失败会直接报出上面这段修法，不再静默。

## 8. 常见故障排查

```
# 1) 看解释器与便携判定
python -m xlly_harness.boot.bootstrap --portable-info
# 或 ./xlly.sh --portable-info

# 2) 看运行时现状（不下载）
python scripts/fetch_runtime.py --check

# 3) 便携版能不能 import 到 agent 包（最容易静默失效的一环）
runtime\winpython\python.exe -c "import sys; print(sys.path); import xlly_harness"
```

| 现象 | 原因与处理 |
|------|-----------|
| `找不到 Python 3.10+` | 无自带运行时且系统无 Python；跑 `fetch_runtime.py`，或装 Python ≥3.10 |
| 自带解释器「文件在但报错」 | 架构/libc 不匹配（如 Termux 用 glibc 构建）；改用平台匹配的 runtime 或系统 Python |
| 便携版能启动但 `ModuleNotFoundError: xlly_harness` | `python312._pth` 缺 `..\..\xlly-harness`，见 §7.1 |
| 数据写进了 `~/.xlly_harness` | 未进入便携模式；确认存在 `data/` 或 `portable.flag` |
| `ImportError` | 包不完整；用 `xlly_sync.py --zip --portable` 重新生成 |
| 脚本无法执行 | FAT32 丢了执行位；`chmod +x xlly.sh` 或 `bash xlly.sh` |
| 下载失败 | 按 `fetch_runtime.py` 打印的 URL 手动下载，放到该脚本实际使用的目录（注意 §1.3 的目录名不一致） |

## 9. 全安装与从 U 盘启动（**2026-10-15 实测通过**）

本节全部结论都是在本盘（`C:\xlly\xlly-portable`）上**真跑出来**的，不是推导。

### 9.1 启动路径（Windows，三选一，都走同一条链）

```
启动-Windows.bat  ──►  xlly-harness\xlly.bat  ──┬─► 菜单 3) Web 工作台
launchers\xlly-web.cmd ─────────────────────────┘        │
                                                          ▼
                                            xlly-harness\xlly_web.bat
                                                          │
                                                          ▼
                              xlly-saas\gateway\start-windows.bat
                                   ├─ 用盘上 runtime\winpython\python.exe 起 agent（8765）
                                   │    XLLY_DATA=<盘根>\data，XLLY_PORT=8765
                                   └─ 起网关 xlly-gateway.exe -config gateway.json（8780）
```

所有入口都用 `%~dp0` 推导盘根，**没有写死盘符** ✓。

### 9.2 实测结果（2026-10-15，端口都空闲时）

| 步骤 | 命令（要点） | 实测 |
|---|---|---|
| agent | `runtime\winpython\python.exe run_server.py`，`XLLY_DATA=<盘根>\data`，cwd=`xlly-harness` | **1.1s 起来**，`/v1/status` → `{"version": "0.28.7", "provider": "openai", "model": "DeepSeek-V4.1-Flash"}` |
| 网关 | `xlly-gateway.exe -config gateway.json`，cwd=`xlly-saas\gateway` | **0.5s 起来**，`/healthz` → `{"ok":true,"tenants":2,"upstream":"http://127.0.0.1:8765"}` |
| 控制台首页 | `GET http://127.0.0.1:8780/` | **200**，含 `<div id="app">` |
| 端到端 | `GET /api/status` 带 `X-API-Key` | **200**，返回 agent 的真实状态 |
| 鉴权 | `GET /api/status` 不带钥匙 | **401**（符合预期） |

> 复现这一整套（含收尾停进程）的脚本在会话临时目录里；要长期留档请自己保存一份。

### 9.3 依赖装在哪：**盘根** `runtime/py-libs`（唯一生效目录）

`python312._pth` 里靠 `..\py-libs` 指过来，所以：

- **便携路径**：只认盘根 `runtime/py-libs`；
- 实测 **embed 运行时完全忽略 `PYTHONPATH`**（我在 `PYTHONPATH` 里放一个标记模块，
  `import` 失败）—— 所以 `xlly.bat` 里那行 `PYTHONPATH` 对便携路径是**空操作**，
  只有「系统 Python 兜底」时才生效。

2026-10-15 之前 `xlly.bat` 的 `LIBS` 指向 `xlly-harness\runtime\py-libs`（历史误装目录，
与 `xlly_deps.bat` / `xlly.sh` / `xlly_deps.sh` 的口径都不一致）。**已改为盘根**，
并保留那行 `PYTHONPATH`（正好服务兜底路径）。

安装命令（本机用 D 盘上一份带 pip 的 Python 3.12 执行，装进盘内）：

```bat
<任何带 pip 的 python> -m pip install --target <盘根>\runtime\py-libs ^
  comtypes==1.4.17 pynput==1.8.2 PyYAML websockets openpyxl python-docx python-pptx pywinauto
```

- 前两项是 `xlly-harness\requirements.txt` 声明的；其余是常用工具的依赖
  （yaml 给 `tools/data_tools.py`、websockets 给 `tools/browser_cdp.py`、
  openpyxl/docx/pptx 给 `tools/office.py`）。
- 已装清单落盘：`runtime/py-libs/INSTALLED-20261015.txt`（`pip list --path` 的输出）。
- 便携运行时**自带没有 pip**（官方 embed 包），所以 `boot/runtime_check.py` 现在会先探
  pip，探不到就把「真实原因 + 两种修法」写在 `skipped_reason` 里，不再只甩一句
  “pip 安装失败”。

### 9.4 pywin32 为什么要额外写进 `._pth`

pywin32 是把 `win32/`、`win32/lib`、`pythonwin/` 这几个目录**靠 `pywin32.pth`** 加进
`sys.path` 的；而 embed 运行时的 `._pth` 环境**不处理 `.pth`** → `import win32api` 直接
`ModuleNotFoundError`。本盘 `runtime\winpython\python312._pth` 现在是：

```
python312.zip
.
..\py-libs
..\..\xlly-harness
..\py-libs\pywin32_system32     <- [2026-10-15 加] 装载 pythoncom312.dll / pywintypes312.dll
..\py-libs\win32                <- [2026-10-15 加] win32api.pyd 等
..\py-libs\win32\lib
..\py-libs\pythonwin            <- [2026-10-15 加] win32ui.pyd
import site
```

并把 `pywin32_system32\*.dll` 复制了一份到 `win32\`（.pyd 旁边）。效果：
`win32api / win32con / win32gui / win32process / pythoncom / pywintypes / win32com` 全部可导入 ✓。

### 9.5 本盘全安装后「有 / 没有」的如实清单

| 能力 | 状态 |
|---|---|
| CLI（`xlly.bat base`）、TUI（`tui_native2`）、Web 控制台 | ✓ 可用（textual 8.2.8 / 网关 exe / 前端产物都在盘上） |
| Office 读写（xlsx/docx/pptx）、YAML、PDF 文本（pypdf）、图像（Pillow） | ✓ 可用 |
| 浏览器 CDP（websockets）、Windows 录制（pynput、comtypes） | ✓ 依赖已就位 |
| `pywinauto`（Windows 控件级 UIA） | ⚠️ 装了，但**本机 `win32ui.pyd` 加载仍失败**（`DLL load failed`，系统里 MFC/VC 运行库齐全，故不是缺 VC 运行库）；`tools/uia.py` 本就有 `_has_pywinauto()` 守卫，会优雅降级报「需要 pywinauto」。**`requirements.txt` 并未要求它** |
| FastAPI 版 `xlly_harness.webapp`（8766） | ⚠️ 仍存在但**非官方**：官方 Web 只有 `xlly-saas` 一套；`xlly_harness/webapp/` 与 `web/static/` 未被删除，仅停止推荐使用。【已更正：旧句称"已删除"，与 2026-11-08 的 `Test-Path` 结果不符】 |
| `tomli` | ✗ 不需要：便携运行时是 3.12，`tomllib` 在内置库里 |
| `adbutils` / `uiautomator2`（安卓 UI） / `pysmb`（SMB） / `PyMuPDF`(fitz) | ✗ 未装（非常用、体积大；需要时按 9.3 的命令单独装进盘根 `py-libs`） |

### 9.6 Linux / macOS 侧

`xlly-harness/xlly_deps.sh` 原来 `cd xlly-harness` 后用 `./runtime/py-libs`，
装到了 `xlly-harness/runtime/py-libs`（与 `xlly.sh:29` 用的盘根目录不一致）。
**2026-10-15 已改为盘根** `$ROOT/runtime/py-libs`，并改成从 `requirements.txt` 读清单。
⚠️ 这一段**没有在 Linux/macOS 机器上实跑过**（本机只有 Windows），接入时请先确认。

## 10. 多系统：一份盘，四个平台都能起 Web 控制台（**2026-10-16 实测**）

### 10.1 盘上现在有四个平台的网关二进制

```
xlly-saas/gateway/
  xlly-gateway.exe                  windows/amd64（6.9 MB）
  dist/xlly-gateway-linux-amd64     Linux x86_64（6.7 MB）
  dist/xlly-gateway-linux-arm64     Linux/安卓 Termux/ARM 服务器（6.2 MB）
  dist/xlly-gateway-darwin-amd64    macOS Intel（6.8 MB）
  dist/xlly-gateway-darwin-arm64    macOS Apple Silicon（6.3 MB）
  dist/gateway.json                 同配置副本（跟着二进制走）
```

全部 `CGO_ENABLED=0` **静态链接**（musl/Termux 也能跑）、`-trimpath -ldflags "-s -w"`。
重新产出：`xlly-saas/gateway/build-all.cmd`（需有 Go；模块走 `goproxy.cn`，
`proxy.golang.org` 在部分网络下不通）。

> ⚠️ 该脚本里**任何 `echo` 都不许出现 `>` `<` `|`**：上一版写了
> `echo [1/5] windows/amd64  -> xlly-gateway.exe`，cmd 把 `>` 当重定向，
> **把 9.8MB 的二进制覆盖成了 24 字节文本**。现在产物先编到 `%TEMP%` 再 `copy` 进盘。

### 10.2 统一启动器 `xlly-saas/gateway/start.sh`

```sh
bash xlly-saas/gateway/start.sh              # 起 agent（没起就顺手起）+ 起网关
bash xlly-saas/gateway/start.sh --print-bin  # 干跑：只打印"会选哪个二进制"
XLLY_GW_OS=linux XLLY_GW_ARCH=arm64 bash xlly-saas/gateway/start.sh --print-bin   # 自检平台选择
```

要点（都是本轮**实跑踩出来**的）：

- **按脚本自身位置推盘根**（`$HERE/../..`），不再硬编码 `$HOME/xlly-saas/gateway`
  —— 原来只有把盘挂在 `$HOME` 才对得上，U 盘插到别的机器直接失效；
- **优先盘上预编译二进制**，没有匹配项才回退 `go build`（手机上装不了 Go）；
- 每次启动补一次 `chmod +x`（**exFAT/FAT32 不保执行位**）；
- 选中的路径**必须带 `./`**：POSIX shell 里裸文件名只在 `$PATH` 找、不查当前目录
  （实跑报 `xlly-gateway.exe: command not found`，只在「根目录二进制」这条分支暴露）；
- 判"网关已就绪"用 `curl -fsS`（**非 2xx 即失败**）：原来用 `curl -s`，**别人的静态服务器**
  也会让 curl 返回 0，于是被误判成"我们的网关已就绪"并 exit 0；
- 8780 已有**本项目**网关 → 直接复用并 exit 0；被**别人的程序**占用 → 自动退到 8790。

实测（本机 Git-Bash 走 Windows 分支）：

| 用例 | 结果 |
|---|---|
| 平台选择矩阵（5 个组合） | `windows/amd64`→`./xlly-gateway.exe`；`linux/arm64`→`dist/xlly-gateway-linux-arm64`；其余同理 ✓ |
| ① 冷启动 | agent（盘上 python）就绪 + 网关 8780 就绪，`/healthz` = `{"ok":true,…}` ✓ |
| ② 已在本项目网关上 | 打印「直接复用（不重复启动）」并 **exit 0** ✓ |
| ③ 8780 被别的程序占用 | 打印「改用备用端口 8790」并**在 8790 起成功** ✓ |
| 收尾 | 8765 / 8780 / 8790 全部释放 ✓ |

`xlly-saas/start.sh` 与 `gateway/web-on.sh` 已改为**委托**这个启动器（它们原来硬编码
`$HOME/...` 且要求目标机有 Go）。

### 10.3 浏览器终端用的解释器：必须也是盘上的

网关的 `/ws/terminal` 会给每个会话 spawn 一个 `python -m xlly_harness.cli.repl`。

> **[2026-10-16 修·实跑发现]** 它原来是 `LookPath("python")`，实测起的是
> `C:\Users\…\WindowsApps\python.exe`（微软商店的 app execution alias，一执行就
> `ERROR_CANT_ACCESS_FILE`）—— 也就是**网页终端在这块盘上根本打不开**，而且用的是
> 目标机的 Python，与「随身」相悖。现在与其它入口同口径：
> **盘上 `runtime/…` → `XLLY_PYTHON` → `$PATH`**，并跳过 Windows 商店别名。
> 修后日志：`会话 local:main 已启动 agent TUI: C:\xlly\xlly-portable\runtime\winpython\python.exe -m xlly_harness.cli.repl` ✓

### 10.4 「随身」的硬指标：启动不污染目标机（实测）

做法：把 `USERPROFILE` / `HOME` / `TEMP` / `TMP` / `TMPDIR` 全指向一个**空诱饵目录**，
从盘上启动 agent（数据根仍指盘内 `data/`），跑状态查询 + 一次真实工具调用，
再数诱饵目录里长出了什么：

> 结果：**0 个新文件** ✓（既没有 `.xlly_harness`，也没有任何临时文件）
> —— 目标机零污染，"插上就走"这条成立。

⚠️ 只覆盖了「启动 + 工具调度」这条路径；长回合里的子进程（ffmpeg/adb 等）是否会写
目标机临时目录，本轮未逐一验证。




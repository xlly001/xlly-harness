# PLATFORMS：四个平台适配层

本文只依据代码写成（`xlly_harness/platforms/` 与启动器脚本），不引用历史文档。

## 1. 设计原则（代码里钉死的）

- 业务层**只调适配器**，不写 `if platform.system()`、不写平台命令字面量（`platforms/base.py:1-20`）。
- 平台差异只允许出现在 `platforms/<平台>/adapter.py` 与 `platforms/<平台>/launcher.*` 模板里。
- 依赖方向单向：`platforms -> config / config_loader`，不反向；config 的 import 全部延迟到方法体内。
- 认不出平台时抛 `UnsupportedPlatformError`，**绝不回退到 POSIX 命令硬跑**
  （`base.py:36-41`、`__init__.py:61-74`）。探测场景用 `safe_get_platform_adapter()` 返回 `None`
  （`__init__.py:108-113`）。

## 2. 注册表与探测

`platforms/__init__.py:36-41` 的注册表恰好四项：

| key | 模块.类 | 识别条件（`detect_platform_key`，`:61-74`） |
|---|---|---|
| `win` | `win.adapter.WindowsAdapter` | `sys.platform == "win32"` 或 `os.name == "nt"` |
| `macos` | `macos.adapter.MacOSAdapter` | `sys.platform == "darwin"` |
| `termux` | `termux.adapter.TermuxAdapter` | POSIX 且 `_looks_like_termux()`：`PREFIX` 含 `com.termux`、有 `TERMUX_VERSION`、或 `/data/data/com.termux` 存在（`:47-58`） |
| `linux` | `linux.adapter.LinuxAdapter` | 其余 `os.name == "posix"` |

- 适配器单例缓存，`reset_cache()` 供测试（`:85-120`）。
- 加载失败（模块/类缺失）也折成 `UnsupportedPlatformError`（`:99-102`），不静默降级。

## 3. 四系统矩阵

| 能力 | Windows (`win`) | Linux (`linux`) | macOS (`macos`) | Termux (`termux`) |
|---|---|---|---|---|
| shell 包装 | `"<COMSPEC>" /c "<cmd>"` 完整字符串（`win/adapter.py:27-54`） | `[bash 或 /bin/sh, "-c", cmd]`（`posix.py:23-31`） | 同 Linux | 同 Linux（bash 在 `$PREFIX/bin`） |
| 后台进程 | `CREATE_NEW_PROCESS_GROUP(0x200) | DETACHED_PROCESS(0x8)`（`win/adapter.py:57-65`） | `start_new_session=True`（等价 setsid，`posix.py:33-36`） | 同 Linux | 同 Linux |
| 前台子进程 | `CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW`（`:67-72`） | `start_new_session=True`（`posix.py:38-40`） | 同 Linux | 同 Linux |
| 进程存活 | `OpenProcess(0x1000)+GetExitCodeProcess==259`（`:75-99`），**禁止 `os.kill(pid,0)`**（会变成击杀） | `os.kill(pid,0)`；`PermissionError` 视为存活（`posix.py:42-55`） | 同 Linux | 同 Linux |
| 杀进程 | `taskkill /PID <pid> /T`，`force=True` 加 `/F`（`:101-116`） | `SIGTERM`，force 用 `SIGKILL`（`posix.py:57-65`） | 同 Linux | 同 Linux |
| 重启命令 | `start "" /min "<launcher>"`（`get_restart_cmd`，`:147-154`） | `setsid nohup bash "<launcher>" >/dev/null 2>&1 < /dev/null &`（`linux/adapter.py:12-16`） | `nohup bash "<launcher>" ... &`，**没有 setsid**（`macos/adapter.py:17-22`） | 先 `termux-wake-lock`，再 `setsid nohup bash "<launcher>"`（`termux/adapter.py:48-54`） |
| 重启投递 argv | `[COMSPEC, "/c", launcher]`（绕过 `start` 首扫竞态，`:156-169`） | 默认整串交给 shell（`base.py:372-381`） | 同 Linux | 同 Linux |
| 重启模板 | `win/launcher.bat`：netstat 找占端口 PID → `taskkill /T /F` → `start "" /min "%PY%" -m xlly_harness.server.app`（`:40-58`） | `linux/launcher.sh`：`pkill -f "bin/xlly-server xlly_harness.server.app"` → `-9` 兜底 → `fuser -k` → `nohup -m ...server.app` → 健康检查 | `macos/launcher.sh`：与 linux 基本相同（无 keeper 步骤） | `termux/launcher.sh`：唤醒锁 → pkill/pgrep → nohup → `/v1/workspaces` 健康检查 → 重建 keeper/daemon |
| 唤醒锁 | 无（`base.py:410-415` 默认 False） | 无 | 无 | `termux-wake-lock` / `termux-wake-unlock`，命令不存在返回 False（`termux/adapter.py:25-45`） |
| 打开路径 | `os.startfile`（`:172-177`） | `xdg-open`，失败再 `gio open`（`linux/adapter.py:18-27`） | `open`（`macos/adapter.py:46-52`） | `termux-open-url`（http/https）→ `termux-open` → `am start`（`:68-85`） |
| 权限自检 | 无（返回 `{}`） | 无 | TCC：`osascript` 探测辅助功能；屏幕录制只给指引（`macos/adapter.py:24-44`） | 无 |
| 是否有 bash | 默认 False（`base.py:168-175`） | `shutil.which("bash")` | 同 Linux | 同 Linux |
| 解释器发现 | 便携 `runtime/winpython/python.exe` → `py -3` → PATH（`win/adapter.py:119-133`） | `runtime/linux/bin/python3` → `runtime/macos/bin/python3` → 系统（`posix.py:67-74`） | 同 Linux（先试 linux 路径，再系统） | 同 Linux |

补充：`BasePlatform` 还提供数据根（`XLLY_DATA > XLLY_ROOT > ~/.xlly_harness`，实现上复用
`config.ROOT_DIR`，`base.py:52-74`）、端口（`XLLY_PORT > STATE['_server_port'] > config > 8765`，
`:116-145`）、子进程环境（钉死 `XLLY_DATA`、`PYTHONPATH`=agent 目录+便携 libs、UTF-8；
Windows 用 `;`、其余用 `:`，`:207-229`）、launcher 物化（数据根下 `restart_launcher.bat|.sh`，
幂等、POSIX 补 `chmod 0o755`，`:304-361`）与 `spawn_restart()` 单一路径（`:383-403`）。

## 4. 启动链中的平台事实

- 解释器发现（入口层）：`boot/bootstrap.py:92-103` 顺序 `XLLY_PYTHON`（存在即可）→ 盘上自带 →
  系统 `python3/python`；`bundled_python` 会真跑 `-c pass` 验证（`:54-79`），
  避免「文件在但跑不起来」（架构/ libc 不匹配、下载损坏）。
- 运行时目录标签：`runtime/<win|macos|android|linux>`；**Termux 必须是 `android`**，因为
  Bionic libc 与 glibc 构建不通用（`bootstrap.py:38-51`）。
- 便携数据根：`<root>/data` 或 `<root>/../data`（U 盘布局），只看结构自证
  （`bootstrap.py:112-138`）；`xlly.bat`、`xlly.sh` 也会先注入 `XLLY_DATA`。
- POSIX 启动器的平台 libs 选择：`xlly.sh` 按 uname 选 `runtime/py-libs/{linux-aarch64,
  linux-x86_64,macos-arm64,macos-x86_64}`；**Termux 不选任何平台二进制目录**
  （glibc `.so` 塞进 Bionic 会直接崩），Git Bash/MSYS 也不加前缀。

## 5. 已知限制（照代码如实写）

1. **Windows**：没有 bash，`has_bash()` 为 False，依赖 `.sh` 的功能（如
   `boot/daemon.py:318-327` 的脚本路径）会自动跳过而不是硬跑；绝不能 `os.kill(pid, 0)` 探活；
   新物化的 launcher.bat 首次经 `start` 投递可能被 AV 脚本扫描吞掉，故重启改为 `cmd /c` 直投
   （`win/adapter.py:156-169`）。`taskkill /F` 是强杀，没有真正优雅的 SIGTERM 等价物。
2. **Linux**：重启/看门狗依赖 `bash`、`pgrep/pkill`、`curl`、可选 `fuser`；`open_path` 在
   `xdg-open`/`gio` 都缺失时返回 False（不会伪造成功）。
3. **macOS**：没有 `setsid`，重启只用 `nohup ... &`；TCC 权限（辅助功能/屏幕录制）必须人工在
   「系统设置 > 隐私与安全性」勾选，代码只探测与提示、不弹窗、不写 TCC.db。
4. **Termux**：`termux-wake-lock`、`termux-open*` 依赖 Termux:API，缺失时唤醒锁/打开路径返回
   False（尽力而为）；没有唤醒锁时息屏可能被 Android 冻结；`device_link.py:8-10` 记录的设备侧
   限制还包括：`/dev` 不可读（需 `termux-usb` 借 fd）、无 `/dev/fuse` 且内核无 exfat/ntfs，
   用户态挂 U 盘不可行。
5. **可移动介质**：FAT32/exFAT 不保留执行位。launcher 物化后会尝试 `chmod 755`，但启动脚本本身
   仍可能需要 `bash xxx.sh` / `sh xxx.sh` 方式调用（`launchers/xlly.sh` 注释即为此）。
6. **其他系统**（BSD 等）：`detect_platform_key()` 直接抛 `UnsupportedPlatformError`；
   调用方必须优雅退出，不允许拿 Linux 适配器硬试。

## 6. 适配器的调用点（证明它真在活路径上）

`get_platform_adapter()` / `safe_get_platform_adapter()` 的实际调用点包括：
`cli/repl.py:730`（连不上后端时打印重启命令）、`safety/self_guard.py:62,92`（端口与重启命令）、
`tools/resume_tools.py:57`、`server/app.py:1546`、`boot/daemon.py:264-327`、
`storage/jobs.py:182`（作业探活）、`utils/os_compat.py:277,297`（shell 与 Popen 参数收口）、
`arch/port.py:164-166`（平台能力面）、`tools/pc_bootstrap.py:567,610`（杀旧进程）、
`config_loader.py:790`、`boot/health.py:203`、`tools/platform_tools.py:155`。

## 7. 测试覆盖现状（不要夸大）

- **没有** `tests/platform_*` 专项单测；四个适配器没有逐方法的单元测试。
- 间接覆盖：
  - `tests/shell_quote_test.py`：钉 Windows 命令引号能原样送达（经 `utils/os_compat` 到适配器）；
  - `tests/health_cross_device_test.py`：导入 `platforms` 并在体检里输出平台名；
  - `tests/arch_port_test.py`：平台能力分类与 port 架构（不直接测适配器实现）；
  - `tests/launcher_cli_test.py`：启动器透传（cmd 实跑 + 文本守卫）；
  - `tests/win_proc_test.py`：`tools/win_proc.py` 的输出解析，**不是**平台适配器；
  - `scripts/verify_crossplat.py`：模拟 `TERM`/`XLLY_UI`/`NO_COLOR` 等条件跑启动链，验证
    「不崩、该降级就降级」，不是适配器行为测试。
- 本工作区只能实跑 Windows；Linux/macOS/Termux 的运行时行为（唤醒锁、TCC、setsid、
  termux-open）**没有在本机实测证据**，结论来自代码。修改适配器前应先读对应模板与调用点，
  并在目标系统上做一次安全重启实测。
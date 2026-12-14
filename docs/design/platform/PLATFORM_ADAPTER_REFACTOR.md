# 多平台适配层重构设计（POSIX 残留清剿清单 + 架构设计）

> 生成：2026-10-02 · 分支：`feature/platform-independent`
> 基线提交：`5b3574f`（backup before platform refactor，master 同点可回滚）
> 状态：**设计稿，待用户确认后编码**

---

## 一、POSIX 残留清剿清单

> 搜索范围：`xlly_harness/**`（live 代码）+ `restart_server.sh`。
> 搜索模式：`setsid|nohup|bash -lc|sh -c|/tmp/|/data/data/com.termux|termux-*`、
> `os.kill|SIGTERM|SIGKILL|SIGHUP|SIGWINCH`、`shell=True|os.system`、
> `restart_server|xlly.bat|xlly.sh|~/xlly-harness`、`platform.system|sys.platform|os.name`、
> `get_terminal_size`。
> 实证环境：Windows（Python 3.14.7 / 便携 3.12.8）。

### A 类：重启链路 POSIX 假设（高危 —— Windows 必炸或语义失效）

| # | 文件:行 | 现状 | Windows 上为什么失败 |
|---|---|---|---|
| A1 | [self_guard.py:46-48](../../../xlly_harness/safety/self_guard.py) | `_POSIX_SAFE_RESTART = "setsid nohup bash ~/xlly-harness/restart_server.sh >/dev/null 2>&1 < /dev/null & echo ..."` | 无 setsid/nohup/bash 可执行文件；`~/` 只在 bash 内展开，cmd 不认；`/dev/null` 在 cmd 是 NUL。已有 `safe_restart_cmd()` 分流，但 `SAFE_RESTART`（:66）兼容常量仍指向 POSIX 串，旧引用拿到即炸 |
| A2 | [resume_tools.py:70-76](../../../xlly_harness/tools/resume_tools.py) | `restart_safely` 投递：POSIX 走 `["bash","-lc",_cmd]`，Windows 走 `["cmd","/c",_cmd]` | 分支已修（2026-10-02），但平台判断仍在业务代码里，且 POSIX 分支依赖 `bash -lc` login profile —— 换 shell 环境（sh/dash）即失效。属 Phase 3 必须收口对象 |
| A3 | [resume.py:301-302](../../../xlly_harness/boot/resume.py) | `spawn_retry_watchdog`：`script = os.path.join(os.path.expanduser("~"), "xlly-harness", "restart_server.sh")` | ① 硬编码 `~/xlly-harness`——便携盘/XLLY_ROOT 场景项目不在 HOME；② 脚本是 bash 脚本，Windows 无 bash；③ :322 `Popen(['bash', script], start_new_session=True)` 同样炸 |
| A4 | [resume.py:322,331](../../../xlly_harness/boot/resume.py) | 看门狗进程 `Popen([sys.executable, "-c", code], start_new_session=True, ...)` | 实测 3.12.8/3.14.7 不报错（现代 CPython 已容忍），但 Windows 上**不产生「脱离会话」语义**——旧进程死时看门狗可能被同组连坐。正确表达是 `CREATE_NEW_PROCESS_GROUP + DETACHED_PROCESS` |
| A5 | restart_server.sh（整脚本） | shebang `/data/data/com.termux/files/usr/bin/bash`；LOG/`cd` 写死 `/data/data/com.termux/files/home/...`；pgrep/pkill/fuser/nohup/kill -0；`setsid nohup bash scripts/daemon_keeper.sh` | Windows 全部不存在；且**不感知 XLLY_DATA/XLLY_ROOT**——第 0 步数据目录解耦后，`~/.xlly_harness` 只是兜底路径，便携场景下此脚本连 Termux 端都会写错日志/找错目录 |
| A6 | [boot/daemon.py:203](../../../xlly_harness/boot/daemon.py) | `os.kill(pid, 0)` 探活 | **官方文档语义：Windows 上非 CTRL_* 信号的 os.kill 一律 TerminateProcess(pid, sig)**——探活变击杀。沙箱实测直接导致进程组异常终止（exit 0xC000013A）。boot/journal.py:205 已知此坑并绕开，daemon.py 未绕 |
| A7 | [boot/daemon.py:214 起](../../../xlly_harness/boot/daemon.py) | keeper/daemon 互守用 setsid 拉起新守护 | Windows 无 setsid；该文件虽主要服务 Termux 通知栏，但互守逻辑无平台闸门 |
| A8 | [agent/loop.py:840-888](../../../xlly_harness/agent/loop.py) | 自杀保护改写 → `_rs.spawn_retry_watchdog()` | loop 本身不含平台命令，但整条改写链的落点（A1/A3/A4）全是 POSIX。Phase 3 把「投递」动作换成适配层调用，loop 代码不动语义 |

### B 类：shell=True / os.system 无平台判断（行为差异）

| # | 文件:行 | 现状 | 问题 |
|---|---|---|---|
| B1 | [events/actions.py:51](../../../xlly_harness/events/actions.py) | `Popen(cmd, shell=True, start_new_session=True)` | Windows shell=True 走 COMSPEC 语义不同；start_new_session 语义失效（同 A4） |
| B2 | [workflow/actions.py:46](../../../xlly_harness/workflow/actions.py) | `run(cmd, shell=True, ...)` | 同上（无 detach 需求，仅 shell 语义差异） |
| B3 | [tools/repair_tools.py:42](../../../xlly_harness/tools/repair_tools.py) | `run(cmd, shell=True, ...)` | 同上；且 :16-17 重启命令表写死 Termux tmux 专属命令 + `-c ~/xlly-harness`，:22 写死 `~/.termux/boot/`——Windows/Termux 无 tmux 必失败 |
| B4 | [tools/error_tools.py:34](../../../xlly_harness/tools/error_tools.py) | `run(cmd, shell=True, ...)` | 同 B2 |
| B5 | [capabilities/tasks/worker.py:19](../../../xlly_harness/capabilities/tasks/worker.py) | `run(cmd, shell=True, ...)` | 同 B2 |
| B6 | [utils/os_compat.py:91-100](../../../xlly_harness/utils/os_compat.py) | `shell_popen()` 已存在（今日新增） | **B1-B5 均未走它**——收口层已有，业务侧未接线 |

### C 类：硬编码路径（环境错位即失效）

| # | 文件:行 | 现状 | 问题 |
|---|---|---|---|
| C1 | [upgrade_cmd.py:9](../../../xlly_harness/cli/upgrade_cmd.py) | `PROJECT_DIR = os.path.expanduser("~/xlly-harness")` | 便携盘/XLLY_ROOT 场景路径错；Windows HOME 语义不同。HANDOFF 已登记遗留（四处之一） |
| C2 | [self_upgrade.py:11](../../../xlly_harness/tools/self_upgrade.py) | 同上 | 同上 |
| C3 | [self_repair_mode.py:35](../../../xlly_harness/tools/self_repair_mode.py) | 同上 | 同上 |
| C4 | [boot/resume.py:301](../../../xlly_harness/boot/resume.py) | 同上（A3 已列） | 同上 |
| C5 | [prompt.py:145](../../../xlly_harness/agent/prompt.py) | 提示词示例写死 `~/xlly-harness/pyproject.toml` | 误导模型在 Windows/Termux 便携场景构造错误路径 |
| C6 | [repl.py:646-647](../../../xlly_harness/cli/repl.py) | 提示文本打印 `nohup xlly-server ... &` / `bash ~/xlly-harness/restart_server.sh` | Windows 用户照做必失败 |
| C7 | [app.py:968](../../../xlly_harness/server/app.py) | 错误提示 `bash ~/xlly-harness/restart_server.sh` | 同上 |
| C8 | [repair_tools.py:16-22](../../../xlly_harness/tools/repair_tools.py) | tmux/`~/.termux/boot` 命令表 | 同 B3（路径 + 命令双硬编码） |

### D 类：信号与终端语义差异

| # | 文件:行 | 现状 | 问题 |
|---|---|---|---|
| D1 | [pc_bootstrap.py:563,600](../../../xlly_harness/tools/pc_bootstrap.py) | `os.kill(pid, 15)` | Windows = TerminateProcess 硬杀（无优雅退出）。PC 工具场景勉强可用，但应显式走适配层 taskkill /T /F |
| D2 | [tui_input.py:102-103](../../../xlly_harness/cli/tui_input.py) | `signal.SIGWINCH` 注册 | Windows 无 SIGWINCH；`_win_compat.py:88-98` 已垫片（占位 SIGINT）。**正确示范** |
| D3 | [wui/screen.py:444-461](../../../xlly_harness/cli/wui/screen.py) | SIGINT/SIGTERM/SIGHUP 注册 | SIGHUP Windows 无，但循环注册带 try 容错。**可接受，验收即可** |
| D4 | [jobs.py:118-136](../../../xlly_harness/storage/jobs.py) | `os.killpg(os.getpgid(...))` | 已有 `os.name=="nt"` 闸门（2026-10-02 修复）。**已达标，仅待收口到适配层** |

### E 类：散落平台分支（重构目标，非 bug）

`os.name`/`sys.platform` 裸判共 40+ 处，分布在：
storage/jobs.py:118、boot/daemon.py:216、boot/bootstrap.py:45,47,77,202、self_guard.py:60、
cli/inputbox.py:280,324,334,369、cli/session_loop.py:38、cli/repl.py:507、cli/anim.py:59,125、
capabilities/host/probe.py:24,30,32、capabilities/host/apps.py:39,43,45、tools/sysops.py:64,132,158,208、
tools/netops.py:73、tools/resume_tools.py:71、cli/wui/screen.py:119,189,258,284,301、cli/wui/entry.py:369、
cli/_win_compat.py:21,70,135。

处理原则（见二.5 迁移波次）：**进程管理类分支收口进适配层；终端渲染类分支（wui/inputbox/anim/_win_compat）
属第 2 层终端能力适配，本轮保留**；能力探测类（probe/apps/sysops/netops）改为读 `adapter.is_*` 标志。

### 正确示范（清剿时不得误伤）

- `power/wakelock.py:13` / `cli/repl.py:436`：`shutil.which("termux-wake-lock")` 先探后用。
- `boot/bootstrap.py:173` / `utils/os_compat.py:27`：`/data/data/com.termux` 仅作**探测**，非执行路径。
- `boot/journal.py:205`：注释明确规避 `os.kill(pid,0)`。
- `cli/_win_compat.py`：Windows termios/tty/fcntl 垫片 + VT 开关。
- `utils/os_compat.py`：今日新增收口层（宽度/临时目录/shell 参数/垫片），是本次架构的**既有地基**。

---

## 二、平台适配层架构设计

### 1. 与既有结构的关系（重要修正）

- 项目**不存在** `core/` 目录。业务逻辑分布在 `agent/ tools/ safety/ boot/ storage/ events/ workflow/`。
  不新建 core/ 迁移文件（目录级大迁移风险远大于收益），改为**分层纪律**：
  上述包视同核心层，**禁止出现平台命令与平台判断**，系统交互一律 `from ..platforms import get_platform_adapter`。
- 与 U 盘根 `boot/adapters/`（5 平台启动适配器）的分工：
  `boot/` = **进程拉起前**（找 Python、选模式、合并配置）；
  `xlly_harness/platforms/` = **agent 进程运行时**（重启/杀进程/shell/探活）。
  两层不合并：生命周期不同、部署位置不同。
- 与 `utils/os_compat.py`（今日新增函数式收口）的关系：**演进而非废弃**——
  其函数体迁入各 Adapter 实现，模块本身保留并改为 facade 委托，旧调用零破坏。

### 2. 目录结构

```
xlly_harness/platforms/
├── __init__.py        # get_platform_adapter()：检测→动态导入→单例缓存；UnsupportedPlatformError
├── base.py            # BasePlatform 抽象基类
├── win/
│   ├── adapter.py     # WindowsAdapter
│   └── launcher.bat   # 安全重启模板（chcp 65001 / start "" /min；env 占位符）
├── linux/
│   ├── adapter.py     # LinuxAdapter
│   └── launcher.sh    # 安全重启模板（nohup + 可选 systemd 单元生成）
├── macos/
│   ├── adapter.py     # MacOSAdapter
│   └── launcher.sh    # 安全重启模板（open/osascript 适配另置）
└── termux/
    ├── adapter.py     # TermuxAdapter（termux-wake-lock / termux-open-url / am start）
    └── launcher.sh    # 安全重启模板（替代写死路径的 restart_server.sh）
```

模板脚本用 `@XLLY_AGENT_DIR@` / `@XLLY_DATA@` / `@XLLY_PORT@` 占位符，
adapter 投递时物化到 `ROOT_DIR/`（数据目录），**包内不留任何硬编码绝对路径**。
`restart_server.sh` 的 pgrep/pkill/keeper 逻辑按平台拆进 linux/termux 模板；
Windows 版 launcher.bat 含 `taskkill` 端口兜底 + `start "" /min` 拉起。

### 3. BasePlatform 接口

```python
class UnsupportedPlatformError(RuntimeError): ...

class BasePlatform(ABC):
    # ── 标识 ──
    name: str            # "win" | "linux" | "macos" | "termux"
    is_termux: bool      # 终端能力/唤醒锁判据

    # ── 路径 ──
    @abstractmethod
    def get_root_path(self) -> str:
        """数据根目录。解析顺序（修正项 D1，见 §4）：
        XLLY_DATA > XLLY_ROOT/data > 平台默认（现状 ~/.xlly_harness）。
        不采用 %APPDATA%/XDG 作为默认——破坏「拔盘不留痕」便携承诺。"""

    @abstractmethod
    def get_agent_dir(self) -> str:
        """代码目录。解析顺序：XLLY_AGENT_DIR > XLLY_ROOT/xlly-harness >
        自身 __file__ 上溯 > ~/xlly-harness 兜底（替换 C1-C4 四处硬编码）。"""

    # ── Shell 执行 ──
    @abstractmethod
    def exec_shell(self, cmd: str, timeout: float = 30) -> tuple[int, str, str]:
        """(rc, stdout, stderr)。win: [COMSPEC, /c, cmd]；POSIX: ['/bin/bash','-c',cmd]。"""

    # ── 后台进程 ──
    @abstractmethod
    def start_background_process(self, cmd, cwd: str | None = None):
        """脱离当前进程组的后台进程。
        win: creationflags=CREATE_NEW_PROCESS_GROUP|DETACHED_PROCESS|CREATE_NO_WINDOW
        linux/macos: start_new_session=True（= setsid）
        termux: start_new_session=True + 调用方保证 wake_lock 已持有"""

    # ── 进程管理 ──
    @abstractmethod
    def process_alive(self, pid: int) -> bool:
        """探活。绝对禁止 os.kill(pid, 0)——win 是 TerminateProcess（A6 炸弹）。
        win: OpenProcess+GetExitCodeProcess / tasklist 查询；POSIX: kill(pid, 0) try"""

    @abstractmethod
    def kill_process(self, pid: int, force: bool = False) -> bool:
        """win: taskkill /PID n /T (/F)；POSIX: SIGTERM，force 再 SIGKILL；
        termux 同 POSIX。"""

    # ── 终端 ──
    @abstractmethod
    def get_terminal_size(self) -> tuple[int, int]:
        """统一 shutil.get_terminal_size + 容错（os_compat 现实现迁入）。"""

    # ── 重启 ──
    @abstractmethod
    def get_restart_cmd(self) -> str:
        """win:  start "" /min cmd /c <物化 launcher.bat>
        linux:  nohup bash <物化 launcher.sh> >/dev/null 2>&1 &
        termux: setsid nohup bash <物化 launcher.sh> ...（wake_lock 前置）"""

    def spawn_restart(self) -> tuple[bool, str]:
        """模板方法：物化脚本 → start_background_process 投递 → 返回 (ok, msg)。
        resume_tools/self_guard 共用这一个入口（Phase 3 核心落点）。"""

    # ── 平台服务 ──
    @abstractmethod
    def open_path(self, target: str) -> bool:
        """termux: termux-open(-url)；linux: xdg-open；macos: open；win: os.startfile。"""

    def acquire_wake_lock(self) -> bool: return False   # 仅 termux 覆盖
    def release_wake_lock(self) -> bool: return False
    def check_permissions(self) -> dict: return {}      # macos TCC 检查，Phase 4 填充
```

### 4. 关键设计决策（需用户拍板）

| 编号 | 决策 | 备选与理由 |
|---|---|---|
| D1 | `get_root_path()` = **XLLY_DATA > XLLY_ROOT/data > `~/.xlly_harness`** | 指令原稿写「Windows 用 %APPDATA%、Linux/macOS 用 XDG_CONFIG_HOME」。**冲突**：本项目已建立 XLLY_DATA 便携语义（HANDOFF 第 0 步、8.x），改 %APPDATA%/XDG 默认会破坏「拔盘不留痕」。故平台默认维持 `~/.xlly_harness` 现状；%APPDATA%/XDG 仅作显式配置项，不做默认 |
| D2 | 不新建 `core/` 目录 | 项目无 core/ 包；以分层纪律替代目录迁移（见 §1） |
| D3 | 重启脚本 = 包内模板 + 占位符物化 | 替代写死的 restart_server.sh；XLLY_DATA 感知，便携场景全部正确 |
| D4 | `os_compat.py` 保留为 facade | 函数体迁入 Adapter，模块壳委托适配层，旧调用零破坏 |
| D5 | 终端渲染类 os.name 分支本轮不动 | wui/inputbox/anim/_win_compat 属第 2 层终端能力适配（handoff wui 设计），与进程管理适配层正交，混拆会引入回归面 |
| D6 | 探测优先级 | `sys.platform=="win32"`→win；`=="darwin"`→macos；其余 linux：`PREFIX 含 com.termux` 或 `/data/data/com.termux` 存在→termux，否则 linux；都不匹配→抛 `UnsupportedPlatformError` 并打印平台信息优雅退出（防 POSIX 硬跑死循环） |

### 5. 迁移波次（确认后执行）

| 波次 | 内容 | 触达文件 | 风险 |
|---|---|---|---|
| W1 | 重启链路收口：`safe_restart_cmd()`/`spawn_restart()` 进适配层；看门狗脚本路径走 `get_agent_dir()`；A6 探活炸弹修复；`SAFE_RESTART` 兼容常量改为委托 adapter | self_guard / resume_tools / boot/resume / boot/daemon / loop(不动语义) | 高（核心链路，本盘 Windows 可实测） | **代码已完成（commit `80b8650`）· 未验收**：compileall 通过、适配器冒烟通过，**端到端重启未跑**；`os_compat.py` 门面化未做 |
| W2 | shell 执行收口：B1-B5 改走 `exec_shell`/`shell_popen`；repair_tools 命令表平台化 | events/workflow/tools/capabilities 5 文件 | 中 |
| W3 | 硬编码路径清剿：C1-C8 走 `get_agent_dir()`/`get_root_path()`；restart_server.sh 退役 | 8 文件 + 模板 3 件 | 中 |
| W4 | 多平台 Launcher（Phase 4）：xlly.bat/xlly.sh/xlly.command 重写对齐；macOS TCC 检查；Termux wake-lock 进 restart 模板 | entry/ + platforms/ | 低（启动层，本盘可实测 bat） |
| W5 | E 类分支收敛（能力探测读 adapter 标志）+ 全量回归 | 40+ 处只读替换 | 低 |

> 顺序理由：W1 是本次事故源头，且 Windows 本盘可直接端到端验证重启；
> Termux 侧仅做 py_compile + 静态检查，实测留待真机（指令第 5.4 条）。

### 6. 验证与回滚

- 每波次：`python -m compileall xlly_harness` + `bash run_tests.sh`（smoke 17 + behavior 31）+
  `restart_safely` 端到端（本盘 Windows 实测投递 → 探活 → 续接标记）。
- 任一波次破坏 TUI 启动：`git reset --hard 5b3574f`（或该波次前的波次提交点），不盲目重试。
- 提交粒度：每波次一个 commit，绝不 squash，保留完整回退谱系（遵守「不能删除任何版本」）。

---

## 三、W1 执行记录（2026-10-02）

**结论：代码已落地并提交（`80b8650`，16 文件 +1342/-68），但未验收。**

### 已完成

1. 新建 `xlly_harness/platforms/`：`__init__.py`(120) / `base.py`(365) / `posix.py`(86) /
   `win/adapter.py`(129) + `win/launcher.bat`(61) /
   `linux/adapter.py`(27) + `linux/launcher.sh`(88) /
   `macos/adapter.py`(27) + `macos/launcher.sh`(79) /
   `termux/adapter.py`(85) + `termux/launcher.sh`(115)。
2. 重启链路收口：`safety/self_guard.py`(50)、`tools/resume_tools.py`(42)、
   `boot/resume.py`(40)、`boot/daemon.py`(58)。
3. 连带修复（清剿过程中发现、不在原清单内）：
   - `boot/daemon.py::_keeper_alive` 的 `os.kill(pid,0)` Windows 探活炸弹
     → `adapter.process_alive()`；
   - keeper 锁路径 `~/.xlly_harness` → `config.ROOT_DIR`（便携盘上原本对不上）；
   - `scripts/daemon_keeper.sh`(38)：`DATA`/`AGENT` 按 XLLY_DATA/XLLY_AGENT_DIR/XLLY_ROOT
     解析，并补 `python -m xlly_harness.boot.daemon` 回落；
   - 模板注释里的占位符记号会被替换器污染（已修 win/linux 两处）。
4. 语义确认：`SAFE_RESTART` 常量在 live 代码中**零引用**（仅 `ops/` 一次性补丁脚本提到），
   故改造为零破坏；`analyze()/rewrite()` 判定逻辑一行未动。

### 未完成 / 未验证

- **端到端重启未跑**（`spawn_restart()` 只做过适配器冒烟，没真执行）；
- `utils/os_compat.py` **门面化未做**（D4 决策只落实了一半，
  导致 `tools/shell.py` / `storage/jobs.py` 与适配层形成「双事实源」）；
- Termux / Linux / macOS 仅 py_compile，未实测；
- 端口三源（`self_guard._PORT` / `resume._port()` / `adapter.get_port()`）未收敛；
- `tools/pc_bootstrap.py` 的 `os.kill(pid,15)` 未处理（清单 D1）。

### 交接

详见 **`xlly-harness/HANDOFF-PLATFORM.md`**（含验证命令、地雷清单、下一步优先级）。

---

## 四、W1 验证收尾（2026-10-02 17:25 追加）

端到端重启已实测通过（服务 PID 换代链 4832->32028->7440->34248，连续 3 次生产路径成功），
期间发现并修复 spawn_restart 的 Windows 投递 bug（list2cmdline 引号转义 -> restart_argv 拆参，
commit a43d7a8）。回归对照证实 W1 零回归。详情见 xlly-harness/HANDOFF-PLATFORM.md 第十节。

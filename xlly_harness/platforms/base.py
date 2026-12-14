"""平台适配层抽象基类（BasePlatform）。

[2026-10-02 · 平台适配层重构 W1]

设计原则
--------
1. 业务层（agent/ tools/ safety/ boot/ storage/ events/ workflow/）只依赖本抽象：
   既不出现 `if platform.system() == ...`，也不出现任何平台命令字面量
   （setsid / nohup / taskkill / start / bash -c ...）。
2. 平台差异只允许出现在 `platforms/<平台>/adapter.py` 与 launcher 模板文件里。
3. 依赖方向单向：platforms -> config / config_loader，绝不反向。
   本模块对 config 的引用全部延迟到方法体内，避免 import 环。

为什么要有它
------------
重启链路长期假设 POSIX（setsid/nohup/bash/~/xlly-harness/restart_server.sh），
Windows 上必然失败；此前靠 if-else 零散打补丁，补出过 _pending_resume 漏清、
SAFE_RESTART 写死 POSIX、投递顺序错误三次事故。改为「统一核心 + 平台适配层」后，
业务层调 `get_platform_adapter().spawn_restart()`，平台差异收口在本包内。
"""
from __future__ import annotations

import abc
import os
import shutil
import subprocess
import sys
import time
from ..quiet import note as _qnote

# 数据目录环境变量解析顺序（与 config.ROOT_DIR 保持一致，见 get_root_path）
_ENV_DATA = "XLLY_DATA"
_ENV_ROOT = "XLLY_ROOT"
_ENV_AGENT_DIR = "XLLY_AGENT_DIR"


class UnsupportedPlatformError(RuntimeError):
    """当前系统没有对应适配器。

    禁止「找不到适配器就硬跑 POSIX 命令」——那正是本次重构要终结的模式。
    调用方应当捕获本异常并优雅退出，或降级到明确的提示。
    """


class BasePlatform(abc.ABC):
    """所有平台适配器的抽象基类。"""

    #: 平台标识："win" / "linux" / "macos" / "termux"
    name: str = "base"
    #: 是否 Termux(Android)。终端唤醒锁、termux-* 命令的判据。
    is_termux: bool = False

    # ── 路径 ────────────────────────────────────────────────
    def get_root_path(self) -> str:
        """数据根目录（会话/记忆/密钥/日志都在这下面）。

        解析顺序：XLLY_DATA > XLLY_ROOT > ~/.xlly_harness。

        [决策 D1 · 2026-10-02] 不采用 %APPDATA% / XDG_CONFIG_HOME 作为默认：
        本项目已建立「数据随 U 盘走」的便携语义（拔盘不留痕），
        宿主系统目录只作显式配置项（用户自行把 XLLY_DATA 指过去），不做默认。

        实现上**直接复用 config.ROOT_DIR**（单一事实来源），避免两处各算一套
        导致数据割裂；config 不可用时才按上述顺序兜底。
        """
        try:
            from .. import config as _cfg
            root = getattr(_cfg, "ROOT_DIR", "")
            if root:
                return root
        except Exception as _e:
            _qnote(_e, "platforms/base.py:69")
        return (os.environ.get(_ENV_DATA) or os.environ.get(_ENV_ROOT)
                or os.path.join(os.path.expanduser("~"), ".xlly_harness"))

    def get_agent_dir(self) -> str:
        """代码目录（agent 本体所在仓库根）。

        解析顺序：XLLY_AGENT_DIR > XLLY_ROOT/xlly-harness > 由本文件上溯 > ~/xlly-harness。
        [W3 预告] 取代 upgrade_cmd / self_upgrade / self_repair_mode / boot.resume
        四处写死的 `os.path.expanduser("~/xlly-harness")`。
        """
        env = os.environ.get(_ENV_AGENT_DIR)
        if env and os.path.isdir(env):
            return os.path.abspath(env)
        root = os.environ.get(_ENV_ROOT)
        if root:
            cand = os.path.join(root, "xlly-harness")
            if os.path.isdir(cand):
                return os.path.abspath(cand)
        # 本文件在 <repo>/xlly_harness/platforms/base.py，上溯 3 层即仓库根
        here = os.path.dirname(os.path.abspath(__file__))
        cand = os.path.dirname(os.path.dirname(here))
        if os.path.isdir(os.path.join(cand, "xlly_harness")):
            return cand
        return os.path.expanduser("~/xlly-harness")

    def get_libs_dir(self) -> str:
        """便携依赖隔离目录（PYTHONPATH 用）。找不到返回空串。

        U 盘布局：<根>/runtime/py-libs，agent 在 <根>/xlly-harness。
        """
        env = os.environ.get("XLLY_LIBS")
        if env and os.path.isdir(env):
            return os.path.abspath(env)
        root = os.environ.get(_ENV_ROOT)
        cands = []
        if root:
            cands.append(os.path.join(root, "runtime", "py-libs"))
        cands.append(os.path.join(os.path.dirname(self.get_agent_dir()),
                                  "runtime", "py-libs"))
        for c in cands:
            if os.path.isdir(c):
                return os.path.abspath(c)
        return ""

    def get_port(self) -> int:
        """服务端口。

        [2026-10-03 fix · 自重启失效的真根因]
        必须优先取「本实例的真实端口」。CLI（cli/repl.py._instance_port）按
        终端派生 8801..9000，并且只通过 XLLY_PORT 环境变量传给后端——配置里
        根本没有 [server].port。旧实现只读 config，恒返回 8765，于是
        launcher 拿 8765 去 netstat 找进程，永远匹配不到真实的 8801..9000：
        旧后端杀不掉、新后端又绑到别的端口，用户表现为「重启后 CLI 连不上」。
        优先级：XLLY_PORT > STATE['_server_port']（后端启动时写入）> config > 8765。
        """
        env = os.environ.get("XLLY_PORT")
        if env:
            try:
                return int(env)
            except Exception as _e:
                _qnote(_e, "platforms/base.py:130")
        try:
            from ..state import STATE
            p = STATE.get("_server_port")
            if p:
                return int(p)
        except Exception as _e:
            _qnote(_e, "platforms/base.py:137")
        try:
            from .. import config_loader
            cfg = config_loader.load() or {}
            return int(((cfg.get("server") or {}).get("port")) or 8765)
        except Exception:
            return 8765

    def get_python_exe(self) -> str:
        """重启时用来拉起服务的解释器。

        优先 `sys.executable`——它就是当前正在跑的解释器（便携版/系统版都对），
        拿不到再按平台发现。
        """
        try:
            exe = sys.executable
            if exe and os.path.exists(exe):
                return exe
        except Exception as _e:
            _qnote(_e, "platforms/base.py:156")
        return self._discover_python()

    def _discover_python(self) -> str:
        for c in ("python3", "python"):
            p = shutil.which(c)
            if p:
                return p
        return "python"

    def has_bash(self) -> bool:
        """能否直接执行 bash 脚本（keeper 等 .sh 功能的判据）。

        这是「能力查询」而不是平台判断：业务层问的是「这个功能能不能用」，
        不该写成 `if os.name == "nt"`。Windows 默认返回 False，
        POSIX 家族按实际找不找得到 bash 决定。
        """
        return False

    def bash_path(self) -> str:
        """bash 可执行路径（仅在 has_bash() 为真时有意义）。"""
        return shutil.which("bash") or "bash"

    # ── 业务层用「能力查询」替代 os.name 判断 ─────────────────
    def available_memory_bytes(self) -> int:
        """当前可用物理内存（字节）；探不到返回 0（调用方按未知保守处理）。

        [2026-11-03 平台集中度] 从 `agent/local_launcher` 收上来：原来业务层写
        `if os.name == "nt"` 走 ctypes、否则读 /proc/meminfo。现在差异只在各
        平台 adapter 内（Windows 覆盖为 GlobalMemoryStatusEx）。
        """
        try:
            with open("/proc/meminfo", encoding="utf-8") as f:
                for line in f:
                    if line.lower().startswith("memavailable:"):
                        return int(line.split()[1]) * 1024
        except (OSError, ValueError, IndexError):
            pass
        try:
            return (int(os.sysconf("SC_AVPHYS_PAGES"))
                    * int(os.sysconf("SC_PAGE_SIZE")))
        except (ValueError, OSError, AttributeError):
            return 0

    # ── 进程资源探针（压测/诊断用，业务层不依赖）────────────────
    def proc_fd_count(self) -> int:
        """当前进程打开的**文件句柄数**；探不到返回 -1。

        [2026-11-09 并发承载量实测] 句柄泄漏是「几十会话并发」最隐蔽的
        天花板：每个快照写盘、每个日志句柄都可能多留一个 fd，跑得越久越
        接近系统上限。这里提供统一探测口，Windows 由 adapter 覆盖为
        GetProcessHandleCount，POSIX 读 /proc/self/fd（macOS 覆盖 /dev/fd）。

        返回 -1 表示**未知**，调用方不得把 -1 当成「零句柄」。
        """
        for path in ("/proc/self/fd", "/dev/fd"):
            try:
                return len(os.listdir(path))
            except OSError:
                continue
        return -1

    def proc_rss_bytes(self) -> int:
        """当前进程**峰值常驻内存**（字节）；探不到返回 -1。

        Linux/Termux 读 /proc/self/status 的 VmHWM（High Water Mark，正好是
        峰值而不是瞬时值）；其余平台由 adapter 覆盖。返回 -1 = 未知。
        """
        try:
            with open("/proc/self/status", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("VmHWM:"):
                        return int(line.split()[1]) * 1024
        except (OSError, ValueError, IndexError):
            pass
        try:
            import resource
            # Linux 的 ru_maxrss 单位是 KB（macOS 是字节，故 macOS 单独覆盖）
            return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) * 1024
        except Exception:
            return -1

    def find_bash(self) -> str:
        """找一个**真能执行**的 bash 路径；找不到返回空串。

        与 has_bash() 的分工：has_bash 是「这个平台要不要跑 .sh 功能」
        （Windows 默认 False）；find_bash 是「机器上有没有可用的 bash」
        （Windows 上通常是 Git Bash —— 自我升级跑 run_tests.sh 需要它）。
        Windows adapter 会跳过 0 字节的 Store 执行别名。
        """
        return shutil.which("bash") or ""

    # ── Shell 执行 ──────────────────────────────────────────
    @abc.abstractmethod
    def shell_argv(self, cmd: str):
        """把一条 shell 命令包装成可直接交给 subprocess 的 args。

        posix: [bash, "-c", cmd]
        win:   '"<COMSPEC>" /c cmd'（**完整命令行字符串**）

        [0.28 fix] win 侧刻意返回字符串而不是列表：列表会被
        subprocess.list2cmdline() 重新加引号，把命令内的 `"` 转义成 `\"`，
        cmd.exe 解析不了（详见 win/adapter.shell_argv 的实测记录）。
        返回类型因此是「列表或字符串」，调用方(u_compat.shell_popen /
        exec_shell)一律原样透传给 subprocess，两者都支持。
        """

    def exec_shell(self, cmd: str, timeout: float = 30):
        """执行一条 shell 命令，返回 (rc, stdout, stderr)。不抛异常。"""
        try:
            p = subprocess.run(self.shell_argv(cmd), capture_output=True,
                               timeout=timeout)
            out = (p.stdout or b"").decode("utf-8", "ignore")
            err = (p.stderr or b"").decode("utf-8", "ignore")
            return p.returncode, out, err
        except Exception as e:  # 超时 / 找不到解释器 / 权限
            return 1, "", f"{type(e).__name__}: {e}"

    # ── 后台进程 ────────────────────────────────────────────
    def env_for_child(self) -> dict:
        """后台子进程所需的环境（重启脚本与看门狗都要用）。

        三个必须显式传下去的东西：
        - XLLY_DATA：子进程要落到同一个数据目录（便携语义），
          即使当前进程是从环境继承来的也要钉死，避免子进程回落 ~/.xlly_harness；
        - PYTHONPATH：agent 目录 + 便携依赖目录（免 pip install 也能 import）；
        - UTF-8：中文路径/输出不乱码。

        [2026-10-22 fix · 自重启静默自杀根因]
        必须 pop 掉 XLLY_PARENT_PID：它表示「拉起本后端的那个 CLI/TUI」的 pid。
        重启脚本与它的新后端是**接替**旧后端，不是旧客户端的子进程；如果继承
        这个变量，新后端的看门狗会盯着一个早已退出（或即将退出）的旧客户端，
        5 秒宽限期一过就 os._exit(0) —— 现场表现为「重启后后端 5~17 秒静默消失」。
        重启后的归属由客户端重连时调 POST /v1/server/parent 显式接管。
        """
        env = dict(os.environ)
        env.pop("XLLY_PARENT_PID", None)
        env["XLLY_DATA"] = self.get_root_path()
        env.setdefault("PYTHONUTF8", "1")
        env.setdefault("PYTHONIOENCODING", "utf-8")
        libs = self.get_libs_dir()
        parts = [self.get_agent_dir()]
        if libs:
            parts.append(libs)
        old = env.get("PYTHONPATH") or ""
        if old:
            parts.append(old)
        env["PYTHONPATH"] = (";" if self.name == "win" else ":").join(parts)
        return env

    @abc.abstractmethod
    def background_kwargs(self) -> dict:
        """脱离当前进程组的 Popen 参数。

        win:  creationflags=CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS
        posix: start_new_session=True（等价 setsid）
        注意：Windows 上 start_new_session 是 POSIX 专属，传了也不产生脱离语义。
        """

    def foreground_kwargs(self) -> dict:
        """普通前台 shell 执行的平台附加参数（Popen/run 共用）。

        win: CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW（无窗口、独立组，
            但不脱离 stdio——区别于 background_kwargs 的 DETACHED 重启语义）；
        posix: {"start_new_session": True}（与 tools/shell 既有行为一致，
            对 run() 等待型调用无副作用）。
        [2026-10-02 W2] 新增：utils/os_compat.popen_platform_kwargs 委托到这里，
        events/workflow/error/worker/repair 的裸 shell=True 全部经收口层。
        """
        return {}

    def start_background_process(self, argv, cwd=None, log=None):
        """起一个脱离当前进程组的后台进程。成功返回 Popen，失败返回 None。"""
        kw = dict(self.background_kwargs())
        kw["env"] = self.env_for_child()
        fh = None
        try:
            if log:
                try:
                    os.makedirs(os.path.dirname(log), exist_ok=True)
                except Exception as _e:
                    _qnote(_e, "platforms/base.py:260")
                fh = open(log, "ab")
                kw.update(stdout=fh, stderr=fh, stdin=subprocess.DEVNULL)
            else:
                kw.update(stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL,
                          stdin=subprocess.DEVNULL)
            if cwd and os.path.isdir(cwd):
                kw["cwd"] = cwd
            return subprocess.Popen(list(argv), **kw)
        except Exception:
            return None
        finally:
            # Popen 已持有句柄副本，本地这份可以关
            if fh is not None:
                try:
                    fh.close()
                except Exception as _e:
                    _qnote(_e, "platforms/base.py:278")

    # ── 进程管理 ────────────────────────────────────────────
    @property
    def posix_shell(self) -> bool:
        """本机 shell 是否按 POSIX 引号/拆词规则解析。

        [2026-10-26 审计] `arch/port.py` 原来直接写 `os.name != "nt"` 来选
        shlex 的 posix 模式，违反「平台差异集中在 platforms/」。这里把事实
        收进适配器：win 的 cmd.exe 不是 POSIX 解析，其余三平台是。
        """
        return self.name != "win"

    @abc.abstractmethod
    def process_alive(self, pid: int) -> bool:
        """进程是否存活。

        **绝对禁止 os.kill(pid, 0)**：Windows 上 os.kill 对非 CTRL_* 信号
        一律 TerminateProcess——探活会变成击杀（实测直接终止进程组）。
        """

    @abc.abstractmethod
    def kill_process(self, pid: int, force: bool = False) -> bool:
        """结束进程。win 走 taskkill /T，posix 走 SIGTERM(->SIGKILL)。"""

    def kill_tree(self, pid: int, grace: float = 0.4) -> bool:
        """结束**整棵进程树**（后台任务用）：先温和，grace 秒后仍在则强杀。

        [2026-10-26 WP4] 这是 `storage/jobs` 原先自带的平台事实：
          - win：`taskkill /F /T`（没有 SIGTERM 等价物，直接强杀整树）；
          - posix：向**进程组**发 SIGTERM → grace → 仍在则 SIGKILL
            （后台任务用 start_new_session 起，pgid == pid）。
        默认实现只针对单 pid；两个家族都覆盖了它，默认分支是给未来平台兜底。

        返回是否**发起了**终止动作（不保证对端一定已退出，调用方应按需探活）。
        """
        if not pid or int(pid) <= 0:
            return False
        ok = self.kill_process(int(pid), force=False)
        if not ok:
            return self.kill_process(int(pid), force=True)
        if grace > 0:
            time.sleep(float(grace))
        if self.process_alive(int(pid)):
            return self.kill_process(int(pid), force=True)
        return True

    # ── 终端 ────────────────────────────────────────────────
    def get_terminal_size(self, default=(80, 20)):
        """安全取终端尺寸，取不到回退 default（Windows 重定向下不抛 OSError）。"""
        try:
            s = shutil.get_terminal_size(default)
            return (int(s.columns) or default[0], int(s.lines) or default[1])
        except Exception:
            return default

    # ── 重启（W1 核心）──────────────────────────────────────
    def launcher_filename(self) -> str:
        """物化后的重启脚本文件名（按平台后缀）。"""
        return "restart_launcher.bat" if self.name == "win" else "restart_launcher.sh"

    @abc.abstractmethod
    def launcher_template(self) -> str:
        """包内 launcher 模板的**文本内容**（含 @占位符@）。

        占位符：@AGENT_DIR@ @DATA_DIR@ @LIBS_DIR@ @PYTHON@ @PORT@ @LOG_DIR@
        模块内不留任何硬编码绝对路径——路径在物化时才注入。
        """

    def launcher_path(self) -> str:
        """物化目标：数据根目录下（随盘走，不污染宿主）。"""
        return os.path.join(self.get_root_path(), self.launcher_filename())

    def _render(self, text: str) -> str:
        agent = self.get_agent_dir()
        repl = {
            "@AGENT_DIR@": agent,
            "@DATA_DIR@": self.get_root_path(),
            "@LIBS_DIR@": self.get_libs_dir(),
            "@PYTHON@": self.get_python_exe(),
            "@PORT@": str(self.get_port()),
            "@LOG_DIR@": os.path.join(self.get_root_path(), "logs"),
        }
        for k, v in repl.items():
            text = text.replace(k, v)
        return text

    def ensure_launcher(self) -> str:
        """把模板物化成本平台脚本，返回脚本路径。

        幂等：内容一致就不重写（避免每次重启都改 mtime）。
        """
        path = self.launcher_path()
        body = self._render(self.launcher_template())
        newline = "\r\n" if self.name == "win" else "\n"
        try:
            old = ""
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8", newline="") as f:
                    old = f.read()
            norm_old = old.replace("\r\n", "\n")
            if norm_old == body.replace("\r\n", "\n"):
                return path
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8", newline=newline) as f:
                f.write(body)
            if self.name != "win":
                try:
                    os.chmod(path, 0o755)
                except Exception as _e:
                    _qnote(_e, "platforms/base.py:356")
        except Exception:
            return path
        return path

    @abc.abstractmethod
    def get_restart_cmd(self) -> str:
        """安全重启的 **shell 命令字符串**。

        为什么是字符串：self_guard 会把 agent 的危险命令改写成这条命令，
        再交给 run_shell 工具执行（loop.py 写入 tool_calls 的 arguments），
        因此必须是一条当前平台 shell 能直接跑的命令。
        """

    def restart_argv(self) -> list:
        """把重启命令变成可直接 Popen 的 argv（start_background_process 用）。

        默认整串交给平台 shell（POSIX 的 bash -c 走 execve，由 shell 自己
        解析引号，不经过 Windows 的 list2cmdline 二次转义，因此默认安全）。
        [2026-10-02 fix] Windows 上 `start "" /min "<path>"` 整串塞进
        shell_argv() 会被 list2cmdline 写成 \"，cmd 解析不了，症状是
        「已投递（返回 pid）但 launcher 从未运行」——win 侧覆盖见 win/adapter.py。
        """
        return self.shell_argv(self.get_restart_cmd())

    def spawn_restart(self, log: str = ""):
        """投递安全重启（脱离进程组）。返回 (ok, 说明文字)。

        resume_tools.restart_safely 与看门狗共用这一个入口——单一代码路径，
        避免「改写路径」与「直接投递路径」行为分叉（历史上正是这样出的事故）。
        """
        try:
            self.ensure_launcher()
            argv = self.restart_argv()
        except UnsupportedPlatformError as e:
            return False, str(e)
        except Exception as e:
            return False, f"准备重启脚本失败：{type(e).__name__}: {e}"
        logfile = log or os.path.join(self.get_root_path(), "logs", "restart.log")
        # [2026-10-02 fix] log 参数去掉：投递 cmd 的 stdout 挂在 restart.log
        # 上会让 launcher.bat 内部的 >> 写入共享冲突（父句柄持锁），日志静默丢失。
        p = self.start_background_process(argv,
                                          cwd=self.get_agent_dir())
        if p is None:
            return False, "投递重启进程失败（无法创建后台进程）"
        return True, f"已投递安全重启（pid {p.pid}），独立于当前进程"

    # ── 平台服务 ────────────────────────────────────────────
    @abc.abstractmethod
    def open_path(self, target: str) -> bool:
        """用系统默认程序打开文件/URL。"""

    def acquire_wake_lock(self) -> bool:
        """防休眠（仅 Termux 有意义）。"""
        return False

    def release_wake_lock(self) -> bool:
        return False

    def check_permissions(self) -> dict:
        """平台权限自检（macOS TCC 等）。默认无需检查。"""
        return {}

    # ── 敏感文件权限 ────────────────────────────────────────
    def secure_file(self, path: str):
        """把敏感文件收成「只有本用户可读写」，返回 (ok, detail)。

        POSIX 上 `chmod 600` 就是全部语义。
        **Windows 上不是**：`os.chmod` 只动只读位，600 等于没设 —— 文件仍继承
        目录的 `BUILTIN\\Users:(I)(RX)`，也就是同机任何账户都能读密钥。
        这条长期是空操作（0.34 验收漏项），所以 Windows 适配器必须覆盖本方法走 ACL。
        """
        try:
            os.chmod(path, 0o600)
            return (True, "chmod 600")
        except Exception as _e:
            return (False, "%s: %s" % (type(_e).__name__, _e))
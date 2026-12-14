"""Windows 平台适配器。

[2026-10-02 · 平台适配层重构 W1]

Windows 与 POSIX 的四处关键语义差异（都在这里收口）：
1. shell：没有 bash，命令走 `cmd.exe /c`（COMSPEC 环境变量优先）。
2. 脱离进程组：POSIX 的 `start_new_session` 在 Windows **无效**（它是 POSIX 专属，
   过去在这里传了也不产生脱离语义）；正确做法是
   `CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS`。
3. 探活：`os.kill(pid, 0)` 在 Windows 会把非 CTRL_* 信号交给 TerminateProcess，
   **探活变成击杀**；这里改用 OpenProcess + GetExitCodeProcess。
4. 杀进程：没有 SIGTERM，用 `taskkill /T (/F)`。
"""
from __future__ import annotations

import os
import subprocess

from ..base import BasePlatform
from ...quiet import note as _qnote


class WindowsAdapter(BasePlatform):
    name = "win"

    # ── shell ───────────────────────────────────────────────
    def shell_argv(self, cmd: str):
        """返回**完整命令行字符串**（不是 argv 列表）。

        [0.28 fix] 原来返回 [comspec, "/c", cmd]，而 subprocess.Popen 收到
        **列表**时会先过一遍 list2cmdline() 重新加引号：命令里本来就有的
        `"` 被转义成 `\"`，cmd.exe 不认识这种转义。实测后果：
            echo "hello world"       -> 原样回显 \"hello world\"
            python -c "print(1)"     -> (无输出)
            python -c "import sys"   -> SyntaxError: unterminated string literal
        这三条正是「执行 Python/Node 代码片段」的日常用法。
        （同一个坑以前在「安全重启投递」上踩过，见 platforms/base.py:370-372；
        当时的处理是绕开内嵌引号，没修根因，所以通用命令仍然中招。）

        返回字符串时 Popen 把整串直接交给 CreateProcess，不再二次转义。
        POSIX 侧不动：那边是 [bash, "-c", cmd] 列表，execve 不加引号，本来就对。
        """
        comspec = os.environ.get("COMSPEC") or "cmd.exe"
        # ① COMSPEC 可能带空格，整体加引号；
        # ② **整条命令再包一层引号**：cmd /c 的规则是「若 /c 后不是恰好两个
        #    引号且其间为可执行文件名，就剥掉开头引号与最后一个引号」。
        #    命令里一旦出现「引号包住的程序路径」（如
        #    "L:\...\python.exe" -c "print(1)"，4 个引号）就会被剥坏：
        #        cmd.exe /c "L:\...\python.exe" -c "print(1)"
        #        -> 剥成 L:\...\python.exe" -c "print  -> 不是内部或外部命令
        #    再包一层后，被剥掉的正好是外层那一对，命令原样送达。
        #    实测对照见 tests/shell_quote_test.py 与 staging 的 verify_cmdquote.py：
        #    裸接 6 用例里带引号路径的全挂；再包一层 6 个全过（含 && 场景）。
        return '"%s" /c "%s"' % (comspec, cmd)

    # ── 后台进程 ────────────────────────────────────────────
    def background_kwargs(self) -> dict:
        """CREATE_NEW_PROCESS_GROUP(0x200) | DETACHED_PROCESS(0x8)。

        DETACHED_PROCESS：不继承控制台，父进程/控制台关闭后仍存活。
        （CREATE_NO_WINDOW 在 DETACHED_PROCESS 存在时会被忽略，故不叠加。）
        """
        flags = (getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
                 | getattr(subprocess, "DETACHED_PROCESS", 0x00000008))
        return {"creationflags": flags}

    def foreground_kwargs(self) -> dict:
        # 无窗口 + 独立进程组。不用 DETACHED（那是重启专用：会脱离 stdio
        # 管道，普通命令还要靠管道回传输出）。
        flags = (getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
                 | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
        return {"creationflags": flags} if flags else {}

    # ── 能力查询（业务层不再写 os.name）─────────────────────
    def available_memory_bytes(self) -> int:
        """GlobalMemoryStatusEx 的 ullAvailPhys；失败返回 0。"""
        try:
            import ctypes

            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            st = _MEMORYSTATUSEX()
            st.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                return int(st.ullAvailPhys)
        except Exception as _e:                                  # noqa: BLE001
            _qnote(_e, "platforms/win/adapter:available_memory_bytes")
        return 0

    # ── 进程资源探针（压测/诊断用）─────────────────────────────
    def proc_fd_count(self) -> int:
        """GetProcessHandleCount；失败返回 -1（未知，不冒充 0）。

        [2026-11-09] 必须显式声明 argtypes/restype：`GetCurrentProcess`
        默认按 c_int 返回，伪句柄被截断，实测调用直接返回 0（失败）。
        """
        try:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            k32.GetProcessHandleCount.restype = wintypes.BOOL
            k32.GetProcessHandleCount.argtypes = [
                wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
            n = wintypes.DWORD(0)
            if k32.GetProcessHandleCount(k32.GetCurrentProcess(),
                                         ctypes.byref(n)):
                return int(n.value)
        except Exception as _e:                                  # noqa: BLE001
            _qnote(_e, "platforms/win/adapter:proc_fd_count")
        return -1

    def proc_rss_bytes(self) -> int:
        """PeakWorkingSetSize —— Windows 的**峰值**常驻内存；失败返回 -1。"""
        try:
            import ctypes
            from ctypes import wintypes

            class _PMC(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            fn = getattr(psapi, "GetProcessMemoryInfo", None)
            if fn is None:
                fn = getattr(k32, "K32GetProcessMemoryInfo", None)
            if fn is None:
                return -1
            fn.restype = wintypes.BOOL
            fn.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PMC),
                           wintypes.DWORD]
            pmc = _PMC()
            pmc.cb = ctypes.sizeof(_PMC)
            if fn(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
                return int(pmc.PeakWorkingSetSize)
        except Exception as _e:                                  # noqa: BLE001
            _qnote(_e, "platforms/win/adapter:proc_rss_bytes")
        return -1

    def find_bash(self) -> str:
        """找一个真能执行的 bash：PATH + 常见 Git 安装位置，跳过 Store 别名。

        [2026-10-29 实测] PATH 里可能同时有 Git Bash 和
        `WindowsApps\\bash.exe`（Microsoft Store 执行别名）。后者在本机实测是
        **0 字节**，exec 时报 WinError 1920；`shutil.which` 只返回第一个命中，
        可能正好是它。
        [2026-11-03] 另外 Git Bash 常常**不在 PATH** 里（本机就是），所以再扫
        常见安装目录；阈值从 65536 放宽到 1024 —— Git 的 `bin\\bash.exe` 只有
        47KB（正常包装器），65536 会把可用候选误杀，而 0 字节别名仍被排除。
        """
        cands = []
        for seg in (os.environ.get("PATH") or "").split(os.pathsep):
            if seg:
                cands.append(os.path.join(seg, "bash.exe"))
        for root in (os.environ.get("ProgramFiles") or r"C:\Program Files",
                     os.environ.get("ProgramW6432") or "",
                     os.environ.get("LOCALAPPDATA") or ""):
            if not root:
                continue
            for sub in (r"Git\bin\bash.exe", r"Git\usr\bin\bash.exe",
                        r"Programs\Git\bin\bash.exe",
                        r"Programs\Git\usr\bin\bash.exe"):
                cands.append(os.path.join(root, sub))
        for cand in cands:
            try:
                if os.path.isfile(cand) and os.path.getsize(cand) > 1024:
                    return cand
            except OSError:
                continue
        return ""

    # ── 进程管理 ────────────────────────────────────────────
    def process_alive(self, pid: int) -> bool:
        """OpenProcess + GetExitCodeProcess 判活（绝不 os.kill）。"""
        import ctypes
        try:
            pid = int(pid)
        except Exception:
            return False
        if pid <= 0:
            return False
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        try:
            k32 = ctypes.windll.kernel32
            h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not h:
                return False
            try:
                code = ctypes.c_ulong()
                if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                    return False
                return int(code.value) == STILL_ACTIVE
            finally:
                k32.CloseHandle(h)
        except Exception:
            return False

    def kill_process(self, pid: int, force: bool = False) -> bool:
        try:
            pid = int(pid)
        except Exception:
            return False
        if pid <= 0:
            return False
        # /T 连同子进程；/F 强杀（本平台没有优雅的 SIGTERM 等价物）
        argv = ["taskkill", "/PID", str(pid), "/T"]
        if force:
            argv.append("/F")
        try:
            p = subprocess.run(argv, capture_output=True, timeout=15)
            return p.returncode == 0
        except Exception:
            return False

    def kill_tree(self, pid: int, grace: float = 0.4) -> bool:
        """Windows：直接 `taskkill /F /T` 收整棵树。

        [2026-10-26 WP4] 本平台没有 SIGTERM 等价物，`grace` 不适用；
        与原 `storage/jobs` 内的 taskkill 分支语义一致（/F + /T 一起给）。
        """
        return self.kill_process(pid, force=True)

    # ── 解释器发现 ──────────────────────────────────────────
    def _discover_python(self) -> str:
        """便携 Python 优先（U 盘自带，免安装），再 py 启动器，再 PATH。"""
        parent = os.path.dirname(self.get_agent_dir())
        cand = os.path.join(parent, "runtime", "winpython", "python.exe")
        if os.path.isfile(cand):
            return cand
        try:
            p = subprocess.run(["py", "-3", "-c", "import sys;print(sys.executable)"],
                               capture_output=True, timeout=15)
            exe = (p.stdout or b"").decode("utf-8", "ignore").strip()
            if exe and os.path.isfile(exe):
                return exe
        except Exception as _e:
            _qnote(_e, "platforms/win/adapter.py:130")
        return super()._discover_python()

    # ── 重启 ────────────────────────────────────────────────
    def launcher_template(self) -> str:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "launcher.bat")
        try:
            with open(path, "r", encoding="utf-8") as f:
                return f.read()
        except Exception:
            from ..base import UnsupportedPlatformError
            raise UnsupportedPlatformError(
                f"缺少 Windows 平台的重启模板：{path}")

    def get_restart_cmd(self) -> str:
        """`start` 是 cmd 内建：新窗口、最小化、独立于当前控制台。

        引号写法 `start "" /min "<path>"` 是处理含空格路径的标准姿势
        （第一个引号参数被 start 当作窗口标题）。
        """
        path = self.ensure_launcher()
        return f'start "" /min "{path}"'

    def restart_argv(self) -> list:

        """cmd /c 直投 launcher（不经外层 start）。

        [2026-10-02 fix x2] v1：整串内嵌引号被 list2cmdline 写成 \\"，
        cmd 解析不了，投递返回 pid 但 launcher 从未运行（已修）。
        v2：拆参投递后仍发现，全新物化的 bat 首次经 start 投递会被静默
        吞掉——疑为 AV 脚本扫描拦截首次执行，两个全新隔离根均复现，
        预热后 start 投递才稳定。
        终版：launcher 内部本就用 start "" /min 把服务拉成脱离进程，
        外层 start 纯属多余；改 cmd /c 直投，无窗口副作用，绕开首扫描竞态。
        """
        comspec = os.environ.get("COMSPEC") or "cmd.exe"
        return [comspec, "/c", self.ensure_launcher()]

    # ── 平台服务 ────────────────────────────────────────────
    def open_path(self, target: str) -> bool:
        try:
            os.startfile(target)  # noqa: S606 - Windows 专用 API
            return True
        except Exception:
            return False

    # ── 敏感文件权限 ────────────────────────────────────────
    def secure_file(self, path: str):
        """Windows 走 ACL（`os.chmod` 在这里只动只读位，600 等于没设）。

        做法：断开继承（`/inheritance:r`），只保留 **当前用户 + SYSTEM + Administrators**。
        保留后两者是有意的：删掉会让服务、备份、杀软扫描失去访问权，而本机管理员
        本来就能接管文件，去掉这两条只是"看起来更安全"的假安全。
        验收口径是「不再有继承来的 `BUILTIN\\Users` 读权限」，不是「全世界只有一个人能读」。
        """
        user = (os.environ.get("USERNAME") or "").strip()
        if not user:
            return (False, "USERNAME 为空，无法确定收口对象")
        grants = ["%s:F" % user, "SYSTEM:F", "Administrators:F"]
        try:
            p = subprocess.run(
                ["icacls", path, "/inheritance:r", "/grant:r"] + grants,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=30,
            )
        except Exception as _e:
            return (False, "icacls 调用失败: %s: %s" % (type(_e).__name__, _e))
        if p.returncode != 0:
            return (False, "icacls rc=%d" % p.returncode)
        # 复核：icacls 在**不支持 ACL 的卷上照样返回 0**（实测 E: 是 FAT32，
        # 设完仍是「未设置任何权限。所有用户都具有完全控制权限」= 无 DACL）。
        # 所以绝不能只看返回码，必须回读确认 ACL 真的存在。
        try:
            q = subprocess.run(["icacls", path], stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, timeout=30)
            text = q.stdout.decode("mbcs", "replace")
        except Exception as _e:
            return (False, "复核失败: %s" % _e)
        if "未设置任何权限" in text or "no permissions are set" in text.lower():
            return (False, "卷不支持 ACL（FAT32/exFAT）：文件无 DACL，所有本地用户可读 "
                           "—— 该卷上无法靠权限位保护密钥")
        # [2026-10-26 修·误报] 继承检查只看**权限项**。`Mandatory Label\...(I)(NW)`
        # 是卷继承来的**完整性标签**，`/inheritance:r` 按设计不会移除它；它不是
        # 权限项、不授予任何用户读权限。原来一刀切 `"(I)" in text`，在低完整性卷/
        # 受策略保护的盘（实测仓库所在 E:）会把已经收口的文件误判成「仍有继承权限项」，
        # 使 `secret_perm_test` 的「结论与卷的真实能力一致」失败。
        _inherited_perms = [
            ln for ln in text.splitlines()
            if "(I)" in ln and "Mandatory Label" not in ln and "强制标签" not in ln
        ]
        if _inherited_perms:
            return (False, "仍有继承权限项")
        if user.lower() not in text.lower():
            return (False, "复核：ACL 里找不到当前用户 %s" % user)
        return (True, "acl: " + ",".join(grants))
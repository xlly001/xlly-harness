"""POSIX 家族共享实现（Linux / macOS / Termux）。

[2026-10-02 · 平台适配层重构 W1]

三个 POSIX 平台的 shell 调用、进程组脱离、探活、杀进程语义完全一致，
差异只在「默认打开方式 / 唤醒锁 / launcher 模板 / 平台名」。
所以这里放共享实现，具体平台继承后只覆盖差异项，不做重复代码。
"""
from __future__ import annotations

import os
import shutil
import signal
import time

from .base import BasePlatform


def _safe_pid(pid):
    try:
        value = int(pid)
    except (TypeError, ValueError):
        return 0
    return value if value > 0 else 0


def _proc_is_zombie(pid):
    """Linux /proc 里已退出但尚未被父进程回收的状态是 Z/X。"""
    try:
        with open("/proc/%d/stat" % pid, "r", encoding="utf-8",
                  errors="replace") as f:
            tail = f.read().rsplit(")", 1)[-1].split()
        return bool(tail) and tail[0] in ("Z", "X", "x")
    except OSError:
        return False


class PosixPlatform(BasePlatform):
    """POSIX 基类：Linux/macOS/Termux 共有行为。"""

    name = "posix"

    def bash_path(self) -> str:
        """bash 解释器。Termux 的 bash 在 $PREFIX/bin，shutil.which 能命中。"""
        return shutil.which("bash") or "/bin/sh"

    def has_bash(self) -> bool:
        return shutil.which("bash") is not None

    def shell_argv(self, cmd: str) -> list:
        return [self.bash_path(), "-c", cmd]

    def background_kwargs(self) -> dict:
        # start_new_session=True 即 setsid：新会话 + 新进程组，
        # 父进程被杀不会连坐（这正是「脱离进程组安全重启」的实现方式）。
        return {"start_new_session": True}

    def foreground_kwargs(self) -> dict:
        # POSIX 家族：shell 子进程独立成会话（与 tools/shell 既有行为一致）。
        return {"start_new_session": True}

    def process_alive(self, pid: int) -> bool:
        """POSIX 上用 kill(pid, 0) 探活是**正确**的（与 Windows 语义相反）。"""
        pid = _safe_pid(pid)
        if not pid:
            return False
        try:
            os.kill(pid, 0)
            return not _proc_is_zombie(pid)
        except ProcessLookupError:
            return False
        except PermissionError:
            # 进程存在但不属于当前用户
            return True
        except Exception:
            return False

    def kill_process(self, pid: int, force: bool = False) -> bool:
        pid = _safe_pid(pid)
        if not pid:
            return False
        sig = signal.SIGKILL if force else signal.SIGTERM
        try:
            os.kill(pid, sig)
            return True
        except Exception:
            return False

    def kill_tree(self, pid: int, grace: float = 0.4) -> bool:
        """POSIX：向**整个进程组**发信号（后台任务 start_new_session 起，
        进程组 id == 进程 id）。先 SIGTERM，grace 秒后仍在则 SIGKILL。

        [2026-10-26 WP4] 与 `storage/jobs._kill_pid_tree` 的原语义逐条对齐：
        只杀单 pid 会漏掉 shell 里的内层进程（它们还在写输出文件）。
        """
        pid = _safe_pid(pid)
        if not pid:
            return False
        try:
            pgid = os.getpgid(pid)
        except Exception:
            pgid = pid

        def _sig(sig):
            try:
                os.killpg(pgid, sig)
                return True
            except Exception as _e:                              # noqa: BLE001
                from ..quiet import note as _qnote
                _qnote(_e, "platforms/posix:kill_tree")
                return False

        if not _sig(signal.SIGTERM):
            return _sig(signal.SIGKILL)
        if grace > 0:
            time.sleep(float(grace))
        if self.process_alive(pid):
            return _sig(signal.SIGKILL)
        return True

    def _discover_python(self) -> str:
        """便携运行时优先：<根>/runtime/{linux,macos}/bin/python3，再回系统。"""
        parent = os.path.dirname(self.get_agent_dir())
        for rel in ("runtime/linux/bin/python3", "runtime/macos/bin/python3"):
            cand = os.path.join(parent, rel)
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                return cand
        return super()._discover_python()

    def launcher_template(self) -> str:
        # linux / macos / termux 三平台模板同名，目录由 self.name 区分
        fn = "launcher.sh"
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            self.name, fn)
        try:
            with open(path, "r", encoding="utf-8") as f:
                return f.read()
        except Exception:
            # 模板缺失不许静默硬跑：抛出明确错误，由 spawn_restart 转成提示
            from .base import UnsupportedPlatformError
            raise UnsupportedPlatformError(
                f"缺少 {self.name} 平台的重启模板：{path}")
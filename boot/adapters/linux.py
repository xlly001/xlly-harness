"""Linux 桌面适配器（非 Termux）。"""
import os
import shutil
import subprocess
import sys

from .base import BaseAdapter, python_at_least


class LinuxAdapter(BaseAdapter):
    name = "linux"
    display_name = "Linux"

    # 依次尝试的图形终端；bash -c 尾挂 exec bash 保持窗口不关
    _TERMINALS = (
        ("gnome-terminal", ("gnome-terminal", "--", "bash", "-c")),
        ("konsole", ("konsole", "-e", "bash", "-c")),
        ("xterm", ("xterm", "-e", "bash", "-c")),
    )

    def detect(self) -> bool:
        if sys.platform != "linux":
            return False
        # Termux 同样报 sys.platform == 'linux'，让位给 TermuxAdapter
        return "com.termux" not in os.environ.get("PREFIX", "")

    def ensure_runtime(self) -> bool:
        exe = shutil.which("python3") or shutil.which("python")
        if not exe:
            print("[!!] 未找到 python3：请用系统包管理器安装 (apt/dnf/pacman)")
            return False
        if not python_at_least(exe):
            print(f"[!!] {exe} 版本需 >= 3.10")
            return False
        return True

    def open_terminal(self, cmd: str) -> None:
        for name, prefix in self._TERMINALS:
            if shutil.which(name):
                subprocess.Popen([*prefix, f"{cmd}; echo; exec bash"], cwd=str(self.root))
                return
        print(f"[!!] 未找到图形终端，请手动在终端执行:\n    {cmd}")

    def preferred_mode(self) -> str:
        return "tui"

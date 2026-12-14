"""macOS 适配器。"""
import shutil
import subprocess
import sys

from .base import BaseAdapter, python_at_least


class MacOSAdapter(BaseAdapter):
    name = "macos"
    display_name = "macOS"

    def detect(self) -> bool:
        return sys.platform == "darwin"

    def ensure_runtime(self) -> bool:
        exe = shutil.which("python3")
        if not exe:
            print("[!!] 未找到 python3：请先执行 `xcode-select --install`")
            return False
        if not python_at_least(exe):
            print(f"[!!] {exe} 版本需 >= 3.10")
            return False
        return True

    def open_terminal(self, cmd: str) -> None:
        # do script 走 sh -c，单引号包路径防空格
        script = f'tell application "Terminal" to do script "cd \'{self.root}\'; {cmd}"'
        subprocess.run(["osascript", "-e", script], check=False)

    def preferred_mode(self) -> str:
        return "tui"

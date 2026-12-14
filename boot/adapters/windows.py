"""Windows 适配器。

调研结论（docs/RESEARCH.md §6）：无系统 Python 时优先 U 盘便携运行时
（WinPython dot，约 18MB），只给下载指引、不自动下载（U 盘场景常离线）。
"""
import shutil
import subprocess
import sys

from .base import BaseAdapter


class WindowsAdapter(BaseAdapter):
    name = "windows"
    display_name = "Windows"

    def detect(self) -> bool:
        return sys.platform == "win32"

    def ensure_runtime(self) -> bool:
        if shutil.which("python") or shutil.which("py"):
            return True
        portable = self.root / "runtime" / "winpython" / "python.exe"
        if portable.exists():
            print(f"[*] 使用 U 盘便携运行时: {portable}")
            return True
        print("[!!] 未找到 Python 3.10+，二选一：")
        print("     1) 安装官方 Python: https://www.python.org/downloads/windows/")
        print("     2) 把便携运行时解压到 runtime\\winpython\\（本 U 盘出厂应已带）")
        print("        https://www.python.org/ftp/python/3.12.8/"
              "python-3.12.8-embed-amd64.zip")
        return False

    def open_terminal(self, cmd: str) -> None:
        # 优先 Windows Terminal，回退 cmd.exe start
        if shutil.which("wt.exe"):
            subprocess.Popen(["wt.exe", "new-tab", "cmd", "/k", cmd], cwd=str(self.root))
        else:
            subprocess.Popen(["cmd", "/c", "start", "cmd", "/k", cmd], cwd=str(self.root))

    def preferred_mode(self) -> str:
        # [2026-10-01] 桌面默认全屏工作台而不是行式 repl：
        # wui 的主区+右栏布局、Windows 原生逐键输入（input_win.py）都已实现，
        # 行式单列界面是给手机小屏设计的，搬到大屏白白浪费空间。
        # 两者共用同一条数据通路，会话完全互通，随时可切回 --mode tui。
        return "wui"

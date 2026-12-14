"""Android / Termux 适配器。

调研结论（docs/RESEARCH.md §1）：Termux 原生 TUI 触摸滚动体验差，
手机端优先引导浏览器 Web 模式，TUI 仅作保底。
"""
import os
import shutil
import subprocess

from .base import BaseAdapter


class TermuxAdapter(BaseAdapter):
    name = "termux"
    display_name = "Android (Termux)"

    def detect(self) -> bool:
        # $PREFIX 形如 <Termux私有前缀>/files/usr，"com.termux" 是事实标准判别法
        return "com.termux" in os.environ.get("PREFIX", "")

    def ensure_runtime(self) -> bool:
        if shutil.which("python"):
            return True
        print("[!!] Termux 未安装 python：请先运行 `pkg install python`")
        return False

    def open_terminal(self, cmd: str) -> None:
        # Termux 必在终端环境中，直接前台执行，无需另开窗口
        subprocess.run(cmd, shell=True, check=False)

    def preferred_mode(self) -> str:
        return "web"

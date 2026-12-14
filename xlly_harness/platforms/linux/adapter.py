"""Linux 桌面平台适配器。"""
from __future__ import annotations

import subprocess

from ..posix import PosixPlatform


class LinuxAdapter(PosixPlatform):
    name = "linux"

    def get_restart_cmd(self) -> str:
        """setsid + nohup：新会话起脚本，当前进程随后被杀也不影响它把服务拉起。"""
        path = self.ensure_launcher()
        return (f'setsid nohup bash "{path}" >/dev/null 2>&1 < /dev/null & '
                'echo "[ok] 已安排安全重启（脱离进程组）"')

    def open_path(self, target: str) -> bool:
        for c in ("xdg-open", "gio"):
            try:
                argv = [c, "open", target] if c == "gio" else [c, target]
                subprocess.Popen(argv, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
                return True
            except Exception:
                continue
        return False
"""macOS 桌面平台适配器。

与 Linux 的差异：默认打开方式用 `open`（而非 xdg-open）；
重启命令不带 setsid（macOS 无此命令）；TCC 权限自检（辅助功能 / 屏幕录制）
已于 W4 实现（check_permissions，纯探测 + 指引）。
"""
from __future__ import annotations

import subprocess

from ..posix import PosixPlatform


class MacOSAdapter(PosixPlatform):
    name = "macos"

    def proc_rss_bytes(self) -> int:
        """macOS 的 ru_maxrss 单位是**字节**（Linux 是 KB），故单独覆盖。"""
        try:
            import resource
            return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        except Exception:
            return -1

    def proc_fd_count(self) -> int:
        """macOS 没有 /proc，用 /dev/fd；失败返回 -1。"""
        import os
        try:
            return len(os.listdir("/dev/fd"))
        except OSError:
            return -1

    def get_restart_cmd(self) -> str:
        path = self.ensure_launcher()
        # [W4] macOS 没有 setsid（util-linux 专属）；nohup + & 已足够：
        # & 让脚本独立于当前 shell，nohup 免 HUP。
        return (f'nohup bash "{path}" >/dev/null 2>&1 < /dev/null & '
                'echo "[ok] 已安排安全重启"')

    def check_permissions(self) -> dict:
        """[W4] macOS TCC 自检：辅助功能可无副作用探测，屏幕录制只能指引。
        不弹系统窗、不写 TCC.db。"""
        out = {}
        try:
            r = subprocess.run(
                ["osascript", "-e",
                 'tell application "System Events" to get name of first process'],
                capture_output=True, text=True, timeout=10)
            out["accessibility"] = (r.returncode == 0)
            if r.returncode != 0:
                out["accessibility_hint"] = (
                    "系统设置 > 隐私与安全性 > 辅助功能，勾选当前终端 App；"
                    + (r.stderr or "").strip()[:160])
        except Exception as e:
            out["accessibility"] = False
            out["accessibility_hint"] = str(e)
        out["screen_recording"] = None
        out["screen_recording_hint"] = (
            "系统设置 > 隐私与安全性 > 屏幕录制，勾选当前终端 App（截屏类工具需要）")
        return out

    def open_path(self, target: str) -> bool:
        try:
            subprocess.Popen(["open", target], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
            return True
        except Exception:
            return False
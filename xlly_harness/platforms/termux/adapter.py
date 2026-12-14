"""Termux (Android) 平台适配器。

与桌面 Linux 的三处差异：
1. 重启前先拿唤醒锁（termux-wake-lock），否则 Android 会在息屏后冻结进程；
2. launcher 里保留 keeper/daemon 重启逻辑 —— 通知栏那条常驻通知由
   xlly_harness.boot.daemon 维护，重启 server 时必须一并重建，否则会出现
   「服务重启成功但通知栏是死的」这一 Termux 专属回归（原 restart_server.sh
   第 73-98 行的既有经验，不能丢）；
3. 打开文件/链接用 termux-open / termux-open-url，回落 am start。
"""
from __future__ import annotations

import shutil
import subprocess

from ..posix import PosixPlatform
from ..base import UnsupportedPlatformError


class TermuxAdapter(PosixPlatform):
    name = "termux"
    is_termux = True

    # ── 唤醒锁 ──────────────────────────────────────────────
    def acquire_wake_lock(self) -> bool:
        exe = shutil.which("termux-wake-lock")
        if not exe:
            return False
        try:
            subprocess.run([exe], check=False, timeout=5,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            return False

    def release_wake_lock(self) -> bool:
        exe = shutil.which("termux-wake-unlock")
        if not exe:
            return False
        try:
            subprocess.run([exe], check=False, timeout=5,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            return False

    # ── 重启 ────────────────────────────────────────────────
    def get_restart_cmd(self) -> str:
        """唤醒锁 + setsid 脱离进程组。唤醒锁失败不阻断重启（尽力而为）。"""
        path = self.ensure_launcher()
        wl = shutil.which("termux-wake-lock")
        pre = (f'{wl} >/dev/null 2>&1; ' if wl else '')
        return (f'{pre}setsid nohup bash "{path}" >/dev/null 2>&1 < /dev/null & '
                'echo "[ok] 已安排安全重启（脱离进程组）"')

    def launcher_template(self) -> str:
        import os
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "launcher.sh")
        try:
            with open(path, "r", encoding="utf-8") as f:
                return f.read()
        except Exception:
            raise UnsupportedPlatformError(
                f"缺少 Termux 平台的重启模板：{path}")

    # ── 平台服务 ────────────────────────────────────────────
    def open_path(self, target: str) -> bool:
        cands = []
        if str(target).startswith(("http://", "https://")):
            cands.append(["termux-open-url", target])
        cands.append(["termux-open", target])
        cands.append(["am", "start", "-a", "android.intent.action.VIEW",
                      "-d", str(target)])
        for argv in cands:
            if not shutil.which(argv[0]):
                continue
            try:
                subprocess.run(argv, check=False, timeout=10,
                               stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
                return True
            except Exception:
                continue
        return False
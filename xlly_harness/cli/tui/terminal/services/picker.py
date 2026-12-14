"""系统原生文件夹/文件选择器（从 tui_loop 抽出，便于按终端/OS 替换）。

返回值约定：
  * 选中路径：str；
  * 用户取消：""；
  * 当前平台/命令不可用：None（调用方决定回退 TUI 列表）。
"""
from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys


class SystemFolderPicker:
    def pick_folder(self, title: str = "选择目录"):
        try:
            if os.name == "nt":
                ps = shutil.which("powershell") or shutil.which("pwsh")
                if not ps:
                    return None
                safe = str(title).replace("'", "''")
                script = (
                    "Add-Type -AssemblyName System.Windows.Forms;"
                    "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
                    "$d=New-Object System.Windows.Forms.FolderBrowserDialog;"
                    "$d.Description='%s';"
                    "$d.ShowNewFolderButton=$true;"
                    "if($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK)"
                    "{[Console]::Out.Write($d.SelectedPath)}" % safe)
                enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
                proc = subprocess.run(
                    [ps, "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass",
                     "-EncodedCommand", enc],
                    stdin=subprocess.DEVNULL, capture_output=True, timeout=600)
                raw = proc.stdout or b""
                out = ""
                for enc2 in ("utf-8", "mbcs", "gbk"):
                    try:
                        out = raw.decode(enc2)
                        break
                    except (UnicodeDecodeError, LookupError):
                        continue
                out = out.strip().splitlines()[-1].strip() if out.strip() else ""
                return out if out and os.path.isdir(out) else ""
            if sys.platform == "darwin":
                script = ('POSIX path of (choose folder with prompt "%s")'
                          % str(title).replace('"', '\\"'))
                proc = subprocess.run(["osascript", "-e", script],
                                      stdin=subprocess.DEVNULL,
                                      capture_output=True, timeout=600)
                out = (proc.stdout or b"").decode("utf-8", "replace").strip()
                return out if out and os.path.isdir(out) else ""
            for cmd in (["zenity", "--file-selection", "--directory",
                         "--title", str(title)],
                        ["kdialog", "--getexistingdirectory", "."]):
                if shutil.which(cmd[0]):
                    proc = subprocess.run(cmd, stdin=subprocess.DEVNULL,
                                          capture_output=True, timeout=600)
                    out = (proc.stdout or b"").decode("utf-8", "replace").strip()
                    return out if out and os.path.isdir(out) else ""
            return None
        except Exception:  # noqa: BLE001
            return None

    def pick_file(self, title: str = "选择文件", kinds: tuple[str, ...] = ()):
        # Phase 1b：先只实现文件夹；文件 picker 仍走 TUI 列表。
        return None

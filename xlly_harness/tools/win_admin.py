"""Windows 运维工具：磁盘 / 包管理 / 事件日志 / Defender / 远程执行。

[2026-10-02 新增] 这一组偏「排障和运维」，多数需要管理员权限，
所以每个工具在权限不足时都会明确说明，而不是沉默失败。
PowerShell 一律用 -EncodedCommand 传脚本，绕开引号解析。
"""
from __future__ import annotations

import base64
import os
import subprocess
import sys

from .registry import tool

IS_WIN = os.name == "nt"


def _cwd():
    """当前工作目录：优先 STATE["cwd"]（对话/工作区认定的目录），退化到 os.getcwd()。

    [2026-10-23 修复] 与 diagnostics._safe_cwd 同义：os.getcwd() 是进程启动
    目录，工作区设在别处时会和对话实际目录对不上。
    """
    try:
        from ..state import STATE
        c = STATE.get("cwd")
        if c:
            return os.path.abspath(c)
    except Exception:
        pass
    try:
        return os.getcwd()
    except Exception:
        return os.path.expanduser("~")


def _ps(script, timeout=60):
    if not IS_WIN:
        return 1, "[错误] 这是 Windows 专用工具，当前系统是 %s" % sys.platform
    try:
        pre = "$OutputEncoding=[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
        enc = base64.b64encode((pre + script).encode("utf-16-le")).decode("ascii")
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
            capture_output=True, text=True, timeout=timeout,
            encoding="utf-8", errors="ignore", shell=False)
        return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()
    except FileNotFoundError:
        return 127, "[错误] 找不到 powershell.exe"
    except subprocess.TimeoutExpired:
        return 124, "[超时] PowerShell 超时（%ss），这步可能本来就很慢" % timeout
    except Exception as e:
        return 1, "[错误] %s: %s" % (type(e).__name__, e)


def _q(s):
    return "'" + str(s).replace("'", "''") + "'"


@tool("win_disk",
      "Windows 磁盘信息：action=volumes 列卷和剩余空间，"
      "physical 列物理盘和健康，usage 看当前目录树占用前几名，"
      "smart 查磁盘健康状态。",
      {"action": {"type": "string"}, "path": {"type": "string"}})
def win_disk(action="volumes", path=""):
    a = (action or "volumes").strip().lower()
    if a == "volumes":
        script = ("Get-Volume | Where-Object DriveLetter | "
                  "Sort-Object DriveLetter | "
                  "Format-Table DriveLetter, FileSystemLabel, FileSystem, "
                  "@{n='SizeGB';e={[math]::Round($_.Size/1GB,1)}}, "
                  "@{n='FreeGB';e={[math]::Round($_.SizeRemaining/1GB,1)}}, "
                  "@{n='FreePct';e={[math]::Round(100*$_.SizeRemaining/$_.Size,1)}}, "
                  "HealthStatus -AutoSize | Out-String -Width 200")
        return _ps(script)[1]
    if a == "physical":
        script = ("Get-PhysicalDisk | Format-Table DeviceId, FriendlyName, MediaType, "
                  "@{n='SizeGB';e={[math]::Round($_.Size/1GB,1)}}, HealthStatus, "
                  "OperationalStatus -AutoSize | Out-String -Width 200")
        return _ps(script)[1]
    if a == "smart":
        script = ("Get-PhysicalDisk | ForEach-Object { $_.FriendlyName + ' -> ' + "
                  "$_.HealthStatus + ' / ' + ($_.OperationalStatus -join ',') }")
        return _ps(script)[1]
    if a == "usage":
        target = path or _cwd()
        script = ("Get-ChildItem -LiteralPath %s -Force | ForEach-Object { "
                  "$s = (Get-ChildItem -LiteralPath $_.FullName -Recurse "
                  "-File -ErrorAction SilentlyContinue | "
                  "Measure-Object Length -Sum).Sum; "
                  "[PSCustomObject]@{ Name=$_.Name; MB=[math]::Round($s/1MB,1) } } | "
                  "Sort-Object MB -Descending | Select-Object -First 20 | "
                  "Format-Table -AutoSize | Out-String -Width 200" % _q(target))
        return _ps(script, timeout=120)[1]
    return "[错误] 未知 action：%s（可用 volumes/physical/usage/smart）" % action


@tool("win_pkg",
      "Windows 包管理（winget）：action=search 搜包，install 安装，"
      "list 列已装，upgrade 升级，uninstall 卸载。"
      "只有装了 App Installer 的系统才有 winget。",
      {"action": {"type": "string"}, "name": {"type": "string"},
       "arg": {"type": "string"}})
def win_pkg(action="search", name="", arg=""):
    a = (action or "search").strip().lower()
    base = ["winget"]
    if a == "search":
        if not name:
            return "[错误] search 需要 name 参数"
        cmd = base + ["search", name]
    elif a == "install":
        if not name:
            return "[错误] install 需要 name 参数"
        cmd = base + ["install", "--id" if arg == "id" else "--name", name,
                      "--accept-package-agreements", "--accept-source-agreements",
                      "--disable-interactivity"]
    elif a == "uninstall":
        if not name:
            return "[错误] uninstall 需要 name 参数"
        cmd = base + ["uninstall", "--id" if arg == "id" else "--name", name,
                      "--disable-interactivity"]
    elif a == "list":
        cmd = base + ["list"]
    elif a == "upgrade":
        cmd = base + ["upgrade", "--all", "--include-unknown",
                      "--accept-package-agreements", "--accept-source-agreements",
                      "--disable-interactivity"]
    else:
        return "[错误] 未知 action：%s（可用 search/install/uninstall/list/upgrade）" % action
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600,
                           encoding="utf-8", errors="ignore", shell=False)
        out = ((r.stdout or "") + (r.stderr or "")).strip()
        return out or "[ok] winget 没有输出（rc=%d）" % r.returncode
    except FileNotFoundError:
        return "[错误] 找不到 winget：系统可能没装 App Installer（Microsoft Store 里装）"
    except subprocess.TimeoutExpired:
        return "[超时] winget 超时（600s），安装类操作建议后台跑"
    except Exception as e:
        return "[错误] %s: %s" % (type(e).__name__, e)


@tool("win_evt",
      "读 Windows 事件日志（排障用）：log 选日志（System/Application/Security），"
      "count 条数，level 过滤（error/warning/info/all）。",
      {"log": {"type": "string"}, "count": {"type": "integer"},
       "level": {"type": "string"}})
def win_evt(log="System", count=20, level="all"):
    lv = (level or "all").lower()
    flt = ""
    if lv in ("error", "err"):
        flt = " -Level Error"
    elif lv in ("warning", "warn"):
        flt = " -Level Warning,Error"
    elif lv in ("info", "information"):
        flt = " -Level Information"
    n = max(1, min(int(count or 20), 200))
    script = ("Get-WinEvent -LogName %s%s -MaxEvents %d -ErrorAction SilentlyContinue | "
              "Select-Object TimeCreated, Id, LevelDisplayName, ProviderName, "
              "@{n='Msg';e={($_.Message -split \"`n\")[0]}} | "
              "Format-Table -AutoSize -Wrap | Out-String -Width 240"
              % (_q(log), flt, n))
    rc, out = _ps(script, timeout=90)
    if not out.strip():
        return "[ok] %s 日志没有匹配记录（或需要管理员权限读 Security）" % log
    return out


@tool("win_defender",
      "Windows Defender 状态与操作：action=status 看防护状态，"
      "scan 快速扫描，fullscan 全盘扫描，update 更新病毒库，"
      "threats 列历史威胁。多数动作需要管理员权限。",
      {"action": {"type": "string"}})
def win_defender(action="status"):
    a = (action or "status").strip().lower()
    if a == "status":
        script = ("Get-MpComputerStatus | Select-Object AMServiceEnabled, "
                  "AntivirusEnabled, RealTimeProtectionEnabled, "
                  "AntivirusSignatureLastUpdated, QuickScanAge, FullScanAge | "
                  "Format-List | Out-String")
        return _ps(script)[1]
    if a == "scan":
        return _ps("Start-MpScan -ScanType QuickScan; 'quick scan finished'", timeout=900)[1]
    if a == "fullscan":
        return _ps("Start-MpScan -ScanType FullScan; 'full scan finished'", timeout=900)[1]
    if a == "update":
        return _ps("Update-MpSignature; 'signature updated'", timeout=600)[1]
    if a == "threats":
        script = ("Get-MpThreatDetection | Sort-Object InitialDetectionTime -Descending | "
                  "Select-Object -First 20 | Format-Table -AutoSize | Out-String -Width 220")
        return _ps(script)[1]
    return "[错误] 未知 action：%s（可用 status/scan/fullscan/update/threats）" % action


@tool("win_remote",
      "通过 WinRM 在另一台 Windows 上执行命令（需要目标机已启用 WinRM）。"
      "host 是目标 IP/主机名，user 形如 DOMAIN\\\\name，cmd 是要执行的命令。",
      {"host": {"type": "string"}, "user": {"type": "string"},
       "cmd": {"type": "string"}},
      ["host", "cmd"])
def win_remote(host, user="", cmd=""):
    if not cmd:
        return "[错误] 需要 cmd 参数"
    cred = ("$c = Get-Credential -UserName %s -Message 'WinRM';" % _q(user)) if user else ""
    script = (
        "%s"
        "try { "
        "Invoke-Command -ComputerName %s %s -ScriptBlock { %s } "
        "-ErrorAction Stop | Out-String -Width 220 "
        "} catch { 'WinRM 失败：' + $_.Exception.Message }"
        % (cred, _q(host), "-Credential $c" if user else "", cmd)
    )
    return _ps(script, timeout=120)[1]

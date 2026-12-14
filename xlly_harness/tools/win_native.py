"""Windows 原生命令保底层：完全不依赖 PowerShell。

[2026-10-02 新增 · 第七批] 为什么要这一层：

    前六批的 win_* 工具几乎全部通过 PowerShell 取数据。这在普通个人机器上没问题，
    但在企业环境里 PowerShell 常被 AppLocker / 组策略禁用——
    powershell.exe 明明在 PATH 里，一执行就被拒绝。这时候一套工具会集体失效。

本模块只用 Windows 自带的原生命令：systeminfo / tasklist / sc / net /
netstat / ipconfig / reg / driverquery / fsutil / schtasks / wmic(若有)。
这些命令是操作系统本体的一部分，禁不掉。

功能上比 PowerShell 版本粗糙（只能拿到文本，要自己截取），
但保底的意义就在于「难看但能用」。
"""
from __future__ import annotations

import os
import re

from .registry import tool
from .win_common import decode, run

_WMIC = None


def _has(cmd):
    from shutil import which
    return which(cmd) is not None


def _wmic(args, timeout=40):
    """wmic 在新版 Windows 已被移除，有就用，没有就返回 None。"""
    global _WMIC
    if _WMIC is None:
        _WMIC = _has("wmic")
    if not _WMIC:
        return None
    rc, out = run(["wmic"] + args, timeout=timeout)
    return out if rc == 0 else None


@tool("win_native",
      "不依赖 PowerShell 的 Windows 查询（保底方案）："
      "sysinfo 系统信息、disks 磁盘、procs 进程、services 服务、"
      "net 网络配置、ports 监听端口、users 用户、drivers 驱动、"
      "hotfix 补丁、startup 自启项、tasks 计划任务、env 环境变量、shares 共享。"
      "PowerShell 被禁用时用这个。",
      {"action": {"type": "string"}, "filter": {"type": "string"}},
      ["action"])
def win_native(action="sysinfo", filter=""):
    a = (action or "sysinfo").strip().lower()
    f = (filter or "").strip()

    if a == "sysinfo":
        rc, out = run(["systeminfo"], timeout=180)
        if rc != 0:
            out2 = _wmic(["os", "get", "Caption,Version,TotalVisibleMemorySize,FreePhysicalMemory", "/format:list"])
            return out2 or out
        keep = ("OS Name", "OS Version", "System Type", "Host Name", "Registered Owner",
                "Total Physical Memory", "Available Physical Memory", "System Boot Time",
                "BIOS Version", "Processor")
        lines = [l.strip() for l in out.splitlines()
                 if any(k in l for k in keep)]
        return "\n".join(lines) if lines else out[:4000]

    if a == "disks":
        out = _wmic(["logicaldisk", "get", "DeviceID,FileSystem,Size,FreeSpace,VolumeName", "/format:list"])
        if out:
            return out
        rc2, out2 = run(["fsutil", "fsinfo", "drives"], timeout=30)
        return ("这台机器没有 wmic，只能列盘符：\n%s\n"
                "（要剩余空间需要 PowerShell 的 Get-Volume，或看资源管理器）" % (out2 or "读取失败"))

    if a == "procs":
        rc, out = run(["tasklist", "/fo", "table"], timeout=60)
        if f:
            rows = [l for l in out.splitlines() if f.lower() in l.lower()]
            return "\n".join(rows[:80]) or "[ok] 没有匹配 %s 的进程" % f
        lines = out.splitlines()
        return "\n".join(lines[:60]) + ("\n...（共 %d 行）" % len(lines))

    if a == "services":
        rc, out = run(["sc", "query", "type=", "service", "state=", "all"], timeout=90)
        if rc != 0:
            rc, out = run(["net", "start"], timeout=60)
            return out
        if f == "auto":
            # sc 的 START_TYPE 信息要逐条查，太慢；用 net start 列已启动的
            rc2, out2 = run(["net", "start"], timeout=60)
            return out2 or out
        rows = [l for l in out.splitlines() if "SERVICE_NAME" in l or "STATE" in l]
        return "\n".join(rows[:120]) or out[:3000]

    if a == "net":
        rc, out = run(["ipconfig", "/all"], timeout=45)
        return out

    if a == "ports":
        rc, out = run(["netstat", "-ano"], timeout=60)
        rows = [l for l in out.splitlines() if "LISTENING" in l.upper()]
        if f:
            rows = [l for l in rows if f in l]
        return "\n".join(rows[:80]) or out[:3000]

    if a == "users":
        rc, out = run(["net", "user"], timeout=45)
        return out

    if a == "drivers":
        rc, out = run(["driverquery", "/fo", "table"], timeout=90)
        if f:
            rows = [l for l in out.splitlines() if f.lower() in l.lower()]
            return "\n".join(rows[:60]) or "[ok] 没有匹配的驱动"
        return out[:6000]

    if a == "hotfix":
        out = _wmic(["qfe", "get", "HotFixID,InstalledOn,Description", "/format:list"])
        return out or ("这台机器没有 wmic，读补丁列表需要 PowerShell（Get-HotFix）。\n"
                       "命令行替代：wevtutil qe Setup /q:\"*[System[EventID=2]]\" /c:20 /rd:true /f:text")

    if a == "startup":
        keys = [
            ("HKCU", r"HKCU\SOFTWARE\Microsoft\Windows\CurrentVersion\Run"),
            ("HKLM", r"HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Run"),
            ("HKLM", r"HKLM\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run"),
        ]
        lines = []
        for label, k in keys:
            rc, out = run(["reg", "query", k], timeout=30)
            if rc == 0 and out.strip():
                lines.append("=== %s ===" % label)
                lines.extend("  " + l.strip() for l in out.splitlines()
                             if l.strip() and not l.strip().startswith("HKEY"))
        return "\n".join(lines) if lines else "[ok] 没有查到自启项"

    if a == "tasks":
        rc, out = run(["schtasks", "/query", "/fo", "table"], timeout=90)
        if f:
            rows = [l for l in out.splitlines() if f.lower() in l.lower()]
            return "\n".join(rows[:60]) or "[ok] 没有匹配的任务"
        return out[:5000]

    if a == "env":
        if f:
            v = os.environ.get(f)
            return "%s=%s" % (f, v) if v is not None else "[ok] %s 未设置" % f
        return "\n".join("%s=%s" % (k, v) for k, v in sorted(os.environ.items())[:120])

    if a == "shares":
        rc, out = run(["net", "share"], timeout=45)
        return out

    return ("[错误] 未知 action：%s\n"
            "可用：sysinfo/disks/procs/services/net/ports/users/drivers/"
            "hotfix/startup/tasks/env/shares" % action)

"""裸机自适应层：先问「这台机器能用什么」，再决定怎么干活。

[2026-10-02 新增 · 第七批 · 架构改造]

问题：前六批工具默认「目标机是台正常装了东西的 Windows」，
实际情况是便携 U 盘会插到各种机器上——可能是刚装完系统的裸机、
可能是精简版没有 winget、可能是没装 tesseract、
可能系统盘不叫 C:、可能是非管理员账户。

三条设计原则：
    1) 绝对不硬编码系统路径。系统盘用 %SystemDrive% / %SystemRoot% 取，
       Program Files 用环境变量取，用户目录用 expanduser —— 换机器自动跟着变。
    2) 所有外部依赖（powershell / winget / tesseract / wsl ...）走 shutil.which
       探测，探不到就说清楚「这台机器没有它」，而不是让调用栈炸掉。
    3) import 期不做任何探测。模块导入必须永远是安全的，
       哪怕是 Linux 上 import 这个包也不该出错——探测只在调用时发生。

探测结果缓存 5 分钟，避免每个工具都重新 which 一遍。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

from .registry import tool

IS_WIN = os.name == "nt"

# 可能需要的外部命令：能力名 -> (可执行文件名, 没有它时该怎么说)
_COMMANDS = {
    "powershell": ("powershell", "PowerShell 调用会失败，本模块很多功能依赖它"),
    "pwsh": ("pwsh", "PowerShell 7，没有不影响（有 powershell 5.1 就够）"),
    "robocopy": ("robocopy", "大目录复制会退化成普通复制，慢但能用"),
    "icacls": ("icacls", "文件权限查看/修改不可用"),
    "reg": ("reg", "注册表命令行读写不可用"),
    "sc": ("sc", "服务查询与启停不可用"),
    "schtasks": ("schtasks", "计划任务管理不可用"),
    "netsh": ("netsh", "网络配置、防火墙、WiFi 管理不可用"),
    "tasklist": ("tasklist", "进程列表不可用"),
    "taskkill": ("taskkill", "结束进程不可用"),
    "tracert": ("tracert", "路由追踪不可用"),
    "nslookup": ("nslookup", "DNS 查询不可用"),
    "net": ("net", "共享管理、用户管理不可用"),
    "wmic": ("wmic", "部分硬件查询会退化到 PowerShell（新版 Windows 已移除 wmic）"),
    "winget": ("winget", "软件包安装不可用，需要装 App Installer"),
    "tesseract": ("tesseract", "OCR 会退到 Windows 自带引擎（通常也够用）"),
    "wsl": ("wsl", "WSL 相关功能不可用"),
    "powercfg": ("powercfg", "电源计划查询不可用"),
    "shutdown": ("shutdown", "关机/重启调度不可用"),
    "wevtutil": ("wevtutil", "事件日志命令行读取不可用"),
    "dism": ("dism", "组件存储清理分析不可用"),
    "tar": ("tar", "压缩解压可退回 PowerShell"),
    "curl": ("curl", "HTTP 探测可退回 PowerShell"),
}

_CACHE = None
_TTL = 300.0


def _which(name):
    try:
        return shutil.which(name)
    except Exception:
        return None


def _ps_version():
    """拿 PowerShell 主版本号。拿不到返回 None。"""
    if not IS_WIN:
        return None
    exe = _which("powershell") or _which("pwsh")
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "-NoProfile", "-Command",
                            "$PSVersionTable.PSVersion.Major"],
                           capture_output=True, timeout=15)
        out = (r.stdout or b"").decode("utf-8", "ignore").strip()
        return int(out) if out.isdigit() else None
    except Exception:
        return None


def ps_works():
    """真跑一次最小脚本，确认 PowerShell 不只是「存在」而是真能执行。

    为什么不能只看 which：企业机器上常用 AppLocker / 组策略禁用脚本执行，
    powershell.exe 明明在，但一跑就被拒。-ExecutionPolicy Bypass 能绕过程
    序集策略，绕不过 AppLocker。所以必须实测。
    """
    if not IS_WIN:
        return False, "非 Windows"
    exe = _which("powershell") or _which("pwsh")
    if not exe:
        return False, "找不到 powershell / pwsh"
    try:
        import base64
        enc = base64.b64encode("Write-Output PSONE".encode("utf-16-le")).decode("ascii")
        r = subprocess.run([exe, "-NoProfile", "-NonInteractive",
                            "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
                           capture_output=True, timeout=25)
        out = (r.stdout or b"").decode("utf-8", "ignore")
        if "PSONE" in out:
            return True, "可执行"
        err = (r.stderr or b"").decode("utf-8", "ignore").strip()
        return False, "被拒绝或异常：%s" % (err[:160] or "无输出（可能被组策略禁用）")
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, e)


def _is_admin():
    """是否管理员。不用 net session（会弹权限），直接用 ctypes。"""
    if not IS_WIN:
        return False
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def probe(force=False):
    """探测当前机器能力。结果缓存 5 分钟。"""
    global _CACHE
    if _CACHE and not force and (time.time() - _CACHE.get("_ts", 0)) < _TTL:
        return _CACHE

    root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
    caps = {
        "_ts": time.time(),
        "os": os.name,
        "platform": sys.platform,
        "is_windows": IS_WIN,
        "is_admin": _is_admin() if IS_WIN else False,
        "system_drive": os.environ.get("SystemDrive", ""),
        "system_root": os.environ.get("SystemRoot", ""),
        "program_files": os.environ.get("ProgramFiles", ""),
        "temp": os.environ.get("TEMP", ""),
        "home": os.path.expanduser("~"),
        "portable_root": root,
        "ps_version": _ps_version(),
        "ps_works": ps_works(),
        "commands": {},
        "missing": {},
    }
    for cap, (exe, note) in _COMMANDS.items():
        p = _which(exe)
        if p:
            caps["commands"][cap] = p
        else:
            caps["missing"][cap] = note

    # 系统盘真实可用性：有些机器 SystemDrive 存在但盘符对不上
    sd = caps["system_drive"]
    if sd:
        caps["system_drive_ok"] = os.path.isdir(sd + "\\")
    else:
        caps["system_drive_ok"] = False

    # 便携运行时：U 盘自带的 python 在不在
    portable_py = os.path.join(root, "runtime", "win", "python.exe")
    caps["portable_python"] = portable_py if os.path.isfile(portable_py) else None

    _CACHE = caps
    return caps


def sys_path(*parts):
    """拼一个位于系统目录下的路径，换机器（系统盘不是 C:）也正确。"""
    base = os.environ.get("SystemRoot") or (os.environ.get("SystemDrive", "C:") + "\\Windows")
    return os.path.join(base, *parts)


def drive_path(*parts):
    """拼一个位于系统盘根下的路径（比如 $Recycle.Bin）。"""
    base = os.environ.get("SystemDrive", "C:") + "\\"
    return os.path.join(base, *parts)


@tool("win_caps",
      "查这台机器的能力清单：哪些外部命令有、哪些没有、是不是管理员、"
      "系统盘在哪、PowerShell 版本。插到一台新机器上，建议先跑一次它。"
      "force=true 强制重新探测（默认用 5 分钟内的缓存）。",
      {"force": {"type": "boolean"}})
def win_caps(force=False):
    c = probe(force=bool(force))
    lines = []
    lines.append("=== 环境 ===")
    lines.append("  系统        : %s (%s)" % (c["os"], c["platform"]))
    lines.append("  系统盘      : %s  %s" % (c["system_drive"] or "未知",
                                            "[ok]" if c["system_drive_ok"] else "[!!] 路径不可访问"))
    lines.append("  系统目录    : %s" % (c["system_root"] or "未知"))
    lines.append("  管理员权限  : %s" % ("[ok] 是" if c["is_admin"] else "[--] 否（写操作会失败）"))
    lines.append("  PowerShell  : %s" % (c["ps_version"] and ("主版本 %d" % c["ps_version"]) or "[--] 不可用"))
    _pw_ok, _pw_msg = c.get("ps_works", (False, "未探测"))
    lines.append("  PS 可执行   : %s %s" % ("[ok]" if _pw_ok else "[!!]", _pw_msg))
    if not _pw_ok:
        lines.append("                ^ PowerShell 挂掉时，请改用 win_native（原生命令，不依赖 PS）")
    lines.append("  便携运行时  : %s" % (c["portable_python"] or "[--] 未打包（依赖目标机 Python）"))
    lines.append("  便携根目录  : %s" % c["portable_root"])
    lines.append("")
    lines.append("=== 可用命令（%d 个）===" % len(c["commands"]))
    for k in sorted(c["commands"]):
        lines.append("  [ok] %-11s %s" % (k, c["commands"][k]))
    if c["missing"]:
        lines.append("")
        lines.append("=== 缺失命令（%d 个，相关功能会退化或不可用）===" % len(c["missing"]))
        for k in sorted(c["missing"]):
            lines.append("  [--] %-11s %s" % (k, c["missing"][k]))
    return "\n".join(lines)


@tool("win_can",
      "问「这台机器能不能做某件事」：cap 传能力名，例如 powershell / winget / "
      "tesseract / wsl / admin。返回能不能用，以及不能用时的替代方案。",
      {"cap": {"type": "string"}},
      ["cap"])
def win_can(cap):
    c = probe()
    k = (cap or "").strip().lower()
    if k in ("admin", "管理员", "root"):
        if c["is_admin"]:
            return "[ok] 当前有管理员权限，启停服务/改防火墙/写 HKLM 都能做"
        return ("[--] 当前不是管理员。启停服务、改防火墙、写 HKLM 注册表、"
                "建计划任务、Defender 操作都会失败。\n"
                "替代：让用户用管理员身份重开一个终端，或者只做只读查询。")
    if k in ("windows", "win", "os"):
        return "[ok] Windows" if c["is_windows"] else "[--] 不是 Windows，win_* 工具全部不可用"
    if k in c["commands"]:
        return "[ok] %s 可用：%s" % (k, c["commands"][k])
    if k in c["missing"]:
        return "[--] %s 不可用。%s" % (k, c["missing"][k])
    return ("[?] 没记录过这个能力。可查：%s"
            % ", ".join(sorted(list(c["commands"]) + list(c["missing"]))))

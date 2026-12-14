"""Windows 开发/环境工具：工具链检测 / 已装软件 / 系统代理 / WSL。

[2026-10-02 新增 · 第二批] 回答的是三个反复被问的问题：
    「这台机器能跑这个项目吗」 -> win_dev
    「这机器上装了什么」      -> win_soft
    「网络为什么连不上 GitHub」-> win_proxy

win_proxy 只动 HKCU 的 Internet Settings 和 winhttp，不动系统级配置，
避免把别的软件的网络一起搞坏。
"""
from __future__ import annotations

import base64
import os
import subprocess
import sys

from .registry import tool

IS_WIN = os.name == "nt"

# 常见工具链：命令名 -> 取版本的参数
_TOOLCHAIN = {
    "python": ["python", "--version"],
    "python3": ["python3", "--version"],
    "pip": ["pip", "--version"],
    "node": ["node", "--version"],
    "npm": ["npm", "--version"],
    "git": ["git", "--version"],
    "java": ["java", "-version"],
    "go": ["go", "version"],
    "rustc": ["rustc", "--version"],
    "cargo": ["cargo", "--version"],
    "dotnet": ["dotnet", "--version"],
    "gcc": ["gcc", "--version"],
    "clang": ["clang", "--version"],
    "cmake": ["cmake", "--version"],
    "docker": ["docker", "--version"],
    "kubectl": ["kubectl", "version", "--client"],
    "ffmpeg": ["ffmpeg", "-version"],
    "tesseract": ["tesseract", "--version"],
    "7z": ["7z"],
    "code": ["code", "--version"],
}


def _decode(b):
    for enc in ("utf-8", "gbk"):
        try:
            s = b.decode(enc)
            if "\ufffd" not in s:
                return s
        except Exception:
            continue
    return b.decode("utf-8", "ignore")


def _run(cmd, timeout=20):
    if not IS_WIN:
        return 1, "[错误] 这是 Windows 专用工具，当前系统是 %s" % sys.platform
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout, shell=False)
        return r.returncode, (_decode(r.stdout or b"") + _decode(r.stderr or b"")).strip()
    except FileNotFoundError:
        return 127, "[命令不存在]"
    except subprocess.TimeoutExpired:
        return 124, "[超时] 超时（%ss）" % timeout
    except Exception as e:
        return 1, "[错误] %s: %s" % (type(e).__name__, e)


def _ps(script, timeout=90):
    if not IS_WIN:
        return 1, "[错误] 这是 Windows 专用工具，当前系统是 %s" % sys.platform
    pre = "$OutputEncoding=[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
    try:
        enc = base64.b64encode((pre + script).encode("utf-16-le")).decode("ascii")
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
            capture_output=True, timeout=timeout, shell=False)
        return r.returncode, (_decode(r.stdout or b"") + _decode(r.stderr or b"")).strip()
    except subprocess.TimeoutExpired:
        return 124, "[超时] PowerShell 超时（%ss）" % timeout
    except Exception as e:
        return 1, "[错误] %s: %s" % (type(e).__name__, e)


@tool("win_dev",
      "检测 Windows 上的开发工具链：action=check 扫一遍常用命令（python/node/git/java 等）"
      "看装没装、什么版本；action=which 查单个命令的完整路径。"
      "用来回答「这台机器能不能跑这个项目」。",
      {"action": {"type": "string"}, "name": {"type": "string"}})
def win_dev(action="check", name=""):
    a = (action or "check").strip().lower()
    if a == "which":
        if not name:
            return "[错误] which 需要 name 参数"
        rc, out = _run(["where", name])
        return out if rc == 0 else "[ok] 没找到命令：%s" % name
    if a == "check":
        lines = []
        found = 0
        for cmd, args in _TOOLCHAIN.items():
            rc, out = _run(args, timeout=15)
            first = (out.splitlines() or ["[无输出]"])[0].strip()[:80]
            if rc == 0:
                found += 1
                lines.append("[ok] %-10s %s" % (cmd, first))
            else:
                lines.append("[--] %-10s 未安装" % cmd)
        lines.append("")
        lines.append("检出 %d / %d 个工具链" % (found, len(_TOOLCHAIN)))
        return "\n".join(lines)
    return "[错误] 未知 action：%s（可用 check/which）" % action


@tool("win_soft",
      "列出 Windows 已安装软件（读注册表 Uninstall 键，含版本和安装日期）："
      "action=list 列出，find 按名字过滤（name），uninstall 调用卸载程序（会弹交互界面）。",
      {"action": {"type": "string"}, "name": {"type": "string"}})
def win_soft(action="list", name=""):
    a = (action or "list").strip().lower()
    if a == "uninstall":
        if not name:
            return "[错误] uninstall 需要 name 参数"
        script = (
            "$paths = @('HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*',"
            "'HKLM:\\SOFTWARE\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*',"
            "'HKCU:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*');"
            "$hit = Get-ItemProperty $paths -ErrorAction SilentlyContinue | "
            "Where-Object { $_.DisplayName -like '*%s*' } | Select-Object -First 1;"
            "if (-not $hit) { 'not found' } else { 'launch: ' + $hit.DisplayName; "
            "if ($hit.UninstallString) { Start-Process cmd -ArgumentList ('/c ' + $hit.UninstallString); "
            "'已弹出卸载程序' } else { '该软件没有提供卸载命令' } }" % name.replace("'", "''"))
        return _ps(script, timeout=60)[1]
    if a in ("list", "find"):
        like = (" | Where-Object { $_.DisplayName -like '*%s*' }" % name.replace("'", "''")) if name else ""
        script = (
            "$paths = @('HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*',"
            "'HKLM:\\SOFTWARE\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*',"
            "'HKCU:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*');"
            "Get-ItemProperty $paths -ErrorAction SilentlyContinue | "
            "Where-Object { $_.DisplayName }%s | "
            "Sort-Object DisplayName | Select-Object -First 120 | "
            "ForEach-Object { $_.DisplayName + ' | ' + $_.DisplayVersion + ' | ' + "
            "$_.InstallDate + ' | ' + $_.Publisher }" % like)
        rc, out = _ps(script, timeout=120)
        if not out.strip():
            return "[ok] 没找到匹配的软件"
        rows = out.strip().splitlines()
        return "共 %d 条：\n%s" % (len(rows), "\n".join(rows))
    return "[错误] 未知 action：%s（可用 list/find/uninstall）" % action


@tool("win_proxy",
      "系统代理设置：action=show 看当前代理（IE/WinHTTP 都看），"
      "set 设置代理（server 形如 127.0.0.1:7890），clear 清空代理，"
      "env 看当前进程的代理环境变量。只动当前用户，不动系统全局。",
      {"action": {"type": "string"}, "server": {"type": "string"}})
def win_proxy(action="show", server=""):
    a = (action or "show").strip().lower()
    if a == "show":
        script = (
            "$k = 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Internet Settings';"
            "$p = Get-ItemProperty -Path $k -ErrorAction SilentlyContinue;"
            "'--- 用户代理（IE/系统） ---';"
            "'ProxyEnable = ' + $p.ProxyEnable;"
            "'ProxyServer = ' + $p.ProxyServer;"
            "'ProxyOverride = ' + $p.ProxyOverride;"
            "'AutoConfigURL = ' + $p.AutoConfigURL;"
            "'--- WinHTTP ---';"
            "netsh winhttp show proxy")
        return _ps(script, timeout=60)[1]
    if a == "set":
        if not server:
            return "[错误] set 需要 server 参数（如 127.0.0.1:7890）"
        script = (
            "$k = 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Internet Settings';"
            "Set-ItemProperty -Path $k -Name ProxyEnable -Value 1;"
            "Set-ItemProperty -Path $k -Name ProxyServer -Value '%s';"
            "'[ok] 已设置用户代理为 %s（部分程序需要重启才读到）'" % (server, server))
        return _ps(script, timeout=45)[1]
    if a == "clear":
        script = (
            "$k = 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Internet Settings';"
            "Set-ItemProperty -Path $k -Name ProxyEnable -Value 0;"
            "Remove-ItemProperty -Path $k -Name ProxyServer -ErrorAction SilentlyContinue;"
            "'[ok] 已清空用户代理'")
        return _ps(script, timeout=45)[1]
    if a == "env":
        keys = [k for k in os.environ if "proxy" in k.lower()]
        if not keys:
            return "[ok] 当前进程没有代理环境变量"
        return "\n".join("%s=%s" % (k, os.environ[k]) for k in sorted(keys))
    return "[错误] 未知 action：%s（可用 show/set/clear/env）" % action


@tool("win_wsl",
      "WSL 相关：action=list 列出发行版，run 在指定发行版里执行命令"
      "（distro 必填，cmd 必填），status 看 WSL 状态。",
      {"action": {"type": "string"}, "distro": {"type": "string"},
       "cmd": {"type": "string"}})
def win_wsl(action="list", distro="", cmd=""):
    a = (action or "list").strip().lower()
    if a == "list":
        rc, out = _run(["wsl", "-l", "-v"], timeout=30)
        if rc != 0:
            return "[ok] 本机没有可用的 WSL：%s" % out
        return out
    if a == "status":
        rc, out = _run(["wsl", "--status"], timeout=30)
        return out
    if a == "run":
        if not distro or not cmd:
            return "[错误] run 需要 distro 和 cmd 参数"
        rc, out = _run(["wsl", "-d", distro, "--", "bash", "-lc", cmd], timeout=180)
        return out or "[ok] 命令执行完毕（无输出）"
    return "[错误] 未知 action：%s（可用 list/status/run）" % action

"""Windows 工具共享底座：编码处理、命令执行、PowerShell 调用。

[2026-10-02 新增 · 第四批] 前三批每个模块都复制了一遍 _decode / _run / _ps，
同一个 bug（GBK 乱码、PowerShell 进度流污染）要修四五次。抽到这里，
后续模块直接 import，修一处就全好。

约定（踩过的坑，都写在实现里）：
    - PowerShell 一律 -EncodedCommand（UTF-16LE + base64）传脚本，
      绕开 Windows 命令行对引号的解析；
    - 脚本前缀加 $ProgressPreference='SilentlyContinue'，
      否则进度流 XML 会混进 stdout，把结果冲掉；
    - PowerShell 强制 UTF-8 输出；
    - 命令行工具（sc / netsh / tasklist 等）输出是 GBK，逐个编码试解。
"""
from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys

IS_WIN = os.name == "nt"

_PS_PRE = ("$ProgressPreference='SilentlyContinue';"
           "$OutputEncoding=[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;")


def decode(b):
    """Windows 控制台默认 GBK，PowerShell 有时 UTF-8。逐个试，选没有替换字符的。"""
    if isinstance(b, str):
        return b
    for enc in ("utf-8", "gbk"):
        try:
            s = b.decode(enc)
            if "\ufffd" not in s:
                return s
        except Exception:
            continue
    return b.decode("utf-8", "ignore")


def run(cmd, timeout=25):
    """跑系统命令，返回 (rc, 输出文本)。任何异常都转成可读文本，绝不抛给上层。"""
    if not IS_WIN:
        return 1, "[错误] 这是 Windows 专用工具，当前系统是 %s" % sys.platform
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout, shell=False)
        return r.returncode, decode((r.stdout or b"") + (r.stderr or b"")).strip()
    except FileNotFoundError:
        return 127, "[错误] 命令不存在：%s" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "[超时] 超时（%ss），这步本身可能就慢" % timeout
    except Exception as e:
        return 1, "[错误] %s: %s" % (type(e).__name__, e)


def ps(script, timeout=90):
    """跑一段 PowerShell，返回 (rc, 输出)。"""
    if not IS_WIN:
        return 1, "[错误] 这是 Windows 专用工具，当前系统是 %s" % sys.platform
    exe = shutil.which("powershell") or shutil.which("pwsh")
    if not exe:
        return 127, ("[错误] 这台机器没有 PowerShell（powershell / pwsh 都不在 PATH）。\n"
                     "本功能依赖 PowerShell。可用的替代：win_native 里的原生命令版本"
                     "（wmic / reg / sc / tasklist / netstat / driverquery）。\n"
                     "先用 win_caps 看这台机器到底有什么。")
    try:
        enc = base64.b64encode((_PS_PRE + script).encode("utf-16-le")).decode("ascii")
        r = subprocess.run(
            [exe, "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
            capture_output=True, timeout=timeout, shell=False)
        out = decode((r.stdout or b"") + (r.stderr or b"")).strip()
        if r.returncode != 0 and not out:
            return r.returncode, "[错误] PowerShell 执行失败（rc=%d）。如果这台机器被组策略禁用了脚本，请改用 win_native。" % r.returncode
        return r.returncode, out
    except subprocess.TimeoutExpired:
        return 124, "[超时] PowerShell 超时（%ss）" % timeout
    except FileNotFoundError:
        return 127, "[错误] 找不到 powershell.exe"
    except Exception as e:
        return 1, "[错误] %s: %s" % (type(e).__name__, e)


def q(s):
    """把字符串安全嵌进 PowerShell 单引号字符串。"""
    return "'" + str(s).replace("'", "''") + "'"


def admin_hint(text):
    """把 Windows 的权限报错翻成人话，不改变原文。"""
    low = (text or "").lower()
    if "denied" in low or "拒绝访问" in (text or ""):
        return text + "\n[提示] 拒绝访问：该操作需要管理员权限。"
    return text


def human_bytes(n):
    try:
        n = float(n)
    except Exception:
        return "?"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return "%.1f%s" % (n, unit)
        n /= 1024.0
    return "%.1fPB" % n

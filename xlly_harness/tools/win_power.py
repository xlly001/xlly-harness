"""Windows 电源与关机工具：电池 / 电源计划 / 锁屏 / 睡眠 / 关机 / 重启。

[2026-10-02 新增 · 第二批] 这些动作全部会改变机器状态，
所以设计上把「不可逆」和「可逆」分开：

    可逆/无副作用：battery、plan、lastwake、lock、sleep
    不可逆/危险：shutdown、restart —— 必须显式传 confirm=true 才执行

这是刻意的：一句含糊的指令不该让机器直接断电。
"""
from __future__ import annotations

import base64
import os
import subprocess
import sys

from .registry import tool

IS_WIN = os.name == "nt"


def _decode(b):
    for enc in ("utf-8", "gbk"):
        try:
            s = b.decode(enc)
            if "\ufffd" not in s:
                return s
        except Exception:
            continue
    return b.decode("utf-8", "ignore")


def _run(cmd, timeout=25):
    if not IS_WIN:
        return 1, "[错误] 这是 Windows 专用工具，当前系统是 %s" % sys.platform
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout, shell=False)
        return r.returncode, _decode((r.stdout or b"") + (r.stderr or b"")).strip()
    except FileNotFoundError:
        return 127, "[错误] 命令不存在：%s" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "[超时] 超时（%ss）" % timeout
    except Exception as e:
        return 1, "[错误] %s: %s" % (type(e).__name__, e)


def _ps(script, timeout=60):
    if not IS_WIN:
        return "[错误] 这是 Windows 专用工具，当前系统是 %s" % sys.platform
    pre = "$OutputEncoding=[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
    try:
        enc = base64.b64encode((pre + script).encode("utf-16-le")).decode("ascii")
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
            capture_output=True, timeout=timeout, shell=False)
        out = _decode(r.stdout or b"").strip()
        return out if out else (_decode(r.stderr or b"").strip() or "[ok] 无输出")
    except subprocess.TimeoutExpired:
        return "[超时] PowerShell 超时（%ss）" % timeout
    except Exception as e:
        return "[错误] %s: %s" % (type(e).__name__, e)


@tool("win_power",
      "Windows 电源操作。action=battery 看电池，plan 列电源计划，"
      "setplan 切换计划（需 name），sleep 睡眠，lock 锁屏，lastwake 看上次唤醒原因，"
      "shutdown 关机 / restart 重启（这两个必须显式 confirm=true），cancel 取消倒计时。",
      {"action": {"type": "string"}, "name": {"type": "string"},
       "confirm": {"type": "boolean"}, "delay": {"type": "integer"}},
      ["action"])
def win_power(action, name="", confirm=False, delay=0):
    a = (action or "").strip().lower()

    if a == "battery":
        script = ("$b = Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue;"
                  "if (-not $b) { '没有电池（台式机或电池被禁用）' } else {"
                  "$b | Select-Object Name, EstimatedChargeRemaining, "
                  "BatteryStatus, EstimatedRunTime | Format-List | Out-String }")
        return _ps(script)

    if a == "plan":
        rc, out = _run(["powercfg", "/list"])
        return out

    if a == "setplan":
        if not name:
            return "[错误] setplan 需要 name（计划名或 GUID）"
        rc, out = _run(["powercfg", "/setactive", name])
        return "[ok] 已切换电源计划：%s" % name if rc == 0 else out

    if a == "lastwake":
        rc, out = _run(["powercfg", "/lastwake"])
        return out

    if a == "lock":
        rc, out = _run(["rundll32.exe", "user32.dll,LockWorkStation"])
        return "[ok] 已锁屏" if rc == 0 else out

    if a == "sleep":
        # SetSuspendState(Hibernate, ForceCritical, DisableWakeEvent)
        rc, out = _run(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
        return "[ok] 已请求进入睡眠" if rc == 0 else out

    if a in ("shutdown", "restart"):
        if not confirm:
            return ("[错误] %s 会立刻关机/重启，属于不可逆操作。"
                    "确认无误请加 confirm=true 重发。" % a)
        secs = max(0, min(int(delay or 0), 3600))
        flag = "/s" if a == "shutdown" else "/r"
        rc, out = _run(["shutdown", flag, "/t", str(secs), "/c", "XLLY 请求"])
        if rc == 0:
            return "[ok] 已下达%s指令，%d 秒后执行（用 cancel 可取消）" % (
                "关机" if a == "shutdown" else "重启", secs)
        return out

    if a == "cancel":
        rc, out = _run(["shutdown", "/a"])
        return "[ok] 已取消关机倒计时" if rc == 0 else out

    return "[错误] 未知 action：%s（可用 battery/plan/setplan/sleep/lock/lastwake/shutdown/restart/cancel）" % action

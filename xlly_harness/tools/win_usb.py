"""Windows USB / 设备工具：设备列表 / 存储设备 / 安全弹出 / 驱动状态。

[2026-10-02 新增 · 第三批] 便携版常年插在 U 盘上跑，所以「这个盘能不能拔」
是个真问题：写数据时拔盘会损坏文件。win_usb(action="eject") 走
Shell.Application 的 InvokeVerb('Eject')，是系统认可的正式弹出流程。

另一条常用路是 Get-PnpDevice，用来找「哪个设备驱动没装好」——
排障时比设备管理器点来点去快。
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


def _ps(script, timeout=120):
    if not IS_WIN:
        return 1, "[错误] 这是 Windows 专用工具，当前系统是 %s" % sys.platform
    pre = ("$ProgressPreference='SilentlyContinue';"
           "$OutputEncoding=[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;")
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


@tool("win_usb",
      "USB 与设备：list 列所有 USB 设备，drives 列可移动盘（含剩余空间），"
      "eject 安全弹出某个盘（drive 传盘符如 E:），problems 找驱动有问题的设备。",
      {"action": {"type": "string"}, "drive": {"type": "string"}})
def win_usb(action="list", drive=""):
    a = (action or "list").strip().lower()

    if a == "list":
        script = ("Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | "
                  "Where-Object { $_.InstanceId -like 'USB*' } | "
                  "Select-Object Status, Class, FriendlyName | "
                  "Sort-Object Class | Format-Table -AutoSize | Out-String -Width 200")
        rc, out = _ps(script, timeout=90)
        lines = out.strip().splitlines()
        return "\n".join(lines[:70]) if lines else "[ok] 没查到 USB 设备"

    if a == "drives":
        script = ("Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=2' | "
                  "ForEach-Object { $_.DeviceID + '  ' + $_.VolumeName + '  ' + "
                  "[math]::Round($_.Size/1GB,1) + 'GB 剩余 ' + "
                  "[math]::Round($_.FreeSpace/1GB,1) + 'GB  [' + $_.FileSystem + ']' }")
        rc, out = _ps(script, timeout=60)
        return out or "[ok] 没有可移动磁盘"

    if a == "eject":
        if not drive:
            return "[错误] eject 需要 drive 参数（如 E:）"
        d = drive.rstrip("\\/")
        if len(d) == 1:
            d = d + ":"
        script = (
            "$drv = '%s';"
            "$sh = New-Object -ComObject Shell.Application;"
            "$item = $sh.NameSpace(17).ParseName($drv);"
            "if (-not $item) { 'NOT_FOUND' } else {"
            "  $item.InvokeVerb('Eject');"
            "  Start-Sleep -Seconds 3;"
            "  if (Test-Path ($drv + '\\')) { "
            "    'STILL_MOUNTED（可能还在写数据，或有程序占用，稍后再试）' } "
            "  else { 'EJECTED' } }" % d.replace("'", "''"))
        rc, out = _ps(script, timeout=60)
        if "NOT_FOUND" in out:
            return "[错误] 找不到盘符 %s" % d
        if "EJECTED" in out:
            return "[ok] %s 已安全弹出，可以拔了" % d
        return out or "[错误] 弹出失败"
    if a == "problems":
        script = ("Get-PnpDevice -PresentOnly | Where-Object { "
                  "$_.Status -ne 'OK' } | Select-Object Status, Class, FriendlyName, "
                  "InstanceId | Format-Table -AutoSize | Out-String -Width 200")
        return _ps(script, timeout=90)[1] or "[ok] 没有状态异常的设备"
    return "[错误] 未知 action：%s（可用 list/drives/eject/problems）" % action


@tool("win_display",
      "显示与外观：info 看显卡和分辨率，wallpaper 换壁纸（path 必填），"
      "brightness 调亮度（level 0-100），theme 切换深色/浅色模式（mode=dark/light），"
      "timeout 看熄屏与休眠超时设置。",
      {"action": {"type": "string"}, "path": {"type": "string"},
       "level": {"type": "integer"}, "mode": {"type": "string"}})
def win_display(action="info", path="", level=-1, mode="dark"):
    a = (action or "info").strip().lower()

    if a == "info":
        script = ("Get-CimInstance Win32_VideoController | ForEach-Object { "
                  "$_.Name + '  ' + $_.CurrentHorizontalResolution + 'x' + "
                  "$_.CurrentVerticalResolution + '  ' + "
                  "[math]::Round($_.CurrentRefreshRate) + 'Hz' }")
        return _ps(script, timeout=60)[1] or "[ok] 没查到显卡信息"

    if a == "wallpaper":
        if not path:
            return "[错误] wallpaper 需要 path 参数"
        p = os.path.abspath(path)
        if not os.path.exists(p):
            return "[错误] 图片不存在：%s" % p
        script = (
            "Add-Type -TypeDefinition '"
            "using System.Runtime.InteropServices;"
            "public class WP { [DllImport(\"user32.dll\", CharSet=CharSet.Auto)]"
            " public static extern int SystemParametersInfo(int a,int b,string c,int d); }';"
            "[WP]::SystemParametersInfo(20, 0, '%s', 3) | Out-Null;"
            "'[ok] 壁纸已更换'" % p.replace("'", "''"))
        return _ps(script, timeout=60)[1]

    if a == "brightness":
        if level < 0:
            script = ("Get-CimInstance -Namespace root/WMI -ClassName "
                      "WmiMonitorBrightness -ErrorAction SilentlyContinue | "
                      "ForEach-Object { '当前亮度 ' + $_.CurrentBrightness + '%' }")
            out = _ps(script, timeout=45)[1]
            return out or "[ok] 读不到亮度（台式机外接显示器不支持软件调光）"
        lv = max(0, min(int(level), 100))
        script = ("$m = Get-CimInstance -Namespace root/WMI -ClassName "
                  "WmiMonitorBrightnessMethods -ErrorAction SilentlyContinue;"
                  "if (-not $m) { 'NO_WMI' } else { "
                  "$m | ForEach-Object { $_.WmiSetBrightness(1, %d) }; "
                  "'[ok] 亮度已设为 %d%%' }" % (lv, lv))
        out = _ps(script, timeout=45)[1]
        return "[ok] 这台机器不支持软件调亮度（笔记本内置屏才行）" if "NO_WMI" in out else out

    if a == "theme":
        v = 0 if (mode or "dark").lower().startswith("d") else 1
        script = (
            "$k = 'HKCU:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize';"
            "Set-ItemProperty -Path $k -Name AppsUseLightTheme -Value %d;"
            "Set-ItemProperty -Path $k -Name SystemUsesLightTheme -Value %d;"
            "'[ok] 已切换为%s模式（部分窗口需重新打开才生效）'"
            % (v, v, "深色" if v == 0 else "浅色"))
        return _ps(script, timeout=45)[1]

    if a == "timeout":
        script = ("$o = powercfg /query SCHEME_CURRENT SUB_VIDEO VIDEOIDLE;"
                  "powercfg /query SCHEME_CURRENT SUB_SLEEP STANDBYIDLE")
        return _ps(script, timeout=45)[1]

    return "[错误] 未知 action：%s（可用 info/wallpaper/brightness/theme/timeout）" % action

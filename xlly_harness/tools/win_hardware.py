"""Windows 硬件信息：CPU / 主板 / 内存条 / 显卡 / 声卡 / 摄像头。

[2026-10-02 新增 · 补日常配套] 手机侧有 device_info / camera_info /
audio_info / list_sensors 这一套硬件查询，Windows 侧此前只有
win_display 里的显卡分辨率，问「这机器什么配置」答不上来。

数据源统一走 CIM（Win32_* 类），不依赖第三方工具。
"""
from __future__ import annotations

import os

from .registry import tool
from .win_common import ps

IS_WIN = os.name == "nt"

_QUERIES = {
    "cpu": (
        "Get-CimInstance Win32_Processor | ForEach-Object {"
        "  '型号    : ' + $_.Name.Trim();"
        "  '核心/线程: ' + $_.NumberOfCores + ' 核 / ' + $_.NumberOfLogicalProcessors + ' 线程';"
        "  '主频    : ' + $_.MaxClockSpeed + ' MHz';"
        "  '缓存    : L2 ' + [math]::Round($_.L2CacheSize/1024,1) + ' MB / L3 ' + "
        "[math]::Round($_.L3CacheSize/1024,1) + ' MB';"
        "  '插槽    : ' + $_.SocketDesignation }"),
    "mb": (
        "Get-CimInstance Win32_BaseBoard | ForEach-Object {"
        "  '主板    : ' + $_.Manufacturer + ' ' + $_.Product;"
        "  '版本    : ' + $_.Version;"
        "  '序列号  : ' + $_.SerialNumber };"
        "Get-CimInstance Win32_BIOS | ForEach-Object {"
        "  'BIOS    : ' + $_.Manufacturer + ' ' + $_.SMBIOSBIOSVersion + "
        "'  (' + $_.ReleaseDate + ')' }"),
    "ram": (
        "$m = Get-CimInstance Win32_PhysicalMemory;"
        "'共 ' + $m.Count + ' 条，合计 ' + "
        "[math]::Round(($m | Measure-Object Capacity -Sum).Sum/1GB,1) + ' GB';"
        "$i = 0;"
        "$m | ForEach-Object { $i++; '  条' + $i + ': ' + "
        "[math]::Round($_.Capacity/1GB,0) + 'GB ' + $_.Speed + 'MHz ' + "
        "$_.Manufacturer + ' ' + $_.PartNumber }"),
    "gpu": (
        "Get-CimInstance Win32_VideoController | ForEach-Object {"
        "  '显卡    : ' + $_.Name;"
        "  '显存    : ' + [math]::Round($_.AdapterRAM/1GB,1) + ' GB';"
        "  '驱动    : ' + $_.DriverVersion + '  (' + $_.DriverDate + ')';"
        "  '分辨率  : ' + $_.CurrentHorizontalResolution + 'x' + "
        "$_.CurrentVerticalResolution + ' @ ' + [math]::Round($_.CurrentRefreshRate) + 'Hz' }"),
    "sound": (
        "Get-CimInstance Win32_SoundDevice | Where-Object { $_.Status -eq 'OK' } |"
        " ForEach-Object { '声卡    : ' + $_.Name }"),
    "net": (
        "Get-CimInstance Win32_NetworkAdapter | Where-Object { "
        "$_.PhysicalAdapter -and $_.NetConnectionStatus } | ForEach-Object {"
        "  '网卡    : ' + $_.Name + '  (' + $_.MACAddress + ')' }"),
    "camera": (
        "$c = Get-PnpDevice -Class Camera,Image -PresentOnly -ErrorAction SilentlyContinue;"
        "if (-not $c) { '没有检测到摄像头' } else {"
        "$c | ForEach-Object { '摄像头  : ' + $_.FriendlyName + '  [' + $_.Status + ']' } }"),
    "disk": (
        "Get-CimInstance Win32_DiskDrive | ForEach-Object {"
        "  '物理盘  : ' + $_.Model + '  ' + [math]::Round($_.Size/1GB,0) + 'GB  ' + "
        "$_.InterfaceType }"),
    "monitor": (
        "Get-CimInstance Win32_DesktopMonitor | Where-Object { $_.ScreenWidth } |"
        " ForEach-Object { '显示器  : ' + $_.Name + '  ' + "
        "$_.ScreenWidth + 'x' + $_.ScreenHeight }"),
}


@tool("win_hardware",
      "查 Windows 硬件配置：action=all 一屏汇总，或单独查 "
      "cpu/mb/ram/gpu/sound/net/camera/disk/monitor。"
      "问「这机器什么配置」时用它。",
      {"action": {"type": "string"}})
def win_hardware(action="all"):
    if not IS_WIN:
        return "[错误] 这是 Windows 专用工具"
    a = (action or "all").strip().lower()
    if a == "all":
        order = ("cpu", "mb", "ram", "gpu", "disk", "net", "sound", "camera")
    elif a in _QUERIES:
        order = (a,)
    else:
        return ("[错误] 未知 action：%s\n可用：all/%s"
                % (action, "/".join(_QUERIES)))
    out = []
    for key in order:
        rc, txt = ps(_QUERIES[key], timeout=90)
        txt = (txt or "").strip()
        if txt:
            out.append(txt)
        else:
            out.append("[--] %s 读取失败或无数据" % key)
    return "\n".join(out)

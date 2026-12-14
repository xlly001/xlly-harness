"""Windows 系统体检：一屏看清这台机器现在什么状态。

[2026-10-02 新增 · 第四批] 组装了 6 项最常被问的指标：
    开机时长 / 内存占用 / 磁盘剩余 / 异常设备 / 待重启标记 / 自启项数量
一次调用给出结论，不用挨个工具查。

设计上只读不写：体检工具不该顺手把系统改了什么。
"""
from __future__ import annotations

from .registry import tool
from .win_common import human_bytes, ps


@tool("win_health",
      "Windows 系统体检：action=overview 一屏汇总（开机时长/内存/磁盘/异常设备/"
      "待重启/自启项数），boot 看开机时长，memory 看内存占用榜，"
      "updates 看装了哪些更新，restart 看是否有待重启的挂起操作。",
      {"action": {"type": "string"}})
def win_health(action="overview"):
    a = (action or "overview").strip().lower()

    if a == "boot":
        return ps("$os = Get-CimInstance Win32_OperatingSystem;"
                  "$up = (Get-Date) - $os.LastBootUpTime;"
                  "'上次开机：' + $os.LastBootUpTime;"
                  "'已运行：' + [math]::Floor($up.TotalDays) + ' 天 ' + "
                  "$up.Hours + ' 小时 ' + $up.Minutes + ' 分'")[1]

    if a == "memory":
        return ps("$os = Get-CimInstance Win32_OperatingSystem;"
                  "$total = [math]::Round($os.TotalVisibleMemorySize/1MB,1);"
                  "$free = [math]::Round($os.FreePhysicalMemory/1MB,1);"
                  "'物理内存：' + $total + 'GB，空闲 ' + $free + 'GB，"
                  "占用率 ' + [math]::Round(100*($total-$free)/$total,1) + '%';"
                  "''; '占用最高的进程：';"
                  "Get-Process | Sort-Object WS -Descending | Select-Object -First 12 | "
                  "ForEach-Object { [math]::Round($_.WS/1MB).ToString().PadLeft(6) + "
                  "' MB  ' + $_.ProcessName }")[1]

    if a == "updates":
        return ps("Get-HotFix | Sort-Object InstalledOn -Descending | "
                  "Select-Object -First 15 | "
                  "ForEach-Object { $_.InstalledOn.ToString('yyyy-MM-dd') + '  ' + "
                  "$_.HotFixID + '  ' + $_.Description }")[1]

    if a == "restart":
        script = (
            "$c = @();"
            "if (Test-Path 'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\"
            "WindowsUpdate\\Auto Update\\RebootRequired') { "
            "$c += 'Windows Update 要求重启' };"
            "if (Test-Path 'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\"
            "Component Based Servicing\\RebootPending') { "
            "$c += '组件安装挂起，要求重启' };"
            "if (Get-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\"
            "Session Manager' -Name PendingFileRenameOperations "
            "-ErrorAction SilentlyContinue) { $c += '有文件重命名挂起' };"
            "if ($c.Count -eq 0) { '没有待重启的挂起操作' } else { $c }")
        return ps(script)[1]

    if a == "overview":
        script = (
            "$os = Get-CimInstance Win32_OperatingSystem;"
            "$up = (Get-Date) - $os.LastBootUpTime;"
            "'=== 运行状态 ===';"
            "'开机时长   : ' + [math]::Floor($up.TotalDays) + ' 天 ' + $up.Hours + ' 小时';"
            "$total = [math]::Round($os.TotalVisibleMemorySize/1MB,1);"
            "$free = [math]::Round($os.FreePhysicalMemory/1MB,1);"
            "'内存       : ' + $free + 'GB 空闲 / ' + $total + 'GB，占用 ' + "
            "[math]::Round(100*($total-$free)/$total,1) + '%';"
            "''; '=== 磁盘 ===';"
            "Get-Volume | Where-Object DriveLetter | Sort-Object DriveLetter | "
            "ForEach-Object { '  ' + $_.DriveLetter + ': ' + $_.FileSystemLabel + '  ' + "
            "[math]::Round($_.SizeRemaining/1GB,1) + 'GB 空闲 / ' + "
            "[math]::Round($_.Size/1GB,1) + 'GB  (' + $_.HealthStatus + ')' };"
            "''; '=== 异常设备 ===';"
            "$bad = Get-PnpDevice -PresentOnly | Where-Object { $_.Status -ne 'OK' };"
            "if (-not $bad) { '  没有异常设备' } else { "
            "$bad | Select-Object -First 8 | ForEach-Object { "
            "'  [' + $_.Status + '] ' + $_.FriendlyName } };"
            "''; '=== 安全 ===';"
            "$d = Get-MpComputerStatus -ErrorAction SilentlyContinue;"
            "if ($d) { '  Defender 实时防护: ' + $d.RealTimeProtectionEnabled + "
            "', 病毒库: ' + $d.AntivirusSignatureLastUpdated } else { "
            "'  读不到 Defender 状态' };"
            "''; '=== 其他 ===';"
            "$run = (Get-ItemProperty 'HKCU:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Run' "
            "-ErrorAction SilentlyContinue).PSObject.Properties | "
            "Where-Object { $_.Name -notlike 'PS*' };"
            "'  当前用户自启项: ' + $run.Count + ' 个';"
            "$pend = @();"
            "if (Test-Path 'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\"
            "Component Based Servicing\\RebootPending') { $pend += '组件挂起' };"
            "if (Test-Path 'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\"
            "WindowsUpdate\\Auto Update\\RebootRequired') { $pend += '更新挂起' };"
            "if ($pend.Count) { '  待重启: ' + ($pend -join ', ') } else { '  待重启: 无' }")
        rc, out = ps(script, timeout=120)
        return out or "[错误] 体检脚本没有输出"

    return "[错误] 未知 action：%s（可用 overview/boot/memory/updates/restart）" % action

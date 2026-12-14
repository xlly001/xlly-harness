# -*- coding: utf-8 -*-
"""Windows 系统高级：还原点 / 补丁 / 加密 / 磁盘健康 / 驱动 / 性能 / 激活。

[2026-10-03 新增] 现有 win_health 是「体检汇总」，这一批是「单项深挖」——
出问题时要知道具体哪块硬盘快坏了、哪个补丁没打、有没有开加密。

多数查询不需要管理员；标了「需管理员」的会返回明确的权限提示。
"""
from .registry import tool
from .win_common import ps, run


@tool("win_restore",
      "系统还原点：action=list 列出已有还原点，action=create 建一个（需管理员，"
      "可能受系统保护设置限制）。desc 是还原点说明",
      {"action": {"type": "string"}, "desc": {"type": "string"}}, [])
def win_restore(action="list", desc=""):
    a = str(action or "list").lower()
    if a == "create":
        d = str(desc or "xlly checkpoint").replace("'", "''")
        rc, out = ps("try{"
                     "Checkpoint-Computer -Description '%s' "
                     "-RestorePointType 'MODIFY_SETTINGS' -ErrorAction Stop;"
                     "'[ok] 还原点已创建'"
                     "}catch{'[!!] 创建失败: ' + $_.Exception.Message + "
                     "'  （通常是没开系统保护或不是管理员）'}" % d, timeout=180)
        return out
    rc, out = ps("$p=Get-ComputerRestorePoint -ErrorAction SilentlyContinue;"
                 "if($p){"
                 "$p | Select-Object SequenceNumber,Description,"
                 "@{n='时间';e={$_.CreationTime}},RestorePointType | "
                 "Format-Table -AutoSize | Out-String -Width 200"
                 "}else{"
                 "'[!!] 没有还原点，或系统保护没开（此功能不可用）'"
                 "}", timeout=60)
    if rc != 0:
        return out
    return str(out).strip() or "[!!] 没有还原点"


@tool("win_hotfix",
      "已装的系统补丁列表（最近 N 个），看有没有漏更新的",
      {"limit": {"type": "integer"}}, [])
def win_hotfix(limit=20):
    n = max(1, min(200, int(limit or 20)))
    rc, out = ps("Get-HotFix | Sort-Object InstalledOn -Descending | "
                 "Select-Object -First %d HotFixID,Description,InstalledOn | "
                 "Format-Table -AutoSize | Out-String -Width 200" % n, timeout=90)
    if rc != 0:
        return out
    return str(out).strip() or "[!!] 取不到补丁列表"


@tool("win_bitlocker", "查盘符加密状态（BitLocker）。需管理员权限",
      {"drive": {"type": "string"}}, [])
def win_bitlocker(drive=None):
    filt = ""
    if drive:
        filt = ("| Where-Object {$_.DriveLetter -eq '%s'}"
                % str(drive).rstrip(":").upper()[:1])
    rc, out = ps("try{"
                 "Get-BitLockerVolume %s -ErrorAction Stop | "
                 "Select-Object MountPoint,VolumeStatus,ProtectionStatus,"
                 "EncryptionPercentage | Format-Table -AutoSize | "
                 "Out-String -Width 200"
                 "}catch{"
                 "'[!!] 查询失败（多为权限不足）：' + $_.Exception.Message"
                 "}" % filt, timeout=60)
    if rc != 0:
        return out
    return str(out).strip() or "[!!] 没有结果"


@tool("win_smart",
      "磁盘健康与 SMART 计数器：温度、通电时间、读写错误。"
      "硬盘快坏时这里会先报警（需管理员，取决于驱动支持）",
      {}, [])
def win_smart():
    rc, out = ps("try{"
                 "Get-PhysicalDisk -ErrorAction Stop | ForEach-Object{"
                 "$d=$_;"
                 "$c=$d | Get-StorageReliabilityCounter -ErrorAction SilentlyContinue;"
                 "[PSCustomObject]@{"
                 "磁盘=[string]$d.FriendlyName;"
                 "介质=[string]$d.MediaType;"
                 "健康=[string]$d.HealthStatus;"
                 "运行状态=[string]$d.OperationalStatus;"
                 "大小GB=[math]::Round($d.Size/1GB,1);"
                 "温度=$c.Temperature;"
                 "通电小时=$c.PowerOnHours;"
                 "读错误=$c.ReadErrorsTotal;"
                 "写错误=$c.WriteErrorsTotal"
                 "}} | Format-Table -AutoSize | Out-String -Width 220"
                 "}catch{"
                 "'[!!] 查询失败：' + $_.Exception.Message"
                 "}", timeout=90)
    if rc != 0:
        return out
    return str(out).strip() or "[!!] 没有磁盘信息"


@tool("win_driver",
      "已安装的第三方驱动列表（按厂商/日期排）。排查蓝屏、设备异常用",
      {"limit": {"type": "integer"}, "filter": {"type": "string"}}, [])
def win_driver(limit=25, filter=""):
    n = max(1, min(300, int(limit or 25)))
    f = ""
    if filter:
        f = ("| Where-Object {$_.DeviceName -like '*%s*' -or "
             "$_.DriverProviderName -like '*%s*'}"
             % (str(filter).replace("'", "''"), str(filter).replace("'", "''")))
    rc, out = ps("$d = Get-CimInstance Win32_PnPSignedDriver %s | "
                 "Where-Object {$_.DriverProviderName -and "
                 "$_.DriverProviderName -ne 'Microsoft'} | "
                 "Sort-Object DriverDate -Descending | Select-Object -First %d "
                 "@{n='设备';e={$_.DeviceName}},"
                 "@{n='厂商';e={$_.DriverProviderName}},"
                 "@{n='版本';e={$_.DriverVersion}},"
                 "@{n='日期';e={$_.DriverDate}};"
                 "$d | Format-Table -AutoSize | Out-String -Width 220"
                 % (f, n), timeout=120)
    if rc != 0:
        return out
    return str(out).strip() or "[!!] 没有第三方驱动记录"


#: 性能采集脚本骨架（`.replace("@N@", str(n))` 注入采样次数）。
# [2026-11-07 P0 修] 原来用 `Get-Counter -Counter '\Processor(_Total)\% Processor Time'`
#   并且外层套 Python 的 `%` 格式化 → 计数器名里的 `% Processor Time` 先被当成
#   格式符，函数在**执行任何 PowerShell 之前**就抛
#   `ValueError: unsupported format character 'P'`（实测）。
#   即便绕过这个格式化错误，`Get-Counter` 的对象名/计数器名在本地化 Windows 上
#   是本地化字符串（实测本机 zh-CN：中文路径报「找不到指定的对象」，
#   英文路径可用；别的机器可能反过来），写死哪一套都会有一半机器取不到。
#   改为走 CIM 性能类 `Win32_PerfFormattedData_*`：类名与属性名固定英文，
#   不受界面语言影响；每条数据的取用都带 `-ErrorAction Stop` + 逐项记录原因，
#   不再用 `SilentlyContinue` 把失败吞成空字符串。
_PERF_CIM_SCRIPT = (
    "$n=@N@;$cpu=@();$dsk=@();$err=@();"
    "for($i=0;$i -lt $n;$i++){"
    " if($i -gt 0){Start-Sleep -Seconds 1};"
    " try{$p=Get-CimInstance Win32_PerfFormattedData_PerfOS_Processor "
    "-ErrorAction Stop|Where-Object{$_.Name -eq '_Total'}|Select-Object -First 1;"
    "  if($p -and $null -ne $p.PercentProcessorTime){"
    "$cpu+=[double]$p.PercentProcessorTime}else{$err+='CPU: 计数器返回空值'}}"
    " catch{$err+='CPU: '+$_.Exception.Message};"
    " try{$d=Get-CimInstance Win32_PerfFormattedData_PerfDisk_PhysicalDisk "
    "-ErrorAction Stop|Where-Object{$_.Name -eq '_Total'}|Select-Object -First 1;"
    "  if($d -and $null -ne $d.PercentDiskTime){"
    "$dsk+=[double]$d.PercentDiskTime}else{$err+='磁盘: 计数器返回空值'}}"
    " catch{$err+='磁盘: '+$_.Exception.Message}"
    "};"
    "if($cpu.Count -gt 0){'CPU|'+[math]::Round(($cpu|Measure-Object -Average).Average,1)};"
    "if($dsk.Count -gt 0){'DISK|'+[math]::Round(($dsk|Measure-Object -Average).Average,1)};"
    "try{$m=Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory "
    "-ErrorAction Stop|Select-Object -First 1;"
    " if($m){'MEM_AVAIL|'+$m.AvailableMBytes;'MEM_COMMIT|'+$m.PercentCommittedBytesInUse}"
    " else{$err+='内存: 类返回空值'}}"
    " catch{$err+='内存: '+$_.Exception.Message};"
    "try{$ns=Get-CimInstance Win32_PerfFormattedData_Tcpip_NetworkInterface "
    "-ErrorAction Stop|Where-Object{$_.BytesTotalPersec -gt 0};"
    " foreach($x in $ns){'NET|'+$x.Name+'|'+[math]::Round($x.BytesTotalPersec/1KB,1)}}"
    " catch{$err+='网络: '+$_.Exception.Message};"
    "foreach($e in ($err|Select-Object -Unique)){'ERR|'+$e}"
)

#: 第二级数据源：`Get-Counter`（英文计数器路径）。只在 CIM 类整体不可用时才用。
_PERF_COUNTER_SCRIPT = (
    "$err=@();"
    "try{"
    "$c=Get-Counter -Counter @('\\Processor(_Total)\\% Processor Time',"
    "'\\Memory\\Available MBytes','\\Memory\\% Committed Bytes In Use',"
    "'\\PhysicalDisk(_Total)\\% Disk Time') -SampleInterval 1 -MaxSamples @N@ "
    "-ErrorAction Stop;"
    " foreach($s in $c.CounterSamples){"
    "'CS|'+$s.Path+'|'+[math]::Round($s.CookedValue,1)}}"
    "catch{$err+='Get-Counter: '+$_.Exception.Message};"
    "foreach($e in ($err|Select-Object -Unique)){'ERR|'+$e}"
)


def _perf_rows(script, seconds):
    """跑性能采集脚本，返回 `(rows, errors)`；rows 是 `[(tag, 值, 附加), ...]`。

    PowerShell 侧抛错不算 Python 异常：rc 非 0 但有输出时，输出里带的是
    逐项失败原因（`ERR|` 行），照实往上抛给调用方组装报告。
    """
    rc, out = ps(script.replace("@N@", str(seconds)), timeout=90)
    rows, errors = [], []
    for line in str(out or "").splitlines():
        parts = line.strip().split("|", 2)
        if len(parts) < 2:
            continue
        tag = parts[0].strip()
        if tag == "ERR":
            errors.append(parts[1].strip())
        elif tag == "CS":
            rows.append(("CS", parts[1].strip() if len(parts) > 1 else "?",
                         parts[2].strip() if len(parts) > 2 else "?"))
        elif tag == "NET":
            rows.append(("NET", parts[1].strip(),
                         parts[2].strip() if len(parts) > 2 else "?"))
        else:
            rows.append((tag, parts[1].strip(), ""))
    if rc != 0 and not rows and not errors:
        errors.append("PowerShell 退出码 %d：%s" % (rc, str(out or "").strip()[:200]))
    return rows, errors


def _counter_sets_hint():
    """列本机可用的计数器集，作为「取不到」时的可操作下一步（失败也给原因）。"""
    rc, out = ps("try{(Get-Counter -ListSet * -ErrorAction Stop | "
                 "Select-Object -First 15 -ExpandProperty CounterSetName) "
                 "-join ', '}catch{'ERR|'+$_.Exception.Message}", timeout=90)
    txt = str(out or "").strip()
    if txt.startswith("ERR|"):
        return "列举可用计数器集也失败：%s" % txt[4:].strip()
    if rc != 0 or not txt:
        return "列举可用计数器集失败（rc=%d，无输出）" % rc
    return "本机可用计数器集（前 15）：%s" % txt


def _perf_report(rows, errors, seconds, source):
    """把采集结果组装成给人看的报告；未取到的项单独列出，不冒充成功。"""
    got, missing = [], []
    for tag, val, extra in rows:
        if tag == "CPU":
            got.append("CPU 总占用      : %s %%" % val)
        elif tag == "DISK":
            got.append("磁盘 _Total 忙时: %s %%" % val)
        elif tag == "MEM_AVAIL":
            got.append("内存可用        : %s MB" % val)
        elif tag == "MEM_COMMIT":
            got.append("内存已提交占比  : %s %%" % val)
        elif tag == "NET":
            got.append("网络 %s: %s KB/s" % (val, extra))
    for tag, label in (("CPU", "CPU 总占用"), ("DISK", "磁盘 _Total 忙时"),
                       ("MEM_AVAIL", "内存可用"), ("MEM_COMMIT", "内存已提交占比")):
        if not any(r[0] == tag for r in rows):
            missing.append(label)
    head = ("[ok] 性能快照（采样 %d 次 / 间隔 1s；数据源 %s）"
            % (seconds, source) if not missing else
            "[!!] 性能快照：已取到 %d 项，未取到 %d 项（数据源 %s）"
            % (len(got), len(missing), source))
    lines = [head] + got
    if missing:
        lines.append("未取到的项：%s" % "、".join(missing))
    if errors:
        lines.append("失败原因（逐步）：")
        lines.extend("  - %s" % e for e in errors[:8])
    if missing:
        lines.extend([
            "可操作下一步：",
            "  1) top_processes 看占用最高的进程（不依赖性能计数器）",
            "  2) win_hardware 看 CPU/内存总量（不依赖性能计数器）",
            "  3) 想确认计数器本身：命令行跑 typeperf -qx > counters.txt，"
            "看 \\Processor(_Total)\\% Processor Time 是否存在",
            "  " + _counter_sets_hint(),
        ])
    return "\n".join(lines)


@tool("win_perf",
      "性能快照：CPU / 内存 / 磁盘 / 网络的实时计数器（采样 N 次取均值）。"
      "取不到某项时如实列出失败步骤与可替代的数据源，不把查询失败说成系统缺陷。",
      {"seconds": {"type": "integer"}}, [])
def win_perf(seconds=1):
    s = max(1, min(10, int(seconds or 1)))
    rows, errors = _perf_rows(_PERF_CIM_SCRIPT, s)
    if rows:
        return _perf_report(rows, errors, s, "CIM Win32_PerfFormattedData")
    # CIM 性能类整体不可用（罕见）才退到 Get-Counter，仍失败就如实报
    rows2, errors2 = _perf_rows(_PERF_COUNTER_SCRIPT, s)
    if rows2:
        return _perf_report(rows2, errors2, s, "Get-Counter（英文计数器路径）")
    return _perf_report([], errors + errors2, s,
                        "CIM 与 Get-Counter 都没取到")


@tool("win_licence", "查看 Windows 激活状态与版本信息",
      {}, [])
def win_licence():
    rc, out = ps("$o = Get-CimInstance SoftwareLicensingProduct -Filter "
                 "\"PartialProductKey IS NOT NULL AND ApplicationID="
                 "'55c92734-d682-4d71-983e-d6ec3f16059f'\" -ErrorAction SilentlyContinue "
                 "| Select-Object -First 1;"
                 "if($o){"
                 "$s=switch($o.LicenseStatus){0{'未授权'}1{'已激活'}2{'宽限期'}"
                 "3{'额外宽限'}4{'非正版宽限'}5{'通知'}6{'延长宽限'}default{'未知'}};"
                 "\"授权状态 : $s\";"
                 "\"产品密钥 : ...$($o.PartialProductKey)\";"
                 "\"授权名称 : $($o.Name)\""
                 "}else{'[!!] 查不到授权信息'};"
                 "$os=Get-CimInstance Win32_OperatingSystem;"
                 "\"系统版本 : $($os.Caption) $($os.Version)\";"
                 "\"安装时间 : $($os.InstallDate)\"", timeout=60)
    if rc != 0:
        return out
    return "[ok]\n  " + str(out).strip().replace("\n", "\n  ")

"""Windows 开机耗时分析：读 Diagnostics-Performance 事件日志。

[2026-10-02 新增 · 第五批] 这一批里唯一「可能没数据」的模块，原因说清楚：

    Windows 的启动性能日志（Microsoft-Windows-Diagnostics-Performance/Operational）
    默认是「已启用」但在某些精简/优化过的系统上会被关掉。
    关掉时读不到任何事件——这不是代码问题，所以工具会明确告诉你
    「日志未启用，用下面这条命令打开」，而不是返回一个空的成功。

事件 ID 对照：
    100 启动总耗时   101 拖慢启动的应用   102 拖慢启动的驱动
    103 拖慢启动的服务   106 拖慢启动的背景程序   109 拖慢启动的设备
"""
from __future__ import annotations

from .registry import tool
from .win_common import admin_hint, ps

_LOG = "Microsoft-Windows-Diagnostics-Performance/Operational"


def _log_state():
    """返回 (是否可用, 说明)。日志被禁用时给出可执行的开启命令。"""
    script = ("$l = Get-WinEvent -ListLog '%s' -ErrorAction SilentlyContinue;"
              "if (-not $l) { 'NOLOG' } else { "
              "'enabled=' + $l.IsEnabled + ' records=' + $l.RecordCount }" % _LOG)
    rc, out = ps(script, timeout=60)
    if "NOLOG" in out:
        return False, ("[错误] 系统里没有启动性能日志。\n"
                       "可用管理员 PowerShell 开启：\n"
                       "  wevtutil sl %s /e:true\n"
                       "开启后重新启动一次，日志才会积累数据。" % _LOG)
    if "enabled=False" in out:
        return False, ("[错误] 启动性能日志存在但被禁用了。\n"
                       "管理员执行：wevtutil sl %s /e:true\n"
                       "然后重启一次让它开始记录。" % _LOG)
    if "records=0" in out:
        return False, ("[错误] 日志已启用但还没有数据（记录数 0）。\n"
                       "需要重启一次系统才会写入启动耗时记录。")
    return True, out


@tool("win_boot",
      "开机耗时分析：action=time 看最近几次启动总耗时，"
      "slow 看拖慢启动的应用/驱动/服务（按影响时间排序），"
      "detail 看最近一次启动的完整分段耗时，state 看日志本身是否可用。",
      {"action": {"type": "string"}, "count": {"type": "integer"}})
def win_boot(action="time", count=10):
    a = (action or "time").strip().lower()
    n = max(1, min(int(count or 10), 50))

    if a == "state":
        ok, msg = _log_state()
        return ("[ok] 日志可用：%s" % msg) if ok else msg

    ok, msg = _log_state()
    if not ok:
        return msg

    if a == "time":
        script = (
            "Get-WinEvent -LogName '%s' -MaxEvents 200 -ErrorAction SilentlyContinue | "
            "Where-Object { $_.Id -eq 100 } | Select-Object -First %d | "
            "ForEach-Object {"
            "  $x = [xml]$_.ToXml();"
            "  $d = @{}; $x.Event.EventData.Data | ForEach-Object { $d[$_.Name] = $_.'#text' };"
            "  $bt = [int]$d['BootTime'] / 1000.0;"
            "  $mp = [int]$d['MainPathBootTime'] / 1000.0;"
            "  $pp = [int]$d['BootPostBootTime'] / 1000.0;"
            "  $_.TimeCreated.ToString('yyyy-MM-dd HH:mm') + "
            "'   总计 ' + [math]::Round($bt,1) + 's  (核心 ' + [math]::Round($mp,1) + "
            "'s + 桌面后 ' + [math]::Round($pp,1) + 's)' }" % (_LOG, n))
        out = ps(script, timeout=180)[1]
        if not out:
            return "[错误] 没读到启动事件（日志刚开启的话需要重启一次才有数据）"
        head = "时间              耗时\r\n" + out
        return head

    if a == "slow":
        script = (
            "$ids = 101,102,103,106,109;"
            "Get-WinEvent -LogName '%s' -MaxEvents 400 -ErrorAction SilentlyContinue | "
            "Where-Object { $ids -contains $_.Id } | Select-Object -First 120 | "
            "ForEach-Object {"
            "  $x = [xml]$_.ToXml();"
            "  $d = @{}; $x.Event.EventData.Data | ForEach-Object { $d[$_.Name] = $_.'#text' };"
            "  $name = $d['Name']; $t = $d['TotalTime']; $path = $d['Path'];"
            "  $kind = switch ($_.Id) { 101 {'应用'} 102 {'驱动'} 103 {'服务'} "
            "106 {'后台'} 109 {'设备'} default {'其他'} };"
            "  [PSCustomObject]@{ Kind=$kind; Ms=[int]$t; Name=$name; Path=$path } } |"
            "Sort-Object Ms -Descending | Select-Object -First 25 |"
            "ForEach-Object {"
            "  $_.Kind + '  ' + [math]::Round($_.Ms/1000.0,2) + 's  ' + $_.Name + "
            "  '  ' + $_.Path }" % _LOG)
        out = ps(script, timeout=240)[1]
        if not out:
            return "[ok] 最近的日志里没有「拖慢启动」记录（说明各项都在阈值内）"
        return "类型    影响耗时   名称 / 路径\n" + out

    if a == "detail":
        script = (
            "Get-WinEvent -LogName '%s' -MaxEvents 60 -ErrorAction SilentlyContinue | "
            "Where-Object { $_.Id -eq 100 } | Select-Object -First 1 | "
            "ForEach-Object {"
            "  $x = [xml]$_.ToXml();"
            "  $x.Event.EventData.Data | ForEach-Object {"
            "    $v = $_.'#text';"
            "    if ($_.Name -like '*Time' -and $v -match '^\\d+$') {"
            "      $_.Name + ' = ' + [math]::Round([int]$v/1000.0,2) + 's' }"
            "    else { $_.Name + ' = ' + $v } } }" % _LOG)
        out = ps(script, timeout=120)[1]
        return admin_hint(out) or "[错误] 没读到启动事件"
    return "[错误] 未知 action：%s（可用 time/slow/detail/state）" % action

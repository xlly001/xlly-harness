"""Windows 空间占用分析：临时文件 / 回收站 / 缓存 / WinSxS。

[2026-10-02 新增 · 第六批] 只统计不删除，这是刻意的：
    「盘满了」的正确处理顺序是先看清楚谁大，再决定删什么。
    工具直接给个「清理」按钮很容易把该留的东西删掉（比如 WinSxS 里
    有一部分是系统回滚用的，用 DISM 清理和手动删是两回事）。

统计的都是公认的垃圾聚集地，但每一项都标出「能不能直接删」的口径。
"""
from __future__ import annotations

import os

from .registry import tool
from .win_common import human_bytes, ps, q

_TARGETS = [
    ("用户临时文件", "%TEMP%", "可以删，正在用的文件会跳过"),
    ("系统临时文件", r"%SystemRoot%\Temp", "可以删，需要管理员"),
    ("回收站", r"%SystemDrive%\$Recycle.Bin", "清空回收站即可"),
    ("Windows 更新缓存", r"%SystemRoot%\SoftwareDistribution\Download", "可以删，之后更新会重新下载"),
    ("预读取缓存", r"%SystemRoot%\Prefetch", "可以删，删完头几次启动会稍慢"),
    ("缩略图缓存", r"%LOCALAPPDATA%\Microsoft\Windows\Explorer", "可以删，之后会自动重建"),
    ("日志文件", r"%SystemRoot%\Logs", "可以删，排障时才需要看"),
    ("崩溃转储", r"%SystemRoot%\Minidump", "确认不需要分析蓝屏就可以删"),
]


@tool("win_clean",
      "空间占用分析（只报告不删除）：action=scan 扫常见垃圾目录给出大小排行，"
      "winsxs 看组件存储占用和可清理量，recycle 看回收站，"
      "temp 只看临时文件，detail 列出某个目录里最大的文件（path 必填）。",
      {"action": {"type": "string"}, "path": {"type": "string"},
       "top": {"type": "integer"}})
def win_clean(action="scan", path="", top=15):
    a = (action or "scan").strip().lower()
    n = max(1, min(int(top or 15), 100))

    if a == "scan":
        pairs = ",".join("@('%s','%s')" % (label, p.replace("'", "''")) for label, p, _ in _TARGETS)
        script = (
            "$items = @(%s);"
            "$out = foreach ($it in $items) {"
            "  $p = [Environment]::ExpandEnvironmentVariables($it[1]);"
            "  if (Test-Path -LiteralPath $p) {"
            "    $s = (Get-ChildItem -LiteralPath $p -Recurse -File -Force "
            "-ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum;"
            "    [PSCustomObject]@{ L=$it[0]; MB=[math]::Round($s/1MB,1); P=$p; Exists=$true }"
            "  } else {"
            "    [PSCustomObject]@{ L=$it[0]; MB=0; P=$p; Exists=$false } } };"
            "$out | Sort-Object MB -Descending | ForEach-Object {"
            "  if ($_.Exists) { $_.L.PadRight(18) + $_.MB.ToString().PadLeft(10) + ' MB   ' + $_.P }"
            "  else { $_.L.PadRight(18) + '   (不存在)   ' + $_.P } };"
            "'--- 合计 ' + [math]::Round(($out | Measure-Object MB -Sum).Sum/1024,2) + ' GB ---'"
            % pairs)
        rc, out = ps(script, timeout=300)
        if not out:
            return "[错误] 扫描没有输出"
        return out + "\n口径：上面每项能否直接删，见工具说明；WinSxS 请用 DISM 清理，别手删。"

    if a == "winsxs":
        script = ("$sx = Join-Path $env:SystemRoot 'WinSxS';"
                  "'组件存储目录：' + $sx;"
                  "$s = (Get-ChildItem -LiteralPath $sx -Recurse -File -Force "
                  "-ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum;"
                  "'实际占用（含硬链接，会偏大）：' + [math]::Round($s/1GB,2) + ' GB';"
                  "'--- DISM 分析（需要管理员，可能较慢）---';"
                  "try { Dism /Online /Cleanup-Image /AnalyzeComponentStore } "
                  "catch { '需要管理员权限才能分析' }")
        return ps(script, timeout=600)[1]

    if a == "recycle":
        script = ("$rb = Join-Path $env:SystemDrive '$Recycle.Bin';"
                  "$s = (Get-ChildItem -LiteralPath $rb -Recurse -File -Force "
                  "-ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum;"
                  "'回收站占用：' + [math]::Round($s/1MB,1) + ' MB'")
        return ps(script, timeout=180)[1]

    if a == "temp":
        script = ("foreach ($p in @($env:TEMP, (Join-Path $env:SystemRoot 'Temp'))) {"
                  "  if (Test-Path $p) {"
                  "    $s = (Get-ChildItem -LiteralPath $p -Recurse -File -Force "
                  "-ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum;"
                  "    $p + '  ' + [math]::Round($s/1MB,1) + ' MB' } }")
        return ps(script, timeout=240)[1]

    if a == "detail":
        if not path:
            return "[错误] detail 需要 path 参数"
        p = os.path.abspath(path)
        if not os.path.isdir(p):
            return "[错误] 目录不存在：%s" % p
        script = ("Get-ChildItem -LiteralPath %s -Recurse -File -Force "
                  "-ErrorAction SilentlyContinue | Sort-Object Length -Descending | "
                  "Select-Object -First %d | ForEach-Object {"
                  "  [math]::Round($_.Length/1MB,1).ToString().PadLeft(9) + ' MB  ' + "
                  "$_.LastWriteTime.ToString('yyyy-MM-dd') + '  ' + $_.FullName }"
                  % (q(p), n))
        return ps(script, timeout=300)[1] or "[ok] 没有结果"

    return "[错误] 未知 action：%s（可用 scan/winsxs/recycle/temp/detail）" % action

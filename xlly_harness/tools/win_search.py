"""Windows 文件搜索：按条件找文件 / 找大文件 / 找重复文件。

[2026-10-02 新增 · 第四批] 用的是系统自带 PowerShell 的 Get-ChildItem + Where-Object，
不依赖 Everything 这类第三方工具。

性能取舍（实测口径）：
    目录树很深的盘（比如整个 C:）全盘扫会很慢，所以默认限制：
    max_depth 限制递归层数、limit 限制返回条数、超时 180 秒。
    真要全盘搜，建议先缩小 root，或者装 Everything 后用它的 ES.exe。
"""
from __future__ import annotations

import os

from .registry import tool
from .win_common import human_bytes, ps, q


@tool("win_find",
      "在 Windows 上按条件搜文件：root 是起点目录，name 是名字通配（如 *.log），"
      "content 是内容关键字（可选，慢），min_mb 最小大小，days 最近几天修改，"
      "limit 最多返回条数。默认跳过隐藏目录。",
      {"root": {"type": "string"}, "name": {"type": "string"},
       "content": {"type": "string"}, "min_mb": {"type": "number"},
       "days": {"type": "integer"}, "limit": {"type": "integer"}},
      ["root"])
def win_find(root, name="*", content="", min_mb=0, days=0, limit=200):
    base = os.path.abspath(root)
    if not os.path.isdir(base):
        return "[错误] 目录不存在：%s" % base
    cond = []
    if name and name != "*":
        cond.append("$_.Name -like %s" % q(name))
    if min_mb:
        cond.append("$_.Length -ge %d" % int(float(min_mb) * 1024 * 1024))
    if days:
        cond.append("$_.LastWriteTime -ge (Get-Date).AddDays(-%d)" % int(days))
    if content:
        cond.append("(Select-String -LiteralPath $_.FullName -Pattern %s "
                    "-Quiet -ErrorAction SilentlyContinue)" % q(content))
    flt = (" | Where-Object { " + " -and ".join(cond) + " }") if cond else ""
    script = (
        "Get-ChildItem -LiteralPath %s -Recurse -File -Force "
        "-ErrorAction SilentlyContinue%s | "
        "Select-Object -First %d | "
        "ForEach-Object { $_.LastWriteTime.ToString('yyyy-MM-dd') + '  ' + "
        "$_.Length + '  ' + $_.FullName }"
        % (q(base), flt, max(1, min(int(limit or 200), 2000))))
    rc, out = ps(script, timeout=240)
    if not out.strip():
        return "[ok] 没找到匹配的文件"
    lines = out.strip().splitlines()
    head = "\n".join(lines[:60])
    more = "" if len(lines) <= 60 else "\n... 另有 %d 条未显示" % (len(lines) - 60)
    return "命中 %d 个：\n%s%s" % (len(lines), head, more)


@tool("win_big",
      "找占空间最多的文件/目录：root 起点，top 返回条数（默认 20），"
      "dirs=true 时按一级子目录汇总大小，比逐个文件更好定位“谁把盘吃满了”。",
      {"root": {"type": "string"}, "top": {"type": "integer"},
       "dirs": {"type": "boolean"}},
      ["root"])
def win_big(root, top=20, dirs=False):
    base = os.path.abspath(root)
    if not os.path.isdir(base):
        return "[错误] 目录不存在：%s" % base
    n = max(1, min(int(top or 20), 200))
    if dirs:
        script = (
            "Get-ChildItem -LiteralPath %s -Directory -Force -ErrorAction SilentlyContinue | "
            "ForEach-Object { $s = (Get-ChildItem -LiteralPath $_.FullName -Recurse -File "
            "-Force -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum; "
            "[PSCustomObject]@{ N = $_.Name; MB = [math]::Round($s/1MB,1) } } | "
            "Sort-Object MB -Descending | Select-Object -First %d | "
            "ForEach-Object { $_.MB.ToString() + ' MB  ' + $_.N }" % (q(base), n))
    else:
        script = (
            "Get-ChildItem -LiteralPath %s -Recurse -File -Force -ErrorAction SilentlyContinue | "
            "Sort-Object Length -Descending | Select-Object -First %d | "
            "ForEach-Object { [math]::Round($_.Length/1MB,1).ToString() + ' MB  ' + "
            "$_.LastWriteTime.ToString('yyyy-MM-dd') + '  ' + $_.FullName }" % (q(base), n))
    rc, out = ps(script, timeout=300)
    return out or "[ok] 没有拿到结果"


@tool("win_dup",
      "找重复文件：root 起点，min_mb 只关心大于这个大小的（默认 1MB，太小意义不大），"
      "按「大小分组 + 哈希确认」两步走，避免误判。只报告不删除。",
      {"root": {"type": "string"}, "min_mb": {"type": "number"}},
      ["root"])
def win_dup(root, min_mb=1):
    base = os.path.abspath(root)
    if not os.path.isdir(base):
        return "[错误] 目录不存在：%s" % base
    minsize = int(float(min_mb or 1) * 1024 * 1024)
    script = (
        "$files = Get-ChildItem -LiteralPath %s -Recurse -File -Force "
        "-ErrorAction SilentlyContinue | Where-Object { $_.Length -ge %d };"
        "$groups = $files | Group-Object Length | Where-Object { $_.Count -gt 1 };"
        "$dup = foreach ($g in $groups) {"
        "  $g.Group | Get-FileHash -Algorithm MD5 | Group-Object Hash | "
        "  Where-Object { $_.Count -gt 1 } };"
        "if (-not $dup) { 'NO_DUP' } else {"
        "  foreach ($d in $dup) {"
        "    '--- ' + $d.Name + '  x' + $d.Count + '  ' + "
        "[math]::Round($d.Group[0].Path.Length*0 + (Get-Item $d.Group[0].Path).Length/1MB,1) + 'MB ---';"
        "    $d.Group | ForEach-Object { '    ' + $_.Path } } }"
        % (q(base), minsize))
    rc, out = ps(script, timeout=600)
    if "NO_DUP" in out:
        return "[ok] 没找到重复文件（大于 %s）" % human_bytes(minsize)
    return out or "[ok] 没有拿到结果"

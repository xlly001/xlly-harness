"""Windows 注册表体检：启动项 / 卸载残留 / 右键菜单。

[2026-10-02 新增 · 第五批] 只读扫描，不删任何东西。
「体检」和「清理」分开做是刻意的：扫描结果给人看，删不删由人决定。

实际价值最高的两项：
    startup —— 列出所有自启项，并且标注目标文件是否还存在。
      软件卸载后残留的 Run 项会让每次开机都去启动一个不存在的程序，
      拖慢开机还查不出原因，这是最常见的注册表垃圾。
    orphan  —— 卸载残留：Uninstall 键还在，但它指向的卸载程序已经没了。
      这种条目会让「程序和功能」列表里留着一堆卸不掉的幽灵软件。
"""
from __future__ import annotations

from .registry import tool
from .win_common import ps

_RUN_KEYS = [
    ("HKCU", r"HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run"),
    ("HKCU", r"HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce"),
    ("HKLM", r"HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run"),
    ("HKLM", r"HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\RunOnce"),
    ("HKLM", r"HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run"),
]


@tool("win_regcheck",
      "注册表体检（只读）：action=startup 列全部自启项并标注目标文件是否存在，"
      "uninstall 找卸载残留（软件已没但条目还在），"
      "contextmenu 统计右键菜单扩展，installer 看当前用户注册表体积前几名。",
      {"action": {"type": "string"}})
def win_regcheck(action="startup"):
    a = (action or "startup").strip().lower()

    if a == "startup":
        pairs = ",".join("@('%s','%s')" % (h, k) for h, k in _RUN_KEYS)
        script = (
            "$keys = @(%s);"
            "$rows = foreach ($p in $keys) {"
            "  $h = $p[0]; $k = $p[1];"
            "  $props = (Get-ItemProperty -Path $k -ErrorAction SilentlyContinue);"
            "  if ($props) {"
            "    $props.PSObject.Properties | Where-Object { $_.Name -notlike 'PS*' } | ForEach-Object {"
            "      $val = [string]$_.Value;"
            "      $exe = ($val -replace '^\"([^\"]+)\".*$','$1') -replace '^(\\S+\\.[eE][xX][eE]).*$','$1';"
            "      $tag = 'ok ';"
            "      if (-not (Test-Path -LiteralPath $exe -ErrorAction SilentlyContinue)) { $tag = '!! ' };"
            "      '[' + $tag + '] ' + $h + '  ' + $_.Name + '  -> ' + $exe"
            "    }"
            "  }"
            "};"
            "if (-not $rows) { '没有查到自启项' } else { $rows }" % pairs)
        rc, out = ps(script, timeout=120)
        return out or "[ok] 没有查到自启项"

    if a == "uninstall":
        script = (
            "$paths = @('HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*',"
            "'HKLM:\\SOFTWARE\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*',"
            "'HKCU:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\*');"
            "$all = Get-ItemProperty $paths -ErrorAction SilentlyContinue | "
            "Where-Object { $_.DisplayName };"
            "$dead = $all | Where-Object {"
            "  $u = $_.UninstallString; $r = $_.InstallLocation;"
            "  ($u -and -not (Test-Path -LiteralPath (($u -replace '^\"([^\"]+)\".*$','$1' "
            "-replace ' /.*$','' -replace '^MsiExec.exe.*$','')))) -or"
            "  ($r -and -not (Test-Path -LiteralPath $r)) };"
            "'总条目 ' + $all.Count + ' 个，疑似残留 ' + $dead.Count + ' 个：';"
            "$dead | Select-Object -First 40 | ForEach-Object {"
            "  '  ' + $_.DisplayName + '   安装位置: ' + $_.InstallLocation + "
            "'   卸载命令: ' + $_.UninstallString }")
        return ps(script, timeout=180)[1] or "[ok] 没查到残留"

    if a == "contextmenu":
        # 注意：Classes\* 里的 * 是「所有文件类型」的字面星号，
        # 用 PowerShell 的 Get-ChildItem 会被当通配符展开成海量键然后超时。
        # 改用 reg query，cmd 层不解释 *，快且稳。
        from .win_common import run as _run_cmd
        out = []
        for hive, label in (("HKLM", "系统级"), ("HKCU", "用户级")):
            rc, text = _run_cmd(["reg", "query",
                                 r"%s\SOFTWARE\Classes\*\shellex\ContextMenuHandlers" % hive],
                                timeout=45)
            if rc == 0 and text:
                items = [l.strip() for l in text.splitlines() if l.strip().startswith("HKEY_")]
                out.append("%s右键菜单扩展: %d 个" % (label, len(items)))
                out.extend("  " + i.rsplit("\\", 1)[-1] for i in items[:40])
            else:
                out.append("%s右键菜单扩展: 读取失败或无（%s）" % (label, (text or "").strip()[:60]))
        return "\n".join(out)

    if a == "installer":
        script = (
            "$k = 'HKCU:\\SOFTWARE';"
            "Get-ChildItem $k -ErrorAction SilentlyContinue | ForEach-Object {"
            "  $n = $_.PSChildName;"
            "  $c = 0;"
            "  try { $c = (Get-ChildItem $_.PSPath -Recurse -ErrorAction SilentlyContinue).Count }"
            "  catch {}"
            "  [PSCustomObject]@{ Name=$n; Sub=$c } } |"
            "Sort-Object Sub -Descending | Select-Object -First 15 |"
            "ForEach-Object { '  ' + $_.Sub.ToString().PadLeft(6) + ' 个键  ' + $_.Name }")
        return ps(script, timeout=240)[1]

    return "[错误] 未知 action：%s（可用 startup/uninstall/contextmenu/installer）" % action


@tool("win_serv",
      "服务排查：action=auto 列出所有自动启动服务及其运行状态（找出该启动却没启动的），"
      "deps 看某服务的依赖关系（name 必填），failed 从事件日志找启动失败的服务，"
      "types 统计各类启动方式的数量。",
      {"action": {"type": "string"}, "name": {"type": "string"}})
def win_serv(action="auto", name=""):
    a = (action or "auto").strip().lower()

    if a == "auto":
        script = (
            "Get-CimInstance Win32_Service | Where-Object { $_.StartMode -eq 'Auto' } | "
            "Sort-Object State, Name | ForEach-Object {"
            "  $tag = 'ok '; if ($_.State -ne 'Running') { $tag = '!! ' };"
            "  '[' + $tag + '] ' + $_.Name + '  ' + $_.State + '  <- ' + $_.DisplayName }")
        return ps(script, timeout=120)[1]

    if a == "deps":
        if not name:
            return "[错误] deps 需要 name 参数"
        script = ("$s = Get-CimInstance Win32_Service -Filter \"Name='%s'\";"
                  "if (-not $s) { 'NOT_FOUND' } else {"
                  "'服务: ' + $s.Name + '  (' + $s.DisplayName + ')';"
                  "'状态: ' + $s.State + '   启动方式: ' + $s.StartMode;"
                  "'--- 它依赖谁 ---';"
                  "if ($s.Dependencies) { $s.Dependencies | ForEach-Object { '  ' + $_ } }"
                  " else { '  （无）' };"
                  "'--- 谁依赖它 ---';"
                  "$dep = Get-CimInstance Win32_DependentService "
                  "-Filter \"Dependent='%s'\" -ErrorAction SilentlyContinue;"
                  "if ($dep) { $dep | ForEach-Object { '  ' + $_.Antecedent.Name } }"
                  " else { '  （无）' } }" % (name, name))
        out = ps(script, timeout=90)[1]
        return "[错误] 找不到服务：%s" % name if "NOT_FOUND" in out else out

    if a == "failed":
        script = (
            "Get-WinEvent -FilterHashtable @{LogName='System'; "
            "ProviderName='Service Control Manager'} -MaxEvents 60 "
            "-ErrorAction SilentlyContinue | Where-Object { $_.Id -in 7000,7009,7011,7023,7031 } | "
            "Select-Object -First 25 | ForEach-Object {"
            "  $_.TimeCreated.ToString('MM-dd HH:mm') + '  [' + $_.Id + ']  ' + "
            "(($_.Message -split \"`n\")[0]) }")
        out = ps(script, timeout=120)[1]
        return out or "[ok] 事件日志里没有服务启动失败记录"

    if a == "types":
        script = ("Get-CimInstance Win32_Service | Group-Object StartMode | "
                  "Sort-Object Count -Descending | "
                  "ForEach-Object { $_.Name + ': ' + $_.Count + ' 个' }")
        return ps(script, timeout=90)[1]

    return "[错误] 未知 action：%s（可用 auto/deps/failed/types）" % action

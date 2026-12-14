"""Windows 安全审计：登录记录 / 权限状态 / 加密状态 / 网络暴露面。

[2026-10-02 新增 · 第六批] 全是只读查询。

分两类：
    一类要管理员权限才能读（安全日志 4624/4625）——读不到会明确说明，
    一类普通权限就能读（UAC 设置、BitLocker 状态、本地管理员组、
    共享列表、防火墙总状态、自动登录配置）。

自动登录那条特别提一下：很多人不知道自己机器上开着自动登录，
密码是明文写在注册表 Winlogon 键里的。这个工具会把它指出来。
"""
from __future__ import annotations

from .registry import tool
from .win_common import admin_hint, ps, run


@tool("win_sec",
      "Windows 安全审计（只读）：action=logon 看最近登录成功/失败记录（需管理员），"
      "uac 看 UAC 等级和自动登录配置，bitlocker 看磁盘加密状态，"
      "admins 列本地管理员组成员，exposure 看共享和监听端口暴露面，"
      "overview 一屏汇总。",
      {"action": {"type": "string"}, "count": {"type": "integer"}})
def win_sec(action="overview", count=20):
    a = (action or "overview").strip().lower()
    n = max(1, min(int(count or 20), 200))

    if a == "logon":
        script = (
            "Get-WinEvent -FilterHashtable @{LogName='Security'; Id=4624,4625} "
            "-MaxEvents %d -ErrorAction SilentlyContinue | ForEach-Object {"
            "  $x = [xml]$_.ToXml();"
            "  $d = @{}; $x.Event.EventData.Data | ForEach-Object { $d[$_.Name] = $_.'#text' };"
            "  $kind = if ($_.Id -eq 4624) { '成功' } else { '失败' };"
            "  $_.TimeCreated.ToString('MM-dd HH:mm:ss') + '  [' + $kind + ']  类型' + "
            "$d['LogonType'] + '  用户: ' + $d['TargetUserName'] + '  来源: ' + "
            "$d['IpAddress'] }" % n)
        out = ps(script, timeout=180)[1]
        if not out or "没有" in out:
            return (admin_hint(out) if out else
                    "[错误] 读不到安全日志（通常需要管理员权限）。\n"
                    "用管理员身份跑，或改看 System 日志里的登录事件。")
        return out

    if a == "uac":
        script = (
            "'--- UAC 设置 ---';"
            "$k = 'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Policies\\System';"
            "$p = Get-ItemProperty $k -ErrorAction SilentlyContinue;"
            "'EnableLUA            = ' + $p.EnableLUA + '   (1=开启, 0=完全关闭)';"
            "'ConsentPromptBehaviorAdmin = ' + $p.ConsentPromptBehaviorAdmin + "
            "'   (0=不提示直接提权, 2=需要同意, 5=需要同意非Windows二进制)';"
            "'PromptOnSecureDesktop = ' + $p.PromptOnSecureDesktop;"
            "'--- 自动登录检查 ---';"
            "$w = Get-ItemProperty 'HKLM:\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\Winlogon' "
            "-ErrorAction SilentlyContinue;"
            "if ($w.AutoAdminLogon -eq '1') { "
            "  '!! 已开启自动登录，用户名: ' + $w.DefaultUserName + "
            "'（密码存在注册表 DefaultPassword 里，任何人可读）' }"
            " else { 'ok 未开启自动登录' }")
        return ps(script, timeout=90)[1]

    if a == "bitlocker":
        script = ("try { Get-BitLockerVolume -ErrorAction Stop | ForEach-Object {"
                  "  $_.MountPoint + '  ' + $_.VolumeStatus + '  保护: ' + "
                  "$_.ProtectionStatus + '  加密方式: ' + $_.EncryptionMethod } }"
                  "catch { '读不到 BitLocker（家庭版没有此功能，或需要管理员权限）' }")
        return ps(script, timeout=90)[1]

    if a == "admins":
        script = ("$g = Get-LocalGroupMember -Group (Get-LocalGroup -SID "
                  "'S-1-5-32-544').Name -ErrorAction SilentlyContinue;"
                  "if (-not $g) { '读不到（需要管理员权限）' } else {"
                  "$g | ForEach-Object { '  ' + $_.Name + '   (' + $_.PrincipalSource + ')' } }")
        return ps(script, timeout=90)[1]

    if a == "exposure":
        rc, shares = run(["net", "share"], timeout=30)
        rc2, listen = run(["netstat", "-ano"], timeout=40)
        rows = [l for l in (listen or "").splitlines() if "LISTENING" in l.upper()]
        # 只看对外监听（0.0.0.0），127.0.0.1 的不算暴露
        exposed = [l.strip() for l in rows if "0.0.0.0:" in l or "[::]:" in l]
        return ("=== 共享 ===\n%s\n\n=== 对外监听的端口（%d 个，前 40）===\n%s"
                % (shares or "(无)", len(exposed), "\n".join(exposed[:40])))

    if a == "overview":
        script = (
            "'=== UAC ===';"
            "$p = Get-ItemProperty 'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Policies\\System' "
            "-ErrorAction SilentlyContinue;"
            "'  EnableLUA = ' + $p.EnableLUA;"
            "$w = Get-ItemProperty 'HKLM:\\SOFTWARE\\Microsoft\\Windows NT\\CurrentVersion\\Winlogon' "
            "-ErrorAction SilentlyContinue;"
            "'  自动登录 = ' + $(if ($w.AutoAdminLogon -eq '1') { '已开启（风险）' } else { '未开启' });"
            "'=== 加密 ===';"
            "try { $b = Get-BitLockerVolume -ErrorAction Stop | Where-Object "
            "{ $_.VolumeStatus -ne 'FullyDecrypted' };"
            "  if ($b) { $b | ForEach-Object { '  ' + $_.MountPoint + ' ' + $_.VolumeStatus } }"
            "  else { '  没有已加密的卷' } } catch { '  读不到（家庭版或需管理员）' };"
            "'=== 管理员组成员 ===';"
            "try { Get-LocalGroupMember -Group (Get-LocalGroup -SID 'S-1-5-32-544').Name "
            "-ErrorAction SilentlyContinue | ForEach-Object { '  ' + $_.Name } }"
            "catch { '  读不到' };"
            "'=== 防火墙 ===';"
            "try { Get-NetFirewallProfile | ForEach-Object { '  ' + $_.Name + ': ' + "
            "$(if ($_.Enabled) { '已开启' } else { '已关闭（风险）' }) } }"
            "catch { '  读不到' }")
        return ps(script, timeout=120)[1]

    return "[错误] 未知 action：%s（可用 logon/uac/bitlocker/admins/exposure/overview）" % action

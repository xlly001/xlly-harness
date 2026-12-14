# -*- coding: utf-8 -*-
"""Windows 网络诊断：连通性 / 路由 / DNS / 端口 / 路由表 / ARP / HTTP 探测。

[2026-10-03 新增] 现有 win_net / win_netadv 偏「配置」（改 IP、看网卡、防火墙），
这一批专做「诊断」——网断了、连不上、慢，靠这几个定位。

用系统自带命令（ping / tracert / nslookup / route / arp），不装任何东西。
"""
from .registry import tool
from .netops import Budget
from .win_common import ps, run, q

# [2026-11-07 加] 白名单 + 总预算。为什么要白名单：这些值会拼进 PowerShell
# 脚本，PS 的单引号字符串只认 `''` 转义；把 `type` / `method` 直接当命令片段
# 使用等于把「执行任意命令」的入口交给模型参数。
_DNS_TYPES = ("A", "AAAA", "MX", "TXT", "CNAME", "NS", "PTR", "SOA", "SRV", "CAA")
_HTTP_METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")
_PORT_BUDGET_S = 20.0   # win_port 总预算，低于全局工具超时（默认 30 秒）


@tool("win_ping", "ping 一个主机，返回延迟与丢包。count 默认 4 次",
      {"host": {"type": "string"}, "count": {"type": "integer"},
       "size": {"type": "integer"}},
      ["host"])
def win_ping(host, count=4, size=None):
    n = max(1, min(20, int(count or 4)))
    cmd = ["ping", "-n", str(n)]
    if size:
        cmd += ["-l", str(int(size))]
    cmd.append(str(host))
    rc, out = run(cmd, timeout=20 + n * 4)
    return out or ("[错误] ping 无输出（rc=%s）" % rc)


@tool("win_tracert",
      "路由跟踪，看包在哪一跳卡住。-d 不解析域名（快），hops 默认 16",
      {"host": {"type": "string"}, "hops": {"type": "integer"},
       "resolve": {"type": "boolean"}},
      ["host"])
def win_tracert(host, hops=16, resolve=False):
    cmd = ["tracert", "-h", str(max(1, min(64, int(hops or 16))))]
    if not resolve:
        cmd.append("-d")
    cmd.append(str(host))
    rc, out = run(cmd, timeout=120)
    return out or ("[错误] tracert 无输出（rc=%s）" % rc)


@tool("win_dnsq",
      "DNS 查询。type 可 A / AAAA / MX / TXT / CNAME / NS / PTR",
      {"name": {"type": "string"}, "type": {"type": "string"},
       "server": {"type": "string"}},
      ["name"])
def win_dnsq(name, type="A", server=None):
    # [2026-11-07 修·注入] 原来只有 name 手工把单引号翻倍，`type` 与 `server`
    # 原样拼进脚本：server="1.1.1.1'; whoami; '" 会被 PowerShell 当命令执行。
    # 现在 name/server 统一走 q()（单引号规则），type 走白名单。
    rtype = str(type or "A").strip().upper()
    if rtype not in _DNS_TYPES:
        return ("[错误] 不支持的记录类型：%r（可用 %s）"
                % (type, " / ".join(_DNS_TYPES)))
    sv = ("-Server %s" % q(str(server).strip())) if server else ""
    rc, out = ps("Resolve-DnsName -Name %s -Type %s %s "
                 "-ErrorAction SilentlyContinue | "
                 "Select-Object Name,Type,IPAddress,NameHost,Strings | "
                 "Format-Table -AutoSize | Out-String -Width 200"
                 % (q(name), rtype, sv),
                 timeout=40)
    if rc != 0:
        return out
    out = str(out).strip()
    return out or "[!!] 没有解析结果（域名不存在或该类型无记录）"


@tool("win_port",
      "探测某主机的端口通不通，可给多个端口（逗号分隔）。比 Test-NetConnection 快",
      {"host": {"type": "string"}, "ports": {"type": "string"},
       "timeout_ms": {"type": "integer"}},
      ["host", "ports"])
def win_port(host, ports, timeout_ms=2000):
    plist = [p.strip() for p in str(ports).split(",") if p.strip()]
    plist = plist[:24]
    # [2026-11-07 统一口径] 每个端口起一次完整 PS 会话（实测 1–3 秒），
    # 24 个端口最坏能到 70 秒以上，早就越过全局工具超时。加总预算 + 如实报已探数。
    b = Budget(_PORT_BUDGET_S)
    lines = []
    for p in plist:
        if b.expired():
            break
        try:
            port = int(p)
        except ValueError:
            lines.append("%-6s 端口格式不对" % p)
            continue
        rc, out = ps(
            "$c=New-Object Net.Sockets.TcpClient;"
            "$t=$c.ConnectAsync('%s',%d);"
            "if($t.Wait(%d) -and $c.Connected){'OPEN'}else{'CLOSED'};"
            "$c.Close()" % (str(host).replace("'", "''"), port,
                            max(200, int(timeout_ms or 2000))),
            timeout=b.cap(30))
        state = str(out).strip().splitlines()[-1] if str(out).strip() else "?"
        lines.append("%-6s %s" % (port, "通" if "OPEN" in state else "不通"))
    head = "[ok] %s（已探测 %d/%d 个端口，实测 %.1f 秒）" % (
        host, len(lines), len(plist), b.spent())
    if len(lines) < len(plist):
        head += ("\n  [截断] 总预算 %.0f 秒用尽：剩余 %d 个端口未探测"
                 % (_PORT_BUDGET_S, len(plist) - len(lines)))
    return "%s\n  %s" % (head, "\n  ".join(lines))


@tool("win_route", "打印本机路由表（route print）",
      {"family": {"type": "string"}}, [])
def win_route(family="ipv4"):
    f = {"ipv4": "-4", "4": "-4", "ipv6": "-6", "6": "-6"}.get(
        str(family or "ipv4").lower())
    cmd = ["route", "print"] + ([f] if f else [])
    rc, out = run(cmd, timeout=30)
    return out or ("[错误] route 无输出（rc=%s）" % rc)


@tool("win_arp", "打印 ARP 表（局域网里能看到的邻居与 MAC）",
      {}, [])
def win_arp():
    rc, out = run(["arp", "-a"], timeout=30)
    return out or ("[错误] arp 无输出（rc=%s）" % rc)


@tool("win_httpcheck",
      "探一个 URL：状态码、耗时、响应头、体积。用于判断「接口通了但慢/报错」",
      {"url": {"type": "string"}, "method": {"type": "string"},
       "timeout": {"type": "integer"}},
      ["url"])
def win_httpcheck(url, method="GET", timeout=15):
    # [2026-11-07 修·注入] method 原来只做 .upper() 就直接进 `$m='%s'`，
    # 传 `GET'; whoami; '` 就能在 PowerShell 里执行任意命令（上限化后是
    # `GET'; WHOAMI; '`，照样逃出字符串）。改为白名单 + q() 双重处理。
    m = str(method or "GET").strip().upper()
    if m not in _HTTP_METHODS:
        return ("[错误] 不支持的 method：%r（可用 %s）"
                % (method, " / ".join(_HTTP_METHODS)))
    script = (
        "$u=%s;$m=%s;"
        "$sw=[Diagnostics.Stopwatch]::StartNew();"
        "try{"
        "$r=Invoke-WebRequest -Uri $u -Method $m -TimeoutSec %d "
        "-UseBasicParsing -ErrorAction Stop;"
        "$sw.Stop();"
        "\"状态码 : {0}\" -f [int]$r.StatusCode;"
        "\"耗时   : {0} ms\" -f $sw.ElapsedMilliseconds;"
        "\"体积   : {0} 字节\" -f $r.RawContentLength;"
        "\"服务端 : {0}\" -f $r.Headers['Server'];"
        "\"类型   : {0}\" -f $r.Headers['Content-Type']"
        "}catch{"
        "$sw.Stop();"
        "\"失败   : {0}\" -f $_.Exception.Message;"
        "\"耗时   : {0} ms\" -f $sw.ElapsedMilliseconds"
        "}"
        % (q(url), q(m), max(1, int(timeout or 15))))
    rc, out = ps(script, timeout=max(30, int(timeout or 15) + 20))
    if rc != 0:
        return out
    return "[ok] %s\n  %s" % (url, str(out).strip().replace("\n", "\n  "))

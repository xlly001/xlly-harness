"""Windows 网络进阶：端口探测 / 连接追踪 / 路由追踪 / HTTP 探测。

[2026-10-02 新增 · 第六批] 和 win_net 的分工：
    win_net 是「看本机网络配置」（ipconfig / route / arp 那一类），
    本模块是「往外探测」和「看连接关系」——
    某个端口通不通、连到哪儿去了、链路在哪一跳断的、服务能不能访问。

端口探测用 TcpClient + 短超时，不用 Test-NetConnection：
后者每个端口要起一次完整的 PS 会话，扫 10 个端口要 10 秒以上，太慢。
"""
from __future__ import annotations

import socket

from .registry import tool
from .netops import Budget
from .win_common import ps, q

# [2026-11-07 加·总预算] 扫描必须自己有上限：200 个端口 × 0.8s 串行连接
# 最坏 160 秒，远超全局工具超时（默认 30 秒）。撞上全局上限后本函数会被
# 外层放弃，但**线程还在继续连**，用户看到的是「工具卡住 + 无结果」。
# 20 秒留 10 秒余量给解析与回执；截断时如实报「已扫 N/M」。
_SCAN_BUDGET_S = 20.0


@tool("win_netadv",
      "网络探测：action=scan 探测目标端口（host + ports 逗号分隔），"
      "conn 看当前所有连接并按进程分组，trace 路由追踪（host 必填），"
      "http 探测网址（url 必填，看状态码和耗时），"
      "tcp 看本机监听端口对应的进程。",
      {"action": {"type": "string"}, "host": {"type": "string"},
       "ports": {"type": "string"}, "url": {"type": "string"},
       "timeout": {"type": "number"}})
def win_netadv(action="scan", host="", ports="80,443,22,3389,8080", url="", timeout=0.8):
    a = (action or "scan").strip().lower()

    if a == "scan":
        if not host:
            return "[错误] scan 需要 host 参数"
        try:
            to = max(0.2, min(float(timeout or 0.8), 5.0))
        except Exception:
            to = 0.8
        plist = []
        for part in (ports or "").split(","):
            part = part.strip()
            if not part:
                continue
            if "-" in part:
                try:
                    lo, hi = part.split("-", 1)
                    plist.extend(range(int(lo), int(hi) + 1))
                except Exception:
                    continue
            elif part.isdigit():
                plist.append(int(part))
        plist = plist[:200]
        if not plist:
            return "[错误] ports 没解析出有效端口"
        b = Budget(_SCAN_BUDGET_S)
        lines = []
        for p in plist:
            if b.expired():
                break
            try:
                s = socket.create_connection((host, p), timeout=b.cap(to))
                try:
                    # banner 读取同样吃预算，否则每个开放端口都能多阻塞 0.6 秒
                    s.settimeout(b.cap(0.6))
                    banner = s.recv(80)
                except Exception:
                    banner = b""
                s.close()
                extra = ""
                if banner:
                    try:
                        extra = "   banner: " + banner.decode("utf-8", "ignore").strip()[:60]
                    except Exception:
                        extra = ""
                lines.append("[ok] %s:%d 开放%s" % (host, p, extra))
            except socket.timeout:
                lines.append("[--] %s:%d 超时（可能被防火墙丢弃）" % (host, p))
            except ConnectionRefusedError:
                lines.append("[--] %s:%d 拒绝（主机在，端口没开）" % (host, p))
            except OSError as e:
                lines.append("[!!] %s:%d 不可达（%s）" % (host, p, e))
        scanned = len(lines)
        opens = len([l for l in lines if l.startswith("[ok]")])
        head = ("扫描 %d/%d 个端口（总预算 %.0f 秒，实测 %.1f 秒），开放 %d 个："
                % (scanned, len(plist), _SCAN_BUDGET_S, b.spent(), opens))
        if scanned < len(plist):
            # 不许假装扫完：未扫的端口既不是「开放」也不是「关闭」
            head += ("\n[截断] 总预算用尽：剩余 %d 个端口未扫，"
                     "可调小 timeout 或分批再扫" % (len(plist) - scanned))
        return head + "\n" + "\n".join(lines)

    if a == "conn":
        script = (
            "Get-NetTCPConnection -ErrorAction SilentlyContinue | "
            "Where-Object State -eq 'Established' | "
            "Group-Object OwningProcess | ForEach-Object {"
            "  $proc = Get-Process -Id $_.Name -ErrorAction SilentlyContinue;"
            "  '--- ' + $(if ($proc) { $proc.ProcessName } else { '未知进程' }) + "
            "' (PID ' + $_.Name + ')  连接数 ' + $_.Count + ' ---';"
            "  $_.Group | Select-Object -First 6 | ForEach-Object {"
            "    '    ' + $_.LocalAddress + ':' + $_.LocalPort + '  ->  ' + "
            "$_.RemoteAddress + ':' + $_.RemotePort } }")
        return ps(script, timeout=120)[1] or "[ok] 当前没有已建立的连接"

    if a == "trace":
        if not host:
            return "[错误] trace 需要 host 参数"
        from .win_common import run
        rc, out = run(["tracert", "-d", "-h", "16", "-w", "800", host], timeout=180)
        return out or "[错误] 追踪没有输出"

    if a == "http":
        if not url:
            return "[错误] http 需要 url 参数"
        u = url if url.startswith("http") else "http://" + url
        script = (
            "try { $t = Measure-Command { $r = Invoke-WebRequest -Uri %s "
            "-UseBasicParsing -TimeoutSec 20 -ErrorAction Stop };"
            "  '状态码 : ' + $r.StatusCode;"
            "  '耗时   : ' + [math]::Round($t.TotalMilliseconds) + ' ms';"
            "  '长度   : ' + $r.RawContentLength + ' 字节';"
            "  '服务器 : ' + $r.Headers['Server'];"
            "  '--- 前 12 个响应头 ---';"
            "  $r.Headers.Keys | Select-Object -First 12 | ForEach-Object { "
            "'  ' + $_ + ': ' + $r.Headers[$_] } }"
            "catch { 'REQUEST FAILED: ' + $_.Exception.Message }" % q(u))
        return ps(script, timeout=90)[1]

    if a == "tcp":
        script = (
            "Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | "
            "Sort-Object LocalPort | ForEach-Object {"
            "  $p = Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue;"
            "  $_.LocalAddress + ':' + $_.LocalPort.ToString().PadRight(6) + '  ' + "
            "$(if ($p) { $p.ProcessName } else { '?' }) }")
        return ps(script, timeout=90)[1]

    return "[错误] 未知 action：%s（可用 scan/conn/trace/http/tcp）" % action

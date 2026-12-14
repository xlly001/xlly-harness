"""系统信息：磁盘 / 内存 / 网络 / 开机时长 / 电池。

[2026-10-02 新增] 桌面端的机器状态查询。手机端已有 storage_info 等，
但那些是 Android 专用实现；这里走各平台的原生命令，零第三方依赖。

  Windows  PowerShell / wmic / ipconfig / tasklist
  Linux    df / free / ip / /proc / /sys
"""
from __future__ import annotations

import os
import re
import subprocess
import time

from . import probe

TIMEOUT = 12


def _run(cmd, timeout=TIMEOUT):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, errors="replace")
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except FileNotFoundError:
        return 127, "命令不存在：%s" % cmd[0]
    except Exception as e:
        return 1, "%s: %s" % (type(e).__name__, e)


def _ps(script, timeout=TIMEOUT):
    ps = probe.has_powershell()
    if not ps:
        return 127, "没有 PowerShell"
    return _run([ps, "-NoProfile", "-NonInteractive", "-Command", script], timeout)


def _mb(v, unit="B"):
    try:
        n = float(str(v).strip())
    except Exception:
        return 0.0
    if unit == "KB":
        n /= 1024.0
    elif unit == "B":
        n /= 1048576.0
    return round(n, 1)


def _g(mb):
    return round(mb / 1024.0, 1)


# ── 磁盘 ─────────────────────────────────────────────────
def disk():
    """各挂载点的容量（总量/已用/可用，单位 GB）。"""
    oid = probe.osid()
    rows = []

    if oid == probe.WIN:
        code, out = _ps(
            "Get-PSDrive -PSProvider FileSystem | "
            "Where-Object {$_.Used -ne $null} | "
            "Select-Object Name,Used,Free | Format-Table -HideTableHeaders "
            "| Out-String -Width 120")
        if code != 0:
            return "[!!] 磁盘查询失败：%s" % out.strip()[:160]
        for ln in out.splitlines():
            f = ln.split()
            if len(f) >= 3 and f[0].isalpha():
                used = _mb(f[1]); free = _mb(f[2])
                rows.append((f[0] + ":", _g(used), _g(free)))
    else:
        code, out = _run(["df", "-k"])
        if code != 0:
            return "[!!] 磁盘查询失败：%s" % out.strip()[:160]
        for ln in out.splitlines()[1:]:
            f = ln.split()
            if len(f) < 6:
                continue
            mp = " ".join(f[5:])
            # 过滤伪文件系统与 Android 系统分区：它们对"我还有多少空间"
            # 这个问题没有意义，只会把真正关心的 / 和 /data 挤下去
            if mp.startswith(("/proc", "/sys", "/dev", "/run", "/snap", "/vendor",
                              "/product", "/apex", "/cache", "/mnt/media_rw",
                              "/storage/emulated/0/Android")):
                continue
            total = _mb(f[1], "KB") / 1024.0
            used = _mb(f[2], "KB") / 1024.0
            free = _mb(f[3], "KB") / 1024.0
            if total < 0.1:
                continue
            rows.append((mp[:34], round(used, 1), round(free, 1)))

    if not rows:
        return "(无数据)"
    lines = ["@@TABLE", "  %-36s %9s %9s %7s" % ("挂载点", "已用GB", "可用GB", "使用率")]
    for name, used, free in rows[:12]:
        tot = (used + free) or 1
        lines.append("  %-36s %9.1f %9.1f %6.0f%%"
                     % (name, used, free, used / tot * 100))
    return "\n".join(lines)


# ── 内存 ─────────────────────────────────────────────────
def memory():
    """内存总量/已用/可用（MB）。"""
    oid = probe.osid()
    if oid == probe.WIN:
        code, out = _ps(
            "$o=Get-CimInstance Win32_OperatingSystem;"
            "'{0} {1}' -f $o.TotalVisibleMemorySize,$o.FreePhysicalMemory")
        if code != 0:
            return "[!!] 内存查询失败：%s" % out.strip()[:160]
        f = out.split()
        if len(f) >= 2:
            total = _mb(f[0], "KB"); free = _mb(f[1], "KB")
            return _mem_line(total, free)
        return "[!!] 内存输出无法解析：%s" % out.strip()[:120]

    try:
        info = {}
        with open("/proc/meminfo") as fh:
            for ln in fh:
                k, _, v = ln.partition(":")
                info[k.strip()] = int(re.findall(r"\d+", v)[0]) if re.findall(r"\d+", v) else 0
        total = info.get("MemTotal", 0) / 1024.0
        free = info.get("MemAvailable", info.get("MemFree", 0)) / 1024.0
        return _mem_line(total, free)
    except Exception as e:
        return "[!!] 读 /proc/meminfo 失败：%s" % e


def _mem_line(total, free):
    used = max(0.0, total - free)
    pct = (used / total * 100) if total else 0
    return ("  内存  已用 %.1f GB / 共 %.1f GB  （%.0f%%）\n"
            "        可用 %.1f GB" % (_g(used), _g(total), pct, _g(free)))


# ── 网络 ─────────────────────────────────────────────────
def net():
    """本机网络接口与 IPv4 地址。"""
    oid = probe.osid()
    rows = []

    if oid == probe.WIN:
        code, out = _ps(
            "Get-NetIPAddress -AddressFamily IPv4 | "
            "Select-Object InterfaceAlias,IPAddress | "
            "Format-Table -HideTableHeaders | Out-String -Width 120")
        if code != 0:
            return "[!!] 网络查询失败：%s" % out.strip()[:160]
        for ln in out.splitlines():
            f = ln.split()
            if len(f) >= 2 and re.match(r"^\d+\.\d+\.\d+\.\d+$", f[-1]):
                rows.append((" ".join(f[:-1])[:22], f[-1]))
    else:
        # ip 优先，回落 ifconfig / hostname -I
        code, out = _run(["ip", "-4", "-o", "addr", "show"])
        if code == 0:
            for ln in out.splitlines():
                m = re.match(r"^\d+:\s+(\S+)\s+inet\s+(\d+\.\d+\.\d+\.\d+)", ln)
                if m:
                    rows.append((m.group(1)[:22], m.group(2)))
        else:
            code, out = _run(["hostname", "-I"])
            for ip in out.split():
                if re.match(r"^\d+\.\d+\.\d+\.\d+$", ip):
                    rows.append(("(hostname -I)", ip))

    if not rows:
        return "(无 IPv4 接口)"
    lines = ["  %-24s %s" % ("接口", "IPv4")]
    for name, ip in rows[:10]:
        lines.append("  %-24s %s" % (name, ip))
    return "\n".join(lines)


# ── 开机时长 ─────────────────────────────────────────────
def uptime():
    """开机时长，人话格式。"""
    oid = probe.osid()
    secs = 0
    if oid == probe.WIN:
        code, out = _ps(
            "$b=(Get-CimInstance Win32_OperatingSystem).LastBootUpTime;"
            "[int]((Get-Date)-$b).TotalSeconds")
        if code == 0:
            m = re.search(r"\d+", out)
            secs = int(m.group(0)) if m else 0
    else:
        # Termux 常禁读 /proc/uptime，依次尝试：/proc/uptime -> uptime 命令
        try:
            with open("/proc/uptime") as fh:
                secs = int(float(fh.read().split()[0]))
        except Exception:
            secs = 0
        if secs <= 0:
            code, out = _run(["uptime", "-p"])
            if code == 0 and out.strip():
                return "  已开机 " + out.strip().replace("up ", "", 1)
    if secs <= 0:
        return "[!!] 取不到开机时长"
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    parts = []
    if d:
        parts.append("%d 天" % d)
    if h or d:
        parts.append("%d 小时" % h)
    parts.append("%d 分" % m)
    return "  已开机 " + " ".join(parts)


# ── 电池（笔记本 / 平板）─────────────────────────────────
def battery():
    """电量与充电状态。台式机/无电池设备返回明确说明。"""
    oid = probe.osid()
    if oid == probe.WIN:
        code, out = _ps(
            "$b=Get-CimInstance Win32_Battery;"
            "if($b){'{0} {1}' -f $b.EstimatedChargeRemaining,"
            "$b.BatteryStatus}else{'NONE'}")
        if code != 0:
            return "[!!] 电池查询失败：%s" % out.strip()[:160]
        if "NONE" in out:
            return "(本机没有电池)"
        f = out.split()
        if len(f) >= 2 and f[0].isdigit():
            st = {"1": "放电中", "2": "已接电源"}.get(f[1], "状态码 %s" % f[1])
            return "  电量 %s%%  %s" % (f[0], st)
        return "[!!] 电池输出无法解析：%s" % out.strip()[:120]

    # Linux / Android：/sys/class/power_supply
    base = "/sys/class/power_supply"
    try:
        if not os.path.isdir(base):
            return "(本机没有电池接口)"
        names = sorted(os.listdir(base))
    except PermissionError:
        return "(无权限读 /sys/class/power_supply——Termux 常见，属正常)"
    except Exception as e:
        return "(电池接口不可读：%s)" % type(e).__name__
    for name in names:
        d = os.path.join(base, name)
        try:
            with open(os.path.join(d, "capacity")) as fh:
                cap = fh.read().strip()
            status = ""
            sp = os.path.join(d, "status")
            if os.path.exists(sp):
                with open(sp) as fh:
                    status = fh.read().strip()
            zh = {"Charging": "充电中", "Discharging": "放电中",
                  "Full": "已充满", "Not charging": "未充电"}.get(status, status)
            return "  %s  电量 %s%%  %s" % (name, cap, zh)
        except Exception:
            continue
    return "(没有可读的电池设备)"


def _safe(fn, *a, **kw):
    """调一个子系统函数，任何异常都变成一行说明。

    [2026-10-02] 初版让 PermissionError 冒到了 summary 外面——Termux 上
    读 /sys 权限不足是常态，不能让"看一眼机器状态"这种事直接崩。
    """
    try:
        return fn(*a, **kw)
    except Exception as e:
        return "[!!] %s 失败：%s: %s" % (getattr(fn, "__name__", "?"),
                                        type(e).__name__, e)


def summary():
    """一次给全：概况 + 磁盘 + 内存 + 网络 + 开机 + 电池。"""
    d = _safe(probe.info) or {}
    parts = [
        "系统      %s / %s" % (d.get("osid", "?"), d.get("platform", "?")),
        "架构      %s (%s) / %s 核" % (d.get("machine", "?"), d.get("arch", "?"),
                                     d.get("cpu_count", "?")),
        "Python    %s" % d.get("python", "?"),
        "",
        "── 磁盘 ──", _safe(disk),
        "",
        "── 内存 ──", _safe(memory),
        "",
        "── 网络 ──", _safe(net),
        "",
        "── 运行 ──", _safe(uptime),
        _safe(battery),
    ]
    return "\n".join(x for x in parts if x is not None)

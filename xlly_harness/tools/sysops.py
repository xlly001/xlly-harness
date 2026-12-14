"""跨平台系统操作工具（Windows / Linux / macOS / Android）。

[2026-10-02 新增 · 全平台特调]

问题：现有 android*.py / termux.py 是 Android 专属；到了桌面系统就没工具
可用（查进程、看端口、管服务都得靠 run_shell 手敲命令，还因平台差异常报错）。

本模块提供一组「按平台自动分支」的系统工具，调用方不用关心底层命令差异：
  sys_info     系统信息（OS/CPU/内存/磁盘/主机名）
  sys_procs    进程列表（按占用排序）
  sys_ports    监听端口
  sys_service  服务状态（systemctl / launchctl / sc）

全部走 utils/os_compat 判平台，命令失败返回可读原因，绝不抛栈。
"""
from __future__ import annotations

import os
import subprocess
import sys

from .registry import tool
from ..utils import os_compat as osc
from ..quiet import note as _qnote


def _run(cmd, timeout=10, shell=False):
    """跑命令，返回 (rc, stdout+stderr)。异常吞掉转可读文本。

    [2026-10-02 编码] 原来 text=True + encoding="utf-8" + errors="ignore"：
    Windows 上系统命令（ipconfig/netsh/sc）输出是 GBK，按 UTF-8 解会
    静默丢字，中文信息全没了。改成收原始字节再走 os_compat.decode_bytes
    智能解码（先 UTF-8 后 GBK），两个平台都对。
    """
    try:
        r = subprocess.run(cmd, capture_output=True,
                           timeout=timeout, shell=shell)
        return r.returncode, osc.decode_bytes((r.stdout or b"") + (r.stderr or b""))
    except FileNotFoundError:
        return 127, "[命令不存在]"
    except subprocess.TimeoutExpired:
        return 124, "[超时]"
    except Exception as e:
        return 1, "[异常] %s: %s" % (type(e).__name__, e)


def _has(cmd: str) -> bool:
    from shutil import which
    return which(cmd) is not None


def _mem_info() -> str:
    """内存占用，各平台不同来源。"""
    if osc.is_windows():
        rc, out = _run(["wmic", "OS", "get", "TotalVisibleMemorySize,"
                        "FreePhysicalMemory", "/Value"])
        if rc == 0 and out.strip():
            vals = {}
            for ln in out.splitlines():
                if "=" in ln:
                    k, v = ln.split("=", 1)
                    vals[k.strip()] = v.strip()
            try:
                tot = int(vals.get("TotalVisibleMemorySize", 0)) / 1024
                free = int(vals.get("FreePhysicalMemory", 0)) / 1024
                return "%.0f MB 总 / %.0f MB 可用" % (tot, free)
            except Exception as _e:
                _qnote(_e, "tools/sysops.py:66")
        return "(wmic 不可用)"
    if sys.platform == "darwin":
        rc, out = _run(["vm_stat"])
        if rc == 0:
            return out.strip().splitlines()[0] if out.strip() else "(无)"
        return "(vm_stat 不可用)"
    # Linux / Android
    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            d = {}
            for ln in f:
                if ":" in ln:
                    k, v = ln.split(":", 1)
                    d[k.strip()] = v.strip()
        tot = int(d.get("MemTotal", "0 kB").split()[0]) / 1024
        avail = int(d.get("MemAvailable", d.get("MemFree", "0 kB")).split()[0]) / 1024
        return "%.0f MB 总 / %.0f MB 可用" % (tot, avail)
    except Exception:
        return "(/proc/meminfo 不可读)"


@tool("sys_info",
      "查看系统信息：操作系统 / CPU 核数 / 内存 / 磁盘 / 主机名。"
      "跨平台（Windows / Linux / macOS / Android），比 device_info 通用。",
      {}, [])
def _sys_info():
    import shutil
    try:
        import platform
        lines = []
        lines.append("系统：%s %s (%s)" % (
            platform.system(), platform.release(), platform.machine()))
        lines.append("Python：%s" % sys.version.split()[0])
        lines.append("CPU 核数：%s" % (os.cpu_count() or "?"))
        lines.append("内存：%s" % _mem_info())
        try:
            total, used, free = shutil.disk_usage(os.path.expanduser("~"))
            g = 1024 ** 3
            lines.append("磁盘(家目录)：%.1fG 总 / %.1fG 可用（%.0f%% 占用）"
                         % (total / g, free / g, 100 * used / max(total, 1)))
        except Exception as _e:
            _qnote(_e, "tools/sysops.py:108")
        try:
            import socket
            lines.append("主机名：%s" % socket.gethostname())
        except Exception as _e:
            _qnote(_e, "tools/sysops.py:113")
        return "\n".join(lines)
    except Exception as e:
        return "[异常] %s" % e


@tool("sys_procs",
      "列出占用最高的进程（CPU/内存）。跨平台：Windows 用 tasklist，"
      "Linux/macOS 用 ps。limit 默认 15。",
      {"limit": {"type": "integer", "description": "最多几条，默认 15"}},
      [])
def _sys_procs(limit=15):
    try:
        limit = max(1, min(int(limit or 15), 60))
    except Exception:
        limit = 15
    if osc.is_windows():
        rc, out = _run(["tasklist", "/FO", "CSV", "/NH"], timeout=15)
        if rc != 0:
            return "[!!] tasklist 不可用：%s" % out[:100]
        rows = [ln for ln in out.splitlines() if ln.strip()][:limit]
        return "进程（前 %d 条，tasklist）:\n" % limit + "\n".join(rows)
    # Unix
    if sys.platform == "darwin":
        cmd = ["ps", "-axo", "pid,pcpu,pmem,comm"]
    else:
        cmd = ["ps", "-eo", "pid,pcpu,pmem,comm", "--sort=-pcpu"]
    rc, out = _run(cmd, timeout=15)
    if rc != 0:
        rc, out = _run(["ps", "-eo", "pid,pcpu,pmem,comm"], timeout=15)
    if rc != 0:
        return "[!!] ps 不可用：%s" % out[:100]
    lines = out.splitlines()
    head = lines[:1]
    body = lines[1:limit + 1]
    return "进程（前 %d 条）:\n" % limit + "\n".join(head + body)


@tool("sys_ports",
      "查看本机监听端口。跨平台：Windows netstat，Linux ss/netstat，"
      "macOS lsof。",
      {}, [])
def _sys_ports():
    if osc.is_windows():
        rc, out = _run(["netstat", "-ano"], timeout=15)
        if rc != 0:
            return "[!!] netstat 不可用"
        hits = [ln for ln in out.splitlines() if "LISTEN" in ln.upper()]
        return "监听端口（netstat）:\n" + "\n".join(hits[:40])
    if sys.platform == "darwin":
        rc, out = _run(["lsof", "-nP", "-iTCP", "-sTCP:LISTEN"], timeout=15)
        if rc == 0:
            return "监听端口（lsof）:\n" + "\n".join(out.splitlines()[:40])
        return "[!!] lsof 不可用"
    if _has("ss"):
        rc, out = _run(["ss", "-ltn"], timeout=15)
        if rc == 0 and out.strip() and "Permission denied" not in out:
            return "监听端口（ss）:\n" + "\n".join(out.splitlines()[:40])
    rc, out = _run(["netstat", "-ltn"], timeout=15)
    if rc == 0 and out.strip() and "Permission denied" not in out:
        return "监听端口（netstat）:\n" + "\n".join(out.splitlines()[:40])
    # [2026-10-02] Android/Termux 上 ss 常报 Permission denied；
    # /proc/net/tcp 不需要 root 也能读，作为退化路径。
    try:
        rows = []
        for fn in ("/proc/net/tcp", "/proc/net/tcp6"):
            if not os.path.exists(fn):
                continue
            with open(fn, encoding="utf-8") as f:
                for ln in list(f)[1:]:
                    p = ln.split()
                    if len(p) > 3 and p[3] == "0A":        # 0A = LISTEN
                        rows.append("%-12s %s" % (os.path.basename(fn), p[1]))
        if rows:
            return ("监听端口（/proc/net/tcp，无权限时的退化路径）:\n"
                    + "\n".join(rows[:40]))
    except Exception as _e:
        _qnote(_e, "tools/sysops.py:190")
    return "[!!] ss / netstat 都不可用，/proc 也读不到"


@tool("sys_service",
      "查看系统服务状态。Linux -> systemctl，macOS -> launchctl，"
      "Windows -> sc query。可传关键词过滤。",
      {"keyword": {"type": "string", "description": "过滤关键词，可空"}},
      [])
def _sys_service(keyword=""):
    kw = str(keyword or "").strip().lower()
    if osc.is_windows():
        rc, out = _run(["sc", "query", "type=", "service", "state=", "all"],
                       timeout=20)
        if rc != 0:
            return "[!!] sc 不可用：%s" % out[:100]
        blocks = out.split("SERVICE_NAME:")
        rows = ["SERVICE_NAME:" + b.strip().splitlines()[0]
                for b in blocks[1:] if b.strip()]
        if kw:
            rows = [r for r in rows if kw in r.lower()]
        return "服务（前 40）:\n" + "\n".join(rows[:40])
    if sys.platform == "darwin":
        rc, out = _run(["launchctl", "list"], timeout=15)
        if rc != 0:
            return "[!!] launchctl 不可用"
        lines = out.splitlines()
        if kw:
            lines = [l for l in lines if kw in l.lower()] or lines[:1]
        return "服务（launchctl）:\n" + "\n".join(lines[:40])
    if _has("systemctl"):
        rc, out = _run(["systemctl", "list-units", "--type=service",
                        "--no-pager", "--no-legend"], timeout=20)
        if rc == 0:
            lines = out.splitlines()
            if kw:
                lines = [l for l in lines if kw in l.lower()]
            return "服务（systemctl）:\n" + "\n".join(lines[:40])
    return "[..] 当前系统无 systemctl/launchctl/sc，服务管理不可用"

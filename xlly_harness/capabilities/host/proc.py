"""跨平台进程 / 端口查询与控制。

[2026-10-02 新增] 手机端已有 top_processes，但那是 Android 专用实现。
桌面端（Windows / Linux）走这里：

  Windows  tasklist / taskkill / netstat -ano
  Linux    ps / kill / ss 或 netstat

全部零第三方依赖。取不到就返回明确的错误文本，不抛异常给上层。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys

from . import probe
from ...quiet import note as _qnote

TIMEOUT = 10


def _run(cmd, timeout=TIMEOUT):
    """跑命令，返回 (returncode, stdout+stderr)。超时/异常不抛。"""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           timeout=timeout, errors="replace")
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except FileNotFoundError:
        return 127, "命令不存在：%s" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "超时（%ss）：%s" % (timeout, " ".join(cmd))
    except Exception as e:
        return 1, "%s: %s" % (type(e).__name__, e)


def _num(s, default=0.0):
    try:
        return float(str(s).strip())
    except Exception:
        return default


def list_procs(limit=20, sort_by="mem"):
    """进程列表。sort_by: mem / cpu / pid。Windows 无 CPU% 字段，会忽略该排序。"""
    oid = probe.osid()
    rows = []

    if oid == probe.WIN:
        # tasklist 的 CSV 列：Image Name,PID,Session Name,Session#,Mem Usage
        code, out = _run(["tasklist", "/FO", "CSV", "/NH"])
        if code != 0 and not out.strip():
            return "[!!] 进程列表失败：%s" % out.strip()[:200]
        for ln in out.splitlines():
            parts = [p.strip('"') for p in ln.split('","')]
            if len(parts) < 5:
                continue
            mem = _num(re.sub(r"[^\d]", "", parts[4])) / 1024.0   # KB -> MB
            rows.append({"pid": parts[1], "name": parts[0],
                         "cpu": 0.0, "mem_mb": round(mem, 1)})
        rows.sort(key=lambda r: (r["mem_mb"] if sort_by == "mem" else _num(r["pid"])),
                  reverse=(sort_by != "pid"))

    elif oid in (probe.LINUX, probe.MACOS, probe.ANDROID):
        code, out = _run(["ps", "-eo", "pid,pcpu,pmem,rss,comm"])
        if code != 0:
            return "[!!] 进程列表失败：%s" % out.strip()[:200]
        for ln in out.splitlines()[1:]:
            f = ln.split(None, 4)
            if len(f) < 5:
                continue
            rows.append({"pid": f[0], "cpu": _num(f[1]), "mem_pct": _num(f[2]),
                         "mem_mb": round(_num(f[3]) / 1024.0, 1), "name": f[4].strip()})
        key = {"mem": "mem_mb", "cpu": "cpu", "pid": "pid"}.get(sort_by, "mem_mb")
        rows.sort(key=lambda r: _num(r.get(key)), reverse=(sort_by != "pid"))
    else:
        return "[!!] 当前平台 %s 未实现进程列表" % oid

    if not rows:
        return "(无数据)"
    head = "  %-7s %-22s %7s %8s" % ("PID", "名称", "CPU%", "内存MB")
    body = [
        "  %-7s %-22s %7s %8s"
        % (r["pid"], r["name"][:22], r.get("cpu", 0), r.get("mem_mb", 0))
        for r in rows[:max(1, int(limit))]
    ]
    return "@@TABLE\n%s\n%s" % (head, "\n".join(body))


def ports(limit=25):
    """监听中的端口。Windows: netstat -ano；Linux: ss -lntp 或 netstat -lntp。"""
    oid = probe.osid()
    rows = []

    if oid == probe.WIN:
        code, out = _run(["netstat", "-ano"])
        if code != 0:
            return "[!!] 端口查询失败：%s" % out.strip()[:200]
        for ln in out.splitlines():
            f = ln.split()
            if len(f) >= 4 and f[0].upper() == "TCP" and f[3].upper() == "LISTENING":
                rows.append((f[1], f[4] if len(f) > 4 else "-"))
    else:
        cmd = (["ss", "-lntp"] if probe.has_netstat() and _which_is("ss")
               else ["netstat", "-lntp"])
        code, out = _run(cmd)
        if code != 0:
            code, out = _run(["netstat", "-lntp"])
        if code != 0:
            return "[!!] 端口查询失败：%s" % out.strip()[:200]
        for ln in out.splitlines():
            m = re.match(r"^\s*(tcp\d?|udp\d?)\s+\S+\s+\S+\s+(\S+)\s*(.*)$", ln)
            if m and ("LISTEN" in ln.upper() or m.group(1).startswith("udp")):
                rows.append((m.group(2), m.group(3)[:30] or "-"))

    if not rows:
        return "(无监听端口)"
    lines = ["  %-28s %s" % ("本地地址", "进程/说明")]
    seen = set()
    for addr, who in rows:
        if addr in seen:
            continue
        seen.add(addr)
        lines.append("  %-28s %s" % (addr[:28], who))
        if len(lines) > int(limit):
            break
    return "@@TABLE\n" + "\n".join(lines)


def _win_proc_name(pid):
    """Windows 进程名兜底：QueryFullProcessImageNameW（tasklist 看不到时用）。

    [2026-11-07] 实测：在受限进程环境（沙箱 / 受限令牌）里，`tasklist` 与
    Toolhelp 快照只能看到本进程树内的进程（PID 37100 明明在监听 8080，
    tasklist 却答「没有匹配任务」），但 `OpenProcess(QUERY_LIMITED_INFORMATION)`
    仍然拿得到名字。切换模型 `--restart` 的安全核对就靠它判断"是不是 janas"。
    """
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, int(pid))     # QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = ctypes.c_ulong(1024)
            if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value).strip().lower()
        finally:
            k.CloseHandle(h)
    except Exception as _e:                                  # noqa: BLE001
        _qnote(_e, "capabilities/host/proc.py:win proc name")
    return ""


def _win_terminate(pid):
    """Windows 强杀兜底：TerminateProcess（taskkill 看不到进程时用）。"""
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x0001, False, int(pid))     # PROCESS_TERMINATE
        if not h:
            return False
        try:
            return bool(k.TerminateProcess(h, 0))
        finally:
            k.CloseHandle(h)
    except Exception as _e:                                  # noqa: BLE001
        _qnote(_e, "capabilities/host/proc.py:win terminate")
        return False


def port_owner_pid(port):
    """监听 port 的进程 PID；没有监听 / 取不到返回 0。

    [2026-11-07 新增 · 切换模型用] `xlly model switch` 切到另一个本地 .jns 后，
    janas-server 不会热换模型 —— 必须结束旧进程再按新配置拉起。要结束就得先
    知道「谁占着这个端口」，而这件事四平台命令各不相同（Windows netstat -ano /
    Linux ss / macOS lsof），所以收进这里，业务层只认这个函数。

    只读：不发信号、不结束任何进程（结束走下面的 `kill`）。
    """
    try:
        p = int(port)
    except Exception:                                        # noqa: BLE001
        return 0
    if p <= 0 or p > 65535:
        return 0
    oid = probe.osid()

    if oid == probe.WIN:
        code, out = _run(["netstat", "-ano"])
        if code != 0:
            return 0
        for ln in out.splitlines():
            f = ln.split()
            # TCP  127.0.0.1:8080  0.0.0.0:0  LISTENING  1234
            if len(f) >= 5 and f[0].upper() == "TCP" \
                    and f[3].upper() == "LISTENING" and f[1].rsplit(":", 1)[-1] == str(p):
                return int(f[4]) if f[4].isdigit() else 0
        return 0

    # POSIX：ss 最准（能直接给 pid），退 lsof，再退 netstat。
    code, out = _run(["ss", "-lntp"])
    if code == 0 and out.strip():
        for ln in out.splitlines():
            f = ln.split()
            if len(f) < 4 or not f[0].lower().startswith("tcp"):
                continue
            if f[3].rsplit(":", 1)[-1] != str(p):
                continue
            m = re.search(r"pid=(\d+)", ln)
            if m:
                return int(m.group(1))
    code, out = _run(["lsof", "-t", "-i", "tcp:%d" % p, "-sTCP:LISTEN"])
    if code == 0:
        for ln in out.splitlines():
            if ln.strip().isdigit():
                return int(ln.strip())
    code, out = _run(["netstat", "-lntp"])
    if code == 0:
        for ln in out.splitlines():
            f = ln.split()
            if len(f) < 4 or not f[0].lower().startswith("tcp"):
                continue
            if f[3].rsplit(":", 1)[-1] != str(p):
                continue
            m = re.search(r"(\d+)/", ln)
            if m:
                return int(m.group(1))
    return 0


def proc_name(pid):
    """PID 的进程名（小写、不含路径）；取不到返回空串。

    安全用途：`xlly model switch --restart` 结束端口占用者前先核对它确实是
    janas 引擎，避免把恰好占着 8080 的别的程序当成本地模型服务杀掉。
    """
    try:
        p = int(pid)
    except Exception:                                        # noqa: BLE001
        return ""
    if p <= 0:
        return ""
    if probe.osid() == probe.WIN:
        code, out = _run(["tasklist", "/FI", "PID eq %d" % p, "/FO", "CSV", "/NH"])
        if code == 0:
            for ln in out.splitlines():
                ln = ln.strip()
                if not ln.startswith('"'):
                    continue
                name = ln.split('"')[1]
                return os.path.basename(name).strip().lower()
        return _win_proc_name(p)          # 受限环境兜底（见 _win_proc_name）
    code, out = _run(["ps", "-p", str(p), "-o", "comm="])
    if code != 0:
        return ""
    return out.strip().splitlines()[0].strip().lower() if out.strip() else ""


def _which_is(name):
    return bool(probe._which(name))


def kill(pid, force=False):
    """结束进程。pid 支持逗号分隔多个。"""
    pids = [p.strip() for p in str(pid).replace("，", ",").split(",") if p.strip()]
    if not pids:
        return "[!!] 没给 pid"
    # 安全护栏：拒绝对本进程树动手，避免把自己杀了
    me = str(os.getpid())
    if me in pids or str(os.getppid()) in pids:
        return "[!!] 拒绝对当前 xlly 进程（%s）动手" % me

    oid = probe.osid()
    out = []
    for p in pids:
        if not p.isdigit():
            out.append("[!!] 非法 pid: %s" % p)
            continue
        if oid == probe.WIN:
            code, r = _run(["taskkill", "/PID", p, "/T"] + (["/F"] if force else []))
            # [2026-11-07] 受限环境里 taskkill 会答「process not found」（它和
            # tasklist 一样看不到本进程树外的进程）；强杀时用 TerminateProcess 兜底。
            if code != 0 and force and _win_terminate(int(p)):
                code, r = 0, ""
        else:
            code, r = _run(["kill", "-9" if force else "-TERM", p])
        out.append("[ok] %s %s" % (p, "已结束" if code == 0 else "失败: " + r.strip()[:80]))
    return "\n".join(out)


def mem_total():
    """总内存（MB）。取不到返回 None。"""
    oid = probe.osid()
    if oid == probe.WIN:
        code, out = _run(["wmic", "OS", "get", "TotalVisibleMemorySize"])
        m = re.search(r"(\d+)", out.split("\n")[-2] if "\n" in out else out)
        if m:
            return round(int(m.group(1)) / 1024.0)
        return None
    try:
        with open("/proc/meminfo", "r") as f:
            for ln in f:
                if ln.startswith("MemTotal"):
                    return round(int(re.findall(r"\d+", ln)[0]) / 1024.0)
    except Exception as _e:
        _qnote(_e, "capabilities/host/proc.py:172")
    return None

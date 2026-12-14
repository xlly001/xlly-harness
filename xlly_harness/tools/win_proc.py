"""Windows 进程工具：列表 / 详情 / 结束 / 进程树 / 端口归属。

[2026-10-02 新增 · 第二批] 上一批的 sysops.sys_procs 只能"看"，
本模块补齐"动手"的那一半：结束进程、查进程树、查端口被谁占用。

安全口径（重要）：
    结束进程是不可逆操作，所以 win_proc(action="kill") 做了三道拦：
    1. 必须显式传 name 或 pid；
    2. 命中多个同名进程时默认拒绝，要求加 all=true 才批量结束；
    3. 系统关键进程名单（winlogon / csrss / services 等）直接拒绝，
       防止一条指令把机器弄到蓝屏。
"""
from __future__ import annotations

import csv
import os
import re
import subprocess
import sys

from .registry import tool

IS_WIN = os.name == "nt"

# 结束这些等于把机器弄崩，直接堵死
_PROTECTED = {
    "system", "system idle process", "registry", "memory compression",
    "smss", "csrss", "wininit", "winlogon", "services", "lsass",
    "svchost", "dwm", "fontdrvhost", "sihost", "ctfmon",
    "explorer",  # 结束它会让桌面消失，允许但要求二次确认太麻烦，先拦
}


def _decode(b):
    for enc in ("utf-8", "gbk"):
        try:
            s = b.decode(enc)
            if "\ufffd" not in s:
                return s
        except Exception:
            continue
    return b.decode("utf-8", "ignore")


def _run(cmd, timeout=25):
    if not IS_WIN:
        return 1, "[错误] 这是 Windows 专用工具，当前系统是 %s" % sys.platform
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout, shell=False)
        return r.returncode, _decode((r.stdout or b"") + (r.stderr or b"")).strip()
    except FileNotFoundError:
        return 127, "[错误] 命令不存在：%s" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "[超时] 超时（%ss）" % timeout
    except Exception as e:
        return 1, "[错误] %s: %s" % (type(e).__name__, e)


def _parse_kb(mem):
    """把 tasklist 的内存列（"12,345 K" / "N/A"）解析成 KB。"""
    s = str(mem or "").replace(",", "").replace('"', "").strip()
    m = re.search(r"(\d+)\s*[Kk]\b", s)
    if m:
        return int(m.group(1))
    try:
        return int(s)
    except (TypeError, ValueError):
        return 0


def _denied(text):
    low = (text or "").lower()
    if "denied" in low or "拒绝访问" in (text or "") or "access is denied" in low:
        return text + "\n[提示] 拒绝访问：结束系统进程需要管理员权限。"
    return text


@tool("win_proc",
      "Windows 进程操作：list 按内存占用列进程，detail 看某进程详情，"
      "tree 看进程树，kill 结束进程（name 或 pid），port 查端口被哪个进程占用。"
      "kill 命中多个同名进程时需要 all=true 才批量执行。",
      {"action": {"type": "string"}, "name": {"type": "string"},
       "pid": {"type": "integer"}, "all": {"type": "boolean"},
       "port": {"type": "integer"}})
def win_proc(action="list", name="", pid=0, all=False, port=0):
    a = (action or "list").strip().lower()

    if a == "list":
        # [2026-10-19 修复] 旧实现按空格切 table 输出、取 parts[-1] 当内存：
        #   ① 镜像名可能带空格（System Idle Process），列会错位；
        #   ② 内存列是 "12,345 K" 两个 token，parts[-1] 永远是 "K" → 解析成 0。
        # 所以用户看到 40 个进程全是 0 MB。改用 CSV 输出 + 正则解析。
        rc, out = _run(["tasklist", "/fo", "csv", "/nh"])
        rows = []
        if rc == 0 and out:
            try:
                reader = csv.reader(out.splitlines())
                for rec in reader:
                    if len(rec) < 5:
                        continue
                    kb = _parse_kb(rec[-1])
                    rows.append((kb, rec[0], rec[1]))
            except Exception:
                rows = []
        if not rows:
            # 兜底：CSV 被本地化/截断时退回 table 输出，按行尾内存数字取
            rc, out = _run(["tasklist", "/fo", "table", "/nh"])
            if rc != 0:
                return out
            for line in out.splitlines():
                m = re.search(r"^(.*?)\s+(\d+)\s+\S+\s+\d+\s+([\d,]+)\s*[Kk]\s*$",
                              line)
                if not m:
                    continue
                rows.append((_parse_kb(m.group(3)), m.group(1).strip(),
                             m.group(2)))
        rows.sort(reverse=True)
        head = "\n".join("%-32s PID=%-8s 内存=%d MB" % (n, p, kb // 1024)
                         for kb, n, p in rows[:40])
        return "共 %d 个进程，按内存倒序前 40：\n%s" % (len(rows), head)

    if a in ("detail", "tree"):
        if a == "detail":
            if pid:
                script = ("Get-Process -Id %d | Select-Object Id, ProcessName, "
                          "Path, Company, @{n='MemMB';e={[math]::Round($_.WS/1MB,1)}}, "
                          "StartTime, CPU | Format-List | Out-String" % int(pid))
            elif name:
                script = ("Get-Process -Name %s -ErrorAction SilentlyContinue | "
                          "Select-Object Id, ProcessName, Path, "
                          "@{n='MemMB';e={[math]::Round($_.WS/1MB,1)}}, StartTime | "
                          "Format-Table -AutoSize | Out-String" % name.replace(".exe", ""))
            else:
                return "[错误] detail 需要 name 或 pid"
        else:
            if not (pid or name):
                return "[错误] tree 需要 pid 或 name"
            sel = "Id = %d" % int(pid) if pid else ("Name -like '*%s*'" % name.replace(".exe", ""))
            script = (
                "$root = Get-CimInstance Win32_Process -Filter \"%s\" | "
                "Select-Object -First 1;"
                "if (-not $root) { 'not found' } else {"
                "function Show($p, $d) { ('  ' * $d) + $p.ProcessId + '  ' + $p.Name;"
                "  Get-CimInstance Win32_Process -Filter \"ParentProcessId=$($p.ProcessId)\" |"
                "    ForEach-Object { Show $_ ($d + 1) } }"
                "Show $root 0 }" % sel.replace("Id = ", "ProcessId = "))
        return _ps(script)

    if a == "port":
        if not port:
            return "[错误] port 需要 port 参数"
        rc, out = _run(["netstat", "-ano"])
        pids = set()
        for line in out.splitlines():
            if (":%d " % int(port)) in line or line.strip().endswith(":%d" % int(port)):
                tail = line.split()
                if tail and tail[-1].isdigit():
                    pids.add(tail[-1])
        if not pids:
            return "[ok] 端口 %d 没有被占用" % port
        rows = []
        for p in sorted(pids):
            rc2, o2 = _run(["tasklist", "/fi", "PID eq %s" % p, "/fo", "table", "/nh"])
            rows.append("PID %s -> %s" % (p, o2.splitlines()[0].strip() if o2 else "?"))
        return "端口 %d 被占用：\n%s" % (port, "\n".join(rows))

    if a == "kill":
        if not (pid or name):
            return "[错误] kill 需要 name 或 pid"
        if pid:
            pre = _run(["tasklist", "/fi", "PID eq %d" % int(pid), "/fo", "csv", "/nh"])[1]
            low = pre.lower()
            for bad in _PROTECTED:
                if bad + ".exe" in low:
                    return "[错误] 拒绝结束系统关键进程：%s（误杀会导致系统不稳定）" % pre.strip()
            rc, out = _run(["taskkill", "/PID", str(int(pid)), "/F"])
            return ("[ok] 已结束 PID %d" % int(pid)) if rc == 0 else _denied(out)
        target = name.replace(".exe", "")
        if target.lower() in _PROTECTED:
            return "[错误] 拒绝结束系统关键进程：%s" % name
        rc, out = _run(["tasklist", "/fi", "IMAGENAME eq %s.exe" % target, "/fo", "csv", "/nh"])
        hits = [l for l in out.splitlines() if l.strip().startswith('"')]
        if not hits:
            return "[ok] 没有找到进程 %s.exe" % target
        if len(hits) > 1 and not all:
            return ("[错误] %s.exe 有 %d 个实例，为避免误杀已中止。"
                    "确认要全部结束时加 all=true。\n实例：%s"
                    % (target, len(hits), "\n".join(h.strip()[:120] for h in hits[:8])))
        rc, out = _run(["taskkill", "/IM", "%s.exe" % target, "/F"])
        return ("[ok] 已结束 %s.exe（%d 个实例）" % (target, len(hits))) if rc == 0 else _denied(out)

    return "[错误] 未知 action：%s（可用 list/detail/tree/kill/port）" % action


def _ps(script, timeout=60):
    """跑一段 PowerShell，强制 UTF-8 输出。"""
    import base64
    if not IS_WIN:
        return "[错误] 这是 Windows 专用工具，当前系统是 %s" % sys.platform
    pre = "$OutputEncoding=[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
    try:
        enc = base64.b64encode((pre + script).encode("utf-16-le")).decode("ascii")
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
            capture_output=True, timeout=timeout, shell=False)
        out = _decode(r.stdout or b"").strip()
        err = _decode(r.stderr or b"").strip()
        return out if out else (err or "[ok] 无输出")
    except subprocess.TimeoutExpired:
        return "[超时] PowerShell 超时（%ss）" % timeout
    except FileNotFoundError:
        return "[错误] 找不到 powershell.exe"
    except Exception as e:
        return "[错误] %s: %s" % (type(e).__name__, e)

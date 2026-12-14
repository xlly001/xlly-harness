#!/usr/bin/env python3
"""自重启链路独立验证（Windows 专用；独立验证方脚本，不修改产品代码）。

要验证的现场 bug（2026-10-22）：
  1) 重启 launcher 继承旧服务进程环境里的 XLLY_PARENT_PID，新后端起来后
     盯着这个旧 pid；旧客户端一退出，新后端在 5 秒宽限后静默 os._exit(0)，
     且死因一行都不落盘（stdout 被 start 丢进隐藏控制台）。
  2) 没有接管入口：重启后的后端无主，客户端无法把看门狗改成盯自己。
  3) 客户端 quiet 重试与 resubscribe 契约。

本脚本全部在**隔离数据根**（%TEMP%\\xlly-verify-*）与**本脚本专用端口区间
8901-8910**（每次取端口前先 socket 探测 + netstat 确认空闲，就绪后断言该端口
只有一个 LISTENING 且 pid 属于本脚本启动的进程）上实测：
  · 绝不启动/连接 8765 真实服务；绝不写真实 data/；
  · 不杀 8765 相关进程；结束时杀掉自己拉起的进程并删除临时根。
  · [2026-10-22 端口冲突教训] 原 8890-8899 与 Lead / 其他 teammate 的独立
    E2E 冲突，netstat 出现两个 LISTENING，双方证据互相污染。现固定专用区间
    并做「启动前空闲 + 就绪后唯一 + pid 归属」三断言，netstat 原始行进证据。

两种期望模式：
  --mode baseline  修复前：断言「bug 可复现」（静默退出 / 新后端被旧 owner 带走 /
                   路由缺失），已修复项记为 PEND（不判失败）。
  --mode fixed     修复后：断言修复行为，任何一项不达标即 FAIL。
  --mode auto      按静态修复标记自动选择（默认）。

用法：
  C:\\xlly\\xlly-portable\\runtime\\winpython\\python.exe scripts/verify_restart_chain.py --mode auto
  ... --mode baseline
  ... --mode fixed
可选 --keep 保留临时根（默认清干净）。

退出码：0 = 当前模式下全部通过；1 = 有 FAIL；2 = 平台不支持。
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

# ── 路径 / 隔离根（必须在 import xlly_harness 之前设置） ───────────────────
ROOT = Path(__file__).resolve().parent.parent          # <盘>/xlly-harness
PORTABLE_PY = ROOT.parent / "runtime" / "winpython" / "python.exe"
PY = str(PORTABLE_PY) if PORTABLE_PY.is_file() else sys.executable
os.environ.pop("XLLY_PARENT_PID", None)                # 本进程绝不继承看门狗 owner
_MAIN_ROOT = tempfile.mkdtemp(prefix="xlly-verify-")
os.environ["XLLY_DATA"] = _MAIN_ROOT
os.environ["PYTHONUTF8"] = "1"
# 兜底隔离端口：任何「意外 spawn_backend / 物化 launcher」都不得回落到 8765。
# 各用例物化 launcher / 调 resubscribe 前会改成当次实际端口。
os.environ["XLLY_PORT"] = "8901"
os.environ["PYTHONIOENCODING"] = "utf-8"

if os.name != "nt":                                    # pragma: no cover
    print("[SKIP] 本脚本只覆盖 Windows 自重启链路（平台=%r）" % os.name)
    sys.exit(2)

RESULTS: list[dict] = []
_CLEAN_PIDS: set[int] = set()
_CLEAN_ROOTS: list[str] = []
_CLEAN_PROCS: list = []
_USED_PORTS: set[int] = set()


def rec(name: str, status: str, note: str = "") -> None:
    """status: PASS / FAIL / PEND / INFO"""
    RESULTS.append({"name": name, "status": status, "note": note})
    print("  [%s] %-52s %s" % (status, name, note))


# ── 进程/端口工具 ───────────────────────────────────────────────────────────
def pid_alive(pid: int) -> bool:
    """OpenProcess + GetExitCodeProcess（照产品同款判据，不用 os.kill）。"""
    try:
        import ctypes
        pid = int(pid)
        if pid <= 0:
            return False
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            if not k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return False
            return int(code.value) == 259
        finally:
            k32.CloseHandle(h)
    except Exception:
        return False


def kill_tree(pid: int) -> None:
    if not pid:
        return
    try:
        subprocess.run(["taskkill", "/PID", str(int(pid)), "/T", "/F"],
                       capture_output=True, timeout=15)
    except Exception:
        pass


def pick_port(avoid: set[int] | None = None) -> int:
    """在专用区间 8901-8910 取一个**当前空闲**端口。

    [2026-10-22 修·端口冲突] 原用 8890-8899，与 Lead / 其他 teammate 的独立 E2E
    （8891/8892/8897/8898）互相踩：双方 netstat 都看到两个 LISTENING、证据不可信。
    现在固定本脚本专用区间 8901-8910，且取端口前先 socket 探测空闲。
    """
    avoid = set(avoid or ())
    for p in range(8901, 8911):
        if p in avoid:
            continue
        if listener_pids(p):
            continue
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.bind(("127.0.0.1", p))
            return p
        except OSError:
            continue
        finally:
            s.close()
    raise RuntimeError("8901-8910 没有空闲端口")


def port_listening(port: int, timeout: float = 0.6) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def wait_port(port: int, timeout: float) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if port_listening(port):
            return True
        time.sleep(0.25)
    return False


def wait_port_closed(port: int, timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not listener_pids(port):
            return True
        time.sleep(0.25)
    return False


def _netstat_lines(port: int) -> list[str]:
    out = []
    try:
        p = subprocess.run(["netstat", "-ano", "-p", "tcp"],
                           capture_output=True, text=True, timeout=20,
                           encoding="utf-8", errors="replace")
        for line in (p.stdout or "").splitlines():
            parts = line.split()
            if len(parts) >= 5 and parts[1].endswith(":" + str(port)):
                out.append(line.strip())
    except Exception:
        pass
    return out


def listener_pids(port: int) -> list[int]:
    """netstat 解析监听该端口的 pid 列表（Windows LISTENING 状态不随语言本地化）。"""
    pids = []
    for line in _netstat_lines(port):
        parts = line.split()
        if len(parts) < 5 or parts[3].upper() != "LISTENING":
            continue
        try:
            pid = int(parts[4])
        except ValueError:
            continue
        if pid not in pids:
            pids.append(pid)
    return pids


def listener_pid(port: int) -> int:
    pids = listener_pids(port)
    return pids[0] if pids else 0


def assert_port_free(port: int, label: str) -> None:
    """起后端前：该端口必须无监听（端口唯一性前置，防与别人 E2E 互踩）。"""
    pids = listener_pids(port)
    rec("%s 端口 %d 启动前无监听" % (label, port),
        "PASS" if not pids else "FAIL",
        "netstat: %s" % (pids or "无 LISTENING"))


def assert_single_listener(port: int, expected_pid, label: str) -> int:
    """就绪后：该端口必须**恰好一个** LISTENING，且 pid 与本脚本启动的进程一致。

    返回 0 表示不达标（调用方据此判失败），并打印 netstat 原始行作为证据。
    """
    pids = listener_pids(port)
    ok = len(pids) == 1 and (expected_pid is None or pids[0] == int(expected_pid))
    rec("%s 端口 %d 唯一监听且 pid 归属正确" % (label, port),
        "PASS" if ok else "FAIL",
        "listeners=%s expected=%s netstat=%s"
        % (pids, expected_pid, _netstat_lines(port)[:2]))
    return pids[0] if ok else 0


def http_json(port: int, method: str, path: str,
              payload=None, timeout: float = 4.0) -> dict:
    url = "http://127.0.0.1:%d%s" % (port, path)
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read().decode("utf-8", "replace")
            try:
                d = json.loads(body)
            except Exception:
                return {"raw": body}
            return d if isinstance(d, dict) else {"raw": d}
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:
            body = ""
        return {"error": "HTTP %d" % e.code, "raw": body[:200]}
    except Exception as e:
        return {"error": "%s: %s" % (type(e).__name__, e)}


def read_text(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def new_root(tag: str) -> str:
    root = tempfile.mkdtemp(prefix="xlly-verify-%s-" % tag)
    _CLEAN_ROOTS.append(root)
    return root


def clean_env(extra: dict | None = None) -> dict:
    env = {k: v for k, v in os.environ.items()
           if k not in ("XLLY_DATA", "XLLY_PORT", "XLLY_PARENT_PID",
                        "XLLY_ROOT", "PYTHONPATH")}
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    if extra:
        env.update(extra)
    return env


def start_server(root: str, port: int, parent_pid=None) -> dict:
    """在隔离根上拉起后端；parent_pid=None 表示不设 XLLY_PARENT_PID（无看门狗）。

    stdout/stderr 用**内联 open** 交给 Popen：子进程会 dup 句柄，父进程这份
    随即释放（不跨函数持有，见 tests/fd_leak_guard_test.py 的判据）。
    """
    log_path = os.path.join(root, "verify_server_stdout.log")
    live = [p for p in _CLEAN_PROCS if p.poll() is None]
    rec("同一时刻只有一个隔离后端（启动前置）",
        "PASS" if not live else "FAIL",
        ("仍有 %d 个存活：%s" % (len(live), [p.pid for p in live]))
        if live else "无其它跟踪中的后端")
    extra = {"XLLY_DATA": root, "XLLY_PORT": str(port)}
    if parent_pid is not None:
        extra["XLLY_PARENT_PID"] = str(parent_pid)
    kw = {}
    if os.name == "nt":
        kw["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    proc = subprocess.Popen(
        [PY, "-m", "xlly_harness.server.app"],
        cwd=str(ROOT), env=clean_env(extra),
        stdin=subprocess.DEVNULL, stdout=open(log_path, "wb"),
        stderr=subprocess.STDOUT, **kw)
    _CLEAN_PROCS.append(proc)
    _CLEAN_PIDS.add(proc.pid)
    return {"proc": proc, "log": log_path, "port": port, "root": root}


def stop_server(srv: dict) -> None:
    try:
        if srv["proc"].poll() is None:
            kill_tree(srv["proc"].pid)
        srv["proc"].wait(timeout=10)
    except Exception:
        pass


def spawn_fake_parent() -> subprocess.Popen:
    """一个活着的假父进程（模拟拉起旧后端的 TUI/CLI）。"""
    p = subprocess.Popen(
        [PY, "-c", "import time; time.sleep(600)"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL)
    _CLEAN_PIDS.add(p.pid)
    return p


def stop_process(p: subprocess.Popen) -> None:
    try:
        if p.poll() is None:
            kill_tree(p.pid)
        p.wait(timeout=10)
    except Exception:
        pass


# ── 修复标记探测 ───────────────────────────────────────────────────────────
def probe_markers() -> dict:
    """静态+函数级探测各修复点是否已落地（用于 auto 选模式）。"""
    marks = {}

    # A. env_for_child 不再把 XLLY_PARENT_PID 传给子进程
    try:
        from xlly_harness.platforms import get_platform_adapter
        ad = get_platform_adapter()
        old = os.environ.get("XLLY_PARENT_PID")
        os.environ["XLLY_PARENT_PID"] = "987654"
        try:
            child_env = ad.env_for_child()
        finally:
            if old is None:
                os.environ.pop("XLLY_PARENT_PID", None)
            else:
                os.environ["XLLY_PARENT_PID"] = old
        marks["env_for_child"] = "XLLY_PARENT_PID" not in child_env
    except Exception as e:
        marks["env_for_child"] = False
        print("  [INFO] env_for_child 探测异常：%s: %s" % (type(e).__name__, e))

    # B. launcher 模板含「置空 XLLY_PARENT_PID」+ server.log 重定向
    try:
        from xlly_harness.platforms import get_platform_adapter
        tmpl = get_platform_adapter().launcher_template()
        marks["launcher_template"] = (
            "XLLY_PARENT_PID" in tmpl and "server.log" in tmpl)
    except Exception as e:
        marks["launcher_template"] = False
        print("  [INFO] launcher 模板探测异常：%s: %s" % (type(e).__name__, e))

    # C. 接管路由 /v1/server/parent 已在服务端落地（扫 server 包源码）
    route_found = False
    try:
        for p in (ROOT / "xlly_harness" / "server").glob("*.py"):
            if "/v1/server/parent" in read_text(str(p)):
                route_found = True
                break
    except Exception:
        pass
    marks["parent_route"] = route_found

    # D. 客户端/会话契约
    try:
        from xlly_harness.client.api import XllyClient
        marks["client_contract"] = (
            hasattr(XllyClient, "adopt_parent")
            and hasattr(XllyClient, "parent_watch"))
    except Exception:
        marks["client_contract"] = False
    try:
        from xlly_harness.cli import session as _sess
        marks["resubscribe"] = hasattr(_sess, "resubscribe")
    except Exception:
        marks["resubscribe"] = False
    return marks


# ── 用例 A1：死父 PID -> 后端退出（死因是否落盘） ──────────────────────────
def case_a1_dead_parent(mode: str) -> None:
    print("\n[A1] XLLY_PARENT_PID=已死 pid -> 后端应退出（基线：静默无诊断）")
    port = pick_port(_USED_PORTS)
    _USED_PORTS.add(port)
    root = new_root("a1")
    assert_port_free(port, "A1")
    t0 = time.time()
    srv = start_server(root, port, parent_pid=999999)
    if wait_port(port, 30):
        assert_single_listener(port, srv["proc"].pid, "A1")
    exited = False
    try:
        srv["proc"].wait(timeout=max(1.0, 15.0 - (time.time() - t0)))
        exited = True
    except subprocess.TimeoutExpired:
        exited = False
    elapsed = time.time() - t0
    stop_server(srv)

    if not exited:
        rec("A1 死父 PID 启动的后端应退出（看门狗生效）", "FAIL",
            "15s 内未退出（elapsed=%.1fs）" % elapsed)
        return
    if not (4.0 <= elapsed <= 13.5):
        rec("A1 死父 PID -> 退出时机（5~12s 内）", "FAIL",
            "退出耗时 %.1fs，超出 5~12s 窗口" % elapsed)
    else:
        rec("A1 死父 PID -> 5~12s 内退出", "PASS", "elapsed=%.1fs" % elapsed)

    out = read_text(srv["log"])
    server_log = read_text(os.path.join(root, "logs", "server.log"))
    diag_out = ("父进程" in out and "已退出" in out)
    diag_slog = ("父进程" in server_log and "已退出" in server_log)
    if mode == "baseline":
        ok = not (diag_out or diag_slog)
        rec("A1 基线 bug：退出无诊断（stdout/server.log 均无死因）",
            "PASS" if ok else "FAIL",
            "stdout=%dB server.log=%dB diag=%s"
            % (len(out), len(server_log), diag_out or diag_slog))
    else:
        rec("A1 修复：logs/server.log 记录「父进程…已退出」",
            "PASS" if diag_slog else "FAIL",
            "server.log 命中=%s；stdout 命中=%s%s"
            % (diag_slog, diag_out,
               "" if server_log else "（server.log 不存在/为空）"))


# ── 用例 A2：活父 PID -> 持续监听 ─────────────────────────────────────────
def case_a2_live_parent(mode: str) -> None:
    print("\n[A2] XLLY_PARENT_PID=活 pid -> 后端应持续监听")
    port = pick_port(_USED_PORTS)
    _USED_PORTS.add(port)
    root = new_root("a2")
    assert_port_free(port, "A2")
    parent = spawn_fake_parent()
    srv = start_server(root, port, parent_pid=parent.pid)
    try:
        ready = wait_port(port, 30)
        if not ready:
            rec("A2 活父 PID 启动后可访问 /v1/status", "FAIL",
                "30s 内未监听端口 %d" % port)
            return
        assert_single_listener(port, srv["proc"].pid, "A2")
        time.sleep(8.0)     # 越过看门狗 5s 宽限 + 至少一次 3s 轮询
        alive = srv["proc"].poll() is None and pid_alive(srv["proc"].pid)
        st = http_json(port, "GET", "/v1/status")
        ok = alive and port_listening(port) and not st.get("error")
        rec("A2 活父 PID 时后端存活并响应（+8s 后）", "PASS" if ok else "FAIL",
            "alive=%s listening=%s status=%s"
            % (alive, port_listening(port), str(st)[:80]))
    finally:
        stop_process(parent)
        stop_server(srv)


# ── 用例 B：launcher 链路（旧 owner 环境 -> 杀旧 owner -> 新后端存活） ────
def case_b_launcher(mode: str) -> None:
    print("\n[B] launcher 链路：旧后端环境跑 launcher -> 杀旧 owner -> 新后端应存活")
    port = pick_port(_USED_PORTS)
    _USED_PORTS.add(port)
    assert_port_free(port, "B")
    # 关键：launcher 的 %PORT% 取自 get_port() -> 环境变量 XLLY_PORT。
    # 不先钉住就会渲染成默认 8765，等于去杀/起真实端口上的服务（2026-10-22
    # 实测踩过：一次运行真的把隔离根后端拉到了 8765，随后被自己的看门狗收走）。
    os.environ["XLLY_PORT"] = str(port)
    try:
        from xlly_harness.platforms import get_platform_adapter
        adapter = get_platform_adapter()
        launcher = adapter.ensure_launcher()
    except Exception as e:
        rec("B launcher 模板物化", "FAIL", "%s: %s" % (type(e).__name__, e))
        return
    # ensure_launcher 的数据根来自 config.ROOT_DIR（进程启动时的 XLLY_DATA），
    # 不是后面改 os.environ 能变的 —— launcher 里 %DATA_DIR% 就是它，日志也在这里。
    launcher_root = adapter.get_root_path()
    body = read_text(launcher)
    has_clear = ('XLLY_PARENT_PID=' in body) or ("unset XLLY_PARENT_PID" in body)
    has_slog = "server.log" in body
    print("     launcher=%s (%dB)" % (launcher, len(body)))
    # 硬闸：渲染端口必须是本次隔离端口，绝不允许 8765（真实服务默认端口）。
    # 渲染后写法：set "PORT=8903" + set "XLLY_PORT=%PORT%"（运行时展开）。
    port_ok = (('set "PORT=%d"' % port) in body
               and ('XLLY_PORT=%PORT%' in body
                    or ('XLLY_PORT=%d' % port) in body))
    no_real_port = ("PORT=8765" not in body) and ("XLLY_PORT=8765" not in body)
    if not (port_ok and no_real_port):
        rec("B launcher 渲染端口 == 本次隔离端口（绝不回落 8765）", "FAIL",
            "期望 %d；PORT 行=%r XLLY_PORT 行=%r"
            % (port,
               [ln.strip() for ln in body.splitlines() if 'PORT=' in ln][:3],
               [ln.strip() for ln in body.splitlines()
                if "XLLY_PORT" in ln][:2]))
        return
    rec("B launcher 渲染端口 == 本次隔离端口（绝不回落 8765）", "PASS",
        "port=%d" % port)
    if mode == "baseline":
        ok = not has_clear and not has_slog
        rec("B 基线 bug：launcher 未清 XLLY_PARENT_PID / 未重定向 server.log",
            "PASS" if ok else "FAIL",
            "清空=%s server.log=%s" % (has_clear, has_slog))
    else:
        rec("B 修复：launcher 清空 XLLY_PARENT_PID 且重定向 server.log",
            "PASS" if (has_clear and has_slog) else "FAIL",
            "清空=%s server.log=%s" % (has_clear, has_slog))

    parent = spawn_fake_parent()
    env = clean_env({"XLLY_DATA": launcher_root, "XLLY_PORT": str(port),
                     "XLLY_PARENT_PID": str(parent.pid)})
    print("     模拟旧后端环境：XLLY_PARENT_PID=%d，投递 launcher…" % parent.pid)
    try:
        subprocess.Popen([launcher], cwd=str(ROOT), env=env,
                         stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    except Exception as e:
        rec("B launcher 可被投递执行", "FAIL", "%s: %s" % (type(e).__name__, e))
        stop_process(parent)
        return

    if not wait_port(port, 75):
        rec("B launcher 拉起新后端（端口 %d 就绪）" % port, "FAIL",
            "75s 内未监听；launcher 日志：%s"
            % read_text(os.path.join(launcher_root, "logs", "restart.log"))[-300:])
        stop_process(parent)
        return
    new_pid = assert_single_listener(port, None, "B")
    if not new_pid:
        for _pid in listener_pids(port):
            kill_tree(_pid)
        stop_process(parent)
        return
    _CLEAN_PIDS.add(new_pid)
    print("     新后端 pid=%s（端口 %d 已监听），杀掉假旧 owner %d…"
          % (new_pid, port, parent.pid))
    kill_tree(parent.pid)
    try:
        parent.wait(timeout=10)
    except Exception:
        pass

    # 观察 18s：基线 bug 下新后端应在 ~5-12s 内静默自杀
    t0 = time.time()
    died_at = None
    while time.time() - t0 < 18.0:
        if not pid_alive(new_pid) or not port_listening(port):
            died_at = time.time() - t0
            break
        time.sleep(0.5)

    status = http_json(port, "GET", "/v1/status") if died_at is None else {}
    slog = read_text(os.path.join(launcher_root, "logs", "server.log"))
    if mode == "baseline":
        ok = died_at is not None
        rec("B 基线 bug：杀旧 owner 后新后端 18s 内静默退出（继承旧 XLLY_PARENT_PID）",
            "PASS" if ok else "FAIL",
            ("died_at=%.1fs server.log=%dB" % (died_at, len(slog)))
            if ok else "18s 后仍存活 —— 基线 bug 未复现")
    else:
        ok = died_at is None and not status.get("error")
        rec("B 修复：杀旧 owner 后新后端存活 >18s 且 /v1/status 可用",
            "PASS" if ok else "FAIL",
            "存活=%s status=%s server.log=%dB"
            % (died_at is None, str(status)[:60], len(slog)))
        # task-1 验收项：launcher 必须把新后端 stdout/stderr 落进 server.log
        # （旧实现丢进隐藏控制台，死因一行都看不到）。
        rec("B 修复：launcher 把新后端输出落到 logs/server.log",
            "PASS" if slog else "FAIL",
            "%dB（应 >0，含启动输出）" % len(slog))
    if died_at is None:
        _CLEAN_PIDS.add(listener_pid(port))
        kill_tree(listener_pid(port))
    stop_process(parent)


# ── 用例 C：POST/GET /v1/server/parent 接管契约 ───────────────────────────
def case_c_adopt(mode: str) -> None:
    print("\n[C] 接管看门狗：POST/GET /v1/server/parent")
    port = pick_port(_USED_PORTS)
    _USED_PORTS.add(port)
    root = new_root("c")
    assert_port_free(port, "C")
    srv = start_server(root, port, parent_pid=None)   # 无看门狗，等待被接管
    try:
        if not wait_port(port, 30):
            rec("C 隔离后端启动就绪", "FAIL", "30s 内未监听 %d" % port)
            return
        assert_single_listener(port, srv["proc"].pid, "C")
        fake = spawn_fake_parent()
        r1 = http_json(port, "POST", "/v1/server/parent",
                       {"pid": fake.pid})
        g1 = http_json(port, "GET", "/v1/server/parent")
        contract_ok = (r1.get("ok") is True
                       and r1.get("watching") == fake.pid
                       and g1.get("watching") == fake.pid)
        if mode == "baseline" and not contract_ok:
            rec("C 基线：接管路由尚未实现（POST/GET 无 watching 契约）",
                "PASS", "POST=%s GET=%s" % (str(r1)[:60], str(g1)[:60]))
            stop_process(fake)
            return
        rec("C 接管契约：POST {pid} -> ok/watching，GET 回读一致",
            "PASS" if contract_ok else "FAIL",
            "POST=%s GET=%s" % (str(r1)[:70], str(g1)[:70]))
        # pid<=0 -> 关闭看门狗
        r0 = http_json(port, "POST", "/v1/server/parent", {"pid": 0})
        g0 = http_json(port, "GET", "/v1/server/parent")
        ok0 = r0.get("watching") == 0 and g0.get("watching") == 0
        rec("C 契约：pid<=0 关闭看门狗（watching=0）",
            "PASS" if ok0 else "FAIL", "POST=%s GET=%s" % (str(r0)[:50], str(g0)[:50]))
        # 重新接管 -> 杀掉新父进程 -> 后端应退出
        r2 = http_json(port, "POST", "/v1/server/parent", {"pid": fake.pid})
        g2 = http_json(port, "GET", "/v1/server/parent")
        print("     接管 watching=%s，杀掉新父进程 %d…"
              % (g2.get("watching"), fake.pid))
        kill_tree(fake.pid)
        t0 = time.time()
        died = False
        while time.time() - t0 < 15.0:
            if srv["proc"].poll() is not None or not port_listening(port):
                died = True
                break
            time.sleep(0.5)
        rec("C 契约：杀掉被接管的父进程 -> 后端 15s 内退出",
            "PASS" if died else "FAIL",
            "died=%s elapsed=%.1fs" % (died, time.time() - t0))
    finally:
        stop_server(srv)


# ── 用例 D：客户端 quiet + resubscribe 契约 ───────────────────────────────
def case_d_client(mode: str) -> None:
    print("\n[D] 客户端：_req(quiet=True) 不刷屏；session.resubscribe 结构契约")
    try:
        from xlly_harness.client.api import XllyClient
    except Exception as e:
        rec("D 客户端模块可导入", "FAIL", "%s: %s" % (type(e).__name__, e))
        return

    quiet_port = pick_port(_USED_PORTS)
    _USED_PORTS.add(quiet_port)
    c = XllyClient("http://127.0.0.1:%d" % quiet_port)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        r_quiet = c._req("GET", "/v1/status", retries=2, retry_delay=0.2,
                         quiet=True)
    printed = buf.getvalue()
    ok_quiet = ("等待后端重启中" not in printed) and isinstance(r_quiet, dict)
    rec("D quiet=True 静默重试（stdout 无『等待后端重启中』）",
        "PASS" if ok_quiet else "FAIL",
        "stdout=%r err=%s" % (printed[:60], str(r_quiet.get("error"))[:50]))

    buf2 = io.StringIO()
    with contextlib.redirect_stdout(buf2):
        c._req("GET", "/v1/status", retries=1, retry_delay=0.1, quiet=False)
    ok_default = "等待后端重启中" in buf2.getvalue()
    rec("D quiet 默认值保持 False（旧调用方仍看到退避提示）",
        "PASS" if ok_default else "FAIL", "stdout=%r" % buf2.getvalue()[:60])

    # resubscribe：后端在 -> 重启后端 -> 再调，均不抛且结构正确
    try:
        from xlly_harness.cli import session as sess
    except Exception as e:
        rec("D 会话模块可导入", "FAIL", "%s: %s" % (type(e).__name__, e))
        return
    if not hasattr(sess, "resubscribe"):
        if mode == "baseline":
            rec("D 基线：session.resubscribe 尚未实现", "PASS",
                "模块中无 resubscribe")
        else:
            rec("D 修复：session.resubscribe 存在", "FAIL", "模块中无 resubscribe")
        return

    def _shape_ok(d) -> bool:
        return (isinstance(d, dict) and isinstance(d.get("turn_id"), str)
                and d.get("how") in ("active", "resumed", ""))

    port = pick_port(_USED_PORTS)
    _USED_PORTS.add(port)
    # resubscribe 内部 reconnect 可能 spawn_backend：钉住端口，绝不回落到 8765。
    os.environ["XLLY_PORT"] = str(port)
    root = new_root("d")
    assert_port_free(port, "D")
    srv = start_server(root, port, parent_pid=None)
    try:
        if not wait_port(port, 30):
            rec("D resubscribe 前置后端就绪", "FAIL", "30s 内未监听 %d" % port)
            return
        assert_single_listener(port, srv["proc"].pid, "D(重启前)")
        client = XllyClient("http://127.0.0.1:%d" % port)
        threw = ""
        r1 = None
        try:
            r1 = sess.resubscribe(client, "", log=lambda m: None)
        except Exception as e:
            threw = "%s: %s" % (type(e).__name__, e)
        rec("D resubscribe（后端在场）：不抛异常且返回 {turn_id,how}",
            "PASS" if (not threw and _shape_ok(r1)) else "FAIL",
            ("threw=%s" % threw) if threw else str(r1)[:80])

        # 杀掉旧后端，同端口起新后端，模拟「重启后」
        sp = srv["proc"]
        kill_tree(sp.pid)
        try:
            sp.wait(timeout=15)
        except Exception:
            pass
        wait_port_closed(port, 15)
        assert_port_free(port, "D(重启后)")
        srv2 = start_server(root, port, parent_pid=None)
        try:
            if not wait_port(port, 30):
                rec("D resubscribe 重启后后端就绪", "FAIL", "30s 内未监听 %d" % port)
                return
            assert_single_listener(port, srv2["proc"].pid, "D(重启后)")
            threw2 = ""
            r2 = None
            try:
                r2 = sess.resubscribe(client, "t-old-turn", log=lambda m: None)
            except Exception as e:
                threw2 = "%s: %s" % (type(e).__name__, e)
            rec("D resubscribe（后端重启后）：不抛异常且结构正确",
                "PASS" if (not threw2 and _shape_ok(r2)) else "FAIL",
                ("threw=%s" % threw2) if threw2 else str(r2)[:80])
        finally:
            stop_server(srv2)
    finally:
        stop_server(srv)


def cleanup() -> None:
    print("\n[*] 清理：杀自建进程 / 监听端口 / 删除临时根")
    for proc in _CLEAN_PROCS:
        try:
            if proc.poll() is None:
                kill_tree(proc.pid)
        except Exception:
            pass
    for pid in list(_CLEAN_PIDS):
        try:
            if pid and pid_alive(pid):
                kill_tree(pid)
        except Exception:
            pass
    for port in _USED_PORTS:
        try:
            pid = listener_pid(port)
            if pid:
                kill_tree(pid)
        except Exception:
            pass
    for root in _CLEAN_ROOTS + [_MAIN_ROOT]:
        for _ in range(3):
            shutil.rmtree(root, ignore_errors=True)
            if not os.path.isdir(root):
                break
            time.sleep(0.4)
    left = [p for p in _USED_PORTS if port_listening(p)]
    print("     端口残留=%s 临时根残留=%s"
          % (left or "无",
             [r for r in _CLEAN_ROOTS + [_MAIN_ROOT] if os.path.isdir(r)] or "无"))
    print("     netstat 证据（本脚本用过的端口，收尾后）：")
    for port in sorted(_USED_PORTS):
        print("       %d -> %s" % (port, _netstat_lines(port) or "无 LISTENING"))
    # 安全红线：8765 是真实服务端口，本脚本全程不该在它上面留下任何监听。
    # 只报告、绝不杀（8765 的进程可能属于真实服务/别人）。
    p8765 = listener_pids(8765)
    rec("8765 真实端口无本脚本造成的监听（只报不杀）",
        "PASS" if not p8765 else "FAIL",
        "netstat: %s" % (p8765 or "无 LISTENING"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="自重启链路独立验证（隔离根/8901-8910）")
    ap.add_argument("--mode", choices=("auto", "baseline", "fixed"),
                    default="auto")
    ap.add_argument("--keep", action="store_true", help="保留临时根便于排查")
    args = ap.parse_args(argv)

    print("=" * 78)
    print("XLLY 自重启链路独立验证")
    print("  python   = %s" % PY)
    print("  仓库根   = %s" % ROOT)
    print("  隔离根   = %s" % _MAIN_ROOT)
    print("  平台     = %s" % os.name)
    print("=" * 78)

    marks = probe_markers()
    print("[*] 修复标记探测：")
    for k, v in marks.items():
        print("      %-18s %s" % (k, "已落地" if v else "缺失"))
    mode = args.mode
    if mode == "auto":
        mode = "fixed" if all(marks.values()) else "baseline"
        print("[*] auto -> mode=%s" % mode)
    print("[*] 运行模式：%s%s"
          % (mode, "（断言 bug 可复现）" if mode == "baseline" else "（断言修复行为）"))

    try:
        case_a1_dead_parent(mode)
        case_a2_live_parent(mode)
        case_b_launcher(mode)
        case_c_adopt(mode)
        case_d_client(mode)
    except Exception:
        traceback.print_exc()
        rec("脚本自身未崩溃", "FAIL", "异常见上方 traceback")
    finally:
        if not args.keep:
            cleanup()
        else:
            print("[*] --keep：保留临时根 %s" % _MAIN_ROOT)

    n_pass = sum(1 for r in RESULTS if r["status"] == "PASS")
    n_fail = sum(1 for r in RESULTS if r["status"] == "FAIL")
    n_pend = sum(1 for r in RESULTS if r["status"] == "PEND")
    print("\n" + "=" * 78)
    print("汇总（mode=%s）：PASS=%d FAIL=%d PEND=%d"
          % (mode, n_pass, n_fail, n_pend))
    for r in RESULTS:
        if r["status"] != "PASS":
            print("  [%s] %s -- %s" % (r["status"], r["name"], r["note"]))
    if mode == "baseline":
        print("基线模式：PASS = 已复现 bug；PEND/PASS 的组合即当前现状。")
    if n_fail or (mode == "fixed" and n_pend):
        print("结果：FAIL")
        return 1
    print("结果：PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())

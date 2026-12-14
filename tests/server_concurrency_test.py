# -*- coding: utf-8 -*-
"""服务端并发冒烟：多线程真打只读接口，不许 500 / 崩溃 / 服务挂掉。

为什么（2026-10-18 审计第 9 轮·并发专项）：
  `xlly_harness.server.app` 用的是 ThreadingHTTPServer，多个请求线程共享
  全局缓存/连接/状态（_JOBS、模式状态、SQLite 连接池、会话缓存…）。这类代码的低级 bug
  （缺锁、跨线程复用连接、共享可变态被并发改写）**单线程测试永远测不出来**，
  只在真实并发下才暴露。本用例起一个真服务，6 个线程 × 20 轮并发打只读接口，
  断言：全部 2xx、无异常、结束后服务仍健康、日志里没有 traceback。
"""
import contextlib
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_conctest_")

FAILS = []
PY = sys.executable

CHEAP_PATHS = (
    "/v1/mode/status",
    "/v1/jobs",
    "/v1/sessions",
    "/v1/turns/active",
    "/v1/mode/job?jid=bogus&offset=0",
)
# [2026-10-18] 并发阶段**不打 /v1/health**：手机端体检项多，单次可能要好几秒，
# 混进并发会把测试拖成几十秒；健康检查只在风暴前后各做一次。
READY_PATHS = ("/v1/mode/status", "/v1/health")
THREADS = 6
ROUNDS = 20


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _get(base, path, timeout=10):
    """返回 (status, body)。4xx 也不抛：未知 jid 的 404 是**正确**响应，不是故障。"""
    try:
        with urllib.request.urlopen(base + path, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _check_port_busy():
    """[2026-11-11 修·端口占用] 端口被占时的跨平台判定与提示。

    Windows 上实测的失败形态是 `PermissionError errno=13 winerror=10013`
    （普通 socket 占住端口后，再以 SO_REUSEADDR 去 bind），另有
    WSAEADDRINUSE=10048；旧判据只认 errno 98(Linux)/48(macOS)，于是
    ① 不重试（旧进程还在退时直接失败）② 只打通用「无法监听 + WinError 原文」，
    用户看不出是端口被占。这里既验纯函数判定，也用真占用端口跑一次绑监听。
    """
    from xlly_harness.server import app as srv_app

    class _WinBusy(OSError):
        winerror = 10013

    cases = [
        ("Linux EADDRINUSE(98)", OSError(98, "Address already in use"), True),
        ("macOS EADDRINUSE(48)", OSError(48, "Address already in use"), True),
        ("Windows WSAEADDRINUSE(10048)", OSError(10048, "address in use"), True),
        ("Windows WSAEACCES(10013) 形态", _WinBusy(13, "access denied"), True),
        ("POSIX EACCES(13) 不当成端口占用", OSError(13, "Permission denied"), False),
    ]
    bad = []
    for name, exc, want in cases:
        got = bool(srv_app._addr_in_use(exc))
        if got != want:
            bad.append("%s: 期望 %s 实得 %s" % (name, want, got))
    check("_addr_in_use 跨平台判定（Windows 10013/10048 也算占用）", not bad, bad)

    holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv, out = None, ""
    try:
        holder.bind(("127.0.0.1", 0))
        holder.listen(5)
        busy_port = holder.getsockname()[1]
        buf = io.StringIO()
        orig_sleep = time.sleep
        srv = None
        try:
            time.sleep = lambda *_a, **_k: None      # 打掉 5×1s 的重试等待
            with contextlib.redirect_stdout(buf):
                srv = srv_app._serve_make_server("127.0.0.1", busy_port)
        finally:
            time.sleep = orig_sleep
        out = buf.getvalue()
    finally:
        holder.close()
    check("端口被占时 _serve_make_server 返回 None（不出 traceback）",
          srv is None, out[-300:])
    check("端口被占时走了重试分支（[等待]）", "[等待]" in out, out[-300:])
    check("端口被占时错误文案点名「被占用」", "被占用" in out, out[-300:])


def main():
    base_dir = tempfile.mkdtemp(prefix="xlly_conctest_run_")
    port = _free_port()
    env = dict(os.environ)
    env.update({"XLLY_DATA": base_dir, "XLLY_PORT": str(port),
                "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
    log_path = os.path.join(base_dir, "server.log")
    logf = open(log_path, "w", encoding="utf-8", errors="replace")
    base = "http://127.0.0.1:%d" % port
    srv = None

    print("=" * 62)
    print("服务端并发冒烟（%d 线程 × %d 轮）" % (THREADS, ROUNDS))
    print("=" * 62)

    print()
    print("0. 端口占用判定与提示")
    _check_port_busy()

    try:
        srv = subprocess.Popen(
            [PY, "-X", "utf8", "-m", "xlly_harness.server.app"],
            cwd=ROOT, env=env, stdout=logf, stderr=logf)
        t0 = time.time()
        up = False
        while time.time() - t0 < 45:
            for _rp in READY_PATHS:
                try:
                    _get(base, _rp, timeout=10)
                    up = True
                    break
                except Exception:                            # noqa: BLE001
                    continue
            if up:
                break
            time.sleep(0.3)
        print()
        print("1. 服务启动")
        check("服务起来了（%.1fs）" % (time.time() - t0), up,
              "见 %s" % log_path)
        if not up:
            tail = "".join(open(log_path, encoding="utf-8",
                                errors="replace").readlines()[-12:])
            check("启动日志无 traceback", "Traceback" not in tail, tail)
            return 1

        print()
        print("2. 并发打只读接口")
        errors = []
        codes = {}
        lock = threading.Lock()

        def worker(wid):
            local = []
            for i in range(ROUNDS):
                path = CHEAP_PATHS[(wid + i) % len(CHEAP_PATHS)]
                try:
                    st, body = _get(base, path)
                    ok_codes = (200, 404) if path.startswith("/v1/mode/job?") else (200,)
                    if st not in ok_codes:
                        local.append((path, st, body[:80]))
                    try:
                        json.loads(body.decode("utf-8", "replace"))
                    except Exception:
                        local.append((path, "非 JSON", body[:80]))
                except Exception as e:                       # noqa: BLE001
                    local.append((path, type(e).__name__, str(e)[:100]))
            with lock:
                codes.setdefault(wid, None)
                errors.extend(local)

        ts = [threading.Thread(target=worker, args=(i,)) for i in range(THREADS)]
        t1 = time.time()
        for t in ts:
            t.start()
        for t in ts:
            t.join(60)
        elapsed = time.time() - t1
        total = THREADS * ROUNDS
        check("并发 %d 个请求全部成功（%.2fs）" % (total, elapsed),
              not errors, errors[:6])
        check("线程都结束了（没有卡死）", all(not t.is_alive() for t in ts))

        print()
        print("3. 并发之后服务仍健康")
        try:
            st, _body = _get(base, "/v1/health", timeout=60)
            alive = st == 200
            err = ""
        except Exception as e:                               # noqa: BLE001
            alive, err = False, "%s: %s" % (type(e).__name__, e)
        check("并发风暴后 /v1/health 仍 200", alive, err)
        check("服务进程还活着", srv.poll() is None, srv.poll())

        print()
        print("4. 日志里没有 traceback")
        logf.flush()
        txt = open(log_path, encoding="utf-8", errors="replace").read()
        tbs = re.findall(r"Traceback \(most recent call last\)", txt)
        check("服务端日志无 traceback", not tbs, "共 %d 处" % len(tbs))
    finally:
        if srv is not None:
            try:
                srv.terminate()
                srv.wait(8)
            except Exception:                                # noqa: BLE001
                try:
                    srv.kill()
                except Exception:                            # noqa: BLE001
                    pass
        try:
            logf.close()
        except Exception:                                    # noqa: BLE001
            pass
        import shutil
        shutil.rmtree(base_dir, ignore_errors=True)

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("服务端并发冒烟测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

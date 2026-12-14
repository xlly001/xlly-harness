#!/usr/bin/env python3
"""重连测试：后端短暂消失，客户端应静默恢复，不崩不报错。

不碰真实后端（那会把 agent 自己杀了）：起一个 mock HTTP 服务在 8793，
由测试自己启停，模拟重启空窗。
"""
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness.client.api import XllyClient          # noqa: E402

PORT = 8793
BASE = "http://127.0.0.1:%d" % PORT
MOCK = (
    "import http.server, socketserver\n"
    "class H(http.server.BaseHTTPRequestHandler):\n"
    "    def do_GET(self):\n"
    "        self.send_response(200)\n"
    "        self.send_header('Content-Type','application/json')\n"
    "        self.end_headers()\n"
    "        self.wfile.write(b'{\"ok\":true}')\n"
    "    def log_message(self, *a): pass\n"
    "socketserver.TCPServer.allow_reuse_address = True\n"
    "socketserver.TCPServer(('127.0.0.1', %d), H).serve_forever()\n" % PORT
)

results = []


def start():
    return subprocess.Popen([sys.executable, "-c", MOCK],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)


def rec(name, ok, note=""):
    results.append((name, ok, note))
    print("  [%s] %-34s %s" % ("ok" if ok else "!!", name, note))


def main():
    c = XllyClient(BASE)
    proc = start()
    time.sleep(1.5)

    r = c._req("GET", "/v1/status", wait_seconds=5)
    rec("1 后端正常时请求成功", isinstance(r, dict) and r.get("ok"), str(r)[:60])

    proc.terminate(); proc.wait(); time.sleep(0.4)
    t0 = time.time()
    import threading
    def restart_later(sec):
        time.sleep(sec)
        globals()["_p2"] = start()
    th = threading.Thread(target=restart_later, args=(3,), daemon=True)
    th.start()
    r = c._req("GET", "/v1/status", wait_seconds=20)
    dt = time.time() - t0
    rec("2 短窗口(3s)静默恢复", isinstance(r, dict) and r.get("ok"),
        "耗时 %.1fs" % dt)

    p2 = globals().get("_p2")
    if p2:
        p2.terminate(); p2.wait()
    time.sleep(0.4)
    t0 = time.time()
    th = threading.Thread(target=restart_later, args=(20,), daemon=True)
    th.start()
    r = c._req("GET", "/v1/status", wait_seconds=40)
    dt = time.time() - t0
    rec("3 长窗口(20s)静默恢复", isinstance(r, dict) and r.get("ok"),
        "耗时 %.1fs" % dt)

    p3 = globals().get("_p2")
    if p3:
        p3.terminate(); p3.wait()
    time.sleep(0.4)
    t0 = time.time()
    r = c._req("GET", "/v1/status", wait_seconds=6)
    dt = time.time() - t0
    rec("4 超时窗口返回错误不崩",
        isinstance(r, dict) and bool(r.get("error")) and r.get("transient"),
        "耗时 %.1fs，%s" % (dt, str(r.get("error"))[:40]))

    ok = sum(1 for _, o, _ in results if o)
    print("\n  小计 %d/%d 通过" % (ok, len(results)))
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
r"""API 面冒烟：每一条 /v1 GET 路由都不得 5xx（自带拉服务 + 自带路由抽取）。

由来（2026-10-05 全系统验证pass）：连改六轮后端之后，需要一次"聚合状态"的回归 ——
契约（105 条）只覆盖**列出来**的端点，列不出来就查不出问题。这个测试反过来：
从 `app.py` 的 `do_GET` 段里**抽出所有 `/v1/*` 字面量路由**，逐个请求，断言

  1) 没有任何 5xx / 异常（聚合状态下不互相踩）；
  2) 抽到的路由数不少于 30（防止"路由抽取失败 -> 一条都没探 -> 全绿"的假绿）；
  3) 用一条**已知会 404 的路径**（不需要参数的路由 /v1/skills/detail）证明探针
     真的打到了处理器，而不是被别的东西（SPA 回退之类）接走 —— 这条纪律是踩过坑才加的：
     曾把 `/v1/...` 探到只认 `/api/...` 的网关上，48 条全落 SPA 回退，得到毫无意义的 48/48。

用法：python tests/routes_smoke_test.py
"""
import http.client
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
APP_PY = os.path.join(ROOT, "xlly_harness", "server", "app.py")
KEY = "sk-xly-local"

rows = []


def check(name, ok, detail=""):
    rows.append((name, bool(ok), detail))


def extract_get_routes():
    s = open(APP_PY, encoding="utf-8").read()
    i = s.find("def do_GET")
    j = s.find("def do_POST")
    seg = s[i:j] if i >= 0 and j > i else s
    paths = sorted(set(re.findall(r'if p == "(/v1/[^"]+)"', seg)))
    # SSE / 流式会挂住，跳过；带 :rest 的动态路由在 app.py 里是 startswith，不会被上面的字面量匹配抓到
    skip = ("stream",)
    return [p for p in paths if not any(k in p for k in skip)]


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def wait_port(port, secs=120):
    end = time.time() + secs
    while time.time() < end:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return True
        except OSError:
            time.sleep(0.5)
    return False


def get(port, path, timeout=25):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        c.request("GET", path, headers={"X-API-Key": KEY})
        r = c.getresponse()
        body = r.read(1024)
        return r.status, body
    finally:
        c.close()


routes = extract_get_routes()
check("从 app.py 抽到 >=30 条 /v1 GET 路由（防止抽不到导致的假绿）", len(routes) >= 30,
      "抽到 %d 条" % len(routes))

tmp = tempfile.mkdtemp(prefix="xllysmoke-")
port = free_port()
env = dict(os.environ)
env.update({"XLLY_DATA": tmp, "XLLY_PORT": str(port), "XLLY_TEST": "1",
            "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
proc = subprocess.Popen([sys.executable, "run_server.py"], cwd=ROOT, env=env,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    if not wait_port(port):
        print("agent 未能在 120s 内启动")
        sys.exit(1)

    # 3) 探针确实打到处理器：这条路由需要 ?name=，无参时处理器明确回 404
    st, body = get(port, "/v1/skills/detail")
    check("探针真的打到处理器（/v1/skills/detail 无参应 404 且带提示）",
          st == 404 and "技能不存在" in body.decode("utf-8", "replace"),
          "HTTP %s %r" % (st, body[:60]))

    bad = []
    ok = 0
    for p in routes:
        try:
            st, _ = get(port, p)
        except Exception as e:                      # noqa: BLE001
            bad.append((p, "EXC:%s" % type(e).__name__))
            continue
        if st >= 500:
            bad.append((p, st))
        else:
            ok += 1
    check("全部 %d 条 GET 路由都没有 5xx/异常" % len(routes), not bad, str(bad[:6]))
    check("至少探通 90% 的路由（其余是 404 也算通）", ok >= len(routes) * 0.9,
          "ok=%d/%d" % (ok, len(routes)))
finally:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except Exception:
        proc.kill()
    shutil.rmtree(tmp, ignore_errors=True)

w = max(len(n) for n, _, _ in rows)
for n, ok, d in rows:
    print(("ok  " if ok else "X   ") + n.ljust(w) + (("  " + d) if d and not ok else ""))
bad_n = sum(1 for _, ok, _ in rows if not ok)
print("\n%d/%d checks passed（探了 %d 条路由）" % (len(rows) - bad_n, len(rows), len(routes)))
sys.exit(1 if bad_n else 0)
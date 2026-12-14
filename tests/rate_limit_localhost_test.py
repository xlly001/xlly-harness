#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""本机回环限流豁免测试（2026-10-26 修「请求过于频繁」误伤）。

背景：server 默认只 bind 127.0.0.1，滑动窗口却把本机 TUI 自己的高频
轮询（侧栏刷新、事件 SSE 重连、任务面板）也按 300/min 计数，活跃时
界面被自己打出 429「请求过于频繁，请稍后再试」。修复后默认豁免本机
回环/网卡地址，对非回环来源照常限流；config [server]
rate_limit_localhost = true 可恢复「本机也限流」。

覆盖：
  1. _is_local_ip：回环 / IPv4-mapped 回环 / 本机网卡 → True；
     陌生外网地址 → False。
  2. _rate_bucket：同一 key 超过 per_min 后返回不放行（机制仍有效）。
  3. 端到端：默认配置的真实 server，本机连打 350 次（>300/min）
     一次 429 都不应出现。
  4. 端到端：rate_limit_localhost=true 时本机连打会 429（安全开关有效）。

运行：python tests/rate_limit_localhost_test.py   （退出码 0 = 全通过）
"""
from __future__ import annotations

import http.client
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

FAILS = []
PY = sys.executable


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


def _start_server(data_dir, cfg_toml=None):
    """起一个数据根隔离的真实 server，返回 (proc, port)。"""
    port = _free_port()
    if cfg_toml is not None:
        with open(os.path.join(data_dir, "config.toml"), "w",
                  encoding="utf-8", newline="\n") as f:
            f.write(cfg_toml)
    logf = os.path.join(data_dir, "server.log")
    with open(logf, "wb") as lf:
        proc = subprocess.Popen(
            [PY, "-m", "xlly_harness.server.app", "--port", str(port)],
            cwd=ROOT,
            env=dict(os.environ, XLLY_DATA=data_dir,
                     XLLY_TOKEN="rl-test-token", XLLY_PORT=str(port)),
            stdout=lf, stderr=subprocess.STDOUT,
        )
    base = "http://127.0.0.1:%d" % port
    for _ in range(240):
        if proc.poll() is not None:
            break
        try:
            with urllib.request.urlopen(base + "/health", timeout=2) as r:
                if r.status == 200:
                    return proc, port
        except Exception:
            time.sleep(0.25)
    proc.terminate()
    raise RuntimeError("server 未就绪：%s" % logf)


def _blast(port, n):
    """单连接复用连打 n 次 /v1/status，返回状态码列表。"""
    codes = []
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
    for _ in range(n):
        try:
            conn.request("GET", "/v1/status",
                         headers={"X-XLLY-Token": "rl-test-token"})
            resp = conn.getresponse()
            codes.append(resp.status)
            resp.read()
        except Exception:
            codes.append(-1)
    conn.close()
    return codes


def test_unit():
    print("== 1) 本机地址识别 ==")
    from xlly_harness.server import app as A
    check("127.0.0.1 是本机", A._is_local_ip("127.0.0.1"))
    check("127.99.99.99 是本机（回环段）", A._is_local_ip("127.99.99.99"))
    check("::1 是本机", A._is_local_ip("::1"))
    check("::ffff:127.0.0.1 归一化后是本机",
          A._is_local_ip("::ffff:127.0.0.1"))
    check("8.8.8.8 不是本机", not A._is_local_ip("8.8.8.8"))
    check("114.114.114.114 不是本机", not A._is_local_ip("114.114.114.114"))
    check("空 IP 不误判为本机", not A._is_local_ip(""))
    check("'?' 不误判为本机", not A._is_local_ip("?"))

    print("== 2) 滑动窗口机制（隔离 key） ==")
    key = ("198.51.100.7", "v1")   # TEST-NET-2，绝不会是本机地址
    per_min = A._rate_per_min()
    ok_last = None
    for i in range(per_min + 5):
        ok, remain, retry = A._rate_bucket(key)
        ok_last = ok
    check("超过 per_min 后不放行", ok_last is False)
    ok, remain, retry = A._rate_bucket(key)
    check("超限时给出 retry_after>=1", ok is False and retry >= 1)


def test_default_exempt():
    print("== 3) 默认配置：本机连打 >300 次不 429 ==")
    data_dir = tempfile.mkdtemp(prefix="xlly_rl_exempt_")
    proc, port = _start_server(data_dir, cfg_toml=None)  # 无 config.toml
    try:
        codes = _blast(port, 350)
        n429 = codes.count(429)
        n_bad = len([c for c in codes if c != 200])
        check("350 次本机请求 0 个 429", n429 == 0,
              "出现 %d 次 429" % n429)
        check("350 次本机请求全部 200", n_bad == 0,
              "非 200 状态：%s" % sorted(set(c for c in codes if c != 200)))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()


def test_switch_enforced():
    print("== 4) rate_limit_localhost=true：本机连打会 429 ==")
    data_dir = tempfile.mkdtemp(prefix="xlly_rl_enforce_")
    proc, port = _start_server(
        data_dir, cfg_toml="[server]\nrate_limit_localhost = true\n")
    try:
        codes = _blast(port, 320)
        got_429 = 429 in codes
        check("320 次内触发 429", got_429,
              "状态码集合：%s" % sorted(set(codes)))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()


def main():
    test_unit()
    test_default_exempt()
    test_switch_enforced()
    print("")
    if FAILS:
        print("失败 %d 项：" % len(FAILS))
        for n in FAILS:
            print("  [!!] " + n)
        sys.exit(1)
    print("本机限流豁免测试全部通过")


if __name__ == "__main__":
    main()

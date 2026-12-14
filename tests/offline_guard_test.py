#!/usr/bin/env python3
"""[D5.2] offline 守卫自测：禁外网、放行回环（v2 语义）。

2026-10-25 修正记录：v1 守卫把 socket 全部替换（含回环），误伤起本机
HTTP 服务的套件（routes_smoke / upload_surface，ci_external_sim --offline
干净副本抓出）。v2 = 禁外网、回环放行。本文件钉住 v2 语义，防止回退：

  1. 无守卫环境（未设 XLLY_OFFLINE_GUARD）→ no-op，外网解析不受影响（不真联网，只验放行）；
  2. 守卫开启 → 外网 getaddrinfo / create_connection / connect 全部抛 OSError；
  3. 守卫开启 → 回环（127.0.0.1 起服务器 + 客户端连接）放行，本地测试服务器可用。

守卫通过 sitecustomize 机制注入，必须在子进程中验证（同一进程 patch 会影响自身）。
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEST_DIR = ROOT / "tests"
ENV_OFFLINE = dict(os.environ)
ENV_OFFLINE["PYTHONUTF8"] = "1"
ENV_OFFLINE["PYTHONIOENCODING"] = "utf-8"
ENV_OFFLINE["PYTHONPATH"] = str(TEST_DIR) + os.pathsep + ENV_OFFLINE.get("PYTHONPATH", "")
ENV_OFFLINE["XLLY_OFFLINE_GUARD"] = "1"


def _run_probe(code: str, offline: bool) -> tuple[int, str]:
    # [2026-10-28] 便携 embed 运行时忽略 PYTHONPATH → site 找不到 sitecustomize，
    # 守卫从未安装（--offline 实际没禁网）。offline 探针显式导入并 install()。
    if offline:
        # sys.path 也得手工加：embed 运行时连 PYTHONPATH 都不认，
        # 光 import sitecustomize 会 ModuleNotFoundError。
        code = ("import sys\n"
                "sys.path.insert(0, %r)\n"
                "import sitecustomize as _g\n"
                "_g.install()\n" % str(TEST_DIR)) + code
    env = dict(ENV_OFFLINE if offline else os.environ)
    if not offline:
        env.pop("XLLY_OFFLINE_GUARD", None)
        env["PYTHONPATH"] = str(TEST_DIR) + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT), env=env, capture_output=True,
        text=True, encoding="utf-8", errors="replace", timeout=30)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _server_probe_code() -> str:
    # 回环放行探针：起一个 127.0.0.1 服务器，客户端连上并收到字节。
    return (
        "import socket, threading\n"
        "srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)\n"
        "srv.bind(('127.0.0.1', 0))\n"
        "srv.listen(1)\n"
        "port = srv.getsockname()[1]\n"
        "ok = {}\n"
        "def acc():\n"
        "    c, _ = srv.accept()\n"
        "    c.sendall(b'PING')\n"
        "    c.close()\n"
        "t = threading.Thread(target=acc, daemon=True); t.start()\n"
        "cli = socket.create_connection(('127.0.0.1', port), timeout=5)\n"
        "data = cli.recv(4)\n"
        "ok['got'] = data.decode()\n"
        "cli.close(); srv.close(); t.join(timeout=5)\n"
        "assert ok.get('got') == 'PING', ok\n"
        "print('loopback-ok')\n"
    )


def main() -> int:
    problems = []
    fails = 0

    def check(cond: bool, msg: str):
        nonlocal fails
        if cond:
            print("ok  " + msg)
        else:
            fails += 1
            problems.append(msg)
            print("[!!] " + msg)

    # 1) no-op：无守卫时 socket 原语未被替换（getaddrinfo 仍可解析 localhost，
    #    现代系统可能优先解析出 ::1，只验"不抛且非空"即可）
    rc, out = _run_probe(
        "import socket; print(socket.getaddrinfo('localhost', 80)[0][4][0])",
        offline=False)
    check(rc == 0 and out.strip() != "",
          "no-op：未设守卫时 getaddrinfo 正常（localhost 解析放行）")

    # 2) 外网拒绝：守卫开启时 DNS / 连接 / 裸 connect 全抛 OSError
    rc, out = _run_probe(
        "import socket\n"
        "try:\n"
        "    socket.getaddrinfo('example.com', 80)\n"
        "except OSError as e:\n"
        "    print('dns-refused')\n"
        "else:\n"
        "    raise SystemExit('dns NOT refused')\n",
        offline=True)
    check(rc == 0 and "dns-refused" in out, "外网 getaddrinfo 被拒（OSError）")

    rc, out = _run_probe(
        "import socket\n"
        "try:\n"
        "    socket.create_connection(('8.8.8.8', 53), timeout=2)\n"
        "except OSError as e:\n"
        "    print('cc-refused')\n"
        "else:\n"
        "    raise SystemExit('cc NOT refused')\n",
        offline=True)
    check(rc == 0 and "cc-refused" in out, "外网 create_connection 被拒")

    rc, out = _run_probe(
        "import socket\n"
        "s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)\n"
        "try:\n"
        "    s.connect(('8.8.8.8', 53))\n"
        "except OSError as e:\n"
        "    print('connect-refused')\n"
        "else:\n"
        "    raise SystemExit('connect NOT refused')\n",
        offline=True)
    check(rc == 0 and "connect-refused" in out, "外网裸 socket.connect 被拒")

    # 3) 回环放行：守卫开启时本机服务器 + 客户端可用
    rc, out = _run_probe(_server_probe_code(), offline=True)
    check(rc == 0 and "loopback-ok" in out,
          "回环放行：127.0.0.1 服务器+客户端在守卫下可用")

    print()
    if fails:
        print(f"############ offline 守卫自测失败 {fails} 项 ############")
        for p in problems:
            print("  [!!] " + p)
        return 1
    print("############ offline 守卫自测全部通过（4/4） ############")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SSH 隧道守护：把 cloud:443 这类「只能内网访问」的 peer 映射到本地回环端口。

为什么需要
----------
云端 xlly-lang 监听 `*:443`，但阿里云安全组没放行，公网直连超时；
`agents_lang` 只会打 HTTP(S)，不会自己建隧道。所以本地必须常驻一条
`ssh -N -L`，且进程一死就要拉起来 —— 否则 cloud 立刻变离线，所有协作断链。

配置：data/tunnels.json
    {
      "tunnels": [
        {"local_port": 18765, "via": "cloud",
         "remote_host": "127.0.0.1", "remote_port": 443}
      ]
    }
  · via         = ~/.ssh/config 里的 Host 别名
  · local_port  = 本地回环端口（**别用 xlly 自己占的 8765**）
  · remote_*    = 从跳板机视角看的对端地址

用法
----
    python scripts/xlly_tunnel.py --check      # 只读：报告每条隧道通不通（不建）
    python scripts/xlly_tunnel.py --once       # 建一次，前台守着，Ctrl-C 退出
    python scripts/xlly_tunnel.py              # 守护模式：断了按 2/5/15/30s 退避重连

设计口径
--------
· 不碰名册、不碰 config：只读 tunnels.json，与 agents_lang 完全解耦；
· 探活用 TCP connect，不看 ssh 进程是否活着（进程可能活着但转发已死）；
· 退避有上限（30s），不无限增长，保证对端恢复后能较快接上；
· 子进程用 stdin=DEVNULL —— 无 stdin 环境下继承父句柄会抛 WinError 6/1920。
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _p in (os.path.dirname(os.path.abspath(__file__)), ROOT):
    if _p not in sys.path:                # 直接执行 / 被 scripts.* 导入都能找到
        sys.path.insert(0, _p)
try:
    from scripts import xlly_ssh as SSH
except ImportError:                        # python scripts/xlly_tunnel.py
    import xlly_ssh as SSH

DATA = os.environ.get("XLLY_DATA") or os.path.join(os.path.dirname(ROOT), "data")
CFG = os.path.join(DATA, "tunnels.json")

BACKOFF = [2, 5, 15, 30]

#: 隧道的建连上限（秒）。比默认 10 长一点：长连接更值得多等一会儿握手，
#: 但**数字只在这里**，通过 `connect_timeout=` 传给 `xlly_ssh`，不在别处复写。
TUNNEL_CONNECT_TIMEOUT = "15"


def load_tunnels():
    if not os.path.exists(CFG):
        return []
    try:
        with open(CFG, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception as e:                                    # noqa: BLE001
        print("[!!] 读 tunnels.json 失败: %s: %s" % (type(e).__name__, e))
        return []
    out = []
    for t in (d.get("tunnels") or []):
        try:
            out.append({
                "local_port": int(t["local_port"]),
                "via": str(t["via"]),
                "remote_host": str(t.get("remote_host") or "127.0.0.1"),
                "remote_port": int(t.get("remote_port") or 443),
            })
        except (KeyError, TypeError, ValueError):
            print("[!!] 跳过一条无效隧道配置: %r" % (t,))
    return out


def port_open(port, host="127.0.0.1", timeout=2.0):
    s = socket.socket()
    s.settimeout(timeout)
    try:
        s.connect((host, port))
        return True
    except Exception:                                         # noqa: BLE001
        return False
    finally:
        s.close()


def build_cmd(t, interactive=None):
    """拼隧道 ssh argv。

    `interactive=None` 时现场取 `SSH.is_interactive()`：守护模式由 agent/服务拉起，
    没有 tty → 加 `BatchMode=yes`，缺 agent 时立刻失败交给退避循环，而不是无声挂住
    （08:16 那条隧道进程就是这么挂着的，7 小时没人发现）。人手动跑 `--once` 时是
    tty → 保留口令提示，与改造前一致。
    """
    spec = "%s:%d:%s:%d" % ("127.0.0.1", t["local_port"],
                            t["remote_host"], t["remote_port"])
    if interactive is None:
        interactive = SSH.is_interactive()
    return SSH.ssh_argv(
        t["via"],
        extra=["-N", "-L", spec,
               "-o", "ExitOnForwardFailure=yes",
               "-o", "ServerAliveInterval=30",
               "-o", "ServerAliveCountMax=3"],
        connect_timeout=TUNNEL_CONNECT_TIMEOUT,
        interactive=interactive)


def spawn(t):
    cmd = build_cmd(t)
    print("[*] 建隧道 %d -> %s:%d (via %s)"
          % (t["local_port"], t["remote_host"], t["remote_port"], t["via"]))
    return subprocess.Popen(cmd, stdin=subprocess.DEVNULL)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="只读探测，不建隧道")
    ap.add_argument("--once", action="store_true", help="建一次，前台守着")
    a = ap.parse_args(argv)

    tunnels = load_tunnels()
    if not tunnels:
        print("[*] 没有隧道配置（%s 不存在或为空）" % CFG)
        return 0

    if a.check:
        print("=== 隧道探活（只读）===")
        bad = 0
        for t in tunnels:
            ok = port_open(t["local_port"])
            print("  %-6d -> %-18s via %-8s %s"
                  % (t["local_port"],
                     "%s:%d" % (t["remote_host"], t["remote_port"]),
                     t["via"], "通" if ok else "不通"))
            bad += 0 if ok else 1
        return 1 if bad else 0

    procs = {}
    delay = {}
    for t in tunnels:
        port = t["local_port"]
        procs[port] = spawn(t)
        delay[port] = 0

    print("[*] 守护中，Ctrl-C 退出")
    try:
        while True:
            time.sleep(3)
            for t in tunnels:
                port = t["local_port"]
                p = procs.get(port)
                if p is not None and p.poll() is None and port_open(port, timeout=1.5):
                    delay[port] = 0
                    continue
                # 进程死了或转发不通 -> 重启（退避）
                if p is not None and p.poll() is not None:
                    try:
                        p.wait(timeout=1)
                    except Exception:                          # noqa: BLE001
                        pass
                d = delay[port]
                time.sleep(min(d, 30))
                procs[port] = spawn(t)
                delay[port] = BACKOFF[min(len([x for x in BACKOFF if x <= max(d, 0)]),
                                          len(BACKOFF) - 1)]
                if a.once:
                    break
            if a.once:
                break
    except KeyboardInterrupt:
        print("\n[*] 收尾")
    finally:
        for p in procs.values():
            if p is not None and p.poll() is None:
                try:
                    p.terminate()
                except Exception:                              # noqa: BLE001
                    pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

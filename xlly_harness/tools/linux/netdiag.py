# -*- coding: utf-8 -*-
"""Linux 网络诊断：路由跟踪 / 端口连通性 / 路由表 / ARP / 网卡地址。

[2026-10-10 新增 · P1 对齐 Windows 侧]
对标 `win_netadv`，把 Linux 桌面上「网断了、连不上、慢」的定位手段补齐。
**不重复已有工具**：连通性/延迟由 `netops.net_ping` 负责（跨平台，已含 Linux
分支），DNS 由 `netops.net_dns` 负责，监听端口与占用进程由
`capabilities/host/proc.ports()` 负责。这里只补那三处都没有的：
traceroute、目标端口连通性、路由表、ARP 缓存、网卡地址。

全部用系统自带命令，缺命令时明确说"装什么"，不静默失败。
"""
from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import sys

from ..registry import tool
from ...quiet import note as _qnote

TIMEOUT = 20


def _is_linux():
    return sys.platform.startswith("linux")


def _need(cmd, hint=""):
    """检查外部命令在不在。返回 (路径, 错误文本)。

    与 `tools/linux/desktop.py:_need` 同一约定：先判平台，再判命令 ——
    否则在 Windows 上调 lin_* 会报"缺少命令 X"，让人以为装一下就行，
    其实是平台不对（那边的注释记过同类事故）。
    """
    if not _is_linux():
        return None, "[错误] 这是 Linux 专用工具，当前系统是 %s" % sys.platform
    p = shutil.which(cmd)
    if p:
        return p, ""
    tip = hint or ("装它：Debian/Ubuntu 用 apt install %s，"
                   "Arch 用 pacman -S %s，Fedora 用 dnf install %s"
                   % (cmd, cmd, cmd))
    return None, "[错误] 缺少命令 %s。%s" % (cmd, tip)


def _run(args, timeout=TIMEOUT):
    """跑外部命令，返回 (rc, 文本)。任何异常都转成可读文本。"""
    if not _is_linux():
        return 1, "[错误] 这是 Linux 专用工具，当前系统是 %s" % sys.platform
    try:
        r = subprocess.run(args, capture_output=True, timeout=timeout,
                           shell=False)
        out = (r.stdout or b"") + (r.stderr or b"")
        try:
            text = out.decode("utf-8")
        except UnicodeDecodeError:
            text = out.decode("utf-8", "replace")
        return r.returncode, text
    except FileNotFoundError:
        return 127, "[错误] 命令不存在：%s" % args[0]
    except subprocess.TimeoutExpired:
        return 124, "[超时] 超时（%ds）：%s" % (timeout, " ".join(map(str, args)))
    except Exception as e:
        return 1, "[错误] %s: %s" % (type(e).__name__, e)


def _first_need(*cands):
    """在候选命令里找第一个存在的。返回 (路径, 名字, 错误文本)。"""
    if not _is_linux():
        return None, "", "[错误] 这是 Linux 专用工具，当前系统是 %s" % sys.platform
    for c in cands:
        p = shutil.which(c)
        if p:
            return p, c, ""
    return None, "", ("[错误] 这些命令都不在：%s。\n"
                      "装它：Debian/Ubuntu 用 apt install %s"
                      % (" / ".join(cands), cands[0]))


@tool("lin_netdiag",
      "Linux 网络诊断：action=trace 路由跟踪（host 必填）；"
      "port 探测目标端口通不通（host + ports 逗号分隔）；"
      "route 路由表；arp ARP 缓存；iface 网卡地址与状态。"
      "问「包卡在哪一跳」「这个端口通不通」「网关是什么」时用它。",
      {"action": {"type": "string"}, "host": {"type": "string"},
       "ports": {"type": "string"}, "hops": {"type": "integer"}})
def lin_netdiag(action="iface", host="", ports="", hops=16):
    a = (action or "iface").strip().lower()

    # ── 路由跟踪 ──────────────────────────────────────────────
    if a in ("trace", "traceroute", "tracert"):
        if not host:
            return "[错误] trace 需要 host 参数"
        maxh = max(1, min(int(hops or 16), 64))
        path, name, err = _first_need("traceroute", "tracepath")
        if err:
            return err
        if name == "tracepath":
            # tracepath 不需要 root，但没法限制跳数
            rc, out = _run([path, "-m", str(maxh), str(host)], timeout=120)
        else:
            rc, out = _run([path, "-n", "-m", str(maxh), str(host)], timeout=120)
        if not out.strip():
            return "[错误] %s 无输出（rc=%s）" % (name, rc)
        if rc != 0 and "not permitted" in out.lower():
            return ("[错误] traceroute 需要更高权限。改用：sudo %s %s\n%s"
                    % (name, host, out.strip()[:400]))
        return out.strip()

    # ── 目标端口连通性 ────────────────────────────────────────
    if a == "port":
        if not host or not ports:
            return "[错误] port 需要 host 与 ports（逗号分隔）"
        h = str(host).strip()
        plist = [p.strip() for p in str(ports).split(",") if p.strip()]
        if not plist:
            return "[错误] ports 为空"
        lines = ["探测 %s（TCP 连接，超时 2s）：" % h]
        for p in plist[:24]:
            try:
                port = int(p)
            except ValueError:
                lines.append("  %-6s [跳过] 不是端口号" % p)
                continue
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(2.0)
            try:
                s.connect((h, port))
                lines.append("  %-6d 通" % port)
            except socket.timeout:
                lines.append("  %-6d 超时（可能被防火墙丢弃）" % port)
            except ConnectionRefusedError:
                lines.append("  %-6d 拒绝（主机在，没服务监听）" % port)
            except socket.gaierror as e:
                lines.append("  %-6d [错误] 域名解析失败：%s" % (port, e))
                break
            except Exception as e:
                lines.append("  %-6d [错误] %s" % (port, type(e).__name__))
            finally:
                try:
                    s.close()
                except Exception as _e:
                    _qnote(_e, "tools/linux/netdiag.py:145")
        return "\n".join(lines)

    # ── 路由表 ────────────────────────────────────────────────
    if a in ("route", "routes", "rt"):
        path, name, err = _first_need("ip", "route")
        if err:
            return err
        if name == "ip":
            rc, out = _run([path, "route", "show"], timeout=15)
        else:
            rc, out = _run([path, "-n"], timeout=15)
        if not out.strip():
            return "[错误] 路由表读取失败（rc=%s）" % rc
        return out.strip()

    # ── ARP 缓存 ──────────────────────────────────────────────
    if a == "arp":
        path, name, err = _first_need("ip", "arp")
        if err:
            return err
        if name == "ip":
            rc, out = _run([path, "neigh", "show"], timeout=15)
        else:
            rc, out = _run([path, "-an"], timeout=15)
        if not out.strip():
            return "(ARP 缓存为空 —— 还没和同网段主机通信过)"
        return out.strip()

    # ── 网卡地址 ──────────────────────────────────────────────
    if a in ("iface", "ip", "addr", "address"):
        path, name, err = _first_need("ip", "ifconfig")
        if err:
            return err
        rc, out = _run([path] + (["addr", "show"] if name == "ip" else []),
                       timeout=15)
        if not out.strip():
            return "[错误] 网卡信息读取失败（rc=%s）" % rc
        return out.strip()

    return ("[错误] 未知 action：%s"
            "（可用 trace / port / route / arp / iface）" % action)

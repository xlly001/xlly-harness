"""Windows 网络工具：网络诊断 / 防火墙 / 无线 / 共享。

[2026-10-02 新增] 全部走系统自带 netsh / ipconfig / net，不装任何东西。
命令统一用 list 传参（shell=False），避免用户输入的字符串被 shell 解释。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys

from .registry import tool

IS_WIN = os.name == "nt"
_OK = ("allow", "deny", "block")


def _decode(b):
    """Windows 控制台默认 GBK，逐个试，选没有替换字符的。"""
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


def _admin_hint(text):
    low = (text or "").lower()
    if "denied" in low or "拒绝" in (text or "") or "需要提升" in (text or ""):
        return text + "\n[提示] 拒绝访问：该操作需要管理员权限。"
    return text


@tool("win_net",
      "Windows 网络诊断：action=ip / config 看地址，ports 看监听端口，"
      "route 看路由表，arp 看邻居，ping 指定主机，dns 刷新 DNS 缓存，"
      "dnsquery 查一条域名解析。",
      {"action": {"type": "string"}, "target": {"type": "string"}})
def win_net(action="ip", target=""):
    a = (action or "ip").strip().lower()
    if a in ("ip", "config"):
        return _run(["ipconfig", "/all"])[1]
    if a == "ports":
        rc, out = _run(["netstat", "-ano"])
        rows = [l for l in out.splitlines() if "LISTENING" in l.upper()]
        return "\n".join(rows[:120]) if rows else out
    if a == "route":
        return _run(["route", "print", "-4"])[1]
    if a == "arp":
        return _run(["arp", "-a"])[1]
    if a == "ping":
        if not target:
            return "[错误] ping 需要 target 参数"
        return _run(["ping", "-n", "4", target], timeout=30)[1]
    if a == "dns":
        rc, out = _run(["ipconfig", "/flushdns"])
        return "[ok] 已刷新 DNS 缓存\n%s" % out
    if a == "dnsquery":
        if not target:
            return "[错误] dnsquery 需要 target 参数"
        return _run(["nslookup", target], timeout=25)[1]
    return "[错误] 未知 action：%s" % action


@tool("win_fw",
      "Windows 防火墙规则管理：list 列出规则，add 放行端口，"
      "delete 删除规则，status 看防火墙状态。add/delete 需要管理员权限。",
      {"action": {"type": "string"}, "name": {"type": "string"},
       "port": {"type": "string"}, "proto": {"type": "string"},
       "direction": {"type": "string"}},
      ["action"])
def win_fw(action, name="", port="", proto="tcp", direction="in"):
    a = (action or "").strip().lower()
    if a == "status":
        return _run(["netsh", "advfirewall", "show", "allprofiles", "state"])[1]
    if a == "list":
        rc, out = _run(["netsh", "advfirewall", "firewall", "show", "rule",
                        "name=all"], timeout=40)
        rows = [l.strip() for l in out.splitlines() if l.strip()]
        return "\n".join(rows[:160]) if rows else out
    if a == "add":
        if not (name and port):
            return "[错误] add 需要 name 和 port 参数"
        d = "in" if (direction or "in").lower().startswith("i") else "out"
        cmd = ["netsh", "advfirewall", "firewall", "add", "rule",
               "name=%s" % name, "dir=%s" % d, "action=allow",
               "protocol=%s" % (proto or "tcp"), "localport=%s" % port]
        rc, out = _run(cmd)
        if rc == 0:
            return "[ok] 已添加防火墙规则：%s（%s %s 端口 %s）" % (name, d, proto, port)
        return _admin_hint(out)
    if a == "delete":
        if not name:
            return "[错误] delete 需要 name 参数"
        rc, out = _run(["netsh", "advfirewall", "firewall", "delete", "rule",
                        "name=%s" % name])
        return "[ok] 已删除规则：%s" % name if rc == 0 else _admin_hint(out)
    return "[错误] 未知 action：%s（可用 status/list/add/delete）" % action


@tool("win_wifi",
      "Windows 无线网：action=status 当前连接，profiles 列出保存的配置，"
      "pass show 某个配置的明文密码（需要管理员），"
      "interfaces 看网卡，scan 扫周围热点。",
      {"action": {"type": "string"}, "name": {"type": "string"}})
def win_wifi(action="status", name=""):
    a = (action or "status").strip().lower()
    if a == "status":
        return _run(["netsh", "wlan", "show", "interfaces"])[1]
    if a == "interfaces":
        return _run(["netsh", "wlan", "show", "drivers"])[1]
    if a == "profiles":
        return _run(["netsh", "wlan", "show", "profiles"])[1]
    if a == "scan":
        return _run(["netsh", "wlan", "show", "networks", "mode=bssid"], timeout=35)[1]
    if a == "pass":
        if not name:
            return "[错误] pass 需要 name 参数（配置名）"
        rc, out = _run(["netsh", "wlan", "show", "profile", "name=%s" % name,
                        "key=clear"])
        m = re.search(r"Key Content\s*:\s*(.+)", out)
        if m:
            return "[ok] %s 的密码：%s" % (name, m.group(1).strip())
        return _admin_hint(out)
    return "[错误] 未知 action：%s（可用 status/profiles/pass/interfaces/scan）" % action


@tool("win_share",
      "Windows 共享管理：list 列出共享，add 建立共享（path 必填），"
      "delete 取消共享，sessions 看谁连着，open 看打开的文件。",
      {"action": {"type": "string"}, "name": {"type": "string"},
       "path": {"type": "string"}},
      ["action"])
def win_share(action, name="", path=""):
    a = (action or "").strip().lower()
    if a == "list":
        return _run(["net", "share"])[1]
    if a == "sessions":
        return _run(["net", "session"])[1]
    if a == "open":
        return _run(["net", "file"])[1]
    if a == "add":
        if not path:
            return "[错误] add 需要 path 参数"
        share_name = name or os.path.basename(os.path.abspath(path)) or "share"
        rc, out = _run(["net", "share", "%s=%s" % (share_name, path), "/grant:everyone,read"])
        if rc == 0:
            return "[ok] 已共享：%s -> %s（everyone 只读）" % (share_name, path)
        return _admin_hint(out)
    if a == "delete":
        if not name:
            return "[错误] delete 需要 name 参数"
        rc, out = _run(["net", "share", name, "/delete"])
        return "[ok] 已取消共享：%s" % name if rc == 0 else _admin_hint(out)
    return "[错误] 未知 action：%s（可用 list/add/delete/sessions/open）" % action

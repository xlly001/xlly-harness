# -*- coding: utf-8 -*-
"""MCP server->client 请求处理（roots/ping/未知方法）回归（2026-11-03）。

背景：MCP 协议不只 client->server；server 也会发请求（`roots/list`、`ping`、
`sampling/createMessage`）。此前客户端 `_reader` 直接丢弃，server 端等应答
会卡死（表现为工具调用超时）。

口径
----
· 客户端 initialize 声明 `roots.listChanged=false`；
· `roots/list` -> 返回当前 cwd 的 file:// root（不扫盘）；
· `ping` -> {}；
· `sampling/createMessage` / 未知方法 -> 明确的 JSON-RPC error（不静默挂起，
  也不假装支持）；
· 应答走写锁（与 call/notify 并发安全）；server 收到后继续返回工具结果。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-mcpsr-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.mcp.stdio import MCPStdioClient  # noqa: E402
from xlly_harness.mcp.tools import _make_caller, register_mcp_tools  # noqa: E402
from xlly_harness.tools.registry import execute, tool  # noqa: E402

FAILS = []

FAKE = r'''# -*- coding: utf-8 -*-
import json, sys
sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
TOOLS = [{"name": n, "inputSchema": {"type": "object"}} for n in
         ("roots", "ping", "sampling", "unknown")]

def write(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n"); sys.stdout.flush()
def read():
    line = sys.stdin.readline()
    if not line: return None
    return json.loads(line)

server_id = 1000
def ask_client(method, params=None):
    global server_id
    server_id += 1
    write({"jsonrpc": "2.0", "id": server_id, "method": method,
           "params": params or {}})
    resp = read()
    return resp

for line in sys.stdin:
    line = line.strip()
    if not line: continue
    m = json.loads(line)
    meth, mid = m.get("method"), m.get("id")
    params = m.get("params") or {}
    if meth == "initialize":
        write({"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "fake", "version": "1",
                           "client_caps": params.get("capabilities")}}})
    elif meth == "notifications/initialized":
        pass
    elif meth == "tools/list":
        write({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
    elif meth == "tools/call":
        name = params.get("name")
        text = "?"
        if name == "roots":
            r = ask_client("roots/list")
            roots = (r.get("result") or {}).get("roots") or []
            text = "roots=%d:%s" % (len(roots), roots[0]["uri"] if roots else "")
        elif name == "ping":
            r = ask_client("ping")
            text = "ping_ok=%s" % ("error" not in r)
        elif name == "sampling":
            r = ask_client("sampling/createMessage")
            text = "sampling_error=%s" % ("error" in r)
        elif name == "unknown":
            r = ask_client("some/unknown")
            text = "unknown_error=%s" % ("error" in r)
        write({"jsonrpc": "2.0", "id": mid,
               "result": {"content": [{"type": "text", "text": text}]}})
'''


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _srv():
    d = tempfile.mkdtemp(prefix="mcpsr-")
    p = os.path.join(d, "s.py")
    with open(p, "w", encoding="utf-8") as f:
        f.write(FAKE)
    return p


def _client():
    return MCPStdioClient("sr", sys.executable, [_srv()]).start()


# ── 1. 声明 roots 能力 ──────────────────────────────
def t1_caps():
    print("[1] initialize 声明 roots 能力")
    cli = _client()
    try:
        caps = (cli.server_info or {}).get("client_caps") or {}
        check("client_caps.roots 存在", "roots" in caps, caps)
        check("listChanged=false",
              (caps.get("roots") or {}).get("listChanged") is False, caps)
    finally:
        cli.stop()


# ── 2. roots / ping 正常应答 ────────────────────────
def t2_roots_ping():
    print("[2] roots/list 返回 cwd；ping 返回空 result")
    cli = _client()
    try:
        roots = _make_caller(cli, "roots")().split("roots=", 1)[-1]
        check("roots 有 1 个", roots.startswith("1:"), roots)
        check("roots 是 file://", "file://" in roots, roots)
        ping = _make_caller(cli, "ping")()
        check("ping 正常", ping == "ping_ok=True", ping)
        check("计数 server_requests", cli.server_requests >= 2,
              cli.server_requests)
    finally:
        cli.stop()


# ── 3. sampling/未知方法明确拒绝 ────────────────────
def t3_errors():
    print("[3] sampling/未知方法返回 JSON-RPC error")
    cli = _client()
    try:
        smp = _make_caller(cli, "sampling")()
        check("sampling 被拒", smp == "sampling_error=True", smp)
        unk = _make_caller(cli, "unknown")()
        check("未知方法被拒", unk == "unknown_error=True", unk)
    finally:
        cli.stop()


# ── 4. 注册路径也能用 ───────────────────────────────
def t4_registered():
    print("[4] register_mcp_tools 后经 registry 调用")
    cfg = {"mcp": {"enabled": True, "servers": [
        {"name": "sr", "command": sys.executable, "args": [_srv()]}]}}
    n, clients = register_mcp_tools(cfg, tool)
    try:
        out = execute("mcp_sr_roots", {}, _trusted=True)
        check("registry 调用 roots", "roots=1:file://" in out, out)
    finally:
        for c in clients:
            c.stop()


def main():
    print("[*] MCP server->client 请求（离线）")
    t1_caps()
    t2_roots_ping()
    t3_errors()
    t4_registered()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("MCP server->client 请求测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

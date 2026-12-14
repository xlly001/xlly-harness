# -*- coding: utf-8 -*-
"""MCP Resources 客户端能力回归（2026-11-03）。

口径
----
· server 在 initialize 声明 `capabilities.resources` 才注册两个只读工具：
  `mcp_<server>_resources`（列 uri/name/mimeType）与
  `mcp_<server>_read_resource`（uri -> 文本）；
· 读取有上限（8000 字符）：超长截断并标注；二进制 blob **只报大小不展开**；
· 未声明 resources 的 server 不注册这两个工具（旧 server 行为不变）；
· 缺 uri / 未知 uri 返回可读 `[MCP 错误]`，不抛崩溃。
假 server 用标准库，自带 resources/list + resources/read（文本/超长/二进制/未知）。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-mcpres-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.mcp.stdio import MCPStdioClient  # noqa: E402
from xlly_harness.mcp.tools import register_mcp_tools  # noqa: E402
from xlly_harness.tools.registry import TOOL_MAP, execute, tool  # noqa: E402

FAILS = []

FAKE_RES = r'''# -*- coding: utf-8 -*-
import json, sys
sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
TOOLS = [{"name": "echo", "description": "echo",
          "inputSchema": {"type": "object", "properties": {}}}]
RES = [
    {"uri": "file:///a.txt", "name": "A", "mimeType": "text/plain"},
    {"uri": "file:///big.txt", "name": "Big", "mimeType": "text/plain"},
    {"uri": "file:///bin.dat", "name": "Bin", "mimeType": "application/octet-stream"},
]
def write(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    m = json.loads(line)
    meth, mid = m.get("method"), m.get("id")
    if meth == "initialize":
        write({"jsonrpc": "2.0", "id": mid,
               "result": {"protocolVersion": "2024-11-05",
                          "capabilities": {"tools": {}, "resources": {}},
                          "serverInfo": {"name": "fakres", "version": "1"}}})
    elif meth == "notifications/initialized":
        pass
    elif meth == "tools/list":
        write({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
    elif meth == "resources/list":
        write({"jsonrpc": "2.0", "id": mid, "result": {"resources": RES}})
    elif meth == "resources/read":
        uri = (m.get("params") or {}).get("uri")
        if uri == "file:///a.txt":
            c = [{"uri": uri, "mimeType": "text/plain", "text": "hello"}]
        elif uri == "file:///big.txt":
            c = [{"uri": uri, "mimeType": "text/plain", "text": "x" * 9000}]
        elif uri == "file:///bin.dat":
            c = [{"uri": uri, "mimeType": "application/octet-stream", "blob": "AAEC"}]
        else:
            write({"jsonrpc": "2.0", "id": mid,
                   "error": {"code": -32602, "message": "unknown uri"}})
            continue
        write({"jsonrpc": "2.0", "id": mid, "result": {"contents": c}})
'''

FAKE_NORES = r'''# -*- coding: utf-8 -*-
import json, sys
sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
def write(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n"); sys.stdout.flush()
for line in sys.stdin:
    line = line.strip()
    if not line: continue
    m = json.loads(line); meth, mid = m.get("method"), m.get("id")
    if meth == "initialize":
        write({"jsonrpc": "2.0", "id": mid,
               "result": {"protocolVersion": "2024-11-05",
                          "capabilities": {"tools": {}},
                          "serverInfo": {"name": "nores", "version": "1"}}})
    elif meth == "notifications/initialized":
        pass
    elif meth == "tools/list":
        write({"jsonrpc": "2.0", "id": mid, "result": {"tools": [{"name": "echo", "inputSchema": {"type": "object"}}]}})
'''


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _srv(code, name):
    d = tempfile.mkdtemp(prefix="mcpres-")
    p = os.path.join(d, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(code)
    return p


def _reg(server, name):
    cfg = {"mcp": {"enabled": True, "servers": [
        {"name": name, "command": sys.executable, "args": [server]}]}}
    return register_mcp_tools(cfg, tool)


# ── 1. 客户端 methods + capabilities ────────────────
def t1_client():
    print("[1] client：capabilities.resources、list/read")
    p = _srv(FAKE_RES, "res.py")
    cli = MCPStdioClient("fakres", sys.executable, [p]).start()
    try:
        check("capabilities 含 resources",
              "resources" in (cli.capabilities or {}), cli.capabilities)
        rs = cli.list_resources()
        check("resources/list 3 个", len(rs) == 3, rs)
        check("read a.txt", (cli.read_resource("file:///a.txt")
                             .get("contents") or [{}])[0].get("text") == "hello")
    finally:
        cli.stop()


# ── 2. 注册两个只读工具并调用 ───────────────────────
def t2_tools():
    print("[2] 注册 resources/read_resource 工具：列/读/截断/二进制/未知 uri")
    p = _srv(FAKE_RES, "res.py")
    n, clients = _reg(p, "fakres")
    try:
        check("注册数量 >=2", n >= 2, n)
        check("resources 工具已注册", "mcp_fakres_resources" in TOOL_MAP)
        check("read_resource 已注册", "mcp_fakres_read_resource" in TOOL_MAP)
        out = execute("mcp_fakres_resources", {}, _trusted=True)
        check("列表含 uri/name", "file:///a.txt" in out and "A" in out, out)
        check("列表含 mimeType", "text/plain" in out, out)
        r = execute("mcp_fakres_read_resource", {"uri": "file:///a.txt"},
                    _trusted=True)
        check("读到文本", r == "hello", r)
        big = execute("mcp_fakres_read_resource", {"uri": "file:///big.txt"},
                      _trusted=True)
        check("超长截断标注", "资源内容已截断" in big
              and len(big) <= 8000 + 40, len(big))
        b = execute("mcp_fakres_read_resource", {"uri": "file:///bin.dat"},
                    _trusted=True)
        check("二进制只报大小", "二进制资源" in b and "未展开" in b, b)
        miss = execute("mcp_fakres_read_resource", {}, _trusted=True)
        check("缺 uri 报错", miss.startswith("[MCP 错误]") and "uri" in miss, miss)
        bad = execute("mcp_fakres_read_resource", {"uri": "file:///nope"},
                      _trusted=True)
        check("未知 uri 报错", bad.startswith("[MCP 错误]"), bad)
    finally:
        for c in clients:
            c.stop()


# ── 3. 未声明 resources 不注册 ───────────────────────
def t3_nores():
    print("[3] 未声明 resources 的 server 不注册资源工具")
    p = _srv(FAKE_NORES, "nores.py")
    n, clients = _reg(p, "nores")
    try:
        check("仍注册普通工具", n == 1, n)
        check("无 resources 工具",
              "mcp_nores_resources" not in TOOL_MAP
              and "mcp_nores_read_resource" not in TOOL_MAP)
    finally:
        for c in clients:
            c.stop()


def main():
    print("[*] MCP Resources 客户端能力（离线）")
    t1_client()
    t2_tools()
    t3_nores()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("MCP Resources 客户端能力测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

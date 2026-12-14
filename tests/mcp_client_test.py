# -*- coding: utf-8 -*-
"""MCP 客户端（外部 server -> 本地工具）回归。

口径
----
· 握手：initialize -> notifications/initialized -> tools/list；
· tools/call：正常结果拼文本、isError 结果带 `[MCP 错误]` 前缀；
· 超时如实抛 TimeoutError；进程死掉要**快速失败**（RuntimeError），不能等满超时；
· register_mcp_tools：按配置注册 `mcp_<server>_<tool>`，调用走 registry；
  enabled=false / 没 servers 时返回 0，不启动任何子进程；
· UTF-8 中文参数不被 Windows 本地编码破坏；stop() 后进程退出。
不依赖第三方库（假 server 用标准库实现）。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-mcpcli-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.mcp import client as MC  # noqa: E402
from xlly_harness.mcp.stdio import MCPStdioClient  # noqa: E402
from xlly_harness.mcp.tools import _make_caller, register_mcp_tools  # noqa: E402
from xlly_harness.tools.registry import TOOL_MAP, execute, tool  # noqa: E402

FAILS = []

FAKE = r'''# -*- coding: utf-8 -*-
import json, sys, time
sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
TOOLS = [
    {"name": "echo", "description": "echo text",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}},
                     "required": ["text"]}},
    {"name": "boom", "description": "always error", "inputSchema": {"type": "object"}},
    {"name": "slow", "description": "sleep", "inputSchema": {"type": "object"}},
    {"name": "die", "description": "exit process", "inputSchema": {"type": "object"}},
]

def write(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        msg = json.loads(line)
    except Exception:
        continue
    m, mid = msg.get("method"), msg.get("id")
    if m == "initialize":
        write({"jsonrpc": "2.0", "id": mid,
               "result": {"protocolVersion": "2024-11-05",
                          "capabilities": {"tools": {}},
                          "serverInfo": {"name": "fake", "version": "1.0"}}})
    elif m == "notifications/initialized":
        pass
    elif m == "tools/list":
        write({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
    elif m == "tools/call":
        name = (msg.get("params") or {}).get("name")
        args = (msg.get("params") or {}).get("arguments") or {}
        if name == "echo":
            write({"jsonrpc": "2.0", "id": mid,
                   "result": {"content": [{"type": "text",
                                           "text": "echo:" + str(args.get("text", ""))}],
                              "isError": False}})
        elif name == "boom":
            write({"jsonrpc": "2.0", "id": mid,
                   "result": {"content": [{"type": "text", "text": "boom!"}],
                              "isError": True}})
        elif name == "slow":
            time.sleep(5)
            write({"jsonrpc": "2.0", "id": mid,
                   "result": {"content": [{"type": "text", "text": "late"}]}})
        elif name == "die":
            sys.exit(0)
        else:
            write({"jsonrpc": "2.0", "id": mid,
                   "error": {"code": -32601, "message": "unknown tool"}})
    elif m == "shutdown":
        write({"jsonrpc": "2.0", "id": mid, "result": {}})
        break
'''


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _fake_server():
    d = tempfile.mkdtemp(prefix="mcpsrv-")
    p = os.path.join(d, "fake_server.py")
    with open(p, "w", encoding="utf-8") as f:
        f.write(FAKE)
    return p


def _client(name="fakeclient"):
    cli = MCPStdioClient(name, sys.executable, [_fake_server()])
    return cli.start()


# ── 1. 握手 / tools/list ─────────────────────────────
def t1_handshake():
    print("[1] 握手：serverInfo / tools/list")
    cli = _client()
    try:
        check("serverInfo 名字", cli.server_info.get("name") == "fake",
              cli.server_info)
        names = [t.get("name") for t in cli.tools]
        check("tools/list 四个", set(names) == {"echo", "boom", "slow", "die"},
              names)
    finally:
        cli.stop()
    check("stop 后进程退出", cli.proc.poll() is not None, cli.proc.poll())


# ── 2. 调用 / 错误 / 中文 ────────────────────────────
def t2_call():
    print("[2] tools/call：正常文本、isError 前缀、未知工具报错")
    cli = _client()
    try:
        r = cli.call_tool("echo", {"text": "你好 MCP"})
        content = r.get("content") or []
        check("echo 返回内容", content and "echo:你好 MCP" in content[0]["text"],
              r)
        fn = _make_caller(cli, "echo")
        check("caller 拼文本", fn(text="hi") == "echo:hi", fn(text="hi"))
        boom = _make_caller(cli, "boom")
        check("isError 带前缀", boom().startswith("[MCP 错误]"), boom())
        try:
            cli.call_tool("nope", {})
            check("未知工具抛错", False)
        except RuntimeError as e:
            check("未知工具抛错", "MCP" in str(e), e)
    finally:
        cli.stop()


# ── 3. 超时 / 进程死掉快速失败 ───────────────────────
def t3_timeout_dead():
    print("[3] 超时抛 TimeoutError；进程死掉快速抛 RuntimeError")
    cli = _client()
    try:
        try:
            cli.call_tool("slow", {}, timeout=1)
            check("慢工具超时", False)
        except TimeoutError:
            check("慢工具超时", True)
    finally:
        cli.stop()
    # die 用新连接：上一个连接里 slow 还在 server 里 sleep，会挡住 die 的响应
    cli2 = _client()
    try:
        t0 = __import__("time").time()
        try:
            cli2.call_tool("die", {}, timeout=10)
            check("进程死掉抛错", False)
        except RuntimeError as e:
            dt = __import__("time").time() - t0
            check("进程死掉抛错", "断开" in str(e), e)
            check("快速失败（<3s，不干等 10s）", dt < 3.0, dt)
    finally:
        cli2.stop()


# ── 4. register_mcp_tools / load_servers ─────────────
def t4_register():
    print("[4] 注册外部工具：mcp_<server>_<tool> 进 registry；开关关闭不启动")
    srv = _fake_server()
    cfg = {"mcp": {"enabled": True,
                   "servers": [{"name": "fakeclient", "command": sys.executable,
                                "args": [srv]}]}}
    n, clients = register_mcp_tools(cfg, tool)
    try:
        check("注册数量 > 0", n > 0, n)
        check("echo 工具已注册", "mcp_fakeclient_echo" in TOOL_MAP,
              "mcp_fakeclient_echo")
        out = execute("mcp_fakeclient_echo", {"text": "注册调用"},
                      _trusted=True)
        check("registry 能调用", "echo:注册调用" in out, out[:120])
    finally:
        for c in clients:
            c.stop()
    n2, cl2 = register_mcp_tools({"mcp": {"enabled": False}}, tool)
    check("enabled=false 不注册", n2 == 0 and cl2 == [], (n2, cl2))
    n3, cl3 = register_mcp_tools({"mcp": {"enabled": True, "servers": []}}, tool)
    check("无 servers 不注册", n3 == 0 and cl3 == [], (n3, cl3))
    check("load_servers 关闭返回空", MC.load_servers({"mcp": {}}) == [])
    _sv = MC.load_servers({"mcp": {"enabled": True, "servers": [{"name": "x"}]}})
    check("load_servers 打开返回列表",
          [(s.get("name"), s.get("source")) for s in _sv]
          == [("x", "global")], _sv)


def main():
    print("[*] MCP 客户端（外部 server -> 本地工具，离线）")
    t1_handshake()
    t2_call()
    t3_timeout_dead()
    t4_register()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("MCP 客户端测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

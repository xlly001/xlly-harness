# -*- coding: utf-8 -*-
"""MCP 客户端断连重连回归（2026-11-03）。

口径
----
· 只有「连接已断开」触发重连；超时等业务错误**不重启**（重启会丢 server 状态）；
· 重连后重试**一次**：成功返回结果；再失败返回 `[MCP 错误] 重连后仍失败（不再重试）`；
· 重连本身失败 -> `[MCP 错误] …（已尝试重连 1 次，重连失败：…）`，不无限循环；
· `restart()` 清旧进程/队列/工具缓存后重新握手，tools/list 重新拉取；
· 边界：stdio 重连会丢 server 内部状态（文档写清，不承诺状态恢复）。
假 server：首次启动在 tools/call 时直接退出（模拟崩溃），第二次启动正常服务。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-mcprc-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.mcp.stdio import MCPStdioClient  # noqa: E402
from xlly_harness.mcp.tools import _make_caller  # noqa: E402

FAILS = []

FAKE = r'''# -*- coding: utf-8 -*-
import json, os, sys
sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
state = os.environ.get("FAKE_STATE", "")
runs = 0
if state and os.path.exists(state):
    runs = len([x for x in open(state, encoding="utf-8").read().splitlines() if x.strip()])
if state:
    with open(state, "a", encoding="utf-8") as f:
        f.write("%d\n" % os.getpid())
first = runs == 0
TOOLS = [{"name": "echo", "description": "echo",
          "inputSchema": {"type": "object",
                          "properties": {"text": {"type": "string"}},
                          "required": ["text"]}}]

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
                          "serverInfo": {"name": "fake", "version": "1"}}})
    elif m == "notifications/initialized":
        pass
    elif m == "tools/list":
        write({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
    elif m == "tools/call":
        if first:
            sys.exit(0)          # 首次启动：模拟工具调用时进程崩溃
        args = (msg.get("params") or {}).get("arguments") or {}
        write({"jsonrpc": "2.0", "id": mid,
               "result": {"content": [{"type": "text",
                                       "text": "echo:" + str(args.get("text", ""))}],
                          "isError": False}})
'''


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _server():
    d = tempfile.mkdtemp(prefix="mcprc-srv-")
    p = os.path.join(d, "fake.py")
    with open(p, "w", encoding="utf-8") as f:
        f.write(FAKE)
    return p


def _new_client(state):
    return MCPStdioClient("fake", sys.executable, [_server()],
                          env={"FAKE_STATE": state}).start()


# ── 1. 崩溃 -> 自动重连 -> 重试成功 ─────────────────
def t1_reconnect():
    print("[1] 首次调用崩溃 -> 自动重连 1 次 -> 重试成功")
    state = os.path.join(tempfile.mkdtemp(prefix="mcprc-st-"), "starts.txt")
    cli = _new_client(state)
    try:
        caller = _make_caller(cli, "echo")
        out = caller(text="重生")
        check("重连后返回结果", out == "echo:重生", out)
        check("server 启动了 2 次",
              len([x for x in open(state, encoding="utf-8") if x.strip()]) == 2,
              open(state, encoding="utf-8").read())
        check("重连后 tools 重新拉取", [t["name"] for t in cli.tools] == ["echo"],
              cli.tools)
    finally:
        cli.stop()


# ── 2. 重连失败 / 重试仍失败 / 不无限循环 ───────────
class _Stub:
    def __init__(self, restart_raises=False, always_dead=False):
        self.calls = 0
        self.restarts = 0
        self.restart_raises = restart_raises
        self.always_dead = always_dead

    def call_tool(self, name, args, timeout=60):
        self.calls += 1
        raise RuntimeError("MCP 连接已断开（server=fake）")

    def restart(self):
        self.restarts += 1
        if self.restart_raises:
            raise RuntimeError("启动失败")
        return self


class _TimeoutStub(_Stub):
    def call_tool(self, name, args, timeout=60):
        self.calls += 1
        raise TimeoutError("tools/call 超时（1s）")


def t2_guards():
    print("[2] 重连失败 / 重试仍失败 / 超时不重连 / 不无限循环")
    s1 = _Stub(restart_raises=True)
    out1 = _make_caller(s1, "echo")(text="x")
    check("重连失败有明确文案",
          out1.startswith("[MCP 错误]") and "重连失败" in out1, out1)
    check("重连失败只尝试 1 次", s1.restarts == 1, s1.restarts)

    s2 = _Stub()
    out2 = _make_caller(s2, "echo")(text="x")
    check("重试仍失败不循环",
          "重连后仍失败" in out2 and s2.calls == 2, (out2, s2.calls))

    s3 = _TimeoutStub()
    out3 = _make_caller(s3, "echo")(text="x")
    check("超时不触发重连", s3.restarts == 0 and "超时" in out3,
          (s3.restarts, out3))


# ── 3. restart() 独立可用 ────────────────────────────
def t3_restart_direct():
    print("[3] restart()：stop 后原地重启，重新握手")
    state = os.path.join(tempfile.mkdtemp(prefix="mcprc-st2-"), "starts.txt")
    cli = _new_client(state)
    try:
        first_tools = [t["name"] for t in cli.tools]
        cli.stop()
        cli.restart()
        check("restart 后 tools 恢复", [t["name"] for t in cli.tools] == first_tools,
              cli.tools)
        out = _make_caller(cli, "echo")(text="direct")
        check("restart 后可调用", out == "echo:direct", out)
    finally:
        cli.stop()


def main():
    print("[*] MCP 断连重连（离线）")
    t1_reconnect()
    t2_guards()
    t3_restart_direct()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("MCP 断连重连测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

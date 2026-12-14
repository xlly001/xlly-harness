# -*- coding: utf-8 -*-
"""MCP Prompts 双向回归（2026-11-03）。

方向一（客户端）：外部 server 声明 `capabilities.prompts` 才注册
`mcp_<server>_prompts` / `mcp_<server>_get_prompt`；列表/取模板/参数校验/超长截断。

方向二（服务端）：`xlly-mcp` 把本机技能库暴露成 MCP prompts ——
`prompts/list` 列技能（name/description），`prompts/get` 返回技能正文；
未知模板明确报错。

未声明 prompts 的 server 不注册提示模板工具（旧行为不变）。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-mcppr-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.mcp import server as S  # noqa: E402
from xlly_harness.mcp.tools import register_mcp_tools  # noqa: E402
from xlly_harness.skills import store as SK  # noqa: E402
from xlly_harness.tools.registry import TOOL_MAP, execute, tool  # noqa: E402

FAILS = []

FAKE = r'''# -*- coding: utf-8 -*-
import json, sys
sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")
PROMPTS = [{"name": "hello", "description": "打招呼模板",
            "arguments": [{"name": "who", "description": "对象"}]}]
def write(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n"); sys.stdout.flush()
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    m = json.loads(line)
    meth, mid = m.get("method"), m.get("id")
    if meth == "initialize":
        write({"jsonrpc": "2.0", "id": mid,
               "result": {"protocolVersion": "2024-11-05",
                          "capabilities": {"tools": {}, "prompts": {}},
                          "serverInfo": {"name": "fakpr", "version": "1"}}})
    elif meth == "notifications/initialized":
        pass
    elif meth == "tools/list":
        write({"jsonrpc": "2.0", "id": mid,
               "result": {"tools": [{"name": "echo", "inputSchema": {"type": "object"}}]}})
    elif meth == "prompts/list":
        write({"jsonrpc": "2.0", "id": mid, "result": {"prompts": PROMPTS}})
    elif meth == "prompts/get":
        name = (m.get("params") or {}).get("name")
        if name == "hello":
            write({"jsonrpc": "2.0", "id": mid,
                   "result": {"description": "打招呼模板",
                              "messages": [{"role": "user",
                                            "content": {"type": "text",
                                                        "text": "你好，" + str((m.get("params") or {}).get("arguments", {}).get("who", "朋友"))}}]}})
        else:
            write({"jsonrpc": "2.0", "id": mid,
                   "error": {"code": -32602, "message": "unknown prompt"}})
'''

FAKE_NOPR = r'''# -*- coding: utf-8 -*-
import json, sys
sys.stdin.reconfigure(encoding="utf-8"); sys.stdout.reconfigure(encoding="utf-8")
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
                          "serverInfo": {"name": "nopr", "version": "1"}}})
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
    d = tempfile.mkdtemp(prefix="mcppr-")
    p = os.path.join(d, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(code)
    return p


def _reg(server, name):
    cfg = {"mcp": {"enabled": True, "servers": [
        {"name": name, "command": sys.executable, "args": [server]}]}}
    return register_mcp_tools(cfg, tool)


# ── 1. 客户端 prompts ────────────────────────────────
def t1_client():
    print("[1] 客户端：声明 prompts -> 注册两工具，列表/取模板/参数校验")
    p = _srv(FAKE, "pr.py")
    n, clients = _reg(p, "fakpr")
    try:
        check("注册数量 >=3", n >= 3, n)
        check("prompts 工具已注册", "mcp_fakpr_prompts" in TOOL_MAP)
        check("get_prompt 已注册", "mcp_fakpr_get_prompt" in TOOL_MAP)
        out = execute("mcp_fakpr_prompts", {}, _trusted=True)
        check("列表含 name/desc", "hello" in out and "打招呼模板" in out, out)
        check("列表含参数名", "who" in out, out)
        got = execute("mcp_fakpr_get_prompt",
                      {"name": "hello", "arguments": {"who": "桌宠"}},
                      _trusted=True)
        check("取模板渲染参数", "你好，桌宠" in got and "[user]" in got, got)
        miss = execute("mcp_fakpr_get_prompt", {}, _trusted=True)
        check("缺 name 报错", miss.startswith("[MCP 错误]"), miss)
        bad = execute("mcp_fakpr_get_prompt",
                      {"name": "hello", "arguments": "not-dict"},
                      _trusted=True)
        check("arguments 类型错报错", bad.startswith("[MCP 错误]"), bad)
        unknown = execute("mcp_fakpr_get_prompt", {"name": "nope"},
                          _trusted=True)
        check("未知模板报错", unknown.startswith("[MCP 错误]"), unknown)
    finally:
        for c in clients:
            c.stop()


# ── 2. 未声明 prompts 不注册 ─────────────────────────
def t2_nopr():
    print("[2] 未声明 prompts 的 server 不注册提示工具")
    p = _srv(FAKE_NOPR, "nopr.py")
    n, clients = _reg(p, "nopr")
    try:
        check("只注册普通工具", n == 1, n)
        check("无 prompts 工具",
              "mcp_nopr_prompts" not in TOOL_MAP
              and "mcp_nopr_get_prompt" not in TOOL_MAP)
    finally:
        for c in clients:
            c.stop()


# ── 3. 服务端：技能库 -> prompts ─────────────────────
def t3_server():
    print("[3] 服务端：prompts/list 列技能；prompts/get 返回正文；未知报错")
    ok, why = SK.save_skill("demo_prompt", "演示提示模板",
                            "第一步：读代码。\n第二步：跑测试。", tags=["demo"])
    check("（前置）技能保存成功", ok, why)
    lst = S.handle_request("prompts/list", {})
    names = [x.get("name") for x in lst.get("prompts") or []]
    check("prompts/list 含技能", "demo_prompt" in names, names)
    desc = [x.get("description") for x in lst.get("prompts") or []
            if x.get("name") == "demo_prompt"]
    check("带 description", desc and "演示" in desc[0], desc)
    got = S.handle_request("prompts/get", {"name": "demo_prompt"})
    text = got["messages"][0]["content"]["text"]
    check("prompts/get 返回正文", "第一步" in text and "跑测试" in text, text)
    try:
        S.handle_request("prompts/get", {"name": "no-such-prompt"})
        check("未知模板抛错", False)
    except ValueError as e:
        check("未知模板抛错", "未知提示模板" in str(e), e)
    caps = S.handle_request("initialize", {})["capabilities"]
    check("initialize 声明 prompts 能力", "prompts" in caps, caps)


def main():
    print("[*] MCP Prompts 双向（离线）")
    t1_client()
    t2_nopr()
    t3_server()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("MCP Prompts 双向测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

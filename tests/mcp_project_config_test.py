# -*- coding: utf-8 -*-
"""项目级 MCP 配置 + 工具名消毒回归（2026-11-03）。

安全口径
--------
· `.mcp.json` 默认**不读**；只有 `XLLY_MCP_PROJECT=1` 或显式
  `XLLY_MCP_CONFIG=<path>` 才读，且仍受 mcp.enabled 总开关约束；
· 坏 JSON / 超过 1MB / 形状不对 -> 只退回全局配置（不崩、不执行）；
· 合并：同名项目覆盖全局，新名字追加（source 标记 global/project）。

命名口径
--------
· server/工具名里的空格、标点 -> `_`，去掉首尾 `_`；
· 两个 server 消毒后撞名 -> 后注册的跳过并记日志（不覆盖已有工具）。
"""
import json
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-mcppj-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.mcp import client as MC  # noqa: E402
from xlly_harness.mcp.tools import _safe_name, register_mcp_tools  # noqa: E402
from xlly_harness.tools.registry import TOOL_MAP, execute, tool  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _fake(code, name):
    d = tempfile.mkdtemp(prefix="mcppj-")
    p = os.path.join(d, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(code)
    return p


def _env(pairs, fn):
    old = {k: os.environ.get(k) for k in pairs}
    old_cwd = os.getcwd()
    try:
        for k, v in pairs.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return fn()
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        os.chdir(old_cwd)


def _project_dir(files):
    d = tempfile.mkdtemp(prefix="mcppj-proj-")
    for rel, content in files.items():
        p = os.path.join(d, rel)
        os.makedirs(os.path.dirname(p) or d, exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(content)
    return d


GLOBAL = {"mcp": {"enabled": True,
                  "servers": [{"name": "g1", "command": "python"},
                              {"name": "same", "command": "python"}]}}


# ── 1. 默认不读 / opt-in 才读 ────────────────────────
def t1_optin():
    print("[1] 项目 .mcp.json：默认不读；XLLY_MCP_PROJECT=1 才读")
    proj = _project_dir({".mcp.json": json.dumps({
        "mcpServers": {"p1": {"command": "python"},
                       "same": {"command": "python", "args": ["-x"]}}})})
    os.chdir(proj)
    off = _env({"XLLY_MCP_PROJECT": None, "XLLY_MCP_CONFIG": None},
               lambda: MC.load_servers(GLOBAL))
    check("默认忽略项目文件", [s["name"] for s in off] == ["g1", "same"], off)
    check("默认 source=global", all(s.get("source") == "global" for s in off), off)

    on = _env({"XLLY_MCP_PROJECT": "1", "XLLY_MCP_CONFIG": None},
              lambda: MC.load_servers(GLOBAL))
    names = [s["name"] for s in on]
    check("opt-in 后追加 p1", "p1" in names, names)
    check("同名项目覆盖全局", len([s for s in on if s["name"] == "same"]) == 1
          and [s for s in on if s["name"] == "same"][0].get("source") == "project",
          [s for s in on if s["name"] == "same"])
    check("未同名项保持 global",
          [s for s in on if s["name"] == "g1"][0]["source"] == "global")

    explicit = _env({"XLLY_MCP_PROJECT": None,
                     "XLLY_MCP_CONFIG": os.path.join(proj, ".mcp.json")},
                    lambda: MC.load_servers(GLOBAL))
    check("XLLY_MCP_CONFIG 显式路径生效",
          any(s["name"] == "p1" for s in explicit), explicit)


# ── 2. 坏 JSON / 超限 / enabled 关 ──────────────────
def t2_guards():
    print("[2] 坏 JSON / 超 1MB / mcp.enabled=false")
    proj = _project_dir({".mcp.json": "{ not json"})
    os.chdir(proj)
    bad = _env({"XLLY_MCP_PROJECT": "1", "XLLY_MCP_CONFIG": None},
               lambda: MC.load_servers(GLOBAL))
    check("坏 JSON 退回全局", [s["name"] for s in bad] == ["g1", "same"], bad)

    big = _project_dir({".mcp.json": json.dumps({"mcpServers": {}})
                        + " " * (1 << 20)})
    os.chdir(big)
    big_out = _env({"XLLY_MCP_PROJECT": "1", "XLLY_MCP_CONFIG": None},
                   lambda: MC.load_servers(GLOBAL))
    check("超 1MB 忽略", [s["name"] for s in big_out] == ["g1", "same"], big_out)

    disabled = {"mcp": {"enabled": False, "servers": [{"name": "g1"}]}}
    os.chdir(proj)
    d = _env({"XLLY_MCP_PROJECT": "1", "XLLY_MCP_CONFIG": None},
             lambda: MC.load_servers(disabled))
    check("enabled=false 不读项目", d == [], d)


# ── 3. 名字消毒 + 冲突跳过 ───────────────────────────
def t3_names():
    print("[3] 工具名消毒；消毒后撞名跳过不覆盖")
    check("空格/标点变下划线",
          _safe_name("my server!") == "my_server", _safe_name("my server!"))
    check("首尾下划线去掉", _safe_name("__a b__") == "a_b", _safe_name("__a b__"))
    check("空名兜底", _safe_name("!!!") == "mcp", _safe_name("!!!"))

    srv = _fake(
        "import json,sys\n"
        "sys.stdin.reconfigure(encoding='utf-8')\n"
        "sys.stdout.reconfigure(encoding='utf-8')\n"
        "T=[{'name':'echo','inputSchema':{'type':'object'}}]\n"
        "for line in sys.stdin:\n"
        "    m=json.loads(line); mid=m.get('id'); meth=m.get('method')\n"
        "    if meth=='initialize':\n"
        "        print(json.dumps({'jsonrpc':'2.0','id':mid,'result':"
        "{'protocolVersion':'2024-11-05','capabilities':{},"
        "'serverInfo':{'name':'x'}}}),flush=True)\n"
        "    elif meth=='tools/list':\n"
        "        print(json.dumps({'jsonrpc':'2.0','id':mid,"
        "'result':{'tools':T}}),flush=True)\n"
        "    elif meth=='tools/call':\n"
        "        print(json.dumps({'jsonrpc':'2.0','id':mid,'result':"
        "{'content':[{'type':'text','text':'ok'}]}}),flush=True)\n",
        "s.py")
    cfg = {"mcp": {"enabled": True, "servers": [
        {"name": "my server!", "command": sys.executable, "args": [srv]},
        {"name": "my-server", "command": sys.executable, "args": [srv]}]}}
    saved = list(__import__("xlly_harness.mcp.tools", fromlist=["x"])._CLIENTS)
    try:
        n, clients = register_mcp_tools(cfg, tool)
        check("消毒后工具名合法",
              "mcp_my_server_echo" in TOOL_MAP, list(TOOL_MAP)[:5])
        check("同名 server 第二个跳过（只注册 1 个）", n == 1, n)
        out = execute("mcp_my_server_echo", {}, _trusted=True)
        check("消毒后的工具可调用", out == "ok", out)
    finally:
        for c in clients:
            c.stop()
        import xlly_harness.mcp.tools as _mt
        _mt._CLIENTS.clear()
        _mt._CLIENTS.extend(saved)


def main():
    print("[*] 项目级 MCP 配置 + 工具名消毒（离线）")
    t1_optin()
    t2_guards()
    t3_names()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("项目级 MCP 配置 + 工具名消毒测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

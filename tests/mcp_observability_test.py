# -*- coding: utf-8 -*-
"""MCP 可观测/自检回归（2026-11-03）。

口径
----
· `mcp.tools.mcp_status()`：未注册时 enabled=false；注册后给 servers/tools/
  connected/names/allowlist（不含敏感信息）；allowlist 由 XLLY_MCP_ALLOW 反映；
· `mcp.doctor.check_mcp()`：不启动子进程 —— disabled 如实说、缺 command/
  command 不存在/name 重复/args/env 类型错逐条给出；正常配置 ok；
· `/v1/status.runtime.mcp`：status 块里出现 mcp 且字段齐全；
· TUI 状态面板 `_mcp_note`：未上报/未启用/连接摘要三态。
"""
import os
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-mcpobs-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.mcp import doctor as MD  # noqa: E402
from xlly_harness.mcp import tools as MT  # noqa: E402
from xlly_harness.tools.registry import tool  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _env(value, fn):
    old = os.environ.get("XLLY_MCP_ALLOW")
    try:
        if value is None:
            os.environ.pop("XLLY_MCP_ALLOW", None)
        else:
            os.environ["XLLY_MCP_ALLOW"] = value
        return fn()
    finally:
        if old is None:
            os.environ.pop("XLLY_MCP_ALLOW", None)
        else:
            os.environ["XLLY_MCP_ALLOW"] = old


class _FakeCli:
    def __init__(self, name="fake", ntools=2, dead=False):
        self.name = name
        self.tools = [{"name": "t%d" % i} for i in range(ntools)]
        self._dead = dead


# ── 1. mcp_status ────────────────────────────────────
def t1_status():
    print("[1] mcp_status：未注册 / 注册后 / allowlist 反映")
    saved = list(MT._CLIENTS)
    try:
        MT._CLIENTS.clear()
        s0 = MT.mcp_status()
        check("未注册 enabled=false", s0["enabled"] is False, s0)
        check("未注册计数为 0",
              s0["servers"] == 0 and s0["tools"] == 0, s0)
        MT._CLIENTS.extend([_FakeCli("a", 3), _FakeCli("b", 1, dead=True)])
        s1 = MT.mcp_status()
        check("注册后 servers=2", s1["servers"] == 2, s1)
        check("工具数累加", s1["tools"] == 4, s1)
        check("connected 排除 dead", s1["connected"] == 1, s1)
        check("names 列出", s1["names"] == ["a", "b"], s1)
        check("allowlist 关", _env(None, MT.mcp_status)["allowlist"] is False)
        check("allowlist 开", _env("read_*", MT.mcp_status)["allowlist"] is True)
    finally:
        MT._CLIENTS.clear()
        MT._CLIENTS.extend(saved)


# ── 2. doctor 配置自检 ───────────────────────────────
def t2_doctor():
    print("[2] check_mcp：disabled / 正常 / 缺 command / 不存在 / 重复 / 坏类型")
    d = MD.check_mcp({"mcp": {}})
    check("disabled 如实说", d[0]["ok"] is True and "未启用" in d[0]["detail"], d)

    good = {"mcp": {"enabled": True,
                    "servers": [{"name": "s1", "command": sys.executable}]}}
    d2 = MD.check_mcp(good)
    check("正常配置 ok", d2[0]["ok"] is True and "server 1 个" in d2[0]["detail"],
          d2)

    missing = {"mcp": {"enabled": True, "servers": [{"name": "s1"}]}}
    d3 = MD.check_mcp(missing)
    check("缺 command fail", d3[0]["ok"] is False and "command" in d3[0]["detail"],
          d3)

    badcmd = {"mcp": {"enabled": True, "servers": [
        {"name": "s1", "command": "definitely-no-such-cmd-xyz"}]}}
    d4 = MD.check_mcp(badcmd)
    check("command 不存在 fail", d4[0]["ok"] is False
          and "不在 PATH" in d4[0]["detail"], d4)

    dup = {"mcp": {"enabled": True, "servers": [
        {"name": "s1", "command": sys.executable},
        {"name": "s1", "command": sys.executable}]}}
    d5 = MD.check_mcp(dup)
    check("name 重复 fail", d5[0]["ok"] is False
          and "重复" in d5[0]["detail"], d5)

    badtype = {"mcp": {"enabled": True, "servers": [
        {"name": "s1", "command": sys.executable,
         "args": "not-list", "env": "not-dict"}]}}
    d6 = MD.check_mcp(badtype)
    check("args/env 类型 fail", d6[0]["ok"] is False
          and "args" in d6[0]["detail"], d6)

    check("放行清单状态写进 detail",
          "放行清单 开" in _env("x", lambda: MD.check_mcp(good)[0]["detail"]),
          _env("x", lambda: MD.check_mcp(good)[0]["detail"]))


# ── 3. /v1/status 块 / TUI 摘要 ─────────────────────
def t3_status_block():
    print("[3] status.runtime.mcp 字段齐全；TUI _mcp_note 三态")
    from xlly_harness.server.routes_status import _runtime_block
    rt = _runtime_block()
    m = rt.get("mcp")
    check("runtime.mcp 存在", isinstance(m, dict), list(rt.keys()))
    if isinstance(m, dict):
        check("字段齐全",
              set(("enabled", "servers", "connected", "tools", "names",
                   "allowlist")) <= set(m), m)
    from xlly_harness.cli.tui_panels import _mcp_note
    check("未上报", _mcp_note({}) == "未上报", _mcp_note({}))
    check("未启用", _mcp_note({"mcp": {"enabled": False}}) == "未启用",
          _mcp_note({"mcp": {"enabled": False}}))
    note = _mcp_note({"mcp": {"enabled": True, "servers": 2, "tools": 5,
                              "allowlist": True}})
    check("连接摘要", note == "2 server / 5 工具 · 放行清单开", note)


# ── 4. 注册后 status 反映（用假 server 真连） ───────
def t4_register():
    print("[4] 真注册假 server 后 mcp_status 有数据")
    import json
    import subprocess
    srv = os.path.join(tempfile.mkdtemp(prefix="mcpsrv-"), "s.py")
    with open(srv, "w", encoding="utf-8") as f:
        f.write(
            "import json,sys\n"
            "sys.stdin.reconfigure(encoding='utf-8')\n"
            "sys.stdout.reconfigure(encoding='utf-8')\n"
            "T=[{'name':'echo','inputSchema':{'type':'object','properties':{}}}]\n"
            "for line in sys.stdin:\n"
            "    m=json.loads(line); mid=m.get('id'); meth=m.get('method')\n"
            "    if meth=='initialize':\n"
            "        print(json.dumps({'jsonrpc':'2.0','id':mid,'result':"
            "{'protocolVersion':'2024-11-05','capabilities':{},"
            "'serverInfo':{'name':'fake'}}}),flush=True)\n"
            "    elif meth=='tools/list':\n"
            "        print(json.dumps({'jsonrpc':'2.0','id':mid,"
            "'result':{'tools':T}}),flush=True)\n")
    cfg = {"mcp": {"enabled": True, "servers": [
        {"name": "obs", "command": sys.executable, "args": [srv]}]}}
    saved = list(MT._CLIENTS)
    try:
        MT._CLIENTS.clear()
        n, clients = MT.register_mcp_tools(cfg, tool)
        st = MT.mcp_status()
        check("注册后 status enabled", st["enabled"] is True, st)
        check("server 数 1", st["servers"] == 1, st)
        check("工具数 1", st["tools"] == 1, st)
        check("connected 1", st["connected"] == 1, st)
    finally:
        for c in clients:
            c.stop()
        MT._CLIENTS.clear()
        MT._CLIENTS.extend(saved)


def main():
    print("[*] MCP 可观测/自检（离线）")
    t1_status()
    t2_doctor()
    t3_status_block()
    t4_register()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("MCP 可观测/自检测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

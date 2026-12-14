# -*- coding: utf-8 -*-
"""R5 · MCP stdio 服务端 e2e（离线、不调模型、不联网）。

`tests/mcp_orchestrate_test.py` 已覆盖 `agent_orchestrate` 的登记与注入接线；
本套件只补它没覆盖的**协议面**：

1. initialize / tools/list / tools/call（未知工具）/ resources/list；
2. 真 stdio e2e：起 `python -m xlly_harness.mcp.server`，一次写入多条 JSON-RPC
   后关闭 stdin，断言响应齐全、**进程能正常退出**（EOF 不空转）。

运行：python tests/mcp_server_test.py
"""
import json
import os
import subprocess
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-mcp-test-")

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from xlly_harness import config_loader as CL  # noqa: E402
from xlly_harness import config as C  # noqa: E402

C.apply(CL.load())

from xlly_harness.mcp import server as MS  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


def t1_handlers():
    print("\n[R5.1] 处理器契约：initialize / tools / 未知工具 / resources")
    init = MS.handle_request("initialize", {})
    check("协议版本", init.get("protocolVersion") == "2024-11-05",
          init.get("protocolVersion"))
    check("serverInfo", init.get("serverInfo", {}).get("name") == "xlly",
          init.get("serverInfo"))

    try:
        from xlly_harness.tools import load_builtin
        load_builtin()
    except Exception as e:                                # noqa: BLE001
        check("内置工具可加载", False, e)
    tools = MS.handle_request("tools/list", {}).get("tools") or []
    names = {t.get("name") for t in tools if isinstance(t, dict)}
    for want in ("agent_run", "agent_recall", "agent_orchestrate"):
        check("tools/list 含 %s" % want, want in names, sorted(names)[:20])
    check("内置工具也在清单里", len(names) > 3, len(names))
    check("每个工具都有 inputSchema",
          all(isinstance(t.get("inputSchema"), dict) for t in tools),
          [t.get("name") for t in tools if not isinstance(t.get("inputSchema"), dict)])

    bad = MS.handle_request("tools/call", {"name": "no_such_tool",
                                           "arguments": {}})
    check("未知工具 isError", bad.get("isError") is True, bad)
    check("未知工具说明", "未知工具" in str(bad.get("content")), bad)

    res = MS.handle_request("resources/list", {}).get("resources") or []
    uris = {r.get("uri") for r in res if isinstance(r, dict)}
    check("4 个资源", len(uris) == 4, sorted(uris))
    check("含 sessions/memory", {"agent://sessions", "agent://memory"}
          <= uris, sorted(uris))


def t3_stdio_e2e():
    print("\n[R5.3] stdio e2e：一次写入 4 条请求，关 stdin 后进程正常退出")
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
    env["XLLY_DATA"] = os.path.join(os.environ["XLLY_DATA"], "stdio")
    os.makedirs(env["XLLY_DATA"], exist_ok=True)
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {"jsonrpc": "2.0", "id": 3, "method": "resources/list", "params": {}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
         "params": {"name": "no_such_tool", "arguments": {}}},
    ]
    payload = "\n".join(json.dumps(r, ensure_ascii=False)
                        for r in reqs) + "\n"
    try:
        p = subprocess.run(
            [sys.executable, "-m", "xlly_harness.mcp.server"],
            input=payload, capture_output=True, text=True, timeout=60,
            encoding="utf-8", errors="replace", cwd=ROOT, env=env)
    except subprocess.TimeoutExpired as e:
        check("stdio 进程按时退出（EOF 不空转）", False, e)
        return
    check("stdio 退出码 0", p.returncode == 0, p.returncode)
    lines = [ln for ln in (p.stdout or "").splitlines() if ln.strip()]
    parsed = []
    for ln in lines:
        try:
            parsed.append(json.loads(ln))
        except json.JSONDecodeError:
            check("stdout 只有 JSON-RPC", False, ln[:120])
            return
    ids = {m.get("id"): m for m in parsed if isinstance(m, dict)}
    check("4 条响应齐全", set(ids) == {1, 2, 3, 4}, sorted(ids))
    check("initialize 成功",
          (ids.get(1, {}).get("result") or {}).get("protocolVersion")
          == "2024-11-05", ids.get(1))
    tn = {t.get("name") for t in
          (ids.get(2, {}).get("result") or {}).get("tools", [])}
    check("stdio tools/list 含 agent_orchestrate",
          "agent_orchestrate" in tn, sorted(tn)[:20])
    rn = (ids.get(3, {}).get("result") or {}).get("resources") or []
    check("stdio resources 4 个", len(rn) == 4, len(rn))
    check("stdio 未知工具 isError",
          ((ids.get(4, {}).get("result") or {}).get("isError") is True),
          ids.get(4))


def main():
    t1_handlers()
    t3_stdio_e2e()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        return 1
    print("MCP stdio 契约测试全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

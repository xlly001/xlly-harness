# -*- coding: utf-8 -*-
"""MCP 服务端放行清单（XLLY_MCP_ALLOW）回归。

背景：`xlly-mcp` 的 stdio 服务此前把**本机全部工具**暴露给任何拉起它的
MCP 客户端（README 的已知边界）。本刀加放行清单：

  · 未设 / 空串 -> 全放行（旧行为不变，兼容）；
  · 设了（逗号/分号/空白分隔）-> 只放行精确名与 `前缀*` 通配，`*` = 全放行；
  · tools/list 过滤；tools/call 未放行返回 isError 文案；
  · 内部工具 agent_run/agent_recall/agent_orchestrate 同样受控（它们能间接
    调用全部工具，不能成为绕过口子）。

测试：解析/匹配单元 + tools/list 过滤 + tools/call 拒绝 + 真 stdio e2e
（设 XLLY_MCP_ALLOW，起 `python -m xlly_harness.mcp.server`，关 stdin 正常退出）。
"""
import json
import os
import subprocess
import sys
import tempfile

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-mcpal-")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.mcp import server as S  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _with_env(value, fn):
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


# ── 1. 解析 / 匹配 ───────────────────────────────────
def t1_parse():
    print("[1] 解析与匹配：空=全放行、精确、前缀*、*")
    check("未设置 -> None（全放行）",
          _with_env(None, S._allowlist) is None)
    check("空串 -> None", _with_env("", S._allowlist) is None)
    check("逗号分隔", _with_env("a,b", S._allowlist) == ["a", "b"],
          _with_env("a,b", S._allowlist))
    check("空白/分号分隔",
          _with_env("a b;c", S._allowlist) == ["a", "b", "c"],
          _with_env("a b;c", S._allowlist))
    check("未设时全部放行", _with_env(None, lambda: S._allowed("anything")))
    check("精确放行", _with_env("read_file,glob",
                                lambda: S._allowed("glob")))
    check("精确未列拒绝", not _with_env("read_file", lambda: S._allowed("glob")))
    check("前缀* 放行", _with_env("read_*", lambda: S._allowed("read_file")))
    check("前缀* 不放行别的",
          not _with_env("read_*", lambda: S._allowed("write_file")))
    check("* 全放行", _with_env("*", lambda: S._allowed("whatever")))
    check("内部工具也受控",
          not _with_env("read_*", lambda: S._allowed("agent_run")))


# ── 2. tools/list 过滤 / tools/call 拒绝 ─────────────
def t2_list_call():
    print("[2] tools/list 过滤；tools/call 未放行返回 isError")
    from xlly_harness.tools import load_builtin
    load_builtin()

    names = _with_env("read_*", lambda: [t["name"] for t in S._list_tools()])
    check("清单只含 read_*", names and all(n.startswith("read_")
                                           for n in names), names[:6])
    check("清单不含 agent_run", "agent_run" not in names, names[:6])
    check("清单不含 write_file", "write_file" not in names, names[:6])

    full = _with_env(None, lambda: [t["name"] for t in S._list_tools()])
    check("未设时含 agent_run", "agent_run" in full, full[:6])
    check("未设时含 write_file", "write_file" in full, full[:6])

    denied = _with_env("read_*", lambda: S._call_tool("write_file", {}))
    check("未放行调用 isError", denied.get("isError") is True, denied)
    check("未放行文案含清单", "XLLY_MCP_ALLOW" in denied["content"][0]["text"],
          denied["content"][0]["text"][:80])
    denied2 = _with_env("read_*", lambda: S._call_tool("agent_run", {}))
    check("内部工具也拒绝", denied2.get("isError") is True, denied2)


# ── 3. 真 stdio e2e ──────────────────────────────────
def t3_e2e():
    print("[3] stdio e2e：XLLY_MCP_ALLOW=agent_recall，关 stdin 正常退出")
    env = dict(os.environ)
    env["XLLY_MCP_ALLOW"] = "agent_recall"
    env["XLLY_DATA"] = os.environ["XLLY_DATA"]
    env["PYTHONIOENCODING"] = "utf-8"
    msgs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2024-11-05", "capabilities": {}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "agent_run", "arguments": {"text": "x"}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
         "params": {"name": "write_file", "arguments": {}}},
    ]
    payload = "".join(json.dumps(m, ensure_ascii=False) + "\n" for m in msgs)
    p = subprocess.run(
        [sys.executable, "-m", "xlly_harness.mcp.server"],
        input=payload, capture_output=True, text=True, encoding="utf-8",
        errors="replace", env=env, timeout=120, cwd=ROOT)
    check("e2e 退出码 0（关 stdin 不空转）", p.returncode == 0,
          (p.returncode, (p.stderr or "")[-200:]))
    outs = []
    for line in (p.stdout or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            outs.append(json.loads(line))
        except ValueError:
            continue
    by_id = {m.get("id"): m for m in outs if isinstance(m, dict)}
    tools = ((by_id.get(2) or {}).get("result") or {}).get("tools") or []
    names = [t.get("name") for t in tools]
    check("e2e 只暴露 agent_recall", names == ["agent_recall"], names)
    r3 = (by_id.get(3) or {}).get("result") or {}
    check("e2e agent_run 被拒",
          r3.get("isError") is True
          and "XLLY_MCP_ALLOW" in r3["content"][0]["text"], r3)
    r4 = (by_id.get(4) or {}).get("result") or {}
    check("e2e write_file 被拒", r4.get("isError") is True, r4)


def main():
    print("[*] MCP 服务端放行清单（XLLY_MCP_ALLOW，离线）")
    t1_parse()
    t2_list_call()
    t3_e2e()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("MCP 服务端放行清单测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

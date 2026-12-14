# -*- coding: utf-8 -*-
"""R5 MCP 薄适配：agent_orchestrate 工具登记 + 派发接线（离线，可注入假件）。

覆盖：
  · tools/list 含 agent_orchestrate，schema 必填 text；
  · tools/call 能派发到 _orchestrate（stdio handle_request 契约）；
  · _orchestrate 把自然语言任务交给 run_self_orchestrated，并能注入 planner/
    loop_runner/verifier（离线验证接线，不联网、不调真 LLM）。

运行：python tests/mcp_orchestrate_test.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import xlly_harness.mcp.server as S                         # noqa: E402
import xlly_harness.agent.self_orchestration as SO_MOD       # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


def _restore(mod, name, orig):
    if orig is None:
        if hasattr(mod, name):
            delattr(mod, name)
    else:
        setattr(mod, name, orig)


def main():
    print("R5 MCP 薄适配：agent_orchestrate")

    # 1) 工具登记：tools/list 含 agent_orchestrate，必填 text。
    lst = S.handle_request("tools/list", {}).get("tools", [])
    names = [t.get("name") for t in lst]
    check("tools/list 含 agent_orchestrate", "agent_orchestrate" in names, names)
    spec = next((t for t in lst if t.get("name") == "agent_orchestrate"), {})
    req = (spec.get("inputSchema") or {}).get("required", [])
    check("agent_orchestrate 必填 text", "text" in req, req)

    # 2) 派发接线（stdio handle_request 契约）：tools/call 命中适配器。
    orig = getattr(SO_MOD, "run_self_orchestrated", None)
    calls = {}

    def _fake_orch(goal, history=None, planner=None, loop_runner=None,
                   verifier_runner=None, workers=None, persist=True, **kw):
        calls["goal"] = goal
        return {"ok": True, "handled": True, "output": "ORCH-OK",
                "plan": {}, "steps": []}

    SO_MOD.run_self_orchestrated = _fake_orch
    try:
        resp = S.handle_request("tools/call", {
            "name": "agent_orchestrate",
            "arguments": {"text": "写个脚本", "session": "mcp"},
        })
        text = (resp.get("content") or [{}])[0].get("text", "")
        check("tools/call 派发到适配器", "ORCH-OK" in text, text)
        check("适配器收到 text 参数", calls.get("goal") == "写个脚本",
              calls.get("goal"))
    finally:
        _restore(SO_MOD, "run_self_orchestrated", orig)

    # 3) 注入式离线接线：planner/loop_runner/verifier 都被真正调用。
    orig2 = getattr(SO_MOD, "run_self_orchestrated", None)
    seen = {"planner": 0, "loop": 0, "verif": 0}

    def _fake_orch2(goal, history=None, planner=None, loop_runner=None,
                    verifier_runner=None, workers=None, persist=True, **kw):
        seen["planner"] += 1
        plan = planner(goal, "") if callable(planner) else {"steps": []}
        steps = plan.get("steps") or []
        for s in steps:
            seen["loop"] += 1
            s["result"] = loop_runner(s.get("task", ""), history or [])
            seen["verif"] += 1
            s["status"] = "done"
        return {"ok": True, "handled": True,
                "output": "LOOP-DONE", "plan": plan, "steps": steps}

    SO_MOD.run_self_orchestrated = _fake_orch2
    try:
        out = S._orchestrate(
            "做两件事", planner=lambda g, c: {"steps": [
                {"title": "a", "task": "x", "outputs": ["a.txt"]},
                {"title": "b", "task": "y", "outputs": ["b.txt"]}]},
            loop_runner=lambda t, h: "LOOP", verifier_runner=lambda v, c: [])
        check("注入 loop 被调用", seen["loop"] >= 2, seen)
        check("注入 planner 被调用", seen["planner"] == 1, seen)
        check("注入 verifier 被调用", seen["verif"] >= 2, seen)
        check("适配器返回汇总", "LOOP-DONE" in str(out), out)
    finally:
        _restore(SO_MOD, "run_self_orchestrated", orig2)

    if FAILS:
        print("[!!] 失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("[ok] 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

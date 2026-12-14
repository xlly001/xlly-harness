# -*- coding: utf-8 -*-
"""子 Agent 收编测试：orchestrator 不再自带 ReAct 循环（架构 10 的 P0-2）。

由来：`agents/orchestrator.py` 曾有一份**自己的**模型请求 + 工具执行循环，于是
压缩/预算/超时/取消只有主循环有、子 Agent 没有。2026-10-25 收编后：

  · `_run_one_inner` 只做三件事：角色 system prompt、工具作用域（白名单/深度禁调）、
    用量回流；执行一律交给 `agent.loop.run_agent`；
  · 工具作用域用 `agent.tool_scope`（contextvars）约束执行层，默认不绑 = 不限制。

运行：python tests/subagent_kernel_test.py
"""
import json
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="xlly-subkernel-")
os.environ["XLLY_DATA"] = _TMP

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness import config_loader as CL  # noqa: E402
from xlly_harness import config as C  # noqa: E402

C.apply(CL.load())

from xlly_harness.agent import loop as LOOP  # noqa: E402
from xlly_harness.agent import tool_scope as TS  # noqa: E402
from xlly_harness.agent import parallel_tools as PT  # noqa: E402
from xlly_harness.agents import orchestrator as OR  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


def _tc(name, args=None, cid="c1"):
    return {"id": cid, "type": "function",
            "function": {"name": name,
                         "arguments": json.dumps(args or {}, ensure_ascii=False)}}


def main():
    print("[T1] 作用域：没绑定 = 不限制（主循环行为不变）")
    check("active() 为 None", TS.active() is None)
    check("deny_reason 为空串", TS.deny_reason("shell") == "", TS.deny_reason("shell"))
    allowed, denied = PT._permission_filter([_tc("read_file", {"path": "x"})])
    check("读类工具照常放行", len(allowed) == 1 and not denied,
          (len(allowed), denied))

    print("\n[T2] 作用域：白名单外的工具被拒，且给出可读原因")
    with TS.bind(TS.ToolScope(allowed={"read_file"})):
        allowed, denied = PT._permission_filter([_tc("write_file", {"path": "y"})])
        check("被拒绝", not allowed and len(denied) == 1, (allowed, denied))
        reason = denied[0][3] if denied else ""
        check("原因里说明是作用域限制", "工具作用域" in reason, reason)
        check("原因可操作（别原样重试）", "别原样重试" in reason, reason)
    check("退出后恢复不限制", TS.deny_reason("write_file") == "")

    print("\n[T3] 作用域：深度禁调（递归护栏）")
    with TS.bind(TS.ToolScope(banned={"spawn_subagent"})):
        allowed, denied = PT._permission_filter([_tc("spawn_subagent", {"task": "z"})])
        check("被禁工具拒绝", not allowed and len(denied) == 1, (allowed, denied))
        check("原因是嵌套上限", "嵌套上限" in (denied[0][3] if denied else ""),
              denied[0][3] if denied else "")

    print("\n[T4] 收编：orchestrator.run_one 走 run_agent，不再自己发请求")
    seen = {}

    def fake_run_agent(user_input, history, hook=None, max_steps=None,
                       check_inbox=None, interactive=False, model=None,
                       orchestrate=None):
        seen["task"] = user_input
        seen["history"] = list(history)
        seen["max_steps"] = max_steps
        seen["orchestrate"] = orchestrate
        seen["scope"] = TS.active()
        return "子任务结果-OK"

    orig = LOOP.run_agent
    LOOP.run_agent = fake_run_agent
    try:
        tid, out = OR.run_one({"task": "查一下资料", "id": "t1", "role": "researcher"},
                              system_prompt="你是研究员", allowed_tools={"read_file"})
    finally:
        LOOP.run_agent = orig

    check("返回契约 (tid, 文本)", tid == "t1" and out == "子任务结果-OK", (tid, out))
    check("任务原文透传", seen.get("task") == "查一下资料", seen.get("task"))
    sys_msgs = [m for m in (seen.get("history") or []) if m.get("role") == "system"]
    check("角色 system prompt 生效",
          bool(sys_msgs) and sys_msgs[0].get("content") == "你是研究员",
          sys_msgs[:1])
    check("不带 user 消息（user 由 run_agent 追加）",
          not any(m.get("role") == "user" for m in (seen.get("history") or [])),
          [m.get("role") for m in (seen.get("history") or [])])
    check("强制 react 路径（orchestrate=False）", seen.get("orchestrate") is False,
          seen.get("orchestrate"))
    scope = seen.get("scope")
    check("调用期间绑定了工具作用域", scope is not None, scope)
    check("白名单透传到作用域",
          scope is not None and scope.deny_reason("write_file") != "",
          scope)

    print("\n[T5] 用量回流：真实 usage 差值累加进 _usage_sink")
    sink = {}
    calls = {"n": 0}
    import xlly_harness.state as ST

    def fake_snap():
        calls["n"] += 1
        tot = calls["n"] * 100
        return {"prompt": tot - 40, "completion": 40, "total": tot,
                "calls": calls["n"]}

    def fake_run_agent2(user_input, history, **kw):
        return "ok"

    orig2 = LOOP.run_agent
    orig_snap = ST.usage_snapshot
    LOOP.run_agent = fake_run_agent2
    ST.usage_snapshot = fake_snap
    try:
        OR.run_one({"task": "x", "id": "t2", "_usage_sink": sink})
    finally:
        LOOP.run_agent = orig2
        ST.usage_snapshot = orig_snap
    check("sink 累计了 calls", int(sink.get("calls") or 0) >= 1, sink)
    check("sink 标了 provider 来源", sink.get("source") == "provider", sink)

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

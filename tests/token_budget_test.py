# -*- coding: utf-8 -*-
"""单轮硬 token 预算测试（离线假 LLM，不联网、不真调工具）。

由来（用户 2026-10-25）：「要省 token 的架构」。现状：预算只发事件、不停循环
（P0-5），模型可以一路烧到 max_steps。本闸把「到点不再发起新的模型调用」变成
硬约束：

  · 每次模型调用累计 usage；累计 >= budget 时，**下一步开头直接收尾**
    （不再请求模型），end.status = "token_budget"；
  · 收尾要保留已产出的最后一条 assistant 正文，并标注「因 token 预算用尽提前结束」；
  · budget = 0（默认）视为关闭，行为与改动前一致；
  · 脏配置（负数/非数字）一律回 0（关），绝不变成「每轮立刻停」。

运行：python tests/token_budget_test.py
"""
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="xlly-tokbudget-")
os.environ["XLLY_DATA"] = _TMP

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness import config_loader as CL  # noqa: E402
from xlly_harness import config as C  # noqa: E402

C.apply(CL.load())

from xlly_harness.agent import loop as LOOP  # noqa: E402
from xlly_harness.llm import client as LLM  # noqa: E402

FAILS = []
PER_CALL = 10          # 每次调用记账 10 tokens（7 prompt + 3 completion）


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail else ""))
    if not cond:
        FAILS.append(name)


def _run(budget, max_steps=6, text="请把这件事办完"):
    events = []
    calls = {"n": 0}

    def fake(messages, show=True, track=True, on_delta=None):
        calls["n"] += 1
        return {"role": "assistant",
                "content": "第 %d 次模型输出" % calls["n"],
                "tool_calls": [{"id": "c%d" % calls["n"], "type": "function",
                                "function": {"name": "no_such_tool_for_test",
                                             "arguments": "{}"}}],
                "_usage": {"prompt_tokens": 7, "completion_tokens": 3,
                           "total_tokens": PER_CALL}}

    orig = LLM.stream_completion
    LLM.stream_completion = fake
    old = C.TURN_TOKEN_BUDGET
    C.TURN_TOKEN_BUDGET = budget
    try:
        out = LOOP.run_agent(text, [],
                             hook=lambda et, d: events.append((et, d)),
                             max_steps=max_steps)
    finally:
        LLM.stream_completion = orig
        C.TURN_TOKEN_BUDGET = old
    return out, calls["n"], events


def main():
    print("[T1] 预算关（0）-> 行为与改动前一致：一路走到 max_steps")
    out, n, events = _run(0, max_steps=3)
    kinds = [d.get("kind") for et, d in events if et == "warning"]
    check("没有 token_budget 警告", "token_budget" not in kinds, kinds)
    check("模型被调用 max_steps 次", n == 3, n)
    check("结束状态仍是 max_steps",
          any(et == "end" and d.get("status") == "max_steps"
              for et, d in events),
          [d for et, d in events if et == "end"])

    print("\n[T2] 预算 25 / 每次 10 -> 第 3 次调用后到点，第 4 步不再请求模型")
    out, n, events = _run(25, max_steps=6)
    check("模型只被调用 3 次（第 4 步被硬闸拦住）", n == 3, n)
    ends = [d for et, d in events if et == "end"]
    check("结束状态 = token_budget",
          any(d.get("status") == "token_budget" for d in ends), ends)
    warns = [d for et, d in events if et == "warning"]
    check("有 token_budget 警告且带 spent/limit",
          any(d.get("kind") == "token_budget" and d.get("spent") == 30
              and d.get("limit") == 25 for d in warns), warns)
    check("收尾保留已产出的正文", "第 3 次模型输出" in out, out[:80])
    check("收尾有明确原因标注", "token 预算用尽" in out, out[-40:])

    print("\n[T3] 预算比一次调用还小 -> 第 1 次调用后即停（不少烧一轮）")
    out, n, events = _run(5, max_steps=6)
    check("模型只被调用 1 次", n == 1, n)
    check("结束状态 = token_budget",
          any(et == "end" and d.get("status") == "token_budget"
              for et, d in events))
    check("第 1 次输出被保留", "第 1 次模型输出" in out, out[:80])

    print("\n[T4] 脏配置不误伤：负数/非数字一律回 0（关）")
    from xlly_harness import config as _C
    for bad in (-5, "abc", None):
        _C.TURN_TOKEN_BUDGET = bad
        check("TURN_TOKEN_BUDGET=%r -> 解析成 0" % (bad,),
              LOOP._resolve_turn_budget() == 0, LOOP._resolve_turn_budget())
    _C.TURN_TOKEN_BUDGET = 1234
    check("正常值原样读出", LOOP._resolve_turn_budget() == 1234,
          LOOP._resolve_turn_budget())

    print("\n[T5] 自编排层：本轮总预算到点后不再开新步骤（如实标 skipped）")
    from xlly_harness.agent import self_orchestration as SO

    calls = {"n": 0}

    def _fake_snap():
        # 每次取快照就代表"又发生了一些用量"，用于确定性地触发总预算闸。
        calls["n"] += 1
        t = calls["n"] * 100
        return {"prompt": t, "completion": 0, "total": t, "calls": calls["n"]}

    def _planner(goal, context=None):
        return {"steps": [
            {"title": "S1", "task": "干第一件事", "outputs": ["xlly_harness/__init__.py"]},
            {"title": "S2", "task": "干第二件事", "outputs": ["README.md"]},
            {"title": "S3", "task": "干第三件事", "outputs": ["AGENTS.md"]},
        ]}

    orig_snap = SO._usage_snapshot
    old_budget = C.TURN_TOKEN_BUDGET
    SO._usage_snapshot = _fake_snap
    C.TURN_TOKEN_BUDGET = 150
    try:
        res = SO.run_self_orchestrated(
            "三件独立的事", planner=_planner,
            loop_runner=lambda *a, **k: "OK", cwd=ROOT,
            max_rounds=1, max_attempts=0, persist=False)
    finally:
        SO._usage_snapshot = orig_snap
        C.TURN_TOKEN_BUDGET = old_budget

    st = [str(s.get("status")) for s in res.get("steps") or []]
    check("第 1 步执行、后两步被跳过", st == ["done", "skipped", "skipped"], st)
    check("原因如实写明 token 预算用尽",
          "token 预算用尽" in str(res.get("reason") or ""), res.get("reason"))
    check("收尾不谎报完成", "未完成" in str(res.get("output") or ""),
          str(res.get("output") or "")[:60])
    check("收尾列出跳过项", "跳过项" in str(res.get("output") or ""))

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

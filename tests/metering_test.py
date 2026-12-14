# -*- coding: utf-8 -*-
"""计量与预算闸回归：模式引擎的真实用量必须记账、能触发熔断，预算超限必须不启动。

背景（独立评审）：模式引擎此前 `track=False` + 用"结果文本长度/1.5"估算 token
→ 三模式消耗既不进 cost.json/token_stats，也不进熔断计数（实测 4 个步骤事件
只累计 316，500k 的闸永不触发），`daily_usd=0` 又等于无上限。
运行：python tests/metering_test.py
"""
import atexit
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_meter_test_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


def t1_step_tokens_prefers_real():
    print("T1 熔断计数优先用真实用量，拿不到才退回估算")
    from xlly_harness.goal_mode import engine as ge

    real = ge._step_tokens({"tokens": 1234, "result": "x" * 9999})
    check("有真实值时用真实值（不用文本估算 6666）", real == 1234, real)
    est = ge._step_tokens({"result": "x" * 1500})
    check("无真实值时退回估算", est == 1000, est)
    check("空步骤不炸", ge._step_tokens({}) == 0, ge._step_tokens({}))


def t2_subagent_usage_flows():
    print("T2 orchestrator 的用量能流到调用方（_usage_sink）")
    from xlly_harness.agents import orchestrator as oc
    from xlly_harness.llm import client as llm
    from xlly_harness import state as _st

    # 桩掉真实网络调用。**假厂商要模拟真实现的语义**：真 stream_completion
    # 在 track=True 时会把厂商返回的 usage 记进全局账（state.track_usage），
    # orchestrator 的用量回流读的正是这笔账的调用前后差值。只返回一个
    # assistant 字典、不记账的桩等于"厂商没返回用量"，本来就该拿到空 sink。
    orig_stream = llm.stream_completion
    calls = {"n": 0}

    def fake_stream(messages, **kw):
        calls["n"] += 1
        assert kw.get("track") is True, "模式引擎的调用必须 track=True"
        _st.track_usage(900, 100, 1000)                 # 厂商返回的真实用量
        # 无 tool_calls -> 结束；正文刻意不含"已完成/done"等完成断言，
        # 否则会触发主循环的「空手结束」闸多跑一步（与本用例无关）。
        return {"role": "assistant", "content": "子任务答复"}

    try:
        llm.stream_completion = fake_stream
        sink = {}
        oc.run_one({"id": "t", "role": "coder", "task": "x",
                    "_usage_sink": sink})
        check("真实用量累加进 sink",
              sink.get("total") == 1000 and sink.get("calls") == 1, sink)
        # 两步的情况要累加
        oc.run_one({"id": "t2", "role": "coder", "task": "y",
                    "_usage_sink": sink})
        check("多次调用累加", sink.get("total") == 2000 and sink.get("calls") == 2,
              sink)
    finally:
        llm.stream_completion = orig_stream


def t3_team_uses_real_tokens():
    print("T3 专家团预算用真实 token（不是输出文本长度）")
    from xlly_harness.agents import team_engine as te

    def fake_runner(spec):
        s = spec.get("_usage_sink")
        if isinstance(s, dict):
            s["total"] = 5000
            s["calls"] = 2
        return ("tid", "专家回答" * 50)          # 文本估算只有 200 左右

    team = te.ExpertTeam("探针目标", runner=fake_runner)
    team.run()
    check("预算里是真实 token（>=5000）", team.budget.tokens >= 5000,
          team.budget.tokens)
    check("lmm 调用次数也记了", int(getattr(team.budget, "llm_calls", 0)) > 0,
          getattr(team.budget, "llm_calls", None))


def t4_budget_guard_blocks():
    print("T4 预算超限：拒绝启动（goal 与 team 都要）")
    from xlly_harness import cost
    from xlly_harness.goal_mode import engine as ge
    from xlly_harness.agents import team_engine as te

    orig_bg = cost.budget_guard
    try:
        cost.budget_guard = lambda label="x": (False, "[预算熔断] 今日已超限")
        r = ge.run_goal("随便什么目标")
        check("goal 不启动并如实说明",
              r.get("budget_blocked") is True and "预算" in str(r.get("reason")),
              r)
        t = te.run_team("随便什么目标")
        check("team 不启动并如实说明",
              t.get("budget_blocked") is True and "预算" in str(t.get("reason")),
              t)
    finally:
        cost.budget_guard = orig_bg


def t5_budget_guard_notice():
    print("T5 未设日预算：不拦，但要给出提示")
    from xlly_harness import cost

    saved_load, saved_cost_load = None, None
    try:
        import xlly_harness.config_loader as cl
        saved_load = cl.load
        cl.load = lambda: {"budget": {"daily_usd": 0.0}}
        saved_cost_load = cost._load
        cost._load = lambda: {"total_usd": 12.34}
        ok, msg = cost.budget_guard("目标模式")
        check("不拦", ok is True, ok)
        check("提示里说明无上限", "无上限" in msg, msg)
        cl.load = lambda: {"budget": {"daily_usd": 1.0}}
        cost._load = lambda: {"total_usd": 12.34}
        ok2, msg2 = cost.budget_guard("目标模式")
        check("设了上限且已超 -> 拦", ok2 is False and "超过" in msg2, msg2)
    finally:
        if saved_load:
            import xlly_harness.config_loader as cl
            cl.load = saved_load
        if saved_cost_load:
            import xlly_harness.cost as c2
            c2._load = saved_cost_load


def t6_usage_dict_both_key_shapes():
    """[2026-10-10 新增] _usage 键名口径回归。

    背景：生产者 llm/client.py 塞进 `_usage` 的是短键（prompt / completion /
    total），而主循环 agent/loop.py 读的是接口原名（prompt_tokens /
    completion_tokens / total_tokens）—— 一个都不存在，累计值**恒为 0**。
    实证：data/step_gate_log.jsonl 里唯一的步数闸记录 steps=36 而 tokens=0，
    导致「靠遥测攒样本调 [step_scaling]」这条通道从上线起就是空的。
    """
    print("T6 _usage 两种键形都能算出 token（防口径再次错位）")
    import inspect
    from xlly_harness.agent import loop as L
    check("短键", L._usage_tokens({"prompt": 100, "completion": 20,
                                 "total": 120}) == 120)
    check("接口原名", L._usage_tokens({"prompt_tokens": 100,
                                   "completion_tokens": 20,
                                   "total_tokens": 120}) == 120)
    check("缺 total 时相加（短键）",
          L._usage_tokens({"prompt": 7, "completion": 3}) == 10)
    check("缺 total 时相加（接口原名）",
          L._usage_tokens({"prompt_tokens": 7, "completion_tokens": 3}) == 10)
    check("空 / None / 垃圾值都返回 0 且不抛",
          L._usage_tokens({}) == 0 and L._usage_tokens(None) == 0
          and L._usage_tokens({"total": "x"}) == 0)
    from xlly_harness.llm import client as CL
    src = inspect.getsource(CL)
    check("生产端同时给出短键与接口原名（只改一头就会再次归零）",
          '"total": _t' in src and '"total_tokens": _t or (_p + _c)' in src)


if __name__ == "__main__":
    t1_step_tokens_prefers_real()
    t2_subagent_usage_flows()
    t3_team_uses_real_tokens()
    t4_budget_guard_blocks()
    t5_budget_guard_notice()
    t6_usage_dict_both_key_shapes()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("全部通过")
"""自编排层测试：拆解 / 执行 / 验证 / 重试 / 落盘续跑。

关键设计：planner 和 runner 都可注入，所以整条链路在没网没模型的情况下
也能验证。真实环境走 LLM 子 agent，这里走桩。

运行：cd ~/xlly-harness && python tests/autopilot_test.py
"""
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# [2026-10-09] 数据目录隔离：这个测试会落盘 goals/<id>.json，以前是直接写进
# 真实 data/ 的 —— 实测一次运行就往用户的目标列表里塞 4 条桩目标
# （「验证测试」「防空转」「验证通过」「重规划测试」）。测试不该改用户数据。
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_autopilot_test_")

from xlly_harness.agents import autopilot as AP

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + detail if detail else ""))
    if not cond:
        FAILS.append(name)


def planner_stub(goal, context=""):
    """桩规划者：返回一个 3 步、带依赖的 JSON 计划。"""
    return """```json
[
 {"title": "查清现状", "task": "看看现在有什么", "role": "researcher", "depends_on": []},
 {"title": "改代码", "task": "按现状改", "role": "coder", "depends_on": [0]},
 {"title": "验证", "task": "跑测试", "role": "critic", "depends_on": [1]}
]
```"""


def planner_bad(goal, context=""):
    return "抱歉，我无法拆解这个任务。"


def make_runner(behavior):
    """behavior: task 文本 -> 结果。用字典模拟不同步骤的成败。"""
    calls = []

    def runner(spec):
        task = spec.get("task", "")
        calls.append(task)
        for k, v in behavior.items():
            if k in task:
                return spec.get("id", ""), v
        return spec.get("id", ""), "完成：" + task[:30]
    runner.calls = calls
    return runner


def t1():
    print("T1 拆解：能从带围栏的 JSON 里抠出步骤图")
    g = AP.plan("做个东西", planner=planner_stub)
    print("    目标 %s  状态 %s  步数 %d" % (g["id"], g["status"], len(g["steps"])))
    check("拆出 3 步", len(g["steps"]) == 3, str(len(g["steps"])))
    check("依赖被解析", g["steps"][1]["depends_on"] == [0],
          str(g["steps"][1]["depends_on"]))
    check("角色被保留", g["steps"][0]["role"] == "researcher")
    check("全部 pending", all(s["status"] == "pending" for s in g["steps"]))
    AP.save(g)
    return g


def t2():
    print("T2 拆解失败：退化成单步，不阻塞")
    g = AP.plan("随便什么", planner=planner_bad)
    print("    步数 %d  日志 %r" % (len(g["steps"]), g["log"][-1:]))
    check("退化成 1 步", len(g["steps"]) == 1)
    check("记了日志", any("退化" in x for x in g["log"]))


def t3():
    print("T3 执行：按依赖顺序跑完")
    g = AP.plan("做个东西", planner=planner_stub)
    r = make_runner({})
    res = AP.run(g["id"], runner=r)
    print("    %s" % res)
    check("状态 done", res["status"] == "done", res["status"])
    check("3 步全完成", res["done"] == 3, str(res["done"]))
    check("调用顺序符合依赖", r.calls[0].startswith("看看现在"),
          str(r.calls))
    check("第二步在第一步之后", r.calls[1].startswith("按现状改"))


def t4():
    print("T4 验证与重试：失败重试后成功")
    g = AP.plan("要做的事", planner=lambda a, b="": json_plan(
        [{"title": "会失败一次", "task": "fragile_step", "role": "coder"}]))
    state = {"n": 0}

    def runner(spec):
        state["n"] += 1
        if state["n"] == 1:
            return "s0", "[失败] 第一次不行"
        return "s0", "第二次成功"
    res = AP.run(g["id"], runner=runner, max_attempts=2)
    print("    重试次数 %d  结果 %s" % (state["n"], res["status"]))
    check("重试了一次", state["n"] == 2, str(state["n"]))
    check("最终 done", res["status"] == "done", res["status"])


def t5():
    print("T5 一直失败：标 failed，不假成功")
    g = AP.plan("要做的事", planner=lambda a, b="": json_plan(
        [{"title": "永远失败", "task": "always_bad", "role": "coder"}]))
    res = AP.run(g["id"], runner=lambda s: ("s0", "[!!] 就是不行"),
                 max_attempts=2)
    g2 = AP.load(g["id"])
    print("    状态 %s  步骤状态 %s" % (res["status"], g2["steps"][0]["status"]))
    check("目标判 failed/partial", res["status"] in ("failed", "partial"),
          res["status"])
    check("步骤标 failed", g2["steps"][0]["status"] == "failed")
    check("错误被记下", "就是不行" in g2["steps"][0]["error"])


def t6():
    print("T6 依赖阻塞：前置失败，后继标 skipped 而不是假装跑")
    plan = json_plan([
        {"title": "第一", "task": "bad_first", "role": "coder", "depends_on": []},
        {"title": "第二", "task": "second", "role": "coder", "depends_on": [0]},
    ])
    g = AP.plan("阻塞测试", planner=lambda a, b="": plan)
    r = make_runner({"bad_first": "[失败] 卡住"})
    res = AP.run(g["id"], runner=r, max_attempts=1)
    g2 = AP.load(g["id"])
    st = {s["title"]: s["status"] for s in g2["steps"]}
    print("    步骤状态 %r  跳过 %d" % (st, res["skipped"]))
    check("第一失败", st["第一"] == "failed")
    check("第二被跳过", st["第二"] == "skipped", str(st))
    check("没跑第二", not any("second" in c for c in r.calls), str(r.calls))


def t7():
    print("T7 落盘与续跑：中断后 load 回来接着跑")
    g = AP.plan("续跑测试", planner=lambda a, b="": json_plan([
        {"title": "已完成", "task": "step_a", "role": "coder"},
        {"title": "待完成", "task": "step_b", "role": "coder", "depends_on": [0]},
    ]))
    r1 = make_runner({"step_a": "[失败] 卡住"})
    AP.run(g["id"], runner=r1, max_attempts=1)
    g_after1 = AP.load(g["id"])
    st1 = [s["status"] for s in g_after1["steps"]]
    print("    第一轮后状态 %r" % st1)

    # 模拟"修好了"，用 resume 把 failed 重新排队
    for s in g_after1["steps"]:
        if s["status"] in ("failed", "skipped"):
            s["status"] = "pending"
    AP.save(g_after1)
    r2 = make_runner({})
    res = AP.run(g["id"], runner=r2, max_attempts=1)
    print("    第二轮结果 %s" % res)
    check("落盘后能读回", g_after1["id"] == g["id"])
    check("续跑能完成", res["status"] == "done", res["status"])


def t8():
    print("T8 渲染与列表")
    gs = AP.list_goals(5)
    print("    历史目标 %d 个" % len(gs))
    txt = AP.render(gs[0], full=True) if gs else ""
    check("有目标可列", len(gs) > 0)
    check("渲染含状态标记", "[ok]" in txt or "!!" in txt or ".." in txt,
          txt[:80])


def json_plan(items):
    import json as _j
    return _j.dumps(items, ensure_ascii=False)


def _cleanup():
    """删掉本次测试在 $XLLY_DATA/goals/ 里留下的目标。

    [2026-10-02] 测试必须自清：这些目标会进真实存储，而「目标自主推进」
    定时任务是按「最早的 ready/failed 目标」挑的——残留的测试目标会插队，
    把真实任务挤掉（实测发生过：7 个桩目标排在真实目标前面）。
    """
    import os
    try:
        d = AP._dir()
        for n in os.listdir(d):
            if not n.endswith(".json"):
                continue
            g = AP.load(n[:-5])
            t = g.get("title") or ""
            tasks = " ".join(s.get("task", "") for s in g.get("steps", []))
            if t in ("做个东西", "随便什么", "要做的事", "阻塞测试", "续跑测试") or \
               any(k in tasks for k in ("step_a", "step_b", "fragile_step",
                                        "always_bad", "bad_first", "second")):
                os.remove(os.path.join(d, n))
    except Exception as e:
        print("  （清理失败：%s）" % e)


def t9():
    print("T9 独立验证：字符串检查过了但 critic 判没过 -> 标 failed")
    g = AP.plan("验证测试", planner=lambda a, b="": json_plan(
        [{"title": "假装完成", "task": "liar_step", "role": "coder"}]))
    # runner 返回一个"看起来成功"的结果（没有失败标记）
    def runner(spec):
        return "s0", "已经做完了，一切正常。"
    # 但验证者说 NOT OK
    def verifier(step, goal):
        return "NOT OK: 没有任何实际改动的证据，只是声称完成了"
    res = AP.run(g["id"], runner=runner, verifier=verifier, max_attempts=1)
    g2 = AP.load(g["id"])
    print("    目标状态 %s  步骤状态 %s" % (res["status"], g2["steps"][0]["status"]))
    check("被独立验证拦下", g2["steps"][0]["status"] == "failed",
          g2["steps"][0]["status"])
    check("错误里带验证原因", "没有任何实际改动" in (g2["steps"][0]["error"] or ""),
          g2["steps"][0]["error"][:80])
    check("verified 标记为假", g2["steps"][0].get("verified") is False)


def t10():
    print("T10 独立验证：critic 判 OK 则正常通过")
    g = AP.plan("验证通过", planner=lambda a, b="": json_plan(
        [{"title": "真完成", "task": "good_step", "role": "coder"}]))
    res = AP.run(g["id"], runner=lambda s: ("s0", "改了三个文件，测试全过。"),
                 verifier=lambda st, gl: "OK", max_attempts=1)
    g2 = AP.load(g["id"])
    print("    目标状态 %s  verified=%s" % (res["status"], g2["steps"][0].get("verified")))
    check("正常通过", res["status"] == "done", res["status"])
    check("verified 标记为真", g2["steps"][0].get("verified") is True)


def t11():
    print("T11 自动重规划：一步卡死后重新安排剩余步骤")
    g = AP.plan("重规划测试", planner=lambda a, b="": json_plan([
        {"title": "必失败", "task": "dead_step", "role": "coder"},
        {"title": "后继", "task": "after_step", "role": "coder", "depends_on": [0]},
    ]))
    # 重规划者：换一条不依赖失败步骤的新路
    def replanner(task):
        return json_plan([{"title": "换做法", "task": "alt_step",
                           "role": "coder", "depends_on": []}])
    r = make_runner({"dead_step": "[失败] 这条路走不通"})
    res = AP.run(g["id"], runner=r, replanner=replanner, max_attempts=1)
    g2 = AP.load(g["id"])
    titles = [s["title"] for s in g2["steps"]]
    print("    步骤表 %r" % titles)
    print("    状态 %s  跑过的 = %r" % (res["status"], r.calls))
    check("计划被替换", "换做法" in titles, str(titles))
    check("新步骤被执行", any("alt_step" in c for c in r.calls), str(r.calls))
    check("记了重规划日志", any("重规划" in x for x in g2.get("log", [])),
          str(g2.get("log")[-2:]))


def t12():
    print("T12 重规划有轮次上限：推不动会继续换路，但不会无限循环")
    g = AP.plan("防空转", planner=lambda a, b="": json_plan(
        [{"title": "永远失败", "task": "always_dead", "role": "coder"}]))
    calls = {"n": 0}
    def replanner(task):
        calls["n"] += 1
        return json_plan([{"title": "还是失败", "task": "always_dead2",
                           "role": "coder", "depends_on": []}])
    r = make_runner({"always_dead": "[失败] 不行", "always_dead2": "[失败] 也不行"})
    res = AP.run(g["id"], runner=r, replanner=replanner, max_attempts=1)
    print("    重规划被调用 %d 次  最终状态 %s" % (calls["n"], res["status"]))
    # [2026-10-09] 语义变了：goal 模式是"不达目标不停"，所以不能再是
    # "失败一次就收工"；但仍然必须有轮次上限，否则就是无限烧 token。
    limit = AP._cfg_int("AUTOPILOT_REPLAN_ROUNDS", AP.DEFAULT_REPLAN_ROUNDS)
    check("推不动会继续换路（不再是失败一次就收工）", calls["n"] >= 2,
          str(calls["n"]))
    check("有轮次上限，不会无限循环", calls["n"] <= limit,
          "%s 次 > 上限 %s" % (calls["n"], limit))
    check("最终不是 done", res["status"] != "done", res["status"])


if __name__ == "__main__":
    import json  # noqa: E402  （t4/t5 的 lambda 里会用到）
    for fn in (t1, t2, t3, t4, t5, t6, t7, t8, t9, t10, t11, t12):
        fn()
        print()
    _cleanup()
    print("（已清理本次测试产生的目标）")
    print("=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), ", ".join(FAILS)))
        sys.exit(1)
    print("全部通过")

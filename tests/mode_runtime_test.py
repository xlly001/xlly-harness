# -*- coding: utf-8 -*-
"""三模式（/plan /team /goal）运行时回归测试。

背景（2026-10-09 实测到的"三个模式完全用不了"）：
  1. 三个模式的执行体（子 agent）跑在**前端进程**里，而前端只是个 HTTP 客户端；
     全项目只有 server / scheduler / mcp 调 load_builtin()，于是前端进程的
     工具注册表是空的 —— 子 agent 收到的工具表只剩顺手 import 的
     approval_gate / emergency_stop / ask_user 三个，模型只能回"我没有工具"。
  2. goal_mode 重规划时按旧步骤总数偏移，失败步又被丢掉，重规划出的步骤
     依赖指向不存在的序号，_runnable() 永远为空：目标停在"完成 0/6"。
  3. /plan 只把 "/plan 目标" 交给自己的分支，叠加的 team/goal 在入口就丢了，
     /approve 批准后只剩一句"仅计划模式"。

这三类缺陷结构测试都测不到（既有 modes_test / modes_e2e_test 全绿），
所以单独立这一组：只桩掉模型，其余走真实代码路径，离线可跑。

运行：python tests/mode_runtime_test.py
"""
import contextlib
import io
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

# 数据目录隔离：本组会写 current_mode_state.json / goal_state.json / goals/
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_mode_runtime_")

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


def _capture(fn, *a, **kw):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        fn(*a, **kw)
    return buf.getvalue()


# 桩模型：目标理解阶段回一个标准 JSON，其余（执行者 / critic）回 OK。
UNDERSTAND_JSON = json.dumps({
    "understanding": {
        "goal": "演示目标（补齐指代后）",
        "status_quo": "无",
        "acceptance": ["产出可验证的东西"],
        "unknowns": [],
        "assumptions": [],
    },
    "steps": [{"title": "步骤A", "task": "做A", "role": "general",
               "depends_on": []}],
}, ensure_ascii=False)


def _fake_model(spec, **kw):
    tid = spec.get("id", "")
    if tid == "understand":
        return tid, UNDERSTAND_JSON
    return tid, "OK"          # 执行者与 critic 都回 OK -> 该步判定通过


def t1_tools_selfheal():
    print("T1 子 agent 的工具表：注册表不完整也必须自愈加载")
    from xlly_harness.tools import registry as reg
    # 复刻真实故障现场（第二轮 /goal 仍然 0/6 的原因）：CLI 的票据链
    # `from ..tools.sandbox import note_user_said` 顺手注册了
    # approval_gate / emergency_stop，于是注册表**非空但不完整**。
    # 任何"空了才加载"的守卫都会被这两个工具挡过去，子 agent 依旧没工具。
    from xlly_harness.tools import sandbox  # noqa: F401
    partial = set(reg.TOOL_MAP.keys())
    check("现场：注册表非空但不完整", 0 < len(partial) < 20, sorted(partial))
    check("现场：核心工具确实缺失", "read_file" not in partial, sorted(partial))

    names = {t["function"]["name"] for t in reg.get_tools()}
    # 注意：本测试的 XLLY_DATA 是临时目录，没有 unlocked_tools.json，
    # 所以这里衡量的是「核心集齐不齐」，不是用户机器上的 111 个。
    # wake_termux_api 是 Android 专属，Windows 上按设计不发。
    missing_core = sorted(reg.CORE_TOOLS - names - {"wake_termux_api"})
    check("残缺注册表也触发自愈（核心集齐全）", not missing_core, missing_core)
    for n in ("read_file", "list_dir", "run_shell", "write_file", "edit_file"):
        check("自愈后工具表含 %s" % n, n in names)
    import xlly_harness.tools as tp
    check("完整加载标记 _LOADED 已置位", bool(getattr(tp, "_LOADED", False)))


def t2_replan_deps():
    print("T2 目标模式重规划：依赖不能悬空、不能留在 pending")
    from xlly_harness.agents import autopilot as ap

    plan_steps = [
        {"title": "S0", "task": "t0", "role": "coder", "depends_on": []},
        {"title": "S1", "task": "t1", "role": "coder", "depends_on": [0]},
        {"title": "S2", "task": "t2", "role": "coder", "depends_on": [1]},
    ]

    def planner(goal_text, context=""):
        return json.dumps(plan_steps, ensure_ascii=False)

    def runner(spec):
        # 只让原始计划的第一步失败；重规划出来的步骤按任务文本判定
        bad = "t0" in spec["task"] or "bad0" in spec["task"]
        return spec["id"], ("[失败] 故意失败" if bad else "ok 完成")

    # 场景 A：重规划后的步骤都能跑通 -> 目标应当达成
    good_replan = [
        {"title": "N0", "task": "n0", "role": "coder", "depends_on": []},
        {"title": "N1", "task": "n1", "role": "coder", "depends_on": [0]},
    ]
    goal = ap.plan("demo-ok", planner=planner)
    res = ap.run(goal["id"], runner=runner, max_attempts=2, verify=False,
                 auto_replan=True,
                 replanner=lambda task: json.dumps(good_replan, ensure_ascii=False))
    g = ap.load(goal["id"])
    idxs = {s["idx"] for s in g["steps"]}
    check("A 依赖全部指向存在的步骤",
          all(set(s["depends_on"]) <= idxs for s in g["steps"]),
          [(s["idx"], s["depends_on"]) for s in g["steps"]])
    check("A 没有不可调度的 pending",
          not [s for s in g["steps"] if s["status"] == "pending"],
          [(s["idx"], s["status"]) for s in g["steps"]])
    check("A 重规划后能跑完并达成", bool(res.get("ok")) and res.get("done") == res.get("total"),
          res)
    check("A 返回体带 pending 计数", "pending" in res, sorted(res.keys()))

    # 场景 B：重规划后的第一步也失败 -> 后续步骤如实 skipped，不是装死
    bad_replan = [
        {"title": "B0", "task": "bad0", "role": "coder", "depends_on": []},
        {"title": "B1", "task": "b1", "role": "coder", "depends_on": [0]},
    ]
    goal2 = ap.plan("demo-bad", planner=planner)
    res2 = ap.run(goal2["id"], runner=runner, max_attempts=2, verify=False,
                  auto_replan=True,
                  replanner=lambda task: json.dumps(bad_replan, ensure_ascii=False))
    g2 = ap.load(goal2["id"])
    check("B 失败就是失败", not res2.get("ok"), res2)
    check("B 没有卡在 pending", res2.get("pending") == 0, res2)
    check("B 后继步骤被标 skipped",
          any(s["status"] == "skipped" for s in g2["steps"]),
          [(s["idx"], s["status"]) for s in g2["steps"]])


def t3_plan_stack_approve():
    print("T3 /plan 叠加 team/goal：批准后必须真的接着跑")
    from xlly_harness.cli import slash_commands as sc
    from xlly_harness.agents import orchestrator, team_engine
    from xlly_harness.goal_mode import engine as gengine
    from xlly_harness.modes import state as ms

    called = []
    specs = []
    saved = (orchestrator.run_one, team_engine.run_team, gengine.run_goal)

    def fake_run_one(spec, **kw):
        specs.append(spec)
        return ("plan", "PLAN-BODY")

    orchestrator.run_one = fake_run_one

    def fake_team(goal, **kw):
        called.append(("team", goal))
        return {"status": "COMPLETED", "report": "TEAM-REPORT", "rounds": 1,
                "tokens": 0, "elapsed": 0.1, "reason": ""}

    def fake_goal(goal, **kw):
        called.append(("goal", goal))
        return {"ok": True, "state": "GOAL_COMPLETED", "goal_id": "T-1",
                "done": 2, "total": 2, "reason": "目标达成"}

    team_engine.run_team = fake_team
    gengine.run_goal = fake_goal
    try:
        ms.reset_mode_state()
        out1 = _capture(sc._slash, None, '/plan /team /goal "修渲染"', {})
        st = ms.load_mode_state()
        check("三个模式完整落盘", st.get("modes") == ["plan", "team", "goal"],
              st.get("modes"))
        check("目标文本已剥掉全部模式前缀", st.get("goal") == "修渲染",
              st.get("goal"))
        check("进入待批准", bool(st.get("awaiting_approval")))
        _allow = (specs[0] if specs else {}).get("allowed_tools")
        check("规划者被摘掉写工具（write_file 不在白名单）",
              isinstance(_allow, list) and "write_file" not in _allow,
              str(_allow)[:120])
        check("但读/查工具仍在白名单里",
              isinstance(_allow, list) and "read_file" in _allow,
              str(_allow)[:120])
        check("回显了后续要跑的模式", "team" in out1 and "goal" in out1,
              out1[:200])
        out2 = _capture(sc._slash, None, "/approve", {})
        check("approve 后真的跑了 team", ("team", "修渲染") in called, called)
        check("approve 后真的跑了 goal", ("goal", "修渲染") in called, called)
        check("专家团报告可见", "TEAM-REPORT" in out2, out2[:200])
        check("目标模式结果可见", "GOAL_COMPLETED" in out2, out2[:200])
        check("phase 收尾为 done", ms.load_mode_state().get("phase") == "done",
              ms.load_mode_state().get("phase"))
    finally:
        orchestrator.run_one, team_engine.run_team, gengine.run_goal = saved
        ms.reset_mode_state()


def t4_goal_settle_states():
    print("T4 目标模式收尾：还能续跑 != 失败")
    from xlly_harness.goal_mode import engine as ge
    from xlly_harness.goal_mode import state as gs
    from xlly_harness.agents import autopilot as ap

    saved = (ap.plan, ap.run)
    ap.plan = lambda text, **kw: {"id": "T-9", "steps": [{"title": "a"}]}
    try:
        ap.run = lambda gid, **kw: {"ok": False, "status": "running", "total": 3,
                                    "done": 1, "failed": 0, "skipped": 0,
                                    "pending": 2}
        r = ge.run_goal("x")
        check("还剩步骤 -> GOAL_PAUSED", r.get("state") == gs.GOAL_PAUSED, r)
        check("提示可以 /goal resume 续跑", "resume" in str(r.get("reason", "")),
              r.get("reason"))

        ap.run = lambda gid, **kw: {"ok": False, "status": "failed", "total": 2,
                                    "done": 0, "failed": 1, "skipped": 1,
                                    "pending": 0}
        r = ge.run_goal("x")
        check("真失败 -> GOAL_FAILED", r.get("state") == gs.GOAL_FAILED, r)
        check("reason 必须带出去（否则界面显示成达成）",
              bool(r.get("reason")), r)

        ap.run = lambda gid, **kw: {"ok": True, "status": "done", "total": 1,
                                    "done": 1, "failed": 0, "skipped": 0,
                                    "pending": 0}
        r = ge.run_goal("x")
        check("达成 -> GOAL_COMPLETED", r.get("state") == gs.GOAL_COMPLETED, r)
    finally:
        ap.plan, ap.run = saved


def t5_goal_progress_visible():
    print("T5 /goal 进度可见：全程无声 = 像卡死（用户实测因此 Ctrl+C）")
    from xlly_harness.cli import slash_commands as sc
    from xlly_harness.agents import orchestrator
    from xlly_harness.modes import state as ms

    saved = orchestrator.run_one
    orchestrator.run_one = _fake_model
    try:
        ms.reset_mode_state()
        out = _capture(sc._slash, None, "/goal! 演示进度", {})
        check("理解阶段就有输出", "正在理解目标" in out, out[:300])
        check("展示了理解结果", "【目标（复述）】" in out, out[:400])
        check("拆解完成有步数回显", "已拆解为" in out, out[:300])
        check("有『运行中』进度行", "运行中" in out, out[:300])
        check("有『完成』进度行", "✓ 完成" in out, out[:300])
        check("开头提示了耗时预期与续跑办法", "resume" in out, out[:300])
        check("收尾给出目标状态", "GOAL_COMPLETED" in out, out[:300])
        check("没有停在『等确认』上（goal != plan）",
              not ms.load_mode_state().get("awaiting_approval"),
              ms.load_mode_state().get("phase"))
    finally:
        orchestrator.run_one = saved
        ms.reset_mode_state()


def t6_interrupt_is_resumable():
    print("T6 中断：落 PAUSED + 告知续跑，而不是只说一句『已中断』")
    from xlly_harness.cli import slash_commands as sc
    from xlly_harness.goal_mode import engine as ge
    from xlly_harness.goal_mode import state as gs
    from xlly_harness.agents import autopilot as ap

    # 造一个真实存在盘上的目标，并把 goal_state 指向它
    steps = [{"title": "a", "task": "ta", "role": "coder", "depends_on": []},
             {"title": "b", "task": "tb", "role": "coder", "depends_on": [0]}]
    g = ap.plan("demo-interrupt",
                planner=lambda goal, context="": json.dumps(steps, ensure_ascii=False))
    st = gs.new_state("demo-interrupt", g["id"])
    st["state"] = gs.GOAL_IN_PROGRESS
    gs.save_state(st)

    r = ge.mark_interrupted()
    check("中断落 GOAL_PAUSED", r.get("state") == gs.GOAL_PAUSED, r)
    check("带上 goal_id", r.get("goal_id") == g["id"], r)
    check("带上进度数字", (r.get("done"), r.get("total")) == (0, 2), r)
    check("状态文件也是 PAUSED", gs.load_state().get("state") == gs.GOAL_PAUSED,
          gs.load_state().get("state"))

    saved = (ge.run_goal, ge.understand)
    ge.understand = lambda text, context="", runner=None: {
        "ok": True, "reason": "",
        "understanding": {"goal": text},
        "steps": [{"title": "a", "task": "ta", "role": "coder",
                   "depends_on": []}]}

    def boom(text, on_event=None, **kw):
        raise KeyboardInterrupt()

    ge.run_goal = boom
    try:
        out = _capture(sc._slash, None, "/goal! 演示中断", {})
        check("/goal 分支捕获中断并落 PAUSED", "GOAL_PAUSED" in out, out[:300])
        check("提示 /goal resume 可续跑", "/goal resume" in out, out[:300])
    finally:
        ge.run_goal, ge.understand = saved


def t7_stale_running_requeued():
    print("T7 中断留下的 running 步骤：续跑必须重新排队，不能永久跳过")
    from xlly_harness.agents import autopilot as ap

    steps = [{"title": "S0", "task": "t0", "role": "coder", "depends_on": []},
             {"title": "S1", "task": "t1", "role": "coder", "depends_on": [0]}]
    g = ap.plan("demo-stale",
                planner=lambda goal, context="": json.dumps(steps, ensure_ascii=False))
    # 制造中断现场：第 0 步已完成，第 1 步被留在 running（Ctrl+C 就长这样）
    cur = ap.load(g["id"])
    cur["steps"][0]["status"] = "done"
    cur["steps"][0]["result"] = "ok"
    cur["steps"][1]["status"] = "running"
    ap.save(cur)

    res = ap.run(g["id"], runner=lambda spec: (spec["id"], "ok 完成"), verify=False)
    after = ap.load(g["id"])
    check("续跑后没有步骤卡在 running",
          not [s for s in after["steps"] if s["status"] == "running"],
          [(s["idx"], s["status"]) for s in after["steps"]])
    check("续跑把被中断的步骤跑完了",
          all(s["status"] == "done" for s in after["steps"]),
          [(s["idx"], s["status"]) for s in after["steps"]])
    check("返回 ok", bool(res.get("ok")), res)


def t8_understand_then_go_without_gate():
    print("T8 /goal：理解完就直接开跑，不停在确认（确认门=plan 模式）")
    from xlly_harness.cli import slash_commands as sc
    from xlly_harness.agents import orchestrator
    from xlly_harness.modes import state as ms

    saved = orchestrator.run_one
    calls = []

    def fake(spec, **kw):
        calls.append(spec.get("id"))
        return _fake_model(spec, **kw)

    orchestrator.run_one = fake
    try:
        ms.reset_mode_state()
        out = _capture(sc._slash, None, '/goal "演示理解"', {})
        check("展示了理解（含复述/验收）", "【目标（复述）】" in out, out[:400])
        check("展示了步骤清单", "【执行步骤】" in out, out[:400])
        check("理解之后立刻执行（没有停在等批准）", "s0" in calls, calls)
        check("没有落『待批准』状态",
              not ms.load_mode_state().get("awaiting_approval"),
              ms.load_mode_state().get("phase"))
        check("一路跑到达成", "GOAL_COMPLETED" in out, out[:400])
    finally:
        orchestrator.run_one = saved
        ms.reset_mode_state()


def t9_replan_until_done():
    print("T9 不达目标不停：一步失败 -> 带原因换路重排 -> 直到达成")
    from xlly_harness.agents import autopilot as ap

    plan_steps = [{"title": "S0", "task": "t0 原始做法", "role": "coder",
                   "depends_on": []}]
    prompts = []

    def planner(goal_text, context=""):
        return json.dumps(plan_steps, ensure_ascii=False)

    def runner(spec):
        t = str(spec.get("task") or "")
        if "t0" in t or "still-bad" in t:
            return spec["id"], "[失败] 这条路走不通"
        return spec["id"], "ok 完成"

    def replanner(task):
        prompts.append(task)
        if len(prompts) == 1:
            return json.dumps([{"title": "换做法再试", "task": "still-bad 换个写法",
                                "role": "coder", "depends_on": []}],
                              ensure_ascii=False)
        return json.dumps([{"title": "搞定", "task": "final 换第三条路",
                            "role": "coder", "depends_on": []}],
                          ensure_ascii=False)

    g = ap.plan("demo-persist", planner=planner)
    res = ap.run(g["id"], runner=runner, max_attempts=1, verify=False,
                 auto_replan=True, replanner=replanner)
    check("失败之后又重排了一轮以上", len(prompts) >= 2, len(prompts))
    check("重排提示里带着失败原因与原始任务",
          "t0 原始做法" in prompts[0] and "走不通" in prompts[0],
          prompts[0][:200] if prompts else "")
    check("重排提示要求不许丢掉失败目标",
          "不许把它从计划里悄悄删掉" in (prompts[0] if prompts else ""),
          prompts[0][:200] if prompts else "")
    check("最终达成（没有半路收工）", bool(res.get("ok")), res)
    check("重规划轮数被记录", res.get("replan_rounds") == 2, res)


def t10_replan_budget_exhausted():
    print("T10 重规划轮次用尽才收工：报 FAILED 且说清用了几轮")
    from xlly_harness.agents import autopilot as ap

    plan_steps = [{"title": "S0", "task": "always-bad", "role": "coder",
                   "depends_on": []}]
    rounds = {"n": 0}

    def replanner(task):
        rounds["n"] += 1
        return json.dumps([{"title": "再试%d" % rounds["n"],
                            "task": "always-bad 第%d次" % rounds["n"],
                            "role": "coder", "depends_on": []}],
                          ensure_ascii=False)

    g = ap.plan("demo-exhaust",
                planner=lambda goal, context="": json.dumps(plan_steps,
                                                           ensure_ascii=False))
    res = ap.run(g["id"], runner=lambda spec: (spec["id"], "[失败] 就是不行"),
                 max_attempts=1, verify=False, auto_replan=True,
                 replanner=replanner)
    check("重规划轮次用满（软上限 3）", res.get("replan_rounds") == 3, res)
    check("没有达成就是没有达成", not res.get("ok"), res)
    check("没有卡在 pending", res.get("pending") == 0, res)


def t11_step_count_is_planners_call():
    print("T11 步数由 agent 自己定：提示词不写死数量，护栏 0 就是真的不限")
    from xlly_harness import config as cfgm
    from xlly_harness.agents import autopilot as ap
    from xlly_harness.goal_mode import engine as ge

    for name, prompt in (("理解", ge.UNDERSTAND_PROMPT),
                         ("拆解", ap.PLAN_PROMPT),
                         ("重规划", ap.REPLAN_PROMPT)):
        check("%s提示词明说数量由规划者定" % name,
              "由你自己定" in prompt, prompt[:80])
        for bad in ("3~8", "3~6", "控制在 3"):
            check("%s提示词不再写死 %s" % (name, bad), bad not in prompt)

    saved = getattr(cfgm, "AUTOPILOT_MAX_STEPS", None)
    many = [{"title": "S%d" % i, "task": "t%d" % i, "role": "coder",
             "depends_on": []} for i in range(45)]
    try:
        cfgm.AUTOPILOT_MAX_STEPS = 0            # 0 = 不限
        g = ap.plan("demo-uncapped",
                    planner=lambda goal, context="": json.dumps(many,
                                                                ensure_ascii=False))
        check("配 0 时 45 步一步不丢", len(g["steps"]) == 45, len(g["steps"]))
        cfgm.AUTOPILOT_MAX_STEPS = 5            # 护栏仍然生效（防跑飞）
        g2 = ap.plan("demo-capped",
                     planner=lambda goal, context="": json.dumps(many,
                                                                 ensure_ascii=False))
        check("配了上限才截断", len(g2["steps"]) == 5, len(g2["steps"]))
    finally:
        if saved is None:
            try:
                del cfgm.AUTOPILOT_MAX_STEPS
            except AttributeError:
                pass
        else:
            cfgm.AUTOPILOT_MAX_STEPS = saved

    # 专家团（/team）的架构师提示词同理：数量由它自己判断
    from xlly_harness.agents import expert_registry as ereg
    arch = ereg.EXPERTS["architect"]["prompt"]
    check("专家团架构师不再写死子任务数",
          "3~6" not in arch and "自己判断需要几个" in arch, arch[:120])


def t12_goal_status_and_stop():
    print("T12 /goal status|list|stop：随时查得到进度，也能主动停下")
    from xlly_harness.cli import slash_commands as sc
    from xlly_harness.goal_mode import state as gs
    from xlly_harness.agents import autopilot as ap

    steps = [{"title": "第一步", "task": "t0", "role": "coder", "depends_on": []},
             {"title": "第二步", "task": "t1", "role": "coder", "depends_on": [0]}]
    g = ap.plan("demo-status",
                planner=lambda goal, context="": json.dumps(steps,
                                                            ensure_ascii=False))
    cur = ap.load(g["id"])
    cur["steps"][0]["status"] = "done"
    cur["steps"][0]["result"] = "ok"
    ap.save(cur)
    st = gs.new_state("demo-status", g["id"])
    st["state"] = gs.GOAL_IN_PROGRESS
    gs.save_state(st)

    out = _capture(sc._slash, None, "/goal status", {})
    check("status 报出目标 id", g["id"] in out, out[:300])
    check("status 列出步骤", "第一步" in out, out[:300])
    check("status 带上运行态", "运行态" in out, out[:300])

    out2 = _capture(sc._slash, None, "/goal list", {})
    check("list 里能看到这条目标", g["id"] in out2, out2[:300])
    check("list 有表头", "id" in out2 and "状态" in out2, out2[:200])

    out3 = _capture(sc._slash, None, "/goal stop", {})
    check("stop 落 GOAL_PAUSED", gs.load_state().get("state") == gs.GOAL_PAUSED,
          gs.load_state().get("state"))
    check("stop 提示可以 resume", "/goal resume" in out3, out3[:300])


def t13_plan_write_gate_is_real():
    print("T13 plan 模式写操作真拦：执行层闸门（/approve 之前写不进去）")
    import os
    from xlly_harness.tools import registry as reg
    from xlly_harness.modes import state as ms
    from xlly_harness.safety import permission as perm

    saved_approved = perm.is_approved
    perm.is_approved = lambda: True          # 隔离权限闸门，只看计划模式闸门
    target = os.path.join(os.environ["XLLY_DATA"], "plan_gate_probe.txt")
    shell_target = os.path.join(os.environ["XLLY_DATA"], "plan_gate_shell.txt")
    try:
        if os.path.exists(target):
            os.remove(target)
        if os.path.exists(shell_target):
            os.remove(shell_target)
        st = ms.load_mode_state()
        st.update({"modes": ["plan"], "phase": "awaiting_approval",
                   "goal": "演示", "plan": "P", "awaiting_approval": True})
        ms.save_mode_state(st)

        out = reg.execute("write_file", {"path": target, "content": "x"})
        # [2026-10-09 改] 文案从"写操作已拦截"改成如实的"只读拦截"（旧文案把
        # run_shell 绕过说成了已拦截，是假承诺）。
        check("待批准时写文件被拦下", "只读拦截" in out, str(out)[:160])
        check("文件确实没被创建", not os.path.exists(target))
        out2 = reg.execute("list_dir", {"path": os.environ["XLLY_DATA"]})
        check("只读工具照常放行", "只读拦截" not in str(out2), str(out2)[:120])

        # ── [2026-10-09 新增·P0] run_shell 绕过面（安全评审实测的漏洞）──
        out_sh = reg.execute("run_shell",
                             {"command": "echo x > %s" % shell_target})
        check("重定向写文件的 shell 被拦下", "只读拦截" in str(out_sh),
              str(out_sh)[:160])
        check("shell 没真把文件写出来", not os.path.exists(shell_target))
        out_sh2 = reg.execute("run_shell", {"command": "git log --oneline -1"})
        check("只读 git 命令仍放行", "只读拦截" not in str(out_sh2),
              str(out_sh2)[:120])
        out_sh3 = reg.execute("run_shell", {"command": "git log; echo pwned"})
        check("串接命令被拦下（不只认首词）", "只读拦截" in str(out_sh3),
              str(out_sh3)[:160])
        out_q = reg.execute("queue_task", {"task": "稍后写文件"})
        check("排队任务被拦下（不能延迟绕过）", "只读拦截" in str(out_q),
              str(out_q)[:160])

        st = ms.load_mode_state()
        st["awaiting_approval"] = False
        ms.save_mode_state(st)
        out3 = reg.execute("write_file", {"path": target, "content": "x"})
        check("批准后写操作放行", os.path.exists(target), str(out3)[:160])

        # ── fail-closed：把状态文件写成非法 JSON，拦截必须依然生效 ──
        with open(ms._path(), "w", encoding="utf-8") as f:
            f.write("{ 这不是 JSON")
        out4 = reg.execute("write_file", {"path": target, "content": "y"})
        check("状态文件损坏时仍拦截（fail-closed）", "只读拦截" in str(out4),
              str(out4)[:160])
        out5 = reg.execute("list_dir", {"path": os.environ["XLLY_DATA"]})
        check("损坏时只读工具仍可用（不硬砸正常使用）", "只读拦截" not in str(out5),
              str(out5)[:120])
    finally:
        perm.is_approved = saved_approved
        try:
            ms.reset_mode_state()          # 修好状态文件，别污染后面的用例
        except Exception:
            pass
        for p in (target, shell_target):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except Exception:
                pass
        ms.reset_mode_state()


def t14_mode_stack_delegates():
    print("T14 叠加入口不再自己重写一套：handle_mode_stack 只转发")
    from xlly_harness.cli import slash_commands as sc

    calls = []
    saved = sc._slash
    sc._slash = lambda client, line, status=None: calls.append(line)
    try:
        consumed = sc.handle_mode_stack(None, '/plan /goal "演示"', {})
        check("叠加行被消费", consumed is True, consumed)
        check("整行原样交给命令层（不再自己拼 '/plan 目标'）",
              calls == ['/plan /goal "演示"'], calls)
        check("单模式不消费", sc.handle_mode_stack(None, '/goal "x"', {}) is False)
        check("叠加但缺目标时给用法提示",
              sc.handle_mode_stack(None, "/plan /goal", {}) is True)
    finally:
        sc._slash = saved


def t15_team_resume():
    print("T15 专家团断点续跑：中断不再等于全丢")
    from xlly_harness.agents import team_engine as te
    from xlly_harness.cli import slash_commands as sc

    te.clear_team_state()
    calls = []

    def runner_hang(spec):
        role = spec.get("role")
        calls.append(role)
        if role == "architect":
            return ("a1", "方案：先定位再改，最后验证")
        raise KeyboardInterrupt()          # 模拟在编码阶段被 Ctrl+C

    try:
        te.run_team("演示专家团", runner=runner_hang)
        check("应当中断", False, "没有抛 KeyboardInterrupt")
    except KeyboardInterrupt:
        pass
    st = te.load_team_state()
    check("中断后状态已落盘", bool(st), st)
    check("架构师方案保住了", "先定位再改" in (st.get("plan") or ""),
          st.get("plan"))
    check("续跑点停在 coder", st.get("stage") == "coder", st.get("stage"))

    calls2 = []

    def runner_ok(spec):
        role = spec.get("role")
        calls2.append(role)
        return {
            "architect": ("a2", "方案：不该被重跑"),
            "coder": ("c2", "实现：已经写好了"),
            "tester": ("t2", "PASS 全部通过"),
            "reviewer": ("r2", "通过，无问题"),
            "summarizer": ("s2", "【任务结论】已完成"),
        }.get(role, ("x", "ok"))

    res = te.resume_team(runner=runner_ok)
    check("续跑没有重跑架构师", "architect" not in calls2, calls2)
    check("续跑把编码/测试/审查/汇总跑完",
          calls2[:4] == ["coder", "tester", "reviewer", "summarizer"], calls2)
    check("续跑最终完成", res.get("status") == "COMPLETED", res.get("status"))
    check("完成后状态文件记为 COMPLETED",
          (te.load_team_state() or {}).get("status") == "COMPLETED",
          te.load_team_state().get("status"))

    out = _capture(sc._slash, None, "/team status", {})
    check("/team status 能看到这一轮", "演示专家团" in out, out[:200])

    again = te.resume_team(runner=runner_ok)
    check("已完成的不再重跑",
          again.get("status") == "COMPLETED" and "已经完成" in str(again.get("reason")),
          again.get("reason"))
    te.clear_team_state()


def t16_team_verdict_parsing():
    print("T16 专家结论解析：别把「通过」判成打回（真机踩过）")
    from xlly_harness.agents.team_engine import _reject_reason as R

    fenced = ('**PASS** 复现命令：\n```\nGet-ChildItem -Filter *.py | measure\n'
              'FAIL 字样出现在代码块里\n```\n全部通过')
    cases = [
        ("纯通过", '**结论：通过**（数字真实）', False),
        ("显式 VERDICT PASS", '复核完毕\nVERDICT: PASS', False),
        ("显式 VERDICT REJECT", '证据不足\nVERDICT: REJECT', True),
        ("代码块里的 FAIL 不算", fenced, False),
        ("无 FAIL", '本次运行 无 FAIL 项，未见异常', False),
        ("FAIL 数为 0", '检查结果：FAIL 数为 0', False),
        ("fail: 0", 'test summary fail: 0', False),
        ("没有不通过", '复核后没有不通过项', False),
        ("真的打回", '这版没做完，打回重做，缺少路径证据', True),
        ("真失败计数非零", 'test summary fail: 3', True),
    ]
    for name, text, want_reject in cases:
        got = bool(R(text))
        check("%s -> %s" % (name, "打回" if want_reject else "通过"),
              got == want_reject, R(text)[:60])


def t17_plan_pending_needs_body():
    print("T17 /v1/plan/pending 口径：模式开关 ≠ 有待批准计划")
    from xlly_harness.modes import state as ms
    from xlly_harness.server import routes_plan as rp
    try:
        # a) 只是切到「计划」模式（routes_plan.set_readonly 写出的状态）：
        #    awaiting_approval=true 但 phase=planning、没有计划正文 —— 不存在
        #    「待批准的计划」，TUI 不该弹面板（弹了就会被 Enter 误批准）。
        ms.save_mode_state({"modes": ["plan"], "phase": "planning",
                            "goal": "", "plan": "",
                            "awaiting_approval": True})
        d1 = rp.plan_pending()
        check("只有模式开关时不报待批准", d1.get("pending") is False,
              d1.get("pending"))
        check("但如实标出写闸门还开着", d1.get("gate_armed") is True,
              d1.get("gate_armed"))

        # b) /plan 真的产出了计划：pending=True，面板才有意义。
        ms.save_mode_state({"modes": ["plan"], "phase": "awaiting_approval",
                            "goal": "演示", "plan": "1) 看代码",
                            "awaiting_approval": True})
        d2 = rp.plan_pending()
        check("有计划正文时才报待批准", d2.get("pending") is True,
              d2.get("pending"))
    finally:
        try:
            ms.reset_mode_state()
        except Exception:
            pass


if __name__ == "__main__":
    t1_tools_selfheal()
    t2_replan_deps()
    t3_plan_stack_approve()
    t4_goal_settle_states()
    t5_goal_progress_visible()
    t6_interrupt_is_resumable()
    t7_stale_running_requeued()
    t8_understand_then_go_without_gate()
    t9_replan_until_done()
    t10_replan_budget_exhausted()
    t11_step_count_is_planners_call()
    t12_goal_status_and_stop()
    t13_plan_write_gate_is_real()
    t14_mode_stack_delegates()
    t15_team_resume()
    t16_team_verdict_parsing()
    t17_plan_pending_needs_body()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("全部通过")
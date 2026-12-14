# -*- coding: utf-8 -*-
"""服务端模式引擎入口（routes_mode）测试：任务生命周期、单实例、进度增量、停止、持久化。

不调用任何模型：把 engine.run_goal 换成桩，只验证这一层的行为。
运行：python tests/mode_api_test.py
"""
import atexit
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_modeapi_test_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志句柄，再删数据根

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


def _wait(jid, statuses, timeout=10.0):
    from xlly_harness.server import routes_mode as RM
    t0 = time.time()
    while time.time() - t0 < timeout:
        body, code = RM.job(jid)
        if body.get("job", {}).get("status") in statuses:
            return body
        time.sleep(0.05)
    return RM.job(jid)[0]


def t1_lifecycle():
    print("T1 启动 → 跑完 → 能查到结果与进度")
    from xlly_harness.server import routes_mode as RM
    from xlly_harness.goal_mode import engine as ge

    orig = ge.run_goal

    def fake_run(goal_text, runner=None, on_event=None, context="", steps=None,
                 planner=None, **kw):
        if on_event:
            on_event("plan_start", {})
            on_event("planned", {"total": 2})
            on_event("step_start", {"idx": 0, "title": "第一步"})
            on_event("step_done", {"idx": 0, "title": "第一步"})
            on_event("step_failed", {"idx": 1, "title": "第二步", "error": "踩坑了"})
        return {"ok": False, "status": "failed", "state": "GOAL_FAILED",
                "reason": "未达成（失败 1 步）"}

    try:
        ge.run_goal = fake_run
        body, code = RM.start("goal", "探针目标")
        jid = body.get("jid")
        check("启动成功并返回 jid", code == 200 and jid, (code, body))
        done = _wait(jid, ("done", "failed", "paused", "error", "blocked"))
        job = done["job"]
        check("跑完状态是 failed（如实反映引擎结果）",
              job["status"] == "failed", job)
        kinds = [e["kind"] for e in done["events"]]
        check("进度事件都记下了",
              "step_start" in kinds and "step_done" in kinds
              and "step_failed" in kinds and "end" in kinds, kinds)
        check("结果体带原因", "未达成" in str(job.get("result", {}).get("reason")),
              job.get("result"))
        # 增量读取：从 offset 之后只拿新事件
        first = RM.job(jid, 0)[0]
        n = first["offset"]
        later = RM.job(jid, n)[0]
        check("offset 之后不再重复推旧事件", later["events"] == [], later["events"])
    finally:
        ge.run_goal = orig


def t2_single_instance():
    print("T2 单实例：第二个引擎任务被拒绝（goal_state 是全局单槽）")
    from xlly_harness.server import routes_mode as RM
    from xlly_harness.goal_mode import engine as ge

    orig = ge.run_goal
    gate = {"go": False}

    def slow_run(*a, **kw):
        t0 = time.time()
        while not gate["go"] and time.time() - t0 < 8:
            time.sleep(0.05)
        return {"ok": True, "status": "done", "state": "GOAL_COMPLETED",
                "reason": "目标达成"}

    try:
        ge.run_goal = slow_run
        b1, c1 = RM.start("goal", "第一个任务")
        check("第一个启动成功", c1 == 200 and b1.get("jid"), (c1, b1))
        b2, c2 = RM.start("goal", "第二个任务")
        check("第二个被拒（409）并指出谁在跑",
              c2 == 409 and b2.get("active") is True, (c2, b2))
        check("提示里带上了在跑任务的 jid", b2.get("jid") == b1.get("jid"), b2)
        gate["go"] = True
        _wait(b1["jid"], ("done", "failed", "paused", "error", "blocked"))
        b3, c3 = RM.start("goal", "现在可以了")
        check("跑完后能再启动", c3 == 200, (c3, b3))
        gate["go"] = True
        _wait(b3["jid"], ("done", "failed", "paused", "error", "blocked"))
    finally:
        ge.run_goal = orig
        gate["go"] = True


def t3_stop_is_cooperative():
    print("T3 停止是合作式的：目标在事件回调里抛 CircuitBreak → 落 PAUSED")
    from xlly_harness.server import routes_mode as RM
    from xlly_harness.goal_mode import engine as ge
    from xlly_harness.goal_mode.engine import CircuitBreak

    orig = ge.run_goal

    def long_run(goal_text, runner=None, on_event=None, context="", steps=None,
                 planner=None, **kw):
        try:
            for i in range(200):
                if on_event:
                    on_event("step_start", {"idx": i, "title": "步骤%d" % i})
                    on_event("step_done", {"idx": i, "title": "步骤%d" % i})
                time.sleep(0.02)
        except CircuitBreak as e:
            return {"ok": False, "status": "paused", "state": "GOAL_PAUSED",
                    "reason": str(e)}
        return {"ok": True, "status": "done", "state": "GOAL_COMPLETED"}

    try:
        ge.run_goal = long_run
        b, _ = RM.start("goal", "长任务")
        jid = b["jid"]
        time.sleep(0.2)
        sb, sc = RM.stop({"jid": jid})
        check("停止请求被接受并如实说明何时停",
              sc == 200 and sb.get("ok") is True and "暂停" in sb.get("message", ""),
              (sc, sb))
        done = _wait(jid, ("paused", "done", "failed", "error", "blocked"))
        check("最终落 paused（不是谎报已终止，也不是继续跑）",
              done["job"]["status"] == "paused", done["job"])
        check("原因说明是用户请求停止",
              "停止" in str(done["job"].get("result", {}).get("reason")),
              done["job"].get("result"))
    finally:
        ge.run_goal = orig


def t4_validation_and_persistence():
    print("T4 入参校验 + 落盘快照可查")
    from xlly_harness.server import routes_mode as RM

    b, c = RM.start("nonsense", "x")
    check("未知类型 -> 400", c == 400, (c, b))
    b2, c2 = RM.start("goal", "   ")
    check("空目标 -> 400", c2 == 400, (c2, b2))
    b3, c3 = RM.job("nosuchjob")
    check("不存在的任务 -> 404", c3 == 404, (c3, b3))
    b4, c4 = RM.job("")
    check("空 jid -> 400", c4 == 400, (c4, b4))

    from xlly_harness.goal_mode import engine as ge
    orig = ge.run_goal

    def quick(*a, **kw):
        return {"ok": True, "status": "done", "state": "GOAL_COMPLETED",
                "reason": "达成"}

    try:
        ge.run_goal = quick
        b5, _ = RM.start("goal", "落盘探针")
        _wait(b5["jid"], ("done", "failed", "paused", "error", "blocked"))
        snap = os.path.join(RM._dir(), b5["jid"] + ".json")
        check("任务快照落盘", os.path.exists(snap), snap)
        import json
        d = json.load(open(snap, encoding="utf-8"))
        check("快照里有状态与结果", d.get("status") == "done" and d.get("result"),
              d)
    finally:
        ge.run_goal = orig

    st, code = RM.status()
    check("status 返回模式/目标/团队三块",
          code == 200 and "mode" in st and "goal" in st and "team" in st,
          list(st.keys()))


def t5_downgrade_metadata():
    print("T5 降级执行要如实告知：响应里带 mode 元数据与引擎接口")
    from xlly_harness.server import routes_chat as rc

    check("普通输入没有 mode 元数据", rc._mode_meta("普通聊天") is None)
    for text, want_api in (("/goal 把测试补全", "/v1/mode/goal"),
                           ("/team 重构一下", "/v1/mode/team")):
        m = rc._mode_meta(text) or {}
        check("%s -> 指向引擎接口" % text.split()[0],
              m.get("engine_api") == want_api, m)
        check("  且明说『不进入引擎』", "不进入引擎" in str(m.get("notice")),
              m.get("notice"))
    mp = rc._mode_meta("/plan 看结构") or {}
    check("plan 明说没有写闸门", "没有写闸门" in str(mp.get("notice")), mp)

    # 响应体里必须带上（真机烟测抓到过 NameError：元数据算在线程里、响应拼在 start 里）
    orig = rc._run_turn
    rc._run_turn = lambda t, u: None          # 不真跑回合，避免调用模型
    try:
        body = rc.start({"text": "/goal 把测试补全", "session": "main"})
        check("start() 响应含 mode 元数据",
              isinstance(body, dict) and isinstance(body.get("mode"), dict), body)
        check("元数据里有引擎接口",
              (body.get("mode") or {}).get("engine_api") == "/v1/mode/goal", body)
        b2 = rc.start({"text": "普通聊天", "session": "main"})
        check("普通输入不塞 mode 键", "mode" not in (b2 or {}), b2)
    finally:
        rc._run_turn = orig


def t6_plan_mode():
    print("T6 plan 引擎：只拆解、不执行（TUI 计划模式入口）")
    from xlly_harness.server import routes_mode as RM
    from xlly_harness.agents import autopilot as AP

    orig = AP.plan

    def fake_plan(text, context="", planner=None):
        return {"title": text, "steps": [
            {"idx": 0, "title": "第一步", "task": "做 A"},
            {"idx": 1, "title": "第二步", "task": "做 B"}]}
    try:
        AP.plan = fake_plan
        body, code = RM.start("plan", "规划一个功能")
        jid = body.get("jid")
        check("plan 启动成功", code == 200 and jid, (code, body))
        done = _wait(jid, ("done", "failed", "paused", "error", "blocked"))
        job = done.get("job") or {}
        check("plan 任务正常结束", job.get("status") == "done", job)
        kinds = [e.get("kind") for e in (done.get("events") or [])]
        check("plan 有 planned 事件", "planned" in kinds, kinds)
        check("plan 步骤事件齐全", kinds.count("step_start") == 2, kinds)
        check("plan 结果带步骤数",
              (job.get("result") or {}).get("steps") == 2,
              job.get("result"))
    finally:
        AP.plan = orig


if __name__ == "__main__":
    t1_lifecycle()
    t2_single_instance()
    t3_stop_is_cooperative()
    t4_validation_and_persistence()
    t5_downgrade_metadata()
    t6_plan_mode()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("全部通过")
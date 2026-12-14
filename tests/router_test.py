# -*- coding: utf-8 -*-
"""确定性任务路由（P2a-2）的离线回归。

口径
----
· schema：goal 必填、id 缺省 t0/t1、deps 支持字符串/数组、重复 id 与未知依赖如实报错；
· 拓扑：同层按 id 字典序（可复现）；成环如实报错而不是死循环；
· 打分：角色匹配 > 工具重叠 > 通配；同分取 worker id 小的（确定性）；
· 分批：同批任务互不依赖（可并行），批之间是依赖屏障；slot 满则下一批；
· 过期只标注、不判失败；
· 工具 `route_tasks` 能直接调（agent 可用）。

纯离线：不调模型、不写盘。
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.agents import router as R  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


# ── 1. schema ────────────────────────────────────────────
def t1_schema():
    print("[1] 任务 schema 校验与补全")
    t = R.normalize_task({"goal": "查资料", "deps": "a,b", "role": "researcher"}, 3)
    check("缺省 id = t3", t["id"] == "t3", t["id"])
    check("deps 字符串解析", t["deps"] == ["a", "b"], t["deps"])
    check("role 保留", t["role"] == "researcher")
    try:
        R.normalize_task({"task": ""})
        check("空 goal 必须报错", False)
    except ValueError:
        check("空 goal 必须报错", True)
    tasks, errors = R.normalize_tasks([
        {"id": "a", "goal": "x"},
        {"id": "a", "goal": "y"},
        {"id": "b", "goal": "z", "deps": ["nope"]},
    ])
    check("重复 id 报错", any("重复" in e for e in errors), errors)
    check("未知依赖报错", any("不存在" in e for e in errors), errors)


# ── 2. 拓扑 ──────────────────────────────────────────────
def t2_topo():
    print("[2] 拓扑序与成环检测")
    tasks, _ = R.normalize_tasks([
        {"id": "c", "goal": "c", "deps": ["b"]},
        {"id": "b", "goal": "b", "deps": ["a"]},
        {"id": "a", "goal": "a"},
    ])
    order, errs = R.topo_order(tasks)
    check("链式顺序 a->b->c", order == ["a", "b", "c"] and not errs, (order, errs))
    cyc, _ = R.normalize_tasks([
        {"id": "x", "goal": "x", "deps": ["y"]},
        {"id": "y", "goal": "y", "deps": ["x"]},
    ])
    order2, errs2 = R.topo_order(cyc)
    check("成环如实报错", bool(errs2) and order2 == [], (order2, errs2))
    check("ready 只出无依赖的",
          [t["id"] for t in R.ready(tasks, set())] == ["a"])
    check("依赖完成后 ready 出 b",
          [t["id"] for t in R.ready(tasks, {"a"})] == ["b"])


# ── 3. 打分与确定性 ──────────────────────────────────────
def t3_score():
    print("[3] 能力打分：角色 > 工具 > 通配")
    t = R.normalize_task({"goal": "g", "role": "coder", "tools": ["run_shell"]})
    s_role, _ = R.score(t, {"id": "w1", "roles": ["coder"], "tools": []})
    s_tool, _ = R.score(t, {"id": "w2", "roles": ["researcher"],
                            "tools": ["run_shell"]})
    s_wild, _ = R.score(t, {"id": "w3", "roles": [], "tools": []})
    check("角色匹配 > 工具重叠", s_role > s_tool, (s_role, s_tool))
    check("工具重叠 > 通配", s_tool > s_wild, (s_tool, s_wild))


# ── 4. 分批 ──────────────────────────────────────────────
def t4_batches():
    print("[4] 分批：依赖屏障 + 并行槽位")
    tasks, _ = R.normalize_tasks([
        {"id": "a", "goal": "a"},
        {"id": "b", "goal": "b"},
        {"id": "c", "goal": "c", "deps": ["a", "b"]},
    ])
    res = R.plan(tasks, [{"id": "w1", "roles": [], "slots": 2}])
    check("a/b 同批并行", len(res["batches"]) == 2
          and {x["task"] for x in res["batches"][0]["items"]} == {"a", "b"},
          res["batches"])
    check("c 在下一批", [x["task"] for x in res["batches"][1]["items"]] == ["c"])

    chain, _ = R.normalize_tasks([
        {"id": "a", "goal": "a"}, {"id": "b", "goal": "b", "deps": ["a"]}])
    res2 = R.plan(chain, [{"id": "w1", "roles": [], "slots": 4}])
    check("依赖链即使槽位多也分批", len(res2["batches"]) == 2, res2["batches"])


# ── 5. 角色路由 + 过期标注 ───────────────────────────────
def t5_route():
    print("[5] 按角色路由到不同 worker；deadline 只标注")
    now = time.time()
    tasks, _ = R.normalize_tasks([
        {"id": "t1", "goal": "写码", "role": "coder", "deadline": now - 60},
        {"id": "t2", "goal": "查资料", "role": "researcher"},
    ])
    res = R.plan(tasks, [
        {"id": "w-code", "roles": ["coder"], "slots": 1},
        {"id": "w-research", "roles": ["researcher"], "slots": 1},
    ])
    got = {x["task"]: x["worker"] for x in res["batches"][0]["items"]}
    check("coder -> w-code / researcher -> w-research",
          got == {"t1": "w-code", "t2": "w-research"}, got)
    overdue = [x for x in res["batches"][0]["items"] if x.get("overdue")]
    check("过期任务被标注（不判失败）", [x["task"] for x in overdue] == ["t1"],
          overdue)


# ── 6. 工具入口 ──────────────────────────────────────────
def t6_tool():
    print("[6] 工具 route_tasks 可直接调")
    from xlly_harness.tools import load_builtin
    from xlly_harness.tools import registry as REG
    load_builtin()
    check("已注册", "route_tasks" in REG.TOOL_MAP)
    out = REG.TOOL_MAP["route_tasks"]([
        {"id": "a", "goal": "a"},
        {"id": "b", "goal": "b", "deps": ["a"]},
    ])
    check("输出含批次与 worker", out.startswith("[ok]") and "第 1 批" in out
          and "local" in out, out[:160])
    bad = REG.TOOL_MAP["route_tasks"]([{"id": "x", "goal": "x", "deps": ["y"]},
                                       {"id": "y", "goal": "y", "deps": ["x"]}])
    check("成环给可读错误", "[错误]" in bad or "[!!]" in bad, bad[:160])
    check("route_execute 已注册（真实派活入口）", "route_execute" in REG.TOOL_MAP)


# ── 7. 按计划真实派活（桩 runner）────────────────────────
def t7_execute_plan():
    print("[7] execute_plan：批内并行、批间屏障、结果聚合、失败标记")
    calls = []

    def runner(specs):
        calls.append([s["id"] for s in specs])
        return {s["id"]: "done:%s" % s["id"] for s in specs}

    tasks, _ = R.normalize_tasks([
        {"id": "a", "goal": "a"},
        {"id": "b", "goal": "b", "deps": ["a"]},
        {"id": "c", "goal": "c", "deps": ["b"]},
    ])
    res = R.execute_plan(tasks, [{"id": "w", "roles": [], "slots": 1}],
                         runner=runner)
    check("按依赖顺序分三批", calls == [["a"], ["b"], ["c"]], calls)
    check("结果聚合", res["results"].get("c") == "done:c", res["results"])
    check("全部成功", res["ok"] is True and res["failed"] == [])

    # 批内并行：两个无依赖任务，2 槽位 -> 一次 runner 调用带两条
    par, _ = R.normalize_tasks([{"id": "p", "goal": "p"},
                                {"id": "q", "goal": "q"}])
    calls.clear()
    R.execute_plan(par, [{"id": "w", "roles": [], "slots": 2}], runner=runner)
    check("同批并行一次派两条", calls == [["p", "q"]], calls)

    # 失败标记：结果以 [失败] 开头即计入 failed，且继续后续批次
    def bad(specs):
        return {s["id"]: ("[失败] boom" if s["id"] == "a" else "ok")
                for s in specs}

    res2 = R.execute_plan(tasks, runner=bad)
    check("失败被标记且不中断", res2["ok"] is False
          and res2["failed"] == ["a"] and "c" in res2["results"], res2["failed"])

    # 上限：单次最多 10 个任务
    many = [{"goal": "g%d" % i} for i in range(11)]
    ms, _ = R.normalize_tasks(many)
    res3 = R.execute_plan(ms, runner=runner)
    check("超过 10 个任务拒绝", res3["ok"] is False
          and any("上限" in e for e in res3["errors"]), res3["errors"])


# ── 8. 重试与汇总摘要（P2a-4）────────────────────────────
def t8_retry():
    print("[8] 重试：只重跑失败、次数用尽如实失败、摘要可读")
    n = {"i": 0}

    def flaky(specs):
        n["i"] += 1
        if n["i"] < 2:
            return {s["id"]: "[失败] 第一次" for s in specs}
        return {s["id"]: "ok" for s in specs}

    tasks, _ = R.normalize_tasks([{"id": "a", "goal": "a", "retries": 2}])
    res = R.execute_plan(tasks, runner=flaky, sleep=lambda s: None)
    check("重试后成功", res["ok"] and res["results"]["a"] == "ok", res)
    check("尝试 2 次", res["attempts"]["a"] == 2, res["attempts"])
    check("摘要含完成数", "完成 1/1" in R.summary(res), R.summary(res))

    def always_bad(specs):
        return {s["id"]: "[失败] 永远" for s in specs}

    res2 = R.execute_plan(tasks, runner=always_bad, sleep=lambda s: None)
    check("次数用尽仍失败", res2["ok"] is False, res2["ok"])
    check("尝试 = 1 + retries", res2["attempts"]["a"] == 3, res2["attempts"])
    txt = R.summary(res2)
    check("摘要写明失败与尝试次数", "失败" in txt and "3 次尝试" in txt, txt)


def main():
    print("[*] 确定性任务路由（离线）")
    t1_schema()
    t2_topo()
    t3_score()
    t4_batches()
    t5_route()
    t6_tool()
    t7_execute_plan()
    t8_retry()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("任务路由测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

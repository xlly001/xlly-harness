# -*- coding: utf-8 -*-
"""目标运行态按 goal_id 键控：跑新目标不再抹掉旧目标的熔断计数与进度。

背景（架构评审 P0-3）：原来只有一个全局单槽 goal_state.json，run_goal 直接覆盖
steps_executed/consec_fails/tokens；`/goal status <旧目标>` 看不到它当初跑到哪，
mark_interrupted 还可能把"状态里的那个目标"误标成 PAUSED。
运行：python tests/goal_state_test.py
"""
import atexit
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_gstate_test_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志句柄，再删数据根

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


def t1_isolation():
    print("T1 隔离：跑完 B 之后，A 的计数与进度仍在")
    from xlly_harness.goal_mode import state as S

    a = S.new_state("目标A", "A-001")
    S.record(a, "step", "A 的第一步", tokens=111)
    S.save_state(a)
    b = S.new_state("目标B", "B-002")
    S.record(b, "step", "B 的第一步", tokens=222)
    S.record(b, "step", "B 的第二步")
    S.save_state(b)

    ra, rb = S.load_state("A-001"), S.load_state("B-002")
    check("A 的 tokens 没被 B 覆盖", ra.get("tokens") == 111, ra.get("tokens"))
    check("A 的步数没被 B 覆盖", ra.get("steps_executed") == 1,
          ra.get("steps_executed"))
    check("B 自己记对了", rb.get("tokens") == 222 and rb.get("steps_executed") == 2,
          rb)
    check("当前槽 = 最近一次运行（兼容旧语义）",
          S.load_state().get("goal_id") == "B-002", S.load_state())
    check("未知 id 返回空而不是乱给", S.load_state("NOPE") == {}, S.load_state("NOPE"))


def t2_list_and_migration():
    print("T2 列表 + 旧数据平滑（状态里就是该目标时也能读到）")
    from xlly_harness.goal_mode import state as S
    import json

    recs = S.list_goal_states(10)
    ids = [r.get("goal_id") for r in recs]
    check("两个目标都在列表里", "A-001" in ids and "B-002" in ids, ids)
    check("按更新时间倒序", ids[0] == "B-002", ids)
    check("limit 生效", len(S.list_goal_states(1)) == 1, S.list_goal_states(1))

    # 模拟"旧数据"：删掉独立记录，只留当前槽 → 仍应能按 gid 读到
    p = S._per_goal_path("B-002")
    os.remove(p)
    got = S.load_state("B-002")
    check("旧数据（只有当前槽）也能按 gid 读回", got.get("tokens") == 222, got)


def t3_interrupt_guard():
    print("T3 中断只动自己的目标（不把别人的状态标成 PAUSED）")
    from xlly_harness.goal_mode import state as S
    from xlly_harness.goal_mode import engine as ge

    a = S.new_state("目标A", "A-001")
    S.set_state(a, S.GOAL_IN_PROGRESS, "")
    S.save_state(a)
    b = S.new_state("目标B", "B-002")
    S.set_state(b, S.GOAL_IN_PROGRESS, "")
    S.save_state(b)

    r1 = ge.mark_interrupted("测试中断", goal_id="A-001")
    check("指定 A -> A 落 PAUSED",
          S.load_state("A-001").get("state") == S.GOAL_PAUSED, r1)
    check("B 不受影响",
          S.load_state("B-002").get("state") == S.GOAL_IN_PROGRESS,
          S.load_state("B-002"))

    # 指定一个不存在的目标：不写盘、如实说明
    r2 = ge.mark_interrupted("测试中断", goal_id="C-003")
    check("未知目标不写盘", r2.get("state") == S.GOAL_PAUSED
          and "未改动" in str(r2.get("reason")), r2)
    check("当前槽没被这次调用改掉",
          S.load_state().get("state") == S.GOAL_IN_PROGRESS, S.load_state())


if __name__ == "__main__":
    t1_isolation()
    t2_list_and_migration()
    t3_interrupt_guard()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("全部通过")
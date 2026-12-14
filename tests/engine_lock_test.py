# -*- coding: utf-8 -*-
"""引擎单写者锁测试：并发拒绝、陈旧接管、只释放自己的、两个引擎入口共用。

背景（架构评审）：goal_state / team_state 都是全局单槽，而引擎现在有 CLI 与
服务端（/v1/mode/*）两个入口 —— 并发跑就是熔断计数与进度互相覆盖。
运行：python tests/engine_lock_test.py
"""
import atexit
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_lock_test_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志句柄，再删数据根

FAILS = []


def check(name, cond, detail=""):
    # [2026-10-15] detail 可能是元组/列表：原来写 `"  %s" % detail` 一旦断言失败
    # 就抛 TypeError（"not all arguments converted"），把"某条失败"变成"整份崩掉"。
    # 现在统一 str() 一次，失败信息一定打得出来。
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  " + str(detail)))
    if not cond:
        FAILS.append(name)


def t1_exclusive():
    print("T1 独占：第二个拿不到锁，且能说出谁在跑")
    from xlly_harness.agents import engine_lock as L

    ok1, i1 = L.acquire("目标模式")
    check("第一次上锁成功", ok1 is True and i1.get("token"), (ok1, i1))
    ok2, i2 = L.acquire("专家团")
    check("第二次被拒", ok2 is False, (ok2, i2))
    check("占用者信息里有 kind/pid", i2.get("kind") and i2.get("pid"), i2)
    msg = L.busy_message("目标模式", i2)
    check("拒绝文案说清了原因", "只允许一个引擎实例" in msg and "stop" in msg, msg)
    check("只释放自己的：错 token 不动锁", L.release("not-my-token") is False)
    check("自己的 token 能释放", L.release(i1["token"]) is True)
    ok3, i3 = L.acquire("专家团")
    check("释放后可以再上锁", ok3 is True, (ok3, i3))
    L.release(i3.get("token", ""))


def t2_stale_takeover():
    print("T2 陈旧锁自动接管（进程已死 / 超时 / 文件坏）")
    from xlly_harness.agents import engine_lock as L

    p = L._path()
    # ① pid 不存在
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"kind": "目标模式", "pid": 999999, "token": "dead",
                   "started": time.time()}, f)
    ok, info = L.acquire("专家团")
    check("死进程的锁会被接管", ok is True and info.get("token") != "dead",
          (ok, info))
    L.release(info.get("token", ""))
    # ② 超过 ttl
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"kind": "目标模式", "pid": os.getpid(), "token": "old",
                   "started": time.time() - 99999}, f)
    ok2, info2 = L.acquire("专家团", ttl=60)
    check("超时的锁会被接管", ok2 is True and info2.get("token") != "old",
          (ok2, info2))
    L.release(info2.get("token", ""))
    # ③ 锁文件损坏
    with open(p, "w", encoding="utf-8") as f:
        f.write("{ 不是 JSON")
    ok3, info3 = L.acquire("目标模式")
    check("坏锁文件不会把功能卡死", ok3 is True, (ok3, info3))
    L.release(info3.get("token", ""))
    check("残留的 .stale-* 留档存在（可排查）",
          any(".stale-" in x for x in os.listdir(os.path.dirname(p))),
          os.listdir(os.path.dirname(p)))


def t3_both_engines_share_lock():
    print("T3 两个引擎入口共用同一把锁（并发被如实拒绝，且不调模型）")
    from xlly_harness.agents import engine_lock as L
    from xlly_harness.agents import team_engine as te
    from xlly_harness.goal_mode import engine as ge

    ok, info = L.acquire("目标模式")
    try:
        r = ge.run_goal("探针目标：不该真的跑起来")
        check("goal 在锁被占时拒绝启动",
              r.get("engine_busy") is True and "只允许一个引擎实例" in str(r.get("reason")),
              r)
        t = te.run_team("探针目标：不该真的跑起来")
        check("team 在锁被占时拒绝启动",
              t.get("engine_busy") is True and "只允许一个引擎实例" in str(t.get("reason")),
              t)
        check("team 拒绝时也给出 report（前端不至于空屏）", bool(t.get("report")), t)
    finally:
        L.release(info.get("token", ""))

    # 释放后 goal 能正常进入（用桩 runner，避免真调模型）
    from xlly_harness.agents import autopilot as ap
    holds = {}
    orig_plan, orig_run = ap.plan, ap.run
    try:
        ap.plan = lambda t, **k: {"id": "L1", "steps": [{"title": "a"}]}
        ap.run = lambda g, **k: {"ok": True, "status": "done", "total": 1,
                                 "done": 1, "failed": 0, "skipped": 0,
                                 "pending": 0}
        r2 = ge.run_goal("锁释放后应该能跑")
        check("释放后能正常跑完", r2.get("state") == "GOAL_COMPLETED", r2)
        check("跑完把锁还回去了", L.peek() == {}, L.peek())
    finally:
        ap.plan, ap.run = orig_plan, orig_run


def t4_write_window_not_taken_over():
    """T4 创建者的**写入窗口**里不许接管（[2026-10-15] 本轮实跑修的竞态）。

    `acquire()` 用 `O_CREAT|O_EXCL` **先建空文件、再写 JSON**；对端若正好在这个
    窗口里读到"文件在、内容空"，原来的 `peek()` 返回 `{}` → `_stale({})` 恒真 →
    直接把**活跃锁**改名接管。后果是两个引擎同时跑 —— 正是这把锁要防的事。
    现在：刚建的（<2s）视为"正在写"，等它写完再判；很旧还读不出来才算陈旧。
    """
    print("T4 写入窗口：空文件 ≠ 陈旧锁")
    from xlly_harness.agents import engine_lock as L

    p = L._path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if os.path.exists(p):
        os.remove(p)

    # ① 刚建出来、内容还没写进去的窗口
    with open(p, "w", encoding="utf-8"):
        pass
    ok1, info1 = L.acquire("窗口中的活跃锁")
    check("刚建的空文件不得被接管（原来会抢锁）", ok1 is False, (ok1, info1))
    check("原锁文件仍在（没被改名接管）", os.path.exists(p), p)

    # ② 很旧还读不出来 = 上次崩在写之前 → 仍按陈旧接管（别修成永不接管）
    old = time.time() - 100000
    os.utime(p, (old, old))
    ok2, info2 = L.acquire("崩在半路的残骸")
    check("很旧的空文件仍按陈旧接管", ok2 is True, (ok2, info2))
    if ok2:
        L.release(info2.get("token", ""))


if __name__ == "__main__":
    t1_exclusive()
    t2_stale_takeover()
    t3_both_engines_share_lock()
    t4_write_window_not_taken_over()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("全部通过")
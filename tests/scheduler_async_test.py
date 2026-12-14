# -*- coding: utf-8 -*-
"""定时任务异步执行（P3-C）的离线回归。

背景
----
旧 `_tick()` 在调度线程里同步跑 `_run_task_once`：一个几分钟的长任务会把
所有后续定时任务和下一轮 tick 全部拖住。现在 tick 只做「到点认领 + 提交
线程池」，执行在 worker 线程里完成。

本套件钉住：
  1. `_tick()` 提交后**立即返回**（不阻塞）；
  2. 认领时写 `last_run`（下一轮不会重复触发）；
  3. 同一任务上一轮还在跑 → 本轮跳过；
  4. 跑完后从运行表摘掉，`last_run` 保留；
  5. 一次性任务跑完自动停用；
  6. `_shutdown()` 收尾不抛。

纯离线：临时数据根 + 桩 `_run_task_once`，不调模型、不联网。
"""
import os
import shutil
import sys
import tempfile
import time
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness import config  # noqa: E402
from xlly_harness.scheduler import runner as R  # noqa: E402
from xlly_harness.scheduler import store as S  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _TempRoot:
    def __enter__(self):
        self.old = config.ROOT_DIR
        self.dir = tempfile.mkdtemp(prefix="xlly-sched-")
        config.ROOT_DIR = self.dir
        return self.dir

    def __exit__(self, *exc):
        config.ROOT_DIR = self.old
        shutil.rmtree(self.dir, ignore_errors=True)
        return False


class _Stub:
    """替换 _run_task_once：记录调用、可控耗时。"""

    def __init__(self, seconds=1.0, result="ok"):
        self.seconds = seconds
        self.result = result
        self.calls = []

    def __call__(self, t):
        self.calls.append(t["id"])
        time.sleep(self.seconds)
        return self.result


def _wait_idle(timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not R.running():
            return True
        time.sleep(0.05)
    return False


def _reset():
    R._shutdown()
    R._RUNNING.clear()


# ── 1. 提交即返回 ────────────────────────────────────────
def t1_nonblocking():
    print("[1] _tick 提交后立即返回，任务在后台跑")
    _reset()
    with _TempRoot():
        old = R._run_task_once
        stub = _Stub(seconds=1.0)
        R._run_task_once = stub
        try:
            tid = S.add("every 1m", "跑一下", name="异步测试")
            task = [x for x in S.list_all() if x["id"] == tid][0]
            created = datetime.fromisoformat(task["created"])
            due = created + timedelta(minutes=2)
            t0 = time.monotonic()
            submitted = R._tick(now=due)
            cost = time.monotonic() - t0
            check("返回很快（<0.5s）", cost < 0.5, cost)
            check("提交了该任务", submitted == [tid], submitted)
            check("运行表里有它", tid in R.running(), R.running())
            check("last_run 已认领", bool(
                [x for x in S.list_all() if x["id"] == tid][0].get("last_run")))
            check("后台确实在跑", _wait_idle(3.0) and stub.calls == [tid], stub.calls)
            check("跑完摘表", not R.running(), R.running())
        finally:
            R._run_task_once = old
            R._shutdown()


# ── 2. 重叠跳过 ─────────────────────────────────────────
def t2_overlap():
    print("[2] 同一任务上一轮还在跑 -> 跳过本轮")
    _reset()
    with _TempRoot():
        old = R._run_task_once
        stub = _Stub(seconds=1.2)
        R._run_task_once = stub
        try:
            tid = S.add("every 1m", "慢活", name="重叠测试")
            task = [x for x in S.list_all() if x["id"] == tid][0]
            due = datetime.fromisoformat(task["created"]) + timedelta(minutes=2)
            R._tick(now=due)
            # 90 秒后再 tick：按 last_run(=due) 已到期，但上一轮还在跑
            again = R._tick(now=due + timedelta(seconds=90))
            check("本轮不再提交", again == [], again)
            check("只跑了一次", len(stub.calls) == 1, stub.calls)
            check("最终跑完", _wait_idle(4.0))
        finally:
            R._run_task_once = old
            R._shutdown()


# ── 3. 一次性任务跑完停用 ────────────────────────────────
def t3_once():
    print("[3] 一次性任务跑完自动停用")
    _reset()
    with _TempRoot():
        old = R._run_task_once
        stub = _Stub(seconds=0.1, result="done")
        R._run_task_once = stub
        try:
            tid = S.add("once 2026-01-01 08:00", "只跑一次", name="一次性")
            R._tick(now=datetime(2026, 6, 1, 9, 0))
            _wait_idle(3.0)
            task = [x for x in S.list_all() if x["id"] == tid][0]
            check("跑完停用", task["enabled"] is False, task["enabled"])
            check("调用一次", stub.calls == [tid], stub.calls)
        finally:
            R._run_task_once = old
            R._shutdown()


# ── 4. 未到期不触发 + shutdown ───────────────────────────
def t4_misc():
    print("[4] 未到期不提交；shutdown 收尾不抛")
    _reset()
    with _TempRoot():
        old = R._run_task_once
        stub = _Stub(seconds=0.01)
        R._run_task_once = stub
        try:
            S.add("every 1h", "一小时后", name="未到期")
            early = datetime.now()
            check("未到期不提交", R._tick(now=early) == [])
            R._shutdown()
            check("shutdown 后 running 为空", R.running() == [])
        finally:
            R._run_task_once = old
            R._shutdown()


def main():
    print("[*] 定时任务异步执行（离线）")
    t1_nonblocking()
    t2_overlap()
    t3_once()
    t4_misc()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("定时任务异步测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

# -*- coding: utf-8 -*-
"""回合并发准入（2026-11-03）的离线回归。

口径
----
· 同时执行 ≤ MAX_CONCURRENT_TURNS（env XLLY_MAX_CONCURRENT_TURNS）；
· 排队上限 = 并发数×4，满了直接拒绝（不再无限堆线程）；
· 单个回合排队超时（XLLY_TURN_QUEUE_TIMEOUT）→ 按繁忙结束，不进 agent；
· 排队时会推一条 queue 事件给前端；
· 拿到槽位的回合结束后必须归还（异常也要归还）。

纯离线：桩 turn/buffer，不启动服务、不调模型。
"""
import os
import sys
import threading
import time
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

from xlly_harness.server import routes_chat as RC  # noqa: E402

FAILS = []
_ENV = ("XLLY_MAX_CONCURRENT_TURNS", "XLLY_TURN_QUEUE_TIMEOUT")


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + (("  " + str(detail)) if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Buf:
    def __init__(self):
        self.events = []

    def push(self, event, data):
        self.events.append({"event": event, "data": data})


def _turn(tid="t1"):
    return types.SimpleNamespace(id=tid, session="main", workspace="default",
                                 buffer=_Buf())


class _Env:
    def __init__(self, max_turns=1, timeout=0.2):
        self.max_turns = max_turns
        self.timeout = timeout

    def __enter__(self):
        self.old = {k: os.environ.get(k) for k in _ENV}
        os.environ["XLLY_MAX_CONCURRENT_TURNS"] = str(self.max_turns)
        os.environ["XLLY_TURN_QUEUE_TIMEOUT"] = str(self.timeout)
        RC._reset_slots()
        return self

    def __exit__(self, *exc):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        RC._reset_slots()
        return False


# ── 1. 槽位：拿到 / 超时 / 归还 ─────────────────────────
def t1_slots():
    print("[1] 槽位：首个拿到、第二个排队超时、归还后可用")
    with _Env(max_turns=1, timeout=0.2):
        t1, t2 = _turn("t1"), _turn("t2")
        check("首个 started", RC._acquire_slot(t1) == "started")
        check("第二个 timeout", RC._acquire_slot(t2) == "timeout")
        check("排队时推了 queue 事件",
              any(e["event"] == "queue" for e in t2.buffer.events),
              t2.buffer.events)
        RC._release_slot()
        check("归还后可用", RC._acquire_slot(_turn("t3")) == "started")
        RC._release_slot()
        check("统计可用数恢复", RC._turn_stats()["available"] == 1,
              RC._turn_stats())


# ── 2. 队列满：直接拒绝 ─────────────────────────────────
def t2_full():
    print("[2] 队列满：直接 full，不再堆等待")
    with _Env(max_turns=1, timeout=10):
        t1 = _turn("t1")
        check("先占住", RC._acquire_slot(t1) == "started")
        old = RC._queue_limit
        RC._queue_limit = lambda: 0
        try:
            check("队列满 -> full", RC._acquire_slot(_turn("t2")) == "full")
        finally:
            RC._queue_limit = old
            RC._release_slot()


# ── 3. _run_turn：繁忙时不进 agent ──────────────────────
def t3_busy_run():
    print("[3] _run_turn 繁忙：推 error/end，不调 _run_turn_inner")
    with _Env(max_turns=1, timeout=0.1):
        holder = _turn("hold")
        check("占住槽位", RC._acquire_slot(holder) == "started")
        called = []
        old_inner = RC._run_turn_inner
        old_finish = RC._turns_finish
        RC._run_turn_inner = lambda turn, text: called.append(turn.id)
        RC._turns_finish = lambda tid: called.append("finish:" + tid)
        try:
            t = _turn("busy")
            RC._run_turn(t, "hi")
            evs = [e["event"] for e in t.buffer.events]
            check("推了 error + end", "error" in evs and "end" in evs, evs)
            check("没有进 agent", called == ["finish:busy"], called)
        finally:
            RC._run_turn_inner = old_inner
            RC._turns_finish = old_finish
            RC._release_slot()


# ── 4. 正常路径：槽位归还 ───────────────────────────────
def t4_normal_release():
    print("[4] 正常跑完必须归还槽位（异常也归还）")
    with _Env(max_turns=1, timeout=0.2):
        old_inner = RC._run_turn_inner
        old_finish = RC._turns_finish
        RC._turns_finish = lambda tid: None
        try:
            RC._run_turn_inner = lambda turn, text: None
            RC._run_turn(_turn("ok"), "hi")
            check("归还后可再拿", RC._acquire_slot(_turn("n")) == "started")
            RC._release_slot()

            def _boom(turn, text):
                raise RuntimeError("boom")

            RC._run_turn_inner = _boom
            try:
                RC._run_turn(_turn("bad"), "hi")
            except RuntimeError:
                pass          # 真实 inner 自己吞异常；测试桩抛出，只验证 finally 归还
            check("异常也归还", RC._acquire_slot(_turn("n2")) == "started")
            RC._release_slot()
        finally:
            RC._run_turn_inner = old_inner
            RC._turns_finish = old_finish


def main():
    print("[*] 回合并发准入（离线）")
    t1_slots()
    t2_full()
    t3_busy_run()
    t4_normal_release()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("回合准入测试全部通过（离线）")
    return 0


if __name__ == "__main__":
    sys.exit(main())

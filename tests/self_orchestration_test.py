# -*- coding: utf-8 -*-
"""单机自编排层回归（离线，不联网、不花钱）。

覆盖：
  · off/auto/force 三种模式与复杂度判断；
  · 单步成功、验收失败后修复一次、无验收标准 -> unknown；
  · 依赖失败 -> 后继步骤 blocked；
  · 执行器异常 -> 不冒充成功；
  · 目标理解失败 -> 退化单步；
  · 递归保护、事件流、历史追加；
  · T3d 统一派发：P=2 并发、对端失败本地兜底、排队不重复、dispatch 事件、
    证据投影（cmd+out）、写作用域冲突不并发。

运行：python tests/self_orchestration_test.py
"""
import os
import re
import sys
import tempfile
import threading
import time

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-selforch-")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from xlly_harness import config_loader as CL  # noqa: E402
from xlly_harness import config as C  # noqa: E402

C.apply(CL.load())

from xlly_harness.agent import self_orchestration as SO  # noqa: E402
from xlly_harness.protocol import journal as J  # noqa: E402
from xlly_harness.protocol import contract as PC  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


def _set_mode(v):
    os.environ[SO.MODE_ENV] = v


def _planner_one(goal, context=""):
    return {
        "ok": True,
        "understanding": {"goal": goal},
        "steps": [{
            "title": "执行一步",
            "task": "完成这一步",
            "acceptance_criteria": ["产出存在"],
            "outputs": ["out.txt"],
            "verifiers": [{"kind": "file_exists", "path": "out.txt"}],
        }],
    }


def _planner_two(goal, context=""):
    return {
        "ok": True,
        "understanding": {"goal": goal},
        "steps": [
            {"title": "第一步", "task": "先做第一步", "depends_on": [],
             "verifiers": [{"kind": "file_exists", "path": "a.txt"}]},
            {"title": "第二步", "task": "再做第二步", "depends_on": [0],
             "verifiers": [{"kind": "file_exists", "path": "b.txt"}]},
        ],
    }


def _verifier_ok(vs, cwd):
    return [{"kind": "file_exists", "ok": True, "detail": "存在"}]


def _verifier_unknown(vs, cwd):
    return []


def t0_default_off_in_tests():
    print("T0 测试/库模式默认 off；统一派发默认开")
    os.environ.pop(SO.MODE_ENV, None)
    os.environ.pop("XLLY_UNIFIED_DISPATCH", None)
    check("临时数据根默认 off", SO.mode() == "off", SO.mode())
    check("统一派发默认开启", SO._dispatch_enabled() is True,
          SO._dispatch_enabled())
    check("默认不接管复杂任务", not SO.should_take_over("先看日志，然后修复代码并跑测试"))


def t0b_portable_auto():
    print("T0b 便携 data 根（启动器）默认 auto")
    os.environ.pop(SO.MODE_ENV, None)
    old = getattr(C, "ROOT_DIR", "")
    try:
        C.ROOT_DIR = os.path.join(
            os.path.dirname(os.path.dirname(HERE)), "data")
        check("便携根默认 auto", SO.mode() == "auto", SO.mode())
        check("复杂任务接管", SO.should_take_over("先看日志，然后修复代码并跑测试"))
    finally:
        C.ROOT_DIR = old


def t1_modes():
    print("T1 模式与复杂度判断")
    _set_mode("off")
    check("off 不接管", SO.mode() == "off" and not SO.should_take_over("帮我修复 bug"))
    _set_mode("auto")
    check("auto 复杂任务接管", SO.should_take_over("先看日志，然后修复代码并跑测试"))
    check("auto 简单问答不接管", not SO.should_take_over("现在几点？"))
    _set_mode("force")
    check("force 接管非空任务", SO.should_take_over("随便"))
    check("force 不接管空任务", not SO.should_take_over("  "))


def t2_single_step_pass():
    print("T2 单步成功 + 历史/事件")
    _set_mode("force")
    events, calls = [], []
    history = []

    def loop(task, history, hook=None):
        calls.append(task)
        return "已完成这一步"

    res = SO.run_self_orchestrated(
        "做一个任务", history=history, hook=lambda e, d: events.append((e, d)),
        planner=_planner_one, loop_runner=loop, verifier_runner=_verifier_ok,
        persist=False)
    kinds = [e for e, _ in events]
    check("handled=True", res.get("handled") is True, res)
    check("ok=True", res.get("ok") is True, res)
    check("只调一次执行器", len(calls) == 1, calls)
    check("步骤 done", res["steps"][0]["status"] == "done", res["steps"][0])
    check("验收 pass", res["steps"][0]["verdict"]["verdict"] == "pass",
          res["steps"][0]["verdict"])
    check("历史追加 user/assistant",
          len(history) == 2 and history[0]["role"] == "user"
          and history[-1]["role"] == "assistant", history)
    _d = res["steps"][0].get("delivery") or {}
    check("T4 收据 ticket + 证据",
          _d.get("ticket") == PC.TICKET and bool(_d.get("evidence")), _d)
    check("T4 收据合法", PC.validate(_d) == [], PC.validate(_d))
    _ev = res["steps"][0].get("evidence") or []
    check("T4 证据是命令+输出摘要",
          bool(_ev) and all(e.get("cmd") and e.get("out") for e in _ev), _ev)
    check("事件齐全", all(k in kinds for k in (
        "self_orchestration_start", "self_orchestration_plan",
        "self_orchestration_step_start", "self_orchestration_verify",
        "self_orchestration_end")), kinds)


def t3_repair_once():
    print("T3 验收失败 -> 修复一次 -> 通过")
    _set_mode("force")
    calls = []
    state = {"n": 0}

    def loop(task, history, hook=None):
        calls.append(task)
        return "第一次不行" if len(calls) == 1 else "第二次修好了"

    def verifier(vs, cwd):
        state["n"] += 1
        return [{"kind": "file_exists", "ok": state["n"] >= 2, "detail": "检查"}]

    res = SO.run_self_orchestrated(
        "做一个任务", history=[], planner=_planner_one, loop_runner=loop,
        verifier_runner=verifier, max_attempts=1, persist=False)
    check("执行两次", len(calls) == 2, calls)
    check("第二次带修复提示", "修复回合" in calls[1], calls[1][:200])
    check("attempts=1", res["steps"][0]["attempts"] == 1, res["steps"][0])
    check("最终 pass", res["steps"][0]["verdict"]["verdict"] == "pass",
          res["steps"][0]["verdict"])
    check("最终 ok", res.get("ok") is True, res)


def t4_unknown_no_fake_pass():
    print("T4 没有验收标准 -> unknown，不冒充 pass")
    _set_mode("force")

    def planner(goal, context=""):
        return {"ok": True, "steps": [{"title": "写说明", "task": "写一段说明"}]}

    res = SO.run_self_orchestrated(
        "写一段说明", history=[], planner=planner,
        loop_runner=lambda task, history, hook=None: "一段说明",
        verifier_runner=_verifier_unknown, persist=False)
    check("verdict=unknown", res["steps"][0]["verdict"]["verdict"] == "unknown",
          res["steps"][0]["verdict"])
    check("摘要写未验证", "未验证" in res.get("output", ""), res.get("output"))
    _d = res["steps"][0].get("delivery") or {}
    check("T4 未验证收据 ticket", _d.get("ticket") == PC.TICKET, _d)
    check("T4 未验证收据有 caveat", bool(_d.get("caveats")), _d)
    check("T4 未验证收据被 validate 拒", bool(PC.validate(_d)), PC.validate(_d))


def t5_dependency_blocked():
    print("T5 依赖失败 -> 后继 blocked")
    _set_mode("force")

    def verifier(vs, cwd):
        return [{"kind": "file_exists", "ok": False, "detail": "不存在"}]

    res = SO.run_self_orchestrated(
        "两步任务", history=[], planner=_planner_two,
        loop_runner=lambda task, history, hook=None: "做了",
        verifier_runner=verifier, max_attempts=0, max_rounds=1,
        persist=False)
    check("第一步 failed", res["steps"][0]["status"] == "failed",
          res["steps"][0])
    check("第二步 blocked", res["steps"][1]["status"] == "blocked",
          res["steps"][1])
    check("整体 ok=False", res.get("ok") is False, res)
    check("摘要写未完成", "未完成" in res.get("output", ""), res.get("output"))


def t6_executor_failure():
    print("T6 执行器异常 -> 失败，不冒充成功")
    _set_mode("force")

    def boom(task, history, hook=None):
        raise RuntimeError("模拟执行器故障")

    res = SO.run_self_orchestrated(
        "做一个任务", history=[], planner=_planner_one, loop_runner=boom,
        verifier_runner=_verifier_ok, persist=False)
    check("ok=False", res.get("ok") is False, res)
    check("结果包含失败", "失败" in res.get("output", ""), res.get("output"))
    check("步骤 failed", res["steps"][0]["status"] == "failed", res["steps"][0])


def t7_plan_fallback():
    print("T7 目标理解失败 -> 退化单步")
    _set_mode("force")

    def planner(goal, context=""):
        raise RuntimeError("模拟理解失败")

    res = SO.run_self_orchestrated(
        "做一个任务", history=[], planner=planner,
        loop_runner=lambda task, history, hook=None: "做了",
        verifier_runner=_verifier_unknown, persist=False)
    check("plan.fallback=True", res["plan"].get("fallback") is True, res["plan"])
    check("仍有一个步骤", len(res["steps"]) == 1, res["steps"])
    check("未验证被标注", "未验证" in res.get("output", ""), res.get("output"))


def t8_recursive_guard():
    print("T8 递归保护")
    _set_mode("force")
    SO._RUN.active = True
    try:
        check("运行中不接管", not SO.should_take_over("任务"))
        r = SO.run_self_orchestrated("任务", history=[], persist=False)
        check("运行中直接返回 not handled", r.get("handled") is False, r)
    finally:
        SO._RUN.active = False


def t9_trace_off():
    print("T9 trace/journal 关闭 -> 空 trace_id、不落文件")
    os.environ.pop("XLLY_TRACE", None)
    _set_mode("force")
    res = SO.run_self_orchestrated(
        "做一个任务", history=[], planner=_planner_one,
        loop_runner=lambda task, history, hook=None: "做了",
        verifier_runner=_verifier_ok, persist=False)
    check("trace_id 为空", res.get("trace_id") == "", res.get("trace_id"))
    check("没有 journal 目录",
          not os.path.exists(os.path.join(C.ROOT_DIR, "journal")),
          os.path.join(C.ROOT_DIR, "journal"))


def t10_trace_journal():
    print("T10 trace/journal 开启 -> trace_id、事件流、prev 链、verdict 证据")
    os.environ["XLLY_TRACE"] = "1"
    _set_mode("force")
    try:
        res = SO.run_self_orchestrated(
            "做一个任务", history=[], planner=_planner_one,
            loop_runner=lambda task, history, hook=None: "完成",
            verifier_runner=_verifier_ok, persist=True)
    finally:
        os.environ.pop("XLLY_TRACE", None)
    tid = str(res.get("trace_id") or "")
    check("trace_id 格式", bool(re.match(r"^xl-[0-9a-f]{16}$", tid)), tid)
    events = J.read(tid)
    kinds = [e.get("kind") for e in events]
    check("事件含 goal/plan/artifact/verdict",
          all(k in kinds for k in ("goal", "plan", "artifact", "verdict")),
          kinds)
    check("prev 链连续",
          all(e.get("prev") == (events[i - 1].get("id") if i else 0)
              for i, e in enumerate(events)), events)
    check("verify_chain 通过", J.verify_chain(tid).get("ok") is True,
          J.verify_chain(tid))
    v = [e for e in events if e.get("kind") == "verdict"]
    check("verdict 证据非空", bool(v and v[-1].get("evidence")), v)
    check("空证据 verdict 被拒",
          J.append("verdict", {"x": 1}, trace_id=tid, evidence=[]) == -1)
    run_log = os.path.join(C.ROOT_DIR, "self_orchestration",
                           "%s.json" % res.get("run_id"))
    check("运行记录含 trace_id 并落盘", os.path.exists(run_log)
          and tid in open(run_log, encoding="utf-8").read(), run_log)


class _FakePeer:
    def __init__(self, ok=True, available=True, result="peer done"):
        self.name = "peer"
        self._ok = ok
        self._available = available
        self._result = result
        self.calls = 0

    def available(self):
        return self._available

    def run(self, step, ctx):
        self.calls += 1
        if self._ok:
            return {"ok": True, "result": self._result, "worker": "peer",
                    "error": "", "trace_id": ctx.get("trace_id") or "",
                    "evidence": [{"kind": "test", "ok": True}]}
        return {"ok": False, "result": "", "worker": "peer",
                "error": "peer failed", "trace_id": ctx.get("trace_id") or "",
                "evidence": []}


def t11_dispatch_off_ignores_workers():
    print("T11 统一派发显式关闭 -> 忽略 workers，仍走旧 _call_loop")
    os.environ["XLLY_UNIFIED_DISPATCH"] = "0"
    _set_mode("force")
    peer = _FakePeer()
    calls = []

    def loop(task, history, hook=None):
        calls.append(task)
        return "local done"

    try:
        res = SO.run_self_orchestrated(
            "做一个任务", history=[], planner=_planner_one, loop_runner=loop,
            verifier_runner=_verifier_ok, workers=[peer], persist=False)
    finally:
        os.environ.pop("XLLY_UNIFIED_DISPATCH", None)
    check("dispatch=False", res.get("dispatch") is False, res.get("dispatch"))
    check("parallelism=1", res.get("parallelism") == 1, res.get("parallelism"))
    check("peer 未被调用", peer.calls == 0, peer.calls)
    check("仍走本地 loop", len(calls) == 1 and "local done" in res["output"],
          calls)


def t12_dispatch_local_p1():
    print("T12 统一派发开启 + 单 LocalWorker -> P=1 输出等价")
    os.environ["XLLY_UNIFIED_DISPATCH"] = "1"
    _set_mode("force")
    try:
        calls = []
        def loop(task, history, hook=None):
            calls.append(task)
            return "local done"
        res = SO.run_self_orchestrated(
            "做一个任务", history=[], planner=_planner_one, loop_runner=loop,
            verifier_runner=_verifier_ok, persist=False)
    finally:
        os.environ.pop("XLLY_UNIFIED_DISPATCH", None)
    check("dispatch=True", res.get("dispatch") is True, res.get("dispatch"))
    check("本地执行一次", len(calls) == 1, calls)
    check("结果等价", res["steps"][0]["result"] == "local done",
          res["steps"][0])


def t13_peer_used():
    print("T13 统一派发开启 + PeerWorker 可用 -> 用对端结果")
    os.environ["XLLY_UNIFIED_DISPATCH"] = "1"
    _set_mode("force")
    peer = _FakePeer(ok=True, available=True)
    try:
        res = SO.run_self_orchestrated(
            "做一个任务", history=[], planner=_planner_one,
            loop_runner=lambda task, history, hook=None: "local done",
            verifier_runner=_verifier_ok, workers=[peer], persist=False)
    finally:
        os.environ.pop("XLLY_UNIFIED_DISPATCH", None)
    check("peer 被调用一次", peer.calls == 1, peer.calls)
    check("结果来自 peer", "peer done" in res["output"], res["output"])
    check("步骤记录 worker", res["steps"][0].get("worker") == "peer",
          res["steps"][0])


def t14_peer_unavailable_local():
    print("T14 PeerWorker 不可用 -> 自动本地兜底")
    os.environ["XLLY_UNIFIED_DISPATCH"] = "1"
    _set_mode("force")
    peer = _FakePeer(ok=True, available=False)
    calls = []

    def loop(task, history, hook=None):
        calls.append(task)
        return "local done"

    try:
        res = SO.run_self_orchestrated(
            "做一个任务", history=[], planner=_planner_one, loop_runner=loop,
            verifier_runner=_verifier_ok, workers=[peer], persist=False)
    finally:
        os.environ.pop("XLLY_UNIFIED_DISPATCH", None)
    check("peer 未被调用", peer.calls == 0, peer.calls)
    check("本地兜底执行", len(calls) == 1 and "local done" in res["output"],
          calls)


def t15_peer_failure_local():
    print("T15 PeerWorker 失败 -> 自动本地兜底")
    os.environ["XLLY_UNIFIED_DISPATCH"] = "1"
    _set_mode("force")
    peer = _FakePeer(ok=False, available=True)
    calls = []

    def loop(task, history, hook=None):
        calls.append(task)
        return "local done"

    try:
        res = SO.run_self_orchestrated(
            "做一个任务", history=[], planner=_planner_one, loop_runner=loop,
            verifier_runner=_verifier_ok, workers=[peer], persist=False)
    finally:
        os.environ.pop("XLLY_UNIFIED_DISPATCH", None)
    check("peer 尝试一次", peer.calls == 1, peer.calls)
    check("本地兜底执行", len(calls) == 1 and "local done" in res["output"],
          calls)


def _planner_two_free(goal, context=""):
    """两个互不依赖的步骤：给 P=2 并发派发用。"""
    return {
        "ok": True,
        "steps": [
            {"title": "A", "task": "做 A",
             "verifiers": [{"kind": "file_exists", "path": "a.txt"}]},
            {"title": "B", "task": "做 B",
             "verifiers": [{"kind": "file_exists", "path": "b.txt"}]},
        ],
    }


class _TrackPeer:
    """照真实返回契约做的假对端（ok/result/worker/error/evidence/queued）。"""

    def __init__(self, name, ok=True, queued=False, evidence=None):
        self.name = name
        self._ok = bool(ok)
        self._queued = bool(queued)
        self._evidence = list(evidence or [])
        self.calls = 0
        self._lock = threading.Lock()

    def available(self):
        return True

    def run(self, step, ctx):
        with self._lock:
            self.calls += 1
        if self._queued:
            return {"ok": False, "result": "", "worker": self.name,
                    "queued": True, "error": "已排队，等对端回传",
                    "trace_id": str(ctx.get("trace_id") or ""),
                    "evidence": []}
        if not self._ok:
            return {"ok": False, "result": "", "worker": self.name,
                    "error": "peer failed",
                    "trace_id": str(ctx.get("trace_id") or ""),
                    "evidence": []}
        return {"ok": True, "result": "%s done" % self.name,
                "worker": self.name, "error": "",
                "trace_id": str(ctx.get("trace_id") or ""),
                "evidence": self._evidence}


class _ConcurrentTracker:
    def __init__(self):
        self.lock = threading.Lock()
        self.active = 0
        self.max_active = 0
        self.calls = 0

    def enter(self):
        with self.lock:
            self.calls += 1
            self.active += 1
            self.max_active = max(self.max_active, self.active)

    def leave(self):
        with self.lock:
            self.active -= 1


class _LivelyPeer(_TrackPeer):
    def __init__(self, name, tracker, delay=0.08):
        super().__init__(name, evidence=[{"kind": "task", "cmd": "peer",
                                          "out": name, "ok": True}])
        self._tracker = tracker
        self._delay = delay

    def run(self, step, ctx):
        self._tracker.enter()
        try:
            time.sleep(self._delay)
            return super().run(step, ctx)
        finally:
            self._tracker.leave()


class _RecoverPeer(_TrackPeer):
    """先回 queued，poll 时按 done 返回完成结果。"""

    def __init__(self, name, done=True):
        super().__init__(name, queued=True)
        self.done = bool(done)
        self.polls = 0

    def poll(self, step, ctx=None):
        self.polls += 1
        if not self.done:
            return {"ok": False, "queued": True, "result": "",
                    "worker": self.name, "error": "还在跑",
                    "trace_id": str((ctx or {}).get("trace_id") or ""),
                    "evidence": []}
        return {"ok": True, "queued": False, "result": "回捞完成",
                "worker": self.name, "error": "",
                "trace_id": str(step.get("trace_id")
                                or (ctx or {}).get("trace_id") or ""),
                "evidence": [{"kind": "task", "cmd": "poll",
                              "out": "ok", "ok": True}]}


def t16_parallel_two_peers():
    print("T16 P=2 -> 两个独立步骤并发派给两个对端")
    os.environ["XLLY_UNIFIED_DISPATCH"] = "1"
    _set_mode("force")
    tr = _ConcurrentTracker()
    p1, p2 = _LivelyPeer("p1", tr), _LivelyPeer("p2", tr)
    try:
        res = SO.run_self_orchestrated(
            "两步任务", history=[], planner=_planner_two_free,
            loop_runner=lambda task, history, hook=None: "local done",
            verifier_runner=_verifier_ok, workers=[p1, p2], persist=False)
    finally:
        os.environ.pop("XLLY_UNIFIED_DISPATCH", None)
    check("parallelism=3", res.get("parallelism") == 3, res.get("parallelism"))
    check("两个对端各一次", p1.calls == 1 and p2.calls == 1,
          (p1.calls, p2.calls))
    check("真的并发", tr.max_active >= 2, tr.max_active)
    check("结果来自对端", "p1 done" in res.get("output", "")
          and "p2 done" in res.get("output", ""), res.get("output"))
    check("步骤记录 worker",
          {res["steps"][0].get("worker"), res["steps"][1].get("worker")}
          == {"p1", "p2"}, [s.get("worker") for s in res["steps"]])
    check("ok=True", res.get("ok") is True, res)


def t17_parallel_peer_fail_local_fallback():
    print("T17 对端失败 -> 远端槽位顺序本地兜底")
    os.environ["XLLY_UNIFIED_DISPATCH"] = "1"
    _set_mode("force")
    p1 = _TrackPeer("p1", ok=False)
    p2 = _TrackPeer("p2", ok=False)
    calls = []

    def loop(task, history, hook=None):
        calls.append(task)
        return "local done"

    try:
        res = SO.run_self_orchestrated(
            "两步任务", history=[], planner=_planner_two_free,
            loop_runner=loop, verifier_runner=_verifier_ok,
            workers=[p1, p2], persist=False)
    finally:
        os.environ.pop("XLLY_UNIFIED_DISPATCH", None)
    check("对端各试一次", p1.calls == 1 and p2.calls == 1, (p1.calls, p2.calls))
    check("本地兜底两次", len(calls) == 2, calls)
    check("结果来自本地",
          all("local done" in str(s.get("result") or "")
              for s in res["steps"]), res["steps"])
    check("ok=True", res.get("ok") is True, res)


def t18_peer_queued_not_duplicated():
    print("T18 对端排队 -> status=queued，本地不重跑")
    os.environ["XLLY_UNIFIED_DISPATCH"] = "1"
    _set_mode("force")
    peer = _TrackPeer("p1", queued=True)
    calls = []

    def loop(task, history, hook=None):
        calls.append(task)
        return "local done"

    try:
        res = SO.run_self_orchestrated(
            "做一个任务", history=[], planner=_planner_one, loop_runner=loop,
            verifier_runner=_verifier_ok, workers=[peer], persist=False)
    finally:
        os.environ.pop("XLLY_UNIFIED_DISPATCH", None)
    check("对端只投一次", peer.calls == 1, peer.calls)
    check("本地不重跑", len(calls) == 0, calls)
    check("status=queued", res["steps"][0].get("status") == "queued",
          res["steps"][0])
    check("ok=False", res.get("ok") is False, res)
    check("摘要写排队", "排队" in res.get("output", ""), res.get("output"))


def t19_dispatch_journal():
    print("T19 派发事件入账：worker / 幂等键 / 租约")
    os.environ["XLLY_TRACE"] = "1"
    os.environ["XLLY_UNIFIED_DISPATCH"] = "1"
    _set_mode("force")
    peer = _TrackPeer("p1", evidence=[{"kind": "task", "cmd": "peer",
                                       "out": "ok", "ok": True}])
    try:
        res = SO.run_self_orchestrated(
            "做一个任务", history=[], planner=_planner_one,
            loop_runner=lambda task, history, hook=None: "local done",
            verifier_runner=_verifier_ok, workers=[peer], persist=False)
    finally:
        os.environ.pop("XLLY_TRACE", None)
        os.environ.pop("XLLY_UNIFIED_DISPATCH", None)
    tid = str(res.get("trace_id") or "")
    events = J.read(tid)
    kinds = [e.get("kind") for e in events]
    check("有 dispatch 事件", "dispatch" in kinds, kinds)
    d = [e for e in events if e.get("kind") == "dispatch"]
    check("dispatch 带 worker + 幂等键",
          bool(d) and d[-1].get("payload", {}).get("worker") == "p1"
          and bool(d[-1].get("payload", {}).get("idem_key")), d[-1:])


def t20_evidence_projection():
    print("T20 证据投影：cmd 列表压成字符串，out 取 detail")
    ev = SO._evidence_of([
        {"kind": "shell", "cmd": ["python", "tests/x_test.py"],
         "ok": True, "detail": "rc=0"},
        {"kind": "file_exists", "path": "out.txt", "ok": False},
    ])
    check("cmd 列表被压平", ev and ev[0].get("cmd") == "python tests/x_test.py",
          ev)
    check("out 取 detail", ev and ev[0].get("out") == "rc=0", ev)
    check("失败项也收为证据",
          len(ev) == 2 and ev[1].get("cmd") == "file_exists path=out.txt", ev)


def t21_lease_idempotent():
    print("T21 租约幂等：同一子任务只能被认领一次")
    from xlly_harness.core import dispatch as D
    key = "test-lease-" + os.urandom(4).hex()
    a = D.claim(key, "w1")
    b = D.claim(key, "w2")
    check("首次认领成功", bool(a.get("lease_id")), a)
    check("第二次被拒", b == {}, b)
    check("释放后可用",
          D.release(key, a.get("lease_id")) and bool(D.claim(key).get("lease_id")),
          D.lease_of(key))
    D.release(key)


def _planner_shared_output(goal, context=""):
    """两个独立步骤写同一路径：不允许同批并发。"""
    return {
        "ok": True,
        "steps": [
            {"title": "A", "task": "写 A", "outputs": ["shared.txt"],
             "verifiers": [{"kind": "file_exists", "path": "shared.txt"}]},
            {"title": "B", "task": "写 B", "outputs": ["shared.txt"],
             "verifiers": [{"kind": "file_exists", "path": "shared.txt"}]},
        ],
    }


def t22_write_scope_no_parallel():
    print("T22 写作用域冲突 -> 同批不并发")
    steps = [
        {"idx": 0, "outputs": ["src/"]},
        {"idx": 1, "outputs": ["src/a.py"]},
        {"idx": 2, "outputs": ["docs/x.md"]},
    ]
    check("目录/子路径冲突不同批",
          SO._batch_ready([0, 1, 2], steps, 3) == [0, 2],
          SO._batch_ready([0, 1, 2], steps, 3))
    os.environ["XLLY_UNIFIED_DISPATCH"] = "1"
    _set_mode("force")
    tr = _ConcurrentTracker()
    p1, p2 = _LivelyPeer("p1", tr), _LivelyPeer("p2", tr)
    try:
        res = SO.run_self_orchestrated(
            "共享产物", history=[], planner=_planner_shared_output,
            loop_runner=lambda task, history, hook=None: "local done",
            verifier_runner=_verifier_ok, workers=[p1, p2], persist=False)
    finally:
        os.environ.pop("XLLY_UNIFIED_DISPATCH", None)
    check("两个步骤都完成",
          all(s.get("status") == "done" for s in res["steps"]), res["steps"])
    check("同路径不并发", tr.max_active == 1, tr.max_active)


def t23_queued_recover():
    print("T23 排队回捞 -> 对端完成后主端续跑")
    os.environ["XLLY_UNIFIED_DISPATCH"] = "1"
    _set_mode("force")
    p = _RecoverPeer("p1", done=True)
    try:
        res = SO.run_self_orchestrated(
            "排队回捞", history=[], planner=_planner_one,
            loop_runner=lambda task, history, hook=None: "local done",
            verifier_runner=_verifier_ok, workers=[p], persist=False)
    finally:
        os.environ.pop("XLLY_UNIFIED_DISPATCH", None)
    st = res["steps"][0]
    check("回捞后 done", st.get("status") == "done" and res.get("ok"), st)
    check("结果来自回捞", st.get("result") == "回捞完成", st.get("result"))
    check("证据保留", bool(st.get("evidence")), st.get("evidence"))
    check("至少轮询一次", p.polls >= 1, p.polls)
    check("租约已释放", not st.get("lease_id"), st.get("lease_id"))

    p2 = _RecoverPeer("p2", done=False)
    os.environ["XLLY_UNIFIED_DISPATCH"] = "1"
    try:
        res2 = SO.run_self_orchestrated(
            "排队未完成", history=[], planner=_planner_one,
            loop_runner=lambda task, history, hook=None: "local done",
            verifier_runner=_verifier_ok, workers=[p2], persist=False)
    finally:
        os.environ.pop("XLLY_UNIFIED_DISPATCH", None)
    st2 = res2["steps"][0]
    check("未完成仍 queued",
          st2.get("status") == "queued" and not res2.get("ok"), st2)
    check("未完成保留租约", bool(st2.get("lease_id")), st2.get("lease_id"))


def t24_route_hint_wired():
    print("T24 T5 路由建议接线 -> plan/step/journal 写入 strategy_hint，不改执行路径")
    # 合法策略名集合（与 arch/catalog.STRATEGIES 对齐）。
    _VALID = {"react", "port", "frugal", "cascade", "tournament", "fleet"}

    # 1) 有对端（peers）：route 应建议 fleet，且写入 plan/step。
    os.environ["XLLY_UNIFIED_DISPATCH"] = "1"
    os.environ["XLLY_TRACE"] = "1"
    _set_mode("force")
    peer = _FakePeer(ok=True, available=True)
    try:
        res = SO.run_self_orchestrated(
            "路由建议", history=[], planner=_planner_one,
            loop_runner=lambda task, history, hook=None: "local done",
            verifier_runner=_verifier_ok, workers=[peer], persist=True)
    finally:
        os.environ.pop("XLLY_UNIFIED_DISPATCH", None)
        os.environ.pop("XLLY_TRACE", None)
    ph = (res.get("plan") or {}).get("strategy_hint")
    check("peers 时 plan.strategy_hint=fleet", ph == "fleet", ph)
    check("strategy_hint 是合法策略名", ph in _VALID, ph)
    check("peers 时每步 strategy_hint=fleet",
          all(s.get("strategy_hint") == "fleet" for s in res.get("steps", [])),
          [s.get("strategy_hint") for s in res.get("steps", [])])
    # 执行路径未被建议改写：dispatch 仍为开启、对端被用。
    check("执行路径未变：dispatch 开启", res.get("dispatch") is True,
          res.get("dispatch"))
    check("执行路径未变：对端被用", peer.calls == 1, peer.calls)
    # journal "plan" 事件携带 strategy_hint=fleet。
    events = J.read(str(res.get("trace_id") or ""))
    plan_ev = [e for e in events if e.get("kind") == "plan"]
    check("plan 事件存在", bool(plan_ev), [e.get("kind") for e in events])
    if plan_ev:
        check("plan 事件带 strategy_hint=fleet",
              (plan_ev[-1].get("payload") or {}).get("strategy_hint") == "fleet",
              (plan_ev[-1].get("payload") or {}).get("strategy_hint"))

    # 2) 无对端、单候选：route 应建议 react（不改变默认 react 路径）。
    os.environ["XLLY_UNIFIED_DISPATCH"] = "1"
    os.environ["XLLY_TRACE"] = "1"
    _set_mode("force")
    try:
        res2 = SO.run_self_orchestrated(
            "路由建议无对端", history=[], planner=_planner_one,
            loop_runner=lambda task, history, hook=None: "local done",
            verifier_runner=_verifier_ok, workers=None, persist=True)
    finally:
        os.environ.pop("XLLY_UNIFIED_DISPATCH", None)
        os.environ.pop("XLLY_TRACE", None)
    ph2 = (res2.get("plan") or {}).get("strategy_hint")
    check("无 peers 时 plan.strategy_hint=react", ph2 == "react", ph2)
    check("无 peers 时每步 strategy_hint=react",
          all(s.get("strategy_hint") == "react" for s in res2.get("steps", [])),
          [s.get("strategy_hint") for s in res2.get("steps", [])])
    check("执行路径未变：本地兜底仍成功", res2.get("ok") is True, res2.get("ok"))

    # 3) 异常隔离：route 抛错时 _route_hint 退回 react，不影响执行。
    from xlly_harness.arch import catalog as _CAT
    _orig = _CAT.route
    try:
        def _boom(f):
            raise RuntimeError("boom")
        _CAT.route = _boom
        os.environ["XLLY_UNIFIED_DISPATCH"] = "1"
        _set_mode("force")
        try:
            res3 = SO.run_self_orchestrated(
                "路由异常隔离", history=[], planner=_planner_one,
                loop_runner=lambda task, history, hook=None: "local done",
                verifier_runner=_verifier_ok, workers=[_FakePeer()],
                persist=False)
        finally:
            os.environ.pop("XLLY_UNIFIED_DISPATCH", None)
        ph3 = (res3.get("plan") or {}).get("strategy_hint")
        check("route 异常 -> 退回 react", ph3 == "react", ph3)
        check("route 异常不影响执行", res3.get("ok") is True, res3.get("ok"))
    finally:
        _CAT.route = _orig


def t25_caps_select_workers():
    print("T25 R3.1 caps 能力卡调度：只派给匹配对端，无匹配本地兜底，不触发 ensure_loaded")
    from xlly_harness.agents_lang import caps as _CAPS
    from xlly_harness.core import dispatch as _D

    import tempfile
    cap_path = os.path.join(tempfile.mkdtemp(prefix="xlly-caps-"),
                            "agents_lang_caps.json")
    _orig_store_path = _CAPS.store_path
    _CAPS.store_path = lambda: cap_path
    try:
        _CAPS.store("gpu-node", {"tools": {"tags": ["gpu", "python"]}})
        _CAPS.store("cpu-node", {"tools": {"tags": ["cpu", "python"]}})

        # 红线守卫：整段测试期间 tools.ensure_loaded 绝不能被调用。
        import xlly_harness.tools as _TOOLS
        _ensured = {"n": 0}
        _orig_ensure = getattr(_TOOLS, "ensure_loaded", None)

        def _guard(*a, **k):
            _ensured["n"] += 1
            return None
        _TOOLS.ensure_loaded = _guard

        class _CapPeer:
            is_local = False

            def __init__(self, name, available=True):
                self.name = name
                self._avail = available
                self.calls = 0

            def available(self):
                return self._avail

            def run(self, step, ctx):
                self.calls += 1
                return {"ok": True, "result": "peer:%s" % self.name,
                        "worker": self.name, "error": "",
                        "trace_id": ctx.get("trace_id") or "", "evidence": []}

        gpu, cpu = _CapPeer("gpu-node"), _CapPeer("cpu-node")
        peers = [gpu, cpu]

        # 1) required_caps=["gpu"] -> 只选 gpu-node。
        sel = _D.select_workers(peers, ["gpu"])
        check("只选 gpu-node", [w.name for w in sel] == ["gpu-node"],
              [w.name for w in sel])

        # 2) 空 / None 需求 -> 原样返回。
        check("空需求不过滤", _D.select_workers(peers, []) == peers,
              [w.name for w in _D.select_workers(peers, [])])
        check("None 不过滤", _D.select_workers(peers, None) == peers,
              [w.name for w in _D.select_workers(peers, None)])

        # 3) required_caps=["npu"] -> 没人匹配 -> 返回 []（之后本地兜底）。
        check("无匹配返回空", _D.select_workers(peers, ["npu"]) == [],
              [w.name for w in _D.select_workers(peers, ["npu"])])

        # 4) 缓存缺失 -> 降级纳入（宁多派不误杀）。
        try:
            os.remove(cap_path)
        except OSError:
            pass
        _CAPS._MEM = {"ts": 0.0, "caps": None}
        sel2 = _D.select_workers(peers, ["cpu"])
        check("缓存缺失降级纳入", "cpu-node" in [w.name for w in sel2],
              [w.name for w in sel2])

        # 还原缓存，进入集成验证。
        _CAPS.store("gpu-node", {"tools": {"tags": ["gpu", "python"]}})
        _CAPS.store("cpu-node", {"tools": {"tags": ["cpu", "python"]}})

        # 5) 集成：required_caps=["gpu"] 的步骤只派给 gpu-node。
        os.environ["XLLY_UNIFIED_DISPATCH"] = "1"
        _set_mode("force")

        def _planner_gpu(goal, context=""):
            return {"ok": True, "understanding": {"goal": goal},
                    "steps": [{"title": "GPU 任务", "task": "用 GPU 算",
                               "acceptance_criteria": ["产出存在"],
                               "outputs": ["out.txt"],
                               "required_caps": ["gpu"],
                               "verifiers": [{"kind": "file_exists",
                                              "path": "out.txt"}]}]}

        local_calls = []
        try:
            res = SO.run_self_orchestrated(
                "gpu 任务", history=[], planner=_planner_gpu,
                loop_runner=lambda task, history, hook=None: (
                    local_calls.append(task) or "local done"),
                verifier_runner=_verifier_ok, workers=[gpu, cpu],
                persist=False)
        finally:
            os.environ.pop("XLLY_UNIFIED_DISPATCH", None)
        check("gpu 步骤只派给 gpu-node", gpu.calls == 1 and cpu.calls == 0,
              str((gpu.calls, cpu.calls)))
        check("gpu 步骤结果来自对端", "peer:gpu-node" in res["output"],
              res["output"])
        check("gpu 步骤未走本地", len(local_calls) == 0, local_calls)

        # 6) 集成：required_caps=["npu"] 无匹配 -> 本地兜底，不调对端。
        #    重置调用计数（沿用同一对端对象，只验证本步不调对端）。
        gpu.calls, cpu.calls = 0, 0
        os.environ["XLLY_UNIFIED_DISPATCH"] = "1"
        _set_mode("force")

        def _planner_npu(goal, context=""):
            return {"ok": True, "understanding": {"goal": goal},
                    "steps": [{"title": "NPU 任务", "task": "用 NPU 算",
                               "acceptance_criteria": ["产出存在"],
                               "outputs": ["out2.txt"],
                               "required_caps": ["npu"],
                               "verifiers": [{"kind": "file_exists",
                                              "path": "out2.txt"}]}]}

        local_calls2 = []
        try:
            res2 = SO.run_self_orchestrated(
                "npu 任务", history=[], planner=_planner_npu,
                loop_runner=lambda task, history, hook=None: (
                    local_calls2.append(task) or "local done"),
                verifier_runner=_verifier_ok, workers=[gpu, cpu],
                persist=False)
        finally:
            os.environ.pop("XLLY_UNIFIED_DISPATCH", None)
        check("无匹配不调对端", gpu.calls == 0 and cpu.calls == 0,
              str((gpu.calls, cpu.calls)))
        check("无匹配走本地兜底", len(local_calls2) == 1, local_calls2)
        check("无匹配仍成功", res2.get("ok") is True, res2.get("ok"))

        # 7) 红线：整段没碰 tools.ensure_loaded。
        check("未触发 tools.ensure_loaded", _ensured["n"] == 0, _ensured["n"])
    finally:
        _CAPS.store_path = _orig_store_path
        if _orig_ensure is not None:
            _TOOLS.ensure_loaded = _orig_ensure


def main():
    print("单机自编排层回归")
    for fn in (t0_default_off_in_tests, t0b_portable_auto, t1_modes,
               t2_single_step_pass, t3_repair_once, t4_unknown_no_fake_pass,
               t5_dependency_blocked, t6_executor_failure, t7_plan_fallback,
               t8_recursive_guard, t9_trace_off, t10_trace_journal,
               t11_dispatch_off_ignores_workers, t12_dispatch_local_p1,
               t13_peer_used, t14_peer_unavailable_local,
               t15_peer_failure_local, t16_parallel_two_peers,
               t17_parallel_peer_fail_local_fallback,
               t18_peer_queued_not_duplicated, t19_dispatch_journal,
               t20_evidence_projection, t21_lease_idempotent,
               t22_write_scope_no_parallel, t23_queued_recover,
               t24_route_hint_wired, t25_caps_select_workers):
        fn()
    print()
    if FAILS:
        print("[!!] 失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("[ok] 全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

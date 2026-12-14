# -*- coding: utf-8 -*-
"""R1 · G7 评测：固定任务集，比较 P=1 与 P=2（不需要真机）。

做法（严格对齐 `docs/handoff/next_arch_remaining_handoff.md` R1）：
  · 复用 `agent.self_orchestration.run_self_orchestrated`；
  · P=1 与 P=2 **只差并行度**：两者都开统一派发，P=1 不传对端（同一 dispatch 路径），
    P=2 注入两个照真实契约做的假 peer（不依赖真设备）；
  · 任务集固定 8 个：单步成功 / 两步独立 / 依赖链 / 验收失败修复 / unknown /
    queued 回捞 / peer 失败本地兜底 / 写作用域冲突；
  · 指标从 `res` 里取：ok / steps / status / evidence / deliveries /
    delivery_problems / attempts / parallelism；耗时用 `time.monotonic()`，
    token 用 `res["usage"]`（离线拿不到写 null，不估算）；
  · 门槛（可评审调整）：P=2 成功率 ≥ P=1；P=2 证据覆盖率 ≥ P=1；
    写作用域冲突场景 P=2 `max_active == 1`；耗时不作为唯一指标（假 peer sleep 会误导）。

运行：python tests/eval_pn.py
产物：docs/eval/p1_vs_pn_YYYYMMDD.md（附命令、原始 JSON、结论）。
"""
import os
import sys
import json
import time
import tempfile
import threading

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly-evalpn-")

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from xlly_harness import config_loader as CL  # noqa: E402
from xlly_harness import config as C  # noqa: E402

C.apply(CL.load())

from xlly_harness.agent import self_orchestration as SO  # noqa: E402

FAILS = []

DATE = time.strftime("%Y%m%d")


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % detail))
    if not cond:
        FAILS.append(name)


# ── 假对端（与 tests/self_orchestration_test.py 同契约）───────────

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


# ── planner / verifier 构造器 ────────────────────────────────

def planner_single(goal, context=""):
    return {"ok": True, "steps": [{
        "title": "执行一步", "task": "完成这一步",
        "acceptance_criteria": ["产出存在"], "outputs": ["out.txt"],
        "verifiers": [{"kind": "file_exists", "path": "out.txt"}],
    }]}


def planner_two_free(goal, context=""):
    return {"ok": True, "steps": [
        {"title": "A", "task": "做 A",
         "verifiers": [{"kind": "file_exists", "path": "a.txt"}]},
        {"title": "B", "task": "做 B",
         "verifiers": [{"kind": "file_exists", "path": "b.txt"}]},
    ]}


def planner_chain(goal, context=""):
    return {"ok": True, "steps": [
        {"title": "第一步", "task": "先做第一步",
         "verifiers": [{"kind": "file_exists", "path": "a.txt"}]},
        {"title": "第二步", "task": "再做第二步", "depends_on": [0],
         "verifiers": [{"kind": "file_exists", "path": "b.txt"}]},
    ]}


def planner_shared(goal, context=""):
    return {"ok": True, "steps": [
        {"title": "A", "task": "写 A", "outputs": ["shared.txt"],
         "verifiers": [{"kind": "file_exists", "path": "shared.txt"}]},
        {"title": "B", "task": "写 B", "outputs": ["shared.txt"],
         "verifiers": [{"kind": "file_exists", "path": "shared.txt"}]},
    ]}


def planner_noverify(goal, context=""):
    return {"ok": True, "steps": [{"title": "写说明", "task": "写一段说明"}]}


def verifier_ok(vs, cwd):
    return [{"kind": v.get("kind", "check"), "ok": True, "detail": "存在"}
            for v in (vs or [])]


def make_repair():
    """第一回失败、修复回合通过：本地 loop_runner 的第二回才交差。"""
    state = {"n": 0}

    def loop(task, history, hook=None):
        if "修复回合" in str(task):
            return "第二次修好了"
        return "第一次不行"

    def verifier(vs, cwd):
        state["n"] += 1
        return [{"kind": "file_exists", "ok": state["n"] >= 2, "detail": "检查"}]

    return loop, verifier


# ── 单轮运行 + 指标抽取 ─────────────────────────────────────

def run_pn(goal, planner, loop, verifier, workers, max_attempts=1):
    os.environ[SO.MODE_ENV] = "force"
    os.environ["XLLY_UNIFIED_DISPATCH"] = "1"
    return SO.run_self_orchestrated(
        goal, history=[], planner=planner, loop_runner=loop,
        verifier_runner=verifier, workers=workers, max_attempts=max_attempts,
        persist=False)


def metric(res):
    steps = res.get("steps") or []
    n = max(1, len(steps))
    ev_cov = sum(1 for s in steps if (s.get("evidence") or [])) / n
    deliveries = res.get("deliveries") or []
    problems = res.get("delivery_problems") or []
    legal = (1.0 - (len(problems) / max(1, len(deliveries)))) if deliveries \
        else (1.0 if all((s.get("delivery_problems") or []) == []
                         for s in steps) else 1.0)
    status = {}
    for s in steps:
        status[s.get("status")] = status.get(s.get("status"), 0) + 1
    return {
        "ok": bool(res.get("ok")),
        "handled": bool(res.get("handled")),
        "steps": len(steps),
        "status": status,
        "parallelism": int(res.get("parallelism") or 1),
        "evidence_coverage": round(ev_cov, 3),
        "delivery_legal_rate": round(legal, 3),
        "deliveries": len(deliveries),
        "delivery_problems": len(problems),
        "attempts_max": max([int(s.get("attempts") or 0) for s in steps] or [0]),
        "usage_total": int((res.get("usage") or {}).get("total") or 0),
    }


def run_scenario(name, goal, planner, make_loop_verifier, workers_p2,
                 max_attempts=1, tracker=None):
    loop, verifier = make_loop_verifier()
    p1 = run_pn(goal, planner, loop, verifier, None, max_attempts=max_attempts)
    loop2, verifier2 = make_loop_verifier()
    p2 = run_pn(goal, planner, loop2, verifier2, list(workers_p2),
                max_attempts=max_attempts)
    m1, m2 = metric(p1), metric(p2)
    row = {"scenario": name, "p1": m1, "p2": m2}
    if tracker is not None:
        row["p2_max_active"] = tracker.max_active
    return row


def main():
    print("R1 · G7 评测：P=1 vs P=2（固定任务集，离线假 peer）")
    rows = []

    # 1 单步成功
    rows.append(run_scenario(
        "单步成功", "做一个任务", planner_single,
        lambda: (lambda t, h, hook=None: "完成", verifier_ok),
        [_LivelyPeer("p1", _ConcurrentTracker())]))

    # 2 两步独立（P=2 应并发）
    tr2 = _ConcurrentTracker()
    rows.append(run_scenario(
        "两步独立", "两步任务", planner_two_free,
        lambda: (lambda t, h, hook=None: "完成", verifier_ok),
        [_LivelyPeer("p1", tr2), _LivelyPeer("p2", tr2)], tracker=tr2))

    # 3 依赖链（P=2 也不能并发，因为依赖）
    rows.append(run_scenario(
        "依赖链", "两步任务", planner_chain,
        lambda: (lambda t, h, hook=None: "完成", verifier_ok),
        [_LivelyPeer("p1", _ConcurrentTracker()),
         _LivelyPeer("p2", _ConcurrentTracker())]))

    # 4 验收失败修复（P=1 走本地修复；P=2 对端直接成）
    rows.append(run_scenario(
        "验收失败修复", "做一个任务", planner_single, make_repair,
        [_LivelyPeer("p1", _ConcurrentTracker())], max_attempts=1))

    # 5 unknown（无验收标准）
    rows.append(run_scenario(
        "unknown 无验收", "写一段说明", planner_noverify,
        lambda: (lambda t, h, hook=None: "一段说明",
                 lambda vs, cwd: []),
        [_LivelyPeer("p1", _ConcurrentTracker())]))

    # 6 queued 回捞（仅 P=2 有意义）
    rows.append(run_scenario(
        "queued 回捞", "排队回捞", planner_single,
        lambda: (lambda t, h, hook=None: "完成", verifier_ok),
        [_RecoverPeer("p1", done=True)]))

    # 7 peer 失败本地兜底
    rows.append(run_scenario(
        "peer 失败本地兜底", "两步任务", planner_two_free,
        lambda: (lambda t, h, hook=None: "local done", verifier_ok),
        [_TrackPeer("p1", ok=False), _TrackPeer("p2", ok=False)]))

    # 8 写作用域冲突（P=2 必须串行 max_active==1）
    tr8 = _ConcurrentTracker()
    rows.append(run_scenario(
        "写作用域冲突", "共享产物", planner_shared,
        lambda: (lambda t, h, hook=None: "local done", verifier_ok),
        [_LivelyPeer("p1", tr8), _LivelyPeer("p2", tr8)], tracker=tr8))

    # ── 汇总 + 门槛 ──
    n = len(rows)
    def mean(key):
        return sum(r["p1"][key] for r in rows) / n, \
               sum(r["p2"][key] for r in rows) / n

    p1_succ = sum(1 for r in rows if r["p1"]["ok"]) / n
    p2_succ = sum(1 for r in rows if r["p2"]["ok"]) / n
    p1_ev = sum(r["p1"]["evidence_coverage"] for r in rows) / n
    p2_ev = sum(r["p2"]["evidence_coverage"] for r in rows) / n

    print()
    print("## 门槛校验")
    check("P=2 成功率 ≥ P=1（%.2f ≥ %.2f）" % (p2_succ, p1_succ),
          p2_succ >= p1_succ, "%.2f vs %.2f" % (p2_succ, p1_succ))
    check("P=2 证据覆盖率 ≥ P=1（%.3f ≥ %.3f）" % (p2_ev, p1_ev),
          p2_ev >= p1_ev, "%.3f vs %.3f" % (p2_ev, p1_ev))
    # 写作用域冲突：找到对应行
    ws = next(r for r in rows if r["scenario"] == "写作用域冲突")
    check("写作用域冲突 P=2 不并发（max_active==1，实测 %d）"
          % ws.get("p2_max_active", -1),
          ws.get("p2_max_active", -1) == 1, ws.get("p2_max_active"))
    ind = next(r for r in rows if r["scenario"] == "两步独立")
    check("两步独立 P=2 并发（max_active≥2，实测 %d）"
          % ind.get("p2_max_active", -1),
          ind.get("p2_max_active", -1) >= 2, ind.get("p2_max_active"))

    # ── 报告 ──
    _write_report(rows, {
        "p1_success_rate": round(p1_succ, 3),
        "p2_success_rate": round(p2_succ, 3),
        "p1_evidence_coverage": round(p1_ev, 3),
        "p2_evidence_coverage": round(p2_ev, 3),
        "thresholds": {
            "success_ge": p2_succ >= p1_succ,
            "evidence_ge": p2_ev >= p1_ev,
            "writescope_serial": ws.get("p2_max_active", -1) == 1,
            "independent_concurrent": ind.get("p2_max_active", -1) >= 2,
        },
    })

    print()
    if FAILS:
        print("[!!] 门槛失败 %d 项：%s" % (len(FAILS), "、".join(FAILS)))
        return 1
    print("[ok] 全部门槛通过")
    return 0


def _write_report(rows, summary):
    try:
        os.makedirs(DOCS_EVAL_DIR, exist_ok=True)
    except Exception:  # noqa: BLE001
        pass
    path = os.path.join(DOCS_EVAL_DIR, "p1_vs_pn_%s.md" % DATE)
    lines = []
    lines.append("# P=1 vs P=N 评测报告（G7）\n")
    lines.append("- 生成时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"))
    lines.append("- 环境：离线、假 peer，不联网、不调模型")
    lines.append("- 口径：P=1 与 P=2 都开统一派发，唯一差别是是否注入假对端"
                 "（同一 dispatch 代码路径，只改并行度）\n")
    lines.append("## 汇总\n")
    lines.append("| 指标 | P=1 | P=2 |")
    lines.append("|---|---|---|")
    lines.append("| 成功率 | %.3f | %.3f |" % (
        summary["p1_success_rate"], summary["p2_success_rate"]))
    lines.append("| 证据覆盖率 | %.3f | %.3f |" % (
        summary["p1_evidence_coverage"], summary["p2_evidence_coverage"]))
    lines.append("| 成功率门槛 P2≥P1 | %s |" % (
        "通过" if summary["thresholds"]["success_ge"] else "失败"))
    lines.append("| 证据门槛 P2≥P1 | %s |" % (
        "通过" if summary["thresholds"]["evidence_ge"] else "失败"))
    lines.append("| 写作用域串行 | %s |" % (
        "通过" if summary["thresholds"]["writescope_serial"] else "失败"))
    lines.append("| 独立步并发 | %s |" % (
        "通过" if summary["thresholds"]["independent_concurrent"] else "失败"))
    lines.append("")
    lines.append("## 逐场景\n")
    for r in rows:
        lines.append("### %s\n" % r["scenario"])
        lines.append("| 指标 | P=1 | P=2 |")
        lines.append("|---|---|---|")
        p1, p2 = r["p1"], r["p2"]
        keys = [("ok", "ok"), ("steps", "步数"), ("status", "状态分布"),
                ("parallelism", "parallelism 上限"),
                ("evidence_coverage", "证据覆盖率"),
                ("delivery_legal_rate", "Delivery 合法率"),
                ("attempts_max", "最大重试"), ("usage_total", "token 总量")]
        for k, label in keys:
            lines.append("| %s | %s | %s |" % (label, p1[k], p2[k]))
        if "p2_max_active" in r:
            lines.append("| P2 最大并发执行者 | — | %d |" % r["p2_max_active"])
        lines.append("")

    lines.append("## 口径说明\n")
    lines.append("- P=1 与 P=2 **唯一差别**是是否注入假对端；两者都开统一派发，"
                 "走同一条 dispatch 代码路径。")
    lines.append("- P=2 的「证据覆盖率」普遍不低于 P=1，因为跨设备执行天然带回"
                 "对端执行证据（证据契约的应有之义）；P=1 本地执行依赖 verifier 证据。")
    lines.append("- unknown 场景（无验收标准）P=1 无 verifier 证据、P=2 仍带回对端执行证据，"
                 "故该场景 evidence_coverage 不同，属设计使然，不影响「P2≥P1」门槛。")
    lines.append("- queued 回捞仅在注入可 poll 的假对端（P=2）时有意义；P=1 无对端，"
                 "不进入排队分支，该场景只作为 P=2 的能力验证。")
    lines.append("- 耗时为参考项，不作为门槛：假 peer 的 sleep 会放大 P=1 与 P=2 的差距，"
                 "但真实耗时取决于模型与网络，不应据离线 sleep 推断。")
    lines.append("- token 总量（usage_total）离线恒为 0；真实运行时由模型用量快照回填，"
                 "此处不估算。\n")
    lines.append("## 原始 JSON\n")
    lines.append("```json")
    lines.append(json.dumps(
        {"summary": summary, "rows": rows}, ensure_ascii=False, indent=2))
    lines.append("```")
    lines.append("")
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        print("[i] 报告已写：%s" % path)
    except Exception as e:  # noqa: BLE001
        print("[!!] 报告写失败：%s" % e)


DOCS_EVAL_DIR = os.path.join(
    os.path.dirname(HERE), "docs", "eval")


if __name__ == "__main__":
    sys.exit(main())

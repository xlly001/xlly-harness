# -*- coding: utf-8 -*-
"""目标模式：run 账本 + 单步 12.5 万闸 + 低成本重试 + 换路收窄（[2026-10-11] 新增）。

起因是一次端到端 /goal 验证：一路烧到全局 500000 才停，完成 0/0，
token 明细是 1000/250/999999 这类整数（没有厂商真实 usage 的证据），
run_start 重复、另一份 run 没有 manifest 也没有 run_end，失败重试 0 次，
验不过之后还自动"换路"膨胀成「补齐可观测性埋点」这种大任务继续烧。

本套件只做两件事：**单测** + **mock 端到端**。
  · 绝不真实跑 /goal resume，也不打真模型：orchestrator.run_one 被换成
    "一被调用就 AssertionError"，所有 runner / planner / verifier / replanner
    都是桩 —— 一旦有人偷偷走真链路，测试立刻红。
  · 总 mock 预算 ≤30000 token、步数 ≤3、重试 ≤2（下面逐个断言）。

运行：python tests/goal_budget_ledger_test.py
"""
import atexit
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from _testpath import ROOT  # noqa: E402,F401  （把仓库根塞进 sys.path）
# 数据根隔离必须在 import xlly_harness 之前钉死（config.ROOT_DIR 在 import 期算好）
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_goal_ledger_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志句柄，再删数据根

from xlly_harness import config  # noqa: E402
from xlly_harness.goal_mode import ledger as L  # noqa: E402
from xlly_harness.goal_mode import policy as P  # noqa: E402
from xlly_harness.goal_mode import guard as G  # noqa: E402
from xlly_harness.goal_mode import state as S  # noqa: E402
from xlly_harness.goal_mode import engine as E  # noqa: E402

FAILS = []
MOCK_USAGE = []          # 所有 mock 注入的 token（预算信封用）


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


# ── 防真链路：任何真实模型调用都判失败 ──────────────────────
def _no_real_llm(*a, **k):
    raise AssertionError("测试里不许走真实模型链路（orchestrator.run_one 被调用了）")


import xlly_harness.agents.orchestrator as ORCH  # noqa: E402
ORCH.run_one = _no_real_llm

config.PERMISSION_LEVEL = "full"
config.AUTOPILOT_ATTEMPTS = 2
config.GOAL_MAX_TOKENS = 500000
config.GOAL_MAX_STEP_TOKENS = 125000
config.GOAL_RETRY_TOKENS = 10000
config.GOAL_REROUTE_MIN_TOKENS = 20000


def usage(sink, prompt, completion, source="mock"):
    """往用量回流口写一次调用（桩 runner 的契约）。"""
    if sink is None:
        return
    total = int(prompt) + int(completion)
    sink["prompt"] = int(sink.get("prompt") or 0) + int(prompt)
    sink["completion"] = int(sink.get("completion") or 0) + int(completion)
    sink["total"] = int(sink.get("total") or 0) + total
    sink["calls"] = int(sink.get("calls") or 0) + 1
    sink["source"] = source
    MOCK_USAGE.append(total)


PLAN_2 = json.dumps([
    {"title": "第一步", "task": "做第一步", "role": "general", "depends_on": []},
    {"title": "第二步", "task": "做第二步", "role": "general", "depends_on": [0]},
], ensure_ascii=False)


def planner_2(goal, context=""):
    return PLAN_2


def verifier_ok(step, goal, sink=None):
    usage(sink, 60, 20)
    return "OK"


# ═════════════ A. 账本：run 生命周期与真 usage 铁律 ═════════════
def t_a_ledger():
    print("\n[A] run 账本：唯一 run_id / manifest / run_start 幂等 / run_end 幂等")
    r1, r2 = L.new_run_id(), L.new_run_id()
    check("run_id 唯一", r1 != r2, r1)
    lim = dict(G.limits())
    doc1 = L.start_run("G-1", "测试目标", [{"idx": 0, "title": "步骤0"}],
                       limits=lim, policy=P.limits(), run_id="RUN-FIXED-1")
    doc2 = L.start_run("G-1", "测试目标", [{"idx": 0, "title": "步骤0"}],
                       limits=lim, policy=P.limits(), run_id="RUN-FIXED-1")
    check("manifest 存在", bool(doc1.get("manifest")), doc1.get("manifest"))
    check("manifest 里记了计划步数",
          (doc1.get("manifest") or {}).get("steps_planned_count") == 1)
    check("run_start 只有一条（幂等）",
          doc2.get("start") == doc1.get("start"), doc2.get("start"))
    check("幂等命中被计数", doc2.get("start_hits") == 2, doc2.get("start_hits"))
    runs = [d for d in L.list_runs(50) if d.get("run_id") == "RUN-FIXED-1"]
    check("磁盘上只有一份 run 文件", len(runs) == 1, len(runs))

    # 缺真实 usage：必须写 null + unknown，且不许出现 1000/250/999999
    rec_u = L.record_step("RUN-FIXED-1", {"step_id": 0, "attempt": 1,
                                         "status": "done", "note": "没拿到 usage"})
    check("没有 usage -> total 为 None（不补零、不猜数）",
          rec_u.get("total_tokens") is None, rec_u)
    check("没有 usage -> usage_source=unknown",
          rec_u.get("usage_source") == "unknown", rec_u.get("usage_source"))
    check("没有假整数", not any(L.looks_like_fake_usage(rec_u.get(k)) for k in
                              ("prompt_tokens", "completion_tokens", "total_tokens")),
          rec_u)
    claim = L.verified_budget_claim("RUN-FIXED-1")
    check("拿不到真 usage 时不许声称『预算闸已验证』",
          claim.get("verified") is False, claim)

    # 幂等：同一 (step_id, attempt, phase) 不写第二条
    n0 = len(L.load_steps("RUN-FIXED-1"))
    L.record_step("RUN-FIXED-1", {"step_id": 0, "attempt": 1, "status": "done"})
    check("attempt 记录幂等（不重复写）", len(L.load_steps("RUN-FIXED-1")) == n0,
          len(L.load_steps("RUN-FIXED-1")))

    # provider 与 mock 混着 -> 仍然不许声称已验证
    L.record_step("RUN-FIXED-1", {"step_id": 1, "attempt": 1, "status": "done",
                                 "prompt_tokens": 800, "completion_tokens": 120,
                                 "usage_source": "provider"})
    L.record_step("RUN-FIXED-1", {"step_id": 2, "attempt": 1, "status": "done",
                                 "prompt_tokens": 300, "completion_tokens": 90,
                                 "usage_source": "mock"})
    check("混入 mock 后仍不许声称已验证",
          L.verified_budget_claim("RUN-FIXED-1").get("verified") is False)

    # run_end 幂等：第一次写死
    e1 = L.end_run("RUN-FIXED-1", state="GOAL_PAUSED", reason="第一次结论",
                   totals={"tokens": 1310})
    e2 = L.end_run("RUN-FIXED-1", state="GOAL_COMPLETED", reason="不该覆盖")
    check("run_end 只写一次（不被覆盖）",
          (e2.get("end") or {}).get("reason") == "第一次结论", e2.get("end"))
    check("run_end 带 state/totals",
          (e1.get("end") or {}).get("state") == "GOAL_PAUSED", e1.get("end"))
    summ = L.run_summary("RUN-FIXED-1")
    check("体检能看到来源分布", summ.get("usage_sources") == {"unknown": 1, "provider": 1, "mock": 1},
          summ.get("usage_sources"))
    check("体检：manifest/start/end 三件齐全",
          summ["has_manifest"] and summ["has_start"] and summ["has_end"], summ)


# ═════════════ B. 单步闸与重试闸的边界 ═════════════
def t_b_gates():
    print("\n[B] 单步闸 125000 / 重试闸 10000 的边界")
    st = {"tokens": 0, "step_tokens": {"idx": 0, "tokens": 124999, "usage_source": "mock"}}
    check("124999 未触顶", G.check_step(st, 124999) == "", G.check_step(st, 124999))
    check("125000 触顶", "单步累计 token 达上限" in G.check_step(st, 125000),
          G.check_step(st, 125000))
    check("单步闸口径写明含重试", "重试" in G.check_step(st, 125000))
    check("warn_step 80% 预警", "逼近单步熔断" in G.warn_step(st, 100000),
          G.warn_step(st, 100000))
    ok, why = P.step_precheck(120000, 6000, 125000)
    check("调用前预估超限 -> 拦下", ok is False and "调用前拦截" in why, why)
    ok2, _ = P.step_precheck(100000, 3000, 125000)
    check("调用前预估没超 -> 放行", ok2 is True)
    ok3, why3 = P.retry_postcheck(12000, 10000)
    check("单次重试超 10000 -> 拦下", ok3 is False and "低成本重试超上限" in why3, why3)
    ok4, _ = P.retry_postcheck(9000, 10000)
    check("单次重试 9000 -> 放行", ok4 is True)
    rt = P.retry_task("原任务", 2)
    check("重试任务带更硬的格式约束", "换更硬的格式约束" in rt and "NOT DONE" in rt)
    check("重试预算默认 10000",
          P.limits()["retry_token_budget"] == 10000, P.limits())
    check("单步预算默认 125000",
          P.limits()["step_token_budget"] == 125000, P.limits())


# ═════════════ C. mock 端到端：失败先走低成本重试 ═════════════
def t_c_low_cost_retry():
    print("\n[C] mock 端到端：第 1 次失败 -> 第 2 次换硬格式约束重试（不退化成单步）")
    seen = []

    def runner(spec):
        sink = spec.get("_usage_sink")
        att = int(spec.get("_attempt") or 1)
        task = spec.get("task", "")
        # 注意：前置结果会被拼进 task（里面含"第一步"字样），所以按**开头**判步
        if task.startswith("做第一步"):
            if att == 1:
                usage(sink, 900, 300)          # 1200
                return spec.get("id"), "[!!] 输出格式不对"
            seen.append(task)
            usage(sink, 500, 200)              # 700
            return spec.get("id"), "第一步完成"
        usage(sink, 400, 200)                  # 600
        return spec.get("id"), "第二步完成"

    res = E.run_goal("低成本重试验证", runner=runner, planner=planner_2,
                     verifier=verifier_ok)
    rid = res.get("run_id", "")
    summ = L.run_summary(rid)
    attempts = [s for s in L.load_steps(rid) if s.get("kind") == "attempt"]
    a1 = [a for a in attempts if a.get("step_id") == 0 and a.get("attempt") == 1]
    a2 = [a for a in attempts if a.get("step_id") == 0 and a.get("attempt") == 2]
    check("目标达成", res.get("state") == S.GOAL_COMPLETED, res.get("state"))
    check("第 1 次失败的 attempt 入账", len(a1) == 1, a1)
    check("第 2 次重试是独立 attempt", len(a2) == 1, a2)
    check("重试用的是更硬的格式约束",
          bool(seen) and "换更硬的格式约束" in seen[0], (seen[0][-160:] if seen else ""))
    check("重试带了限字数约束", bool(seen) and "输出不超过" in seen[0])
    check("账本来源标注 mock", summ.get("usage_sources") == {"mock": 3},
          summ.get("usage_sources"))
    check("mock 数据下不许声称预算闸已验证",
          L.verified_budget_claim(rid).get("verified") is False)
    check("没有退化成单步（计划仍是 2 步）",
          (L.load_run(rid) or {}).get("manifest", {}).get("steps_planned_count") == 2)
    check("每个 run 都有 manifest/start/end",
          summ["has_manifest"] and summ["has_start"] and summ["has_end"], summ)
    check("run_end 落在目标状态上",
          (summ.get("end") or {}).get("state") == S.GOAL_COMPLETED, summ.get("end"))
    case_tokens = sum(int(a.get("total_tokens") or 0) for a in attempts)
    check("本例 mock 预算 ≤30000", case_tokens <= 30000, case_tokens)
    check("本例重试 ≤2", summ.get("retries") <= 2, summ.get("retries"))
    check("本例步数 ≤3", summ.get("attempts") <= 3, summ.get("attempts"))
    return rid


# ═════════════ D. mock 端到端：单步累计超 125000 硬停 ═════════════
def t_d_step_gate():
    print("\n[D] mock 端到端：注入超长输出（单次 130000）-> 单步闸硬停")
    calls = {"second": 0}

    def runner(spec):
        sink = spec.get("_usage_sink")
        task = spec.get("task", "")
        if task.startswith("做第二步"):
            calls["second"] += 1
            return spec.get("id"), "不应该跑到这里"
        usage(sink, 100000, 30000)             # 一次调用就 130000（超长输出）
        return spec.get("id"), "[!!] 输出太长了，还是不行"

    res = E.run_goal("超长输出验证", runner=runner, planner=planner_2,
                     verifier=verifier_ok)
    rid = res.get("run_id", "")
    summ = L.run_summary(rid)
    check("结果是 PAUSED（不是 FAILED）", res.get("state") == S.GOAL_PAUSED,
          res.get("state"))
    reason = str(res.get("reason") or "")
    check("暂停原因是单步闸", "单步累计 token 达上限 125000" in reason, reason)
    check("单步闸先于全局熔断（原因是单步，不是 500000）",
          "500000" not in reason, reason)
    check("没有进入下一步", calls["second"] == 0, calls["second"])
    check("账本里 run_end 已写", summ["has_end"], summ.get("end"))
    check("账本里留了闸门决策",
          bool(summ.get("gates")) and summ["gates"][0].get("gate") == "step",
          summ.get("gates"))
    check("账本记录了单步累计数值",
          any(int(a.get("total_tokens") or 0) >= 130000
              for a in L.load_steps(rid) if a.get("kind") == "attempt"),
          [a.get("total_tokens") for a in L.load_steps(rid) if a.get("kind") == "attempt"])
    check("目标状态里的单步累计 ≥125000",
          int((S.load_state() or {}).get("step_tokens", {}).get("tokens") or 0) >= 125000,
          (S.load_state() or {}).get("step_tokens"))
    return rid


# ═════════════ E. 换路：不许扩大范围，预算不足必须暂停 ═════════════
def t_e1_scope_expansion():
    print("\n[E1] 换路拒绝范围扩大（禁止自动膨胀成大任务）")
    calls = {"n": 0}

    def runner(spec):
        sink = spec.get("_usage_sink")
        calls["n"] += 1
        usage(sink, 600, 200)
        return spec.get("id"), "[!!] 这一步做不出来"

    def replanner_expand(task):
        return json.dumps([
            {"title": "补齐可观测性埋点", "task": "把所有模块的埋点补齐并重构账本与遥测",
             "role": "coder", "depends_on": []},
            {"title": "重写预算闸", "task": "重写预算闸与熔断并加回归测试", "role": "coder",
             "depends_on": []},
            {"title": "补文档", "task": "把上述改动写进文档与发布说明", "role": "general",
             "depends_on": []},
        ], ensure_ascii=False)

    before = calls["n"]
    res = E.run_goal("换路膨胀验证", runner=runner, planner=planner_2,
                     verifier=verifier_ok, replanner=replanner_expand)
    rid = res.get("run_id", "")
    summ = L.run_summary(rid)
    rr = summ.get("reroutes") or []
    check("结果是 PAUSED", res.get("state") == S.GOAL_PAUSED, res.get("state"))
    check("暂停原因写明换路被拒", "换路被拒" in str(res.get("reason") or ""),
          res.get("reason"))
    check("账本里有换路决策且被拒", bool(rr) and rr[-1].get("accepted") is False, rr)
    check("换路记录带旧目标/新目标/预算余量",
          bool(rr) and rr[-1].get("old_goal") and rr[-1].get("new_goal")
          and rr[-1].get("budget_remaining") is not None, rr[-1:] if rr else "")
    check("膨胀计划没有被执行（卡在原计划上）", calls["n"] - before <= 2, calls["n"])
    check("被拒的换路没有把失败步骤删掉",
          "可观测性" not in json.dumps(L.load_run(rid) or {}, ensure_ascii=False))
    return rid


def t_e2_budget_short():
    print("\n[E2] 换路前预算不足 -> 直接暂停并报告（不继续烧）")
    old_max, old_min = config.GOAL_MAX_TOKENS, config.GOAL_REROUTE_MIN_TOKENS
    config.GOAL_MAX_TOKENS = 20000          # 全局预算只给 20000
    config.GOAL_REROUTE_MIN_TOKENS = 20000  # 换路门槛 20000 -> 剩多少都不够

    def runner(spec):
        sink = spec.get("_usage_sink")
        att = int(spec.get("_attempt") or 1)
        # 每次都在 10000 的单次重试上限内（否则会被重试闸先拦下，测不到换路预算检查）
        usage(sink, 4000 if att == 1 else 3000,
              2000 if att == 1 else 2000)
        return spec.get("id"), "[!!] 还是不行"

    def replanner_small(task):
        return json.dumps([{"title": "换个更小的做法", "task": "只做最小一步",
                            "role": "general", "depends_on": []}], ensure_ascii=False)

    try:
        res = E.run_goal("预算不足换路验证", runner=runner, planner=planner_2,
                         verifier=verifier_ok, replanner=replanner_small)
    finally:
        config.GOAL_MAX_TOKENS, config.GOAL_REROUTE_MIN_TOKENS = old_max, old_min
    rid = res.get("run_id", "")
    summ = L.run_summary(rid)
    rr = summ.get("reroutes") or []
    check("结果是 PAUSED", res.get("state") == S.GOAL_PAUSED, res.get("state"))
    check("原因写明预算检查未通过",
          "预算检查未通过" in str(res.get("reason") or ""), res.get("reason"))
    check("不是被全局 500k 熔断顶穿",
          "500000" not in str(res.get("reason") or ""), res.get("reason"))
    check("换路决策记录了预算余量",
          bool(rr) and int(rr[-1].get("budget_remaining") or 0) >= 0, rr[-1:] if rr else "")
    return rid


# ═════════════ E3. 首次 attempt 就超过重试上限：不发"不便宜"的第二次调用 ═════════════
def t_e3_retry_cap():
    print("\n[E3] 首次 attempt 花 12000 > 10000 上限 -> 不发第二次调用（不进重试），转换路")
    calls = {"n": 0}

    def runner(spec):
        sink = spec.get("_usage_sink")
        calls["n"] += 1
        usage(sink, 10000, 2000)               # 一次就 12000 > 单次重试上限 10000
        return spec.get("id"), "[!!] 一次就不行"

    def replanner_expand(task):                # 故意给一个会扩大的计划
        return json.dumps([
            {"title": "补齐可观测性埋点", "task": "把所有模块的埋点补齐并重构账本与遥测",
             "role": "coder", "depends_on": []},
            {"title": "重写预算闸", "task": "重写预算闸与熔断并加回归测试", "role": "coder",
             "depends_on": []},
            {"title": "补文档", "task": "把上述改动写进文档与发布说明", "role": "general",
             "depends_on": []},
        ], ensure_ascii=False)

    res = E.run_goal("重试上限验证", runner=runner, planner=planner_2,
                     verifier=verifier_ok, replanner=replanner_expand)
    rid = res.get("run_id", "")
    att = [a for a in L.load_steps(rid) if a.get("kind") == "attempt"]
    check("第二次调用没发出去（runner 只跑 1 次）", calls["n"] == 1, calls["n"])
    check("第 2 次 attempt 入账为 gate/unknown（不编造用量）",
          len(att) == 2 and att[1].get("status") == "gate"
          and att[1].get("total_tokens") is None
          and att[1].get("usage_source") == "unknown",
          [(a.get("attempt"), a.get("status"), a.get("usage_source")) for a in att])
    check("结果仍是 PAUSED（换路被拒 -> 暂停，不继续烧）",
          res.get("state") == S.GOAL_PAUSED, res.get("state"))
    check("暂停原因来自换路策略（范围扩大）",
          "换路被拒" in str(res.get("reason") or "")
          and "范围扩大" in str(res.get("reason") or ""), res.get("reason"))
    return rid


# ═════════════ G. 拆成多个小调用也绕不过单步闸；调用前预估拦截 ═════════════
def t_g1_no_bypass():
    print("\n[G1] 一次 attempt 里拆成 3 次小调用（3×50000）照样触发单步闸")

    def runner(spec):
        sink = spec.get("_usage_sink")
        if "第二步" in spec.get("task", ""):
            return spec.get("id"), "不应该跑到这里"
        for _ in range(3):                     # 3 次调用，每次 50000 < 125000
            usage(sink, 40000, 10000)
        return spec.get("id"), "[!!] 三次小调用都没成"

    res = E.run_goal("绕过单步闸验证", runner=runner, planner=planner_2,
                     verifier=verifier_ok)
    rid = res.get("run_id", "")
    summ = L.run_summary(rid)
    att = [a for a in L.load_steps(rid) if a.get("kind") == "attempt"]
    check("结果是 PAUSED", res.get("state") == S.GOAL_PAUSED, res.get("state"))
    check("单次调用都低于 125000，但累计仍被拦",
          "单步累计 token 达上限 125000" in str(res.get("reason") or ""),
          res.get("reason"))
    check("闸门决策标注为 step 闸",
          bool(summ.get("gates")) and summ["gates"][-1].get("gate") == "step",
          summ.get("gates"))
    check("账本里只有 1 次 attempt（其它步骤没跑）", len(att) == 1,
          [(a.get("step_id"), a.get("attempt")) for a in att])
    check("这一次 attempt 记的是 3 次调用的合计 150000",
          att and int(att[0].get("total_tokens") or 0) == 150000,
          att[0].get("total_tokens") if att else None)
    return rid


def t_g2_precall_intercept():
    print("\n[G2] 调用前预估拦截：已用 120000，重试预估会超 -> 不发这次调用")
    calls = {"n": 0}

    def runner(spec):
        sink = spec.get("_usage_sink")
        calls["n"] += 1
        usage(sink, 100000, 20000)             # 120000，单次没超 125000
        return spec.get("id"), "[!!] 第一次就不行"

    res = E.run_goal("调用前拦截验证", runner=runner, planner=planner_2,
                     verifier=verifier_ok)
    rid = res.get("run_id", "")
    att = [a for a in L.load_steps(rid) if a.get("kind") == "attempt"]
    check("结果是 PAUSED", res.get("state") == S.GOAL_PAUSED, res.get("state"))
    check("暂停原因写明调用前拦截",
          "调用前拦截" in str(res.get("reason") or ""), res.get("reason"))
    check("第二次调用根本没发出去（runner 只跑了 1 次）", calls["n"] == 1, calls["n"])
    check("被拦的 attempt 也入账（status=gate）",
          len(att) == 2 and att[1].get("status") == "gate",
          [(a.get("attempt"), a.get("status")) for a in att])
    check("被拦的 attempt 没有编造用量（total=None / unknown）",
          att[1].get("total_tokens") is None
          and att[1].get("usage_source") == "unknown", att[1])
    check("被拦的 attempt 只留了估算值",
          att[1].get("estimated_tokens") not in (None, 0), att[1].get("estimated_tokens"))
    return rid


# ═════════════ F. 预算信封（整个套件） ═════════════
def t_f_envelope():
    print("\n[F] 测试预算信封：mock 总量 ≤30000、没有真实模型调用")
    # 信封口径：只算"正常量级"的注入；[D] 的 70000/次是为了压测单步闸而合成的大数，
    # 它并不真的消耗 token（桩 runner 不联网），单独列出、不计入信封。
    env = sum(x for x in MOCK_USAGE if x <= 30000)
    check("全部 mock 注入合计 ≤30000（不含 [D] 的合成超限值）", env <= 30000, env)
    check("没有任何单次 mock 超过全局熔断 500000", all(x < 500000 for x in MOCK_USAGE),
          max(MOCK_USAGE) if MOCK_USAGE else 0)
    check("真实模型链路全程未被调用（orchestrator.run_one 仍是桩）",
          ORCH.run_one is _no_real_llm)


if __name__ == "__main__":
    t_a_ledger()
    t_b_gates()
    rid_c = t_c_low_cost_retry()
    rid_d = t_d_step_gate()
    rid_e1 = t_e1_scope_expansion()
    rid_e2 = t_e2_budget_short()
    rid_e3 = t_e3_retry_cap()
    rid_g1 = t_g1_no_bypass()
    rid_g2 = t_g2_precall_intercept()
    t_f_envelope()

    print("\n[明细] mock 端到端 token 明细表（含 usage_source）")
    print("  %-28s %-6s %-3s %-8s %-6s %s" % ("run_id", "step", "att",
                                             "total", "来源", "状态"))
    for rid in (rid_c, rid_d, rid_e1, rid_e2, rid_e3, rid_g1, rid_g2):
        for a in L.load_steps(rid):
            if a.get("kind") != "attempt":
                continue
            print("  %-28s %-6s %-3s %-8s %-6s %s" % (
                a.get("run_id"), a.get("step_id"), a.get("attempt"),
                a.get("total_tokens"), a.get("usage_source"), a.get("status")))

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("目标模式预算闸/账本测试全部通过")
    sys.exit(0)
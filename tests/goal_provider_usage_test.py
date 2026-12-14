# -*- coding: utf-8 -*-
"""目标模式：厂商真实 usage 通路 + 续跑 run 账本（[2026-10-11] 新增）。

上一轮把「单步 12.5 万闸 / 低成本重试 / 换路收窄 / run 账本」修好了，但留了
一个必须如实说明的缺口：**没有任何一条记录证明闸门吃的是厂商真 usage** ——
测试里全是 mock 注入，而 mock 在账本里被标成 usage_source="mock"，
`verified_budget_claim()` 因此永远 False。

本套件在**完全离线**（不起服务、不联网）的前提下，把厂商那段补上：
把 llm/client 最底层的 `_post_json` 换成一段假的 SSE 流（带 usage 字段），
于是整条链路是真跑的 ——
    engine.run_goal -> autopilot.run -> orchestrator.run_one（真函数）
    -> llm.client.stream_completion（真函数）-> 假厂商流 -> _last_usage()
    -> _usage_sink["source"]="provider" -> 单步闸 -> run 账本
只有"最后那一跳的网络"是假的，中间没有任何打桩。

因此它证明的是：**通路与口径正确**（provider 用量的采集、入账、喂闸、以及
"全部 provider 才允许声称已验证"的判据）。它**不等于**一次真实厂商调用的账单核对 ——
真实 /goal 仍然没有被跑（那是用户明令禁止的）。

运行：python tests/goal_provider_usage_test.py
"""
import atexit
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402,F401

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_goal_provider_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness import config  # noqa: E402
from xlly_harness.goal_mode import ledger as L  # noqa: E402
from xlly_harness.goal_mode import policy as P  # noqa: E402
from xlly_harness.goal_mode import state as S  # noqa: E402
from xlly_harness.goal_mode import engine as E  # noqa: E402
from xlly_harness.llm import client as CL  # noqa: E402

FAILS = []
FAKE_CALLS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


# ── 假厂商：一段带 usage 的 SSE 流（不是打桩上层，只替换最底层的网络调用）──
PROMPT_TK = 2400
COMPLETION_TK = 600
TOTAL_TK = PROMPT_TK + COMPLETION_TK          # 3000/次


class _FakeSSE:
    def __init__(self, lines):
        self._lines = list(lines)

    def __iter__(self):
        return iter(self._lines)


def fake_post(url, body, api_key, stream=False, timeout=120, retries=2):
    """替掉 urllib 那一跳：返回一段 OpenAI 兼容的 SSE 字节流。"""
    FAKE_CALLS.append({"url": url, "stream": bool(stream),
                       "model": (body or {}).get("model", "")})
    content = json.dumps({"choices": [{"delta": {"content": "OK"}}]},
                         ensure_ascii=False).encode("utf-8")
    usage = json.dumps({"usage": {
        "prompt_tokens": PROMPT_TK, "completion_tokens": COMPLETION_TK,
        "total_tokens": TOTAL_TK, "prompt_cache_hit_tokens": 0,
        "prompt_cache_miss_tokens": 0}}).encode("utf-8")
    return _FakeSSE([b"data: " + content + b"\n",
                     b"data: " + usage + b"\n",
                     b"data: [DONE]\n"])


_ORIG_POST = CL._post_json
CL._post_json = fake_post

config.PERMISSION_LEVEL = "full"
config.AUTOPILOT_ATTEMPTS = 2
config.GOAL_MAX_TOKENS = 500000
config.GOAL_MAX_STEP_TOKENS = 125000
config.GOAL_RETRY_TOKENS = 10000
config.GOAL_REROUTE_MIN_TOKENS = 20000

PLAN_1 = json.dumps([{"title": "一步", "task": "做一步", "role": "general",
                      "depends_on": []}], ensure_ascii=False)
PLAN_2 = json.dumps([
    {"title": "第一步", "task": "做第一步", "role": "general", "depends_on": []},
    {"title": "第二步", "task": "做第二步", "role": "general", "depends_on": []},
], ensure_ascii=False)


def planner_1(goal, context=""):
    return PLAN_1


def planner_2(goal, context=""):
    return PLAN_2


# ═════════════ H. 厂商 usage 一路进账本与闸门 ═════════════
def t_h1_provider_path():
    print("\n[H1] 假厂商流 -> _last_usage -> usage_sink(provider) -> 账本")
    u = CL._last_usage()
    h = [{"role": "user", "content": "ping"}]
    msg = CL.stream_completion(h, show=False, track=False)
    got = CL._last_usage()
    check("stream_completion 正常返回", (msg or {}).get("content") == "OK", msg)
    check("厂商 usage 被读到（total=%d）" % TOTAL_TK,
          int(got.get("total") or 0) == TOTAL_TK, got)
    check("prompt/completion 分项也对",
          int(got.get("prompt") or 0) == PROMPT_TK
          and int(got.get("completion") or 0) == COMPLETION_TK, got)

    res = E.run_goal("厂商用量通路", planner=planner_1)     # 真 runner + 真 verifier
    rid = res.get("run_id", "")
    att = [a for a in L.load_steps(rid) if a.get("kind") == "attempt"]
    check("目标达成", res.get("state") == S.GOAL_COMPLETED, res.get("state"))
    check("账本记的来源是 provider（不是 mock/unknown）",
          bool(att) and att[0].get("usage_source") == "provider",
          [a.get("usage_source") for a in att])
    check("账本数值来自厂商流：执行 3000 + 验证 3000 = 6000",
          bool(att) and int(att[0].get("total_tokens") or 0) == TOTAL_TK * 2,
          att[0].get("total_tokens") if att else None)
    check("prompt/completion 也是厂商原值",
          bool(att) and int(att[0].get("prompt_tokens") or 0) == PROMPT_TK * 2
          and int(att[0].get("completion_tokens") or 0) == COMPLETION_TK * 2,
          {k: att[0].get(k) for k in ("prompt_tokens", "completion_tokens")} if att else "")
    check("账本自洽：prompt + completion == total",
          bool(att) and int(att[0]["prompt_tokens"]) + int(att[0]["completion_tokens"])
          == int(att[0]["total_tokens"]), att[0] if att else "")
    check("账本体检没报出自相矛盾的记录",
          L.run_summary(rid).get("inconsistent_totals") == [],
          L.run_summary(rid).get("inconsistent_totals"))
    claim = L.verified_budget_claim(rid)
    check("全部为 provider 时才允许声称『预算闸已验证』",
          claim.get("verified") is True, claim)
    check("账本里没有事故里的整数假数据",
          not any(L.looks_like_fake_usage(att[0].get(k))
                  for k in ("prompt_tokens", "completion_tokens", "total_tokens")),
          att[0] if att else "")
    return rid


def t_h2_gate_eats_provider_numbers():
    print("\n[H2] 单步闸吃的必须是厂商数字（把闸调到 5000，一次 3000+3000 必须被拦）")
    old = config.GOAL_MAX_STEP_TOKENS
    config.GOAL_MAX_STEP_TOKENS = 5000
    try:
        res = E.run_goal("厂商用量喂闸", planner=planner_1)
    finally:
        config.GOAL_MAX_STEP_TOKENS = old
    rid = res.get("run_id", "")
    summ = L.run_summary(rid)
    att = [a for a in L.load_steps(rid) if a.get("kind") == "attempt"]
    check("被单步闸拦下 -> PAUSED", res.get("state") == S.GOAL_PAUSED, res.get("state"))
    check("原因写的是单步累计 5000",
          "单步累计 token 达上限 5000" in str(res.get("reason") or ""), res.get("reason"))
    check("闸门决策里用的是 provider 数字",
          bool(summ.get("gates")) and summ["gates"][0].get("usage_source") == "provider"
          and int(summ["gates"][0].get("step_tokens") or 0) == TOTAL_TK * 2,
          summ.get("gates"))
    check("账本这条 attempt 也是 provider/6000",
          bool(att) and att[0].get("usage_source") == "provider"
          and int(att[0].get("total_tokens") or 0) == TOTAL_TK * 2,
          [(a.get("usage_source"), a.get("total_tokens")) for a in att])
    check("run_end 已写且为 PAUSED",
          (summ.get("end") or {}).get("state") == S.GOAL_PAUSED, summ.get("end"))
    return rid


# ═════════════ I. 续跑：新 run + 新 manifest + 自己的 run_end ═════════════
def t_i_resume_ledger():
    print("\n[I] 续跑是一次新 run：新 run_id / manifest.resumed=True / 各自的 run_end")
    old_max = config.GOAL_MAX_TOKENS
    config.GOAL_MAX_TOKENS = 100            # 第一步（150）一完成就撞全局熔断
    try:
        res1 = E.run_goal("续跑账本验证", planner=planner_2)
    finally:
        config.GOAL_MAX_TOKENS = old_max
    rid1 = res1.get("run_id", "")
    doc1 = L.load_run(rid1)
    att1 = [a for a in L.load_steps(rid1) if a.get("kind") == "attempt"]
    check("第一次运行被熔断停下（PAUSED）", res1.get("state") == S.GOAL_PAUSED,
          res1.get("state"))
    check("第一次 run 有 end", bool((doc1 or {}).get("end")), doc1.get("end"))
    check("第一次 run 的 manifest.resumed=False",
          ((doc1.get("manifest") or {}).get("resumed")) is False, doc1.get("manifest"))
    check("第一次 run 只跑了 1 步", len({a.get("step_id") for a in att1}) == 1, att1)

    res2 = E.resume_goal(rid1 and "")       # 不传参：续跑当前槽
    rid2 = res2.get("run_id", "")
    doc2 = L.load_run(rid2)
    att2 = [a for a in L.load_steps(rid2) if a.get("kind") == "attempt"]
    check("续跑用的是新的 run_id", rid2 and rid2 != rid1, (rid1, rid2))
    check("续跑 manifest.resumed=True",
          ((doc2.get("manifest") or {}).get("resumed")) is True, doc2.get("manifest"))
    check("续跑 run 也有 end", bool((doc2 or {}).get("end")), doc2.get("end"))
    check("续跑把剩下的步骤跑完 -> 达成",
          res2.get("state") == S.GOAL_COMPLETED, res2.get("state"))
    check("续跑这次跑的是第 2 步",
          [a.get("step_id") for a in att2] == [1], att2)
    # 第一次的 run_end 不能被续跑覆盖
    again = L.load_run(rid1)
    check("第一次 run 的 end 原样保留",
          (again.get("end") or {}).get("reason") == (doc1.get("end") or {}).get("reason"),
          (again.get("end") or {}).get("reason"))
    check("两个 run 都是 manifest/start/end 齐全",
          all(L.run_summary(r)["has_manifest"] and L.run_summary(r)["has_start"]
              and L.run_summary(r)["has_end"] for r in (rid1, rid2)))
    return rid1, rid2


# ═════════════ J. 全程离线：网络那一跳始终是假的 ═════════════
def t_j_offline():
    print("\n[J] 全程离线：只有最底层网络那一跳被替换，且确实被走到")
    check("假厂商流被调用过（链路真的走到了 provider 那一层）",
          len(FAKE_CALLS) >= 4, len(FAKE_CALLS))
    check("每次都是流式请求", all(c["stream"] for c in FAKE_CALLS), FAKE_CALLS[:2])
    check("_post_json 仍是假实现（没有真实网络出口）", CL._post_json is fake_post)


if __name__ == "__main__":
    try:
        rid_h1 = t_h1_provider_path()
        rid_h2 = t_h2_gate_eats_provider_numbers()
        rid_i1, rid_i2 = t_i_resume_ledger()
        t_j_offline()
    finally:
        CL._post_json = _ORIG_POST

    print("\n[明细] 厂商 usage（假流）入账明细")
    print("  %-30s %-6s %-3s %-8s %-9s %s" % ("run_id", "step", "att",
                                              "total", "来源", "状态"))
    for rid in (rid_h1, rid_h2, rid_i1, rid_i2):
        for a in L.load_steps(rid):
            if a.get("kind") != "attempt":
                continue
            print("  %-30s %-6s %-3s %-8s %-9s %s" % (
                a.get("run_id"), a.get("step_id"), a.get("attempt"),
                a.get("total_tokens"), a.get("usage_source"), a.get("status")))

    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("厂商 usage 通路 + 续跑账本测试全部通过")
    sys.exit(0)
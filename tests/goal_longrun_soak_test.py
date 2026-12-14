# -*- coding: utf-8 -*-
"""目标模式**长跑压测**：20 轮 + 多次中断/resume 交替，验证时间维度上的一致性。

为什么需要（2026-10-18）：
  已有六个端到端场景覆盖"一次性"行为，但没有验证**一长串操作之后**账还对不对：
    · 轮次会不会重跑/跳号；
    · 用量会不会因为多次 resume 而重复累计或丢失；
    · 每次 run 的账本（ledger）是否完整、每条 attempt 都记了用量；
    · 历史里中断/resume 的轨迹是否与真实操作一一对应。

设计：单进程、注入假 run_turn（零花费），跑到 20 轮，中途用 CircuitBreak 模拟两次
"用户中断"，然后不断 resume 直到达成。断言全部落在**盘上事实**上。

附注：`runlog`（哈希链日志）目前只有老拆步链在写，自续不写 —— 这是已知差异，
不在本用例的断言范围（已在契约文档"已知限制"里记录）。
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_soak_")

FAILS = []
PER_ROUND_TOKENS = 100
TARGET_ROUNDS = 20
RUN_CAP = 4


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name
          + ("" if cond else "  %s" % (detail,)))
    if not cond:
        FAILS.append(name)


def _load_state():
    from xlly_harness import config
    p = os.path.join(config.ROOT_DIR, "goal_state.json")
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def main():
    from xlly_harness.goal_mode import engine as ge
    from xlly_harness.goal_mode import ledger as L

    print("=" * 62)
    print("目标模式长跑压测：%d 轮，每次最多 %d 轮，含两次中途中断"
          % (TARGET_ROUNDS, RUN_CAP))
    print("=" * 62)

    calls = {"turn": 0, "runs": 0}
    # 第 3、5 次运行的第 3 个回合模拟用户中断
    interrupt_at = {3: 3, 5: 3}
    interrupts = {"n": 0}

    def turn(_prompt):
        calls["turn"] += 1
        hit = interrupt_at.get(calls["runs"])
        if hit is not None and calls["turn"] == hit:
            interrupts["n"] += 1
            raise ge.CircuitBreak("模拟用户中断（第 %d 次运行第 %d 个回合）"
                                  % (calls["runs"], calls["turn"]))
        return ("这一轮推进完成，产物已落盘。\n下一步：继续下一件能验证的事。",
                {"content_chars": 20, "tools": 1, "stop": "ok",
                 "tokens": PER_ROUND_TOKENS, "usage_source": "provider"})

    # 达到目标轮数才宣告达成（用**引擎传进来的状态**，别读盘上的旧值）
    def fake_done(st):
        rnd = int(((st or {}).get("selfdrive") or {}).get("round") or 0)
        if rnd >= TARGET_ROUNDS:
            return True, "第 %d 轮：全部推进完成" % rnd
        return False, ""

    o_done, o_verify = ge.selfdrive_done, ge._verify_selfdrive_claim
    ge.selfdrive_done = fake_done
    ge._verify_selfdrive_claim = lambda _st: ((), ())      # 不声称产出物 -> 不拦
    try:
        # 基线：`run_quick` 用同一个数据根跑所有测试，账本/日志里会有**别人留下的** run。
        # 所以这里只统计"本次新增"的（增量断言），不假设数据根是干净的。
        from xlly_harness.goal_mode import runlog as _RL0
        base_runs = {str(d.get("run_id") or "") for d in L.list_runs(limit=200)}
        base_logs = {str(m.get("manifest_path") or "")
                     for m in _RL0.list_runs(limit=200)}
        ge.arm_selfdrive("长跑目标：连续推进二十件事", max_rounds=RUN_CAP)
        ge.save_state(ge.load_state())
        rounds_seen = []
        run_reasons = []
        run_ids = []
        for i in range(15):
            calls["runs"] += 1
            calls["turn"] = 0
            res = ge.run_selfdrive("", turn, resume=(i > 0), max_rounds=RUN_CAP)
            st = _load_state()
            rnd = int((st.get("selfdrive") or {}).get("round") or 0)
            rounds_seen.append(rnd)
            run_reasons.append(str((res or {}).get("reason") or ""))
            run_ids.append(str((res or {}).get("run_id") or ""))
            print("  第 %d 次运行 -> state=%s round=%d reason=%s"
                  % (calls["runs"], st.get("state"), rnd,
                     run_reasons[-1][:70]))
            if str(st.get("state")) == "GOAL_COMPLETED":
                break
        st = _load_state()
        sd = st.get("selfdrive") or {}
        nruns = calls["runs"]
        print()
        print("1. 轮次与状态")
        check("最终达成", str(st.get("state")) == "GOAL_COMPLETED",
              st.get("state"))
        check("总轮次恰好 %d" % TARGET_ROUNDS,
              int(sd.get("round") or 0) == TARGET_ROUNDS, sd.get("round"))
        check("轮次单调不减",
              all(b >= a for a, b in zip(rounds_seen, rounds_seen[1:])),
              rounds_seen)
        check("每次 resume 都真的推进了（没有空转）",
              all(b > a for a, b in zip(rounds_seen, rounds_seen[1:])),
              rounds_seen)
        check("用了多次运行（>=5）", nruns >= 5, nruns)

        print()
        print("2. 用量不被重复累计/丢失")
        check("tokens == %d 轮 × %d = %d"
              % (TARGET_ROUNDS, PER_ROUND_TOKENS,
                 TARGET_ROUNDS * PER_ROUND_TOKENS),
              int(st.get("tokens") or 0) == TARGET_ROUNDS * PER_ROUND_TOKENS,
              st.get("tokens"))
        check("usage_source 是真值", str(
            (st.get("step_tokens") or {}).get("usage_source")) == "provider",
            st.get("step_tokens"))

        print()
        print("3. 历史轨迹与真实操作对应")
        hist = [h.get("action") for h in (st.get("history") or [])]
        check("run_resumed 次数 == 运行次数-1",
              hist.count("run_resumed") == nruns - 1,
              (hist.count("run_resumed"), nruns))
        check("selfdrive_round 记录 == 总轮次",
              hist.count("selfdrive_round") == TARGET_ROUNDS,
              hist.count("selfdrive_round"))
        check("两次中断都被记录（reason 里能看到）",
              sum(1 for r in run_reasons if "CircuitBreak" in r) == 2,
              [r[:40] for r in run_reasons if "CircuitBreak" in r])

        print()
        print("4. 账本（ledger）完整：每次 run 都有明细与收口")
        # 只看本次新增的 run（数据根里可能有别的测试留下的账）
        runs = [d for d in L.list_runs(limit=200)
                if str(d.get("run_id") or "") not in base_runs]
        check("账本 run 数 == 实际运行次数", len(runs) == nruns,
              (len(runs), nruns))
        tot, no_end, empty = 0, [], []
        for doc in runs:
            rid = str(doc.get("run_id") or "")
            sm = L.run_summary(rid)
            tot += int(sm.get("tokens_recorded") or 0)
            if not sm.get("has_end"):
                no_end.append(rid[-8:])
            if int(sm.get("tokens_recorded") or 0) <= 0:
                empty.append((rid[-8:], sm.get("attempts")))
        check("每次 run 都写了 end（收口不丢）", not no_end, no_end[:3])
        check("每次 run 都记了 attempt 用量（之前自续是空账）", not empty,
              empty[:3])
        check("账本用量合计 == 状态用量",
              tot == TARGET_ROUNDS * PER_ROUND_TOKENS, (tot, st.get("tokens")))
        check("账本里的 run_id 与引擎返回的一致",
              set(run_ids) <= set(str(d.get("run_id") or "") for d in runs),
              list(set(run_ids) - set(str(d.get("run_id") or "") for d in runs))[:3])

        print()
        print("5. 每次 run 的账本用量 == 该 run 实际完成的轮数")
        per_run_ok = True
        detail = []
        for doc in runs:
            rid = str(doc.get("run_id") or "")
            sm = L.run_summary(rid)
            rounds_in_run = int(sm.get("attempts") or 0)
            toks = int(sm.get("tokens_recorded") or 0)
            if toks != rounds_in_run * PER_ROUND_TOKENS:
                per_run_ok = False
                detail.append((rid[-8:], rounds_in_run, toks))
        check("每 run: tokens == 轮数 × %d" % PER_ROUND_TOKENS, per_run_ok,
              detail[:3])

        print()
        print("6. runlog（哈希链）逐 run 可校验")
        from xlly_harness.goal_mode import runlog as RL
        # list_runs 返回的是 manifest 字典（字段 manifest_path），明细是同名 .jsonl
        logs = []
        for m in RL.list_runs(limit=200):
            mp = str(m.get("manifest_path") or "")
            if mp and mp not in base_logs:
                logs.append(mp[:-len(".manifest.json")] + ".jsonl")
        logs = [p for p in logs if os.path.isfile(p)]
        check("runlog 份数 == 运行次数", len(logs) == nruns, (len(logs), nruns))
        bad_chain, bad_tokens = [], []
        for p in logs:
            v = RL.verify(p)
            if not v.get("ok"):
                bad_chain.append((os.path.basename(p)[-24:], v.get("reason")))
                continue
            recs = []
            with open(p, encoding="utf-8") as f:
                for raw in f:
                    raw = raw.strip()
                    if raw:
                        recs.append(json.loads(raw))
            ends = [r for r in recs if r.get("event") == "run_end"]
            if not ends or int(ends[-1].get("tokens_total") or 0) % PER_ROUND_TOKENS:
                bad_tokens.append((os.path.basename(p)[-24:],
                                   [e.get("tokens_total") for e in ends]))
        check("所有 runlog 的哈希链都能验过", not bad_chain, bad_chain[:2])
        check("每份 runlog 的 run_end tokens_total 是整轮数×%d"
              % PER_ROUND_TOKENS, not bad_tokens, bad_tokens[:2])
    finally:
        ge.selfdrive_done, ge._verify_selfdrive_claim = o_done, o_verify

    print()
    print("=" * 62)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("长跑压测全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())

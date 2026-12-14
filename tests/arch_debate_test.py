# -*- coding: utf-8 -*-
"""debate 架构：多角色**独立**作答 + critic 收敛（复用 team_engine 三件套）。

[2026-10-11 新增] 钉死的差异与复用：
  1. 一轮里每位辩手各调一次，且**看不到别人的答案**（独立作答，真差异）；
  2. 收敛权在 critic：说 REJECT 就带着原因再辩一轮，说 PASS 才收尾；
  3. 轮次/token 闸复用 team_engine.Budget（真实用量喂进去，不是文本估算）；
  4. 打回原因用 team_engine._reject_reason() 解析（不另写一套判据）；
  5. 收敛后由 summarizer 汇总（拿不到就用三段式兜底拼装）。

运行：python tests/arch_debate_test.py
"""
import atexit
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"
from _arch_fakes import FakeRunner  # noqa: E402

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_arch_debate_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志句柄，再删数据根

from xlly_harness import config  # noqa: E402
from xlly_harness.arch import ArchContext, run_arch  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


REJECT = "两位说的不一样。VERDICT: REJECT: 缺少成本估算"
PASS = "分歧已解释清楚。VERDICT: PASS"


class CriticRunner(FakeRunner):
    """reviewer 按轮次给结论；其余角色给"自己的独立答案"。"""

    def __init__(self, critic_seq, usage=(500, 200)):
        super().__init__(replies={}, usage=usage)
        self.critic_seq = list(critic_seq)
        self.critic_seen = 0

    def __call__(self, spec):
        role = str(spec.get("role") or "")
        if role == "reviewer":
            i = min(self.critic_seen, len(self.critic_seq) - 1)
            self.critic_seen += 1
            text = self.critic_seq[i]
        elif role == "summarizer":
            text = "【任务结论】\n讨论已收敛。\n\n【各角色意见摘要】\n- 见上\n\n【最终实施方案】\n按结论执行。"
        else:
            text = "%s 的独立结论：按我的视角应该这样办。" % role
        self.replies = {spec.get("task") or "": text}
        return super().__call__(spec)


def t1_independent_then_converge():
    print("\n[T1] 独立作答 -> critic 打回 -> 带原因再辩 -> PASS -> 汇总")
    runner = CriticRunner([REJECT, PASS], usage=(500, 200))
    ctx = ArchContext(goal="缓存方案评审", history=[], runner=runner,
                      debaters=["architect", "researcher"], max_rounds=3)
    res = run_arch("debate", "缓存方案评审", ctx=ctx)

    debaters = [c for c in runner.calls if c["role"] in ("architect", "researcher")]
    critics = [c for c in runner.calls if c["role"] == "reviewer"]
    sums = [c for c in runner.calls if c["role"] == "summarizer"]
    check("一轮 2 位辩手 × 2 轮 = 4 次", len(debaters) == 4, len(debaters))
    check("critic 收敛了 2 次（打回一次 + 通过一次）", len(critics) == 2, len(critics))
    check("收敛后由 summarizer 汇总一次", len(sums) == 1, len(sums))
    # 独立性：第 1 轮里 researcher 的任务里不能出现 architect 的答案
    first_arch = [c for c in runner.calls if c["role"] == "architect"][0]
    first_res = [c for c in runner.calls if c["role"] == "researcher"][0]
    check("第一位辩手的任务里没有别人的答案",
          "researcher 的独立结论" not in first_arch["task"], first_arch["task"][:60])
    check("第二位辩手的任务里也没有别人的答案（真独立）",
          "architect 的独立结论" not in first_res["task"], first_res["task"][:60])
    # 带批评再辩
    second_arch = [c for c in runner.calls if c["role"] == "architect"][1]
    check("第 2 轮辩手拿到了打回原因",
          "缺少成本估算" in second_arch["task"] and "打回" in second_arch["task"],
          second_arch["task"][:80])
    check("结论 ok=True，输出是汇总报告",
          res["ok"] is True and "【任务结论】" in res["output"], res["output"][:60])
    check("轮次 = 2", res["rounds"] == 2, res["rounds"])
    check("证据：辩手名单 / 独立作答 / 收敛轮次 / 真实用量进 Budget",
          res["evidence"]["debaters"] == ["architect", "researcher"]
          and res["evidence"]["independent"] is True
          and res["evidence"]["rounds"] == 2
          and res["evidence"]["budget_tokens"] > 0, res["evidence"])
    check("用量是假 runner 注入的真实值（7 次调用 × 700）",
          res["tokens"] == 4900 and res["usage_source"] == "mock",
          (res["tokens"], res["usage_source"]))
    return res


def t2_never_converge_stops():
    print("\n[T2] critic 永远打回：到最大轮次就停（不死循环）")
    old = getattr(config, "ARCH_MAX_ROUNDS", None)
    config.ARCH_MAX_ROUNDS = 2
    try:
        runner = CriticRunner([REJECT], usage=(200, 100))
        ctx = ArchContext(goal="永远不合意", history=[], runner=runner,
                          debaters=["architect", "researcher"], max_rounds=2)
        res = run_arch("debate", "永远不合意", ctx=ctx)
    finally:
        if old is None:
            try:
                delattr(config, "ARCH_MAX_ROUNDS")
            except Exception:
                pass
        else:
            config.ARCH_MAX_ROUNDS = old
    debaters = [c for c in runner.calls if c["role"] in ("architect", "researcher")]
    check("恰好 2 轮 × 2 位 = 4 次辩手调用", len(debaters) == 4, len(debaters))
    check("没有第 3 轮", len([c for c in runner.calls if c["role"] == "reviewer"]) == 2,
          len([c for c in runner.calls if c["role"] == "reviewer"]))
    check("ok=False 且原因里带上了 critic 的打回理由",
          res["ok"] is False and "缺少成本估算" in res["reason"], res["reason"])
    check("没有汇总（没收敛就不假装有结论）",
          not any(c["role"] == "summarizer" for c in runner.calls))


def t3_default_roles():
    print("\n[T3] 没配角色时用默认两位辩手（engine 自带，不空转）")
    runner = CriticRunner([PASS], usage=(100, 50))
    ctx = ArchContext(goal="默认角色", history=[], runner=runner, max_rounds=1)
    res = run_arch("debate", "默认角色", ctx=ctx)
    roles = sorted({c["role"] for c in runner.calls} - {"reviewer", "summarizer"})
    check("默认两位辩手", roles == ["architect", "researcher"], roles)
    check("证据里的名单一致", sorted(res["evidence"]["debaters"]) == roles,
          res["evidence"]["debaters"])


if __name__ == "__main__":
    t1_independent_then_converge()
    t2_never_converge_stops()
    t3_default_roles()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("debate 架构测试全部通过")
    sys.exit(0)
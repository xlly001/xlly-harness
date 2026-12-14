# -*- coding: utf-8 -*-
"""reflexion 架构：执行 -> **强制自评** -> 不过关带批评重来（轮次/token 闸）。

[2026-10-11 新增] 钉死的差异与闸门：
  1. 每轮执行后都多一次 critic 调用（强制自评，不是可选）；
  2. 自评不过 -> 下一轮的执行任务里带上批评原文（带批评重来）；
  3. 轮次与 token 双闸：永远不过也必须停，绝不死循环；
  4. 复用 kernel/reflect：值得留的失败轮写进情节记忆（remember 被调到）。

运行：python tests/arch_reflexion_test.py
"""
import atexit
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"
from _arch_fakes import FakeLoop, FakeRunner  # noqa: E402

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_arch_refl_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness import config  # noqa: E402
from xlly_harness.agent.kernel import reflect as REFLECT  # noqa: E402
from xlly_harness.arch import ArchContext, run_arch  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


class SeqRunner(FakeRunner):
    """按角色给"第几次被问"序列回答（自评两轮结论不同）。"""

    def __init__(self, by_role, usage=(700, 300)):
        super().__init__(replies={}, usage=usage)
        self.by_role = {k: list(v) for k, v in by_role.items()}
        self.seen = {}

    def __call__(self, spec):
        role = str(spec.get("role") or "")
        seq = self.by_role.get(role) or []
        i = self.seen.get(role, 0)
        self.seen[role] = i + 1
        if seq:
            self.replies = {spec.get("task", "")[:10]: seq[min(i, len(seq) - 1)]}
            self.replies = {spec.get("task") or "": seq[min(i, len(seq) - 1)]}
        return super().__call__(spec)


LONG_OUT = ("实现过程：修复了三个问题，" + "具体细节详见下方，" * 20
            + "最终结果已验证。本轮工作完成。")


def t1_retry_with_critique():
    print("\n[T1] 第一轮自评 NOT OK -> 第二轮带批评重来 -> 通过")
    runner = SeqRunner({"reviewer": ["NOT OK: 缺少成本与耗时证据",
                                     "PASS"]}, usage=(700, 300))
    loop = FakeLoop([LONG_OUT, "带上了成本与耗时证据的答案"])
    ctx = ArchContext(goal="给方案做验收", history=[], runner=runner,
                      loop_runner=loop, max_rounds=3)
    res = run_arch("reflexion", "给方案做验收", ctx=ctx)
    check("执行了 2 轮", len(loop.calls) == 2, len(loop.calls))
    check("自评了 2 次（每轮强制）", res["evidence"]["reflect_calls"] == 2,
          res["evidence"])
    check("第二轮任务带上了批评原文",
          "缺少成本与耗时证据" in loop.calls[1]["task"]
          and "上一轮自评没过" in loop.calls[1]["task"], loop.calls[1]["task"][:80])
    check("通过后收尾 ok=True / reason 空",
          res["ok"] is True and res["reason"] == "", (res["ok"], res["reason"]))
    check("轮次记录 = 2", res["rounds"] == 2 and res["evidence"]["passed"] is True,
          (res["rounds"], res["evidence"]))
    check("结果里每轮一条", len(res["steps"]) == 2, res["steps"])
    check("用量：2 次 critic × 1000",
          res["tokens"] == 2000 and res["usage_source"] == "mock",
          (res["tokens"], res["usage_source"]))
    return res


def t2_never_pass_stops():
    print("\n[T2] 自评永远不通过：到最大轮次就停（不死循环）")
    old = getattr(config, "ARCH_MAX_ROUNDS", None)
    config.ARCH_MAX_ROUNDS = 2
    try:
        runner = SeqRunner({"reviewer": ["NOT OK: 还是不行"]}, usage=(300, 100))
        loop = FakeLoop(["一轮产出（长度足够写进经验，修复了一些东西）" * 6])
        ctx = ArchContext(goal="过不了的目标", history=[], runner=runner,
                          loop_runner=loop, max_rounds=2)
        res = run_arch("reflexion", "过不了的目标", ctx=ctx)
    finally:
        if old is None:
            try:
                delattr(config, "ARCH_MAX_ROUNDS")
            except Exception:
                pass
        else:
            config.ARCH_MAX_ROUNDS = old
    check("恰好跑满 2 轮就停", len(loop.calls) == 2, len(loop.calls))
    check("ok=False 且如实说明原因",
          res["ok"] is False and "还是不行" in res["reason"], res["reason"])
    check("原因不是『达成』这类假成功", "达成" not in res["reason"], res["reason"])


def t3_token_gate():
    print("\n[T3] token 闸：自评烧到上限就停（先于无限重来）")
    runner = SeqRunner({"reviewer": ["NOT OK: 缺东西"]}, usage=(60000, 10000))
    loop = FakeLoop("一轮产出")
    ctx = ArchContext(goal="很贵的目标", history=[], runner=runner, loop_runner=loop,
                      max_rounds=9, max_tokens=100000)
    res = run_arch("reflexion", "很贵的目标", ctx=ctx)
    check("停在 token 上限上",
          "token 上限" in res["reason"], res["reason"])
    check("只跑了 2 轮（第 2 轮结束就超限）", len(loop.calls) == 2, len(loop.calls))
    check("token 记的是真实累计 140000", res["tokens"] == 140000, res["tokens"])


def t4_reflect_reuse():
    print("\n[T4] 复用 kernel/reflect：失败的实质轮次写进情节记忆")
    seen = []

    def fake_remember(summary, importance=None):
        seen.append({"summary": str(summary), "importance": importance})
        return True

    orig = REFLECT.remember
    REFLECT.remember = fake_remember
    try:
        runner = SeqRunner({"reviewer": ["NOT OK: 缺少验证"]}, usage=(100, 50))
        loop = FakeLoop([LONG_OUT, LONG_OUT, LONG_OUT])
        ctx = ArchContext(goal="沉淀测试", history=[], runner=runner,
                          loop_runner=loop, max_rounds=2)
        res = run_arch("reflexion", "沉淀测试", ctx=ctx)
    finally:
        REFLECT.remember = orig
    check("remember 被调用（每次不过关都沉淀）", len(seen) >= 1, seen)
    check("沉淀内容带轮次与原因",
          seen and "缺少验证" in seen[0]["summary"], seen[:1])
    check("worth_reflect 的判据被复用（长文 + 修复类词 -> 值得留）",
          REFLECT.worth_reflect(LONG_OUT) is True)
    check("记录里留下 remember 痕迹",
          any(r["what"] == "remember" for r in res["records"]),
          [r["what"] for r in res["records"]])


if __name__ == "__main__":
    t1_retry_with_critique()
    t2_never_pass_stops()
    t3_token_gate()
    t4_reflect_reuse()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("reflexion 架构测试全部通过")
    sys.exit(0)
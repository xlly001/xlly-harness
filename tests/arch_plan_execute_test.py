# -*- coding: utf-8 -*-
"""plan_execute 架构：先出完整计划 -> 逐步执行 -> 过程中不重规划。

[2026-10-11 新增] 钉死四条"必须真有差异"的点：
  1. 开头恰好一次规划调用，且**复用 kernel/planner 的 5 步框架**；
  2. 计划固定：中途某步失败**不许**重排（evidence.replans == 0），继续往下跑；
  3. 每步独立 history（不互相污染工具轨迹）；
  4. 计划解析失败时如实退化为单步（不假装有计划）。

运行：python tests/arch_plan_execute_test.py
"""
import atexit
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"
from _arch_fakes import FakeLoop, FakeRunner  # noqa: E402

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_arch_pe_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness.arch import ArchContext, run_arch  # noqa: E402

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


PLAN_JSON = json.dumps([
    {"title": "查现状", "task": "看看现在的链接有哪些"},
    {"title": "改文档", "task": "把死链修掉"},
    {"title": "复验", "task": "再跑一次链接检查"},
], ensure_ascii=False)


def t1_plan_then_execute():
    print("\n[T1] 一次规划 + 逐步执行；中途失败不重规划")
    runner = FakeRunner(replies={"完整可执行计划": PLAN_JSON}, usage=(800, 200))
    loop = FakeLoop(["现状：3 条死链", "[!!] 改文档失败", "复验通过"])
    hist = [{"role": "user", "content": "旧对话"}]
    ctx = ArchContext(goal="修 README 死链", history=hist, runner=runner,
                      loop_runner=loop)
    res = run_arch("plan_execute", "修 README 死链", ctx=ctx)

    check("恰好一次规划调用", len(runner.calls) == 1, len(runner.calls))
    check("规划走 architect 角色", runner.calls[0]["role"] == "architect",
          runner.calls[0]["role"])
    check("规划任务里带上了 kernel/planner 的思考框架（复用而非另抄）",
          "思考框架" in runner.calls[0]["task"], runner.calls[0]["task"][:80])
    check("三步全部被执行（失败那步不阻塞后续）", len(loop.calls) == 3,
          [c["task"][:24] for c in loop.calls])
    check("证据：plan_calls=1 / replans=0 / loop_calls=3",
          res["evidence"]["plan_calls"] == 1 and res["evidence"]["replans"] == 0
          and res["evidence"]["loop_calls"] == 3, res["evidence"])
    check("每步任务都标明『固定计划里的第 i/N 步』",
          all("第 %d/3 步" % i in loop.calls[i - 1]["task"] for i in (1, 2, 3)),
          [c["task"][:30] for c in loop.calls])
    # [2026-10-11 改·能力对齐] 子 Agent 是干活的 agent：不许给它下"别重新规划/
    # 不许改计划"这种命令，也不许把它的上下文隔开成私有副本。
    check("不再对子 Agent 下『不要重新规划』这类限制",
          all("不要重新规划" not in c["task"] and "不要改动计划" not in c["task"]
              for c in loop.calls), [c["task"][:40] for c in loop.calls])
    check("子 Agent 明确被告知『怎么干由你决定』",
          all("怎么干由你决定" in c["task"] for c in loop.calls))
    ids = [c["history_id"] for c in loop.calls]
    check("每步用的是**真实**对话历史（同一个对象，不再发私有副本）",
          len(set(ids)) == 1 and ids[0] == id(hist), (ids, id(hist)))
    check("第 2 步失败被如实记下（ok=False + 原因）",
          res["ok"] is False and "1/3 步失败" in res["reason"], res["reason"])
    check("结果里带每步状态",
          [s["status"] for s in res["steps"]] == ["done", "failed", "done"],
          [s["status"] for s in res["steps"]])
    check("用量统计为假 runner 注入的真实量（只有规划那次走 sink = 1000）",
          res["tokens"] == 1000 and res["usage_source"] == "mock",
          (res["tokens"], res["usage_source"]))
    return res


def t2_numbered_fallback():
    print("\n[T2] 计划不是 JSON 而是编号清单：兜底解析照样能跑")
    runner = FakeRunner(replies={"完整可执行计划": "1. 先查清现状\n2) 再改文档\n- 最后复验一遍"},
                        usage=(100, 50))
    loop = FakeLoop("完成")
    ctx = ArchContext(goal="小事", history=[], runner=runner, loop_runner=loop)
    res = run_arch("plan_execute", "小事", ctx=ctx)
    check("编号清单被解析成 3 步", len(loop.calls) == 3, len(loop.calls))
    check("计划步数进了证据", res["evidence"]["planned_steps"] == 3, res["evidence"])


def t3_plan_unparsable():
    print("\n[T3] 计划完全解析不出来：退化成单步，且如实记录")
    runner = FakeRunner(replies={"完整可执行计划": "我不太确定该怎么做。"}, usage=(100, 50))
    loop = FakeLoop("尽力做了")
    ctx = ArchContext(goal="模糊目标", history=[], runner=runner, loop_runner=loop)
    res = run_arch("plan_execute", "模糊目标", ctx=ctx)
    check("仍然只有一次 loop（单步）", len(loop.calls) == 1, len(loop.calls))
    check("记录里说明是退化的",
          any(r["what"] == "plan_fallback" for r in res["records"]), res["records"])


def t4_budget_stop():
    print("\n[T4] 架构 token 闸：规划一次就超限 -> 后续步骤如实跳过（不烧）")
    runner = FakeRunner(replies={"完整可执行计划": PLAN_JSON}, usage=(900, 200))
    loop = FakeLoop("不该跑到这里")
    ctx = ArchContext(goal="预算很紧", history=[], runner=runner, loop_runner=loop,
                      max_tokens=500)
    res = run_arch("plan_execute", "预算很紧", ctx=ctx)
    check("一步都没执行", len(loop.calls) == 0, len(loop.calls))
    check("三步都标 skipped", all(s["status"] == "skipped" for s in res["steps"]),
          [s["status"] for s in res["steps"]])
    check("如实说明是预算",
          any(r["what"] == "budget_stop" for r in res["records"]), res["records"])


if __name__ == "__main__":
    t1_plan_then_execute()
    t2_numbered_fallback()
    t3_plan_unparsable()
    t4_budget_stop()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("plan_execute 架构测试全部通过")
    sys.exit(0)
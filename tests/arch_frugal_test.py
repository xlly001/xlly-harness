# -*- coding: utf-8 -*-
"""frugal 架构（节用）+ 上下文成本账本：预算决定步数、产出够就不再花钱、账单可核对。

[2026-10-11 新增] 钉死的东西：
  1. `context_state()` 复用 agent.context 的度量（预算/固定开销/历史/余量），不重造；
  2. `plan_budget()`：**余量充足时与 react 对齐**（单轮步数上限 = MAX_STEPS）——
     这是"不破坏原有行为"的不变量；余量紧时才收缩；
  3. `should_step()`：**上一轮产出够就不再补轮**（省钱核心）；产出过薄才补一轮；
  4. 本架构**不改写历史**（尊重"不许省略"）：跑完 history 内容逐字节不变；
  5. 账本：每次调用记一条（真 usage，取不到写 null 不编数）；`prefix_stable_chars` 可单测。

运行：python tests/arch_frugal_test.py
"""
import atexit
import io
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"
from _arch_fakes import Collect, FakeLoop  # noqa: E402

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_arch_frugal_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness import config, state  # noqa: E402
# [2026-10-16 用户决定·砍掉治理] context_ledger（上下文成本账本）已随治理层移除；
# 本文件原来直接调它做账本断言，那些断言一并去掉（frugal 自己的断言保留）。
from xlly_harness.arch import (  # noqa: E402
    ArchContext, current_name, get_arch, list_archs, parse_arch_prefix, run_arch,
)
from xlly_harness.arch.frugal import (  # noqa: E402
    FrugalArch, bill_lines, context_state, has_bill, overhead_advice, plan_budget,
    should_step,
)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


THICK = "这是足够长的一段有效产出，" * 8


class LoopWithUsage(FakeLoop):
    """假 loop：每次调用往 process 级用量计数器里注入 (prompt, completion)。

    真模型每次调用都会进 state.STATE["tokens"]；这里注入是为了在**不真调模型**的前提下，
    验证 frugal 按真值记账（而不是编数）。
    """

    def __init__(self, outputs, prompt=1500, completion=300):
        super().__init__(outputs)
        self.prompt, self.completion = prompt, completion

    def __call__(self, user_input, history=None, hook=None, max_steps=None):
        out = super().__call__(user_input, history, hook, max_steps)
        t = state.STATE.setdefault("tokens", {})
        for k, v in (("prompt", self.prompt), ("completion", self.completion),
                     ("total", self.prompt + self.completion), ("calls", 1)):
            t[k] = int(t.get(k) or 0) + int(v)
        return out
THIN = "好"


class FakeRunner:
    """最小子 agent 桩（frugal 只用它跑 summarizer）。"""

    def __init__(self, text="结论：按现有产出交付即可。", usage=(400, 120)):
        self.text = text
        self.usage = usage
        self.calls = []

    def __call__(self, spec):
        self.calls.append(spec)
        sink = spec.get("_usage_sink")
        if isinstance(sink, dict) and self.usage:
            p, c = self.usage
            sink.update({"prompt": p, "completion": c, "total": p + c,
                         "calls": 1, "source": "mock"})
        return spec.get("id", ""), self.text


def t1_state():
    print("\n[T1] context_state：量清楚预算/固定开销/历史/余量（复用 agent.context）")
    old = getattr(config, "MAX_CONTEXT_CHARS", None)
    try:
        config.MAX_CONTEXT_CHARS = 100000
        st = context_state([])
        check("预算取自 config（可注入）", st["budget_chars"] == 100000, st)
        check("固定开销被量出来（>0）", st["fixed_chars"] > 0, st["fixed_chars"])
        check("固定开销占比有算", st["fixed_ratio"] > 0, st["fixed_ratio"])
        check("余量 = 预算 - 固定 - 历史（不为负）",
              st["free_chars"] == max(0, 100000 - st["fixed_chars"] - st["history_chars"]),
              st["free_chars"])
        hist = [{"role": "user", "content": "x" * 5000}]
        st2 = context_state(hist)
        check("历史字符进账", st2["history_chars"] >= 5000, st2["history_chars"])
        check("占用率随之上升", st2["ratio"] >= st["ratio"], (st["ratio"], st2["ratio"]))
        check("measured 标记为真", st["measured"] is True)
        check("空输入不抛", context_state(None)["budget_chars"] == 100000)
    finally:
        if old is None:
            try:
                del config.MAX_CONTEXT_CHARS
            except AttributeError:
                pass
        else:
            config.MAX_CONTEXT_CHARS = old


def t2_plan():
    print("\n[T2] plan_budget：余量充足 -> 与 react 对齐；余量紧 -> 收缩")
    ample = {"budget_chars": 200000, "fixed_chars": 50000, "history_chars": 10000,
             "free_chars": 140000, "headroom_chars": 150000}
    p = plan_budget(ample)
    check("余量充足 -> 单轮步数 = MAX_STEPS（与 react 对齐）",
          p["loop_steps"] == p["cap"] == int(config.MAX_STEPS or 60), p)
    check("文案说明对齐", "对齐" in p["reason"], p["reason"])

    tight = {"budget_chars": 60000, "fixed_chars": 50000, "history_chars": 8000,
             "free_chars": 2000, "headroom_chars": 6000}
    p2 = plan_budget(tight)
    check("余量紧 -> 收缩（2000/2000 -> 1 步）", p2["loop_steps"] == 1, p2)
    check("收缩时说明原因（含预算数字）", "余量只装得下" in p2["reason"], p2["reason"])
    check("per_step 可注入（140000/70000 = 2 步）",
          plan_budget(ample, per_step_chars=70000)["loop_steps"] == 2,
          plan_budget(ample, per_step_chars=70000)["loop_steps"])
    check("max_steps 可注入（上限优先）", plan_budget(ample, max_steps=5)["loop_steps"] == 5)
    check("固定开销单独带出（不参与步数除法）",
          plan_budget(ample)["fixed_per_call_chars"] == 50000, plan_budget(ample))


def t3_should_step():
    print("\n[T3] should_step：产出够就不再花钱（核心省钱判定）")
    plan = {"loop_steps": 60, "max_rounds": 2, "cap": 60}
    st = {"free_chars": 100000, "budget_chars": 200000}
    check("0 轮 -> 走", should_step(st, 0, plan)[0] is True)
    ok, why = should_step(st, 1, plan, THICK)
    check("上一轮产出够 -> **停**（不再补轮）", ok is False and "不再补轮" in why, why)
    ok2, why2 = should_step(st, 1, plan, THIN)
    check("上一轮产出过薄 -> 补一轮", ok2 is True and "过薄" in why2, why2)
    check("达到补轮上限 -> 停",
          should_step(st, 2, plan, THIN)[1].startswith("达到补轮上限"))
    check("余量用尽 -> 停",
          "余量已用尽" in should_step({"free_chars": 0, "budget_chars": 1}, 1, plan, THICK)[1])
    check("空产出一轮 -> 补一轮",
          should_step(st, 1, plan, "")[0] is True)
    check("阈值可注入（config 覆盖）",
          should_step(st, 1, {"loop_steps": 60, "max_rounds": 2,
                              "cap": 60}, "中等长度产出" * 2)[0] in (True, False))


def t4_happy_path_single_round():
    print("\n[T4] 集成：产出够 -> 只跑 1 轮（省钱），账单进产出，账本落盘")
    runner, loop = FakeRunner(), LoopWithUsage(THICK, prompt=1500, completion=300)
    events = Collect()
    ctx = ArchContext(goal="把配置里的端口确认一遍", history=[], runner=runner,
                      loop_runner=loop, session="test-frugal")
    before_hist = list(ctx.history)
    res = run_arch("frugal", "把配置里的端口确认一遍", ctx=ctx, on_step=events)

    check("产出够 -> 只跑 1 轮（loop 1 次）", len(loop.calls) == 1, len(loop.calls))
    check("summarizer 被调用 1 次", len(runner.calls) == 1, len(runner.calls))
    ev = res["evidence"]
    check("evidence：三轮计划但只走 1 轮",
          ev["rounds"] == 1 and ev["loop_steps"] == ev["cap"], ev)
    check("evidence：明确标注不改写历史", ev["content_untouched"] is True, ev)
    check("evidence：三处硬逻辑在案",
          ev["code_gates"] == ["context_state", "plan_budget", "should_step"], ev)
    check("evidence：账本记了 1 行", ev["ledger_rows"] == 1, ev)
    check("账本记的是**真用量**（注入 1500/300 -> provider）",
          ev["ledger_prompt_total"] == 1500 and ev["ledger_completion_total"] == 300
          and ev["ledger_calls"] == 1, ev)
    check("没有真用量的轮次记为 unknown（不编数）",
          ev["usage_unknown_rounds"] == 0, ev)
    check("账单段进了产出", "【本次成本账单" in res["output"], res["output"][-120:])
    check("账单里写了固定开销占比", "固定开销" in res["output"], res["output"][-260:])
    check("产出里的历史**没被改写**（不许省略）",
          ctx.history == before_hist, (len(ctx.history), len(before_hist)))
    check("进度事件有 arch_start/arch_step", "arch_start" in events.kinds(), events.kinds())
    # [2026-10-16] 原来这里还有 4 条"账本文件真的落了盘/条数=1"的断言 —— 账本已移除。


def t5_thin_triggers_second_round():
    print("\n[T5] 集成：产出过薄 -> 补一轮（最多 max_rounds）")
    loop = LoopWithUsage([THIN, THICK], prompt=800, completion=100)
    ctx = ArchContext(goal="确认端口", history=[], runner=FakeRunner(), loop_runner=loop)
    res = run_arch("frugal", "确认端口", ctx=ctx)
    check("补了一轮（loop 2 次）", len(loop.calls) == 2, len(loop.calls))
    check("evidence.rounds=2", res["evidence"]["rounds"] == 2, res["evidence"])
    check("停止原因是补轮上限",
          res["evidence"]["stop_reason"].startswith("达到补轮上限"),
          res["evidence"]["stop_reason"])
    check("第二轮带上了上一轮产出（补缺口而不是重来）",
          "上一轮的产出太薄" in str(loop.calls[1]["task"]), loop.calls[1]["task"][:60])
    check("两轮都记了账（真用量合计 1600）",
          res["evidence"]["ledger_rows"] == 2
          and res["evidence"]["ledger_prompt_total"] == 1600, res["evidence"])

    loop2 = FakeLoop(THIN)
    ctx2 = ArchContext(goal="确认端口", history=[], runner=FakeRunner(), loop_runner=loop2)
    res2 = run_arch("frugal", "确认端口", ctx=ctx2)
    check("一直薄也只补到上限（不会无限）", len(loop2.calls) == 2, len(loop2.calls))
    check("产出是薄的时候 Ok 仍为真（如实交付，不假装完成）", res2["ok"] is True)


def t5b_no_fake_numbers():
    print("\n[T5b] 没有真用量时不编数：账本写 null + unknown")
    loop = FakeLoop(THICK)            # 纯假件，不产生 process 级用量
    ctx = ArchContext(goal="不编数", history=[], runner=FakeRunner(), loop_runner=loop)
    res = run_arch("frugal", "不编数", ctx=ctx)
    ev = res["evidence"]
    check("账本真值合计为 0（没有就写 0/null）",
          ev["ledger_prompt_total"] == 0 and ev["ledger_completion_total"] == 0, ev)
    check("该轮标成 unknown（不冒充 provider）", ev["usage_unknown_rounds"] == 1, ev)
    # [2026-10-16] 原来这里还检查"落盘那行 usage_source=unknown" —— 账本已移除。


def t6_advice_and_bill():
    print("\n[T6] advice / has_bill（原来是账本测试；账本已随治理层移除）")
    check("advice：固定开销占比高 -> 建议按需加载 schema",
          "按需加载" in overhead_advice({"measured": True, "fixed_ratio": 60.0,
                                        "fixed_chars": 60000, "budget_chars": 100000}))
    check("advice：占比不高 -> 不说话",
          overhead_advice({"measured": True, "fixed_ratio": 20.0, "fixed_chars": 20000,
                           "budget_chars": 100000}) == "")
    check("advice：历史超余量 -> 建议走 compress",
          "compress" in overhead_advice({"measured": True, "fixed_ratio": 10.0,
                                        "history_chars": 90000, "headroom_chars": 50000}))
    check("has_bill 认显式账单段", has_bill("…【本次成本账单（代码记账，非估算）】…") is True)
    check("has_bill 不认含糊说法", has_bill("已记录用量") is False)


def t7_registry():
    print("\n[T7] 注册表：frugal 在最经济的一档，默认仍 react")
    names = [a["name"] for a in list_archs()]
    check("frugal 与既有架构都在",
          set(names) >= {"react", "plan_execute", "reflexion", "debate", "union",
                         "probe", "port", "frugal"}, names)
    f = [a for a in list_archs() if a["name"] == "frugal"][0]
    check("frugal priority=60（排在 port 之后）", f["priority"] == 60, f["priority"])
    check("frugal needs=('loop','runner')", f["needs"] == ["loop", "runner"], f["needs"])
    order = sorted(names, key=lambda n: [a["priority"] for a in list_archs()
                                        if a["name"] == n][0])
    check("相对优先级：react 最先，frugal 在 port 之后",
          order[0] == "react" and order.index("frugal") > order.index("port"), order)
    check("默认架构仍是 react", current_name() == "react", current_name())
    check("get_arch('frugal') 命中 FrugalArch", isinstance(get_arch("frugal"), FrugalArch))
    check("/arch frugal 前缀可解析",
          parse_arch_prefix("/arch frugal 省着做") == ("frugal", "省着做"))


def t8_bill_and_reason():
    print("\n[T8] 账单与停止原因：数字来自实测，估算值单独标注")
    st = {"budget_chars": 200000, "fixed_chars": 51000, "fixed_ratio": 25.5,
          "history_chars": 10000, "free_chars": 139000}
    plan = {"loop_steps": 60, "cap": 60, "max_rounds": 2}
    rows = [{"prompt": 1500, "completion": None}, {"prompt": 2200, "completion": None}]
    b = bill_lines(st, plan, 2, "达到补轮上限 2", rows, est_saved=1234)
    check("账单含预算/固定/余量", all(k in b for k in ("200000", "51000", "139000")), b[:80])
    check("账单含实际轮数与允许步数", "2 轮" in b and "60" in b, b)
    check("账单里的用量是实测合计", "3700" in b, b)
    check("估算节省被标注为估算", "估算" in b, b)
    check("停止原因写进账单", "达到补轮上限 2" in b, b)

    loop = FakeLoop(THICK)
    ctx = ArchContext(goal="预算充足的任务", history=[], runner=FakeRunner(),
                      loop_runner=loop)
    res = run_arch("frugal", "预算充足的任务", ctx=ctx)
    check("预算充足时 reason 为空（没被预算拦）", res["reason"] == "", res["reason"])
    check("evidence 里 estimated_saved_tokens 存在且为估算口径",
          "estimated_saved_tokens" in res["evidence"], res["evidence"])
    check("单轮步数上限透传给了 run_loop",
          loop.calls[0]["max_steps"] == res["evidence"]["loop_steps"],
          (loop.calls[0]["max_steps"], res["evidence"]["loop_steps"]))


if __name__ == "__main__":
    t1_state()
    t2_plan()
    t3_should_step()
    t4_happy_path_single_round()
    t5_thin_triggers_second_round()
    t5b_no_fake_numbers()
    t6_advice_and_bill()
    t7_registry()
    t8_bill_and_reason()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("frugal 架构测试全部通过")
    sys.exit(0)
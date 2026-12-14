# -*- coding: utf-8 -*-
"""probe 架构：取证式 —— 未知项排序、代码判停机、交付闸、三条退化路径。

[2026-10-11 新增] 钉死的东西：
  1. 三处**硬逻辑**都是纯函数，直接喂数据单测（不调模型、不经过架构）：
     rank_unknowns（下一个测什么）/ must_stop（何时停）/ blocking_unverified（交付闸）；
  2. 内环行为：只推进**阻塞性**未知项；探测走 ctx.run_loop（真实工具），
     不是 ctx.ask 的"凭印象回答"；
  3. no-new-info 停机：连续两次探测没有新增事实就停（防探测过载），
     而不是被次数上限掩盖；
  4. 交付闸：模型漏写未核实项时，由**代码**把「未核实」段补进产出；
  5. 三条退化路径都不抛：列不出未知项 -> 单探测；探测空产出 -> still_unknown；
     汇总失败 -> 兜底拼装；预算/次数触顶 -> 如实写 reason。

运行：python tests/arch_probe_test.py
"""
import atexit
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"
from _arch_fakes import Collect, FakeLoop, FakeRunner  # noqa: E402

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_arch_probe_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness.arch import (  # noqa: E402
    ArchContext, current_name, get_arch, list_archs, parse_arch_prefix, run_arch,
)
from xlly_harness.arch.probe import (  # noqa: E402
    NO_NEW_INFO_LIMIT, blocking_unverified, must_stop, new_facts, parse_frame,
    parseJson, rank_unknowns, shingles, unverified_block, verdict_of,
)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


FRAME_ONE = ('{"decision":"确认端口与启动方式",'
             '"unknowns":[{"id":"U1","question":"服务监听哪个端口","why_matters":"写错就连不上",'
             '"check":"读 config 与 server 源码","blocking":true,"impact":0.9,'
             '"confidence":0.2,"cost":1}]}')
FRAME_TWO = ('{"decision":"确认端口与鉴权",'
             '"unknowns":[{"id":"U1","question":"服务监听哪个端口","why_matters":"写错连不上",'
             '"check":"读源码","blocking":true,"impact":0.9,"confidence":0.2,"cost":1},'
             '{"id":"U2","question":"接口是否需要鉴权","why_matters":"漏了就是安全问题",'
             '"check":"看路由装饰器","blocking":true,"impact":0.8,"confidence":0.3,"cost":1}]}')
PROBE_OK = "读了 xlly_harness/server/app.py：VERIFIED: 监听 8765，且 /v1/... 需要 token"
PROBE_EMPTY = ""


class ProbeRunner(FakeRunner):
    """planner 给 FRAME，summarizer 给交付正文。"""

    def __init__(self, frame=FRAME_ONE, final="U1 已核实：端口 8765。结论：按 8765 接入。",
                 usage=(500, 200)):
        super().__init__(replies={}, usage=usage)
        self.frame = frame
        self.final = final

    def __call__(self, spec):
        role = str(spec.get("role") or "")
        text = self.frame if role == "planner" else self.final
        self.replies = {spec.get("task") or "": text}
        return super().__call__(spec)


def t1_happy_path():
    print("\n[T1] 一次探测即取到证据 -> 交付（无未核实项，不触发闸）")
    runner = ProbeRunner()
    loop = FakeLoop(PROBE_OK)
    events = Collect()
    ctx = ArchContext(goal="把服务接进手机", history=[], runner=runner, loop_runner=loop)
    res = run_arch("probe", "把服务接进手机", ctx=ctx, on_step=events)

    check("探测走的是 loop（真实工具），不是 ask", len(loop.calls) == 1, len(loop.calls))
    check("planner + summarizer = 2 次子 agent", len(runner.calls) == 2,
          [c["role"] for c in runner.calls])
    check("产出 = summarizer 的正文（没被闸改动）", res["output"] == runner.final,
          res["output"][:60])
    check("ok=True 且没有未核实项 -> reason 为空", res["ok"] is True and res["reason"] == "",
          res["reason"])
    ev = res["evidence"]
    check("evidence：unknowns=1 / probes=1 / resolved=1 / verified=1",
          ev["unknowns"] == 1 and ev["probes"] == 1 and ev["resolved"] == 1
          and ev["verified"] == 1, ev)
    check("evidence：交付闸没被触发（证据齐了）",
          ev["blocking_unresolved"] == 0 and ev["gate_appended"] is False, ev)
    check("evidence：三处硬逻辑都记录在案",
          ev["code_gates"] == ["rank_unknowns", "must_stop", "blocking_unverified"], ev)
    check("四个阶段的步骤都在",
          [s["title"].split()[0] for s in res["steps"]] == ["FRAME", "PROBE", "COMMIT"],
          [s["title"] for s in res["steps"]])
    check("进度事件有 arch_start / arch_step",
          "arch_start" in events.kinds() and "arch_step" in events.kinds(), events.kinds())
    check("探测结论被解析（verdict=verified）",
          "verified" in [str(r["detail"]) for r in res["records"]][-1]
          or any("verified" in str(r["detail"]) for r in res["records"]),
          [r["detail"][:40] for r in res["records"]])


def t2_rank_unit():
    print("\n[T2] 硬逻辑1 rank_unknowns：影响 x 不确定 / 成本，阻塞加权，同分按 id")
    us = [
        {"id": "U1", "blocking": True, "impact": 0.9, "confidence": 0.2, "cost": 1},
        {"id": "U2", "blocking": False, "impact": 1.0, "confidence": 0.0, "cost": 1},
        {"id": "U3", "blocking": True, "impact": 0.5, "confidence": 0.5, "cost": 3},
        {"id": "U4", "blocking": True, "impact": 0.9, "confidence": 0.2, "cost": 1},
    ]
    order = [u["id"] for u in rank_unknowns(us)]
    check("阻塞且高影响/低成本者优先（U1/U4 在最前）", order[:2] == ["U1", "U4"], order)
    check("同分按 id 升序（U1 在 U4 前）", order.index("U1") < order.index("U4"), order)
    check("贵而影响小的排最后（U3 垫底）", order[-1] == "U3", order)
    check("已解决的退出排序", [u["id"] for u in rank_unknowns(
        [dict(us[0], status="resolved"), us[1]])] == ["U2"])
    check("脏数据不抛（None / 非 dict / 缺字段）",
          rank_unknowns([None, "x", {"id": "Z"}]) and True)
    check("空输入返回空表", rank_unknowns([]) == [] and rank_unknowns(None) == [])


def t3_stop_unit():
    print("\n[T3] 硬逻辑2 must_stop：预算 > 次数上限 > no-new-info（按此优先级）")
    check("预算触顶优先，且原因原样带出",
          must_stop(0, 5, "达到架构 token 上限 100") == "达到架构 token 上限 100")
    check("次数上限生效", "探测次数上限 3" in must_stop(3, 3))
    check("连续无新增事实 -> 停",
          "没有新增事实" in must_stop(1, 9, no_new_streak=NO_NEW_INFO_LIMIT))
    check("还可以继续时返回空串", must_stop(0, 3) == "")
    check("阈值可被参数覆盖（单测友好）", must_stop(1, 9, no_new_streak=1, no_new_limit=1) != "")


def t4_gate_and_thrash():
    print("\n[T4] 硬逻辑3 交付闸 + no-new-info：模型漏写未核实 -> 代码补上")
    # (a) 点名也不能骗过闸：模型写"U1 已核实"，但 U1 其实一条证据都没有
    runner = ProbeRunner(frame=FRAME_ONE,
                         final="U1 已核实：端口 8765。结论：按 8765 接入。")
    ctx = ArchContext(goal="接服务", history=[], runner=runner, loop_runner=FakeLoop(""))
    res = run_arch("probe", "接服务", ctx=ctx)
    ev = res["evidence"]
    check("点名骗不过交付闸（产出里没有「未核实」段就补）", ev["gate_appended"] is True, ev)
    check("补进去的是代码生成的段", "【未核实" in res["output"], res["output"][-90:])
    check("reason 如实列出未核实项", res["reason"].startswith("未核实："), res["reason"])
    check("evidence 记下模型提过该未核实项（供人看矛盾）",
          ev["model_mentioned_unresolved"] == 1, ev)
    check("仍然 ok=True（未核实不是失败，但语气不许拔高）", res["ok"] is True)

    # (b) no-new-info：多条不同未知项连续空手 -> 提前停机（不是次数上限）
    frame4 = ('{"decision":"d","unknowns":[' + ",".join(
        '{"id":"U%d","question":"Q%d","why_matters":"W%d","check":"C","blocking":true,'
        '"impact":0.8,"confidence":0.3,"cost":1}' % (i, i, i) for i in (1, 2, 3, 4)) + ']}')
    runner2 = ProbeRunner(frame=frame4, final="结论：按 8765 接入。")
    ctx2 = ArchContext(goal="接服务", history=[], runner=runner2,
                       loop_runner=FakeLoop(""), data={"max_probes": 10})
    res2 = run_arch("probe", "接服务", ctx=ctx2)
    ev2 = res2["evidence"]
    check("连续空手 -> no-new-info 提前停机（不是被次数上限掩盖）",
          "没有新增事实" in str(ev2["stop_reason"]), ev2["stop_reason"])
    check("只探了 2 次（第 2 次判出没有新增事实）", ev2["probes"] == 2, ev2)
    check("停机时仍有未探的阻塞项 -> 全部进未核实",
          ev2["blocking_unresolved"] >= 1, ev2["blocking_unresolved"])
    check("没探到的那条被标成「根本没查」（不糊）", "根本没查" in res2["output"],
          res2["output"][-120:])
    check("探过没结果的标成「查了但没查到」", "查了但没查到" in res2["output"],
          res2["output"][-160:])

    # (c) 次数上限这条路径单独测
    runner3 = ProbeRunner(frame=FRAME_TWO, final="结论：按 8765 接入。")
    loop3 = FakeLoop("第 1 次：端口 8765，鉴权未提")
    ctx3 = ArchContext(goal="接服务", history=[], runner=runner3, loop_runner=loop3,
                       data={"max_probes": 1})
    res3 = run_arch("probe", "接服务", ctx=ctx3)
    check("max_probes=1 -> 只探 1 次就停", res3["evidence"]["probes"] == 1,
          res3["evidence"]["probes"])
    check("停机原因是次数上限", "上限" in str(res3["evidence"]["stop_reason"]),
          res3["evidence"]["stop_reason"])


def t5_degrade_paths():
    print("\n[T5] 三条退化路径都不抛：列不出未知项 / 探测空手 / 汇总失败")
    r1 = ProbeRunner(frame="我不会列未知项，先聊聊。")
    ctx1 = ArchContext(goal="甲", history=[], runner=r1, loop_runner=FakeLoop(PROBE_OK))
    res1 = run_arch("probe", "甲", ctx=ctx1)
    check("FRAME 非 JSON -> 退化单探测（degraded_frame=True）",
          res1["evidence"]["degraded_frame"] is True, res1["evidence"])
    check("退化后仍实测了一次", res1["evidence"]["probes"] == 1, res1["evidence"])
    check("退化不是失败（ok=True 且产出非空）",
          res1["ok"] is True and bool(res1["output"].strip()))

    r2 = ProbeRunner(frame=FRAME_ONE)
    ctx2 = ArchContext(goal="乙", history=[], runner=r2, loop_runner=FakeLoop(""))
    res2 = run_arch("probe", "乙", ctx=ctx2)
    check("探测空手 -> still_unknown，不抛", isinstance(res2, dict) and "output" in res2)
    check("空手也算未核实（进入交付闸）",
          res2["evidence"]["blocking_unresolved"] == 1 and res2["evidence"]["gate_appended"] is True,
          res2["evidence"])

    class Boom(FakeRunner):
        def __call__(self, spec):
            raise RuntimeError("模型炸了")

    ctx3 = ArchContext(goal="丙", history=[], runner=Boom(), loop_runner=FakeLoop(""))
    res3 = run_arch("probe", "丙", ctx=ctx3)
    check("子 agent 全炸也不往上抛", isinstance(res3, dict) and "output" in res3)
    check("炸了之后由兜底拼装交付（含未核实段）",
          "【未核实" in str(res3["output"]) or "未核实" in str(res3["output"]),
          str(res3["output"])[:80])


def t6_registry():
    print("\n[T6] 注册表：6 个架构 / probe 的 priority+needs / 默认仍 react")
    names = [a["name"] for a in list_archs()]
    check("probe 与既有架构都在",
          set(names) >= {"react", "plan_execute", "reflexion", "debate", "union", "probe"}, names)
    p = [a for a in list_archs() if a["name"] == "probe"][0]
    check("probe priority=50（离默认行为最远）", p["priority"] == 50, p["priority"])
    check("probe needs=('runner','loop')（ask + 真实工具两样都要）",
          p["needs"] == ["runner", "loop"], p["needs"])
    order = sorted(names, key=lambda n: [a["priority"] for a in list_archs()
                                        if a["name"] == n][0])
    check("相对优先级：react 最先，probe 在所有既有架构之后",
          order[0] == "react"
          and all(order.index("probe") > order.index(x)
                  for x in ("plan_execute", "reflexion", "debate", "union")), order)
    check("默认架构仍是 react", current_name() == "react", current_name())
    check("get_arch('probe') 命中 ProbeArch", get_arch("probe").name == "probe")
    check("/arch probe 前缀可解析", parse_arch_prefix("/arch probe 核实端口") == ("probe", "核实端口"),
          parse_arch_prefix("/arch probe 核实端口"))


def t7_helpers():
    print("\n[T7] 辅助件：FRAME 规范化 / 指纹 / 结论标记 / 交付闸清单")
    f = parse_frame('```json\n{"decision":"D","unknowns":[{"question":"甲方对不对?"},'
                    '"垃圾",{"id":"X","question":" ","blocking":false}]}\n```')
    check("围栏 JSON 能解析", f["parsed"] is True and len(f["unknowns"]) == 1, f)
    u = f["unknowns"][0]
    check("缺 id -> 补 U1", u["id"] == "U1", u["id"])
    check("缺 blocking -> 保守按 True", u["blocking"] is True, u["blocking"])
    check("impact/confidence/cost 有默认值",
          (u["impact"], u["confidence"], u["cost"]) == (0.5, 0.5, 1.0), u)
    check("空 question 被丢掉", all(x["question"].strip() for x in f["unknowns"]))
    check("非 JSON -> 空 unknowns 且 parsed=False",
          parse_frame("不是 json")["unknowns"] == [] and parse_frame("不是 json")["parsed"] is False)
    check("parseJson 失败返回 None", parseJson("x") is None)

    check("同文本 -> 没有新增事实", new_facts("端口 8765", shingles("端口 8765")) == set())
    check("改了内容 -> 有新指纹", bool(new_facts("端口 8766", shingles("端口 8765"))))
    check("短文本也能切指纹", isinstance(shingles("abc"), set) and len(shingles("abc")) == 1)
    check("verdict 解析三类标记",
          (verdict_of("VERIFIED: 是"), verdict_of("REFUTED: 否"),
           verdict_of("UNKNOWN: 查不到"), verdict_of("没标记")) ==
          ("verified", "refuted", "unknown", ""))

    uns = [{"id": "U2", "question": "要不要鉴权", "blocking": True, "status": "still_unknown",
            "why_matters": "漏了是安全问题"},
           {"id": "U3", "question": "非阻塞项", "blocking": False, "status": "open"}]
    gate = blocking_unverified(uns)
    check("交付闸只盯阻塞项", [x["id"] for x in gate] == ["U2"], gate)
    check("闸的文案含 id/问题/影响",
          all(k in unverified_block(gate) for k in ("U2", "要不要鉴权", "安全问题")),
          unverified_block(gate)[:80])
    check("refuted 的也算未核实",
          [x["id"] for x in blocking_unverified(
              [{"id": "U9", "blocking": True, "status": "resolved", "verdict": "refuted"}])]
          == ["U9"])


if __name__ == "__main__":
    t1_happy_path()
    t2_rank_unit()
    t3_stop_unit()
    t4_gate_and_thrash()
    t5_degrade_paths()
    t6_registry()
    t7_helpers()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("probe 架构测试全部通过")
    sys.exit(0)
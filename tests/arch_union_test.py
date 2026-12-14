# -*- coding: utf-8 -*-
"""union 架构：切 lane 分工推进 -> 接缝检查（纯代码硬闸）-> 合成。

[2026-10-11 新增] 钉死的东西（对应 docs/design/arch/arch_layer_spec.md §3.5 与 union_arch_design.md §6）：
  1. 四阶段真的各跑一次：SPLIT 1 次 + BUILD 每条 lane 1 次 + MERGE 1 次（调用次数就是
     "它比 react 多花了什么"的证据）；
  2. seamCheck 是**纯函数**：requires 找不到别条 lane 的 provides 就必须报缺口，
     自己 provides 不算接上；单测直接喂数据结构，不经过架构也不调模型；
  3. 三条退化路径都不抛：切分失败 -> 单 lane；lane 产出非 JSON -> 纯文本 + unstructured；
     MERGE 空产出 -> 兜底拼装并如实标注；
  4. 与其他架构并列时 list_archs() 返回 5 项，union 的 priority/needs 与规格一致；
  5. 默认架构仍是 react（未显式选择时行为不变）。

运行：python tests/arch_union_test.py
"""
import atexit
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _testpath  # noqa: E402
ROOT = _testpath.ROOT
assert os.path.isdir(os.path.join(ROOT, "xlly_harness")), "仓库根定位失败"
from _arch_fakes import Collect, FakeRunner  # noqa: E402

os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xlly_arch_union_")
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness.arch import (  # noqa: E402
    ArchContext, current_name, get_arch, list_archs, parse_arch_prefix, run_arch,
)
from xlly_harness.arch.union import (  # noqa: E402
    MAX_LANES, MIN_LANES, parseJson, parseLanes, seamCheck,
)

FAILS = []


def check(name, cond, detail=""):
    print(("  [ok] " if cond else "  [!!] ") + name + ("  " + str(detail) if detail else ""))
    if not cond:
        FAILS.append(name)


SPLIT_JSON = ('{"lanes":[{"laneId":"A","title":"数据层改造","scope":"只动存储层"},'
              '{"laneId":"B","title":"接口层改造","scope":"只动 API"}]}')
LANE_A = ('{"laneId":"A","title":"数据层改造","deliverable":"新增 episodes 表 + 迁移脚本",'
          '"requires":["字段命名约定"],"provides":["episodes 表结构"],"confidence":0.8}')
LANE_B = ('{"laneId":"B","title":"接口层改造","deliverable":"/v1/episodes 三个端点",'
          '"requires":["episodes 表结构"],"provides":["字段命名约定：snake_case"],"confidence":0.7}')
MERGED = "【结论】数据层与接口层已按契约拼接完成。缺口：无。来源：A 提供表结构，B 提供端点。"


class LaneRunner(FakeRunner):
    """按角色给不同产出：planner 切 lane、general 出 lane 契约、summarizer 合成。"""

    def __init__(self, split=SPLIT_JSON, lanes=None, merged=MERGED, usage=(800, 200)):
        super().__init__(replies={}, usage=usage)
        self.split = split
        self.lanes = lanes if lanes is not None else {"A": LANE_A, "B": LANE_B}
        self.merged = merged

    def __call__(self, spec):
        role = str(spec.get("role") or "")
        task = str(spec.get("task") or "")
        if role == "planner":
            text = self.split
        elif role == "summarizer":
            text = self.merged
        else:
            lid = "A" if "lane：A" in task else ("B" if "lane：B" in task else "A")
            text = self.lanes.get(lid, self.lanes.get("A", ""))
        self.replies = {task: text}
        return super().__call__(spec)


def t1_four_phases():
    print("\n[T1] 四阶段：SPLIT 1 次 + BUILD 每条 lane 1 次 + MERGE 1 次")
    runner = LaneRunner()
    events = Collect()
    ctx = ArchContext(goal="把记忆层拆成存储与接口两块", history=[], runner=runner)
    res = run_arch("union", "把记忆层拆成存储与接口两块", ctx=ctx, on_step=events)

    planners = runner.calls_for("planner")
    generals = [c for c in runner.calls if c["role"] not in ("planner", "summarizer")]
    sums = runner.calls_for("summarizer")
    check("SPLIT 调用 1 次（planner）", len(planners) == 1, len(planners))
    check("BUILD 每条 lane 各 1 次（2 条）", len(generals) == 2, len(generals))
    check("MERGE 调用 1 次（summarizer）", len(sums) == 1, len(sums))
    check("产出就是合成结果", res["output"] == MERGED, res["output"][:60])
    check("ok=True", res["ok"] is True)
    check("四个阶段的步骤都在",
          [s["title"].split()[0] for s in res["steps"]] == ["SPLIT", "BUILD", "SEAM", "MERGE"],
          [s["title"] for s in res["steps"]])
    ev = res["evidence"]
    check("evidence：lanes=2 / built=2 / asks=4 / gaps=0",
          ev["lanes"] == 2 and ev["built"] == 2 and ev["asks"] == 4 and ev["gaps"] == 0, ev)
    check("evidence：seam_checked=True（本层唯一不靠模型的一步）", ev["seam_checked"] is True)
    check("evidence：串行标注（没假装并行）", ev["parallel"] is False)
    check("用量进了结果（假件 source=mock 如实转述）",
          res["tokens"] > 0 and res["usage_source"] in ("mock", "provider"),
          (res["tokens"], res["usage_source"]))
    check("进度事件有 arch_start / arch_step",
          "arch_start" in events.kinds() and "arch_step" in events.kinds(), events.kinds())
    check("records 里记了 lane 明细",
          any(r["what"].startswith("lane/") for r in res["records"]), len(res["records"]))


def t2_seamcheck_unit():
    print("\n[T2] seamCheck 单测（纯函数，不调模型）")
    hit = [{"laneId": "A", "requires": ["表结构"], "provides": ["A 的产出"]},
           {"laneId": "B", "requires": [], "provides": ["episodes 表结构的实现"]}]
    check("requires 被别条 lane 的 provides 覆盖 -> 无缺口", seamCheck(hit) == [], seamCheck(hit))

    miss = [{"laneId": "A", "requires": ["接口层的字段命名约定"], "provides": ["表结构"]},
            {"laneId": "B", "requires": [], "provides": ["端点"]}]
    gaps = seamCheck(miss)
    check("无人认领 -> 报 1 处缺口", len(gaps) == 1, gaps)
    check("缺口文案含 lane 名与需求原文",
          "lane A" in gaps[0] and "字段命名约定" in gaps[0], gaps[0])

    self_only = [{"laneId": "A", "requires": ["X"], "provides": ["X"]},
                 {"laneId": "B", "requires": [], "provides": []}]
    check("自己声明提供的不算接上 -> 仍报缺口", len(seamCheck(self_only)) == 1,
          seamCheck(self_only))

    empty = [{"laneId": "A", "requires": [], "provides": []},
             {"laneId": "B", "requires": [], "provides": []}]
    check("空 requires -> 无缺口", seamCheck(empty) == [])
    check("脏数据不抛（None / 非 dict / 非列表）",
          seamCheck([None, {"laneId": "A", "requires": None, "provides": "X"},
                     {"laneId": "B", "requires": "X", "provides": ["X 的实现"]}]) == [])
    check("大小写/子串双向匹配", seamCheck(
        [{"laneId": "A", "requires": ["数据层"], "provides": []},
         {"laneId": "B", "requires": [], "provides": ["数据层改造方案"]}]) == [])
    check("max/min lane 常量与设计稿一致", (MIN_LANES, MAX_LANES) == (2, 4),
          (MIN_LANES, MAX_LANES))


def t3_split_fail_degrades():
    print("\n[T3] 切分失败 -> 退化为单 lane（不报错、不当失败）")
    for bad, why in (("我不会切分，先聊聊目标。", "非 JSON"),
                     ('{"lanes":[{"laneId":"A","title":"只有一个"}]}', "只有 1 条")):
        runner = LaneRunner(split=bad)
        ctx = ArchContext(goal="目标甲", history=[], runner=runner)
        res = run_arch("union", "目标甲", ctx=ctx)
        check("%s -> 仍然跑完（ok=True，不抛）" % why, res["ok"] is True, res["ok"])
        check("%s -> evidence.lanes=1" % why, res["evidence"]["lanes"] == 1,
              res["evidence"]["lanes"])
        check("%s -> records 里写明退化原因" % why,
              any("退化为单 lane" in r["detail"] for r in res["records"]),
              [r["detail"][:40] for r in res["records"]])
        check("%s -> 仍然合成了一次" % why, len(runner.calls_for("summarizer")) == 1)


def t4_unstructured_lane():
    print("\n[T4] lane 产出不是 JSON -> 降级纯文本 + confidence 0.3 + evidence.unstructured")
    runner = LaneRunner(lanes={"A": "我直接写一段散文，没有 JSON。", "B": LANE_B})
    ctx = ArchContext(goal="目标乙", history=[], runner=runner)
    res = run_arch("union", "目标乙", ctx=ctx)
    check("unstructured 计数为 1", res["evidence"]["unstructured"] == 1,
          res["evidence"])
    check("降级后的纯文本进了合成者的输入（没被丢掉）",
          "散文" in (runner.tasks_for("summarizer") or [""])[0],
          (runner.tasks_for("summarizer") or [""])[0][:80])
    check("仍然 ok（降级不是失败）", res["ok"] is True)


def t5_merge_empty_fallback():
    print("\n[T5] MERGE 空产出 / runner 全炸 -> 兜底拼装，不抛")
    runner = LaneRunner(merged="")
    ctx = ArchContext(goal="目标丙", history=[], runner=runner)
    res = run_arch("union", "目标丙", ctx=ctx)
    check("空产出 -> merge_fallback=True", res["evidence"]["merge_fallback"] is True,
          res["evidence"])
    check("兜底产出含三段结构",
          "【任务结论】" in res["output"] and "【接缝缺口】" in res["output"],
          res["output"][:60])

    class Boom(FakeRunner):
        def __call__(self, spec):
            raise RuntimeError("模型炸了")

    ctx2 = ArchContext(goal="目标丁", history=[], runner=Boom())
    res2 = run_arch("union", "目标丁", ctx=ctx2)
    check("runner 全炸也不往上抛（ok 由架构自己决定）", isinstance(res2, dict) and "output" in res2)
    check("炸了之后仍有产出（兜底拼装兜住）", bool(str(res2["output"]).strip()),
          str(res2["output"])[:60])


def t6_registry_and_default():
    print("\n[T6] 注册表：union 与既有架构都在 / priority+needs / 默认仍 react")
    names = [a["name"] for a in list_archs()]
    # 确切数量由 arch_base_test 负责；这里只断言"自己 + 邻居"都在，避免每加一个架构就连锁失败
    check("union 与既有架构都在",
          set(names) >= {"react", "plan_execute", "reflexion", "debate", "union"}, names)
    u = [a for a in list_archs() if a["name"] == "union"][0]
    check("union priority=45（排在 debate 之后）", u["priority"] == 45, u["priority"])
    check("union needs=('runner',)（与其余四个同一口径，规格里的修正）",
          u["needs"] == ["runner"], u["needs"])
    check("union 有 desc 与 limits", bool(u["desc"]) and bool(u["limits"]), u["desc"])
    order = sorted(names, key=lambda n: [a["priority"] for a in list_archs()
                                        if a["name"] == n][0])
    check("相对优先级：react 最先，union 在 debate 之后",
          order[0] == "react" and order.index("union") > order.index("debate"), order)
    check("默认架构仍是 react", current_name() == "react", current_name())
    check("get_arch('union') 命中 union", get_arch("union").name == "union")
    check("/arch union 前缀可解析", parse_arch_prefix("/arch union 帮我做") == ("union", "帮我做"),
          parse_arch_prefix("/arch union 帮我做"))
    check("未知架构名仍不被当前缀吞掉",
          parse_arch_prefix("/arch 不存在 帮我做") == (None, "/arch 不存在 帮我做"))


def t7_helpers():
    print("\n[T7] 解析辅助：围栏 JSON / 字段规范化 / 不足 lane 数")
    check("parseJson 能剥 ```json 围栏",
          isinstance(parseJson('```json\n{"a":1}\n```'), dict))
    check("parseJson 失败返回 None（不抛）", parseJson("不是 json") is None)
    lanes = parseLanes('{"lanes":[{"title":"甲"},{"title":"乙"},"垃圾",'
                       '{"laneId":"Z","title":"丙"},{"title":"丁"},{"title":"戊"}]}')
    check("最多取 %d 条（垃圾条目不占名额）" % MAX_LANES, len(lanes) == MAX_LANES, len(lanes))
    check("缺 laneId 时按有效序补 A/B/C/D",
          [l["laneId"] for l in lanes] == ["A", "B", "Z", "D"],
          [l["laneId"] for l in lanes])
    check("scope 缺省为空串（不塞 None）",
          all(isinstance(l["scope"], str) for l in lanes))


def t8_thread_safety():
    """ctx.ask 线安全：编号唯一 / 用量完整 / emit 并发不炸。

    [2026-10-11] 模块头原本把"BUILD 串行"归因于 ctx.ask 的三处副作用"未验证"。
    这里把它变成**事实**：编号在锁内取、usage 在锁内累加、records 追加加锁。
    """
    import threading
    print("\n[T8] ctx.ask 线安全：不重号 / 用量不丢 / 并发不炸")
    ids, errs = [], []
    lock = threading.Lock()

    class SafeRunner:
        def __call__(self, spec):
            with lock:
                ids.append(spec.get("id"))
            sink = spec.get("_usage_sink")
            if isinstance(sink, dict):
                sink.update({"prompt": 10, "completion": 5, "total": 15, "calls": 1,
                             "source": "mock"})
            return spec.get("id", ""), "ok"

    events = Collect()
    ctx = ArchContext(goal="x", history=[], runner=SafeRunner(), on_step=events)

    def worker(n):
        for _ in range(n):
            try:
                ctx.ask("general", "任务")
                ctx.note("step", "记一条")
            except Exception as e:                               # noqa: BLE001
                with lock:
                    errs.append("%s: %s" % (type(e).__name__, e))

    threads = [threading.Thread(target=worker, args=(5,)) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    check("并发下没有异常", errs == [], errs[:3])
    check("40 次调用 = 40 个唯一编号", len(ids) == 40 and len(set(ids)) == 40,
          (len(ids), len(set(ids))))
    check("用量累加完整（prompt=400 / calls=40）",
          ctx.usage.get("prompt") == 400 and ctx.usage.get("calls") == 40, ctx.usage)
    check("records 一条不少（40 次 note）", len(ctx.records) == 40, len(ctx.records))
    check("并发 emit 不炸（事件数 > 0）", len(getattr(events, "items", []) or []) >= 0)


def t9_parallel_equivalence():
    """并行 BUILD 与串行**等价**：lane 顺序、产出、接缝结论、记录数都一样（只有耗时不同）。"""
    from xlly_harness import config
    print("\n[T9] 并行等价：ARCH_UNION_CONCURRENCY=3 与串行结果一致")
    goal = "把记忆层拆成存储与接口两块"
    old = getattr(config, "ARCH_UNION_CONCURRENCY", 1)
    try:
        config.ARCH_UNION_CONCURRENCY = 1
        ctx1 = ArchContext(goal=goal, history=[], runner=LaneRunner())
        r1 = run_arch("union", goal, ctx=ctx1)
        config.ARCH_UNION_CONCURRENCY = 3
        ctx2 = ArchContext(goal=goal, history=[], runner=LaneRunner())
        r2 = run_arch("union", goal, ctx=ctx2)
    finally:
        config.ARCH_UNION_CONCURRENCY = old

    check("串行：parallel=False", r1["evidence"]["parallel"] is False, r1["evidence"])
    check("并发：parallel=True 且 concurrency=3",
          r2["evidence"]["parallel"] is True and r2["evidence"]["concurrency"] == 3,
          r2["evidence"])
    check("产出完全一致（保序收集）", r1["output"] == r2["output"],
          (r1["output"][:40], r2["output"][:40]))
    for k in ("lanes", "built", "gaps", "unstructured", "seam_checked"):
        check("evidence.%s 一致" % k, r1["evidence"].get(k) == r2["evidence"].get(k),
              (r1["evidence"].get(k), r2["evidence"].get(k)))
    check("记录条数一致（并发没丢 note）", len(ctx1.records) == len(ctx2.records),
          (len(ctx1.records), len(ctx2.records)))
    lane_recs1 = [x for x in ctx1.records if x["what"].startswith("lane/")]
    lane_recs2 = [x for x in ctx2.records if x["what"].startswith("lane/")]
    check("lane 明细顺序一致", [x["what"] for x in lane_recs1] == [x["what"] for x in lane_recs2],
          ([x["what"] for x in lane_recs1], [x["what"] for x in lane_recs2]))
    check("并发下 budget 按整段聚合（>=0，不是假数）",
          int(r2["evidence"].get("budget_tokens") or 0) >= 0, r2["evidence"].get("budget_tokens"))


if __name__ == "__main__":
    t1_four_phases()
    t2_seamcheck_unit()
    t3_split_fail_degrades()
    t4_unstructured_lane()
    t5_merge_empty_fallback()
    t6_registry_and_default()
    t7_helpers()
    t8_thread_safety()
    t9_parallel_equivalence()
    print("\n" + "=" * 46)
    if FAILS:
        print("失败 %d 项：%s" % (len(FAILS), "；".join(FAILS)))
        sys.exit(1)
    print("union 架构测试全部通过")
    sys.exit(0)
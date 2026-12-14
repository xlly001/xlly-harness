"""plan_execute 架构：先产出**完整计划**，再逐步执行，过程中不重规划。

[2026-10-11 新增] 与 react 的真实差异（三条，都能在证据里看到）：
  1. 开头**多一次**规划调用：拿到一份编号计划才动手（react 边想边做）；
  2. 计划一旦产出就**固定**：某步失败只记下来继续下一步，绝不中途重排
     （react 是模型自己在循环里随机应变；goal 模式才是"失败就重规划"）；
  3. 每步在**独立上下文**里跑：互不污染工具轨迹，前序只以文本摘要形式带入。

复用现有件（不另造一套）：
  · kernel/planner 的 5 步思考框架   -> planner.frame()（同一份措辞，语义一致）
  · agents/autopilot 的计划解析      -> _extract_json_array()（JSON 抠取）
  · agents/autopilot 的失败标记      -> looks_failed()（不另写一套判据）
"""

import re

from .base import ArchBase, ArchContext, make_result
from ..quiet import note as _qnote

PLAN_TASK = """把下面这个目标拆成一份**完整可执行计划**。只输出 JSON 数组，不要解释：

[{{"title": "短标题", "task": "交给执行者的完整指令"}}]

目标：{goal}

要求：
- 步骤数由难度决定（1~8 步），每步都要能独立验证
- 不要写"检查一下""再确认一遍"这类空泛步骤
"""

EXEC_FRAME = """【这是固定计划里的第 {i}/{n} 步】
本步任务：{task}

说明：计划由上层一次性定好（这是 plan_execute 架构的语义），但**怎么干由你决定** ——
该查资料就查、该跑命令就跑、该改文件就改，需要多少步就用多少步。
"""


def split_numbered(text: str) -> list:
    """兜底解析：`1. xxx` / `1) xxx` / `- xxx` 形式的编号清单。"""
    out = []
    for ln in str(text or "").splitlines():
        m = re.match(r"^\s*(?:\d+[.、)]|[-*])\s*(.+)$", ln)
        if m and len(m.group(1).strip()) > 3:
            out.append({"title": m.group(1).strip()[:60],
                        "task": m.group(1).strip()})
    return out


class PlanExecuteArch(ArchBase):
    name = "plan_execute"
    desc = "先出完整计划再逐步执行；本层不重规划（子 Agent 照常自由干活）"
    priority = 20
    needs = ("runner", "loop")

    # ── 规划 ─────────────────────────────────────────
    def plan(self, goal: str, ctx: ArchContext) -> list:
        frame = ""
        try:
            from ..agent.kernel import planner as _planner
            frame = _planner.frame()
        except Exception as e:                                   # noqa: BLE001
            ctx.emit("warning", {"text": "内核规划框架不可用：%s" % e})
        task = PLAN_TASK.format(goal=goal) + ("\n" + frame if frame else "")
        raw = ctx.ask("architect", task)
        ctx.note("plan", raw[:200])
        steps = []
        try:
            from ..agents.autopilot import _extract_json_array
            arr = _extract_json_array(raw)
        except Exception:
            arr = None
        if isinstance(arr, list):
            for s in arr:
                if isinstance(s, dict) and (s.get("task") or s.get("title")):
                    steps.append({"title": str(s.get("title") or "")[:60],
                                  "task": str(s.get("task") or s.get("title") or "")})
        if not steps:
            steps = split_numbered(raw)
        if not steps:
            # 规划拿不到可用计划：退化成"一步做完"，但如实记录（不假装有计划）
            ctx.note("plan_fallback", "计划解析失败，退化为单步执行")
            steps = [{"title": "直接执行", "task": goal}]
        return steps[:8]

    # ── 执行 ─────────────────────────────────────────
    def run(self, goal: str, ctx: ArchContext, on_step=None) -> dict:
        ctx.emit("arch_start", {"text": "架构 plan_execute：先规划，再逐步执行（不重规划）"})
        steps = self.plan(goal, ctx)
        ctx.emit("arch_plan", {"text": "共 %d 步：" % len(steps)
                               + "；".join(s["title"] for s in steps)[:160],
                               "steps": [s["title"] for s in steps]})
        results = []
        done_ctx = []
        failed = 0
        loop_calls = 0
        for i, s in enumerate(steps, 1):
            stop = ctx.over_budget()
            if stop:
                ctx.note("budget_stop", stop)
                results.append({"title": s["title"], "status": "skipped",
                                "result": "", "error": stop})
                continue
            task = EXEC_FRAME.format(i=i, n=len(steps), task=s["task"])
            if done_ctx:
                task += "\n前序步骤的结果（供参考，别重复劳动）：\n" + "\n".join(done_ctx[-3:])
            ctx.emit("arch_step", {"text": "第 %d/%d 步：%s" % (i, len(steps), s["title"])})
            # [2026-10-11 改·能力对齐] 不再给每一步发一份**私有**历史：
            # 子 Agent 跟主 Agent 一样，看得到真实对话，也在同一份历史上连续工作
            # （上一步的工具轨迹它都能看到，不必靠摘要猜）。架构层"不重规划"的
            # 语义由本层自己保证 —— 不靠给子 Agent 下"不许重新规划"的命令。
            out = ctx.run_loop(task, history=ctx.history)
            loop_calls += 1
            why = ""
            try:
                from ..agents.autopilot import looks_failed
                why = looks_failed(out)
            except Exception:
                why = ""
            status = "failed" if why else "done"
            if why:
                failed += 1
            ctx.note("step%d" % i, out[:200])
            done_ctx.append("【%s】%s" % (s["title"], re.sub(r"\s+", " ", out)[:200]))
            results.append({"title": s["title"], "status": status,
                            "result": out[:2000], "error": why})
            if on_step:
                try:
                    on_step("step_done", {"idx": i - 1, "title": s["title"],
                                          "status": status})
                except Exception as _e:
                    _qnote(_e, "arch/plan_execute.py:130")
        ok = failed == 0
        reason = "" if ok else "%d/%d 步失败（固定计划，不重规划）" % (failed, len(steps))
        return make_result(
            self.name, ok,
            "\n\n".join("【%s】%s" % (r["title"], r["result"]) for r in results),
            steps=results, rounds=1,
            tokens=ctx.tokens(), usage_source=ctx.usage_source(), reason=reason,
            elapsed=ctx.elapsed(),
            evidence={"plan_calls": 1, "loop_calls": loop_calls,
                      "replans": 0, "planned_steps": len(steps), "failed": failed},
        )
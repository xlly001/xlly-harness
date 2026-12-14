"""spawn_subagent：派一个子 Agent 做一件事。

[2026-10-11 重写·能力对齐] 用户定调：**子 Agent 也是跟主 Agent 一样干活的
agent，不该被限制怎么干**。这个文件原来自己养了一套迷你循环，还带三处限制：

  1. 自己的 FORBIDDEN 名单（不许 remember / 不许再派子 Agent / 不许后台任务…）；
  2. 系统提示写死"只完成单一任务 / 最多调用 5 次工具 / 不要问问题"；
  3. track=False —— 它的真实用量既不进 token_stats 也不进任何熔断口径。

现在**删掉重复实现，直接走 agents/orchestrator.run_one**：与专家团、目标模式、
架构层用的是同一条子 Agent 链路 —— 同一套工具面（含派子 Agent、自改、记忆）、
同一套系统提示来源（角色身份，不再附加"最多 5 次"这类限制）、同一套用量记账
（track=True），并且把当前回合的对话历史带给它（子 Agent 看得到上下文）。

治理手段仍然保留，但换成**通用**的、不针对子 Agent 的：递归深度护栏
（config.SUBAGENT_MAX_DEPTH）、步数预算（config.SUBAGENT_MAX_STEPS）、
省电模式开关（STATE["power_save"]）。
"""
from .registry import tool
from ..state import STATE


def _turn_history():
    """当前回合的对话历史（拿不到就空表）—— 让子 Agent 也看得到上下文。"""
    try:
        from ..agent.loop import current_history
        return list(current_history() or [])
    except Exception:
        return []


@tool("spawn_subagent",
      "派子 Agent 完成独立子任务。它可以像主 Agent 一样查资料、跑命令、改文件、"
      "再派子 Agent（受嵌套深度与步数预算约束）。省电模式禁用。",
      {"task": {"type": "string", "description": "交给子 Agent 的完整任务描述"},
       "role": {"type": "string",
                "description": "可选角色：general/researcher/coder/critic/"
                               "summarizer/planner，默认 general"}},
      ["task"])
def _spawn(task, role="general"):
    if STATE["power_save"]:
        return "[省电模式] 子 Agent 已禁用"
    from ..agents.orchestrator import run_one
    spec = {"id": "spawn", "role": str(role or "general"),
            "task": str(task or "")}
    hist = _turn_history()
    if hist:
        spec["history"] = hist
    try:
        _tid, out = run_one(spec, progress=True)
    except Exception as e:                                     # noqa: BLE001
        return "[子 Agent 失败] %s: %s" % (type(e).__name__, e)
    return out
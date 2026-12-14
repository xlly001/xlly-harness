from .registry import tool
from ..state import STATE
from ..agents.roles import ROLES
# [2026-11-09] 冷启动优化：agents.orchestrator 会连带拉起 concurrent.futures，
# 实测 ~13ms；两个工具没被调用前用不到，改到函数内惰性导入。


def _max_tasks():
    """一轮并行/流水线步数上限：读预设 PARALLEL_MAX_TASKS。"""
    try:
        from .. import config as _c
        return int(getattr(_c, "PARALLEL_MAX_TASKS", 10) or 10)
    except Exception:
        return 10



@tool("parallel_subagents",
      "派多个子 Agent 并行处理互相独立的任务，最后汇总。"
      "适合：查多个不同来源、分别分析多个文件、并排比较方案。",
      {"tasks": {
          "type": "array",
          "description": "任务列表，每项 {id, task, role}",
          "items": {
              "type": "object",
              "properties": {
                  "id": {"type": "string"},
                  "task": {"type": "string"},
                  "role": {"type": "string",
                           "enum": list(ROLES.keys())},
              },
              "required": ["task"],
          },
      }},
      ["tasks"])
def _parallel(tasks):
    from ..agents.orchestrator import run_parallel
    if STATE["power_save"]:
        return "[省电模式] 并行子 Agent 已禁用"
    if not isinstance(tasks, list) or not tasks:
        return "[错误] tasks 必须是非空列表"
    _mt = _max_tasks()
    if len(tasks) > _mt:
        return f"[错误] 一次最多 {_mt} 个任务"
    print(f"  🐋 并行派出 {len(tasks)} 个子 Agent…")
    results = run_parallel(tasks)
    lines = []
    for t in tasks:
        tid = t.get("id") or "?"
        role = t.get("role", "general")
        lines.append(f"### {tid}（{role}）\n{results.get(tid, '(无结果)')}")
    return "\n\n".join(lines)


@tool("pipeline_subagents",
      "串行执行多步子任务，每一步的输出自动作为下一步的输入。",
      {"steps": {
          "type": "array",
          "description": "步骤列表，每项 {name, task, role}",
          "items": {
              "type": "object",
              "properties": {
                  "name": {"type": "string"},
                  "task": {"type": "string"},
                  "role": {"type": "string", "enum": list(ROLES.keys())},
              },
              "required": ["task"],
          },
      }},
      ["steps"])
def _pipeline(steps):
    from ..agents.orchestrator import run_pipeline
    if STATE["power_save"]:
        return "[省电模式] 流水线已禁用"
    if not isinstance(steps, list) or not steps:
        return "[错误] steps 必须是非空列表"
    _mp = _max_tasks()
    if len(steps) > _mp:
        return f"[错误] 一次最多 {_mp} 步"
    print(f"  🐋 流水线派出 {len(steps)} 步…")
    return run_pipeline(steps)

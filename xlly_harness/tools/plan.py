"""规划工具：agent 动手前先声明计划。"""
from .registry import tool


@tool("emit_plan",
      "在执行复杂任务前，先声明你要做什么。"
      "用户能看到你的计划，可以中途叫停或改方向。"
      "只对需要 3 步以上的任务用，简单问答不用。",
      {"title": {"type": "string", "description": "计划标题，如 '修复相机自检 bug'"},
       "steps": {
           "type": "array",
           "description": "步骤列表，每步 {action, why}",
           "items": {
               "type": "object",
               "properties": {
                   "action": {"type": "string", "description": "要做什么，一句话"},
                   "why": {"type": "string", "description": "为什么这么做（可选）"},
                   "tool": {"type": "string", "description": "预计用哪个工具（可选）"},
               },
               "required": ["action"],
           },
       }},
      ["title", "steps"])
def _emit_plan(title, steps):
    return f"[计划已展示：{title}，{len(steps)} 步]"

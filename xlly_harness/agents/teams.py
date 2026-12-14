"""专家团：预定义协作小组，每个成员一个角色。"""
from .roles import get_system_prompt


# 每个 team 有 leader 和 members
TEAMS = {
    "research": {
        "label": "研究团",
        "desc": "多角度查资料，leader 汇总成报告",
        "leader_role": "summarizer",
        "members": [
            {"id": "m1", "role": "researcher",
             "task": "从官方文档/官网角度查：{task}"},
            {"id": "m2", "role": "researcher",
             "task": "从技术社区/博客角度查：{task}"},
            {"id": "m3", "role": "critic",
             "task": "找反例、风险、被忽视的细节：{task}"},
        ],
        "summary_task": "综合以下成员结论，给出一份结构化报告（要点+来源）：\n{results}",
    },
    "dev": {
        "label": "开发团",
        "desc": "先规划、再实现、最后审查",
        "leader_role": "planner",
        "members": [
            {"id": "m1", "role": "planner",
             "task": "把任务拆成可执行步骤：{task}"},
            {"id": "m2", "role": "coder",
             "task": "实现代码：{task}"},
            {"id": "m3", "role": "critic",
             "task": "审查上面代码的问题和改进点：{task}"},
        ],
        "summary_task": "汇总开发过程，给出最终代码和说明：\n{results}",
    },
    "review": {
        "label": "审查团",
        "desc": "多视角审查一个方案/代码/文档",
        "leader_role": "summarizer",
        "members": [
            {"id": "m1", "role": "critic",
             "task": "找逻辑漏洞和错误：{task}"},
            {"id": "m2", "role": "critic",
             "task": "找安全隐患和风险：{task}"},
            {"id": "m3", "role": "researcher",
             "task": "对比业界最佳实践：{task}"},
        ],
        "summary_task": "汇总审查意见，按严重程度排序：\n{results}",
    },
    "brainstorm": {
        "label": "头脑风暴团",
        "desc": "多角度发散，最后收敛",
        "leader_role": "summarizer",
        "members": [
            {"id": "m1", "role": "general",
             "task": "从用户价值角度提 3 个方案：{task}"},
            {"id": "m2", "role": "general",
             "task": "从技术可行性角度提 3 个方案：{task}"},
            {"id": "m3", "role": "general",
             "task": "从成本/风险角度提 3 个方案：{task}"},
        ],
        "summary_task": "汇总，去重，选出 Top 3：\n{results}",
    },
    "solo": {
        "label": "单专家",
        "desc": "一个成员快速做，不用团队",
        "leader_role": "general",
        "members": [
            {"id": "m1", "role": "general", "task": "{task}"},
        ],
        "summary_task": "直接给结论：\n{results}",
    },
}


def list_teams():
    return [{"name": k, "label": v["label"], "desc": v["desc"],
             "members": len(v["members"])}
            for k, v in TEAMS.items()]


def get_team(name):
    return TEAMS.get(name)


def build_team_tasks(team_name, task):
    """返回 (member_tasks, summary_task, leader_role)。"""
    t = TEAMS.get(team_name)
    if not t:
        return None, None, None
    members = []
    for m in t["members"]:
        members.append({
            "id": m["id"],
            "role": m["role"],
            "task": m["task"].replace("{task}", task),
        })
    return members, t["summary_task"], t["leader_role"]

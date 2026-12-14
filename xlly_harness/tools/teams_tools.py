"""Teams 工具：专家团协作（**简化版，与本项目的专家团引擎不是同一套**）。

[2026-10-09 标注·架构评审 P2-6] 项目里有两个"专家团"，同名不同物：
  · **本文件**（工具层的 `run_team`）：并行成员 + leader 汇总，轻量、无预算、
    无结论校验、不落盘、不可续跑；
  · `agents/team_engine.py`（CLI `/team` 与服务端 `/v1/mode/team` 用的引擎）：
    架构师→编码→测试→审查的顺序协作，有 Budget 熔断、VERDICT 结论解析、
    team_state 落盘与断点续跑。
两者长期并存会让"专家团到底靠不靠谱"无法回答（同一句话在两个入口是两种东西）。
收敛方向：**新功能只往引擎加**，工具层保留作轻量并行查询；要完整协作请走引擎。
这里只做显式标注，不改行为（避免破坏已在用它的调用方）。
"""
from .registry import tool


@tool("list_teams",
      "列出所有可用的专家团（team）。",
      {}, [])
def _list_teams():
    from ..agents.teams import list_teams
    items = list_teams()
    lines = []
    for t in items:
        lines.append(f"- {t['name']}（{t['label']}，{t['members']} 人）：{t['desc']}")
    return "\n".join(lines)


@tool("run_team",
      "让一个专家团协作完成复杂任务。团队先并行分工，再由 leader 汇总。"
      "适合：需要多角度研究、开发+审查、方案头脑风暴等。"
      "teams 可选：research / dev / review / brainstorm / solo。",
      {"team": {"type": "string", "description": "团队名，如 research"},
       "task": {"type": "string", "description": "任务描述"}},
      ["team", "task"])
def _run_team(team, task):
    from ..agents.teams import build_team_tasks, get_team
    from ..agents.orchestrator import run_one
    from ..state import STATE
    from ..ui import C

    if STATE.get("power_save"):
        return "[省电模式] 专家团已禁用"

    t = get_team(team)
    if not t:
        from ..agents.teams import list_teams
        names = ", ".join(x["name"] for x in list_teams())
        return f"[错误] 未知团队：{team}。可用：{names}"

    members, summary_tpl, leader_role = build_team_tasks(team, task)
    if not members:
        return "[错误] 团队定义为空"

    print(f"  🐋 启动专家团 [{t['label']}]，{len(members)} 名成员并行工作…")

    # 1. 并行跑成员
    # [2026-10-13 修·审计发现] 原来是 `for fut in as_completed(futures)` 之后再
    # `fut.result(timeout=180)` —— as_completed 只会**交出已经完成**的 future，
    # 所以那个 timeout 永远不会触发：注释给人"每个成员最多 180 秒"的印象，
    # 实际**没有任何时限**，一个卡死的子 agent 会把整轮永久拖住。
    # 现在用 wait(pending, timeout=...) 轮询 + 整体 deadline，超时成员如实标记。
    import time as _time
    from concurrent.futures import ThreadPoolExecutor, wait as _fwait
    results = {}
    _deadline = _time.time() + 180.0
    with ThreadPoolExecutor(max_workers=min(5, len(members))) as pool:
        futures = {pool.submit(run_one, m): m for m in members}
        pending = set(futures)
        timed_out = set()
        while pending:
            _left = _deadline - _time.time()
            if _left <= 0:
                timed_out = set(pending)
                break
            done, not_done = _fwait(pending, timeout=min(5.0, _left))
            for fut in done:
                m = futures[fut]
                try:
                    _, r = fut.result(timeout=0)
                    results[m["id"]] = r
                except Exception as e:                          # noqa: BLE001
                    results[m["id"]] = f"[异常] {e}"
            pending = set(not_done)
        for fut in timed_out:
            m = futures[fut]
            results[m["id"]] = ("[超时] 该成员超过 180 秒仍未返回，"
                                "已放弃等待（其余成员结果不受影响）")
            fut.cancel()
    # ⚠️ 诚实边界：`with ThreadPoolExecutor` 退出时会 join 线程，所以真正卡死的
    # 成员仍会拖住**本次调用**的收尾；这里能保证的是"到点后如实标记超时、
    # 把已完成成员的结果交出去"，而不是假装没卡（原实现连这一点都做不到：
    # timeout 参数事实上永不触发）。要彻底不等，得换成子进程或让 run_one 支持
    # 取消信号 —— 那是另一个改动，不在本轮。

    # 2. 组装汇总输入
    parts = []
    for m in members:
        parts.append(f"### {m['id']}（{m['role']}）\n{results.get(m['id'], '(无结果)')}")
    summary_input = "\n\n".join(parts)

    print(f"  🐋 成员完成，{leader_role} 正在汇总…")
    summary_task = summary_tpl.replace("{results}", summary_input)
    _, final = run_one({"task": summary_task, "role": leader_role,
                        "id": f"team-{team}-summary"})

    return f"【专家团：{t['label']}】\n\n{final}"

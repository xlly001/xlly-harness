# -*- coding: utf-8 -*-
"""任务路由工具：把多任务按依赖 + worker 能力排成确定性批次计划。

底层是 `agents/router.py`（纯代码，不调模型）。这是 Super-agent Router 里
「确定性分配」那一半：先算清楚**先派谁、谁能并行、派给谁、为什么**，
再由调用方决定怎么真的派。
"""
from .registry import tool


@tool("route_tasks",
      "把多任务按依赖关系和 worker 能力排成执行批次（纯规则、不调模型、结果可复现）。"
      "每条任务可写 {id, goal, deps, role, budget, cwd, deadline, tools}；"
      "workers 可写 [{id, roles, tools, slots}]（不传则用本机通配 worker，2 槽位）。"
      "返回：拓扑序、每批可并行的任务与分配理由、未分配原因、错误（如依赖成环）。",
      {"tasks": {"type": "array",
                 "description": "任务列表，每项 {id, goal, deps, role, ...}",
                 "items": {"type": "object"}},
       "workers": {"type": "array",
                   "description": "worker 列表，每项 {id, roles, tools, slots}（可选）",
                   "items": {"type": "object"}}},
      ["tasks"])
def _route_tasks(tasks, workers=None):
    try:
        from ..agents import router as R
    except Exception as e:                                   # noqa: BLE001
        return "[异常] 任务路由模块不可用：%s: %s" % (type(e).__name__, e)
    try:
        specs, errors = R.normalize_tasks(tasks if isinstance(tasks, list) else [])
        if not specs:
            return ("[错误] 没有可规划的任务：%s"
                    % ("；".join(errors[:5]) or "tasks 为空"))
        try:
            w = R.normalize_workers(workers)
        except ValueError as e:
            return "[错误] worker 配置不合法：%s" % e
        res = R.plan(specs, w)
        lines = []
        if errors:
            lines.append("[!!] 输入问题 %d 条：%s"
                         % (len(errors), "；".join(errors[:5])))
        if res["errors"]:
            lines.append("[错误] " + "；".join(res["errors"]))
            return "\n".join(lines)
        n_task = len(specs)
        lines.append("[ok] 计划：%d 个任务 / %d 批 / worker %s"
                     % (n_task, len(res["batches"]),
                        ", ".join("%s×%d" % (x["id"], x["slots"]) for x in w)))
        for b in res["batches"]:
            lines.append("第 %d 批（并行 %d）：" % (b["n"], len(b["items"])))
            for it in b["items"]:
                lines.append("  - %s -> %s（%s）%s"
                             % (it["task"], it["worker"], it["why"],
                                "  [已过期]" if it.get("overdue") else ""))
        if res["unassigned"]:
            lines.append("未安排：")
            for u in res["unassigned"]:
                lines.append("  - %s：%s" % (u["task"], u["reason"]))
        if errors:
            lines.append("（拓扑基于已通过校验的任务）")
        return "\n".join(lines)
    except Exception as e:                                   # noqa: BLE001
        return "[异常] route_tasks: %s: %s" % (type(e).__name__, e)


@tool("route_execute",
      "按依赖与 worker 能力**真实派子 Agent 执行**：批内并行、批间依赖屏障，"
      "最后汇总每任务结果。任务 schema 同 route_tasks；单次最多 10 个任务。"
      "写清 goal/role，agent 会并行干活并把结果带回来。",
      {"tasks": {"type": "array",
                 "description": "任务列表，每项 {id, goal, deps, role, tools, ...}",
                 "items": {"type": "object"}},
       "workers": {"type": "array",
                   "description": "worker 列表，每项 {id, roles, tools, slots}（可选）",
                   "items": {"type": "object"}}},
      ["tasks"], timeout=1800)
def _route_execute(tasks, workers=None):
    try:
        from ..agents import router as R
    except Exception as e:                                   # noqa: BLE001
        return "[异常] 任务路由模块不可用：%s: %s" % (type(e).__name__, e)
    try:
        specs, errors = R.normalize_tasks(tasks if isinstance(tasks, list) else [])
        if not specs:
            return ("[错误] 没有可执行的任务：%s"
                    % ("；".join(errors[:5]) or "tasks 为空"))
        try:
            w = R.normalize_workers(workers)
        except ValueError as e:
            return "[错误] worker 配置不合法：%s" % e
        res = R.execute_plan(specs, w)
        if res["errors"]:
            return "[错误] " + "；".join(res["errors"])
        lines = ["[ok] 执行完成：%d 批 / %d 个任务%s"
                 % (len(res["plan"]["batches"]), len(res["results"]),
                    "，失败 %d" % len(res["failed"]) if res["failed"] else "")]
        att = res.get("attempts") or {}
        for b in res["plan"]["batches"]:
            lines.append("第 %d 批：" % b["n"])
            for it in b["items"]:
                txt = str(res["results"].get(it["task"], ""))
                head = txt.replace("\n", " ")[:220]
                mark = " [失败]" if it["task"] in res["failed"] else ""
                tries = ("（%d 次尝试）" % att[it["task"]]
                         if att.get(it["task"], 0) > 1 else "")
                lines.append("  - %s -> %s%s%s：%s"
                             % (it["task"], it["worker"], mark, tries, head))
        if res["failed"]:
            lines.append("失败任务：%s" % ", ".join(res["failed"]))
        if errors:
            lines.append("（部分输入有误：%s）" % "；".join(errors[:3]))
        return "\n".join(lines)
    except Exception as e:                                   # noqa: BLE001
        return "[异常] route_execute: %s: %s" % (type(e).__name__, e)

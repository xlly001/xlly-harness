"""成长类工具：反思、经验、技能、任务队列。"""
from .registry import tool


# ── 经验 ──────────────────────────────────────
@tool("reflect_now",
      "反思最近一条 trace，提炼成功或失败经验，存入 lessons 库。"
      "参数 trace_id 可空，默认取最近一条。",
      {"trace_id": {"type": "string"}}, [])
def _reflect(trace_id=""):
    from ..growth import reflector
    from ..trace.recorder import list_traces
    if not trace_id:
        ids = list_traces()
        if not ids:
            return "无 trace 可反思"
        trace_id = ids[-1]
    info = reflector.summarize_trace(trace_id)
    if not info:
        return f"trace {trace_id} 无可提炼内容"
    lid = reflector.add_lesson(info["kind"], info["summary"],
                                info["tags"], info["weight"])
    # [2026-10-13 修·审计发现] `add_lesson` 写盘失败时返回 None（原来是照样返回
    # 一个假 id）。这里必须跟着判：不判就会输出「已提炼 [None]」，模型据此对用户
    # 说"经验已沉淀"，而盘上什么都没变 —— 写盘失败被当成功，正是本项目最恨的形态。
    if not lid:
        return ("[!!] 经验**没有**写进库（盘上写入失败，可能是磁盘满/只读/被占用）。"
                "这条教训不会出现在后续召回里；清一下空间再试。")
    return f"已提炼 [{lid}] ({info['kind']}) {info['summary']}"


@tool("add_lesson",
      "手动添加一条经验教训。kind: success/failure/pattern/insight。",
      {"kind": {"type": "string"}, "summary": {"type": "string"}},
      ["kind", "summary"])
def _add_lesson(kind, summary):
    from ..growth import reflector
    lid = reflector.add_lesson(kind, summary)
    # [2026-10-13 修·审计发现] 同上：不许把写盘失败报成「已记录 [None]」。
    if not lid:
        return ("[!!] 经验**没有**写进库（盘上写入失败）。别把它当成已记录 ——"
                "先确认数据目录可写再重试。")
    return f"已记录 [{lid}]"


@tool("list_lessons", "列出经验库，可按 kind 过滤。",
      {"kind": {"type": "string"}, "limit": {"type": "integer"}}, [])
def _list_lessons(kind="", limit=20):
    from ..growth import reflector
    items = reflector.list_lessons(kind or None, limit)
    if not items:
        return "(无经验记录)"
    lines = []
    for l in items:
        lines.append(f"[{l['id']}] ({l['kind']}) {l['summary']}")
    return "\n".join(lines)


# ── 技能 ──────────────────────────────────────
# [2026-09-28 升级] 原先此处定义 save_skill / list_skills，与 tools/skills_tools.py
# 的 skill_save / skill_list 功能重复，且走的是另一套存储（skills.json）。
# 现统一到 skills_tools.py + skills.store（SKILL.md）单一实现，此处理删除，
# 仅保留 skills_tools 未提供的 find_skill。
@tool("find_skill", "根据当前任务描述查找匹配的技能。",
      {"query": {"type": "string"}}, ["query"])
def _find_skill(query):
    from ..growth import skills
    items = skills.find_skills(query)
    if not items:
        return "(无匹配技能)"
    lines = []
    for s in items:
        lines.append(f"[{s['id']}] {s['name']}")
        lines.append(f"  适用：{s['when_to_use']}")
        for i, step in enumerate(s["steps"], 1):
            lines.append(f"    {i}. {step}")
    return "\n".join(lines)


@tool("list_skills", "列出所有已保存的技能（兼容别名，等同 skill_list）。",
      {}, [])
def _list_skills():
    # [2026-09-28 升级] 转发到统一的 skills.store，与 skill_list 同源。
    from ..skills.store import list_skills
    items = list_skills()
    if not items:
        return "(无技能)"
    return "\n".join(f"- {s['name']} [{s.get('status','?')}]"
                     f"（用过 {s.get('uses',0)} 次）"
                     for s in items)


# ── 任务队列 ──────────────────────────────────
@tool("queue_task",
      "把一个任务加入后台队列，xlly 会在空闲时自己处理它。"
      "priority 越大越优先，默认 0。",
      {"task": {"type": "string"}, "priority": {"type": "integer"}},
      ["task"])
def _queue_task(task, priority=0):
    from ..growth import queue
    tid = queue.add(task, priority)
    return f"已入队 [{tid}] {task[:60]}"


@tool("list_queue", "列出任务队列。可按状态过滤：pending/running/done。",
      {"status": {"type": "string"}}, [])
def _list_queue(status=""):
    from ..growth import queue
    items = queue.list_tasks(status or None)
    if not items:
        return "(队列为空)"
    lines = []
    for t in items:
        lines.append(f"[{t['id']}] ({t['status']}) {t['task'][:60]}")
        if t.get("result"):
            lines.append(f"   → {t['result'][:120]}")
    return "\n".join(lines)


@tool("clear_queue", "清空已完成的队列任务。", {}, [])
def _clear_queue():
    from ..growth import queue
    queue.clear_done()
    return "已清空完成的任务"


# ── 自动学习 ──────────────────────────────────
@tool("auto_learn_now",
      "自动学习：扫描历史 trace 与 lessons，把反复出现的问题模式提炼成技能，"
      "写入 skills 模块。dry_run=True 只预览不写入。幂等，已学过的不会重复。",
      {"dry_run": {"type": "boolean"}}, [])
def _auto_learn_now(dry_run=False):
    from ..growth import auto_learn
    r = auto_learn.auto_update(dry_run=bool(dry_run))
    lines = [f"扫描 trace {r['trace_scanned']} 条"]
    if r["created"]:
        lines.append("新增技能：" + ", ".join(r["created"]))
    else:
        lines.append("新增技能：无")
    if r["skipped"]:
        lines.append(f"跳过 {len(r['skipped'])} 项（重复/样本不足）")
    if r.get("dry_run"):
        lines.append("（预演模式，未写入）")
    return "\n".join(lines)


@tool("auto_learn_stats", "查看自动学习的统计：累计提炼次数、来源分布、最近技能。",
      {}, [])
def _auto_learn_stats():
    from ..growth import auto_learn
    s = auto_learn.stats()
    lines = [f"累计提炼技能：{s['total_learned']} 个"]
    for k, v in s.get("by_source", {}).items():
        lines.append(f"  来源 {k}：{v} 个")
    for e in s.get("recent", [])[-5:]:
        lines.append(f"  · {e.get('skill')}（{e.get('created','')[:19]}）")
    return "\n".join(lines) if lines else "尚无学习记录"

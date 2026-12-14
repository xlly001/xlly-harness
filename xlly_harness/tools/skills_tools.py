"""Skills 工具：列出、查看、保存、升级、统计、删除、执行技能。

[2026-09-28 升级] 配合 skills/store.py 的版本化升级：
- skill_save 增加 force 幂等保护
- 新增 skill_upgrade：升级技能内容并保留历史统计
- 新增 skill_stats：使用次数/成败/状态分布
- 新增 skill_status：标记 draft/stable/deprecated
- skill_run 自动记录使用与成败
"""
from .registry import tool


@tool("skill_list",
      "列出所有已保存的技能（Skills）。技能是可复用的工作流模板。"
      "显示状态（draft/stable/deprecated）与使用次数。",
      {"status": {"type": "string",
                  "description": "可选，只看某状态：draft/stable/deprecated"}},
      [])
def _list_skills(status=""):
    from ..skills.store import list_skills
    items = list_skills()
    if status:
        items = [s for s in items if s.get("status") == status]
    if not items:
        return "(无技能。用 skill_save 创建，或 auto_learn_now 自动提炼)"
    lines = []
    for s in items:
        tags = (" [" + ", ".join(s["tags"]) + "]") if s["tags"] else ""
        mark = {"draft": "[草稿]", "stable": "[正式]",
                "deprecated": "[弃用]"}.get(s.get("status"), "")
        use = f" 用过{s['uses']}次" if s.get("uses") else ""
        lines.append(f"- {s['name']} {mark}{use}: {s['description']}{tags}")
    return "\n".join(lines)


@tool("skill_view",
      "查看某个技能的完整内容（含版本、状态、使用统计）。",
      {"name": {"type": "string"}}, ["name"])
def _view_skill(name):
    from ..skills.store import load_skill
    s = load_skill(name)
    if not s:
        return f"[错误] 技能不存在：{name}"
    m = s["meta"]
    head = (f"# {m.get('name', name)}  v{m.get('version', '1.0')} "
            f"[{m.get('status', '?')}]  用过{m.get('uses', 0)}次 "
            f"失败{m.get('fails', 0)}次\n{m.get('description', '')}\n"
            f"更新于 {m.get('updated', '')}\n")
    return f"{head}\n{s['body']}"


@tool("skill_save",
      "保存一个技能。name 用英文下划线（如 daily_report），"
      "description 一句话说明用途，body 是 Markdown 正文，"
      "写清楚步骤、要调的工具、输出格式。"
      "同名已存在时默认不覆盖（保护已有技能），要覆盖传 force=true。",
      {"name": {"type": "string"},
       "description": {"type": "string"},
       "body": {"type": "string"},
       "tags": {"type": "array", "items": {"type": "string"}},
       "force": {"type": "boolean", "description": "同名时是否覆盖，默认否"},
       "status": {"type": "string",
                  "description": "draft/stable，默认 draft"}},
      ["name", "description", "body"])
def _save_skill(name, description, body, tags=None, force=False, status=""):
    from ..skills.store import save_skill
    p, created = save_skill(name, description, body, tags or [],
                             status=status or None, force=bool(force))
    if not created:
        # [2026-10-14 修·审计发现] save_skill 的 `(p, False)` 有两种语义：同名未覆盖 /
        # 写盘真失败。原实现一律回"技能已存在"，写盘失败时会让用户以为已保存。
        # 用「盘上到底有没有这个技能」来区分这两种情况。
        from ..skills.store import load_skill
        if load_skill(name):
            return (f"[跳过] 技能已存在：{name}（未覆盖）。"
                    f"要更新用 skill_upgrade，要强制覆盖传 force=true")
        return (f"[错误] 技能**没有**写盘成功：{name}（磁盘上不存在它）。"
                f"请检查磁盘空间/权限后重试，别当已保存")
    return f"[ok] 技能已保存：{name}"


@tool("skill_upgrade",
      "升级已有技能的内容，保留创建时间与使用统计，版本号自动 +0.1，"
      "旧版本留档到 history.jsonl。用于把自动学习的草稿完善成正式技能，"
      "或补充新学到的步骤。只传需要改的字段即可。",
      {"name": {"type": "string"},
       "body": {"type": "string", "description": "新的正文（不传则不改）"},
       "description": {"type": "string", "description": "新的描述（不传则不改）"},
       "tags": {"type": "array", "items": {"type": "string"}},
       "status": {"type": "string",
                  "description": "顺带改状态：draft/stable/deprecated"}},
      ["name"])
def _upgrade_skill(name, body=None, description=None, tags=None, status=None):
    from ..skills.store import update_skill
    ok, msg = update_skill(name, body=body, description=description,
                           tags=tags, status=status or None, source="upgrade")
    return ("[ok] " if ok else "[错误] ") + msg


@tool("skill_status",
      "设置技能状态：draft（草稿）/ stable（正式可用）/ deprecated（弃用）。",
      {"name": {"type": "string"}, "status": {"type": "string"}},
      ["name", "status"])
def _skill_status(name, status):
    from ..skills.store import set_status
    ok, msg = set_status(name, status)
    return ("[ok] " if ok else "[错误] ") + msg


@tool("skill_stats",
      "技能库统计：总数、状态分布、使用排行、从未使用过的技能。"
      "用来发现死技能、评估哪些技能真在被用。",
      {}, [])
def _skill_stats():
    from ..skills.store import stats
    s = stats()
    lines = [f"技能总数：{s['total']}"]
    for k, v in s.get("by_status", {}).items():
        lines.append(f"  {k}: {v}")
    if s.get("top_used"):
        lines.append("使用排行：")
        for t in s["top_used"]:
            lines.append(f"  {t['name']}：{t['uses']} 次"
                         f"（失败 {t['fails']}）")
    if s.get("never_used"):
        lines.append("从未使用：" + ", ".join(s["never_used"][:10]))
    return "\n".join(lines)


@tool("skill_delete",
      "删除一个技能。",
      {"name": {"type": "string"}}, ["name"])
def _delete_skill(name):
    from ..skills.store import delete_skill
    ok = delete_skill(name)
    return f"[ok] 已删除 {name}" if ok else f"[错误] 不存在：{name}"


@tool("skill_run",
      "执行一个技能。会用子 agent 按技能指令完成，"
      "把用户的输入作为参数传入。执行结果会计入技能使用统计。",
      {"name": {"type": "string"},
       "input": {"type": "string", "description": "传给技能的输入，可空"}},
      ["name"])
def _run_skill(name, input=""):
    from ..skills.runner import build_skill_prompt
    from ..skills.store import bump_use
    from ..agents.orchestrator import run_one
    prompt, err = build_skill_prompt(name, input)
    if err:
        return f"[错误] {err}"
    try:
        _, result = run_one({"task": prompt, "role": "general",
                             "id": f"skill-{name}"})
    except Exception as e:
        bump_use(name, ok=False)
        return f"[错误] 技能执行异常：{e}"
    # 简单成败判定：结果以 [错误] / [API 错误] 开头算失败
    ok = not str(result).lstrip().startswith(("[错误]", "[API 错误]"))
    bump_use(name, ok=ok)
    return result

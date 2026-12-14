"""技能库适配层：[2026-09-28 升级] 统一到 skills.store（SKILL.md）单一存储。

背景：项目原本存在两套技能存储——
  - skills/store.py  -> ~/.xlly_harness/skills/<name>/SKILL.md（Markdown，带版本/状态）
  - growth/skills.py -> ~/.xlly_harness/skills.json（JSON，无版本）
两套并存导致「Web 界面查到的技能」与「agent 用的技能」不是同一批数据
（skills.json 甚至从未生成，界面拿到的永远是空列表）。

现统一为 SKILL.md 一套。本模块保留原有函数签名与返回结构，
内部转发到 skills.store，使所有历史调用点无需改动即可切到统一存储。

返回结构兼容字段：id / name / when_to_use / steps / tags / uses / created
其中 id 用技能名代替（技能名本身即唯一键）。
"""
from ..skills import store as _st


def _steps_from_body(body):
    """从 Markdown 正文里粗略提取步骤（有序/无序列表项）。"""
    steps = []
    for line in (body or "").splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith(("- ", "* ")) or (
                len(s) > 2 and s[0].isdigit() and s[1] in ".)"):
            steps.append(s[2:].strip() if s.startswith(("- ", "* "))
                         else s.split(".", 1)[-1].strip())
    return steps[:30]


def _to_legacy(s):
    """把 skills.store 的技能转成旧的 dict 结构（向后兼容）。"""
    return {
        "id": s["name"],
        "name": s["name"],
        "when_to_use": s.get("description", ""),
        "steps": _steps_from_body(s.get("body", "")),
        "tags": s.get("tags", []),
        "uses": s.get("uses", 0),
        "created": s.get("created", ""),
        # 新增字段，旧调用点可忽略
        "version": s.get("version", "1.0"),
        "status": s.get("status", "stable"),
        "updated": s.get("updated", ""),
        "body": s.get("body", ""),
    }


def add_skill(name, when_to_use, steps, tags=None):
    """新增技能。steps 是字符串列表，转成 Markdown 正文。

    返回技能 id（即技能名）。同名已存在时不覆盖，返回原 id。
    """
    body_lines = ["# " + str(name), "", "## 什么时候用", str(when_to_use or ""), ""]
    if steps:
        body_lines.append("## 步骤")
        for i, st in enumerate(steps, 1):
            body_lines.append(f"{i}. {st}")
    body = "\n".join(body_lines)
    _p, _created = _st.save_skill(str(name), str(when_to_use or ""), body,
                                  tags or [], status="draft",
                                  source="growth.add_skill")
    return str(name)


def list_skills():
    """列出全部技能（旧结构）。"""
    return [_to_legacy(s) for s in _st.list_skills()]


def find_skills(query, limit=3):
    """粗匹配：按关键词命中 name / when_to_use / tags。"""
    q = (query or "").strip().lower()
    if not q:
        return []
    out = []
    for s in _st.list_skills():
        hay = " ".join([
            s.get("name", ""), s.get("description", ""),
            " ".join(s.get("tags", [])),
        ]).lower()
        score = sum(1 for w in q.split() if w and w in hay)
        if score:
            out.append((score, _to_legacy(s)))
    out.sort(key=lambda x: (-x[0], -x[1].get("uses", 0)))
    return [x[1] for x in out[:limit]]


def use_skill(sid):
    """记录一次使用。sid 为技能名。"""
    return _st.bump_use(str(sid), ok=True)


def remove_skill(sid):
    """删除技能。"""
    return _st.delete_skill(str(sid))

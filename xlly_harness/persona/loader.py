"""把当前人格拼进 system prompt。"""


def build_persona_prompt():
    from .store import get_current, get_persona
    name = get_current()
    p = get_persona(name)
    if not p:
        return ""
    body = p.get("body", "").strip()
    if not body:
        return ""
    return (
        f"\n【当前人格：{p.get('label', name)}】\n"
        f"{body}\n"
        "以上是说话风格要求，和事实正确性冲突时，事实优先。\n"
    )

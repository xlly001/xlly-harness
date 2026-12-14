"""人格工具。"""
from .registry import tool


@tool("persona_list", "列出所有可用人格。", {}, [])
def _list():
    from ..persona.store import list_personas, get_current
    cur = get_current()
    out = [f"可用人格（当前：{cur}）："]
    for p in list_personas():
        mark = "*" if p["name"] == cur else " "
        out.append(f"  [{mark}] {p['name']:<12} {p['label']:<8} {p['desc']}")
    return "\n".join(out)


@tool("persona_switch",
      "切换人格。name 从 persona_list 里取。切换后下一轮生效。",
      {"name": {"type": "string"}}, ["name"])
def _switch(name):
    from ..persona.store import set_current, get_persona
    p = get_persona(name)
    if not p:
        return f"[错误] 不存在：{name}"
    set_current(name)
    return f"[ok] 人格已切换到 {p['label']}（{name}）"


@tool("persona_create",
      "创建新人格。name 用英文，label 中文显示名，"
      "body 是说话风格说明。",
      {"name": {"type": "string"},
       "label": {"type": "string"},
       "desc": {"type": "string"},
       "body": {"type": "string"}},
      ["name", "label", "body"])
def _create(name, label, desc="", body=""):
    from ..persona.store import save_persona
    save_persona(name, label, desc, body)
    return f"[ok] 人格已保存：{name}"


@tool("persona_delete", "删除人格。",
      {"name": {"type": "string"}}, ["name"])
def _delete(name):
    from ..persona.store import delete_persona
    ok = delete_persona(name)
    return f"[ok] 已删除 {name}" if ok else "[错误] 不存在"

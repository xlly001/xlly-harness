"""执行 skill：把 skill 内容当一份"专家指令"喂给子 agent 跑。"""
import re
from .store import load_skill


def build_skill_prompt(name, user_input="", extra_vars=None):
    """把 skill 转成给 agent 的完整 prompt。"""
    s = load_skill(name)
    if not s:
        return None, f"技能不存在：{name}"

    meta = s["meta"]
    body = s["body"]

    # 简单变量替换：{input} / {var}
    body = body.replace("{input}", user_input or "")
    for k, v in (extra_vars or {}).items():
        body = body.replace("{" + k + "}", str(v))

    prompt = f"""【技能：{meta.get('name', name)}】
{meta.get('description', '')}

--- 技能指令 ---
{body}
--- 指令结束 ---

用户输入：{user_input or '(无)'}

请严格按技能指令执行，用工具完成任务，最后给出简洁结论。"""
    return prompt, None


def list_skill_names():
    from .store import list_skills
    return [s["name"] for s in list_skills()]

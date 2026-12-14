import json
import re

SYSTEM = """你是工作流编译器。把用户描述编译成 JSON 工作流。

格式：
{
  "name": "简短名",
  "trigger": {"on": "<事件>", "when": {...}},   // 可选
  "steps": [
    {"id": "step1", "action": "<动作>", "params": {...},
     "depends_on": [], "output_key": "step1"}
  ]
}

动作类型：
- tool     params: {name, args}       调用工具（run_shell/read_file/battery_status/...）
- agent    params: {prompt, role}     派子 Agent
- notify   params: {title, content}   发通知（内容里可用 {step_id} 引用前面结果）
- shell    params: {command}          执行 shell
- wait     params: {seconds}          等待
- branch   params: {condition, if_contains, then, else}
- tts      params: {text}
- vibrate  params: {ms}

触发器 on 可用：
  battery.low / battery.change / sms.received /
  location.moved / file.changed / manual（手动运行）

步骤之间用 depends_on 声明依赖。无依赖的步骤会自动并行。
用 {step_id} 在 params 里引用前面步骤的输出。
只输出 JSON，不要解释。"""


def compile_nlp(text):
    from ..llm.client import simple_chat
    msgs = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": text},
    ]
    raw = (simple_chat(msgs) or "").strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    try:
        wf = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"模型没返回有效 JSON：{e}\n原文：{raw[:300]}")
    if "steps" not in wf or not isinstance(wf["steps"], list):
        raise ValueError("缺少 steps")
    if not wf.get("name"):
        wf["name"] = text[:30]
    ids = [s.get("id") for s in wf["steps"]]
    if len(ids) != len(set(ids)):
        raise ValueError("step id 重复")
    for s in wf["steps"]:
        for dep in s.get("depends_on", []):
            if dep not in ids:
                raise ValueError(f"步骤 {s['id']} 依赖不存在：{dep}")
        if not s.get("output_key"):
            s["output_key"] = s["id"]
    return wf

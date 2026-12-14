import json
import re

SYSTEM = """你是规则编译器。把用户的中文描述编译成 JSON 规则。

输出格式：
{
  "on": "<事件类型>",
  "when": { "<字段>": {"lt|le|gt|ge|eq|ne|contains|regex": 值} },
  "action": "<动作>",
  "params": { ... }
}

可用事件类型：
- battery.low            电量低于阈值时（data: percent, status）
- battery.change         电量变化跨区（data: percent, zone）
- battery.recovered      从低电恢复
- sms.received           收到短信（data: number, body）
- location.moved         位置大幅变化（data: distance_m）
- location.first         首次定位
- file.changed           文件变化（data: path）

可用动作：
- notify     params: {title, content}  （内容里可写 {字段} 引用事件 data）
- vibrate    params: {ms}
- tts        params: {text}
- shell      params: {command}
- agent      params: {prompt, role, notify_result}

只输出 JSON，不要解释，不要 markdown 代码块。"""

FEW_SHOT = [
    ("电池低于10%就通知我",
     {"on": "battery.low", "when": {"percent": {"lt": 10}},
      "action": "notify",
      "params": {"title": "电量低", "content": "只剩 {percent}%，快充电"}}),
    ("收到带会议字样的短信就震动",
     {"on": "sms.received", "when": {"body": {"contains": "会议"}},
      "action": "vibrate", "params": {"ms": 800}}),
]


def compile_nlp(text):
    from ..llm.client import simple_chat
    msgs = [{"role": "system", "content": SYSTEM}]
    for u, a in FEW_SHOT:
        msgs.append({"role": "user", "content": u})
        msgs.append({"role": "assistant",
                     "content": json.dumps(a, ensure_ascii=False)})
    msgs.append({"role": "user", "content": text})
    raw = (simple_chat(msgs) or "").strip()
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)
    try:
        rule = json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"模型没返回有效 JSON：{e}\n原文：{raw[:300]}")
    if "on" not in rule or "action" not in rule:
        raise ValueError(f"缺少 on 或 action：{rule}")
    from .actions import ACTIONS
    if rule["action"] not in ACTIONS:
        raise ValueError(f"未知动作：{rule['action']}")
    return rule

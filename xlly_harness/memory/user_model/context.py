"""会话上下文：任务类型 + 用户情绪。"""
import re
from . import store

MOOD_SIGNALS = {
    "frustrated": [r"(又错|还是不行|怎么还|烦|靠|妈的|气死)", r"\b(ugh|damn|wtf)\b"],
    "urgent": [r"(快|赶紧|急|马上|立刻)", r"\b(asap|hurry|quick)\b"],
    "happy": [r"(太好了|谢谢|赞|牛|爽|nice|great|awesome)"],
    "confused": [r"(不懂|没明白|什么意思|为啥)", r"\b(confused|don'?t\s+get)\b"],
    "testing": [r"(测试|试试|看看能不能|验证)", r"\b(test|try|check\s+if)\b"],
    "learning": [r"(教我|怎么学|想学|原理)", r"\b(teach|learn|how\s+does)\b"],
}
TASK_PATTERNS = [
    (r"(重构|refactor)", "refactor"),
    (r"(修|debug|报错|error|fix)", "debug"),
    (r"(写|实现|add|implement|create)", "implement"),
    (r"(解释|为什么|原理|how|why|explain)", "explain"),
    (r"(分析|review|检查|audit)", "analysis"),
    (r"(优化|性能|optimize)", "optimize"),
    (r"(清理|删|clean|remove)", "cleanup"),
]

def detect_mood(text):
    if not text:
        return ""
    for m, pats in MOOD_SIGNALS.items():
        if any(re.search(p, text, re.I) for p in pats):
            return m
    return ""

def detect_task(text):
    if not text:
        return ""
    t = text.lower()
    for pat, name in TASK_PATTERNS:
        if re.search(pat, t):
            return name
    return ""

def snapshot(session, text, tools=None):
    mood = detect_mood(text)
    task = detect_task(text)
    store.context_save(session, task, mood, stack=None, tools=tools or [])
    return {"task": task, "mood": mood}

def recent(session, limit=3):
    out = []
    for task, mood, stack, tools, ts in store.context_recent(session, limit=limit):
        out.append({"task": task, "mood": mood, "tools": tools, "ts": ts})
    return out

def current_focus(session):
    from collections import Counter
    rows = recent(session, limit=3)
    if not rows:
        return ""
    c = Counter(r["task"] for r in rows if r["task"])
    return c.most_common(1)[0][0] if c else ""

def mood_trend(session):
    for r in recent(session, limit=5):
        if r.get("mood"):
            return r["mood"]
    return ""

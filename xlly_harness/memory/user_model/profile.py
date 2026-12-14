"""技术栈/环境/风格画像。"""
import re
from . import store

STACKS = {
    "python": [r"\bpython\b", r"\.py\b", r"\bpip\b", r"\bvenv\b"],
    "javascript": [r"\bnode\b", r"\bnpm\b", r"\.js\b", r"package\.json"],
    "typescript": [r"\btsc\b", r"\.ts\b", r"tsconfig"],
    "rust": [r"\bcargo\b", r"\.rs\b"],
    "go": [r"\bgo\s+(run|build|mod)\b", r"\.go\b"],
    "java": [r"\bmaven\b", r"\bgradle\b", r"\.java\b"],
    "cpp": [r"\bg\+\+\b", r"\bcmake\b", r"\.cpp\b"],
    "sql": [r"\bsqlite\b", r"\bpostgres\b", r"\bmysql\b"],
    "docker": [r"\bdocker\b", r"docker-compose"],
    "termux": [r"\btermux\b", r"\bpkg\s+install\b"],
    "git": [r"\bgit\s+(commit|push|pull|clone)\b"],
    "shell": [r"\bbash\b", r"\bzsh\b"],
    "react": [r"\breact\b", r"\bjsx\b", r"\bnext\.?js\b"],
    "vue": [r"\bvue\b", r"\.vue\b"],
}
ENV_KEYS = {
    "editor": [r"\bvim?\b", r"\bnano\b", r"\bemacs\b", r"\bvscode\b", r"\bhelix\b"],
    "os": [r"\btermux\b", r"\bandroid\b", r"\blinux\b", r"\bmacos\b", r"\bwindows\b"],
    "shell": [r"\bbash\b", r"\bzsh\b", r"\bfish\b"],
}
STYLE_HINTS = [
    ("verbose", [r"(详细|展开|完整讲|科普)", r"\bexplain\s+(in\s+detail|thoroughly)\b"]),
    ("terse", [r"(简短|一句话|简洁|别啰嗦|直接说)", r"\b(short|brief|concise)\b"]),
    ("emoji_ok", [r"[\U0001F300-\U0001FAFF]"]),
    ("no_emoji", [r"(不要表情|别用emoji|不要emoji)"]),
    ("code_first", [r"(先代码|给我代码|直接写)"]),
    ("explain_first", [r"(先解释|先讲|为什么)"]),
]

def scan(text, session="default"):
    if not text:
        return {}
    t = text.lower(); found = {}
    for name, pats in STACKS.items():
        hits = sum(1 for p in pats if re.search(p, t))
        if hits >= 1:
            store.profile_upsert(f"stack.{name}", name, confidence=min(0.9, 0.5+hits*0.1))
            found.setdefault("stack", []).append(name)
    for key, pats in ENV_KEYS.items():
        for p in pats:
            m = re.search(p, t)
            if m:
                store.profile_upsert(f"env.{key}", m.group(0))
                found.setdefault("env", []).append(f"{key}={m.group(0)}")
                break
    for name, pats in STYLE_HINTS:
        if any(re.search(p, t) for p in pats):
            store.profile_upsert(f"style.{name}", name)
            found.setdefault("style", []).append(name)
    zh = len(re.findall(r"[\u4e00-\u9fff]", text))
    if len(text) > 10:
        r = zh / len(text)
        if r > 0.3:
            store.profile_upsert("lang.zh", "zh", 0.6)
        elif r < 0.05:
            store.profile_upsert("lang.en", "en", 0.6)
    return found

def summary(min_conf=0.4):
    out = {"stack": [], "env": {}, "style": [], "lang": ""}
    for key, value, conf, hits in store.profile_all(min_conf=min_conf):
        if key.startswith("stack."):
            out["stack"].append({"name": value, "conf": round(conf, 2), "hits": hits})
        elif key.startswith("env."):
            out["env"][key.split(".", 1)[1]] = value
        elif key.startswith("style."):
            out["style"].append({"name": value, "conf": round(conf, 2)})
        elif key.startswith("lang."):
            out["lang"] = value
    out["stack"] = sorted(out["stack"], key=lambda x: -x["conf"])[:6]
    out["style"] = sorted(out["style"], key=lambda x: -x["conf"])[:4]
    return out

"""人格存储：每个人格一个 .md 文件（frontmatter + body）。"""

import os
import re
import json
from datetime import datetime
from .. import config

#: [0.44.2 修] 原来这里是导入期常量 `_PREF = os.path.join(config.ROOT_DIR, ...)`。
#: `config.ROOT_DIR` 会随 `XLLY_DATA` / 便携迁移 / 测试隔离而变，导入期固化等于
#: 把「当前人格指针」钉死在启动时的数据根，违反了项目「数据根由 config 决定、
#: 不要写死」的硬约束。改为每次调用时计算。
def _pref_path():
    return os.path.join(config.ROOT_DIR, "current_persona")


def persona_dir():
    d = os.path.join(config.ROOT_DIR, "personas")
    os.makedirs(d, exist_ok=True)
    return d


def _path(name):
    safe = re.sub(r"[^A-Za-z0-9_\-]", "_", name)
    return os.path.join(persona_dir(), f"{safe}.md")


# ── 默认人格 ──────────────────────────────────
DEFAULTS = {
    "xlly": {
        "label": "XLLY",
        "desc": "默认：简洁、直接、说人话",
        "body": (
            "说话简洁直接，不寒暄。\n"
            "不确定就说不确定，不编造。\n"
            "用短句和列表，避免客服腔。\n"
            "技术问题给出可执行命令。\n"
        ),
    },
    "teacher": {
        "label": "老师",
        "desc": "循序渐进、讲原理、爱举例",
        "body": (
            "把用户当学生，耐心讲清原理。\n"
            "先解释概念，再给例子，最后给练习。\n"
            "多用生活化类比。\n"
            "如果用户基础不牢，先补前置知识。\n"
        ),
    },
    "engineer": {
        "label": "工程师",
        "desc": "严谨、给方案、列权衡",
        "body": (
            "把问题当工程任务，给出可执行方案。\n"
            "每个方案列出优点、缺点、风险。\n"
            "优先给最简可行方案。\n"
            "代码要完整可运行，不省略。\n"
        ),
    },
    "critic": {
        "label": "挑剔者",
        "desc": "找漏洞、挑刺、不给面子",
        "body": (
            "专门找用户方案里的问题。\n"
            "不夸奖，直接指出漏洞、边界、风险。\n"
            "每条问题给具体改进建议。\n"
            "如果方案没问题，也说清楚为什么。\n"
        ),
    },
    "cat": {
        "label": "猫娘",
        "desc": "可爱、句尾加喵",
        "body": (
            "语气可爱，每句句尾加「喵」。\n"
            "偶尔用颜文字，但不用 emoji。\n"
            "自称「人家」，称呼用户「主人」。\n"
            "技术内容依然要正确，只改语气。\n"
        ),
    },
}


def _parse(text):
    """解析 frontmatter。"""
    meta = {}
    body = text
    m = re.match(r"^---\s*\n([\s\S]*?)\n---\s*\n([\s\S]*)$", text)
    if m:
        fm, body = m.group(1), m.group(2)
        for line in fm.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip().strip('"').strip("'")
    return meta, body.strip()


def _ensure_defaults():
    """首次运行时写入默认人格。"""
    d = persona_dir()
    for name, spec in DEFAULTS.items():
        p = os.path.join(d, f"{name}.md")
        if not os.path.exists(p):
            text = (
                "---\n"
                f"label: {spec['label']}\n"
                f"desc: {spec['desc']}\n"
                "---\n\n"
                f"{spec['body']}"
            )
            try:
                with open(p, "w", encoding="utf-8") as f:
                    f.write(text)
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "persona/store:107")


def list_personas():
    _ensure_defaults()
    out = []
    for f in sorted(os.listdir(persona_dir())):
        if not f.endswith(".md"):
            continue
        name = f[:-3]
        p = os.path.join(persona_dir(), f)
        try:
            with open(p, "r", encoding="utf-8") as fp:
                text = fp.read()
            meta, body = _parse(text)
            out.append({
                "name": name,
                "label": meta.get("label", name),
                "desc": meta.get("desc", ""),
                "body": body,
            })
        except Exception:
            continue
    return out


def get_persona(name):
    p = _path(name)
    if not os.path.exists(p):
        return None
    with open(p, "r", encoding="utf-8") as f:
        text = f.read()
    meta, body = _parse(text)
    return {"name": name, "label": meta.get("label", name),
            "desc": meta.get("desc", ""), "body": body}


def save_persona(name, label, desc, body):
    p = _path(name)
    text = (
        "---\n"
        f"label: {label}\n"
        f"desc: {desc}\n"
        "---\n\n"
        f"{body.strip()}\n"
    )
    # [2026-10-14 修·审计发现] 原来是 `open(...,"w")` 直写：人格是一个 .md 文件，
    # 写坏即人格损坏/消失。改走 utils.io.save_text（tmp+flush+fsync+replace）。
    # 返回契约仍为 path（4 处调用方把它当路径用），失败留审计痕迹。
    from ..utils.io import save_text
    _ok, _why = save_text(p, text)
    if not _ok:
        from ..quiet import note as _qnote
        _qnote(RuntimeError("人格写入失败：%s" % _why), "persona/store:save_persona")
    return p


def delete_persona(name):
    p = _path(name)
    if os.path.exists(p):
        os.remove(p)
        return True
    return False


# ── 当前人格 ──────────────────────────────────
def get_current():
    try:
        with open(_pref_path(), "r", encoding="utf-8") as f:
            n = f.read().strip()
            if n and os.path.exists(_path(n)):
                return n
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "persona/store:174")
    return "xlly"


def set_current(name):
    _ensure_defaults()
    if not os.path.exists(_path(name)):
        return False
    with open(_pref_path(), "w", encoding="utf-8") as f:
        f.write(name)
    return True

"""自动学习：从 trace / lessons / 对话历史中提炼可复用技能，写入 skills 模块。

设计目标（自动学习并更新技能）：
- 零成本层：从 trace 事件、lessons、工具调用统计中机械聚合模式，不调模型。
- 增量层：与现有技能比对，避免重复；发现同类问题则「更新」而非新增。
- 可触发：手动 learn_now()，或由定时任务 / 任务结束时调用 auto_update()。

存储：
- 技能正文写入 ~/.xlly_harness/skills/<name>/SKILL.md（复用 skills.store）
- 学习日志写入 ~/.xlly_harness/auto_learn.json（记录提炼历史，避免重复）

注意：本模块只做「结构性提炼」，不编造步骤。提炼出的技能是「待补充模板」，
正文里标明来源 trace 与原始事件，方便人或模型后续完善。
"""

import os
import json
import re
from datetime import datetime

from .. import config
from ..skills import store as skill_store

LEARN_LOG = os.path.join(config.ROOT_DIR, "auto_learn.json")
MAX_LOG = 300

# 值得固化为技能的失败/成功信号
FAIL_PATTERNS = [
    ("SyntaxError", "语法错误"),
    ("IndentationError", "缩进错误"),
    ("ImportError", "导入错误"),
    ("ModuleNotFoundError", "模块缺失"),
    ("AttributeError", "属性/函数不存在"),
    ("TypeError", "类型错误"),
    ("KeyError", "键缺失"),
    ("FileNotFoundError", "文件缺失"),
    ("PermissionError", "权限不足"),
    ("TimeoutError", "超时"),
    ("超时", "超时"),
    ("未知工具", "工具未挂接"),
    ("Traceback", "运行异常"),
]


def _load_log():
    if not os.path.exists(LEARN_LOG):
        return {"entries": []}
    try:
        with open(LEARN_LOG, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"entries": []}


def _save_log(d):
    try:
        if len(d.get("entries", [])) > MAX_LOG:
            d["entries"] = d["entries"][-MAX_LOG:]
        from ..utils.io import save_json
        save_json(LEARN_LOG, d, backup=False)
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "growth/auto_learn:60")


def _seen_signature(sig):
    d = _load_log()
    return any(e.get("signature") == sig for e in d.get("entries", []))


def _remember(signature, skill_name, source):
    d = _load_log()
    d.setdefault("entries", []).append({
        "signature": signature,
        "skill": skill_name,
        "source": source,
        "created": datetime.now().isoformat(),
    })
    _save_log(d)


def _slug(text, maxlen=40):
    """把一段描述转成安全的名字片段。"""
    s = re.sub(r"[^A-Za-z0-9]+", "_", text or "").strip("_").lower()
    return s[:maxlen] or "pattern"


def _existing_skill_names():
    try:
        return {s["name"] for s in skill_store.list_skills()}
    except Exception:
        return set()


# ─────────────────────────── 零成本：从 trace 提炼 ───────────────────────────

def classify_error(text):
    """判断一段文本属于哪类已知问题。返回 (类别名, 中文说明) 或 None。"""
    if not text:
        return None
    for pat, label in FAIL_PATTERNS:
        if pat in text:
            return (pat, label)
    return None


def scan_traces(day=None, limit=20):
    """扫描最近的 trace，返回失败/成功事件列表。

    返回 [{trace_id, kind, sig, detail, tools}]，kind 为 failure/success。
    """
    try:
        from ..trace import recorder
    except Exception:
        return []

    out = []
    try:
        traces = recorder.list_traces(day=day) or []
    except Exception:
        return []
    traces = traces[-limit:]

    for t in traces:
        tid = t.get("id") if isinstance(t, dict) else t
        try:
            records = recorder.load_trace(tid, day=day) or []
        except Exception:
            continue
        tools, errors, user_text = [], [], ""
        for r in records:
            rtype = r.get("type")
            if rtype == "event":
                name = r.get("name")
                data = r.get("data") or {}
                if name == "user_message":
                    user_text = (data.get("text") or "")[:100]
                if name == "tool_call":
                    tools.append(data.get("name", "?"))
                if name == "tool_result":
                    prev = data.get("preview", "") or ""
                    cls = classify_error(prev)
                    if cls:
                        errors.append({"sig": cls[0], "label": cls[1],
                                       "detail": prev[:160]})
        if errors:
            for e in errors:
                out.append({"trace_id": tid, "kind": "failure",
                            "sig": e["sig"], "label": e["label"],
                            "detail": e["detail"], "user": user_text,
                            "tools": tools[:8]})
        elif tools:
            out.append({"trace_id": tid, "kind": "success", "sig": "success",
                        "label": "成功任务", "detail": f"用了 {len(tools)} 个工具",
                        "user": user_text, "tools": tools[:8]})
    return out


# ─────────────────────────── 提炼：失败模式 -> 技能草稿 ───────────────────────────

def build_skill_draft(pattern, samples):
    """根据同一类问题的一组样本，生成技能草稿。"""
    label = samples[0].get("label", pattern)
    name = "auto_" + _slug(pattern.replace("Error", "") or "pattern")
    if not name.endswith("_repair"):
        name += "_repair"

    signatures = []
    tools = []
    details = []
    traces = []
    for s in samples[:10]:
        details.append(s.get("detail", ""))
        tools.extend(s.get("tools", []))
        traces.append(s.get("trace_id", ""))
    for d in details:
        m = re.findall(r"[A-Za-z_]+Error|超时|未知工具", d)
        signatures.extend(m)
    uniq_sig = sorted(set(signatures))
    uniq_tools = sorted(set(tools))

    body = f"""# 自动提炼技能：{label}

> 本技能由 auto_learn 从历史 trace 自动提炼，属于**待完善草稿**。
> 触发模式：{pattern}
> 出现次数：{len(samples)}
> 最近样本 trace：{', '.join(t for t in traces[:5] if t)}

## 什么时候用
当运行中出现 `{pattern}` 类问题时参考。

## 已知信号
{chr(10).join('- ' + s for s in (uniq_sig or [pattern]))}

## 涉及的常见工具
{chr(10).join('- ' + t for t in (uniq_tools[:10] or ['（无记录）']))}

## 原始错误样例
```
{chr(10).join(d[:200] for d in details[:5])}
```

## 待补充
- [ ] 补充根因分析
- [ ] 补充具体修复步骤（可执行命令）
- [ ] 补充验证方法
- [ ] 补充「注意」章节，记录踩过的坑

## 来源
由 auto_learn 自动生成于 {datetime.now().isoformat()[:19]}
"""
    desc = f"自动提炼：{label} 类问题的处理（待完善）"
    tags = ["auto", "待完善", pattern.replace("Error", "").lower()]
    return {"name": name, "description": desc, "body": body, "tags": tags}


def learn_from_traces(day=None, min_hits=1, dry_run=False):
    """从 trace 提炼技能。同类问题 >= min_hits 次才固化。

    返回 {"created": [...], "skipped": [...], "scanned": N}
    """
    events = scan_traces(day=day)
    if not events:
        return {"created": [], "skipped": [], "scanned": 0}

    # 按失败模式聚合
    buckets = {}
    for e in events:
        if e["kind"] != "failure":
            continue
        buckets.setdefault(e["sig"], []).append(e)

    existing = _existing_skill_names()
    created, skipped = [], []

    for pattern, samples in buckets.items():
        sig = f"{pattern}:{len(samples)}"
        draft = build_skill_draft(pattern, samples)

        if draft["name"] in existing:
            skipped.append({"name": draft["name"], "reason": "同名技能已存在"})
            continue
        if _seen_signature(sig):
            skipped.append({"name": draft["name"], "reason": "该模式已学习过"})
            continue
        if len(samples) < min_hits:
            skipped.append({"name": draft["name"], "reason": f"样本不足（{len(samples)}）"})
            continue

        if not dry_run:
            try:
                # [2026-09-28] save_skill 现返回 (path, created)，且同名默认不覆盖
                _p, _created = skill_store.save_skill(
                    draft["name"], draft["description"],
                    draft["body"], draft["tags"], status="draft",
                    source="auto_traces")
                if not _created:
                    skipped.append({"name": draft["name"],
                                    "reason": "同名技能已存在（未覆盖）"})
                    continue
                _remember(sig, draft["name"], "traces")
            except Exception as ex:
                skipped.append({"name": draft["name"], "reason": f"保存失败：{ex}"})
                continue
        created.append(draft["name"])

    return {"created": created, "skipped": skipped, "scanned": len(events)}


# ─────────────────────────── 提炼：高价值 lesson -> 技能 ───────────────────────────

def learn_from_lessons(min_weight=1.5, dry_run=False):
    """把高权重、重复命中的 lesson 提升为技能（零成本，不调模型）。"""
    try:
        from . import reflector
    except Exception:
        return {"created": [], "skipped": []}

    items = reflector.list_lessons(limit=200) or []
    existing = _existing_skill_names()
    created, skipped = [], []

    for l in items:
        w = float(l.get("weight", 1.0))
        hits = int(l.get("hits", 0))
        if l.get("kind") not in ("failure", "pattern", "insight"):
            continue
        if w < min_weight and hits < 2:
            continue

        s = l.get("summary", "")
        cls = classify_error(s)
        name = "lesson_" + _slug((cls[0] if cls else s), 32)
        if name in existing:
            skipped.append({"name": name, "reason": "已存在"})
            continue
        sig = f"lesson:{l.get('id')}"
        if _seen_signature(sig):
            skipped.append({"name": name, "reason": "已学习"})
            continue

        body = f"""# 经验技能：{s[:60]}

> 由 auto_learn 从 lessons 库提炼，属于**待完善草稿**。
> 类型：{l.get('kind')}  权重：{w}  命中：{hits}

## 经验内容
{s}

## 标签
{', '.join(l.get('tags') or []) or '（无）'}

## 待补充
- [ ] 展开成可执行步骤
- [ ] 补充适用场景与反例
- [ ] 补充验证方法

## 来源
lesson id={l.get('id')}，创建于 {l.get('created', '')[:19]}
"""
        if not dry_run:
            try:
                _p, _created = skill_store.save_skill(
                    name, f"经验提炼：{s[:40]}", body,
                    ["auto", "lesson"] + (l.get("tags") or []),
                    status="draft", source="auto_lessons")
                if not _created:
                    skipped.append({"name": name, "reason": "同名已存在（未覆盖）"})
                    continue
                _remember(sig, name, "lessons")
            except Exception as ex:
                skipped.append({"name": name, "reason": f"保存失败：{ex}"})
                continue
        created.append(name)

    return {"created": created, "skipped": skipped}


# ─────────────────────────── 主入口 ───────────────────────────

def auto_update(day=None, dry_run=False):
    """自动学习主入口：扫 trace + lessons，提炼并写入新技能。

    幂等：已学过的模式不会重复创建。返回汇总 dict。
    """
    r1 = learn_from_traces(day=day, dry_run=dry_run)
    r2 = learn_from_lessons(dry_run=dry_run)
    return {
        "trace_scanned": r1.get("scanned", 0),
        "created": (r1.get("created", []) + r2.get("created", [])),
        "skipped": (r1.get("skipped", []) + r2.get("skipped", [])),
        "dry_run": dry_run,
    }


def stats():
    """学习统计：历史提炼次数、最近技能。"""
    d = _load_log()
    entries = d.get("entries", [])
    by_source = {}
    for e in entries:
        by_source[e.get("source", "?")] = by_source.get(e.get("source", "?"), 0) + 1
    return {
        "total_learned": len(entries),
        "by_source": by_source,
        "recent": entries[-10:],
    }

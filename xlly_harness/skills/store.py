"""技能：可复用的工作流模板（Markdown + frontmatter）。

[2026-09-28 升级] 从基础 CRUD 升级为带版本、使用统计、状态机的技能库：
- 元数据新增 version / status / uses / fails / updated / last_used
- status: draft（草稿，待完善）/ stable（正式可用）/ deprecated（弃用）
- save_skill 幂等保护：已存在时默认不覆盖（需 force=True）
- update_skill 升级内容但保留 created / uses 等历史统计
- bump_use 记录使用与成败，供 skill_stats 评估技能质量
- 旧格式技能文件（无 version/status）自动兼容，读取时补默认值
"""

import os
import re
import json
import shutil
from datetime import datetime
from .. import config

# 技能状态
STATUS_DRAFT = "draft"
STATUS_STABLE = "stable"
STATUS_DEPRECATED = "deprecated"
VALID_STATUS = {STATUS_DRAFT, STATUS_STABLE, STATUS_DEPRECATED}


def skill_dir():
    d = os.path.join(config.ROOT_DIR, "skills")
    os.makedirs(d, exist_ok=True)
    return d


def _skill_path(name):
    # 防目录穿越
    safe = re.sub(r"[^A-Za-z0-9_\-]", "_", name)
    return os.path.join(skill_dir(), safe, "SKILL.md")


def _history_path(name):
    safe = re.sub(r"[^A-Za-z0-9_\-]", "_", name)
    return os.path.join(skill_dir(), safe, "history.jsonl")


def _atomic_text(path, text):
    """原子写技能文件（tmp + fsync + replace），返回 (ok, why)。

    [2026-10-13 修·审计发现] 技能库的四个写点（save_skill / update_skill /
    bump_use / set_status）原来全是 `open(p,"w")` 直写，写坏即整技能损坏。
    统一收口到这里（底层复用 utils.io.save_text，没有就本地兜底）。
    """
    try:
        from ..utils import io as _uio
        if hasattr(_uio, "save_text"):
            return _uio.save_text(path, text)
    except Exception:
        pass
    try:
        import tempfile as _tf
        d = os.path.dirname(path) or "."
        os.makedirs(d, exist_ok=True)
        fd, tmp = _tf.mkstemp(prefix=".tmp-skill-", dir=d)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(str(text))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
            tmp = None
            return True, ""
        finally:
            if tmp:
                try:
                    os.remove(tmp)
                except Exception:
                    pass
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, e)


def parse_skill(text):
    """解析 frontmatter + 正文。返回 dict。"""
    meta = {}
    body = text
    m = re.match(r"^---\s*\n([\s\S]*?)\n---\s*\n([\s\S]*)$", text)
    if m:
        fm, body = m.group(1), m.group(2)
        for line in fm.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip().strip('"').strip("'")
    return {"meta": meta, "body": body.strip()}


def _coerce_meta(meta, entry_name):
    """把 frontmatter 归一成完整元数据，兼容旧格式。"""
    def _int(key, default=0):
        try:
            return int(meta.get(key, default) or default)
        except Exception:
            return default

    status = (meta.get("status") or "").strip().lower()
    if status not in VALID_STATUS:
        # 旧技能没有 status：有正文就当作 stable，否则 draft
        status = STATUS_STABLE if meta.get("description") else STATUS_DRAFT

    return {
        "name": meta.get("name", entry_name),
        "description": meta.get("description", ""),
        "tags": [t.strip() for t in (meta.get("tags", "") or "").split(",")
                 if t.strip()],
        "version": meta.get("version", "1.0"),
        "status": status,
        "uses": _int("uses"),
        "fails": _int("fails"),
        "created": meta.get("created", ""),
        "updated": meta.get("updated", meta.get("created", "")),
        "last_used": meta.get("last_used", ""),
        "source": meta.get("source", ""),
    }


def list_skills():
    """返回全部技能的元数据 + 正文。"""
    d = skill_dir()
    out = []
    for entry in sorted(os.listdir(d)):
        p = os.path.join(d, entry, "SKILL.md")
        if not os.path.isfile(p):
            continue
        try:
            with open(p, "r", encoding="utf-8") as f:
                raw = f.read()
        except Exception:
            continue
        parsed = parse_skill(raw)
        meta = _coerce_meta(parsed["meta"], entry)
        if not meta.get("created"):
            try:
                meta["created"] = datetime.fromtimestamp(
                    os.stat(p).st_ctime).isoformat()
            except Exception as _e:
                from ..quiet import note as _qnote
                _qnote(_e, "skills/store:104")
        meta["body"] = parsed["body"]
        out.append(meta)
    return out


def get_meta(name):
    """只取元数据，不读正文。"""
    for s in list_skills():
        if s["name"] == name:
            return s
    return None


def load_skill(name):
    p = _skill_path(name)
    if not os.path.isfile(p):
        return None
    with open(p, "r", encoding="utf-8") as f:
        raw = f.read()
    parsed = parse_skill(raw)
    parsed["meta"] = _coerce_meta(parsed["meta"], name)
    return parsed


def _render(name, description, body, tags, version, status,
            uses, fails, created, updated, last_used, source):
    tag_str = ",".join(tags or [])
    return (
        "---\n"
        f"name: {name}\n"
        f"description: {description}\n"
        f"tags: {tag_str}\n"
        f"version: {version}\n"
        f"status: {status}\n"
        f"uses: {uses}\n"
        f"fails: {fails}\n"
        f"created: {created}\n"
        f"updated: {updated}\n"
        f"last_used: {last_used}\n"
        f"source: {source}\n"
        "---\n\n"
        f"{body.strip()}\n"
    )


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _bump_version(v):
    """1.0 -> 1.1；1 -> 1.1；非法则回 1.1。"""
    try:
        parts = str(v).split(".")
        major = int(parts[0]) if parts else 1
        minor = int(parts[1]) if len(parts) > 1 else 0
        return f"{major}.{minor + 1}"
    except Exception:
        return "1.1"


def save_skill(name, description, body, tags=None, status=None,
               force=False, source="manual"):
    """保存技能。

    [升级] 幂等保护：同名已存在时默认**不覆盖**，返回 (path, False)。
    要强制覆盖传 force=True。需要「升级内容同时保留统计」请用 update_skill。
    返回 (path, created_bool)。

    ⚠️ [2026-10-13 审计] 第二个元素有**两种 False 语义**，调用方请注意别误判原因：
      · `(p, False)` = 同名已存在、按幂等保护**没覆盖**（这是正常业务分支）；
      · `(p, False)` = 写盘真失败（原子写返回 False）。
    两者都记在 quiet 审计里（写盘失败的下方会记一条 `skills/store:save_skill`），
    但要**在面向用户的文案里区分**，得看审计或改成三元返回 —— 目前**没有**区分，
    `growth/auto_learn.py` 把两种都报成"同名技能已存在"，属已知的文案不精确。
    """
    p = _skill_path(name)
    exists = os.path.isfile(p)
    if exists and not force:
        return p, False

    now = _now()
    created = now
    uses = fails = 0
    version = "1.0"
    prev_status = status or STATUS_DRAFT

    if exists and force:
        old = load_skill(name)
        if old:
            m = old["meta"]
            created = m.get("created") or now
            uses = m.get("uses", 0)
            fails = m.get("fails", 0)
            version = _bump_version(m.get("version", "1.0"))
            prev_status = status or m.get("status", STATUS_DRAFT)

    os.makedirs(os.path.dirname(p), exist_ok=True)
    text = _render(name, description, body, tags or [], version, prev_status,
                   uses, fails, created, now, "", source)
    # [2026-10-13 修·审计发现] 原来是 `open(p,"w")` 直写：一个技能=一个文件，
    # 写一半被中断就是"整技能损坏"，而 list_skills/get_meta 对坏文件的容错是
    # `except: continue` —— 技能会**静默消失**，且没有任何 .corrupt 留档
    # （对比 growth/reflector 与 scheduler/store 都留档）。改走原子写。
    _ok, _why = _atomic_text(p, text)
    if not _ok:
        # [2026-10-13 修·审计发现·第二轮] 返回的第二个元素必须是"**成功与否**"才有用：
        # 三个调用方（growth/skills.py、growth/auto_learn.py ×2、tools/record.py）
        # 都是 `p, created = save_skill(...)` 然后**判第一个元素**（路径）—— 而路径
        # 恒为真，所以写盘失败也会被当成"技能已创建"。这里补一条审计痕迹，让失败
        # 至少留得下证据（调用方那边也一并改成判第二个元素）。
        from ..quiet import note as _qnote
        _qnote(RuntimeError("技能写入失败：%s" % _why), "skills/store:save_skill")
        return p, False
    return p, True


def _append_text(path, text):
    """追加写技能历史留档（history.jsonl）。返回 (ok, why)。

    [2026-10-15 新增·实跑补] `update_skill` 的旧版本留档原来是 `open(hp, "a")`
    裸追加 —— 被 `tests/atomic_write_test.py` 的 [G] 全项目写盘普查抓出来（技能库
    是名单里的"数据真源"之一）。追加**不能**换成 tmp+replace（会整段丢掉并发追加），
    所以收口到新增的 `utils.io.append_text`：写完 flush + fsync，失败如实返回。

    这里**刻意不做本地兜底**：兜底只能是裸 `open(...,"a")`，那正是 [G] 段要拦的
    写法 —— 宁可在 utils.io 不可用时如实报"没写进去"，也不留一个普查扫不到的旁路。
    """
    try:
        from ..utils import io as _uio
        if hasattr(_uio, "append_text"):
            return _uio.append_text(path, text)
    except Exception as e:
        return False, "%s: %s" % (type(e).__name__, e)
    return False, "utils.io.append_text 不可用（拒绝回退到裸追加）"


def update_skill(name, body=None, description=None, tags=None, status=None,
                 source="manual"):
    """升级技能内容，保留 created / uses / fails 等历史统计。

    - 只传 body 则更新正文；description/tags/status 同理按需覆盖
    - version 自动 +0.1
    - 旧正文写入 history.jsonl 留痕
    返回 (ok, message)
    """
    old = load_skill(name)
    if not old:
        return False, f"技能不存在：{name}"
    m = old["meta"]

    # 留档旧版本
    try:
        hp = _history_path(name)
        os.makedirs(os.path.dirname(hp), exist_ok=True)
        _line = json.dumps({
            "ts": _now(), "version": m.get("version", "1.0"),
            "description": m.get("description", ""),
            "body": old["body"],
        }, ensure_ascii=False) + "\n"
        _aok, _awhy = _append_text(hp, _line)
        if not _aok:
            from ..quiet import note as _qnote
            _qnote(RuntimeError("技能历史留档失败：%s" % _awhy),
                   "skills/store:history")
    except Exception as _e:
        from ..quiet import note as _qnote
        _qnote(_e, "skills/store:227")

    new_body = old["body"] if body is None else body
    new_desc = m.get("description", "") if description is None else description
    new_tags = m.get("tags", []) if tags is None else tags
    new_status = m.get("status", STATUS_DRAFT) if status is None else status
    if new_status not in VALID_STATUS:
        new_status = m.get("status", STATUS_DRAFT)

    version = _bump_version(m.get("version", "1.0"))
    p = _skill_path(name)
    text = _render(name, new_desc, new_body, new_tags, version, new_status,
                   m.get("uses", 0), m.get("fails", 0),
                   m.get("created", _now()), _now(),
                   m.get("last_used", ""), source)
    _ok, _why = _atomic_text(p, text)
    if not _ok:
        return False, f"技能写入失败：{_why}"
    return True, f"{name} 已升级到 v{version}（状态 {new_status}）"


def bump_use(name, ok=True):
    """记录一次使用（成功/失败），更新 last_used 与计数。"""
    old = load_skill(name)
    if not old:
        return False
    m = old["meta"]
    uses = m.get("uses", 0) + 1
    fails = m.get("fails", 0) + (0 if ok else 1)
    p = _skill_path(name)
    text = _render(name, m.get("description", ""), old["body"], m.get("tags", []),
                   m.get("version", "1.0"), m.get("status", STATUS_DRAFT),
                   uses, fails, m.get("created", _now()), m.get("updated", _now()),
                   _now(), m.get("source", ""))
    try:
        _ok, _why = _atomic_text(p, text)
        return bool(_ok)
    except Exception:
        return False


def set_status(name, status):
    """改技能状态：draft / stable / deprecated。"""
    if status not in VALID_STATUS:
        return False, f"非法状态：{status}（可选 draft/stable/deprecated）"
    old = load_skill(name)
    if not old:
        return False, f"技能不存在：{name}"
    m = old["meta"]
    p = _skill_path(name)
    text = _render(name, m.get("description", ""), old["body"], m.get("tags", []),
                   m.get("version", "1.0"), status, m.get("uses", 0),
                   m.get("fails", 0), m.get("created", _now()), _now(),
                   m.get("last_used", ""), m.get("source", ""))
    _ok, _why = _atomic_text(p, text)
    if not _ok:
        return False, f"状态写入失败：{_why}"
    return True, f"{name} 状态已设为 {status}"


def stats():
    """技能库统计：数量、状态分布、使用排行、死技能。"""
    items = list_skills()
    by_status = {}
    for s in items:
        by_status[s["status"]] = by_status.get(s["status"], 0) + 1
    used = [s for s in items if s.get("uses", 0) > 0]
    used.sort(key=lambda x: x.get("uses", 0), reverse=True)
    dead = [s for s in items if s.get("uses", 0) == 0]
    return {
        "total": len(items),
        "by_status": by_status,
        "top_used": [{"name": s["name"], "uses": s["uses"],
                      "fails": s.get("fails", 0)} for s in used[:10]],
        "never_used": [s["name"] for s in dead],
    }


def delete_skill(name):
    p = _skill_path(name)
    d = os.path.dirname(p)
    if os.path.isdir(d):
        shutil.rmtree(d, ignore_errors=True)
        return True
    return False

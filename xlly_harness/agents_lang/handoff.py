# -*- coding: utf-8 -*-
"""会话接力（v2 M5，设计稿 §5.5.1）与记忆增量交换的合并规则（§5.5.2）。

这里只有**纯函数与显式 IO**：包体构造/硬校验/合并规则；不发网、不打日志。
收发链：transport.send_handoff（kind=handoff）↔ service.handle_message 的 handoff 分支；
落盘走 registry（agents_lang_sessions.json 的 per-peer `handoffs` 子表）。

接力口径（防误接、不盲覆盖）：
  · 包就是包：硬校验不过 -> 直接拒（不截断、不"帮忙修好"）；
  · 接收 = 存成独立分支（原会话不动），要接进当前会话必须人工确认（CLI 显式给 id）；
  · 冲突不合并：两端各自继续，合并由人决定。
"""

import json
import time
import uuid

#: 硬校验（设计稿 §5.5.1）：超限拒收，不截断
LIMITS = {
    "messages": 40,          # 最多 40 条消息
    "msg_chars": 2000,       # 每条最多 2000 字
    "tasks": 10,             # open_tasks 最多 10 条
    "summary_chars": 2000,   # summary 最多 2000 字
    "bytes": 128 * 1024,     # 整个包 ≤128KB
    "lessons_once": 200,     # 记忆交换单次 ≤200 条（§5.5.2）
    "lessons_bytes": 256 * 1024,   # 记忆交换单次 ≤256KB
}


def _now() -> float:
    return round(time.time(), 3)


def new_hid() -> str:
    return "h-" + time.strftime("%y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]


def build(summary: str, messages: list, origin: str = "", note: str = "",
          open_tasks=None) -> dict:
    """造一个接力包（只做归一化，不判大小；判大小在 validate）。"""
    msgs = []
    for m in (messages or []):
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "").strip().lower()
        if role not in ("user", "assistant"):
            continue
        msgs.append({"role": role, "content": str(m.get("content") or "")})
    tasks = []
    for t in (open_tasks or []):
        if isinstance(t, dict):
            tid = str(t.get("id") or "").strip()
            txt = str(t.get("text") or "").strip()
        else:
            tid, txt = "", str(t or "").strip()
        if txt:
            tasks.append({"id": tid or ("t-" + uuid.uuid4().hex[:6]), "text": txt})
    return {"id": new_hid(), "created": _now(),
            "origin": str(origin or "").strip(), "note": str(note or "").strip(),
            "summary": str(summary or "").strip(),
            "messages": msgs, "open_tasks": tasks}


def validate(pkg) -> tuple:
    """硬校验：`(ok, why)`。不过就拒（调用方不许截断重拼）。"""
    if not isinstance(pkg, dict):
        return False, "接力包不是对象"
    if not str(pkg.get("summary") or "").strip():
        return False, "接力包必须带 summary（至少一段能自包含的摘要）"
    msgs = pkg.get("messages")
    if msgs is not None and not isinstance(msgs, list):
        return False, "messages 必须是数组"
    msgs = msgs or []
    if len(msgs) > LIMITS["messages"]:
        return False, "messages 超过 %d 条" % LIMITS["messages"]
    for i, m in enumerate(msgs):
        if not isinstance(m, dict):
            return False, "messages[%d] 不是对象" % i
        if str(m.get("role") or "").lower() not in ("user", "assistant"):
            return False, "messages[%d] 的 role 只认 user/assistant" % i
        if len(str(m.get("content") or "")) > LIMITS["msg_chars"]:
            return False, "messages[%d] 超过 %d 字" % (i, LIMITS["msg_chars"])
    tasks = pkg.get("open_tasks")
    if tasks is not None and not isinstance(tasks, list):
        return False, "open_tasks 必须是数组"
    if len(tasks or []) > LIMITS["tasks"]:
        return False, "open_tasks 超过 %d 条" % LIMITS["tasks"]
    if len(str(pkg.get("summary") or "")) > LIMITS["summary_chars"]:
        return False, "summary 超过 %d 字" % LIMITS["summary_chars"]
    try:
        size = len(json.dumps(pkg, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError):
        return False, "接力包里有不能序列化的字段"
    if size > LIMITS["bytes"]:
        return False, "接力包过大（%d 字节 > %d）" % (size, LIMITS["bytes"])
    return True, ""


def preview(pkg: dict) -> dict:
    """预览用的缩略信息（列表页不吐正文）。"""
    pkg = pkg if isinstance(pkg, dict) else {}
    return {"id": str(pkg.get("id") or ""), "created": pkg.get("created"),
            "origin": str(pkg.get("origin") or ""),
            "note": str(pkg.get("note") or ""),
            "summary": str(pkg.get("summary") or "")[:200],
            "messages": len(pkg.get("messages") or []),
            "open_tasks": len(pkg.get("open_tasks") or [])}


# ── 记忆增量交换（§5.5.2，默认关；本模块只提供纯函数）─────────

def lessons_digest(lessons: list) -> dict:
    """第一段：只报 {count, ids}（id 稳定排序，上限之外的如实说明截断）。"""
    rows = [x for x in (lessons or []) if isinstance(x, dict) and str(x.get("id") or "")]
    ids = sorted(str(x.get("id")) for x in rows)
    cap = LIMITS["lessons_once"]
    return {"count": len(ids), "ids": ids[:cap], "truncated": len(ids) > cap}


def lessons_fetch(lessons: list, ids: list) -> tuple:
    """第二段：按 id 取（≤200 条 / ≤256KB）；超限返回 `(None, why)` 让调用方如实报。"""
    want = [str(i).strip() for i in (ids or []) if str(i or "").strip()]
    if len(want) > LIMITS["lessons_once"]:
        return None, "一次最多取 %d 条（请求了 %d）" % (LIMITS["lessons_once"], len(want))
    by_id = {str(x.get("id")): x for x in (lessons or [])
             if isinstance(x, dict) and str(x.get("id") or "")}
    out = [by_id[i] for i in want if i in by_id]
    try:
        size = len(json.dumps(out, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError):
        return None, "里有不能序列化的字段"
    if size > LIMITS["lessons_bytes"]:
        return None, "命中 %d 条共 %d 字节，超过单次上限 %d —— 请分批取" % (
            len(out), size, LIMITS["lessons_bytes"])
    return out, ""


def merge_lessons(local: list, remote: list, peer: str) -> tuple:
    """合并规则（§5.5.2）：新 id 直接追加；**同 id 内容不同 -> 保留本机版，
    对端版改名 `<id>-remote-<peer>` 追加**。返回 `(merged, report)`；
    report 逐条记发生了什么，供 `data/_merge-inbox/agents_lang/` 留对账。
    """
    peer = str(peer or "?").strip() or "?"
    merged = list(local or [])
    have = {str(x.get("id")): x for x in merged
            if isinstance(x, dict) and str(x.get("id") or "")}
    report = {"added": [], "renamed": [], "same": []}
    for r in (remote or []):
        if not isinstance(r, dict):
            continue
        rid = str(r.get("id") or "").strip()
        if not rid:
            continue
        if rid not in have:
            merged.append(dict(r))
            have[rid] = merged[-1]
            report["added"].append(rid)
            continue
        if json.dumps(have[rid], sort_keys=True, ensure_ascii=False) == \
                json.dumps(r, sort_keys=True, ensure_ascii=False):
            report["same"].append(rid)
            continue
        new_id = "%s-remote-%s" % (rid, peer)
        # 极端情况下改名也撞（同一对端重复合并）：加短后缀，不覆盖
        if new_id in have:
            new_id = new_id + "-" + uuid.uuid4().hex[:4]
        alt = dict(r)
        alt["id"] = new_id
        alt["remote_of"] = rid
        alt["from_peer"] = peer
        merged.append(alt)
        have[new_id] = merged[-1]
        report["renamed"].append({"id": rid, "as": new_id})
    return merged, report

# -*- coding: utf-8 -*-
"""逐步历史日志（P3-D 第一刀）：把每步新增的 messages 追加落盘。

为什么
------
`boot/journal` 只有步号/最后动作；`task_checkpoint` 只存「历史尾巴」。
真·步级续跑（从第 N 步直接接着跑）缺的是**完整、可回放的 messages 序列**
（assistant 的 tool_calls 与 tool 结果必须成对且顺序不变）。

本模块做最小的一件事：一回合一个 append-only JSONL，按步记录新增消息；
`load()` 能原样回放并做**配对校验**（孤立 tool 结果、悬空 tool_call_id 都会报出来）。
它**不改 resume 行为**——注入逻辑等第二刀，先保证「落得下、读得回、对得上」。

格式（`<数据根>/step_journal/<turn_id>.jsonl`）：
    {"kind":"begin","turn":"...","session":"...","workspace":"...","ts":"..."}
    {"kind":"msg","step":1,"msg":{...}}
    {"kind":"truncated","reason":"..."}          # 超过单回合上限时只记一次

边界：只记录 user/assistant/tool；剥掉 reasoning_content（大且续跑不需要）；
单条正文截断到 MAX_MSG_CHARS；单回合上限 MAX_TURN_BYTES，超了停止追加并留痕。
零依赖：json / os / hashlib / re / threading。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from datetime import datetime

_LOCK = threading.RLock()
_SAFE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAX_MSG_CHARS = 32 * 1024
MAX_TURN_BYTES = 8 * 1024 * 1024


def enabled() -> bool:
    raw = os.environ.get("XLLY_STEP_JOURNAL")
    if raw is not None and str(raw).strip() != "":
        return str(raw).strip().lower() not in ("0", "false", "no", "off")
    return True


def _root():
    from .. import config
    return os.path.join(config.ROOT_DIR, "step_journal")


def safe_id(turn_id) -> str:
    s = str(turn_id or "").strip()
    if _SAFE.match(s):
        return s
    return "t-" + hashlib.sha1(s.encode("utf-8")).hexdigest()[:16]


def path(turn_id) -> str:
    return os.path.join(_root(), safe_id(turn_id) + ".jsonl")


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _write_lines(p, rows):
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        return True
    except Exception:                                        # noqa: BLE001
        # best-effort：旁路数据失败按空/未命中处理（可忽略；坏了不该拖垮回合）
        return False


def _clean_msg(m):
    """只留续跑需要的字段：role/content/tool_calls/tool_call_id/name。"""
    if not isinstance(m, dict):
        return None
    role = str(m.get("role") or "")
    if role not in ("user", "assistant", "tool"):
        return None
    out = {"role": role}
    content = m.get("content")
    if isinstance(content, str):
        if len(content) > MAX_MSG_CHARS:
            content = content[:MAX_MSG_CHARS] + "…（截断）"
        out["content"] = content
    elif content is not None:
        out["content"] = str(content)[:MAX_MSG_CHARS]
    if role == "assistant" and m.get("tool_calls"):
        calls = []
        for tc in m["tool_calls"]:
            if not isinstance(tc, dict):
                continue
            fn = tc.get("function") or {}
            calls.append({"id": str(tc.get("id") or ""),
                          "type": tc.get("type") or "function",
                          "function": {"name": str(fn.get("name") or ""),
                                       "arguments": str(fn.get("arguments") or "")}}
                         )
        if calls:
            out["tool_calls"] = calls
    if role == "tool":
        out["tool_call_id"] = str(m.get("tool_call_id") or "")
        if m.get("name"):
            out["name"] = str(m["name"])[:80]
    return out


def begin(turn_id, session="", workspace="", text=""):
    """开始（或重开）一回合的日志：写头行并清空旧内容。"""
    if not enabled():
        return ""
    tid = safe_id(turn_id)
    p = path(tid)
    rows = [{"kind": "begin", "turn": tid, "session": str(session or ""),
             "workspace": str(workspace or ""),
             "text": str(text or "")[:500], "ts": _now()}]
    with _LOCK:
        try:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(json.dumps(rows[0], ensure_ascii=False) + "\n")
            os.replace(tmp, p)
        except Exception:                                    # noqa: BLE001
            # best-effort：旁路数据失败按空/未命中处理（可忽略；坏了不该拖垮回合）
            return ""
    return tid


def record_from(state, history, step):
    """把 state['n'] 之后的新消息追加进日志，并推进计数。

    state 是调用方持有的小 dict：{"turn": tid, "n": 已记录条数}。
    懒开始：没有 turn 时自动从 state 里取；写失败静默（日志是尽力而为）。
    """
    if not enabled() or not isinstance(state, dict):
        return False
    tid = state.get("turn") or ""
    if not tid:
        return False
    n = int(state.get("n") or 0)
    if n > len(history):
        n = 0
    new = history[n:]
    rows = []
    for m in new:
        c = _clean_msg(m)
        if c is not None:
            rows.append({"kind": "msg", "step": int(step or 0), "msg": c})
    if not rows:
        state["n"] = len(history)
        return True
    p = path(tid)
    try:
        if os.path.exists(p) and os.path.getsize(p) > MAX_TURN_BYTES:
            if not state.get("_warned"):
                _write_lines(p, [{"kind": "truncated",
                                  "reason": "超过单回合上限 %d 字节" % MAX_TURN_BYTES,
                                  "ts": _now()}])
                state["_warned"] = True
            state["n"] = len(history)
            return False
    except OSError:
        # best-effort：旁路数据失败按空/未命中处理（可忽略；坏了不该拖垮回合）
        pass
    with _LOCK:
        ok = _write_lines(p, rows)
    if ok:
        state["n"] = len(history)
    return ok


# ── 读回与校验 ────────────────────────────────────────────

def validate(messages):
    """检查 assistant.tool_calls <-> tool 结果的配对；返回错误列表（空 = 合法）。"""
    errors = []
    open_ids = set()
    for i, m in enumerate(messages or []):
        if not isinstance(m, dict):
            errors.append("第 %d 条不是对象" % i)
            continue
        role = m.get("role")
        if role == "assistant":
            for tc in m.get("tool_calls") or []:
                tid = str(tc.get("id") or "")
                if tid:
                    open_ids.add(tid)
        elif role == "tool":
            cid = str(m.get("tool_call_id") or "")
            if not cid or cid not in open_ids:
                errors.append("第 %d 条 tool 结果找不到调用：%r" % (i, cid))
            else:
                open_ids.discard(cid)
    for tid in sorted(open_ids):
        errors.append("tool_call 没有对应结果：%s" % tid)
    return errors


def load(turn_id):
    """回放一个回合：返回 {ok, turn, meta, messages, errors, path}。"""
    tid = safe_id(turn_id)
    p = path(tid)
    out = {"ok": False, "turn": tid, "meta": {}, "messages": [],
           "errors": [], "path": p}
    if not os.path.exists(p):
        out["errors"].append("日志不存在")
        return out
    last_step = 0
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            for raw in f:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    row = json.loads(raw)
                except ValueError:
                    # best-effort：旁路数据失败按空/未命中处理（可忽略；坏了不该拖垮回合）
                    # 崩溃时最后一行可能写了一半：跳过它，不否定前面全部内容
                    continue
                kind = row.get("kind")
                if kind == "begin":
                    out["meta"] = {k: row.get(k) for k in
                                   ("turn", "session", "workspace", "text", "ts")}
                elif kind == "msg" and isinstance(row.get("msg"), dict):
                    out["messages"].append(row["msg"])
                    last_step = int(row.get("step") or last_step)
                elif kind == "truncated":
                    out["meta"]["truncated"] = row.get("reason") or "true"
    except OSError as e:
        out["errors"].append("读日志失败：%s" % e)
        return out
    out["meta"]["last_step"] = last_step
    out["errors"] = validate(out["messages"])
    out["ok"] = bool(out["messages"]) and not out["errors"]
    return out


def turns(limit=20):
    """最近写过的回合 id（按 mtime 倒序）。"""
    root = _root()
    try:
        names = [n for n in os.listdir(root) if n.endswith(".jsonl")]
    except OSError:
        # best-effort：旁路数据失败按空/未命中处理（可忽略；坏了不该拖垮回合）
        return []
    rows = []
    for n in names:
        p = os.path.join(root, n)
        try:
            rows.append((os.path.getmtime(p), n[:-6]))
        except OSError:
            # best-effort：旁路数据失败按空/未命中处理（可忽略；坏了不该拖垮回合）
            continue
    rows.sort(reverse=True)
    return [t for _m, t in rows[: max(1, int(limit or 20))]]


def clear(turn_id):
    try:
        os.unlink(path(turn_id))
        return True
    except OSError:
        # best-effort：旁路数据失败按空/未命中处理（可忽略；坏了不该拖垮回合）
        return False


def prune(keep=20):
    """只保留最近 keep 个回合日志，返回删除数。"""
    removed = 0
    for tid in turns(limit=10 ** 6)[max(1, int(keep or 20)):]:
        if clear(tid):
            removed += 1
    return removed

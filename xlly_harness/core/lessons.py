# -*- coding: utf-8 -*-
"""教训闭环：失败与被纠正沉淀成教训，下次规划前先用上。

[文件拆分·2026-11-10] 失败教训库已拆到 ``core/lesson_failures.py``（本模块文末
re-export，``L.record`` / ``L.lookup`` 等调用路径不变）。本文件只留场景教训，
新增能力优先放进对应子模块，不要靠压缩文档腾行数。

[2026-11-09 新增] 用户诉求原文：「失败原因和我纠正它的地方沉淀成教训，下次先用上」。

与既有 `growth/learning_loop.py` 的分工（两份代码不互相替代）：

  · `growth/learning_loop.py` 按**词面相关度**召回，回答「这一轮聊到了什么」；
  · 本模块按**场景指纹**精确检索，回答「这一步要动什么工具/参数、上次怎么错的」，
    并且每条教训都必须带可度量字段（命中 / 采纳 / 同类复发）与上限淘汰规则。

场景指纹 = 任务类型 + 工具名 + 参数特征摘要（数字归一化后取 sha1 前 12 位）。
这样同一件「`run_shell` + `cmd=pytest ...`」的事，换一次行号/端口号仍然命中同一条
教训；不同工具、不同任务类型不会互相污染。

写入时机（哪一处自动、哪一处需要人确认，写死在这里，避免后来人猜）：

  1. 工具执行失败 —— **自动采集**。调用 ``record_tool_failure``，调用方只需给
     「工具名 + 参数 + 错误文本」，不需要人确认（失败本身就是硬事实）。
  2. 用户明确纠正 —— **需要人确认**。``propose_user_correction`` 只产出候选，
     ``record_user_correction(..., confirmed=True)`` 才落库。原因：自然语言里的
     「不对/不是」歧义很大，未经确认就把旧教训判死会误伤。
  3. goal 自动模式中止 —— **自动采集**。超预算（daily_usd）/连续失败
     （consec_fails）/轮数用尽（max_rounds）等 gate 停止时由引擎调用
     ``record_goal_abort``，停止事实由状态机产生，无需人确认。

存储与安全约定（与项目既有铁律一致）：

  · 默认落在 ``config.ROOT_DIR/lessons_ledger.json``，可用
    ``XLLY_LESSONS_FILE`` 显式覆盖（测试与多数据根场景）；
  · 原子写走 ``utils.io.save_json``（tmp + flush + fsync + os.replace）；
  · 解析失败**不静默当空库**：坏文件改名成 ``*.corrupt-<时间戳>`` 留证后再返回空库；
  · 写失败如实返回 ``saved=False`` 与原因，不谎报「已沉淀」；
  · 淘汰不是物理删除：先追加进 ``lessons_evicted.jsonl``（带淘汰时间/原因），
    审计写不进去就**不淘汰**，宁可暂时超限也不静默丢数据；
  · 纯标准库，零第三方依赖，四端可跑。

失败教训库（L17，2026-11-10）已迁到 ``core/lesson_failures.py``：按「工具名 +
错误类别 + 归一化错误串」做指纹，独立落盘 ``lessons_failures.json``，提供
``record / lookup / feedback`` 三接口；它与上面的场景教训各管一类问题，
互不挤占淘汰配额。本模块文末 re-export 其公开名，旧调用路径不变。
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import time
from datetime import datetime

from ..quiet import note as _qnote

# ── 上限与默认值 ──────────────────────────────────────────────
MAX_LESSONS = 200               # 条数上限
MAX_BYTES = 256 * 1024          # 字节上限（UTF-8 序列化后的整库大小）
TOPN_DEFAULT = 3                # 规划前默认注入条数
SCOPES = ("session", "project", "global")

_LOCK = threading.RLock()
_MSG_CACHE = {}                 # i18n key 是否存在：None=未探测 / True / False


# ── 路径与时间 ────────────────────────────────────────────────
def _root() -> str:
    """数据根。优先 config.ROOT_DIR，取不到退化到 ~/.xlly_harness。

    注意：``expanduser("~/.xlly_harness")`` 是**标准兜底写法**，必须留在
    ``except`` 分支里 —— 便携路径审计（scripts/portable_path_audit.py）只豁免
    except 内的兜底字面量，放到正常返回路径会被判成「把持久数据写到盘外」。
    """
    try:
        from .. import config
        r = getattr(config, "ROOT_DIR", "")
        if not r:
            raise RuntimeError("config.ROOT_DIR 为空")
        return r
    except Exception as _e:                                     # noqa: BLE001
        _qnote(_e, "core/lessons.py:root")
        return os.path.expanduser("~/.xlly_harness")


def path() -> str:
    """教训库文件路径（对外单一事实源，测试/审计都问这里）。"""
    p = os.environ.get("XLLY_LESSONS_FILE")
    if p:
        return p
    return os.path.join(_root(), "lessons_ledger.json")


def _evicted_path() -> str:
    p = os.environ.get("XLLY_LESSONS_EVICTED_FILE")
    if p:
        return p
    return os.path.join(os.path.dirname(path()) or ".", "lessons_evicted.jsonl")


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


# ── 参数归一化与场景指纹 ──────────────────────────────────────
_NUM_RE = re.compile(r"\d+")


def _normalize(value, depth: int = 0):
    """把参数变成可比较的稳定形态：数字归一成 ``#``，键排序，长文本截断。"""
    if depth > 4:
        return "..."
    if isinstance(value, dict):
        return {str(k): _normalize(v, depth + 1)
                for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [_normalize(v, depth + 1) for v in value]
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return "#"
    s = _NUM_RE.sub("#", str(value))
    s = re.sub(r"\s+", " ", s).strip()
    return s[:200]


def fingerprint(task_type: str, tool: str = "", args=None) -> dict:
    """构造场景指纹。

    返回字段固定为：``task_type`` / ``tool`` / ``arg_digest`` /
    ``arg_signature`` / ``scenario_key``。``scenario_key`` 是检索与去重的主键。
    """
    norm = _normalize(args)
    payload = json.dumps(norm, ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]
    sig = payload if len(payload) <= 120 else payload[:117] + "..."
    tt = str(task_type or "task")
    tl = str(tool or "-")
    return {
        "task_type": tt,
        "tool": tl,
        "arg_digest": "sha1:" + digest,
        "arg_signature": sig,
        "scenario_key": "%s|%s|%s" % (tt, tl, digest),
    }


def _tokens(text) -> set:
    """粗切词：英文/数字按词，中文按二元组。与召回侧同一套口径，零依赖。"""
    s = str(text or "").lower()
    out = set(re.findall(r"[a-z0-9_]{3,}", s))
    cjk = re.findall(r"[\u4e00-\u9fff]", s)
    out.update("".join(cjk[i:i + 2]) for i in range(len(cjk) - 1))
    return out


def _recency(created_iso, half_life_days: float = 60.0) -> float:
    """时间衰减：新教训优先，但老教训不归零（下限 0.4）。"""
    try:
        t = time.mktime(time.strptime(str(created_iso)[:19], "%Y-%m-%dT%H:%M:%S"))
    except Exception:                                           # noqa: BLE001
        return 1.0
    age = max(0.0, (time.time() - t) / 86400.0)
    return max(0.4, 0.5 ** (age / half_life_days))


# ── 错误分类 ──────────────────────────────────────────────────
_ERROR_PATTERNS = (
    ("timeout", ("timeout", "timed out", "超时", "deadline exceeded")),
    ("permission_denied", ("permission", "denied", "eacces", "无权限", "拒绝访问")),
    ("not_found", ("not found", "no such file", "不存在", "找不到")),
    ("connection", ("connection", "refused", "unreachable", "连接", "不可达")),
)


def classify_tool_error(error) -> str:
    """把工具错误文本归到一个稳定类别；识别不了就 ``tool_error``。"""
    low = str(error or "").lower()
    for name, pats in _ERROR_PATTERNS:
        if any(p in low for p in pats):
            return name
    return "tool_error"


_GOAL_ERROR_CLASS = {
    "daily_usd": "budget_exceeded",
    "consec_fails": "consecutive_failure",
    "max_rounds": "round_limit",
    "step_tokens": "step_budget",
}


def _goal_error_class(gate: str) -> str:
    return _GOAL_ERROR_CLASS.get(str(gate or ""), "gate:%s" % (gate or "unknown"))


# ── i18n（本批次 i18n.py 冻结：key 未合并前回落 zh） ───────────
def _msg(key: str, default_zh: str, **kw) -> str:
    """取文案：已合并的 key 走 ``i18n.t``，未合并的回落到本函数给的 zh 原文。

    只探测一次（``_MSG_CACHE``），避免每个回合都触发一次「缺少 i18n key」审计。
    待收口批次把 ``lessons.*`` 的 key + 全语种译文并入 ``i18n.py`` 后，
    这里会自动切到正式译文，无需改调用点。
    """
    known = _MSG_CACHE.get(key)
    if known is None:
        try:
            from ..i18n import t as _t
            val = _t(key, **kw)
            if val and val != key:
                _MSG_CACHE[key] = True
                return val
        except Exception as _e:                                 # noqa: BLE001
            _qnote(_e, "core/lessons.py:i18n-probe")
        _MSG_CACHE[key] = False
    elif known:
        try:
            from ..i18n import t as _t
            val = _t(key, **kw)
            if val and val != key:
                return val
        except Exception as _e:                                 # noqa: BLE001
            _qnote(_e, "core/lessons.py:i18n")
    try:
        return default_zh.format(**kw) if kw else default_zh
    except Exception:                                           # noqa: BLE001
        return default_zh


_ZH = {
    "lesson.inject.header": (
        "【开工提醒 · 教训库】下面按场景指纹命中的历史教训，动手前先看一眼；"
        "能避开就避开，避不开就明确说明为什么这次不一样。"),
    "lesson.inject.item": (
        "- [{kind}｜命中{score}分] 场景：{scene}；纠正：{fix}；验证：{check}"),
    "lesson.guard.blocked": (
        "上次教训拦住了这一步：{fix}（场景：{scene}）。请改走其他做法。"),
    "lesson.guard.warn": (
        "同类场景上次出错（{error}），这次没有可执行的拦截条件，只能提醒：{fix}"),
    "lesson.cost.line": (
        "教训注入成本：不注入 {base} B / 注入后 {inj} B / 差值 {delta} B"
        "（约 {tokens} tokens）"),
    "lesson.correction.confirm": (
        "检测到你在纠正上一步（{wrong}）。要把这条沉淀成教训吗？"
        "确认后才写入：{fix}"),
    "lesson.correction.budget": (
        "开跑前先核对每日预算：调高 [budget] daily_usd，"
        "或等次日额度重置后再 /goal resume"),
    "lesson.correction.consec": (
        "先定位连续失败的根因（看 trace / 停止记录），修好再 /goal resume，"
        "不要原样重试"),
    "lesson.correction.rounds": (
        "把目标拆小，或调大 agent.goal_selfdrive_max_rounds 后再 /goal resume"),
    "lesson.correction.step_budget": (
        "把单步改成更小的动作，或调大步预算后再继续"),
    "lesson.correction.gate": (
        "先看停止记录里的 gate={gate} 读数，补齐条件再继续"),
    "lesson.correction.tool": (
        "先复现 {tool} 的失败并确认输入/环境，再决定是否重试"),
    "lesson.verification.goal_abort": "下一次同类目标不再在同一个 gate 停下",
    "lesson.verification.tool": "下一次同类调用不再出现同一类错误",
}


def _zh(key: str) -> str:
    return _ZH.get(key, key)


# ── 存储：读 / 写 / 损坏自愈 ─────────────────────────────────
def _empty() -> dict:
    return {"version": 1, "lessons": [], "stats": {"same_class_tasks": 0}}


def _quarantine(p: str, exc) -> str:
    """坏文件改名留证，返回留档路径（失败返回空串）。"""
    try:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        bad = "%s.corrupt-%s" % (p, stamp)
        os.replace(p, bad)
        _qnote(RuntimeError("教训库解析失败，已留档到 %s：%s" % (bad, exc)),
               "core/lessons:corrupt")
        return bad
    except Exception as e2:                                     # noqa: BLE001
        _qnote(e2, "core/lessons:corrupt-rename")
        return ""


def load() -> dict:
    """读整库。文件不存在返回空库；解析/结构失败先留档再返回空库。"""
    p = path()
    if not os.path.exists(p):
        return _empty()
    try:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict) or not isinstance(d.get("lessons"), list):
            raise ValueError("schema: 顶层必须是含 lessons 列表的对象")
        d.setdefault("version", 1)
        d.setdefault("stats", {"same_class_tasks": 0})
        return d
    except Exception as e:                                      # noqa: BLE001
        _quarantine(p, e)
        return _empty()


def save(d: dict):
    """原子写整库，返回 ``(ok, why)``；写失败不谎报成功。"""
    try:
        from ..utils import io as _uio
        ok, why = _uio.save_json(path(), d, backup=False)
        if not ok:
            _qnote(RuntimeError("教训库写入失败：%s" % why), "core/lessons:save")
        return ok, why
    except Exception as e:                                      # noqa: BLE001
        _qnote(e, "core/lessons:save-import")
        return False, "%s: %s" % (type(e).__name__, e)


def _size_bytes(d: dict) -> int:
    try:
        return len(json.dumps(d, ensure_ascii=False).encode("utf-8"))
    except Exception:                                           # noqa: BLE001
        return 0


# ── 活跃判定与淘汰 ────────────────────────────────────────────
def _is_expired(l: dict, now=None) -> bool:
    exp = str((l or {}).get("expires") or "").strip()
    if not exp:
        return False
    try:
        cur = now or datetime.now()
        return cur >= datetime.strptime(exp[:19], "%Y-%m-%dT%H:%M:%S")
    except Exception:                                           # noqa: BLE001
        return False


def is_active(l: dict, now=None) -> bool:
    """一条教训当前是否还能被检索：status=active 且未过期。"""
    if not isinstance(l, dict):
        return False
    if str(l.get("status") or "active").lower() != "active":
        return False
    return not _is_expired(l, now)


def _pick_victim(rows: list):
    """挑一条最该被淘汰的：失效/过期 → 从未命中且从未采纳 → 命中最少最老。"""
    if not rows:
        return None
    dead = [l for l in rows if not is_active(l)]
    if dead:
        return min(dead, key=lambda l: str(l.get("created") or ""))
    never = [l for l in rows
             if not int(l.get("hits") or 0) and not int(l.get("adopted") or 0)]
    if never:
        return min(never, key=lambda l: str(l.get("created") or ""))
    return min(rows, key=lambda l: (
        int(l.get("hits") or 0) + int(l.get("adopted") or 0),
        str(l.get("created") or "")))


def _append_evicted(rows: list):
    """把被淘汰的完整教训追加进审计 JSONL；返回 ``(ok, why)``。"""
    if not rows:
        return True, ""
    lines = []
    for l in rows:
        rec = dict(l)
        rec["evicted_at"] = _now()
        rec["evict_reason"] = "limits: count>%d or bytes>%d" % (
            MAX_LESSONS, MAX_BYTES)
        lines.append(json.dumps(rec, ensure_ascii=False, sort_keys=True))
    try:
        from ..utils import io as _uio
        return _uio.append_text(_evicted_path(), "\n".join(lines) + "\n")
    except Exception as e:                                      # noqa: BLE001
        _qnote(e, "core/lessons:evict-audit")
        return False, "%s: %s" % (type(e).__name__, e)


def _trim(d: dict) -> dict:
    """按条数/字节上限淘汰；审计写失败则回滚，不静默丢。"""
    out = {"evicted": 0, "ok": True, "why": ""}
    if len(d.get("lessons") or []) <= MAX_LESSONS and _size_bytes(d) <= MAX_BYTES:
        return out
    removed = []
    while d.get("lessons") and (len(d["lessons"]) > MAX_LESSONS
                                or _size_bytes(d) > MAX_BYTES):
        victim = _pick_victim(d["lessons"])
        if victim is None:
            break
        d["lessons"].remove(victim)
        removed.append(victim)
        if len(removed) > MAX_LESSONS * 4:                      # 防御死循环
            break
    if not removed:
        return out
    ok, why = _append_evicted(removed)
    if not ok:
        d["lessons"].extend(removed)                            # 审计写不进去 → 不淘汰
        return {"evicted": 0, "ok": False,
                "why": "evict-audit-failed: %s" % why}
    out.update({"evicted": len(removed), "ok": True, "why": ""})
    return out


def _find_active(rows: list, scenario_key: str, error_class: str = ""):
    for l in rows:
        if not is_active(l):
            continue
        if str((l.get("fingerprint") or {}).get("scenario_key")) != scenario_key:
            continue
        if error_class and str(l.get("error_class")) != error_class:
            continue
        return l
    return None


def _new_id(fp: dict, error_class: str, salt: str = "") -> str:
    raw = "%s|%s|%s" % (fp.get("scenario_key"), error_class, salt)
    return "L" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:14]


# ── 写入 ──────────────────────────────────────────────────────
def _mk(fp: dict, error_class: str, correction: str = "",
        correction_key: str = "", correction_params: dict = None,
        verification: str = "", verification_key: str = "",
        source: dict = None, scope: str = "project",
        blockable: bool = False, action: str = "warn",
        expires: str = "") -> dict:
    now = _now()
    return {
        "id": _new_id(fp, error_class),
        "fingerprint": dict(fp),
        "error_class": str(error_class or "unknown"),
        "correction": str(correction or ""),
        "correction_key": str(correction_key or ""),
        "correction_params": dict(correction_params or {}),
        "verification": str(verification or ""),
        "verification_key": str(verification_key or ""),
        "source": dict(source or {}),
        "scope": scope if scope in SCOPES else "project",
        "guard": {"blockable": bool(blockable), "action": action},
        "status": "active",
        "created": now,
        "updated": now,
        "expires": str(expires or ""),
        "hits": 0,
        "adopted": 0,
        "recurrences": 0,
        "blocked_count": 0,
        "seen": 1,
        "last_hit": "",
        "last_recurrence": "",
    }


def _upsert(row: dict, merge: bool = True) -> dict:
    """写一条教训：同场景同错误类别去重（更新纠正文案并 seen+1）。"""
    with _LOCK:
        d = load()
        rows = d["lessons"]
        old = _find_active(rows, row["fingerprint"]["scenario_key"],
                           row["error_class"])
        if old is not None:
            if merge:
                for k in ("correction", "correction_key", "correction_params",
                          "verification", "verification_key", "source"):
                    if row.get(k):
                        old[k] = row[k]
                old["guard"] = row.get("guard") or old.get("guard")
                old["scope"] = row.get("scope") or old.get("scope")
                old["updated"] = _now()
            old["seen"] = int(old.get("seen") or 1) + 1
            trim = _trim(d)
            ok, why = save(d)
            return {"recorded": False, "deduped": True, "id": old.get("id"),
                    "saved": bool(ok), "why": why,
                    "evicted": trim.get("evicted", 0), "lesson": old}
        # 同 id 已被用户判为失效：不能静默复活，换一个带时间盐的新 id
        for l in rows:
            if str(l.get("id")) == row["id"] and not is_active(l):
                row["id"] = _new_id(row["fingerprint"], row["error_class"],
                                    salt=_now())
                break
        rows.append(row)
        trim = _trim(d)
        ok, why = save(d)
        return {"recorded": True, "deduped": False, "id": row.get("id"),
                "saved": bool(ok), "why": why,
                "evicted": trim.get("evicted", 0), "lesson": row}


def record_tool_failure(tool: str, args=None, error: str = "",
                        correction: str = "", verification: str = "",
                        turn_id: str = "", scope: str = "project",
                        error_class: str = "") -> dict:
    """写入时机 1：工具执行失败 —— **自动采集**。

    同一场景已经有活跃教训时，这条新失败会被记成该教训的 ``recurrences``
    （说明上次教训没拦住），而不是再堆一条重复条目。
    """
    fp = fingerprint("tool_exec", tool, args)
    ec = error_class or classify_tool_error(error)
    with _LOCK:
        d = load()
        old = _find_active(d["lessons"], fp["scenario_key"], ec)
        if old is not None:
            old["recurrences"] = int(old.get("recurrences") or 0) + 1
            old["last_recurrence"] = _now()
            old["seen"] = int(old.get("seen") or 1) + 1
            if correction:
                old["correction"] = str(correction)
                old["correction_key"] = ""
                old["guard"] = {"blockable": True, "action": "avoid"}
            trim = _trim(d)
            ok, why = save(d)
            return {"recorded": False, "deduped": True, "recurrence": True,
                    "id": old.get("id"), "saved": bool(ok), "why": why,
                    "evicted": trim.get("evicted", 0), "lesson": old}
    row = _mk(
        fp, ec,
        correction=correction,
        correction_key=("" if correction else "lesson.correction.tool"),
        correction_params=({"tool": tool} if not correction else {}),
        verification=verification,
        verification_key=("lesson.verification.tool" if not verification else ""),
        source={"origin": "tool_failure", "tool": tool, "turn_id": turn_id,
                "time": _now(), "error": str(error)[:200]},
        scope=scope,
        blockable=bool(str(correction or "").strip()),
        action=("avoid" if str(correction or "").strip() else "warn"),
    )
    res = _upsert(row)
    res["recurrence"] = False
    return res


_CORRECTION_MARKERS = (
    "不对", "不是", "错了", "不要", "别", "应该", "改成", "纠正", "重新",
    "not ", "wrong", "don't", "dont", "instead",
)


def looks_like_correction(text) -> bool:
    """粗判一句话是不是「用户明确纠正」。只用于提示，不用于自动落库。"""
    low = str(text or "").lower()
    return any(m in low for m in _CORRECTION_MARKERS)


def propose_user_correction(wrong: str, right: str = "", tool: str = "",
                            args=None, turn_id: str = "",
                            verification: str = "", scope: str = "project",
                            task_type: str = "tool_exec") -> dict:
    """写入时机 2 的第一步：产出候选，**不落库**，等人确认。

    指纹取**被纠正的那个动作**（默认 ``tool_exec``），这样下次同一动作开始前
    ``plan_guard`` 才能命中这条纠正；返回体里 ``requires_confirmation=True``，
    并给出 ``confirmation_prompt``。
    """
    fp = fingerprint(task_type or "tool_exec", tool, args)
    row = _mk(
        fp, "user_correction",
        correction=str(right or wrong or ""),
        verification=verification,
        verification_key=("" if verification else "lesson.verification.tool"),
        source={"origin": "user_correction", "tool": tool, "turn_id": turn_id,
                "time": _now(), "wrong": str(wrong or "")[:200]},
        scope=scope,
        blockable=True,
        action="avoid",
    )
    prompt = _msg("lesson.correction.confirm", _zh("lesson.correction.confirm"),
                  wrong=str(wrong or "")[:60],
                  fix=str(right or wrong or "")[:80])
    return {"requires_confirmation": True, "candidate": row,
            "confirmation_prompt": prompt}


def record_user_correction(wrong: str, right: str = "", tool: str = "",
                           args=None, turn_id: str = "", verification: str = "",
                           scope: str = "project", confirmed: bool = False,
                           task_type: str = "tool_exec") -> dict:
    """写入时机 2 的第二步：只有 ``confirmed=True`` 才落库。

    确认后同时把**冲突的旧教训**置为 invalid（用户纠正优先于历史经验），
    但不物理删除，保留 ``invalid_reason`` 可审计。
    """
    cand = propose_user_correction(wrong, right, tool, args, turn_id,
                                   verification, scope, task_type)
    if not confirmed:
        return {"recorded": False, "reason": "needs-confirmation",
                "candidate": cand["candidate"],
                "confirmation_prompt": cand["confirmation_prompt"]}
    row = cand["candidate"]
    res = _upsert(row)
    invalidated = []
    with _LOCK:
        d = load()
        for l in d["lessons"]:
            if not is_active(l) or l.get("id") == res.get("id"):
                continue
            if l.get("error_class") == "user_correction":
                continue
            if str((l.get("fingerprint") or {}).get("scenario_key")) != \
                    row["fingerprint"]["scenario_key"]:
                continue
            l["status"] = "invalid"
            l["invalid_reason"] = "user-correction: %s" % str(right or wrong)[:120]
            l["updated"] = _now()
            invalidated.append(l.get("id"))
        if invalidated:
            ok, why = save(d)
            if not ok:
                res["saved"] = False
                res["why"] = why
    res["invalidated"] = invalidated
    return res


def _compact_readings(readings) -> dict:
    """reading 只留前 8 个标量，避免把整份状态写进教训库。"""
    out = {}
    if not isinstance(readings, dict):
        return out
    for k, v in readings.items():
        if len(out) >= 8:
            break
        if isinstance(v, bool) or isinstance(v, (int, float)):
            out[str(k)] = v
        elif isinstance(v, str):
            out[str(k)] = v[:80]
    return out


def _goal_correction(gate: str):
    if gate == "daily_usd":
        return "lesson.correction.budget", {}
    if gate == "consec_fails":
        return "lesson.correction.consec", {}
    if gate == "max_rounds":
        return "lesson.correction.rounds", {}
    if gate == "step_tokens":
        return "lesson.correction.step_budget", {}
    return "lesson.correction.gate", {"gate": str(gate or "unknown")}


def record_goal_abort(gate: str, reason: str = "", turn_id: str = "",
                      readings: dict = None, scope: str = "session") -> dict:
    """写入时机 3：goal 自动模式中止 —— **自动采集**。

    覆盖超预算（daily_usd）、连续失败（consec_fails）、轮数用尽（max_rounds）
    与单步预算（step_tokens）。同一 gate 再次停下会被记成复发。
    """
    fp = fingerprint("goal_selfdrive", "goal", {"gate": gate})
    ec = _goal_error_class(gate)
    key, params = _goal_correction(gate)
    with _LOCK:
        d = load()
        old = _find_active(d["lessons"], fp["scenario_key"], ec)
        if old is not None:
            old["recurrences"] = int(old.get("recurrences") or 0) + 1
            old["last_recurrence"] = _now()
            old["seen"] = int(old.get("seen") or 1) + 1
            trim = _trim(d)
            ok, why = save(d)
            return {"recorded": False, "deduped": True, "recurrence": True,
                    "id": old.get("id"), "saved": bool(ok), "why": why,
                    "evicted": trim.get("evicted", 0), "lesson": old}
    row = _mk(
        fp, ec,
        correction_key=key,
        correction_params=params,
        verification_key="lesson.verification.goal_abort",
        source={"origin": "goal_abort", "gate": str(gate or ""),
                "turn_id": turn_id, "time": _now(),
                "reason": str(reason or "")[:200],
                "readings": _compact_readings(readings)},
        scope=scope,
        blockable=True,
        action="avoid",
    )
    res = _upsert(row)
    res["recurrence"] = False
    return res


def invalidate(lesson_id: str, reason: str = "") -> bool:
    """把一条教训置为失效（不删除，保留可审计痕迹）。"""
    with _LOCK:
        d = load()
        for l in d["lessons"]:
            if str(l.get("id")) != str(lesson_id):
                continue
            l["status"] = "invalid"
            l["invalid_reason"] = str(reason or "")[:200]
            l["updated"] = _now()
            ok, _why = save(d)
            return bool(ok)
    return False


def get(lesson_id: str):
    for l in load().get("lessons") or []:
        if str(l.get("id")) == str(lesson_id):
            return l
    return None


def list_all() -> list:
    return list(load().get("lessons") or [])


def list_active() -> list:
    return [l for l in load().get("lessons") or [] if is_active(l)]


# ── 检索与注入 ────────────────────────────────────────────────
def _render_fix(l: dict) -> str:
    key = str(l.get("correction_key") or "")
    if key:
        return _msg(key, _zh(key), **dict(l.get("correction_params") or {}))
    return str(l.get("correction") or "")


def _render_check(l: dict) -> str:
    key = str(l.get("verification_key") or "")
    if key:
        return _msg(key, _zh(key))
    return str(l.get("verification") or "")


def _score(l: dict, fp: dict, qt: set) -> float:
    """相关性打分。

    只有「精确场景 / 同工具 / 同参数摘要 / 至少 2 个词面重叠」才算命中；
    仅仅 task_type 相同（例如同为 tool_exec）不注入，避免把 delete_file 的教训
    塞进 pytest 任务里白烧 token。
    """
    lfp = l.get("fingerprint") or {}
    score = 0.0
    exact = bool(fp) and lfp.get("scenario_key") and \
        lfp.get("scenario_key") == fp.get("scenario_key")
    same_task = bool(fp) and lfp.get("task_type") == fp.get("task_type")
    same_tool = bool(fp) and lfp.get("tool") == fp.get("tool")
    same_digest = bool(fp) and lfp.get("arg_digest") == fp.get("arg_digest")
    if exact:
        score += 10.0
    else:
        if same_task:
            score += 3.0
        if same_tool:
            score += 2.0
        if same_digest:
            score += 6.0
    body = " ".join([
        str(l.get("error_class") or ""), _render_fix(l), _render_check(l),
        str((lfp.get("arg_signature") or "")),
    ])
    overlap = len(qt & _tokens(body))
    score += float(overlap)
    if score <= 0:
        return 0.0
    if not (exact or same_tool or same_digest or overlap >= 2):
        return 0.0
    return score * _recency(l.get("created"))


def _top_n(value, default: int) -> int:
    """把「取几条」归一成非负整数：``None`` 用默认，``0`` 就是 0。

    不能写成 ``int(value or default)``——那会把显式的 0 当「没填」折叠成默认值，
    调用方就拿不到「一条都不要」这一态（四态区分）。
    """
    if value is None:
        return max(0, int(default))
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return max(0, int(default))


def recall(query: str = "", fp: dict = None, top_n: int = TOPN_DEFAULT,
           scope=None, record_hits: bool = True) -> dict:
    """按场景指纹（可叠加自由文本）检索 Top-N 并生成注入块。

    ``record_hits=True`` 时把命中计入 ``hits``（这是「命中次数」的唯一来源）；
    成本测算等只读场景传 ``False``，避免把测量行为本身算成一次使用。
    """
    fp = fp or {}
    qt = _tokens(query)
    qt |= _tokens(json.dumps(fp, ensure_ascii=False))
    picked = []
    allowed = None
    if scope:
        allowed = {scope} if isinstance(scope, str) else set(scope)
    for l in list_active():
        if allowed is not None and str(l.get("scope") or "project") not in allowed:
            continue
        s = _score(l, fp, qt)
        if s > 0:
            picked.append((s, l))
    picked.sort(key=lambda x: -x[0])
    picked = picked[:_top_n(top_n, TOPN_DEFAULT)]
    ids = [l.get("id") for _s, l in picked]
    lines = []
    for s, l in picked:
        lfp = l.get("fingerprint") or {}
        kind = str(l.get("error_class") or "lesson")
        lines.append(_msg(
            "lesson.inject.item", _zh("lesson.inject.item"),
            kind=kind, score=int(round(s)),
            scene=str(lfp.get("task_type") or "") + " / " +
                  str(lfp.get("tool") or "-") + " / " +
                  str(lfp.get("arg_signature") or "-")[:60],
            fix=_render_fix(l)[:120],
            check=_render_check(l)[:80]))
    text = ""
    if lines:
        text = "\n".join([_msg("lesson.inject.header", _zh("lesson.inject.header"))]
                         + lines)
    if record_hits and ids:
        mark_hit(ids)
    return {"text": text, "ids": ids, "lessons": [l for _s, l in picked],
            "bytes": len(text.encode("utf-8"))}


def mark_hit(lesson_ids) -> int:
    """命中次数 +1（批量，只写一次盘）。"""
    ids = {str(i) for i in (lesson_ids or []) if i}
    if not ids:
        return 0
    with _LOCK:
        d = load()
        n = 0
        now = _now()
        for l in d["lessons"]:
            if str(l.get("id")) in ids:
                l["hits"] = int(l.get("hits") or 0) + 1
                l["last_hit"] = now
                n += 1
        if n:
            save(d)
        return n


def mark_adopted(lesson_id: str) -> bool:
    """采纳次数 +1：调用方确认「这次确实按这条教训改了做法」。"""
    with _LOCK:
        d = load()
        for l in d["lessons"]:
            if str(l.get("id")) != str(lesson_id):
                continue
            l["adopted"] = int(l.get("adopted") or 0) + 1
            l["last_hit"] = _now()
            ok, _why = save(d)
            return bool(ok)
    return False


def plan_guard(fp: dict = None, query: str = "", tool: str = "",
               args=None) -> dict:
    """规划前拦截：同一场景指纹第二次出现时，用上次教训把动作拦住。

    返回 ``blocked``：
      · ``True``  = 这条教训带可执行拦截条件，规划应改走其他做法；
      · ``False`` = 可拦但当前教训没有具体替代方案（``warned=True``，只提示）；
      · 都没有命中时 ``blocked=False, warned=False``。

    **注意**：这里只记 ``blocked_count``，不记 ``recurrences``。复发率统计的是
    「提醒之后同类错误还真的又发生了」，由 ``record_tool_failure`` /
    ``record_goal_abort`` 在写盘时累加。
    """
    fp = fp or (fingerprint("tool_exec", tool, args) if (tool or args) else {})
    if not fp:
        return {"blocked": False, "warned": False, "lesson_id": "",
                "text": "", "action": ""}
    with _LOCK:
        d = load()
        l = _find_active(d["lessons"], fp.get("scenario_key"))
        if l is None:
            return {"blocked": False, "warned": False, "lesson_id": "",
                    "text": "", "action": ""}
        l["hits"] = int(l.get("hits") or 0) + 1
        l["last_hit"] = _now()
        guard = l.get("guard") or {}
        blockable = bool(guard.get("blockable"))
        if blockable:
            l["blocked_count"] = int(l.get("blocked_count") or 0) + 1
        save(d)
    lfp = l.get("fingerprint") or {}
    scene = "%s / %s / %s" % (lfp.get("task_type") or "",
                              lfp.get("tool") or "-",
                              str(lfp.get("arg_signature") or "-")[:60])
    if blockable:
        text = _msg("lesson.guard.blocked", _zh("lesson.guard.blocked"),
                    fix=_render_fix(l)[:120], scene=scene)
    else:
        text = _msg("lesson.guard.warn", _zh("lesson.guard.warn"),
                    error=str(l.get("error_class") or "error"),
                    fix=_render_fix(l)[:120])
    return {"blocked": bool(blockable), "warned": True,
            "lesson_id": l.get("id"), "text": text,
            "action": str((l.get("guard") or {}).get("action") or "warn")}


def injection_cost(query: str = "", fp: dict = None, top_n: int = TOPN_DEFAULT,
                   baseline_prompt: str = "", scope=None) -> dict:
    """实测「注入 vs 不注入」的 prompt 字节差与近似 token 数。

    ``baseline_prompt`` 传当前任务的真实 prompt（或它的字节数对应的文本）；
    返回值里的 ``delta_bytes`` 就是本步注入的净成本。
    """
    r = recall(query=query, fp=fp, top_n=top_n, scope=scope,
               record_hits=False)
    base = len(str(baseline_prompt or "").encode("utf-8"))
    delta = int(r.get("bytes") or 0)
    out = {
        "baseline_bytes": base,
        "injected_bytes": base + delta,
        "delta_bytes": delta,
        "approx_tokens": (delta + 3) // 4,
        "lesson_ids": r.get("ids") or [],
        "text": r.get("text") or "",
    }
    out["line"] = _msg("lesson.cost.line", _zh("lesson.cost.line"),
                       base=out["baseline_bytes"], inj=out["injected_bytes"],
                       delta=out["delta_bytes"], tokens=out["approx_tokens"])
    return out


# ── 度量 ──────────────────────────────────────────────────────
def metrics(limit: int = 20) -> dict:
    """命中 / 采纳 / 同类错误复发率。

    复发率定义（写死，避免口径漂移）：

        recurrence_rate = recurrences / max(1, hits + recurrences)

    分母是「这条教训被带到过上下文次数（hits）+ 提醒之后仍然复发的次数」。
    从未命中、也从未复发时为 0；提醒过 3 次仍复发 1 次为 1/(3+1)=0.25。
    """
    d = load()
    rows = []
    for l in d.get("lessons") or []:
        hits = int(l.get("hits") or 0)
        rec = int(l.get("recurrences") or 0)
        denom = max(1, hits + rec)
        lfp = l.get("fingerprint") or {}
        rows.append({
            "id": l.get("id"),
            "status": l.get("status") or "active",
            "kind": str((l.get("source") or {}).get("origin") or ""),
            "error_class": l.get("error_class"),
            "task_type": lfp.get("task_type"),
            "tool": lfp.get("tool"),
            "hits": hits,
            "adopted": int(l.get("adopted") or 0),
            "recurrences": rec,
            "blocked": int(l.get("blocked_count") or 0),
            "recurrence_rate": round(rec / float(denom), 4),
        })
    rows.sort(key=lambda r: (r["hits"] + r["adopted"], -r["recurrences"]),
              reverse=True)
    return {
        "count": len(rows),
        "active": sum(1 for r in rows if r["status"] == "active"),
        "bytes": _size_bytes(d),
        "max_lessons": MAX_LESSONS,
        "max_bytes": MAX_BYTES,
        "totals": {
            "hits": sum(r["hits"] for r in rows),
            "adopted": sum(r["adopted"] for r in rows),
            "recurrences": sum(r["recurrences"] for r in rows),
            "blocked": sum(r["blocked"] for r in rows),
        },
        "lessons": rows[:_top_n(limit, 20)],
    }


def list_evicted(limit: int = 0) -> list:
    """读淘汰审计（供核对「被淘汰的教训去了哪里」）；坏行跳过，不抛。"""
    out = []
    try:
        with open(_evicted_path(), "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    out.append(json.loads(line))
                except Exception:                               # noqa: BLE001
                    continue
    except FileNotFoundError:
        return []
    except Exception as _e:                                     # noqa: BLE001
        _qnote(_e, "core/lessons:list-evicted")
        return out
    if limit and limit > 0:
        return out[-int(limit):]
    return out


# ── 失败教训库：实现在 ``core/lesson_failures.py``，此处只做 re-export ──
# 调用路径（``L.record`` / ``L.lookup`` / ``L.feedback`` 等）零改动：
# 本模块只再导出名字，不复制实现。依赖方向单一（lessons -> lesson_failures），
# 新模块在函数体内按需取本模块的共享基础设施，不在顶层反向 import。
from .lesson_failures import (  # noqa: E402,F401  兼容 ``lessons.<name>`` 旧调用路径
    FAILURE_HALF_LIFE_DAYS,
    FAILURE_INEFFECTIVE_FLOOR,
    FAILURE_WEIGHT_FLOOR,
    _ANSI_RE,
    _DATE_RE,
    _FAIL_LOCK,
    _HEX_RE,
    _ISO_RE,
    _POSIXPATH_RE,
    _SCOPE_RANK,
    _SELF_CHECK_SAMPLES,
    _TIME_RE,
    _UUID_RE,
    _WINPATH_RE,
    _failure_score,
    _merge_failure,
    _new_failure,
    _save_failures,
    failure_fingerprint,
    failures_path,
    feedback,
    lesson_weight,
    load_failures,
    lookup,
    normalize_error,
    record,
    self_check,
)

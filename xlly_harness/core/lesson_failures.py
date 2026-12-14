# -*- coding: utf-8 -*-
"""失败教训库（L17，2026-11-10）：按「工具名 + 错误类别 + 归一化错误串」沉淀失败。

本模块由 ``core/lessons.py`` 拆出，只承载失败教训库这一段职责：
指纹归一化（``normalize_error`` / ``failure_fingerprint``）、读写
（``load_failures`` / ``failures_path``）、三接口（``record`` / ``lookup`` /
``feedback``）与自检 ``self_check``。场景教训（按场景指纹召回、带淘汰配额）
仍在 ``lessons.py``，两类问题各管一库、互不挤占淘汰配额。

依赖方向是**单向**的 ``lessons -> lesson_failures``：本模块在函数体内按需向
``lessons`` 取共享基础设施（``path`` / ``_now`` / ``_quarantine`` /
``_NUM_RE`` / ``classify_tool_error`` / ``_top_n``），模块级不反向 import。
原因：``lessons`` 在文末对本模块做 re-export，若本模块顶层再 import
``lessons``，任何先导入本模块的调用方都会撞上半初始化的 ``lessons``。

行数对账（2026-11-10）：拆分前 ``core/lessons.py`` 1221 行；拆分提交
``f0b53d4a`` 时是 ``lessons.py`` 1040 + 本文件 262 = 1302 行，**净增 81 行**。
增量是 re-export、docstring 与函数体内按需 import 的胶水——职责拆分不等于
瘦身。此后追加的说明/债务注释会让本文件继续小幅增长，当前行数以
``code_budget_test`` 实测为准，别把上面的数当现值。

【冻结·2026-11-10】``lessons.py`` 自拆分后固定在 1040 行（余量 160），此后
**不再接受任何新增内容**：失败教训相关的新能力落本文件，其他新职责落新模块；
需要改动 ``lessons.py`` 时先问「能不能放进已有模块或新建模块」。
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import time

from ..quiet import note as _qnote

# ── 失败教训库（L17，2026-11-10）──────────────────────────────
# 指纹=工具名+错误类别+归一化错误串；衰减只降权不删除：半衰期 90 天、下限 0.15；
# feedback 判无效每次 ×0.5、下限 0.02；范围只升不降 tool<task<global。

FAILURE_HALF_LIFE_DAYS, FAILURE_WEIGHT_FLOOR, FAILURE_INEFFECTIVE_FLOOR = 90.0, 0.15, 0.02
_SCOPE_RANK = {"tool": 1, "task": 2, "global": 3}
_FAIL_LOCK = threading.RLock()
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_ISO_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?\b")
_DATE_RE = re.compile(r"\b\d{4}[-/]\d{1,2}[-/]\d{1,2}\b")
_TIME_RE = re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d+)?\b")
_UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
_HEX_RE = re.compile(r"\b(?:0x)?[0-9a-f]{8,}\b")
_WINPATH_RE = re.compile(r"\b[A-Za-z]:\\(?:[^\\\s'\"<>|]+\\?)+")
_POSIXPATH_RE = re.compile(r"(?<![\w<])/(?:[^\s/'\"<>|]+/)+[^\s/'\"<>|]*")


def failures_path() -> str:
    """失败教训库路径（独立文件，不与场景教训挤淘汰配额）。"""
    from .lessons import path as _path

    return os.environ.get("XLLY_FAILURE_LESSONS_FILE") or os.path.join(
        os.path.dirname(_path()) or ".", "lessons_failures.json")


def normalize_error(text) -> str:
    """抹掉时间戳/路径/随机 id/数字；幂等，保证同错同指纹。"""
    from .lessons import _NUM_RE

    s = _ANSI_RE.sub("", str(text or "")).lower()
    for rx, rep in ((_UUID_RE, "<id>"), (_ISO_RE, "<time>"), (_DATE_RE, "<date>"), (_TIME_RE, "<time>"),
                    (_WINPATH_RE, "<path>"), (_POSIXPATH_RE, "<path>"), (_HEX_RE, "<id>"), (_NUM_RE, "<n>")):
        s = rx.sub(rep, s)
    return re.sub(r"\s+", " ", s).strip()[:400]


def failure_fingerprint(tool: str = "", error: str = "", category: str = "") -> str:
    """失败指纹 = 工具名 + 错误类别 + 归一化错误串（sha1 前 20 位）。"""
    from .lessons import classify_tool_error

    cat = str(category or classify_tool_error(error)).strip().lower()
    raw = "v1|%s|%s|%s" % (str(tool or "").strip().lower(), cat, normalize_error(error))
    return "fp:" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def _new_failure(fp, tool, cat, symptom, root_cause, correction, scope, task_id, now):
    return {"fingerprint": fp, "tool": str(tool or ""), "category": str(cat or "unknown"), "symptom": str(symptom or ""), "root_cause": str(root_cause or ""),
            "correction": str(correction or ""), "scope": scope, "hits": 1, "adopted": 0, "ineffective": 0, "base_weight": 1.0, "source_task": str(task_id or ""),
            "created": now, "last_hit": now, "updated": now}


def _merge_failure(rows: list, entry: dict):
    """同指纹去重：命中 +1；范围只升不降（tool<task<global），降级请求被拒绝。"""
    for r in rows:
        if r.get("fingerprint") == entry["fingerprint"]:
            r["hits"] = int(r.get("hits") or 0) + 1
            r["last_hit"], r["updated"] = entry["last_hit"], entry["updated"]
            for k in ("symptom", "root_cause", "correction", "source_task"):
                if entry.get(k):
                    r[k] = entry[k]
            a, b = _SCOPE_RANK.get(entry["scope"], 0), _SCOPE_RANK.get(r.get("scope"), 0)
            r["scope"] = entry["scope"] if a > b else r.get("scope")
            return r, True, ("upgraded" if a > b else "downgrade-refused" if a < b else "unchanged")
    rows.append(entry)
    return entry, False, "new"


def load_failures() -> dict:
    """读库：不存在返回空库；解析/结构失败先留档原文件再返回空库。"""
    from .lessons import _quarantine

    p = failures_path()
    if not os.path.exists(p):
        return {"version": 1, "lessons": []}
    try:
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict) or not isinstance(d.get("lessons"), list):
            raise ValueError("schema: 顶层必须是含 lessons 列表的对象")
        return d
    except Exception as e:                                      # noqa: BLE001
        _quarantine(p, e)
        return {"version": 1, "lessons": []}


# 【债务登记·2026-11-10 L18】写失败目前只记 quiet note，不主动抛给调用方：
# ``record`` / ``feedback`` 已把 ``(ok, why)`` 透出为 ``saved`` / ``ok``，主要
# 调用方能看到；``lookup`` 的命中计数写盘是尽力而为，忽略返回值。等真有调用方
# 必须感知写败（例如需要重试或报错）时，再把 ``_save_failures`` 提升到接口层。
def _save_failures(d: dict):
    try:
        from ..utils import io as _uio
        ok, why = _uio.save_json(failures_path(), d, backup=False)
    except Exception as e:                                      # noqa: BLE001
        return False, "%s: %s" % (type(e).__name__, e)
    if not ok:
        _qnote(RuntimeError("失败教训库写入失败：%s" % why),
               "core/lesson_failures:save-failures")
    return ok, why


def record(fingerprint: str = "", *, tool: str = "", error: str = "", category: str = "",
           symptom: str = "", root_cause: str = "", correction: str = "",
           scope: str = "task", task_id: str = "", now: str = "") -> dict:
    """写一条失败教训；同指纹重复出现时命中次数 +1 而不是新增一条。"""
    from .lessons import _now, classify_tool_error

    scope = str(scope or "task").strip().lower()
    if scope not in ("tool", "task", "global"):
        return {"recorded": False, "saved": False, "why": "bad-scope: %s" % scope, "fingerprint": str(fingerprint or "")}
    fp = str(fingerprint or "").strip() or failure_fingerprint(tool, error, category)
    entry = _new_failure(fp, tool, category or classify_tool_error(error),
                         symptom, root_cause, correction, scope, task_id, now or _now())
    with _FAIL_LOCK:
        d = load_failures()
        row, dup, act = _merge_failure(d["lessons"], entry)
        ok, why = _save_failures(d)
    return {"recorded": not dup, "deduped": dup, "fingerprint": fp, "id": fp,
            "hits": int(row.get("hits") or 0), "total": len(d["lessons"]),
            "scope": row.get("scope"), "scope_action": act,
            "saved": bool(ok), "why": why, "lesson": row}


def _failure_score(row: dict, fp: str, tool: str, cat: str, norm: str) -> float:
    """相关度：精确指纹 > 同错误串 > 同工具/同类别。"""
    if fp and row.get("fingerprint") == fp:
        return 10.0
    s = 2.0 * bool(tool and str(row.get("tool") or "") == tool) + 1.5 * bool(cat and str(row.get("category") or "") == cat)
    rs = normalize_error(str(row.get("symptom") or ""))
    return s + (4.0 if norm and rs and min(len(norm), len(rs)) >= 8
                and (norm in rs or rs in norm) else 0.0)


def lesson_weight(row: dict, now: str = "") -> float:
    """权重 = 基础权重 × 时间衰减；长期未命中降权但不归零、不删除。

    两处夹取不互相覆盖：feedback 夹 ``base_weight``（≥0.02），本函数夹**最终输出**（≥0.02）；
    时间下限 0.15 × base 下限可能 <0.02，最终夹取兜底，任何序列结果都在 [0.02, 1.0]。
    """
    from .lessons import _now

    base = float(row.get("base_weight") or 1.0)
    anchor = str(row.get("last_hit") or row.get("created") or "")
    try:
        age = (time.mktime(time.strptime((now or _now())[:19], "%Y-%m-%dT%H:%M:%S"))
               - time.mktime(time.strptime(anchor[:19], "%Y-%m-%dT%H:%M:%S"))) / 86400.0
    except Exception:                                           # noqa: BLE001
        return round(max(FAILURE_INEFFECTIVE_FLOOR, min(1.0, base)), 6)
    dec = max(FAILURE_WEIGHT_FLOOR, 0.5 ** (max(0.0, age) / FAILURE_HALF_LIFE_DAYS))
    return round(max(FAILURE_INEFFECTIVE_FLOOR, base * dec), 6)


def lookup(fingerprint: str = "", *, tool: str = "", error: str = "", category: str = "",
           top_n: int = 3, scope=None, now: str = "", record_hits: bool = True) -> dict:
    """动作执行前按指纹检索；按「相关度 × 命中次数 × 衰减权重」排序。"""
    from .lessons import _now, _top_n, classify_tool_error

    fp = str(fingerprint or "").strip()
    cat = category or (classify_tool_error(error) if error else "")
    norm = normalize_error(error) if error else ""
    allowed = None if not scope else ({scope} if isinstance(scope, str) else set(scope))
    with _FAIL_LOCK:
        d = load_failures()
        rows = [r for r in d["lessons"] if allowed is None or str(r.get("scope") or "task") in allowed]
        scored = []
        for r in rows:
            rel = 1.0 if not (fp or tool or cat or norm) else _failure_score(
                r, fp, tool, cat, norm)
            if rel > 0:
                scored.append((rel * (1.0 + math.log1p(int(r.get("hits") or 0))) * lesson_weight(r, now), r))
        scored.sort(key=lambda x: (-x[0], str(x[1].get("fingerprint") or "")))
        picked = scored[:_top_n(top_n, 3)]
        ids = [r.get("fingerprint") for _s, r in picked]
        if record_hits and ids:
            stamp = now or _now()
            for _s, r in picked:
                r["hits"] = int(r.get("hits") or 0) + 1
                r["last_hit"] = stamp
            _save_failures(d)
    return {"ids": ids, "lessons": [r for _s, r in picked], "count": len(picked)}


def feedback(fingerprint: str = "", *, worked=None, now: str = "") -> dict:
    """引用后回填：有效升权；无效每次 ×0.5 降权（更狠但仍保留）。

    ``worked=None`` 是「不知道效果」这一态，**不是**「无效」：不知道就不写
    计数、不动权重，只回 ``ok=False``。以前 None 落进 else 被当成无效，
    一次未知反馈就永久砍掉一半权重（不可逆）。
    """
    from .lessons import _now

    fp = str(fingerprint or "").strip()
    if worked is None:
        return {"ok": False, "why": "no-signal: worked 必须是 True/False",
                "fingerprint": fp}
    with _FAIL_LOCK:
        d = load_failures()
        for r in d["lessons"]:
            if str(r.get("fingerprint")) != fp:
                continue
            base = float(r.get("base_weight") or 1.0)
            if worked:
                r["adopted"] = int(r.get("adopted") or 0) + 1
                r["base_weight"] = min(1.0, base * 1.25)
            else:
                r["ineffective"] = int(r.get("ineffective") or 0) + 1
                r["base_weight"] = max(FAILURE_INEFFECTIVE_FLOOR, base * 0.5)
            r["last_feedback"] = r["updated"] = now or _now()
            ok, why = _save_failures(d)
            return {"ok": bool(ok), "why": why, "fingerprint": fp,
                    "adopted": int(r.get("adopted") or 0), "ineffective": int(r.get("ineffective") or 0),
                    "base_weight": round(float(r.get("base_weight") or 1.0), 6), "weight": lesson_weight(r, now)}
    return {"ok": False, "why": "not-found", "fingerprint": fp}


_SELF_CHECK_SAMPLES = ("Error at 2026-11-10T12:34:56 in /home/u/proj/a.py after 30s",
                       "TimeoutError: C:\\work\\x.py took 45s (id=7f3a9c2b)", "Traceback (most recent call last): line 42")


def self_check() -> dict:
    """三条自检：非空库可命中、归一化幂等、去重真去重。"""
    from .lessons import _now

    rows = load_failures().get("lessons") or []
    idx = True
    if rows:
        probe = str(rows[0].get("fingerprint") or "")
        idx = probe in lookup(fingerprint=probe, record_hits=False)["ids"]
    idem = all(normalize_error(normalize_error(s)) == normalize_error(s) for s in _SELF_CHECK_SAMPLES)
    probe_rows = json.loads(json.dumps(rows))
    entry = _new_failure("self:probe", "t", "probe", "", "", "", "task", "", _now())
    _merge_failure(probe_rows, entry)
    n1 = len(probe_rows)
    _merge_failure(probe_rows, dict(entry))
    dedupe = len(probe_rows) == n1 and int(probe_rows[-1].get("hits")) == 2
    checks = {"index": bool(idx), "normalize_idempotent": bool(idem), "dedupe": bool(dedupe),
              "library_size": len(rows)}
    checks["ok"] = all(checks[k] for k in ("index", "normalize_idempotent", "dedupe"))
    return checks

# -*- coding: utf-8 -*-
"""教训库检索索引：按失败特征召回历史教训（只读，不写盘）。

[2026-11-10 新增] 任务诉求：「按失败特征（错误码、工具名、关键字）召回历史教训，
给出命中得分与命中的特征项；召回为空时返回空列表 + reason，不许拿『最像的一条』凑数」。

定位与边界
----------
本模块只做**检索**：读 ``core/lessons.py`` 的两个既有库
（``lessons.load()`` 场景教训 + ``lessons.load_failures()`` 失败教训），
在内存里建零依赖倒排索引。**不写盘、不改字段、不调** ``record`` /
``invalidate`` / ``mark_hit``；命中计数、衰减、淘汰仍归 ``lessons.py`` 管，
这里不重复实现，避免同一个数字两套口径。

与 ``lessons.recall()`` 的分工（两份能力不互相替代）：

  · ``lessons.recall`` 按**场景指纹**（task_type|tool|arg_digest）精确召回，
    参数几乎一致才命中，回答「这一步上次怎么错的」；
  · 本模块按**可分离特征**召回，参数变了（换目录、换行号、换端口）仍能命中，
    回答「这个工具在这个错误码上出过什么事、当时怎么改的」。
    指纹优先、特征兜底，两者互补。

特征与打分
----------
四类特征，键形如 ``code:enoent`` / ``tool:run_shell`` / ``cat:timeout`` /
``kw:pytest``。得分 = Σ(特征权重 × idf)，``idf = log(1 + N/(1+df))``：

  · 权重：错误码 3.0 > 工具名 2.0 > 错误类别 1.5 > 关键字 1.0；
  · 同一文档的同一特征只计一次（长文本不能靠重复词刷分）；
  · 排序先按分数降序，再按文档 id 升序，保证同样输入同样输出。

召回为空的行为（硬约束，写在代码里而不是注释里）
------------------------------------------------
返回 ``{"hits": [], "reason": <code>, "message": <文案>, ...}``，**不返回任何
近似项**。三种 reason：

  · ``empty_index`` —— 索引里没有任何文档（库为空 / 全被过滤）；
  · ``no_feature``  —— 查询里没有可识别特征（空串、纯停用词）；
  · ``no_match``    —— 有特征但一条没命中；``min_score`` 把命中全过滤掉时
    也归这里，被过滤的 id 放进 ``dropped`` 供核对（不静默吞）。

对 ``core/lessons.py`` 结构的观察（只读，不改它，也不替它补字段）
----------------------------------------------------------------
1. **失败教训没有 ``status`` / ``expires``** → 索引侧无法区分「被判失效」的失败
   教训（目前 ``feedback`` 只降权不置失效，语义上暂时无害）。若将来要支持失效，
   需要新增 ``status``（原因：可检索性判据必须与场景教训共用同一把尺，不能靠
   ``base_weight`` 猜）。
2. **失败教训没有 ``error_code``** → 错误码只能从 ``symptom`` 正则抽取，罕见
   格式会漏。若新增 ``error_code``（原因：错误码是强特征，正则覆盖不了全部
   方言），召回精度可再提一档。
3. **失败教训没有 ``tags`` / ``keywords``** → 关键字从自由文本切词，长文本会
   稀释特征。若新增 ``tags``（原因：人工标签比切词稳定），可只索引标签并保留
   ``symptom`` 兜底。
4. **场景教训的 ``source.error`` 被截到 200 字符**（``record_tool_failure``）→
   错误码若落在截断之后会丢；索引侧无法补救，这里如实记为已知损失。
5. 场景教训有 ``status`` / ``expires``、失败教训没有 → 两个库的可检索性口径
   天然不对称；本模块对两个库都调用 ``lessons.is_active``（缺字段按 active），
   不擅自替 ``lessons.py`` 补字段。

国际化
------
模块只返回数据 + ``reason`` 码；唯一用户可见文本是 ``reason_text()`` 的提示语，
走 ``i18n.t``，未合并 key 时回落 zh（与 ``lessons._msg`` 同一套过渡写法）。
本批只交词条块，不改语种文件。
"""
from __future__ import annotations

import copy
import math
import os
import re
import threading
from datetime import datetime

from ..quiet import note as _qnote

__all__ = [
    "FEATURE_KINDS", "FEATURE_WEIGHTS", "REASONS", "TOPN_DEFAULT",
    "build_index", "extract_codes", "extract_keywords", "get_index",
    "query_features", "reason_text", "recall", "recall_from_stores",
]

FEATURE_WEIGHTS = {"code": 3.0, "tool": 2.0, "cat": 1.5, "kw": 1.0}
FEATURE_KINDS = tuple(FEATURE_WEIGHTS)
REASONS = ("empty_index", "no_feature", "no_match")
TOPN_DEFAULT = 3
MAX_CODES_PER_DOC = 12
MAX_KEYWORDS_PER_DOC = 48
MAX_QUERY_KEYWORDS = 12

_CACHE_LOCK = threading.RLock()
_CACHE = {"sig": None, "index": None}
_MSG_CACHE = {}

# ── 错误码抽取 ────────────────────────────────────────────────
# 只收「有明确词形」的错误码，不把裸 4xx/5xx 数字当错误码（那会把端口号、行号、
# 版本号全吸进来）。``E*`` 用常见 POSIX 码白名单，避免把 "EXIT"/"ERROR" 误吃。
_E_CODES = (
    "ENOENT", "EACCES", "EPERM", "EISDIR", "ENOTDIR", "EEXIST",
    "ECONNREFUSED", "ECONNRESET", "ETIMEDOUT", "EPIPE", "EAGAIN",
    "EINVAL", "EBUSY", "ENOSPC", "ENAMETOOLONG", "EADDRINUSE", "EROFS",
    "EMFILE", "ENOMEM", "ENOTEMPTY", "EXDEV",
)
_CODE_SPECS = (
    ("posix", re.compile(r"\b(?:%s)\b" % "|".join(_E_CODES)),
     lambda m: m.group(0).lower()),
    ("winerror", re.compile(r"\bwin(?:dows)?[ _-]?error[ :=#]*(\d+)\b", re.I),
     lambda m: "winerror-%s" % m.group(1)),
    ("errno", re.compile(r"\berrno[ :=#]*(\d+)\b", re.I),
     lambda m: "errno-%s" % m.group(1)),
    ("http", re.compile(r"\bhttp[ /_-]*(?:status[ :=#]*)?([1-5]\d{2})\b", re.I),
     lambda m: "http-%s" % m.group(1)),
    ("exit", re.compile(r"\bexit(?:[ _-]?code)?[ :=#]*(\d{1,3})\b", re.I),
     lambda m: "exit-%s" % m.group(1)),
    ("signal", re.compile(r"\bsig(?:kill|term|int|segv|pipe|abrt|quit|hup|stop)\b",
                          re.I), lambda m: m.group(0).lower()),
)

# ── 关键字切词 ────────────────────────────────────────────────
# 与 lessons._tokens 同口径（英文按词、中文按二元组），但**不复用私有符号**：
# 索引的特征词表一旦跟着别人的私有切词漂移，历史特征会整批失配。
_LATIN_RE = re.compile(r"[a-z][a-z0-9_]{2,}")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_STOP_LATIN = frozenset("""
the and for with that this from have has was were are not but you your all can
will than then them they there here into out off over under again also just only
very more most some such any each other same one two use used using get gets got
error errors failed failure true false none null self
""".split())
_STOP_CJK = frozenset("""
我们 你们 他们 这个 那个 这些 那些 一个 两个 三个 但是 因为 所以 如果 然后
就是 不是 没有 可以 需要 已经 还是 以及 或者 其中 其他 这样 那样 这种 那种
时候 现在 之前 之后 出现 导致 问题 情况 方式 通过 进行 使用 要求 应该 必须
可能 直接 全部 每次 一条 一条 并且 而且 由于 属于 对于 关于 里面 上面 下面
""".split())


def extract_codes(text) -> list:
    """从错误文本里抽错误码（去重、按模式顺序稳定）。"""
    s = str(text or "")
    out, seen = [], set()
    for _name, rx, fmt in _CODE_SPECS:
        for m in rx.finditer(s):
            v = fmt(m)
            if v not in seen:
                seen.add(v)
                out.append(v)
            if len(out) >= MAX_CODES_PER_DOC:
                return out
    return out


def extract_keywords(text, limit: int = MAX_KEYWORDS_PER_DOC) -> list:
    """抽关键字特征：英文/数字按词（≥3 字符），中文按二元组；去停用词、去重。"""
    s = str(text or "").lower()
    words = [w for w in _LATIN_RE.findall(s) if w not in _STOP_LATIN]
    cjk = _CJK_RE.findall(s)
    grams = ["".join(cjk[i:i + 2]) for i in range(len(cjk) - 1)]
    grams = [g for g in grams if g not in _STOP_CJK]
    out, seen = [], set()
    for w in words + grams:
        if w in seen:
            continue
        seen.add(w)
        out.append(w)
        if limit and len(out) >= int(limit):
            break
    return out


# ── 文案（key 未合并前回落 zh；本批只交词条块） ──────────────
_ZH = {
    "lesson.index.reason.empty_index":
        "教训索引为空：库里还没有可检索的历史教训。",
    "lesson.index.reason.no_feature":
        "查询里没有可识别的失败特征（错误码/工具名/关键字），未召回。",
    "lesson.index.reason.no_match":
        "没有命中任何历史教训，未召回；不做近似凑数。",
}


def _msg(key: str, default_zh: str) -> str:
    """取文案：已合并 key 走 ``i18n.t``，未合并回落 zh；只探测一次。"""
    known = _MSG_CACHE.get(key)
    if known is None:
        try:
            from ..i18n import t as _t
            val = _t(key)
            if val and val != key:
                _MSG_CACHE[key] = True
                return val
            _MSG_CACHE[key] = False
        except Exception as _e:                                 # noqa: BLE001
            _qnote(_e, "core/lesson_index:msg-probe")
            return default_zh
    elif known:
        try:
            from ..i18n import t as _t
            val = _t(key)
            if val and val != key:
                return val
        except Exception as _e:                                 # noqa: BLE001
            _qnote(_e, "core/lesson_index:msg")
    return default_zh


def reason_text(reason) -> str:
    """把 reason 码翻成当前语言提示语；未知码原样返回（不编造文案）。"""
    code = str(reason or "")
    key = "lesson.index.reason." + code
    return _msg(key, _ZH.get(key, code))


# ── 文档特征 ──────────────────────────────────────────────────
def _features(tool: str = "", category: str = "", body: str = "") -> list:
    """把 (工具, 类别, 文本) 展开成去重后的特征键列表。"""
    out, seen = [], set()

    def add(f):
        if f and f not in seen:
            seen.add(f)
            out.append(f)

    if tool:
        add("tool:" + tool)
    if category:
        add("cat:" + category)
    for c in extract_codes(body):
        add("code:" + c)
    for k in extract_keywords(body):
        add("kw:" + k)
    return out


def _slim(row: dict, fields: tuple) -> dict:
    """只留检索/展示需要的字段，并做浅拷贝（索引与库解耦，防调用方误改库）。"""
    return {k: copy.deepcopy(row.get(k)) for k in fields if k in row}


_FAILURE_FIELDS = ("fingerprint", "tool", "category", "symptom", "root_cause",
                   "correction", "scope", "created", "last_hit", "hits",
                   "adopted", "ineffective", "base_weight", "source_task")
_SCENARIO_FIELDS = ("id", "fingerprint", "error_class", "correction",
                    "correction_key", "correction_params", "verification",
                    "scope", "status", "created", "hits", "adopted", "source")


def _scenario_body(row: dict) -> str:
    fp = row.get("fingerprint") or {}
    parts = [str((row.get("source") or {}).get("error") or ""),
             str(row.get("correction") or ""),
             str(row.get("verification") or ""),
             str(fp.get("arg_signature") or "")]
    return " ".join(p for p in parts if p)


def _active(row: dict) -> bool:
    """可检索性判据复用 ``lessons.is_active``（只读），缺字段按 active。"""
    from . import lessons as _l
    try:
        return bool(_l.is_active(row))
    except Exception as _e:                                     # noqa: BLE001
        _qnote(_e, "core/lesson_index:active")
        return str(row.get("status") or "active").lower() == "active"


def _add_doc(docs: dict, postings: dict, doc_features: dict,
             doc_id: str, kind: str, row: dict, feats: list, skipped: dict):
    if doc_id in docs:
        skipped["duplicate"] += 1
        return
    docs[doc_id] = {"kind": kind, "row": row}
    doc_features[doc_id] = feats
    for f in feats:
        postings.setdefault(f, []).append(doc_id)


def _load_scenario():
    from . import lessons as _l
    try:
        return list(_l.load().get("lessons") or []), ""
    except Exception as e:                                      # noqa: BLE001
        _qnote(e, "core/lesson_index:load-scenario")
        return [], "scenario:%s: %s" % (type(e).__name__, e)


def _load_failures():
    from . import lessons as _l
    try:
        return list(_l.load_failures().get("lessons") or []), ""
    except Exception as e:                                      # noqa: BLE001
        _qnote(e, "core/lesson_index:load-failures")
        return [], "failures:%s: %s" % (type(e).__name__, e)


def _load_stores():
    rows, e1 = _load_scenario()
    failures, e2 = _load_failures()
    return rows, failures, [e for e in (e1, e2) if e]


def build_index(rows=None, failures=None, include_inactive: bool = False) -> dict:
    """从两个库的原始行建立倒排索引（纯内存，不写盘）。

    两个参数都给 ``None`` 时读 ``lessons.py`` 的现有库；只给一个时另一个按空库
    处理（便于测试与离线评测，不会偷偷去读盘）。
    """
    if rows is None and failures is None:
        rows, failures, load_errors = _load_stores()
    else:
        rows, failures, load_errors = list(rows or []), list(failures or []), []
    docs, postings, doc_features = {}, {}, {}
    skipped = {"inactive": 0, "no-id": 0, "duplicate": 0, "not-dict": 0}
    for row in rows:
        if not isinstance(row, dict):
            skipped["not-dict"] += 1
            continue
        if not include_inactive and not _active(row):
            skipped["inactive"] += 1
            continue
        doc_id = str(row.get("id") or "").strip()
        if not doc_id:
            skipped["no-id"] += 1
            continue
        fp = row.get("fingerprint") or {}
        tool = str(fp.get("tool") or "").strip().lower()
        if tool in ("", "-"):
            tool = ""
        cat = str(row.get("error_class") or "").strip().lower()
        feats = _features(tool, cat, _scenario_body(row))
        _add_doc(docs, postings, doc_features, doc_id, "scenario",
                 _slim(row, _SCENARIO_FIELDS), feats, skipped)
    for row in failures:
        if not isinstance(row, dict):
            skipped["not-dict"] += 1
            continue
        if not include_inactive and not _active(row):
            skipped["inactive"] += 1
            continue
        doc_id = str(row.get("fingerprint") or "").strip()
        if not doc_id:
            skipped["no-id"] += 1
            continue
        body = " ".join(str(row.get(k) or "") for k in
                        ("symptom", "root_cause", "correction"))
        feats = _features(str(row.get("tool") or "").strip().lower(),
                          str(row.get("category") or "").strip().lower(), body)
        _add_doc(docs, postings, doc_features, doc_id, "failure",
                 _slim(row, _FAILURE_FIELDS), feats, skipped)
    return {
        "built": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "docs": docs,
        "postings": postings,
        "doc_features": doc_features,
        "meta": {
            "docs": len(docs),
            "features": len(postings),
            "skipped": skipped,
            "include_inactive": bool(include_inactive),
            "load_errors": load_errors,
        },
    }


# ── 索引缓存（按两个库的 (路径, 大小, mtime_ns) 失效） ───────
def _stores_signature():
    from . import lessons as _l
    parts = []
    for p in (_l.path(), _l.failures_path()):
        try:
            st = os.stat(p)
            parts.append((p, int(st.st_size), int(st.st_mtime_ns)))
        except OSError as _e:
            _qnote(_e, "core/lesson_index:signature")
            parts.append((p, -1, -1))
    return tuple(parts)


def get_index(force: bool = False, include_inactive: bool = False) -> dict:
    """取（必要时重建）索引。文件没变就复用，避免每回合重建。

    返回的 dict 是**只读视图**：``recall`` 不会改它，调用方也不要改。
    """
    sig = (_stores_signature(), bool(include_inactive))
    with _CACHE_LOCK:
        cached = _CACHE["index"]
        if not force and cached is not None and _CACHE["sig"] == sig:
            return cached
        rows, failures, errors = _load_stores()
        idx = build_index(rows, failures, include_inactive=include_inactive)
        idx["meta"]["load_errors"] = errors
        _CACHE["sig"], _CACHE["index"] = sig, idx
        return idx


# ── 查询与召回 ────────────────────────────────────────────────
def query_features(features=None, tool: str = "", category: str = "",
                   error: str = "", text: str = "", keywords=None) -> list:
    """把调用方给的查询条件展开成特征键（顺序稳定、去重）。

    ``features`` 里的项可带类别前缀（``code:enoent``）；不带前缀的按关键字处理。
    ``error`` / ``text`` 会自动抽错误码、关键字，并在能明确分类时补一个
    ``cat:``（分类结果是兜底的 ``tool_error`` 时不补，避免「所有未知都互相命中」）。
    """
    out, seen = [], set()

    def add(raw):
        f = str(raw or "").strip().lower()
        if not f:
            return
        kind, sep, val = f.partition(":")
        if not sep or kind not in FEATURE_WEIGHTS or not val:
            f = "kw:" + f
        if f not in seen:
            seen.add(f)
            out.append(f)

    for f in features or ():
        add(f)
    if tool:
        add("tool:" + str(tool))
    if category:
        add("cat:" + str(category))
    body = ("%s %s" % (error or "", text or "")).strip()
    if body:
        for c in extract_codes(body):
            add("code:" + c)
        for k in extract_keywords(body, limit=MAX_QUERY_KEYWORDS):
            add("kw:" + k)
        if not category:
            from . import lessons as _l
            try:
                guessed = _l.classify_tool_error(body)
            except Exception as _e:                             # noqa: BLE001
                _qnote(_e, "core/lesson_index:classify")
                guessed = ""
            if guessed and guessed != "tool_error":
                add("cat:" + guessed)
    for k in keywords or ():
        add("kw:" + str(k))
    return out


def _feature_order(f: str):
    kind, _sep, val = f.partition(":")
    return (FEATURE_KINDS.index(kind) if kind in FEATURE_WEIGHTS else 99, val)


def recall(index: dict, tool: str = "", category: str = "", error: str = "",
           text: str = "", keywords=None, features=None,
           top_n: int = TOPN_DEFAULT, min_score: float = 0.0) -> dict:
    """按特征召回 Top-N 教训；命中项带 ``score`` 与 ``matched``（命中的特征键）。

    空结果一律 ``hits == []`` + ``reason``，不返回近似项。返回值结构：

        {"hits": [{"id", "kind", "score", "matched", "doc"}],
         "reason": "" | "empty_index" | "no_feature" | "no_match",
         "message": <reason 的当前语言文案，非空结果为空串>,
         "query": [<特征键>], "dropped": [<被 min_score 过滤的 id>],
         "index_docs": <索引文档数>}
    """
    feats = query_features(features, tool, category, error, text, keywords)
    out = {"hits": [], "reason": "", "message": "", "query": feats,
           "dropped": [], "index_docs": len(index.get("docs") or {})}
    if not out["index_docs"]:
        out["reason"] = "empty_index"
        out["message"] = reason_text("empty_index")
        return out
    if not feats:
        out["reason"] = "no_feature"
        out["message"] = reason_text("no_feature")
        return out
    postings = index.get("postings") or {}
    n_docs = out["index_docs"]
    scores, matched = {}, {}
    for f in feats:
        ids = postings.get(f) or ()
        if not ids:
            continue
        weight = FEATURE_WEIGHTS[f.partition(":")[0]]
        idf = math.log(1.0 + float(n_docs) / (1.0 + len(ids)))
        for doc_id in ids:
            scores[doc_id] = scores.get(doc_id, 0.0) + weight * idf
            matched.setdefault(doc_id, []).append(f)
    if not scores:
        out["reason"] = "no_match"
        out["message"] = reason_text("no_match")
        return out
    ranked = sorted(scores.items(), key=lambda kv: (-round(kv[1], 6), kv[0]))
    floor = float(min_score or 0.0)
    limit = max(1, int(top_n or TOPN_DEFAULT))
    for doc_id, raw in ranked:
        score = round(raw, 6)
        if score <= floor:
            out["dropped"].append(doc_id)
            continue
        if len(out["hits"]) >= limit:
            break
        doc = index["docs"][doc_id]
        out["hits"].append({
            "id": doc_id,
            "kind": doc.get("kind"),
            "score": score,
            "matched": sorted(matched.get(doc_id) or [], key=_feature_order),
            "doc": copy.deepcopy(doc.get("row") or {}),
        })
    if not out["hits"]:
        out["reason"] = "no_match"
        out["message"] = reason_text("no_match")
    return out


def recall_from_stores(top_n: int = TOPN_DEFAULT, min_score: float = 0.0,
                       include_inactive: bool = False, **query) -> dict:
    """便捷入口：取缓存索引 + 召回。``query`` 透传 ``recall`` 的条件参数。"""
    return recall(get_index(include_inactive=include_inactive),
                  top_n=top_n, min_score=min_score, **query)

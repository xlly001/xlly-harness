# -*- coding: utf-8 -*-
"""长记忆：按**本轮相关度**挑几条注入，不再每次全量发送。

[2026-10-25 用户要求「做长记忆模块，合理发送记忆而不是每次全量发送」]

此前两条注入路径都在「全量发送」：
  · `memory/layers.py::prompt_block()` —— 用户/项目/工作区三层各取 20 行、
    拼成一大段再 `text[:1200]` 硬截断：前面塞满就整段保留，后面的记忆
    永远进不了上下文（等于「先全发再砍尾」）；
  · `agent/prompt.py` 里的情节记忆注入是 `LIKE %关键词%`，命中即全条塞入。

本模块给出第三条路：**长记忆库 + 相关度检索 + 预算裁剪**。
  · 所有值得跨对话保留的事实按 scope 存进 SQLite（user/project/workspace/session）；
  · 每轮拿用户这次说的话去算分：IDF 加权关键词命中 × 时间衰减 × 访问加成；
  · 只把得分最高的 top 条拼进快照，整体硬上限 budget 字符，单条再截断；
  · 一条都没命中就返回空串 —— 一个字都不占 token。

零第三方依赖：sqlite3 / re / math / time 全是标准库。评分全程本地，不联网。
"""
from __future__ import annotations

import math
import os
import re
import sqlite3
import threading
import time
from contextlib import contextmanager

#: [2026-11-15 QUICK 提速] `transaction()` 的线程本地连接；无 `conn` = 不在事务内。
_LOCAL = threading.local()

#: 允许的层。层只影响注入时的标签与默认预算，不改变检索算法。
SCOPES = ("user", "project", "workspace", "session")

#: 注入时的中文标签
SCOPE_LABEL = {
    "user": "用户",
    "project": "项目",
    "workspace": "工作区",
    "session": "本会话",
}

#: 单条记忆在提示词里的最大字符（超了截断，免得一条长笔记吃光预算）
ENTRY_MAX_CHARS = 160

_SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    scope       TEXT NOT NULL,
    kind        TEXT NOT NULL DEFAULT 'fact',
    text        TEXT NOT NULL,
    tags        TEXT NOT NULL DEFAULT '',
    ts          REAL NOT NULL,
    accesses    INTEGER NOT NULL DEFAULT 0,
    last_access REAL NOT NULL DEFAULT 0,
    weight      REAL NOT NULL DEFAULT 1.0,
    workspace   TEXT,
    session     TEXT
);
CREATE INDEX IF NOT EXISTS idx_entries_scope ON entries(scope);
CREATE INDEX IF NOT EXISTS idx_entries_ts ON entries(ts);
CREATE UNIQUE INDEX IF NOT EXISTS idx_entries_dedupe ON entries(scope, text);
"""

#: [2026-10-31 用户「记忆库⊃工作区库⊃会话库」] 老库迁移：补 workspace/session
#: 两列（只 ADD COLUMN，不 DROP/不改列；旧数据留 NULL = 该层全局事实）。
_MIGRATE_COLUMNS = (("workspace", "TEXT"), ("session", "TEXT"))


def _migrate(c):
    """给老库补新列 + 新索引（幂等）。失败不抛：记忆读写不能被迁移卡死。"""
    try:
        have = {r[1] for r in c.execute("PRAGMA table_info(entries)")}
        for name, typ in _MIGRATE_COLUMNS:
            if name not in have:
                c.execute("ALTER TABLE entries ADD COLUMN %s %s" % (name, typ))
        c.execute("CREATE INDEX IF NOT EXISTS idx_entries_ws"
                  " ON entries(workspace)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_entries_sn"
                  " ON entries(session)")
    except sqlite3.Error:
        pass


def db_path():
    """长记忆库位置：跟 episodic.db 一样放在数据根下。"""
    try:
        from .. import config
        return os.path.join(str(config.ROOT_DIR), "longterm.db")
    except Exception:                                    # noqa: BLE001
        return os.path.join(os.getcwd(), "longterm.db")


@contextmanager
def _conn():
    """连接即上下文：**用完必须关**。

    [2026-10-25 实测] sqlite3 的连接上下文管理器只提交、不关闭；Windows 上
    文件句柄没释放时，删库/迁移会静默失败（测试里表现为「清了库还剩 49 条」）。

    [2026-11-15 QUICK 提速] 处于 `transaction()` 内时复用那一个连接、且不在此处
    提交 —— 否则一次评测连开 21 个连接、每个都要 executescript 建表脚本。
    """
    shared = getattr(_LOCAL, "conn", None)
    if shared is not None:
        yield shared
        return
    c = _open()
    try:
        yield c
        c.commit()
    finally:
        try:
            c.close()
        except sqlite3.Error:
            pass


def _open():
    """开一个连接并把 schema/迁移建好（建表脚本只在开连接时跑一次）。"""
    path = db_path()
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        try:
            os.makedirs(d, exist_ok=True)
        except OSError:
            pass
    c = sqlite3.connect(path, timeout=5)
    try:
        c.row_factory = sqlite3.Row
        c.executescript(_SCHEMA)
        _migrate(c)
    except sqlite3.Error:
        try:
            c.close()
        except sqlite3.Error:
            pass
        raise
    return c


@contextmanager
def transaction():
    """整段共用一个连接，退出时只提交一次（可嵌套，最外层生效）。

    崩溃语义（写清楚，不当 bug）：批内崩溃时这一批写入全部不可见（整批回滚），
    而不是「写一条可见一条」。调用方自己负责这个取舍；需要逐条持久化的对话
    写入不要套本事务。
    """
    shared = getattr(_LOCAL, "conn", None)
    if shared is not None:
        yield shared
        return
    c = _open()
    _LOCAL.conn = c
    ok = False
    try:
        yield c
        ok = True
    finally:
        _LOCAL.conn = None
        try:
            if ok:
                c.commit()
            else:
                c.rollback()
        except sqlite3.Error:
            pass
        try:
            c.close()
        except sqlite3.Error:
            pass


def _norm_scope(scope):
    s = str(scope or "").strip().lower()
    return s if s in SCOPES else "project"


# ── 关键词与打分 ─────────────────────────────────────────────────────
_ASCII_RE = re.compile(r"[A-Za-z0-9_]{2,}")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")

#: 停用词：这些词到处都是，命中它不代表相关
_STOP = frozenset("""
的 了 是 在 我 你 他 她 它 们 和 与 就 都 也 很 还 这 那 有 没 不 要 会 吧 啊 呢
the a an is are was were be to of and or in on for with that this it as at by
""".split())


def keywords(text, max_terms=40):
    """抽检索词：英文/数字整词 + 中文 2-gram（长片段优先）。

    中文没有空格，2-gram 是纯标准库能做到的、召回与误命中比较平衡的做法；
    2-gram 比单字更有区分度，比 3-gram 更不容易漏（「压测」也能命中「压测方案」）。
    """
    s = str(text or "")
    out, seen = [], set()
    for w in _ASCII_RE.findall(s):
        w = w.lower()
        if len(w) < 2 or w in _STOP or w in seen:
            continue
        seen.add(w)
        out.append(w)
    for run in _CJK_RE.findall(s):
        for n in (3, 2):
            for i in range(0, max(0, len(run) - n + 1)):
                frag = run[i:i + n]
                if frag in _STOP or frag in seen:
                    continue
                seen.add(frag)
                out.append(frag)
    return out[:max_terms]


def _entry_terms(text):
    return set(keywords(text, max_terms=200))


def _score(query_terms, doc_terms, df, total, ts, accesses, weight,
           half_life_days, extra_terms=None):
    """IDF 命中 × 时间衰减 × 访问加成 × 手写权重。

    [2026-11-03 检索质量] `extra_terms` 是查询扩展（同义词/纠错）来的词：
    命中照样加分，但按 0.7 降权，且**不进入分母**（分母仍是原始查询词数）——
    否则加同义词反而把所有分数稀释，排序会漂。
    """
    if not query_terms or not doc_terms:
        return 0.0
    hit = 0.0
    for t in query_terms:
        if t not in doc_terms:
            continue
        # 越少见的词越值钱；+1 平滑避免除零
        idf = math.log((total + 1.0) / (df.get(t, 0) + 1.0)) + 1.0
        hit += idf
    for t in (extra_terms or ()):
        if t in doc_terms and t not in query_terms:
            idf = math.log((total + 1.0) / (df.get(t, 0) + 1.0)) + 1.0
            hit += 0.7 * idf
    if hit <= 0:
        return 0.0
    # 归一化：命中词数占比，避免长笔记因为词多而无脑占优
    hit /= float(len(query_terms))
    age_days = max(0.0, (time.time() - float(ts or 0)) / 86400.0)
    decay = 0.5 ** (age_days / max(0.5, float(half_life_days or 30)))
    boost = 1.0 + 0.3 * math.log1p(max(0, int(accesses or 0)))
    return hit * decay * boost * max(0.05, float(weight or 1.0))


# ── 写 ───────────────────────────────────────────────────────────────
def remember(text, kind="fact", tags="", scope=None, weight=1.0,
             workspace=None, session=None):
    """存一条长记忆；同 scope 同文本只保留一条（更新 ts 与权重）。

    [2026-10-31 用户「记忆库⊃工作区库⊃会话库，AI 要能定向读到」] 新增
    ``workspace`` / ``session``：把条目挂到层级上（NULL = 该层全局事实）。
    这样按工作区/会话定向检索不用再靠字符串猜 scope。

    返回条目 id；文本为空返回 0（调用方不用特殊判断）。
    """
    t = " ".join(str(text or "").split()).strip()
    if not t:
        return 0
    sc = _norm_scope(scope)
    ws = (str(workspace).strip() if workspace else None) or None
    sn = (str(session).strip() if session else None) or None
    now = time.time()
    try:
        w = float(weight if weight is not None else 1.0)
    except (TypeError, ValueError):
        w = 1.0
    try:
        with _conn() as c:
            row = c.execute(
                "SELECT id FROM entries WHERE scope=? AND text=?",
                (sc, t)).fetchone()
            if row:
                c.execute(
                    "UPDATE entries SET ts=?, tags=?, kind=?,"
                    " weight=MAX(weight, ?),"
                    " workspace=COALESCE(?, workspace),"
                    " session=COALESCE(?, session)"
                    " WHERE id=?",
                    (now, str(tags or ""), str(kind or "fact"), w, ws, sn,
                     row["id"]))
                return int(row["id"])
            cur = c.execute(
                "INSERT INTO entries(scope, kind, text, tags, ts, weight,"
                " workspace, session) VALUES(?,?,?,?,?,?,?,?)",
                (sc, str(kind or "fact"), t, str(tags or ""), now, w, ws, sn))
            return int(cur.lastrowid or 0)
    except sqlite3.Error:
        return 0


def forget(entry_id):
    try:
        with _conn() as c:
            c.execute("DELETE FROM entries WHERE id=?", (int(entry_id),))
        return True
    except (sqlite3.Error, TypeError, ValueError):
        return False


# ── 读（检索） ─────────────────────────────────────────────────────
def recall(query, top=5, budget_chars=600, scope=None, half_life_days=30,
           workspace=None, session=None):
    """按相关度返回记忆条目（只返回真正命中的）。

    ``workspace`` / ``session``：按层级定向过滤（NULL 行 = 该层全局事实，
    定向查某个工作区/会话时**也带上**它，否则"用户级偏好"会读不到）。
    传 ``workspace=""``（空串）只查不挂工作区的条目。
    """
    terms = keywords(query)
    if not terms:
        return []
    # 查询扩展：同义词/缩写/英文纠错（命中降权，见 _score）
    extra = []
    try:
        from . import query_expand as _qe
        _base = set(terms)
        for _t in _qe.expand(query):
            for _k in keywords(_t, max_terms=12):
                if _k not in _base and _k not in extra:
                    extra.append(_k)
    except Exception:                                        # noqa: BLE001
        extra = []
    try:
        with _conn() as c:
            sql = ("SELECT id, scope, kind, text, tags, ts, accesses, weight,"
                   " workspace, session FROM entries")
            where, args = [], []
            if scope:
                where.append("scope=?")
                args.append(_norm_scope(scope))
            if workspace is not None:
                where.append("(workspace=? OR workspace IS NULL)")
                args.append(str(workspace))
            if session is not None:
                where.append("(session=? OR session IS NULL)")
                args.append(str(session))
            if where:
                sql += " WHERE " + " AND ".join(where)
            rows = c.execute(sql, tuple(args)).fetchall()
    except sqlite3.Error:
        return []
    if not rows:
        return []

    docs = []
    df = {}
    for r in rows:
        dt = _entry_terms(r["text"])
        docs.append((r, dt))
        for t in dt:
            df[t] = df.get(t, 0) + 1
    total = len(docs)

    scored = []
    for r, dt in docs:
        s = _score(terms, dt, df, total, r["ts"], r["accesses"], r["weight"],
                   half_life_days, extra_terms=extra)
        if s > 0:
            scored.append((s, r))
    if not scored:
        return []
    scored.sort(key=lambda x: (-x[0], -float(x[1]["ts"] or 0)))

    picked, used = [], 0
    for s, r in scored:
        if len(picked) >= max(1, int(top or 5)):
            break
        txt = str(r["text"] or "")
        cost = len(txt[:ENTRY_MAX_CHARS])
        if picked and used + cost > max(120, int(budget_chars or 600)):
            continue
        used += cost
        picked.append({
            "id": int(r["id"]), "scope": str(r["scope"]),
            "kind": str(r["kind"]), "text": txt,
            "score": round(float(s), 3), "ts": float(r["ts"] or 0),
            "accesses": int(r["accesses"] or 0),
            "workspace": (str(r["workspace"]) if r["workspace"] else ""),
            "session": (str(r["session"]) if r["session"] else ""),
        })
    # 常用的记得牢：命中就记一次访问
    if picked:
        try:
            with _conn() as c:
                c.executemany(
                    "UPDATE entries SET accesses=accesses+1, last_access=?"
                    " WHERE id=?", [(time.time(), p["id"]) for p in picked])
        except sqlite3.Error:
            pass
    return picked


def prompt_block(query, top=5, budget_chars=600, scope=None,
                 half_life_days=30):
    """把命中的记忆拼成一段注入文本：只含选中的几条，硬上限 budget_chars。

    没有命中时返回空串 —— 空串在提示词里就是「不加这一节」，零 token。
    """
    picked = recall(query, top=top, budget_chars=budget_chars, scope=scope,
                    half_life_days=half_life_days)
    if not picked:
        return ""
    head = ("\n## 长期记忆（按本轮相关度选，最多 %d 条；不是全量）\n"
            % max(1, int(top or 5)))
    lines, used = [], len(head)
    for p in picked:
        label = SCOPE_LABEL.get(p["scope"], p["scope"])
        body = " ".join(str(p["text"]).split())[:ENTRY_MAX_CHARS]
        line = "- [%s] %s（相关度 %.2f）" % (label, body, float(p["score"]))
        if used + len(line) + 1 > max(120, int(budget_chars or 600)):
            break
        lines.append(line)
        used += len(line) + 1
    if not lines:
        return ""
    return head + "\n".join(lines) + "\n"


def recall_lines(query, top=5):
    """CLI 用：人读的多行文本（带 id / 层 / 分数）。"""
    picked = recall(query, top=top, budget_chars=100000)
    if not picked:
        return ["（没有命中：%s）" % " ".join(str(query or "").split())[:60]]
    out = []
    for p in picked:
        out.append("#%d [%s/%s] %.2f  %s"
                   % (p["id"], SCOPE_LABEL.get(p["scope"], p["scope"]),
                      p["kind"], p["score"],
                      " ".join(p["text"].split())[:120]))
    return out


def stats():
    """各层条数 + 最近写入时间（/memory stats 用）。"""
    out = {"total": 0, "by_scope": {}, "last_ts": 0.0, "db": db_path()}
    try:
        with _conn() as c:
            for r in c.execute("SELECT scope, COUNT(*) n FROM entries"
                               " GROUP BY scope"):
                out["by_scope"][str(r["scope"])] = int(r["n"])
                out["total"] += int(r["n"])
            row = c.execute("SELECT MAX(ts) t FROM entries").fetchone()
            out["last_ts"] = float((row["t"] if row else 0) or 0)
    except sqlite3.Error:
        pass
    return out

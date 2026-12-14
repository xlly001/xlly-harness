"""情节记忆：带重要性 + 时间衰减的记忆。像人脑一样，经常用的记得牢，久不用的淡忘。"""
import sqlite3
import os
import time
import math
from ..storage import sqlite_conn
from datetime import datetime, timedelta
from .. import config


def _db():
    return os.path.join(config.ROOT_DIR, "episodic.db")


def init():
    with sqlite_conn.lock():
        conn = sqlite_conn.get(_db())
        conn.execute("""CREATE TABLE IF NOT EXISTS episodes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scope TEXT,
            summary TEXT,
            detail TEXT,
            importance REAL DEFAULT 0.5,
            accesses INTEGER DEFAULT 0,
            created TEXT,
            last_access TEXT,
            workspace TEXT,
            session TEXT
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_scope ON episodes(scope)")
        # [2026-10-31 用户「记忆库⊃工作区库⊃会话库」] 老库补 workspace/session
        # 两列（只 ADD COLUMN）；旧行留空 = 挂在旧 scope 上的往事，按 scope 取。
        have = {r[1] for r in conn.execute("PRAGMA table_info(episodes)")}
        for name in ("workspace", "session"):
            if name not in have:
                conn.execute("ALTER TABLE episodes ADD COLUMN %s TEXT" % name)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ep_ws ON episodes(workspace)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ep_sn ON episodes(session)")
        conn.commit()


def remember(summary, detail="", scope=None, importance=0.5,
             workspace=None, session=None):
    scope = scope or "global"
    now = datetime.now().isoformat()
    ws = (str(workspace).strip() if workspace else None) or None
    sn = (str(session).strip() if session else None) or None
    with sqlite_conn.lock():
        conn = sqlite_conn.get(_db())
        conn.execute(
            "INSERT INTO episodes (scope, summary, detail, importance,"
            " created, last_access, workspace, session)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (scope, summary, detail, float(importance), now, now, ws, sn))
        conn.commit()
    return True


def _decay_score(importance, accesses, last_access_iso):
    """时间衰减 + 访问提升。
    - 半衰期 7 天
    - 每次访问 +0.15 有效分
    """
    try:
        last = datetime.fromisoformat(last_access_iso)
    except Exception:
        last = datetime.now()
    days = (datetime.now() - last).total_seconds() / 86400.0
    decay = math.exp(-days / 7.0)
    boost = 1.0 + accesses * 0.15
    return importance * decay * boost


def recall(query, scope=None, limit=5, min_score=0.1,
           workspace=None, session=None):
    """搜索情节记忆，按衰减分排序。

    [2026-10-31] 支持按层级定向：workspace/session 过滤（同时带上该层挂
    NULL 的全局往事）。传空串只查不挂层的那部分。
    """
    with sqlite_conn.lock():
        conn = sqlite_conn.get(_db())
        where = ["(summary LIKE ? OR detail LIKE ?)"]
        args = [f"%{query}%", f"%{query}%"]
        if scope:
            where.append("scope=?")
            args.append(scope)
        if workspace is not None:
            where.append("(workspace=? OR workspace IS NULL)")
            args.append(str(workspace))
        if session is not None:
            where.append("(session=? OR session IS NULL)")
            args.append(str(session))
        cur = conn.execute(
            "SELECT id, scope, summary, detail, importance, accesses,"
            " last_access FROM episodes WHERE " + " AND ".join(where),
            tuple(args))
        rows = cur.fetchall()

    scored = []
    for r in rows:
        eid, sc, summ, det, imp, acc, last = r
        s = _decay_score(imp, acc, last)
        if s >= min_score:
            scored.append((s, eid, sc, summ, det))
    scored.sort(reverse=True)
    top = scored[:limit]

    if top:
        with sqlite_conn.lock():
            conn = sqlite_conn.get(_db())
            now = datetime.now().isoformat()
            for _, eid, *_ in top:
                conn.execute(
                    "UPDATE episodes SET accesses=accesses+1, last_access=? WHERE id=?",
                    (now, eid))
            conn.commit()

    return top


def recent(scope=None, limit=10, workspace=None, session=None):
    with sqlite_conn.lock():
        conn = sqlite_conn.get(_db())
        where, args = [], []
        if scope:
            where.append("scope=?")
            args.append(scope)
        if workspace is not None:
            where.append("(workspace=? OR workspace IS NULL)")
            args.append(str(workspace))
        if session is not None:
            where.append("(session=? OR session IS NULL)")
            args.append(str(session))
        sql = ("SELECT summary, importance, created FROM episodes "
               + ("WHERE " + " AND ".join(where) + " " if where else "")
               + "ORDER BY id DESC LIMIT ?")
        args.append(limit)
        cur = conn.execute(sql, tuple(args))
        return cur.fetchall()


def forget(eid):
    with sqlite_conn.lock():
        conn = sqlite_conn.get(_db())
        conn.execute("DELETE FROM episodes WHERE id=?", (eid,))
        conn.commit()


def prune(min_importance=0.05):
    """清掉衰减到极低分的记忆。"""
    with sqlite_conn.lock():
        conn = sqlite_conn.get(_db())
        cur = conn.execute("SELECT id, importance, accesses, last_access FROM episodes")
        to_del = []
        for eid, imp, acc, last in cur.fetchall():
            if _decay_score(imp, acc, last) < min_importance:
                to_del.append(eid)
        for eid in to_del:
            conn.execute("DELETE FROM episodes WHERE id=?", (eid,))
        conn.commit()
    return len(to_del)

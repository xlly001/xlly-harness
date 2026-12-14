import os, sqlite3, time, json, hashlib
import sys
from ..quiet import note as _qnote
_SQL = """
CREATE TABLE IF NOT EXISTS thoughts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session TEXT, ts REAL, query TEXT, qhash TEXT,
  reasoning TEXT, summary TEXT, steps TEXT,
  answer TEXT, importance INTEGER DEFAULT 5, reuse INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_ts ON thoughts(ts);
CREATE INDEX IF NOT EXISTS idx_qh ON thoughts(qhash);
"""
_c = None
def db_path():
    try:
        from .. import config
        return os.path.join(config.ROOT_DIR, "cot.db")
    except Exception:
        _qnote(sys.exc_info()[1], "cot/store:17")
        return os.path.expanduser("~/.xlly_harness/cot.db")
def conn():
    global _c
    if _c is None:
        os.makedirs(os.path.dirname(db_path()), exist_ok=True)
        _c = sqlite3.connect(db_path(), check_same_thread=False)
        _c.executescript(_SQL); _c.commit()
    return _c
def qhash(s):
    return hashlib.md5((s or "").encode()).hexdigest()[:16]
def insert(session, query, reasoning, steps, answer, importance):
    cur = conn().cursor()
    cur.execute("INSERT INTO thoughts (session,ts,query,qhash,reasoning,summary,steps,answer,importance) VALUES (?,?,?,?,?,?,?,?,?)",
        (session or "default", time.time(), (query or "")[:500], qhash(query),
         (reasoning or "")[:8000], (reasoning or "")[:140],
         json.dumps(steps or [], ensure_ascii=False),
         (answer or "")[:2000], int(importance)))
    conn().commit(); return cur.lastrowid
def recent(limit=500):
    cur = conn().cursor()
    cur.execute("SELECT id,session,ts,query,reasoning,steps,answer,importance,reuse FROM thoughts ORDER BY ts DESC LIMIT ?",(limit,))
    return cur.fetchall()
def bump(ids):
    if not ids: return
    cur = conn().cursor()
    for i in ids: cur.execute("UPDATE thoughts SET reuse=reuse+1 WHERE id=?",(i,))
    conn().commit()
def prune(keep=500):
    cur = conn().cursor()
    cur.execute("DELETE FROM thoughts WHERE id NOT IN (SELECT id FROM thoughts ORDER BY ts DESC LIMIT ?) AND importance<7",(keep,))
    conn().commit(); return cur.rowcount
def count():
    cur = conn().cursor(); cur.execute("SELECT COUNT(*) FROM thoughts")
    return cur.fetchone()[0] or 0

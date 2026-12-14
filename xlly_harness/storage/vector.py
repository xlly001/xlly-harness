import sqlite3
import os
import struct
from .. import config
from . import sqlite_conn


def _db_path():
    return os.path.join(config.ROOT_DIR, "vectors.db")


def _pack(vec):
    return struct.pack(f"{len(vec)}f", *vec)


def _unpack(blob):
    n = len(blob) // 4
    return list(struct.unpack(f"{n}f", blob))


def init():
    with sqlite_conn.lock():
        conn = sqlite_conn.get(_db_path())
        conn.execute("""CREATE TABLE IF NOT EXISTS vectors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scope TEXT, key TEXT, text TEXT, vec BLOB, created_at TEXT)""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_scope ON vectors(scope)")
        sqlite_conn.commit(conn)


def upsert(scope, key, text):
    from ..llm.embeddings import embed
    vec = embed(text)
    blob = _pack(vec)
    with sqlite_conn.lock():
        conn = sqlite_conn.get(_db_path())
        conn.execute("DELETE FROM vectors WHERE scope=? AND key=?", (scope, key))
        conn.execute(
            "INSERT INTO vectors (scope, key, text, vec, created_at) VALUES (?,?,?,?,datetime('now'))",
            (scope, key, text, blob))
        sqlite_conn.commit(conn)


def delete(scope, key):
    with sqlite_conn.lock():
        conn = sqlite_conn.get(_db_path())
        conn.execute("DELETE FROM vectors WHERE scope=? AND key=?", (scope, key))
        sqlite_conn.commit(conn)


def search(query, scope=None, all_scopes=False, top_k=5):
    from ..llm.embeddings import embed, cosine
    qvec = embed(query)
    with sqlite_conn.lock():
        conn = sqlite_conn.get(_db_path())
        if all_scopes:
            cur = conn.execute("SELECT scope, key, text, vec FROM vectors")
        else:
            cur = conn.execute("SELECT scope, key, text, vec FROM vectors WHERE scope=?",
                               (scope,))
        rows = cur.fetchall()
    scored = []
    for sc, k, t, blob in rows:
        v = _unpack(blob)
        score = cosine(qvec, v)
        scored.append((sc, k, t, score))
    scored.sort(key=lambda x: x[3], reverse=True)
    return scored[:top_k]

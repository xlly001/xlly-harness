import sqlite3
from datetime import datetime
from .. import config
from ..state import STATE
from . import sqlite_conn


def init():
    with sqlite_conn.lock():
        conn = sqlite_conn.get(config.MEM_DB)
        conn.execute("""CREATE TABLE IF NOT EXISTS memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scope TEXT DEFAULT 'global',
            key TEXT, value TEXT, created_at TEXT)""")
        sqlite_conn.commit(conn)


def set_(key, value, scope=None):
    scope = scope or STATE["session"]
    with sqlite_conn.lock():
        conn = sqlite_conn.get(config.MEM_DB)
        conn.execute("DELETE FROM memories WHERE key=? AND scope=?", (key, scope))
        conn.execute("INSERT INTO memories (scope,key,value,created_at) VALUES (?,?,?,?)",
                     (scope, key, value, datetime.now().isoformat()))
        sqlite_conn.commit(conn)


def search(q, scope=None, all_scopes=False):
    with sqlite_conn.lock():
        conn = sqlite_conn.get(config.MEM_DB)
        if all_scopes:
            cur = conn.execute(
                "SELECT scope,key,value FROM memories WHERE key LIKE ? OR value LIKE ? LIMIT 20",
                (f"%{q}%", f"%{q}%"))
        else:
            scope = scope or STATE["session"]
            cur = conn.execute(
                "SELECT scope,key,value FROM memories WHERE scope=? AND (key LIKE ? OR value LIKE ?) LIMIT 20",
                (scope, f"%{q}%", f"%{q}%"))
        return cur.fetchall()


def all_(scope=None, all_scopes=False):
    with sqlite_conn.lock():
        conn = sqlite_conn.get(config.MEM_DB)
        if all_scopes:
            cur = conn.execute("SELECT scope,key,value FROM memories ORDER BY id DESC LIMIT 50")
        else:
            scope = scope or STATE["session"]
            cur = conn.execute(
                "SELECT scope,key,value FROM memories WHERE scope=? ORDER BY id DESC LIMIT 50",
                (scope,))
        return cur.fetchall()


def delete(key, scope=None):
    """删除一条记忆，返回**实际删掉的行数**（0 = 没匹配到任何一行）。

    [2026-10-05 fix] 原来这里返回 None，调用方无从判断"删了个不存在的键"，
    于是上层 `forget` 无论删没删到都返回「已删除」—— 实测就是这么骗人的：
    `remember` 写的是分层 scope（`session:chat-xxx`），而这里默认拿
    `STATE["session"]`（裸 `chat-xxx`）去删，WHERE 永远不匹配，行数 0，
    工具却报成功，记忆照旧能被 recall 出来。
    """
    scope = scope or STATE["session"]
    with sqlite_conn.lock():
        conn = sqlite_conn.get(config.MEM_DB)
        cur = conn.execute("DELETE FROM memories WHERE key=? AND scope=?", (key, scope))
        n = cur.rowcount
        sqlite_conn.commit(conn)
    return n

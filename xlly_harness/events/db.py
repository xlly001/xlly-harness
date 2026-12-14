
import sqlite3
import os
import json
import threading
from datetime import datetime, timedelta
from .. import config
# [2026-11-01 修·局部 import 陷阱] 原来 `_conn()`/`close()`/`insert()` 各自在
# except 里写 `from ..quiet import note as _qnote`：按 Python 语义，函数内任何赋值
# 都会让该名在整个函数里变成**局部名**，于是 `_conn()` 里那处早于 import 的
# `_qnote(...)`（关旧连接失败时）会抛 `UnboundLocalError`，把真正的异常换成一句
# 看不懂的话。统一在模块顶部绑定（本项目 reflector/cost/loop 都栽过同一个坑）。
from ..quiet import note as _qnote

_SCHEMA_LOCK = threading.Lock()
#: 已建过表的**库路径**集合。
#: [2026-10-05 修] 原来是一个全局布尔：只要为 True 就跳过建表。于是数据目录一变
#: （`XLLY_DATA`/`ROOT_DIR` 指向别的库），新库**永远不会建表** —— 而 insert() 的异常
#: 又被 `quiet.note` 吞掉，表现是"事件静默不再入库、且没有任何报错"。
#: 生产里 ROOT_DIR 只在导入时设定（没有 global ROOT_DIR），所以这是潜在缺陷；
#: 但按库路径记账才是对的，代价为零。
_SCHEMA_READY = set()

_DDL = (
    """CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kind TEXT NOT NULL,
        source TEXT,
        data TEXT,
        ts TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_kind ON events(kind)",
    "CREATE INDEX IF NOT EXISTS idx_ts ON events(ts)",
)


def _db_path():
    return os.path.join(config.ROOT_DIR, "events.db")


def _ensure_schema(conn):
    """确保表与索引存在（幂等，进程内只真正执行一次）。

    [2026-10-04 修] 原先只有 init() 建表，而它**唯一**的调用点是
    server/app.py:883，位置在 `if cfg["events"]["enabled"]` 里面，外层还套了
    一个把异常吞进 _qnote 的 try。于是：

      · events 未启用（或全新数据目录）时表根本不存在 ->
        GET /v1/events/history 直接 **500 `no such table: events`**
        —— 新做的事件页一打开就报错，而这跟「采集功能开没开」毫无关系；
      · 更糟的是 insert() 走同样的路径、异常同样被吞 ->
        **事件静默不再入库**，历史永远是空的且没有任何报错。

    存储层不该依赖「采集功能是否开启」：能不能读/写历史，与 sources、
    triggers 跑不跑是两件事。这里在每次拿连接时确保 schema，去掉这条隐式依赖。
    """
    p = _db_path()
    if p in _SCHEMA_READY:
        return
    with _SCHEMA_LOCK:
        if p in _SCHEMA_READY:
            return
        for stmt in _DDL:
            conn.execute(stmt)
        conn.commit()
        _SCHEMA_READY.add(p)


#: 进程内复用的连接（按库路径缓存）。
#: [2026-10-05 性能修复] 原来 insert/query/count/cleanup **每次都**
#: `sqlite3.connect(...)` + `close()`，而默认 journal 模式下每次 commit 还要落盘 ——
#: 实测 `/v1/events/publish` 每次约 **60ms**，几乎全在这里。
#: 现在连接常驻、并开 WAL：
#:   · WAL：进程崩溃不丢已提交事件（写的是 -wal 文件，重开时自动恢复）；
#:   · synchronous=NORMAL：掉电可能丢最后若干条事件 —— 对"事件历史"是可接受的取舍，
#:     换来的是每次提交不再强制 fsync（这里明确写下来，免得日后被当成 bug）。
#: sqlite3 连接跨线程使用需要外部串行化，所以所有语句都走 _CONN_LOCK。
_CONN = {"path": None, "conn": None}
_CONN_LOCK = threading.RLock()


def _conn():
    path = _db_path()
    with _CONN_LOCK:
        if _CONN["conn"] is None or _CONN["path"] != path:
            old = _CONN.get("conn")
            if old is not None:
                try:
                    old.close()
                except Exception as _e:
                    _qnote(_e, "events/db.py:83")
            conn = sqlite3.connect(path, check_same_thread=False, timeout=10)
            try:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
                conn.execute("PRAGMA busy_timeout=10000")
            except Exception as _e:
                _qnote(_e, "events/db:pragma")
            _ensure_schema(conn)
            _CONN["conn"] = conn
            _CONN["path"] = path
        return _CONN["conn"]


def close():
    """关闭常驻连接（进程退出/测试清理/换数据目录时调用）。"""
    with _CONN_LOCK:
        conn = _CONN.get("conn")
        _CONN["conn"] = None
        _CONN["path"] = None
    if conn is not None:
        try:
            conn.close()
        except Exception as _e:
            _qnote(_e, "events/db:close")


def init():
    _conn()


def insert(event):
    try:
        with _CONN_LOCK:
            conn = _conn()
            conn.execute(
                "INSERT INTO events (kind, source, data, ts) VALUES (?,?,?,?)",
                (event.kind, event.source,
                 json.dumps(event.data, ensure_ascii=False),
                 event.ts))
            conn.commit()
    except Exception as _e:
        _qnote(_e, "events/db:37")


def query(kind=None, since=None, until=None, limit=100):
    sql = "SELECT kind, source, data, ts FROM events WHERE 1=1"
    params = []
    if kind:
        sql += " AND kind = ?"
        params.append(kind)
    if since:
        sql += " AND ts >= ?"
        params.append(since)
    if until:
        sql += " AND ts <= ?"
        params.append(until)
    sql += " ORDER BY id DESC LIMIT ?"
    params.append(limit)
    with _CONN_LOCK:
        conn = _conn()
        cur = conn.execute(sql, params)
        rows = cur.fetchall()
    out = []
    for k, src, d, ts in rows:
        try:
            data = json.loads(d or "{}")
        except Exception:
            data = {}
        out.append({"kind": k, "source": src, "data": data, "ts": ts})
    return out


def count_by_kind(since_hours=24):
    since = (datetime.now() - timedelta(hours=since_hours)).isoformat()
    with _CONN_LOCK:
        conn = _conn()
        cur = conn.execute(
            "SELECT kind, COUNT(*) FROM events WHERE ts >= ? GROUP BY kind ORDER BY 2 DESC",
            (since,))
        rows = cur.fetchall()
    return rows


def cleanup(keep_days=14):
    cutoff = (datetime.now() - timedelta(days=keep_days)).isoformat()
    with _CONN_LOCK:
        conn = _conn()
        conn.execute("DELETE FROM events WHERE ts < ?", (cutoff,))
        n = conn.total_changes
        conn.commit()
    return n

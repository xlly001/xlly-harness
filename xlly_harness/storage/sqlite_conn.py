"""按库路径复用的 SQLite 连接（WAL）。

[2026-10-05 性能修复] 多个存储模块原来是"每次操作 connect + close"：在 Windows 上
一次开关库、加上默认 journal 模式下每次 commit 落盘，实测约 **6ms/次**
（events 的 publish 路径曾因此每次 60ms；这里把同一族的其余模块统一收口）。

用法::

    from . import sqlite_conn
    with sqlite_conn.lock():
        c = sqlite_conn.get(path)
        c.execute(...)
        c.commit()

`lock()` 是**必须**的：sqlite3 连接跨线程使用需要外部串行化。

取舍（与 events/db.py 一致，写下来免得日后被当成 bug）：WAL 让进程崩溃不丢已提交事务；
`synchronous=NORMAL` 下掉电可能丢最后若干条 —— 对记忆/事件这类数据可接受，
换来每次提交不再强制 fsync。

[2026-11-15 QUICK 提速·批量提交] 每次写都 `conn.commit()` 在 U 盘上要付真实落盘代价：
`eval_memory_recall_test` / `eval_baseline_test` 各 357 次 commit、其中 252 次真发
`COMMIT` 语句，profile 里 commit 单独占 4.55s/9.17s（近一半墙钟）。这里加一个
**可嵌套的提交批次**：`with batch():` 期间 `commit(conn)` 只登记不落盘，退出时每库
一次提交。崩溃语义变化写在 `batch()` docstring 里（同一批只剩全有或全无）。
"""
import os
import threading
from contextlib import contextmanager

from ..quiet import note as _qnote

_LOCK = threading.RLock()
_CONNS = {}
_LOCAL = threading.local()


def get(path):
    """取该库路径的常驻连接（首次自动建目录、开 WAL）。"""
    import sqlite3
    with _LOCK:
        c = _CONNS.get(path)
        if c is not None:
            return c
        d = os.path.dirname(path)
        if d:
            try:
                os.makedirs(d, exist_ok=True)
            except Exception as _e:
                _qnote(_e, "storage/sqlite_conn.py:39")
        c = sqlite3.connect(path, timeout=10, check_same_thread=False)
        for pragma in ("PRAGMA journal_mode=WAL",
                       "PRAGMA synchronous=NORMAL",
                       "PRAGMA busy_timeout=10000"):
            try:
                c.execute(pragma)
            except Exception as _e:
                _qnote(_e, "storage/sqlite_conn.py:47")
        _CONNS[path] = c
        return c


def lock():
    """所有语句都要在这个锁里执行。"""
    return _LOCK


def close_all():
    """关闭全部常驻连接（进程退出 / 测试清理 / 换数据目录）。"""
    with _LOCK:
        conns = list(_CONNS.values())
        _CONNS.clear()
    for c in conns:
        try:
            c.close()
        except Exception as _e:
            _qnote(_e, "storage/sqlite_conn.py:66")


def batching() -> bool:
    """当前线程是否在 `batch()` 批次内（写入口据此决定提交方式）。"""
    return int(getattr(_LOCAL, "depth", 0) or 0) > 0


def commit(conn):
    """提交一次；批次内只登记，批次退出时每库提交一次。

    写入口应使用本函数而不是 `conn.commit()`：批外行为与直接 commit 完全一致，
    批内把「每条都落盘」换成「整批一次落盘」。
    """
    if not batching():
        conn.commit()
        return
    pending = getattr(_LOCAL, "pending", None)
    if pending is None:
        pending = _LOCAL.pending = []
    if conn not in pending:
        pending.append(conn)


@contextmanager
def batch():
    """把批次内的多次提交收敛为退出时的一次提交（可嵌套，最外层生效）。

    崩溃语义（取舍写清楚，不当 bug 处理）：批内崩溃时，这一批写入对读者
    **全部不可见**（要么整批提交、要么整批回滚），而不是此前的「写一条可见一条」。
    当前唯一调用方是评测夹具（数据根是每次重建的临时目录），这种语义更干净；
    对需要逐条持久化的对话写入路径**不要**套本批次。
    """
    depth = int(getattr(_LOCAL, "depth", 0) or 0)
    _LOCAL.depth = depth + 1
    if depth == 0:
        _LOCAL.pending = []
    ok = False
    try:
        yield
        ok = True
    finally:
        _LOCAL.depth = depth
        if depth == 0:
            pending = getattr(_LOCAL, "pending", None) or []
            _LOCAL.pending = []
            for c in pending:
                try:
                    if ok:
                        c.commit()
                    else:
                        c.rollback()
                except Exception as _e:
                    _qnote(_e, "storage/sqlite_conn.py:batch")

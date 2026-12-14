"""user_model 存储层。

[2026-10-04 修] 并发安全。原来这里有一个进程级共享连接
（`check_same_thread=False`）却**完全没有锁**，而 server 是
ThreadingHTTPServer —— 也就是说多个请求线程会同时用同一条连接和同一个事务。
两个具体后果：

1. **读-改-写会丢更新**。例如 profile_upsert 是「SELECT 旧的 confidence/hits
   -> UPDATE 新的」两步。两个线程可以都读到同一份旧值，然后各自写回
   「旧值 + 1」—— 两次命中只记成一次。pref_add 的权重累加同理。
2. 跨进程（CLI 跑着、后台又有 agent）会直接撞 `database is locked`，
   而下面多数 except 只 `return False` / `return []`，**静默丢数据**。

修法：
- 模块级 RLock 串行化所有库操作（本进程内），读-改-写因此变成原子；
- 连接加 timeout，并开启 WAL + busy_timeout，让跨进程的读写不互相阻塞；
- 原先静默吞掉的异常改为 _qnote 留痕（原来连 quiet 记录都没有，
   出问题时完全无迹可循）。
"""
import json
import os
import sys
import threading
import time

from ...quiet import note as _qnote

_s = None
# 所有库操作共用这把锁。用 RLock 而不是 Lock：get() 会在持锁时被调用，
# 而各操作也已经持锁，可重入才不会自锁。
_LOCK = threading.RLock()

_SQL = """
CREATE TABLE IF NOT EXISTS profile (key TEXT PRIMARY KEY, value TEXT, confidence REAL DEFAULT 0.5, hits INTEGER DEFAULT 0, updated REAL);
CREATE TABLE IF NOT EXISTS preferences (id INTEGER PRIMARY KEY AUTOINCREMENT, domain TEXT, pref_key TEXT, pref_value TEXT, evidence TEXT, weight REAL DEFAULT 1.0, updated REAL);
CREATE TABLE IF NOT EXISTS context_snap (id INTEGER PRIMARY KEY AUTOINCREMENT, session TEXT, ts REAL, task TEXT, mood TEXT, stack TEXT, recent_tools TEXT);
CREATE TABLE IF NOT EXISTS corrections (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, wrong TEXT, right TEXT, domain TEXT, hits INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS i1 ON preferences(domain);
CREATE INDEX IF NOT EXISTS i2 ON context_snap(session);
"""


def db_path():
    try:
        from ... import config
        return os.path.join(config.ROOT_DIR, "user_model.db")
    except Exception:
        return os.path.expanduser("~/.xlly_harness/user_model.db")


def get():
    import sqlite3
    global _s
    with _LOCK:
        if _s is None:
            os.makedirs(os.path.dirname(db_path()), exist_ok=True)
            # timeout：跨进程撞锁时先等，而不是立刻抛 database is locked
            _s = sqlite3.connect(db_path(), check_same_thread=False, timeout=10.0)
            try:
                # WAL：读不阻塞写、写不阻塞读（默认 delete 模式下并发容易锁）
                _s.execute("PRAGMA journal_mode=WAL")
                _s.execute("PRAGMA busy_timeout=10000")
                _s.execute("PRAGMA synchronous=NORMAL")
            except Exception as _e:
                _qnote(_e, "memory/user_model/store:pragmas")
            _s.executescript(_SQL); _s.commit()
        return _s


def close():
    """关闭进程级连接并允许下次 ``get()`` 重开。

    与 ``events.db.close()`` 一样，供服务关停、测试换数据根及退出清理调用。
    先在锁内摘掉全局引用，再关闭连接，避免其他线程继续拿到即将关闭的句柄；
    重复调用是空操作。关闭异常只留痕，不阻断后续其他存储的收尾。
    """
    global _s
    with _LOCK:
        conn = _s
        _s = None
    if conn is not None:
        try:
            conn.close()
        except Exception as _e:                     # noqa: BLE001 —— 收尾不抛
            _qnote(_e, "memory/user_model/store:close")


def profile_upsert(key, value, confidence=0.5):
    # 整段在锁内：SELECT 与 UPDATE 必须是一个原子单元，否则并发会丢 hits
    with _LOCK:
        try:
            cur = get().cursor()
            cur.execute("SELECT confidence, hits FROM profile WHERE key=?", (key,))
            row = cur.fetchone()
            if row:
                c = min(0.98, row[0]*0.7 + confidence*0.3 + 0.05)
                cur.execute("UPDATE profile SET value=?, confidence=?, hits=?, updated=? WHERE key=?",
                            (value, c, (row[1] or 0)+1, time.time(), key))
            else:
                cur.execute("INSERT INTO profile VALUES (?,?,?,?,?)",
                            (key, value, confidence, 1, time.time()))
            get().commit(); return True
        except Exception as _e:
            _qnote(_e, "memory/user_model/store:profile_upsert")
            return False


def profile_all(min_conf=0.3):
    with _LOCK:
        try:
            cur = get().cursor()
            cur.execute("SELECT key, value, confidence, hits FROM profile WHERE confidence>=? ORDER BY confidence DESC", (min_conf,))
            return cur.fetchall()
        except Exception as _e:
            _qnote(_e, "memory/user_model/store:profile_all")
            return []


def pref_add(domain, key, value, evidence="", weight=1.0):
    with _LOCK:
        try:
            cur = get().cursor()
            cur.execute("SELECT id, weight FROM preferences WHERE domain=? AND pref_key=? AND pref_value=?",
                        (domain, key, value))
            row = cur.fetchone()
            if row:
                cur.execute("UPDATE preferences SET weight=?, evidence=?, updated=? WHERE id=?",
                            (row[1]+weight, evidence, time.time(), row[0]))
            else:
                cur.execute("INSERT INTO preferences (domain, pref_key, pref_value, evidence, weight, updated) VALUES (?,?,?,?,?,?)",
                            (domain, key, value, evidence, weight, time.time()))
            get().commit(); return True
        except Exception as _e:
            _qnote(_e, "memory/user_model/store:pref_add")
            return False


def pref_list(domain=None, min_weight=1.0):
    with _LOCK:
        try:
            cur = get().cursor()
            if domain:
                cur.execute("SELECT domain, pref_key, pref_value, weight FROM preferences WHERE domain=? AND weight>=? ORDER BY weight DESC", (domain, min_weight))
            else:
                cur.execute("SELECT domain, pref_key, pref_value, weight FROM preferences WHERE weight>=? ORDER BY weight DESC", (min_weight,))
            return cur.fetchall()
        except Exception as _e:
            _qnote(_e, "memory/user_model/store:pref_list")
            return []


def context_save(session, task, mood="", stack=None, tools=None):
    with _LOCK:
        try:
            cur = get().cursor()
            cur.execute("INSERT INTO context_snap (session, ts, task, mood, stack, recent_tools) VALUES (?,?,?,?,?,?)",
                        (session or "default", time.time(), (task or "")[:500], mood or "",
                         json.dumps(stack or [], ensure_ascii=False),
                         json.dumps(tools or [], ensure_ascii=False)))
            # [2026-11-15 提速] INSERT 与随后的裁剪 DELETE 是同一个「保存上下文」
            # 动作，原来中间也 commit 一次 —— 那一笔只会把半成品快照（新行在、
            # 裁剪还没做）暴露给读者，并不增加任何持久化价值。合成一次提交。
            cur.execute("DELETE FROM context_snap WHERE id NOT IN (SELECT id FROM context_snap WHERE session=? ORDER BY ts DESC LIMIT 20)",
                        (session or "default",))
            get().commit()
        except Exception as _e:
            _qnote(_e, "memory/user_model/store:context_save")
            pass


def context_recent(session, limit=3):
    with _LOCK:
        try:
            cur = get().cursor()
            cur.execute("SELECT task, mood, stack, recent_tools, ts FROM context_snap WHERE session=? ORDER BY ts DESC LIMIT ?",
                        (session or "default", limit))
            return cur.fetchall()
        except Exception as _e:
            _qnote(_e, "memory/user_model/store:context_recent")
            return []


def corr_add(wrong, right, domain=""):
    with _LOCK:
        try:
            cur = get().cursor()
            cur.execute("SELECT id FROM corrections WHERE wrong=? AND right=?", (wrong[:200], right[:200]))
            if cur.fetchone():
                return
            cur.execute("INSERT INTO corrections (ts, wrong, right, domain) VALUES (?,?,?,?)",
                        (time.time(), wrong[:200], right[:200], domain))
            get().commit()
        except Exception as _e:
            _qnote(_e, "memory/user_model/store:corr_add")
            pass


def corr_list(limit=20):
    with _LOCK:
        try:
            cur = get().cursor()
            cur.execute("SELECT wrong, right, domain FROM corrections ORDER BY ts DESC LIMIT ?", (limit,))
            return cur.fetchall()
        except Exception as _e:
            _qnote(_e, "memory/user_model/store:corr_list")
            return []


def corr_rows(limit=50):
    """带 id 的纠正记录（给页面用）。

    [2026-10-04 新增] 页面要能**删掉某一条**，所以需要 id；而 corr_list()
    返回的三元组被注入链路（inject.build）按位置解包，不能改它的形状，
    故另开一个函数，不动既有契约。
    """
    with _LOCK:
        try:
            cur = get().cursor()
            cur.execute("SELECT id, wrong, right, domain, ts, hits "
                        "FROM corrections ORDER BY ts DESC LIMIT ?", (limit,))
            return cur.fetchall()
        except Exception as _e:
            _qnote(_e, "memory/user_model/store:corr_rows")
            return []


def corr_del(cid):
    """按 id 删除一条纠正记录 —— 用户发现它记错了，要能自己清掉。"""
    with _LOCK:
        try:
            cur = get().cursor()
            cur.execute("DELETE FROM corrections WHERE id=?", (int(cid),))
            n = cur.rowcount
            get().commit()
            return n > 0
        except Exception as _e:
            _qnote(_e, "memory/user_model/store:corr_del")
            return False


def stats():
    with _LOCK:
        try:
            cur = get().cursor(); out = {}
            for t in ("profile", "preferences", "context_snap", "corrections"):
                cur.execute(f"SELECT COUNT(*) FROM {t}")
                out[t] = cur.fetchone()[0]
            return out
        except Exception as _e:
            _qnote(_e, "memory/user_model/store:stats")
            return {}

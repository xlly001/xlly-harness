#!/usr/bin/env python3
r"""关停时把 WAL 并回主库（数据目录自包含）的测试（纯函数，不起服务）。

由来（2026-10-05）：把 6 个库改成 WAL 之后意识到一个**用户可见**的后果 ——
SQLite 在**最后一个连接关闭**时才做 checkpoint；如果进程一直不关连接，
新写入的数据只在 `xxx.db-wal` 里，主库文件可能是 0 字节。
实测过这个现象：`events.db` 主文件 0 字节，数据全在 `events.db-wal`。
于是"用户手工拷贝 data/xxx.db"（很自然的动作）会拿到**空库**。

修法：`app.main()` 的关停路径（`finally: srv.server_close()`）里调
`sqlite_conn.close_all()` 与 `events.db.close()`，让 SQLite 在退出前 checkpoint。

本测试锁住这条性质：**关闭常驻连接后，数据在主库文件里、-wal 已消失、新连接能读到**；
并加一条源码级断言，防止这个接线被日后改掉。

用法：python tests/wal_checkpoint_test.py
"""
import atexit
import io
import os
import sqlite3
import sys
import tempfile
from contextlib import closing

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xllywal-")
os.environ["XLLY_TEST"] = "1"
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness import config as C                        # noqa: E402
from xlly_harness.storage import sqlite_conn as SC           # noqa: E402
from xlly_harness.events import db as EDB                    # noqa: E402
from xlly_harness.events.bus import Event                    # noqa: E402

rows = []


def check(name, ok, detail=""):
    rows.append((name, bool(ok), detail))


# ── 通用库：写数据后主库可能是空的，关连接后必须落地
p = os.path.join(C.ROOT_DIR, "probe.db")
c = SC.get(p)
c.execute("CREATE TABLE t (x INTEGER)")
c.execute("INSERT INTO t VALUES (42)")
c.commit()
wal = p + "-wal"
check("WAL 模式下确实产生了 -wal 文件", os.path.exists(wal), "wal exists=%s" % os.path.exists(wal))
SC.close_all()
check("关闭常驻连接后 -wal 消失（已 checkpoint 并清理）", not os.path.exists(wal),
      "wal exists=%s" % os.path.exists(wal))
check("主库文件不再是空的", os.path.getsize(p) > 0, "%d 字节" % os.path.getsize(p))
# sqlite3 连接的 with 只管事务、不关连接；验证读连接必须显式 closing，
# 否则 Windows 上 probe.db 会一直被占，atexit 无法删除数据根。
with closing(sqlite3.connect(p)) as fresh:
    got = fresh.execute("SELECT x FROM t").fetchone()
check("新连接能读到刚才写入的数据（数据确实在主库里）", got == (42,), str(got))

# ── 事件库：这正是实测过的"事件库 0 字节"场景
EDB._CONN["conn"] = None
EDB._CONN["path"] = None
EDB._SCHEMA_READY.clear()
EDB.insert(Event("probe", {"i": 1}))
EDB.insert(Event("probe", {"i": 2}))
ep = EDB._db_path()
wal_e = ep + "-wal"
check("事件库写入后产生了 -wal（数据尚未并回主库）", os.path.exists(wal_e),
      "wal exists=%s" % os.path.exists(wal_e))
EDB.close()
check("关闭事件库连接后 -wal 消失", not os.path.exists(wal_e),
      "wal exists=%s" % os.path.exists(wal_e))
with closing(sqlite3.connect(ep)) as fresh:
    n = fresh.execute("SELECT COUNT(*) FROM events").fetchone()[0]
check("只拷 events.db 也能拿到全部 2 条事件", n == 2, "n=%s" % n)

# ── user_model：独立模块级连接，不能只关通用 sqlite_conn / events.db
from xlly_harness.memory.user_model import store as UMS          # noqa: E402

uc = UMS.get()
uc.execute("INSERT OR REPLACE INTO profile VALUES ('wal_probe', '42', 0.5, 1, 0)")
uc.commit()
up = UMS.db_path()
uwal = up + "-wal"
check("user_model 写入后产生独立 -wal", os.path.exists(uwal),
      "path=%s exists=%s" % (uwal, os.path.exists(uwal)))
um_close = getattr(UMS, "close", None)
check("user_model.store 提供幂等 close()", callable(um_close))
if callable(um_close):
    um_close()
    check("关闭 user_model 后 -wal 消失", not os.path.exists(uwal),
          "wal exists=%s" % os.path.exists(uwal))
    with closing(sqlite3.connect(up)) as fresh:
        got_u = fresh.execute("SELECT value FROM profile WHERE key='wal_probe'").fetchone()
    check("关闭后 user_model 主库数据完整", got_u == ("42",), repr(got_u))
    um_close()  # 重复关闭不得抛错
    uc2 = UMS.get()
    check("close 后 get() 会建立新连接", uc2 is not uc)
    um_close()
else:
    check("关闭 user_model 后 -wal 消失", False, "close() 尚不存在")
    check("关闭后 user_model 主库数据完整", False, "未执行：close() 尚不存在")
    check("close 后 get() 会建立新连接", False, "未执行：close() 尚不存在")

# ── history_db：独立全局连接，关停也必须释放并 checkpoint
from xlly_harness.storage import history_db as HDB          # noqa: E402

hdb_n = HDB.save_messages("wal_ws", "wal_sn", [
    {"role": "user", "content": "history-wal-probe"},
])
hp = HDB._db_path()
hwal = hp + "-wal"
check("history_db 写入成功", hdb_n == 1, "n=%s" % hdb_n)
check("history_db 写入后产生独立 -wal", os.path.exists(hwal),
      "path=%s exists=%s" % (hwal, os.path.exists(hwal)))
hdb_close = getattr(HDB, "close", None)
check("history_db 提供幂等 close() 并清空全局连接", callable(hdb_close))
if callable(hdb_close):
    hdb_close()
    check("关闭 history_db 后 -wal 消失", not os.path.exists(hwal),
          "wal exists=%s" % os.path.exists(hwal))
    with closing(sqlite3.connect(hp)) as fresh:
        got_h = fresh.execute(
            "SELECT content FROM messages WHERE ws=? AND sn=?",
            ("wal_ws", "wal_sn")).fetchone()
    check("关闭后 history_db 主库数据完整",
          got_h == ("history-wal-probe",), repr(got_h))
    hdb_close()  # 重复关闭不得抛错
    HDB.save_messages("wal_ws", "wal_sn", [
        {"role": "user", "content": "history-wal-probe"},
        {"role": "assistant", "content": "after-reopen"},
    ])
    check("close 后 _conn() 会建立新连接", HDB._CONN is not None)
    hdb_close()

    # 行为级：真实 _serve_shutdown 必须执行到 history close，而不只是源码里有字符串。
    # 只隔离耗时的回合/worker/superagent 收尾，存储关闭步骤全部真实执行。
    from unittest import mock  # noqa: E402
    from xlly_harness.server import app as SAPP  # noqa: E402

    HDB.save_messages("shutdown_ws", "shutdown_sn", [
        {"role": "user", "content": "shutdown-probe"},
    ])
    with mock.patch.object(SAPP, "_stop_turns_on_shutdown", return_value=(0, 0)), \
            mock.patch.object(SAPP, "_stop_background_workers", return_value=[]), \
            mock.patch("xlly_harness.server.routes_superagent.shutdown"):
        SAPP._serve_shutdown()
        first_closed = HDB._CONN is None and HDB._CONN_PATH is None
        SAPP._serve_shutdown()  # 幂等：重复关停不得抛
    check("真实 _serve_shutdown 关闭 history_db 且可重复执行", first_closed)
else:
    check("关闭 history_db 后 -wal 消失", False, "close() 尚不存在")
    check("关闭后 history_db 主库数据完整", False, "未执行：close() 尚不存在")
    check("close 后 _conn() 会建立新连接", False, "未执行：close() 尚不存在")

# ── 源码级：别把这条接线改掉
src = io.open(os.path.join(ROOT, "xlly_harness", "server", "app.py"), encoding="utf-8").read()
check("app.py 关停路径里仍调用 sqlite_conn.close_all()", "sqlite_conn as _sqc" in src and "_sqc.close_all()" in src)
check("app.py 关停路径里仍调用 events.db.close()", "from ..events import db as _edb" in src and "_edb.close()" in src)
check("app.py 关停路径也关闭 user_model.store",
      "memory.user_model import store as _ums" in src and "_ums.close()" in src)
check("app.py 关停路径也关闭 history_db",
      "storage import history_db as _hdb" in src and "_hdb.close()" in src)

SC.close_all()

w = max(len(n) for n, _, _ in rows)
for n, ok, d in rows:
    print(("ok  " if ok else "X   ") + n.ljust(w) + (("  " + d) if d and not ok else ""))
bad = sum(1 for _, ok, _ in rows if not ok)
print("\n%d/%d checks passed" % (len(rows) - bad, len(rows)))
sys.exit(1 if bad else 0)
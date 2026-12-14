#!/usr/bin/env python3
r"""事件库常驻连接 + WAL 的测试（纯函数，不起服务）。

由来（2026-10-05）：`events/db.py` 的 insert/query/count/cleanup **每次都**
`sqlite3.connect(...)` + `close()`，而且默认 journal 模式下每次 commit 还要落盘 ——
实测 `/v1/events/publish` 每次约 **60ms**，几乎全在这里。改成常驻连接 + WAL 后
进程内 insert 0.038ms、query 0.092ms。

取舍已写在代码注释里：WAL 让**进程崩溃**不丢已提交事件；`synchronous=NORMAL` 下
**掉电**可能丢最后若干条 —— 对事件历史可接受，换来每次提交不再强制 fsync。

本测试锁住：连接确实复用（身份不变）· WAL 生效 · 并发插入一条不丢 ·
query/count/cleanup 仍然正确 · 换数据目录会换连接。

用法：python tests/events_db_test.py
"""
import os
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xllyedbtest-")
os.environ["XLLY_TEST"] = "1"

from xlly_harness import config as C                      # noqa: E402
from xlly_harness.events import db as D                    # noqa: E402
from xlly_harness.events.bus import Event                  # noqa: E402

rows = []


def check(name, ok, detail=""):
    rows.append((name, bool(ok), detail))


D.insert(Event("t", {"i": 0}))
c1 = D._conn()
D.insert(Event("t", {"i": 1}))
c2 = D._conn()
check("连接被复用（同一个对象）", c1 is c2)

mode = D._conn().execute("PRAGMA journal_mode").fetchone()[0]
check("journal_mode = wal", str(mode).lower() == "wal", str(mode))

check("insert 生效（2 行）",
      D._conn().execute("SELECT COUNT(*) FROM events").fetchone()[0] == 2)

# 并发插入：多线程各 25 条，一条都不该丢
def worker(n):
    for i in range(25):
        D.insert(Event("conc", {"w": n, "i": i}))

ts = [threading.Thread(target=worker, args=(n,)) for n in range(4)]
for t in ts:
    t.start()
for t in ts:
    t.join()
n_conc = D._conn().execute(
    "SELECT COUNT(*) FROM events WHERE kind='conc'").fetchone()[0]
check("4 线程 × 25 条并发插入一条不丢", n_conc == 100, "得到 %d" % n_conc)

# query / count_by_kind / cleanup
q = D.query(kind="conc", limit=200)
check("query 能查回并发写入的记录", len(q) == 100, "得到 %d" % len(q))
cnt = dict(D.count_by_kind(since_hours=24))
check("count_by_kind 统计正确", cnt.get("conc") == 100, str(cnt))

n = D.cleanup(keep_days=0)
check("cleanup 返回删除条数且能执行", isinstance(n, int) and n >= 100, "n=%s" % n)

# 换数据目录 -> 换连接（config.ROOT_DIR 变化时不能继续写旧库）
old_dir = C.ROOT_DIR
new_dir = tempfile.mkdtemp(prefix="xllyedb2-")
C.ROOT_DIR = new_dir
c3 = D._conn()
check("换数据目录会切换到新库", c3 is not c2 and D._db_path().startswith(new_dir),
      D._db_path())
D.insert(Event("fresh", {"i": 1}))
check("新库可用且是空的（只有刚插的 1 条）",
      D._conn().execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1)
C.ROOT_DIR = old_dir
D.close()
check("close 后连接被清空", D._CONN["conn"] is None)

w = max(len(n) for n, _, _ in rows)
for n, ok, d in rows:
    print(("ok  " if ok else "X   ") + n.ljust(w) + (("  " + d) if d and not ok else ""))
bad = sum(1 for _, ok, _ in rows if not ok)
print("\n%d/%d checks passed" % (len(rows) - bad, len(rows)))
sys.exit(1 if bad else 0)
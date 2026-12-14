#!/usr/bin/env python3
r"""常驻 SQLite 连接助手 + memory/episodic 改造的测试（纯函数，不起服务）。

由来（2026-10-05 性能修复）：`storage/memory.py`、`memory/episodic.py`（以及 vector/rag/
routes_workspaces）原来都是"每次操作 connect + close"，Windows 上实测 **约 6ms/次**：
  memory.set_ 6.07ms · episodic.remember 6.27ms · episodic.recall 6.41ms（它还开了两次连接）。
而每轮对话都要写记忆、写情节、做召回 —— 所以收口到 `storage/sqlite_conn.py`
（按库路径复用 + WAL + NORMAL + busy_timeout + 外部锁）。

本测试锁住：连接复用与 WAL · 换/关连接的语义 · 并发写入一条不丢 ·
memory 的语义（含 delete 返回真实行数这条老修复）· episodic 的 remember/recall/recent/forget/prune。

用法：python tests/sqlite_conn_test.py
"""
import atexit
import os
import sys
import tempfile
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xllysqc-")
os.environ["XLLY_TEST"] = "1"
from _tmpclean import close_quiet, rmtree_report  # noqa: E402
atexit.register(rmtree_report, os.environ["XLLY_DATA"])
atexit.register(close_quiet)  # LIFO：先关日志/独立 SQLite，再删数据根

from xlly_harness import config as C                          # noqa: E402
from xlly_harness.storage import sqlite_conn as SC             # noqa: E402
from xlly_harness.storage import memory as M                   # noqa: E402
from xlly_harness.memory import episodic as E                  # noqa: E402

rows = []


def check(name, ok, detail=""):
    rows.append((name, bool(ok), detail))


# ── 助手本身
p1 = os.path.join(C.ROOT_DIR, "a.db")
c1 = SC.get(p1)
c2 = SC.get(p1)
check("同一路径返回同一连接", c1 is c2)
mode = c1.execute("PRAGMA journal_mode").fetchone()[0]
check("WAL 已启用", str(mode).lower() == "wal", str(mode))
SC.close_all()
c3 = SC.get(p1)
check("close_all 之后是新连接", c3 is not c1)

# ── memory 语义
M.init()
M.set_("k1", "值一", scope="s1")
found = M.search("值一", scope="s1", all_scopes=True)
check("set_ 后 search 能查到", any(r[1] == "k1" for r in found), str(found)[:80])
check("all_ 能看到", any(r[1] == "k1" for r in M.all_(scope="s1")))
M.set_("k1", "值二", scope="s1")          # 同 key 覆盖
vals = [r[2] for r in M.search("值", scope="s1")]
check("同 key 覆盖而不是插两条", vals.count("值二") == 1 and "值一" not in vals, str(vals))
check("delete 返回真实删除行数（1）", M.delete("k1", scope="s1") == 1)
check("delete 不存在的键返回 0（这条是 2026-10-05 修的老 bug）",
      M.delete("不存在的键", scope="s1") == 0)

# ── 并发写入（锁是否真的起作用）
def worker(n):
    for i in range(20):
        M.set_("conc-%d-%d" % (n, i), "x", scope="conc")

ts = [threading.Thread(target=worker, args=(n,)) for n in range(4)]
for t in ts:
    t.start()
for t in ts:
    t.join()
# 注意：all_/search 的 SQL 自带 LIMIT（50/20），所以条数不能拿它们数 —— 直接 COUNT。
with SC.lock():
    n_conc = SC.get(C.MEM_DB).execute(
        "SELECT COUNT(*) FROM memories WHERE key LIKE 'conc-%'").fetchone()[0]
check("4 线程 × 20 条并发写入一条不丢", n_conc == 80, "得到 %d" % n_conc)
check("并发写入后 search 也查得到（受 20 条上限约束）",
      len(M.search("conc-", scope="conc", all_scopes=True)) == 20,
      "得到 %d" % len(M.search("conc-", scope="conc", all_scopes=True)))

# ── episodic
E.init()
E.remember("情节甲 summary-x", detail="细节", scope="eps", importance=0.9)
E.remember("情节乙", detail="细节", scope="eps", importance=0.9)
top = E.recall("summary-x", scope="eps", limit=5)
check("recall 能召回刚写的", any("summary-x" in t[3] for t in top), str(top)[:90])
with SC.lock():
    acc = SC.get(E._db()).execute(
        "SELECT accesses FROM episodes WHERE summary LIKE '%summary-x%'").fetchone()[0]
check("recall 会累加访问次数（同一条连接里读完再更新）", acc >= 1, "accesses=%s" % acc)
check("recent 能列出", len(E.recent(scope="eps", limit=5)) >= 2)
with SC.lock():
    eid = SC.get(E._db()).execute(
        "SELECT id FROM episodes WHERE summary LIKE '%情节乙%'").fetchone()[0]
E.forget(eid)
with SC.lock():
    left = SC.get(E._db()).execute("SELECT COUNT(*) FROM episodes WHERE id=?", (eid,)).fetchone()[0]
check("forget 删得掉", left == 0)
# 新写的情节分数 = importance(0.9) × 衰减(≈1) × (1+accesses×0.15) ≥ 1.03，
# 所以阈值要用得比它高、或者造一条真正低分的 —— 这里造一条 importance 极低的。
E.remember("低分情节", detail="", scope="eps", importance=0.01)
n = E.prune(min_importance=0.05)
check("prune 会清掉低分情节并返回条数", n >= 1, "n=%s" % n)
with SC.lock():
    left_low = SC.get(E._db()).execute(
        "SELECT COUNT(*) FROM episodes WHERE summary='低分情节'").fetchone()[0]
check("低分情节确实被清掉", left_low == 0, "还剩 %d 条" % left_low)

SC.close_all()
check("收尾 close_all 后连接表为空", SC._CONNS == {})

w = max(len(n) for n, _, _ in rows)
for n, ok, d in rows:
    print(("ok  " if ok else "X   ") + n.ljust(w) + (("  " + d) if d and not ok else ""))
bad = sum(1 for _, ok, _ in rows if not ok)
print("\n%d/%d checks passed" % (len(rows) - bad, len(rows)))
sys.exit(1 if bad else 0)
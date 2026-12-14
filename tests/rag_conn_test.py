#!/usr/bin/env python3
r"""RAG 常驻连接的测试（纯函数，不起服务；embedding 用桩，离线可跑）。

由来（2026-10-05 性能修复最后一批）：`memory/rag.py` 的 init / index_file / search /
list_docs / remove_doc / clear_all 都是"每次操作 connect + close"（Windows 上约 6ms/次），
而且 `index_file` 有**三处早退**各自写一次 close —— 漏一处就是连接泄漏。
现在统一走 `storage/sqlite_conn.py` 的常驻连接 + 锁。

本测试锁住：连接真的复用（含"反复早退不泄漏连接"）· init/index_file/search/list_docs/
remove_doc/clear_all 全链路可用 · 三处早退的返回值语义不变（不支持的类型 / 读不出内容 /
未变化跳过）· 源码里不再有 sqlite3.connect。

用法：python tests/rag_conn_test.py
"""
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
os.environ["XLLY_DATA"] = tempfile.mkdtemp(prefix="xllyrag-")
os.environ["XLLY_TEST"] = "1"

from xlly_harness import config as C                           # noqa: E402
from xlly_harness.storage import sqlite_conn as SC              # noqa: E402
from xlly_harness.memory import rag as R                        # noqa: E402

rows = []


def check(name, ok, detail=""):
    rows.append((name, bool(ok), detail))


# ── 桩掉 embedding（离线可跑；真实实现要联网/模型）
import xlly_harness.llm.embeddings as E  # noqa: E402

# 确定性桩：不能用 hash()（Python 每个进程哈希随机化 -> 余弦得分时而低于 search 的
# min_score=0.2 -> 断言随机失败。第一次就是这么翻车的）。
E.embed = lambda text: [1.0] * 8        # noqa: E731
E.cosine = lambda a, b: 1.0             # noqa: E731  （固定相似度 1.0，恒高于阈值）

R.init()
check("init 后只用一个连接", len(SC._CONNS) == 1, str(list(SC._CONNS)))
c1 = SC.get(R._db())
R.list_docs()
check("重复操作复用同一连接", SC.get(R._db()) is c1)

# 早退不泄漏连接（原来三处早退各写一次 close）
for _ in range(30):
    R.index_file(os.path.join(C.ROOT_DIR, "不存在.bin"))
    R.index_file(os.path.join(C.ROOT_DIR, "不支持.xyz"))
check("反复早退后连接数仍是 1（不泄漏）", len(SC._CONNS) == 1, str(list(SC._CONNS)))

# 早退语义
ok1, msg1 = R.index_file(os.path.join(C.ROOT_DIR, "nope.md"))
check("不存在的文件 -> (False, 不是文件)", ok1 is False and "不是文件" in msg1, msg1)
p_xyz = os.path.join(C.ROOT_DIR, "x.xyz")
open(p_xyz, "w", encoding="utf-8").write("hi")
ok2, msg2 = R.index_file(p_xyz)
check("不支持的类型 -> (False, 暂不支持)", ok2 is False and "暂不支持" in msg2, msg2)

# 完整链路
doc = os.path.join(C.ROOT_DIR, "doc.md")
open(doc, "w", encoding="utf-8").write("# 标题\n\n这是一段用于测试的文档内容。" * 3)
t0 = time.perf_counter()
ok3, msg3 = R.index_file(doc)
t_index = (time.perf_counter() - t0) * 1000
check("index_file 成功", ok3 is True and "已索引" in msg3, msg3)
ok4, msg4 = R.index_file(doc)
check("再索引（force=False）走早退「未变化，跳过」", ok4 is True and "未变化" in msg4, msg4)
docs = R.list_docs()
check("list_docs 能看到该文档", any(d[0] == doc for d in docs), str(docs)[:90])
hits = R.search("测试文档")
check("search 能召回（桩余弦）", any(h[1] == doc for h in hits), str(hits)[:90])
n = R.remove_doc(doc)
check("remove_doc 返回删除行数且删掉文档", n >= 1 and not any(d[0] == doc for d in R.list_docs()),
      "n=%s" % n)
R.clear_all()
check("clear_all 清空", R.list_docs() == [], str(R.list_docs()))

# 源码层面：不该再有每次 open 的连接
src = open(os.path.join(ROOT, "xlly_harness", "memory", "rag.py"), encoding="utf-8").read()
check("rag.py 里不再有 sqlite3.connect", "sqlite3.connect" not in src)
check("rag.py 里不再有 conn.close()", "conn.close()" not in src)

SC.close_all()

w = max(len(n) for n, _, _ in rows)
for n, ok, d in rows:
    print(("ok  " if ok else "X   ") + n.ljust(w) + (("  " + d) if d and not ok else ""))
bad = sum(1 for _, ok, _ in rows if not ok)
print("\n%d/%d checks passed（index_file 一次 %.2f ms）" % (len(rows) - bad, len(rows), t_index))
sys.exit(1 if bad else 0)
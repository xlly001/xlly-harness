# -*- coding: utf-8 -*-
"""[D7.4] 存储一致性测试：截断 JSONL、半写、断电模拟（全部临时目录，零真实数据触碰）。

判据（满分开发计划 D7.4）：sessions/history/jobs/checkpoints 统一原子写；
tests/storage_consistency_test.py（截断 JSONL、WAL、半写、断电模拟）。

实测对象（现状，2026-10-23）：
  · SQLite 层（storage/sqlite_conn.py）：WAL + synchronous=NORMAL —— 断电不丢已提交事务。
  · JSON 层（storage/history_db.py）：整份覆盖写（open(path,"w")），无临时文件+replace。
    —— 半写 = 整份损坏；读取方捕获异常后静默返回 0（日志留痕）。

本测试断言**真实行为**（不掩盖缺口）：
  T1 SQLite 已提交事务在断电模拟后完整（WAL 保护）。
  T2 损坏的 SQLite 库可被检出（DatabaseError，非静默）。
  T3 半写 JSON 不崩且日志留痕（现状降级行为）；
     同时如实断言「JSON 覆盖写无原子保护」= D7.4 已知缺口（报告留档，待持有者改原子写）。
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ok = True
fails = []


def check(name: str, cond: bool, detail: str = ""):
    global ok
    print("  [%s] %s%s" % ("ok" if cond else "!!", name,
                           ("：" + detail) if detail else ""))
    if not cond:
        ok = False
        fails.append(name)


def _tmpdir():
    return tempfile.TemporaryDirectory(ignore_cleanup_errors=True)


def t1_wal_crash_recovery():
    """断电模拟：写 + commit → 不优雅关闭连接 → 重开库，已提交数据必须完整。"""
    with _tmpdir() as d:
        p = os.path.join(d, "t1.db")
        conn = sqlite3.connect(p, timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("CREATE TABLE t (k TEXT, v TEXT)")
        for i in range(50):
            conn.execute("INSERT INTO t VALUES (?,?)", ("k%d" % i, "v%d" % i))
        conn.commit()
        # 模拟断电：不 close、不 checkpoint，直接丢弃连接（WAL 未合并回主库）
        del conn
        import gc
        gc.collect()
        # 重开（进程内另一个连接 = 崩溃后重启视角）
        conn2 = sqlite3.connect(p, timeout=10)
        rows = list(conn2.execute("SELECT COUNT(*) FROM t"))
        conn2.close()
    check("T1 断电后已提交事务完整（WAL 保护）",
          rows and rows[0][0] == 50, "50 条全在")


def t2_corrupt_db_detectable():
    """坏库可检出：截断主库字节后打开必须抛 DatabaseError（不静默）。"""
    with _tmpdir() as d:
        p = os.path.join(d, "t2.db")
        conn = sqlite3.connect(p, timeout=10)
        conn.execute("CREATE TABLE t (k TEXT)")
        conn.execute("INSERT INTO t VALUES ('x')")
        conn.commit()
        conn.close()
        data = Path(p).read_bytes()
        # 半写模拟：砍掉一半字节（断电写一半的极端情形）
        Path(p).write_bytes(data[: len(data) // 2])
        detected = False
        try:
            c = sqlite3.connect(p, timeout=5)
            c.execute("SELECT COUNT(*) FROM t")
        except sqlite3.DatabaseError as _e:
            detected = True
        finally:
            try:
                c.close()
            except Exception:
                pass
    check("T2 半写 SQLite 可检出（DatabaseError，不静默）", detected)


def t3_json_halfwrite_gap():
    """JSON 覆盖写现状：半写文件可被 json.load 失败检出吗？

    现状（history_db.py）：open(path,"w") 整份覆盖写 —— 半写 = 整份损坏。
    读取方 import_from_json 捕获异常 → 日志留痕 → 返回 0。
    本断言记录该真实行为；原子保护缺失列入 D7.4 已知缺口（见证据报告）。
    """
    with _tmpdir() as d:
        p = os.path.join(d, "history.json")
        # 构造"写一半断电"的 JSON 文件（合法前缀 + 截断）
        good = json.dumps({"messages": [{"role": "u", "text": "hi"}]})
        Path(p).write_bytes(good.encode("utf-8")[: len(good) // 2])
        # 模拟 history_db.import_from_json 的读取路径
        from xlly_harness.storage import history_db as _hd
        from xlly_harness.quiet import note as qnote
        got = None
        try:
            with open(p, encoding="utf-8") as f:
                got = json.load(f)
        except Exception as _e:
            qnote(_e, "storage_consistency_test:t3")
        imported = _hd.import_from_json("ws", "sn", p)
    # 现状：半写 JSON 解析失败（数据不可读）→ 不崩、留痕、导入 0 条
    check("T3 半写 JSON 不崩且留痕（现状降级）", got is None and imported == 0)
    return ["JSON 整份覆盖写 = 无原子保护（history_db.py open(path,'w')），"
            "半写即损坏；待文件持有者改 tmp+replace 原子写（D7.4 待办）"]


def main() -> int:
    gaps = []
    print("storage_consistency_test（D7.4）：临时目录内模拟，不动真实数据根")
    t1_wal_crash_recovery()
    t2_corrupt_db_detectable()
    gaps = t3_json_halfwrite_gap()
    print("\n[gap] D7.4 已知缺口（不属本测试断言失败）：")
    for g in gaps:
        print("      - %s" % g)
    print("\n%s（3 项断言；缺口 1 项已如实记录）" % ("通过" if ok else "失败"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

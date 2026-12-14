"""清理双向同步留下的 __merge_conflict 表（默认预演，--go 才真删）。

为什么单独开脚本而不是随手 DELETE：
  __merge_conflict 表存的是同步时"两边不一致"的原始行，删掉就只剩导出副本了。
  所以规矩是：先把每张表的全部行导出成 jsonl，核对行数一一对上，才允许删。

用法（在项目根跑）：
    python scripts/xlly_clean_conflicts.py            # 预演：只报告，不动库
    python scripts/xlly_clean_conflicts.py --go       # 真删（删前再核一次导出文件）
    python scripts/xlly_clean_conflicts.py --go --vacuum   # 删完顺带 VACUUM 回收空间
导出去向：data/_archive_<日期>/merge_conflict/<库>.<表>.jsonl
"""
import argparse
import json
import os
import sqlite3
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(os.path.dirname(ROOT), "data") if os.path.basename(os.path.dirname(ROOT)) == "xlly-portable" else os.path.join(ROOT, "data")
DBS = ("memory.db", "episodic.db", "user_model.db", "history.db",
       "vectors.db", "events.db", "rag.db")


def q(path):
    return "file:%s?mode=ro" % path.replace("\\", "/")


def tables_of(path):
    c = sqlite3.connect(q(path), uri=True)
    try:
        return [r[0] for r in c.execute(
            "select name from sqlite_master where type='table' and name like '%merge_conflict%'")]
    finally:
        c.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--go", action="store_true", help="真的删除（默认只预演）")
    ap.add_argument("--vacuum", action="store_true", help="删完 VACUUM")
    ap.add_argument("--out", default="", help="导出目录，默认 data/_archive_<日期>/merge_conflict")
    a = ap.parse_args()

    out = a.out or os.path.join(DATA, "_archive_%s" % time.strftime("%Y%m%d"), "merge_conflict")
    os.makedirs(out, exist_ok=True)

    plan = []
    for db in DBS:
        p = os.path.join(DATA, db)
        if not os.path.exists(p):
            continue
        for t in tables_of(p):
            c = sqlite3.connect(q(p), uri=True)
            cols = [d[0] for d in c.execute('select * from "%s" limit 1' % t).description]
            rows = c.execute('select * from "%s"' % t).fetchall()
            c.close()
            fp = os.path.join(out, "%s.%s.jsonl" % (db, t))
            with open(fp, "w", encoding="utf-8") as f:
                for r in rows:
                    f.write(json.dumps(dict(zip(cols, r)), ensure_ascii=False) + "\n")
            plan.append({"db": db, "table": t, "rows": len(rows), "export": fp,
                         "verify": sum(1 for _ in open(fp, encoding="utf-8"))})

    total = sum(x["rows"] for x in plan)
    bad = [x for x in plan if x["rows"] != x["verify"]]
    print("== 计划清理 %d 行 / %d 张表 ==" % (total, len(plan)))
    for x in plan:
        print("  %-14s %-32s %5d 行 -> %s" % (x["db"], x["table"], x["rows"], os.path.basename(x["export"])))
    if bad:
        print("[!!] 导出校验不通过，拒绝删除：", bad)
        return 1
    print("[ok] 全部导出文件行数与库内一致")

    if not a.go:
        print("\n（预演模式，未删除。要真删加 --go）")
        return 0

    done = 0
    for x in plan:
        p = os.path.join(DATA, x["db"])
        try:
            c = sqlite3.connect(p, timeout=5)
            c.execute('delete from "%s"' % x["table"])
            c.commit()
            left = c.execute('select count(*) from "%s"' % x["table"]).fetchone()[0]
            c.close()
            done += x["rows"]
            print("  删除 %s.%s %d 行，剩 %d" % (x["db"], x["table"], x["rows"], left))
        except sqlite3.OperationalError as e:
            print("  [!!] %s.%s 删不动（可能被服务占用）：%s" % (x["db"], x["table"], e))
    if a.vacuum:
        for db in DBS:
            p = os.path.join(DATA, db)
            if not os.path.exists(p):
                continue
            try:
                c = sqlite3.connect(p, timeout=10)
                c.execute("vacuum")
                c.close()
                print("  VACUUM ok: %s" % db)
            except sqlite3.OperationalError as e:
                print("  [!!] VACUUM %s 失败：%s" % (db, e))
    print("\n共删除 %d 行；导出仍在 %s（要回滚就照 jsonl 重新 insert）" % (done, out))
    return 0


if __name__ == "__main__":
    sys.exit(main())

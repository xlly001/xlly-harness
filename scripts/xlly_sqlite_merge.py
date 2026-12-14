# -*- coding: utf-8 -*-
r"""sqlite 行级并库（U盘 data/ <-> 手机 ~/.xlly_harness）。

为什么需要它：文件级同步对 sqlite 只能"整库二选一"，选谁都会丢掉另一边的行
（例如 U盘 events.db 716KB 而手机 65KB —— 两边各有对方没有的记录）。
本脚本把两边的库**按行并集**成一个，再写回两边。

规则：
  · 表结构并集：一边没有的表照建；列集不同取**列集超集**那侧，缺失列填空
  · 行并集：A 全插 -> B 补独有（有主键用 INSERT OR IGNORE；无主键用 EXCEPT 去重）
  · 同一主键两边都有：若有时间戳列（updated/ts/time/...）取**较新**的那行，
    没有时间戳列则保留 A 的行（并把"两边不同"的行数报出来，两边原始库都留档）
  · 两侧原件都留档：A 原件在 conflicts/、B 原件在 inbox/（同步脚本已存）
  · -wal/-shm 必须一起处理，写完**删掉两侧陈旧 sidecar**（否则会回放旧 WAL 把库写坏）

用法：
  python scripts/xlly_sqlite_merge.py              # 预演：列出要并的库与行数对照
  python scripts/xlly_sqlite_merge.py --go         # 执行：并库 -> 写回两边
  python scripts/xlly_sqlite_merge.py --go --no-phone   # 只写回 U盘
"""
import argparse
import glob
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# [2026-10-19 修] 原来写死 L:\xlly-portable（U 盘换盘符后这脚本直接不可用：
#   ① 在 E: 上找不到 data/；② 下面 relpath(a, "L:\\xlly-portable") 会 ValueError）。
# 现在按"便携根 = xlly-harness 的上一级"推，XLLY_DATA_DIR 可显式覆盖。
_PORTABLE = os.path.dirname(ROOT)
A_ROOT = os.environ.get("XLLY_DATA_DIR") or os.path.join(_PORTABLE, "data")
B_ROOT = os.path.join(_PORTABLE, "_merge-inbox", "data-20261011")
CONF_ROOT = os.path.join(B_ROOT, "conflicts")
STAMP = "20261011"
PHONE = "/data/data/com.termux/files/home/.xlly_harness"
PHONE_HOME = "/data/data/com.termux/files/home"

PHONE_SNAP_PY = r'''
import sqlite3, sys
src, dst = sys.argv[1], sys.argv[2]
con = sqlite3.connect(src)          # 活库也能拿到一致性快照（backup API 走 WAL）
bck = sqlite3.connect(dst)
with bck:
    con.backup(bck)
bck.close()
con.close()
'''

PHONE_SNAP = r'''#!/data/data/com.termux/files/usr/bin/sh
export HOME=/data/data/com.termux/files/home
export PREFIX=/data/data/com.termux/files/usr
export PATH=$PREFIX/bin:/system/bin
export TMPDIR=$PREFIX/tmp
H="$1"; OUT="$2"; shift 2
mkdir -p "$OUT"
for db in "$@"; do
  [ -f "$H/$db" ] || continue
  python3 /data/local/tmp/xlly_snap.py "$H/$db" "$OUT/$db" || echo "SNAP-FAIL $db"
done
'''

DEFAULT_ADB = os.path.join(os.environ.get("LOCALAPPDATA", ""),
                           "Android", "Sdk", "platform-tools", "adb.exe")
TS_COLS = ("updated", "updated_at", "ts", "time", "at", "created", "created_at",
           "date", "last_seen", "mtime", "timestamp")


def say(m):
    print(m, flush=True)


def _copy_with_sidecars(src_db, dst_db):
    os.makedirs(os.path.dirname(dst_db), exist_ok=True)
    n = 0
    for ext in ("", "-wal", "-shm"):
        s = src_db + ext
        if os.path.isfile(s):
            shutil.copy2(s, dst_db + ext)
            n += 1
    return n


def _tables(con):
    return [r[0] for r in con.execute(
        "select name from sqlite_master where type='table' and name not like 'sqlite_%'"
    ).fetchall()]


def _ddl(con, t):
    r = con.execute("select sql from sqlite_master where type='table' and name=?",
                    (t,)).fetchone()
    return (r[0] or "") if r else ""


def _split(t):
    if "." in t:
        db, name = t.split(".", 1)
        return db, name.strip('"')
    return "main", t.strip('"')


def _cols(con, t):
    db, name = _split(t)
    return [r[0] for r in con.execute(
        "select name from pragma_table_info(?, ?)", (name, db)).fetchall()]


def _pk(con, t):
    db, name = _split(t)
    return [r[0] for r in con.execute(
        "select name from pragma_table_info(?, ?) where pk > 0",
        (name, db)).fetchall()]


def _count(con, t):
    """count(*)，支持 A./B. 限定名（限定名要写成 A."表名"，不能整体加引号）。"""
    q = t
    if "." in t:
        db, name = t.split(".", 1)
        q = '%s."%s"' % (db, name.strip('"'))
    else:
        q = '"%s"' % t
    try:
        return con.execute("select count(*) from %s" % q).fetchone()[0]
    except Exception:
        return -1


def merge_one(name, a_db, b_db, out_db):
    """把两个库按行并集到 out_db。返回报告 dict。"""
    tmp = tempfile.mkdtemp(prefix="xlly-dbmerge-")
    pa = os.path.join(tmp, "a.db")
    pb = os.path.join(tmp, "b.db")
    _copy_with_sidecars(a_db, pa)
    _copy_with_sidecars(b_db, pb)
    rep = {"name": name, "tables": {}, "virt_skipped": []}
    con = sqlite3.connect(out_db)
    try:
        con.execute("attach database ? as A", (pa,))
        con.execute("attach database ? as B", (pb,))
        ta, tb = set(_tables(con)), _tables(con)
        # ATTACH 里的 sqlite_master 要用 A./B. 前缀读
        ta = {r[0] for r in con.execute(
            "select name from A.sqlite_master where type='table' "
            "and name not like 'sqlite_%'").fetchall()}
        tb = {r[0] for r in con.execute(
            "select name from B.sqlite_master where type='table' "
            "and name not like 'sqlite_%'").fetchall()}
        for t in sorted(ta | tb):
            ddl_a = ""
            if t in ta:
                r = con.execute("select sql from A.sqlite_master where name=?",
                                (t,)).fetchone()
                ddl_a = (r[0] or "") if r else ""
            ddl_b = ""
            if t in tb:
                r = con.execute("select sql from B.sqlite_master where name=?",
                                (t,)).fetchone()
                ddl_b = (r[0] or "") if r else ""
            ddl = ddl_a if t in ta else ddl_b
            if "VIRTUAL" in (ddl_a or "").upper() or "VIRTUAL" in (ddl_b or "").upper():
                rep["virt_skipped"].append(t)
                continue
            if not ddl:
                continue
            ca = _cols(con, "A." + t) if t in ta else []
            cb = _cols(con, "B." + t) if t in tb else []
            choose = "A" if len(ca) >= len(cb) else "B"
            ddl_use = ddl_a if choose == "A" else ddl_b
            try:
                con.execute(ddl_use)
            except sqlite3.OperationalError as e:
                # [2026-10-11 修] "已存在"不算失败：重并时冲突表本来就在，
                # 原来这里直接 continue -> 那张表的行**整表漏拷**（真丢过）。
                # 只有真正的建表错误才跳过。
                if "already exists" not in str(e).lower():
                    rep["tables"][t] = {"error": "建表失败 %s" % e}
                    continue
            out_cols = _cols(con, t)
            n_a = n_b_ins = 0
            if t in ta:
                cols = [c for c in out_cols if c in ca]
                sel = ",".join('"%s"' % c for c in cols)
                con.execute('insert into "%s" (%s) select %s from A."%s"'
                            % (t, sel, sel, t))
                n_a = _count(con, t)
            if t in tb:
                cols = [c for c in out_cols if c in cb]
                sel = ",".join('"%s"' % c for c in cols)
                pk = [c for c in (_pk(con, "B." + t) if t in tb else []) if c in cols]
                if pk:
                    # 先 OR IGNORE 补独有，再按时间戳用较新的替换共同行；
                    # 共同行里"内容不同"的，两侧原样写进 <表>__merge_conflict 留档
                    con.execute('insert or ignore into "%s" (%s) select %s from B."%s"'
                                % (t, sel, sel, t))
                    if t in ta:
                        keys = " and ".join('a."%s" = b."%s"' % (c, c) for c in pk)
                        nonpk = [c for c in cols if c not in pk]
                        differ = " or ".join(
                            "ifnull(cast(a.\"%s\" as text),'') <> "
                            "ifnull(cast(b.\"%s\" as text),'')" % (c, c)
                            for c in nonpk) or "0"
                        selcols = ",".join('"%s"' % c for c in cols)
                        rows_a = con.execute(
                            'select %s from A."%s" a where exists (select 1 from B."%s" b '
                            'where %s and (%s))' % (selcols, t, t, keys, differ)).fetchall()
                        rows_b = con.execute(
                            'select %s from B."%s" b where exists (select 1 from A."%s" a '
                            'where %s and (%s))' % (selcols, t, t, keys, differ)).fetchall()
                        if rows_a or rows_b:
                            con.execute('create table if not exists "%s__merge_conflict" '
                                        '(side text, row_json text)' % t)
                            for side, rows in (("A", rows_a), ("B", rows_b)):
                                con.executemany(
                                    'insert into "%s__merge_conflict" (side,row_json) '
                                    'values (?,?)' % t,
                                    [(side, json.dumps([str(x) for x in r],
                                                       ensure_ascii=False)) for r in rows])
                            rep["tables"].setdefault(t, {})["conflicts"] = len(rows_a)
                    tsc = next((c for c in TS_COLS if c in cols), None)
                    if tsc:
                        keys = ",".join('"%s"' % c for c in pk)
                        con.execute(
                            'insert or replace into "%s" (%s) '
                            'select %s from B."%s" b where exists '
                            '(select 1 from "%s" o where %s) '
                            'and ifnull(cast(b."%s" as text),\'\') > '
                            'ifnull(cast((select o2."%s" from "%s" o2 where %s limit 1) as text),\'\')'
                            % (t, sel, sel, t, t,
                               " and ".join('o."%s"=b."%s"' % (c, c) for c in pk),
                               tsc, tsc, t,
                               " and ".join('o2."%s"=b."%s"' % (c, c) for c in pk)))
                else:
                    # 无主键：整体去重（EXCEPT）
                    con.execute('insert into "%s" (%s) select %s from B."%s" '
                                'except select %s from "%s"'
                                % (t, sel, sel, t, sel, t))
                n_b_ins = _count(con, t) - n_a
            rep["tables"][t] = {"A": _count(con, "A." + t) if t in ta else None,
                                "B": _count(con, "B." + t) if t in tb else None,
                                "merged": _count(con, t),
                                "added_from_B": n_b_ins}
        con.commit()
        con.execute("detach database A")
        con.execute("detach database B")
        rep["integrity"] = con.execute("pragma integrity_check").fetchone()[0]
    finally:
        con.close()
        shutil.rmtree(tmp, ignore_errors=True)
    return rep


def build_pairs():
    names = set()
    for p in glob.glob(os.path.join(CONF_ROOT, "*.db.conflict-local-%s" % STAMP)):
        names.add(os.path.basename(p).split(".conflict-local-")[0])
    for p in glob.glob(os.path.join(B_ROOT, "*.db")):
        names.add(os.path.basename(p))
    for p in glob.glob(os.path.join(A_ROOT, "*.db")):
        names.add(os.path.basename(p))
    pairs = []
    for n in sorted(names):
        a = os.path.join(CONF_ROOT, n + ".conflict-local-" + STAMP)
        if not os.path.isfile(a):
            a = os.path.join(A_ROOT, n)
        b = os.path.join(B_ROOT, n)
        if not os.path.isfile(b):
            b = os.path.join(A_ROOT, n)
        pairs.append((n, a, b))
    return pairs


def main(argv=None):
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--go", action="store_true", help="真并库并写回（默认只预演）")
    ap.add_argument("--no-phone", action="store_true", help="只写回 U盘，不推手机")
    ap.add_argument("--adb", default="")
    ap.add_argument("--from-current", action="store_true",
                    help="并**两边当前**的库（手机侧用 sqlite backup 取一致性快照）；"
                         "默认只写回 U盘，不在手机 agent 运行时覆盖它的库")
    args = ap.parse_args(argv)

    if args.from_current:
        adb = args.adb
        if not adb:
            for c in (os.environ.get("ADB", ""), DEFAULT_ADB, "adb"):
                if c and subprocess.run([c, "version"], capture_output=True).returncode == 0:
                    adb = c
                    break
        if not adb:
            say("[xx] 找不到 adb")
            return 1
        tmps = tempfile.mkdtemp(prefix="xlly-phone-snap-")
        names = sorted(os.path.basename(p) for p in glob.glob(os.path.join(A_ROOT, "*.db")))
        sh = os.path.join(tmps, "snap.sh")
        pyf = os.path.join(tmps, "xlly_snap.py")
        io.open(sh, "w", encoding="utf-8", newline="\n").write(PHONE_SNAP)
        io.open(pyf, "w", encoding="utf-8", newline="\n").write(PHONE_SNAP_PY)

        def adb_run(a):
            return subprocess.run([adb] + a, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace")

        adb_run(["push", pyf, "/data/local/tmp/xlly_snap.py"])
        adb_run(["push", sh, "/data/local/tmp/xlly_snap.sh"])
        adb_run(["shell", "chmod 644 /data/local/tmp/xlly_snap.py /data/local/tmp/xlly_snap.sh"])
        remote_out = "/data/data/com.termux/files/usr/tmp/xlly-db-snap"   # Termux 可写（/data/local/tmp 建不了子目录，且 cat 失败会污染 stdout）
        r = adb_run(["shell", "run-as com.termux sh /data/local/tmp/xlly_snap.sh %s %s %s"
                     % (PHONE, remote_out, " ".join(names))])
        say("   手机侧快照输出: %s" % ((r.stdout or "").strip()[:200] or "(空)"))
        for n in names:
            p = subprocess.run([adb, "exec-out", "run-as", "com.termux", "cat",
                                "%s/%s" % (remote_out, n)], capture_output=True)
            if p.stdout:
                io.open(os.path.join(tmps, "phone-" + n), "wb").write(p.stdout)
        say("== --from-current：A=U盘当前库, B=手机实时快照 ==")
        pairs = []
        for n in names:
            b = os.path.join(tmps, "phone-" + n)
            if os.path.isfile(b):
                pairs.append((n, os.path.join(A_ROOT, n), b))
                say("   %-16s A=%8d B=%8d" % (n, os.path.getsize(os.path.join(A_ROOT, n)),
                                              os.path.getsize(b)))
    else:
        pairs = build_pairs()
        say("== 待并库（A=U盘原始, B=手机原始）==")
    for n, a, b in pairs:
        say("   %-16s A=%-52s %8d B=%8d" % (n, os.path.relpath(a, _PORTABLE),
                                            os.path.getsize(a), os.path.getsize(b)))
    if not args.go:
        say("\n[预演] 加 --go 执行。")
        return 0

    tmpout = tempfile.mkdtemp(prefix="xlly-merged-")
    reps, rels = [], []
    for n, a, b in pairs:
        out = os.path.join(tmpout, n)
        try:
            rep = merge_one(n, a, b, out)
        except Exception as e:
            say("[!!] %s 并库失败：%s" % (n, e))
            continue
        reps.append(rep)
        rels.append(n)
        say("\n-- %s --  integrity=%s" % (n, rep.get("integrity")))
        for t, d in rep["tables"].items():
            if "error" in d:
                say("   %-24s %s" % (t, d["error"]))
            else:
                say("   %-24s A=%-6s B=%-6s merged=%-6s (+B %s)"
                    % (t, d["A"], d["B"], d["merged"], d["added_from_B"]))
        if rep["virt_skipped"]:
            say("   跳过虚表：%s" % rep["virt_skipped"])

    # 写回 U盘（先删陈旧 sidecar，再落库）
    say("\n== 写回 U盘 %s ==" % A_ROOT)
    for rel in rels:
        for ext in ("-wal", "-shm"):
            p = os.path.join(A_ROOT, rel + ext)
            if os.path.isfile(p):
                os.remove(p)
        shutil.copy2(os.path.join(tmpout, rel), os.path.join(A_ROOT, rel))
        say("   [ok] %s" % rel)

    if not args.no_phone:
        adb = args.adb
        if not adb:
            for c in (os.environ.get("ADB", ""), DEFAULT_ADB, "adb"):
                if c and (subprocess.run([c, "version"], capture_output=True).returncode == 0):
                    adb = c
                    break
        if not adb:
            say("[!!] 找不到 adb，跳过手机侧写回（U盘已写好）")
            return 0
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import xlly_data_sync as DS
        tmpsh = tempfile.mkdtemp(prefix="xlly-dbpush-")
        say("\n== 推回手机 %s ==" % PHONE)
        DS.push_files(adb, A_ROOT, rels, PHONE, tmpsh)
        # 删手机侧陈旧 sidecar
        for rel in rels:
            for ext in ("-wal", "-shm"):
                subprocess.run([adb, "shell", "run-as", "com.termux", "rm", "-f",
                                "%s/%s%s" % (PHONE, rel, ext)], capture_output=True)
        say("   已推送 %d 个库并清掉两侧陈旧 -wal/-shm" % len(rels))
    say("\n[ok] 并库完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
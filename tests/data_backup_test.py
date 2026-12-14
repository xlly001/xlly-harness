# -*- coding: utf-8 -*-
"""data_backup 自查：分类排除、manifest 哈希、篡改检测、失败显性、预演轮转、还原。

隔离原则：导入 xlly_harness 之前**强制**把 XLLY_DATA 指到本次临时根
（不用 setdefault —— 那会留下没人用的孤儿目录），每个用例再各用独立
TemporaryDirectory，避免跨用例状态残留。
"""
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _testpath import ROOT  # noqa: E402

_ISO = tempfile.TemporaryDirectory(prefix="xlly-data-backup-test-")
os.environ["XLLY_DATA"] = _ISO.name
os.environ["XLLY_TEST"] = "1"
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from xlly_harness import data_backup as db  # noqa: E402


def _w(path, data=b"x", text=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    mode = "w" if text else "wb"
    kw = {"encoding": "utf-8"} if text else {}
    with open(path, mode, **kw) as f:
        f.write(data)


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(65536), b""):
            h.update(b)
    return h.hexdigest()


def _make_tree(root):
    _w(os.path.join(root, "sessions", "s1.json"), '{"m":1}', text=True)
    _w(os.path.join(root, "sessions", "会话 空格.json"), '{"m":2}', text=True)
    _w(os.path.join(root, "lessons.json"), "[]", text=True)
    _w(os.path.join(root, "uploads", "u.bin"), os.urandom(1024))
    _w(os.path.join(root, "traces", "t1.jsonl"), '{"e":1}\n', text=True)
    _w(os.path.join(root, "jobs", "job1.json"), '{"id":1}', text=True)
    _w(os.path.join(root, "jobs", "run.log"), "log\n" * 100, text=True)
    _w(os.path.join(root, "config", "config.toml"), "[x]\n", text=True)
    _w(os.path.join(root, "tls", "cert.pem"), "CERT", text=True)
    # 应排除：密钥 / 备份 / 缓存 / 日志 / 归档 / 诊断
    _w(os.path.join(root, "secrets.toml"), "API_KEY='sk-test'", text=True)
    _w(os.path.join(root, "secrets.toml.bak-20260101"), "API_KEY='old'", text=True)
    _w(os.path.join(root, "backups", "old", "thing.bin"), b"old")
    _w(os.path.join(root, "tool_out", "out.bin"), b"out")
    _w(os.path.join(root, "logs", "a.log"), "l", text=True)
    _w(os.path.join(root, "embed_cache.json"), "{}", text=True)
    _w(os.path.join(root, "ctx-cache", "c.bin"), b"c")
    _w(os.path.join(root, "android", "dump.json"), "{}", text=True)
    _w(os.path.join(root, "backup_tui", "x.py"), "x", text=True)
    _w(os.path.join(root, "_archive_1014", "x.txt"), "x", text=True)
    _w(os.path.join(root, "_merge-inbox", "pkg.db"), b"PKG")
    _w(os.path.join(root, "data", "_merge-inbox", "nested.bin"), b"n")
    _w(os.path.join(root, "archive.tar"), b"TAR")
    _w(os.path.join(root, "state.lock"), b"L")
    # 应纳入的数据库
    con = sqlite3.connect(os.path.join(root, "history.db"))
    con.execute("CREATE TABLE t(x)")
    con.execute("INSERT INTO t VALUES (1)")
    con.commit()
    con.close()
    return root


class DataBackupTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="xlly-db-case-")
        self.root = _make_tree(self._td.name)

    def tearDown(self):
        self._td.cleanup()

    def test_plan_excludes_and_names_secrets(self):
        p = db.plan(data_root=self.root)
        self.assertTrue(p["ok"])
        ex_dirs = {x["path"].split(os.sep)[0] for x in p["excluded_dirs"]}
        for name in ("backups", "tool_out", "logs", "ctx-cache", "android",
                     "backup_tui", "_archive_1014", "_merge-inbox"):
            self.assertIn(name, ex_dirs, name)
        ex_files = {x["path"] for x in p["excluded_files"]}
        self.assertIn("embed_cache.json", ex_files)
        self.assertIn("archive.tar", ex_files)
        self.assertIn("state.lock", ex_files)
        self.assertIn("jobs/run.log", ex_files)
        secrets = set(p["secrets_excluded"])
        self.assertIn("secrets.toml", secrets)
        self.assertIn("secrets.toml.bak-20260101", secrets)
        self.assertEqual(p["include_dbs"], 1)
        self.assertIn("history.db", p["dbs"])
        self.assertNotIn("jobs/run.log", p["files"])
        self.assertIn("jobs/job1.json", p["files"])

    def test_manifest_hashes_and_verify(self):
        r = db.backup(data_root=self.root)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["status"], "complete")
        with open(os.path.join(r["backup_dir"], "manifest.json"), encoding="utf-8") as f:
            m = json.load(f)
        paths = {e["path"] for e in m["files"]}
        self.assertIn("sessions/s1.json", paths)
        self.assertIn("history.db", paths)
        self.assertNotIn("secrets.toml", paths)
        self.assertFalse(any(p.startswith("backups" + os.sep) for p in paths))
        for e in m["files"]:
            snap = os.path.join(r["backup_dir"], "snapshot", e["path"])
            self.assertTrue(os.path.isfile(snap), e["path"])
            self.assertEqual(os.path.getsize(snap), e["bytes"])
            self.assertEqual(_sha(snap), e["sha256"])
        self.assertTrue(m["verify"]["ok"])
        self.assertFalse(m["secrets"]["included"])
        self.assertTrue(os.path.isfile(os.path.join(r["backup_dir"].rsplit(os.sep, 1)[0],
                                                    "LATEST.txt")))
        v = db.verify_backup(r["backup_dir"])
        self.assertTrue(v["ok"], v)

    def test_second_backup_does_not_include_first(self):
        r1 = db.backup(data_root=self.root)
        r2 = db.backup(data_root=self.root)
        self.assertTrue(r1["ok"] and r2["ok"])
        with open(os.path.join(r2["backup_dir"], "manifest.json"), encoding="utf-8") as f:
            m2 = json.load(f)
        rels = [e["path"] for e in m2["files"]]
        self.assertFalse([p for p in rels if p.startswith("backup_data")], rels)
        self.assertEqual(r1["counts"]["files"], r2["counts"]["files"])

    def test_tamper_detected(self):
        r = db.backup(data_root=self.root)
        target = os.path.join(r["backup_dir"], "snapshot", "sessions", "s1.json")
        with open(target, "ab") as f:
            f.write(b"tampered")
        v = db.verify_backup(r["backup_dir"])
        self.assertFalse(v["ok"])
        self.assertTrue(v["mismatched"])

    def test_sqlite_wal_snapshot_is_consistent(self):
        dbf = os.path.join(self.root, "wal.db")
        con = sqlite3.connect(dbf)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("CREATE TABLE t(x)")
        con.execute("INSERT INTO t VALUES (42)")
        con.commit()
        before_wal = os.stat(dbf + "-wal").st_mtime_ns
        before_db = os.stat(dbf).st_mtime_ns
        try:
            r = db.backup(data_root=self.root)
            wal_exists = os.path.exists(dbf + "-wal")
            after_wal = os.stat(dbf + "-wal").st_mtime_ns
            after_db = os.stat(dbf).st_mtime_ns
        finally:
            con.close()
        self.assertTrue(r["ok"], r)
        self.assertTrue(wal_exists, "备份不应 checkpoint 源库")
        self.assertEqual(before_wal, after_wal, "备份不得改动源库 WAL")
        self.assertEqual(before_db, after_db, "备份不得改动源库主文件")
        with open(os.path.join(r["backup_dir"], "manifest.json"), encoding="utf-8") as f:
            ent = [e for e in json.load(f)["files"] if e["path"] == "wal.db"]
        self.assertEqual(len(ent), 1)
        self.assertEqual(ent[0]["method"], "sqlite_snapshot")
        snap = os.path.join(r["backup_dir"], "snapshot", "wal.db")
        self.assertFalse(os.path.exists(snap + "-wal"), "快照必须是自包含单文件")
        self.assertFalse(os.path.exists(snap + "-shm"), "快照必须没有 sidecar")
        c2 = sqlite3.connect(snap)
        try:
            self.assertEqual(c2.execute("SELECT x FROM t").fetchone()[0], 42)
        finally:
            c2.close()

    def test_source_without_wal_gains_no_sidecar(self):
        dbf = os.path.join(self.root, "plain.db")
        con = sqlite3.connect(dbf)
        con.execute("CREATE TABLE t(x)")
        con.commit()
        con.close()
        self.assertFalse(os.path.exists(dbf + "-wal"))
        self.assertFalse(os.path.exists(dbf + "-shm"))
        r = db.backup(data_root=self.root)
        self.assertTrue(r["ok"], r)
        self.assertFalse(os.path.exists(dbf + "-wal"), "备份不得在源目录补建 WAL")
        self.assertFalse(os.path.exists(dbf + "-shm"), "备份不得在源目录补建 SHM")

    def test_failure_is_explicit(self):
        orig = db._atomic_copy

        def boom(src, dst):
            if dst.endswith("u.bin"):
                raise PermissionError("模拟读取失败")
            return orig(src, dst)

        db._atomic_copy = boom
        try:
            r = db.backup(data_root=self.root)
        finally:
            db._atomic_copy = orig
        self.assertFalse(r["ok"])
        self.assertEqual(r["status"], "failed")
        self.assertTrue(r["failures"])
        with open(os.path.join(r["backup_dir"], "manifest.json"), encoding="utf-8") as f:
            m = json.load(f)
        self.assertEqual(m["status"], "failed")
        self.assertTrue(m["failures"])
        self.assertFalse(os.path.exists(os.path.join(r["backup_dir"], db.PARTIAL_FLAG)))
        # 失败必须落进 state.json（TUI/CLI 横幅据此提示），不能只在日志里
        with open(os.path.join(db.backup_root(self.root), db.STATE_NAME), encoding="utf-8") as f:
            st = json.load(f)
        self.assertEqual(st["result"], "failed")
        self.assertTrue(st["error"])

    def test_state_transitions_never_ok_stale_failed(self):
        self.assertEqual(db.backup_state(self.root)["state"], "never")
        r = db.backup(data_root=self.root)
        self.assertTrue(r["ok"], r)
        self.assertEqual(db.backup_state(self.root)["state"], "ok")
        sp = os.path.join(db.backup_root(self.root), db.STATE_NAME)
        with open(sp, encoding="utf-8") as f:
            st = json.load(f)
        self.assertEqual(st["result"], "ok")
        self.assertEqual(st["mode"], "manual")
        # 把上次成功时间往前拨 10 天 -> 过期
        st["last_success_epoch"] = int(time.time()) - 10 * 86400
        with open(sp, "w", encoding="utf-8") as f:
            json.dump(st, f)
        stale = db.backup_state(self.root, stale_days=7)
        self.assertEqual(stale["state"], "stale")
        self.assertGreaterEqual(stale["age_days"], 9)
        # 上次尝试失败 -> failed（优先于过期）
        st["result"] = "failed"
        st["error"] = "模拟磁盘只读"
        with open(sp, "w", encoding="utf-8") as f:
            json.dump(st, f)
        failed = db.backup_state(self.root)
        self.assertEqual(failed["state"], "failed")
        self.assertIn("模拟磁盘只读", failed["error"])
        # running 新鲜 -> running；running 超时 -> failed（进程中断）
        st["result"] = "running"
        st["attempt_epoch"] = int(time.time()) - 5
        with open(sp, "w", encoding="utf-8") as f:
            json.dump(st, f)
        self.assertEqual(db.backup_state(self.root)["state"], "running")
        st["attempt_epoch"] = int(time.time()) - 7200
        with open(sp, "w", encoding="utf-8") as f:
            json.dump(st, f)
        self.assertEqual(db.backup_state(self.root)["state"], "failed")

    def test_backup_i18n_keys_cover_all_langs(self):
        from xlly_harness import i18n
        # [R136.66] 非 zh/en 语种是按需懒加载的：必须先全量加载，否则会把
        # 「还没加载」误判成「缺文案」。
        i18n.load_all_languages()
        _MESSAGES, LANGS = i18n._MESSAGES, i18n.LANGS
        for key in ("backup.never", "backup.failed", "backup.stale", "backup.running"):
            self.assertIn(key, _MESSAGES, key)
            for lang in LANGS:
                self.assertTrue(_MESSAGES[key].get(lang), "%s 缺少 %s 文案" % (key, lang))

    def test_prune_defaults_to_dry_run(self):
        broot = os.path.join(self.root, "backup_data")
        for i, name in enumerate(("data-20260101-000001", "data-20260102-000001",
                                  "data-20260103-000001")):
            d = os.path.join(broot, name)
            os.makedirs(d)
            with open(os.path.join(d, "manifest.json"), "w", encoding="utf-8") as f:
                json.dump({"status": "complete"}, f)
            _w(os.path.join(d, "snapshot", "f.bin"), b"x" * (i + 1))
        manual = os.path.join(broot, "manual-backup")
        os.makedirs(manual)
        p = db.plan_prune(broot, keep=1)
        self.assertEqual(p["total"], 3)
        self.assertEqual(len(p["candidates"]), 2)
        out = db.prune(broot, keep=1, dry_run=True)
        self.assertTrue(out["dry_run"])
        self.assertEqual(len(os.listdir(broot)), 4, "dry-run 不许删任何目录")
        out = db.prune(broot, keep=1, dry_run=False)
        self.assertEqual(out["deleted"], ["data-20260102-000001", "data-20260101-000001"])
        self.assertEqual(sorted(os.listdir(broot)),
                         ["data-20260103-000001", "manual-backup"])
        self.assertFalse(db.plan_prune(broot, keep=0)["ok"])

    def test_restore_roundtrip(self):
        r = db.backup(data_root=self.root)
        self.assertTrue(r["ok"], r)
        tgt = os.path.join(self._td.name, "restored")
        dry = db.restore_backup(r["backup_dir"], tgt, dry_run=True)
        self.assertTrue(dry["ok"])
        self.assertFalse(os.path.exists(os.path.join(tgt, "sessions", "s1.json")))
        out = db.restore_backup(r["backup_dir"], tgt)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["verify"]["ok"], out["verify"])
        self.assertTrue(os.path.isfile(os.path.join(tgt, "sessions", "s1.json")))
        self.assertFalse(os.path.exists(os.path.join(tgt, "secrets.toml")))
        self.assertTrue(out["secrets_note"])
        c = sqlite3.connect(os.path.join(tgt, "history.db"))
        try:
            self.assertEqual(c.execute("SELECT x FROM t").fetchone()[0], 1)
        finally:
            c.close()

    def test_bad_dest_is_explicit(self):
        bad = os.path.join(self._td.name, "not-a-dir")
        _w(bad, b"file")
        r = db.backup(data_root=self.root, dest=bad)
        self.assertFalse(r["ok"])
        self.assertIn("不是目录", r["error"])

    def test_auto_mode_disabled_by_default(self):
        old = os.environ.pop("XLLY_DATA_BACKUP_AUTO", None)
        try:
            r = db.maybe_auto_backup(data_root=self.root)
            self.assertEqual(r["skipped"], "auto-disabled")
            os.environ["XLLY_DATA_BACKUP_AUTO"] = "1"
            r = db.maybe_auto_backup(interval_hours=24, data_root=self.root)
            self.assertTrue(r["ok"], r)
            with open(os.path.join(db.backup_root(self.root), db.STATE_NAME),
                      encoding="utf-8") as f:
                self.assertEqual(json.load(f)["mode"], "auto")
            r2 = db.maybe_auto_backup(interval_hours=24, data_root=self.root)
            self.assertEqual(r2["skipped"], "recent")
        finally:
            os.environ.pop("XLLY_DATA_BACKUP_AUTO", None)
            if old is not None:
                os.environ["XLLY_DATA_BACKUP_AUTO"] = old


if __name__ == "__main__":
    unittest.main(verbosity=2)

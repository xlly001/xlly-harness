# -*- coding: utf-8 -*-
"""数据根的自动备份：全量镜像 + 逐文件 manifest + 生成后回读校验。

为什么要独立于 ``tools/self_upgrade.py``
--------------------------------------
``self_upgrade._backup()`` 备份的是**代码目录**，并显式排除 ``.git``、``*.db``、
``secrets.toml``、``runtime``、``logs``。便携根 ``data/`` 下的会话、``history.db``、
lessons、上传件因此**从未被自动备份**（2026-11-09 核实：只有两份人工 tar）。
本模块只做数据备份，不改 ``self_upgrade`` 的任何语义；两者目录也彻底分开：

    data/backups/      代码快照（self_upgrade 管理，120 条目 / 800MB 健康阈值）
    data/backup_data/  数据快照（本模块管理，独立目录、独立保留策略）

产物布局
--------
``<data_root>/backup_data/data-YYYYmmdd-HHMMSS/``

* ``snapshot/``       与 ``data/`` 相对路径一致的镜像（不含密钥、不含备份目录）
* ``manifest.json``   生成时间 / 源路径 / 逐文件 bytes+sha256 / 排除清单 / 回读校验
* ``_partial.flag``   只在"正在写"的窗口存在；manifest 落盘后删除

``<data_root>/backup_data/LATEST.txt``  最近一份**成功**备份的目录名。

显式失败
--------
任何文件读/拷/哈希/回读失败都会进入 ``manifest.failures``，``status=failed``，
返回 ``ok=False``；不存在"跳过但报成功"。数据库只读拷贝主库 + 既有
``-wal``/``-journal``，再在**副本**里 ``PRAGMA journal_mode=DELETE`` 回放 WAL
（不打开源库、不 checkpoint 源库）；快照失败时才退化为 ``db + -wal + -shm +
-journal`` 原样拷贝，并在 ``warnings`` 里标明"非一致性快照"。

每次尝试（成功/失败/进行中）都会写 ``backup_data/state.json``，供 TUI/CLI
启动横幅显示"从未备份 / 上次失败 / 已过期"三种状态 —— 失败不只落日志。

保留策略
--------
``backup()`` **永不删除**旧备份（项目纪律：保留期要人拍板）。只有显式调用
``prune()`` / CLI ``prune --apply`` 才删除；默认 ``dry_run=True`` 只输出预演。
守护进程自动模式仅在 ``XLLY_DATA_BACKUP_AUTO=1``（人工显式开启）时生效。
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import shutil
import sqlite3
import time
from datetime import datetime
from urllib.parse import quote

from .quiet import note as _qnote
from .utils.io import save_json, save_text

SCHEMA = "xlly.data_backup/1"
MANIFEST_NAME = "manifest.json"
SNAPSHOT_DIR = "snapshot"
PARTIAL_FLAG = "_partial.flag"
LATEST_NAME = "LATEST.txt"
DEFAULT_KEEP = 7
DEFAULT_INTERVAL_HOURS = 24
DEFAULT_STALE_DAYS = 7
STATE_NAME = "state.json"
CHUNK = 1024 * 1024

#: 目录级排除（按名字匹配，任意深度）。顺序即优先级。
EXCLUDE_DIR_RULES = (
    ("backup_data", "本模块的备份输出根（防自我嵌套）"),
    ("backups", "代码快照目录（self_upgrade 管理）；备份的备份"),
    ("_archive_*", "历史归档（备份的备份）"),
    ("_merge-inbox", "云端同步暂存包（大量 .db 快照），非活数据"),
    ("tool_out", "工具输出产物，可再生"),
    ("logs", "运行日志，可再生"),
    ("log", "运行日志，可再生"),
    ("backup_tui", "源码文件备份副本"),
    ("android", "Android UI dump 诊断产物"),
    ("ctx-cache", "上下文缓存，可再生"),
    ("tmp", "临时文件"),
    ("__pycache__", "Python 字节码缓存"),
    (".pytest_cache", "测试缓存"),
    (".mypy_cache", "类型检查缓存"),
    (".ruff_cache", "静态检查缓存"),
    ("node_modules", "前端依赖"),
    (".git", "版本库内部数据"),
)

#: 文件级排除（glob，小写匹配，任意深度）。
EXCLUDE_FILE_RULES = (
    ("*.log", "运行日志，可再生"),
    ("*.log.*", "轮转日志"),
    ("*.lock", "瞬时锁文件"),
    ("*.db-wal", "WAL：数据库改走 sqlite 一致性快照"),
    ("*.db-shm", "共享内存：数据库改走 sqlite 一致性快照"),
    ("*.db-journal", "回滚日志：数据库改走 sqlite 一致性快照"),
    ("*.tar", "归档/旧备份"),
    ("*.tar.gz", "归档/旧备份"),
    ("*.tgz", "归档/旧备份"),
    ("*.zip", "归档/旧备份"),
    ("*.tmp", "临时文件"),
    ("*.part", "半截文件"),
    ("*.pyc", "字节码"),
    ("embed_cache.json", "可再生的向量缓存"),
)

#: 密钥类文件：不进快照，但在 manifest 里逐个点名 + 写原因。
SECRET_PATTERNS = (
    "secrets.toml",
    "secrets.toml.bak-*",
    "vault.enc",
    "vault.meta",
    ".xlly-key",
)

SECRET_REASON = ("含明文密钥，默认不进快照：零第三方依赖下无法可靠加密/限权，"
                 "写入明文备份目录会扩大暴露面；密钥可由各平台重新签发。")
SECRET_RESTORE_NOTE = ("还原后需手工补回 secrets.toml / vault 文件；"
                       "这些文件的唯一副本仍在原始 data 根或平台后台。")


# ── 路径与基础工具 ──────────────────────────────────────────────
def _resolve_data_root(data_root=None):
    """数据根：显式参数 > XLLY_DATA_BACKUP_SOURCE > XLLY_DATA > config.ROOT_DIR。"""
    if data_root:
        return os.path.abspath(os.fspath(data_root))
    for key in ("XLLY_DATA_BACKUP_SOURCE", "XLLY_DATA"):
        v = os.environ.get(key)
        if v:
            return os.path.abspath(v)
    from . import config
    return os.path.abspath(config.ROOT_DIR)


def _resolve_backup_root(data_root, dest=None):
    """备份输出根：显式参数 > XLLY_DATA_BACKUP_DIR > <data_root>/backup_data。"""
    if dest:
        return os.path.abspath(os.fspath(dest))
    v = os.environ.get("XLLY_DATA_BACKUP_DIR")
    if v:
        return os.path.abspath(v)
    return os.path.join(data_root, "backup_data")


def _norm(p):
    return os.path.normcase(os.path.abspath(p))


def backup_root(data_root=None, dest=None):
    """解析备份输出根（公开给 CLI / 运维脚本，避免它们重写默认路径规则）。"""
    return _resolve_backup_root(_resolve_data_root(data_root), dest)


def _under(path, parent_norm):
    n = _norm(path)
    return n == parent_norm or n.startswith(parent_norm + os.sep)


def _sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(CHUNK)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return -1


def _dir_reason(name):
    low = name.lower()
    for pat, why in EXCLUDE_DIR_RULES:
        if fnmatch.fnmatch(low, pat.lower()):
            return why
    return ""


def _file_reason(name):
    low = name.lower()
    for pat, why in EXCLUDE_FILE_RULES:
        if fnmatch.fnmatch(low, pat.lower()):
            return why
    return ""


def _is_secret(name):
    return any(fnmatch.fnmatch(name.lower(), p.lower()) for p in SECRET_PATTERNS)


def _env_true(name):
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def _atomic_copy(src, dst):
    """拷贝并逐块计算 sha256；tmp + fsync + os.replace，返回 (bytes, sha256)。"""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".part"
    h = hashlib.sha256()
    n = 0
    try:
        with open(src, "rb") as fi:
            with open(tmp, "wb") as fo:
                while True:
                    b = fi.read(CHUNK)
                    if not b:
                        break
                    h.update(b)
                    n += len(b)
                    fo.write(b)
                fo.flush()
                try:
                    os.fsync(fo.fileno())
                except OSError as _e:
                    _qnote(_e, "data_backup:fsync")
        shutil.copystat(src, tmp)
        os.replace(tmp, dst)
        return n, h.hexdigest()
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError as _e:
                _qnote(_e, "data_backup:cleanup-part")


# ── 分类：哪些进、哪些不进 ───────────────────────────────────────
def _collect(root, backup_root):
    """遍历数据根，返回纳入文件、数据库、排除清单（排除必须显式记录）。"""
    broot_norm = _norm(backup_root)
    files, dbs, excluded_dirs, excluded_files, secrets = [], [], [], [], []
    for dirpath, dirnames, filenames in os.walk(root, topdown=True):
        rel_dir = os.path.relpath(dirpath, root)
        keep = []
        for d in sorted(dirnames):
            full = os.path.join(dirpath, d)
            rel = d if rel_dir == "." else os.path.join(rel_dir, d)
            rel = rel.replace(os.sep, "/")
            if _under(full, broot_norm):
                excluded_dirs.append({"path": rel, "reason": "备份输出目录（防自我嵌套）"})
                continue
            why = _dir_reason(d)
            if why:
                excluded_dirs.append({"path": rel, "reason": why})
                continue
            keep.append(d)
        dirnames[:] = keep
        for f in sorted(filenames):
            rel = f if rel_dir == "." else os.path.join(rel_dir, f)
            rel = rel.replace(os.sep, "/")
            if _is_secret(f):
                secrets.append(rel)
                continue
            why = _file_reason(f)
            if why:
                excluded_files.append({"path": rel, "reason": why,
                                       "bytes": _size(os.path.join(dirpath, f))})
                continue
            if f.lower().endswith(".db"):
                dbs.append(rel)
            else:
                files.append(rel)
    return {"files": files, "dbs": dbs, "excluded_dirs": excluded_dirs,
            "excluded_files": excluded_files, "secrets": secrets}


def plan(data_root=None, dest=None):
    """预演：不落盘，返回本次备份将纳入/排除的清单与体积。"""
    root = _resolve_data_root(data_root)
    if not os.path.isdir(root):
        return {"ok": False, "error": "数据根不存在或不是目录: %s" % root}
    broot = _resolve_backup_root(root, dest)
    sel = _collect(root, broot)
    plain_bytes = sum(_size(os.path.join(root, r)) for r in sel["files"])
    db_bytes = sum(_size(os.path.join(root, r)) for r in sel["dbs"])
    return {
        "ok": True,
        "data_root": root,
        "backup_root": broot,
        "include_files": len(sel["files"]),
        "files": sel["files"],
        "include_bytes": plain_bytes,
        "include_dbs": len(sel["dbs"]),
        "dbs": sel["dbs"],
        "db_bytes": db_bytes,
        "excluded_dirs": sel["excluded_dirs"],
        "excluded_files": sel["excluded_files"],
        "secrets_excluded": sel["secrets"],
    }


# ── SQLite 一致性快照 ──────────────────────────────────────────
def _db_fingerprint(src):
    """(主库, wal, journal) 的 size+mtime；用于发现拷贝期间的并发写入。"""
    out = []
    for suffix in ("", "-wal", "-journal"):
        p = src + suffix
        try:
            st = os.stat(p)
            out.append((st.st_size, st.st_mtime_ns))
        except OSError:
            out.append(None)
    return tuple(out)


def _sqlite_snapshot(src, dst):
    """一致性 SQLite 快照：只读源目录 + 副本内 checkpoint，绝不写源库。

    为什么不用 ``mode=ro`` + backup API：实测它会给 WAL 库在**源目录**补建
    0 字节 ``-wal``（SQLite 需要共享内存来读 WAL），违反"不碰现有数据"。

    做法：
      1. 只读拷贝 ``db``（外加已存在的 ``-wal`` / ``-journal``，跳过易失的 ``-shm``）；
      2. 在**副本**上打开并 ``PRAGMA journal_mode=DELETE``，把 WAL 回放并清理 sidecar；
      3. 拷贝前后对比源文件指纹，变了就重试（最多 3 次），仍变则显式告警。
    返回 (bytes, sha256, meta)。拷贝结果始终是自包含单文件。
    """
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    changed = False
    attempts = 0
    while True:
        attempts += 1
        before = _db_fingerprint(src)
        for suffix in ("-wal", "-journal", "-shm"):
            stale = dst + suffix
            if os.path.exists(stale):
                try:
                    os.remove(stale)
                except OSError as _e:
                    _qnote(_e, "data_backup:remove-stale-sidecar")
        _atomic_copy(src, dst)
        for suffix in ("-wal", "-journal"):
            sp = src + suffix
            if os.path.exists(sp):
                _atomic_copy(sp, dst + suffix)
        after = _db_fingerprint(src)
        if before == after:
            break
        changed = True
        if attempts >= 3:
            break
    con = sqlite3.connect(dst)
    try:
        row = con.execute("PRAGMA journal_mode=DELETE").fetchone()
        if not row or str(row[0]).lower() != "delete":
            raise RuntimeError("副本未能切回 DELETE 日志模式: %s" % (row,))
    finally:
        con.close()
    for suffix in ("-wal", "-shm", "-journal"):
        p = dst + suffix
        if os.path.exists(p):
            try:
                os.remove(p)
            except OSError as _e:
                _qnote(_e, "data_backup:remove-db-sidecar")
    with open(dst, "rb+") as f:
        os.fsync(f.fileno())
    return _size(dst), _sha256_file(dst), {"attempts": attempts, "source_changed": changed}


def _integrity(path):
    """只读打开快照库做 integrity_check；失败返回错误文本。"""
    try:
        uri = "file:" + quote(path.replace("\\", "/"), safe="/:") + "?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=10)
        try:
            row = con.execute("PRAGMA integrity_check").fetchone()
        finally:
            con.close()
        return "ok" if row and row[0] == "ok" else str(row)
    except Exception as e:  # 校验失败本身就是结论，必须带出去
        return "%s: %s" % (type(e).__name__, e)


def _snapshot_db(root, rel, snap, entries, failures, warnings):
    src = os.path.join(root, rel)
    dst = os.path.join(snap, rel)
    try:
        n, sha, meta = _sqlite_snapshot(src, dst)
        entries.append({"path": rel, "bytes": n, "sha256": sha, "method": "sqlite_snapshot",
                        "mtime": _mtime(src), "source_bytes": _size(src),
                        "consistent": True, "copy_attempts": meta["attempts"]})
        if meta["source_changed"]:
            warnings.append({
                "path": rel, "consistent": True,
                "warning": "拷贝期间源库仍在写入（已重试 %d 次）；快照是合法的一致性"
                           "状态，但可能比当前时刻滞后一个事务" % meta["attempts"]})
        return
    except Exception as e:
        warnings.append({"path": rel, "warning": "sqlite 快照失败，退化为原样拷贝: %s: %s"
                         % (type(e).__name__, e), "consistent": False})
    # 退化路径：db + wal + shm 原样拷贝，manifest 里标明非一致性快照
    copied = 0
    for suffix in ("", "-wal", "-shm", "-journal"):
        sp = src + suffix
        if not os.path.exists(sp):
            continue
        tp = dst + suffix
        try:
            n, sha = _atomic_copy(sp, tp)
            entries.append({"path": rel + suffix, "bytes": n, "sha256": sha,
                            "method": "raw_copy", "mtime": _mtime(sp),
                            "consistent": False})
            copied += 1
        except Exception as e:
            failures.append({"path": rel + suffix, "stage": "copy",
                             "error": "%s: %s" % (type(e).__name__, e)})
            _qnote(e, "data_backup:db-raw-copy")
    if not copied and not any(x["path"].startswith(rel) for x in failures):
        failures.append({"path": rel, "stage": "copy", "error": "数据库与 WAL 均无法读取"})


def _mtime(path):
    try:
        return datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec="seconds")
    except OSError:
        return ""


# ── 回读校验 ───────────────────────────────────────────────────
def _verify_snapshot(snap, entries, check_db=True, detect_extra=True):
    mismatched, missing = [], []
    for e in entries:
        p = os.path.join(snap, e["path"])
        if not os.path.isfile(p):
            missing.append(e["path"])
            continue
        if _size(p) != e["bytes"]:
            mismatched.append({"path": e["path"], "why": "bytes %s != %s"
                               % (_size(p), e["bytes"])})
            continue
        try:
            actual = _sha256_file(p)
        except Exception as ex:
            mismatched.append({"path": e["path"], "why": "%s: %s" % (type(ex).__name__, ex)})
            continue
        if actual != e["sha256"]:
            mismatched.append({"path": e["path"], "why": "sha256 不一致"})
    extra = []
    if detect_extra:
        expected = {e["path"] for e in entries}
        on_disk = set()
        for dp, _dn, fn in os.walk(snap):
            for f in fn:
                on_disk.add(os.path.relpath(os.path.join(dp, f), snap).replace(os.sep, "/"))
        extra = sorted(on_disk - expected)
    db = {}
    if check_db:
        for e in entries:
            if e.get("path", "").lower().endswith(".db"):
                db[e["path"]] = _integrity(os.path.join(snap, e["path"]))
    bad_db = {k: v for k, v in db.items() if v != "ok"}
    return {
        "ok": not mismatched and not missing and not extra and not bad_db,
        "checked": len(entries),
        "mismatched": mismatched,
        "missing": missing,
        "extra": extra,
        "database_integrity": db,
    }


# ── 备份主流程 ─────────────────────────────────────────────────
def _new_backup_dir(broot):
    base = "data-" + datetime.now().strftime("%Y%m%d-%H%M%S")
    cand = os.path.join(broot, base)
    i = 2
    while os.path.exists(cand):
        cand = os.path.join(broot, "%s-%d" % (base, i))
        i += 1
        if i > 99:
            raise RuntimeError("同一秒内备份目录冲突过多: %s" % base)
    return cand


def _policy():
    return {
        "include": "数据根下除排除规则外的全部文件与目录（包含式默认，避免新目录被静默漏备）",
        "exclude_dirs": [{"pattern": p, "reason": r} for p, r in EXCLUDE_DIR_RULES],
        "exclude_files": [{"pattern": p, "reason": r} for p, r in EXCLUDE_FILE_RULES],
        "secrets": [{"pattern": p, "reason": SECRET_REASON} for p in SECRET_PATTERNS],
    }


def _copy_plain(root, rels, snap, entries, failures):
    for rel in rels:
        try:
            n, sha = _atomic_copy(os.path.join(root, rel), os.path.join(snap, rel))
            entries.append({"path": rel, "bytes": n, "sha256": sha, "method": "copy",
                            "mtime": _mtime(os.path.join(root, rel)), "consistent": True})
        except Exception as e:
            failures.append({"path": rel, "stage": "copy",
                             "error": "%s: %s" % (type(e).__name__, e)})
            _qnote(e, "data_backup:copy")


def _backup_impl(data_root=None, dest=None, verify=True):
    """跑一次全量备份。返回结构化结果；失败时 ok=False 且 manifest 记录原因。"""
    t0 = time.time()
    root = _resolve_data_root(data_root)
    if not os.path.isdir(root):
        return {"ok": False, "error": "数据根不存在或不是目录: %s" % root}
    broot = _resolve_backup_root(root, dest)
    if os.path.exists(broot) and not os.path.isdir(broot):
        return {"ok": False, "error": "备份输出根不是目录: %s" % broot}
    sel = _collect(root, broot)
    os.makedirs(broot, exist_ok=True)
    bdir = _new_backup_dir(broot)
    snap = os.path.join(bdir, SNAPSHOT_DIR)
    os.makedirs(snap, exist_ok=True)
    ok_flag, why = save_text(os.path.join(bdir, PARTIAL_FLAG),
                             "writing %s\n" % datetime.now().isoformat(timespec="seconds"))
    if not ok_flag:
        return {"ok": False, "error": "写 _partial.flag 失败: %s" % why}

    entries, failures, warnings = [], [], []
    _copy_plain(root, sel["files"], snap, entries, failures)
    for rel in sel["dbs"]:
        _snapshot_db(root, rel, snap, entries, failures, warnings)

    ver = _verify_snapshot(snap, entries) if verify else {
        "ok": True, "checked": 0, "mismatched": [], "missing": [], "extra": [],
        "database_integrity": {}, "skipped": True}
    status = "complete" if ver["ok"] and not failures else "failed"
    manifest = {
        "schema": SCHEMA,
        "status": status,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "generated_at_epoch": int(time.time()),
        "source_root": root,
        "backup_dir": bdir,
        "mode": "full",
        "layout": "mirror",
        "compression": "none",
        "selection_policy": _policy(),
        "secrets": {
            "included": False,
            "excluded": sel["secrets"],
            "reason": SECRET_REASON,
            "restore_note": SECRET_RESTORE_NOTE,
        },
        "sqlite": {
            "method": "只读拷贝 db + 既有 -wal/-journal，再在副本内 "
                      "PRAGMA journal_mode=DELETE 回放并清除 sidecar"
                      "（不打开源库、不 checkpoint 源库）",
            "databases": sel["dbs"],
        },
        "counts": {
            "files": len(entries),
            "bytes": sum(e["bytes"] for e in entries),
            "databases": len(sel["dbs"]),
            "excluded_dirs": len(sel["excluded_dirs"]),
            "excluded_files": len(sel["excluded_files"]),
            "secrets_excluded": len(sel["secrets"]),
            "failures": len(failures),
            "warnings": len(warnings),
        },
        "files": entries,
        "excluded_dirs": sel["excluded_dirs"],
        "excluded_files": sel["excluded_files"],
        "warnings": warnings,
        "failures": failures,
        "verify": ver,
    }
    mpath = os.path.join(bdir, MANIFEST_NAME)
    ok_m, why_m = save_json(mpath, manifest)
    if not ok_m:
        return {"ok": False, "backup_dir": bdir, "status": "failed",
                "error": "写 manifest 失败: %s" % why_m,
                "failures": failures, "duration_seconds": round(time.time() - t0, 3)}
    try:
        os.remove(os.path.join(bdir, PARTIAL_FLAG))
    except OSError as e:
        _qnote(e, "data_backup:remove-partial")
    if status == "complete":
        save_text(os.path.join(broot, LATEST_NAME),
                  "%s\n%s\n%s\n" % (os.path.basename(bdir), manifest["generated_at"],
                                    manifest["counts"]["files"]))
    return {
        "ok": status == "complete",
        "status": status,
        "backup_dir": bdir,
        "manifest_path": mpath,
        "duration_seconds": round(time.time() - t0, 3),
        "counts": manifest["counts"],
        "excluded": {"dirs": sel["excluded_dirs"], "files": sel["excluded_files"]},
        "secrets": manifest["secrets"],
        "warnings": warnings,
        "failures": failures,
        "verify": ver,
    }


# ── 状态记录（给 TUI/CLI 看，失败不只落日志）───────────────────
def _state_path(broot):
    return os.path.join(broot, STATE_NAME)


def _read_state(broot):
    try:
        with open(_state_path(broot), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _write_state(broot, payload):
    """原子写 state.json；写失败只留痕，不盖住备份本身的错误。"""
    try:
        os.makedirs(broot, exist_ok=True)
        ok, why = save_json(_state_path(broot), payload, backup=False)
        if not ok:
            _qnote(RuntimeError(why), "data_backup:state")
    except Exception as e:
        _qnote(e, "data_backup:state")


def _state_doc(prev, result, mode, error="", duration=None, name=""):
    now = int(time.time())
    doc = {
        "schema": "xlly.data_backup.state/1",
        "attempt_at": datetime.fromtimestamp(now).isoformat(timespec="seconds"),
        "attempt_epoch": now,
        "result": result,
        "mode": mode,
        "duration_seconds": duration,
        "error": error,
        "last_success_at": prev.get("last_success_at"),
        "last_success_epoch": int(prev.get("last_success_epoch") or 0),
        "last_success_name": prev.get("last_success_name") or "",
    }
    if result == "ok":
        doc["last_success_at"] = doc["attempt_at"]
        doc["last_success_epoch"] = now
        doc["last_success_name"] = name
    return doc


def backup(data_root=None, dest=None, verify=True, mode="manual"):
    """跑一次全量备份，并落 ``state.json``（成功/失败/进行中都留痕）。

    ``mode`` 只用于状态记录（``manual`` / ``auto``），不改变备份内容。
    """
    root = _resolve_data_root(data_root)
    broot = _resolve_backup_root(root, dest)
    can_state = not (os.path.exists(broot) and not os.path.isdir(broot))
    prev = _read_state(broot) if can_state else {}
    t0 = time.time()
    if can_state:
        _write_state(broot, _state_doc(prev, "running", mode))
    try:
        r = _backup_impl(data_root=root, dest=broot, verify=verify)
    except Exception as e:
        if can_state:
            _write_state(broot, _state_doc(
                prev, "failed", mode, error="%s: %s" % (type(e).__name__, e),
                duration=round(time.time() - t0, 3)))
        raise
    dur = round(time.time() - t0, 3)
    r.setdefault("duration_seconds", dur)
    if can_state:
        if r.get("ok"):
            _write_state(broot, _state_doc(
                prev, "ok", mode, duration=dur,
                name=os.path.basename(r.get("backup_dir") or "")))
        else:
            _write_state(broot, _state_doc(
                prev, "failed", mode, duration=dur,
                error=str(r.get("error") or "备份状态 %s" % r.get("status"))))
    return r


def backup_state(data_root=None, dest=None, stale_days=None, running_ttl=3600):
    """当前备份健康状态：``never`` / ``failed`` / ``stale`` / ``ok`` / ``running``。

    判定顺序：从未成功 -> ``never``；上次尝试失败 -> ``failed``；
    上次成功超过 ``stale_days`` 天 -> ``stale``；否则 ``ok``。
    ``running`` 超过 ``running_ttl`` 秒视为进程中断，按 ``failed`` 报。
    """
    root = _resolve_data_root(data_root)
    broot = _resolve_backup_root(root, dest)
    if stale_days is None:
        try:
            stale_days = int(os.environ.get("XLLY_DATA_BACKUP_STALE_DAYS")
                             or DEFAULT_STALE_DAYS)
        except ValueError:
            stale_days = DEFAULT_STALE_DAYS
    if stale_days < 1:
        stale_days = DEFAULT_STALE_DAYS
    base = {"stale_days": stale_days, "state_path": _state_path(broot)}
    st = _read_state(broot)
    now = int(time.time())
    if not st:
        last = latest_backup(broot, root)
        if not last:
            return dict(base, state="never")
        epoch = int(last.get("generated_at_epoch") or 0)
        age = max(0.0, (now - epoch) / 86400.0) if epoch else 0.0
        return dict(base, state=("stale" if age > stale_days else "ok"),
                    last_success_at=last.get("generated_at"),
                    last_success_epoch=epoch,
                    last_success_name=last.get("name"),
                    age_days=round(age, 2))
    base.update(attempt_at=st.get("attempt_at"),
                attempt_epoch=st.get("attempt_epoch"),
                last_success_at=st.get("last_success_at"),
                last_success_epoch=int(st.get("last_success_epoch") or 0),
                last_success_name=st.get("last_success_name") or "",
                error=st.get("error") or "",
                mode=st.get("mode") or "")
    result = st.get("result")
    if result == "running":
        age = now - int(st.get("attempt_epoch") or 0)
        if age <= running_ttl:
            return dict(base, state="running", running_seconds=max(0, int(age)))
        return dict(base, state="failed",
                    error="上次备份未完成（进程中断超过 %ds）" % running_ttl)
    if result == "failed":
        return dict(base, state="failed")
    epoch = int(st.get("last_success_epoch") or 0)
    if not epoch:
        return dict(base, state="never")
    age = max(0.0, (now - epoch) / 86400.0)
    return dict(base, state=("stale" if age > stale_days else "ok"),
                age_days=round(age, 2))


# ── 独立校验 / 还原 ────────────────────────────────────────────
def _load_manifest(backup_dir):
    p = os.path.join(backup_dir, MANIFEST_NAME)
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f), ""
    except Exception as e:
        return None, "%s: %s" % (type(e).__name__, e)


def verify_backup(backup_dir):
    """重新回读一份已有备份，逐文件比对 manifest 的 bytes/sha256 与库完整性。"""
    d = os.path.abspath(backup_dir)
    m, why = _load_manifest(d)
    if m is None:
        return {"ok": False, "error": "manifest 读取失败: %s" % why}
    ver = _verify_snapshot(os.path.join(d, SNAPSHOT_DIR), m.get("files") or [])
    ver["backup_dir"] = d
    ver["manifest_status"] = m.get("status")
    ver["ok"] = bool(ver["ok"] and m.get("status") == "complete")
    return ver


def restore_backup(backup_dir, target_dir, overwrite=False, verify=True, dry_run=False):
    """把快照还原到 target_dir。默认 dry-run；不删除目标里已有的任何文件。"""
    d = os.path.abspath(backup_dir)
    m, why = _load_manifest(d)
    if m is None:
        return {"ok": False, "error": "manifest 读取失败: %s" % why}
    if m.get("status") != "complete":
        return {"ok": False, "error": "备份状态不是 complete，拒绝还原: %s" % m.get("status")}
    snap = os.path.join(d, SNAPSHOT_DIR)
    tgt = os.path.abspath(target_dir)
    entries = m.get("files") or []
    occupied = 0
    if os.path.isdir(tgt):
        occupied = sum(len(fn) for _dp, _dn, fn in os.walk(tgt))
    if dry_run:
        return {"ok": True, "dry_run": True, "backup_dir": d, "target": tgt,
                "files": len(entries), "bytes": sum(e["bytes"] for e in entries),
                "target_existing_files": occupied, "overwrite": bool(overwrite),
                "secrets_note": m.get("secrets", {}).get("restore_note", "")}
    if occupied and not overwrite:
        return {"ok": False, "error": "目标目录非空（%d 个文件）；确认覆盖请加 overwrite=True"
                % occupied, "target": tgt}
    os.makedirs(tgt, exist_ok=True)
    failures = []
    for e in entries:
        src = os.path.join(snap, e["path"])
        dst = os.path.join(tgt, e["path"])
        try:
            _atomic_copy(src, dst)
        except Exception as ex:
            failures.append({"path": e["path"], "stage": "restore",
                             "error": "%s: %s" % (type(ex).__name__, ex)})
            _qnote(ex, "data_backup:restore")
    ver = {"ok": True, "checked": 0, "skipped": True}
    if verify:
        ver = _verify_snapshot(tgt, entries, check_db=True, detect_extra=False)
    return {
        "ok": not failures and (ver.get("ok", True)),
        "backup_dir": d,
        "target": tgt,
        "files": len(entries) - len(failures),
        "bytes": sum(e["bytes"] for e in entries),
        "failures": failures,
        "verify": ver,
        "secrets_note": m.get("secrets", {}).get("restore_note", ""),
    }


# ── 保留策略：只预演，删除必须显式 ─────────────────────────────
def _tree_size(path):
    total = 0
    for dp, _dn, fn in os.walk(path):
        for f in fn:
            total += max(0, _size(os.path.join(dp, f)))
    return total


def _backup_dirs(broot):
    if not os.path.isdir(broot):
        return []
    out = []
    for name in os.listdir(broot):
        p = os.path.join(broot, name)
        if not (os.path.isdir(p) and name.startswith("data-")):
            continue
        if not os.path.isfile(os.path.join(p, MANIFEST_NAME)):
            continue
        out.append(name)
    return sorted(out, reverse=True)


def plan_prune(backup_root, keep=DEFAULT_KEEP):
    """列出"保留 N 份"时会删掉哪些备份；不删除任何东西。"""
    if keep is None or int(keep) < 1:
        return {"ok": False, "error": "keep 必须 >= 1（不默认删除任何备份）"}
    keep = int(keep)
    names = _backup_dirs(backup_root)
    candidates = names[keep:]
    items = []
    for n in candidates:
        p = os.path.join(backup_root, n)
        items.append({"name": n, "bytes": _tree_size(p), "path": p})
    return {
        "ok": True,
        "dry_run": True,
        "backup_root": backup_root,
        "total": len(names),
        "keep": keep,
        "keep_names": names[:keep],
        "candidates": items,
        "freed_bytes": sum(x["bytes"] for x in items),
    }


def prune(backup_root, keep=DEFAULT_KEEP, dry_run=True):
    """按"保留 N 份"轮转。dry_run=False 才真正删除（只删 data-* 且带 manifest 的目录）。"""
    p = plan_prune(backup_root, keep)
    if not p.get("ok"):
        return p
    if dry_run:
        return p
    deleted = []
    for it in p["candidates"]:
        name = it["name"]
        path = it["path"]
        if not (name.startswith("data-") and os.path.isfile(os.path.join(path, MANIFEST_NAME))):
            p.setdefault("skipped", []).append({"name": name, "why": "不满足删除条件"})
            continue
        try:
            shutil.rmtree(path)
            deleted.append(name)
        except Exception as e:
            p.setdefault("failures", []).append({"name": name, "error": "%s: %s"
                                                 % (type(e).__name__, e)})
            _qnote(e, "data_backup:prune")
    p["dry_run"] = False
    p["deleted"] = deleted
    p["ok"] = not p.get("failures")
    return p


# ── 自动模式（默认关闭，显式开启即人工拍板）──────────────────
def latest_backup(backup_root=None, data_root=None):
    """最近一份成功备份的信息；没有返回 None。"""
    root = _resolve_data_root(data_root)
    broot = backup_root or _resolve_backup_root(root)
    for name in _backup_dirs(broot):
        m, _why = _load_manifest(os.path.join(broot, name))
        if m and m.get("status") == "complete":
            return {"name": name, "path": os.path.join(broot, name),
                    "generated_at": m.get("generated_at", ""),
                    "generated_at_epoch": m.get("generated_at_epoch", 0),
                    "counts": m.get("counts", {})}
    return None


def maybe_auto_backup(interval_hours=24, keep=None, data_root=None):
    """守护进程钩子：XLLY_DATA_BACKUP_AUTO=1 才启用。

    启用后每 ``interval_hours`` 小时做一次全量备份；``keep`` 非空时**只生成**
    轮转预演（``prune_plan``），绝不自动删除 —— 删除必须由人显式跑
    ``scripts/backup_data.py prune --apply``。
    默认关闭的原因：保留期要人拍板，无人值守地无限增长比不备份更糟。
    """
    if not _env_true("XLLY_DATA_BACKUP_AUTO"):
        return {"skipped": "auto-disabled", "hint": "设置 XLLY_DATA_BACKUP_AUTO=1 启用"}
    root = _resolve_data_root(data_root)
    broot = _resolve_backup_root(root)
    try:
        hours = float(interval_hours)
    except (TypeError, ValueError):
        hours = DEFAULT_INTERVAL_HOURS
    if hours <= 0:
        hours = DEFAULT_INTERVAL_HOURS
    last = latest_backup(broot, root)
    now = int(time.time())
    if last and now - int(last.get("generated_at_epoch") or 0) < hours * 3600:
        return {"skipped": "recent", "last": last["name"]}
    r = backup(data_root=root, dest=broot, mode="auto")
    if r.get("ok") and keep:
        # 只预演，不删除：保留期属于人的决定，自动化只负责把"将删什么"算出来。
        r["prune_plan"] = plan_prune(broot, keep=keep)
    return r
